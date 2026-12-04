"""机型适配规则、库存与适配证据的纯函数判定（无数据库依赖，便于单元测试）。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sparemerge.supplier_catalog.contracts import AgriSpareCatalogItem
from sparemerge.compat_procurement.contracts import AgriSpareCompatRule

_AGM_MODEL_SUFFIX_RE = re.compile(r"[型号牌]?$")
_AGM_OOS_WORDS = {
    "out_of_stock", "oos", "sold_out", "stockout", "缺货", "无货", "断货", "零库存", "0", "false",
}
_AGM_IN_STOCK_WORDS = {"in_stock", "available", "in_stock_ok", "现货", "有货", "充足", "true", "1"}
_AGM_COMPLETE_LEVELS = {"complete", "confirmed", "full", "verified", "high", "ok", "完整", "已确认"}
_AGM_PARTIAL_LEVELS = {"partial", "incomplete", "unknown", "unverified", "low", "missing", "不全", "待确认"}
_AGM_WITHDRAWN_STATUS = {"withdrawn", "revoked", "retracted", "cancelled", "canceled", "removed", "撤回", "撤销", "作废"}
_AGM_ACTIVE_STATUS = {"active", "confirmed", "approved", "enabled", "ok", "有效", "生效"}
_AGM_APPROVED_RELATIONS = {
    "direct", "substitute", "compatible", "equivalent", "replacement", "alternative",
    "oem", "通用", "替代", "兼容", "等价", "可替换",
}

_AGM_STOCK_QTY_KEYS = (
    "stock_qty", "stock_quantity", "available_qty", "available_quantity",
    "inventory_qty", "inventory", "on_hand_qty", "on_hand", "stock", "quantity", "qty",
)
_AGM_STOCK_STATUS_KEYS = ("stock_status", "inventory_status", "availability_status", "availability", "stock_state")
_AGM_COMPAT_MODEL_KEYS = (
    "compat_models", "compatible_models", "fits_models", "fit_models",
    "applicable_models", "adapt_models", "fitment_models", "machine_models",
)
_AGM_COMPAT_MAP_KEYS = ("compat", "compat_map", "compatibility", "fitment", "fit_map", "adaptation")


def agm_normalize_model(agm_model: str) -> str:
    """机型归一：去空白、小写并去掉末尾``型/号/牌``后缀，使 ``4LZ-8`` 与 ``4LZ-8型`` 同机。"""
    agm_norm = re.sub(r"\s+", "", str(agm_model or "")).lower()
    agm_norm = _AGM_MODEL_SUFFIX_RE.sub("", agm_norm)
    return agm_norm


def agm_model_matches(agm_left: str, agm_right: str) -> bool:
    if not agm_left or not agm_right:
        return False
    if str(agm_left).strip() == str(agm_right).strip():
        return True
    return agm_normalize_model(agm_left) == agm_normalize_model(agm_right)


def agm_normalize_code(agm_code: str) -> str:
    """料号归一：小写并删除所有非字母数字/汉字字符（``BLD-76`` -> ``bld76``）。"""
    return re.sub(r"[^0-9a-z一-鿿]+", "", str(agm_code or "").lower())


def agm_in_half_open(agm_at: str, agm_start: str, agm_end: str) -> bool:
    return str(agm_start) <= str(agm_at) < str(agm_end)


def agm_rule_matches_item(agm_rule: AgriSpareCompatRule, agm_item: AgriSpareCatalogItem) -> bool:
    """规则按 spare_id 精确绑定，或按归一化料号绑定（标点差异不影响）。"""
    if agm_rule.agm_spare_id and agm_rule.agm_spare_id == agm_item.spare_id:
        return True
    if agm_rule.agm_spare_code and agm_normalize_code(agm_rule.agm_spare_code) == agm_normalize_code(agm_item.spare_code):
        return True
    return False


def agm_rule_is_withdrawn_for_model(agm_rule: AgriSpareCompatRule, agm_model: str) -> bool:
    return (
        str(agm_rule.agm_status).strip().lower() in _AGM_WITHDRAWN_STATUS
        and agm_model_matches(agm_rule.agm_machine_model, agm_model)
    )


def agm_rule_is_active_for_model(
    agm_rule: AgriSpareCompatRule,
    agm_model: str,
    agm_at: str,
) -> bool:
    agm_status = str(agm_rule.agm_status).strip().lower()
    if agm_status in _AGM_WITHDRAWN_STATUS:
        return False
    if agm_status and agm_status not in _AGM_ACTIVE_STATUS and agm_status != "active":
        # 未知状态默认不视为已授权，避免脏规则误放行。
        return False
    if not agm_model_matches(agm_rule.agm_machine_model, agm_model):
        return False
    return agm_in_half_open(agm_at, agm_rule.agm_eff_start, agm_rule.agm_eff_end)


def agm_level_is_complete(agm_level: str) -> bool:
    return str(agm_level or "").strip().lower() in _AGM_COMPLETE_LEVELS


def agm_level_is_partial(agm_level: str) -> bool:
    return str(agm_level or "").strip().lower() in _AGM_PARTIAL_LEVELS


def agm_relation_is_approved(agm_relation: str) -> bool:
    return str(agm_relation or "substitute").strip().lower() in _AGM_APPROVED_RELATIONS


@dataclass(frozen=True)
class AgriSpareStockState:
    stock_qty: Optional[int]
    available: bool
    known: bool
    source: str = "unknown"


def agm_read_stock(agm_item: AgriSpareCatalogItem) -> AgriSpareStockState:
    """从配件 meta 读取库存；无库存数据时按“可售（未知）”处理以兼容基线目录。"""
    agm_meta = agm_item.agm_meta or {}
    for agm_key in _AGM_STOCK_STATUS_KEYS:
        agm_val = agm_meta.get(agm_key)
        if agm_val is None:
            continue
        agm_token = str(agm_val).strip().lower()
        if agm_token in _AGM_OOS_WORDS:
            return AgriSpareStockState(0, False, True, agm_key)
        if agm_token in _AGM_IN_STOCK_WORDS:
            return AgriSpareStockState(None, True, True, agm_key)
    for agm_key in _AGM_STOCK_QTY_KEYS:
        agm_val = agm_meta.get(agm_key)
        if agm_val is None or isinstance(agm_val, bool):
            continue
        try:
            agm_qty_f = float(agm_val)
        except (TypeError, ValueError):
            continue
        agm_qty = int(agm_qty_f) if agm_qty_f == int(agm_qty_f) else int(agm_qty_f)
        return AgriSpareStockState(agm_qty, agm_qty > 0, True, agm_key)
    return AgriSpareStockState(None, True, False, "unknown")


@dataclass(frozen=True)
class AgriSpareCompatEvidence:
    item_id: str
    model: str
    source: str  # compat_rule / catalog_meta / catalog_zone
    status: str = "active"
    level: str = "complete"
    relation: str = "substitute"
    confidence: float = 1.0
    rule_id: str = ""


def _agm_coerce_model_entry(agm_raw: Any) -> Optional[Tuple[str, str, str]]:
    """把一条适配记录归一为 (机型原文, status, level)。"""
    if isinstance(agm_raw, str):
        agm_text = agm_raw.strip()
        if not agm_text or agm_text.lower() in {"null", "none", "n/a"}:
            return None
        return agm_text, "active", "complete"
    if isinstance(agm_raw, dict):
        agm_model = str(
            agm_raw.get("machine_model", agm_raw.get("model", agm_raw.get("zone", agm_raw.get("target_model", ""))))
        ).strip()
        if not agm_model:
            return None
        agm_status = str(agm_raw.get("status", agm_raw.get("state", "active"))).strip()
        agm_level = str(
            agm_raw.get("record_level", agm_raw.get("completeness", agm_raw.get("level", "complete")))
        ).strip()
        if agm_raw.get("record_complete") is False and not agm_level:
            agm_level = "partial"
        if agm_raw.get("complete") is False and not agm_level:
            agm_level = "partial"
        return agm_model, agm_status or "active", agm_level or "complete"
    return None


def agm_extract_meta_compat(agm_item: AgriSpareCatalogItem) -> List[AgriSpareCompatEvidence]:
    """读取条目 meta 中携带的适配记录（compat_models / compat 映射等）。"""
    agm_meta = agm_item.agm_meta or {}
    agm_evidence: List[AgriSpareCompatEvidence] = []
    agm_seen = set()

    def _add(agm_model: str, agm_status: str, agm_level: str, agm_source: str) -> None:
        agm_key = (agm_normalize_model(agm_model), agm_status.lower(), agm_level.lower())
        if agm_key in agm_seen:
            return
        agm_seen.add(agm_key)
        agm_evidence.append(
            AgriSpareCompatEvidence(
                item_id=agm_item.spare_id,
                model=agm_model,
                source=agm_source,
                status=agm_status,
                level=agm_level,
                relation="substitute",
                confidence=1.0 if agm_level == "complete" else 0.5,
            )
        )

    for agm_key in _AGM_COMPAT_MODEL_KEYS:
        agm_val = agm_meta.get(agm_key)
        if agm_val is None:
            continue
        if isinstance(agm_val, str):
            agm_iter: Sequence[Any] = [p for p in re.split(r"[,;，；\s]+", agm_val) if p.strip()]
        elif isinstance(agm_val, (list, tuple)):
            agm_iter = list(agm_val)
        else:
            continue
        for agm_entry in agm_iter:
            agm_coerced = _agm_coerce_model_entry(agm_entry)
            if agm_coerced:
                agm_model, agm_status, agm_level = agm_coerced
                _add(agm_model, agm_status, agm_level, "catalog_meta")

    for agm_map_key in _AGM_COMPAT_MAP_KEYS:
        agm_map = agm_meta.get(agm_map_key)
        if isinstance(agm_map, dict):
            for agm_model, agm_entry in agm_map.items():
                if isinstance(agm_entry, (dict, list, tuple)):
                    agm_entries = agm_entry if isinstance(agm_entry, (list, tuple)) else [agm_entry]
                    for agm_one in agm_entries:
                        agm_coerced = _agm_coerce_model_entry({**(agm_one if isinstance(agm_one, dict) else {}), "machine_model": agm_model})
                        if agm_coerced:
                            _add(*agm_coerced, "catalog_meta")
                elif isinstance(agm_entry, str):
                    _add(str(agm_model), "active", agm_entry if agm_entry in _AGM_PARTIAL_LEVELS else "complete", "catalog_meta")
        elif isinstance(agm_map, (list, tuple)):
            for agm_entry in agm_map:
                agm_coerced = _agm_coerce_model_entry(agm_entry)
                if agm_coerced:
                    _add(*agm_coerced, "catalog_meta")
    return agm_evidence


def agm_collect_target_evidence(
    agm_item: AgriSpareCatalogItem,
    agm_target_model: str,
    agm_rules: Sequence[AgriSpareCompatRule],
    agm_at: str,
) -> List[AgriSpareCompatEvidence]:
    """汇总某料号对目标机型的全部适配证据：DB 规则 + 条目 meta + 自身分区即直接适配。"""
    agm_out: List[AgriSpareCompatEvidence] = []
    for agm_rule in agm_rules:
        if not agm_rule_matches_item(agm_rule, agm_item):
            continue
        if agm_rule_is_active_for_model(agm_rule, agm_target_model, agm_at):
            agm_out.append(
                AgriSpareCompatEvidence(
                    item_id=agm_item.spare_id,
                    model=agm_rule.agm_machine_model,
                    source="compat_rule",
                    status=agm_rule.agm_status,
                    level=agm_rule.agm_record_level,
                    relation=agm_rule.agm_relation,
                    confidence=float(agm_rule.agm_confidence),
                    rule_id=agm_rule.agm_rule_id,
                )
            )
    for agm_ev in agm_extract_meta_compat(agm_item):
        if agm_model_matches(agm_ev.model, agm_target_model):
            agm_out.append(agm_ev)
    if agm_target_model and agm_model_matches(agm_item.machine_model, agm_target_model):
        agm_out.append(
            AgriSpareCompatEvidence(
                item_id=agm_item.spare_id,
                model=agm_item.machine_model,
                source="catalog_zone",
                status="active",
                level="complete",
                relation="direct",
                confidence=1.0,
            )
        )
    return agm_out


def agm_resolve_withdrawn_for_target(
    agm_rules: Sequence[AgriSpareCompatRule],
    agm_items: Sequence[AgriSpareCatalogItem],
    agm_target_model: str,
) -> Dict[str, AgriSpareCompatRule]:
    """解析目标机型下所有已撤回适配规则绑定的料号（item_id -> 规则）。"""
    agm_by_id = {it.spare_id: it for it in agm_items}
    agm_withdrawn: Dict[str, AgriSpareCompatRule] = {}
    for agm_rule in agm_rules:
        if not agm_rule_is_withdrawn_for_model(agm_rule, agm_target_model):
            continue
        for agm_item in agm_items:
            if agm_rule_matches_item(agm_rule, agm_item):
                # 同一料号多条撤回规则时保留规则号字典序最小者，稳定可审计。
                agm_old = agm_withdrawn.get(agm_item.spare_id)
                if agm_old is None or agm_rule.agm_rule_id < agm_old.agm_rule_id:
                    agm_withdrawn[agm_item.spare_id] = agm_rule
    return agm_withdrawn
