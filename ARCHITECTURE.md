# AIX Agent Marketplace: Core Architecture

## Overview

The AIX Agent Marketplace is a modular capability orchestration system designed for R&D workflows. It connects **AI agents**, **human experts**, and **user directives** through a unified marketplace interface. Users continuously refine working drafts across multiple agent invocations, building toward decision-ready outputs.

This document describes the three core production files and how they work together.

---

## 1. `agents.py` — AI Capability Engine

**Purpose:** Implements LLM client abstraction, agent specifications, and core AI agents with logging and guardrails.

### Key Components

#### **LLM Factory** (`get_llm()`)
- Abstracts provider selection (Databricks, OpenAI) via environment variables
- Returns a LangChain chat model instance
- Configuration options:
  - `LLM_PROVIDER` — default: `"databricks"` (or `"openai"`)
  - `DATABRICKS_LLM_ENDPOINT` — default: `"databricks-claude-haiku-4-5"`
  - `OPENAI_MODEL` — default: `"gpt-4o-mini"`
  - `LLM_TEMPERATURE`, `LLM_MAX_TOKENS` — adjust generation behavior

**Invocation Pattern:**
```python
llm = get_llm()
output = invoke_chat(llm, system="role", user="task")
```

#### **Agent Specification** (`AgentSpec` dataclass)
Defines the marketplace schema for each agent. Every agent (AI or human) is registered with:
- `key` — unique identifier for CLI invocation (e.g., `/planner`)
- `name`, `kind`, `tags` — metadata
- `inputs`, `outputs` — natural language description of I/O
- `mutates_working_draft` — whether the agent modifies context
- `latency`, `eta`, `price` — SLA/cost fields
- `guardrails` — constraints (e.g., "no new facts")
- `description` — human-readable purpose

#### **Core Agents** (Three example implementations)

**1. Planner** (`run_planner`)
- **Purpose:** Advisory routing; recommends which agents to run next
- **Key guardrail:** Does NOT modify context (`mutates_context = False`)
- **Inputs:** Current context, user instruction, available marketplace agents
- **Output:** Numbered sequence of `/agent_key` recommendations + explanatory notes
- **Use case:** When a user wants orchestration guidance without changing their working draft

**2. Structurer** (`run_structurer`)
- **Purpose:** Extract and reorganize information into a standard internal structure
- **Key guardrail:** "No new facts; only reorganize existing context"
- **Mutates context:** YES
- **Section headers:** Objective, Key Facts, Evidence, Risks/Limitations, Open Questions, Next Steps
- **Use case:** After uploading raw text, to prepare for downstream decision-making

**3. Storyteller** (`run_storyteller`)
- **Purpose:** Rewrite for executive audiences; frame for decision-making
- **Key guardrail:** "Communication-only; do not invent scientific claims"
- **Mutates context:** YES
- **Section headers:** Decision Question, Recommendation, Rationale, What Would Change the Recommendation, Risks/Caveats, Immediate Next Actions
- **Use case:** Final polish before leadership review or decision gates

### Runner Registry
```python
RUNNERS = {
    "planner": run_planner,
    "structurer": run_structurer,
    "storyteller_ai": run_storyteller,
}
```
Maps marketplace keys to executable functions. Signature:
```python
Callable[[str, str, List[AgentSpec]], Tuple[str, bool]]
  ↑       ↑  ↑  ↑                      ↑              ↑
  func  ctx instr available_agents  → output_text, mutates_context
```

### Logging & Debugging
- **`AGENT_DEBUG_LOGS`** environment variable (default: `"1"`): Enable/disable terminal logs
- **`AGENT_LOG_TRUNCATE`** (default: `"4000"` chars): Caps log size in terminal
- Logs are printed at INPUT, OUTPUT, and ERROR stages with full JSON payloads for transparency

### Configuration Flow
1. **Load from environment** → fallback to `DEFAULTS`
2. **Each agent reads config at runtime** (not frozen at startup)
3. Supports dynamic LLM provider switching without redeployment

---

## 2. `app.py` — User Interface & Orchestration

**Purpose:** Streamlit web application that manages marketplace interaction, user state, artifact lifecycle, and agent execution.

### Core Concepts

#### **Session State** (`init_state()`)
Streamlit persists user session data across button clicks and reruns:
- `messages` — chat history (role, content pairs)
- `receipts` — audit trail of agent executions
- `raw_doc_text` — original uploaded artifact
- `working_draft` — current context (modified by agents)
- `artifacts` — dictionary of generated outputs keyed by ID
- `hired_cart` — user's "shopping cart" of AI/human agents

#### **Artifact Lifecycle**
1. **Upload** → Load `.docx` file via `docx_to_text()`
2. **Process** → Store text in `working_draft`
3. **Modify** → Each agent execution updates `working_draft`
4. **Generate** → Create new artifacts via `new_artifact(label, text)` → assigned artifact ID
5. **Download** → Convert back to `.docx` via `text_to_docx_bytes()`

#### **Command Parsing** (`parse_command()`)
Interprets user input:
- **`/agent_key <instruction>`** → Run an agent
- **Regular text** → Chat message or context update

#### **Agent Execution Flow**
1. User types `/planner Plan the next steps`
2. App looks up agent spec and runner from registry
3. Calls `RUNNERS["planner"](context, instruction, available_agents)`
4. Receives `(output_text, mutates_context)` tuple
5. If `mutates_context == True`, updates `working_draft`
6. Creates artifact and records receipt (audit trail)
7. Adds message to chat history
8. Re-renders UI

#### **Shopping Cart & Pricing**
- Users "hire" agents (adds to cart) before execution
- Cart tracks: key, name, kind, price, ETA
- Total cost calculated via `cart_total_cost_usd()` (parses `$X` strings)
- **Note:** Hiring is metadata-only; actual execution is via CLI commands

#### **Marketplaces (Expandable Sections)**

**AI Agent Marketplace:**
- Displays all `kind == "AI"` agents in a dataframe
- Columns: Name, Type, Tags, Inputs, Outputs, Latency, ETA, Price, Guardrails, CLI command
- "Hire" button adds to cart
- Selection dropdown + "Hire selected agent" button

**Human Marketplace:**
- Displays all human providers from `fetch_humans()`
- Columns: Name, Specialty, Price, ETA, Tags
- "Hire" button adds to cart + optionally creates a work order message

#### **Fallback Behavior**
If `agents.py` import fails (or `RUNNERS` is `None`), `app.py` provides local fallback implementations:
- `planner_agent()` — basic routing without LLM
- `structuring_agent()` — regex-based fact extraction
- `storytelling_agent()` — template-based rewrite
- `default_runners()` — registry mapping to fallbacks

This ensures the app remains functional even if the LLM layer is unavailable.

### UI Layout
1. **Header** — Gradient banner with title
2. **Top Section** — File uploader + hired agents summary (with total cost)
3. **Expandable Marketplaces** — AI agents, Human providers
4. **Chat Console** — (Not shown in excerpt, but follows below)
5. **Message Display** — Interactive artifact viewer + message history

---

## 3. `db.py` — Marketplace Registry

**Purpose:** SQLite database initialization and queries for agent/human provider metadata.

### Database Schema

#### **Table: `ai_agents`**
```
key              PRIMARY KEY  — unique CLI identifier (e.g., "planner")
name             TEXT        — display name
kind             TEXT        — must be "AI"
tags             TEXT        — comma-separated metadata
inputs           TEXT        — natural language input description
outputs          TEXT        — natural language output description
mutates          INTEGER     — 0 or 1 (whether execution modifies working draft)
latency          TEXT        — operational latency (e.g., "Instant")
eta              TEXT        — user-friendly ETA (e.g., "< 5 min")
price            TEXT        — cost (e.g., "$0", "$50–150")
guardrails       TEXT        — constraints and rules
description      TEXT        — long-form purpose statement
```

#### **Table: `human_providers`**
```
key              PRIMARY KEY  — unique identifier (e.g., "human:scientific_story_coach")
name             TEXT        — display name
specialty        TEXT        — domain expertise
price            TEXT        — cost (e.g., "$150")
eta              TEXT        — SLA (e.g., "2–6 hours")
tags             TEXT        — comma-separated metadata
```

### Core Functions

#### **`init_db()`**
- Called at app startup (see `app.py` line ~260)
- Creates tables if they don't exist (idempotent)
- Seeds with demo agents and humans (see `SEED` script)
- Safe: uses `CREATE TABLE IF NOT EXISTS` and `INSERT OR IGNORE`

#### **`fetch_ai_agents()`**
- Returns all AI agents as list of dicts
- Ordered by name
- Called by `app.py` to populate marketplace display

#### **`fetch_humans()`**
- Returns all human providers as list of dicts
- Ordered by name
- Called by `app.py` to populate human hiring marketplace

### Seed Data (Demo)

**AI Agents:**
- **Planner** — Routes to other agents; doesn't modify context
- **Structurer** — Extracts and reorganizes into standard sections
- **Storyteller** — Polishes for executive readability

**Human Providers:**
- **Scientific Story Coach** — Narrative + decision framing ($150, 2–6 hrs)
- **Methods Clarity Reviewer** — Reproducibility writing ($120, 4–8 hrs)
- **Risk/Limitations Editor** — Risk documentation ($100, 2–4 hrs)

---

## How They Work Together

### Typical User Flow

1. **User uploads artifact** (e.g., research summary)
   - `app.py` calls `docx_to_text()` and stores in `working_draft`

2. **User types `/structurer`**
   - `app.py` looks up `"structurer"` in `db.py` to get `AgentSpec`
   - Calls `RUNNERS["structurer"](working_draft, instruction, available_agents)`
   - `agents.py:run_structurer()` calls LLM via `get_llm()` + `invoke_chat()`
   - Returns structured output + mutation flag

3. **App mutates context**
   - Since `mutates_context == True`, updates `working_draft` with output
   - Creates artifact (`new_artifact()`)
   - Records receipt (audit trail)

4. **User reviews and types `/planner`**
   - `app.py` calls `run_planner()` (non-mutating; advisory only)
   - Returns recommended next sequence (e.g., "/storyteller_ai")
   - Does NOT change `working_draft`

5. **User hires a human expert** (optional)
   - Adds to cart
   - App displays work order; queues for async processing (prototype: manual)

6. **User downloads final draft**
   - `app.py` calls `text_to_docx_bytes()` on `working_draft`
   - Browser downloads `.docx` file

### Deployment Architecture

```
┌─────────────────────┐
│  Streamlit Browser  │ (User UI)
└──────────┬──────────┘
           │
           v
┌─────────────────────┐
│    app.py           │ Orchestration, state, UI logic
│  (Streamlit)        │
└──────────┬──────────┘
           │
       ┌───┴───┬──────────┬────────────┐
       v       v          v            v
    agents.py db.py  vendor APIs  marketplace.db
    (LLM)   (DB)     (Databricks,  (SQLite)
            (Queries)  OpenAI)
```

---

## Configuration & Environment

### Required Environment Variables (for LLM)

**Databricks (default):**
```bash
export LLM_PROVIDER=databricks
export DATABRICKS_LLM_ENDPOINT=databricks-claude-haiku-4-5
```

**OpenAI (alternative):**
```bash
export LLM_PROVIDER=openai
export OPENAI_MODEL=gpt-4o-mini
```

### Optional Environment Variables
```bash
export LLM_TEMPERATURE=0.0        # Lower = more deterministic
export LLM_MAX_TOKENS=2000
export AGENT_DEBUG_LOGS=1         # 1 = on, 0 = off
export AGENT_LOG_TRUNCATE=4000    # Chars in terminal logs
```

---

## Extension & Customization

### Adding a New AI Agent

1. **Define runner function in `agents.py`:**
   ```python
   def run_my_agent(ctx: str, instr: str, agents: List[AgentSpec]) -> Tuple[str, bool]:
       llm = get_llm()
       output = invoke_chat(llm, system="...", user="...")
       return output, True  # True if mutates context
   ```

2. **Add to `RUNNERS` registry:**
   ```python
   RUNNERS["my_agent"] = run_my_agent
   ```

3. **Register in database (`db.py` SEED):**
   ```python
   INSERT INTO ai_agents VALUES
   ('my_agent', 'My Agent', 'AI', 'tag1,tag2', 'inputs_desc', 'outputs_desc', 1, 'Instant', 'Instant', '$0', 'guardrails', 'description')
   ```

4. **Invoke via CLI:**
   ```
   /my_agent <instruction>
   ```

### Adding a New Human Provider

1. **Insert into `human_providers` table in `db.py` SEED**
2. **Appears automatically in "Human Marketplace" expander**

### Switching LLM Providers

1. Set environment variables
2. Restart app
3. No code changes required

---

## Key Design Principles

1. **Modularity** — Agents are independent; invoked explicitly via CLI commands
2. **Transparency** — All LLM calls logged with full payloads (optional)
3. **Guardrails** — Each agent has hardcoded rules (e.g., "no new facts")
4. **Mutation Tracking** — Explicit boolean indicates whether execution changes state
5. **User Control** — Users decide orchestration order; not auto-routing
6. **Fallback Robustness** — App works even without LLM backend (template-based agents)
7. **Cost Tracking** — All agents have price metadata for billing/SLA modeling

---

## Next Steps for Adopters

- **Run the app:** `streamlit run app.py`
- **Load a sample artifact** to see structuring and storytelling in action
- **Review the DEMO.md** for walkthrough examples
- **Check environment setup** for LLM provider configuration
- **Extend agents** by following the pattern above
- **Customize prompts** in `agents.py` to match your domain

