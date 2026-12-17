FROM python:3.11-slim
WORKDIR /app
RUN pip install --no-cache-dir pandas numpy pyarrow pymongo pyyaml
COPY etl/ etl/
COPY config/ config/
CMD ["python", "-u", "-m", "etl.pipeline"]
