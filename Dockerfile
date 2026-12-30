FROM python:3.11-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8 ENABLE_MODEL_CALLS=0

COPY requirements.txt pyproject.toml README.md ./
# The backend image does not host the local model. Keep CUDA/Transformers
# wheels out of this CPU API image. They remain available in the pytorch
# environment and in the dedicated model service.
RUN grep -Ev '^(transformers|accelerate|scipy|scikit-learn)' requirements.txt > /tmp/backend-requirements.txt \
    && pip install --no-cache-dir -r /tmp/backend-requirements.txt
COPY . .
RUN mkdir -p runtime/uploads runtime/documents runtime/model

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"
CMD ["python", "-m", "uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
