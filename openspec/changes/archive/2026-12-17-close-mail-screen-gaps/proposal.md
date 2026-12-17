# Proposal

## Why

A review of the mail screen found ways to get an instruction past it. In some, the judge is never given text that an agent reading the email would get, so the verdict can be `clean`. In others, text the person cannot see passes for visible: `hidden_text` does not fire, the email is less likely to reach `high`, and a caller that gives agents the shown text (`shown_blocks`, meant for the Outlook sidecar) would hand it on. Each was reproduced. This change follows `screen-mail-for-injection`, on the same branch, and comes before any caller uses `shown_blocks`.

## What Changes

- **The judge is given the text it missed:**
  - text under a misplaced or unclosed `<head>`, which a reader sees;
  - the text of form fields, which a reader sees;
  - the page's title, the text of Outlook-only comments, and `<?...>`, DOCTYPE and CDATA text, which a reader does not see;
  - the text in the email's code: scripts, comments in styles and form values no one is shown;
  - the plain body whenever it says something the HTML does not show, also when the HTML shows nothing, the email was cut or an image's description repeats it.
- **A long block keeps its start and its end.** Today only its first 12,000 characters reach the judge, so padding pushes an instruction out. The policy explains the cut.
- **What hides a text by itself wins** over any other declaration, so a later, wrong or overridden value can't make the reader take hidden text for visible. Some text a browser shows then counts as hidden.
- **More ways to hide are read:** black on black, translucent colours, relative offsets and margins, clipping, newer units, rules for a tag, and elements browsers show nothing of.
- **Tags are read as a browser reads them:** end tags that close nothing, repeated attributes, misnested formatting.
- **The stylesheet search is linear.** A hostile body could take more than a second.
- **No change** to the levels, the code set, the limits' values, `/screen/v1/` or what Gmail triggers does.

## Capabilities

### New Capabilities

None.

### Modified Capabilities
- `mail-screen/verdicts`: adds what the judge must be given, how a long text is shortened, and how hiding is decided.

## Impact

- **Code:** `lollo-common/src/lollo_common/mailtext.py`; `checks.py`, `judge.py`, `screen.py` and `policy.md` in `mail-screen/`; their tests, and `tests/prompts.json`, which changes on purpose.
- **Verdicts change:** more hidden text is found, and the judge reads more. The evaluation is run again and recorded.
- **Cost:** some emails give the judge a longer prompt, within the same limits.
- **Operations:** `lollo-common` changes, so every lollo image is rebuilt, as in `screen-mail-for-injection`, in the same release.
- **Docs:** `mail-screen/README.md`, `lollo-common/README.md`.
- **Out of scope:** Outlook; hiding that needs a full CSS engine (selectors beyond a tag, a class or an id, `@media`, `var()`); text inside images; mail past the 64 Ki characters a body may have.
