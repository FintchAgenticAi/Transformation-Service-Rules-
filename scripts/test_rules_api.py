"""
Scrum 4 smoke test using FastAPI TestClient (no browser needed).

Usage (venv active):
  python scripts/test_rules_api.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient

from main import app


def main() -> None:
    client = TestClient(app)

    # GET /rules
    r = client.get("/rules")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["count"] >= 3
    codes = {item["rule_code"] for item in body["rules"]}
    assert {"TR_001", "TR_002", "TR_010"}.issubset(codes)
    print("OK GET /rules:", body["count"], "rules")

    # GET /rules/TR_010
    r = client.get("/rules/TR_010")
    assert r.status_code == 200, r.text
    detail = r.json()
    assert detail["rule_code"] == "TR_010"
    assert detail["execution_order_preview"][-1] == "TR_010"
    assert detail["method_path"]
    print("OK GET /rules/TR_010 order:", detail["execution_order_preview"])

    # POST /rules/execute
    payload = {
        "rule_code": "TR_010",
        "data": {"text": "  apple  ", "amount": 100, "tax": 10},
        "include_soft": True,
        "param_overrides": {
            "TR_001": {"column_name": "text"},
            "TR_002": {"column_name": "text"},
        },
    }
    r = client.post("/rules/execute", json=payload)
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["status"] == "success"
    assert result["data"]["total"] == 110
    assert result["log_id"] is not None
    print("OK POST /rules/execute:", result["data"])
    print("  log_id:", result["log_id"])
    print("  execution_order:", result["execution_order"])

    # 404 for unknown rule
    r = client.get("/rules/TR_999")
    assert r.status_code == 404
    print("OK GET unknown rule -> 404")

    print()
    print("Scrum 4 PASSED - Rules API works (list, detail, execute, logs).")
    print("Swagger UI: http://127.0.0.1:8000/docs")


if __name__ == "__main__":
    main()
