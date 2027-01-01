FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /load
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY locustfile.py capacity_shape.py .
ENTRYPOINT ["locust", "-f", "locustfile.py"]
