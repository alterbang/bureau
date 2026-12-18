const fs = require("node:fs");
const path = require("node:path");
const { spawnSync } = require("node:child_process");

const testsDirectory = __dirname;
const repositoryRoot = path.resolve(testsDirectory, "..");
const tests = fs.readdirSync(testsDirectory)
    .filter((name) => /^test_.*\.js$/.test(name))
    .sort();
let failures = 0;

for (const name of tests) {
    const result = spawnSync(process.execPath, [path.join(testsDirectory, name)], {
        cwd: repositoryRoot,
        stdio: "inherit",
    });
    if (result.error || result.status !== 0) {
        failures += 1;
        console.error(`[FALLITO] ${name}${result.error ? `: ${result.error.message}` : ""}`);
    } else {
        console.log(`[OK] ${name}`);
    }
}

console.log(`\nRiepilogo: ${tests.length - failures}/${tests.length} test superati.`);
if (failures) process.exitCode = 1;
