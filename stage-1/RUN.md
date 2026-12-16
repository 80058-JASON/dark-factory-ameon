# Running Exposure Stage 1

To build and start the Exposure stage 1 service:

```bash
docker build -t exposure-stage1 .
docker run -d --rm -p 8080:8080 -e PORT=8080 exposure-stage1
```

The service will start listening on port 8080. `GET /health` will return `200 OK`.
