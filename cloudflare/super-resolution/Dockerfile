FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libatomic1 && rm -rf /var/lib/apt/lists/*
COPY requirements-super-resolution.txt ./
RUN pip install --no-cache-dir -r requirements-super-resolution.txt
COPY benchmark.py server.py super_resolution.py ./
COPY models/ ./models/
ENV PYTHONUNBUFFERED=1
EXPOSE 8080
USER 65534:65534
CMD ["python", "server.py"]
