// Orbit's skins, and which one shows: by time of day, by light or dark mode, or fixed.

export const SKINS = {
  sunny: { label: "Sunny", hint: "peach and gold, for the daytime" },
  duo: { label: "Duo", hint: "lilac with headphones, for the evening" },
  comet: { label: "Comet", hint: "starry navy and neon, for the night" },
};

export const MODES = {
  time: "Auto by time of day",
  theme: "Follow light or dark mode",
  sunny: "Always Sunny",
  duo: "Always Duo",
  comet: "Always Comet",
};

// Sunny 6 AM to 5 PM, Duo 5 PM to 8 PM, Comet 8 PM to 6 AM
export function skinFor(mode, now = new Date(), dark = false) {
  if (mode in SKINS) return mode;
  if (mode === "theme") return dark ? "comet" : "sunny";
  const hour = now.getHours();
  if (hour >= 6 && hour < 17) return "sunny";
  return hour >= 17 && hour < 20 ? "duo" : "comet";
}
