function escapeHtml(text) {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function imageUrl(source, baseUrl) {
  // Agents may write Windows drive paths as /C:/... instead of file:///C:/...
  if (/^\/[a-z]:\//i.test(source)) source = `file://${source}`;
  if (source.startsWith("file:///")) {
    try {
      const file = new URL(source);
      if (file.protocol !== "file:" || file.host || file.search || file.hash) return null;
      const url = new URL("/api/local-image", baseUrl);
      url.searchParams.set("source", source);
      return url.href;
    } catch (_error) {
      return null;
    }
  }
  const local = source.match(/^\/api\/chats\/[a-f0-9-]+\/images\/[^?#]+$/i);
  if (!/^https?:\/\//i.test(source) && !local) return null;
  try {
    const url = new URL(source, baseUrl);
    if (!["http:", "https:"].includes(url.protocol) || url.username || url.password) return null;
    if (local && !url.pathname.startsWith(source.slice(0, source.indexOf("/images/") + 8))) return null;
    return url.href;
  } catch (_error) {
    return null;
  }
}

function markdownLinkUrl(source, baseUrl) {
  const decoded = source
    .replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">");
  if (!/^https?:\/\//i.test(decoded)) {
    if (!/^(?:\.\/)?static\//.test(decoded)) return null;
    const resource = decoded.replace(/^(?:\.\/)?static\//, "");
    const path = resource.split(/[?#]/, 1)[0];
    if (!path || path.includes("\\")
      || /[\u0000-\u001f\u007f]/.test(resource)
      || path.split("/").some((part) => {
        try {
          const segment = decodeURIComponent(part);
          return !segment || segment === "." || segment === ".." || /[/\\]/.test(segment);
        } catch (_error) {
          return true;
        }
      })) return null;
    try {
      const url = new URL(`/${resource}`, baseUrl);
      if (!["http:", "https:"].includes(url.protocol)) return null;
      return escapeHtml(url.href).replace(/"/g, "&quot;");
    } catch (_error) {
      return null;
    }
  }
  try {
    const url = new URL(decoded);
    if (!["http:", "https:"].includes(url.protocol) || url.username || url.password) return null;
    return escapeHtml(url.href).replace(/"/g, "&quot;");
  } catch (_error) {
    return null;
  }
}

// Drops punctuation that belongs to the sentence rather than to a bare URL.
function trimBareUrl(source) {
  let url = source;
  for (;;) {
    const last = url.at(-1);
    const unbalanced = (open) => url.split(last).length > url.split(open).length;
    const trailing = last === ";" ? !/&amp;$/.test(url)
      : last === ")" ? unbalanced("(")
        : last === "]" ? unbalanced("[")
          : /[.,:!?'’”»…_~]/.test(last);
    if (!trailing) return url;
    url = url.slice(0, -1);
  }
}

function parseTableRow(line) {
  const trimmed = line.trim();
  if (!trimmed.includes("|")) return null;
  const content = trimmed.replace(/^\|/, "").replace(/\|$/, "");
  return content.split("|");
}

export function renderMarkdown(text, baseUrl = globalThis.location?.href, copyLabel = "") {
  let html = escapeHtml(text);
  const fragments = [];
  let prefix = "@@MARKDOWN_FRAGMENT_";
  while (text.includes(prefix)) prefix = `@${prefix}`;
  const protect = (markup) => {
    const token = `${prefix}${fragments.length}@@`;
    fragments.push(markup);
    return token;
  };
  let quoteDepth = 0;
  let inCodeBlock = false;
  const quoteLines = [];
  for (const line of html.split("\n")) {
    let content = line;
    let depth = 0;
    if (!inCodeBlock || quoteDepth > 0) {
      let marker;
      while ((!inCodeBlock || depth < quoteDepth) && (marker = content.match(/^ {0,3}&gt;[ \t]?/))) {
        content = content.slice(marker[0].length);
        depth += 1;
      }
    }
    while (quoteDepth > depth) {
      quoteLines.push("</blockquote>");
      quoteDepth -= 1;
    }
    while (quoteDepth < depth) {
      quoteLines.push("<blockquote>");
      quoteDepth += 1;
    }
    quoteLines.push(content);
    if ((content.match(/```/g) || []).length % 2) inCodeBlock = !inCodeBlock;
  }
  while (quoteDepth > 0) {
    quoteLines.push("</blockquote>");
    quoteDepth -= 1;
  }
  html = quoteLines.join("\n");
  html = html.replace(/```([\s\S]*?)```/g, (_, code) => {
    const opening = code.match(/^([^\n]*)\n/);
    const language = opening ? opening[1].trim() : "";
    const body = opening ? code.slice(opening[0].length).replace(/\r?\n$/, "") : code;
    const header = `<span class="code-header"><span>${language}</span>`
      + `<button type="button" class="code-copy" aria-label="${escapeHtml(copyLabel)}" title="${escapeHtml(copyLabel)}">`
      + '<svg viewBox="0 0 24 24" aria-hidden="true">'
      + '<path d="M8 8V5.75A1.75 1.75 0 0 1 9.75 4h8.5A1.75 1.75 0 0 1 20 5.75v11.5A1.75 1.75 0 0 1 18.25 19H16"></path>'
      + '<path d="M5.75 8h8.5A1.75 1.75 0 0 1 16 9.75v10.5A1.75 1.75 0 0 1 14.25 22h-8.5A1.75 1.75 0 0 1 4 20.25V9.75A1.75 1.75 0 0 1 5.75 8Z"></path>'
      + "</svg></button></span>";
    return protect(`<pre>${header}<code>${body}</code></pre>`);
  });
  const inlineCode = new Map();
  html = html.replace(/`([^`]+)`/g, (_, code) => {
    const markup = `<code>${code}</code>`;
    const token = protect(markup);
    inlineCode.set(token, markup);
    return token;
  });
  html = html.replace(/!\[([^\]\n]*)\]\(([^ \n]+)\)/g, (match, alt, source) => {
    const url = imageUrl(source.replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">"), baseUrl);
    if (!url) return protect(match);
    const href = escapeHtml(url).replace(/"/g, "&quot;");
    const label = alt.replace(/"/g, "&quot;");
    return protect(`<a class="message-image" href="${href}" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer"><img src="${href}" alt="${label}" loading="lazy" referrerpolicy="no-referrer"></a>`);
  });
  const references = new Map();
  html = html.replace(
    /^[ \t]{0,3}\[([^\]\n]+)\]:[ \t]*<?([^>\s]+)>?(?:[ \t]+(?:"([^"\n]*)"|'([^'\n]*)'))?[ \t]*$/gim,
    (match, label, source, doubleQuotedTitle, singleQuotedTitle) => {
      const href = markdownLinkUrl(source, baseUrl);
      if (!href) return match;
      references.set(label.trim().toLowerCase().replace(/\s+/g, " "), {
        href,
        title: doubleQuotedTitle ?? singleQuotedTitle,
      });
      const title = doubleQuotedTitle ?? singleQuotedTitle;
      const titleText = title === undefined ? "" : ` "${title}"`;
      return protect(
        `[${label}]: <a class="markdown-link" href="${href}"${title === undefined ? "" : ` title="${title.replace(/"/g, "&quot;")}"`} target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">${source}</a>${titleText}`,
      );
    },
  );
  const fragmentToken = new RegExp(`${prefix}\\d+@@`, "g");
  const createLink = (label, reference) => {
    const linkText = label.replace(fragmentToken, (token) => inlineCode.get(token) ?? token);
    const title = reference.title === undefined
      ? ""
      : ` title="${reference.title.replace(/"/g, "&quot;")}"`;
    return protect(
      `<a class="markdown-link" href="${reference.href}"${title} target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">${linkText}</a>`,
    );
  };
  html = html.replace(/\[([^\]\n]+)\]\[([^\]\n]*)\]/g, (match, label, referenceLabel) => {
    const key = (referenceLabel || label).trim().toLowerCase().replace(/\s+/g, " ");
    const reference = references.get(key);
    return reference ? createLink(label, reference) : match;
  });
  html = html.replace(/\[([^\]\n]+)\]\(\s*(<?[^\s)>]+>?)(?:\s+["']([^"']*)["'])?\s*\)/g,
    (match, label, source, title) => {
      const href = markdownLinkUrl(source.replace(/^<|>$/g, ""), baseUrl);
      if (!href) return match;
      return createLink(label, { href, title });
    });
  html = html.replace(/\[([^\]\n]+)\]/g, (match, label) => {
    const key = label.trim().toLowerCase().replace(/\s+/g, " ");
    const reference = references.get(key);
    return reference ? createLink(label, reference) : match;
  });
  // Code, images and explicit links are already protected at this point.
  const bareUrl = new RegExp(`\\bhttps?://(?:(?!&lt;|&gt;|${prefix})[^\\s<>"|*«»“”])+`, "gi");
  html = html.replace(bareUrl, (match) => {
    const source = trimBareUrl(match);
    const href = markdownLinkUrl(source, baseUrl);
    return href ? createLink(source, { href }) + match.slice(source.length) : match;
  });
  const lines = html.split("\n");
  const tableLines = [];
  for (let index = 0; index < lines.length; index += 1) {
    const header = parseTableRow(lines[index]);
    const separator = index + 1 < lines.length ? parseTableRow(lines[index + 1]) : null;
    if (!header || !separator || !separator.every((cell) => /^:?-{3,}:?$/.test(cell.trim()))) {
      tableLines.push(lines[index]);
      continue;
    }
    const alignments = separator.map((cell) => {
      const value = cell.trim();
      if (value.startsWith(":") && value.endsWith(":")) return "center";
      if (value.startsWith(":")) return "left";
      if (value.endsWith(":")) return "right";
      return null;
    });
    const table = [
      "<table><thead><tr>",
      ...header.map((cell, cellIndex) => `<th${alignments[cellIndex] ? ` style="text-align:${alignments[cellIndex]}"` : ""}>${cell.trim()}</th>`),
      "</tr></thead><tbody>",
    ];
    index += 2;
    while (index < lines.length) {
      const row = parseTableRow(lines[index]);
      if (!row) break;
      table.push("<tr>");
      header.forEach((_, cellIndex) => {
        const cell = row[cellIndex] || "";
        const alignment = alignments[cellIndex];
        table.push(`<td${alignment ? ` style="text-align:${alignment}"` : ""}>${cell.trim()}</td>`);
      });
      table.push("</tr>");
      index += 1;
    }
    table.push("</tbody></table>");
    tableLines.push(table.join(""));
    index -= 1;
  }
  html = tableLines.join("\n");
  html = html.replace(
    /^( {0,3})(#{1,6})[ \t]+(.+?)[ \t]*#?[ \t]*$/gm,
    (_, _indent, hashes, title) => `<h${hashes.length}>${title}</h${hashes.length}>`,
  );
  html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  html = html.replace(/(^|[^*])\*([^*]+)\*/g, "$1<em>$2</em>");
  html = html.replace(/\n(?=<\/?blockquote>)/g, "").replace(/(<\/?blockquote>)\n/g, "$1");
  html = html.replace(/\n/g, "<br>");
  fragments.forEach((fragment, index) => {
    html = html.replace(`${prefix}${index}@@`, () => fragment);
  });
  return html;
}
