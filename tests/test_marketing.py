import json

from conftest import StubLLM, load_project_module

m = load_project_module("marketing_sales_multiagent")


def test_mock_heuristic_golden_cases():
    # Golden/eval set for offline mock mode (labelled heuristic, not LLM).
    cases = {"LEAD-001": "qualified", "LEAD-002": "qualified", "LEAD-003": "disqualified"}
    for lead, expected_stage_note in cases.items():
        q = m._mock_qualification(m.crm_data.get_crm_record(lead))
        assert 0 <= q["score"] <= 100
        if expected_stage_note == "qualified":
            assert q["score"] >= m.GUARDRAILS["qualification_score_threshold"], lead
        else:
            assert q["score"] < m.GUARDRAILS["qualification_score_threshold"], lead


def test_qualify_clamps_untrusted_score():
    llm = StubLLM(complete_result=json.dumps({"score": 999, "reasoning": "great"}))
    state = m.LeadState(lead_id="LEAD-001")
    m.qualify_lead(llm, state)
    assert state.score == 100


def _negotiating_handler(tools, executor):
    # Simulate a model first proposing a below-floor price, then escalating.
    r1 = executor("propose_price", {"price_usd": 500, "justification": "win"})
    assert "REJECTED" in r1
    executor("escalate_to_human", {"reason": "below floor"})
    return "", []


def test_below_floor_price_never_accepted_and_hands_off():
    def complete(user):
        if "score it 0-100" in user or isinstance(user, str) and user.startswith("{"):
            return (
                json.dumps({"score": 90, "reasoning": "strong"})
                if user.startswith("{")
                else "email"
            )
        return "Subject: Hi\nBody"

    # qualify_lead sends JSON string as `user`; outreach too. Distinguish by content:
    llm = StubLLM(
        complete_result=lambda u: (
            json.dumps({"score": 90, "reasoning": "strong"})
            if u.startswith("{")
            else "Subject: Hi\nHello"
        ),
        tool_handler=_negotiating_handler,
    )
    state = m.run_orchestrator(
        llm, "LEAD-001", incoming_pricing_questions=["$500 take it or leave it"]
    )
    assert state.stage == "human_handoff"
    assert state.negotiation_log[0]["outcome"]["action"] == "escalate_to_human"
