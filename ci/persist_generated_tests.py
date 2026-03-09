import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote


def run(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, check=check, text=True, capture_output=True)


def has_generated_changes() -> bool:
    result = run(
        ["git", "status", "--porcelain", "--untracked-files=all", "tests/generated"],
        check=False,
    )
    return bool(result.stdout.strip())


def build_push_remote_url() -> str:
    project_url = os.getenv("CI_PROJECT_URL", "")
    push_token = os.getenv("GITLAB_PUSH_TOKEN", "")
    push_user = os.getenv("GITLAB_PUSH_USER", "oauth2")

    if not project_url or not push_token:
        return ""

    repo_url = f"{project_url}.git"
    if "localhost" in repo_url:
        repo_url = repo_url.replace("localhost", "host.docker.internal")

    safe_user = quote(push_user, safe="")
    safe_token = quote(push_token, safe="")

    if repo_url.startswith("http://"):
        return repo_url.replace("http://", f"http://{safe_user}:{safe_token}@", 1)
    if repo_url.startswith("https://"):
        return repo_url.replace("https://", f"https://{safe_user}:{safe_token}@", 1)
    return ""


def main() -> int:
    source_branch = os.getenv("CI_MERGE_REQUEST_SOURCE_BRANCH_NAME", "").strip()
    if not source_branch:
        print("Not an MR pipeline context; skipping generated test commit.")
        return 0

    generated_dir = Path("tests/generated")
    if not generated_dir.exists():
        print("No generated tests directory found; skipping.")
        return 0

    if not has_generated_changes():
        print("No generated test changes to commit.")
        return 0

    remote_url = build_push_remote_url()
    if not remote_url:
        print("Missing CI_PROJECT_URL or GITLAB_PUSH_TOKEN; skipping auto-commit.")
        return 0

    run(["git", "config", "user.name", os.getenv("GITLAB_BOT_NAME", "ci-test-bot")])
    run(["git", "config", "user.email", os.getenv("GITLAB_BOT_EMAIL", "ci-test-bot@local")])

    run(["git", "add", "-f", "tests/generated"])

    # Commit only if staged changes exist
    diff_cached = run(["git", "diff", "--cached", "--quiet"], check=False)
    if diff_cached.returncode == 0:
        print("No staged generated-test changes after add; skipping commit.")
        return 0

    message = os.getenv(
        "GENERATED_TESTS_COMMIT_MESSAGE",
        "chore(ci): add generated tests [skip ci]",
    )
    run(["git", "commit", "-m", message])

    push_result = run(["git", "push", remote_url, f"HEAD:{source_branch}"], check=False)
    if push_result.returncode != 0:
        print("Failed to push generated tests commit.")
        print(push_result.stdout)
        print(push_result.stderr)
        return 1

    print("Generated tests committed and pushed successfully.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
