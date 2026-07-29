"""
Rule Resolver — build full executable plan for a requested rule (Scrum 3).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from transformation_rules.dependency import DependencyManager
from transformation_rules.registry import RuleRegistry


class RuleResolver:
    def __init__(self, db: Session):
        self.db = db
        self.registry = RuleRegistry(db)
        self.dependencies = DependencyManager(db)

    def resolve_pipeline(
        self,
        rule_code: str,
        *,
        include_soft: bool = True,
        param_overrides: dict[str, dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """
        Return ordered list of resolved rule specs:
          [{ rule_code, rule, version, method, params, callable }, ...]
        """
        param_overrides = param_overrides or {}
        order = self.dependencies.resolve_order(
            rule_code, include_soft=include_soft
        )

        pipeline: list[dict[str, Any]] = []
        for code in order:
            resolved = self.registry.resolve(code)
            params = dict(resolved["params"])
            # Apply per-rule overrides (e.g. TR_002 column_name)
            if code in param_overrides:
                params.update(param_overrides[code])
            pipeline.append(
                {
                    "rule_code": code,
                    "rule": resolved["rule"],
                    "version": resolved["version"],
                    "method": resolved["method"],
                    "params": params,
                    "callable": resolved["callable"],
                }
            )
        return pipeline
