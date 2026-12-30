const assert = require("node:assert/strict");

async function main() {
const { renderMarkdown } = await import("../static/modules/markdown.js");
const render = (text) => renderMarkdown(text, "http://bureau.test/", "Copia");

const remote = render('![Una "foto" <bella>](https://example.com/a.png?x=1&y=2)');
assert.ok(remote.includes('<img src="https://example.com/a.png?x=1&amp;y=2"'));
assert.ok(remote.includes('alt="Una &quot;foto&quot; &lt;bella&gt;"'));
assert.ok(remote.includes('target="_blank" rel="noopener noreferrer"'));
assert.ok(remote.includes('referrerpolicy="no-referrer"'));
assert.ok(remote.includes('loading="lazy"'));

const local = "/api/chats/12345678-1234-1234-1234-123456789abc/images/uno%20due.png";
assert.ok(render(`![Diagramma](${local})`).includes(`src="http://bureau.test${local}"`));
assert.ok(!render(`![X](${local.replace("uno%20due.png", "../privata.png")})`).includes("<img "));
assert.equal((render("![A](https://e.test/a.png)\n![B](https://e.test/b.png)").match(/<img /g) || []).length, 2);
const localFile = "file:///C:/Users/Test/image%20one.png";
assert.ok(render(`![X](${localFile})`).includes(
  `src="http://bureau.test/api/local-image?source=${encodeURIComponent(localFile)}"`,
));
assert.equal(render("![X](/C:/Users/Test/image%20one.png)"), render(`![X](${localFile})`));
assert.ok(render("![X](/d:/a.gif)").includes(`source=${encodeURIComponent("file:///d:/a.gif")}"`));
assert.ok(render("![X](file:///tmp/example.png)").includes("/api/local-image?source="));
for (const url of ["javascript:alert%281%29", "data:image/png;base64,abc", "file://remote/tmp/x.png",
  "file:///tmp/x.png?secret=x", "file:///tmp/x.png#fragment",
  "/C:/x.png?secret=x", "/C:/x.png#fragment", "/C:x.png", "/CC:/x.png",
  "//example.com/x.png", "/etc/passwd", "https://user:secret@example.com/x.png"]) {
  assert.ok(!render(`![X](${url})`).includes("<img "), url);
}
assert.ok(!render("`![X](https://e.test/x.png)`").includes("<img "));
assert.ok(!render("```\n![X](https://e.test/x.png)\n```").includes("<img "));
assert.equal(render("`**letterale**`"), "<code>**letterale**</code>");
assert.equal(render("# Titolo\n**forte** e *corsivo*"), "<h1>Titolo</h1><br><strong>forte</strong> e <em>corsivo</em>");
assert.equal(render("Prima\n> Una **citazione**\n> seconda riga\n>\n> Altro paragrafo\nDopo"),
  "Prima<blockquote>Una <strong>citazione</strong><br>seconda riga<br><br>Altro paragrafo</blockquote>Dopo");
assert.equal(render("> Esterna\n> > Interna\n> Esterna ancora"),
  "<blockquote>Esterna<blockquote>Interna</blockquote>Esterna ancora</blockquote>");
assert.equal(render("> # Titolo\n> [link](https://example.com)\n> `> codice`"),
  '<blockquote><h1>Titolo</h1><br><a class="markdown-link" href="https://example.com/" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">link</a><br><code>&gt; codice</code></blockquote>');
assert.ok(render("```\n> non è una citazione\n```").endsWith("<code>&gt; non è una citazione</code></pre>"));
assert.equal(render("> ```\n> > codice\n> ```"), `<blockquote>${render("```\n> codice\n```")}</blockquote>`);
const blocks = render("```text\r\n  A & B\r\n\r\n**literal**  \r\n```\n```js\nx < y\n```");
assert.equal(blocks.match(/class="code-copy" aria-label="Copia" title="Copia"/g).length, 2);
assert.equal(blocks.match(/<button[^>]*class="code-copy"[^>]*>[^<]*<svg/g).length, 2);
assert.ok(!blocks.includes(">Copia</button>"));
assert.ok(blocks.includes("<code>  A &amp; B\r\n\r\n**literal**  </code>"));
assert.ok(blocks.includes("<code>x &lt; y</code>"));
assert.equal(render("  > <script>alert(1)</script>\n\n> altra"),
  "<blockquote>&lt;script&gt;alert(1)&lt;/script&gt;</blockquote><blockquote>altra</blockquote>");
assert.equal(render("Testo > non citazione\n    > non citazione"),
  "Testo &gt; non citazione<br>    &gt; non citazione");
assert.ok(render("> | A | B |\n> | --- | --- |\n> | 1 | 2 |").startsWith("<blockquote><table>"));
assert.ok(render("| A | B |\n| --- | --- |\n| 1 | 2 |").includes("<table>"));
const references = render(
  'Consulta [1] e [documentazione][2].\n\n'
  + '[1]: https://example.com/uno "Titolo uno"\n'
  + '[2]: https://example.com/due',
);
assert.ok(references.includes('href="https://example.com/uno" title="Titolo uno"'));
assert.ok(references.includes('href="https://example.com/due"'));
assert.ok(references.includes(">1</a>") && references.includes(">documentazione</a>"));
assert.ok(references.includes('[1]: <a class="markdown-link"'));
assert.ok(references.includes(">https://example.com/uno</a> \"Titolo uno\""));
assert.ok(references.includes("[2]: <a"));
const inlineLink = render('[Leggi qui](https://example.com/docs?a=1&b=2 "Guida")');
assert.ok(inlineLink.includes('href="https://example.com/docs?a=1&amp;b=2"'));
assert.ok(inlineLink.includes('title="Guida"'));
assert.ok(inlineLink.includes(">Leggi qui</a>"));
const sourceLinks = render(
  "In [static/app.js](static/app.js) e [providers/registry.py](providers/registry.py).",
);
assert.ok(sourceLinks.includes(
  'href="http://bureau.test/app.js"',
));
assert.ok(sourceLinks.includes("providers/registry.py"));
assert.equal((sourceLinks.match(/href=/g) || []).length, 1);
assert.ok(renderMarkdown("[vista][v]\n[v]: ./static/mockup.html#demo", "https://altro.test:7891/chat/")
  .includes('href="https://altro.test:7891/mockup.html#demo"'));
for (const path of ["static//example.com", "static/%2e%2e/docs/x", "static/a%2fb"]) {
  assert.ok(!render(`[file](${path})`).includes("<a "));
}
const codeLinks = render(
  '[`CopilotBureauAdapter.history()`](providers/copilot/integration.py#L113) tramite '
  + '[`history.py`](providers/copilot/history.py), oppure [chiama `get(<id>)` e `read()`][sdk].\n\n'
  + '[sdk]: https://example.com/sdk',
);
assert.ok(codeLinks.includes('providers/copilot/integration.py#L113'));
assert.ok(codeLinks.includes('<code>CopilotBureauAdapter.history()</code>'));
assert.ok(codeLinks.includes('<code>history.py</code>'));
assert.ok(!codeLinks.includes('href="https://github.com'));
assert.ok(codeLinks.includes('>chiama <code>get(&lt;id&gt;)</code> e <code>read()</code></a>'));
assert.ok(!codeLinks.includes("@@MARKDOWN_FRAGMENT_"));
assert.ok(!render("[sopra](../segreto.js)").includes("<a "));
assert.ok(!render("[assoluto](/etc/passwd)").includes("<a "));
assert.ok(!render("[esterno](//example.com)").includes("<a "));
assert.ok(!render("[link](javascript:alert%281%29)").includes("<a "));
assert.ok(!render("`[1](https://example.com)`").includes("<a "));
assert.ok(!render("```\n[1](https://example.com)\n```").includes("<a "));
assert.ok(!render('<img src=x onerror="alert(1)">').includes("<img "));
assert.ok(render('![x" onerror="alert(1)](https://e.test/x.png)').includes('alt="x&quot; onerror=&quot;alert(1)"'));
assert.ok(render("@@MARKDOWN_FRAGMENT_0@@ ![X](https://e.test/x.png)").startsWith("@@MARKDOWN_FRAGMENT_0@@ "));
assert.ok(render('![X](https://e.test/$&.png)').includes('src="https://e.test/$&amp;.png"'));
const bareLink = (href, label = href) => `<a class="markdown-link" href="${href}" target="_blank" `
  + `rel="noopener noreferrer" referrerpolicy="no-referrer">${label}</a>`;
const page = "https://e.test/a_b.html";
for (const [source, expected] of [
  [`**${page}**`, `<strong>${bareLink(page)}</strong>`],
  [`Vedi ${page}, poi (${page}).`, `Vedi ${bareLink(page)}, poi (${bareLink(page)}).`],
  [`<${page}>`, `&lt;${bareLink(page)}&gt;`],
  [`"${page}"; «${page}»`, `"${bareLink(page)}"; «${bareLink(page)}»`],
  ["https://e.test/?a=1&b=2;", `${bareLink("https://e.test/?a=1&amp;b=2")};`],
  ["https://e.test/Roma_(Italia)", bareLink("https://e.test/Roma_(Italia)")],
  [`${page}\`x\``, `${bareLink(page)}<code>x</code>`],
  [`> ${page}`, `<blockquote>${bareLink(page)}</blockquote>`],
  [`[${page}](${page})`, bareLink(page)],
]) assert.equal(render(source), expected);
assert.ok(render(`|A|B|\n|---|---|\n|${page}|x|`).includes(`<td>${bareLink(page)}</td><td>x</td>`));
for (const source of [`\`${page}\``, `\`\`\`\n${page}\n\`\`\``, "https://", "https://user:secret@e.test/",
  "javascript:alert(1)", "ftp://e.test/a"]) {
  assert.ok(!render(source).includes("<a "), source);
}
assert.ok(!render('https://e.test/" onclick="alert(1)').includes('href="https://e.test/" onclick'));
console.log("Markdown: immagini e link sicuri verificati");
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
