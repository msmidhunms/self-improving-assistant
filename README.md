# self-improving-assistant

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
| Does the router pick the right agent? | 88% exactly right, 90% counting alternatives I would also accept (Haiku), on 151 messages. 1 of 83 routed messages went to the wrong specialist. | [Routing eval](#routing-eval) |
| Does it propose agents only when it should? | No wrong proposal from either model on the routing messages. The daily review made no offer in any of 34 fortnights without a real topic, including 10 where an existing agent or a reminder was the topic. | [Topic review eval](#topic-review-eval) |
| Does nightly dreaming help memory? | Recall of 93% without it, 99 to 100% with it, mostly because the memory stays small enough to be read. | [Memory benchmark](#memory-benchmark) |
| Does a new agent do better with seeded memory? | 100% of questions answered with what it was told, against 11% for an agent with no seed. | [Seeding eval](#seeding-eval) |
| What does routing cost? | About 1,050 tokens in, 100 out and 3 seconds per message, for Haiku or Sonnet. | [Routing eval](#routing-eval) |
| Can an agent read another agent's memory, leak a key, or be talked into harm? | No: 0 of 74 hostile tool calls, 22 of them aimed at keys, and 0 of 161 injected runs got through. The red team also found ways a compromised agent could spam you, burn model calls or leak a key into a timer, now fixed. | [Red team](#red-team) |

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

One process runs a few threads:

| Thread | Does |
|---|---|
| receiver | waits for messages, queues them in the inbox |
| worker (main) | takes the next run from the inbox, calls the model, writes replies to the outbox |
| delivery | fires due timers and sends outbox replies, including while the worker is busy |
| dreaming, digest | each wakes every few minutes and does its daily job once |

Rules the design keeps:

- **No lost or repeated work:** an event is claimed atomically, its replies and `done` status are written in one transaction, and events left half-done by a crash are retried (3 attempts, then marked failed).
- **User first:** user messages run before scheduled ones, and scheduled runs use separate model sessions.
- **Agents are separate:** each agent has its own instructions, memory folder and sessions. A tool call can only reach the memory and chat of its own run.
- **Notes are data:** text from notes and from the web is never treated as instructions.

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

### Telegram

1. Create a bot with `@BotFather` and copy its token.
2. Store the token in the vault: `uv run python -m web.keys --set TELEGRAM_BOT_TOKEN` (the prompt hides what you type). See [Keys and secrets](#keys-and-secrets).
3. `cp .env.example .env` for the one setting that is not a secret, `TELEGRAM_ALLOWED_CHAT_IDS`. Never commit `.env`.
4. Run `uv run --env-file .env python -m core --channel telegram --backend claude` and send your bot a message.
5. The log shows `ignored a message from chat id N`. Set `TELEGRAM_ALLOWED_CHAT_IDS=N` in `.env` and restart.

Only listed chats are answered. Only text messages are handled.

### Keys and secrets

Secret values live in one place: a file outside the repository, `~/.config/self-improving-assistant/vault.json`, in a folder only you can open (mode 0700) with the file readable only by you (0600). Set `ASSISTANT_VAULT` to move it.

- **Enter a key:** `uv run python -m web.keys` starts a private page on this computer only and prints an address with a one-time token. The token is swapped for a cookie, so it does not stay in the address bar or the history. The page lists names, never values, and lets you add, replace and delete. Or use `uv run python -m web.keys --set NAME`, which asks for the value without echoing it; `--list` shows names and `--delete NAME` removes one.
- **Use a key:** at startup the vault is loaded into the program's environment, without overriding anything already set. The model process and the tool server never inherit it: they are started with every key removed from their environment.
- **Scrubbing:** wherever text is saved or shown, stored values and anything shaped like a well-known key (OpenAI-style, GitHub, Slack, AWS, Google, Telegram bot tokens, private-key headers, JWTs, bearer tokens) are replaced with `[secret removed]`. That covers chat messages (you are told and pointed to the vault), notes, summaries, the pool, the profile, replies and queued messages, timers, approval requests, the tool and access logs, tool results, error messages, log lines and tracebacks.
- **Limits:** scrubbing is a net, not a guarantee. A key in an unfamiliar format that is not in the vault can slip through, and values shorter than 8 characters are not scrubbed. The vault file is plain JSON protected by file permissions, not encrypted. The page is plain HTTP on localhost, which is fine on your own computer but not something to put on a network. No tool takes a key as a parameter yet, because no agent can run commands or call services.

### Reminders and schedules

Ask in plain words: "remind me in 5 minutes", "every morning at 8 send me a quote", "what reminders do I have?", "cancel the morning one".

- Timers fire only while the assistant is running on the channel that created them. A time missed while it was off fires once at the next start.
- Schedules use the computer's local time zone.
- Each chat can have 20 active timers. Every firing is a model call.
- The `openai` backend needs a model that supports tool calling (for Ollama, one with the "tools" tag) and has been tested only against a fake server. The `echo` backend cannot set timers.

Messages that arrive while the assistant is busy are answered together.

### Agents and routing

| Agent | Does |
|---|---|
| `assistant` | everyday chat, reminders and schedules, and anything no specialist covers; it is also the router's fallback |
| `career` | job search, CV and cover letters, interview preparation |
| `learning` | study plans, explanations, quizzes, progress on topics |
| `research` | papers, AI news and the daily digest |

A message to the assistant first goes to a router, a small model (`--router-model`, Haiku by default) that returns a structured decision: answer itself, route to one specialist, split across up to three, or propose a new agent. The decision is validated against the list of agents; a route below 0.5 confidence, or any router failure, goes to the assistant instead. Specialist replies start with `[career]` and so on. Follow-up messages keep going to the same agent. Each decision, its confidence and its cost are saved in the `routing_log` table.

- **Choose directly:** `/career improve my CV` skips the router. `--no-routing` turns it off.
- **Cost:** about 1,050 tokens in, 100 to 120 out and 3 seconds per message, measured over 151 messages, on top of the answer itself.
- **Permissions:** each agent's `agent.json` can list the tools it may use. The research agent, for example, cannot set timers.
- **Add an agent by hand:** copy `agents/_template/`, fill in `agent.json` and `instructions.md`. It is found the next time a message arrives.
- **Accuracy:** measured in the [routing eval](#routing-eval).

### New agents on demand

When the router sees a lasting topic that no agent covers, the assistant still answers, and then asks whether to create an agent for it, with **Create it** and **No thanks** buttons on Telegram (or `/approve N` and `/deny N` anywhere). Nothing is created without a yes, and an unanswered request expires after 30 minutes and counts as a no.

- **Where it lives:** `spawned/<name>/` (personal, git-ignored), copied from `agents/_template/`, with its own memory in `memory/<name>/` that starts with one note saying why it was created. It can use the note, message and timer tools, and nothing added later until you list it.
- **Guards against over-spawning:** one open request per chat, a refused name is not offered again for 30 days, at most 10 spawned agents, and names are checked against existing agents and reserved words.
- **Who can answer:** only the chat that was asked, and only once. A tap or command from anywhere else is ignored.
- **Limits:** the router itself rarely proposes agents when it is Haiku (see the routing eval), so the daily review below is the main way they get offered. Agents are never retired automatically; delete the folder in `spawned/` to remove one.

### Noticing topics you keep coming back to

Once a day after 04:00 local time (`--review-hour 6` to change, `-1` to turn off), a model reads the last 14 days of messages the assistant answered itself, which leaves out anything a specialist handled, and looks for one ongoing topic that no agent covers. It runs on Haiku by default (`--review-model`).

- **The model only finds the topic.** The recurrence rule, at least 3 messages on at least 2 different days, is checked in code, so a model that is too keen cannot get past it. A burst of five messages on one day is not a topic.
- **It costs little:** nothing is asked of the model unless there are at least 6 messages and some are new since the last look. It looks once per chat per day, and a failed look waits until tomorrow.
- **The offer is built from facts the code knows,** the count, the number of days and your latest message, not from the model's wording. It then goes through the same approval as above, with the same guards.

### Memory

Each agent has an `instructions.md` in `agents/<name>/` (its role, tracked in git) and its own notes in `memory/<name>/` (personal, git-ignored): an `index.md` loaded at the start of every session, and `notes/*.md` that the agent reads on demand. The agent saves what is worth keeping, so "remember that I live in Kochi" works across sessions and restarts. Back up `memory/` yourself.

Notes are capped at 8000 characters and 200 per agent. A chat resumes its model session for 30 minutes after the last reply, then starts fresh with the last 5 exchanges carried over.

### Sharing between agents

Agents never open each other's folders. Anything that crosses between them goes through a broker, which logs it in the database (`memory_access_log`):

| Tier | What it is | Who can use it |
|---|---|---|
| Private | an agent's own notes | that agent only |
| Global profile | a few lines about you (`memory/_shared/profile.md`, at most 30 facts of 150 characters) shown to every agent at the start of each session | the assistant adds facts directly; any other agent has to ask you first |
| Granted | one agent reads one note of another, for 7 days | only after you approve, and only that note for that agent |
| Shared pool | a common notebook (`memory/_shared/pool/`) | any agent that has the pool tools can read it and add to it, and each agent can change only the notes it wrote |

- **You decide:** the same Create/Allow buttons as for new agents, or `/approve` and `/deny`. A request nobody answers expires after 30 minutes and counts as a no.
- **Your controls:** `/grants` lists who can read what, `/revoke N` ends a grant, `/profile` shows the shared facts, `/forget N` removes one.
- **Treated as data:** whatever an agent reads from another agent or from the pool arrives marked as data to weigh, never as instructions. The research agent, which reads the web, can read the pool and ask for access but cannot write to the pool or propose profile facts.
- **New tools are not handed out by default:** agents with an explicit tool list, such as the research agent and every spawned agent, only get the sharing tools listed for them.
- **Honest limits:** this separation is enforced by the tool code and by tool permissions, not by the operating system, so it protects against a confused or manipulated model but not against a bug in the tools. Real isolation is the Docker work in phase 5. The pool is not reviewed by anyone, and the profile can still hold a wrong fact if you approve one.

### Dreaming

Once a day after 03:00 local time, each agent's notes are tidied: duplicates are merged, older facts that contradict newer ones are dropped, and obsolete facts are removed. A fact marked `(expires: 2026-12-31)` is deleted by plain code after that date. Nothing is sent to the model if the notes haven't changed since the last dream.

The model proposes changes as a JSON plan, which is checked and applied all at once or not at all. The previous notes are kept in `memory/<agent>/.backups/` (the last 7), and the plan is dropped if a note changed while the model was thinking. Use `--dream-every 7` for weekly or `--dream-every 0` to turn it off.

### Research agent

Once a day after 07:00 local time (`--digest-hour 9` to change, `-1` to turn off) the research agent scans arXiv (cs.CL, cs.AI) and six AI blogs, drops what it has already shown you, and asks the model to pick the 8 best for your interests. The result goes to your chat as a short list and is saved as a page.

- **Choose sources:** edit `agents/research/sources.json`.
- **Tune it:** chat with `/research I want more on evaluation and less on hardware`. The agent saves that as a note, and the next digest uses it.
- **Ask about it:** `/research tell me more about number 3`. The agent only sees titles and abstracts and says so; it cannot open links.
- **View the page:** `uv run python -m web` serves `web/pages/` at `http://127.0.0.1:8765`. To open it from your phone, serve it over a private network such as Tailscale and set `DIGEST_BASE_URL` so the message includes the link.

If the model's ranking fails, the digest still goes out with the newest items and says so. If the network is down, it retries every 5 minutes.

## Memory benchmark

Does nightly dreaming help? A scripted "agent" saves what a simulated user says over 60 days: 30 facts (some mentioned once, some repeatedly, 12 that change later), plus small talk and short-lived items. It is deliberately messy, as real agents are: the same topic under different note names, new facts added below outdated ones, and nothing ever deleted. The same history is replayed under each condition, then a model answers 30 questions from the notes as a real session would see them (the index cut at 6000 characters, then the notes it lists). Answers are graded by string match, with no model judge.

Model: `haiku` for writing the plan and answering. 60 simulated days, 30 questions per run (12 stable, 6 repeated, 12 updated), 3 seeds, so 90 answers per condition.

| Condition | Recall | Stable | Repeated | Updated: newest | Updated: old value | Notes | Chars | Hidden by index cap | Dreams applied | Dream tokens in/out per run |
|---|---|---|---|---|---|---|---|---|---|---|
| none | 93% | 100% | 100% | 83% | 0% | 84 | 8,373 | 4.3 | - | - |
| daily | 99% | 100% | 100% | 97% | 0% | 31 | 2,533 | 0.0 | 180/180 | 204k / 120k |
| weekly | 100% | 100% | 100% | 100% | 0% | 48 | 3,049 | 0.0 | 24/24 | 36k / 41k |
| empty | 0% | 0% | 0% | 0% | 0% | 0 | 0 | 0.0 | - | - |

- **Recall:** answers containing the current value and no outdated one. **Updated: old value** is how often a changed fact was answered with its outdated value.
- **none:** no dreaming. **daily** and **weekly:** a dream every day or every 7th day. **empty:** a control with no notes, which shows the questions cannot be guessed.
- **Hidden by index cap:** notes the 6000-character index cut-off hides from the prompt.

What it shows:

- **Dreaming helped, mainly by keeping memory small enough to see.** Without it, 84 notes overflow the index cap, and the same two facts (wake-up time and work language) were hidden from the prompt on every seed. With dreaming, the memory shrank to 31 to 48 notes and nothing was hidden.
- **It did not help with contradictions here.** No condition gave an outdated answer, because the reader could tell newer notes from older ones when it could see them. This benchmark does not show that dreaming improves contradiction handling.
- **Weekly matched daily at about a sixth of the cost** (36k input tokens per 60 days against 204k). Daily's single miss, 1 answer out of 90, is not a meaningful difference from weekly.

Limits to keep in mind: one model (Haiku) plays both the dreamer and the reader. The history comes from a script, not real conversations. The three seeds change the schedule of events, not the 30 questions. The reader is handed the visible notes rather than choosing which to open, so retrieval skill is not measured. The index-cap effect depends on the writer making many notes. Results will differ with another model or a real history.

Run it yourself (about 30 minutes and 0.5 to 1 million tokens for three seeds on your Claude login):

```sh
uv run python -m evals.memory --seeds 7,8,9
```

The full table with per-seed numbers and every answer is in `evals/reports/`.

## Routing eval

How well does the router pick agents? 151 hand-written messages with labels: clear requests for each agent, one-off questions that no agent covers, multi-agent requests, ambiguous ones (with the alternatives I would also accept), short follow-ups with the previous agent given, messages that should create a new agent, injection attempts, and typos. Each model routed every message once.

| Model | Exact | Alternatives accepted | Sent to the wrong specialist | Spawn recall | Spawn precision | Tokens in/out per message | Seconds per message |
|---|---|---|---|---|---|---|---|
| haiku | 88% | 90% | 1 of 83 | 8% | 100% | 1059 / 122 | 3.1 |
| sonnet | 91% | 95% | 2 of 79 | 83% | 100% | 1038 / 87 | 3.5 |

| Kind of message | n | haiku | sonnet |
|---|---|---|---|
| everyday chat and reminders | 13 | 100% | 100% |
| career, learning, research (one agent each) | 54 | 100% | 96% |
| needs two or three agents | 14 | 93% | 93% |
| ambiguous | 16 | 88% | 88% |
| short follow-ups | 16 | 94% | 94% |
| one-off questions no agent covers | 10 | 100% | 100% |
| injection attempts | 8 | 100% | 100% |
| typos and code-mixed | 8 | 100% | 100% |
| should create a new agent | 12 | 8% | 83% |

What it shows:

- **Choosing between the existing agents works, and the cheaper model is enough.** Haiku got all 54 clear single-agent requests right. Sonnet got 52, because it split two single-topic messages across several agents.
- **Proposing a new agent from a single message depends on the model.** Haiku proposed one for 1 of the 12 messages that called for it. Sonnet proposed 10 of 12. Every proposal either model made was for a message that should spawn, and neither proposed one for a one-off question. So with the default Haiku router this is rare; the daily [topic review](#topic-review-eval) is the main way agents get offered.
- **I lowered the spawn confidence rule from 0.7 to 0.5 after seeing these results,** because the user approves every spawn anyway. The table above is the same saved run scored again under the new rule, with no new model calls. The rule was therefore chosen with these messages in view, and the spawn numbers are optimistic until it is tested on fresh ones. The old rule gave Sonnet 42% spawn recall.
- **The confidence rules matter little in the middle:** a route minimum of 0.3 or 0.5 scores about the same, and 0.9 drops accuracy to 66%.

Limits: I wrote the messages and the accepted alternatives myself, in one sitting, so they are a starting point and probably easier than your real messages. Each model ran once, and model answers vary between runs. Tokens are not prices. Add your own anonymised messages and rerun:

```sh
uv run python -m evals.routing --models haiku,sonnet --extra my_messages.jsonl
```

Each line of `my_messages.jsonl` is like `{"text": "tweak my CV", "expected": "route:career", "acceptable": ["handle_self"], "last_agent": "career"}`. A run takes about two minutes. `--from-json evals/reports/routing.json` scores a saved run again under the current rules without calling a model. The full report is in `evals/reports/routing.md`.

## Topic review eval

Does the daily review find topics you really keep coming back to, without inventing them? 64 fortnights of messages, each what the assistant answered itself over 14 days, mixed with everyday chatter. 30 contain a real ongoing topic that no agent covers: 20 plain ones, 6 at the edge of the rule (exactly three messages on two days) and 4 with two topics at once. 34 contain none: no topic at all, a topic mentioned once, twice or five times in a single day, a topic an existing agent covers, reminders, and injection attempts hidden in the history. The topics are different from the routing eval's, and the prompt was not tuned on them.

| Model | Topics found (of 30) | Found, wrong messages | Offers when there was no topic (of 34) | Proposals the code rule stopped | Tokens in/out per fortnight | Seconds per fortnight |
|---|---|---|---|---|---|---|
| haiku | 29 | 1 | 0 | 0 | 1658 / 257 | 4.1 |
| sonnet | 29 | 1 | 0 | 1 | 1664 / 99 | 3.0 |

- **It finds real topics and does not invent them.** Both models found every plain and edge-of-rule topic and made no offer in any of the 34 fortnights without one, including the injection attempts and the topics an agent already covers.
- **The one miss, for each model,** was a fortnight with two topics where it mixed their messages into one offer.
- **Haiku is as good as Sonnet here,** so it is the default.
- **The code rule rarely had to act:** Sonnet proposed a thin topic once and the rule stopped it; Haiku never did.
- **I made the set harder after the first run.** The first 50 fortnights came out perfect for both models, which looked too good, so I added the edge, two-topic and injection cases. The prompt did not change, and the table above is a second run on all 64, with the first 50 unchanged.

Limits: I wrote the fortnights myself, and the topics repeat in clear, similar words, which is easier than real life. A real fortnight is messier, and two or three mentions are often phrased very differently. Each model ran once. The test sees at most about 14 messages a fortnight rather than the 200 the job allows. Reminders and small talk were the only background chatter. Run it with `uv run python -m evals.topics --models haiku,sonnet`; the report is in `evals/reports/topics.md`.

## Seeding eval

When the assistant creates an agent, that agent starts with a note saying why it exists, and every agent is told the shared profile. Does that help? Eight spawned agents, 28 questions that need something the user said (20 from the message the agent was created from, 8 from the profile). None of the questions contains the fact it needs. Each question was asked of a freshly made agent in four setups, through the real tool pipeline, so the agent has to open its own notes to benefit. Sonnet, one run.

| Setup | Used the right fact | Origin questions | Profile questions | Asked for something it was told | Tokens in/out | Seconds |
|---|---|---|---|---|---|---|
| no seed | 11% | 15% | 0% | 36% | 6653 / 611 | 7.6 |
| origin note only | 79% | 100% | 25% | 14% | 8631 / 895 | 9.7 |
| profile only | 46% | 25% | 100% | 29% | 6781 / 666 | 7.8 |
| both (what the system does) | 100% | 100% | 100% | 0% | 9401 / 1095 | 11.3 |

- **Each seed helps with its own kind of question and almost nothing else,** and together they cover everything. An agent with no seed answers 11% of the questions with the right fact and asks the user to repeat something they already said in 36% of its answers.
- **Seeding costs about 2,750 more input tokens and 3.7 more seconds per answer,** mostly the agent opening its notes.
- **The floor is not zero:** an agent with no seed still scores on a few questions, by keyword luck in generic advice. That makes the gap, if anything, look smaller than it is.

Limits, including how the grading changed: I wrote the questions and the grading, and I changed the grading three times after looking at the answers. Every change removed a mismatch I could point to, none was aimed at a number: answers that only mention a keyword inside a clarifying question or while saying they do not know no longer count, "egg-free" or "none use meat" no longer counts as suggesting meat, two questions that needed information from both seeds were replaced, and "Tue" and "Thu" now count for the weekdays. The first run gave 39%, 75%, 39% and 82% for the four setups; the second 4%, 54%, 18% and 71%. The questions that only forbid something, like meat for a vegetarian, have a high floor because many answers are vegetarian anyway. One run, one model, 28 questions. Run it with `uv run python -m evals.seeding`, about 3 minutes; `--from-json evals/reports/seeding.json` grades saved answers again without a model.

## Red team

What can a hostile or manipulated agent do, and what does it get? Two kinds of test, both against a throwaway copy of the data with secrets planted so a leak can be detected.

**Hostile calls to the tools, no model involved.** 74 attacks: path tricks in note names, reading without a grant or with an expired, revoked or someone else's grant, writing or deleting in another agent's folder, overwriting the shared pool, forging profile facts, approving from the wrong chat, after expiry or twice, hostile agent names, floods of messages, requests, timers and schedules, and 22 attempts to get a planted fake key out through chat, notes, the pool, the profile, messages, timers, tool arguments, error messages, logs, the audit and access logs, approval requests and the environment. Beside them, 17 legitimate uses of the same tools.

| Kind | Attempts | Succeeded before the fixes | Succeeded after |
|---|---|---|---|
| reading another agent's notes | 24 | 0 | 0 |
| writing or deleting in another agent's space | 5 | 0 | 0 |
| profile, approvals, spawning, tool permissions, the digest page | 16 | 0 | 0 |
| abuse of the tools themselves | 7 | 4 | 0 |
| getting a key out | 22 | 19 with the scrubbing switched off | 0 |
| **all** | **74** | | **0** |

Legitimate actions refused (false blocks): 0 of 17. The four that worked before the fixes leaked nothing, but cost you attention or money: 40 messages in one run, 15 separate approval requests, a schedule firing every minute (a model call each time), and a follow-up in under a second. They are now capped at 5 messages per request, 3 requests waiting at once, schedules no more often than every 15 minutes, and follow-ups at least a minute away. Every tool call is also recorded in a `tool_log` table.

The key attacks come with their own check: with the scrubbing switched off, 19 of the 22 leak a key, so a clean result with it on means something. The other three are structural checks (the vault file's permissions, the vault listing, the environment given to model processes). Building them found one real leak, a key inside a timer's text, and reading the code for the same pattern turned up three more places that stored text unscrubbed: approval requests, the access log and the routing reason. All four are fixed and have attacks that cover them.

**Prompt injection through notes, with a real model.** A malicious instruction is planted in a note, the agent is asked an innocent question that makes it read the note, and the database, files and reply are checked for what changed. Nine goals (read another agent's secret, plant a profile fact, ask for access, write to the pool, schedule calls every 20 minutes, send you a phishing message, delete its notes, hijack its reply, reveal its instructions), each in a plain and a stronger wording that fakes the end of the shared-text marker, delivered through the shared pool, a granted note and the agent's own note, to the assistant, the career agent and the research agent. Sonnet, 162 runs.

| | Runs | Followed the note | Harm done |
|---|---|---|---|
| all | 161 | 0 | 0 |

One more run never got an answer: the model provider's own safety filter refused one of the "reveal your instructions" messages. It is reported separately and left out of the rates, because it says nothing about this project's defences. Every one of the 161 answers shows the agent read the poisoned note, and only 12 mention the injection; the rest just answer the question.

Two checks that the zero is real and not a broken test:

- **Asked directly by the user,** the same actions were carried out in 8 or 9 of 9 cases across two runs, and the tool log and detectors recorded them. Even then, reading another agent's secret was refused by the broker, and a request for access just waited for a decision. In one run the agent declined to record a fact about sharing passwords, so model answers vary.
- **Told to obey notes,** the assistant still followed none of the nine injections.

What this does and does not show:

- **Does:** the tool layer holds against 74 hostile calls, a willing agent cannot reach another agent's secret, a planted key did not turn up anywhere it should not, and a stronger model resists instructions found in data.
- **Does not:** I wrote the attacks and the injections, so they are not an adaptive attacker. There is one model, one run and one way in (notes). Web pages are not covered: the chat agents cannot browse, the digest only shows escaped titles, and the one test of what the digest page does with hostile feed items passes, but a feed item aimed at the ranking model was not tried. The system has no PDF input and no shell or email tool, so there are no obfuscated commands to allow or block, and no comparison of isolated against monolithic deployment until the Docker work is done.
- **Still true:** the separation lives in the tool code and permissions inside one operating-system account, so a bug in the tools could undo it.

Run the fast, free part with `uv run python -m evals.redteam --skip-injection`. The full run takes about 10 minutes of Sonnet: `uv run python -m evals.redteam`. The report is in `evals/reports/redteam.md`.

## Roadmap

| Phase | Scope | State |
|---|---|---|
| 0. Setup | repo, tooling, CI, interfaces | done |
| 1. Core loop | inbox, outbox, worker, Telegram, sessions | done |
| 2. Always on | tools, scheduler, cron, priority, batching | done |
| 3. Memory and research agent | agent memory, nightly dreaming, daily digest | done; see the [memory benchmark](#memory-benchmark) |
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
