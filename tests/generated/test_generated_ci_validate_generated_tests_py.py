import importlib

module = importlib.import_module("ci.validate_generated_tests")


def test_module_imports() -> None:
    assert module is not None

def test_function_exists_validate_file() -> None:
    assert hasattr(module, "validate_file")

def test_function_exists_main() -> None:
    assert hasattr(module, "main")
