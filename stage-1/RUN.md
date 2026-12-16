# Build and Run Instructions

## Build
```bash
docker build -t exposure-service stage-1/
```

## Run
```bash
docker run -d -p 8080:8080 -e PORT=8080 --name exposure-app exposure-service
```

The service will be available at `http://localhost:8080`.
