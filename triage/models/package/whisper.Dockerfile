# The speech server with its model and voice detection files inside.
#   docker build -f triage/models/package/whisper.Dockerfile --build-arg BASE=loupe-whisper:vulkan --build-arg LOCK=whisper.lock \
#     --build-arg MODEL=ggml-large-v3-turbo.bin --build-context files=<folder with the files> -t loupe-whisper:vulkan-full triage/models/package
ARG BASE=loupe-whisper:cpu
FROM ${BASE}
ARG LOCK=whisper-cpu.lock
ARG MODEL=ggml-small.bin
COPY --from=files ${MODEL} ggml-silero-v6.2.0.bin /models/
COPY ${LOCK} /models/files.lock
RUN cd /models && grep -vE '^(#|$)' files.lock | awk '{print $1"  "$2}' | sha256sum --quiet -c - && chmod -R a+rX,a-w /models
ENV WHISPER_MODEL=/models/${MODEL} WHISPER_ARGS="--vad-model /models/ggml-silero-v6.2.0.bin"
