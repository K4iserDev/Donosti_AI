FROM python:3.11-slim

WORKDIR /app

RUN pip install --no-cache-dir requests pandas pymongo python-dotenv

COPY collector/ /app/collector/

ENV PYTHONUNBUFFERED=1

CMD ["python", "-u", "-m", "collector.collector"]
