# Self-Improving Assistant

**An always-on personal assistant that remembers, tidies its own memory, and proves it with evals.**

[![CI](https://github.com/msmidhunms/self-improving-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/msmidhunms/self-improving-assistant/actions/workflows/ci.yml)
[![Python 3.14+](https://img.shields.io/badge/python-3.14%2B-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![uv](https://img.shields.io/badge/uv-managed-blueviolet)](https://docs.astral.sh/uv/)
[![Ruff](https://img.shields.io/badge/code%20style-ruff-orange)](https://github.com/astral-sh/ruff)

An always-on personal assistant that keeps its own notes, tidies them every night, follows research for you, and is measured by an eval suite instead of demos. It chats on Telegram, Slack, email, the terminal or a local dashboard, several at once, sets reminders and schedules, and is built from specialist agents that each have their own instructions and memory.

> **Status:** early development, built in phases (see the [roadmap](#roadmap)). Working today: chat on Telegram, Slack, email, the terminal and a local dashboard, one settings file with a setup check, reminders and schedules, four agents with a router that picks the right one, per-agent memory, nightly note tidying, and a daily research digest. A memory benchmark compares dreaming schedules. New agents can be created on demand with your approval. A daily review notices topics you keep coming back to. Agents share memory only through a broker with expiring, logged grants. Evals measure the router, the review and the effect of seeding. A vault keeps keys out of memory and logs, and a red team tests the tools, key leaks and prompt injection. Not built yet: container isolation and a comparison of isolated against monolithic deployment.

## What it does

- **Always on:** every message, timer and job goes through one SQLite inbox, so work survives restarts and crashes.
- **Reminders and schedules:** "remind me in 5 minutes", "every morning at 8 send me a quote".
- **Specialist agents:** a cheap router sends each message to the assistant, a career coach, a learning coach or the research agent, and you can address one directly with `/career ...`.
- **Remembers you:** each agent keeps notes between conversations, searches them offline, and sees the lines that match your message before it answers.
- **Improves its memory:** a nightly job merges duplicates, drops facts that newer ones contradict, and removes expired facts.
- **Follows research:** a daily digest of new arXiv papers and AI blog posts, ranked for your interests, plus a chat with the research agent about it.
- **Where you already are:** Telegram, Slack and email, side by side with `channels: [telegram, slack, email]`. Only people you list are answered, and email from your address counts only when your provider verified it.
- **A dashboard:** chat, Allow and Deny for approvals, a memory browser (search, edit, forget, and see which message led to a note), and every reminder and job, at `http://127.0.0.1:8765/`.
- **One settings file:** `assistant.yaml`, written by `python -m core init` and checked by `python -m core doctor`, including your time zone.
- **Any model:** Claude through the Claude Code CLI, OpenAI's Codex CLI, or any OpenAI-compatible server such as Ollama.

## Results so far

Each result is explained, with its limits, in the section linked from it. All come from messages I wrote myself, so they are a starting point rather than a benchmark.

| Question | Result | Where |
|---|---|---|
| Does the router pick the right agent? | 88% exactly right, 90% counting alternatives I would also accept (Haiku), on 151 messages. 1 of 83 routed messages went to the wrong specialist. | [Routing eval](docs/evals.md#routing-eval) |
| Does it propose agents only when it should? | No wrong proposal from either model on the routing messages. The daily review made no offer in any of 34 fortnights without a real topic, including 10 where an existing agent or a reminder was the topic. | [Topic review eval](docs/evals.md#topic-review-eval) |
| Does memory search find the right line? | The current answer is in the top 3 lines for 96% of 90 questions over messy 60-day memories, offline and with no model. Facts that changed are the weak spot: 89%. With the SQLite backend it is 92%. | [Retrieval eval](docs/evals.md#retrieval-eval) |
| Does nightly dreaming help memory? | Recall of 93% without it, 99 to 100% with it, mostly because the memory stays small enough to be read. | [Memory benchmark](docs/evals.md#memory-benchmark) |
| Does a new agent do better with seeded memory? | 100% of questions answered with what it was told, against 11% for an agent with no seed. | [Seeding eval](docs/evals.md#seeding-eval) |
| What does routing cost? | About 1,050 tokens in, 100 out and 3 seconds per message, for Haiku or Sonnet. | [Routing eval](docs/evals.md#routing-eval) |
| Can an agent read another agent's memory, leak a key, or be talked into harm? | No: 0 of 74 hostile tool calls, 22 of them aimed at keys, and 0 of 161 injected runs got through. The red team also found ways a compromised agent could spam you, burn model calls or leak a key into a timer, now fixed. | [Red team](docs/evals.md#red-team) |

## Architecture

<p align="center"><img src="docs/architecture.svg" alt="Architecture: you write from Telegram, Slack, email, the dashboard or the terminal; messages flow through the receiver, events table, worker, router, agent session and LLM backend; replies return through the tool server, outbox and delivery. Memory tiers, guardrails and daily jobs sit alongside." width="100%"></p>

More detail and known gaps: [docs/architecture.md](docs/architecture.md).

## Layout

| Folder | Purpose | State |
|---|---|---|
| `core/` | database, worker, sessions, timers, memory set-up and recall, dreaming, settings and `doctor`, the key vault | working |
| `llm/` | connects swapkit-chat's backends (Claude CLI, Codex CLI, OpenAI-compatible, echo) to the assistant's tools | working |
| `channels/` | Telegram, Slack (Socket Mode), email (IMAP and SMTP) and console | working |
| `tools/` | tool functions and the MCP server that offers them to Claude | working |
| `agents/`, `spawned/` | one folder per agent: `agent.json` (role, tools) and `instructions.md`; `research/` also holds the digest code; `spawned/` holds agents created on demand | `assistant`, `research`, `career`, `learning` working |
| `web/` | the dashboard, the digest pages and the private page for keys | working |
| `orchestrator/` | the router, the approval flow, the spawner, the daily topic review and the memory broker | working |
| `evals/` | the memory benchmark and the retrieval, routing, topic review, seeding and red-team evals | working |
| `docker/` | container setup | planned (phase 5) |

## Quickstart

Needs [uv](https://docs.astral.sh/uv/) and macOS or Linux.

```sh
git clone https://github.com/msmidhunms/self-improving-assistant && cd self-improving-assistant
uv sync
uv run python -m core                    # echo chat in the terminal, no model; Ctrl-D to quit
uv run python -m core init --backend claude   # write assistant.yaml with your time zone
uv run python -m core doctor             # check the model CLI, Telegram and the rest
uv run python -m core                    # run it; the dashboard is at http://127.0.0.1:8765/
uv run pytest
```

Backends: `claude` (a recent, logged-in Claude Code CLI), `codex` (a logged-in Codex CLI), `openai` (any OpenAI-compatible server, Ollama by default; reads `LLM_BASE_URL`, `LLM_MODEL` and `LLM_API_KEY`) or `echo`. Each model message uses your own subscription or server. Every setting is in [docs/usage.md](docs/usage.md#settings), and flags such as `--backend` still override the file.

## Memory

Agents keep their notes with [swapkit-memory](https://github.com/msmidhunms/swapkit/tree/main/packages/memory), a package from my toolkit [swapkit](https://github.com/msmidhunms/swapkit). It puts several storage backends behind one interface, so the backend is a setting and the rest of the assistant does not know which one runs. Every agent has its own store.

Pick one in `assistant.yaml`. Markdown files, the default, are easy to read and edit by hand:

```yaml
memory:
  backend: files      # memory/<agent>/notes/*.md
```

SQLite keeps one database per agent:

```yaml
memory:
  backend: sqlite     # memory/<agent>/memory.db
```

`SWAPKIT__MEMORY__BACKEND=sqlite` does the same for one run. Changing the setting does not move your notes; copy them with `uv run python -m scripts.migrate_memory` (add `--dry-run` to look first). On the same notes and questions, `files` puts the right line first more often:

| Backend | Right line first | In the top 3 |
|---|---|---|
| `files` | 79% | 96% |
| `sqlite` | 64% | 92% |

SQLite matches whole words and their beginnings, so it misses some related words that `files` finds, such as "allergic" for "allergy". See the [retrieval eval](docs/evals.md#retrieval-eval). More in [docs/usage.md](docs/usage.md#memory).

`uv sync` installs it with everything else. To use it, or the chat and eval packages, in a project of your own:

```sh
uv add "swapkit-memory @ git+https://github.com/msmidhunms/swapkit@v0.2.0#subdirectory=packages/memory"
uv add "swapkit-chat @ git+https://github.com/msmidhunms/swapkit@v0.2.0#subdirectory=packages/chat"
uv add --dev "swapkit-eval @ git+https://github.com/msmidhunms/swapkit@v0.2.0#subdirectory=packages/eval"
```

## Docs

- [Using the assistant](docs/usage.md): [settings](docs/usage.md#settings), [Slack](docs/usage.md#slack), [email](docs/usage.md#email), [models](docs/usage.md#models), [dashboard](docs/usage.md#dashboard), Telegram, [keys and secrets](docs/usage.md#keys-and-secrets), [reminders](docs/usage.md#reminders-and-schedules), [agents and routing](docs/usage.md#agents-and-routing), [new agents](docs/usage.md#new-agents-on-demand), [topic review](docs/usage.md#noticing-topics-you-keep-coming-back-to), [memory](docs/usage.md#memory), [sharing](docs/usage.md#sharing-between-agents), [dreaming](docs/usage.md#dreaming), [research agent](docs/usage.md#research-agent)
- [Evals](docs/evals.md): [memory benchmark](docs/evals.md#memory-benchmark), [retrieval](docs/evals.md#retrieval-eval), [routing](docs/evals.md#routing-eval), [topic review](docs/evals.md#topic-review-eval), [seeding](docs/evals.md#seeding-eval), [red team](docs/evals.md#red-team)
- [Architecture](docs/architecture.md): components, interfaces, state and known gaps

## Roadmap

| Phase | Scope | State |
|---|---|---|
| 0. Setup | repo, tooling, CI, interfaces | done |
| 1. Core loop | inbox, outbox, worker, Telegram, sessions | done |
| 2. Always on | tools, scheduler, cron, priority, batching | done |
| 3. Memory and research agent | agent memory, nightly dreaming, daily digest | done; see the [memory benchmark](docs/evals.md#memory-benchmark) |
| 4. Orchestrator | routing, spawning with approval, memory broker, career and learning agents, routing evals | done: router, agents, spawner with approval, topic review, memory broker and the three evals |
| 5. Safety | approvals, secrets, Docker isolation, red-team suite | approvals, the red team and secrets handling done; Docker next |
| 6. Polish | dashboard, settings file and `doctor`, time zones, memory search, Codex backend; cost report, model comparison, write-up | dashboard, settings, time zones, search and Codex done |

**MVP:** phases 1 to 4 with three agents and the routing and memory evals.

## Design principles

- **Own code.** The reference project has no stated license, so its code is not reused. Only its ideas (inbox/outbox, timers, file memory, approvals) are used.
- **Backend-agnostic.** The model sits behind one interface, so the project runs without a specific subscription.
- **Evals from day one.** Each phase adds tests or metrics.

## Acknowledgements

The always-on agent design (inbox, timers, file memory, approvals, outbox) is inspired by Neural Breakdown's video on building an always-on agent, based on Anthropic's "Building always-on agents", and by its reference project [neural-agent](https://github.com/avbiswas/neural-agent). No code is copied from that project.

## License

[MIT](LICENSE)
