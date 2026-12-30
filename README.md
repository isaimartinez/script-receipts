# Script Receipts

A researcher that writes scripts where every fact carries its receipt: the source, the page and the exact words that back it. What has no receipt is corrected or marked, never hidden.

```text
2. Era el Parícutin, que nació en 1943.
   SUPPORTED
   2.1 supported: El volcán Parícutin nació en 1943.
       + usgs-b965d, p. 7: "broke forth from cultivated fields near the village of Paricutin on February 20, 1943, ..."
```

A person approves the sources. The tool searches in them, writes, and then checks each fact with three locks: the quote is there word for word, its figures and dates match, and a separate call to the model says that it backs the fact.

**Status:** it works on one machine. Its big test has not run yet. [What was measured, and what was not](docs/STATUS.md).

## Try it

It needs [uv](https://docs.astral.sh/uv/) and a key of the Claude API. The first search downloads an embedding model of 471 MB.

```bash
uv sync
export ANTHROPIC_API_KEY=...
uv run receipts add library/usgs-b965d.json report.pdf   # the PDF is at the link of its sheet
uv run receipts approve usgs-b965d
uv run receipts write "How the volcano was born" --seconds 30
```

**On Linux,** the database that starts by itself can fail on some processors, and it then says so. Use the one of `compose.yaml`:

```bash
docker compose up -d
export DATABASE_URL=postgresql://receipts:receipts@localhost:5433/receipts
```

Then `show`, `continue`, `accept`, `export` and `spend`. All of them are in `uv run receipts --help`. The spending limit is 30 USD until you set `RECEIPTS_SPEND_LIMIT_USD`.

**From Claude, by MCP.** It can write and check scripts, and it cannot approve sources:

```bash
claude mcp add script-receipts -- uv --directory "$PWD" run receipts mcp
```

**To see each step,** start [Phoenix](https://github.com/Arize-ai/phoenix) apart, and run a command with `RECEIPTS_TRACE=1`. It is optional, and nothing leaves the machine:

```bash
PHOENIX_HOST=127.0.0.1 PHOENIX_TELEMETRY_ENABLED=false PHOENIX_ALLOW_EXTERNAL_RESOURCES=false PHOENIX_WORKING_DIR="$PWD/data/phoenix" uvx --from arize-phoenix==23.5.0 phoenix serve
```

## Read more

| Where | What |
| --- | --- |
| [docs/design.md](docs/design.md) | How it works and why, in two pages |
| [docs/script-format.md](docs/script-format.md) | The two files that leave it |
| [docs/decisions.md](docs/decisions.md) | Costs, rights, versions and what the building showed |
| [eval/README.md](eval/README.md) | The 60 sentences of the test |
| [docs/aws-options.md](docs/aws-options.md) | What to show in public, and its cost |

The repository is in English. A script can be in another language.
