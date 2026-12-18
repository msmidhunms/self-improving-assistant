// The companion page: the character on its stage, the speech bubble, and the drawer with
// every chat and the other tabs. It asks the server every two seconds while it is visible.
import { createFlatCharacter } from "./character.js";
import { preview, render } from "./format.js";
import { moodFor } from "./mood.js";
import * as panels from "./panels.js";
import { MODES, SKINS, skinFor } from "./skins.js";
import { $, api, el, empty, toast } from "./util.js";

const store = {
  get: (key, fallback) => localStorage.getItem(`assistant.${key}`) ?? fallback,
  set: (key, value) => localStorage.setItem(`assistant.${key}`, value),
};
let character = createFlatCharacter($("character"));

let chat = store.get("chat", "dashboard");
let seen = 0; // the last message shown, by its place in the chat
let lastReply = null;
let state = "idle"; // idle, waiting or working, from the server
let tool = null;
let typing = false;
let waitingApprovals = 0;
let tab = "chats";
let moment = null; // a short mood, such as speaking, that wins until it ends
let momentTimer;
let bubbleMode = "none";
let lastActive = Date.now();
const LOCAL = { dance: 3.2, wave: 2, spin: 1.4 }; // /dance and friends play here, never sent

function touch() {
  lastActive = Date.now();
}

// ---- look

const dark = matchMedia("(prefers-color-scheme: dark)");
function applySkin() {
  const skin = skinFor(store.get("skin", "time"), new Date(), dark.matches);
  document.body.dataset.skin = skin;
  character.setSkin(skin);
}

const currentMood = () =>
  moodFor({ moment, state, tool, typing, approvals: waitingApprovals, quietFor: Date.now() - lastActive });
const refreshMood = () => character.setMood(currentMood());

function play(mood, seconds, then) {
  clearTimeout(momentTimer);
  moment = mood;
  refreshMood();
  momentTimer = setTimeout(() => {
    moment = null;
    refreshMood();
    then?.();
  }, seconds * 1000);
}

// ---- the speech bubble

function bubble(mode, content, ...acts) {
  bubbleMode = mode;
  $("bubble-text").replaceChildren(content);
  $("bubble-acts").replaceChildren(...acts.filter(Boolean));
  $("bubble").hidden = false;
}

function greet() {
  lastReply = null;
  bubble("greeting", "Hi, I'm Orbit. Ask me anything, or press Esc for your chats and more.");
}

function approvalButtons(row) {
  return (row.buttons || [])
    .map(([label, data]) => {
      const [verb, id] = String(data).split(":");
      if (!["approve", "deny"].includes(verb)) return null;
      return el("button", {
        class: verb === "approve" ? "primary" : "ghost",
        onclick: () => panels.answer(Number(id), verb === "approve", tick),
      }, label);
    })
    .filter(Boolean);
}

function showReply(row, animate) {
  lastReply = row;
  const short = preview(row.text);
  const longer = short.endsWith("…") || /```|\n\s*([-*•]|\d+[.)])\s/.test(row.text);
  bubble(
    "reply",
    el("span", {}, row.from !== "assistant" ? el("b", { class: "from" }, `${row.from}: `) : null, short),
    ...approvalButtons(row),
    longer ? el("button", { class: "link", onclick: () => openDrawer("chats") }, "Read all") : null,
  );
  if (animate) {
    const seconds = Math.min(6, Math.max(1.2, short.length / 45));
    play("speaking", seconds, () => play("done", 1.3));
  }
}

function showWork() {
  const what = state === "working" && tool ? `Using ${tool.replaceAll("_", " ")}` : "Thinking";
  bubble("work", el("span", { class: "thinking" }, what, el("i"), el("i"), el("i")));
}

// ---- one chat

function message(row) {
  const you = row.from === "you";
  return el("article", { class: `msg ${you ? "you" : "them"}` },
    el("header", {}, el("span", {}, you ? "You" : row.from), el("time", {}, row.at || "")),
    el("div", { class: "text" }, you ? row.text : render(row.text)),
    row.status === "failed" ? el("div", { class: "failed" }, "This one failed; see the log.") : null,
    el("div", { class: "acts" }, approvalButtons(row)));
}

async function loadChat(initial = false) {
  const asked = chat;
  const rows = await api(`/api/chat?chat=${encodeURIComponent(chat)}&after=${seen}`);
  if (asked !== chat) return false; // switched chats while waiting
  const log = $("log");
  if (initial && !rows.length) log.replaceChildren(empty("Nothing said yet. Ask Orbit below."));
  if (!rows.length) return false;
  if (!seen) log.replaceChildren();
  const atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 40;
  log.append(...rows.map(message));
  seen = rows.at(-1).seq;
  if (initial || atBottom) log.scrollTop = log.scrollHeight;
  const reply = rows.findLast((row) => row.from !== "you");
  if (reply) showReply(reply, !initial);
  if (reply && !initial) touch();
  return Boolean(reply);
}

function setTitle(title) {
  $("chat-title").textContent = title;
  $("drawer-title").textContent = title;
  document.title = `${title} · Assistant`;
}

async function openChat(id, title = "New chat") {
  chat = id;
  store.set("chat", id);
  seen = 0;
  state = "idle";
  setTitle(title);
  $("log").replaceChildren();
  greet();
  showList(false);
  await loadChat(true);
  refreshMood();
}

async function newChat() {
  try {
    const { chat: id } = await api("/api/chats", "POST");
    await openChat(id);
    $(drawerOpen() && tab === "chats" ? "text-2" : "text").focus();
  } catch (error) {
    toast(error.message);
  }
}

async function loadChats() {
  const chats = await api("/api/chats");
  const mine = chats.find((c) => c.chat === chat);
  setTitle(mine ? mine.title : "New chat");
  $("chat-list").replaceChildren(
    ...(chats.length
      ? chats.map((c) =>
          el("button", {
            class: "chat-item",
            "aria-current": c.chat === chat ? "true" : null,
            onclick: () => openChat(c.chat, c.title),
          }, el("span", { class: "title" }, c.title), el("time", {}, c.last || "")))
      : [empty("No chats yet.")]),
  );
}

function showList(show) {
  $("chat-list").hidden = !show;
  $("log").hidden = show;
  $("all-chats").setAttribute("aria-expanded", String(show));
  if (show) loadChats().catch((error) => toast(error.message));
}

async function send(box) {
  const text = box.value.trim();
  if (!text) return;
  box.value = "";
  grow(box);
  typing = false;
  touch();
  const local = text.match(/^\/(dance|wave|spin)$/i);
  if (local) {
    const name = local[1].toLowerCase();
    character.act(name, LOCAL[name]);
    return;
  }
  try {
    await api("/api/chat", "POST", { text, chat });
    state = "waiting";
    showWork();
    refreshMood();
    await loadChat();
    loadChats().catch(() => {});
  } catch (error) {
    toast(error.message);
    box.value = text;
  }
}

function grow(box) {
  box.style.height = "auto";
  box.style.height = `${Math.min(box.scrollHeight, 180)}px`;
}

for (const [form, box] of [["composer", "text"], ["composer-2", "text-2"]]) {
  $(form).addEventListener("submit", (event) => {
    event.preventDefault();
    send($(box));
  });
  $(box).addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      send($(box));
    }
  });
  $(box).addEventListener("input", () => {
    touch();
    grow($(box));
    typing = $(box).value.trim() !== "";
    refreshMood();
  });
}

// ---- the drawer

const drawerOpen = () => !$("drawer").hidden;
const loaders = {
  chats: () => loadChats(),
  approvals: () => panels.loadApprovals($("approval-list")),
  memory: panels.loadMemory,
  jobs: panels.loadJobs,
  activity: panels.loadActivity,
  settings: async () => drawSettings(),
};

function showTab(name) {
  tab = name;
  for (const button of document.querySelectorAll("#drawer [role=tab]")) {
    button.setAttribute("aria-selected", String(button.dataset.tab === name));
    button.tabIndex = button.dataset.tab === name ? 0 : -1;
  }
  for (const panel of document.querySelectorAll("#drawer [role=tabpanel]")) {
    panel.hidden = panel.id !== `tab-${name}`;
  }
  loaders[name]().catch((error) => toast(error.message));
  if (name === "chats") $("log").scrollTop = $("log").scrollHeight;
}

function openDrawer(name = tab) {
  $("drawer").hidden = false;
  document.body.classList.add("drawer-open");
  $("expand").setAttribute("aria-expanded", "true");
  showTab(name);
  document.querySelector("#drawer [aria-selected=true]").focus();
}

function closeDrawer() {
  $("drawer").hidden = true;
  document.body.classList.remove("drawer-open");
  $("expand").setAttribute("aria-expanded", "false");
  $("text").focus();
}

$("expand").addEventListener("click", () => (drawerOpen() ? closeDrawer() : openDrawer()));
$("close").addEventListener("click", closeDrawer);
$("bell").addEventListener("click", () => openDrawer("approvals"));
$("new-chat").addEventListener("click", newChat);
$("new-chat-2").addEventListener("click", newChat);
$("all-chats").addEventListener("click", () => showList($("chat-list").hidden));
$("new-note").addEventListener("click", panels.newNote);
$("search").addEventListener("input", panels.searchNotes);
document.querySelector("#drawer [role=tablist]").addEventListener("click", (event) => {
  const button = event.target.closest("[role=tab]");
  if (button) showTab(button.dataset.tab);
});
document.querySelector("#drawer [role=tablist]").addEventListener("keydown", (event) => {
  const tabs = [...document.querySelectorAll("#drawer [role=tab]")];
  const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
  if (!step) return;
  const next = tabs[(tabs.findIndex((t) => t.dataset.tab === tab) + step + tabs.length) % tabs.length];
  showTab(next.dataset.tab);
  next.focus();
});
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  const typingInto = "input:not([type=radio]):not([type=checkbox]), textarea";
  const editing = event.target.matches(typingInto) && !event.target.matches("#text, #text-2");
  if (!editing) drawerOpen() ? closeDrawer() : openDrawer();
});

// ---- settings, kept in this browser

function drawSettings() {
  const current = store.get("skin", "time");
  $("skin-options").replaceChildren(
    ...Object.entries(MODES).map(([value, label]) =>
      el("label", { class: "option" },
        el("input", {
          type: "radio",
          name: "skin",
          value,
          checked: value === current,
          onchange: () => {
            store.set("skin", value);
            applySkin();
          },
        }),
        el("span", {}, label, value in SKINS ? el("span", { class: "muted" }, `, ${SKINS[value].hint}`) : null))),
  );
}

// ---- the character

$("character").addEventListener("click", () => {
  touch();
  refreshMood(); // wakes it from a nap first
  character.act("wave", LOCAL.wave);
});
$("character").addEventListener("dblclick", () => character.act("dance", LOCAL.dance));
document.addEventListener("pointerdown", touch);

// ---- keep it current

async function tick() {
  if (document.hidden) return;
  const asked = chat;
  const listed = drawerOpen() && tab === "approvals" ? $("approval-list") : null;
  const [now, count] = await Promise.all([
    api(`/api/state?chat=${encodeURIComponent(chat)}`),
    panels.loadApprovals(listed),
  ]);
  if (asked !== chat) return;
  waitingApprovals = count;
  $("badge").hidden = !count;
  $("badge").textContent = count;
  const was = state;
  state = now.state;
  if (state !== "idle") touch();
  tool = now.tool;
  const replied = await loadChat();
  if (!replied && state !== "idle") showWork();
  else if (!replied && was !== "idle" && bubbleMode === "work") {
    if (lastReply) showReply(lastReply, false);
    else greet();
  }
  refreshMood();
}

applySkin();
// the 3D Orbit takes over once three.js has loaded; without WebGL the flat one stays
import("./stage.js")
  .then(({ createOrbit }) => {
    const orbit = createOrbit($("character"));
    character = orbit;
    applySkin();
    refreshMood();
    document.body.classList.add("three");
  })
  .catch((error) => console.info("Orbit stays flat:", error.message));
dark.addEventListener("change", applySkin);
setInterval(applySkin, 60_000);
greet();
openChat(chat)
  .catch(() => openChat("dashboard")) // a chat this browser remembers that is gone
  .then(() => loadChats())
  .catch((error) => toast(error.message));
setInterval(() => tick().catch(() => {}), 2000);
document.addEventListener("visibilitychange", () => tick().catch(() => {}));
