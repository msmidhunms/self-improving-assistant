// Checks the page's pure logic: reply formatting and skin choice. Run by tests/test_dashboard.py.
import assert from "node:assert/strict";
import { blocks, inline, preview } from "../../web/static/format.js";
import { moodFor, NAP_AFTER } from "../../web/static/mood.js";
import { skinFor } from "../../web/static/skins.js";

// inline: code, bold, italics and links; only http and https become links
assert.deepEqual(inline("use `ls -a` **now** or *later*"), [
  { kind: "text", text: "use " },
  { kind: "code", text: "ls -a" },
  { kind: "text", text: " " },
  { kind: "b", text: "now" },
  { kind: "text", text: " or " },
  { kind: "i", text: "later" },
]);
assert.deepEqual(inline("see [docs](https://example.com/a) and https://x.org/b."), [
  { kind: "text", text: "see " },
  { kind: "link", text: "docs", href: "https://example.com/a" },
  { kind: "text", text: " and " },
  { kind: "link", text: "https://x.org/b", href: "https://x.org/b" },
  { kind: "text", text: "." },
]);
for (const unsafe of ["[x](javascript:alert(1))", "[x](data:text/html,hi)", "<img src=x onerror=alert(1)>"]) {
  assert.ok(inline(unsafe).every((part) => part.kind !== "link"), unsafe);
}
assert.deepEqual(inline("2 * 3 * 4"), [{ kind: "text", text: "2 * 3 * 4" }]);

// blocks: paragraphs, headings, lists, and code kept exactly
assert.deepEqual(
  blocks("# Plan\nfirst line\nsecond\n\n- one\n- two\n  more\n3. three\n\n```\n<b>x</b>\n  y\n```\nafter"),
  [
    { kind: "h", text: "Plan" },
    { kind: "p", lines: ["first line", "second"] },
    { kind: "ul", start: 1, items: ["one", "two more"] },
    { kind: "ol", start: 3, items: ["three"] },
    { kind: "code", text: "<b>x</b>\n  y" },
    { kind: "p", lines: ["after"] },
  ],
);
assert.deepEqual(blocks("```\nnever closed"), [{ kind: "code", text: "never closed" }]);

// preview: one plain line for the bubble, cut short
assert.equal(preview("**Hi** there\n\n- a\n- b"), "Hi there a b");
assert.equal(preview("x".repeat(300)).length, 240);
assert.ok(preview("x".repeat(300)).endsWith("…"));
assert.equal(preview("run:\n```\nrm -rf /\n```"), "run: [code]");

// skins: by time of day, by light or dark mode, or fixed
const at = (hour) => new Date(2026, 11, 18, hour, 30);
assert.deepEqual([5, 6, 16, 17, 19, 20, 23].map((h) => skinFor("time", at(h))),
  ["comet", "sunny", "sunny", "duo", "duo", "comet", "comet"]);
assert.equal(skinFor("theme", at(12), true), "comet");
assert.equal(skinFor("theme", at(23), false), "sunny");
assert.equal(skinFor("duo", at(9)), "duo");
assert.equal(skinFor("an old setting", at(9)), "sunny");
// moods: what the assistant does wins over the page; a quiet page naps
assert.equal(moodFor({}), "idle");
assert.equal(moodFor({ state: "waiting", typing: true }), "thinking");
assert.equal(moodFor({ state: "working", tool: "set_followup" }), "working");
assert.equal(moodFor({ state: "working", tool: "search_notes" }), "searching");
assert.equal(moodFor({ state: "working", tool: "read_shared_note" }), "searching");
assert.equal(moodFor({ state: "working" }), "working");
assert.equal(moodFor({ typing: true, approvals: 2 }), "listening");
assert.equal(moodFor({ approvals: 1, quietFor: NAP_AFTER * 2 }), "needs-you");
assert.equal(moodFor({ quietFor: NAP_AFTER + 1 }), "nap");
assert.equal(moodFor({ quietFor: NAP_AFTER - 1 }), "idle");
assert.equal(moodFor({ moment: "speaking", state: "working" }), "speaking");
console.log("ok");
