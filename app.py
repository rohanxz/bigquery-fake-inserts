import os
import time
import random
import sys
import json
from datetime import datetime, timezone
from google.cloud import bigquery
from faker import Faker
from concurrent.futures import ThreadPoolExecutor
from flask import Flask, request, jsonify

# --- Configuration & Initialization ---
app = Flask(__name__)

# Global client and configuration placeholder (BQ config remains global)
client = None
table_ref = None
fake = Faker()
successful_inserts_count = 0

# --- Function Definitions (Same as before) ---

def initialize_client(config):
    """Initializes the BigQuery client and table reference."""
    global client, table_ref

    PROJECT_ID = config["GCP_PROJECT_ID"]
    DATASET_ID = config["BQ_DATASET_ID"]
    TABLE_ID = config["BQ_TABLE_ID"]

    try:
        # Use the explicit project ID provided in the API call
        client = bigquery.Client(project=PROJECT_ID)
        table_ref = client.dataset(DATASET_ID).table(TABLE_ID)
        app.logger.info(f"Initialized BQ Client for {PROJECT_ID}.{DATASET_ID}.{TABLE_ID}")
        return True
    except Exception as e:
        app.logger.error(f"Failed to initialize BigQuery client: {e}")
        return False

def generate_fake_record(record_id):
    """Generates a single fake record with an active timestamp."""
    current_ts = datetime.now(timezone.utc).isoformat(timespec='milliseconds')

    return {
        "record_id": record_id,
        "product_name": fake.word().capitalize() + " " + str(record_id),
        "price": round(random.uniform(10.0, 1000.0), 2),
        "inventory_count": random.randint(1, 500),
        "customer_city": fake.city(),
        "is_deleted": False,
        "change_ts": current_ts
    }

def insert_batch(rows_to_insert, batch_num):
    """Inserts a batch of records into BigQuery asynchronously."""
    global successful_inserts_count

    try:
        errors = client.insert_rows_json(table_ref, rows_to_insert)

        if errors:
            app.logger.error(f"Batch {batch_num} failed with errors (first error): {errors[0]['errors']}")
        else:
            successful_inserts_count += len(rows_to_insert)

    except Exception as e:
        app.logger.error(f"Batch {batch_num} failed due to exception: {e}")


def run_high_speed_inserts(config):
    """Core logic to run rate-limited, high-speed inserts."""
    global successful_inserts_count
    successful_inserts_count = 0

    # Load parameters from the config dictionary
    INSERTS_PER_MINUTE = config["INSERTS_PER_MINUTE"]
    TOTAL_RECORDS_TO_GENERATE = config["TOTAL_RECORDS_TO_GENERATE"]
    BATCH_SIZE = config["BATCH_SIZE"]
    MAX_WORKERS = config["MAX_WORKERS"]

    TOTAL_BATCHES = (TOTAL_RECORDS_TO_GENERATE + BATCH_SIZE - 1) // BATCH_SIZE
    BATCHES_PER_MINUTE = INSERTS_PER_MINUTE / BATCH_SIZE
    DELAY_SECONDS = 60.0 / BATCHES_PER_MINUTE

    app.logger.info(f"Target Rate: {INSERTS_PER_MINUTE} inserts/minute | Batch Size: {BATCH_SIZE} | Total Batches: {TOTAL_BATCHES}")

    start_time = time.time()

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        for batch_num in range(TOTAL_BATCHES):
            batch_records = []
            start_id = batch_num * BATCH_SIZE + 1
            end_id = min((batch_num + 1) * BATCH_SIZE, TOTAL_RECORDS_TO_GENERATE)

            for i in range(start_id, end_id + 1):
                batch_records.append(generate_fake_record(i))

            if batch_records:
                executor.submit(insert_batch, batch_records, batch_num + 1)

            time.sleep(DELAY_SECONDS)

    end_time = time.time()
    total_time = end_time - start_time
    avg_rate = successful_inserts_count / (total_time / 60) if total_time > 0 else 0

    return {
        "status": "success",
        "total_records_requested": TOTAL_RECORDS_TO_GENERATE,
        "total_records_inserted": successful_inserts_count,
        "total_time_seconds": round(total_time, 2),
        "actual_average_rate_per_minute": round(avg_rate, 2)
    }


# --- API Endpoint ---

@app.route("/generate", methods=["POST"])
def generate_data():
    """API endpoint to trigger data generation with custom parameters."""

    required_params = [
        "GCP_PROJECT_ID", "BQ_DATASET_ID", "BQ_TABLE_ID",
        "inserts_per_minute", "total_records", "batch_size", "max_workers"
    ]

    try:
        data = request.get_json()
    except Exception:
        return jsonify({"error": "Invalid JSON payload."}), 400

    # 1. Validation and Configuration Mapping
    missing_params = [p for p in required_params if p not in data]

    if missing_params:
        return jsonify({
            "error": "Missing required parameters in payload.",
            "missing_fields": missing_params,
            "required_fields": required_params
        }), 400

    # Map API friendly names to internal config keys
    try:
        config = {
            "GCP_PROJECT_ID": data["GCP_PROJECT_ID"],
            "BQ_DATASET_ID": data["BQ_DATASET_ID"],
            "BQ_TABLE_ID": data["BQ_TABLE_ID"],
            "INSERTS_PER_MINUTE": int(data["inserts_per_minute"]),
            "TOTAL_RECORDS_TO_GENERATE": int(data["total_records"]),
            "BATCH_SIZE": int(data["batch_size"]),
            "MAX_WORKERS": int(data["max_workers"]),
        }
    except ValueError:
        return jsonify({"error": "Parameters for inserts_per_minute, total_records, batch_size, and max_workers must be integers."}), 400

    if config["TOTAL_RECORDS_TO_GENERATE"] <= 0 or config["INSERTS_PER_MINUTE"] <= 0:
        return jsonify({"error": "Total records and inserts per minute must be greater than zero."}), 400

    # 2. Initialize BigQuery Client
    if not initialize_client(config):
        return jsonify({"error": "Could not initialize BigQuery client. Check BQ configuration and service account permissions."}), 500

    # 3. Execute the generation job
    app.logger.info("Starting data generation job...")
    result = run_high_speed_inserts(config)

    return jsonify(result), 200

if __name__ == "__main__":
    # Cloud Run handles the port, but for local testing:
    PORT = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=PORT)