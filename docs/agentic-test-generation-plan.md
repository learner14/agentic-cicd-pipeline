# Agentic Test Generation: Action Group Tools for Bedrock Agent

## Context

Currently the test generation is **passive** — the CI script dumps the diff into the prompt and hopes the agent generates good tests. The agent never sees full file content, so it misses functions that weren't in the diff. We make the agent **truly agentic** by giving it tools (`read_file`, `list_functions`) to inspect the repo on-demand via S3.

## Architecture

```
CI Pipeline                          AWS
─────────                            ───
1. Read changed files locally
2. Call API Gateway with file_sources ──► Main Lambda
                                           ├─ Upload files to S3 (session-scoped)
                                           ├─ Invoke Bedrock Agent
                                           │    ├─ Agent: "list_functions(app/main.py)"
                                           │    │   └─► Action Lambda → S3 → AST parse → [add, multiply, main]
                                           │    ├─ Agent: "read_file(app/main.py)"
                                           │    │   └─► Action Lambda → S3 → full source
                                           │    └─ Agent generates tests for ALL functions
                                           └─ Return JSON response
```

## Files to Change

| File | Action | Description |
|---|---|---|
| `lambda/action_group_handler.py` | CREATE | Handles `read_file` and `list_functions` tool calls from agent, reads from S3 |
| `lambda/bedrock_agent_handler.py` | MODIFY | Upload `file_sources` to S3, pass `session_id` in prompt, update instruction |
| `infra/cdk/stacks/agent_gate_stack.py` | MODIFY | Add S3 bucket, action group Lambda, `CfnAgentActionGroup`, IAM permissions |
| `ci/generate_tests_from_diff.py` | MODIFY | Read full source of changed files, send `file_sources` in payload |
| `requirements-dev.txt` | MODIFY | Add `pytest-cov` |
| `.gitlab-ci.yml` | MODIFY | Add `--cov` flags and coverage report |

## Implementation Steps

### 1. Create Action Group Lambda (`lambda/action_group_handler.py`)
- Handles Bedrock Agent action group invocations
- Routes by `function` name: `read_file` or `list_functions`
- `read_file(session_id, path)`: Get object from S3 `<bucket>/<session_id>/<path>`, return content
- `list_functions(session_id, path)`: Get from S3, parse with `ast` module, return `[{name, type, lineno, signature}]`
- Returns response in Bedrock Agent action group Lambda format

### 2. Update Main Lambda (`lambda/bedrock_agent_handler.py`)
- In `generate_tests` task: read `file_sources` from body, upload each to S3 `<bucket>/<session_id>/<path>`
- Update prompt to instruct agent to use tools before generating tests
- Pass `session_id` + `changed_files` list so agent knows what files are available

### 3. Update CDK Stack (`infra/cdk/stacks/agent_gate_stack.py`)
- S3 bucket with 1-day lifecycle expiration
- Action group Lambda (Python 3.12, S3 read access)
- `CfnAgentActionGroup` with OpenAPI spec defining both tools
- Grant main Lambda S3 PutObject, action Lambda S3 GetObject
- Grant agent role permission to invoke action Lambda
- Pass bucket name as env var to both Lambdas

### 4. Update CI Script (`ci/generate_tests_from_diff.py`)
- Read full source of each changed Python file from the checked-out repo
- Send as `file_sources: {"app/main.py": "def add(...)..."}` in payload

### 5. Add Coverage Reporting
- `pytest-cov` in `requirements-dev.txt`
- `--cov=app --cov-report=term-missing --cov-report=xml:artifacts/coverage.xml` in unit_test job
- GitLab coverage report artifact
- Keep existing trigger rules (merge_request_event only for test generation)

## Verification
1. Deploy CDK stack
2. Push to feature branch, trigger MR pipeline
3. Check `generate_tests` job — agent should call tools and generate tests for all functions
4. Check `unit_test` job — should show coverage %
