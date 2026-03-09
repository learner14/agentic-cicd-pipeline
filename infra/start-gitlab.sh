#!/usr/bin/env bash
set -euo pipefail

docker compose -f infra/docker-compose.gitlab.yml up -d

echo "GitLab is starting at http://localhost:8080 (first boot can take several minutes)."
