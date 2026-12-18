// The drawer's other tabs: approvals, memory, jobs and activity.
import { $, api, el, empty, toast } from "./util.js";

// ---- approvals

export async function answer(id, allow, after) {
  try {
    const result = await api(`/api/approvals/${id}`, "POST", { allow });
    toast(result.reply);
    after?.();
  } catch (error) {
    toast(error.message);
  }
}

export async function loadApprovals(list) {
  const rows = await api("/api/approvals");
  if (list) {
    const again = () => loadApprovals(list);
    list.replaceChildren(
      ...(rows.length
        ? rows.map((row) =>
            el("div", { class: "card" },
              el("div", {}, row.what),
              el("div", { class: "muted" },
                `Asked on ${row.asked_in} at ${row.asked_at} · expires ${row.expires_at}`),
              el("div", { class: "row mt" },
                el("button", { class: "primary", onclick: () => answer(row.id, true, again) }, "Allow"),
                el("button", { class: "ghost", onclick: () => answer(row.id, false, again) }, "Deny"))))
        : [empty("Nothing is waiting for you.")]),
    );
  }
  return rows.length;
}

// ---- memory

let agent = "assistant";

export async function loadMemory() {
  const data = await api("/api/memory");
  $("agent-list").replaceChildren(
    ...data.agents.map((a) =>
      el("button", {
        "aria-pressed": String(a.name === agent),
        title: a.role,
        onclick: () => {
          agent = a.name;
          $("search").value = "";
          loadMemory();
        },
      }, el("span", {}, a.name), el("span", { class: "muted" }, a.notes))),
  );
  $("profile").replaceChildren(
    ...(data.profile.length ? data.profile.map((fact) => el("li", {}, fact)) : [el("li", {}, "Nothing yet.")]),
  );
  $("grants").replaceChildren(
    ...(data.grants.length
      ? data.grants.map((g) => el("li", {}, `${g.grantee} may read ${g.owner}/${g.note} until ${g.expires_at}`))
      : [el("li", {}, "None.")]),
  );
  await loadNotes();
}

async function loadNotes() {
  const notes = await api(`/api/memory/${agent}`);
  $("hits").replaceChildren();
  $("notes").replaceChildren(...(notes.length ? notes.map(noteCard) : [empty(`${agent} has no notes yet.`)]));
}

function noteCard(note) {
  const origin = el("div");
  const card = el("div", { class: "card" },
    el("div", { class: "note-head" },
      el("strong", {}, note.name),
      el("span", { class: "muted" }, note.modified)),
    el("div", { class: "muted" }, note.summary),
    el("div", { class: "note-body" }, note.content),
    el("div", { class: "row mt" },
      el("button", { class: "ghost", onclick: () => edit(card, note) }, "Edit"),
      el("button", { class: "ghost", onclick: () => showOrigin(note.name, origin) }, "Where it came from"),
      el("button", { class: "danger", onclick: () => forget(note.name) }, "Forget")),
    origin);
  return card;
}

function edit(card, note) {
  const name = el("input", { value: note.name, "aria-label": "Note name", placeholder: "note-name", disabled: !!note.name });
  const summary = el("input", { value: note.summary || "", placeholder: "One-line summary", "aria-label": "Summary" });
  const content = el("textarea", { "aria-label": "Content" });
  content.value = note.content || "";
  const save = async () => {
    try {
      await api(`/api/memory/${agent}/notes/${encodeURIComponent(name.value.trim())}`, "PUT", {
        content: content.value,
        summary: summary.value,
      });
      toast("Saved");
      loadMemory();
    } catch (error) {
      toast(error.message);
    }
  };
  card.replaceChildren(
    el("div", { class: "stack" }, name, summary, content,
      el("div", { class: "row" },
        el("button", { class: "primary", onclick: save }, "Save"),
        el("button", { class: "ghost", onclick: loadNotes }, "Cancel"))),
  );
  (note.name ? content : name).focus();
}

export function newNote() {
  const card = el("div", { class: "card" });
  $("notes").prepend(card);
  edit(card, { name: "", summary: "", content: "" });
}

async function forget(name) {
  if (!window.confirm(`Forget ${agent}'s note "${name}"? A backup is not kept.`)) return;
  try {
    await api(`/api/memory/${agent}/notes/${name}`, "DELETE");
    toast("Forgotten");
    loadMemory();
  } catch (error) {
    toast(error.message);
  }
}

async function showOrigin(name, box) {
  const rows = await api(`/api/memory/${agent}/notes/${name}`);
  box.replaceChildren(
    el("div", { class: "origin" },
      rows.length
        ? rows.map((r) =>
            el("div", { class: "mb" },
              el("div", { class: "muted" }, `${r.at} · ${r.tool} · ${r.outcome}`),
              r.message
                ? el("div", {}, (r.source === "scheduler" ? "From a timer: " : "From your message: ") + r.message)
                : null))
        : el("div", { class: "muted" }, "No record of who wrote it (written before the audit log, or by hand).")),
  );
}

let searchTimer;
export function searchNotes() {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(async () => {
    const query = $("search").value.trim();
    if (!query) return loadNotes();
    const hits = await api(`/api/memory/${agent}?q=${encodeURIComponent(query)}`);
    $("notes").replaceChildren();
    $("hits").replaceChildren(
      ...(hits.length
        ? hits.map((h) => el("div", { class: "card hit" }, el("div", { class: "muted" }, `${h.note} · ${h.score}`), h.text))
        : [empty("No matching lines.")]),
    );
  }, 250);
}

// ---- jobs and activity

const none = (columns, text) => [el("tr", {}, el("td", { colspan: String(columns), class: "empty" }, text))];

export async function loadJobs() {
  const rows = await api("/api/jobs");
  $("job-rows").replaceChildren(
    ...(rows.length
      ? rows.map((j) =>
          el("tr", {},
            el("td", {}, j.next),
            el("td", { class: "mono" }, j.repeats || "once"),
            el("td", {}, j.text),
            el("td", {}, j.agent),
            el("td", {}, j.chat),
            el("td", {},
              el("button", {
                class: "danger",
                onclick: async () => {
                  try {
                    await api(`/api/jobs/${j.id}`, "DELETE");
                    toast("Cancelled");
                    loadJobs();
                  } catch (error) {
                    toast(error.message);
                  }
                },
              }, "Cancel"))))
      : none(6, "No reminders or jobs. Ask for one in the chat.")),
  );
}

export async function loadActivity() {
  const data = await api("/api/activity");
  $("route-rows").replaceChildren(
    ...(data.routes.length
      ? data.routes.map((r) =>
          el("tr", {},
            el("td", {}, r.at),
            el("td", {}, r.message),
            el("td", {}, r.agents.join(", ")),
            el("td", { class: "muted" }, `${r.decision}, ${Math.round(r.confidence * 100)}%: ${r.reason}`)))
      : none(4, "Nothing routed yet.")),
  );
  $("tool-rows").replaceChildren(
    ...(data.tools.length
      ? data.tools.map((t) =>
          el("tr", {}, el("td", {}, t.at), el("td", {}, t.agent), el("td", { class: "mono" }, t.tool), el("td", { class: "muted" }, t.outcome)))
      : none(4, "No tool calls yet.")),
  );
}
