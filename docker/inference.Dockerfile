FROM python:3.15-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir uv
COPY pyproject.toml ./
COPY src ./src
COPY research/mii_core.py research/mii_fm.py research/mii_v4.py ./research/
ENV MII_RESEARCH_DIR=/app/research
# CPU-only PyTorch first (about 200 MB instead of several GB of CUDA libraries), then the rest
RUN uv pip install --system --no-cache torch==2.15.0 torchvision==0.29.2 --index-url https://download.pytorch.org/whl/cpu
RUN uv pip install --system --no-cache ".[inference]"
RUN useradd --create-home mii
USER mii
EXPOSE 8001
# The model bundle is NOT baked in: set MII_MODEL_VERSION + MII_STORAGE_CONNECTION (Azure) or mount it and set MII_BUNDLE_DIR.
CMD ["uvicorn", "mii.inference.api:app", "--host", "0.0.0.0", "--port", "8001"]
