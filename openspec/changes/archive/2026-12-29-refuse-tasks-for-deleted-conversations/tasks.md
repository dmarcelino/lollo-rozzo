# Tasks

- [x] 1. On a running stack, point a monitor at a conversation, delete it and let the monitor fire, before and after an app-server restart. Verify what the person sees.
- [x] 2. Refuse such tasks in the executor. Verify with `landing/executor/tests`.
- [x] 3. Repeat 1 with the fix. Verify that the page shows the failure and that the items come in the next report once the person picks another conversation.
- [x] 4. Update the READMEs, the guides and the seams. Verify that `node scripts/check-doc-links.mjs` and `openspec validate --strict` pass.
