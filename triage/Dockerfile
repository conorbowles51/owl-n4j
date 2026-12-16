# The triage tool: everything stages 0 to 3 need, with no network use at run time.
# Build from the repo root with triage/build.sh. LICENCE=on makes the image that ships: the code compiled, the licence check on,
# every file signed. LICENCE=off is for our own tests.
FROM ubuntu:24.04 AS native
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends build-essential ca-certificates curl \
      pkg-config flex libewf-dev libssl-dev zlib1g-dev libsqlite3-dev libexpat1-dev libre2-dev libabsl-dev
# The Sleuth Kit 4.15.0 and bulk_extractor 2.2.0, by GitHub release asset id.
RUN mkdir -p /src /out && cd /src \
 && curl -fsSL -H 'Accept: application/octet-stream' -o tsk.tgz https://api.github.com/repos/sleuthkit/sleuthkit/releases/assets/397078740 \
 && tar xzf tsk.tgz && cd sleuthkit-4.15.0 && ./configure --prefix=/usr --disable-java --disable-cppunit \
 && make -j2 && make install DESTDIR=/out
RUN cd /src && curl -fsSL -H 'Accept: application/octet-stream' -o be.tgz https://api.github.com/repos/simsong/bulk_extractor/releases/assets/518816337 \
 && tar xzf be.tgz && cd bulk_extractor-2.2.0 && ./configure --prefix=/usr && make -j2 && make install DESTDIR=/out

FROM ubuntu:24.04 AS tools
ENV DEBIAN_FRONTEND=noninteractive PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 LC_ALL=C.UTF-8 OMP_THREAD_LIMIT=1
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv ca-certificates curl \
      ewf-tools testdisk libimage-exiftool-perl ffmpeg poppler-utils tesseract-ocr tesseract-ocr-eng tesseract-ocr-spa \
      tesseract-ocr-fra tesseract-ocr-deu pst-utils 7zip 7zip-rar libmagic1t64 openjdk-21-jre-headless \
      libre2-10 libexpat1 libssl3t64 sqlite3 \
 && rm -rf /var/lib/apt/lists/*
COPY --from=native /out/usr/ /usr/
RUN ldconfig
ARG TIKA=3.4.0
RUN mkdir -p /opt/tika && curl -fsSL -o /opt/tika/tika-server.jar https://archive.apache.org/dist/tika/${TIKA}/tika-server-standard-${TIKA}.jar \
 && curl -fsSL https://archive.apache.org/dist/tika/${TIKA}/tika-server-standard-${TIKA}.jar.sha512 | awk '{print $1"  /opt/tika/tika-server.jar"}' | sha512sum -c -
COPY triage/requirements.txt /opt/requirements.txt
RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir -r /opt/requirements.txt
ENV PATH=/opt/venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin PYTHONPATH=/opt/app

FROM tools AS code
ARG LICENCE=on
RUN [ "$LICENCE" = off ] || { apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev python3-dev \
 && pip install --no-cache-dir cython==3.2.4 setuptools==80.9.0; }
COPY triage /src/triage
COPY backend/loupe_licence /src/loupe_licence
COPY licence/tools/harden.py /src/harden.py
RUN mkdir -p /opt/app && cp -r /src/loupe_licence /src/triage/loupe_triage /opt/app/ && { [ ! -d /src/triage/loupe_models ] || cp -r /src/triage/loupe_models /opt/app/; } \
 && mkdir -p /opt/app/models && { cp /src/triage/models/*.yaml /opt/app/models/ 2>/dev/null || true; } \
 && find /opt/app -name __pycache__ -prune -exec rm -rf {} + && chmod -R a+rX /opt/app
RUN --mount=type=secret,id=licence_values --mount=type=secret,id=release_key \
    [ "$LICENCE" = off ] || { set -e; cd /opt/app; v=/run/secrets/licence_values; \
      python /src/harden.py build --package /opt/app/loupe_licence --values $v \
        --compile $(find /opt/app/loupe_triage /opt/app/loupe_models -name '*.py' ! -name __init__.py ! -name __main__.py 2>/dev/null); \
      rm -rf /opt/app/build; chmod -R a+rX /opt/app; \
      python /src/harden.py seal --package /opt/app/loupe_licence --values $v --key /run/secrets/release_key \
        --file $(find /opt/app/loupe_triage /opt/app/loupe_models -name '*.py' -o -name '*.so' 2>/dev/null); \
      python /src/harden.py verify --package /opt/app/loupe_licence; }

FROM tools
ARG LICENCE=on
COPY --from=code /opt/app /opt/app
WORKDIR /work
ENTRYPOINT ["python3", "-m", "loupe_triage"]
