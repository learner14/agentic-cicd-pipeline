import json
import os
import sys
import uuid
from pathlib import Path

import boto3


REQUIRED_ENV = ["AWS_REGION", "BEDROCK_AGENT_ID", "BEDROCK_AGENT_ALIAS_ID"]


def read_text(path: str) -> str:
    file_path = Path(path)
    if not file_path.exists():
        return ""
    return file_path.read_text(encoding="utf-8")


def collect_signal_payload() -> dict:
    return {
        "project": os.getenv("CI_PROJECT_PATH", "local-poc"),
        "branch": os.getenv("CI_COMMIT_REF_NAME", "local"),
        "commit": os.getenv("CI_COMMIT_SHA", "unknown"),
        "lint": read_text("artifacts/lint.txt"),
        "tests": read_text("artifacts/test.txt"),
        "security": read_text("artifacts/security.txt"),
        "instruction": (
            "You are a CI quality gate agent. "
            "Return JSON only with schema: "
            '{"decision":"PASS|FAIL","reason":"short reason"}. '
            "Mark FAIL for critical/high issues, test failures, or unresolved security findings."
        ),
    }


def extract_completion_text(response: dict) -> str:
    chunks: list[str] = []
    for event in response.get("completion", []):
        chunk = event.get("chunk")
        if not chunk:
            continue
        raw = chunk.get("bytes")
        if not raw:
            continue
        chunks.append(raw.decode("utf-8"))
    return "".join(chunks).strip()


def parse_agent_json(text: str) -> dict:
    # Agent responses can include extra prose around JSON.
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError(f"No JSON object found in response: {text}")
    return json.loads(text[start : end + 1])


def main() -> int:
    missing = [key for key in REQUIRED_ENV if not os.getenv(key)]
    if missing:
        print(f"Missing required env vars: {', '.join(missing)}")
        return 2

    region = os.environ["AWS_REGION"]
    agent_id = os.environ["BEDROCK_AGENT_ID"]
    alias_id = os.environ["BEDROCK_AGENT_ALIAS_ID"]

    payload = collect_signal_payload()
    input_text = json.dumps(payload)

    client = boto3.client("bedrock-agent-runtime", region_name=region)
    response = client.invoke_agent(
        agentId=agent_id,
        agentAliasId=alias_id,
        sessionId=str(uuid.uuid4()),
        inputText=input_text,
    )

    completion_text = extract_completion_text(response)
    if not completion_text:
        print("Bedrock Agent returned empty completion.")
        return 1

    try:
        result = parse_agent_json(completion_text)
    except Exception as exc:
        print(f"Failed to parse agent response as JSON: {exc}")
        print(f"Raw completion: {completion_text}")
        return 1

    decision = str(result.get("decision", "")).upper()
    reason = result.get("reason", "No reason provided")
    print(json.dumps({"decision": decision, "reason": reason}, indent=2))

    if decision != "PASS":
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
