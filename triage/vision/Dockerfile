# The picture and sound readers. Build from this folder.
#   CPU:   docker build -t loupe-vision:cpu .
#   ROCm:  docker build --build-arg BASE=<PyTorch image for ROCm> --build-arg TORCH= -t loupe-vision:rocm .
# The model files are not in the image: they are mounted read only at /weights (get-weights.sh). It needs no network.
# --target libraries gives everything but our code, for an image with the model files inside (triage/models/package).
ARG BASE=python:3.12-slim
FROM ${BASE} AS libraries
ARG TORCH="torch==2.9.1 torchvision==0.24.1"
RUN apt-get update && apt-get install -y --no-install-recommends libglib2.0-0 libgl1 && rm -rf /var/lib/apt/lists/*
RUN if [ -n "$TORCH" ]; then pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu $TORCH; fi
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
ENV PYTHONPATH=/app PYTHONDONTWRITEBYTECODE=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 VISION_WEIGHTS=/weights
EXPOSE 11520
HEALTHCHECK --interval=30s --timeout=10s --start-period=60s CMD python3 -c "import urllib.request as u; u.urlopen('http://127.0.0.1:11520/health', timeout=8)"
CMD ["python3", "-m", "loupe_vision.server"]

# Our code is compiled here, so no layer of the image that is shipped holds its source.
FROM libraries AS compiled
COPY loupe_vision/ /build/loupe_vision/
RUN cd /build && python3 -m compileall -b -q loupe_vision && find loupe_vision -name '*.py' -delete \
 && find loupe_vision -name __pycache__ -prune -exec rm -r {} +

FROM libraries
COPY weights.lock labels.txt ./
COPY NOTICE.md NOTICE.txt
COPY --from=compiled /build/loupe_vision/ loupe_vision/
# The compiled code and every library load on this base. The ROCm base has python3 and no python.
RUN python3 -c "import torch, torchvision, transformers, rapidocr, scipy, loupe_vision.server; print(torch.__version__)"
