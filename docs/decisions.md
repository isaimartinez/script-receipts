# Decisions

The five of the design were approved by the owner on 2026-12-30, with nine changes that are already in [the design](design.md). This file has the numbers and the reading behind them.

## The cost of the comparison

Tokens counted with the API on 2026-12-30, over the text of both PDF files without correction: 142,853 for 965-D and 142,320 for 965-A. Opus 5.6 and Haiku 5.5 give the same count.

One run is 60 questions: 40 of the main result, 10 hard ones and 10 for tuning. This is a calculation, not a measurement:

| Both sources in the prompt | Input without cache | Input with cache | Output, at 2,000 tokens each |
| --- | --- | --- | --- |
| Opus 5.6 | 68.44 USD | 4.79 USD | 2.40 USD |
| Haiku 5.5 | 8.56 USD | 1.02 USD | 0.30 USD |

- **Without cache, one run of Opus would not fit in the budget.** With it, a run costs about 7.19 USD at most, so phase 3 goes down from 50 USD to 35. The cache lasts 5 minutes, so the questions go one after another.
- **Haiku pays its high price here.** Each source alone is over 100,000 tokens, where it goes from 0.10 and 0.50 USD to 0.50 and 2.50 per million. In the check with fragments it pays the low one.
- Prices per million, read and not measured: Opus 5.6, input 4, output 20, cache write 5, cache read 0.20.

## Rights

Read on 2026-12-30. This is a reading of the rules and not legal advice.

| | 965-A | 965-D |
| --- | --- | --- |
| Author | Kenneth Segerstrom | William F. Foshag and Jenaro González R. |
| Published | In Washington, by the Government Printing Office | The same |
| Copyright notice in the PDF | The word "copyright" is not in its text | The same |
| Material of others | Not found by searching its text | Photos credited to Ezequiel Ordóñez, Rufus Morrow, Rafael García, L. C. Graton and Lyn Storm |

- **The text can be used.** USGS [says](https://www.usgs.gov/faqs/are-usgs-reportspublications-copyrighted) that what it writes or produces is in the public domain of the United States, with an exception for material of others, and asks for credit.
- **965-D has an author who may not have worked for that government.** For that case, a work published there between 1931 and 1977 with no notice [is also in the public domain](https://guides.library.cornell.edu/copyright/publicdomain) of the United States. Other countries can have other rules.
- **No photo, figure or map is used,** from either one. Only the text.
- **Credit:** U.S. Geological Survey, with the authors and the number of the bulletin.
- Not read: the questions page of the publications site, which refuses automatic reading.

## Phoenix

- Its license is Elastic 2.0, and not open source by the usual definition. It is not a dependency: whoever wants it runs it apart. The code only depends on OpenTelemetry and on the names of OpenInference, both Apache 2.0.
- By default it sends usage data and can fetch things from outside. The command of this project turns both off, and it listens only on this machine.

## Versions, on 2026-12-30

FastAPI 0.170.4, `anthropic` 2.25.0, `mcp` 2.4.1, pgvector 0.8.6 on RDS PostgreSQL 17.12, Phoenix 23.5.0. The exact ones of every library are in `uv.lock`.

## Taken while building, without the owner

The owner can change any of them.

| Decision | Why |
| --- | --- |
| **No other model answers if Opus refuses** | The API can pass a refusal to another model. The test compares models, so a mixed answer would spoil it. The sentence stays not checked |
| **The ledger is one for each data folder** | The test has its own folder, so that its approvals do not mix with the real ones. The limit of the ledger is then for each folder, and **the limit of the key in the Console is the one for everything** |
| **An embedded PostgreSQL by default** | It needs no Docker and no server. With `DATABASE_URL` it uses another one. The price: on Linux, version 0.7.2 of its package dies with "illegal instruction" on some processors, because it builds pgvector without `OPTFLAGS=""`. It worked on 3 models of processor of GitHub and died on an AMD EPYC 7763. The tool then says to use `compose.yaml` |
| **The version of the rule is a hash of the code that checks** | Nobody has to remember to raise a number. The price: a change that only makes the search faster also sends every verdict back |
| **The client of the model does not trace by itself** | Its own traces would count each call twice, and save the ids of the account |
| **A doubtful figure stops a sentence even if the fact does not use it** | It is strict. In one real script it stopped a true sentence, because its quote had an area read as "18~" |
| **The MCP server has no tool to approve a source or to accept a fact** | Those are of a person, from the command line or the API with a token |

## What the building showed

- **The search was too weak for short facts.** "Nine years" was in four sources and was not found. Now rare words weigh more, figures and dates have their own list, and each fact is also searched in the other language. The facts of the case are all in the first 8 results.
- **Then it was slow:** 1.88 seconds for each search. It counted each word again for each match. Now it takes 0.03, with the same results in 5 searches of 40 results.
- **A fact alone can lose its context.** "Corn germinated well" was marked as misleading, and its sentence went on "but soon died". Now who checks also sees the sentence. It is not a source and it backs nothing.
- **The model does not always say the same.** That sentence passed once and was marked another time, with the same text. One run of a sentence is not a proof.
