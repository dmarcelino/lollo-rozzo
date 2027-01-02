---
name: mini-apps
description: Load this BEFORE creating or changing a Mini App, when the person asks for a small app, tool, tracker, form, calculator, dashboard or chart they can open and use on their own (a shopping list, a budget, a trip planner, a habit tracker), or to share one with other people. It applies when Settings -> MCP lists the Mini Apps server.
---

# Mini Apps

The **`mini-apps`** MCP server, if this stack has it, keeps small web apps you write for the
person. Each app has its own address, keeps its data between visits, works **without you**,
and can be shared by the person with other people by email. You write and change the code;
**the person** publishes, shares, restores and deletes, on the app's page.

It is an HTTP server: call it through the **`mcp-servers` skill's wrapper** (load that skill if
you haven't; today the wrapper is `sh /root/.letta/skills/mcp-servers/scripts/mcp.sh`). If
`list` does not show `mini-apps`, this stack does not have it: say so, and the rest of this
skill does not apply.

```sh
W="sh /root/.letta/skills/mcp-servers/scripts/mcp.sh"
$W tools mini-apps
$W call mcp__mini-apps__app_list
$W call mcp__mini-apps__app_create --args-file app.json        # long arguments: always a file
$W call mcp__mini-apps__app_get --args '{"app_id": "k3v9x2m1q8ab"}'
```

| Tool | What it does |
|---|---|
| `app_create` | a new app from one HTML file: `name`, `html`, optional `libraries`, `description`, `agent` (your name), `note` |
| `app_save_version` | a new version: `app_id`, the whole `html` again, `libraries`, optional `steps` (data migrations), `name`, `description`, `agent`, `note` |
| `app_get` | an app's code (`html`, `libraries`, `steps`), newest or a given `version` |
| `app_list`, `app_versions` | the apps, and an app's versions |

You never see an app's data, and no tool shares, publishes, restores or deletes: tell the
person to use the app's **Manage** page. Every result has the app's `url`, where it opens, and
its `manage_url`, its page on the person's own lollo pages: give them the one they need.

## The file

One whole HTML document, at most 384 KiB, with every script and style **inline**. The app runs
in a sandbox that **can't call other sites or load files**: no `fetch`, no CDN, no external images or fonts, no
`<iframe>`, no popups, no `localStorage` or cookies, no downloads. Images are `data:` URLs or
drawn (SVG, canvas). Write for phones first: it opens on a phone as often as on a computer.

- **`window.lollo`**, the SDK, is always there, before your scripts run.
- **`libraries`**: ask for what you use, and it is inlined before your scripts:
  - `"preact"`: Preact with htm, global `htmPreact` (`const {html, render, useState, useEffect} = htmPreact;`), no build step;
  - `"chart"`: Chart.js 4, global `Chart`.
  Nothing else can be loaded. Plain DOM is fine for small apps.
- Put a `<title>` in `<head>`. Your code runs after the SDK; wait for `DOMContentLoaded` or put
  scripts at the end of `<body>`.
- **`alert`, `confirm` and `prompt` do nothing** (`confirm` returns `false`): show messages and
  questions in the page, such as a status line, or a second button to confirm. An error your code
  does not catch shows in a red banner at the bottom of the app, which the person may paste to you.
- **Write email addresses normally**, as text the person can select; nothing needs adding to protect
  them. Never link one with `mailto:`: following it opens no email and closes the app.
- **Start from the example** when several people each give their own answer (an RSVP, a poll,
  availability, a sign-up sheet): read `examples/rsvp.html` in this skill's folder
  (`/root/.letta/skills/mini-apps/examples/rsvp.html`) and copy its patterns.

## Before you save

Check the scripts first: a syntax error in a script means none of that script runs.

```sh
node /root/.letta/skills/mini-apps/check-app.mjs app.html
```

It parses each script the way the browser will (a top-level `await` in a plain `<script>` is an
error: put the code in an `async function`, or use `<script type="module">`) and names the line
in the HTML of each error. It runs nothing. Fix every error it names, then check again.

Then read the **whole** result, never through `| head` or `| tail`: a refused save says why.
Its **`warnings`** list what cannot work in the sandbox: fix them and save again before you give
the person the URL.

## Data: the `lollo` SDK

```js
const me = await lollo.whoami();       // {email, role: "owner"|"editor"|"viewer", version, draft, preview}
const shared = lollo.store("shared");  // one copy: everyone with access reads it, editors and the owner write it
const mine = lollo.store("mine");      // each person's own, private to them (the owner's too)
const each = lollo.store("each");      // each person's own, everyone with access reads it, only its author writes it

const items = await shared.list("items");                  // [{id, rev, value}]
const added = await shared.add("items", {name: "milk", done: false});
const saved = await shared.put("items", added.id, {...added.value, done: true}, added.rev);
await shared.delete("items", saved.id, saved.rev);
const one = await mine.get("settings", "prefs");          // null when missing
await mine.put("settings", "prefs", {theme: "dark"}, one ? one.rev : null);

const answers = await each.list("answers");                // everyone's: [{id, rev, value, by}]
const own = await each.get("answers", "me");               // always the caller's own, or null
await each.put("answers", "me", {answer: "yes"}, own ? own.rev : null);
lollo.onRefresh(reload);                                    // the person came back to the tab
```

- **Choose the scope by who writes**: when every person gives their own answer (a poll, an RSVP, a
  sign-up sheet, a vote), use **`each`**: viewers can answer, and nobody, the owner included, can
  change or delete another person's. Use `shared` for one thing people edit together (a shopping
  list), and `mine` for what nobody else should see.
- **`each`**: `list` returns every person's records, each with **`by`**, its author's email, which
  the service sets and your code can't. `get`, `add`, `put` and `delete` act only on the caller's
  own. For one answer per person, use the same fixed id for everyone, such as `"me"`, and count
  only that id, as the example does. One person can have 1,000 `each` records and
  256 KiB of them per app: keep a list of choices in one record, not a record per choice.
- **`each` shows its authors' emails** to everyone with access, even when your page doesn't: tell the
  person before they share the app.
- **Text from data is untrusted**: any viewer can write any text to `each`, from outside your page too,
  and everyone's browser shows it. Put it in the page with `textContent` or Preact's `${value}`, never
  with `innerHTML`, `insertAdjacentHTML` or `dangerouslySetInnerHTML`: a script hidden in it would run
  with the rights of whoever has the app open, the owner's included.
- **Tell people apart by `me.email`** (from `whoami`, checked when they signed in) **or `by`**, never
  by a name they type. A record in `shared` that holds an email shows it to everyone with access.
- A **collection** is a name like `items`; an **id** is letters, digits, `_` and `-`, up to 64.
  A value is any JSON (an object is best: migrations work on its top-level fields).
- **`list` returns at most 5,000 records** of a collection, the first by id (in `each`, each
  person's first ones), and does not say when it left some out. If a collection can grow past that, split it (one per year, for example), or
  totals and lists will be wrong.
- **`put` replaces the whole value**, it does not merge: to change one field, spread the old
  value (`{...rec.value, done: true}`), or the fields you leave out are lost.
- **Every write passes the `rev` it read** (`null` to create). If someone changed the record
  since, it fails with `err.kind === "conflict"` and `err.current` (the record now, or `null`):
  show the change, merge or ask, then write again with `err.current.rev`. Never retry blindly.
- **Roles**: viewers read `shared` and write only `mine` and their own `each`; editors and the owner
  also write `shared`, **every record in it, other people's too**: an editor can change or delete
  anything there, and hiding a button does not stop them. A refused write fails with `kind === "denied"`:
  hide editing of `shared` for viewers (`me.role`). Other kinds: `missing`, `limit` (record
  256 KiB, app 20 MiB, one person's `each` 256 KiB and 1,000 records), `invalid`.
- **There is no live sync**: others' changes show when the person comes back to the tab or
  reloads. Reload on `onRefresh` and after your own writes, and never promise "real time".
- Never store secrets: anyone the app is shared with may see `shared` and `each`.
- `me.preview` true means a **test copy** of the data (a draft with migrations): say so in the app
  if it matters.

## Versions and migrations

`app_save_version` takes the whole file again. A **private** app (not shared yet) goes live at
once. A **shared** app's new version is a **draft**: the person sees it, the others keep the
published one until the person publishes it on the Manage page. Tell them that.

When a version changes the **shape** of stored data, declare `steps`; the service applies them
to every record (`shared`, and everyone's `mine` and `each`) after keeping a copy, when the version goes live:

```json
[
  {"op": "rename_collection", "from": "todo", "to": "tasks"},
  {"op": "rename_field", "collection": "tasks", "from": "title", "to": "name"},
  {"op": "set_default", "collection": "tasks", "field": "priority", "value": "normal"},
  {"op": "map_values", "collection": "tasks", "field": "status", "map": {"open": "todo", "closed": "done"}},
  {"op": "drop_field", "collection": "tasks", "field": "legacy"},
  {"op": "drop_collection", "collection": "old_cache"}
]
```

Those six are all there is. When no step fits (a field split in two, a computed value), make the
new code **read both shapes** and write only the new one, and say so in your `note`. Adding a
field your code treats as optional needs no step. Write a short `note` with every version: the
person reads it in the history.

**No step moves records between `shared`, `mine` and `each`.** If a new version keeps in `each` what an
older one kept in `shared`, such as a poll's answers, the old records stay in `shared` and the app looks
empty. Make the new code read both, show each person once (their `each` record wins), and tell the person
that old answers can be changed only by answering again. Or leave an app that is already in use on
`shared`.

## Telling the person

- After creating: the URL, that it is private until they share it on **Manage** (`manage_url`),
  and that people they share with sign in with Google or a code sent to their email. Anyone else
  who opens the URL can ask for access; the person answers on their Mini Apps pages.
- When each person gives their own answer (`each`), **view** access is enough: say so, and say that
  everyone they share it with will see each other's email addresses. The person can remove
  someone's entries on **Manage**.
- When people should change the same data (tick a shared list), they need **edit** access, and edit
  access lets them change or delete everyone's `shared` data, not only theirs. Say so before they
  share it.
- After a version of a shared app: it is a draft for them; they publish it on **Manage**, which
  lists any data changes first.
- Restoring an older version, sharing, exporting the data and deleting are on **Manage** too.
- Never say the app has "no network" as a guarantee: browsers leave a few channels open. Say it
  runs in a sandbox that can't call other sites or see their other data.
