# Using the assistant

Setup and day-to-day use of each feature. Start with the [quickstart](../README.md#quickstart).

## Settings

Settings live in `assistant.yaml` in the folder you run the assistant from. Every setting has a default, so the file is optional and may hold only what you change.

- **Write one:** `uv run python -m core init` writes a commented file with your computer's time zone. Add `--backend claude`, `--channel telegram` or `--timezone Europe/Berlin` to fill those in, and `--force` to replace an existing file.
- **Check it:** `uv run python -m core doctor` reads the file and says what is wrong: an unknown setting or a typo, a time zone it does not know, a model CLI that is missing, a Telegram token that is missing or refused, an empty list of allowed chats. It exits with an error when something needs fixing, so it also works in a script.
- **Flags win:** any flag (`--backend`, `--channel`, `--model`, `--timezone`, `--review-hour`, `--digest-hour`, `--dream-every`, `--no-routing`, …) overrides the file for that run, so the commands from earlier versions still work. `--config other.yaml` reads another file.
- **No keys here:** the file names the variable that holds the Telegram token (`telegram.token_env`), never the token. It is git-ignored because it holds your chat id.

| Setting | Default | Meaning |
|---|---|---|
| `channel` | `console` | `console`, `telegram`, `slack` or `email` |
| `channels` | none | several at once, e.g. `[telegram, slack, email]`; overrides `channel` |
| `backend` | `echo` | `echo` (no model), `claude`, `openai` or `codex` |
| `model` | the backend's | the model the backend uses |
| `timezone` | this computer's | reminders, schedules and the daily jobs use it |
| `routing.enabled`, `routing.model` | `true`, `haiku` | the router and its Claude model |
| `memory.backend` | `files` | where agents keep their notes: `files` or `sqlite` |
| `memory.files.directory` | `{root}/{agent}` | `{root}` is this project's `memory/` folder; keep both placeholders |
| `memory.sqlite.path` | `{root}/{agent}/memory.db` | one database per agent |
| `dreaming.every_days`, `dreaming.hour` | `1`, `3` | nightly memory tidying; `0` days turns it off |
| `review.hour`, `review.model` | `4`, `haiku` | the daily topic review; `-1` turns it off |
| `digest.hour`, `digest.base_url` | `7`, the dashboard | the research digest; `-1` turns it off |
| `telegram.token_env`, `telegram.allowed_chats` | `TELEGRAM_BOT_TOKEN`, none | which variable holds the token, and who is answered |
| `slack.bot_token_env`, `slack.app_token_env`, `slack.allowed_users` | `SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`, none | see [Slack](#slack) |
| `email.*` | none | see [Email](#email) |
| `web.enabled`, `web.host`, `web.port` | `true`, `127.0.0.1`, `8765` | the [dashboard](#dashboard) |

## Models

The backends come from [swapkit-chat](https://github.com/msmidhunms/swapkit/tree/main/packages/chat); `backend` in `assistant.yaml` picks one, and `llm/chat.py` adds this app's tools to it.

- `claude` runs the Claude Code CLI you are signed in to, with no built-in tools, only the assistant's own.
- `codex` runs OpenAI's Codex CLI you are signed in to (`codex login`). Your Codex config, rules, hooks and plugins are not loaded, its shell, browser, apps and image tools are switched off, and a new thread runs read-only in an empty folder, so it answers and calls the assistant's tools. Codex keeps a few tools of its own that cannot be switched off, including one that starts sub-agents. Routing and the daily review use the same model. Tested on a live account with Codex 0.172: setting and listing a reminder.
- `openai` talks to any OpenAI-compatible server (`LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`), Ollama by default.
- `echo` repeats your message, for trying the assistant out with no model.

## Telegram

1. Create a bot with `@BotFather` and copy its token.
2. Store the token in the vault: `uv run python -m web.keys --set TELEGRAM_BOT_TOKEN` (the prompt hides what you type). See [Keys and secrets](#keys-and-secrets).
3. Run `uv run python -m core init --channel telegram --backend claude`, then `uv run python -m core` and send your bot a message.
4. The log shows `ignored a message from chat id N`. Put it in `assistant.yaml` as `allowed_chats: ["N"]` under `telegram:` and restart. `uv run python -m core doctor` confirms the bot and the chat list. (`TELEGRAM_ALLOWED_CHAT_IDS` in the environment still works too.)

Only listed chats are answered. Only text messages are handled.

## Slack

The bot answers your direct messages, and `@assistant …` in a channel you add it to. It uses Socket Mode, so nothing on your computer has to be reachable from the internet. A free Slack workspace is enough.

1. At [api.slack.com/apps](https://api.slack.com/apps), choose **Create New App → From a manifest** and paste [`docs/slack-manifest.yaml`](slack-manifest.yaml). It asks only for direct messages, mentions and buttons.
2. **Install to Workspace**, then copy the **Bot User OAuth Token** (`xoxb-…`). Under **Basic Information → App-Level Tokens**, create one with the `connections:write` scope (`xapp-…`).
3. Store both in the vault: `uv run python -m web.keys --set SLACK_BOT_TOKEN` and `--set SLACK_APP_TOKEN`.
4. Find your member id (your Slack profile → ⋯ → **Copy member ID**) and list it in `assistant.yaml` under `slack: allowed_users: ["U0123ABCD"]`.
5. Add `slack` to `channels`, run `uv run python -m core doctor`, then start the assistant and message the app.

Messages from anyone else are ignored. Allow and Deny appear as buttons. Reminders and the digest go to your direct-message chat with the bot.

## Email

Give the assistant a mailbox of its own, such as a new Gmail or Fastmail address, and write to it, or forward mail to it, from your own address. It checks for unread mail every minute and answers in the same thread.

1. Create the mailbox and an **app password** for it (Gmail: turn on 2-step verification, then Google Account → Security → App passwords).
2. Store it: `uv run python -m web.keys --set EMAIL_PASSWORD`.
3. In `assistant.yaml`:

   ```yaml
   channels: [telegram, email]
   email:
     address: my.assistant@gmail.com
     imap_host: imap.gmail.com
     smtp_host: smtp.gmail.com      # port 465; set smtp_port: 587 for STARTTLS
     allowed_senders: ["you@example.com"]
   ```

4. `uv run python -m core doctor` logs in to both servers and says what is wrong.

- **Only you:** a sender's address is easy to fake, so a message is accepted only when your provider verified the sender's domain (DMARC passed, or DKIM passed for that domain), and only from `allowed_senders`. Anything else is left unread. If your provider adds no verdict, `require_authenticated: false` turns the check off, and then anyone who fakes your address can write to the assistant.
- **What it reads:** the plain-text part of the mail, without quoted earlier mail or your signature. Attachments are ignored.
- **Approvals:** a request arrives with "reply /approve 5" under it; reply with just that line.

## Keys and secrets

Secret values live in one place: a file outside the repository, `~/.config/self-improving-assistant/vault.json`, in a folder only you can open (mode 0700) with the file readable only by you (0600). Set `ASSISTANT_VAULT` to move it.

- **Enter a key:** `uv run python -m web.keys` starts a private page on this computer only and prints an address with a one-time token. The token is swapped for a cookie, so it does not stay in the address bar or the history. The page lists names, never values, and lets you add, replace and delete. Or use `uv run python -m web.keys --set NAME`, which asks for the value without echoing it; `--list` shows names and `--delete NAME` removes one.
- **Use a key:** at startup the vault is loaded into the program's environment, without overriding anything already set. The model process and the tool server never inherit it: they are started with every key removed from their environment.
- **Scrubbing:** wherever text is saved or shown, stored values and anything shaped like a well-known key (OpenAI-style, GitHub, Slack, AWS, Google, Telegram bot tokens, private-key headers, JWTs, bearer tokens) are replaced with `[secret removed]`. That covers chat messages (you are told and pointed to the vault), notes, summaries, the pool, the profile, replies and queued messages, timers, approval requests, the tool and access logs, tool results, error messages, log lines and tracebacks.
- **Limits:** scrubbing is a net, not a guarantee. A key in an unfamiliar format that is not in the vault can slip through, and values shorter than 8 characters are not scrubbed. The vault file is plain JSON protected by file permissions, not encrypted. The page is plain HTTP on localhost, which is fine on your own computer but not something to put on a network. No tool takes a key as a parameter yet, because no agent can run commands or call services.

## Reminders and schedules

Ask in plain words: "remind me in 5 minutes", "every morning at 8 send me a quote", "what reminders do I have?", "cancel the morning one".

- Timers fire only while the assistant is running on the channel that created them, and reply there. A time missed while it was off fires once at the next start.
- Schedules use the `timezone` in `assistant.yaml` (the computer's if unset), also in the tool server, so "every weekday at 09:00" means 09:00 where you are. A schedule keeps its hour when the clocks change; a time the clocks skip fires an hour later, and a time that happens twice fires once.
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

Each agent has an `instructions.md` in `agents/<name>/` (its role, tracked in git) and its own notes in `memory/<name>/` (personal, git-ignored): an `index.md` loaded at the start of every session, and `notes/*.md` that the agent reads on demand. With `memory.backend: sqlite`, both are in one `memory.db` instead. The agent saves what is worth keeping, so "remember that I live in Kochi" works across sessions and restarts. Back up `memory/` yourself.

- **Search:** an agent can search all its notes with `search_notes`, which finds the lines that match a question by their words and word pieces (so "allergy" finds "allergic"), offline and with nothing to download. Newer lines rank a little higher, so an update comes before what it replaced. The `sqlite` backend uses SQLite's full-text search instead, which does neither. See the [retrieval eval](evals.md#retrieval-eval).
- **Recall before answering:** the three best-matching lines, if they match well enough, are added to each message you send, marked as the agent's own records and not as instructions, with the date each note last changed. One shared word is not enough to add a line.

**Changing the backend:** set `memory.backend: sqlite` in `assistant.yaml`, then copy your notes over with the assistant stopped. The Markdown notes are only read, never changed, and a second run adds nothing twice:

```sh
uv run python -m scripts.migrate_memory --dry-run   # shows what would be copied
uv run python -m scripts.migrate_memory
```

It copies from `files` only. Notes written to SQLite later are not copied back if you switch to `files` again.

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

Once a day after 03:00 in your time zone (`dreaming.hour`), each agent's notes are tidied: duplicates are merged, older facts that contradict newer ones are dropped, and obsolete facts are removed. A fact marked `(expires: 2026-12-31)` is deleted by plain code after that date. Nothing is sent to the model if the notes haven't changed since the last dream.

The model proposes changes as a JSON plan, which is checked and applied all at once or not at all. With the `files` backend, the previous notes are kept in `memory/<agent>/.backups/` (the last 7); `sqlite` keeps no backups. The plan is dropped if a note changed while the model was thinking. Set `dreaming.every_days: 7` (or `--dream-every 7`) for weekly, or `0` to turn it off.

## Research agent

Once a day after 07:00 in your time zone (`digest.hour: 9` to change, `-1` to turn off) the research agent scans arXiv (cs.CL, cs.AI) and six AI blogs, drops what it has already shown you, and asks the model to pick the 8 best for your interests. The result goes to your chat as a short list and is saved as a page.

- **Choose sources:** edit `agents/research/sources.json`.
- **Tune it:** chat with `/research I want more on evaluation and less on hardware`. The agent saves that as a note, and the next digest uses it.
- **Ask about it:** `/research tell me more about number 3`. The agent only sees titles and abstracts and says so; it cannot open links.
- **View the page:** the [dashboard](#dashboard) serves the digest pages, and the digest message links to them. Without the dashboard, `uv run python -m web` serves `web/pages/` on its own. To open a page from your phone, serve it over a private network such as Tailscale and set `digest.base_url` so the message carries that address.

If the model's ranking fails, the digest still goes out with the newest items and says so. If the network is down, it retries every 5 minutes.

## Dashboard

While the assistant runs, `http://127.0.0.1:8765/` shows Orbit, the assistant's character, on a stage with a box to ask it something. Its reply appears in a speech bubble, and Orbit shows what the assistant is doing: listening while you type, thinking while your message waits, working while a tool runs, and a happy hop when the reply arrives. Left alone, it wanders the platform, waves, spins and now and then dances, and after three quiet minutes it naps until you do something. While a tool that looks things up runs, it searches with a sweeping light. Click it to wave, double-click to dance, or type `/dance`, `/wave` or `/spin`, which play on the page and are never sent. Orbit is drawn in 3D with three.js, which is kept in the repository so the page works offline; on a computer without WebGL a flat Orbit shows instead.

**Expand** (or Esc) opens the rest:

- **Chats:** every conversation, newest first, and **New chat** to start a fresh one. Each chat is a chat of its own, alongside Telegram or the terminal, and goes through the same inbox, so `/career …`, `/approve` and key scrubbing work the same. Replies show formatting: lists, code, bold and links.
- **Approvals:** every request waiting for you, from any chat, with Allow and Deny. An answer given here is also reported in the chat that asked.
- **Memory:** each agent's notes, the shared profile and open grants. Search, edit, add or forget a note; "Where it came from" shows the messages that led the agent to write it. Edits follow the same rules as the agent's own (size limits, keys removed) and are logged as yours.
- **Jobs:** every reminder and repeating job, in your time zone, with Cancel.
- **Activity:** recent routing decisions with the reason and confidence, and recent tool calls.
- **Settings:** Orbit's look: Sunny, Duo or Comet, picked by time of day (the default), by your computer's light or dark mode, or fixed. Kept in your browser.

It is for you on your own computer. It answers only requests addressed to `127.0.0.1` or `localhost`, accepts changes only from its own page (JSON with the page's header, which another site cannot send without your browser asking first), and cannot be shown inside another site. It has no password, so do not set `web.host` to an address other people can reach. Turn it off with `web.enabled: false`, or move it with `web.port`.
