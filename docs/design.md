# Design

A person approves sources. The tool finds fragments in them, writes a script, and checks each fact against the exact words that back it. A fact without backing is corrected or marked, never hidden.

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
person approves a source -> text by page -> fragments -> search -> draft -> check each fact -> check the whole -> script + receipts
```

| Part | What it does |
| --- | --- |
| **Source** | Link, date read, license, who approved it, and a hash of the file. If the file changes, the approval ends |
| **Text** | Two copies of each page: as it was read, and corrected. Correcting joins words cut at the end of a line, and fixes accents and scanning errors in letters. **It never touches a digit.** A figure that looks badly read is marked, and a person looks at the page |
| **Fragment** | A piece of one page, with its position. Its id never changes, so a receipt does not break |
| **Search** | Three lists joined in one: words, where a rare one is worth more, figures and dates, where "nueve" is 9, and meaning. Each fact is searched in both languages |
| **Draft** | The model sees only the fragments found, marked as data. It returns sentences split into facts, each fact with its fragment ids and quotes |
| **Check** | A separate call to the model, which sees the fact, its sentence and the fragments, and not the draft's reasons. Then code looks for each quote and figure. If they do not agree, the worst wins |
| **Ledger** | Only money. It reserves the worst case before each call and stops at 90 USD. A call that is cut counts as spent until a person proves otherwise |
| **Traces** | Optional, and off by default: OpenTelemetry with the names of OpenInference, to see each step in Phoenix on the same Mac. For each fact: the search, the fragments with their score, the answer, the time and the cost. It refuses any address that is not local, and never holds a key |

Each fact ends in one state, and **a sentence is worth what its worst fact is worth:**

| State | Meaning | Can be exported as ready |
| --- | --- | --- |
| `supported` | The quote is in the source, and it says what the fact says | Yes |
| `no_fact` | A question or a transition. Refused if it has a figure, a date or a name | Yes |
| `needs_context` | True, and misleading as it is written, such as the 424 m | After a person sees it |
| `conflict` | One source backs it and another denies it | After a person chooses |
| `not_checked` | Nobody looked at it, or something changed since then | No |
| `unsupported` | No approved source says it | No |
| `contradicted` | A source says something else | No |

A figure that was badly read also waits for a person, whatever its state is.

**A verdict is only for what was checked.** Each one keeps the version of its sentence, its sources, the model and the rule. If one changes, it goes back to `not_checked`, and what a person accepted does too.

**Only what fails is written again.** A sentence that is approved is never touched. One that fails has two tries, and then it is marked and the run goes on. At the end the whole script is read, because two sentences that are backed can deny each other.

**A run ends in one of four ways, and says which:** `complete`, `no_budget`, `stuck` or `environment`. If it says none, it was cut in the middle, and it can go on from there.

**Instructions inside a source do nothing.** The steps that read sources have no tools, their answer has a fixed shape, and code checks every id and quote. Approving a source is not available to any model.

## The test of phase 3

- **The sources are two,** both of USGS and about this volcano: [Bulletin 965-D](https://pubs.usgs.gov/publication/b965D), by Foshag and González, and [965-A](https://pubs.usgs.gov/publication/b965A), by Segerstrom. With two, conflicts between sources can be tested. Their rights are in [the decisions](decisions.md#rights).
- **The main result: 40 different facts,** 20 true and 20 with one thing changed: 7 dates, 7 figures and 6 names.
- **A separate result: 10 hard ones.** 5 that no source says, and 5 with a real quote that does not back the sentence. They are never added to the 40.
- **The owner reviews 10 of the 50,** chosen by a seed. Then the set is frozen, before the first run. Ten others are for tuning.
- **Two systems, with the same model:** this one, and both sources whole in the prompt. They are 285,173 tokens, counted, with 142,853 of the 965-D.
- **Two errors, never one average:** false sentences that pass, and true ones that are rejected. How many true ones are lost because of the scan is counted apart.
- **Each error gets its cause,** from the traces: the fragment was not found, it was found and not used, it was misread, or the code refused a verdict that was right.
- **20 is a small number.** Even with 0 of 20 false ones passing, the real rate could be up to 14% (95% confidence, one side). The report will say so.

## Five decisions, approved on 2026-12-30

| | Decision | Instead of | Why |
| --- | --- | --- | --- |
| **1. What is public** | Code, links, pages and results. The text of the sources stays out of Git, and so do their photos. The test uses the two bulletins of USGS | Testing on the five sources of the case | Anyone can repeat the test. The approved script stays private until its owner says otherwise |
| **2. What counts as backed** | Three locks: the quote is there word for word, its figures and dates match, and the model says that it backs the fact. If one fails, it is marked | Trusting the citation of the model | A real quote can back a false sentence. It will reject some true ones, and phase 3 measures how many |
| **3. Search** | PostgreSQL with pgvector, on the Mac and on AWS, and an open embedding model that runs locally. First candidate: `multilingual-e5-small`, MIT, 471 MB | A paid embedding service. Anthropic has no model of its own | No second key, no cost per search, and the same database in both places |
| **4. Model and money** | Claude Opus 5.6 writes and checks. Phase 3 also tries Haiku 5.5 as the checker, at 1/40 of the price per token. Up to 15 USD for phase 2, 35 for phase 3, 10 for phases 4 and 5, and 30 in reserve: 90, the limit of the key | One model chosen without measuring | Before each call its worst case is reserved, and if it does not fit, there is no call. Opus 5.6 needs 30 days of data retention |
| **5. How it connects** | This is the MCP server. Claude asks for the script and takes it to the video pipeline. It exports `script.json`, with everything, and a storyboard with only the fields that the pipeline accepts | Changing the pipeline, or calling it from here | Each one works alone. The pipeline refuses unknown fields, so pages and quotes travel in `script.json` |

**Nothing stays on in AWS all month without the owner's yes.** Phase 5 compares a static demo with sharing what an earlier project already has running. The costs and what was only read are in [the decisions](decisions.md).
