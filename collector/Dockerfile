FROM python:3.11-slim
WORKDIR /app
RUN pip install --no-cache-dir requests pandas pymongo
COPY collector.py .
CMD ["python", "-u", "collector.py"]
