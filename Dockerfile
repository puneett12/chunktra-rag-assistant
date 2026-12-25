# The app's code and its Python packages. No documents, no settings, no models:
# docker-compose.yml shares ./data and keeps the models in a volume.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/models \
    STREAMLIT_SERVER_HEADLESS=true \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false \
    STREAMLIT_BROWSER_SERVER_ADDRESS=localhost

WORKDIR /app

# Packages first: they change rarely, so a code change does not install them again.
# The CPU build of torch, or Linux gets gigabytes of GPU libraries it cannot use.
RUN pip install torch --index-url https://download.pytorch.org/whl/cpu
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app app
COPY ui ui
COPY scripts scripts

# Not an administrator. New volumes take over the owner of these folders.
RUN useradd --uid 1000 --create-home app \
    && mkdir -p /models data/reviews && chown -R app /models data
USER app

EXPOSE 8001 8501
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"]
