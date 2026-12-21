FROM rust:1-bookworm AS native
WORKDIR /src/Mapanare/demos/faro-web
COPY Faro /src/Faro
COPY native ./
RUN cargo build --locked --release && strip target/release/faro-web-ftp

FROM python:3.12-slim-bookworm
WORKDIR /app
RUN pip install --no-cache-dir Flask==3.1.3 gunicorn==27.0.1
COPY --from=native /src/Mapanare/demos/faro-web/target/release/faro-web-ftp /app/faro-web-ftp
COPY gateway/ ./
COPY dist/ dist/
COPY licenses/ licenses/
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 GUNICORN_CMD_ARGS=--no-control-socket
USER 10001:10001
EXPOSE 8080
CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--workers", "1", "--threads", "8", "--worker-class", "gthread", "--timeout", "50", "--worker-tmp-dir", "/tmp", "--forwarded-allow-ips=*", "hosted:create_app()"]
