# Design

## Context

See proposal.md for the motivation. What shapes the approach:

- `lollo-outlook` keeps one session, `/data/session.enc`: Outlook's bearer token, Outlook's cookies and Microsoft's sign-in cookies. Those sign-in cookies can sign in to SharePoint too, as `docs/outlook.md` already says.
- The code assumes one session in five places:

| Where (`outlook/src/lollo_outlook/`) | What it assumes |
|---|---|
| `signin.py`, `Signin.expired`, `_renewal` | One expiry state and one renewal, by connection number |
| `signin.py`, `_renew` | A held lock means the person is signing in |
| `signin.py`, `_capture`, `Run.off_site`, `OUTLOOK_HOSTS` | The run ends at the first Outlook token; any host that isn't Outlook's or Microsoft's sign-in is a company's sign-in site |
| `tokens.py`, `apply_renewal` | A renewal replaces every cookie |
| `logs.py`, `SecretFilter.protect` | One list of secrets, replaced each time |

- [`sharepoint-access`](https://github.com/weirdapps/sharepoint-access) at `09ee317` (MIT) reports, for **one tenant**: no SharePoint bearer token, `FedAuth` and `rtFa` cookies as the credential, `/_api/web` and `/_api/search` answering, `/_api/v2.0` refused with 403, and use from a server.
- The container has 256 MB, and Lettuce's MCP bridge gives a tool call 120 s.

### Assumptions, not yet checked on a real tenant

The person chose to build before probing. Each row is one place in the code, so a wrong one is a local change, except the second.

| # | Assumption | If it is wrong |
|---|---|---|
| A1 | The kept sign-in opens SharePoint without another form, or with one the person can complete in the stream | The person signs in to SharePoint in the stream each time |
| A2 | SharePoint's cookies work from `httpx`, outside the browser | There is no API access: stop, and take it to the person |
| A3 | Each host needs its own cookies. `sharepoint-access` found one session enough, but it sends one cookie header to both hosts; [Microsoft](https://learn.microsoft.com/en-us/sharepoint/authentication) describes `FedAuth` as for each top-level site, OneDrive included | Nothing: opening both hosts still works |
| A4 | An expired session renews without the person, for both hosts within 35 s | Renew only the host the call needs |
| A5 | An expired session answers 401 or a redirect to Microsoft's sign-in; a 403 is a missing permission | Adjust D5's table |
| A6 | Signing in needs no host beyond the fixed list and the two SharePoint hosts | Add the refused ones the sign-in needs |
| A7 | Outlook still renews after a SharePoint renewal, with the cookies D3 keeps | Drop the write-back in D3 |

The Outlook sign-in itself has an open check on a real tenant (`outlook-rest-streamed-signin`, task 8.2). It and this one should be done together.

## Goals / Non-Goals

**Goals:**
- SharePoint can break, expire or be refused without touching mail.
- One place each for the site list, for paths and for the HTTP client, so that every tool passes the same checks.
- No re-sign-in at the upgrade: `session.enc` keeps its format.

**Non-Goals:**
- A general "any Microsoft service" framework. The state is made per service because two exist; a third can build on it.
- Sharing links, library view links (`AllItems.aspx?id=…`), and the root site.
- Changing `lollo-common` or the mail screen.

## Decisions

### D1. The same sidecar, with a session per service
A second sidecar would need its own copy of the Microsoft cookies, sign-in browser, proxy and secret: more to protect, without limiting what a stolen credential could reach. The cost is a shared process, so the state, the client and the memory use are kept apart (D3, D4, D9).

```
            Microsoft sign-in cookies
              (session.enc, shared)
                |                |
                v                v
        Outlook token      SharePoint cookies
        + its cookies      per host
        (session.enc)      (sharepoint.enc)
        own expiry state   own expiry state
```

### D2. `sharepoint.enc`, tied to the account
A new store holds each host's cookies and the `oid` and `tid` of the mailbox it belongs to, sealed with the same key and salt as `session.enc`. The connection number is in memory only, so the account is what ties the two after a restart: a file of another account is deleted on load. Signing in again as the same account keeps the SharePoint session until the new one replaces it.

`kept_cookie` leaves out the two SharePoint hosts, so their cookies never land in `session.enc`, even if the person had allowed those hosts by hand.

*Alternative:* one file for both. Every SharePoint renewal would then rewrite the mail credential, and the format change would sign everyone out.

### D3. Who keeps refreshed sign-in cookies
A SharePoint run sets only the Microsoft sign-in cookies in the browser, not SharePoint's old ones, so a `FedAuth` seen afterwards is a new one. When it ends well, `SessionStore` replaces only the cookies of Microsoft's sign-in hosts in `session.enc`, under the same checks as `apply_renewal`: the connection is still the one the run started from, and SharePoint answered as this account. Outlook's token and cookies are not touched.

*Alternative:* throw them away. Simpler, but if Microsoft replaces a sign-in cookie on use, the kept one would go stale.

### D4. The sign-in runs for a service
`Signin` keeps, per service, the expiry mark and the renewal under way. The lock stays single, since the supervisor runs one Chromium.

- **A held lock** now has a reason. A sign-in answers at once, as today. Another service's renewal is waited for within `RENEW_TOTAL_SECONDS`, the wait counted in `renewal_seconds`, then answered as "busy". Outlook's rule that a token with 30 s left is still used stays.
- **A run has home hosts:** Outlook's, or the SharePoint host being opened. `off_site` compares with those.
- **The SharePoint step** opens `https://<host>/_layouts/15/sharepoint.aspx` on the SharePoint host, waits until the page is back on that host and `FedAuth` is set for it, then does the same on the OneDrive host. In a renewal the host the call needs goes first. Each host is stored only once `/_api/web/currentuser` answers over `httpx` as the connected account.
- **In a sign-in** the step follows `on_connected`, inside the same 10 minutes. A sign-in form is held as today; Cancel ends only this step.
- **Turning SharePoint on** starts a renewal-like run in the background; the page shows "connecting", then the result or "Sign in to SharePoint", which starts a streamed run for SharePoint alone.

The account check compares the address in SharePoint's login name (`i:0#.f|membership|<address>`) with the mailbox's. A tenant where they differ is refused, not guessed at.

### D5. The client
`sharepoint_client.py` has one private method that sends, and it sends `GET`. Cookie-authenticated writes also need a request digest, which only a `POST` gives, so `GET` alone is a real limit. It uses `trust_env=False` and `follow_redirects=False`, and builds each request's `Cookie` header from the cookies whose domain and path cover the address.

| Answer | Meaning |
|---|---|
| 401, or a redirect to a Microsoft sign-in host or to the host's own sign-in page | Expired: renew once, repeat once |
| Any other redirect | Error, not followed |
| 403 | Ask `currentuser` once: refused too means expired, else "the person has no access" |
| 404, or `Exists: false` | Not found |
| 429, 503 | Error with `Retry-After`; no repeat |

Only classic REST is used (`/_api/web`, `/_api/search/query`), always on the site that owns the path: the root site answers 200 with an empty list for a folder it doesn't own.

### D6. One module turns what an agent gives into a place
`sharepoint_paths.py` maps every argument to `(host, site, path)` or `(host, site, document id)`, or refuses it. No tool builds an address itself.

- **Server-relative path:** taken literally, never percent-decoded. `/personal/…` is the OneDrive host, `/sites/…` and `/teams/…` the SharePoint host.
- **Full address:** HTTPS, one of the two hosts, no port or user. The path is decoded once, then treated as a server-relative path.
- **`/:x:/r/…`:** the prefix is dropped and the rest read as a full address, a `Doc.aspx` included.
- **`…/_layouts/15/Doc.aspx?sourcedoc={GUID}`:** the site is what precedes `/_layouts/`. The id must be a GUID; no other parameter is read. `GetFileById` gives the path, which is checked again before `$value`.
- **Sharing links:** refused. Opening one probably adds the person to those with access (not checked), so a `GET` would not be read-only.

Into the API, a path is escaped for OData (quotes doubled), then percent-encoded, in that order, and always with the `…ByServerRelativePath(decodedUrl=…)` form, which handles `#` and `%`.

The site is the first two segments. A file in a subsite may need the subsite's own address: a page's is taken from what precedes `/SitePages/`; other files answer "not found", which the docs say.

### D7. The site list is policy
`levels.py` gains the service `sharepoint` with one level, and `Policy` gains the address and the sites (at most 50, which also keeps a search address short). Matching compares whole segments, ignoring case.

The page's policy form sends every service, and a missing one means off. SharePoint therefore gets its own form and route, and the policy form's loop leaves it out.

The form takes links from the address bar, since that is what people copy: `sharepoint_form.py` reads them into an address and sites, and `static/sharepoint.js` does the same as the person pastes. The policy itself stays strict. A link to a page or folder stands for its whole site, which the person is told before it is saved.

Refused sites are kept in memory, at most 20, as refused sign-in hosts are, and shown as "an agent asked for". Anyone who mails a link can make one appear, so the page shows only the site's path and adds nothing by itself.

*Alternative:* everything the person can open. Easier to set up, but people often have access to far more than they know.

### D8. Search can't be talked out of the list
The query sent is `(<query>) AND (Path:"…" OR Path:"…")`. A query whose quotes or parentheses don't match is refused first, since an unmatched `)` would end the group. Results are checked against the list again. `more` counts only results that passed: an empty page with "more" would tell an agent that something matched elsewhere.

`paging.py` keeps a start row in place of a link; the rest of its rules hold. Saving the policy, changing the address, turning SharePoint off and connecting clear its cursors.

### D9. Pages in parts, from their visible text
A page's `CanvasContent1` (or `WikiField`) is read whole, up to 1 MB. `lollo_common.mailtext.analyse` gives its visible text without the judge's cut, SharePoint's component ids having been removed first. That text is split at paragraph ends into parts of at most 12,000 characters, the most the judge reads, and each part becomes a plain-text `ScreenRequest`. So the judge reads exactly what the agent gets.

- 1 MB of HTML takes about 0.2 s to read, so it runs in a thread, as mail does. At most 20 parts; past that the answer says the end is missing.
- The answer carries a short version (a hash of the page's text). An agent that passes it with the next part number is told when the page changed.
- The screen no longer sees text the page hides, so hiding is not a reason to flag. The agent never gets that text either. In return, SharePoint's own markup can't cause false flags.
- `content_key` includes that it is a page, so releasing one never releases a mail. The withheld list shows "SharePoint page", its path, title and date. The daily limit is shared with mail.

*Alternative:* one shortened answer, as for mail. In a trial with made-up HTML, 38,000 characters came back as 12,000, without the middle: wrong for a policy page.

### D10. Files: one at a time, saved by a helper
A file is streamed and counted, and stopped above 8 MB. One download runs at a time: each needs its bytes, their base64 and the JSON at once, and ten together would pass the container's 256 MB and take mail down with it.

8 MB is about 11 million base64 characters, which no agent should print. `agent-skills/using-sharepoint/` has a helper, `sharepoint-save`, built like `browser-screenshot`: it calls the tool through the `mcp-servers` wrapper, reads the result from stdout, writes to `sharepoint-files/` in the workspace under a cleaned name, and prints only the path. How large a result the wrapper and the app-server pass on is checked on the test stack; if it is less than 8 MB, the limit goes down to what works.

*Alternative:* a mount shared with the app-server. That would give agents a way into the sidecar's files.

### D11. Names are not screened
Names go through `one_line` with the untrusted-content note, and not to the model: a folder can hold hundreds, which would use up the daily limit meant for mail. `outlook/README.md`'s rule that attachment names pass the gate gets a written exception for SharePoint. Paths are returned as SharePoint gave them, so that they still open the file.

### D12. What comes from `sharepoint-access`
The path escaping, the choice of API forms and the sign-in address are ported, with `NOTICE-sharepoint-access.txt`. Not ported: following redirects, sending one cookie header to both hosts, and every write.

## Risks / Trade-offs

- [An assumption is wrong and the work is wasted] → A2 is the only one that ends the feature. The session split (tasks 1) is useful regardless; the rest is not released before the real-tenant check.
- [Tests against a fake SharePoint prove only that the code matches the assumptions] → The docs and the release notes don't claim it works on a real tenant until the check is done.
- [It bypasses the tenant's app consent] → Off by default; the guide says to get the IT department's agreement.
- [Instructions inside a document reach an agent] → Files are marked `unscreened`, and the guide says so. Closing the gap needs a parser in a container without the credential, a later change.
- [An attack in a part of a page the agent hasn't read is not known when it reads another] → Accepted: a part is judged before it is delivered.
- [Many mails link to `/s/` and `/g/` links, which are refused] → The message says what to do. Checked on the real tenant, for a later change.
- [The SharePoint step makes a sign-in longer] → Outlook is stored first, and Cancel keeps it.
- [A person lists their whole intranet] → The list needs each site by name, at most 50, with no wildcard.

## Migration Plan

1. The upgrade changes nothing visible: SharePoint is off, `session.enc` is read as before.
2. The skill arrives with the next `lolloctl skills all`, which `apply` and `self-upgrade` run.
3. Rollback: the earlier image ignores `sharepoint.enc` and the new keys of `policy.json`, and drops the keys on its next save. The sealed file stays on the volume until the person disconnects after upgrading again, or the stack is removed.

## Results on a real tenant

On 2026-12-30 the person said that the check of task 7.3 is done. The answers to A1 to A9, how long the cookies last, which hosts the proxy refused, whether harmless pages were flagged, and whether opening a sharing link changes who has access were not given, so none is recorded here. The log shows no failed SharePoint request, but a request that works isn't logged, so it proves nothing either way.

## Open Questions

- Whether sharing links can be opened without changing access. Asked in the real-tenant check; the answer starts another change.
- How long SharePoint's cookies last in practice. It changes how often a renewal runs, not how.

## Decisions during implementation

Made while building, each with its reason. None changes a requirement.

**Limits measured on the `lollito` test stack** (task 7.2, a fake SharePoint, letta-code 0.34.70)
- Files of 1, 4 and 8 MB went through `sharepoint-save` byte for byte, the largest in under a second; the sidecar peaked at 101 MB and neither container restarted. The 8 MB limit stays.
- **Deviation from the 120 s in Context.** `letta mcp call`, the skill's way in, gives up after 60 s, and no option changes it. A SharePoint tool therefore answers within 55 s, so that the agent gets a reason instead of a bare time-out. A renewal the call started goes on, for the next call. The helper's own limit is 90 s.
- Ten downloads of 8 MB at once while mail is read peaked at about 160 MB of the 256 MB. With the one-at-a-time rule taken out, the service was killed.

**Sign-in and session**
- `sharepoint.enc` is sealed with a label of its own, so neither file can be read as the other. Every cookie of `sharepoint.com`, not only of the two hosts, stays out of `session.enc`.
- No name under `sharepoint.com` can be allowed by hand as a sign-in host any more, and one allowed earlier is ignored: the two hosts come from the address alone.
- In a sign-in, SharePoint's cookies are stored only when the step is over, so Cancel stores none, as the spec asks.
- In a renewal, a sign-in form on the host that the call did not need does not mark that host as expired: its kept session may still hold.
- When the wait for the other service took so much of the 50 s that the renewal could not finish, the answer is "busy", not that Microsoft refused.

**Tools**
- They are in a module of their own, `sharepoint_tools.py`, and SharePoint has a cursor store of its own, so that clearing its cursors never ends a mail list.
- A download's answer is one text part with JSON, without a second copy as structured content, and its turn ends when the answer was sent, not when the tool returned: the bytes are in memory until then.
- A withheld page part's answer also gives its number, how many there are and the version. Without them an agent whose first part is withheld could not reach the others. They are numbers and a hash, no words of the page.
- `version` is the first 12 characters of a hash of the page's visible text.
- A page's title and its content are asked for apart, `CanvasContent1` and then `WikiField`; a 400 means the page has no such field. An answer cut in the middle of its JSON is read as far as it goes, and says its end is missing. At most two pages are read at once.
- Search takes an optional `site`. When the listed sites make the query longer than SharePoint's 4,096 characters, the agent is asked for one site instead of leaving sites out without a word. Curly quotes count as quotes. One call asks for at most 5 times 100 rows.
- Listings give at most 200 entries of a kind and say when they were cut.
- Compressed answers are not asked for and are refused, so that the size limit counts what arrives.
- With an empty site list, a refusal also names and offers the site that was asked for. A site whose name the list could not hold is not offered.

**After the code review**
- A part number past the end of a page still says that the page changed since the version the agent names: the page may have got shorter meanwhile, which the spec's "next part" covers.
- An Outlook renewal ends a sign-in that is at SharePoint's step and that nobody has had open for 30 s. Chosen over a shorter time limit for that step, which would cut off a slow second factor and still stop mail for minutes.
- The client remembers, in memory, which lower site a library was listed from, and asks that site for the paths in it. It only decides which site is asked; the person's list is checked as before. Chosen over refusing lower sites in `sharepoint_libraries`, which the list covers. After a restart, or for a path from a search, the lower site's libraries have to be listed first.
- A host that comes back as `<host>.mcas.ms` ends that host's step at once with the reason. Such tenants stay out of scope.
- The stream tells the page when SharePoint's step starts, so that its text changes without a reload.

- When the root site answers 403 to `currentuser`, up to 10 of the person's listed sites on that host are asked, in order, until one answers. The account it names must still be the connected one. Without this, a person who may not open the root site could not connect. With an empty list only the root site is asked, and the page says to list a site first.

**Two more assumptions for task 7.3**

| # | Assumption | If it is wrong |
|---|---|---|
| A8 | A search result's `Path` is not percent-encoded | Decode it once in `sharepoint_client.py`; until then a result with `%` or an accent in its name may answer "not found" |
| A9 | For a person who may not open the root site, `currentuser` answers 403 there and 200 on a site they can open | Adjust D5's table and `_login_name` in `sharepoint_client.py` to what it answers |

**Lists are filled up to 27,000 characters** (added when this branch was merged with `outlook-mail-cursor-paging`). Lettuce passes on only the first 30,000 characters of a tool's answer. A search goes on with its cursor; a folder or a list of libraries has none, and says `cut`, as it does past 200 entries. `tests/test_answer_size.py` measures both.

**Checks**
- The page was looked at in Chromium at 375 and 1280 pixels wide and used with the keyboard alone.
- `outlook-flow` and `outlook-architecture` cited source files that did not exist at their pinned revision, from before this change. Both are pinned to this branch's starting commit now, with the cited lines corrected.
