# Exposure Stage 2 Service - RUN.md

## Build, Test, and Run Instructions

### 1. Build Docker Image
From the repository root (`stage-2/` parent or inside `stage-2/`):
```bash
docker build -t exposure-stage-2 stage-2/
```

### 2. Run Tests
To run unit and integration tests inside the container or locally:
```bash
python3 stage-2/test_app.py
```
Or via Docker:
```bash
docker run --rm exposure-stage-2 python3 test_app.py
```

### 3. Run Service
```bash
docker run -p 8080:8080 -e PORT=8080 exposure-stage-2
```
The server listens on port 8080 (or `PORT` environment variable) and uses SQLite for persistence.
