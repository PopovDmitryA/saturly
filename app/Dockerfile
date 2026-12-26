# Образ веб-приложения saturly.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY pyproject.toml ./
# Ставим зависимости отдельным слоем, чтобы правка кода не пересобирала их.
RUN pip install --no-cache-dir \
    "fastapi>=0.115" "uvicorn[standard]>=0.32" "jinja2>=3.1" \
    "sqlalchemy[asyncio]>=2.0.36" "asyncpg>=0.30" "psycopg[binary]>=3.2" \
    "alembic>=1.14" "pydantic>=2.9" "pydantic-settings>=2.6" \
    "itsdangerous>=2.2" "httpx>=0.27" "authlib>=1.3" "redis>=5.2" \
    "python-multipart>=0.0.12" "orjson>=3.10"

COPY saturly ./saturly
COPY migrations ./migrations
COPY manage.py ./

EXPOSE 8000
CMD ["uvicorn", "saturly.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
