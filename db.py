# db.py
import sqlite3
from typing import List, Dict, Any

DB_PATH = "marketplace.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_agents (
  key TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  kind TEXT NOT NULL,              -- "AI"
  tags TEXT NOT NULL,              -- comma-separated
  inputs TEXT NOT NULL,
  outputs TEXT NOT NULL,
  mutates INTEGER NOT NULL,         -- 0/1
  latency TEXT NOT NULL,
  eta TEXT NOT NULL,
  price TEXT NOT NULL,
  guardrails TEXT NOT NULL,
  description TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS human_providers (
  key TEXT PRIMARY KEY,            -- e.g. "human:scientific_story_coach"
  name TEXT NOT NULL,
  specialty TEXT NOT NULL,
  price TEXT NOT NULL,
  eta TEXT NOT NULL,
  tags TEXT NOT NULL
);
"""

SEED = """
INSERT OR IGNORE INTO ai_agents VALUES
('planner','Planner Agent','AI','Routing,Workflow,Triage','current_context, instruction, available_agents','recommended_sequence (plan)',0,'Instant','Instant','$0','Does not modify context; planning only.','Advises which agents to hire and in what order.'),
('structurer','Structuring Agent','AI','Structuring,Extraction,Clarity','current_context, instruction(optional)','structured_draft',1,'Instant','Instant','$0','No new science; reorganizes and extracts from provided text.','Reformats into Objective/Method/Results/Risks/Recommendation/Next steps.'),
('storyteller_ai','Storytelling Rewrite Agent','AI','Narrative,Decision framing,Readability','structured_draft/current_context, instruction(optional)','decision_brief',1,'Instant','Instant','$0','Communication-only; not scientific validation.','Polishes wording and decision framing (AI version).');

INSERT OR IGNORE INTO human_providers VALUES
('human:scientific_story_coach','Scientific Story Coach','Narrative + decision framing','$150','2–6 hours','story, clarity, exec'),
('human:methods_clarity_reviewer','Methods Clarity Reviewer','Make methods readable','$120','4–8 hours','methods, reproducibility'),
('human:risk_limitations_editor','Risk/Limitations Editor','Risks & assumptions write-up','$100','2–4 hours','risk, assumptions');
"""


def connect():
    return sqlite3.connect(DB_PATH)


def init_db():
    with connect() as con:
        con.executescript(SCHEMA)
        con.executescript(SEED)


def fetch_ai_agents() -> List[Dict[str, Any]]:
    with connect() as con:
        con.row_factory = sqlite3.Row
        rows = con.execute("SELECT * FROM ai_agents ORDER BY name").fetchall()
        return [dict(r) for r in rows]


def fetch_humans() -> List[Dict[str, Any]]:
    with connect() as con:
        con.row_factory = sqlite3.Row
        rows = con.execute("SELECT * FROM human_providers ORDER BY name").fetchall()
        return [dict(r) for r in rows]
