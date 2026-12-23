#!/bin/bash
# Runs as root on the Google Cloud machine made by gcp.sh, at every boot: the
# first time it installs everything, later it updates to the latest main.
# Progress: gcloud compute instances get-serial-port-output ems-vee
set -euo pipefail
export HOME=/root
APP=/opt/ems-vee

meta() { curl -fsS -H 'Metadata-Flavor: Google' "http://metadata.google.internal/computeMetadata/v1/instance/$1"; }

if ! docker compose version >/dev/null 2>&1; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -q
  apt-get install -yq git docker.io docker-buildx docker-compose-v2
fi

if [ ! -d "$APP/.git" ]; then
  rm -rf "$APP"
  git clone --depth 1 "$(meta attributes/ems-repo)" "$APP"
fi
cd "$APP"
git pull --ff-only || echo "could not update, keeping the version that is here"

if [ ! -f .env ]; then
  # No domain: names that contain the IP address. Two of them, because each shares
  # its quota for HTTPS certificates with everybody else who uses it.
  ip=$(meta network-interfaces/0/access-configs/0/external-ip)
  umask 077
  cat > .env.new <<ENV
POSTGRES_PASSWORD=$(openssl rand -hex 24)
EMS_ADMIN_PASSWORD=$(meta attributes/ems-admin-password)
SITE_ADDRESS="${ip//./-}.sslip.io, ${ip//./-}.nip.io"
BIND_ADDRESS=0.0.0.0
HTTP_PORT=80
HTTPS_PORT=443
ENV
  mv .env.new .env
  umask 022
fi
mkdir -p import && chown 10001 import

docker compose up -d --build
docker image prune -f >/dev/null
echo "ems-vee is up"
