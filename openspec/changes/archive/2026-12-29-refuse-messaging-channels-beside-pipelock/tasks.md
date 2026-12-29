# Tasks

- [x] 1. Run Slack's and WhatsApp's clients in the gateway image behind pipelock and with a direct route. Verify which connections pipelock logs.
- [x] 2. Refuse `slack` and `whatsapp` beside `lollo-pipelock` and name them in the missing-pipelock warning. Verify with `test_*` cases for `profiles`, `up` and `status`.
- [x] 3. Leave `state/whatsapp-auth` out of backups and keep `state/purge-queue`. Verify in `test_backup_script_copies_what_matters`, in snapshot and archive mode.
- [x] 4. Update `config.env.example`, the guides and the READMEs. Verify that `node scripts/check-doc-links.mjs` and `openspec validate --strict` pass.
