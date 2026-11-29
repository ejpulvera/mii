FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN pip install --no-cache-dir uv
COPY pyproject.toml ./
COPY src ./src
RUN uv pip install --system --no-cache ".[web]"
RUN useradd --create-home mii
USER mii
EXPOSE 8080
CMD ["python", "-m", "mii.web"]
