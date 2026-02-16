# AIX: User-Driven Agent Marketplace

Lightweight prototype for a registry-driven marketplace of AI and human agents for R&D workflows.

**What it is:** Users hire and run agents (AI or human). Capabilities are registered in code and paired with metadata in a local SQLite DB so the UI stays generic and extensible.

**Design rule:** the DB entry key must match the agent function key in code (e.g. DB key `structurer` → function `run_structurer(...)`).

**Repository**

- Core app: `app.py`
- DB helper: `db.py`
 - Agent helpers and registry: `agents.py`
 - Agent implementations: `agents.py` (previous `scripts/` removed)
- DB file: `marketplace.db` (created automatically)

**Quick links:** see `agents.py` for LLM setup and registry/examples.

**Quickstart — Run locally**

1. Create a virtual environment and activate it:

```powershell
python -m venv venv
venv\Scripts\Activate.ps1
```

2. Install dependencies:

```powershell
pip install -r requirements.txt
```

3. Copy the environment example and set keys:

```powershell
copy .env.example .env
# then edit .env to set LLM_PROVIDER and provider-specific keys
```

4. Run the app (Streamlit):

```powershell
streamlit run app.py
```

The local SQLite DB (`marketplace.db`) is created automatically on first run.

**LLM providers**

- Default factory: `agents.py`
- Supported providers: `databricks` (default) and `openai`.

Set provider and credentials in `.env`. Typical variables:

- `LLM_PROVIDER=databricks|openai`
- Databricks: `DATABRICKS_LLM_ENDPOINT`, `DATABRICKS_HOST`, `DATABRICKS_TOKEN`
- OpenAI: `OPENAI_API_KEY`, optional `OPENAI_MODEL`

To add a new provider, extend `get_llm()` in `agents.py` to return a LangChain-compatible LLM.

**How the registry works**

- Agent code implements a callable (e.g. `run_structurer(context, **opts)`).
- A registry maps DB keys → callables (e.g. `AGENT_REGISTRY['structurer'] = run_structurer`).
- Marketplace rows drive UI appearance and pricing; code implements behavior.

**Adding a new AI agent (summary)**

1. Add the agent function to `agents.py`, e.g.:

```python
def run_new_agent(context, **opts):
	# implement behavior
	return {
		'result': 'ok'
	}

# register the callable in the registry
AGENT_REGISTRY['new_agent'] = run_new_agent
```

3. Add a row to the `ai_agents` table in `marketplace.db`.

Example SQL (adjust to your actual table schema — inspect with `sqlite3`):

```sql
INSERT INTO ai_agents (key, name, description, price, tags, enabled)
VALUES ('new_agent', 'New Agent', 'Does X and Y', 10.0, 'draft,structure', 1);
```

Then reload the app — the new agent should appear.

**Adding a human provider (summary)**

Add a row to the `human_providers` table. Typical fields include `name`, `specialty`, `price`, `eta`, `tags`.

Example SQL:

```sql
INSERT INTO human_providers (name, specialty, price, eta, tags)
VALUES ('Jane Doe', 'Technical Editor', 200.0, '48h', 'editing,briefs');
```

Humans appear instantly in the marketplace UI; hiring creates a simulated work order.

**Inspecting DB schema**

Use the `sqlite3` CLI to inspect tables and schemas:

```powershell
sqlite3 marketplace.db
.tables
.schema ai_agents
.schema human_providers
```

Adjust your INSERT statements to match the actual column names.

**Testing an agent locally**

- Agent logic now lives in `agents.py`; call functions directly or run the app to exercise registered agents.
- You can also call registry run paths directly from Python to unit-test behavior.

**Best practices & notes**

- Keep the DB key and function name in sync to avoid lookup issues.
- Keep agent code small and testable; orchestration lives in the marketplace runtime.
- Use `.env` for credentials and do not commit secrets.

**Troubleshooting**

- If an agent doesn't appear: verify the DB row exists and `key` matches the registered key.
- If LLM calls fail: check `.env` and provider-specific vars.

**Contribution & next steps**

- To add an agent: add module, register callable, insert DB row.
- Want me to: add a small example agent + DB migration script, or create a Git commit? Reply which.

---

This README gives a compact Quickstart and clear steps for extending the marketplace with new AI or human entries.


