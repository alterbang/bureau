const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const css = fs.readFileSync(path.join(__dirname, "../static/style.css"), "utf8");
const wallpaperRules = [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)]
  .filter((match) => /\.wallpaper-(?:layer|blob|grid|noise)\b/.test(match[1]));

assert.ok(wallpaperRules.length > 0, "Regole dello sfondo non trovate");
for (const [, selector, declarations] of wallpaperRules) {
  for (const [, value] of declarations.matchAll(/(?:^|;)\s*animation(?:-name)?\s*:\s*([^;]+)/g)) {
    assert.match(value, /^none(?:\s*!important)?\s*$/, `Animazione dello sfondo: ${selector.trim()}`);
  }
}

console.log("Gli sfondi predefiniti non hanno animazioni continue.");
