# whisper.cpp server. BACKEND=cpu (our server) or vulkan (the Radeon cards).
# Model files are mounted at /models; none is baked in.
FROM ubuntu:24.04 AS build
ARG BACKEND=cpu
ARG WHISPER_VERSION=v1.9.6
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates build-essential cmake \
    && if [ "$BACKEND" = vulkan ]; then apt-get install -y --no-install-recommends libvulkan-dev glslc spirv-headers; fi
RUN git clone --depth 1 --branch "$WHISPER_VERSION" https://github.com/ggml-org/whisper.cpp /src
# GGML_NATIVE is off, so an image built on one machine runs on another. The CPU image chooses
# among CPU variants at start; the Vulkan image has one for any processor with AVX2, as the card does the work.
RUN cmake -S /src -B /src/build -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=ON -DGGML_NATIVE=OFF \
      -DGGML_BACKEND_DL=ON -DWHISPER_BUILD_TESTS=OFF \
      $( [ "$BACKEND" = vulkan ] && echo -DGGML_VULKAN=1 || echo -DGGML_CPU_ALL_VARIANTS=ON ) \
    && cmake --build /src/build -j 3 --target whisper-server whisper-cli \
    && mkdir -p /out && cp -a /src/build/bin/whisper-server /src/build/bin/whisper-cli /out/ \
    && find /src/build -name '*.so*' -exec cp -a {} /out/ \;

FROM ubuntu:24.04
ARG BACKEND=cpu
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 libstdc++6 ffmpeg curl \
    && if [ "$BACKEND" = vulkan ]; then apt-get install -y --no-install-recommends libvulkan1 mesa-vulkan-drivers; fi \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /out /opt/whisper
ENV LD_LIBRARY_PATH=/opt/whisper WHISPER_MODEL=/models/ggml-base.bin WHISPER_THREADS=3
WORKDIR /opt/whisper
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s CMD curl -fsS http://127.0.0.1:8080/ >/dev/null || exit 1
CMD ["sh", "-c", "exec ./whisper-server --host 0.0.0.0 --port 8080 -m \"$WHISPER_MODEL\" -t \"$WHISPER_THREADS\" --convert --tmp-dir /tmp ${WHISPER_ARGS:-}"]
