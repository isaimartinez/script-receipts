# Design

A person approves sources. The tool finds fragments in them, writes a script, and checks each sentence against the exact words that back it. A sentence without backing is marked, never hidden.

## The case: a 24-second script about Parícutin

The script is approved and made, and its sources are cited by document, with no page and no quote. On 2026-12-30 its eight facts were looked up in its five sources:

| Fact in the script | Where it is |
| --- | --- |
| Born in 1943, in a corn field | Larrea 2017, p. 2. UNAM guide, p. 10 |
| It is in Michoacán | Larrea 2017, p. 1. IUGS |
| 30 m on the first day, 336 m in a year | UNAM guide, p. 12. UNAM Global |
| Its lava buried two towns | Larrea 2017, p. 3. UNAM guide, p. 11 |
| A church tower still stands | IUGS. INAH |
| Active for nine years | Larrea 2017, p. 2. UNAM guide, p. 10. IUGS. INAH |
| It reached 424 m | UNAM guide, p. 12. IUGS |

Pages are of the PDF. All eight hold. What the reading showed is what the design has to survive:

- **Sources disagree.** Larrea gives 167 m after six days (p. 3). The UNAM guide gives 148 m after a month (p. 12). Both cite the same book.
- **One source disagrees with itself.** The UNAM guide gives one town 4,000 inhabitants (p. 11) and 1,895 (p. 14).
- **A true figure can mislead.** The cone measures 424 m, and 220 m stand out of the lava (UNAM guide, p. 12).
- **Languages cross.** The script is in Spanish and Larrea is in English. "Nueve años" has to match "9 years".
- **Rights are narrow.** Larrea is "all rights reserved", and the UNAM guide forbids reproduction. UNAM Global can be copied with full credit. No open license was found in IUGS or INAH.

## How it works

```text
person approves a source -> text by page -> fragments -> search -> draft -> check -> script + receipts
```

| Part | What it does |
| --- | --- |
| **Source** | Link, date read, license, who approved it, and a hash of the file. If the file changes, the approval ends |
| **Fragment** | A piece of one page, with its position. Its id never changes, so a receipt does not break |
| **Search** | By words and by meaning, joined in one list. Words find names and figures. Meaning crosses languages |
| **Draft** | The model sees only the fragments found, marked as data. It returns sentences, each with fragment ids and quotes |
| **Check** | Code first, then a separate call to the model that sees the sentence and the fragments, and not the draft's reasons |
| **Ledger** | One row for each step: time, tokens, cost, model and result |

Each sentence ends in one state:

| State | Meaning | Can be exported as ready |
| --- | --- | --- |
| `supported` | The quote is in the source, and it says what the sentence says | Yes |
| `no_fact` | A question or a transition. Refused if it has a figure, a date or a name | Yes |
| `unsupported` | No approved source says it | No |
| `contradicted` | A source says something else | No |
| `conflict` | One source backs it and another denies it. A person chooses, and the choice is saved | After the choice |

**Instructions inside a source do nothing.** The steps that read sources have no tools, their answer has a fixed shape, and code checks every id and quote. Approving a source is not available to any model.

## The test of phase 3

- **40 different facts, 20 true and 20 with one thing changed:** 7 dates, 7 figures and 6 names. The set is frozen before the first run, and ten other sentences are used for tuning.
- **Two systems, with the same model:** this one, and the full sources in the prompt. Also time, cost, and whether search found the right fragment, to know which part failed.
- **Two errors, never one average:** false sentences that pass, and true ones that are rejected.
- **20 is a small number.** Even with 0 of 20 false ones passing, the real rate could be up to 14% (95% confidence, one side). The report will say so.
- **The simple way may win.** The two PDFs have about 16,000 words together, which fit in one prompt. If it wins, that is the result.

## Five decisions

| | Recommended | Instead of | Why |
| --- | --- | --- | --- |
| **1. What is public** | Code, links, pages and results. The text of the sources stays out of Git. The test uses [USGS Bulletin 965-D](https://pubs.usgs.gov/publication/b965D), about this same volcano | Testing on the five sources of the case | Anyone can repeat the test. USGS [says](https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits) that what it writes is public domain, except material of others. The approved script stays private until its owner says otherwise |
| **2. What counts as backed** | Three locks: the quote is there word for word, its figures and dates match, and the model says that it backs the sentence. If one fails, it is marked | Trusting the citation of the model | A real quote can back a false sentence. It will reject some true ones, and phase 3 measures how many |
| **3. Search** | PostgreSQL with pgvector, on the Mac and on AWS, and an open embedding model that runs locally. First candidate: `multilingual-e5-small`, MIT, 471 MB | A paid embedding service. Anthropic has no model of its own | No second key, no cost per search, and the same database in both places |
| **4. Model and money** | Claude Opus 5.6 writes and checks. Phase 3 also tries Haiku 5.5 as the checker, at 1/40 of the price per token. Up to 15 USD for phase 2, 50 for phase 3, 15 for phases 4 and 5, and 20 in reserve | One model chosen without measuring | Before each call its worst case is reserved, and if it does not fit, there is no call. The key also gets a limit in the Console. Opus 5.6 needs 30 days of data retention |
| **5. How it connects** | This is the MCP server. Claude asks for the script and takes it to the video pipeline. It exports `script.json`, with everything, and a storyboard with only the fields that the pipeline accepts | Changing the pipeline, or calling it from here | Each one works alone. The pipeline refuses unknown fields, so pages and quotes travel in `script.json` |

**AWS is decided in phase 5.** An earlier project of the owner runs on Fargate, RDS and CloudFront, deploys from GitHub with no stored AWS key, and estimates 45 to 55 USD a month. That shape can be reused. The public demo would show saved scripts, and anything that spends would ask for a token.

## Read, and not measured

Versions on 2026-12-30: FastAPI 0.170.4, `mcp` 2.4.1, `anthropic` 2.25.0, pgvector 0.8.6 on RDS PostgreSQL 17.12. Prices per million tokens, input and output: Opus 5.6, 4 and 20 USD. Haiku 5.5, 0.10 and 0.50 USD, for prompts up to 100,000 tokens. The rule of USGS was read in a search result, because its page did not load: it has to be opened before phase 3, and so does the scan, to see if its text can be read. The split of the 100 USD is a limit for each phase, not an estimate.
