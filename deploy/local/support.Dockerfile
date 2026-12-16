# The images that are not our code, each with what it would otherwise fetch from the internet when it starts.
ARG NEO4J=neo4j:5.26.32
ARG CLAMAV=clamav/clamav:1.5.4
ARG WHISPER=loupe-whisper:cpu

FROM ${NEO4J} AS neo4j
RUN cp /var/lib/neo4j/labs/apoc-*-core.jar /var/lib/neo4j/plugins/

# Virus definitions as of the build, with their dates in /definitions.txt. They age: a later install file carries newer.
FROM ${CLAMAV} AS clamav
RUN mkdir -p /run/clamav && chown clamav:clamav /run/clamav && freshclam --stdout --foreground \
    && for f in /var/lib/clamav/*.c?d; do echo "$(basename $f): $(sigtool --info $f | grep -E 'Build time|Version' | tr '\n' ' ')"; done \
       > /definitions.txt && cat /definitions.txt
# The image declares /var/lib/clamav a volume, so what is written there above would be lost: keep it beside.
RUN cp -a /var/lib/clamav /definitions && sed -i 's|^#*DatabaseDirectory .*|DatabaseDirectory /definitions|' /etc/clamav/clamd.conf \
    && (grep -q '^DatabaseDirectory' /etc/clamav/clamd.conf || echo 'DatabaseDirectory /definitions' >> /etc/clamav/clamd.conf)

# whisper.cpp (triage/models/whisper) with its model file inside, so the speech server needs nothing beside it.
FROM ${WHISPER} AS whisper
ARG MODEL=ggml-small
COPY --from=models ${MODEL}.bin /models/${MODEL}.bin
ENV WHISPER_MODEL=/models/${MODEL}.bin
# Tells speech from music and silence; without it both come back as invented words.
COPY --from=models ggml-silero-v6.2.0.bin /models/ggml-silero-v6.2.0.bin
ENV WHISPER_ARGS="--vad-model /models/ggml-silero-v6.2.0.bin"
