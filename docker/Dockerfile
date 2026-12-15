# syntax=docker/dockerfile:1
# =============================================================================
# Vega-4D runtime image: Geant4 11.2.2 + vega4d_sim + the vega4d Python package
#
# Build (the build context MUST be the repository root):
#
#   bash scripts/fetch_g4data.sh      # once: datasets -> docker/g4data/ (~2.5 GB)
#   docker build --platform linux/arm64 -f docker/Dockerfile -t vega4d:latest .
#
# WARNING: the `g4build` stage compiles Geant4 from source (~10-60 min
# depending on cores); the physics datasets (list + MD5s in
# docker/g4datasets.txt) are copied from docker/g4data/, NOT downloaded
# during the build. Final image ~6-8 GB (datasets dominate). See docker/README.md.
#
# Expected repository layout (per CONTRACTS.md):
#   pyproject.toml  README.md  CONTRACTS.md  src/  configs/  schemas/  tests/
#   sim/            (CMake project producing the `vega4d_sim` binary)
# =============================================================================

ARG GEANT4_VERSION=11.2.2

# -----------------------------------------------------------------------------
# Stage 1: g4build — compile Geant4 + install physics datasets to /opt/geant4
# -----------------------------------------------------------------------------
FROM ubuntu:22.04 AS g4build
ARG GEANT4_VERSION
ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        cmake \
        ninja-build \
        libexpat1-dev \
        zlib1g-dev \
        ca-certificates \
        wget \
        python3 \
    && rm -rf /var/lib/apt/lists/*
# NOTE: libxerces-c-dev would only be required for GEANT4_USE_GDML=ON. Vega-4D
# builds with GDML OFF (geometry comes from scene JSON, CONTRACTS.md §3), so it
# is deliberately not installed.

WORKDIR /tmp/geant4
# Primary source: CERN GitLab tag archive. Fallback: GitHub mirror. The two
# tarballs unpack to differently named top-level directories
# (geant4-v11.2.2 vs geant4-11.2.2), so extract with --strip-components=1.
RUN set -eux; \
    ( wget --tries=3 --timeout=60 -q -O geant4-src.tar.gz \
        "https://gitlab.cern.ch/geant4/geant4/-/archive/v${GEANT4_VERSION}/geant4-v${GEANT4_VERSION}.tar.gz" \
      || wget --tries=3 --timeout=60 -q -O geant4-src.tar.gz \
        "https://github.com/Geant4/geant4/archive/refs/tags/v${GEANT4_VERSION}.tar.gz" ); \
    mkdir -p source; \
    tar -xzf geant4-src.tar.gz -C source --strip-components=1; \
    rm -f geant4-src.tar.gz

# Physics datasets come from the build context (docker/g4data/, fetched on the
# HOST by scripts/fetch_g4data.sh with resume + MD5 verification). Downloading
# inside the build — via GEANT4_INSTALL_DATA=ON or wget — proved slow and flaky
# (two aborted builds); copying makes the build reproducible and offline-able.
# Each tarball is MD5-verified again here and extracted straight into the
# install-time data directory that geant4.sh points the G4*DATA variables at.
ARG G4DATADIR=/opt/geant4/share/Geant4/data
COPY docker/g4datasets.txt /tmp/g4datasets.txt
COPY docker/g4data/ /tmp/g4data/
RUN set -eux; \
    mkdir -p "${G4DATADIR}"; \
    grep -v '^#' /tmp/g4datasets.txt | grep -v '^[[:space:]]*$' | \
    while read -r file md5; do \
        test -f "/tmp/g4data/${file}" || { \
            echo "ERROR: docker/g4data/${file} missing — run 'bash scripts/fetch_g4data.sh' before docker build" >&2; exit 1; }; \
        echo "${md5}  /tmp/g4data/${file}" | md5sum -c -; \
        tar -xzf "/tmp/g4data/${file}" -C "${G4DATADIR}"; \
    done; \
    rm -rf /tmp/g4data; \
    ls -1 "${G4DATADIR}"

RUN set -eux; \
    cmake -S source -B build -G Ninja \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_INSTALL_PREFIX=/opt/geant4 \
        -DGEANT4_INSTALL_DATA=OFF \
        -DGEANT4_INSTALL_DATADIR="${G4DATADIR}" \
        -DGEANT4_USE_GDML=OFF \
        -DGEANT4_BUILD_MULTITHREADED=ON \
        -DGEANT4_USE_QT=OFF \
        -DGEANT4_USE_OPENGL_X11=OFF; \
    cmake --build build -j "$(nproc)"; \
    cmake --install build; \
    rm -rf build source

# -----------------------------------------------------------------------------
# Stage 2: appbuild — compile the Vega-4D Geant4 application (sim/ → vega4d_sim)
# -----------------------------------------------------------------------------
FROM ubuntu:22.04 AS appbuild
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        cmake \
        ninja-build \
        libexpat1-dev \
        zlib1g-dev \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY --from=g4build /opt/geant4 /opt/geant4

WORKDIR /build
COPY sim/ sim/
# CMAKE_PREFIX_PATH lets find_package(Geant4) locate the install regardless of
# the exact Geant4Config.cmake layout; sourcing geant4.sh is not needed to
# compile. The binary is located with `find` so sim/CMakeLists.txt does not
# need an install() rule.
RUN set -eux; \
    cmake -S sim -B build -G Ninja \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_PREFIX_PATH=/opt/geant4; \
    cmake --build build -j "$(nproc)"; \
    VEGA4D_BIN="$(find build -type f -name vega4d_sim | head -n 1)"; \
    test -n "${VEGA4D_BIN}" || { echo "ERROR: sim/ build did not produce a 'vega4d_sim' binary" >&2; exit 1; }; \
    install -m 0755 "${VEGA4D_BIN}" /usr/local/bin/vega4d_sim

# -----------------------------------------------------------------------------
# Stage 3: runtime — slim image: Geant4 libs + data, vega4d_sim, Python package
# -----------------------------------------------------------------------------
FROM ubuntu:22.04 AS runtime
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 \
        python3-pip \
        zlib1g \
        libexpat1 \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Geant4 runtime pieces only: shared libraries, physics datasets (share/), and
# the environment scripts (bin/geant4.sh exports every G4*DATA variable).
# Headers (include/) are intentionally not copied.
COPY --from=g4build /opt/geant4/lib   /opt/geant4/lib
COPY --from=g4build /opt/geant4/share /opt/geant4/share
COPY --from=g4build /opt/geant4/bin   /opt/geant4/bin
COPY --from=appbuild /usr/local/bin/vega4d_sim /usr/local/bin/vega4d_sim

ENV LD_LIBRARY_PATH=/opt/geant4/lib
# The G4*DATA environment variables are set at container start by sourcing
# /opt/geant4/bin/geant4.sh inside docker/entrypoint.sh — their exact paths
# depend on dataset versions, so they are not hardcoded here.

# Python package (CLIs: vega4d-genscenes / vega4d-simulate / vega4d-featurize).
# boto3 is added for the S3-backed `batch`/`single` entrypoint modes (AWS Batch).
WORKDIR /app
COPY pyproject.toml README.md CONTRACTS.md ./
COPY src ./src
COPY configs ./configs
COPY schemas ./schemas
COPY tests ./tests
RUN python3 -m pip install --no-cache-dir --upgrade pip \
    && python3 -m pip install --no-cache-dir ".[dev]" boto3

COPY docker/entrypoint.sh /usr/local/bin/vega4d-entrypoint
COPY docker/s3util.py     /usr/local/bin/vega4d-s3util
RUN chmod 0755 /usr/local/bin/vega4d-entrypoint /usr/local/bin/vega4d-s3util

# /work is the conventional mount point for host data volumes.
WORKDIR /work
ENTRYPOINT ["/usr/local/bin/vega4d-entrypoint"]
CMD ["help"]
