#!/usr/bin/env bash
set -euo pipefail

if [[ -z "${RUNNER_TOKEN:-}" ]]; then
  echo "Set RUNNER_TOKEN first (Project -> Build -> Runners)."
  exit 1
fi

if [[ "$RUNNER_TOKEN" == glrt-* ]]; then
  docker exec -it gitlab-runner-local gitlab-runner register \
    --non-interactive \
    --url "http://host.docker.internal:8080" \
    --token "$RUNNER_TOKEN" \
    --executor "docker" \
    --docker-image "python:3.12" \
    --description "local-mac-runner" \
    --tag-list "local,docker" \
    --run-untagged="true" \
    --locked="false" \
    --docker-volumes /var/run/docker.sock:/var/run/docker.sock
else
  docker exec -it gitlab-runner-local gitlab-runner register \
    --non-interactive \
    --url "http://host.docker.internal:8080" \
    --registration-token "$RUNNER_TOKEN" \
    --executor "docker" \
    --docker-image "python:3.12" \
    --description "local-mac-runner" \
    --tag-list "local,docker" \
    --run-untagged="true" \
    --locked="false" \
    --docker-volumes /var/run/docker.sock:/var/run/docker.sock
fi

echo "Runner registration complete."
