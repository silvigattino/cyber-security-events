# Step 6: container for the scoring API.
# Build:  docker build -t incidents-api .
# Run:    docker run --rm -p 8080:8080 incidents-api   ->  http://localhost:8080/docs
FROM python:3.14-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080

# 1) Libraries first: this layer is cached and only rebuilt when the requirements change
COPY requirements-api.txt .
RUN pip install --no-cache-dir -r requirements-api.txt

# 2) Code, the model version in use and the model's memory (feature store)
COPY intrusos/ intrusos/
COPY api/ api/
COPY models/ models/
COPY data/store/ data/store/

# 3) Run as a non-root user
RUN useradd --create-home appuser && chown -R appuser /app
USER appuser

EXPOSE 8080
# Cloud Run tells the container which port to use in $PORT
CMD ["sh", "-c", "uvicorn api.main:app --host 0.0.0.0 --port ${PORT}"]