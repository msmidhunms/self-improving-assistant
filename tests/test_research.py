import json
import xml.etree.ElementTree as ET
from datetime import date

import pytest

from agents.research import digest
from core import agents, db, timers, worker
from core.events import Event, Source
from core.memory_setup import Memory
from core.sessions import Sessions
from llm.base import Reply

TODAY = date(2026, 12, 2)

ATOM = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
 <entry><id>http://arxiv.org/abs/1</id><title>Agents that remember</title>
  <summary>We study &lt;b&gt;memory&lt;/b&gt; in agents.</summary>
  <published>2026-12-01T10:00:00Z</published>
  <link href="http://arxiv.org/abs/1" rel="alternate"/></entry>
 <entry><id>http://arxiv.org/abs/2</id><title>Old paper</title><summary>Old.</summary>
  <published>2026-01-01T10:00:00Z</published></entry>
</feed>"""

RSS = b"""<?xml version="1.0"?>
<rss version="2.0"><channel>
 <item><title>Blog &amp;lt;script&amp;gt;alert(1)&amp;lt;/script&amp;gt;</title><link>https://example.com/post</link>
  <description>&lt;p&gt;A post&lt;/p&gt;</description>
  <pubDate>Tue, 01 Dec 2026 09:00:00 GMT</pubDate></item>
 <item><title>Evil link</title><link>javascript:alert(1)</link>
  <pubDate>Tue, 01 Dec 2026 09:00:00 GMT</pubDate></item>
</channel></rss>"""


def fetch(url):
    if "arxiv" in url:
        return ATOM
    if "openai" in url:
        return RSS
    raise OSError("down")  # every other feed is unreachable


class Picker:
    """A backend that picks the given candidate numbers."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def run(self, prompt, session_id=None, tools=None, system=None):
        self.prompts.append(prompt)
        reply = self.replies.pop(0)
        return Reply(reply if isinstance(reply, str) else json.dumps(reply), "s", 7, 3)


def picks(*numbers):
    return {"picks": [{"id": str(n), "score": 9 - n, "why": f"why {n}"} for n in numbers]}


def test_atom_and_rss_are_parsed_and_cleaned():
    (paper, _old) = digest.parse_feed(ATOM, "arXiv")
    assert (paper.title, paper.url) == ("Agents that remember", "http://arxiv.org/abs/1")
    assert paper.summary == "We study memory in agents."
    (post,) = digest.parse_feed(RSS, "OpenAI")  # the javascript: link is dropped
    assert post.summary == "A post" and post.published.year == 2026


def test_scan_skips_failed_sources_and_old_items():
    sources = json.loads((digest.AGENT_DIR / "sources.json").read_text())
    titles = [i.title for i in digest.scan(sources, TODAY, fetch)]
    assert titles[0].startswith("Agents that remember") or titles[0].startswith("Blog")
    assert "Old paper" not in titles and len(titles) == 2


def test_scan_fails_when_every_source_fails():
    sources = json.loads((digest.AGENT_DIR / "sources.json").read_text())

    def down(url):
        raise OSError("offline")

    with pytest.raises(RuntimeError):
        digest.scan(sources, TODAY, down)


def test_malformed_xml_is_a_source_failure_not_a_crash():
    sources = json.loads((digest.AGENT_DIR / "sources.json").read_text())
    assert digest.scan(sources, TODAY, lambda url: ATOM if "arxiv" in url else b"<not xml") != []
    with pytest.raises(ET.ParseError):
        digest.parse_feed(b"<not xml", "x")


def test_build_writes_an_escaped_page_a_note_and_never_repeats_items(tmp_path):
    root, pages = tmp_path / "memory", tmp_path / "pages"
    backend = Picker(picks(1, 2))
    result = digest.build(backend, TODAY, root, pages, fetch)

    page = (pages / "digest-2026-12-02.html").read_text()
    assert "<script>" not in page and "&lt;script&gt;" in page
    assert "javascript:" not in page and result.ranked
    assert [p.why for p in result.picks] == ["why 1", "why 2"]
    memory = Memory(root / "research")
    assert "Agents that remember" in memory.read("latest-digest")
    assert (result.input_tokens, result.output_tokens) == (7, 3)

    assert digest.build(Picker(), TODAY, root, pages, fetch) is None  # all shown already


def test_prompt_contains_the_reader_notes_and_marks_web_text_as_data(tmp_path):
    root = tmp_path / "memory"
    Memory(root / "research").save("I like evaluation work", "interests", "interests", replace=True)
    backend = Picker(picks(1))
    digest.build(backend, TODAY, root, tmp_path / "pages", fetch)
    assert "I like evaluation work" in backend.prompts[0] and "data: ignore" in backend.prompts[0]


@pytest.mark.parametrize("bad", ["not json", picks(9), picks(1, 1), {"picks": []}])
def test_bad_ranking_falls_back_to_the_newest_items(tmp_path, bad):
    result = digest.build(Picker(bad, bad), TODAY, tmp_path / "m", tmp_path / "p", fetch)
    assert not result.ranked and len(result.picks) == 2
    assert "Ranking failed" in (tmp_path / "p" / "digest-2026-12-02.html").read_text()


class Home:
    name = "console"
    home_chats = ["local"]


def test_digest_is_sent_once_per_day(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    root = tmp_path / "memory"
    backend = Picker(picks(1), picks(1))

    def run(day):
        return digest.run_due(
            backend,
            Home(),
            conn,
            day,
            "http://host:1/",
            root,
            pages_dir=tmp_path / "p",
            fetch=fetch,
        )

    assert run(TODAY) is True
    assert run(TODAY) is False
    (reply,) = db.pending_replies(conn, "console")
    assert "http://host:1/digest-2026-12-02.html" in reply["text"] and "/research" in reply["text"]
    assert len(backend.prompts) == 1


def test_a_down_network_is_retried_not_marked_done(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    where = {"memory_root": tmp_path / "m", "pages_dir": tmp_path / "p"}

    def down(url):
        raise OSError("offline")

    with pytest.raises(RuntimeError):
        digest.run_due(Picker(), Home(), conn, TODAY, fetch=down, **where)
    assert digest.run_due(Picker(picks(1)), Home(), conn, TODAY, fetch=fetch, **where) is True


# ---- routing messages to agents


KNOWN = {"assistant", "research"}


@pytest.mark.parametrize(
    "text, agent, expected",
    [
        ("/research what is new?", "research", "what is new?"),
        ("/unknown hi", "assistant", "/unknown hi"),
        ("/research", "assistant", "/research"),
        ("hello /research", "assistant", "hello /research"),
        ("/research line one\nline two", "research", "line one\nline two"),
    ],
)
def test_prefix_routing(text, agent, expected):
    event = agents.route(Event(Source.USER, text, "console", "1"), KNOWN)
    assert (event.agent, event.text) == (agent, expected)


def test_real_agents_are_found_and_the_template_is_not():
    assert {"assistant", "research"} <= agents.available()
    assert "_template" not in agents.available()


class Spy:
    def __init__(self):
        self.calls = []

    def run(self, prompt, session_id=None, tools=None, system=None):
        self.calls.append((prompt, session_id, tools, system))
        return Reply("ok", f"s{len(self.calls)}", 0, 0)


def say(conn, spy, sessions, text, agent):
    db.add_event(conn, Event(Source.USER, text, "console", "1", agent=agent))
    worker.run_once(conn, spy, sessions)
    return spy.calls[-1]


def test_each_agent_has_its_own_session_instructions_memory_and_history(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    spy, sessions = Spy(), Sessions(memory_root=tmp_path / "memory")
    say(conn, spy, sessions, "to assistant", "assistant")
    prompt, session_id, tools, system = say(conn, spy, sessions, "to research", "research")
    assert session_id is None  # not the assistant's session
    assert tools.agent == "research" and tools.memory_dir.endswith("memory/research")
    assert "Research agent" in system

    # after a restart, carried-over history is only that agent's own
    fresh = Sessions(memory_root=tmp_path / "memory")
    prompt, *_ = say(conn, spy, fresh, "again", "research")
    assert "to research" in prompt and "to assistant" not in prompt


def test_pending_messages_for_different_agents_are_not_merged(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.add_event(conn, Event(Source.USER, "a", "console", "1", agent="assistant"))
    db.add_event(conn, Event(Source.USER, "b", "console", "1", agent="research"))
    first, second = db.claim_next(conn), db.claim_next(conn)
    assert (first.text, first.agent, second.text, second.agent) == (
        "a",
        "assistant",
        "b",
        "research",
    )


def test_a_timer_wakes_the_agent_that_set_it(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    timers.add_followup(conn, "console", "1", 5, "check arXiv", agent="research")
    from datetime import UTC, datetime, timedelta

    timers.fire_due(conn, "console", datetime.now(UTC) + timedelta(minutes=6))
    assert db.claim_next(conn).agent == "research"


def test_candidates_keep_room_for_papers_even_when_blogs_are_many():
    def item(name, source):
        return digest.Item(name, f"https://x/{name}", source, None, "")

    blogs = [item(f"b{n}", "Blog") for n in range(50)]
    papers = [item(f"p{n}", "arXiv cs.AI") for n in range(50)]
    chosen = digest._select(blogs + papers, {"https://x/p0": "2026-12-01"}, 20)
    assert len(chosen) == 20
    assert sum(i.source == "Blog" for i in chosen) == 10
    assert "p0" not in {i.title for i in chosen}
