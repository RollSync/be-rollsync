#!/usr/bin/env bash
# Runs on the EC2 server (the pipeline calls it through SSM Run Command):
#   aws/remote-deploy.sh <staging|production> <api|web> <image-tag>
# 1. Writes .env from SSM Parameter Store (SecureString /rollsync/<environment>/dotenv).
# 2. Logs Docker in to ECR (the token lasts 12 hours, so every deploy logs in again).
# 3. Runs deploy.sh, which migrates, starts the new containers and rolls back on failure.
# Roll back by hand: run it again with the previous tag (see docs/deploy/aws-deployment.md).
set -euo pipefail
export PATH=/usr/local/bin:$PATH
USAGE="usage: remote-deploy.sh <staging|production> <api|web> <image-tag>"
ENVIRONMENT=${1:?$USAGE}
COMPONENT=${2:?$USAGE}
TAG=${3:?$USAGE}
cd "$(dirname "$0")/.."

# The server's own region, from the instance metadata service (IMDSv2).
token=$(curl -fsS -X PUT http://169.254.169.254/latest/api/token \
  -H "X-aws-ec2-metadata-token-ttl-seconds: 60")
AWS_DEFAULT_REGION=$(curl -fsS -H "X-aws-ec2-metadata-token: $token" \
  http://169.254.169.254/latest/meta-data/placement/region)
export AWS_DEFAULT_REGION

umask 077
aws ssm get-parameter --name "/rollsync/$ENVIRONMENT/dotenv" --with-decryption \
  --query Parameter.Value --output text > .env.next
mv .env.next .env

registry=$(grep -E '^IMAGE_REGISTRY=' .env | tail -n 1 | cut -d= -f2-)
: "${registry:?set IMAGE_REGISTRY in the /rollsync/$ENVIRONMENT/dotenv parameter}"
aws ecr get-login-password | docker login --username AWS --password-stdin "${registry%%/*}"

exec ./deploy.sh "$COMPONENT" "$TAG"
