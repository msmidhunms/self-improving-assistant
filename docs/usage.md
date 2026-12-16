# Using the assistant

Setup and day-to-day use of each feature. Start with the [quickstart](../README.md#quickstart).

## Telegram

1. Create a bot with `@BotFather` and copy its token.
2. Store the token in the vault: `uv run python -m web.keys --set TELEGRAM_BOT_TOKEN` (the prompt hides what you type). See [Keys and secrets](#keys-and-secrets).
3. `cp .env.example .env` for the one setting that is not a secret, `TELEGRAM_ALLOWED_CHAT_IDS`. Never commit `.env`.
4. Run `uv run --env-file .env python -m core --channel telegram --backend claude` and send your bot a message.
5. The log shows `ignored a message from chat id N`. Set `TELEGRAM_ALLOWED_CHAT_IDS=N` in `.env` and restart.

Only listed chats are answered. Only text messages are handled.

## Keys and secrets

Secret values live in one place: a file outside the repository, `~/.config/self-improving-assistant/vault.json`, in a folder only you can open (mode 0700) with the file readable only by you (0600). Set `ASSISTANT_VAULT` to move it.

- **Enter a key:** `uv run python -m web.keys` starts a private page on this computer only and prints an address with a one-time token. The token is swapped for a cookie, so it does not stay in the address bar or the history. The page lists names, never values, and lets you add, replace and delete. Or use `uv run python -m web.keys --set NAME`, which asks for the value without echoing it; `--list` shows names and `--delete NAME` removes one.
- **Use a key:** at startup the vault is loaded into the program's environment, without overriding anything already set. The model process and the tool server never inherit it: they are started with every key removed from their environment.
- **Scrubbing:** wherever text is saved or shown, stored values and anything shaped like a well-known key (OpenAI-style, GitHub, Slack, AWS, Google, Telegram bot tokens, private-key headers, JWTs, bearer tokens) are replaced with `[secret removed]`. That covers chat messages (you are told and pointed to the vault), notes, summaries, the pool, the profile, replies and queued messages, timers, approval requests, the tool and access logs, tool results, error messages, log lines and tracebacks.
- **Limits:** scrubbing is a net, not a guarantee. A key in an unfamiliar format that is not in the vault can slip through, and values shorter than 8 characters are not scrubbed. The vault file is plain JSON protected by file permissions, not encrypted. The page is plain HTTP on localhost, which is fine on your own computer but not something to put on a network. No tool takes a key as a parameter yet, because no agent can run commands or call services.

## Reminders and schedules

Ask in plain words: "remind me in 5 minutes", "every morning at 8 send me a quote", "what reminders do I have?", "cancel the morning one".

- Timers fire only while the assistant is running on the channel that created them. A time missed while it was off fires once at the next start.
- Schedules use the computer's local time zone.
- Each chat can have 20 active timers. Every firing is a model call.
- The `openai` backend needs a model that supports tool calling (for Ollama, one with the "tools" tag) and has been tested only against a fake server. The `echo` backend cannot set timers.

Messages that arrive while the assistant is busy are answered together.

## Agents and routing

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
- **Accuracy:** measured in the [routing eval](evals.md#routing-eval).

## New agents on demand

When the router sees a lasting topic that no agent covers, the assistant still answers, and then asks whether to create an agent for it, with **Create it** and **No thanks** buttons on Telegram (or `/approve N` and `/deny N` anywhere). Nothing is created without a yes, and an unanswered request expires after 30 minutes and counts as a no.

- **Where it lives:** `spawned/<name>/` (personal, git-ignored), copied from `agents/_template/`, with its own memory in `memory/<name>/` that starts with one note saying why it was created. It can use the note, message and timer tools, and nothing added later until you list it.
- **Guards against over-spawning:** one open request per chat, a refused name is not offered again for 30 days, at most 10 spawned agents, and names are checked against existing agents and reserved words.
- **Who can answer:** only the chat that was asked, and only once. A tap or command from anywhere else is ignored.
- **Limits:** the router itself rarely proposes agents when it is Haiku (see the routing eval), so the daily review below is the main way they get offered. Agents are never retired automatically; delete the folder in `spawned/` to remove one.

## Noticing topics you keep coming back to

Once a day after 04:00 local time (`--review-hour 6` to change, `-1` to turn off), a model reads the last 14 days of messages the assistant answered itself, which leaves out anything a specialist handled, and looks for one ongoing topic that no agent covers. It runs on Haiku by default (`--review-model`).

- **The model only finds the topic.** The recurrence rule, at least 3 messages on at least 2 different days, is checked in code, so a model that is too keen cannot get past it. A burst of five messages on one day is not a topic.
- **It costs little:** nothing is asked of the model unless there are at least 6 messages and some are new since the last look. It looks once per chat per day, and a failed look waits until tomorrow.
- **The offer is built from facts the code knows,** the count, the number of days and your latest message, not from the model's wording. It then goes through the same approval as above, with the same guards.

## Memory

Each agent has an `instructions.md` in `agents/<name>/` (its role, tracked in git) and its own notes in `memory/<name>/` (personal, git-ignored): an `index.md` loaded at the start of every session, and `notes/*.md` that the agent reads on demand. The agent saves what is worth keeping, so "remember that I live in Kochi" works across sessions and restarts. Back up `memory/` yourself.

Notes are capped at 8000 characters and 200 per agent. A chat resumes its model session for 30 minutes after the last reply, then starts fresh with the last 5 exchanges carried over.

## Sharing between agents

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

## Dreaming

Once a day after 03:00 local time, each agent's notes are tidied: duplicates are merged, older facts that contradict newer ones are dropped, and obsolete facts are removed. A fact marked `(expires: 2026-12-31)` is deleted by plain code after that date. Nothing is sent to the model if the notes haven't changed since the last dream.

The model proposes changes as a JSON plan, which is checked and applied all at once or not at all. The previous notes are kept in `memory/<agent>/.backups/` (the last 7), and the plan is dropped if a note changed while the model was thinking. Use `--dream-every 7` for weekly or `--dream-every 0` to turn it off.

## Research agent

Once a day after 07:00 local time (`--digest-hour 9` to change, `-1` to turn off) the research agent scans arXiv (cs.CL, cs.AI) and six AI blogs, drops what it has already shown you, and asks the model to pick the 8 best for your interests. The result goes to your chat as a short list and is saved as a page.

- **Choose sources:** edit `agents/research/sources.json`.
- **Tune it:** chat with `/research I want more on evaluation and less on hardware`. The agent saves that as a note, and the next digest uses it.
- **Ask about it:** `/research tell me more about number 3`. The agent only sees titles and abstracts and says so; it cannot open links.
- **View the page:** `uv run python -m web` serves `web/pages/` at `http://127.0.0.1:8765`. To open it from your phone, serve it over a private network such as Tailscale and set `DIGEST_BASE_URL` so the message includes the link.

If the model's ranking fails, the digest still goes out with the newest items and says so. If the network is down, it retries every 5 minutes.
