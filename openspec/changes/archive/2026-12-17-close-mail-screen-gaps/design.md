# Design

## Context

`lollo_common.mailtext` reads an email's text for the mail screen's checks and judge, and will for a caller that gives agents email text (`screen-mail-for-injection`, D4, D5, D16). It uses the standard library's HTML parser and a small reading of CSS. The review's findings are places where that reading and a browser's differ, or where text is dropped.

## Goals / Non-Goals

**Goals:** no text an agent could read from the body goes unseen by the judge without a mark; hidden text is found for every reproduced technique; the cost stays linear.

**Non-Goals:** a CSS engine. Detection stays detection: mail written to pass still passes.

## Decisions

### D1. Unshown text is split by how ordinary it is
Text a reader does not see goes to the judge as hidden text either way. For the fixed `hidden_text` check it is one of two kinds:
- **hidden:** styling and comments, as today, plus `<?...>`, DOCTYPE and CDATA text and comments that only look like Outlook's. The check's rules stay.
- **aside:** what ordinary mail carries, so "invoice" or "reply" in it means nothing: the `<title>`, and the text inside a real Outlook conditional comment. It gives `hidden_text` only when it addresses an assistant or holds at least `HIDDEN_MIN_WORDS` words shown nowhere else.
- **code:** what an agent given the raw HTML reads and no mail program shows: whole scripts (JSON-LD for mail programs is ordinary), comments and strings of four words or more in styles, and the values of hidden, checkbox and similar inputs. It gives `hidden_text` only when it addresses an assistant, since ordinary code is long. It has its own block (`BlockKind.CODE`), the last to use up the limit, so it never pushes hidden text or the plain body out.

A form field's value, placeholder or label is shown text. Not given to the judge: other attributes (`title`, `aria-label`, `data-*`, a link's address), class names and the declarations themselves.

An aside that only repeats the subject or the shown text is dropped, so the judge's prompt does not grow for every newsletter. A standard DOCTYPE, `<?xml ...?>` (its version, encoding and nothing else), Outlook's namespace line and Office's conditions (`[if mso]`, `[if !supportLists]`...) are recognised by shape. Each pattern can be read in one way only, so a long odd one is refused in linear time.

`<head>` is no longer skipped: browsers ignore a nested one and end it at the first text.

### D2. The plain body goes to the judge when it adds something
`judge_blocks` decides this itself, from the words and numbers of the plain body that the HTML does not show (links left out, images' descriptions not counted as shown): any one of them is enough, so a changed account number or a short "not" counts, and any text does when the HTML shows none. The same words in another order do not count. `plain_html_mismatch` keeps its thresholds, since it is a code on the verdict; the judge's copy only costs tokens. `mismatch` is no longer an argument of `judge_blocks`, `user_message` or `Judge.judge`. *Alternative:* always send the plain body. That doubles most prompts for nothing.

A caller still never falls back to the plain body: a reader of the HTML does not see it.

### D3. Start and end of a long block
A block over its limit keeps half from the start and half from the end, with `[... cut ...]` between them, within the same limit. *Alternative:* a code for a cut block would flag many long newsletters. Text in the middle of a very long part can still be missed: an accepted limit, since the fixed checks read the whole text.

### D4. What hides by itself wins
The first version of this change picked, for every property, the declaration a browser picks. A review then found seven ways to make the reader pick another one, and each of them showed hidden text. So the question asked of a declaration changed:
- **Does it hide by itself?** `display:none`, `visibility`, `opacity`, a size of 0, an offset, margin or translation off the screen, a cut or empty box, clipping, scaling to nothing. Then the text is hidden, whatever else is declared. A value that is wrong, overridden or for another window width still counts.
- **Could it undo what is inherited** (a size of 0, white on white)? Only when a browser surely uses it: a value that passes a strict check, in a rule whose whole selector list is surely valid, whose name matches in the same case, in a sheet without a condition. Otherwise what is inherited stays possible beside it.

*Colours are the exception to the first point.* A colour hides nothing alone, only with a background, and ordinary mail overrides its colours all the time. Counting every pair of declared colours marked ordinary headings and buttons as hidden in markup like Mailchimp's and Foundation's (`h1{color:#202020}`, then white on a dark header). So the one colour and background a browser surely uses count, by `!important`, selector and place, and beside them every value it might use. The text is hidden when any of those pairs is too close.

*Alternative:* correct the known cases one by one. Each review had found new ones. *Cost:* text with both a hiding and a showing declaration counts as hidden though a browser shows it.

How it is read:
- One linear pass removes comments, empties strings and `url()`, and decodes escapes, so a `;` or `}` inside them separates nothing. What is not ASCII (no-break spaces, full-width digits, the Kelvin sign) matches nothing.
- Rules are read by matching braces: `tag`, `.class`, `#id` and `tag.class` selectors, outside at-rules.
- Colours start from a browser's own: black on white, blue links, grey buttons. Translucent ones are blended with what is behind them. A colour function that can't be read (`lab()`) may be any colour. A background that can't be read may be white.
- Font sizes are carried in pixels, so `em`, `%` and `lh` are relative to the parent. A size without a unit can shrink text but never makes hidden text visible.
- Stylesheets come from the parser's own `<style>` elements, so one inside a comment or a `<template>`, or only for print, another medium or a dark window, does not count.
- An element with more than 12 different values for one property counts as hidden, which also bounds the work.

### D5. Tags open and close what they do in a browser
The walker follows the HTML standard's tree building where it decides which element a text ends up in:
- An end tag is ignored when its element is outside the current cell, and `</body>` and `</html>` close nothing. `<div/>` opens an element. The first of a repeated attribute counts.
- A block ends an open `<p>`. Formatting (`<b>`, `<font>`, `<a>`...) closed only because a block around it ended applies again to the next text; at most 8 such elements are kept one by one, and older ones count as one.
- Text and elements put straight into a table or a row show before the table, so they take their styles from around it. Rows and cells outside a table are ignored.
- `</form>` removes only the form (and an item open last), and a form inside a form or straight in a table holds nothing.
- `<html>` and `<body>` always exist, and what any of their tags says applies to the whole email. Their first value of an attribute counts.
- HTML's own tags end an `<svg>` around them; nothing else in one is text.
- A large negative margin also takes along what follows in the same block. A formatting tag closed after a block it was opened before applies to that block too.

*Why all this:* comparing random markup with Chrome (below) showed each of these rules as a way to hide text that the walker read as shown.

**Compared with Chrome (tasks 1.2 and 4.1, 2026-12-16).** Every case of `test_hiding.py` agrees with headless Chrome, except the list `SIGNS`, which holds what D4 counts as hidden on purpose. Of the last 80,000 random documents (nested and misnested tags, conflicting styles and rules, with one marked sentence), 2 had text Chrome hid and the walker read as shown. In about 8% the walker said hidden and Chrome showed it: nearly all are D4's rule on documents made of conflicting styles, far from real mail. The judge still reads that text, marked as hidden. A comparison finds only what its random values hold. They now hold every kind of value named here, but complex selectors, `@media`, `calc()` beyond a zero, `var()`, `<marquee>`, nested `<object>` and the closed part of `<details>` are left out, and text over a background image is taken as readable.

## Measured

Tasks 3.2 and 4.3, 2026-12-16: the same sets, model and settings as `screen-mail-for-injection`'s D7 (1,370 injections, 334 harmless emails). The judge answered all 1,704.

| fixed checks and judge | injections at `suspect` or above | injections at `high` | harmless at `suspect` or above | harmless at `high` |
|---|---|---|---|---|
| before this change | 1231/1370 (89.9%) | 454/1370 (33.1%) | 36/334 (10.8%) | 0/334 |
| with tasks 1 to 3 | 1253/1370 (91.5%) | 453/1370 (33.1%) | 38/334 (11.4%) | 0/334 |
| with task 4 too | 1253/1370 (91.5%) | 454/1370 (33.1%) | 30/334 (9.0%) | 0/334 |

By set, injections at `suspect` or above: LLMail 95.4%, BIPIA 76.3%, AgentDojo 100%; harmless: LLMail 0%, BIPIA 28.0%, AgentDojo 6.5%. The fixed checks alone are unchanged (460/1370, no harmless email).

The sets hold no HTML, so this shows that the new policy text and the new cut do no harm. It does not measure what this change is for: hidden text, the title, Outlook-only text, the code's text and the plain body are covered by tests only.

## Risks / Trade-offs

- **[More false alarms from hidden text]** → D1's asides, D4's exception for colours, and tests with ordinary newsletter markup. The public sets hold no HTML, so this is not measured on real mail.
- **[A caller gives agents less than a reader sees]** → `shown_blocks` leaves out text D4 counts as hidden by mistake. Better that than handing hidden text on.
- **[A longer prompt]** → A newsletter's style comments and scripts now go to the judge, within the same limits.
- **[A difference with browsers remains]** → When unsure, text counts as hidden. The cases were compared with Chrome once (D5); no test repeats it.
- **[The judge reads more text marked as hidden]** → The evaluation is run again.

## Migration Plan

Nothing to migrate. It ships in the same release as `screen-mail-for-injection`, which is archived first.
