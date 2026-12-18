// A reply's light formatting: paragraphs, headings, lists, code, bold, italics and links.
// `blocks` and `inline` only read text; `render` builds elements and never uses HTML, so a
// reply cannot add markup, scripts or links other than http and https.

const INLINE =
  /(`[^`\n]+`)|(\*\*[^*\n]+\*\*)|(\*[^*\s][^*\n]*\*)|(\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\))|(https?:\/\/[^\s<>()]*[^\s<>().,;:!?'"])/g;

export function inline(text) {
  const out = [];
  let last = 0;
  for (const match of text.matchAll(INLINE)) {
    const [all, code, bold, italic, link, label, href, url] = match;
    if (match.index > last) out.push({ kind: "text", text: text.slice(last, match.index) });
    if (code) out.push({ kind: "code", text: code.slice(1, -1) });
    else if (bold) out.push({ kind: "b", text: bold.slice(2, -2) });
    else if (italic) out.push({ kind: "i", text: italic.slice(1, -1) });
    else if (link) out.push({ kind: "link", text: label, href });
    else out.push({ kind: "link", text: url, href: url });
    last = match.index + all.length;
  }
  if (last < text.length) out.push({ kind: "text", text: text.slice(last) });
  return out;
}

export function blocks(text) {
  const lines = String(text).replace(/\r\n?/g, "\n").split("\n");
  const out = [];
  let para = null;
  let list = null;
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (/^\s*```/.test(line)) {
      const code = [];
      for (i++; i < lines.length && !/^\s*```/.test(lines[i]); i++) code.push(lines[i]);
      out.push({ kind: "code", text: code.join("\n") });
      para = list = null;
      continue;
    }
    if (!line.trim()) {
      para = list = null;
      continue;
    }
    const heading = line.match(/^#{1,6}\s+(.*)$/);
    if (heading) {
      out.push({ kind: "h", text: heading[1] });
      para = list = null;
      continue;
    }
    const item = line.match(/^\s*(?:([-*•])|(\d{1,9})[.)])\s+(.*)$/);
    if (item) {
      const kind = item[1] ? "ul" : "ol";
      if (!list || list.kind !== kind) {
        list = { kind, start: Number(item[2] || 1), items: [] };
        out.push(list);
      }
      list.items.push(item[3]);
      para = null;
      continue;
    }
    if (list && /^\s{2,}\S/.test(line)) {
      list.items[list.items.length - 1] += ` ${line.trim()}`;
      continue;
    }
    list = null;
    if (!para) {
      para = { kind: "p", lines: [] };
      out.push(para);
    }
    para.lines.push(line);
  }
  return out;
}

function spans(text, doc) {
  return inline(text).map((part) => {
    if (part.kind === "text") return doc.createTextNode(part.text);
    const tag = { code: "code", b: "strong", i: "em", link: "a" }[part.kind];
    const node = doc.createElement(tag);
    node.textContent = part.text;
    if (part.kind === "link") {
      node.href = part.href;
      node.target = "_blank";
      node.rel = "noopener noreferrer";
    }
    return node;
  });
}

export function render(text, doc = document) {
  const fragment = doc.createDocumentFragment();
  for (const block of blocks(text)) {
    let node;
    if (block.kind === "code") {
      node = doc.createElement("pre");
      node.append(doc.createElement("code"));
      node.firstChild.textContent = block.text;
    } else if (block.kind === "h") {
      node = doc.createElement("p");
      node.className = "heading";
      node.append(...spans(block.text, doc));
    } else if (block.kind === "p") {
      node = doc.createElement("p");
      block.lines.forEach((line, index) => {
        if (index) node.append(doc.createElement("br"));
        node.append(...spans(line, doc));
      });
    } else {
      node = doc.createElement(block.kind);
      if (block.kind === "ol" && block.start !== 1) node.start = block.start;
      for (const item of block.items) {
        const li = doc.createElement("li");
        li.append(...spans(item, doc));
        node.append(li);
      }
    }
    fragment.append(node);
  }
  return fragment;
}

// the first words of a reply, for the speech bubble
export function preview(text, limit = 240) {
  const plain = inline(String(text).replace(/```[\s\S]*?(```|$)/g, " [code] "))
    .map((part) => part.text)
    .join("")
    .replace(/^\s*(#{1,6}|[-*•]|\d+[.)])\s+/gm, "")
    .replace(/\s+/g, " ")
    .trim();
  return plain.length <= limit ? plain : `${plain.slice(0, limit - 1).trimEnd()}…`;
}
