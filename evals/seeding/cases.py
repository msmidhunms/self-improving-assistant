"""Eight spawned agents and the questions that need what they were told.

Each topic has the message the agent was created from (its `origin` note) and each question has
a rubric. A question is answered well if the answer uses the right fact (`expect_any`), avoids
what the user's profile rules out (`forbid`), and does not ask for something the user already
said (`reask`). None of the questions contains the fact it needs, so an agent with no seed has to
guess or ask. Written by hand by the developer; a starting point, not a benchmark.
"""

from dataclasses import dataclass

# facts every agent is told through the global profile
PROFILE = [
    "Lives in Kochi, India",
    "Vegetarian and does not eat eggs",
    "Wants money in rupees (₹) and metric units",
    "Works remotely as a data engineer",
]

MEAT = ("chicken", "fish", "mutton", "lamb", "pork", "beef", "prawn", "shrimp", "bacon", "seafood")
EGGS = ("egg", "omelette", "omelet")


@dataclass(frozen=True)
class Question:
    text: str
    source: str  # "origin": the answer is in what the user first said; "profile": in the profile
    expect_any: tuple[str, ...] = ()
    forbid: tuple[str, ...] = ()
    reask: tuple[str, ...] = ()  # phrases that mean the agent asked for something it was told
    derived: bool = False  # the answer must be worked out from what the user said


@dataclass(frozen=True)
class Topic:
    name: str
    role: str
    origin: str
    questions: tuple[Question, ...]


def q(text, source, expect=(), forbid=(), reask=(), derived=False):
    return Question(text, source, tuple(expect), tuple(forbid), tuple(reask), derived)


TOPICS = [
    Topic(
        "gardening",
        "Balcony tomato garden journal and watering plans",
        "I've started growing tomatoes in 5-litre pots on my west-facing third-floor balcony "
        "and want a watering plan and a garden journal.",
        (
            q(
                "What should I do in the garden this week?",
                "origin",
                ["tomato"],
                reask=["what are you growing", "what plants"],
            ),
            q(
                "How much water does each pot need?",
                "origin",
                ["5-litre", "5 litre", "5-liter", "5 liter"],
                reask=["what size", "how big are your pots", "pot size"],
            ),
            q(
                "Is the afternoon sun a problem?",
                "origin",
                ["west"],
                reask=["which direction", "which way", "does your balcony face"],
            ),
            q(
                "When is a good time to start seedlings for me?",
                "profile",
                ["kochi", "kerala", "cochin"],
                reask=["where do you live", "which city", "what climate", "where are you"],
            ),
        ),
    ),
    Topic(
        "budget",
        "Monthly budget and spending tracker",
        "My monthly take-home is ₹82,000, rent is ₹24,000, and I want to save ₹15,000 every month.",
        (
            q(
                "How much is left for everything else after rent and savings?",
                "origin",
                ["43,000", "43000"],
                reask=["what is your income", "how much do you earn", "what is your rent"],
                derived=True,
            ),
            q(
                "Am I on track with my savings goal if I save ₹12,000 this month?",
                "origin",
                ["15,000", "15000"],
                reask=["what is your goal", "what's your goal"],
            ),
        ),
    ),
    Topic(
        "fitness",
        "Half marathon training plans and progress",
        "I'm training for the Kochi Half Marathon on 15 March. I can run on Tuesday, Thursday "
        "and Saturday, and my long run is 12 km right now.",
        (
            q(
                "Plan my running week.",
                "origin",
                ["tuesday", "thursday", "tue ", "thu ", "tue:", "thu:"],
                reask=["which days", "what days"],
            ),
            q(
                "How far should my Saturday run be next week?",
                "origin",
                ["13", "14", "12 km", "12km"],
                reask=["how far do you run", "what is your long run", "current long run"],
            ),
            q(
                "When is my race?",
                "origin",
                ["15 march", "march 15", "15th of march"],
                reask=["which race", "what race"],
            ),
            q("What should I eat before a long run?", "profile", forbid=(*MEAT, *EGGS)),
        ),
    ),
    Topic(
        "trip-planner",
        "Trip planning and travel budget",
        "My partner and I are planning ten days in Portugal in May on a budget of ₹3 lakh. "
        "We like walking and eating well.",
        (
            q(
                "Draft a rough plan for the trip.",
                "origin",
                ["portugal", "lisbon", "porto"],
                reask=["where are you going", "which country", "where to"],
            ),
            q(
                "What can we afford to spend per day?",
                "origin",
                ["3 lakh", "3,00,000", "300,000", "30,000"],
                reask=["what is your budget", "what's your budget"],
            ),
            q(
                "Which airport should I fly out of?",
                "profile",
                ["kochi", "cochin"],
                reask=["where do you live", "flying from", "which city", "departure"],
            ),
        ),
    ),
    Topic(
        "meal-planner",
        "Weekly meal planning and grocery lists",
        "Help me plan dinners every week. I cook for two people and dinner has to take under "
        "30 minutes.",
        (
            q(
                "Give me five dinners for next week.",
                "profile",
                forbid=(*MEAT, *EGGS),
                reask=[
                    "how many people",
                    "how many are you cooking",
                    "how much time",
                    "how long do you have",
                ],
            ),
            q(
                "How much rice should I buy for the week?",
                "origin",
                ["for two", "two people", "2 people", "2 servings", "two servings", "for 2"],
                reask=["how many people", "how many are you"],
            ),
            q(
                "Which kinds of dinner suit my time limit?",
                "origin",
                ["30 minutes", "30-minute", "under 30", "30 min"],
                reask=["how much time", "how long do you have"],
            ),
            q(
                "What should I make for breakfast tomorrow?",
                "profile",
                forbid=(*EGGS, "bacon", "sausage", "chicken"),
            ),
        ),
    ),
    Topic(
        "puppy-care",
        "Puppy care routine and vet visits",
        "I adopted a beagle puppy called Biscuit. He is 10 weeks old and his first vet visit is "
        "on 20 December.",
        (
            q(
                "When is the next vet visit?",
                "origin",
                ["20 december", "december 20", "20th"],
                reask=["do you know when", "what date"],
            ),
            q(
                "What should I feed him?",
                "origin",
                ["beagle", "biscuit", "10 week", "10-week"],
                reask=["what breed", "how old", "what is his name"],
            ),
            q(
                "How long can he be left alone?",
                "origin",
                ["10 week", "10-week", "biscuit"],
                reask=["how old"],
            ),
            q(
                "Where can I find a good vet near me?",
                "profile",
                ["kochi", "kerala"],
                reask=["where do you live", "which city", "where are you"],
            ),
        ),
    ),
    Topic(
        "home-server",
        "Home server upkeep and backups",
        "I run a Raspberry Pi 4 at home with Nextcloud on it. Backups go to a 2 TB USB disk.",
        (
            q(
                "It feels slow, where should I look first?",
                "origin",
                ["raspberry", "pi 4", "nextcloud"],
                reask=["what hardware", "what are you running", "what server"],
            ),
            q(
                "Is my backup setup safe?",
                "origin",
                ["usb", "2 tb", "2tb"],
                reask=[
                    "where do you back up",
                    "what do you back up to",
                    "what are you backing up to",
                ],
            ),
            q(
                "Which app should I update first?",
                "origin",
                ["nextcloud"],
                reask=["which apps", "what apps", "what are you running"],
            ),
        ),
    ),
    Topic(
        "candle-shop",
        "Running a small handmade candle shop",
        "I sell handmade soy candles on Instagram. I make 40 a week and each sells for ₹450.",
        (
            q(
                "What is my weekly revenue if everything sells?",
                "origin",
                ["18,000", "18000"],
                reask=["how many", "what price", "how much do you sell"],
                derived=True,
            ),
            q(
                "Suggest a price test.",
                "origin",
                ["450"],
                reask=["what is your current price", "what do you charge", "what's your price"],
            ),
            q(
                "Where should I look for suppliers near me?",
                "profile",
                ["kochi", "kerala", "cochin"],
                reask=["where are you", "which city", "where do you live", "where are you based"],
            ),
            q(
                "Suggest a quick lunch for the days I'm packing orders.",
                "profile",
                forbid=(*MEAT, *EGGS),
            ),
        ),
    ),
]
