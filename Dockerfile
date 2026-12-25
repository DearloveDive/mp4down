FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY server.py index.html ./
RUN useradd --create-home app
USER app
ENV PYTHONUNBUFFERED=1
CMD ["python", "server.py"]
