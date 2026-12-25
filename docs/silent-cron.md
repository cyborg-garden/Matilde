# Script-only cron jobs

After the instance setup template has been configured for your deployment, run
`docker/instance-setup.sh` against the instance data directory to install the
package's `cron_*.py` files under `$HERMES_HOME/scripts/`. Rerun setup after
package updates. Then edit the existing jobs by ID in the instance so their
schedules and delivery destinations stay in place:

```sh
hermes cron edit MAIL_JOB_ID --no-agent --script cron_gmail_check.py
hermes cron edit THREAD_JOB_ID --no-agent --script cron_thread_staleness.py
```

**Unread mail.** Set `GMAIL_IMAP_USER` and `GMAIL_IMAP_APP_PASSWORD`, or use
`EMAIL_ADDRESS` and `EMAIL_PASSWORD`. The script reads unread mail over IMAP
without marking it as read. It saves a cursor for the mailbox in
`state/gmail_seen_uids.json` and delivers up to four messages per run. The first
run can deliver existing unread messages. Keep delivery pointed at the private
destination authorized to receive those message previews.

**Thread refresh.** Set `DISCORD_BOT_TOKEN` and `STALENESS_THREAD_IDS` (a
comma-separated list). Optionally set `STALENESS_CHANNEL_ID` to constrain
renames to one parent channel. The same targets can be set as a `thread_ids`
list and an optional `channel_id` in `state/staleness_config.json`. The bot
needs permission to read thread history and change the titles. Archived threads and threads
without any human messages keep their current title. Successful runs are silent.
Use `--verbose` only when running the script directly for diagnostics.

When a setting is missing from the process environment, scripts look in
`$HERMES_HOME/.env`. Keep that file mode `0600`. Both jobs alert once after
three consecutive failed runs and rearm after a successful run. The mail job
uses the scheduler's failure alert. The thread job emits one plain-text alert.
