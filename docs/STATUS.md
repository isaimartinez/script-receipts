# Status

**Now, on 2026-12-30:** phases 1, 2 and 4 are built. Phase 3 is ready and locked: it waits for the owner's review of 10 sentences. Of phase 5 there is the CI and the comparison. The repository is public, and nothing is deployed.

| Phase | State |
| --- | --- |
| 0. [The design](design.md) | Approved, with nine changes and three more points, all in it |
| 1. Sources and search | Done. The 7 sources of the owner's library wait for approval |
| 2. A script with backing for each fact | Done |
| 3. The test | The runner and [the 60 sentences](../eval/README.md) are ready. Only the 10 for tuning have run |
| 4. MCP and [the format](script-format.md) | Done. Tried with a real client, and not yet from a chat with Claude |
| 5. AWS, CI and records | The CI runs on GitHub. [The options of AWS](aws-options.md) wait for a choice. Records, time, cost and limit: done |

## What was measured

**Tuning, 10 sentences, 5 true and 5 false.** It is too small to choose a winner: 0 errors of 5 can still be a real rate of up to 45%.

| System | False that passed | True that were rejected | USD, for the 10 | Seconds each |
| --- | --- | --- | --- | --- |
| This one, Opus checks | 0 | 1 | 0.29 | 4.2 |
| This one, Haiku checks | 0 | 1 | 0.06 | 5.7 |
| Both sources in the prompt, Opus | 0 | 0 | 2.02 | 3.6 |
| Both sources in the prompt, Haiku | 0 | 0 | 0.32 | 2.2 |

- **So far the whole prompt makes no error, and this one makes one.** What this one gives is the price with Opus, about 7 times less, and a quote that code has checked.
- The rejected one is `t04`. It says "four" of something that the source lists by name, with no number. The lock of the figures refused it, as it was designed to.
- The rows of the whole prompt are from before the last changes, which do not touch them.

**Other checks:** 183 tests. 40 things were broken on purpose, one at a time, and each one was seen by its test. Phoenix 23.5.0 was tried for real: it listened only on this machine, had no connection to others while it was looked at, and the key was not in its files.

**The CI on GitHub, on 2026-12-30:** the first run failed in `see-it-fail`, and the next ones passed with nothing fixed. The same job was repeated on other machines until the log said why: the embedded PostgreSQL dies with "illegal instruction" when it loads pgvector on an AMD EPYC 7763. Its package builds pgvector for the processor of the machine that builds it. Now the CI uses a PostgreSQL that does not depend on that, and the tool says what to do when it happens. The first try at that message did not work on the real processor, because the log says the reason a moment after the connection closes. Its test now ends a real server with the same signal.

## Spent on the API

7.22 USD of 100, all in the test folder.

## What only the owner can do

1. Approve the sources: `uv run receipts sources`, and `uv run receipts approve <id>` for each one.
2. Review 10 sentences: `uv run receipts eval review`. By chance none of the 10 is a hard one. The set is then frozen.
3. Raise the limit for phase 3: `RECEIPTS_SPEND_LIMIT_USD=90`, and the one of the key.
4. Choose an option for AWS, and choose a license for this code. Without a license, others can read it and cannot reuse it.
