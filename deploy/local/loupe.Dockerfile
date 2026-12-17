# The images a client's machine runs. Built here, saved to files, never pushed anywhere (deploy/local/build.sh).
#   backend  the API and its background work      engine  evidence processing and its workers
#   web      the built site behind nginx
# No source, tests, history, documents or keys: deploy/local/ship.py makes the code tree and fails if any is left.
# Base images are pinned by digest: every build starts from the same bytes, and needs no registry once it holds them.
# One Python for both services (3.12, the engine's), so each module is compiled once.
ARG PYTHON=python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
ARG NODE=node:20-slim@sha256:2cf067cfed83d5ea958367df9f966191a942351a2df77d6f0193e162b5febfc0
ARG NGINX=nginx:1.29-alpine@sha256:5616878291a2eed594aee8db4dade5878cf7edcb475e59193904b198d9b830de

FROM ${PYTHON} AS code
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir "cython==3.3.2" "setuptools>=75,<81" "cryptography==50.0.0"
COPY deploy/local/ship.py deploy/local/native.txt /build/
COPY . /src
# "values.json" holds the licence's public values only. LICENCE=off makes an image for our own tests; never shipped.
ARG LICENCE=on
ARG NATIVE_JOBS=2
RUN --mount=type=secret,id=licence_values --mount=type=cache,target=/kept \
    if [ "$LICENCE" = on ]; then set -- --licence-values /run/secrets/licence_values; else set -- --no-licence; fi; \
    python -B /build/ship.py --repo /src --out /out --native /build/native.txt --kept /kept --jobs "$NATIVE_JOBS" "$@"
# The signed list of shipped files is made with the release key, which exists only while this line runs.
RUN --mount=type=secret,id=licence_values --mount=type=secret,id=release_key \
    if [ "$LICENCE" = on ]; then python -B /src/licence/tools/harden.py seal --package /out/backend/loupe_licence \
      --values /run/secrets/licence_values --key /run/secrets/release_key --file $(cat /licence-callers.txt); \
      python -B /src/licence/tools/harden.py verify --package /out/backend/loupe_licence; fi

# The code tree alone, to look at or to mount over an image while working on it: --target tree --output DIR
FROM scratch AS tree
COPY --from=code /out /

# What both services need from Debian. No compiler, no git, no package lists.
FROM ${PYTHON} AS system
RUN apt-get update && apt-get upgrade -y --no-install-recommends && apt-get install -y --no-install-recommends \
      ffmpeg tesseract-ocr tesseract-ocr-eng tesseract-ocr-osd tesseract-ocr-spa \
    && rm -rf /var/lib/apt/lists/* /usr/share/doc /usr/share/man
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    ANONYMIZED_TELEMETRY=False DO_NOT_TRACK=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 \
    LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false OTEL_SDK_DISABLED=true

FROM ${PYTHON} AS backend-packages
COPY backend/requirements.txt /tmp/requirements.txt
# Speech runs in whisper.cpp, so openai-whisper (and the CUDA torch it brings) is left out; torch for processors only.
RUN grep -v '^openai-whisper' /tmp/requirements.txt > /tmp/r.txt && echo 'torch==2.11.0+cpu' >> /tmp/r.txt \
    && pip install --no-cache-dir --no-compile --prefix /packages --extra-index-url https://download.pytorch.org/whl/cpu \
         -r /tmp/r.txt \
    && find /packages -type d \( -name tests -o -name test -o -name __pycache__ \) -prune -exec rm -rf {} + \
    && rm -f /packages/lib/python3*/site-packages/ecdsa/test_*.py

FROM system AS backend
# Office viewing copies (LibreOffice), report PDFs (Pango), signed time stamps (OpenSSL).
RUN apt-get update && apt-get install -y --no-install-recommends libreoffice-writer-nogui libreoffice-calc-nogui \
      libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-dejavu-core fonts-liberation openssl \
    && rm -rf /var/lib/apt/lists/* /usr/share/doc /usr/share/man
COPY --from=backend-packages /packages /usr/local
COPY --from=code /out /srv/loupe
ARG LOUPE_SHA=unknown
ENV LOUPE_APP_SHA=${LOUPE_SHA} HOME=/var/lib/loupe/home
WORKDIR /srv/loupe/backend
EXPOSE 8002
HEALTHCHECK --interval=30s --timeout=20s --start-period=300s --retries=10 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8002/api/health', timeout=15)"]
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8002"]

FROM ${PYTHON} AS engine-packages
RUN apt-get update && apt-get install -y --no-install-recommends build-essential git && rm -rf /var/lib/apt/lists/*
COPY evidence-engine/pyproject.toml /tmp/engine/pyproject.toml
# The dependencies alone: the project itself is the compiled code, not an installed package.
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('/tmp/engine/pyproject.toml','rb'))['project']['dependencies']))" \
      > /tmp/r.txt && pip install --no-cache-dir --no-compile --prefix /packages -r /tmp/r.txt \
    && find /packages -type d \( -name tests -o -name test -o -name __pycache__ \) -prune -exec rm -rf {} +
COPY evidence-engine/leapp/ /opt/leapp/
RUN sh /opt/leapp/install.sh /opt/leapp/pins.json \
    && find /opt/leapp \( -name __pycache__ -o -path '*/src/admin/test' -o -path '*/Crypto/SelfTest' \) -prune -exec rm -rf {} +

FROM system AS engine
# What a camera or an editing program wrote into a picture.
RUN apt-get update && apt-get install -y --no-install-recommends libimage-exiftool-perl \
    && rm -rf /var/lib/apt/lists/* /usr/share/doc /usr/share/man
COPY --from=engine-packages /packages /usr/local
COPY --from=engine-packages /opt/leapp /opt/leapp
COPY --from=code /out/evidence-engine /app
COPY --from=code /out/backend /backend
COPY --from=code /out/shared /shared
# The signed file list names the engine's files from the licence package's folder.
RUN ln -s /app /evidence-engine
ARG LOUPE_SHA=unknown
ENV LOUPE_APP_SHA=${LOUPE_SHA} PYTHONPATH=/app:/backend
WORKDIR /app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM ${NODE} AS web-build
WORKDIR /repo/frontend_v2
COPY frontend_v2/package.json frontend_v2/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend_v2 ./
ARG LOUPE_SHA=unknown
# Our own financial test pack is not one of the product's guides and stays out (the ignore file).
# The web server reads the files as another user, so they are made readable whatever the checkout's modes are.
# The release's own checks (types, lint) run before a commit is released; here the same commit is only bundled.
RUN LOUPE_BUILD_ID="$LOUPE_SHA" VITE_PHONE_LAYERS=on npx vite build && find dist -name '*.map' -delete \
    && node -e "const c=require('crypto'),h=require('fs').readFileSync('dist/index.html','utf8');\
       process.stdout.write([...h.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m=>'sha256-'+c.createHash('sha256').update(m[1]).digest('base64')).join(''))" > /repo/page-script \
    && test "$(grep -o sha256- /repo/page-script | wc -l)" = 1 \
    && find dist -type f \( -name '*.js' -o -name '*.css' -o -name '*.html' -o -name '*.json' -o -name '*.svg' \) -exec gzip -9 -k {} + \
    && for guide in glossary guides/assistant guides/evidence financial-guide/financial-user-guide phone-guide/phone-user-guide phone-guide/phone-team-checklist; do \
         test -s dist/docs/$guide.md || { echo "The guide $guide is missing"; exit 1; }; done \
    && grep -q "$LOUPE_SHA" dist/version.json && test ! -e dist/docs/financial-testing && chmod -R a+rX dist

FROM ${NGINX} AS web
RUN rm -rf /usr/share/nginx/html/* /etc/nginx/conf.d/default.conf
COPY deploy/local/nginx.conf /etc/nginx/nginx.conf
COPY --from=web-build /repo/frontend_v2/dist /srv/web
COPY --from=web-build /repo/page-script /tmp/page-script
# The page's one inline script (its colours, before anything is drawn) is allowed by its own digest.
RUN sed -i "s|@PAGE_SCRIPT@|$(cat /tmp/page-script)|g" /etc/nginx/nginx.conf && rm /tmp/page-script && ! grep -q @PAGE_SCRIPT@ /etc/nginx/nginx.conf
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=5s --retries=10 CMD wget -q -O /dev/null http://127.0.0.1:8080/version.json || exit 1
