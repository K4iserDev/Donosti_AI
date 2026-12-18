
FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY collector/ /app/

RUN mkdir -p /app/data/bronze_raw

ENV PYTHONUNBUFFERED=1

CMD ["python", "-u", "collector.py"]
