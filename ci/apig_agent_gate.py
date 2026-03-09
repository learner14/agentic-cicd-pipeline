import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def read_text(path: str) -> str:
    file_path = Path(path)
    if not file_path.exists():
        return ""
    return file_path.read_text(encoding="utf-8")


def collect_payload() -> dict:
    return {
        "project": os.getenv("CI_PROJECT_PATH", "local-poc"),
        "branch": os.getenv("CI_COMMIT_REF_NAME", "local"),
        "commit": os.getenv("CI_COMMIT_SHA", "unknown"),
        "lint": read_text("artifacts/lint.txt"),
        "tests": read_text("artifacts/test.txt"),
        "security": read_text("artifacts/security.txt"),
    }


def parse_result(body: str) -> tuple[str, str]:
    data = json.loads(body)
    decision = str(data.get("decision", "")).upper()
    reason = str(data.get("reason", "No reason provided"))
    return decision, reason


def main() -> int:
    endpoint = os.getenv("AGENT_GATEWAY_URL")
    if not endpoint:
        print("Missing required env var: AGENT_GATEWAY_URL")
        return 2

    payload = json.dumps(collect_payload()).encode("utf-8")
    headers = {"Content-Type": "application/json"}

    api_key = os.getenv("AGENT_GATEWAY_API_KEY")
    auth_header = os.getenv("AGENT_GATEWAY_AUTH_HEADER", "x-api-key")
    if api_key:
        headers[auth_header] = api_key

    request = Request(url=endpoint, data=payload, headers=headers, method="POST")

    try:
        with urlopen(request, timeout=60) as response:
            body = response.read().decode("utf-8")
    except HTTPError as exc:
        error_body = exc.read().decode("utf-8", errors="replace")
        print(f"Gateway HTTP error {exc.code}: {error_body}")
        return 1
    except URLError as exc:
        print(f"Gateway connection error: {exc}")
        return 1

    try:
        decision, reason = parse_result(body)
    except Exception as exc:
        print(f"Invalid gateway response: {exc}")
        print(f"Raw body: {body}")
        return 1

    print(json.dumps({"decision": decision, "reason": reason}, indent=2))
    if decision != "PASS":
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
