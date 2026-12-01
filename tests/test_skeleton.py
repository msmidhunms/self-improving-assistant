import importlib

import pytest


@pytest.mark.parametrize(
    "name", ["core", "llm", "orchestrator", "channels", "tools", "web", "evals"]
)
def test_package_imports(name):
    importlib.import_module(name)
