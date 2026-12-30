# Design

## What was found

Tried on a real tenant on 2026-12-29, with five searches for one common word, at least 25 seconds apart. Only statuses, counts and the reason for the refusal were looked at.

| Asked for | Answer |
|---|---|
| Row 0 | 25 matches, and there are more |
| Row 25, the same `cvid`, a new `logicalId` | 25 matches, none of them on the first page |
| Row 25, a new `cvid` and `logicalId` | HTTP 400 |
| Row 0, only messages up to the oldest of the first page | 25 matches, 12 of them on the second page |
| Row 0, 50 rows | 25 matches |

The refusal's innermost reason was `ErrorExecuteSearchStaleDataException`: "Please reissue the query with skip = 0. The specified skip is '25', but the results are stale." Its outer code is only `BadRequest`.

## Decisions

### D1: One `cvid` for a search
The tool makes a random id when a search starts and keeps it with the cursor (`PageStore`), as it keeps the words. `logicalId` stays new for each request, as in the request that worked.

Rejected:
- **A larger first page.** Microsoft gives at most 25 rows, whatever is asked for.
- **Paging by time**, always from row 0. Its second page held only 12 of the real one's 25, so matches could be missed without a word.

### D2: One recovery when the results are gone
On a 400 for a later page, row 0 is asked for again with the same `cvid`, and then the page, once. This is what Microsoft's own message says to do. A 400 for row 0 is final, and so is a second one.

Every 400 of a later page is treated so, not only one with the reason above: the reason is five levels deep in an answer that isn't documented. The cost is two requests more when the 400 meant something else.

### D3: A recovery is said
The second time, Microsoft can put the matches in another order: two of the searches above, for the same words, shared only 20 of 25. A match that moved to an earlier page is then missed. So the answer has an `incomplete` note. A match that moved the other way is not given twice, since the cursor remembers what was given.

The search itself remembers that its results were made again, for all its cursors. So the note is not lost when the call that found out ends in an error, and every later answer of that search has it too.

The new results can also be shorter than the cursor's row. A page that is empty twice is then taken as passed, and the search goes on after it or ends, with the note. Without a recovery such a page still comes back with a cursor to try again, since Microsoft now and then sends an empty page that is there a moment later.

### D4: Whole pages stay
Pages still start at 0, 25, 50 and so on. That an uneven row was the reason for the 400 was a wrong guess, but 25 is the most a page holds, and Microsoft's answers were only seen for whole ones.

## Results on a real account

On 2026-12-30, with the built sidecar, the person reported that searching Teams works, which failed before this change. The log since the deploy held no refusal by Microsoft's search, so no results had to be made again. The longest was read to 30 results, so to the second page, the one that was refused before.

Later that day the person reported that the rest of task 3.1 worked too: a search read to its third page, and a cursor used again after a longer wait. The log held one refusal by Microsoft's search, HTTP 400 with the code `BadRequest` at row 25, and nothing after it. A second refusal would have been logged, so the search made again was accepted: the recovery works on a real tenant. How long the wait was, and whether a match was missing, was not noted.

## Not known

- How long Microsoft keeps results, and whether that depends on other searches.
