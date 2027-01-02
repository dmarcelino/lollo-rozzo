// The script that opens the panel a link leads to (src/lollo_outlook/static/panels.js), run
// in a VM context with a fake page. tests/run-sidecar.sh outlook runs it with node --test.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const HERE = dirname(fileURLToPath(import.meta.url));
const SOURCE = readFileSync(join(HERE, "..", "src", "lollo_outlook", "static", "panels.js"), "utf8");
// Each id of the page: its tag and what it is in.
const PAGE = {
  signin: ["SECTION"],
  hosts: ["DETAILS", "signin"],
  screening: ["DETAILS"],
  withheld: ["H3", "screening"],
  sharepoint: ["DETAILS"],
  "asked-sites": ["H3", "sharepoint"],
  planner: ["DETAILS"],
};

function visit(hash) {
  const elements = {};
  const scrolled = [];
  const opened = () => Object.keys(PAGE).filter((id) => elements[id].open);
  const body = { tagName: "BODY", parentElement: null };
  for (const [id, [tagName, parent]] of Object.entries(PAGE)) {
    const parentElement = parent ? { tagName: "DIV", parentElement: elements[parent] } : body;
    elements[id] = { tagName, parentElement, scrollIntoView: () => scrolled.push([id, ...opened()]) };
    if (tagName === "DETAILS") elements[id].open = false;
  }
  const listeners = {};
  const window = { location: { hash }, addEventListener: (type, fn) => (listeners[type] = fn) };
  const document = { getElementById: (id) => (Object.hasOwn(elements, id) ? elements[id] : null) };
  vm.runInContext(SOURCE, vm.createContext({ window, document }));
  const follow = (next) => {
    window.location.hash = next;
    listeners.hashchange();
  };
  return { opened, scrolled, elements, follow };
}

for (const [hash, id, open] of [
  ["#planner", "planner", ["planner"]],
  ["#withheld", "withheld", ["screening"]],
  ["#asked-sites", "asked-sites", ["sharepoint"]],
  ["#hosts", "hosts", ["hosts"]],
  ["#signin", "signin", []],
]) {
  test(`${hash} opens ${open.join() || "nothing"} and then scrolls there`, () => {
    const page = visit(hash);
    assert.deepEqual(page.opened(), open);
    assert.deepEqual(page.scrolled, [[id, ...open]]);
  });
}

for (const hash of ["", "#", "#nothing", "#%", "#%E0%A4%A", "#<img src=x>", "#constructor"]) {
  test(`${JSON.stringify(hash)} opens nothing`, () => {
    const page = visit(hash);
    assert.deepEqual([page.opened(), page.scrolled], [[], []]);
  });
}

test("a link followed on the open page opens its panel and leaves the others", () => {
  const page = visit("#planner");
  page.follow("#withheld");
  assert.deepEqual(page.opened(), ["screening", "planner"]);
  assert.equal(page.scrolled.at(-1)[0], "withheld");
  page.elements.screening.open = false; // closed by hand, it stays closed
  page.follow("#nothing");
  assert.deepEqual(page.opened(), ["planner"]);
});
