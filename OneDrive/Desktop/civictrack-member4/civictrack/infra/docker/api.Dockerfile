FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends build-essential libgeos-dev libproj-dev && rm -rf /var/lib/apt/lists/*
RUN pip install uv
WORKDIR /workspace
COPY . .
RUN uv sync --all-packages --frozen || uv sync --all-packages
ENV PATH="/workspace/.venv/bin:$PATH" PYTHONPATH="/workspace/services/api"
WORKDIR /workspace/services/api
