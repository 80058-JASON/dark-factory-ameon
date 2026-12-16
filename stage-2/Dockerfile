===FILE: stage-2/Dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY server.py .
ENV DB_PATH=/app/state.db
EXPOSE 8080
CMD ["python", "server.py"]