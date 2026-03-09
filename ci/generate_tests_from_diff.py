import json
import os
import re
import sys
from ast import FunctionDef, parse
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def read_text(path: str) -> str:
    file_path = Path(path)
    if not file_path.exists():
        return ""
    return file_path.read_text(encoding="utf-8")


def safe_test_path(path: str, index: int) -> str:
    normalized = path.replace("\\", "/")
    if normalized.startswith("tests/generated/") and normalized.endswith(".py"):
        return normalized
    slug = re.sub(r"[^a-zA-Z0-9_]+", "_", normalized).strip("_") or f"case_{index}"
    return f"tests/generated/test_generated_{slug}.py"


def normalize_test_content(content: str) -> str:
    normalized = content
    normalized = re.sub(r"==\s*True\b", "", normalized)
    normalized = re.sub(r"==\s*False\b", " is False", normalized)
    normalized = re.sub(r"\s+\n", "\n", normalized)
    if not normalized.endswith("\n"):
        normalized += "\n"
    return normalized


def cleanup_stale_generated_tests(generated_now: list[str], output_dir: Path) -> None:
    keep = {path.replace("\\", "/") for path in generated_now}
    for path in output_dir.glob("test_*.py"):
        normalized = str(path).replace("\\", "/")
        if normalized not in keep:
            path.unlink(missing_ok=True)


def module_name_from_file(path: str) -> str:
    normalized = path.replace("\\", "/")
    if normalized.endswith(".py"):
        normalized = normalized[:-3]
    return normalized.replace("/", ".")


def fallback_test_content(path: str) -> str:
    source = read_text(path)
    function_names: list[str] = []
    if source:
        try:
            tree = parse(source)
            for node in tree.body:
                if isinstance(node, FunctionDef) and not node.name.startswith("_"):
                    function_names.append(node.name)
        except SyntaxError:
            function_names = []

    module_name = module_name_from_file(path)
    lines = [
        "import importlib",
        "",
        f"module = importlib.import_module(\"{module_name}\")",
        "",
        "",
        "def test_module_imports() -> None:",
        "    assert module is not None",
    ]
    for name in function_names:
        lines.extend(
            [
                "",
                f"def test_function_exists_{name}() -> None:",
                f"    assert hasattr(module, \"{name}\")",
            ]
        )

    return "\n".join(lines) + "\n"


def main() -> int:
    endpoint = os.getenv("AGENT_GATEWAY_URL")
    if not endpoint:
        print("Missing required env var: AGENT_GATEWAY_URL")
        return 2

    changed_python_files = [
        line.strip()
        for line in read_text("artifacts/changed_python_files.txt").splitlines()
        if line.strip()
    ]
    diff_text = read_text("artifacts/changes.diff")

    output_dir = Path("tests/generated")
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = Path("artifacts/generated_tests_manifest.json")

    if not changed_python_files:
        manifest_path.write_text(json.dumps({"generated": []}, indent=2), encoding="utf-8")
        print("No changed Python files. Skipping test generation.")
        return 0

    payload = {
        "task": "generate_tests",
        "project": os.getenv("CI_PROJECT_PATH", "local-poc"),
        "branch": os.getenv("CI_COMMIT_REF_NAME", "local"),
        "commit": os.getenv("CI_COMMIT_SHA", "unknown"),
        "changed_files": changed_python_files,
        "diff": diff_text[:120000],
    }

    headers = {"Content-Type": "application/json"}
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
        with urlopen(request, timeout=90) as response:
            body = response.read().decode("utf-8")
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        if exc.code == 409:
            print(f"Gateway returned decision via HTTP {exc.code}; continuing with response body.")
            body = detail
        else:
            print(f"Gateway HTTP error {exc.code}: {detail}")
            return 1
    except URLError as exc:
        print(f"Gateway connection error: {exc}")
        return 1

    try:
        result = json.loads(body)
    except Exception as exc:
        print(f"Invalid JSON from gateway: {exc}")
        print(f"Raw body: {body}")
        return 1

    decision = str(result.get("decision", "FAIL")).upper()
    reason = str(result.get("reason", "No reason provided"))
    tests = result.get("tests", [])
    if not isinstance(tests, list):
        print("Invalid payload: tests must be a list")
        return 1

    generated: list[str] = []
    for index, item in enumerate(tests):
        if not isinstance(item, dict):
            continue
        content = item.get("content")
        if not isinstance(content, str) or not content.strip():
            continue
        target_path = safe_test_path(str(item.get("path", "")), index)
        file_path = Path(target_path)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(normalize_test_content(content), encoding="utf-8")
        generated.append(target_path)

    if not generated:
        for index, changed_file in enumerate(changed_python_files):
            if not changed_file.endswith(".py"):
                continue
            if changed_file.startswith("tests/"):
                continue
            target_path = safe_test_path(changed_file, index)
            file_path = Path(target_path)
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.write_text(normalize_test_content(fallback_test_content(changed_file)), encoding="utf-8")
            generated.append(target_path)

    cleanup_stale_generated_tests(generated, output_dir)

    manifest = {
        "decision": decision,
        "reason": reason,
        "generated": generated,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    print(json.dumps(manifest, indent=2))
    if decision != "PASS":
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
