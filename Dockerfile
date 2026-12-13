# Streamlit dashboard image. Build one app per image:
#   docker build --build-arg APP_DIR=investment_desk -t investment-desk .
# Runs as non-root; the app directory is selected at build time.
FROM python:3.12-slim AS runtime
ARG APP_DIR=investment_desk
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 APP_DIR=${APP_DIR}
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY shared/ ./shared/
COPY ${APP_DIR}/ ./${APP_DIR}/
RUN useradd --create-home appuser && chown -R appuser:appuser /app
USER appuser
EXPOSE 8501
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8501/_stcore/health')"
CMD ["sh", "-c", "streamlit run ${APP_DIR}/dashboard.py --server.port=8501 --server.address=0.0.0.0"]
