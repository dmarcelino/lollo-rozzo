// node check-app.mjs APP.html
//
// The mini-apps skill's check before a save: parses every script of a Mini App
// as a browser would, and names the line in the HTML of each syntax error. A
// classic <script> is parsed as a script, where a top-level `await` or
// `return` is an error (`node --check` on a .js file accepts both); a
// <script type="module"> as a module; JSON and other types are skipped. It
// runs nothing. Exit 0 when every script parses, 1 when one does not, 2 on
// bad usage.
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import vm from "node:vm";

const file = process.argv[2];
if (!file || process.argv.length > 3) {
  console.error("usage: node check-app.mjs APP.html");
  process.exit(2);
}
const html = readFileSync(file, "utf8");
const SCRIPT = /<script\b([^>]*)>([\s\S]*?)<\/script\s*>/gi;
const TYPE = /(?<![\w-])type\s*=\s*["']?\s*([^"'\s>]*)/i;
const CLASSIC = new Set(["", "text/javascript", "application/javascript", "text/ecmascript", "application/ecmascript"]);

// The lines of a SyntaxError's stack up to its message: where, the code, the
// caret, the message; not Node's own frames.
function report(error) {
  const lines = String(error.stack || error).split("\n");
  const end = lines.findIndex((l) => /^[A-Za-z]*Error\b/.test(l));
  return (end < 0 ? lines.slice(0, 1) : lines.slice(0, end + 1)).join("\n");
}

let checked = 0;
let failed = 0;
const dir = realpathSync(mkdtempSync(join(tmpdir(), "check-app-")));
try {
  for (const m of html.matchAll(SCRIPT)) {
    const type = (TYPE.exec(m[1])?.[1] || "").toLowerCase();
    if (!CLASSIC.has(type) && type !== "module") continue;
    checked += 1;
    const start = m.index + m[0].indexOf(">") + 1;
    const before = html.slice(0, start);
    const line = before.split("\n").length - 1;
    const column = start - (before.lastIndexOf("\n") + 1);
    if (type === "module") {
      // Padded so Node's line and column are the HTML's.
      const copy = join(dir, `script-${checked}.mjs`);
      writeFileSync(copy, "\n".repeat(line) + " ".repeat(column) + m[2]);
      const r = spawnSync(process.execPath, ["--check", copy], { encoding: "utf8" });
      if (r.status !== 0) {
        failed += 1;
        console.log(report({ stack: r.stderr.split(copy).join(file).trim() }));
      }
    } else {
      try {
        new vm.Script(m[2], { filename: file, lineOffset: line, columnOffset: column });
      } catch (e) {
        failed += 1;
        console.log(report(e));
      }
    }
  }
} finally {
  rmSync(dir, { recursive: true, force: true });
}
console.log(
  failed
    ? `${failed} of ${checked} scripts do not parse: nothing in a script that fails runs. Fix them before saving.`
    : `${checked} script${checked === 1 ? "" : "s"} parse.`
);
process.exit(failed ? 1 : 0);
