# Autopsy 4.23.1 for opening the same images by hand on a Linux desktop. Evidence is mounted read-only and the container has no network.
# The two downloads are GitHub release assets:  docker build -t loupe-autopsy:4.23.1 triage/autopsy
FROM ubuntu:24.04 AS build
ENV DEBIAN_FRONTEND=noninteractive JAVA_HOME=/usr/lib/jvm/java-17-openjdk-amd64
RUN apt-get update && apt-get install -y --no-install-recommends openjdk-17-jdk-headless build-essential autoconf libtool automake ant \
      ant-optional junit4 curl unzip ca-certificates libde265-dev libheif-dev libpq-dev testdisk libafflib-dev libewf-dev libvhdi-dev libvmdk-dev \
      libssl-dev zlib1g-dev libsqlite3-dev
RUN mkdir /src /out && cd /src && curl -fsSL -H 'Accept: application/octet-stream' -o tsk.tgz https://api.github.com/repos/sleuthkit/sleuthkit/releases/assets/397078740 \
 && tar xzf tsk.tgz && cd sleuthkit-4.15.0 && ./configure --prefix=/usr && make -j2 && make install DESTDIR=/out && make install
RUN cd /src && curl -fsSL -H 'Accept: application/octet-stream' -o a.zip https://api.github.com/repos/sleuthkit/autopsy/releases/assets/414501070 \
 && unzip -q a.zip && mv autopsy-4.23.1 /opt/autopsy && rm a.zip && cd /opt/autopsy && TSK_JAVA_LIB_PATH=/usr/share/java bash unix_setup.sh -j $JAVA_HOME

FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends openjdk-17-jre openjfx testdisk libafflib0t64 libewf2 libvhdi1 libvmdk1 libheif1 \
      gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-libav fonts-dejavu libgtk-3-0t64 libxtst6 libxxf86vm1 libpq5 procps lsof curl \
 && rm -rf /var/lib/apt/lists/*
COPY --from=build /out/usr/ /usr/
COPY --from=build /opt/autopsy /opt/autopsy
COPY settings/ /opt/autopsy-settings/
COPY start.sh /usr/local/bin/start-autopsy
RUN ldconfig && chmod -R a+rX /opt/autopsy /opt/autopsy-settings && chmod -R a+w /opt/autopsy/autopsy/solr /opt/autopsy/autopsy/solr4 && chmod 755 /usr/local/bin/start-autopsy
ENTRYPOINT ["start-autopsy"]
