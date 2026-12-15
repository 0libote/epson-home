FROM debian:trixie-slim
LABEL org.opencontainers.image.source="https://github.com/0libote/epson-home"
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends iproute2 sane-utils psmisc python3-pil cups cups-ipp-utils libcupsimage2t64 xz-utils avahi-daemon avahi-utils libnss-mdns dbus python3 curl ca-certificates && rm -rf /var/lib/apt/lists/*
ADD --checksum=sha256:b60e52cc0c7e7ca22b081c33820c759a3009e58509085cdcd4e21ce7fa8ab1d9 https://deb.debian.org/debian/pool/main/e/epson-inkjet-printer-escpr/printer-driver-escpr_1.8.10-1_amd64.deb /tmp/driver.deb
RUN dpkg -i /tmp/driver.deb && rm /tmp/driver.deb
COPY start install-scanner /usr/local/bin/
COPY device.py diagnose.py model.test printer.test status.py rename.py scan.py index.html /opt/
RUN ln -s /opt/diagnose.py /usr/local/bin/diagnose
HEALTHCHECK --interval=30s --timeout=6s --start-period=100s --retries=3 \
    CMD curl -fsS "http://$(cat /run/epson-ip):8096/health" && avahi-resolve -4 -n epson-home.local
ENTRYPOINT ["/usr/local/bin/start"]
