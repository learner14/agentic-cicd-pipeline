import importlib

module = importlib.import_module("ci.mr_review_agent")


def test_module_imports() -> None:
    assert module is not None

def test_function_exists_read_text() -> None:
    assert hasattr(module, "read_text")

def test_function_exists_collect_payload() -> None:
    assert hasattr(module, "collect_payload")

def test_function_exists_post_mr_note() -> None:
    assert hasattr(module, "post_mr_note")

def test_function_exists_list_mr_notes() -> None:
    assert hasattr(module, "list_mr_notes")

def test_function_exists_update_mr_note() -> None:
    assert hasattr(module, "update_mr_note")

def test_function_exists_upsert_summary_note() -> None:
    assert hasattr(module, "upsert_summary_note")

def test_function_exists_post_inline_comment() -> None:
    assert hasattr(module, "post_inline_comment")

def test_function_exists_get_pipeline_jobs() -> None:
    assert hasattr(module, "get_pipeline_jobs")

def test_function_exists_build_artifact_links_markdown() -> None:
    assert hasattr(module, "build_artifact_links_markdown")

def test_function_exists_build_summary_markdown() -> None:
    assert hasattr(module, "build_summary_markdown")

def test_function_exists_main() -> None:
    assert hasattr(module, "main")
