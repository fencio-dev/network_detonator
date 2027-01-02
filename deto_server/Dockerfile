FROM docker:27-cli AS docker-cli

FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker

WORKDIR /app
COPY deto_server/py/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY deto_server/py /app/py

ENV PYTHONPATH=/app/py \
    DETONATOR_DATA_DIR=/var/lib/detonator \
    DETONATOR_ROOM_IMAGE=network-detonator-room:latest

RUN mkdir -p /var/lib/detonator /tmp/detonator-rooms

EXPOSE 8800

CMD ["python", "-m", "uvicorn", "--app-dir", "/app/py", "service.app:app", "--host", "0.0.0.0", "--port", "8800"]
