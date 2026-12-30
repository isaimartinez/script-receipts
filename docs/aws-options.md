# AWS: what to show, and what it costs

Nothing is deployed. The owner chooses. The question is what a visitor should see, because the parts that cost money each month are the ones that answer live.

**Recommendation: A, the static demo.** It shows what matters here, which is each sentence with the words that back it, for about 0 USD a month. It has no key, so nobody can spend the budget of the owner.

| | A. Static demo | B. Share what an earlier project already runs | C. Its own service |
| --- | --- | --- | --- |
| What a visitor can do | Read finished scripts and open every receipt | Ask for scripts and search | The same as B |
| What it needs | One HTML file, in a private bucket behind a CDN | One more container and one more database in the same task and server | A task, a load balancer and a database |
| New cost each month | About 0: the file has 11 KB, and the free tier of the CDN has 1 TB and 10 million requests | About 5 USD, only for memory | About 45 to 55, as the earlier project estimated for the same parts |
| Model cost | None | Each script costs money: the two written so far cost 0.33 and 0.38 USD | The same as B |
| Risk | It shows what was made, and not how it is made | If this one fails or fills the memory, the other project falls too. It needs users or a limit for each visitor | A bill all month for few visits |

## Why B is not free

- **Memory, measured on 2026-12-30:** the API uses 137 MB when it starts and about 1,000 MB after the first searches, because of the embedding model. It was measured on a Mac with Apple Silicon, and not in a container.
- The task that already runs has 0.5 vCPU and 1 GB for its three containers, so this does not fit. The same task can have up to 4 GB.
- **Going from 1 to 3 GB:** 2 GB × 0.00356 USD × 730 hours = 5.20 USD a month. This is a calculation, with the price of Virginia.
- The database there is PostgreSQL 17, where pgvector is available.

## What was read, and what was not

| Fact | Where |
| --- | --- |
| Fargate, Linux on ARM, Virginia: 0.0000089944 USD for each vCPU and second, 0.0000009889 for each GB and second | [Prices](https://aws.amazon.com/fargate/pricing/), in an example. The price of Ohio was not seen |
| With 0.5 vCPU, a task has 1, 2, 3 or 4 GB | [Guide](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task-cpu-memory-error.html) |
| CloudFront, always free each month: 1 TB and 10,000,000 requests | [Prices](https://aws.amazon.com/cloudfront/pricing/pay-as-you-go/) |
| pgvector 0.8.6 on RDS PostgreSQL 17.12 | [Extensions](https://docs.aws.amazon.com/AmazonRDS/latest/PostgreSQLReleaseNotes/postgresql-extensions.html) |

Not seen: the price of S3 for each GB, because the table of that page did not load. For 11 KB it does not change the choice.

GitHub Pages can also serve the static demo, with sites up to 1 GB and a soft limit of 100 GB a month ([limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits)). It does not show work with AWS, which can be a reason to prefer A on AWS.

## If the owner says yes to A

1. `receipts demo <id> …` makes the page. It refuses a script that is not ready, and a source whose text cannot be public.
2. A small stack: a private bucket, a CDN, and a role that GitHub assumes with no saved key.
3. A budget alert of 5 USD a month before the first deploy.

None of the three was created.
