// The character drawn flat, with CSS: a stand-in until the 3D one, and kept afterwards for
// computers without WebGL. The 3D character offers the same three methods.

const MOODS = ["idle", "listening", "thinking", "working", "searching", "speaking", "done", "needs-you", "nap"];

export function createFlatCharacter(container) {
  const bot = document.createElement("div");
  bot.className = "bot";
  bot.setAttribute("aria-hidden", "true");
  for (const part of [
    "shadow", "ring back", "arm left", "arm right", "foot left", "foot right",
    "sphere", "ring front", "dots",
  ]) {
    const node = document.createElement("i");
    node.className = `bot-${part.replace(" ", " bot-")}`;
    bot.append(node);
  }
  const face = document.createElement("i");
  face.className = "bot-face";
  for (const part of ["eye", "eye", "mouth", "cheek", "cheek"]) {
    const node = document.createElement("i");
    node.className = `bot-${part}`;
    face.append(node);
  }
  bot.querySelector(".bot-sphere").append(face);
  for (let i = 0; i < 3; i++) bot.querySelector(".bot-dots").append(document.createElement("i"));
  container.replaceChildren(bot);
  let actTimer;
  return {
    setMood(mood) {
      bot.dataset.mood = MOODS.includes(mood) ? mood : "idle";
    },
    setSkin(skin) {
      bot.dataset.skin = skin;
    },
    act(name, seconds = 1.6) {
      clearTimeout(actTimer);
      bot.dataset.act = name;
      actTimer = setTimeout(() => delete bot.dataset.act, seconds * 1000);
    },
  };
}
