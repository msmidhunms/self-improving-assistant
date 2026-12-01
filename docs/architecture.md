# Architecture

This is the design the project is being built toward. Today the channels, worker, database, sessions, LLM backends, scheduler and tool server exist.

## Flow

```
 Telegram / console ──> events (inbox) ──> worker ──> orchestrator ──> agent ──> LLM backend
                             ^                │                          │
        scheduler (timers) ──┘                v                          └──> tool server (MCP)
                                           outbox ──> Telegram / console
```

All input becomes a row in `events`, so there is one path to test, replay and recover.

## Components

| Component | Folder | Responsibility |
|---|---|---|
| Channels | `channels/` | turn incoming messages into events and deliver outbox rows |
| Worker | `core/` | claim pending events, run them, record the result |
| Scheduler | `core/` | turn due timers into events with `source=scheduler` |
| LLM layer | `llm/` | one backend interface with an adapter per model |
| Orchestrator | `orchestrator/` | route, spawn agents, broker memory, keep the registry |
| Agents | `agents/` | one workspace each: instructions, memory, skills |
| Tool server | `tools/` | `send_message`, timers, approvals |
| Web | `web/` | private pages and the trace dashboard |

## Core interfaces

| Name | Meaning |
|---|---|
| `Event` | one unit of input: source, text, priority, status |
| `Agent` | a role, its workspace, allowed tools and model |
| `LLMBackend` | takes a prompt and session, returns a reply and token usage |
| `Channel` | receives messages and sends replies |

## Memory

An agent's role is `agents/<name>/instructions.md`. Its memory is `memory/<name>/index.md` plus `notes/*.md`, outside git. The index goes into the system prompt when a session starts, and the agent reads and writes notes through tools that only reach its own folder. Notes are treated as data, never as instructions.

A daily dream job tidies each agent's notes. Expired lines are removed by code; the model's merge plan is validated, backed up and applied atomically (`core/dreaming.py`).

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

- A retried run is deduplicated only when it repeats a tool call with identical arguments.
- Scheduled replies are not part of the user's session, so a follow-up like "snooze that" lacks context.
- A note changed during a session shows in the index only when the next session starts.
- The open-weights backend's tool loop has been tested only against a fake server.
- Folder rules alone do not enforce isolation. Phase 5 adds container boundaries.
