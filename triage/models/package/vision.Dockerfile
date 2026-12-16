# syntax=docker/dockerfile:1
# The picture and sound readers with their model files inside, so nothing is ever fetched on the client's machine.
#   docker build --target libraries -t loupe-vision:cpu-libraries triage/vision
#   docker build -t loupe-vision:cpu triage/vision
#   docker build -f triage/models/package/vision.Dockerfile --build-arg KIND=cpu \
#     --build-context weights=<folder from triage/vision/get-weights.sh> -t loupe-vision:cpu-full triage/vision
# The model files lie under our code: a change of code does not copy 4.8 GB again.
ARG KIND=cpu
FROM loupe-vision:${KIND} AS app
FROM loupe-vision:${KIND}-libraries
COPY --from=weights --chmod=a+rX,a-w / /weights/
COPY --chmod=444 weights.lock /weights/weights.lock
# Every file is the one weights.lock names, and there is no other.
RUN cd /weights && grep -vE '^(#|$)' weights.lock | awk '{print $1"  "$2}' > /tmp/sums && sha256sum --quiet -c /tmp/sums \
 && [ "$(find . -type f ! -name weights.lock | wc -l)" = "$(wc -l < /tmp/sums)" ] && rm /tmp/sums
COPY --from=app /app /app
ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_DATASETS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 DO_NOT_TRACK=1
