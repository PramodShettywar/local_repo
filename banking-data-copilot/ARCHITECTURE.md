# Architecture

```mermaid
flowchart LR
  U[Browser<br/>React app] -->|HTTPS, session token| API[FastAPI]
  API --> G[LangGraph agents]
  API --> D[Dashboards and<br/>data science]
  G --> S[Semantic layer<br/>metrics and dimensions]
  D --> S
  S --> C[SQL compiler]
  G -.->|only if configured| LLM[LLM provider]
  C --> V[SQL validator]
  LLM -.-> V
  W[SQL page] --> V
  V --> E[Read-only executor]
  E --> DB[(Bank data<br/>PostgreSQL or SQLite)]
  API --> A[(App data, SQLite<br/>conversations, audit, reports)]
```

## One question, step by step

```mermaid
flowchart TD
  Q([Question]) --> U[1 Query understanding]
  U -->|unclear, refused| R[Respond]
  U --> D[2 Schema discovery]
  D --> G[3 SQL generation]
  G -->|cannot write it| R
  G --> V[4 SQL validation]
  V -->|rejected, tries left| G
  V -->|blocked| R
  V --> X[Execution]
  X -->|database error, tries left| G
  X -->|gives up| R
  X --> A[5 Data analysis]
  A --> I[6 Business insight]
  I -->|report asked for| P[7 Report]
  I --> R
  P --> R
```

| Agent | Job | Uses an LLM? |
|---|---|---|
| Query understanding | Turns the question and the conversation so far into an intent | Only when the rules are unsure |
| Schema discovery | Picks the tables that matter | No |
| SQL generation | Compiles the intent to SQL, or asks the LLM | Only when the rules are unsure |
| SQL validation | Parses the SQL and applies the safety rules | Never |
| Data analysis | Statistics, tests and the chart | Never |
| Business insight | Hypotheses and next steps | If configured; numbers it states are checked against the results |
| Report | PDF | Never |

State is shared through one typed object and saved per conversation, which is how "Why?" and "only for affluent customers" work. Each step records its status and time, shown under **Steps**. A query gets three attempts at most.

## Main decisions

**Metrics are defined once.** A semantic layer holds each metric, such as churn rate, with its formula, date column and allowed groupings. The copilot and the dashboards both use it, so they cannot disagree.

**Rules first, LLM second.** Rules are free, instant and repeatable. The LLM is for what they cannot read. If it fails or runs out of budget, the rules' answer is used and the reply says so.

**Never trust SQL, whoever wrote it.** Everything takes the same path through the validator, including SQL typed by the user.

**Facts, estimates and hypotheses are labelled.** The analysis code types each finding. Only the insight step may offer hypotheses.

**Two databases.** Bank data is read-only. Conversations, the audit trail and reports are in a separate SQLite file.

## Security

| Risk | What stops it |
|---|---|
| Writes | One `SELECT` only, checked on the parsed query rather than by keyword; the database connection is read-only; on PostgreSQL the login has `SELECT` rights only |
| Injection | Input is parsed, never pasted into SQL; filter values come from a known list or are escaped by the SQL builder |
| Other tables, functions | Allow-lists |
| Personal data | Names, contact details and birth dates are blocked in the validator, and on PostgreSQL also by column permissions |
| Heavy queries | 10 seconds, 1,000 rows, 8 joins at most |
| Prompt injection | The LLM can only return text or SQL, and its SQL is validated like any other |
| Cost | Calls per minute and a daily token budget; usage is recorded |
| Mixing users | Each row in app data has an owner; another workspace gets a 404 |
| Secrets | Only in `.env` or the environment; Compose refuses to start without passwords |
| Accountability | Every question, query, export and refusal is in the audit trail |

There is no login. Add one before sharing an installation.

## Data science

| Model | Method | How it is checked |
|---|---|---|
| Churn | Logistic regression compared with a random forest | Trained on earlier months, scored on June to November 2026 |
| Forecast | Several methods, best one picked for each series | Six backtests, compared with repeating the last value |
| Clusters | K-Means | Silhouette score |
| Anomalies | Isolation forest | Compared with planted labels that the model never sees |

Models train in memory when the API starts. Nothing is saved as a pickle.

## Code map

```
backend/app/
  agents/     LangGraph graph, analysis, insight
  sql/        semantic layer, rules, compiler, validator, executor
  llm/        provider clients, budget, usage
  data/       generator, public datasets, loader, quality checks
  analytics/  dashboards      ds/  models
  viz/        chart specs     reports/  PDF
  db/         schema, engines, app storage     api/  sessions, limits
frontend/src/ pages, components, API client
scripts/      start, environment, browser test, generated docs
```
