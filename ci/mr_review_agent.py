import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from urllib.parse import quote

RISK_FAIL_THRESHOLD = 75
RISK_WARN_THRESHOLD = 50
SUMMARY_NOTE_MARKER = "<!-- ci-mr-summary -->"


def read_text(path: str) -> str:
    file_path = Path(path)
    if not file_path.exists():
        return ""
    return file_path.read_text(encoding="utf-8")


def collect_payload() -> dict:
    changed_files = [
        line.strip()
        for line in read_text("artifacts/changed_files.txt").splitlines()
        if line.strip()
    ]
    return {
        "task": "mr_review",
        "project": os.getenv("CI_PROJECT_PATH", "local-poc"),
        "branch": os.getenv("CI_COMMIT_REF_NAME", "local"),
        "commit": os.getenv("CI_COMMIT_SHA", "unknown"),
        "lint": read_text("artifacts/lint.txt"),
        "tests": read_text("artifacts/test.txt"),
        "security": read_text("artifacts/security.txt"),
        "diff": read_text("artifacts/changes.diff")[:40_000],
        "changed_files": changed_files,
    }


# ---------------------------------------------------------------------------
# GitLab API helpers
# ---------------------------------------------------------------------------

def _gitlab_request(method: str, url: str, token: str, body: dict | None = None) -> dict:
    headers = {
        "Content-Type": "application/json",
        "PRIVATE-TOKEN": token,
    }
    data = json.dumps(body).encode("utf-8") if body else None
    req = Request(url=url, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        print(f"GitLab API {method} {url} -> HTTP {exc.code}: {detail}")
        return {}
    except URLError as exc:
        print(f"GitLab API connection error: {exc}")
        return {}


def post_mr_note(api_base: str, project_id: str, mr_iid: str, token: str, body: str) -> None:
    encoded_project = quote(project_id, safe="")
    url = f"{api_base}/projects/{encoded_project}/merge_requests/{mr_iid}/notes"
    _gitlab_request("POST", url, token, {"body": body})


def list_mr_notes(api_base: str, project_id: str, mr_iid: str, token: str) -> list[dict]:
    encoded_project = quote(project_id, safe="")
    url = f"{api_base}/projects/{encoded_project}/merge_requests/{mr_iid}/notes"
    response = _gitlab_request("GET", url, token)
    if isinstance(response, list):
        return [item for item in response if isinstance(item, dict)]
    return []


def update_mr_note(
    api_base: str,
    project_id: str,
    mr_iid: str,
    note_id: int,
    token: str,
    body: str,
) -> None:
    encoded_project = quote(project_id, safe="")
    url = f"{api_base}/projects/{encoded_project}/merge_requests/{mr_iid}/notes/{note_id}"
    _gitlab_request("PUT", url, token, {"body": body})


def upsert_summary_note(api_base: str, project_id: str, mr_iid: str, token: str, body: str) -> None:
    for note in list_mr_notes(api_base, project_id, mr_iid, token):
        note_id = note.get("id")
        existing_body = note.get("body")
        if isinstance(note_id, int) and isinstance(existing_body, str) and SUMMARY_NOTE_MARKER in existing_body:
            update_mr_note(api_base, project_id, mr_iid, note_id, token, body)
            return
    post_mr_note(api_base, project_id, mr_iid, token, body)


def post_inline_comment(
    api_base: str,
    project_id: str,
    mr_iid: str,
    token: str,
    path: str,
    line: int,
    comment_body: str,
    base_sha: str,
    head_sha: str,
    start_sha: str,
) -> None:
    encoded_project = quote(project_id, safe="")
    url = f"{api_base}/projects/{encoded_project}/merge_requests/{mr_iid}/discussions"
    payload = {
        "body": comment_body,
        "position": {
            "position_type": "text",
            "base_sha": base_sha,
            "head_sha": head_sha,
            "start_sha": start_sha,
            "new_path": path,
            "new_line": line,
        },
    }
    _gitlab_request("POST", url, token, payload)


def get_pipeline_jobs(api_base: str, project_id: str, pipeline_id: str, token: str) -> list[dict]:
    if not pipeline_id:
        return []
    encoded_project = quote(project_id, safe="")
    url = f"{api_base}/projects/{encoded_project}/pipelines/{pipeline_id}/jobs"
    response = _gitlab_request("GET", url, token)
    if isinstance(response, list):
        return [item for item in response if isinstance(item, dict)]
    return []


def build_artifact_links_markdown(
    pipeline_jobs: list[dict],
    project_web_base: str,
    expected_jobs: list[str],
) -> str:
    if not pipeline_jobs:
        return "\n\n### Artifacts\nNo pipeline job metadata available for artifact links."

    rows: list[str] = []
    by_name: dict[str, dict] = {
        str(job.get("name")): job
        for job in pipeline_jobs
        if isinstance(job.get("name"), str)
    }

    for job_name in expected_jobs:
        job = by_name.get(job_name)
        if not job:
            rows.append(f"| {job_name} | not found in pipeline | - |")
            continue

        status = str(job.get("status", "unknown"))
        job_id = job.get("id")
        if isinstance(job_id, int):
            browse_url = f"{project_web_base}/-/jobs/{job_id}/artifacts/browse"
            browse = f"[Browse artifacts]({browse_url})"
        else:
            browse = "-"
        rows.append(f"| {job_name} | {status} | {browse} |")

    table = "\n".join(rows)
    return (
        "\n\n### Artifacts"
        "\n| Job | Status | Artifacts |"
        "\n|---|---|---|"
        f"\n{table}"
    )


# ---------------------------------------------------------------------------
# Summary formatting
# ---------------------------------------------------------------------------

def build_summary_markdown(result: dict, artifacts_md: str) -> str:
    risk_score = result.get("risk_score", "N/A")
    decision = result.get("decision", "UNKNOWN")
    reason = result.get("reason", "")
    summary = result.get("summary", {})
    drivers = result.get("risk_drivers", [])

    badge = "PASS" if decision == "PASS" else "FAIL"
    score_line = f"**Risk Score: {risk_score}/100** | Decision: **{badge}**"

    drivers_md = ""
    if drivers:
        rows = "\n".join(
            f"| {d.get('label', '')} | {d.get('weight', 0)} |"
            for d in drivers
            if isinstance(d, dict)
        )
        drivers_md = f"\n\n### Risk Drivers\n| Factor | Weight |\n|---|---|\n{rows}"

    summary_md = ""
    if summary and isinstance(summary, dict):
        summary_md = (
            f"\n\n### Review Summary"
            f"\n**What changed:** {summary.get('what_changed', 'N/A')}"
            f"\n\n**Top risk factors:** {summary.get('top_risk_factors', 'N/A')}"
            f"\n\n**Test evidence:** {summary.get('test_evidence', 'N/A')}"
            f"\n\n**Suggested modifications:** {summary.get('suggested_modifications', 'N/A')}"
            f"\n\n**Merge recommendation:** {summary.get('merge_recommendation', 'N/A')}"
        )

    return (
        f"{SUMMARY_NOTE_MARKER}\n"
        f"## MR Agent Review\n\n{score_line}\n\n{reason}"
        f"{drivers_md}{summary_md}"
        f"{artifacts_md}"
        f"\n\n---\n*Generated by CI pipeline agent*"
    )


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    endpoint = os.getenv("AGENT_GATEWAY_URL")
    if not endpoint:
        print("Missing required env var: AGENT_GATEWAY_URL")
        return 2

    # GitLab API context — CI_API_V4_URL uses external_url which may be
    # localhost (unreachable from runner job containers). Replace with
    # host.docker.internal so the container can reach the host-mapped port.
    api_base = os.getenv("CI_API_V4_URL", "")
    if "://localhost" in api_base:
        api_base = api_base.replace("://localhost", "://host.docker.internal")
    project_id = os.getenv("CI_PROJECT_ID", "") or os.getenv("CI_PROJECT_PATH", "")
    mr_iid = os.getenv("CI_MERGE_REQUEST_IID", "")
    gitlab_token = os.getenv("GITLAB_API_TOKEN") or os.getenv("CI_JOB_TOKEN", "")
    base_sha = os.getenv("CI_MERGE_REQUEST_DIFF_BASE_SHA", "")
    head_sha = os.getenv("CI_COMMIT_SHA", "")
    start_sha = os.getenv("CI_MERGE_REQUEST_SOURCE_BRANCH_SHA", "") or head_sha
    pipeline_id = os.getenv("CI_PIPELINE_ID", "")
    project_web_url = os.getenv("CI_PROJECT_URL", "")

    can_post_comments = bool(api_base and project_id and mr_iid and gitlab_token)

    # Call agent gateway
    payload = collect_payload()
    headers: dict[str, str] = {"Content-Type": "application/json"}
    api_key = os.getenv("AGENT_GATEWAY_API_KEY")
    auth_header = os.getenv("AGENT_GATEWAY_AUTH_HEADER", "x-api-key")
    if api_key:
        headers[auth_header] = api_key

    request = Request(
        url=endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )

    try:
        with urlopen(request, timeout=120) as response:
            body = response.read().decode("utf-8")
    except HTTPError as exc:
        error_body = exc.read().decode("utf-8", errors="replace")
        if exc.code == 409:
            print(f"Gateway returned decision via HTTP {exc.code}; continuing with response body.")
            body = error_body
        else:
            print(f"Gateway HTTP error {exc.code}: {error_body}")
            return 1
    except URLError as exc:
        print(f"Gateway connection error: {exc}")
        return 1

    try:
        result = json.loads(body)
    except Exception as exc:
        print(f"Invalid gateway response: {exc}\nRaw body: {body}")
        return 1

    # Parse response
    decision = str(result.get("decision", "FAIL")).upper()
    risk_score_raw = result.get("risk_score", 100)
    try:
        risk_score = int(risk_score_raw)
    except (TypeError, ValueError):
        risk_score = 100
    inline_comments = result.get("inline_comments", [])
    if not isinstance(inline_comments, list):
        inline_comments = []

    print(json.dumps({
        "decision": decision,
        "risk_score": risk_score,
        "reason": result.get("reason"),
    }, indent=2))

    # Save artifact
    artifact_path = Path("artifacts/mr_review_result.json")
    artifact_path.parent.mkdir(parents=True, exist_ok=True)
    artifact_path.write_text(
        json.dumps({
            "decision": decision,
            "risk_score": risk_score,
            "risk_drivers": result.get("risk_drivers", []),
            "summary": result.get("summary", {}),
        }, indent=2),
        encoding="utf-8",
    )

    # Post MR comments
    if can_post_comments:
        if base_sha and head_sha:
            for comment in inline_comments:
                if not isinstance(comment, dict):
                    continue
                path = str(comment.get("path", ""))
                cbody = str(comment.get("body", ""))
                line_raw = comment.get("line")
                if not (path and cbody and line_raw is not None):
                    continue
                try:
                    line_int = int(line_raw)
                except (TypeError, ValueError):
                    continue
                post_inline_comment(
                    api_base, project_id, mr_iid, gitlab_token,
                    path, line_int, cbody, base_sha, head_sha, start_sha,
                )

        pipeline_jobs = get_pipeline_jobs(api_base, project_id, pipeline_id, gitlab_token)
        artifacts_md = build_artifact_links_markdown(
            pipeline_jobs,
            project_web_url,
            [
                "detect_changes",
                "generate_tests",
                "validate_generated_tests",
                "persist_generated_tests",
                "lint",
                "unit_test",
                "security_scan",
                "mr_review",
            ],
        )
        summary_body = build_summary_markdown(result, artifacts_md)
        upsert_summary_note(api_base, project_id, mr_iid, gitlab_token, summary_body)
    else:
        print("GitLab API vars not set — skipping MR comment posting.")
        print(build_summary_markdown(result, ""))

    # Risk gate
    if risk_score >= RISK_FAIL_THRESHOLD:
        print(f"Risk score {risk_score} >= {RISK_FAIL_THRESHOLD}: FAIL")
        return 1
    if risk_score >= RISK_WARN_THRESHOLD:
        print(f"Risk score {risk_score} >= {RISK_WARN_THRESHOLD}: WARNING (allowed)")
    else:
        print(f"Risk score {risk_score} < {RISK_WARN_THRESHOLD}: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
