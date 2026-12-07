#!/usr/bin/env bash
# One-time setup of the computer that runs SourceLens, from the cloned repo, as a
# normal user with sudo:
#
#   git clone https://github.com/congvn66/TTNM.git && cd TTNM
#   scripts/server_setup.sh          # cloud server: opens ports 80/443
#   scripts/server_setup.sh --home   # home computer behind Tailscale Funnel
#
# Supports Debian 12/13, Ubuntu 24.04 and Oracle Linux 9, on x86 or ARM.
# Installs Docker with the compose and buildx plugins and schedules the nightly
# backup (and, with R2, cache cleanup).
#
# --home also installs Tailscale, keeps the computer from sleeping (also with the
# lid closed) and opens NO ports: Tailscale Funnel is the only way in.
# Safe to run again.
set -euo pipefail

HOME_MODE=false
[ "${1:-}" = "--home" ] && HOME_MODE=true

if [ "$(id -u)" -eq 0 ]; then
  echo "Run this as your normal user (it uses sudo where needed), not as root." >&2
  exit 1
fi
REPO="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck disable=SC1091
. /etc/os-release

open_ports_iptables() {
  # Oracle's Ubuntu images reject every port but 22 in iptables (Oracle advises
  # against ufw on them). The cloud-side Security List must allow 80/443 as well.
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -q iptables-persistent
  for port in 80 443; do
    sudo iptables -C INPUT -p tcp --dport "$port" -m conntrack --ctstate NEW -j ACCEPT 2>/dev/null \
      || sudo iptables -I INPUT 1 -p tcp --dport "$port" -m conntrack --ctstate NEW -j ACCEPT
  done
  sudo iptables -C INPUT -p udp --dport 443 -j ACCEPT 2>/dev/null \
    || sudo iptables -I INPUT 1 -p udp --dport 443 -j ACCEPT
  sudo netfilter-persistent save
}

case "$ID" in
  debian)
    echo "== Packages ($PRETTY_NAME)"
    sudo apt-get update -q
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -q ca-certificates curl git cron unattended-upgrades
    # Docker's own repository: Debian's docker.io lags and names the compose plugin differently.
    sudo install -m 0755 -d /etc/apt/keyrings
    sudo curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
    sudo chmod a+r /etc/apt/keyrings/docker.asc
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian $VERSION_CODENAME stable" \
      | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
    sudo apt-get update -q
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -q \
      docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
    sudo systemctl enable --now docker
    if [ "$HOME_MODE" = false ]; then
      echo "== Firewall: allow HTTP and HTTPS"
      open_ports_iptables
    fi
    ;;
  ubuntu)
    echo "== Packages ($PRETTY_NAME)"
    sudo apt-get update -q
    sudo DEBIAN_FRONTEND=noninteractive apt-get upgrade -y -q
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -q \
      docker.io docker-compose-v2 docker-buildx git curl cron unattended-upgrades
    sudo systemctl enable --now docker
    if [ "$HOME_MODE" = false ]; then
      echo "== Firewall: allow HTTP and HTTPS"
      open_ports_iptables
    fi
    ;;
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
    if [ "$HOME_MODE" = false ]; then
      echo "== Firewall: allow HTTP and HTTPS"
      # Oracle Linux runs firewalld. The cloud-side Security List must allow 80/443 as well.
      sudo firewall-cmd --quiet --permanent --add-service=http --add-service=https --add-port=443/udp
      sudo firewall-cmd --quiet --reload
    fi
    ;;
  *)
    echo "Unsupported system: $PRETTY_NAME. Use Debian, Ubuntu or Oracle Linux." >&2
    exit 1
    ;;
esac
sudo usermod -aG docker "$USER"

if [ "$HOME_MODE" = true ]; then
  echo "== Tailscale"
  if ! command -v tailscale >/dev/null; then
    case "$ID" in
      debian|ubuntu)
        sudo curl -fsSL "https://pkgs.tailscale.com/stable/$ID/$VERSION_CODENAME.noarmor.gpg" \
          -o /usr/share/keyrings/tailscale-archive-keyring.gpg
        sudo curl -fsSL "https://pkgs.tailscale.com/stable/$ID/$VERSION_CODENAME.tailscale-keyring.list" \
          -o /etc/apt/sources.list.d/tailscale.list
        sudo apt-get update -q
        sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -q tailscale
        ;;
      *)
        echo "Install Tailscale yourself: https://tailscale.com/download/linux" >&2
        ;;
    esac
  fi
  sudo systemctl enable --now tailscaled 2>/dev/null || true

  echo "== Stay awake (the site is down while this computer sleeps)"
  sudo mkdir -p /etc/systemd/logind.conf.d
  printf '[Login]\nHandleLidSwitch=ignore\nHandleLidSwitchExternalPower=ignore\nHandleLidSwitchDocked=ignore\nIdleAction=ignore\n' \
    | sudo tee /etc/systemd/logind.conf.d/sourcelens-stay-awake.conf >/dev/null
  sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target >/dev/null
  echo "   Sleep is off now; closing the lid is ignored after the next reboot."
  echo "   To undo: sudo systemctl unmask sleep.target suspend.target hibernate.target hybrid-sleep.target"
  echo "            sudo rm /etc/systemd/logind.conf.d/sourcelens-stay-awake.conf"
fi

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
if [ "$HOME_MODE" = true ]; then
  echo "  sudo tailscale up                    # sign in once, in the browser link it prints"
  echo "  sudo tailscale funnel --bg 8080      # first time: open the link it prints to allow Funnel"
  echo "  tailscale funnel status              # shows your https://<name>.ts.net address"
  echo "  cp .env.home.example .env && chmod 600 .env && nano .env"
else
  echo "  cp .env.production.example .env && chmod 600 .env && nano .env"
fi
echo "  scripts/deploy.sh"
