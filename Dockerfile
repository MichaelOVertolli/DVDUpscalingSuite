# syntax=docker/dockerfile:1
# dvdup runtime image (plan dvd-pipeline_3f9c2e71, Design -> Containers, D5, D12).
#
# Build (online):  docker build -t dvdup:dev .
# Run:             scripts/dvdup.sh <command> ...   (docker run --rm --network none ...)
#
# Ubuntu 26.04 + apt media tools + the pip-only VapourSynth stack (requirements/vapoursynth.txt,
# hash-pinned). No source builds. Base images are pinned by digest; the image is rebuilt
# deliberately, never on a schedule.
ARG UBUNTU=ubuntu:26.04@sha256:6a06111c3b0a8600feadb270aec771dc239bf407b25625f93f44ab00e11f4d3c
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.1@sha256:4a1f3666816dafadd20ceb71eac9a7d56d7ef30279f7d64048519ab901ada336

FROM ${UV_IMAGE} AS uv

# ---------- libdvdcss: built by Ubuntu's libdvd-pkg (multiverse) ----------
# libdvd-pkg 1.5.0-1-1 downloads libdvdcss_1.5.0.orig.tar.bz2 from videolan at configure time and
# checks it against /usr/share/libdvd-pkg/libdvdcss_1.5.0.orig.tar.bz2.sha256, shipped inside the
# signed .deb: f204a9d8ac8a8414095d556373e5af9b95bb7cc72bf1467d936a48c961e8c474 (recorded
# 2026-11-03). Its postinst postpones the build while the dpkg lock is held, so the build runs in
# a second RUN via dpkg-reconfigure. This stage only produces the libdvdcss2 .deb; the build
# toolchain it pulls in (build-essential, debhelper, meson) never reaches the runtime image.
FROM ${UBUNTU} AS dvdcss
ENV DEBIAN_FRONTEND=noninteractive
RUN echo "libdvd-pkg libdvd-pkg/build boolean true" | debconf-set-selections \
 && echo "libdvd-pkg libdvd-pkg/post-invoke_hook-install boolean true" | debconf-set-selections \
 && apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates libdvd-pkg
RUN dpkg-reconfigure -f noninteractive libdvd-pkg \
 && sha256sum --check --strict /usr/share/libdvd-pkg/libdvdcss_1.5.0.orig.tar.bz2.sha256 \
 && ls /usr/src/libdvd-pkg/libdvdcss2_1.5.0-*_amd64.deb

# ---------- Python venv: dvdup + the VapourSynth stack ----------
FROM ${UBUNTU} AS venv
COPY --from=uv /uv /uvx /usr/local/bin/
ENV UV_PYTHON_INSTALL_DIR=/opt/python \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_PREFERENCE=only-managed
WORKDIR /build
COPY .python-version pyproject.toml uv.lock README.md LICENSE ./
RUN uv python install
# Dependencies first (cached layer), then the project itself, installed non-editable so the venv
# does not point back into /build. The last sync is --inexact: a plain `uv sync` is exact and
# would uninstall the VapourSynth stack, which is deliberately not in uv.lock (D12).
RUN uv sync --frozen --no-dev --no-install-project
COPY requirements/vapoursynth.txt requirements/vapoursynth.txt
RUN uv pip install --python /opt/venv/bin/python --require-hashes -r requirements/vapoursynth.txt
COPY src/ src/
RUN uv sync --frozen --no-dev --no-editable --inexact

# ---------- runtime ----------
FROM ${UBUNTU}
ENV DEBIAN_FRONTEND=noninteractive
COPY --from=dvdcss /usr/src/libdvd-pkg/libdvdcss2_1.5.0-*_amd64.deb /tmp/
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ffmpeg x265 mkvtoolnix mediainfo lsdvd dvdbackup gddrescue \
      libdvdread8t64 libdvdnav4 /tmp/libdvdcss2_1.5.0-*_amd64.deb \
 && rm -rf /var/lib/apt/lists/* /tmp/*.deb

COPY --from=venv /opt/python /opt/python
COPY --from=venv /opt/venv /opt/venv
# LANG: without a UTF-8 locale mkvmerge truncates its output after the first line (verified with
# `mkvmerge --help`: 1 line vs 347 under C.UTF-8) and non-ASCII track names are at risk.
ENV LANG=C.UTF-8 \
    VIRTUAL_ENV=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    DVDUP_WORK=/work \
    DVDUP_OUT=/out \
    DVDUP_VS_PYTHON=/opt/venv/bin/python
# vspipe from the vapoursynth wheel needs its config written once (it fails with a verified
# error message otherwise).
RUN vapoursynth config

VOLUME ["/work", "/out"]
WORKDIR /work
ENTRYPOINT ["dvdup"]
