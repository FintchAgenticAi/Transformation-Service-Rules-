"""
Rule Executor — run resolved pipeline in dependency order (Scrum 3).
"""

from __future__ import annotations

from typing import Any


class RuleExecutionError(Exception):
    def __init__(self, rule_code: str, message: str):
        self.rule_code = rule_code
        super().__init__(f"[{rule_code}] {message}")


class RuleExecutor:
    def execute(
        self,
        pipeline: list[dict[str, Any]],
        data: dict,
    ) -> dict[str, Any]:
        """
        Run each rule's apply(data, params) in order.
        Returns:
          {
            "data": final_data,
            "steps": [{ rule_code, status, data_after }, ...]
          }
        """
        working = dict(data)
        steps: list[dict[str, Any]] = []

        for item in pipeline:
            rule_code = item["rule_code"]
            fn = item["callable"]
            params = item["params"]
            try:
                working = fn(working, params)
                steps.append(
                    {
                        "rule_code": rule_code,
                        "status": "success",
                        "data_after": dict(working),
                    }
                )
            except Exception as e:
                steps.append(
                    {
                        "rule_code": rule_code,
                        "status": "failed",
                        "error": str(e),
                        "data_after": dict(working),
                    }
                )
                raise RuleExecutionError(rule_code, str(e)) from e

        return {"data": working, "steps": steps}
