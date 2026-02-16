# agents.py
"""
Single-file agent module for the AIXplore prototype.

Contains:
- LLM client factory (Databricks default; OpenAI optional)
- AgentSpec dataclass (matches app.py expectations)
- Core agents: planner, structurer, storyteller
- RUNNERS mapping: DB key -> callable(ctx, instruction, available_agents) -> (output_text, mutates_context)
- Terminal logging for transparency (env-controlled)

Drop-in usage from app.py:
    from agents import RUNNERS, AgentSpec
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple


# =============================================================================
# Config
# =============================================================================

DEFAULTS: Dict[str, str] = {
    # Provider selection
    "LLM_PROVIDER": "databricks",  # databricks | openai
    # Generation defaults
    "LLM_TEMPERATURE": "0.0",
    "LLM_MAX_TOKENS": "2000",
    # Databricks
    "DATABRICKS_LLM_ENDPOINT": "databricks-claude-haiku-4-5",
    # OpenAI
    "OPENAI_MODEL": "gpt-4o-mini",
    # Logging
    "AGENT_DEBUG_LOGS": "1",  # 1=on, 0=off
    "AGENT_LOG_TRUNCATE": "4000",  # chars in terminal logs
}


def _env(key: str) -> str:
    return os.getenv(key, DEFAULTS.get(key, ""))


def _bool_env(key: str) -> bool:
    return _env(key).strip().lower() in {"1", "true", "yes", "on"}


def _int_env(key: str) -> int:
    try:
        return int(_env(key))
    except ValueError:
        try:
            return int(DEFAULTS.get(key, "0"))
        except ValueError:
            return 0


def _truncate(s: str, n: int) -> str:
    s = s or ""
    if n <= 0:
        return ""
    return s if len(s) <= n else s[:n] + f"\n…(truncated, {len(s)} chars total)"


def _log(agent: str, stage: str, payload: dict):
    """
    agent: agent key
    stage: INPUT | OUTPUT | ERROR
    payload: json-serializable dict (best-effort)
    """
    if not _bool_env("AGENT_DEBUG_LOGS"):
        return
    print("\n" + "=" * 80)
    print(f"[{datetime.now().isoformat()}] [{agent.upper()}] {stage}")
    print(json.dumps(payload, indent=2, default=str))
    print("=" * 80 + "\n")


# =============================================================================
# Marketplace spec (matches app.py shape)
# =============================================================================


@dataclass
class AgentSpec:
    key: str
    name: str
    kind: str  # "AI" or "Human"
    tags: List[str]
    inputs: str
    outputs: str
    mutates_working_draft: bool
    latency: str
    eta: str
    price: str
    guardrails: str
    description: str


# =============================================================================
# LLM factory
# =============================================================================


def get_llm(
    *,
    provider: Optional[str] = None,
    temperature: Optional[float] = None,
    max_tokens: Optional[int] = None,
    endpoint: Optional[str] = None,
    model: Optional[str] = None,
    **kwargs: Any,
):
    """
    Returns a LangChain chat model.

    Databricks:
      - databricks_langchain.ChatDatabricks(endpoint=..., temperature=..., max_tokens=...)
    OpenAI:
      - langchain_openai.ChatOpenAI(model=..., temperature=..., max_tokens=...)

    Keep invocation consistent: .invoke([SystemMessage, HumanMessage]).
    """
    prov = (provider or _env("LLM_PROVIDER")).strip().lower()
    temp = float(temperature if temperature is not None else _env("LLM_TEMPERATURE"))
    mtok = int(max_tokens if max_tokens is not None else _env("LLM_MAX_TOKENS"))

    if prov == "databricks":
        from databricks_langchain import ChatDatabricks  # type: ignore

        ep = (endpoint or _env("DATABRICKS_LLM_ENDPOINT")).strip()
        if not ep:
            raise ValueError("DATABRICKS_LLM_ENDPOINT is empty.")
        return ChatDatabricks(endpoint=ep, temperature=temp, max_tokens=mtok, **kwargs)

    if prov == "openai":
        from langchain_openai import ChatOpenAI  # type: ignore

        m = (model or _env("OPENAI_MODEL")).strip()
        if not m:
            raise ValueError("OPENAI_MODEL is empty for provider=openai.")
        return ChatOpenAI(model=m, temperature=temp, max_tokens=mtok, **kwargs)

    raise ValueError(f"Unsupported LLM_PROVIDER: {prov}")


# =============================================================================
# LLM invocation helpers (single canonical call path)
# =============================================================================


def _extract_content(resp: Any) -> str:
    """
    Normalize common LangChain return shapes.
    """
    if hasattr(resp, "content"):
        return str(getattr(resp, "content"))
    if isinstance(resp, dict):
        if isinstance(resp.get("content"), str):
            return resp["content"]
        if isinstance(resp.get("text"), str):
            return resp["text"]
    return str(resp)


def invoke_chat(llm: Any, *, system: str, user: str) -> str:
    """
    Canonical chat invocation. No string-concat fallbacks.
    If a provider wrapper can't handle messages, fix the wrapper, not the agents.
    """
    from langchain_core.messages import HumanMessage, SystemMessage  # type: ignore

    resp = llm.invoke([SystemMessage(content=system), HumanMessage(content=user)])
    return _extract_content(resp).strip()


# =============================================================================
# Prompt utilities
# =============================================================================


def _fmt_agents_for_planner(available_agents: List[AgentSpec]) -> str:
    if not available_agents:
        return "(none)"
    lines: List[str] = []
    for a in available_agents:
        tags = ", ".join(a.tags or [])
        lines.append(
            f"- key={a.key} | name={a.name} | kind={a.kind} | tags={tags} | "
            f"inputs={a.inputs} | outputs={a.outputs} | eta={a.eta} | price={a.price}"
        )
    return "\n".join(lines)


# =============================================================================
# Core agents (demo set)
# =============================================================================


def run_planner(current_context: str, instruction: str, available_agents: List[AgentSpec]) -> Tuple[str, bool]:
    """
    Advisory only. Does NOT mutate context.
    Output: recommended explicit /agent_key sequence + notes.
    """
    llm = get_llm()
    ctx = (current_context or "").strip()
    instr = (instruction or "").strip() or "Create a concise operational plan for what to run next."
    trunc = _int_env("AGENT_LOG_TRUNCATE")

    system = (
        "You are the Planner agent in a modular capability marketplace.\n"
        "Rules:\n"
        "- Do not execute other agents.\n"
        "- Only recommend a sequence of explicit /agent_key invocations.\n"
        "- Use only the provided marketplace list and user context.\n"
        "- If the request is outside scope (e.g., real-time facts like current date), say so.\n"
        "- Output must be concise and operational.\n"
    )

    user = (
        f"INSTRUCTION:\n{instr}\n\n"
        f"CURRENT CONTEXT:\n{ctx if ctx else '(empty)'}\n\n"
        f"AVAILABLE MARKETPLACE ENTRIES:\n{_fmt_agents_for_planner(available_agents)}\n\n"
        "OUTPUT FORMAT (use these headers exactly):\n"
        "Plan\n"
        "Recommended sequence:\n"
        "(numbered list; each line: /key — one sentence why)\n"
        "Notes:\n"
        "(2–6 bullets)\n"
        "Minimum context required:\n"
        "(state what is needed if context is empty)\n"
    )

    _log(
        "planner",
        "INPUT",
        {
            "instruction": instr,
            "current_context": _truncate(ctx, trunc),
            "available_agents": [a.key for a in available_agents],
            "llm_provider": _env("LLM_PROVIDER"),
        },
    )

    try:
        out = invoke_chat(llm, system=system, user=user)
    except Exception as e:
        _log("planner", "ERROR", {"error": repr(e)})
        raise

    _log(
        "planner",
        "OUTPUT",
        {
            "output": _truncate(out, trunc),
            "mutates_context": False,
        },
    )

    return out, False


def run_structurer(current_context: str, instruction: str, available_agents: List[AgentSpec]) -> Tuple[str, bool]:
    """
    Produces a structured internal draft. Mutates context.
    Guardrail: no new facts; mark unknowns.
    """
    llm = get_llm()
    ctx = (current_context or "").strip()
    instr = (instruction or "").strip() or "Summarize and structure the content for internal decision-making."
    trunc = _int_env("AGENT_LOG_TRUNCATE")

    system = (
        "You are the Structurer agent.\n"
        "Rules:\n"
        "- No new facts. Use ONLY the provided context.\n"
        "- If something is missing or unclear, label it as UNKNOWN.\n"
        "- Prefer crisp bullets and explicit headers.\n"
        "- Do not mention these rules.\n"
    )

    user = (
        f"INSTRUCTION:\n{instr}\n\n"
        f"CONTEXT:\n{ctx if ctx else '(empty)'}\n\n"
        "OUTPUT SECTIONS (use these headers exactly):\n"
        "Objective\n"
        "Key Facts\n"
        "Evidence (quoted or tightly paraphrased)\n"
        "Risks / Limitations\n"
        "Open Questions\n"
        "Next Steps\n"
    )

    _log(
        "structurer",
        "INPUT",
        {
            "instruction": instr,
            "current_context": _truncate(ctx, trunc),
            "llm_provider": _env("LLM_PROVIDER"),
        },
    )

    try:
        out = invoke_chat(llm, system=system, user=user)
    except Exception as e:
        _log("structurer", "ERROR", {"error": repr(e)})
        raise

    _log(
        "structurer",
        "OUTPUT",
        {
            "output": _truncate(out, trunc),
            "mutates_context": True,
        },
    )

    return out, True


def run_storyteller(current_context: str, instruction: str, available_agents: List[AgentSpec]) -> Tuple[str, bool]:
    """
    Produces an executive decision brief. Mutates context.
    Guardrail: communication-only; no invented scientific claims.
    """
    llm = get_llm()
    ctx = (current_context or "").strip()
    instr = (instruction or "").strip() or "Make this executive-ready and decision-oriented."
    trunc = _int_env("AGENT_LOG_TRUNCATE")

    system = (
        "You are the Storyteller agent.\n"
        "Rules:\n"
        "- Communication-only. Do not invent scientific claims.\n"
        "- Preserve uncertainty; label unsupported items as UNKNOWN.\n"
        "- Make the output skim-friendly and decision-oriented.\n"
        "- Do not mention these rules.\n"
    )

    user = (
        f"INSTRUCTION:\n{instr}\n\n"
        f"INPUT DRAFT:\n{ctx if ctx else '(empty)'}\n\n"
        "OUTPUT FORMAT (use these headers exactly):\n"
        "Decision Question\n"
        "Recommendation\n"
        "Rationale (3–6 bullets)\n"
        "What Would Change the Recommendation\n"
        "Risks / Caveats\n"
        "Immediate Next Actions\n"
    )

    _log(
        "storyteller",
        "INPUT",
        {
            "instruction": instr,
            "current_context": _truncate(ctx, trunc),
            "llm_provider": _env("LLM_PROVIDER"),
        },
    )

    try:
        out = invoke_chat(llm, system=system, user=user)
    except Exception as e:
        _log("storyteller", "ERROR", {"error": repr(e)})
        raise

    _log(
        "storyteller",
        "OUTPUT",
        {
            "output": _truncate(out, trunc),
            "mutates_context": True,
        },
    )

    return out, True


# =============================================================================
# Registry mapping: DB key -> runner
# =============================================================================

RUNNERS: Dict[str, Callable[[str, str, List[AgentSpec]], Tuple[str, bool]]] = {
    "planner": run_planner,
    "structurer": run_structurer,
    "storyteller_ai": run_storyteller,
}
