"""M8 收割机型号刀片适配规则与替代件采购判定契约。

业务主线：采购按收割机型号在现有配件检索中找刀片并拿权威主料号下单；
本机型缺货时严格召回可能为空，放宽后会排上适配记录不全的相近刀片，
检索必须逐料号判定哪些替代件可下单、哪些仅可作为待确认候选；
适配规则撤回后对应料号不得再进入清单；不同机型即使共用同款标记也不得归并。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Tuple


@dataclass(frozen=True)
class AgriSpareCompatRule:
    """目录适配规则：把某个料号（spare_id 或 spare_code）授权适配到某机型。"""

    agm_rule_id: str
    agm_machine_model: str
    agm_spare_id: str = ""
    agm_spare_code: str = ""
    agm_relation: str = "substitute"
    agm_status: str = "active"
    agm_record_level: str = "complete"
    agm_confidence: float = 1.0
    agm_eff_start: str = "2026-01-01T00:00:00Z"
    agm_eff_end: str = "2027-12-31T00:00:00Z"
    agm_updated_at: str = ""
    agm_note: str = ""

    def serialize_agm_compat_rule(self) -> Dict[str, Any]:
        return {
            "rule_id": self.agm_rule_id,
            "spare_id": self.agm_spare_id,
            "spare_code": self.agm_spare_code,
            "machine_model": self.agm_machine_model,
            "relation": self.agm_relation,
            "status": self.agm_status,
            "record_level": self.agm_record_level,
            "record_complete": self.agm_record_level in ("complete", "confirmed", "full", "verified"),
            "confidence": round(float(self.agm_confidence), 6),
            "eff_start": self.agm_eff_start,
            "eff_end": self.agm_eff_end,
            "updated_at": self.agm_updated_at,
            "note": self.agm_note,
        }


@dataclass(frozen=True)
class AgriSpareProcurementCandidate:
    """单个可下单料号或待确认相近刀片的采购判定结果。"""

    spare_id: str
    spare_code: str
    title: str
    machine_model: str
    target_model: str
    role: str
    orderable: bool
    decision_code: str
    decision_reason: str
    record_complete: bool
    needs_confirmation: bool
    stock_qty: Optional[int]
    stock_known: bool
    score: float
    canonical_spare_id: str = ""
    canonical_part_code: str = ""
    compat_rule_ids: Tuple[str, ...] = field(default_factory=tuple)
    compat_relation: str = ""
    match_channels: Tuple[str, ...] = field(default_factory=tuple)
    cluster_members: Tuple[str, ...] = field(default_factory=tuple)
    group_key: str = ""
    prefix_match: str = ""

    def serialize_agm_candidate(self) -> Dict[str, Any]:
        agm_out: Dict[str, Any] = {
            "spare_id": self.spare_id,
            "part_code": self.spare_code,
            "spec_code": self.spare_code,
            "order_part_code": self.spare_code,
            "title": self.title,
            "machine_model": self.machine_model,
            "target_machine_model": self.target_model,
            "role": self.role,
            "orderable": bool(self.orderable),
            "can_order": bool(self.orderable),
            "decision_code": self.decision_code,
            "decision_reason": self.decision_reason,
            "record_complete": bool(self.record_complete),
            "needs_confirmation": bool(self.needs_confirmation),
            "stock_qty": self.stock_qty,
            "stock_known": bool(self.stock_known),
            "score": round(float(self.score), 6),
            "canonical_spare_id": self.canonical_spare_id or self.spare_id,
            "canonical_part_code": self.canonical_part_code or self.spare_code,
            "compat_rule_ids": list(self.compat_rule_ids),
            "compat_relation": self.compat_relation,
            "match_channels": list(self.match_channels),
            "cluster_members": list(self.cluster_members),
            "group_key": self.group_key,
        }
        if self.prefix_match:
            agm_out["prefix_match"] = self.prefix_match
        return agm_out


@dataclass(frozen=True)
class AgriSpareProcurementPlan:
    """按机型检索刀片并完成替代件采购判定的完整计划。"""

    target_model: str
    query_text: str
    evaluated_at: str
    outcome_code: str
    strict_empty: bool
    model_stockout: bool
    relaxation_engaged: bool
    relaxation_reason: str
    strict_trace: Tuple[str, ...] = field(default_factory=tuple)
    relaxation_trace: Tuple[str, ...] = field(default_factory=tuple)
    trace: Tuple[str, ...] = field(default_factory=tuple)
    master: Optional[AgriSpareProcurementCandidate] = None
    orderable_parts: Tuple[AgriSpareProcurementCandidate, ...] = field(default_factory=tuple)
    substitutes: Tuple[AgriSpareProcurementCandidate, ...] = field(default_factory=tuple)
    relaxed_candidates: Tuple[AgriSpareProcurementCandidate, ...] = field(default_factory=tuple)
    stockout_parts: Tuple[AgriSpareProcurementCandidate, ...] = field(default_factory=tuple)
    candidates: Tuple[AgriSpareProcurementCandidate, ...] = field(default_factory=tuple)
    withdrawn_excluded: Tuple[Dict[str, Any], ...] = field(default_factory=tuple)
    groups: Tuple[Dict[str, Any], ...] = field(default_factory=tuple)
    catalog_generation: int = 1

    def serialize_agm_procurement(self) -> Dict[str, Any]:
        return {
            "service": "sparemerge",
            "domain": "blade_model_substitute_procurement",
            "query": self.query_text,
            "target_machine_model": self.target_model,
            "evaluated_at": self.evaluated_at,
            "outcome_code": self.outcome_code,
            "strict_empty": bool(self.strict_empty),
            "model_stockout": bool(self.model_stockout),
            "relaxation_engaged": bool(self.relaxation_engaged),
            "relaxation_reason": self.relaxation_reason,
            "strict_trace": list(self.strict_trace),
            "relaxation_trace": list(self.relaxation_trace),
            "trace": list(self.trace),
            "master": self.master.serialize_agm_candidate() if self.master is not None else None,
            "master_spare_id": self.master.spare_id if self.master is not None else "",
            "master_part_code": self.master.spare_code if self.master is not None else "",
            "orderable_parts": [c.serialize_agm_candidate() for c in self.orderable_parts],
            "orderable_spare_ids": [c.spare_id for c in self.orderable_parts],
            "orderable_part_codes": [c.spare_code for c in self.orderable_parts],
            "substitutes": [c.serialize_agm_candidate() for c in self.substitutes],
            "substitute_codes": [c.spare_code for c in self.substitutes],
            "relaxed_candidates": [c.serialize_agm_candidate() for c in self.relaxed_candidates],
            "relaxed_part_codes": [c.spare_code for c in self.relaxed_candidates],
            "stockout_parts": [c.serialize_agm_candidate() for c in self.stockout_parts],
            "candidates": [c.serialize_agm_candidate() for c in self.candidates],
            "withdrawn_excluded": [dict(w) for w in self.withdrawn_excluded],
            "withdrawn_spare_ids": [w.get("spare_id", "") for w in self.withdrawn_excluded],
            "groups": [dict(g) for g in self.groups],
            "group_keys": [g.get("group_key", "") for g in self.groups],
            "catalog_generation": self.catalog_generation,
        }
