// The SharePoint form's script (src/lollo_outlook/static/sharepoint.js), run in a VM
// context with a fake page: what a paste, typing and leaving a field do.
// tests/run-sidecar.sh outlook runs it with node --test.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const HERE = dirname(fileURLToPath(import.meta.url));
const SOURCE = readFileSync(join(HERE, "..", "src", "lollo_outlook", "static", "sharepoint.js"), "utf8");
const CASES = JSON.parse(readFileSync(join(HERE, "sharepoint_form_cases.json"), "utf8"));
const OWN = "example.sharepoint.com";

function form({ address = "", sites = "", saved = "", shown = "", shownFor = "" } = {}) {
  const element = (value) => ({
    value,
    textContent: "",
    listeners: {},
    getAttribute: (name) => (name === "data-saved" ? saved : null),
    addEventListener(type, fn) {
      this.listeners[type] = fn;
    },
  });
  const page = {
    sharepoint_address: element(address),
    sharepoint_sites: element(sites),
    "sharepoint-address-note": element(""),
    "sharepoint-sites-note": element(""),
  };
  const elements = { sharepoint_shown: { value: shown }, sharepoint_shown_for: { value: shownFor } };
  page.sharepoint_sites.form = { elements };
  vm.runInContext(SOURCE, vm.createContext({ document: { getElementById: (id) => page[id] || null } }));
  const fields = { address: page.sharepoint_address, sites: page.sharepoint_sites };
  const enter = (inputType) => (name, value) => {
    fields[name].value = value;
    fields[name].listeners.input({ inputType });
  };
  return {
    paste: enter("insertFromPaste"),
    type: enter("insertText"),
    leave: (name) => fields[name].listeners.change({}),
    get shown() { return [elements.sharepoint_shown_for.value, elements.sharepoint_shown.value]; },
    get address() { return fields.address.value; },
    get sites() { return fields.sites.value; },
    get addressNote() { return page["sharepoint-address-note"].textContent; },
    get sitesNote() { return page["sharepoint-sites-note"].textContent; },
  };
}

for (const { why, address = "", sites = "", shown = "", for: shownFor = "", gives } of CASES) {
  test(`as the server does: ${why}`, () => {
    const page = form({ sites, shown, shownFor });
    page.paste("address", address);
    assert.equal(page.address, gives.address);
    assert.deepEqual(page.sites.split(/[\r\n]+/).filter(Boolean), gives.sites || []);
    for (const site of gives.whole || []) assert.ok(page.sitesNote.includes(`Added ${site}. Agents may read all of it`));
    assert.equal(page.sitesNote.includes("Agents may read all of it"), !!gives.whole);
    for (const [, other] of gives.elsewhere || []) assert.ok(page.sitesNote.includes(`is on ${other}, not on ${gives.address}`));
    assert.equal(page.sitesNote.includes("doesn't say which site"), !!gives.unnamed);
  });
}

test("a pasted site is split at once, and said", () => {
  const page = form();
  page.paste("address", `https://${OWN}/sites/my-site`);
  assert.deepEqual([page.address, page.sites], [OWN, "/sites/my-site"]);
  assert.match(page.addressNote, /\/sites\/my-site is in the list below/);
});

test("a pasted link that names no site says so, and an address alone says nothing", () => {
  const page = form();
  page.paste("address", `https://${OWN}/:w:/s/finance/EaBcD`);
  assert.deepEqual([page.address, page.sites], [OWN, ""]);
  assert.match(page.addressNote, /doesn't say which site/);
  page.paste("address", `https://${OWN}/`);
  assert.equal(page.addressNote, "");
});

test("a link pasted into the list fills an empty address, and says so", () => {
  const page = form();
  page.paste("sites", `https://${OWN}/sites/finance`);
  assert.deepEqual([page.address, page.sites], [OWN, "/sites/finance"]);
  assert.equal(page.addressNote, "Taken from the link below.");
});

test("another address than the saved one warns before it is saved", () => {
  const page = form({ address: OWN, sites: "/sites/finance", saved: OWN, shown: "/sites/finance", shownFor: OWN });
  page.paste("address", "https://other.sharepoint.com/");
  assert.match(page.addressNote, /signs out of example\.sharepoint\.com\. The sites on example\.sharepoint\.com were taken out/);
  assert.deepEqual([page.sites, page.shown], ["", ["other.sharepoint.com", ""]]);
  // Back to the saved one: its sites are back too.
  page.paste("address", `https://${OWN}/`);
  assert.deepEqual([page.addressNote.includes("signs out"), page.sites, page.shown], [false, "/sites/finance", [OWN, "/sites/finance"]]);
});

test("a site a link gave never moves to another address", () => {
  const page = form();
  page.paste("address", "https://supplier.sharepoint.com/sites/projects");
  page.paste("address", `https://${OWN}/sites/finance`);
  assert.deepEqual([page.address, page.sites], [OWN, "/sites/finance"]);
  assert.match(page.addressNote, /sites on supplier\.sharepoint\.com were taken out/);
  // Nor when the address is typed, or cleared first.
  page.type("address", "");
  page.leave("address");
  page.type("address", "third.sharepoint.com");
  page.leave("address");
  assert.deepEqual([page.sites, page.shown], ["", ["third.sharepoint.com", ""]]);
});

test("the note about a whole site stays until its site is gone", () => {
  const page = form({ address: OWN });
  page.paste("sites", `https://${OWN}/sites/hr/Docs`);
  page.paste("sites", `${page.sites}\nhttps://${OWN}/sites/design`);
  assert.match(page.sitesNote, /Added \/sites\/hr\. Agents may read all of it/);
  page.paste("address", `https://${OWN}/sites/it/Docs`);
  assert.match(page.sitesNote, /Added \/sites\/hr, \/sites\/it\. Agents may read all of them/);
  page.type("sites", "/sites/design\n/sites/hr");
  assert.match(page.sitesNote, /Added \/sites\/hr\. /);
  page.type("sites", "/sites/design");
  assert.equal(page.sitesNote, "");
});

test("typed links: the first gives the address, also one that stays for the server", () => {
  const page = form();
  const typed = `https://${OWN}/sites/x/Docs\nhttps://supplier.sharepoint.com/sites/y`;
  page.type("sites", typed);
  page.leave("sites");
  assert.deepEqual([page.address, page.sites], [OWN, typed]);
});

test("typing is never rewritten, and clears the field's note", () => {
  const page = form();
  page.paste("sites", `https://${OWN}/sites/finance/Docs`);
  assert.notEqual(page.sitesNote, "");
  page.type("sites", `https://${OWN}/sites/h`);
  assert.deepEqual([page.sites, page.sitesNote], [`https://${OWN}/sites/h`, ""]);
});

test("leaving a field corrects what was typed, without a note that moves the button", () => {
  const page = form();
  page.type("address", `${OWN}/sites/my-site/`);
  page.leave("address");
  assert.deepEqual([page.address, page.sites, page.addressNote, page.sitesNote], [OWN, "/sites/my-site", "", ""]);
});

test("leaving a field never widens a link to its site: the server asks", () => {
  const page = form({ sites: "/sites/finance/Shared Documents" });
  page.type("address", `https://${OWN}/sites/hr/SitePages/Home.aspx`);
  page.leave("address");
  page.leave("sites");
  assert.deepEqual([page.address, page.sites], [`https://${OWN}/sites/hr/SitePages/Home.aspx`, "/sites/finance/Shared Documents"]);
});

test("a page without the form is left alone", () => {
  vm.runInContext(SOURCE, vm.createContext({ document: { getElementById: () => null } }));
});
