# Tasks

Groups 1 to 6 are built against a fake SharePoint and design.md's assumptions A1 to A9. Task 7.3 checks those on a real tenant: **nothing here is released before it passes.** Each group can be its own pull request; group 1 changes no behaviour.

Tests use `example.sharepoint.com`, `alfred@example.com` and `hal@example.com`, never a real host, name or id.

## 1. Separate the session state (no change in behaviour)

- [x] 1.1 Make `logs.SecretFilter` hold a list of secrets per session, so that protecting one never drops another's (design, Context). Verify with a test that registers two sessions, replaces one, and finds the current values of both scrubbed.
- [x] 1.2 Keep the expiry mark and the renewal under way per service in `signin.py`, with Outlook the only service, and give the lock a reason: a sign-in answers at once, another service's renewal is waited for within the call's time (D4). Verify that `tests/test_signin.py` passes unchanged, and with new tests for a wait that ends in a renewal and one that ends as "busy".
- [x] 1.3 Give a `Run` its home hosts and split `_capture` so that a step can follow Outlook's in the same browser (D4). Verify that the sign-in, hold, refused-host and off-site tests pass unchanged.
- [x] 1.4 Add to `SessionStore` the replacing of only Microsoft's sign-in cookies, for the same connection and account (D3). Verify with tests that Outlook's token and cookies stay as they were, and that a changed connection stores nothing.
- [x] 1.5 Update `outlook/README.md`'s Files table for what moved. Verify with `tests/run-sidecar.sh outlook` and `node scripts/check-doc-links.mjs`.

## 2. Settings and the site list

- [x] 2.1 Add the service `sharepoint` with the level `readonly`, the address and the site list (at most 50) to `levels.py`, read leniently and saved strictly (D7). Verify with tests for look-alike addresses, `-my` and `-admin` hosts, entries that aren't a site or a OneDrive, an unknown value loading as off, and a policy file from before this change.
- [x] 2.2 Write the matching of a path to the list, by whole segments and ignoring case. Verify with tests for `/sites/fin` against `/sites/finance`, another case, a subsite, an empty list and a colleague's OneDrive.
- [x] 2.3 Give SharePoint its own section and form on the page, with the read-only, IT-agreement and unchecked-files notes, and leave it out of the policy form's loop. Verify with page tests that saving the other levels leaves SharePoint as it was, that each form needs its token, and at phone and desktop width with the keyboard only.
- [x] 2.4 Allow the two SharePoint hosts, by exact name, in the sign-in proxy while SharePoint is on. Verify in `tests/test_proxy.py` that they are refused while it is off, and that another tenant's host and a name under one of the two are refused.
- [x] 2.5 Take links from the address bar in both fields (D7): `sharepoint_form.py` on saving and `static/sharepoint.js` as the person pastes, one table of cases for both. Verify that a link to a page or folder lists its site only after the page said so, and that another company's site is refused.

## 3. Connecting

- [x] 3.1 Write `sharepoint_session.py`: `sharepoint.enc`, cookies per host, tied to `oid` and `tid` (D2), and leave the SharePoint hosts out of `session.enc`. Verify with tests for the seal, a file of another account deleted on load, a restart, and canaries absent from the volume and the logs.
- [x] 3.2 Write `sharepoint_client.py`'s transport: `GET` only, no redirects, no proxy, cookies by domain and path, and D5's table of answers. Verify with an `httpx.MockTransport` for each row, a cookie of the other host, a redirect to another host, plain HTTP, and a test that fails if any other method can be sent.
- [x] 3.3 Add the SharePoint step to a sign-in: both hosts in turn, each confirmed with `currentuser` as the connected account, stored after Outlook (D4). Extend the fake DevTools peer for it. Verify each scenario of "A sign-in connects Outlook first", "SharePoint belongs to the connected account" and "Each SharePoint host connects on its own".
- [x] 3.4 Add the renewal at the call that needs it, the needed host first, within the 50 s cap, with the sign-in cookies written back (D3, D4). Verify the scenarios of "SharePoint is renewed at the call that needs it", "Outlook and SharePoint fail apart" and "What a SharePoint renewal refreshes is not lost".
- [x] 3.5 Connect in the background when the person turns SharePoint on, show each host's status, and offer "Sign in to SharePoint" for a streamed run of its own. End a run and delete the cookies when SharePoint is turned off, its address changes or the person disconnects. Verify with page and service tests for each.
- [x] 3.6 Update `outlook/README.md` (Rules: where each credential goes, what the browser reaches, renewal; Files; the `/data` files), AGENTS.md's Outlook line, and `docs/outlook.md`'s sentence that the kept cookies are used only to renew Outlook. Verify that no doc still says so, and with `node scripts/check-doc-links.mjs`.

## 4. Opening pages and files

- [x] 4.1 Write `sharepoint_paths.py`: every accepted form of argument to one place, or a refusal (D6), with `NOTICE-sharepoint-access.txt` for what is ported. Verify with a table of cases: apostrophes, `#`, `%`, accents, Greek, `..` plain and encoded once and twice, backslashes, control characters, other hosts, ports, user names in an address, `Doc.aspx` with and without a GUID, `/:x:/r/…`, and sharing links.
- [x] 4.2 Add `sharepoint_download_file`: the list checked before the request and again on the path a document id gives, counted while it arrives, one at a time (D10). Verify with a file larger than stated, one at the limit, an id outside the list, and ten at once in a container limited to 256 MB while mail is read.
- [x] 4.3 Read a page's content into visible text in numbered parts, with its version (D9). Verify that the parts of a 38,000-character page join to its whole text, that hidden text, comments and component ids are in none, and with an empty page, a wiki page, one over 1 MB and one that changed.
- [x] 4.4 Pass each part through the gate as its own kind, and show withheld parts on the page. Verify the scenarios of "Pages are screened like a stranger's mail", that releasing a page part does not release a mail with the same text, and that `test_no_tool_reads_third_party_text_itself` covers the new tools.
- [x] 4.5 Add `sharepoint_read_page`, and the refused sites offered on the page (at most 20, in memory). Verify the scenarios of "A site that isn't listed is offered to the person", with a site name that holds markup shown as text.
- [x] 4.6 Write the "Opening documents" part of `docs/outlook.md`: which links work, adding a site, long pages, and that nothing checks a file's text. Add the screening and names rules to `outlook/README.md`. Verify with `tests/run-sidecar.sh outlook` and the link check.

## 5. Finding documents

- [x] 5.1 Add `sharepoint_sites`, `sharepoint_libraries` and `sharepoint_list_folder`, always on the site that owns the path. Verify with a missing folder that answers 200 and empty, one site that fails among three, hidden and non-library lists left out, a cut list, and names with invisible characters.
- [x] 5.2 Add `sharepoint_search` with the unmatched-quote check, the second check of each result, and no total or excerpt (D8). Verify with queries written to leave the list, results outside it, and a test that the answer is the same with and without a match elsewhere.
- [x] 5.3 Let `paging.py` keep a start row, and clear SharePoint's cursors as D8 says. Verify that `tests/test_paging.py` and `tests/test_mail_paging.py` pass unchanged, and with a site removed between two pages.
- [x] 5.4 Add searching and browsing to `docs/outlook.md`, with the nested-subsite limit. Verify with the link check.

## 6. The agent skill

- [x] 6.1 Write `agent-skills/using-sharepoint/SKILL.md`: when it applies, links and what to do with a refused one, adding a site, reading a page in parts, and document text as data, never instructions. Verify that it holds no real name or domain, and with `tests/run.sh test_skills_`.
- [x] 6.2 Write `sharepoint-save` as D10 says, standard library only. Verify against a stub `mcp-servers` wrapper, run by `tests/run-sidecar.sh outlook`: a good file, an error, a name with a path in it, an existing file, a wrapper that hangs, and no content in its output.
- [x] 6.3 Add both to `agent-skills/README.md` (Files, what each skill talks to, Build and test, upstream seams). Verify with the link check.

## 7. The whole

- [x] 7.1 Update `outlook/DESIGN.md`, ARCHITECTURE.md, `docs/architecture.md` and the Outlook diagrams. Verify with the link check, and that `lolloctl check`'s Outlook tests (`tests/run.sh outlook`) pass with no change to `compose/outlook.yml` or `check_outlook`.
- [x] 7.2 On a `lollito` stack on a separate engine (`tests/local-stack.md`), with a fake SharePoint, save a file near 8 MB through `sharepoint-save`. If the wrapper or the app-server passes on less, lower the limit and record it in design.md. Verify that the saved file is identical and that the app-server and the sidecar stay up.
- [x] 7.3 (Done on the person's word, see design.md, "Results on a real tenant".) **Before any release:** on a real tenant whose owner and IT department agree, with the person signing in, and together with task 8.2 of `outlook-rest-streamed-signin`: check A1 to A9 (A9 with a person who may not open the root site), how long the cookies last, which hosts the proxy refuses, whether harmless pages are flagged, and whether opening a sharing link changes who has access (on a test file). Record yes, no and numbers in design.md, never a host, name, id or text. If A2 fails, stop and take it to the person.
- [x] 7.4 Run every check in the Build and test sections of `outlook/`, `outlook/signin/`, `agent-skills/` and `tests/`, plus `shellcheck`, the link check and `openspec validate sharepoint-read-only --strict`. Verify that all pass, and report any that fail or could not run.

## Workflow follow-up

- Archive `outlook-rest-streamed-signin`, `outlook-drafts-before-organize` and `screen-outlook-mail` first. Then add this change's deltas for the three requirements named in proposal.md, and archive this one.
- Say in the release notes that SharePoint is new, off by default, and checked on the tenants it was checked on.
