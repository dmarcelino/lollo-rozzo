"""The connect bookmarklet, built for one stack's lollo origin.

The person runs it while signed in on https://outlook.cloud.microsoft (formerly
https://outlook.office.com). It reads what the Outlook web app already cached for
them (the refresh token, the account and the authority, and an access token when
one is present) and opens the stack's Outlook page with that material in the URL
*fragment* — not a cross-origin fetch, which Outlook's CSP would block, and not a
query string, which would reach a server log. The Outlook page's own script
(static/app.js) reads the fragment and POSTs it to /outlook/connect behind Access.

The refresh token is what matters: the sidecar redeems it for a Graph token, so
the account entry is found by its contents (MSAL keys it <home>-<env>-<tenant>,
with no "account" in the key), tied to the refresh token's own account, with the
id token's claims as a fallback.

This is best-effort by nature: it depends on how the Outlook web app stores its
session, which Microsoft can change. It is plain, readable JavaScript so the person
can see exactly what it does before adding it to their bookmarks bar; the readable
source is shown on the page beside the draggable link.

`READABLE` is the source; `href(origin)` is the `javascript:` URL for the link.
"""

from __future__ import annotations

# The readable source. `__ORIGIN__` is replaced with the stack's lollo origin.
READABLE = r"""
(function () {
  var ORIGIN = "__ORIGIN__";
  var all = [];
  for (var i = 0; i < localStorage.length; i++) {
    var k = localStorage.key(i);
    try {
      var v = JSON.parse(localStorage.getItem(k));
      if (v && typeof v === "object") all.push({ k: k.toLowerCase(), v: v });
    } catch (e) {}
  }
  function newest(kind, home) {
    var best = null;
    all.forEach(function (e) {
      if (!e.v.secret || e.k.indexOf(kind) === -1) return;
      if (home && e.v.homeAccountId !== home) return;
      if (!best || Number(e.v.expiresOn || 0) > Number(best.expiresOn || 0)) best = e.v;
    });
    return best;
  }
  function addressFor(home) {
    var found = "";
    all.forEach(function (e) {
      var name = String(e.v.username || "");
      if (!found && e.v.homeAccountId === home && name.indexOf("@") !== -1) found = name;
    });
    if (found) return found;
    var id = newest("idtoken", home);
    if (id && id.secret) {
      try {
        var b = id.secret.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
        while (b.length % 4) b += "=";
        var claims = JSON.parse(decodeURIComponent(escape(atob(b))));
        return String(claims.preferred_username || claims.upn || claims.email || "");
      } catch (e) {}
    }
    return "";
  }
  var rt = newest("refreshtoken", "");
  if (!rt || !rt.homeAccountId) {
    alert("Could not find your Outlook sign-in. Open https://outlook.cloud.microsoft/mail/, wait for your mail to load, then run this again.");
    return;
  }
  var home = rt.homeAccountId;
  // The client id must be the refresh token's own: a non-family token will not
  // redeem under another app's id. The access token is only carried along, so
  // take it from the same app, or leave it out.
  var clientId = rt.clientId || "";
  var at = null;
  all.forEach(function (e) {
    if (!e.v.secret || e.k.indexOf("accesstoken") === -1) return;
    if (e.v.homeAccountId !== home) return;
    if (clientId && e.v.clientId !== clientId) return;
    if (!at || Number(e.v.expiresOn || 0) > Number(at.expiresOn || 0)) at = e.v;
  });
  if (!clientId) clientId = (at && at.clientId) || "";
  var user = addressFor(home).toLowerCase();
  if (user.indexOf("@") === -1) {
    alert("Found your Outlook sign-in, but not which account it belongs to. Reload Outlook, wait for your mail to load, then run this again.");
    return;
  }
  if (!clientId) {
    alert("Found your Outlook sign-in, but not its application id. Reload Outlook, wait for your mail to load, then run this again.");
    return;
  }
  // The home tenant is the second part of the account id (as MSAL keys it).
  var tenant = (home.indexOf(".") !== -1 && home.split(".")[1]) || (at && at.realm) || "organizations";
  var payload = {
    accessToken: at ? at.secret : "",
    refreshToken: rt.secret,
    expiresOn: at ? Number(at.expiresOn || 0) : 0,
    account: user,
    clientId: clientId,
    tokenEndpoint: "https://login.microsoftonline.com/" + tenant + "/oauth2/v2.0/token",
    scopes: ((at && at.target) || "").split(" ").filter(Boolean)
  };
  var frag = encodeURIComponent(btoa(unescape(encodeURIComponent(JSON.stringify(payload)))));
  window.open(ORIGIN + "/outlook/#connect=" + frag, "_blank");
})();
"""


def readable(origin: str) -> str:
    """The readable source with the origin filled in (shown on the page)."""
    return READABLE.replace("__ORIGIN__", origin).strip()


def href(origin: str) -> str:
    """The `javascript:` URL for the draggable link: the source on one line."""
    source = readable(origin)
    # One line, so it survives being dragged to the bookmarks bar.
    one_line = " ".join(line.strip() for line in source.splitlines() if line.strip())
    return "javascript:" + one_line
