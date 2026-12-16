FROM python:3.13-alpine@sha256:9ef1a599f863231c3d91e941389bfdc4a2d6070557243d54df1a4e57015b960e

ARG VERSION=0.1.0
LABEL org.opencontainers.image.title="Vindegis client" \
      org.opencontainers.image.version="${VERSION}"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY pyproject.toml README.md ./
COPY vindegis_client/ ./vindegis_client/
RUN pip install --no-cache-dir --no-deps .

USER nobody

ENTRYPOINT ["vindegis-client"]
