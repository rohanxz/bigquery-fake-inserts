# Use an official Python runtime as a parent image
FROM python:3.11-slim

# Set the working directory in the container
WORKDIR /app

# Copy the requirements file into the container
COPY requirements.txt .

# Install any needed packages specified in requirements.txt
# Set environment variable to run Python without buffering (good for logs)
ENV PYTHONUNBUFFERED=1
RUN pip install --no-cache-dir -r requirements.txt

# Copy the application code into the container
COPY app.py .

# Command to run the application (Gunicorn is often used for production, but Flask's built-in server is fine for Cloud Run jobs)
# Cloud Run will automatically pass the required PORT environment variable
CMD ["python", "app.py"]