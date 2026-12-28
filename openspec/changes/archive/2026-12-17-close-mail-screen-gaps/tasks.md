# Tasks

## 1. Hiding read as a browser reads it

- [x] 1.1 Add failing tests in `mail-screen/tests/test_hiding.py` for each reproduced technique (design D4, D5), then read the CSS and the end tags as D4 and D5 say. Verify that each new case fails before and passes after, that the existing hiding and ordinary-markup tests still pass, and that reading a body of unclosed `<style>` tags, CSS comments or braces takes time in proportion to its length, up to 64 Ki characters.
- [x] 1.2 Compare every case of 1.1 with a real browser once: its text must be invisible in Chrome where the tests say hidden, and visible where they say shown. Record the result in this change.

## 2. Everything an agent could read reaches the judge

- [x] 2.1 Add failing tests, then give the judge the text of D1 (head, title, Outlook-only comments, `<?...>`, DOCTYPE, CDATA). Verify each scenario of "The judge is given what an agent could read", and that a newsletter with a title, a standard DOCTYPE, Outlook's namespace line and Outlook-only buttons gives no code.
- [x] 2.2 Add failing tests, then send the plain body as D2 says and drop the `mismatch` argument. Verify with the HTML showing nothing, a cut email, a description that repeats the plain body, and a plain body that only repeats the HTML, which is not sent.
- [x] 2.3 Add failing tests, then shorten a block as D3 says and explain the mark in `policy.md`. Update `prompts.json`, and verify that only the cases this change means to alter differ.

## 3. Docs and measurement

- [x] 3.1 Update `mail-screen/README.md`, `lollo-common/README.md` and the docstrings of `mailtext.py` and `checks.py`. Verify that `node scripts/check-doc-links.mjs` passes.
- [x] 3.2 Run the evaluation again on the public sets with the model of `screen-mail-for-injection`'s task 4.3. Record the shares next to the earlier ones in `design.md` (numbers only, no email text).
- [x] 3.3 Run the eight suites of `lollo-common/README.md`'s "Build and test", `tests/run.sh`, the doc link check and `openspec validate close-mail-screen-gaps --strict`. Verify that all pass.

## 4. The rest of the second review's findings

- [x] 4.1 Add failing tests, then decide hiding as D4 says, and read the ways to hide that were missing (default colours, offsets and margins in short, translucent colours, `currentcolor`, newer units, elements browsers show nothing of). Verify every case against Chrome, random documents for differences, ordinary newsletter templates for text wrongly hidden, and that no odd input is slow.
- [x] 4.2 Add failing tests, then give the judge form fields as shown text, and the text in the email's code in a block of its own (D1). Verify that ordinary style comments and JSON-LD give no code, and that hidden text keeps its room.
- [x] 4.3 Run the evaluation again, since the policy text changed, and record it in `design.md`. Run the checks of 3.3 again.

## Workflow follow-up

- Archive `screen-mail-for-injection` first, then this change.
