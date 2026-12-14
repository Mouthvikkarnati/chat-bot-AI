# Support Agent Workspace

A small local demo with two workflows, using fictional data only:

1. **Return & refund triage**: approve, deny or escalate return/refund requests.
2. **Multi-agent data retrieval**: answer simple support questions with fixed, parameterized SQL.

A Streamlit page (`app.py`) is the only UI. Its **Chat** tab answers plain-English questions through Azure OpenAI (orders and returns by customer and date, product availability, account information, recent refunds). Nothing is sent to real systems: no refunds, shipping labels or emails.

## Quickstart (Windows PowerShell)

Use Python 3.11 or newer and the existing virtual environment at the repository root (`week6\.venv`). From this folder:

```powershell
..\.venv\Scripts\python -m pip install -r requirements.txt
..\.venv\Scripts\python -m streamlit run app.py
```

The database (`case_study.db` by default) is created with fictional customers and orders. To see an approval, add a recent delivered order under **Demo data**, then submit a changed-mind return.

## Running tests

```powershell
..\.venv\Scripts\python -m unittest discover -s tests -t . -p "test_*.py"
```

Tests are hermetic: AI clients are mocked, and each test uses a temporary database. No Azure calls are made.

## Configuration (environment variables)

| Variable | Default | Purpose |
| --- | --- | --- |
| `CASE_STUDY_DB` | `case_study.db` | SQLite file path |
| `LOG_LEVEL` | `INFO` | Python logging level |
| `CASE_STUDY_AI_ENABLED` | `false` | Must be `true` to use either AI provider |
| `CASE_STUDY_AI_PROVIDER` | `azure` | AI provider to use |
| `AZURE_OPENAI_ENDPOINT` | — | Placeholder: your resource endpoint |
| `AZURE_OPENAI_DEPLOYMENT` | — | Placeholder: deployment name |
| `AZURE_OPENAI_API_VERSION` | — | Placeholder: API version |
| `AZURE_OPENAI_API_KEY` | — | Placeholder: key, never printed or logged |

See [.env.example](.env.example) for placeholders. Copy the values into a local `.env` file (git-ignored, loaded automatically at startup; real environment variables take precedence). Do not commit real values. Chat requires a configured AI provider. Azure settings are needed only when `CASE_STUDY_AI_PROVIDER=azure`.

If Chat reports an Azure authentication failure, ask the resource owner to verify the API key and matching endpoint. Update the local configuration and restart the app; the app cannot answer AI questions until Azure accepts the credentials.

## How it works

### Return & refund triage

- Input: a structured form, or free text (text needs AI; otherwise it is escalated).
- Python applies the sample policy in `case_study/policy.py`: a delivered order with reason "changed mind" is approved up to and including 30 days after the order date; older orders are denied; everything else is escalated.
- Approvals create a simulated shipping-label request (and a refund ticket for refunds). Escalations create a human-review item. Each change also gets a dashboard notification.
- Duplicate submissions (same order, customer, reason and type, ignoring case and extra spaces) return the first outcome and create no new work.
- Each submission runs in one transaction; a failure rolls back its request, work items, notifications and audit rows.

### Multi-agent retrieval

- **NLP step**: The selected AI provider proposes a `QueryPlan` for each Chat question. Orders and returns can be queried for a requested period or across all available history when no period is specified. The reply is validated by Pydantic; invalid or failed plans are escalated for human review. The model never writes SQL.
- **Database step**: `sql_compiler` maps a plan to one of a fixed set of allowlisted SELECT statements with bound parameters. Model-generated SQL is never executed, and results are never sent back to the model.
- **Formatting step**: `services/formatting.py` builds the summary text.
- **Monitoring step**: `Monitor` records requests, decisions, SQL, timings, correlation IDs and errors in the audit table.

### Persistence

SQLite tables: `requests`, `actions` (work items), `notifications`, `audit`, plus the sample `customers`, `products`, and `orders` tables. Existing databases from earlier versions are upgraded in place on startup.

## Layout

```
app.py                      Streamlit UI and service wiring
case_study/
  config.py                 settings from environment variables
  models.py                 Pydantic request and plan models
  policy.py                 pure return-policy rules
  database.py               schema, migration, seed data
  repository.py             the only writer of application tables
  monitoring.py             audit events and timings
  ai/client.py              Azure OpenAI adapter (no calls at import)
  ai/extraction.py          return-request extraction from free text
  ai/planning.py            query planning (Azure model proposes a validated plan)
  services/triage.py        triage workflow
  services/retrieval.py     retrieval workflow
  services/sql_compiler.py  allowlisted SQL templates
  services/formatting.py    result summaries
tests/                      unit tests per layer, with mocked AI
```

## Python API

All public classes and functions have docstrings. The main entry points:

- `case_study.config.load_settings(env=None) -> Settings`: reads environment variables.
- `case_study.database.Database(path)`: `initialize(seed=True)` creates or upgrades the schema; `close()`; `connection` attribute.
- `case_study.repository.Repository(connection)`: persistence for requests, work items, notifications, audit rows and orders.
- `case_study.services.triage.TriageService(repo, monitor, today=date.today, extractor=None)`:
  - `submit(order_id, customer, reason, request_type) -> TriageResult`
  - `submit_text(text, customer, request_type) -> TriageResult`
- `case_study.services.retrieval.RetrievalService(repo, monitor, planner)`:
  - `search(text, default_year) -> RetrievalResult`
- `case_study.ai.client.AzureOpenAIChatClient(settings)`: Azure adapter; raises `AIClientError` on failure, without exposing the key.

Invalid input raises `pydantic.ValidationError`, which is a subclass of `ValueError`. View full docstrings with `python -m pydoc case_study.services.triage`.

## Security and privacy

- No authentication: the dashboard shows all customer and audit data to anyone who can open it. Run locally with synthetic data only.
- SQLite stores request text and results in plain text.
- Azure credentials come from environment variables or the local `.env`. Credentials are never intentionally included in prompts or application logs.
- AI is enabled by `CASE_STUDY_AI_ENABLED=true` in `.env`. Live use needs organisational approval; the tests never call Azure.

## Release notes

- **Current**: return & refund triage with duplicate prevention and rollback; multi-agent retrieval with allowlisted SQL; monitoring audit trail; environment-based AI settings (off by default); per-layer unit tests.
- **Earlier**: first Streamlit case-study UI.
# chat-bot-AI
