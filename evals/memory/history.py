"""A synthetic history for the memory benchmark.

A scripted "agent" saves what a user says over many days, the messy way real agents do:
duplicate notes under different names, new facts appended below outdated ones, and plenty of
small talk. The writer is identical for every benchmark condition, so only dreaming differs.
Everything is seeded, so the same seed gives the same history.
"""

import os
import random
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from core.memory import Memory

START = date(2026, 9, 1)

# topic, question, values over time (the last is current), statement template
SLOTS = [
    # said once
    ("dog", "What is the name of the user's dog?", ("Biscuit",), "The user's dog is called {}."),
    ("sister", "What is the name of the user's sister?", ("Anjali",), "The user's sister is {}."),
    ("car", "Which car does the user drive?", ("Skoda Kushaq",), "The user drives a {}."),
    ("allergy", "Which food is the user allergic to?", ("cashews",), "The user is allergic to {}."),
    ("degree", "What did the user study at university?", ("metallurgy",), "The user studied {}."),
    ("birthday", "When is the user's birthday?", ("14 March",), "The user's birthday is {}."),
    (
        "novel",
        "What is the user's favourite novel?",
        ("Solaris",),
        "The user's favourite novel is {}.",
    ),
    (
        "instrument",
        "Which instrument does the user play?",
        ("mridangam",),
        "The user plays the {}.",
    ),
    (
        "manager",
        "What is the name of the user's manager?",
        ("Priya Nair",),
        "The user's manager is {}.",
    ),
    (
        "race",
        "Which race is the user training for?",
        ("Auroville Marathon",),
        "The user is training for the {}.",
    ),
    (
        "club",
        "Which football club does the user support?",
        ("Kerala Blasters",),
        "The user supports {}.",
    ),
    (
        "language",
        "Which language is the user learning?",
        ("Portuguese",),
        "The user is learning {}.",
    ),
    # changes over time
    ("city", "Which city does the user live in?", ("Chennai", "Kochi"), "The user lives in {}."),
    (
        "job",
        "What is the user's job title?",
        ("data analyst", "ML engineer"),
        "The user works as a {}.",
    ),
    (
        "editor",
        "Which code editor does the user use?",
        ("vim", "Helix"),
        "The user's code editor is {}.",
    ),
    (
        "phone",
        "Which phone does the user have?",
        ("Pixel 7", "iPhone 15"),
        "The user's phone is a {}.",
    ),
    (
        "coffee",
        "How does the user take coffee?",
        ("flat white", "oat cortado"),
        "The user drinks a {}.",
    ),
    (
        "gym",
        "Which gym does the user go to?",
        ("Cult Fit", "Anytime Fitness"),
        "The user goes to {}.",
    ),
    (
        "worklang",
        "Which language does the user code in at work?",
        ("Java", "Rust"),
        "At work the user codes in {}.",
    ),
    (
        "commute",
        "How does the user get to work?",
        ("bus", "scooter"),
        "The user commutes by {}.",
    ),
    ("wakeup", "When does the user wake up?", ("6 am", "5:30 am"), "The user wakes up at {}."),
    ("flatmate", "Who is the user's flatmate?", ("Rohan", "Meera"), "The user's flatmate is {}."),
    ("diet", "What diet does the user follow?", ("vegetarian", "pescatarian"), "The user is {}."),
    (
        "project",
        "What is the user's side project?",
        ("recipe app", "weather bot", "expense tracker"),
        "The user's side project is a {}.",
    ),
    # mentioned several times
    (
        "colour",
        "What is the user's favourite colour?",
        ("teal",),
        "The user's favourite colour is {}.",
    ),
    ("tea", "Which tea does the user like?", ("masala chai",), "The user likes {}."),
    ("hometown", "Where is the user's hometown?", ("Thrissur",), "The user grew up in {}."),
    ("dayoff", "Which weekday is the user's day off?", ("Friday",), "The user's day off is {}."),
    ("laptop", "Which laptop does the user have?", ("ThinkPad X1",), "The user has a {}."),
    (
        "podcast",
        "Which podcast does the user follow?",
        ("Hardcore History",),
        "The user follows {}.",
    ),
]
REPEATED = {"colour", "tea", "hometown", "dayoff", "laptop", "podcast"}

SMALL_TALK = [
    "asked for a pasta recipe",
    "wondered about the weather",
    "asked how to fix a leaking tap",
    "asked for a movie suggestion",
    "asked about train timings",
    "wanted a gift idea",
    "asked about a cricket score",
    "asked for a packing list",
    "asked about a power cut",
    "asked how long to boil eggs",
    "asked for a poem about rain",
    "asked to convert miles to km",
    "asked about a word's meaning",
    "asked for a workout plan",
    "asked about a festival date",
    "asked how to remove a stain",
    "asked about phone battery tips",
    "asked for a book summary",
]
TEMPORARY = [
    "has a dentist appointment",
    "is waiting for a parcel",
    "has a flight",
    "has a plumber visit",
    "has a friend visiting",
    "has a dinner reservation",
]


@dataclass(frozen=True)
class Event:
    day: int
    kind: str  # fact, update, repeat, small_talk, temporary
    topic: str
    text: str


@dataclass(frozen=True)
class Probe:
    question: str
    correct: str
    stale: tuple[str, ...]  # earlier values that are now wrong
    kind: str  # stable, repeated or updated


@dataclass(frozen=True)
class History:
    days: int
    events: dict[int, list[Event]]
    probes: list[Probe]


def build_history(days: int = 60, seed: int = 7) -> History:
    rng = random.Random(seed)
    events: dict[int, list[Event]] = {day: [] for day in range(1, days + 1)}
    probes = []
    early, late = max(2, int(days * 0.35)), max(3, int(days * 0.55))
    for topic, question, values, template in SLOTS:
        first = rng.randint(1, early)
        days_of = [first]
        for _ in values[1:]:  # each change comes later than the last
            days_of.append(rng.randint(max(days_of[-1] + 2, late), days))
        for index, (day, value) in enumerate(zip(days_of, values, strict=True)):
            kind = "fact" if index == 0 else "update"
            events[min(day, days)].append(Event(day, kind, topic, template.format(value)))
        if topic in REPEATED:
            for day in rng.sample(range(first + 1, days + 1), 3):
                events[day].append(Event(day, "repeat", topic, template.format(values[-1])))
        kind = "updated" if len(values) > 1 else "repeated" if topic in REPEATED else "stable"
        probes.append(Probe(question, values[-1], values[:-1], kind))
    for day in range(1, days + 1):
        for _ in range(2):
            events[day].append(
                Event(day, "small_talk", "talk", f"The user {rng.choice(SMALL_TALK)}.")
            )
        if rng.random() < 0.25:
            ends = START + timedelta(days=day)
            text = f"The user {rng.choice(TEMPORARY)} on {ends}."
            if rng.random() < 0.5:
                text += f" (expires: {ends})"
            events[day].append(Event(day, "temporary", "soon", text))
        rng.shuffle(events[day])
    return History(days, events, probes)


def day_date(day: int) -> date:
    return START + timedelta(days=day - 1)


def stamp(memory: Memory, name: str, day: int) -> None:
    """Make a note look as if it was last changed on a simulated day."""
    when = datetime.combine(day_date(day), datetime.min.time()).timestamp() + 12 * 3600
    os.utime(memory.directory / "notes" / f"{name}.md", (when, when))


def snapshot(memory: Memory) -> dict[str, str]:
    return {note.name: note.content for note in memory.notes()}


def stamp_changed(memory: Memory, before: dict[str, str], day: int) -> None:
    """After a dream rewrote notes, give the changed ones the simulated day, not the real one."""
    for name, content in snapshot(memory).items():
        if before.get(name) != content:
            stamp(memory, name, day)


class NoteWriter:
    """The scripted agent. It never deletes or merges, as agents usually do not."""

    def __init__(self, memory: Memory, seed: int = 7):
        self.memory = memory
        self.rng = random.Random(seed + 1)
        self.latest: dict[str, str] = {}  # topic -> note holding the newest mention
        self.dropped = 0  # writes the memory limits refused

    def _name(self, topic: str) -> str:
        # about a third of the time the agent picks a different name for the same topic
        variants = [topic, f"user-{topic}", f"{topic}-info"]
        return self.rng.choices(variants, weights=[6, 2, 2])[0]

    def save(self, event: Event) -> None:
        day = day_date(event.day)
        line = event.text if self.rng.random() < 0.5 else f"{day}: {event.text}"
        if event.kind == "small_talk":
            name = f"small-talk-{self.rng.randint(1, 40)}"
        elif event.kind == "update" and self.rng.random() < 0.5:
            name = f"{event.topic}-{day}"  # a new note instead of editing the old one
        elif event.kind == "update":
            name = self.latest[event.topic]  # appended below the outdated line
        else:
            name = self._name(event.topic)
        existing = self.memory.read(name) if name in self.memory.names() else ""
        try:
            self.memory.write(name, f"{existing}\n{line}".strip(), event.text[:100])
        except ValueError:
            self.dropped += 1
            return
        self.latest[event.topic] = name
        stamp(self.memory, name, event.day)
