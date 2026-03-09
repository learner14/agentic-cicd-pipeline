import importlib
module = importlib.import_module("lambda.bedrock_agent_handler")
def test_module_imports() -> None:
    assert module is not None
def test_function_exists_lambda_handler() -> None:
    assert hasattr(module, "lambda_handler")
