// The shell's bridge (static/shell.js) and the SDK (static/sdk.js), with fake
// windows: run by tests/run-sidecar.sh mini-apps in a Node image.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const require = createRequire(import.meta.url);
const STATIC = new URL("../src/lollo_mini_apps/static/", import.meta.url);
const shell = require(new URL("shell.js", STATIC).pathname);

class Target {
  constructor() {
    this.handlers = {};
  }
  addEventListener(type, fn) {
    (this.handlers[type] ||= []).push(fn);
  }
  fire(type, event) {
    (this.handlers[type] || []).forEach((fn) => fn(event));
  }
}

function setup() {
  const posted = [];
  const frameWindow = { postMessage: (msg, origin) => posted.push({ msg, origin }) };
  // The page's frame, without src; the shell loads the document into its copy.
  const placeholder = { getAttribute: (k) => ({ "data-src": "/a/abc/doc" })[k] };
  const frame = new Target();
  frame.contentWindow = frameWindow;
  frame.attrs = {};
  frame.setAttribute = (k, v) => {
    // the document's load must not be missed: the listener is on before the src
    frame.listening = (frame.handlers.load || []).length > 0;
    frame.attrs[k] = v;
  };
  frame.removeAttribute = (k) => delete frame.attrs[k];
  placeholder.cloneNode = (deep) => (deep ? null : frame);
  const parent = {
    removeChild: (f) => (frame.removed = true),
    replaceChild: (fresh, old) => {
      if (fresh === frame && old === placeholder) frame.parentNode = parent;
    },
  };
  placeholder.parentNode = parent;
  const stopped = { hidden: true, textContent: "" };
  const main = { getAttribute: (k) => ({ "data-api": "/a/abc/api", "data-csrf": "tok" })[k] };
  const doc = new Target();
  doc.visibilityState = "visible";
  doc.getElementById = (id) => ({ shell: main, app: placeholder, stopped })[id];
  const win = new Target();
  const calls = [];
  const fetchFn = (url, init) => {
    calls.push({ url, init });
    return Promise.resolve({
      status: 200,
      json: () => Promise.resolve({ result: { echoed: JSON.parse(init.body) } }),
    });
  };
  shell.start(doc, win, fetchFn);
  return { posted, frame, frameWindow, doc, win, calls, stopped };
}

const tick = () => new Promise((r) => setTimeout(r, 0));
// Objects made inside the vm context have that realm's prototypes.
const plain = (x) => JSON.parse(JSON.stringify(x));

test("check keeps only the SDK's calls and arguments", () => {
  assert.equal(shell.check(null), null);
  assert.equal(shell.check({ lollo: 1, id: 1, call: "eval" }), null);
  assert.equal(shell.check({ lollo: 2, id: 1, call: "list" }), null);
  assert.equal(shell.check({ lollo: 1, id: "1", call: "list" }), null);
  assert.equal(shell.check({ lollo: 1, id: 1, call: "toString" }), null);
  const c = shell.check({ lollo: 1, id: 3, call: "put", args: { scope: "mine", value: 1, extra: "x" } });
  assert.deepEqual(c, { id: 3, call: "put", args: { scope: "mine", value: 1 } });
});

test("a call from the app's frame is made with the token and answered", async () => {
  const s = setup();
  s.win.fire("message", { source: s.frameWindow, data: { lollo: 1, id: 7, call: "list", args: { scope: "shared" } } });
  await tick();
  await tick();
  assert.equal(s.calls.length, 1);
  assert.equal(s.calls[0].url, "/a/abc/api");
  assert.equal(s.calls[0].init.headers["x-lollo-csrf"], "tok");
  assert.equal(s.calls[0].init.credentials, "same-origin");
  assert.deepEqual(s.posted[0].msg, {
    lollo: 1,
    id: 7,
    ok: true,
    result: { echoed: { call: "list", args: { scope: "shared" } } },
  });
});

test("messages from any other window are ignored", async () => {
  const s = setup();
  s.win.fire("message", { source: {}, data: { lollo: 1, id: 1, call: "list" } });
  s.win.fire("message", { source: s.frameWindow, data: { lollo: 1, id: 1, call: "fetch" } });
  await tick();
  assert.equal(s.calls.length, 0);
  assert.equal(s.posted.length, 0);
});

test("the shell loads the document only once it listens for the frame's loads", () => {
  const s = setup();
  assert.equal(s.frame.attrs.src, "/a/abc/doc");
  assert.equal(s.frame.listening, true);
  assert.equal(s.frame.parentNode !== undefined, true);
});

test("a second load closes the app and the shell answers nothing more", async () => {
  const s = setup();
  s.frame.fire("load");
  s.frame.fire("load");
  assert.equal(s.frame.removed, true);
  assert.equal(s.stopped.hidden, false);
  s.win.fire("message", { source: s.frameWindow, data: { lollo: 1, id: 1, call: "list" } });
  await tick();
  assert.equal(s.calls.length, 0);
});

test("coming back to the tab tells the app to refresh", () => {
  const s = setup();
  s.win.fire("focus");
  assert.deepEqual(s.posted[0].msg, { lollo: 1, event: "refresh" });
});

// A document just big enough for the SDK's banner: elements record what is
// set on them, and setting innerHTML fails the test.
class FakeElement extends Target {
  constructor(tag, doc) {
    super();
    this.tag = tag;
    this.children = [];
    this.attrs = {};
    this.style = { cssText: "", display: "" };
    this.textContent = "";
    doc.created.push(this);
  }
  set innerHTML(_v) {
    throw new Error("the SDK must never set innerHTML");
  }
  get firstChild() {
    return this.children[0] || null;
  }
  setAttribute(k, v) {
    this.attrs[k] = v;
  }
  appendChild(c) {
    this.children.push(c);
    c.parentNode = this;
    return c;
  }
  removeChild(c) {
    this.children = this.children.filter((x) => x !== c);
    c.parentNode = null;
    return c;
  }
  contains(c) {
    return c === this || this.children.some((x) => x.contains(c));
  }
}

function fakeDocument() {
  const doc = { created: [] };
  doc.createElement = (tag) => new FakeElement(tag, doc);
  doc.documentElement = new FakeElement("html", doc);
  doc.created.length = 0;
  return doc;
}

function sdkWindow(doc = null) {
  const parentPosts = [];
  const win = new Target();
  win.parent = { postMessage: (msg, origin) => parentPosts.push({ msg, origin }) };
  win.setTimeout = setTimeout;
  if (doc) win.document = doc;
  const context = vm.createContext({ window: win, Promise, Object, setTimeout, Error, String });
  vm.runInContext(readFileSync(new URL("sdk.js", STATIC), "utf8"), context);
  return { win, parentPosts };
}

// The banner's rows of text, newest last; null when it is not on the page or is closed.
function bannerLines(doc) {
  const banner = doc.documentElement.children[0];
  if (!banner || banner.style.display === "none") return null;
  return banner.children[0].children.map((row) => row.textContent);
}

test("the SDK posts calls to its parent and resolves the answers", async () => {
  const { win, parentPosts } = sdkWindow();
  const p = win.lollo.store("shared").add("items", { n: 1 });
  assert.deepEqual(plain(parentPosts[0].msg), {
    lollo: 1,
    id: 1,
    call: "put",
    args: { scope: "shared", collection: "items", id: null, value: { n: 1 }, rev: null },
  });
  win.fire("message", { source: win.parent, data: { lollo: 1, id: 1, ok: true, result: { id: "a", rev: 1 } } });
  assert.deepEqual(plain(await p), { id: "a", rev: 1 });
});

test("the SDK rejects with the kind and the current record, and ignores other windows", async () => {
  const { win } = sdkWindow();
  const p = win.lollo.store("mine").put("items", "a", 2, 1);
  win.fire("message", { source: {}, data: { lollo: 1, id: 1, ok: true, result: "forged" } });
  win.fire("message", {
    source: win.parent,
    data: { lollo: 1, id: 1, ok: false, error: { kind: "conflict", message: "changed", current: { id: "a", rev: 5 } } },
  });
  await assert.rejects(p, (e) => e.kind === "conflict" && e.current.rev === 5);
});

test("the SDK runs refresh callbacks", () => {
  const { win } = sdkWindow();
  let n = 0;
  win.lollo.onRefresh(() => n++);
  win.fire("message", { source: win.parent, data: { lollo: 1, event: "refresh" } });
  assert.equal(n, 1);
  assert.ok(Object.isFrozen(win.lollo));
});

test("the SDK shows an uncaught error in a banner inside the app", () => {
  const doc = fakeDocument();
  const { win } = sdkWindow(doc);
  assert.equal(bannerLines(doc), null);
  win.fire("error", { error: new TypeError("Cannot read properties of null (reading 'value')") });
  assert.deepEqual(bannerLines(doc), ["Error: TypeError: Cannot read properties of null (reading 'value')"]);
  // drawn on <html> with styles of its own, as a status
  const banner = doc.documentElement.children[0];
  assert.equal(banner.attrs.role, "status");
  assert.match(banner.style.cssText, /^all:initial;position:fixed/);
});

test("an unhandled SDK refusal shows its kind", () => {
  const doc = fakeDocument();
  const { win } = sdkWindow(doc);
  const err = new Error("viewers cannot change this app's shared data");
  err.kind = "denied";
  win.fire("unhandledrejection", { reason: err });
  win.fire("error", { message: "Script error." });
  assert.deepEqual(bannerLines(doc), ["Error: denied: viewers cannot change this app's shared data", "Error: Script error."]);
});

test("dialogs never block and say why they did nothing", () => {
  const doc = fakeDocument();
  const { win } = sdkWindow(doc);
  assert.equal(win.confirm("Delete everything?"), false);
  assert.equal(win.prompt("Your name?"), null);
  assert.equal(win.alert("Erro: conflict"), undefined);
  assert.deepEqual(bannerLines(doc), [
    "This app asked to confirm \"Delete everything?\", but apps can't show confirmations, so the answer was no.",
    "This app asked \"Your name?\", but apps can't ask questions in a pop-up, so it got no answer.",
    "Message: Erro: conflict",
  ]);
});

test("markup in a message stays text", () => {
  const doc = fakeDocument();
  const { win } = sdkWindow(doc);
  win.fire("error", { error: new Error("<img src=x onerror=alert(1)>") });
  assert.deepEqual(bannerLines(doc), ["Error: Error: <img src=x onerror=alert(1)>"]);
  assert.ok(doc.created.every((el) => ["div", "button"].includes(el.tag)));
});

test("the banner keeps the latest few lines, cut short, and closes until the next error", () => {
  const doc = fakeDocument();
  const { win } = sdkWindow(doc);
  for (let i = 1; i <= 10; i++) win.alert(`click ${i}`);
  assert.deepEqual(bannerLines(doc), ["Message: click 8", "Message: click 9", "Message: click 10"]);
  win.alert("x".repeat(1000));
  assert.equal(bannerLines(doc).at(-1).length, 300);
  const banner = doc.documentElement.children[0];
  banner.children[1].fire("click");
  assert.equal(bannerLines(doc), null);
  win.alert("again");
  assert.deepEqual(bannerLines(doc), ["Message: again"]);
});

test("an app that removes the banner gets it back on the next error", () => {
  const doc = fakeDocument();
  const { win } = sdkWindow(doc);
  win.alert("one");
  doc.documentElement.removeChild(doc.documentElement.children[0]);
  win.alert("two");
  assert.deepEqual(bannerLines(doc), ["Message: one", "Message: two"]);
});

test("without a document the handlers do nothing and never throw", () => {
  const { win } = sdkWindow();
  assert.equal(win.confirm("x"), false);
  const hostile = { get message() { throw new Error("no"); } };
  win.fire("error", { error: hostile });
  win.fire("unhandledrejection", { reason: Symbol("s") });
});
