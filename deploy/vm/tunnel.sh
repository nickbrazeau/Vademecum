#!/bin/bash
# Installs Tailscale inside the virtual machine and confines it (ADR 0047). Runs as root. Safe to repeat.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
# It answers the internet, so it gets the network and nothing else: no records, no copies of them.
# Its log stays here too. By default its maker gets it, with the start and end of every connection between machines. The price
# is that they may not be able to help when something fails. All of this comes first, because the package starts the program.
install -d /etc/systemd/system/tailscaled.service.d
cat > /etc/systemd/system/tailscaled.service.d/confined.conf <<'CONF'
[Service]
Environment=TS_NO_LOGS_NO_SUPPORT=true
InaccessiblePaths=/var/lib/vademecum /var/backups/vademecum /etc/vademecum /home /root
ProtectSystem=strict
PrivateTmp=yes
NoNewPrivileges=yes
CapabilityBoundingSet=CAP_NET_ADMIN CAP_NET_RAW CAP_NET_BIND_SERVICE
ProtectClock=yes
ProtectControlGroups=yes
ProtectHostname=yes
ProtectKernelLogs=yes
ProtectProc=invisible
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK
RestrictNamespaces=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
LockPersonality=yes
MemoryDenyWriteExecute=yes
SystemCallArchitectures=native
CONF
if ! command -v tailscale >/dev/null; then
  curl -fsSL https://pkgs.tailscale.com/stable/debian/trixie.noarmor.gpg -o /usr/share/keyrings/tailscale-archive-keyring.gpg
  curl -fsSL https://pkgs.tailscale.com/stable/debian/trixie.tailscale-keyring.list -o /etc/apt/sources.list.d/tailscale.list
  apt-get update -qq
  apt-get install -y -qq --no-install-recommends tailscale >/dev/null
fi
systemctl daemon-reload
systemctl enable --quiet tailscaled
systemctl restart tailscaled
