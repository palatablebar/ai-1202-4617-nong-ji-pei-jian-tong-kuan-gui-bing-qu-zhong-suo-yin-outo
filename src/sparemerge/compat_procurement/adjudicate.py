"""刀片按机型检索的替代件采购判定纯编排。

输入为已完成词典解析、禁售可见性过滤与双路召回的候选，输出逐料号的
可下单判定、放宽候选、撤回剔除与机型隔离分组。本模块不访问数据库，
便于用构造数据做单元测试，也被管道与独立采购服务复用。
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

from sparemerge.supplier_catalog.contracts import AgriSpareCatalogItem
from sparemerge.shingle_matcher.contracts import AgriSpareRecallHit
from sparemerge.quality_signals.contracts import AgriSpareResolvedSignal
from sparemerge.canonical_merger.union_elect import agm_cluster_near_duplicates, agm_item_same_mark
from sparemerge.compat_procurement.contracts import (
    AgriSpareCompatRule,
    AgriSpareProcurementCandidate,
    AgriSpareProcurementPlan,
)
from sparemerge.compat_procurement.compat_rules import (
    AgriSpareCompatEvidence,
    agm_collect_target_evidence,
    agm_model_matches,
    agm_normalize_model,
    agm_read_stock,
    agm_resolve_withdrawn_for_target,
)

_ROLE_DIRECT = "direct_master"
_ROLE_SUBSTITUTE = "approved_substitute"
_ROLE_RELAXED = "relaxed_similar"
_ROLE_DIRECT_OOS = "direct_out_of_stock"
_ROLE_SUB_OOS = "approved_substitute_oos"

_ROLE_ORDER = {
    _ROLE_DIRECT: 0,
    _ROLE_SUBSTITUTE: 1,
    _ROLE_RELAXED: 2,
    _ROLE_SUB_OOS: 3,
    _ROLE_DIRECT_OOS: 4,
}


def _agm_qkey(
    spare_id: str,
    imap: Mapping[str, AgriSpareCatalogItem],
    signals: Mapping[str, AgriSpareResolvedSignal],
) -> Tuple[float, float, str]:
    sig = signals.get(spare_id)
    canon_val = sig.agm_canon_val if sig is not None else float(imap[spare_id].defect_ppm)
    return (canon_val, -float(imap[spare_id].agm_base_score), spare_id)


def _agm_merge_hits(
    strict_hits: Sequence[AgriSpareRecallHit],
    relaxed_hits: Sequence[AgriSpareRecallHit],
    excluded_ids: Mapping[str, AgriSpareCompatRule],
    imap: Mapping[str, AgriSpareCatalogItem],
    visible: set,
) -> Dict[str, AgriSpareRecallHit]:
    """合并严格/放宽两路命中；撤回适配料号与不可见料号在归并前剔除。"""
    merged: Dict[str, AgriSpareRecallHit] = {}
    for hit in list(strict_hits) + list(relaxed_hits):
        if hit.spare_id in excluded_ids:
            continue
        if hit.spare_id not in imap or hit.spare_id not in visible:
            continue
        old = merged.get(hit.spare_id)
        if old is None:
            merged[hit.spare_id] = hit
            continue
        channels = tuple(dict.fromkeys(tuple(old.agm_channels) + tuple(hit.agm_channels)))
        prefix = old.agm_prefix or hit.agm_prefix
        tier = min(old.agm_tier, hit.agm_tier)
        if hit.agm_rrf >= old.agm_rrf:
            merged[hit.spare_id] = replace(hit, agm_channels=channels, agm_prefix=prefix, agm_tier=tier)
        else:
            merged[hit.spare_id] = replace(old, agm_channels=channels, agm_prefix=prefix, agm_tier=tier)
    return merged


def agm_build_procurement_plan(
    *,
    target_model: str,
    query_text: str,
    evaluated_at: str,
    items: Sequence[AgriSpareCatalogItem],
    visible_ids: Sequence[str],
    strict_hits: Sequence[AgriSpareRecallHit],
    relaxed_hits: Sequence[AgriSpareRecallHit],
    rules: Sequence[AgriSpareCompatRule],
    signals: Mapping[str, AgriSpareResolvedSignal],
    strict_trace: Sequence[str] = (),
    relaxation_trace: Sequence[str] = (),
    catalog_generation: int = 1,
    limit: int = 10,
) -> AgriSpareProcurementPlan:
    """执行机型刀片替代采购判定并返回可序列化计划。"""
    imap: Dict[str, AgriSpareCatalogItem] = {it.spare_id: it for it in items}
    visible = set(visible_ids)
    target = str(target_model or "").strip()
    target_norm = agm_normalize_model(target)
    trace: List[str] = [f"agm:proc_target_model:{target or '<empty>'}"]

    withdrawn = agm_resolve_withdrawn_for_target(rules, items, target) if target else {}
    for iid in sorted(withdrawn):
        rule = withdrawn[iid]
        trace.append(f"agm:proc_compat_withdrawn_exclude:{iid}:{rule.agm_rule_id}:{rule.agm_machine_model}")

    merged = _agm_merge_hits(strict_hits, relaxed_hits, withdrawn, imap, visible)
    strict_valid = [h for h in strict_hits if h.spare_id in merged or (
        h.spare_id in imap and h.spare_id in visible and h.spare_id not in withdrawn
    )]
    strict_empty = len(strict_valid) == 0
    trace.append(f"agm:proc_strict_hits:{len([h for h in strict_hits if h.spare_id in imap and h.spare_id in visible])}")
    trace.append(f"agm:proc_relaxed_merged_hits:{len(merged)}")

    for iid, hit in sorted(merged.items()):
        if hit.agm_prefix:
            trace.append(f"agm:proc_prefix_recovered:{iid}:{hit.agm_prefix}")

    candidate_items = [imap[iid] for iid in merged if iid in imap]
    clusters = agm_cluster_near_duplicates(candidate_items)

    candidates: List[AgriSpareProcurementCandidate] = []
    group_records: List[Dict[str, Any]] = []
    model_stockout = False
    direct_orderable = False

    for members in clusters:
        members = tuple(members)
        group_model = imap[members[0]].machine_model
        group_mark = agm_item_same_mark(imap[members[0]]) or "unmarked"
        group_key = f"{agm_normalize_model(group_model)}::{group_mark}"
        qual_master = min(members, key=lambda iid: _agm_qkey(iid, imap, signals))
        qual_item = imap[qual_master]

        stock_map = {iid: agm_read_stock(imap[iid]) for iid in members}
        in_stock_ids = [iid for iid in members if stock_map[iid].available]

        evidence: List[AgriSpareCompatEvidence] = []
        for iid in members:
            evidence.extend(agm_collect_target_evidence(imap[iid], target, rules, evaluated_at))
        rule_ids = tuple(sorted({ev.rule_id for ev in evidence if ev.rule_id}))
        best_relation = next((ev.relation for ev in evidence if ev.rule_id), "")

        is_direct_group = (not target) or agm_model_matches(group_model, target)

        hit_channels = tuple(sorted({
            ch for iid in members if iid in merged for ch in merged[iid].agm_channels
        }))
        prefix_match = next((merged[iid].agm_prefix for iid in members if iid in merged and merged[iid].agm_prefix), "")
        group_rrf = max((merged[iid].agm_rrf for iid in members if iid in merged), default=0.0)
        group_score = group_rrf * 30.0 + qual_item.agm_base_score - (
            signals[qual_master].agm_canon_val if qual_master in signals else qual_item.defect_ppm
        ) * 0.0002

        if is_direct_group:
            if in_stock_ids:
                if qual_master in in_stock_ids:
                    order_id = qual_master
                else:
                    order_id = min(in_stock_ids, key=lambda iid: _agm_qkey(iid, imap, signals))
                role = _ROLE_DIRECT
                orderable = True
                decision_code = "AGM_ORDER_DIRECT_MASTER"
                reason = "目标机型目录主料号（等价类权威主条），库存可用，可直接下单"
                record_complete = True
                needs_confirm = False
                direct_orderable = True
            else:
                order_id = qual_master
                role = _ROLE_DIRECT_OOS
                orderable = False
                decision_code = "AGM_TARGET_MODEL_OUT_OF_STOCK"
                reason = "本机型主料刀片全部缺货（stock_qty=0），严格直配路径不可下单"
                record_complete = True
                needs_confirm = True
                model_stockout = True
        else:
            approvals = [
                ev for ev in evidence
                if ev.source in ("compat_rule", "catalog_meta")
                and str(ev.status).lower() in ("active", "confirmed", "approved", "enabled", "ok", "有效")
                and str(ev.level).lower() in ("complete", "confirmed", "full", "verified", "high", "ok", "完整", "已确认")
            ]
            approval_ids = tuple(sorted({ev.item_id for ev in approvals}))
            if approvals:
                approval_in_stock = [iid for iid in approval_ids if stock_map[iid].available]
                if approval_in_stock:
                    order_id = min(approval_in_stock, key=lambda iid: _agm_qkey(iid, imap, signals))
                    role = _ROLE_SUBSTITUTE
                    orderable = True
                    decision_code = "AGM_ORDER_APPROVED_SUBSTITUTE"
                    reason = "目录适配规则确认可替代目标机型且记录完整、库存可用，可按该料号下单"
                    record_complete = True
                    needs_confirm = False
                    best_relation = best_relation or "substitute"
                else:
                    order_id = min(approval_ids, key=lambda iid: _agm_qkey(iid, imap, signals))
                    role = _ROLE_SUB_OOS
                    orderable = False
                    decision_code = "AGM_SUBSTITUTE_OUT_OF_STOCK"
                    reason = "适配规则已确认但替代料号当前缺货，暂不可下单"
                    record_complete = True
                    needs_confirm = True
            else:
                partial_ev = [ev for ev in evidence if str(ev.level).lower() not in ("complete",)]
                order_id = qual_master
                role = _ROLE_RELAXED
                orderable = False
                decision_code = (
                    "AGM_COMPAT_RECORD_INCOMPLETE" if partial_ev or evidence else "AGM_COMPAT_RECORD_MISSING"
                )
                reason = (
                    "放宽召回的相近刀片：存在部分/待确认适配记录，适配关系不完整，"
                    "需目录专员确认后才能下单"
                    if (partial_ev or evidence)
                    else "放宽召回的相近刀片：缺少目标机型适配记录，仅可作为待确认候选，不可直接下单"
                )
                record_complete = False
                needs_confirm = True

        order_item = imap[order_id]
        stock = stock_map[order_id]
        candidates.append(
            AgriSpareProcurementCandidate(
                spare_id=order_item.spare_id,
                spare_code=order_item.spare_code,
                title=order_item.spare_title,
                machine_model=group_model,
                target_model=target,
                role=role,
                orderable=orderable,
                decision_code=decision_code,
                decision_reason=reason,
                record_complete=record_complete,
                needs_confirmation=needs_confirm,
                stock_qty=stock.stock_qty,
                stock_known=stock.known,
                score=round(group_score, 6),
                canonical_spare_id=qual_master,
                canonical_part_code=qual_item.spare_code,
                compat_rule_ids=rule_ids,
                compat_relation=best_relation,
                match_channels=hit_channels,
                cluster_members=members,
                group_key=group_key,
                prefix_match=prefix_match,
            )
        )
        group_records.append(
            {
                "group_key": group_key,
                "machine_model": group_model,
                "mark": group_mark if group_mark != "unmarked" else "",
                "canonical_spare_id": qual_master,
                "canonical_part_code": qual_item.spare_code,
                "member_ids": list(members),
                "member_codes": [imap[i].spare_code for i in members],
                "target_verdict": role,
                "orderable": orderable,
                "order_spare_id": order_id,
                "order_part_code": order_item.spare_code,
            }
        )

    candidates.sort(key=lambda c: (_ROLE_ORDER.get(c.role, 9), -c.score, c.spare_id))
    groups = tuple(sorted(group_records, key=lambda g: (g["machine_model"], g["mark"], g["canonical_spare_id"])))

    orderable_parts = tuple(c for c in candidates if c.orderable)
    substitutes = tuple(c for c in orderable_parts if c.role == _ROLE_SUBSTITUTE)
    relaxed_candidates = tuple(c for c in candidates if c.role in (_ROLE_RELAXED, _ROLE_SUB_OOS))
    stockout_parts = tuple(c for c in candidates if c.role == _ROLE_DIRECT_OOS)
    master = next((c for c in orderable_parts if c.role == _ROLE_DIRECT), None)

    if direct_orderable:
        outcome = "AGM_PROC_DIRECT_MASTER_ORDERABLE"
        relaxation_engaged = len(relaxed_candidates) > 0 and master is not None
        relaxation_reason = "AGM_RELAXED_SUPPLEMENTARY" if relaxed_candidates else "AGM_RELAXATION_NOT_NEEDED"
    elif substitutes:
        outcome = "AGM_PROC_SUBSTITUTE_ORDERABLE"
        relaxation_engaged = True
        relaxation_reason = "AGM_TARGET_MODEL_STOCKOUT" if model_stockout else (
            "AGM_STRICT_RECALL_EMPTY" if strict_empty else "AGM_DIRECT_UNAVAILABLE"
        )
    elif relaxed_candidates:
        outcome = "AGM_PROC_RELAXED_NEEDS_CONFIRMATION"
        relaxation_engaged = True
        relaxation_reason = "AGM_TARGET_MODEL_STOCKOUT" if model_stockout else (
            "AGM_STRICT_RECALL_EMPTY" if strict_empty else "AGM_RELAXED_SIMILAR_ONLY"
        )
    elif stockout_parts or candidates:
        outcome = "AGM_PROC_NO_ORDERABLE_PART"
        relaxation_engaged = len(relaxed_hits) > 0
        relaxation_reason = "AGM_TARGET_MODEL_STOCKOUT" if model_stockout else "AGM_NO_ORDERABLE_EVIDENCE"
    else:
        outcome = "AGM_PROC_ZERO_CANDIDATES"
        relaxation_engaged = False
        relaxation_reason = "AGM_STRICT_RECALL_EMPTY" if strict_empty else "AGM_VISIBLE_CORPUS_EMPTY"

    trace.append(
        "agm:proc_summary:"
        f"direct_orderable={int(direct_orderable)},"
        f"approved_substitutes={len(substitutes)},"
        f"relaxed_candidates={len(relaxed_candidates)},"
        f"withdrawn_excluded={len(withdrawn)}"
    )
    trace.append(f"agm:proc_rejudged_at:{evaluated_at}:catalog_gen={catalog_generation}")

    withdrawn_records: Tuple[Dict[str, Any], ...] = tuple(
        {
            "spare_id": iid,
            "part_code": imap[iid].spare_code if iid in imap else "",
            "title": imap[iid].spare_title if iid in imap else "",
            "machine_model": imap[iid].machine_model if iid in imap else rule.agm_machine_model,
            "rule_id": rule.agm_rule_id,
            "reason_code": "AGM_COMPAT_WITHDRAWN",
            "status": "withdrawn",
        }
        for iid, rule in sorted(withdrawn.items())
    )

    return AgriSpareProcurementPlan(
        target_model=target,
        query_text=query_text,
        evaluated_at=evaluated_at,
        outcome_code=outcome,
        strict_empty=strict_empty,
        model_stockout=model_stockout,
        relaxation_engaged=relaxation_engaged,
        relaxation_reason=relaxation_reason,
        strict_trace=tuple(strict_trace),
        relaxation_trace=tuple(relaxation_trace),
        trace=tuple(trace),
        master=master,
        orderable_parts=orderable_parts,
        substitutes=substitutes,
        relaxed_candidates=relaxed_candidates,
        stockout_parts=stockout_parts,
        candidates=candidates,
        withdrawn_excluded=withdrawn_records,
        groups=groups,
        catalog_generation=catalog_generation,
    )
