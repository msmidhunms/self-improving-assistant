"""Copying Markdown notes into another backend, without losing or repeating any."""

from datetime import date

import pytest
from swapkit.memory import memories

from core import memory_setup
from core.memory_setup import Memory
from scripts.migrate_memory import main

OLD = date(2026, 1, 2)


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # no settings file of yours is read
    root = tmp_path / "memory"
    for agent, topic in (("assistant", "pets"), ("assistant", "food"), ("_shared/pool", "trip")):
        notes = memories.create("files", directory=str(root / agent))
        notes.save(f"about {topic}", topic, f"{topic} summary", modified=OLD)
    monkeypatch.setenv("SWAPKIT__MEMORY__BACKEND", "sqlite")
    return root


def files(root):
    return {p: p.read_bytes() for p in root.rglob("*") if p.is_file() and "notes" in p.parts}


def test_a_dry_run_changes_nothing(root, capsys):
    before = sorted(root.rglob("*"))
    assert main(["--dry-run"], root) == 0
    assert "would copy: 2 (food, pets)" in capsys.readouterr().out
    assert sorted(root.rglob("*")) == before


def test_notes_are_copied_once_with_summary_and_date(root, capsys):
    before = files(root)
    assert main([], root) == 0
    memory = Memory(root / "assistant")
    assert memory.topics() == ["food", "pets"] and "pets summary" in memory.index()
    assert memory.read("pets") == "about pets\n"
    assert {n.modified for n in memory.notes()} == {OLD}
    assert Memory(root / "_shared" / "pool").topics() == ["trip"]
    capsys.readouterr()

    assert main([], root) == 0
    assert "copied" not in capsys.readouterr().out
    assert memory.read("pets") == "about pets\n"  # nothing appended
    assert files(root) == before


def test_later_changes_in_the_new_backend_win(root, capsys):
    main([], root)
    memory = Memory(root / "assistant")
    memory.delete("food")
    memory.save("a cat now", "pets", replace=True)
    capsys.readouterr()
    main([], root)
    assert "different there, kept: 1 (pets)" in capsys.readouterr().out
    assert memory.topics() == ["pets"] and memory.read("pets") == "a cat now\n"


def test_a_deleted_database_can_be_filled_again(root):
    main([], root)
    (root / "assistant" / "memory.db").unlink()
    main([], root)
    assert Memory(root / "assistant").topics() == ["food", "pets"]


def test_one_bad_note_does_not_stop_the_rest(root, capsys):
    (root / "assistant" / "notes" / "big.md").write_text("x" * 9000)
    assert main([], root) == 1
    assert "failed: 1 (big" in capsys.readouterr().out
    assert Memory(root / "assistant").topics() == ["food", "pets"]


def test_with_the_files_backend_there_is_nothing_to_copy(root, monkeypatch, capsys):
    monkeypatch.setenv("SWAPKIT__MEMORY__BACKEND", "files")
    assert main([], root) == 0
    assert memory_setup.settings()["backend"] == "files"
    assert "already there: 2 (food, pets)" in capsys.readouterr().out
