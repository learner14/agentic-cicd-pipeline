import os
import subprocess
from pathlib import Path


def run_git(args: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        check=check,
    )


def resolve_base_ref() -> str:
    target_branch = os.getenv("CI_MERGE_REQUEST_TARGET_BRANCH_NAME", "").strip()
    if target_branch:
        run_git(["fetch", "origin", target_branch], check=False)
        return f"origin/{target_branch}"

    before_sha = os.getenv("CI_COMMIT_BEFORE_SHA", "").strip()
    if before_sha and before_sha != "0" * 40:
        return before_sha

    return "HEAD~1"


def compute_diff(base_ref: str) -> tuple[list[str], str]:
    name_cmd = run_git(["diff", "--name-only", f"{base_ref}...HEAD"], check=False)
    diff_cmd = run_git(["diff", f"{base_ref}...HEAD"], check=False)

    if name_cmd.returncode == 0 and diff_cmd.returncode == 0:
        files = [line.strip() for line in name_cmd.stdout.splitlines() if line.strip()]
        return files, diff_cmd.stdout

    fallback_names = run_git(["diff", "--name-only", "HEAD~1", "HEAD"], check=False)
    fallback_diff = run_git(["diff", "HEAD~1", "HEAD"], check=False)

    files = [line.strip() for line in fallback_names.stdout.splitlines() if line.strip()]
    return files, fallback_diff.stdout


def main() -> int:
    artifacts = Path("artifacts")
    artifacts.mkdir(parents=True, exist_ok=True)

    base_ref = resolve_base_ref()
    changed_files, diff_text = compute_diff(base_ref)
    changed_python_files = [path for path in changed_files if path.endswith(".py")]

    (artifacts / "changed_files.txt").write_text("\n".join(changed_files), encoding="utf-8")
    (artifacts / "changed_python_files.txt").write_text(
        "\n".join(changed_python_files),
        encoding="utf-8",
    )
    (artifacts / "changes.diff").write_text(diff_text, encoding="utf-8")

    print(f"Base ref: {base_ref}")
    print(f"Changed files: {len(changed_files)}")
    print(f"Changed Python files: {len(changed_python_files)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
