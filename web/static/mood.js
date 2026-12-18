// Which mood Orbit shows, from what the assistant and the page are doing.

export const NAP_AFTER = 3 * 60 * 1000; // a quiet page sends Orbit to sleep
const SEARCHING = /search|read|list/; // tools that look things up, such as search_notes

export function moodFor({ moment = null, state = "idle", tool = null, typing = false, approvals = 0, quietFor = 0 }) {
  if (moment) return moment; // a short one, such as speaking, wins until it ends
  if (state === "working") return tool && SEARCHING.test(tool) ? "searching" : "working";
  if (state === "waiting") return "thinking";
  if (typing) return "listening";
  if (approvals) return "needs-you";
  return quietFor > NAP_AFTER ? "nap" : "idle";
}
