import io
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

import pandas as pd
import streamlit as st
from docx import Document

from db import init_db, fetch_ai_agents, fetch_humans

from dotenv import load_dotenv

load_dotenv()

try:
    from agents import RUNNERS, AgentSpec  # pulls both registry + spec
except Exception:
    RUNNERS = None


# ----------------------------
# Utilities: DOCX read/write
# ----------------------------


def docx_to_text(file_bytes: bytes) -> str:
    doc = Document(io.BytesIO(file_bytes))
    paras = [p.text for p in doc.paragraphs if p.text is not None]
    return "\n".join([p for p in paras if p.strip()])


def text_to_docx_bytes(text: str, title: Optional[str] = None) -> bytes:
    doc = Document()
    if title:
        doc.add_heading(title, level=1)
    for line in text.splitlines():
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def now_ts() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


# ----------------------------
# Data models
# ----------------------------


@dataclass
class Receipt:
    ts: str
    agent_key: str
    agent_name: str
    kind: str
    input_summary: str
    output_artifact: str


def safe_get(state: dict, k: str, default):
    if k not in state:
        state[k] = default
    return state[k]


# ----------------------------
# Agent implementations (fallback if agents/registry.py not present)
# ----------------------------


def planner_agent(current_context: str, instruction: str, available_agents: List[AgentSpec]) -> str:
    agents_by_tag = {a.key: ", ".join(a.tags) for a in available_agents}
    has_text = bool(current_context.strip())
    instr = instruction.strip() or "Create a clear decision-ready internal brief."

    steps = []
    if has_text:
        if any(a.key == "structurer" for a in available_agents):
            steps.append(("structurer", "Normalize and extract key facts into a structured draft."))
        if any(a.key == "storyteller" for a in available_agents):
            steps.append(("storyteller", "Convert structured draft into a decision-ready brief with clear framing."))
        if not steps:
            steps.append(("planner", "No downstream agents available; add agents to the marketplace registry."))
    else:
        steps.append(("planner", "First capture task context as text or attach an artifact; then rerun."))

    out = []
    out.append("Planner Output (orchestration plan)")
    out.append(f"Instruction: {instr}")
    out.append("")
    out.append("Recommended sequence")
    for i, (k, why) in enumerate(steps, start=1):
        agent_name = next((a.name for a in available_agents if a.key == k), k)
        out.append(f"{i}) Hire {agent_name} (/{k}) — {why}")
    out.append("")
    out.append("Available agents (tags)")
    for a in available_agents:
        out.append(f"- {a.name} (/{a.key}) — {agents_by_tag.get(a.key, '')}")
    out.append("")
    out.append("Notes")
    out.append("- Planner does not change the current context.")
    out.append("- Each agent is independently callable; selection is user-controlled.")
    return "\n".join(out)


def structuring_agent(current_context: str, instruction: str) -> str:
    instr = instruction.strip() or "Summarize and structure the content for internal decision-making."
    lines = [ln.strip() for ln in current_context.splitlines() if ln.strip()]

    findings = []
    for ln in lines:
        low = ln.lower()
        if any(ch.isdigit() for ch in ln) or any(
            k in low for k in ["increase", "decrease", "reduction", "tox", "adverse", "efficacy", "dose", "pk", "pd"]
        ):
            findings.append(ln)
        if len(findings) >= 8:
            break
    if not findings:
        findings = lines[:6] if lines else ["(No extractable findings from empty input.)"]

    return "\n".join(
        [
            "Objective",
            f"- {instr}",
            "",
            "Method (as stated in source)",
            "- (Summarize from the provided context; prototype does not infer missing details.)",
            "",
            "Results (facts pulled from provided context)",
            *[f"- {f}" for f in findings],
            "",
            "Risks / Limitations (from provided context)",
            "- (List uncertainties, caveats, missing controls, tolerability concerns.)",
            "",
            "Recommendation (communication-only)",
            "- (State the decision being requested and the minimum additional info needed.)",
            "",
            "Next steps",
            "- (List 2–3 concrete follow-ups.)",
        ]
    )


def storytelling_agent(current_context: str, instruction: str) -> str:
    instr = instruction.strip() or "Make this executive-ready and decision-oriented."
    header = "Decision Brief (communication-focused; not a scientific review)"
    framing = [
        "Instruction",
        f"- {instr}",
        "",
        "Decision question",
        "- What decision is being asked, and what evidence supports it?",
        "",
        "Key points (skim-friendly)",
        "- What was tested (one sentence).",
        "- What changed (top 3 observations).",
        "- What is uncertain (top 3 limitations).",
        "",
        "Recommendation (communication-only)",
        "- Proposed next action and what would change the recommendation.",
        "",
    ]
    return "\n".join([header, "", *framing, "Working draft", current_context])


def default_runners() -> Dict[str, Callable]:
    # Signature: (current_context, instruction, available_agents) -> (output_text, mutates_context)
    def run_planner(ctx: str, instr: str, agents: List[AgentSpec]) -> Tuple[str, bool]:
        return planner_agent(ctx, instr, agents), False

    def run_structurer(ctx: str, instr: str, agents: List[AgentSpec]) -> Tuple[str, bool]:
        return structuring_agent(ctx, instr), True

    def run_storyteller(ctx: str, instr: str, agents: List[AgentSpec]) -> Tuple[str, bool]:
        return storytelling_agent(ctx, instr), True

    return {
        "planner": run_planner,
        "structurer": run_structurer,
        "storyteller_ai": run_storyteller,
    }


# ----------------------------
# State
# ----------------------------


def init_state():
    safe_get(st.session_state, "messages", [])
    safe_get(st.session_state, "receipts", [])
    safe_get(st.session_state, "raw_doc_text", "")
    safe_get(st.session_state, "working_draft", "")
    safe_get(st.session_state, "artifacts", {})
    safe_get(st.session_state, "artifact_counter", 0)
    safe_get(st.session_state, "hired_cart", [])  # list of dicts: {key,name,kind,price,eta}


def add_message(role: str, content: str):
    st.session_state.messages.append({"role": role, "content": content})


def new_artifact(label: str, text: str) -> str:
    st.session_state.artifact_counter += 1
    artifact_id = f"a{st.session_state.artifact_counter:03d}"
    st.session_state.artifacts[artifact_id] = {
        "label": label,
        "text": text,
        "docx_bytes": text_to_docx_bytes(text, title=label),
    }
    return artifact_id


def add_receipt(agent: AgentSpec, input_summary: str, artifact_id: str):
    st.session_state.receipts.append(
        Receipt(
            ts=now_ts(),
            agent_key=agent.key,
            agent_name=agent.name,
            kind=agent.kind,
            input_summary=input_summary,
            output_artifact=artifact_id,
        )
    )


def parse_price_usd(price_str: str) -> float:
    if not price_str:
        return 0.0
    s = price_str.strip().replace(",", "")
    if s.startswith("$"):
        s = s[1:]
    try:
        return float(s)
    except ValueError:
        return 0.0


def cart_total_cost_usd() -> float:
    return sum(parse_price_usd(x.get("price", "$0")) for x in st.session_state.hired_cart)


def add_to_cart_item(key: str, name: str, kind: str, price: str, eta: str):
    item = {"key": key, "name": name, "kind": kind, "price": price, "eta": eta}
    if not any(x["key"] == item["key"] for x in st.session_state.hired_cart):
        st.session_state.hired_cart.append(item)


def remove_from_cart(key: str):
    st.session_state.hired_cart = [x for x in st.session_state.hired_cart if x["key"] != key]


# ----------------------------
# DB -> specs
# ----------------------------


def rows_to_agents(rows: List[dict]) -> List[AgentSpec]:
    out: List[AgentSpec] = []
    for r in rows:
        out.append(
            AgentSpec(
                key=r["key"],
                name=r["name"],
                kind=r["kind"],
                tags=[t.strip() for t in (r.get("tags") or "").split(",") if t.strip()],
                inputs=r["inputs"],
                outputs=r["outputs"],
                mutates_working_draft=bool(r["mutates"]),
                latency=r["latency"],
                eta=r["eta"],
                price=r["price"],
                guardrails=r["guardrails"],
                description=r["description"],
            )
        )
    return out


# ----------------------------
# Commands
# ----------------------------


def parse_command(user_text: str) -> Dict[str, str]:
    txt = (user_text or "").strip()
    if not txt.startswith("/"):
        return {"cmd": "chat", "arg": txt}
    parts = txt.split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""
    return {"cmd": cmd, "arg": arg}


# ----------------------------
# UI
# ----------------------------

st.set_page_config(page_title="AIXplore Agent Marketplace Prototype", layout="wide")
st.markdown(
    """
<style>
header {visibility: hidden;}
.block-container { padding-top: 0.4rem; }
</style>
""",
    unsafe_allow_html=True,
)

init_state()
init_db()

# Header
st.markdown(
    """
<style>
.custom-header {
    background: linear-gradient(90deg, #1F2A44 0%, #273B66 100%);
    padding: 22px 26px;
    border-radius: 14px;
    margin-bottom: 18px;
}
.custom-header h1 {
    color: white;
    margin: 0;
    font-size: 32px;
    font-weight: 700;
}
.custom-header p {
    color: rgba(255,255,255,0.75);
    margin: 6px 0 0 0;
    font-size: 14px;
}
</style>

<div class="custom-header">
    <h1>AIXplore: User-Driven Agent Marketplace (Prototype)</h1>
    <p>Modular AI & Human capability orchestration for R&D workflows</p>
</div>
""",
    unsafe_allow_html=True,
)

# Pull marketplaces from DB
ai_rows = fetch_ai_agents()
human_rows = fetch_humans()

agent_specs_all = rows_to_agents(ai_rows)
# AI marketplace should only show AI entries
agent_specs_ai = [a for a in agent_specs_all if a.kind.strip().lower() == "ai"]

agents_by_key: Dict[str, AgentSpec] = {a.key: a for a in agent_specs_all}

# Runner mapping (DB key -> execution)
runners = RUNNERS if isinstance(RUNNERS, dict) else default_runners()

# Top: upload + hired summary
with st.container():
    left_top, right_top = st.columns([2, 2])

    with left_top:
        up = st.file_uploader("Attach artifact (optional)", type=["docx"], key="doc_uploader")
        load = st.button("Load artifact", use_container_width=True)
        if load:
            if up is not None:
                try:
                    raw = docx_to_text(up.getvalue())
                    st.session_state.raw_doc_text = raw
                    st.session_state.working_draft = raw
                    add_message("assistant", f"Loaded artifact. Characters: {len(raw)}")
                except Exception as e:
                    add_message("assistant", f"Failed to load docx: {e}")
            else:
                add_message("assistant", "No artifact selected.")

    with right_top:
        hdr_l, hdr_r = st.columns([0.72, 0.28])
        with hdr_l:
            st.subheader("Hired Agents / Humans")
        with hdr_r:
            total = cart_total_cost_usd()
            st.markdown(
                f"""
                <div style="text-align:right; font-size:20px; font-weight:800; color:#1b8f3a; padding-top:10px;">
                    Total Cost: ${total:,.0f}
                </div>
                """,
                unsafe_allow_html=True,
            )

        if not st.session_state.hired_cart:
            st.caption("No hires yet.")
        else:
            for item in st.session_state.hired_cart:
                is_human = item["kind"].strip().lower() == "human"
                color = "#8a0051" if is_human else "#efab00"  # Human blue, AI purple
                label = f"{item['name']} • {item['price']} • ETA: {item.get('eta','N/A')}"

                row = st.columns([0.86, 0.14])
                with row[0]:
                    st.markdown(
                        f"""
                        <div style="
                            border: 1px solid {color};
                            color: {color};
                            padding: 10px 12px;
                            border-radius: 10px;
                            font-weight: 600;
                            background: rgba(0,0,0,0.02);
                            ">
                            {label}
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                with row[1]:
                    if st.button("✕", key=f"remove_{item['key']}", use_container_width=True):
                        remove_from_cart(item["key"])
                        st.rerun()

        if st.button("Clear session", use_container_width=True):
            st.session_state.messages = []
            st.session_state.receipts = []
            st.session_state.hired_cart = []
            st.session_state.raw_doc_text = ""
            st.session_state.working_draft = ""
            st.session_state.artifacts = {}
            st.session_state.artifact_counter = 0
            st.rerun()

# Marketplaces directly under top section
with st.expander("AI Agent Marketplace", expanded=False):
    df_agents = pd.DataFrame(
        [
            {
                "Agent": a.name,
                "Type": a.kind,
                "Tags": ", ".join(a.tags),
                "Inputs": a.inputs,
                "Outputs": a.outputs,
                "Latency": a.latency,
                "ETA": a.eta,
                "Price": a.price,
                "Guardrails": a.guardrails,
                "Invoke": f"/{a.key}",
            }
            for a in agent_specs_ai
        ]
    )
    st.dataframe(df_agents, use_container_width=True, hide_index=True)

    st.caption("Hire here (adds to cart). Execute explicitly in Console via /agent_key ...")

    choices = [a.name for a in agent_specs_ai]
    selected_name = st.selectbox("Select agent to hire", choices, index=0, key="ai_agent_hire_select")
    if st.button("Hire selected agent", use_container_width=True, key="hire_selected_ai_agent"):
        agent = next(a for a in agent_specs_ai if a.name == selected_name)
        add_to_cart_item(agent.key, agent.name, agent.kind, agent.price, agent.eta)
        add_message("assistant", f"Hired: {agent.name}. Invoke explicitly with **/{agent.key} <instruction>**.")
        st.rerun()

with st.expander("Human Marketplace", expanded=False):
    humans_df = pd.DataFrame(human_rows)  # expects columns: key,name,specialty,price,eta,tags
    if not humans_df.empty:
        display_df = humans_df.rename(
            columns={"name": "Name", "specialty": "Specialty", "price": "Price", "eta": "ETA", "tags": "Tags"}
        )
        st.dataframe(
            display_df[["Name", "Specialty", "Price", "ETA", "Tags"]], use_container_width=True, hide_index=True
        )

        st.caption("Prototype: hiring is synchronous; production would be async with SLA + internal chargeback.")

        choice = st.selectbox("Select human expert to hire", display_df["Name"].tolist(), key="human_hire_select")
        if st.button("Hire selected human", use_container_width=True, key="hire_selected_human"):
            row = display_df.loc[display_df["Name"] == choice].iloc[0]

            human_key = str(row.get("key", f"human:{choice}"))
            human_name = str(choice)
            human_specialty = str(row.get("Specialty", ""))
            human_price = str(row.get("Price", ""))
            human_eta = str(row.get("ETA", ""))

            add_to_cart_item(human_key, human_name, "Human", human_price, human_eta)

            work_order = "\n".join(
                [
                    "Work Order Created",
                    f"Provider: {human_name}",
                    f"Scope: {human_specialty}",
                    f"ETA: {human_eta}",
                    f"Cost: {human_price}",
                    "Status: Queued",
                    "",
                    "Expedite Option Available:",
                    "→ **/storyteller_ai** — AI Storytelling Rewrite Agent (Instant, $0)",
                ]
            )

            # Optional: store as artifact so it appears in receipts/downloads
            artifact_id = new_artifact(f"Work order: {human_name}", work_order)

            add_message("assistant", work_order)

            # Optional: add a receipt entry for the hire event (shows in right panel)
            # Uses a minimal AgentSpec-shaped object so your receipt renderer stays unchanged.
            try:
                hire_spec = AgentSpec(
                    key=human_key,
                    name=human_name,
                    kind="Human",
                    tags=[],
                    inputs="work_order",
                    outputs="queued_job",
                    mutates_working_draft=False,
                    latency="N/A",
                    eta=human_eta,
                    price=human_price,
                    guardrails="N/A",
                    description=human_specialty,
                )
                add_receipt(hire_spec, f"Hire: {human_name} | ETA: {human_eta} | Cost: {human_price}", artifact_id)
            except Exception:
                pass

            st.rerun()

    else:
        st.caption("No humans found in registry.")

st.divider()

# Main layout: console + receipts
_, center, right = st.columns([0.05, 0.70, 0.25])

with center:
    st.subheader("Console")

    for m in st.session_state.messages:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])

    user_input = st.chat_input("Commands: /planner <instruction>, /structurer <optional>, /storyteller <optional>")
    if user_input:
        add_message("user", user_input)
        parsed = parse_command(user_input)
        cmd = parsed["cmd"]
        arg = parsed["arg"]

        if cmd == "chat":
            # Treat plain text as context input (no extra UI)
            if parsed["arg"].strip():
                st.session_state.working_draft = (
                    (st.session_state.working_draft + "\n\n" + parsed["arg"]).strip()
                    if st.session_state.working_draft
                    else parsed["arg"].strip()
                )
                add_message(
                    "assistant",
                    "Added text to current context. Run /planner <instruction> or a specific agent command.",
                )
            else:
                add_message(
                    "assistant", "Paste context text here or attach an artifact, then run /planner <instruction>."
                )

        else:
            agent_key = cmd.lstrip("/")
            if agent_key not in agents_by_key:
                add_message("assistant", f"Unknown agent key: {agent_key}. Add it to the marketplace registry.")
            elif agent_key not in runners:
                add_message("assistant", f"No runner implemented for: {agent_key}. Add it to agents.py RUNNERS.")
            else:
                if not st.session_state.working_draft.strip() and agent_key in ["structurer", "storyteller"]:
                    add_message("assistant", "No current context. Attach a .docx or paste text into the console.")
                else:
                    agent = agents_by_key[agent_key]
                    output_text, mutates = runners[agent_key](st.session_state.working_draft, arg, agent_specs_all)  # type: ignore

                    label = f"{agent.name} output"
                    artifact_id = new_artifact(label, output_text)

                    output_text = f"**{agent.name}**\n\n" + output_text

                    add_message("assistant", output_text)
                    add_receipt(
                        agent,
                        f"Inputs: current_context + instruction='{arg or ''}' | Mutates: {'Yes' if mutates else 'No'}",
                        artifact_id,
                    )

                    if mutates:
                        st.session_state.working_draft = output_text
        st.rerun()

    st.subheader("Current Context")
    st.text_area("Current Context", value=st.session_state.working_draft, height=280, label_visibility="collapsed")

    if st.session_state.working_draft.strip():
        docx_bytes = text_to_docx_bytes(st.session_state.working_draft, title="Current Context Output")
        st.download_button(
            "Download current context as Word (.docx)",
            data=docx_bytes,
            file_name="current_context_output.docx",
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            use_container_width=True,
        )

with right:
    st.subheader("Run Receipts")
    receipts: List[Receipt] = st.session_state.receipts
    if not receipts:
        st.caption("No agent runs yet.")
    else:
        for r in reversed(receipts[-12:]):
            with st.container(border=True):
                st.markdown(f"**{r.agent_name}** ({r.kind})")
                st.caption(r.ts)
                st.write(r.input_summary)

                art = st.session_state.artifacts.get(r.output_artifact)
                if art:
                    with st.expander("Output preview", expanded=False):
                        st.text(art["text"][:1200] + ("…" if len(art["text"]) > 1200 else ""))

                    st.download_button(
                        "Download output (.docx)",
                        data=art["docx_bytes"],
                        file_name=f"{r.output_artifact}_{art['label'].replace(' ', '_').lower()}.docx",
                        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        use_container_width=True,
                        key=f"dl_{r.output_artifact}",
                    )
