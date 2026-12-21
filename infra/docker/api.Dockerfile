# OWNER: M1. One image for api, consumers, worker and beat.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends build-essential libgeos-dev libproj-dev libexpat1 \
      fonts-noto-core curl postgresql-client && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir uv
# The venv lives outside /workspace: compose bind-mounts the checkout over /workspace, which would hide it.
ENV UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /workspace
COPY . .
RUN uv sync --all-packages --frozen || uv sync --all-packages
# Face detector for the photo privacy pipeline (OpenCV Zoo, Apache-2.0) [VERIFY checksum on update]
RUN mkdir -p infra/models && curl -fsSL -o infra/models/face_detection_yunet_2023mar.onnx \
      https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx \
      || echo "YuNet download failed: Haar cascade fallback will be used"
ENV PATH="/opt/venv/bin:$PATH" PYTHONPATH="/workspace/services/api" PYTHONUNBUFFERED=1
WORKDIR /workspace/services/api
HEALTHCHECK --interval=10s --timeout=3s --retries=10 CMD curl -fsS http://localhost:8000/healthz || exit 1
