# Testing report

Everything below was run on 30 December 2026 against this version of the code.

## Results

| Suite | Result |
|---|---|
| Backend on SQLite | 250 passed, 1 skipped |
| Backend on PostgreSQL 16 | 250 passed, 1 skipped |
| Frontend components and pages (Vitest) | 34 passed |
| TypeScript check, Python lint | Clean |
| Browser, end to end, on a fresh clone | 9 of 9 checks passed, no console errors |
| Question set on the full bank | 47 of 47 passed |
| Data quality checks | 31 of 31 passed on both databases |
| Docker Compose with PostgreSQL | Built, loaded, answered a question, made a PDF |

The skipped test on each database is one that applies only to the other.

## What the tests cover

- **Answers** (`test_questions.py`): 39 questions. For 33 of them the numbers are recalculated in pandas from the raw tables, without using the app's SQL. For the other six, only the tables and SQL are checked in the list; profit and the split of changes have tests of their own. Another eight requests must be refused or sent back. [Full list with answers](docs/QUESTION_RESULTS.md).
- **Headlines:** cut-off lists, unfinished quarters and percentages across zero.
- **Follow-ups:** chains such as "compare with last year", "only affluent", "by region".
- **SQL safety** (`test_sql_safety.py`): writes, stacked statements, comments, system tables, functions, personal columns, row and time limits.
- **LLM path** (`test_llm.py`, `test_llm_providers.py`): bad SQL and repair, invented numbers, budgets, failures and fallback. A scripted provider stands in for the model. The real Anthropic and OpenAI client libraries were also run against a local stub server.
- **API** (`test_api.py`): every route, separation of workspaces, tokens, limits, audit trail.
- **Data and models** (`test_data.py`, `test_analytics.py`): generation, quality checks, database permissions, dashboards, model checks.
- **Browser** (`scripts/e2e.cjs`): 16 views on desktop and phone, filters, questions, SQL, downloads, reload, blocked SQL, reports, separation of users, phone menu.

## Model scores

Measured on the synthetic bank, which contains [planted patterns](DATA_DICTIONARY.md#patterns-planted-in-the-synthetic-data).

| Model | Score | Compared with |
|---|---|---|
| Churn, June to November 2026 | ROC AUC 0.680; PR AUC 0.115 | 0.5; 0.049 for guessing |
| Churn, top 10% by risk | 2.38 times the average churn | 1 |
| Churn, Brier score (lower is better) | 0.0454 | 0.0466 |
| Forecast error, deposits | 1.9% (repeats the last value) | The same: no method did better |
| Forecast error, transaction volume | 1.6% | 2.9% for repeating the last value |
| Forecast error, card spend | 2.8% | 11.1% for repeating the last value |
| Forecast error, loan disbursements | 25.0%, so not reliable | |
| Clusters | Silhouette 0.24: the groups overlap | |
| Anomalies | Precision 0.70, recall 0.76, F1 0.73 | Planted labels |

Forecast methods were chosen on the same backtests that give these errors, so the errors are slightly flattering.

## Not tested

- **A real LLM.** No API key was available. Nothing here says how good a model's SQL would be.
- **Compose with public datasets.** The containers had no internet access. Loading those datasets was tested outside Docker.
- **The image on untouched base images.** The build used the same base images plus the certificate that the test network requires.
- **Load, and browsers other than Chromium.**

## Run them again

```bash
# Backend on SQLite
cd backend && .venv/bin/python -m pytest
# Backend on PostgreSQL: use an empty database, because the tests load their own data into it
DATABASE_URL=postgresql://admin:pw@host/testdb READONLY_DATABASE_URL=postgresql://copilot_ro:pw@host/testdb READONLY_DB_PASSWORD=pw .venv/bin/python -m pytest
# Frontend
cd frontend && npm test && npm run typecheck
# Browser, with the app running
node scripts/e2e.cjs http://localhost:8000
# Question list and reference documents, from backend/
.venv/bin/python ../scripts/make_docs.py
```
