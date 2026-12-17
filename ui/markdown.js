// A small, safe Markdown renderer for Nora's replies. It builds DOM nodes (never innerHTML), so
// nothing she says can inject markup, and it only knows what a chat reply needs:
//
//   blocks:  paragraphs, "- " / "* " / "1. " lists, > quotes, ``` fenced code, # headings (as bold lines)
//   inline:  `code`, **bold**, *italic*, and backslash escapes
//
// Links and images are left as plain text on purpose: the desktop windows don't have a good place to
// send a click. Text that is half-typed while a reply streams in (an unclosed ` or **) just shows as
// typed until the closing mark arrives.
//
//   NoraMarkdown.render(text, { caret: true })   // → DocumentFragment; caret adds a blinking cursor
(function () {
  "use strict";

  const el = (tag, className) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    return node;
  };

  // ── Inline ───────────────────────────────────────────────────────
  const isSpace = (c) => c === undefined || c === "" || /\s/.test(c);
  const isWord = (c) => c !== undefined && /[\p{L}\p{N}]/u.test(c);

  // Find the closing run for an opener at `from`, skipping backslash escapes and code spans.
  function findClose(s, mark, from) {
    for (let i = from; i < s.length; i++) {
      if (s[i] === "\\") { i++; continue; }
      if (s[i] === "`") {
        const end = s.indexOf("`", i + 1);
        if (end < 0) return -1;
        i = end;
        continue;
      }
      if (s.startsWith(mark, i)) {
        // A single * must not be half of a **.
        if (mark === "*" && (s[i + 1] === "*" || s[i - 1] === "*")) { continue; }
        return i;
      }
    }
    return -1;
  }

  function inline(s, into) {
    let text = "";
    const flush = () => { if (text) { into.append(document.createTextNode(text)); text = ""; } };
    for (let i = 0; i < s.length; i++) {
      const c = s[i];
      if (c === "\\" && i + 1 < s.length && /[\\`*_{}[\]()#+\-.!>~|]/.test(s[i + 1])) {
        text += s[++i];
      } else if (c === "`") {
        const end = s.indexOf("`", i + 1);
        if (end > i + 1) {
          flush();
          const code = el("code");
          code.textContent = s.slice(i + 1, end);
          into.append(code);
          i = end;
        } else text += c;
      } else if (c === "*" && s[i + 1] === "*") {
        const end = findClose(s, "**", i + 2);
        if (end > i + 2 && !isSpace(s[i + 2]) && !isSpace(s[end - 1])) {
          flush();
          const strong = el("strong");
          inline(s.slice(i + 2, end), strong);
          into.append(strong);
          i = end + 1;
        } else { text += "**"; i++; }
      } else if (c === "*") {
        const end = findClose(s, "*", i + 1);
        // *italic* needs a non-space just inside both marks, and isn't the * in 2*3*4.
        if (end > i + 1 && !isSpace(s[i + 1]) && !isSpace(s[end - 1]) && !isWord(s[i - 1]) && !isWord(s[end + 1])) {
          flush();
          const em = el("em");
          inline(s.slice(i + 1, end), em);
          into.append(em);
          i = end;
        } else text += c;
      } else text += c;
    }
    flush();
  }

  // Single newlines inside a paragraph stay line breaks, as in the plain-text bubbles before.
  function lines(s, into) {
    s.split("\n").forEach((line, i) => {
      if (i) into.append(el("br"));
      inline(line, into);
    });
  }

  // ── Blocks ───────────────────────────────────────────────────────
  const FENCE = /^ {0,3}(`{3,}|~{3,})\s*([\w+#.-]*)\s*$/;
  const ITEM = /^ {0,3}([-*+]|\d{1,9}[.)])\s+(.*)$/;
  const HEADING = /^ {0,3}#{1,6}\s+(.*?)\s*#*\s*$/;
  const QUOTE = /^ {0,3}>\s?(.*)$/;
  const startsBlock = (l) => FENCE.test(l) || ITEM.test(l) || HEADING.test(l) || QUOTE.test(l);

  function render(text, opts = {}) {
    const out = document.createDocumentFragment();
    const src = String(text || "").replace(/\r\n?/g, "\n").split("\n");
    let last = null;       // where the streaming caret goes
    let i = 0;
    while (i < src.length) {
      const line = src[i];
      let m;
      if (!line.trim()) { i++; continue; }

      if ((m = FENCE.exec(line))) {
        const [, fence, lang] = m;
        const body = [];
        i++;
        while (i < src.length) {
          const close = /^ {0,3}(`{3,}|~{3,})\s*$/.exec(src[i]);
          if (close && close[1][0] === fence[0] && close[1].length >= fence.length) { i++; break; }
          body.push(src[i++]);
        }
        const pre = el("pre");
        const code = el("code");
        if (lang) pre.dataset.lang = lang;
        code.textContent = body.join("\n");
        pre.append(code);
        out.append(pre);
        last = code;
      } else if ((m = ITEM.exec(line))) {
        const ordered = /\d/.test(m[1][0]);
        const list = el(ordered ? "ol" : "ul");
        if (ordered && parseInt(m[1], 10) !== 1) list.start = parseInt(m[1], 10);
        while (i < src.length && (m = ITEM.exec(src[i])) && /\d/.test(m[1][0]) === ordered) {
          const parts = [m[2]];
          i++;
          // Indented lines belong to the item above.
          while (i < src.length && /^ {2,}\S/.test(src[i]) && !ITEM.test(src[i])) parts.push(src[i++].trim());
          const li = el("li");
          lines(parts.join("\n"), li);
          list.append(li);
          last = li;
        }
        out.append(list);
      } else if ((m = HEADING.exec(line))) {
        const p = el("p", "h");
        inline(m[1], p);
        out.append(p);
        last = p;
        i++;
      } else if (QUOTE.test(line)) {
        const parts = [];
        while (i < src.length && (m = QUOTE.exec(src[i]))) { parts.push(m[1]); i++; }
        const quote = el("blockquote");
        lines(parts.join("\n"), quote);
        out.append(quote);
        last = quote;
      } else {
        const parts = [line];
        i++;
        while (i < src.length && src[i].trim() && !startsBlock(src[i])) parts.push(src[i++]);
        const p = el("p");
        lines(parts.join("\n"), p);
        out.append(p);
        last = p;
      }
    }
    if (opts.caret) {
      if (!last) { last = el("p"); out.append(last); }
      last.append(el("span", "caret"));
    }
    return out;
  }

  window.NoraMarkdown = { render };
})();
