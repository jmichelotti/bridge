# Where tools/linux_tests.py runs the tests: Ubuntu 24.04, the base of Linux Mint 22, with systemd as its first
# process, so that there is a user session whose scopes work as on a desktop (ON-044).
FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
COPY linux_packages.txt /tmp/
RUN apt-get update -qq \
 && apt-get install -y -qq --no-install-recommends \
      systemd systemd-sysv python3 git procps ca-certificates curl xz-utils $(tr -d '\r' < /tmp/linux_packages.txt) \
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
