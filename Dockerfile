# qtless on a CUDA 13 GPU: the environment comes from uv.lock, runs as a non-root user,
# and keeps the experiment store in the /data volume.
#   docker build -t qtless --build-arg GIT_COMMIT=$(git rev-parse HEAD) \
#     --build-arg GIT_DIRTY=$(git status --porcelain --untracked-files=no | grep -q . && echo 1 || echo 0) .
#   docker run --rm --gpus all qtless qtless-doctor
#   docker run --rm --gpus all qtless python -m pytest -q tests          # the test suite
#   docker run -d --gpus all -p 127.0.0.1:8000:8000 -v qtless-data:/data qtless   # the web app, this host only
# Without a GPU, build Dockerfile.cpu instead.
FROM nvidia/cuda:13.0.2-runtime-ubuntu24.04

COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /usr/local/bin/uv
# CuPy compiles its kernels at run time (NVRTC), which needs the CUDA headers: the runtime image
# has the libraries only, so add the header packages rather than the 4 GB devel image.
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 ca-certificates \
    cuda-cudart-dev-13-0 cuda-crt-13-0 \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 10001 qtless \
 && mkdir -p /app /data && chown qtless:qtless /app /data

USER qtless
WORKDIR /app
ENV UV_PYTHON=/usr/bin/python3 UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 \
    UV_CACHE_DIR=/tmp/uv-cache VIRTUAL_ENV=/app/.venv PATH=/app/.venv/bin:$PATH \
    QTLESS_HOME=/data QTLESS_CIRCUIT_ROOT=/data

# dependencies first, so a source change does not reinstall them
COPY --chown=qtless:qtless pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --extra gpu --extra mcp --extra ai --extra test && rm -rf /tmp/uv-cache
COPY --chown=qtless:qtless qtless ./qtless
COPY --chown=qtless:qtless tests ./tests
COPY --chown=qtless:qtless README.md LICENSE ./
# editable: uv.lock stays next to the package, so runs record its hash (provenance.py)
RUN uv sync --frozen --extra gpu --extra mcp --extra ai --extra test && rm -rf /tmp/uv-cache
ARG GIT_COMMIT=""
ARG GIT_DIRTY=""
ENV QTLESS_GIT_COMMIT=$GIT_COMMIT QTLESS_GIT_DIRTY=$GIT_DIRTY

VOLUME /data
EXPOSE 8000
CMD ["qtless-server", "--host", "0.0.0.0", "--port", "8000"]
