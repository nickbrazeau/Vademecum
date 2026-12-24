#!/bin/bash
# Prepares the virtual machine (ADR 0047): packages, one account without a login, the
# firewall, updates and the confined services. Runs as root inside the machine, again
# with every release. Safe to repeat.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
cd "$(dirname "$0")"

put() { install -D -m "$1" "$2" "$3"; }  # mode, from, to

apt-get update -qq
apt-get full-upgrade -y -qq >/dev/null
apt-get install -y -qq --no-install-recommends python3-venv nftables unattended-upgrades ca-certificates curl >/dev/null

getent passwd vademecum >/dev/null || useradd --system --home-dir /nonexistent --shell /usr/sbin/nologin vademecum
install -d -m 0755 /etc/vademecum /opt/vademecum /opt/vademecum/bin /opt/vademecum/releases /opt/vademecum/voices
install -d -m 0700 -o vademecum -g vademecum /var/lib/vademecum /var/lib/vademecum/mcp /var/backups/vademecum
# Marks the folder as the hosted pilot's. Without it no Vademecum opens the records in another mode.
[ -e /var/lib/vademecum/.hosted-pilot ] || install -m 0600 -o vademecum -g vademecum /dev/null /var/lib/vademecum/.hosted-pilot

# --- nothing in, little out ---
put 0644 firewall.nft /etc/nftables.conf
nft --check --file /etc/nftables.conf
systemctl enable --quiet nftables
systemctl restart nftables

# --- the Mac's console, by key, and nobody else ---
cat > /etc/ssh/sshd_config.d/10-vademecum.conf <<'CONF'
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
AllowUsers keeper
AllowAgentForwarding no
AllowTcpForwarding local
AllowStreamLocalForwarding no
PermitTunnel no
X11Forwarding no
CONF
sshd -t
systemctl reload ssh

# --- a machine that answers to no name on a local network ---
install -d /etc/systemd/resolved.conf.d
printf '[Resolve]\nMulticastDNS=no\nLLMNR=no\n' > /etc/systemd/resolved.conf.d/20-vademecum.conf
systemctl restart systemd-resolved

# --- kernel settings ---
cat > /etc/sysctl.d/60-vademecum.conf <<'CONF'
kernel.dmesg_restrict = 1
kernel.kptr_restrict = 2
kernel.unprivileged_bpf_disabled = 1
kernel.yama.ptrace_scope = 2
net.core.bpf_jit_harden = 2
net.ipv4.conf.all.accept_redirects = 0
net.ipv4.conf.all.send_redirects = 0
net.ipv6.conf.all.accept_redirects = 0
CONF
sysctl --quiet --system

# --- security updates every day, and a restart at 04:30 when one needs it ---
cat > /etc/apt/apt.conf.d/52vademecum <<'CONF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
APT::Periodic::AutocleanInterval "7";
Unattended-Upgrade::Origins-Pattern { "site=pkgs.tailscale.com"; };
Unattended-Upgrade::Remove-Unused-Dependencies "true";
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-WithUsers "true";
Unattended-Upgrade::Automatic-Reboot-Time "04:30";
CONF

# --- logs: a month at most. They hold events and timings, never what anyone wrote ---
install -d /etc/systemd/journald.conf.d
printf '[Journal]\nSystemMaxUse=200M\nMaxRetentionSec=30day\n' > /etc/systemd/journald.conf.d/vademecum.conf
systemctl restart systemd-journald

# --- the services ---
[ -f /etc/vademecum/vademecum.env ] || put 0644 vademecum.env /etc/vademecum/vademecum.env
put 0644 backup.py /opt/vademecum/bin/backup.py
put 0644 library.py /opt/vademecum/bin/library.py
for unit in vademecum-api.service vademecum-gateway.service vademecum-backup.service vademecum-backup.timer; do
  put 0644 "$unit" "/etc/systemd/system/$unit"
  case "$unit" in *.service) put 0644 confined.conf "/etc/systemd/system/$unit.d/confined.conf" ;; esac
done
systemctl daemon-reload
systemctl enable --quiet vademecum-api vademecum-gateway
systemctl enable --quiet --now vademecum-backup.timer
echo "The machine is locked down and up to date."
