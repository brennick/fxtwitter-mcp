FROM python:3.13-slim

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir . \
    && useradd --uid 1000 --no-create-home app \
    && install --directory --owner app --mode 700 /data

USER app
ENV PYTHONUNBUFFERED=1 HOST=0.0.0.0 PORT=8000 STATE_FILE=/data/oauth.json
EXPOSE 8000
CMD ["fxtwitter-mcp"]
