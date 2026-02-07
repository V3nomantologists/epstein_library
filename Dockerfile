FROM python:3.11-slim

WORKDIR /app

# Ensure this image always runs CPU-only, even on GPU hosts
ENV CUDA_VISIBLE_DEVICES="" \
	PYTHONPATH=/app \
	PYTHONUNBUFFERED=1

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . /app
