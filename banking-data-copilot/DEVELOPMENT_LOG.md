# Development log

## Status

| Phase | State |
|---|---|
| Data: schema, generator, public datasets, quality checks | Done |
| Text to SQL: semantic layer, compiler, validator, executor | Done |
| Agents: LangGraph, memory, retries, tracing | Done |
| Analytics and data science | Done |
| API, sessions, audit, reports | Done |
| Web app | Done |
| Tests on SQLite and PostgreSQL, browser test | Done |
| Docker image and Compose stack | Done, run once in full |
| LLM path | Built; tested with stand-ins only, because no API key was available |

## Problems found and fixed

**Wrong or misleading answers**

- "Net deposit change" returned balances. "Median income" and "left-handed customers" were answered as if understood. Unknown words are now named at the start of the answer.
- "Deposits in 2031" ignored the year. It now says where the data ends.
- "By digital adoption" was read as a filter.
- Quarterly comparisons used unfinished quarters: fee income showed +111.6% when full quarters give +5.3%. Unfinished periods are now left out of the comparison and named.
- "Top 5" answers called the fifth item "the lowest". They now say it is the last one shown.
- Percent changes were given across zero (-1074.7%). They are now left out.
- A chart titled "share" plotted counts, and a chart of losses was sorted by something else.

**Security**

- `SELECT c FROM customers c` returns a whole row on PostgreSQL, personal columns included. It is now blocked in the validator and by column permissions.

**Databases**

- PostgreSQL rejected `58.0` for whole-number columns while loading.
- The anomaly list differed between databases at the row limit because of a tie. A tie-breaker fixed it.
- SQLite cut decimals in one quality check.
- The API assumed SQLite when it was given only the read-only PostgreSQL address, as in Docker. The test that would have shown this was being skipped because of a wrong name.

**Web app**

- Reopening a conversation could show it empty in development mode.
- Bar labels ran into each other on phones, so those bars now lie flat.
- Dashboards recalculated on every visit. Results are now kept while the API runs.

**Outside limits**

- The UCI site and openml.org were blocked during development. The same files came from www.openml.org, and their published checksums matched.
- The Compose run had no internet inside the containers, so it was tested without the public datasets.
