"""
Marketing / Sales Multi-Agent System
======================================
- LeadQualificationAgent: scores inbound leads using CRM data
- OutreachAgent: drafts personalized emails based on the lead's profile
- NegotiationAgent: handles pricing questions within defined guardrails
- OrchestratorAgent: routes the lead between agents and decides when to hand
  off to a human sales rep

All agents read/write a single shared LeadState object (the "shared state
schema"), and the Orchestrator is the only agent that decides state
transitions (a simple, inspectable routing/handoff policy rather than free-
for-all agent-to-agent calls).

Run:
    export OPENROUTER_API_KEY=sk-or-v1-...   # optional, omit for mock mode (free key: https://openrouter.ai/keys)
    python agents.py
"""

import argparse
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import crm_data
from llm_client import LLMClient, extract_json_value

# ---------------------------------------------------------------------------
# Shared state schema
# ---------------------------------------------------------------------------


@dataclass
class LeadState:
    lead_id: str
    # new -> qualified/disqualified -> outreach_sent -> negotiating -> won/lost/human_handoff
    stage: str = "new"
    score: int = 0
    score_reasoning: str = ""
    outreach_email: str = ""
    negotiation_log: list = field(default_factory=list)  # [{question, answer}]
    handoff_reason: str = ""
    history: list = field(default_factory=list)  # audit trail of every agent action

    def log(self, agent: str, action: str, detail: str = ""):
        self.history.append(
            {"agent": agent, "action": action, "detail": detail, "stage_after": self.stage}
        )


# ---------------------------------------------------------------------------
# Guardrails (would live in config/DB in production)
# ---------------------------------------------------------------------------

GUARDRAILS = {
    "list_price_usd": 1200,
    "min_price_usd": 900,  # negotiation agent may never go below this without a human
    "max_discount_pct_auto": 25,  # can auto-approve up to this discount
    "qualification_score_threshold": 60,
}


# ---------------------------------------------------------------------------
# Lead Qualification Agent
# ---------------------------------------------------------------------------

QUALIFY_SYSTEM = """You are the Lead Qualification Agent. Given CRM data about an inbound lead,
score it 0-100 on likelihood to convert (consider company size, industry fit,
engagement signals, budget signals). Respond with ONLY JSON:
{"score": <int 0-100>, "reasoning": "2-3 sentences"}"""


def _mock_qualification(crm: dict) -> dict:
    """Deterministic offline heuristic (labelled mock, NOT an LLM score).

    Replaces the old behaviour where every mock lead silently scored 50
    and was disqualified, making the demo misleading.
    """
    score = 10
    score += min(30, int(crm.get("employees", 0)) // 10)
    score += min(30, int(crm.get("website_visits_30d", 0)) * 2)
    score += 15 if crm.get("downloaded_whitepaper") else 0
    score += 15 if "pricing" in str(crm.get("budget_signal", "")) else 0
    return {
        "score": max(0, min(100, score)),
        "reasoning": "[MOCK heuristic: employees/visits/whitepaper/budget-signal rules]",
    }


def qualify_lead(llm: LLMClient, state: LeadState):
    crm = crm_data.get_crm_record(state.lead_id)
    if getattr(llm, "mock", False):
        result = _mock_qualification(crm)
        state.score = result["score"]
        state.score_reasoning = result["reasoning"]
        state.log("LeadQualificationAgent", "scored", f"score={state.score} (mock)")
        return result
    text = llm.complete(QUALIFY_SYSTEM, json.dumps(crm), max_tokens=400)
    result = extract_json_value(text)
    if not isinstance(result, dict) or not isinstance(result.get("score"), (int, float)):
        result = {"score": 50, "reasoning": text}
    # Clamp/validate untrusted model output before it drives routing decisions.
    result = {
        "score": max(0, min(100, int(result["score"]))),
        "reasoning": str(result.get("reasoning") or text),
    }
    state.score = result["score"]
    state.score_reasoning = result["reasoning"]
    state.log("LeadQualificationAgent", "scored", f"score={state.score}")
    return result


# ---------------------------------------------------------------------------
# Outreach Agent
# ---------------------------------------------------------------------------

OUTREACH_SYSTEM = """You are the Outreach Agent. Write a short, personalized cold outreach email
(under 150 words) to the lead based on their CRM profile. Reference something
specific about their company/industry. Include a clear, low-friction call to
action. Respond with ONLY the email body (with a 'Subject:' line first)."""


def draft_outreach(llm: LLMClient, state: LeadState):
    crm = crm_data.get_crm_record(state.lead_id)
    email = llm.complete(OUTREACH_SYSTEM, json.dumps(crm), max_tokens=400)
    state.outreach_email = email
    state.log("OutreachAgent", "drafted_email")
    return email


# ---------------------------------------------------------------------------
# Negotiation Agent — guardrailed pricing tool
# ---------------------------------------------------------------------------

NEGOTIATION_TOOLS = [
    {
        "name": "propose_price",
        "description": "Propose a price to the customer. Must respect the discount guardrail — "
        "calling this with a price below the allowed floor will be rejected.",
        "input_schema": {
            "type": "object",
            "properties": {
                "price_usd": {"type": "number"},
                "justification": {"type": "string"},
            },
            "required": ["price_usd", "justification"],
        },
    },
    {
        "name": "escalate_to_human",
        "description": (
            "Escalate this pricing conversation to a human sales rep "
            "because it exceeds your guardrails."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"reason": {"type": "string"}},
            "required": ["reason"],
        },
    },
]

NEGOTIATION_SYSTEM = f"""You are the Negotiation Agent. A lead is asking pricing questions.
List price is ${GUARDRAILS["list_price_usd"]}. You may offer discounts up to
{GUARDRAILS["max_discount_pct_auto"]}% automatically (floor: ${GUARDRAILS["min_price_usd"]}).
If the customer pushes for a price below the floor, or asks for custom
contract terms, use escalate_to_human instead of proposing a price. Use
propose_price for any in-guardrail offer. Always call exactly one tool."""


def handle_pricing_question(llm: LLMClient, state: LeadState, customer_question: str):
    outcome = {}

    def executor(name, tool_input):
        if name == "propose_price":
            try:
                price = float(tool_input.get("price_usd"))
            except (TypeError, ValueError):
                return "REJECTED: price_usd must be a number. Escalate instead."
            if price != price or price in (float("inf"), float("-inf")):  # NaN/inf guard
                return "REJECTED: price_usd must be finite. Escalate instead."
            floor = GUARDRAILS["min_price_usd"]
            if price < floor:
                outcome["result"] = {
                    "action": "escalate_to_human",
                    "reason": f"Proposed price ${price} below floor ${floor}",
                }
                return (
                    f"REJECTED: ${price} is below the guardrail floor of ${floor}. "
                    "You must escalate instead."
                )
            outcome["result"] = {
                "action": "propose_price",
                "price_usd": price,
                "justification": tool_input.get("justification", ""),
            }
            return "accepted"
        if name == "escalate_to_human":
            outcome["result"] = {
                "action": "escalate_to_human",
                "reason": tool_input.get("reason", ""),
            }
            return "escalation logged"
        return "unknown tool"

    final_text, transcript = llm.run_tool_loop(
        NEGOTIATION_SYSTEM, customer_question, NEGOTIATION_TOOLS, executor, max_turns=3
    )
    result = outcome.get(
        "result", {"action": "escalate_to_human", "reason": "no decision produced"}
    )
    state.negotiation_log.append({"question": customer_question, "outcome": result})
    state.log("NegotiationAgent", result["action"], json.dumps(result))
    return result


# ---------------------------------------------------------------------------
# Orchestrator — routing / handoff logic
# ---------------------------------------------------------------------------


def run_orchestrator(llm: LLMClient, lead_id: str, incoming_pricing_questions=None):
    state = LeadState(lead_id=lead_id)
    incoming_pricing_questions = incoming_pricing_questions or []

    print(f"\n=== Orchestrating lead {lead_id} ===")

    # 1. Qualify
    qualify_lead(llm, state)
    print(f"[Orchestrator] score={state.score} -> ", end="")
    if state.score < GUARDRAILS["qualification_score_threshold"]:
        state.stage = "disqualified"
        state.log("OrchestratorAgent", "route", "disqualified, no further action")
        print("DISQUALIFIED")
        return state

    state.stage = "qualified"
    print("QUALIFIED -> routing to Outreach")

    # 2. Outreach
    draft_outreach(llm, state)
    state.stage = "outreach_sent"
    print(f"[Orchestrator] outreach drafted, stage={state.stage}")

    # 3. Negotiation (simulate the lead replying with pricing questions)
    for q in incoming_pricing_questions:
        state.stage = "negotiating"
        result = handle_pricing_question(llm, state, q)
        print(f"[Orchestrator] pricing question '{q}' -> {result['action']}")
        if result["action"] == "escalate_to_human":
            state.stage = "human_handoff"
            state.handoff_reason = result["reason"]
            state.log("OrchestratorAgent", "handoff_to_human", state.handoff_reason)
            print(f"[Orchestrator] HANDOFF TO HUMAN: {state.handoff_reason}")
            return state

    state.stage = "negotiating_in_guardrails" if incoming_pricing_questions else "outreach_sent"
    state.log("OrchestratorAgent", "route", f"remains in {state.stage}, no handoff needed")
    return state


def state_to_dict(state: LeadState, mock_mode: bool | None = None):
    return {
        "mock_mode": mock_mode,
        "lead_id": state.lead_id,
        "stage": state.stage,
        "score": state.score,
        "score_reasoning": state.score_reasoning,
        "outreach_email": state.outreach_email,
        "negotiation_log": state.negotiation_log,
        "handoff_reason": state.handoff_reason,
        "history": state.history,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Marketing/Sales multi-agent demo")
    parser.add_argument("--output", default=str(Path(__file__).with_name("marketing_result.json")))
    args = parser.parse_args(argv)
    llm = LLMClient()

    print("### Scenario A: qualified lead, in-guardrail negotiation ###")
    state_a = run_orchestrator(
        llm, "LEAD-001", incoming_pricing_questions=["Can I get a 15% discount?"]
    )
    print(
        json.dumps(
            {
                "lead_id": state_a.lead_id,
                "stage": state_a.stage,
                "score": state_a.score,
                "negotiation_log": state_a.negotiation_log,
            },
            indent=2,
        )
    )

    print("\n### Scenario B: qualified lead, out-of-guardrail request -> human handoff ###")
    state_b = run_orchestrator(
        llm, "LEAD-002", incoming_pricing_questions=["I need it for $500, take it or leave it."]
    )
    print(
        json.dumps(
            {
                "lead_id": state_b.lead_id,
                "stage": state_b.stage,
                "score": state_b.score,
                "handoff_reason": state_b.handoff_reason,
            },
            indent=2,
        )
    )

    print("\n### Scenario C: low-quality lead -> disqualified early ###")
    state_c = run_orchestrator(llm, "LEAD-003")
    print(
        json.dumps(
            {"lead_id": state_c.lead_id, "stage": state_c.stage, "score": state_c.score}, indent=2
        )
    )

    payload = [state_to_dict(s, mock_mode=llm.mock) for s in (state_a, state_b, state_c)]
    Path(args.output).write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(
        f"\n[saved] {args.output} (used by dashboard.py); "
        f"generated_at={datetime.now(timezone.utc).isoformat()}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
