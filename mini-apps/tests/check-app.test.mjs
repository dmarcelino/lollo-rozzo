// The mini-apps skill's check before a save (agent-skills/mini-apps/check-app.mjs):
// each script parsed as the browser parses it, errors named by their line in the HTML.
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const SKILL = fileURLToPath(new URL("../../agent-skills/mini-apps/", import.meta.url));
const dir = mkdtempSync(join(tmpdir(), "check-app-test-"));

function check(html) {
  const file = join(dir, `app-${Math.random().toString(36).slice(2)}.html`);
  writeFileSync(file, html);
  const r = spawnSync(process.execPath, [join(SKILL, "check-app.mjs"), file], { encoding: "utf8" });
  return { status: r.status, out: r.stdout, file };
}
const page = (body) => `<!doctype html><html><head><title>t</title></head>\n<body>\n${body}\n</body></html>\n`;

test("the skill's example parses", () => {
  const r = spawnSync(process.execPath, [join(SKILL, "check-app.mjs"), join(SKILL, "examples", "rsvp.html")], { encoding: "utf8" });
  assert.equal(r.status, 0, r.stdout);
  assert.match(r.stdout, /1 script parse\./);
});

test("a top-level await or return in a classic script fails, as in the browser", () => {
  for (const code of ["const me = await lollo.whoami();", "if (!x) return;"]) {
    const r = check(page(`<script>\n${code}\n</script>`));
    assert.equal(r.status, 1, code);
    assert.ok(r.out.includes(`${r.file}:4`), r.out);   // the line in the HTML
    assert.match(r.out, /SyntaxError/);
  }
});

test("a module script is parsed as a module, and its errors are named in the HTML", () => {
  assert.equal(check(page('<script type="module">const me = await lollo.whoami();</script>')).status, 0);
  const r = check(page('<script type="module">\n  let = ;\n</script>'));
  assert.equal(r.status, 1);
  assert.ok(r.out.includes(`${r.file}:4`), r.out);
});

test("JSON and other non-script types are skipped; nothing runs", () => {
  const r = check(page('<script type="application/json">{"a": </script>\n<script>globalThis.process.exit(7)</script>'));
  assert.equal(r.status, 0, r.out);
  assert.match(r.out, /1 script parse\./);
});

test("usage errors exit 2", () => {
  const r = spawnSync(process.execPath, [join(SKILL, "check-app.mjs")], { encoding: "utf8" });
  assert.equal(r.status, 2);
});
