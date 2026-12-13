import pytest
from conftest import StubLLM, load_project_module

m = load_project_module("investment_desk")
ms = load_project_module("investment_desk", "market_data_source.py")


def test_market_data_deterministic():
    assert ms.get_price_history("ACME") == ms.get_price_history("ACME")
    assert ms.get_financials("ACME") == ms.get_financials("ACME")
    assert ms.get_price_history("ACME") != ms.get_price_history("MSFT")


def test_volatility_degenerate_inputs():
    assert m.compute_volatility([]) == 0.0
    assert m.compute_volatility([100.0]) == 0.0
    assert m.compute_volatility([0, -5, 100.0]) == 0.0
    assert m.compute_volatility([100, 110, 121]) == pytest.approx(0.0, abs=1e-9)


def test_ticker_validation():
    assert m.normalize_ticker(" acme ") == "ACME"
    for bad in ["", "ACME; rm -rf", "A" * 13, "AC ME"]:
        with pytest.raises(ValueError):
            m.normalize_ticker(bad)


def test_pm_fallback_on_unparseable_or_invalid_output():
    llm = StubLLM(complete_result="not json at all")
    bb, bus = m.Blackboard(), m.MessageBus()
    for k in ("market_summary", "fundamentals_summary", "risk_summary"):
        bb.write("ACME", k, "x")
    rec = m.run_portfolio_manager(llm, "ACME", bb, bus)
    assert rec["recommendation"] == "hold" and rec["conviction"] == "low"

    llm2 = StubLLM(
        complete_result='{"recommendation": "moon", "conviction": "extreme", "reasoning": "r"}'
    )
    rec2 = m.run_portfolio_manager(llm2, "ACME", bb, bus)
    assert rec2 == {"recommendation": "hold", "conviction": "low", "reasoning": "r"}
