FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Создаём непривилегированного пользователя для запуска шлюза
RUN useradd --create-home --shell /bin/bash gatekeeper

COPY pyproject.toml README.md ./
COPY src ./src
COPY target_backend_example ./target_backend_example
COPY prompts ./prompts

RUN pip install --no-cache-dir . && chown -R gatekeeper:gatekeeper /app

USER gatekeeper

EXPOSE 8000

# Централизованный запуск по HTTP/SSE — секреты GitHub/GitLab живут только в этом контейнере
CMD ["mcp-entity-gatekeeper", "--transport", "sse", "--host", "0.0.0.0", "--port", "8000"]
