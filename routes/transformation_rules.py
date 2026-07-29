"""
Transformation Rules API (Scrum 4).

Endpoints:
  GET  /rules
  GET  /rules/{rule_code}
  POST /rules/execute
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from config.database import get_db
from models.transformation_rules import (
    TransformationLogicLog,
    TransformationRule,
    TransformationRuleDependency,
)
from transformation_rules.dependency import DependencyError, DependencyManager
from transformation_rules.executor import RuleExecutionError
from transformation_rules.registry import RuleLoadError, RuleNotFoundError, RuleRegistry
from transformation_rules.service import TransformationRulesService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/rules", tags=["Transformation Rules"])


# ---------- Schemas ----------

class DependencyInfo(BaseModel):
    depends_on_rule_code: str
    dependency_type: str
    description: str | None = None


class RuleListItem(BaseModel):
    rule_id: int
    rule_code: str
    rule_name: str
    description: str | None = None
    status: str
    is_system_rule: str
    dependencies: list[DependencyInfo] = []


class RuleListResponse(BaseModel):
    count: int
    rules: list[RuleListItem]


class RuleDetailResponse(BaseModel):
    rule_id: int
    rule_code: str
    rule_name: str
    description: str | None = None
    status: str
    is_system_rule: str
    dependencies: list[DependencyInfo] = []
    execution_order_preview: list[str] = []
    method_path: str | None = None
    params: dict[str, Any] = {}


class ExecuteRuleRequest(BaseModel):
    rule_code: str = Field(..., examples=["TR_010"])
    data: dict[str, Any] = Field(
        ...,
        examples=[{"text": "  apple  ", "amount": 100, "tax": 10}],
    )
    include_soft: bool = Field(
        True,
        description="Include soft dependencies in the pipeline",
    )
    param_overrides: dict[str, dict[str, Any]] | None = Field(
        default=None,
        description='Per-rule param overrides, e.g. {"TR_002": {"column_name": "text"}}',
        examples=[{"TR_001": {"column_name": "text"}, "TR_002": {"column_name": "text"}}],
    )


class ExecuteStep(BaseModel):
    rule_code: str
    status: str
    data_after: dict[str, Any] | None = None
    error: str | None = None


class ExecuteRuleResponse(BaseModel):
    request_id: str
    requested_rule: str
    execution_order: list[str]
    status: str
    data: dict[str, Any]
    steps: list[ExecuteStep]
    log_id: int | None = None


# ---------- Helpers ----------

def _deps_for_rule(db: Session, rule_id: int) -> list[DependencyInfo]:
    rows = (
        db.query(TransformationRuleDependency)
        .filter(TransformationRuleDependency.rule_id == rule_id)
        .all()
    )
    result: list[DependencyInfo] = []
    for row in rows:
        parent = (
            db.query(TransformationRule)
            .filter(TransformationRule.rule_id == row.depends_on_rule_id)
            .first()
        )
        if parent:
            result.append(
                DependencyInfo(
                    depends_on_rule_code=parent.rule_code,
                    dependency_type=row.dependency_type,
                    description=row.description,
                )
            )
    return result


def _save_log(
    db: Session,
    *,
    rule: TransformationRule | None,
    method_id: int | None,
    version_id: int | None,
    request_id: str,
    status_value: str,
    started_at: datetime,
    error_message: str | None = None,
    input_count: int = 1,
    output_count: int = 1,
) -> TransformationLogicLog:
    log = TransformationLogicLog(
        rule_id=rule.rule_id if rule else None,
        method_id=method_id,
        version_id=version_id,
        request_id=request_id,
        input_record_count=input_count,
        output_record_count=output_count,
        status=status_value,
        started_at=started_at,
        ended_at=datetime.now(timezone.utc).replace(tzinfo=None),
        error_message=error_message,
        triggered_by="api",
    )
    db.add(log)
    db.commit()
    db.refresh(log)
    return log


# ---------- Endpoints ----------

@router.get("", response_model=RuleListResponse)
def list_rules(db: Session = Depends(get_db)):
    """List all active transformation rules and their dependencies."""
    rules = (
        db.query(TransformationRule)
        .filter(TransformationRule.status == "active")
        .order_by(TransformationRule.rule_code)
        .all()
    )
    items = [
        RuleListItem(
            rule_id=r.rule_id,
            rule_code=r.rule_code,
            rule_name=r.rule_name,
            description=r.description,
            status=r.status,
            is_system_rule=r.is_system_rule,
            dependencies=_deps_for_rule(db, r.rule_id),
        )
        for r in rules
    ]
    return RuleListResponse(count=len(items), rules=items)


@router.get("/{rule_code}", response_model=RuleDetailResponse)
def get_rule(rule_code: str, db: Session = Depends(get_db)):
    """Get one rule: dependencies, method path, params, execution-order preview."""
    try:
        registry = RuleRegistry(db)
        resolved = registry.resolve(rule_code)
        deps_mgr = DependencyManager(db)
        order = deps_mgr.resolve_order(rule_code, include_soft=True)
    except RuleNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except (DependencyError, RuleLoadError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    rule = resolved["rule"]
    return RuleDetailResponse(
        rule_id=rule.rule_id,
        rule_code=rule.rule_code,
        rule_name=rule.rule_name,
        description=rule.description,
        status=rule.status,
        is_system_rule=rule.is_system_rule,
        dependencies=_deps_for_rule(db, rule.rule_id),
        execution_order_preview=order,
        method_path=resolved["method"].method_path,
        params=resolved["params"],
    )


@router.post("/execute", response_model=ExecuteRuleResponse)
def execute_rule(payload: ExecuteRuleRequest, db: Session = Depends(get_db)):
    """
    Execute a rule with its dependency graph.

    Example: POST TR_010 with amount/tax → runs TR_001/TR_002 first if soft/hard deps apply.
    """
    request_id = str(uuid.uuid4())
    started_at = datetime.now(timezone.utc).replace(tzinfo=None)
    service = TransformationRulesService(db)

    rule = None
    method_id = None
    version_id = None
    try:
        registry = RuleRegistry(db)
        resolved = registry.resolve(payload.rule_code)
        rule = resolved["rule"]
        method_id = resolved["method"].method_id
        version_id = resolved["version"].version_id

        result = service.execute_rule(
            payload.rule_code,
            payload.data,
            include_soft=payload.include_soft,
            param_overrides=payload.param_overrides,
        )

        log = _save_log(
            db,
            rule=rule,
            method_id=method_id,
            version_id=version_id,
            request_id=request_id,
            status_value="success",
            started_at=started_at,
        )
        return ExecuteRuleResponse(
            request_id=request_id,
            requested_rule=result["requested_rule"],
            execution_order=result["execution_order"],
            status=result["status"],
            data=result["data"],
            steps=[ExecuteStep(**s) for s in result["steps"]],
            log_id=log.log_id,
        )
    except RuleNotFoundError as e:
        _save_log(
            db,
            rule=rule,
            method_id=method_id,
            version_id=version_id,
            request_id=request_id,
            status_value="failed",
            started_at=started_at,
            error_message=str(e),
            output_count=0,
        )
        raise HTTPException(status_code=404, detail=str(e)) from e
    except (DependencyError, RuleLoadError, RuleExecutionError) as e:
        _save_log(
            db,
            rule=rule,
            method_id=method_id,
            version_id=version_id,
            request_id=request_id,
            status_value="failed",
            started_at=started_at,
            error_message=str(e),
            output_count=0,
        )
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        logger.exception("Unexpected execute error")
        db.rollback()
        try:
            _save_log(
                db,
                rule=rule,
                method_id=method_id,
                version_id=version_id,
                request_id=request_id,
                status_value="failed",
                started_at=started_at,
                error_message=str(e),
                output_count=0,
            )
        except Exception:
            db.rollback()
        raise HTTPException(status_code=500, detail="Failed to execute rule") from e
