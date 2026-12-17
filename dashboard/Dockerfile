FROM python:3.11-slim
WORKDIR /app
RUN pip install --no-cache-dir streamlit pandas pymongo requests python-dotenv
COPY dashboard/ dashboard/
COPY evaluacion/ evaluacion/
ENV PYTHONPATH=/app
CMD ["streamlit", "run", "dashboard/app.py", "--server.address=0.0.0.0", "--server.port=8501"]
