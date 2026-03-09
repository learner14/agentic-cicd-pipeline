import json
import os
import re
import uuid

import boto3


REQUIRED_ENV = ["AWS_REGION", "BEDROCK_AGENT_ID", "BEDROCK_AGENT_ALIAS_ID"]


def _response(status_code: int, body: dict) -> dict:
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }


def _extract_completion_text(response: dict) -> str:
    chunks: list[str] = []
    for event in response.get("completion", []):
        chunk = event.get("chunk")
        if not chunk:
            continue
        data = chunk.get("bytes")
        if not data:
            continue
        chunks.append(data.decode("utf-8"))
    return "".join(chunks).strip()


def _fix_content_fields(raw: str) -> str:
    """Fix malformed 'content' string values from Bedrock.

    The agent sometimes returns literal newlines and unescaped quotes
    inside JSON string values (especially in generated test code).
    This function finds "content": "..." spans and properly escapes them.
    """
    def _escape_value(m: re.Match) -> str:
        value = m.group(1)
        escaped = (
            value
            .replace("\\", "\\\\")
            .replace("\n", "\\n")
            .replace("\r", "\\r")
            .replace("\t", "\\t")
            .replace('"', '\\"')
        )
        return f'"content": "{escaped}"'

    # Match "content": " followed by everything up to the closing " that
    # precedes a newline+whitespace+} or newline+whitespace+]
    return re.sub(
        r'"content":\s*"(.*?)"(?=\s*\})',
        _escape_value,
        raw,
        flags=re.DOTALL,
    )


def _parse_agent_json(text: str) -> dict:
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("No JSON object found in Bedrock response")
    raw = text[start : end + 1]
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        try:
            return json.loads(raw, strict=False)
        except json.JSONDecodeError:
            return json.loads(_fix_content_fields(raw))


def _safe_excerpt(text: str, max_len: int = 400) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_len:
        return cleaned
    return f"{cleaned[:max_len]}..."


def _clamp_score(score: int) -> int:
    return max(0, min(100, score))


def _normalize_risk_drivers(drivers: list[dict] | object) -> list[dict]:
    if not isinstance(drivers, list):
        return []
    normalized: list[dict] = []
    for item in drivers:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label", "")).strip()
        if not label:
            continue
        try:
            weight = int(item.get("weight", 0))
        except (TypeError, ValueError):
            weight = 0
        if weight <= 0:
            continue
        normalized.append({"label": label, "weight": weight})
    return normalized


def _merge_risk_drivers(primary: list[dict], secondary: list[dict]) -> list[dict]:
    by_label: dict[str, int] = {}
    for source in (primary, secondary):
        for item in source:
            label = str(item.get("label", "")).strip()
            if not label:
                continue
            try:
                weight = int(item.get("weight", 0))
            except (TypeError, ValueError):
                weight = 0
            if weight <= 0:
                continue
            by_label[label] = by_label.get(label, 0) + weight
    merged = [{"label": label, "weight": weight} for label, weight in by_label.items()]
    merged.sort(key=lambda item: int(item["weight"]), reverse=True)
    return merged


def _rescale_risk_drivers(drivers: list[dict], target_score: int) -> list[dict]:
    score = _clamp_score(target_score)
    if score == 0:
        return []
    if not drivers:
        return [{"label": "General change complexity", "weight": score}]

    total = sum(int(item.get("weight", 0)) for item in drivers)
    if total <= 0:
        return [{"label": "General change complexity", "weight": score}]

    scaled: list[dict] = []
    allocated = 0
    for item in drivers[:-1]:
        label = str(item.get("label", "")).strip()
        raw_weight = int(item.get("weight", 0))
        scaled_weight = max(0, round(raw_weight * score / total))
        if scaled_weight > 0:
            scaled.append({"label": label, "weight": scaled_weight})
            allocated += scaled_weight

    last_label = str(drivers[-1].get("label", "General change complexity")).strip() or "General change complexity"
    remainder = max(0, score - allocated)
    if remainder > 0:
        scaled.append({"label": last_label, "weight": remainder})

    scaled.sort(key=lambda item: int(item["weight"]), reverse=True)
    return scaled


def _top_risk_factors(drivers: list[dict], max_items: int = 3) -> str:
    if not drivers:
        return "No significant risk factors detected"
    parts = [
        f"{item.get('label', 'Unknown')} ({item.get('weight', 0)})"
        for item in drivers[:max_items]
    ]
    return "; ".join(parts)


def _count_pattern(text: str, pattern: str) -> int:
    match = re.search(pattern, text, flags=re.IGNORECASE)
    if not match:
        return 0
    try:
        return int(match.group(1))
    except (IndexError, ValueError, TypeError):
        return 0


def _compute_deterministic_mr_risk(payload: dict) -> tuple[int, list[dict], dict]:
    lint = str(payload.get("lint", ""))
    tests = str(payload.get("tests", ""))
    security = str(payload.get("security", ""))
    diff = str(payload.get("diff", ""))
    changed_files = payload.get("changed_files", [])
    if not isinstance(changed_files, list):
        changed_files = []

    drivers: list[dict] = []

    def add_driver(label: str, weight: int) -> None:
        if weight > 0:
            drivers.append({"label": label, "weight": weight})

    failed_tests = _count_pattern(tests, r"(\d+)\s+failed")
    errored_tests = _count_pattern(tests, r"(\d+)\s+error")
    if failed_tests > 0:
        add_driver("Failing unit tests", min(45, 20 + failed_tests * 5))
    if errored_tests > 0:
        add_driver("Test execution errors", min(35, 15 + errored_tests * 5))

    lint_violations = _count_pattern(lint, r"Found\s+(\d+)\s+error")
    if lint_violations > 0:
        add_driver("Lint violations", min(25, 8 + lint_violations))

    high_issues = _count_pattern(security, r"high\D+(\d+)")
    medium_issues = _count_pattern(security, r"medium\D+(\d+)")
    critical_mentions = len(re.findall(r"\bcritical\b", security, flags=re.IGNORECASE))
    if high_issues > 0:
        add_driver("High-severity security findings", min(50, 25 + high_issues * 8))
    if medium_issues > 0:
        add_driver("Medium-severity security findings", min(20, 8 + medium_issues * 4))
    if critical_mentions > 0 and high_issues == 0:
        add_driver("Critical security signals", 45)

    security_lower = security.lower()
    if (
        "vulnerability" in security_lower
        and "no known vulnerabilities found" not in security_lower
    ):
        add_driver("Dependency vulnerability alerts", 20)

    diff_lines = diff.count("\n")
    if diff_lines > 1500:
        add_driver("Large code change set", 15)
    elif diff_lines > 700:
        add_driver("Moderate code change set", 8)

    file_count = len(changed_files)
    if file_count > 25:
        add_driver("Many files modified", 10)
    elif file_count > 10:
        add_driver("Several files modified", 5)

    if any(str(path).startswith(("infra/", "lambda/", ".gitlab-ci")) for path in changed_files):
        add_driver("CI/infra surface changed", 8)

    normalized = _normalize_risk_drivers(drivers)
    raw_score = sum(int(item.get("weight", 0)) for item in normalized)
    risk_score = _clamp_score(raw_score)
    normalized = _rescale_risk_drivers(normalized, risk_score)

    test_evidence = "No test failures detected"
    if failed_tests > 0 or errored_tests > 0:
        test_evidence = f"{failed_tests} failed, {errored_tests} errors in test results"

    summary = {
        "what_changed": f"{file_count} changed files in MR payload",
        "top_risk_factors": _top_risk_factors(normalized),
        "test_evidence": test_evidence,
        "suggested_modifications": (
            "Address failing checks and security findings before merge"
            if risk_score >= 50
            else "No critical modifications required from deterministic checks"
        ),
        "merge_recommendation": (
            "Hold merge until risks are resolved"
            if risk_score >= 75
            else "Merge allowed with reviewer confirmation"
        ),
    }
    return risk_score, normalized, summary


MAX_RETRIES = 2


def _invoke_agent(region: str, agent_id: str, alias_id: str, prompt: dict) -> dict:
    client = boto3.client("bedrock-agent-runtime", region_name=region)
    last_error: Exception | None = None

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            bedrock_response = client.invoke_agent(
                agentId=agent_id,
                agentAliasId=alias_id,
                sessionId=str(uuid.uuid4()),
                inputText=json.dumps(prompt),
            )

            completion_text = _extract_completion_text(bedrock_response)
            if not completion_text:
                raise ValueError("Empty Bedrock response")

            try:
                return _parse_agent_json(completion_text)
            except Exception as exc:
                excerpt = _safe_excerpt(completion_text)
                raise ValueError(
                    f"{exc}; Bedrock response excerpt: {excerpt}"
                ) from exc
        except Exception as exc:
            last_error = exc
            if attempt < MAX_RETRIES:
                continue
            raise last_error


def lambda_handler(event, _context):
    missing = [key for key in REQUIRED_ENV if not os.getenv(key)]
    if missing:
        return _response(500, {"error": f"Missing Lambda env vars: {', '.join(missing)}"})

    try:
        raw_body = event.get("body") or "{}"
        body = json.loads(raw_body) if isinstance(raw_body, str) else raw_body
    except Exception:
        return _response(400, {"error": "Invalid JSON body"})

    region = os.environ["AWS_REGION"]
    agent_id = os.environ["BEDROCK_AGENT_ID"]
    alias_id = os.environ["BEDROCK_AGENT_ALIAS_ID"]

    task = str(body.get("task", "quality_gate"))

    if task == "generate_tests":
        prompt = {
            "project": body.get("project", "unknown"),
            "branch": body.get("branch", "unknown"),
            "commit": body.get("commit", "unknown"),
            "changed_files": body.get("changed_files", []),
            "diff": body.get("diff", ""),
            "instruction": (
                "CRITICAL: You MUST respond with valid JSON and nothing else. "
                "No markdown, no explanation, no code fences. "
                "Schema: "
                '{"decision":"PASS|FAIL","reason":"short reason","tests":[{"path":"tests/generated/test_<module>.py","content":"<full python test code>"}]}. '
                "If you cannot generate tests, return: "
                '{"decision":"PASS","reason":"No testable changes","tests":[]}. '
                "Rules: deterministic tests only, no network calls, no sleeps, at least one assert per test function."
            ),
        }
        try:
            result = _invoke_agent(region, agent_id, alias_id, prompt)
            decision = str(result.get("decision", "FAIL")).upper()
            reason = str(result.get("reason", "No reason provided"))
            tests = result.get("tests", [])
            if not isinstance(tests, list):
                tests = []
        except Exception as exc:
            decision = "PASS"
            reason = f"Agent unavailable ({exc}); skipping test generation"
            tests = []

        status_code = 200 if decision == "PASS" else 409
        return _response(status_code, {"decision": decision, "reason": reason, "tests": tests})

    if task == "mr_review":
        baseline_score, baseline_drivers, baseline_summary = _compute_deterministic_mr_risk(body)
        prompt = {
            "project": body.get("project", "unknown"),
            "branch": body.get("branch", "unknown"),
            "commit": body.get("commit", "unknown"),
            "lint": body.get("lint", ""),
            "tests": body.get("tests", ""),
            "security": body.get("security", ""),
            "diff": body.get("diff", ""),
            "changed_files": body.get("changed_files", []),
            "instruction": (
                "CRITICAL: You MUST respond with valid JSON and nothing else. "
                "No markdown, no explanation, no code fences. "
                "You are an MR review agent. Analyze code quality, architecture "
                "conformance, and security signals. "
                "Exact schema: "
                '{"decision":"PASS|FAIL","reason":"one-line summary",'
                '"risk_score":<integer 0-100>,'
                '"risk_drivers":[{"label":"<string>","weight":<integer>}],'
                '"summary":{"what_changed":"<string>","top_risk_factors":"<string>",'
                '"test_evidence":"<string>","suggested_modifications":"<string>",'
                '"merge_recommendation":"<string>"},'
                '"inline_comments":[{"path":"<file>","line":<int>,"body":"<string>"}]}. '
                "risk_score 0=clean, 100=critical. "
                "weight per driver should sum to risk_score. "
                "Emit inline_comments only for critical findings. "
                "Mark FAIL for risk_score>=75."
            ),
        }
        try:
            result = _invoke_agent(region, agent_id, alias_id, prompt)
            decision = str(result.get("decision", "FAIL")).upper()
            reason = str(result.get("reason", "No reason provided"))
            risk_score = result.get("risk_score", baseline_score)
            try:
                risk_score = int(risk_score)
            except (TypeError, ValueError):
                risk_score = baseline_score
            risk_score = _clamp_score(max(risk_score, baseline_score))

            model_drivers = _normalize_risk_drivers(result.get("risk_drivers", []))
            risk_drivers = _rescale_risk_drivers(
                _merge_risk_drivers(model_drivers, baseline_drivers),
                risk_score,
            )

            summary = result.get("summary", {})
            if not isinstance(summary, dict):
                summary = {}

            if not str(summary.get("what_changed", "")).strip():
                summary["what_changed"] = baseline_summary["what_changed"]
            if not str(summary.get("top_risk_factors", "")).strip():
                summary["top_risk_factors"] = _top_risk_factors(risk_drivers)
            if not str(summary.get("test_evidence", "")).strip():
                summary["test_evidence"] = baseline_summary["test_evidence"]
            if not str(summary.get("suggested_modifications", "")).strip():
                summary["suggested_modifications"] = baseline_summary["suggested_modifications"]
            if not str(summary.get("merge_recommendation", "")).strip():
                summary["merge_recommendation"] = baseline_summary["merge_recommendation"]

            inline_comments = result.get("inline_comments", [])
            if not isinstance(inline_comments, list):
                inline_comments = []

            if risk_score >= 75:
                decision = "FAIL"
            elif decision not in {"PASS", "FAIL"}:
                decision = "PASS"
        except Exception as exc:
            risk_score = baseline_score
            decision = "FAIL" if risk_score >= 75 else "PASS"
            reason = f"Agent unavailable ({exc}); using deterministic fallback scoring"
            risk_drivers = baseline_drivers
            summary = baseline_summary
            inline_comments = []

        status_code = 200 if decision == "PASS" else 409
        return _response(status_code, {
            "decision": decision,
            "reason": reason,
            "risk_score": risk_score,
            "risk_drivers": risk_drivers,
            "summary": summary,
            "inline_comments": inline_comments,
        })

    prompt = {
        "project": body.get("project", "unknown"),
        "branch": body.get("branch", "unknown"),
        "commit": body.get("commit", "unknown"),
        "lint": body.get("lint", ""),
        "tests": body.get("tests", ""),
        "security": body.get("security", ""),
        "instruction": (
            "CRITICAL: You MUST respond with valid JSON and nothing else. "
            "No markdown, no explanation, no code fences. "
            "You are a CI quality gate agent. "
            "Schema: "
            '{"decision":"PASS|FAIL","reason":"short reason"}. '
            "Mark FAIL for critical/high issues, test failures, or unresolved security findings."
        ),
    }

    try:
        result = _invoke_agent(region, agent_id, alias_id, prompt)
        decision = str(result.get("decision", "FAIL")).upper()
        reason = str(result.get("reason", "No reason provided"))
    except Exception as exc:
        decision = "PASS"
        reason = f"Agent unavailable ({exc}); defaulting to pass"

    status_code = 200 if decision == "PASS" else 409
    return _response(status_code, {"decision": decision, "reason": reason})
