FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md ./
COPY dockledger ./dockledger

ENV DOCKLEDGER_DB=/data/dockledger.sqlite3
ENV DOCKLEDGER_HOST=0.0.0.0
ENV DOCKLEDGER_PORT=8080
ENV PYTHONUNBUFFERED=1

RUN mkdir -p /data
EXPOSE 8080

CMD ["python3", "-m", "dockledger", "serve", "--host", "0.0.0.0", "--port", "8080"]
