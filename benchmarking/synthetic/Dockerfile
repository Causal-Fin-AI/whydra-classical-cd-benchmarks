# Build context: benchmarking/synthetic. Private sources are fetched before this build.
FROM ghcr.io/astral-sh/uv:0.12.1@sha256:cf4eedcaa81655197f625739489effcbe71b61ceb1506f332c3facae5deceded AS uv
FROM rocker/r-ver:4.5.2@sha256:fd4ccdd3a4a6f7ef805e2daeee2a0fe3bf126bc231f36351223baecf5a595a4c AS base
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/python UV_CACHE_DIR=/tmp/uv-cache \
    UV_PYTHON_PREFERENCE=only-managed R_LIBS_USER=/opt/rlib \
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
    NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 BLIS_NUM_THREADS=1 \
    ANDREY_BACKEND=numpy PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    MPLCONFIGDIR=/tmp/matplotlib XDG_CACHE_HOME=/tmp/cache HOME=/tmp/home
# Snapshot metadata remains signature-checked; only its expiry date is ignored.
RUN rm -f /etc/apt/sources.list.d/*.sources /etc/apt/sources.list.d/*.list && \
    printf '%s\n' \
      'deb [check-valid-until=no] https://snapshot.ubuntu.com/ubuntu/20261106T000000Z noble main universe' \
      'deb [check-valid-until=no] https://snapshot.ubuntu.com/ubuntu/20261106T000000Z noble-updates main universe' \
      'deb [check-valid-until=no] https://snapshot.ubuntu.com/ubuntu/20261106T000000Z noble-security main universe' \
      > /etc/apt/sources.list && \
    apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends \
      openjdk-21-jre-headless libglpk-dev libxml2-dev libcurl4-openssl-dev \
      libssl-dev libblas-dev liblapack-dev libgmp-dev cmake build-essential gfortran ca-certificates && \
    rm -rf /var/lib/apt/lists/*
# Reduced build for the in-house CPU study. Use --target whydra.
FROM base AS whydra-build
WORKDIR /opt/benchmark
COPY env /opt/benchmark/env
COPY vendor /opt/assets
RUN uv python install 3.12.12 && \
    uv run --no-project --python 3.12.12 env/prepare.py --output /opt/assets --check && \
    uv run --no-project --python 3.12.12 env/install.py \
      --assets /opt/assets --prefix /opt/venvs --only core whydra && \
    /opt/venvs/core/bin/python env/doctor.py --prefix /opt/venvs --only core whydra \
      --output /opt/benchmark/env/runtime-validation.json && \
    dpkg-query -W > /opt/benchmark/env/system-packages.txt && \
    rm -rf /opt/assets /tmp/uv-cache

FROM base AS whydra
WORKDIR /opt/benchmark
COPY --from=whydra-build /opt/python /opt/python
COPY --from=whydra-build /opt/venvs /opt/venvs
COPY --from=whydra-build /opt/benchmark/env /opt/benchmark/env
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin benchmark
COPY *.py /opt/benchmark/
COPY adapters /opt/benchmark/adapters
COPY configs /opt/benchmark/configs
COPY cloud /opt/benchmark/cloud
COPY tests /opt/benchmark/tests
USER 10001:10001
ENTRYPOINT ["/opt/venvs/core/bin/python", "/opt/benchmark/isolated.py"]

FROM base AS build
WORKDIR /opt/benchmark
COPY env /opt/benchmark/env
COPY vendor /opt/assets
RUN uv python install 3.12.12 && \
    uv run --no-project --python 3.12.12 env/prepare.py --output /opt/assets --check && \
    uv run --no-project --python 3.12.12 env/install.py \
      --assets /opt/assets --prefix /opt/venvs --r-library /opt/rlib && \
    /opt/venvs/core/bin/python env/doctor.py --prefix /opt/venvs --r-library /opt/rlib \
      --output /opt/benchmark/env/runtime-validation.json && \
    dpkg-query -W > /opt/benchmark/env/system-packages.txt && \
    rm -rf /opt/assets /tmp/uv-cache
FROM base AS full
WORKDIR /opt/benchmark
COPY --from=build /opt/python /opt/python
COPY --from=build /opt/venvs /opt/venvs
COPY --from=build /opt/rlib /opt/rlib
COPY --from=build /opt/benchmark/env /opt/benchmark/env
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin benchmark
COPY *.py /opt/benchmark/
COPY adapters /opt/benchmark/adapters
COPY configs /opt/benchmark/configs
COPY cloud /opt/benchmark/cloud
COPY tests /opt/benchmark/tests
USER 10001:10001
ENTRYPOINT ["/opt/venvs/core/bin/python", "/opt/benchmark/isolated.py"]
