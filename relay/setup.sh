#!/usr/bin/env bash
# Turns a fresh Ubuntu server (e.g. an Oracle Cloud Always Free VM) into the
# dedicated relay for API-Sports, so every API-Sports request comes from this
# server's own IP address.
#
#   curl -fsSL https://raw.githubusercontent.com/talk2brownn/talk2brownn/main/relay/setup.sh | sudo bash
#
# What it sets up:
#   - tinyproxy, listening only on 127.0.0.1:8888 (no new open port), which
#     forwards HTTPS to *.api-sports.io and refuses every other site.
#   - a "relay" user that can log in with one SSH key only to open a tunnel to
#     that port (no shell, no other forwarding).
# GitHub Actions opens the tunnel, then sends API-Sports requests through it.
# Safe to run again: it keeps the same key.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Please run with sudo:  curl -fsSL <url> | sudo bash" >&2
  exit 1
fi

export DEBIAN_FRONTEND=noninteractive
echo "==> Installing tinyproxy"
apt-get update -q >/dev/null
apt-get install -y -q tinyproxy >/dev/null

echo "==> Configuring tinyproxy (API-Sports only, local only)"
cat > /etc/tinyproxy/allowed-hosts <<'EOF'
\.api-sports\.io$
EOF
cat > /etc/tinyproxy/tinyproxy.conf <<'EOF'
User tinyproxy
Group tinyproxy
Port 8888
Listen 127.0.0.1
Timeout 120
DefaultErrorFile "/usr/share/tinyproxy/default.html"
StatFile "/usr/share/tinyproxy/stats.html"
LogFile "/var/log/tinyproxy/tinyproxy.log"
LogLevel Notice
PidFile "/run/tinyproxy/tinyproxy.pid"
MaxClients 20
Allow 127.0.0.1
ViaProxyName "relay"
DisableViaHeader Yes
ConnectPort 443
Filter "/etc/tinyproxy/allowed-hosts"
FilterDefaultDeny Yes
EOF
systemctl enable tinyproxy >/dev/null 2>&1 || true
systemctl restart tinyproxy

echo "==> Creating the tunnel-only user"
id relay >/dev/null 2>&1 || useradd --system --create-home --shell /usr/sbin/nologin relay
install -d -m 700 -o relay -g relay /home/relay/.ssh
KEY=/root/edge-relay-key
[ -f "$KEY" ] || ssh-keygen -q -t ed25519 -N '' -C edge-relay -f "$KEY"
printf 'restrict,port-forwarding,permitopen="127.0.0.1:8888",command="/usr/sbin/nologin" %s\n' "$(cat "$KEY.pub")" \
  > /home/relay/.ssh/authorized_keys
chown relay:relay /home/relay/.ssh/authorized_keys
chmod 600 /home/relay/.ssh/authorized_keys

echo "==> Checking"
sleep 1
blocked=$(curl -s -o /dev/null -w '%{http_code}' -x http://127.0.0.1:8888 https://github.com || true)
api=$(curl -s -o /dev/null -w '%{http_code}' -x http://127.0.0.1:8888 https://v3.football.api-sports.io/status || true)
IP=$(curl -s --max-time 10 https://api.ipify.org || echo "unknown")
echo "    other sites blocked:   $([ "$blocked" != 200 ] && echo yes || echo NO)"
echo "    API-Sports reachable:  $([ "$api" = 200 ] && echo yes || echo "NO (HTTP $api)")"

cat <<EOF

=====================================================================
 Done. Add these two GitHub secrets (repository Settings -> Secrets and
 variables -> Actions -> New repository secret):

 1) Name:  RELAY_HOST
    Value: $IP

 2) Name:  RELAY_SSH_KEY
    Value: everything between the two lines below, including the
           BEGIN and END lines:
---------------------------------------------------------------------
$(cat "$KEY")
---------------------------------------------------------------------

 Then tell API-Sports support your dedicated IP is: $IP
=====================================================================
EOF
