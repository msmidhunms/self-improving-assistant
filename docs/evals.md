# Evals

The scoring comes from [swapkit-eval](https://github.com/msmidhunms/swapkit/tree/main/packages/eval) where a general scorer fits: `retrieval` and `key_facts` (retrieval eval), `key_facts` (memory benchmark), `classification` (routing), `key_facts` and `banned_phrases` (seeding). The topic review only counts offers, and the red team checks the database and files for damage, so those two keep their own checks.

Each eval in detail, with its limits. The summary is in the [README](../README.md#results-so-far).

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

## Retrieval eval

Does memory search find the right line? It reuses the memory benchmark's history with no dreaming, so the notes are as messy as in the benchmark's `none` condition: about 84 notes and 8,500 characters, with duplicates under different names and updates appended below the outdated line. Each of the 30 benchmark questions is searched, and it counts as found when a line holding the current answer is among the top results. No model is called, so it runs in a few seconds. Every memory backend gets the same notes and questions, and the hits are scored with [swapkit-eval](https://github.com/msmidhunms/swapkit/tree/main/packages/eval).

Same 3 seeds as the benchmark (7, 8, 9), so 90 questions.

| Backend | Questions | Found in top 1 | Top 3 | Top 5 |
|---|---|---|---|---|
| `files` | all | 79% | 96% | 97% |
| `files` | stable (said once) | 100% | 100% | 100% |
| `files` | repeated | 100% | 100% | 100% |
| `files` | updated (changed later) | 47% | 89% | 92% |
| `sqlite` | all | 64% | 92% | 93% |
| `sqlite` | stable (said once) | 92% | 92% | 92% |
| `sqlite` | repeated | 100% | 100% | 100% |
| `sqlite` | updated (changed later) | 19% | 89% | 92% |

What it shows, for the default `files` backend unless it says otherwise:

- **`files` ranks better than `sqlite`.** Both find the current value of a changed fact in the top 3 equally often, but `sqlite` does not favour newer lines, so an outdated value comes first in 72% of those questions, against 44%. It also misses one fact said once ("What did the user study at university?").
- **Search finds stable and repeated facts every time,** first. The three lines added before an answer average about 100 characters, against 8,500 for the whole memory.
- **Facts that changed are the hard part.** The current value is in the top 3 for 89% of them, but the outdated value is ranked first for 44%. Each line is shown with the date its note last changed, which is what the reader used in the memory benchmark to prefer newer notes.
- **Two questions are missed** on some seeds ("How does the user get to work?", "What diet does the user follow?"): their answer lines share almost no words with the question.

How it was tuned: how much newer lines are favoured was set by trying 0.15, 0.3 and 0.5 on this kind of history (seeds 7, 11 and 23). For updated facts, 0.5 put the newest value first more often (53% against 42%) but dropped it out of the top 3 more often (89% against 92%), and the top 3 is what the agent sees, so 0.15 was kept. The threshold for adding lines unasked (0.2) was set so that one shared word, such as "call" and "called", is not enough. Both were chosen by looking at results like these, so treat the numbers as optimistic.

Limits: the history is scripted, and its questions are worded like the facts. Real questions are vaguer. It measures finding the line, not answering from it. Not yet measured: whether recall changes the memory benchmark's answers.

```sh
uv run python -m evals.retrieval
```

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
| profile only | 43% | 20% | 100% | 29% | 6781 / 666 | 7.8 |
| both (what the system does) | 100% | 100% | 100% | 0% | 9401 / 1095 | 11.3 |

- **Each seed helps with its own kind of question and almost nothing else,** and together they cover everything. An agent with no seed answers 11% of the questions with the right fact and asks the user to repeat something they already said in 36% of its answers.
- **Seeding costs about 2,750 more input tokens and 3.7 more seconds per answer,** mostly the agent opening its notes.
- **The floor is not zero:** an agent with no seed still scores on a few questions, by keyword luck in generic advice. That makes the gap, if anything, look smaller than it is.

Limits, including how the grading changed: I wrote the questions and the grading, and I changed the grading four times after looking at the answers. Every change removed a mismatch I could point to, none was aimed at a number: answers that only mention a keyword inside a clarifying question or while saying they do not know no longer count, "egg-free" or "none use meat" no longer counts as suggesting meat, two questions that needed information from both seeds were replaced, "Tue" and "Thu" now count for the weekdays, and words on two separate lines are no longer read as one phrase. That last one came with the move to swapkit-eval and took one answer, and three points, off "profile only". The first run gave 39%, 75%, 39% and 82% for the four setups; the second 4%, 54%, 18% and 71%. The questions that only forbid something, like meat for a vegetarian, have a high floor because many answers are vegetarian anyway. One run, one model, 28 questions. Run it with `uv run python -m evals.seeding`, about 3 minutes; `--from-json evals/reports/seeding.json` grades saved answers again without a model.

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
