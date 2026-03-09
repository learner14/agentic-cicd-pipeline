import ast
import json
import sys
from pathlib import Path


BANNED_MODULES = {"requests", "httpx", "urllib3", "random"}
BANNED_CALL_NAMES = {"sleep"}


def validate_file(path: Path) -> list[str]:
    errors: list[str] = []
    if not path.exists():
        return [f"Missing generated test file: {path}"]

    source = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [f"Syntax error in {path}: {exc}"]

    assertion_count = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert):
            assertion_count += 1
        elif isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                if top in BANNED_MODULES:
                    errors.append(f"Banned import '{alias.name}' in {path}")
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                top = node.module.split(".")[0]
                if top in BANNED_MODULES:
                    errors.append(f"Banned import '{node.module}' in {path}")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in BANNED_CALL_NAMES:
                errors.append(f"Banned call '{node.func.id}' in {path}")
            if isinstance(node.func, ast.Attribute):
                if node.func.attr.startswith("assert"):
                    assertion_count += 1
                if node.func.attr in {"skip", "xfail"}:
                    errors.append(f"Skipping tests is not allowed in generated tests: {path}")
                if node.func.attr in BANNED_CALL_NAMES:
                    errors.append(f"Banned call '{node.func.attr}' in {path}")

    if assertion_count == 0:
        errors.append(f"No assertions found in {path}")

    return errors


def main() -> int:
    manifest_path = Path("artifacts/generated_tests_manifest.json")
    if not manifest_path.exists():
        print("No generated test manifest found. Skipping validation.")
        return 0

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    generated = manifest.get("generated", [])
    if not isinstance(generated, list):
        print("Invalid manifest format: generated must be a list")
        return 1

    all_errors: list[str] = []
    for raw_path in generated:
        path = Path(str(raw_path))
        if not str(path).startswith("tests/generated/"):
            all_errors.append(f"Generated path outside tests/generated/: {path}")
            continue
        all_errors.extend(validate_file(path))

    if all_errors:
        for error in all_errors:
            print(error)
        return 1

    print(f"Validated generated tests: {len(generated)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
