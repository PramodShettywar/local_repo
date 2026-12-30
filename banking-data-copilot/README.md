# Banking Data Copilot

Ask a bank's data a question in plain English. You get a checked SQL query, the rows it returned, a chart, a short reading of the result, and a PDF or CSV to download.

![An answer in the copilot](docs/screenshots/copilot-answer.png)

**The bank is synthetic.** No real or confidential customer data is used. See [DATA_DICTIONARY.md](DATA_DICTIONARY.md).

**It works without an LLM.** With no API key it runs in demo mode: fixed rules turn questions into SQL, and the app says so on every page. The queries and results are real. Add a key and an LLM handles the questions that the rules are unsure about.

## Run it

You need Python 3.12 or newer and Node.js 22 or newer.

```bash
# Installs, builds and serves everything on http://localhost:8000
scripts/start.sh
```

The first start creates the synthetic bank in SQLite, which takes under a minute.

### With Docker and PostgreSQL

```bash
# Creates .env with random passwords
scripts/make_env.sh
# Starts PostgreSQL, loads the bank, then starts the app on http://localhost:8000
docker compose up --build
```

### With an LLM

Set these in `.env` (all options are in [.env.example](.env.example)):

```bash
# "anthropic", or "openai" for OpenAI and any compatible server
LLM_PROVIDER=anthropic
# Model name from your provider; there is no default
LLM_MODEL=
ANTHROPIC_API_KEY=
```

By default, rules answer first and the LLM is called only when they are unsure, which keeps the cost low. Every query the LLM writes goes through the same checks. Set `LLM_SHARE_RESULTS=false` to keep query results off the provider's servers.

## What it does

| Page | What is there |
|---|---|
| Overview | Main figures, deposits, branch ranking |
| AI Copilot | Questions, follow-ups, SQL, agent steps, downloads |
| Customers, Loans, Transactions | Segments, churn, lifetime value, defaults, channels, anomalies |
| Data science | Churn prediction with SHAP, forecasts, clusters, anomalies, correlations |
| Reports | PDF reports, query history, audit trail |
| Data and SQL | Your own read-only SQL, data catalogue, quality checks |

Questions to try:

- Which branches have declining deposits? Then ask "Why?"
- Which loan categories have the highest default rates?
- Compare North and South card spend by month
- Transaction volume by channel as a pie chart
- Average products per customer by segment

[docs/QUESTION_RESULTS.md](docs/QUESTION_RESULTS.md) lists 47 questions with the answers given and samples of the SQL.

## Built with

FastAPI, SQLAlchemy, LangGraph, sqlglot, pandas, scikit-learn, SHAP and statsmodels. React, TypeScript, Tailwind CSS, Recharts and Headless UI. PostgreSQL or SQLite.

## Test it

```bash
# Backend (SQLite)
cd backend && .venv/bin/python -m pytest
# Frontend
cd frontend && npm test
# Real browser against the running app (needs Playwright)
node scripts/e2e.cjs
```

Results are in [TESTING_REPORT.md](TESTING_REPORT.md).

## Put it on a server

1. Run the Compose stack on a host with Docker, or push the image to any container service and point `READONLY_DATABASE_URL` at a managed PostgreSQL.
2. Load the data once: `python -m app.data.seed --if-missing` with `DATABASE_URL` set to an admin login. The API needs only the read-only login.
3. Put a reverse proxy with HTTPS in front.
4. **Add a login first if anyone else can reach it.** The app gives each browser a private workspace but has no user accounts.
5. Run one API process. Rate limits and conversation storage live in that process and on its disk.

## Limits

- **No live LLM test.** No API key was available, so the LLM path was tested with a scripted provider and a local stub server, never with a real model.
- **Demo mode has a fixed vocabulary.** It covers the metrics and groupings in the data dictionary. It says which words it did not understand, but unusual wording can still be misread.
- **Synthetic data.** Findings show that the methods work, not how a real bank behaves.
- **The churn model is modest:** ROC AUC 0.68. It is useful for ranking customers, not for deciding about one.
- **Profit figures are estimates** built on fixed assumptions, listed in the data dictionary.
- **No user accounts, one API process, English only.**

## Next

1. Test with a real model and measure its SQL against the question set.
2. Add single sign-on, with roles that limit rows by region or branch.
3. Move app storage and rate limits to PostgreSQL or Redis, so that several API processes can run.
4. Load data on a schedule, and retrain and monitor the models.
5. Email scheduled reports and alerts.

## More

[Architecture](ARCHITECTURE.md) · [Data dictionary](DATA_DICTIONARY.md) · [API](API_DOCUMENTATION.md) · [Tests](TESTING_REPORT.md) · [Development log](DEVELOPMENT_LOG.md)
