# Where tools/linux_tests.py runs the tests: Ubuntu 24.04, the base of Linux Mint 22, with systemd as its first
# process, so that there is a user session whose scopes work as on a desktop (ON-044).
FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update -qq \
 && apt-get install -y -qq --no-install-recommends \
      systemd systemd-sysv dbus dbus-user-session libpam-systemd \
      python3 git bubblewrap procps ca-certificates curl xz-utils \
      desktop-file-utils libglib2.0-bin \
      fontconfig fonts-dejavu-core \
      libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-render-util0 libxcb-shape0 libxcb-shm0 \
      libxcb-sync1 libxcb-dri3-0 libxcb-util1 libxcb-xinerama0 libxcb-xkb1 libxkbcommon0 libxkbcommon-x11-0 \
      libx11-xcb1 libxcomposite1 libxdamage1 libxext6 libxfixes3 libxi6 libxrandr2 libxrender1 libxtst6 \
      libegl1 libgl1 libgbm1 libdrm2 libnss3 libnspr4 libasound2t64 libsm6 libice6 libudev1 libxkbfile1 \
      xvfb x11-utils \
      libglib2.0-0t64 libfontconfig1 libgssapi-krb5-2 \
      >/dev/null \
 && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL https://nodejs.org/dist/v24.18.0/node-v24.18.0-linux-x64.tar.xz | tar xJ --strip-components=1 -C /usr/local
COPY --from=uv /uv /usr/local/bin/uv
# The image's own user, whose session starts with the machine and not only when somebody signs in.
RUN mkdir -p /var/lib/systemd/linger && touch /var/lib/systemd/linger/ubuntu \
 && mkdir -p /home/ubuntu/.cache/uv /home/ubuntu/bridge && chown -R ubuntu:ubuntu /home/ubuntu \
 && systemctl mask getty@tty1.service console-getty.service systemd-resolved.service systemd-networkd.service >/dev/null 2>&1; true
STOPSIGNAL SIGRTMIN+3
CMD ["/lib/systemd/systemd"]
