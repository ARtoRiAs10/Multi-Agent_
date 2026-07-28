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

import json
import re
from dataclasses import dataclass, field
from llm_client import LLMClient
import crm_data


# ---------------------------------------------------------------------------
# Shared state schema
# ---------------------------------------------------------------------------

@dataclass
class LeadState:
    lead_id: str
    stage: str = "new"                  # new -> qualified/disqualified -> outreach_sent -> negotiating -> won/lost/human_handoff
    score: int = 0
    score_reasoning: str = ""
    outreach_email: str = ""
    negotiation_log: list = field(default_factory=list)   # [{question, answer}]
    handoff_reason: str = ""
    history: list = field(default_factory=list)           # audit trail of every agent action

    def log(self, agent: str, action: str, detail: str = ""):
        self.history.append({"agent": agent, "action": action, "detail": detail, "stage_after": self.stage})


# ---------------------------------------------------------------------------
# Guardrails (would live in config/DB in production)
# ---------------------------------------------------------------------------

GUARDRAILS = {
    "list_price_usd": 1200,
    "min_price_usd": 900,          # negotiation agent may never go below this without a human
    "max_discount_pct_auto": 25,   # can auto-approve up to this discount
    "qualification_score_threshold": 60,
}


# ---------------------------------------------------------------------------
# Lead Qualification Agent
# ---------------------------------------------------------------------------

QUALIFY_SYSTEM = """You are the Lead Qualification Agent. Given CRM data about an inbound lead,
score it 0-100 on likelihood to convert (consider company size, industry fit,
engagement signals, budget signals). Respond with ONLY JSON:
{"score": <int 0-100>, "reasoning": "2-3 sentences"}"""


def qualify_lead(llm: LLMClient, state: LeadState):
    crm = crm_data.get_crm_record(state.lead_id)
    text = llm.complete(QUALIFY_SYSTEM, json.dumps(crm), max_tokens=400)
    m = re.search(r"\{.*\}", text, re.DOTALL)
    try:
        result = json.loads(m.group(0)) if m else None
    except Exception:
        result = None
    if result is None:
        result = {"score": 50, "reasoning": text}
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
        "description": "Escalate this pricing conversation to a human sales rep because it exceeds your guardrails.",
        "input_schema": {
            "type": "object",
            "properties": {"reason": {"type": "string"}},
            "required": ["reason"],
        },
    },
]

NEGOTIATION_SYSTEM = f"""You are the Negotiation Agent. A lead is asking pricing questions.
List price is ${GUARDRAILS['list_price_usd']}. You may offer discounts up to
{GUARDRAILS['max_discount_pct_auto']}% automatically (floor: ${GUARDRAILS['min_price_usd']}).
If the customer pushes for a price below the floor, or asks for custom
contract terms, use escalate_to_human instead of proposing a price. Use
propose_price for any in-guardrail offer. Always call exactly one tool."""


def handle_pricing_question(llm: LLMClient, state: LeadState, customer_question: str):
    outcome = {}

    def executor(name, tool_input):
        if name == "propose_price":
            price = tool_input.get("price_usd", 0)
            floor = GUARDRAILS["min_price_usd"]
            if price < floor:
                outcome["result"] = {"action": "escalate_to_human", "reason": f"Proposed price ${price} below floor ${floor}"}
                return f"REJECTED: ${price} is below the guardrail floor of ${floor}. You must escalate instead."
            outcome["result"] = {"action": "propose_price", "price_usd": price, "justification": tool_input.get("justification", "")}
            return "accepted"
        if name == "escalate_to_human":
            outcome["result"] = {"action": "escalate_to_human", "reason": tool_input.get("reason", "")}
            return "escalation logged"
        return "unknown tool"

    final_text, transcript = llm.run_tool_loop(NEGOTIATION_SYSTEM, customer_question, NEGOTIATION_TOOLS, executor, max_turns=3)
    result = outcome.get("result", {"action": "escalate_to_human", "reason": "no decision produced"})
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
    qual = qualify_lead(llm, state)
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


def state_to_dict(state: LeadState):
    return {
        "lead_id": state.lead_id, "stage": state.stage, "score": state.score,
        "score_reasoning": state.score_reasoning, "outreach_email": state.outreach_email,
        "negotiation_log": state.negotiation_log, "handoff_reason": state.handoff_reason,
        "history": state.history,
    }


if __name__ == "__main__":
    llm = LLMClient()

    print("### Scenario A: qualified lead, in-guardrail negotiation ###")
    state_a = run_orchestrator(llm, "LEAD-001", incoming_pricing_questions=["Can I get a 15% discount?"])
    print(json.dumps({"lead_id": state_a.lead_id, "stage": state_a.stage, "score": state_a.score,
                       "negotiation_log": state_a.negotiation_log}, indent=2))

    print("\n### Scenario B: qualified lead, out-of-guardrail request -> human handoff ###")
    state_b = run_orchestrator(llm, "LEAD-002", incoming_pricing_questions=["I need it for $500, take it or leave it."])
    print(json.dumps({"lead_id": state_b.lead_id, "stage": state_b.stage, "score": state_b.score,
                       "handoff_reason": state_b.handoff_reason}, indent=2))

    print("\n### Scenario C: low-quality lead -> disqualified early ###")
    state_c = run_orchestrator(llm, "LEAD-003")
    print(json.dumps({"lead_id": state_c.lead_id, "stage": state_c.stage, "score": state_c.score}, indent=2))

    with open("marketing_result.json", "w") as f:
        json.dump([state_to_dict(state_a), state_to_dict(state_b), state_to_dict(state_c)], f, indent=2)
    print("\n[saved] marketing_result.json (used by dashboard.py)")
