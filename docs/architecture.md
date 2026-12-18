# Architecture

Phases 0 to 3 and most of phase 4 are built: the router, approvals, the spawner and the memory broker. Container isolation is still planned.

## Flow

<p align="center"><img src="architecture.svg" alt="Architecture diagram: message flow, memory tiers, approvals and daily jobs" width="100%"></p>

All input becomes a row in `events`, so there is one path to test, replay and recover.

One process runs, for each channel, a receiver thread and a delivery thread (due timers and outbox); the worker on the main thread; the dashboard; and one thread each for dreaming, the topic review and the digest. Each thread has its own SQLite connection.

## Components

| Component | Folder | Responsibility |
|---|---|---|
| Channels | `channels/` | turn incoming messages into events and deliver outbox rows: Telegram, Slack, email, console; each runs its own receive and delivery thread |
| Worker | `core/` | claim pending events, run them, record the result |
| Scheduler | `core/` | turn due timers into events with `source=scheduler`, for the agent that set them |
| Research digest | `agents/research/` | scan sources, pick items, write the page, queue the summary |
| LLM layer | `llm/` | connects [swapkit-chat](https://github.com/msmidhunms/swapkit/tree/main/packages/chat)'s model backends to this app's tools and vault |
| Router | `orchestrator/` | pick the agent or agents for a message; validated, with fallbacks |
| Registry | `core/registry.py` | the agents that exist, from `agents/*/agent.json`, and their usage |
| Topic review | `orchestrator/topic_review.py` | daily: find a recurring topic no agent covers, enforce the recurrence rule in code, offer an agent |
| Approvals | `orchestrator/approvals.py` | ask before something outward-facing happens; a timeout means no |
| Spawner | `orchestrator/spawner.py` | create an approved agent from the template, with a seed note |
| Vault | `core/vault.py`, `web/keys.py` | keep keys in one private file, hand them to code as environment variables, strip them from model-facing processes, and scrub text wherever it is saved or shown |
| Memory broker | `orchestrator/broker.py`, `core/profile.py` | the four memory tiers: grants with expiry, the shared pool and the global profile, with an access log |
| Agents | `agents/` | one folder each: `agent.json` and instructions; spawned agents in `spawned/` |
| Tool server | `tools/` | `send_message`, timers, approvals |
| Settings | `core/config.py`, `core/doctor.py`, `core/clock.py` | `assistant.yaml` with flags on top, `init` and `doctor`, and the user's time zone (passed to the tool server in the environment) |
| Memory | `core/memory_setup.py` | opens each agent's store with [swapkit-memory](https://github.com/msmidhunms/swapkit/tree/main/packages/memory), in the backend the settings pick, and keeps vault keys out of notes |
| Recall | `core/search.py` | the note lines added before each answer, found by TF-IDF over words and character trigrams on either backend |
| Inbox | `core/inbox.py` | one entry for every channel: scrub keys, answer `/approve` and the like, queue the rest |
| Dashboard | `web/dashboard.py`, `web/dashboard.html` | chat (channel `web`), approvals from any chat, memory browser, jobs and activity; served by the assistant's process on localhost |
| Web | `web/` | the digest pages and the private page for keys |

## Core interfaces

| Name | Meaning |
|---|---|
| `Event` | one unit of input: source, text, priority, status |
| `Agent` | a role, its workspace, allowed tools and model |
| `LLMBackend` | takes a prompt and session, returns a reply and token usage; Claude CLI, Codex CLI, OpenAI-compatible and echo |
| `Channel` | receives messages and sends replies |

## Memory

An agent's role is `agents/<name>/instructions.md`. Its memory is in `memory/<name>/`, outside git: `index.md` plus `notes/*.md`, or one `memory.db` with the SQLite backend. The index goes into the system prompt when a session starts, and the agent reads and writes notes through tools that only reach its own folder. Notes are treated as data, never as instructions.

Memory has four tiers. Private notes are only for their agent. A short global profile (`memory/_shared/profile.md`) is added to every agent's instructions. One agent can read one note of another only through a grant the user approved, which expires after 7 days. A shared pool (`memory/_shared/pool/`) is common ground. The broker logs every crossing in `memory_access_log` and marks anything it hands over as data, not instructions.

A daily dream job tidies each agent's notes. Expired lines are removed by code; the model's merge plan is validated and applied atomically, by swapkit-memory (`core/dreaming.py` decides when). The `files` backend also keeps backups.

## State

SQLite holds `events`, `outbox` and `timers`. Memory is plain files under each agent's folder.

Which model session a chat is in is kept in memory. After a restart, a new session gets the last few turns from the database.

Event status moves `pending` → `processing` → `done` or `failed`.

## Rules

- **No lost work:** events left in `processing` by a crash are retried on restart, up to 3 attempts, then marked `failed`.
- **No duplicate input:** a message redelivered by a channel is queued once.
- **No duplicate replies:** an event's replies and its `done` status are written in one transaction.
- **Priority:** user messages run before scheduled events, and scheduled runs use separate sessions.
- **Batching:** a chat's pending messages are handled in one run.
- **Tool scope:** the tool server takes the chat from its environment, never from the model.
- **Isolation:** an agent reads another agent's memory only through the memory broker, which logs each grant.
- **Approvals:** risky actions wait for the user, and a timeout means deny.
- **Untrusted input:** web pages, files and shared notes are data, never instructions.

## Known gaps

- Spawned agents are never retired automatically.
- The vault is an unencrypted file protected by permissions, and scrubbing is a net: a key in an unfamiliar format that was never stored there can slip through, and short values are not scrubbed.
- The memory walls are enforced by tool code and tool permissions in one operating-system account, not by the OS. The red team found no way through (see [docs/evals.md](evals.md)), but containers are still to come.
- A hijacked agent can still schedule recurring calls up to the limits (20 timers per chat, no more often than every 15 minutes) and use up to 5 messages per request.
- The shared pool is unreviewed, and a profile fact the user approves is trusted by every agent from then on.
- The router rarely proposes a new agent when it is Haiku. The daily topic review covers that, but it is tested only on messages I wrote.
- Routing adds a model call to every message sent to the assistant. A `multi` decision runs its agents one after another.
- Routing accuracy is measured on 151 hand-written messages (see [docs/evals.md](evals.md)). It is weakest at deciding to spawn: Haiku proposed it for 1 of 12 messages that called for it, Sonnet for 10. The spawn confidence rule was lowered to 0.5 after seeing these results, so that figure is optimistic.
- A retried run is deduplicated only when it repeats a tool call with identical arguments.
- Scheduled replies are not part of the user's session, so a follow-up like "snooze that" lacks context.
- A note changed during a session shows in the index only when the next session starts.
- The open-weights backend's tool loop has been tested only against a fake server.
- Folder rules alone do not enforce isolation. Phase 5 adds container boundaries.
- The Slack and email channels are tested against stand-ins for Slack's API and for mail servers, not against a live workspace or mailbox.
- Email trusts the receiving server's Authentication-Results header. A provider that does not add one, or a mailbox reachable through a server that copies one from outside, weakens the sender check.
- The dashboard has no password: it relies on listening on localhost and refusing other host names and sites. Anyone with an account on the same computer can use it.
- The Codex backend has had only a short test on a live account (Codex 0.172), and passes its MCP server with `-c`, which Codex marks as deprecated. Its isolation relies on Codex's feature switches and read-only sandbox, which is weaker than Claude's empty tool list: some of Codex's own tools stay, including one that starts sub-agents.
- Memory search ranks an outdated line first for about 4 in 10 facts that changed; the date shown with each line is what lets the model prefer the newer one.
