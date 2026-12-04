"""目录适配规则持久化服务：写入/更新/撤回适配规则并推进目录世代。"""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Optional, Sequence

from sparemerge.compat_procurement.contracts import AgriSpareCompatRule
from sparemerge.compat_procurement.adjudicate import agm_build_procurement_plan
from sparemerge.part_tokenizer.service import AgriSpareLexiconService
from sparemerge.supplier_catalog.service import AgriSpareCatalogService
from sparemerge.recall_ban_gate.service import AgriSpareRestrictionService
from sparemerge.shingle_matcher.service import AgriSpareRecallService
from sparemerge.quality_signals.service import AgriSpareTelemetryService
from sparemerge.merge_audit.service import AgriSpareAuditService

_AGM_WITHDRAWN_TOKENS = {"withdrawn", "revoked", "retracted", "cancelled", "canceled", "removed", "撤回", "撤销", "作废"}


class AgriSpareCompatService:
    """管理 ``agm_compat_rules`` 表；适配规则属于目录适配域，变更推进 catalog 世代。"""

    def __init__(self, agm_conn: sqlite3.Connection) -> None:
        self._agm_conn = agm_conn

    def current_agm_catalog_gen(self) -> int:
        agm_row = self._agm_conn.execute(
            "SELECT agm_generation FROM agm_edition_ledger WHERE agm_domain_slot = ?",
            ("catalog",),
        ).fetchone()
        return int(agm_row[0]) if agm_row else 1

    def list_agm_compat_rules(self) -> List[AgriSpareCompatRule]:
        agm_rows = self._agm_conn.execute(
            "SELECT agm_rule_id, agm_machine_model, agm_spare_id, agm_spare_code, agm_relation, "
            "agm_status, agm_record_level, agm_confidence, agm_eff_start, agm_eff_end, "
            "agm_updated_at, agm_note "
            "FROM agm_compat_rules ORDER BY agm_machine_model ASC, agm_rule_id ASC"
        ).fetchall()
        return [
            AgriSpareCompatRule(
                agm_rule_id=str(r[0]),
                agm_machine_model=str(r[1]),
                agm_spare_id=str(r[2] or ""),
                agm_spare_code=str(r[3] or ""),
                agm_relation=str(r[4] or "substitute"),
                agm_status=str(r[5] or "active"),
                agm_record_level=str(r[6] or "complete"),
                agm_confidence=float(r[7] if r[7] is not None else 1.0),
                agm_eff_start=str(r[8]),
                agm_eff_end=str(r[9]),
                agm_updated_at=str(r[10] or ""),
                agm_note=str(r[11] or ""),
            )
            for r in agm_rows
        ]

    def get_agm_compat_rule(self, rule_id: str) -> AgriSpareCompatRule | None:
        for rule in self.list_agm_compat_rules():
            if rule.agm_rule_id == rule_id:
                return rule
        return None

    def seed_agm_compat_rules(self, rows: Sequence[Dict[str, Any]], init_at: str) -> int:
        """装载种子中的适配规则（不推进世代，保持初始世代为 1）。

        兼容多种目录导出字段命名（rule_id/id、machine_model/model/zone、
        spare_id/item_id、spare_code/code/part_code 等）。
        """
        count = 0
        with self._agm_conn:
            for raw in rows or []:
                rule_id = str(self._agm_pick(raw, ("rule_id", "id", "compat_id", "agm_rule_id")) or "").strip()
                model = str(self._agm_pick(
                    raw,
                    ("machine_model", "target_model", "zone", "model", "fit_model", "applicable_model"),
                ) or "").strip()
                if not rule_id or not model:
                    continue
                spare_id = str(self._agm_pick(raw, ("spare_id", "item_id", "spare")) or "").strip()
                spare_code = str(self._agm_pick(
                    raw,
                    ("spare_code", "part_code", "code", "material_code", "料号"),
                ) or "").strip()
                status = self._agm_normalize_status(raw.get("status", "active"), raw)
                level = self._agm_normalize_level(
                    raw.get("record_level", raw.get("completeness", raw.get("level", "complete"))), raw
                )
                try:
                    confidence = float(raw.get("confidence", 1.0) if raw.get("confidence") is not None else 1.0)
                except (TypeError, ValueError):
                    confidence = 1.0
                eff_start = str(self._agm_pick(
                    raw, ("eff_start", "win_start", "start"), "2026-01-01T00:00:00Z",
                )).strip()
                eff_end = str(self._agm_pick(
                    raw, ("eff_end", "win_end", "end"), "2027-12-31T00:00:00Z",
                )).strip()
                relation = str(self._agm_pick(raw, ("relation", "type", "kind"), "substitute") or "substitute")
                updated_at = str(self._agm_pick(raw, ("updated_at", "at"), init_at) or init_at)
                note = str(raw.get("note", raw.get("remark", "")) or "")
                self._agm_conn.execute(
                    "INSERT OR REPLACE INTO agm_compat_rules "
                    "(agm_rule_id, agm_spare_id, agm_spare_code, agm_machine_model, agm_relation, "
                    "agm_status, agm_record_level, agm_confidence, agm_eff_start, agm_eff_end, "
                    "agm_updated_at, agm_note) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        rule_id,
                        spare_id,
                        spare_code,
                        model,
                        relation,
                        status,
                        level,
                        confidence,
                        eff_start,
                        eff_end,
                        updated_at,
                        note,
                    ),
                )
                count += 1
        return count

    @staticmethod
    def _agm_pick(raw: Dict[str, Any], keys: Sequence[str], default: Any = "") -> Any:
        """按候选键顺序取第一个非空值，兼容不同目录导出命名。"""
        for key in keys:
            value = raw.get(key)
            if value is not None and str(value).strip() != "":
                return value
        return default

    @staticmethod
    def _agm_normalize_status(raw_status: Any, payload: Dict[str, Any]) -> str:
        status = str(raw_status or "").strip().lower()
        if payload.get("withdrawn") is True or payload.get("revoked") is True:
            return "withdrawn"
        action = str(payload.get("action", "")).strip().lower()
        if action in {"withdraw", "revoke", "retract", "cancel"}:
            return "withdrawn"
        if status in _AGM_WITHDRAWN_TOKENS:
            return "withdrawn"
        if status in {"active", "confirmed", "approved", "enabled", "ok", "有效", "生效"}:
            return "active"
        return status or "active"

    @staticmethod
    def _agm_normalize_level(raw_level: Any, payload: Dict[str, Any]) -> str:
        if isinstance(payload.get("record_complete"), bool):
            return "complete" if payload["record_complete"] else "partial"
        if isinstance(payload.get("complete"), bool):
            return "complete" if payload["complete"] else "partial"
        level = str(raw_level or "complete").strip().lower()
        if level in {"complete", "confirmed", "full", "verified", "high", "ok", "完整", "已确认"}:
            return "complete"
        if level in {"partial", "incomplete", "unknown", "unverified", "low", "missing", "不全", "待确认"}:
            return "partial"
        return level or "complete"

    def upsert_agm_compat_rule(self, agm_payload: Dict[str, Any], agm_at: str) -> Dict[str, Any]:
        """新增/更新一条适配规则；以 ``status=withdrawn``（或 ``withdrawn=true``）撤回适配。

        若仅提供已存在的 ``rule_id`` 与撤回标记，则只翻转状态，保留原绑定与窗口。
        """
        rule_id = str(agm_payload.get("rule_id", "")).strip()
        if not rule_id:
            raise ValueError("AGM_INVALID_COMPAT_RULE_ID")
        incoming_status = self._agm_normalize_status(agm_payload.get("status", "active"), agm_payload)
        existing = self.get_agm_compat_rule(rule_id)

        if incoming_status == "withdrawn" and existing is not None and not any(
            agm_payload.get(k) is not None for k in ("machine_model", "target_model", "zone", "spare_id", "item_id", "spare_code", "code")
        ):
            with self._agm_conn:
                self._agm_conn.execute(
                    "UPDATE agm_compat_rules SET agm_status='withdrawn', agm_updated_at=?, agm_note=? "
                    "WHERE agm_rule_id=?",
                    (agm_at, str(agm_payload.get("note", existing.agm_note) or existing.agm_note), rule_id),
                )
                self._agm_bump_catalog_gen(agm_at)
            updated = self.get_agm_compat_rule(rule_id)
            return {
                "rule_id": rule_id,
                "status": "withdrawn",
                "withdrawn": True,
                "catalog_generation": self.current_agm_catalog_gen(),
                "rule": updated.serialize_agm_compat_rule() if updated else None,
            }

        model = str(
            agm_payload.get("machine_model", agm_payload.get("target_model", agm_payload.get("zone", "")))
        ).strip()
        spare_id = str(agm_payload.get("spare_id", agm_payload.get("item_id", "")) or "").strip()
        spare_code = str(
            agm_payload.get("spare_code", agm_payload.get("part_code", agm_payload.get("code", "")) or "")
        ).strip()
        if not model:
            raise ValueError("AGM_INVALID_COMPAT_MODEL")
        if not spare_id and not spare_code:
            raise ValueError("AGM_INVALID_COMPAT_BINDING")

        eff_start = str(agm_payload.get("eff_start", "2026-01-01T00:00:00Z")).strip()
        eff_end = str(agm_payload.get("eff_end", "2027-12-31T00:00:00Z")).strip()
        if eff_end <= eff_start:
            raise ValueError("AGM_INVALID_COMPAT_WINDOW")
        relation = str(agm_payload.get("relation", "substitute") or "substitute").strip()
        level = self._agm_normalize_level(agm_payload.get("record_level", "complete"), agm_payload)
        try:
            confidence = float(agm_payload.get("confidence", 1.0))
        except (TypeError, ValueError):
            confidence = 1.0
        note = str(agm_payload.get("note", "") or "")

        with self._agm_conn:
            self._agm_conn.execute(
                "INSERT INTO agm_compat_rules "
                "(agm_rule_id, agm_spare_id, agm_spare_code, agm_machine_model, agm_relation, "
                "agm_status, agm_record_level, agm_confidence, agm_eff_start, agm_eff_end, "
                "agm_updated_at, agm_note) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(agm_rule_id) DO UPDATE SET "
                "agm_spare_id=excluded.agm_spare_id, agm_spare_code=excluded.agm_spare_code, "
                "agm_machine_model=excluded.agm_machine_model, agm_relation=excluded.agm_relation, "
                "agm_status=excluded.agm_status, agm_record_level=excluded.agm_record_level, "
                "agm_confidence=excluded.agm_confidence, agm_eff_start=excluded.agm_eff_start, "
                "agm_eff_end=excluded.agm_eff_end, agm_updated_at=excluded.agm_updated_at, agm_note=excluded.agm_note",
                (
                    rule_id, spare_id, spare_code, model, relation, incoming_status, level,
                    confidence, eff_start, eff_end, agm_at, note,
                ),
            )
            self._agm_bump_catalog_gen(agm_at)
        saved = self.get_agm_compat_rule(rule_id)
        return {
            "rule_id": rule_id,
            "status": incoming_status,
            "withdrawn": incoming_status == "withdrawn",
            "catalog_generation": self.current_agm_catalog_gen(),
            "rule": saved.serialize_agm_compat_rule() if saved else None,
        }

    def _agm_bump_catalog_gen(self, agm_at: str) -> None:
        self._agm_conn.execute(
            "UPDATE agm_edition_ledger SET agm_generation = agm_generation + 1, agm_updated_at = ? "
            "WHERE agm_domain_slot = ?",
            (agm_at, "catalog"),
        )


class AgriSpareBladeProcurementService:
    """M8 刀片按机型替代采购判定的高层服务：串联词典、目录、可见性、双路召回、遥测与适配规则。"""

    def __init__(
        self,
        agm_conn: sqlite3.Connection,
        *,
        lexicon: Optional[AgriSpareLexiconService] = None,
        catalog: Optional[AgriSpareCatalogService] = None,
        restriction: Optional[AgriSpareRestrictionService] = None,
        recall: Optional[AgriSpareRecallService] = None,
        telemetry: Optional[AgriSpareTelemetryService] = None,
        audit: Optional[AgriSpareAuditService] = None,
        compat: Optional[AgriSpareCompatService] = None,
    ) -> None:
        self._agm_conn = agm_conn
        self.agm_compat = compat or AgriSpareCompatService(agm_conn)
        self.agm_lexicon = lexicon or AgriSpareLexiconService(agm_conn)
        self.agm_catalog = catalog or AgriSpareCatalogService(agm_conn)
        self.agm_restriction = restriction or AgriSpareRestrictionService(agm_conn)
        self.agm_recall = recall or AgriSpareRecallService()
        self.agm_telemetry = telemetry or AgriSpareTelemetryService(agm_conn)
        self.agm_audit = audit or AgriSpareAuditService(agm_conn)

    def list_compat_rules(self) -> List[Dict[str, Any]]:
        return [r.serialize_agm_compat_rule() for r in self.agm_compat.list_agm_compat_rules()]

    def upsert_compat_rule(self, payload: Dict[str, Any], at: str) -> Dict[str, Any]:
        return self.agm_compat.upsert_agm_compat_rule(payload, at)

    def search_blades(
        self,
        query_text: str,
        model: str = "",
        at: str = "2026-12-02T10:00:00Z",
        limit: int = 10,
        user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """执行一次完整的刀片机型替代采购判定并返回可 JSON 序列化计划。"""
        parsed = self.agm_lexicon.parse_agm_request(query_text, at)
        items = self.agm_catalog.list_agm_items()
        cat_gen = self.agm_catalog.current_agm_cat_gen()
        visibility = self.agm_restriction.evaluate_agm_items(items, at, user_id)
        rules = self.agm_compat.list_agm_compat_rules()
        strict_rec = self.agm_recall.retrieve_agm_candidates(
            parsed, items, visibility, model or "", agm_tier_mode="strict",
        )
        relaxed_rec = self.agm_recall.retrieve_agm_candidates(
            parsed, items, visibility, model or "", agm_tier_mode="relaxed",
        )
        bundle = self.agm_telemetry.resolve_agm_bundle(items, at)
        plan = agm_build_procurement_plan(
            target_model=model or "",
            query_text=query_text,
            evaluated_at=at,
            items=items,
            visible_ids=visibility.agm_visible_ids,
            strict_hits=strict_rec.agm_hits,
            relaxed_hits=relaxed_rec.agm_hits,
            rules=rules,
            signals=bundle.agm_signals,
            strict_trace=strict_rec.agm_trace,
            relaxation_trace=relaxed_rec.agm_trace,
            catalog_generation=cat_gen,
            limit=limit,
        )
        data = plan.serialize_agm_procurement()
        data["query_analysis"] = {
            "raw_text": parsed.spare_query,
            "normalized_text": parsed.agm_norm_query,
            "expanded_terms": list(parsed.agm_terms),
            "lexicon_generation": parsed.agm_lex_gen,
        }
        data["visibility"] = {
            "visible_count": len(visibility.agm_visible_ids),
            "blocked": [b.serialize_agm_decision() for b in visibility.agm_blocked],
            "all_masked": visibility.agm_all_masked,
            "mask_reason": visibility.agm_mask_reason,
        }
        data["editions"] = self.agm_audit.read_agm_editions().serialize_agm_editions()
        return data
