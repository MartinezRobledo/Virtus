FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

RUN groupadd --gid 10001 virtus \
    && useradd --uid 10001 --gid virtus --no-create-home virtus \
    && install -d -m 0700 -o virtus -g virtus /var/lib/virtus

COPY virtus/ ./virtus/
RUN chmod -R a+rX virtus

USER virtus
CMD ["python", "-m", "virtus.web"]
