# Building an Agentic CI/CD Pipeline with Amazon Bedrock, GitLab CI, and AWS CDK

## Overview

What if your CI/CD pipeline could think? Not just run lint and tests, but actually *understand* your code changes, generate tests for new functions, and write a risk assessment with inline code review comments -- all automatically on every merge request?

This blog walks through building exactly that: an **agentic CI/CD pipeline** that integrates Amazon Bedrock's foundation models directly into GitLab CI, turning a traditional pipeline into an intelligent code review and quality assurance system.

The result is a 6-stage pipeline where two stages are AI-powered -- the agent generates tests for changed code and performs a holistic merge request review with risk scoring, all deployed as infrastructure-as-code with AWS CDK.

![Architecture Overview](diagrams/01-architecture-overview.svg)

---

## How AI Can Transform CI/CD Productivity

Traditional CI/CD pipelines are deterministic: they run the same checks the same way every time. Lint passes or fails. Tests pass or fail. There's no interpretation, no context, no judgement.

AI agents change this fundamentally:

- **Automated test generation** -- When a developer adds a new function, the agent can inspect the code and generate meaningful test cases, not just import checks but actual logic tests with edge cases.
- **Holistic code review** -- Instead of isolated tool outputs, an AI agent can correlate lint violations, test failures, security findings, and the actual diff to produce a unified risk assessment.
- **Contextual inline comments** -- The agent can point to specific lines of code with architectural suggestions, anti-pattern warnings, or security concerns that static tools miss entirely.
- **Risk-based merge gating** -- Rather than binary pass/fail, the pipeline produces a risk score (0-100) with weighted drivers, giving reviewers actionable context to make merge decisions.

The key insight is that AI agents don't replace existing CI tools -- they *augment* them. Ruff still lints, pytest still tests, bandit still scans. The agent sits on top, consuming all their outputs plus the raw diff to produce something none of them could alone.

---

## What This Solution Solves

In a typical development workflow, code review is a bottleneck. Reviewers have to:

1. Manually read every diff line
2. Cross-reference lint, test, and security outputs
3. Assess overall risk based on what changed
4. Write comments and suggest improvements
5. Decide whether to approve

This solution automates steps 1-4 completely and provides structured input for step 5:

- **AI-generated tests** catch untested functions before the MR is even reviewed
- **Automated risk scoring** quantifies merge risk on a 0-100 scale with weighted risk drivers
- **MR summary notes** are posted directly to GitLab with risk score, review summary, and artifact links
- **Inline code comments** highlight specific issues on the diff itself
- **Deterministic fallbacks** ensure the pipeline never breaks even if the AI is unavailable

---

## Solution Architecture

The system has three main components: a self-hosted GitLab instance with CI/CD runners, an AWS backend with API Gateway + Lambda + Bedrock Agent, and CI scripts that orchestrate everything.

![Architecture Overview](diagrams/01-architecture-overview.svg)

### Component Breakdown

**GitLab (Docker Compose)**
- Self-hosted GitLab CE on port 8080
- GitLab Runner with Docker executor
- Python 3.12 base image with ruff, pytest, bandit, pip-audit

**AWS Cloud (CDK-deployed)**
- API Gateway (REST) with API key authentication
- Lambda function (Python 3.12, 512MB, 120s timeout)
- Amazon Bedrock Agent using Nova Pro v1:0 foundation model
- IAM roles for agent invocation and model access

**CI Scripts (Python)**
- `detect_changes.py` -- git diff analysis
- `generate_tests_from_diff.py` -- AI test generation with fallback
- `validate_generated_tests.py` -- AST safety validation
- `persist_generated_tests.py` -- optional bot commit
- `mr_review_agent.py` -- MR review with risk scoring and GitLab API posting

---

## The 6-Stage Pipeline

The pipeline runs on every merge request update. Two stages are AI-powered (Prepare and Agent Review), while the middle three are traditional CI tools.

![Pipeline Stages](diagrams/02-pipeline-stages.svg)

### Stage 1: PREPARE (AI-Powered)

This stage runs four jobs sequentially:

**detect_changes** -- Runs `git diff` against the target branch to produce three artifacts: the list of changed files, the list of changed Python files, and the full diff text. These artifacts feed every downstream job.

**generate_tests** -- Sends the diff and changed file list to the Bedrock Agent via API Gateway. The agent analyzes the code changes and generates pytest test files. If the agent returns malformed JSON, the Lambda retries up to 2 times. If all retries fail, the CI script falls back to AST-based test generation that produces import + function existence tests.

```python
# Fallback test generation using AST parsing
def fallback_test_content(path: str) -> str:
    source = read_text(path)
    tree = parse(source)
    function_names = [
        node.name for node in tree.body
        if isinstance(node, FunctionDef) and not node.name.startswith("_")
    ]
    # Generates test_function_exists_<name> for each function
```

**validate_generated_tests** -- Parses every generated test file through Python's AST module to ensure they're syntactically valid and safe to run. No `os.system`, no `subprocess`, no `eval`.

**persist_generated_tests** -- Optionally commits the generated tests back to the feature branch (controlled by `AUTO_COMMIT_GENERATED_TESTS` variable).

### Stage 2: LINT

Runs `ruff check .` and saves the output to `artifacts/lint.txt`. Ruff is a fast Python linter that catches style violations, import errors, and anti-patterns.

### Stage 3: TEST

Runs `pytest -v --tb=short --junitxml=artifacts/junit.xml` to execute all tests -- both manually written tests and AI-generated tests from Stage 1. Results are saved as a JUnit XML report that GitLab renders in the MR UI.

### Stage 4: SECURITY

Runs `bandit` (static security analysis) and `pip-audit` (dependency vulnerability scanning). Output is saved to `artifacts/security.txt`.

### Stage 5: AGENT REVIEW (AI-Powered)

The most sophisticated stage. The `mr_review_agent.py` script:

1. **Collects all artifacts** from previous stages (lint.txt, test output, security.txt, changes.diff)
2. **Calls the Bedrock Agent** via API Gateway with the full context
3. **Computes a deterministic baseline** risk score from the artifacts (test failures, lint violations, security findings)
4. **Merges AI and deterministic scores** -- the final risk score is always >= the deterministic baseline
5. **Posts results to GitLab** as an MR summary note with risk drivers table, review summary, and artifact links
6. **Posts inline comments** on specific lines of the diff for critical findings

### Stage 6: DEPLOY

Manual deployment to staging, only available on the main branch.

---

## The AWS Stack

The entire AWS infrastructure is defined in a single CDK stack (`AgentGateStack`), making it fully reproducible with `cdk deploy`.

![AWS Stack](diagrams/03-aws-stack.svg)

### Bedrock Agent Configuration

The agent uses Amazon Nova Pro v1:0 as its foundation model with a carefully crafted system instruction:

```python
agent = bedrock.CfnAgent(
    self, "CicdBedrockAgent",
    agent_name="cicd-poc-agent",
    foundation_model="us.amazon.nova-pro-v1:0",
    instruction=(
        "You are a CI/CD automation agent for a Python project. "
        "For task=generate_tests, return strict JSON with decision, "
        "reason, and tests array... "
        "For task=mr_review, return strict JSON with decision, reason, "
        "risk_score (0-100), risk_drivers, summary, and inline_comments..."
    ),
)
```

### Lambda Handler

The Lambda function (`bedrock_agent_handler.py`) handles three task types:

| Task | Purpose | Response |
|---|---|---|
| `quality_gate` | Simple pass/fail decision | `{decision, reason}` |
| `generate_tests` | Generate pytest code | `{decision, reason, tests[]}` |
| `mr_review` | Full MR review | `{decision, reason, risk_score, risk_drivers[], summary{}, inline_comments[]}` |

Each task has **retry logic** (MAX_RETRIES=2) and **contract-conforming fallbacks** -- if the agent is unavailable, the Lambda returns a valid response structure with deterministic defaults instead of an error.

### API Gateway

REST API with a single `POST /agent-gate` endpoint, secured with an API key. The key is passed as a CloudFormation parameter during deployment:

```bash
cdk deploy --parameters AgentGatewayApiKeyValue=$MY_API_KEY
```

---

## Data Flow: End to End

Here's how data flows through the entire system from developer push to MR comment:

![Data Flow](diagrams/04-data-flow.svg)

1. Developer pushes to a feature branch and opens/updates an MR
2. GitLab triggers the pipeline with `merge_request_event` source
3. `detect_changes` produces the diff and file lists as CI artifacts
4. `generate_tests` sends the diff to Bedrock and writes test files
5. Lint, test, and security stages run independently, producing their own artifacts
6. `mr_review` collects ALL artifacts, calls Bedrock for a holistic review
7. The review result is posted as an MR note with risk score and inline comments

---

## Test Generation: LLM + Fallback

The test generation system is designed to always produce output, even when the AI fails:

![Test Generation Flow](diagrams/05-test-generation-flow.svg)

**LLM Path (Happy Path)**
- Agent receives the diff and changed files
- Returns structured JSON with pytest code blocks
- Tests are normalized (whitespace, assertion style) and written to `tests/generated/`
- Higher quality: context-aware, tests actual logic with edge cases

**Fallback Path (Agent Unavailable)**
- AST-parses each changed Python file
- Extracts all public function names
- Generates import tests + function existence tests
- Deterministic: always works, zero external dependencies

**Lambda Retry Logic**
- Attempt 1: Invoke agent, parse JSON response
- If malformed response: Attempt 2 (retry)
- If still fails: Return HTTP 200 with empty tests array (not 502)
- Prompt includes: `"CRITICAL: You MUST respond with valid JSON and nothing else"`

---

## Risk Scoring: How It Works

The risk scoring system combines deterministic analysis with AI judgement:

![Risk Scoring](diagrams/06-risk-scoring.svg)

### Deterministic Baseline

Before calling the AI, the Lambda computes a baseline score from hard signals:

| Signal | Weight |
|---|---|
| Failing unit tests | 20 + 5 per failure (max 45) |
| Test execution errors | 15 + 5 per error (max 35) |
| Lint violations | 8 + 1 per violation (max 25) |
| High-severity security findings | 25 + 8 per finding (max 50) |
| Medium-severity findings | 8 + 4 per finding (max 20) |
| Large diff (>1500 lines) | 15 |
| Many files modified (>25) | 10 |
| CI/infra files changed | 8 |

### AI Enhancement

The Bedrock Agent analyzes the actual code changes and produces its own risk score with drivers. The final score is the **maximum** of the AI score and the deterministic baseline -- ensuring that hard signals (failing tests, security vulnerabilities) can never be downplayed by the AI.

### Decision Thresholds

| Score Range | Decision | Pipeline Effect |
|---|---|---|
| 0 - 49 | PASS | Pipeline succeeds |
| 50 - 74 | WARN | Pipeline succeeds with warning |
| 75 - 100 | FAIL | Pipeline shows warning (allow_failure: true) |

### Fallback Behavior

If the Bedrock Agent is completely unavailable, the system falls back to purely deterministic scoring. The pipeline never breaks due to AI outages.

---

## Key Design Decisions

### Why Self-Hosted GitLab?

For a POC, self-hosted GitLab CE via Docker Compose gives full control over CI/CD configuration, runner setup, and API access without SaaS limitations. The Docker executor runs jobs in isolated containers with the Python 3.12 image.

### Why API Gateway + Lambda (Not Direct Bedrock Calls)?

Putting Bedrock behind API Gateway + Lambda provides:
- **API key authentication** -- GitLab runners don't need AWS credentials
- **Retry and fallback logic** -- Centralized in the Lambda, not scattered across CI scripts
- **Response contract enforcement** -- Lambda validates and normalizes agent output
- **Cost control** -- Usage plans on API Gateway

### Why Deterministic + AI Hybrid Scoring?

Pure AI scoring is unreliable -- the model might return a low score when tests are actually failing. The deterministic baseline ensures hard signals always surface. The AI adds nuance by detecting code smells, architectural issues, and patterns that static analysis misses.

### Why allow_failure on Agent Review?

For a POC, blocking merges on AI judgement is too aggressive. The risk score and comments give reviewers information; the reviewer makes the final call. In production, you might enforce the gate on the deterministic baseline only.

---

## Running It Yourself

### Prerequisites
- Docker & Docker Compose
- AWS CLI configured with Bedrock access (us-west-2)
- Node.js + AWS CDK CLI
- Python 3.12

### Quick Start

```bash
# 1. Start GitLab
cd infra && docker compose -f docker-compose.gitlab.yml up -d

# 2. Deploy AWS stack
cd infra/cdk && cdk deploy --parameters AgentGatewayApiKeyValue=your-key

# 3. Configure GitLab CI variables
#    AGENT_GATEWAY_URL = <from CDK output>
#    AGENT_GATEWAY_API_KEY = your-key
#    GITLAB_API_TOKEN = <personal access token>

# 4. Push code and open an MR
git checkout -b feature-branch
# make changes
git push -u origin feature-branch
# Open MR in GitLab UI
```

---

## What's Next: Truly Agentic Test Generation

The current test generation is passive -- the CI script sends the diff and hopes the agent generates good tests. The agent never sees full file content, so it can miss functions that weren't in the diff.

The next evolution makes the agent **truly agentic** with Bedrock Agent Action Groups:

- **`read_file` tool** -- Agent can request full source of any changed file via S3
- **`list_functions` tool** -- Agent can AST-parse files to discover all functions
- **S3-backed file serving** -- CI uploads changed files to S3, agent tools read from S3
- **On-demand exploration** -- Agent decides which files to inspect, calls tools as needed

This transforms the agent from a passive text processor into an active code explorer that can generate comprehensive tests covering all functions, not just the ones visible in the diff.

---

## Conclusion

This project demonstrates that AI agents can be meaningfully integrated into CI/CD pipelines today -- not as replacements for existing tools, but as an intelligent layer that synthesizes their outputs into actionable insights.

The key principles that made this work:

1. **Always have a fallback** -- AI is unreliable; deterministic fallbacks ensure the pipeline never breaks
2. **Augment, don't replace** -- Ruff, pytest, and bandit still do the heavy lifting; the agent adds judgement
3. **Infrastructure as code** -- The entire AWS stack deploys with a single `cdk deploy`
4. **Contract enforcement** -- Strict JSON schemas with retry logic and response validation
5. **Information, not gates** -- Risk scores inform reviewers; they don't block merges (yet)

The full source code is available in the repository, and the AWS stack can be deployed in minutes with CDK.

---

*Built with GitLab CI, AWS Lambda, Amazon Bedrock Agent (Nova Pro), API Gateway, and AWS CDK.*
