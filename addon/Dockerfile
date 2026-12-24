# Build context is the project root. Compile on an external x86_64 Linux builder.
ARG BASE=python:3.11.14-slim-bookworm@sha256:65a93d69fa75478d554f4ad27c85c1e69fa184956261b4301ebaf6dbb0a3543d
FROM --platform=linux/amd64 ${BASE} AS build
WORKDIR /work
# Debian snapshot pins the native and cross toolchains and their libraries.
RUN rm -f /etc/apt/sources.list.d/debian.sources && \
    echo 'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian/20260301T000000Z/ bookworm main' >/etc/apt/sources.list && \
    echo 'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian-security/20260301T000000Z/ bookworm-security main' >>/etc/apt/sources.list && \
    apt-get update && apt-get install -y --no-install-recommends build-essential crossbuild-essential-arm64 \
      ca-certificates curl git patch pkg-config perl unzip xz-utils file && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir cmake==3.31.6 ninja==1.11.1.4
COPY locks/sdk.env locks/
COPY patches patches
COPY scripts/checkout.sh scripts/
RUN scripts/checkout.sh
ENV SDK=/work/.local/src/giga-edge-sdk
COPY addon/native/assist.cmake /work/assist.cmake
ARG JOBS=3
RUN "$SDK/tools/scripts/build_giga_edge.sh" --target-os linux_aarch64 --preset /work/assist.cmake \
    --llama-cpp-preset cortex-a55 --deps-only --skip-tests --jobs "$JOBS"
COPY addon/native native
RUN cmake -S native -B out -DSDK_ROOT="$SDK" -DGIGA_EDGE_DEPS_BUILD="$SDK/build_linux_aarch64" \
      -DPRESET=/work/assist.cmake -DGIGA_EDGE_STRIP_NODE_DOCS=ON \
      -DCMAKE_BUILD_TYPE=Release -DCMAKE_TOOLCHAIN_FILE="$SDK/tools/cmake/linux_aarch64.toolchain.cmake" \
      -DCMAKE_FIND_ROOT_PATH="$SDK/build_linux_aarch64/install" -DCMAKE_POLICY_VERSION_MINIMUM=3.5 && \
    cmake --build out --parallel "$JOBS" --target gigaedge_worker && \
    aarch64-linux-gnu-strip out/gigaedge_worker && file out/gigaedge_worker | grep -q 'ARM aarch64'
RUN mkdir -p /notices/sdk /notices/dependencies && cd "$SDK" && \
    cp LICENSE NOTICE /notices/sdk && \
    find giga_edge -type f \( -iname 'license*' -o -iname 'copying*' \) -exec cp --parents '{}' /notices/sdk \; && \
    cd build_linux_aarch64/downloads && \
    find . -maxdepth 2 -type f \( -iname 'license*' -o -iname 'copying*' -o -iname 'notice*' -o -iname 'ThirdPartyNotices*' \) \
      -exec cp --parents '{}' /notices/dependencies \;
COPY scripts/models.py scripts/
COPY locks/models.json locks/
RUN python scripts/models.py --dest /models
COPY addon/requirements.txt .
RUN pip install --no-cache-dir --no-compile --no-deps --only-binary=:all: --platform manylinux2014_aarch64 \
      --python-version 3.11 --implementation cp --abi cp311 --target /pylibs -r requirements.txt
FROM ${BASE}
ARG VERSION=0.1.2
LABEL io.hass.type="addon" io.hass.arch="aarch64" io.hass.version="${VERSION}" io.hass.name="Гига Ёж"
ENV PYTHONPATH=/opt/pylibs PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY --from=build /pylibs /opt/pylibs
COPY --from=build /models/core /opt/models/core
COPY --from=build /models/asr /opt/models/asr
COPY --from=build /models/function_calling /opt/models/function_calling
COPY --from=build /models/tts /opt/models/tts
COPY --from=build /models/licenses /opt/models/licenses
COPY --from=build /work/out/gigaedge_worker /opt/bin/
COPY --from=build /notices /opt/licenses
COPY addon/service /opt/service/
EXPOSE 10350
ENTRYPOINT ["python", "/opt/service/server.py"]
