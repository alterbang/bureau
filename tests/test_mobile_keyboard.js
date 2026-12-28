const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const source = fs.readFileSync(path.join(__dirname, "../static/app.js"), "utf8").replace(/\r\n/g, "\n");
const body = source.match(/function syncAppHeight\(\) \{\n[\s\S]*?\n\}/)[0];

function keyboardOpen({ mobile = true, height, scale = 1 }) {
  let open;
  const documentElement = {
    clientHeight: 800,
    style: { setProperty() {}, removeProperty() {} },
    toggleAttribute(name, value) {
      assert.equal(name, "data-keyboard-open");
      open = value;
    },
  };
  new Function("window", "document", "mobileLayout", `${body}\nsyncAppHeight();`)(
    { visualViewport: height && { height, scale } }, { documentElement }, { matches: mobile },
  );
  return open;
}

assert.equal(keyboardOpen({ height: 480 }), true);
assert.equal(keyboardOpen({ height: 800 }), false);
assert.equal(keyboardOpen({ height: 740 }), false, "browser bars are not a keyboard");
assert.equal(keyboardOpen({ height: 400, scale: 2 }), false, "pinch zoom is not a keyboard");
assert.equal(keyboardOpen({ mobile: false, height: 480 }), false);
assert.equal(keyboardOpen({}), false);
