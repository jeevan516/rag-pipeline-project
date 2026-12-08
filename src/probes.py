"""Author-written diagnostic queries for the "which method when" scoreboard.

They are NOT part of the course data and are NOT used to choose any setting. They exist to show, on queries
with a known right article, where each retrieval method wins: exact codes (BM25) versus rewording (dense).
"""

PROBES: list[dict] = [
    {"id": "p01", "kind": "exact code", "question": "HTTP 429", "expected_sources": ["technical-api-limits"]},
    {
        "id": "p02",
        "kind": "exact code",
        "question": "what does status 429 mean",
        "expected_sources": ["technical-api-limits"],
    },
    {
        "id": "p03",
        "kind": "exact code",
        "question": "60 requests per minute",
        "expected_sources": ["technical-api-limits"],
    },
    {
        "id": "p04",
        "kind": "reworded",
        "question": "my second factor is unusable on new hardware",
        "expected_sources": ["account-mfa"],
    },
    {
        "id": "p05",
        "kind": "reworded",
        "question": "the sign-in link stopped working",
        "expected_sources": ["account-password"],
    },
    {
        "id": "p06",
        "kind": "reworded",
        "question": "a charge appeared two times for one bill",
        "expected_sources": ["billing-refunds"],
    },
    {
        "id": "p07",
        "kind": "reworded",
        "question": "fix the company name printed on my bill",
        "expected_sources": ["invoice-corrections"],
    },
    {
        "id": "p08",
        "kind": "reworded",
        "question": "can I share a passport scan with the AI tool",
        "expected_sources": ["privacy-data"],
    },
]
