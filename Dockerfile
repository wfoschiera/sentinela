# syntax=docker/dockerfile:1
# SentinelaBot. Secrets and the Earth Engine login are mounted at run time (compose.yaml), never copied into the image.
#
# Three stages, so each layer changes only when its own input does:
#   deps    the third-party packages      → rebuilt only when pyproject.toml or uv.lock change
#   wheel   this project, built as a wheel → rebuilt when src/ changes
#   final   plain Python + the two above   → no uv, no compilers, no package cache
# The uv cache lives in a BuildKit cache mount: it speeds up rebuilds and never lands in a layer.

ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.11.7-python3.13-trixie-slim
ARG PYTHON_IMAGE=python:3.13-slim-trixie

FROM ${UV_IMAGE} AS deps
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0 \
    UV_NO_DEV=1
WORKDIR /app
# Removed after the install because nothing imports them at run time:
# - the libraries' own test suites (~100 MB: pandas, numpy, scipy, matplotlib, ...)
# - googleapiclient's offline definitions of 500+ Google APIs (~110 MB): Earth Engine always fetches its own
#   from the server (ee/_cloud_api_utils.py calls discovery.build with static_discovery=False)
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-install-project \
    && find .venv/lib -depth -type d -name tests -exec rm -rf {} + \
    && rm -rf .venv/lib/python3.13/site-packages/googleapiclient/discovery_cache/documents

FROM ${UV_IMAGE} AS wheel
WORKDIR /src
COPY pyproject.toml uv.lock LICENSE ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv build --wheel --out-dir /dist

FROM ${PYTHON_IMAGE}
# Same uid as a typical desktop user, so the read-only mounts of .env and the EE credentials are readable
RUN useradd --create-home --uid 1000 sentinela \
    && mkdir -p /app/.sentinela \
    && chown sentinela /app/.sentinela
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    SENTINELA_ESTADO=/app/.sentinela

COPY --from=deps /app/.venv /app/.venv
COPY data ./data
# uv is borrowed from the deps stage just for this step; it is not left in the image
RUN --mount=type=bind,from=deps,source=/usr/local/bin/uv,target=/usr/local/bin/uv \
    --mount=type=bind,from=wheel,source=/dist,target=/dist \
    uv pip install --python /app/.venv/bin/python --no-deps --no-cache --compile-bytecode /dist/*.whl

USER sentinela
# Installed as a wheel, the code finds .env and data/ through the working directory (/app), see config.py
CMD ["sentinela", "bot"]
