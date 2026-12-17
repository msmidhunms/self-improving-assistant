import os

import pytest

from core import memory_setup, vault


@pytest.fixture(autouse=True)
def isolated_vault(tmp_path, monkeypatch):
    """No test reads or writes the real vault in the home folder."""
    monkeypatch.setenv("ASSISTANT_VAULT", str(tmp_path / "vault-for-tests" / "vault.json"))
    vault._cache.clear()


@pytest.fixture(autouse=True)
def default_memory_settings(monkeypatch):
    """Tests start from the default backend, whatever your own shell sets."""
    monkeypatch.delenv(memory_setup.ENV, raising=False)
    for name in [name for name in os.environ if name.startswith("SWAPKIT__")]:
        monkeypatch.delenv(name)
