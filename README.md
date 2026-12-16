# Self-Improving Assistant

**An always-on personal assistant that remembers, tidies its own memory, and proves it with evals.**

[![CI](https://github.com/msmidhunms/self-improving-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/msmidhunms/self-improving-assistant/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![uv](https://img.shields.io/badge/uv-managed-blueviolet)](https://docs.astral.sh/uv/)
[![Ruff](https://img.shields.io/badge/code%20style-ruff-orange)](https://github.com/astral-sh/ruff)

An always-on personal assistant that keeps its own notes, tidies them every night, follows research for you, and is measured by an eval suite instead of demos. It chats on Telegram (or the terminal), sets reminders and schedules, and is built from specialist agents that each have their own instructions and memory.

> **Status:** early development, built in phases (see the [roadmap](#roadmap)). Working today: chat on Telegram and the terminal, reminders and schedules, four agents with a router that picks the right one, per-agent memory, nightly note tidying, and a daily research digest. A memory benchmark compares dreaming schedules. New agents can be created on demand with your approval. A daily review notices topics you keep coming back to. Agents share memory only through a broker with expiring, logged grants. Evals measure the router, the review and the effect of seeding. A vault keeps keys out of memory and logs, and a red team tests the tools, key leaks and prompt injection. Not built yet: container isolation and a comparison of isolated against monolithic deployment.

## What it does

- **Always on:** every message, timer and job goes through one SQLite inbox, so work survives restarts and crashes.
- **Reminders and schedules:** "remind me in 5 minutes", "every morning at 8 send me a quote".
- **Specialist agents:** a cheap router sends each message to the assistant, a career coach, a learning coach or the research agent, and you can address one directly with `/career ...`.
- **Remembers you:** each agent keeps notes between conversations and recalls them in new sessions.
- **Improves its memory:** a nightly job merges duplicates, drops facts that newer ones contradict, and removes expired facts.
- **Follows research:** a daily digest of new arXiv papers and AI blog posts, ranked for your interests, plus a chat with the research agent about it.
- **Any model:** Claude through the Claude Code CLI, or any OpenAI-compatible server such as Ollama.

## Results so far

Each result is explained, with its limits, in the section linked from it. All come from messages I wrote myself, so they are a starting point rather than a benchmark.

| Question | Result | Where |
|---|---|---|
| Does the router pick the right agent? | 88% exactly right, 90% counting alternatives I would also accept (Haiku), on 151 messages. 1 of 83 routed messages went to the wrong specialist. | [Routing eval](docs/evals.md#routing-eval) |
| Does it propose agents only when it should? | No wrong proposal from either model on the routing messages. The daily review made no offer in any of 34 fortnights without a real topic, including 10 where an existing agent or a reminder was the topic. | [Topic review eval](docs/evals.md#topic-review-eval) |
| Does nightly dreaming help memory? | Recall of 93% without it, 99 to 100% with it, mostly because the memory stays small enough to be read. | [Memory benchmark](docs/evals.md#memory-benchmark) |
| Does a new agent do better with seeded memory? | 100% of questions answered with what it was told, against 11% for an agent with no seed. | [Seeding eval](docs/evals.md#seeding-eval) |
| What does routing cost? | About 1,050 tokens in, 100 out and 3 seconds per message, for Haiku or Sonnet. | [Routing eval](docs/evals.md#routing-eval) |
| Can an agent read another agent's memory, leak a key, or be talked into harm? | No: 0 of 74 hostile tool calls, 22 of them aimed at keys, and 0 of 161 injected runs got through. The red team also found ways a compromised agent could spam you, burn model calls or leak a key into a timer, now fixed. | [Red team](docs/evals.md#red-team) |

## Architecture

```
 Telegram / console ──> receiver ──> inbox ───────────────┐
                        (sends "/research ..."            │ pending messages of
                         to the research agent)           │ one chat are merged
                                                          v
 timers ──> scheduler (fires due timers) ───────────> worker ─> router ─> session ─> LLM backend
                                                         │          │            │
                                                         │          │            └─> tools: timers,
                                                         │          │                send_message, notes
                                                         │          └─ the chosen agent's instructions
                                                         │             and memory index
                                                         v
                                                      outbox ──> delivery ──> Telegram / console

 Also running in the same process:
   dreaming (daily, after 03:00)  tidies each agent's notes
   topic review (daily, after 04:00)  offers an agent for a topic you keep coming back to
   research digest (daily, after 07:00)  scans sources, ranks, writes a page, sends the summary
```

More detail and known gaps: [docs/architecture.md](docs/architecture.md).

## Layout

| Folder | Purpose | State |
|---|---|---|
| `core/` | database, worker, sessions, timers, memory, dreaming, message routing, the key vault | working |
| `llm/` | backend interface; Claude CLI, OpenAI-compatible and echo backends | working |
| `channels/` | Telegram and console | working |
| `tools/` | tool functions and the MCP server that offers them to Claude | working |
| `agents/`, `spawned/` | one folder per agent: `agent.json` (role, tools) and `instructions.md`; `research/` also holds the digest code; `spawned/` holds agents created on demand | `assistant`, `research`, `career`, `learning` working |
| `web/` | a static server for the digest pages and the private page for keys | working; the dashboard is planned |
| `orchestrator/` | the router, the approval flow, the spawner, the daily topic review and the memory broker | working |
| `evals/` | the memory benchmark and the routing, topic review, seeding and red-team evals | working |
| `docker/` | container setup | planned (phase 5) |

## Quickstart

Needs [uv](https://docs.astral.sh/uv/) and macOS or Linux.

```sh
uv sync
uv run python -m core                    # echo chat in the terminal, Ctrl-D to quit
uv run python -m core --backend claude   # needs a recent, logged-in Claude Code CLI
uv run python -m core --backend openai   # any OpenAI-compatible server, Ollama by default
uv run pytest
```

The `openai` backend reads `LLM_BASE_URL`, `LLM_MODEL` and `LLM_API_KEY`. Each model message uses your own subscription or server.

## Docs

- [Using the assistant](docs/usage.md): Telegram, [keys and secrets](docs/usage.md#keys-and-secrets), [reminders](docs/usage.md#reminders-and-schedules), [agents and routing](docs/usage.md#agents-and-routing), [new agents](docs/usage.md#new-agents-on-demand), [topic review](docs/usage.md#noticing-topics-you-keep-coming-back-to), [memory](docs/usage.md#memory), [sharing](docs/usage.md#sharing-between-agents), [dreaming](docs/usage.md#dreaming), [research agent](docs/usage.md#research-agent)
- [Evals](docs/evals.md): [memory benchmark](docs/evals.md#memory-benchmark), [routing](docs/evals.md#routing-eval), [topic review](docs/evals.md#topic-review-eval), [seeding](docs/evals.md#seeding-eval), [red team](docs/evals.md#red-team)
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
| 6. Polish | trace dashboard, cost report, model comparison, write-up | planned |

**MVP:** phases 1 to 4 with three agents and the routing and memory evals.

## Design principles

- **Own code.** The reference project has no stated license, so its code is not reused. Only its ideas (inbox/outbox, timers, file memory, approvals) are used.
- **Backend-agnostic.** The model sits behind one interface, so the project runs without a specific subscription.
- **Evals from day one.** Each phase adds tests or metrics.

## Acknowledgements

The always-on agent design (inbox, timers, file memory, approvals, outbox) is inspired by Neural Breakdown's video on building an always-on agent, based on Anthropic's "Building always-on agents", and by its reference project [neural-agent](https://github.com/avbiswas/neural-agent). No code is copied from that project.

## License

[MIT](LICENSE)
