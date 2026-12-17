# Exposure — Stage 1

Exposure is a Python standard-library HTTP service. It has no third-party dependencies and needs no outbound network access at runtime.

Run the Docker commands below from the result repository root, where `stage-1/` is located.

## Build

    docker build -t exposure-stage-1 stage-1

## Start

    docker run -d \
      --name exposure-stage-1 \
      -e PORT=8080 \
      -p 8080:8080 \
      exposure-stage-1

`PORT` sets the port on which the service listens inside the container. The container-side port in the Docker port mapping must match it. The host-side port may be different; for example, `-e PORT=8080 -p 18080:8080` exposes the service on host port `18080`.

Do not add `--rm` when state must survive a container restart.

To inspect startup or request errors:

    docker logs exposure-stage-1

## Health check

Once started, check readiness from the host:

    curl --fail --silent --show-error http://127.0.0.1:8080/health

A successful response has HTTP status `200` and means the service is ready. `/health` does not require authorization. If a different host port was mapped, use that port in the URL.

To wait for readiness, with a 60-second limit:

    for attempt in $(seq 1 60); do
      if curl --fail --silent --show-error http://127.0.0.1:8080/health; then
        exit 0
      fi
      sleep 1
    done
    echo "service did not become healthy within 60 seconds" >&2
    exit 1

## Restart and persistence

The service stores its durable state in `state.json` in its working directory. Restart the same container to retain that state:

    docker restart exposure-stage-1

Alternatively:

    docker stop exposure-stage-1
    docker start exposure-stage-1

Repeat the health check after the restart. Docker preserves the container's writable layer across `stop`, `start`, and `restart`. Removing the container removes that layer, so do not run `docker rm` when the state is still needed.

## Run directly without Docker

Python 3 is the only requirement. From the result repository root:

    cd stage-1
    PORT=8080 python3 service.py

The service then listens on port `8080`, and `state.json` is created in the current working directory. Use the same health check URL as above.

## Stop and clean up

Stop the container while retaining its state:

    docker stop exposure-stage-1

Remove the container and its stored state:

    docker rm -f exposure-stage-1

Remove the image as well, if desired:

    docker rmi exposure-stage-1
