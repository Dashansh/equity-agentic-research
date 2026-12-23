# Base image: a small Debian with Python 3.13 preinstalled.
FROM python:3.13-slim

# PYTHONUNBUFFERED: print logs immediately instead of buffering them (so `docker logs` is live).
# PYTHONDONTWRITEBYTECODE: don't litter the image with .pyc files.
# EQUITY_LOG_STDOUT: the app also writes its JSON logs to stdout (see src/logging_setup.py).
# STREAMLIT_BROWSER_GATHER_USAGE_STATS: don't send usage telemetry to Streamlit.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    EQUITY_LOG_STDOUT=1 \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false

WORKDIR /app

# A dedicated non-root user. UID/GID 10001 must match the Kubernetes securityContext later.
# It needs a home folder: Streamlit writes ~/.streamlit/ at runtime.
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid app --create-home --shell /usr/sbin/nologin app

# Dependencies first: this layer is rebuilt only when requirements.txt changes,
# so editing app code doesn't reinstall every package.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# App code last (changes most often).
COPY . .

# Folders the app writes to, owned by the app user.
RUN mkdir -p /app/data /app/logs && chown -R app:app /app/data /app/logs

USER app

# The git commit this image was built from (CI passes --build-arg APP_VERSION=<sha>); shown in the UI.
ARG APP_VERSION=dev
ENV APP_VERSION=$APP_VERSION

# Data (SQLite DB, transcript cache) and logs live on volumes so they survive container restarts.
VOLUME ["/app/data", "/app/logs"]
EXPOSE 8501

# Docker's own health check (Kubernetes ignores this and uses its probes instead).
# Uses Python because the slim image has no curl.
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8501/_stcore/health', timeout=4).status == 200 else 1)"

# The API key is passed at runtime, never baked in:
#   docker run -e ANTHROPIC_API_KEY -p 8501:8501 equity-research:dev
CMD ["python", "-m", "streamlit", "run", "app.py", "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true"]
