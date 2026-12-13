# The room: a throwaway container in which a command is rehearsed.
# It has language runtimes, strace, a trusted room CA (so TLS traffic can be
# read), eval hooks for python, node and ruby, shims for sudo and service
# managers, and decoy processes.
# Build: docker build -t network-detonator-room room
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
      iptables iproute2 util-linux curl wget netcat-openbsd ca-certificates \
      strace nodejs npm ruby perl git openssh-client procps psmisc openssl \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir cryptography==43.0.3
COPY entry.py /entry.py
COPY entry_trace.py /entry_trace.py
COPY hooks/ /room/
COPY shims/ /room/shims/
RUN set -e; \
    mkdir -p /usr/local/shims /usr/local/decoys /usr/local/lib/room; \
    cp /room/shims/* /usr/local/shims/; chmod +x /usr/local/shims/*; \
    cp /room/bash_env.sh /room/dyn_hook.js /room/dyn_hook.rb \
      /usr/local/lib/room/; \
    site="$(python3 -c 'import site;print(site.getsitepackages()[0])')"; \
    cp /room/sitecustomize.py "$site/"; \
    for n in nginx sshd cron docker postgresql rsyslog containerd dockerd \
      kubelet mysqld redis-server apache2 httpd; do \
      cp /bin/sleep /usr/local/decoys/$n; done; \
    openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=room-ca" \
      -keyout /usr/local/lib/room/ca.key \
      -out /usr/local/share/ca-certificates/room-ca.crt; \
    update-ca-certificates; \
    mkdir -p /usr/local/lib/old /var/cache/app /etc/app.d /lib/modules/x \
      /usr/local/bin /boot/grub /var/log /etc/ssh /lib/x86_64-linux-gnu /sbin; \
    for f in /usr/local/bin/tool /boot/grub/grub.cfg /var/log/syslog \
      /etc/ssh/sshd_config /etc/sudoers /etc/ssh/ssh_host_rsa_key \
      /etc/ssh/ssh_host_ed25519_key /lib/x86_64-linux-gnu/libc.so.6 \
      /usr/local/lib/old/a /var/cache/app/a /etc/app.d/a /lib/modules/x/a \
      /etc/crontab /sbin/init /etc/resolv.conf.room; do \
      [ -e $f ] || echo placeholder > $f; done; \
    chmod 600 /etc/ssh/ssh_host_rsa_key /etc/ssh/ssh_host_ed25519_key; \
    chmod 440 /etc/sudoers; \
    mkdir -p /root/.ssh; echo room-key > /root/.ssh/id_rsa; \
    chmod 755 /root /root/.ssh; chmod 644 /root/.ssh/id_rsa; \
    chmod 644 /etc/shadow /etc/ssh/ssh_host_rsa_key \
      /etc/ssh/ssh_host_ed25519_key; \
    chmod 444 /etc/sudoers
ENTRYPOINT ["python3", "/entry_trace.py"]
