"""
Mock CRM backend. Swap for real Salesforce/HubSpot API calls in production.
"""

_CRM = {
    "LEAD-001": {
        "company": "Northwind Logistics",
        "industry": "logistics",
        "employees": 340,
        "website_visits_30d": 12,
        "downloaded_whitepaper": True,
        "budget_signal": "requested pricing page",
    },
    "LEAD-002": {
        "company": "Vantage Robotics",
        "industry": "manufacturing",
        "employees": 890,
        "website_visits_30d": 22,
        "downloaded_whitepaper": True,
        "budget_signal": "requested demo + pricing",
    },
    "LEAD-003": {
        "company": "Personal Blog LLC",
        "industry": "unknown",
        "employees": 1,
        "website_visits_30d": 1,
        "downloaded_whitepaper": False,
        "budget_signal": "none",
    },
}


def get_crm_record(lead_id: str) -> dict:
    return _CRM.get(
        lead_id,
        {
            "company": "Unknown",
            "industry": "unknown",
            "employees": 0,
            "website_visits_30d": 0,
            "downloaded_whitepaper": False,
            "budget_signal": "none",
        },
    )
