#!/usr/bin/env bash
# One-time setup of a fresh server, run from the cloned repo as the default sudo
# user (opc on Oracle Linux, ubuntu on Ubuntu):
#
#   git clone https://github.com/congvn66/TTNM.git && cd TTNM && scripts/server_setup.sh
#
# Supports Oracle Linux 9 (the Oracle Cloud default) and Ubuntu 24.04, on ARM
# (Oracle Ampere) or x86. Installs Docker with the compose and buildx plugins,
# opens ports 80/443 in the server's own firewall, and schedules the nightly
# cache cleanup and database backup. Safe to run again.
set -euo pipefail

if [ "$(id -u)" -eq 0 ]; then
  echo "Run this as your normal user (it uses sudo where needed), not as root." >&2
  exit 1
fi
REPO="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck disable=SC1091
. /etc/os-release

case "$ID" in
  ol|rhel|rocky|almalinux|centos)
    echo "== Packages ($PRETTY_NAME)"
    sudo dnf -y -q update
    sudo dnf -y -q install dnf-plugins-core git cronie nano
    # Docker's own RHEL-compatible repository (aarch64 and x86_64).
    sudo dnf config-manager --add-repo https://download.docker.com/linux/centos/docker-ce.repo
    # --allowerasing replaces podman/runc if the image ships them (they conflict with containerd.io).
    sudo dnf -y -q install --allowerasing docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
    sudo systemctl enable --now docker crond
    sudo dnf -y -q install dnf-automatic
    sudo sed -i 's/^apply_updates = .*/apply_updates = yes/' /etc/dnf/automatic.conf
    sudo systemctl enable --now dnf-automatic.timer

    echo "== Firewall: allow HTTP and HTTPS"
    # Oracle Linux runs firewalld. The cloud-side Security List must allow 80/443 as well.
    sudo firewall-cmd --quiet --permanent --add-service=http --add-service=https --add-port=443/udp
    sudo firewall-cmd --quiet --reload
    ;;
  ubuntu|debian)
    echo "== Packages ($PRETTY_NAME)"
    sudo apt-get update -q
    sudo DEBIAN_FRONTEND=noninteractive apt-get upgrade -y -q
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -q \
      docker.io docker-compose-v2 docker-buildx git curl cron unattended-upgrades iptables-persistent
    sudo systemctl enable --now docker

    echo "== Firewall: allow HTTP and HTTPS"
    # Oracle's Ubuntu images reject every port but 22 in iptables (Oracle advises
    # against ufw on them). The cloud-side Security List must allow 80/443 as well.
    for port in 80 443; do
      sudo iptables -C INPUT -p tcp --dport "$port" -m conntrack --ctstate NEW -j ACCEPT 2>/dev/null \
        || sudo iptables -I INPUT 1 -p tcp --dport "$port" -m conntrack --ctstate NEW -j ACCEPT
    done
    sudo iptables -C INPUT -p udp --dport 443 -j ACCEPT 2>/dev/null \
      || sudo iptables -I INPUT 1 -p udp --dport 443 -j ACCEPT
    sudo netfilter-persistent save
    ;;
  *)
    echo "Unsupported system: $PRETTY_NAME. Use Oracle Linux 9 or Ubuntu 24.04." >&2
    exit 1
    ;;
esac
sudo usermod -aG docker "$USER"

echo "== Nightly jobs"
mkdir -p "$HOME/backups"
crontab -l 2>/dev/null | grep -v 'sourcelens-nightly' > /tmp/sourcelens-cron || true
cat >> /tmp/sourcelens-cron <<EOF
30 3 * * * cd $REPO && scripts/prune_cache.sh >> $HOME/backups/cron.log 2>&1 # sourcelens-nightly
45 3 * * * cd $REPO && scripts/backup_db.sh >> $HOME/backups/cron.log 2>&1 # sourcelens-nightly
EOF
crontab /tmp/sourcelens-cron
rm -f /tmp/sourcelens-cron

echo
echo "Done. Log out and back in once so your user can run docker, then:"
echo "  cp .env.production.example .env && chmod 600 .env && nano .env"
echo "  scripts/deploy.sh"
