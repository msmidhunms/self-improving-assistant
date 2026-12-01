# Dreamkeeper

An always-on personal assistant built from an orchestrator and specialist agents. Each agent has its own instructions, memory and tool permissions, and an eval suite measures how well routing, memory and safety work.

> **Status:** early development. The core loop, reminders and schedules work with the Claude backend, and are implemented but untested with a real open-weights model. Long-term memory and specialist agents are not built yet.

## Goals

- **Always on:** messages, timers and scheduled jobs all go through one inbox, so the assistant keeps working across restarts.
- **Specialist agents:** an orchestrator routes each message to a specialist (research, career, learning) and can propose new ones.
- **Isolated memory:** each agent has its own notes. Cross-agent access goes through a broker with grants that expire.
- **Approvals:** risky actions (`git push`, deploys, outbound email, installs) wait for your approval.
- **Measured:** every phase ships with tests or metrics. The README results come from the eval suite, not from demos.

## Architecture (planned)

```
 Telegram / console ──> inbox (SQLite) ──> worker ──> LLM backend (agent run)
                             ^               │              │
         scheduler (timers) ─┘               │              └─> tools (MCP): send_message,
                                             v                  timers, approvals
                                     outbox ──> Telegram / console
```

Every message, timer and command becomes a row in the inbox. The worker picks it up, runs the agent through the LLM backend, and writes the reply to the outbox for the channel to deliver.

## Layout

| Folder | Purpose |
|---|---|
| `core/` | inbox, outbox, worker, scheduler, database |
| `llm/` | backend interface and adapters (Claude, one open-weights model) |
| `orchestrator/` | router, spawner, memory broker, agent registry |
| `agents/` | one folder per agent with its `instructions.md`; `_template/` for new ones |
| `channels/` | Telegram and console channels |
| `tools/` | MCP server: timers, `send_message`, approvals |
| `web/` | private pages and the trace dashboard |
| `evals/` | datasets, runners and reports |
| `docs/` | architecture and design decisions |
| `docker/` | Dockerfile and compose file |

## Roadmap

| Phase | Scope | Done when |
|---|---|---|
| 0. Setup | repo, tooling, CI, core interfaces | CI is green on an empty skeleton |
| 1. Core loop | SQLite inbox/outbox/timers, worker, console and Telegram channels | you can chat on Telegram and it survives restarts |
| 2. Always on | tool server, scheduler, cron, priority rules, batching | "remind me in 5 minutes" and "every morning at 8" both work |
| 3. Memory and research agent | per-agent memory, nightly consolidation, daily digest | a daily digest arrives and the memory benchmark produces a table |
| 4. Orchestrator | routing schema, spawner with approval, memory broker, career and learning agents | routing accuracy is measured on a labeled set |
| 5. Safety | approval flow, secrets handling, Docker isolation, red-team suite | `docker compose up` runs everything |
| 6. Polish | trace dashboard, README results, cost report, model comparison | write-up published |

**MVP:** phases 1 to 4 with three agents and the routing and memory evals.

## Design principles

- **Own code.** The reference project has no stated license, so its code is not reused. Only its ideas (inbox/outbox, timers, file memory, approvals) are used.
- **Backend-agnostic.** The model sits behind one interface, so the project runs without a specific subscription.
- **Evals from day one.** Each phase adds tests or metrics.

## Quickstart

Needs [uv](https://docs.astral.sh/uv/) and macOS or Linux.

```sh
uv sync
uv run python -m core                    # echo chat in the terminal, Ctrl-D to quit
uv run python -m core --backend claude   # needs a recent, logged-in Claude Code CLI
uv run python -m core --backend openai   # any OpenAI-compatible server, Ollama by default
uv run pytest
```

The `openai` backend reads `LLM_BASE_URL`, `LLM_MODEL` and `LLM_API_KEY`.

### Telegram

1. Create a bot with `@BotFather` and copy its token.
2. `cp .env.example .env` and set `TELEGRAM_BOT_TOKEN`. Never commit `.env`.
3. Run `uv run --env-file .env python -m core --channel telegram --backend claude` and send your bot a message.
4. The log shows `ignored a message from chat id N`. Set `TELEGRAM_ALLOWED_CHAT_IDS=N` in `.env` and restart.

Only listed chats are answered. Only text messages are handled.

### Reminders and schedules

With `--backend claude`, ask in plain words: "remind me in 5 minutes", "every morning at 8 send me a quote", "what reminders do I have?", "cancel the morning one".

- Timers fire only while the assistant is running on the channel that created them. A time missed while it was off fires once at the next start.
- Schedules use the computer's local time zone.
- Each chat can have 20 active timers. Every firing is a model call.
- The `openai` backend needs a model that supports tool calling (for Ollama, one with the "tools" tag). It has been tested only against a fake server. The `echo` backend cannot set timers.

Messages that arrive while the assistant is busy are answered together.

### Memory

Each agent has an `instructions.md` in `agents/<name>/` (the role, tracked in git) and its own notes in `memory/<name>/` (personal, git-ignored): an `index.md` that is loaded at the start of every session, and `notes/*.md` that the agent reads on demand. The agent saves what is worth keeping with its note tools, so "remember that I live in Kochi" works across sessions and restarts. Back up `memory/` yourself.

Notes are capped at 8000 characters and 200 per agent. `--agent NAME` picks the folder; the default is `assistant`.

### Dreaming

Once a day after 03:00 local time, while the assistant is running, each agent's notes are tidied: duplicates are merged, older facts that contradict newer ones are dropped, and obsolete facts are removed. A fact marked `(expires: 2026-12-31)` is deleted by plain code after that date. Nothing runs if the notes haven't changed since the last dream.

The model proposes changes as a JSON plan, which is checked and applied all at once or not at all. The previous notes are kept in `memory/<agent>/.backups/` (the last 7), and the plan is dropped if a note changed while the model was thinking. Use `--dream-every 7` for weekly, or `--dream-every 0` to turn it off. The dream makes one model call per agent per run.

### Sessions

A chat resumes its model session for 30 minutes after the last reply, then starts fresh. After a restart, the new session is given the last 5 exchanges.

## Acknowledgements

The always-on agent design (inbox, timers, file memory, approvals, outbox) is inspired by Neural Breakdown's video on building an always-on agent, based on Anthropic's "Building always-on agents", and by its reference project [neural-agent](https://github.com/avbiswas/neural-agent). No code is copied from that project.

## License

[MIT](LICENSE)
