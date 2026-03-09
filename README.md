# Agentic CI/CD POC (GitLab + API Gateway + Lambda + Amazon Bedrock Agent)

This repository contains a minimal Python project and a GitLab pipeline that uses an API endpoint as an approval gate. The endpoint invokes a Lambda function, and Lambda calls an Amazon Bedrock Agent.

## What is included

- Sample app: `app/main.py`
- Unit test: `tests/test_main.py`
- CI API gate caller: `ci/apig_agent_gate.py`
- CI change detector: `ci/detect_changes.py`
- CI test generator: `ci/generate_tests_from_diff.py`
- CI generated-test validator: `ci/validate_generated_tests.py`
- Lambda Bedrock handler: `lambda/bedrock_agent_handler.py`
- GitLab pipeline: `.gitlab-ci.yml`
- Local self-managed GitLab + Runner stack: `infra/docker-compose.gitlab.yml`

## Prerequisites (Mac)

- Docker Desktop running
- At least 8 GB RAM allocated to Docker Desktop
- AWS account with Bedrock access enabled in your region
- Permission to deploy AWS resources with CDK

## Bedrock Agent model

Use this foundation model for the Bedrock Agent:

- `us.amazon.nova-pro-v1:0`

The CDK stack provisions the Bedrock Agent and Alias automatically using this model.

## 1) Start local GitLab + Runner containers

```bash
./infra/start-gitlab.sh
```

Wait until GitLab is healthy (first startup can take 5-10 minutes).

Open: <http://localhost:8080>

## 2) Get initial GitLab root password

```bash
docker exec -it gitlab-ce-local grep 'Password:' /etc/gitlab/initial_root_password
```

Login with user `root`.

## 3) Create a project and push this repo

Create a new empty project in local GitLab and push this repository to it.

## 4) Register local runner

In your project: **Settings -> CI/CD -> Runners** and copy the runner registration token.

```bash
export RUNNER_TOKEN='replace-with-project-runner-token'
./infra/register-runner.sh
```

## 5) Deploy Lambda and API Gateway using AWS CDK

CDK project is in `infra/cdk` and deploys:

- Bedrock Agent (`us.amazon.nova-pro-v1:0`) and Alias
- Lambda: `lambda/bedrock_agent_handler.py`
- API Gateway endpoint: `POST /agent-gate`

Install CDK prerequisites and deploy:

```bash
cd infra/cdk
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
npm install -g aws-cdk
cdk bootstrap
export AGENT_GATEWAY_API_KEY=$(python - <<'PY'
import secrets
print(secrets.token_urlsafe(48))
PY
)
cdk deploy --parameters AgentGatewayApiKeyValue=$AGENT_GATEWAY_API_KEY
```

After deploy, copy CloudFormation outputs:

- `AgentGatewayUrl`
- `AgentGatewayAuthHeader`
- `BedrockAgentId`
- `BedrockAgentAliasId`

Current deployed values (March 3, 2026):

- `AgentGatewayUrl`: `https://mdigfc7u7h.execute-api.us-west-2.amazonaws.com/prod/agent-gate`
- `AgentGatewayAuthHeader`: `x-api-key`
- `BedrockAgentId`: `MNG1VJYYML`
- `BedrockAgentAliasId`: `YCDSPYWDEP`

## 6) Add CI variables in GitLab project

Set these variables (masked/protected as needed):

- `AGENT_GATEWAY_URL`
- `AGENT_GATEWAY_API_KEY` (required; same value used for `AgentGatewayApiKeyValue` during CDK deploy)
- `AGENT_GATEWAY_AUTH_HEADER` (`x-api-key`)
- `AUTO_COMMIT_GENERATED_TESTS=true` (optional: enables bot commit of generated tests to MR source branch)
- `GITLAB_PUSH_TOKEN` (optional: required if auto-commit is enabled; token with repo write access)
- `GITLAB_PUSH_USER` (optional, default: `oauth2`)

GitLab CI variable copy block:

```bash
AGENT_GATEWAY_URL=https://mdigfc7u7h.execute-api.us-west-2.amazonaws.com/prod/agent-gate
AGENT_GATEWAY_AUTH_HEADER=x-api-key
AGENT_GATEWAY_API_KEY=<set-your-generated-api-key>
```

## 7) Run pipeline

Commit and push. Pipeline stages:

1. `prepare`
	 - `detect_changes`: extracts MR diff and changed files
	 - `generate_tests`: asks agent to create tests from diff
	 - `validate_generated_tests`: blocks unsafe/invalid generated tests
2. `lint` (`ruff`)
3. `test` (`pytest`, runs full suite including generated tests)
4. `security` (`bandit`, `pip-audit`)
5. `agent_gate` (calls API Gateway endpoint and fails on `decision != PASS`)
6. `deploy_staging` (manual placeholder)

Flow: GitLab CI -> API Gateway -> Lambda -> Bedrock Agent -> Lambda response -> pipeline pass/fail.

For test generation, CI sends payload with `task: generate_tests` and expects response:

```json
{
	"decision": "PASS",
	"reason": "short reason",
	"tests": [
		{
			"path": "tests/generated/test_example.py",
			"content": "...pytest code..."
		}
	]
}
```

If `AUTO_COMMIT_GENERATED_TESTS=true`, CI job `persist_generated_tests` commits files from `tests/generated/` back to the MR source branch with `[skip ci]`.

## Local Python check (optional)

```bash
. .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
ruff check .
pytest -q
```

## Stop local stack

```bash
docker compose -f infra/docker-compose.gitlab.yml down
```
