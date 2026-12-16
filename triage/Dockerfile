# The triage tool: everything stages 0 to 3 need, with no network use at run time.
# Build from the repo root:  docker build -f triage/Dockerfile -t loupe-triage:<version> .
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

FROM ubuntu:24.04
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
COPY triage/loupe_triage /opt/app/loupe_triage
WORKDIR /work
ENTRYPOINT ["python3", "-m", "loupe_triage"]
