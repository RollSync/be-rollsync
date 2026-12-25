#!/usr/bin/env bash
# First boot of an EC2 server: paste as "User data" when launching it.
# Ubuntu Server 24.04 LTS, arm64 (t4g). Set ROLLSYNC_ENVIRONMENT below first.
# Installs Docker with the compose plugin and AWS CLI v2, adds swap, makes /opt/rollsync
# (the pipeline fills it), and on production schedules the weekly database backup to S3.
# The SSM agent is already part of Ubuntu's AWS images.
set -euo pipefail
ROLLSYNC_ENVIRONMENT=staging   # staging | production
APP_DIR=/opt/rollsync
export DEBIAN_FRONTEND=noninteractive

apt-get update
apt-get install -y ca-certificates curl unzip

# Docker Engine and the compose plugin, from Docker's own apt repository.
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
. /etc/os-release
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $VERSION_CODENAME stable" \
  > /etc/apt/sources.list.d/docker.list
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
systemctl enable --now docker

# AWS CLI v2 (ECR login, Parameter Store, S3).
curl -fsSL https://awscli.amazonaws.com/awscli-exe-linux-aarch64.zip -o /tmp/awscliv2.zip
unzip -q /tmp/awscliv2.zip -d /tmp
/tmp/aws/install
rm -rf /tmp/aws /tmp/awscliv2.zip

# 2 GB of swap, so an image pull or a big export can't run a 2 GB server out of memory.
if [[ ! -f /swapfile ]]; then
  fallocate -l 2G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

mkdir -p "$APP_DIR" /var/backups/rollsync

# Production: a weekly pg_dump to S3 (BACKUP_S3_URI in .env), Mondays 03:00 IST (21:30 UTC
# Sunday), on top of RDS point-in-time restore.
if [[ "$ROLLSYNC_ENVIRONMENT" == production ]]; then
  cat > /etc/cron.d/rollsync-backup <<EOF
PATH=/usr/local/bin:/usr/bin:/bin
30 21 * * 0 root $APP_DIR/backup.sh weekly >> /var/log/rollsync-backup.log 2>&1
EOF
fi
