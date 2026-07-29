"""
Transformation Rules Service — orchestrates resolve + execute (Scrum 3).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from transformation_rules.executor import RuleExecutor
from transformation_rules.resolver import RuleResolver


class TransformationRulesService:
    def __init__(self, db: Session):
        self.db = db
        self.resolver = RuleResolver(db)
        self.executor = RuleExecutor()

    def execute_rule(
        self,
        rule_code: str,
        data: dict,
        *,
        include_soft: bool = True,
        param_overrides: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """
        Execute rule_code with all DB dependencies in topological order.

        Returns:
          {
            "requested_rule": "TR_010",
            "execution_order": ["TR_002", "TR_001", "TR_010"],
            "status": "success",
            "data": {...},
            "steps": [...]
          }
        """
        pipeline = self.resolver.resolve_pipeline(
            rule_code,
            include_soft=include_soft,
            param_overrides=param_overrides,
        )
        order = [item["rule_code"] for item in pipeline]
        result = self.executor.execute(pipeline, data)
        return {
            "requested_rule": rule_code,
            "execution_order": order,
            "status": "success",
            "data": result["data"],
            "steps": result["steps"],
        }
