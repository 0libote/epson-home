FROM debian:trixie-slim
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends cups cups-ipp-utils libcupsimage2t64 xz-utils avahi-daemon avahi-utils libnss-mdns dbus python3 curl ca-certificates && rm -rf /var/lib/apt/lists/*
ADD --checksum=sha256:b60e52cc0c7e7ca22b081c33820c759a3009e58509085cdcd4e21ce7fa8ab1d9 https://deb.debian.org/debian/pool/main/e/epson-inkjet-printer-escpr/printer-driver-escpr_1.8.10-1_amd64.deb /tmp/driver.deb
RUN dpkg -i /tmp/driver.deb && rm /tmp/driver.deb
ARG ENABLE_SCAN=false
RUN test "$ENABLE_SCAN" = true || exit 0; \
    apt-get update && apt-get install -y --no-install-recommends sane-utils psmisc python3-pil && rm -rf /var/lib/apt/lists/* && \
    curl -fsSL -A Firefox https://download3.ebz.epson.net/dsc/f/03/00/17/08/12/9f3fec0ae80aa5c36f5170377ebcc38c93251e23/epsonscan2-bundle-6.7.80.0.x86_64.deb.tar.gz -o /tmp/scan.tar.gz && \
    cd /tmp && echo 'e403d8338f4705b28244b8eef6833ae8a29a932f234b15b429798c78b5d70f01  scan.tar.gz' | sha256sum -c - && \
    tar xf scan.tar.gz && dpkg -i epsonscan2-bundle-*/*/*.deb && rm -rf scan.tar.gz epsonscan2-bundle-*
COPY start /usr/local/bin/
COPY printer.test status.py scan.py index.html /opt/
CMD ["/usr/local/bin/start"]
