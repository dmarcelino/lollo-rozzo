// The connect bookmarklet (src/lollo_outlook/bookmarklet.py), run in a VM
// context against realistic MSAL localStorage caches. tests/run-sidecar.sh
// outlook runs it with node --test. This is the regression guard for the
// account-finding bug: MSAL keys its account entry <home>-<env>-<tenant>, with
// no "account" in the key, so a filter on the key name misses it.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const HERE = dirname(fileURLToPath(import.meta.url));
const PY = readFileSync(join(HERE, "..", "src", "lollo_outlook", "bookmarklet.py"), "utf8");
const SOURCE = PY.match(/READABLE = r"""([\s\S]*?)"""/)[1].replace("__ORIGIN__", ORIGIN());

function ORIGIN() {
  return "https://alfred-lollo.example.com";
}

// Run the bookmarklet against a localStorage snapshot; report what it did.
function run(store) {
  const keys = Object.keys(store);
  const localStorage = {
    length: keys.length,
    key: (i) => keys[i],
    getItem: (k) => (k in store ? store[k] : null),
  };
  let opened = null;
  let alerted = null;
  const ctx = {
    localStorage,
    window: { open: (u) => { opened = u; } },
    alert: (m) => { alerted = m; },
    confirm: () => true,
    btoa, atob, escape, unescape, encodeURIComponent, decodeURIComponent,
    Number, JSON, String, Boolean,
  };
  vm.createContext(ctx);
  vm.runInContext(SOURCE, ctx);
  let payload = null;
  if (opened) {
    const frag = opened.split("#connect=")[1];
    payload = JSON.parse(decodeURIComponent(escape(atob(decodeURIComponent(frag)))));
  }
  return { opened, alerted, payload };
}

// Build an MSAL-shaped cache. Keys follow MSAL's real schema: the account entry
// is <home>-<env>-<tenant> (no "account" in the key); credentials carry the kind
// in the key and the data in the value.
function cache({ home, env = "login.windows.net", tenant, user, clientId = "app-client-id", family = false, account = true, idToken = true, refreshToken = true, accessToken = true } = {}) {
  const j = JSON.stringify;
  const store = {};
  const accountId = `${home}-${env}`;
  if (account) {
    store[`${accountId}-${tenant}`] = j({ homeAccountId: home, environment: env, realm: tenant, localAccountId: home.split(".")[0], username: user, authorityType: "MSSTS" });
  }
  if (idToken) {
    const claims = btoa(j({ preferred_username: user, oid: home.split(".")[0] }));
    store[`${accountId}-idtoken-${clientId}-${tenant}-`] = j({ credentialType: "IdToken", homeAccountId: home, environment: env, clientId, realm: tenant, secret: `h.${claims}.s` });
  }
  if (accessToken) {
    store[`${accountId}-accesstoken-${clientId}-${tenant}-https://graph.microsoft.com/.default--`] = j({ credentialType: "AccessToken", homeAccountId: home, environment: env, clientId, realm: tenant, target: "https://graph.microsoft.com/.default", secret: "access-token-value", expiresOn: "1900000000" });
  }
  if (refreshToken) {
    const famId = family ? "1" : clientId;
    store[`${accountId}-refreshtoken-${famId}--`] = j({ credentialType: "RefreshToken", homeAccountId: home, environment: env, clientId, secret: "refresh-token-value", ...(family ? { familyId: "1" } : {}) });
  }
  return store;
}

const HOME = "0000user.1111tenant";
const TENANT = "1111tenant";

test("finds the account even though its key has no 'account' in it (the bug)", () => {
  const r = run(cache({ home: HOME, tenant: TENANT, user: "Alfred@example.com" }));
  assert.equal(r.alerted, null);
  assert.ok(r.payload, "a connect payload should be produced");
  assert.equal(r.payload.account, "alfred@example.com");
  assert.equal(r.payload.refreshToken, "refresh-token-value");
  assert.equal(r.payload.clientId, "app-client-id");
  assert.match(r.payload.tokenEndpoint, /\/1111tenant\/oauth2\/v2\.0\/token$/);
});

test("falls back to the id token when there is no account entry", () => {
  const r = run(cache({ home: HOME, tenant: TENANT, user: "Alfred@example.com", account: false }));
  assert.equal(r.alerted, null);
  assert.equal(r.payload.account, "alfred@example.com");
});

test("picks the address of the account that owns the refresh token, not another", () => {
  const mine = cache({ home: HOME, tenant: TENANT, user: "Alfred@example.com" });
  const other = cache({ home: "9999other.8888tenant", tenant: "8888tenant", user: "Hal@example.com", clientId: "other-client", refreshToken: false, accessToken: false, idToken: false });
  const r = run({ ...other, ...mine });
  assert.equal(r.payload.account, "alfred@example.com");
});

test("alerts, and sends nothing, when there is no refresh token", () => {
  const r = run(cache({ home: HOME, tenant: TENANT, user: "Alfred@example.com", refreshToken: false }));
  assert.equal(r.opened, null);
  assert.match(r.alerted, /Outlook sign-in/);
});

test("alerts when the sign-in has no discoverable account address", () => {
  const r = run(cache({ home: HOME, tenant: TENANT, user: "no-at-sign", account: false, idToken: false }));
  assert.equal(r.opened, null);
  assert.match(r.alerted, /which account/);
});

test("sends the refresh token's own client id, not another app's newer access token", () => {
  const store = cache({ home: HOME, tenant: TENANT, user: "Alfred@example.com", clientId: "app-A" });
  // A newer access token issued to a different app for the same account. Its
  // client id would not redeem app-A's refresh token.
  const accountId = `${HOME}-login.windows.net`;
  store[`${accountId}-accesstoken-app-B-${TENANT}-https://other.example/.default--`] = JSON.stringify({
    credentialType: "AccessToken", homeAccountId: HOME, environment: "login.windows.net",
    clientId: "app-B", realm: TENANT, target: "https://other.example/.default", secret: "b-at", expiresOn: "1950000000",
  });
  const r = run(store);
  assert.equal(r.alerted, null);
  assert.equal(r.payload.clientId, "app-A");
  assert.equal(r.payload.refreshToken, "refresh-token-value");
});

test("stops when the refresh token has no account id, instead of mixing accounts", () => {
  const store = cache({ home: HOME, tenant: TENANT, user: "Alfred@example.com", refreshToken: false });
  // An orphan refresh token with no homeAccountId (another library, or a format
  // change). It must not borrow the present account's address and tokens.
  store["login.windows.net-refreshtoken-app--"] = JSON.stringify({
    credentialType: "RefreshToken", environment: "login.windows.net", clientId: "app", secret: "orphan-rt",
  });
  const r = run(store);
  assert.equal(r.opened, null);
  assert.match(r.alerted, /Outlook sign-in/);
});

test("does not require a working access token to connect", () => {
  const r = run(cache({ home: HOME, tenant: TENANT, user: "Alfred@example.com", accessToken: false }));
  assert.equal(r.alerted, null);
  assert.equal(r.payload.refreshToken, "refresh-token-value");
  assert.equal(r.payload.accessToken, "");
});
