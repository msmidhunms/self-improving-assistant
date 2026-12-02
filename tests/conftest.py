import pytest

from core import vault


@pytest.fixture(autouse=True)
def isolated_vault(tmp_path, monkeypatch):
    """No test reads or writes the real vault in the home folder."""
    monkeypatch.setenv("ASSISTANT_VAULT", str(tmp_path / "vault-for-tests" / "vault.json"))
    vault._cache.clear()
