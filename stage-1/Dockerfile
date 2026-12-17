FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000

WORKDIR /app

COPY service.py /app/service.py

EXPOSE ${PORT}

CMD ["python", "service.py"]
