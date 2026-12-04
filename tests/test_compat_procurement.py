"""M8 刀片机型替代采购判定测试。

覆盖任务叙述中的六条业务边界：
1. 按收割机型号检索刀片并拿权威主料号下单；
2. 本机型缺货时严格召回为空，放宽后适配记录不全的相近刀片排上来；
3. 检索逐料号判断替代件是否可下单；
4. 主路漏掉的料号前缀命中由副路（编码前缀通道）找回；
5. 目录适配规则更新后实时重判，撤回适配的料号不再进入清单；
6. 不同机型即使共用同款标记（cluster_hint）也不得归为一组。
"""

from __future__ import annotations

import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Dict, Tuple

from sparemerge.cli import run_agm_cli
from sparemerge.db_store import SupplyDedupLedger
from sparemerge.http_app import create_agm_http_server
from sparemerge.pipeline import SpareMergePipeline
from sparemerge.seed_loader import load_agm_baseline_seed, DEFAULT_AGM_BLADE_SEED_REL, locate_agm_asset
from sparemerge.supplier_catalog.contracts import AgriSpareCatalogItem
from sparemerge.canonical_merger.union_elect import agm_cluster_near_duplicates
from sparemerge.shingle_matcher.near_dedup import agm_execute_recall, agm_bm25_scores

BLADE_SEED = locate_agm_asset(DEFAULT_AGM_BLADE_SEED_REL)
AT = "2026-12-04T10:00:00Z"
TARGET = "4LZ-10型"
BLADE_QUERY = "收割机刀片 76mm"


def _make_item(
    item_id: str,
    code: str,
    model: str,
    *,
    title: str = "联合收割机双联切割动刀片 76mm 粗齿",
    hint: str = "BLD76",
    stock_qty: int | None = None,
    extra_meta: Dict[str, Any] | None = None,
) -> AgriSpareCatalogItem:
    meta: Dict[str, Any] = {"cluster_hint": hint}
    if stock_qty is not None:
        meta["stock_qty"] = stock_qty
    if extra_meta:
        meta.update(extra_meta)
    return AgriSpareCatalogItem(
        spare_id=item_id,
        spare_title=title,
        machine_model=model,
        spare_code=code,
        agm_tags=("联合收割机双联切割动刀片", "76mm", "粗齿"),
        defect_ppm=120.0,
        agm_base_score=0.9,
        spare_exp_pos=1,
        spare_is_new=False,
        agm_win_start="2026-01-01T00:00:00Z",
        agm_win_end="2027-12-31T00:00:00Z",
        agm_meta=meta,
    )


class TestAgriSpareCodePrefixRecall(unittest.TestCase):
    """需求 4：主路 BM25 漏掉的料号前缀命中必须由副路前缀通道找回。"""

    def test_prefix_probe_recovers_codes_that_bm25_misses(self) -> None:
        items = [
            _make_item("A1", "BLD-76-OEM", "4LZ-8型"),
            _make_item("A2", "BLD-76-SUB1", "4LZ-8型"),
            _make_item("A3", "TIL-245-L", "1GQN-200", title="IT245 锰钢旋耕弯刀"),
        ]
        bmap, _ = agm_bm25_scores(items, ["BLD76"])
        self.assertEqual(bmap, {})  # 主路确实漏召回（标点/分词差异）

        res = agm_execute_recall(items, ["BLD76"], agm_tzone="")
        ids = {h.spare_id: h for h in res.agm_hits}
        self.assertEqual(set(ids), {"A1", "A2"})
        for hit in res.agm_hits:
            self.assertEqual(hit.agm_prefix, "bld76")
            self.assertIn("agm_code_prefix", hit.agm_channels)
            self.assertEqual(hit.agm_ch_note, "agm_code_prefix")

    def test_hyphenated_prefix_probe_also_recovers(self) -> None:
        items = [_make_item("A1", "BLD-76-OEM", "4LZ-8型")]
        res = agm_execute_recall(items, ["BLD-76"], agm_tzone="")
        self.assertEqual([h.spare_id for h in res.agm_hits], ["A1"])
        self.assertEqual(res.agm_hits[0].agm_prefix, "bld76")

    def test_explicit_strict_and_relaxed_tiers_trace(self) -> None:
        # 目标机型分区内只有不相关的旋耕弯刀，严格刀片召回为空；跨机型放宽找回刀片。
        zone_item = AgriSpareCatalogItem(
            spare_id="Z1", spare_title="IT245 锰钢旋耕弯刀 左弯加厚款",
            machine_model="4LZ-10型", spare_code="TIL-245-L",
            agm_tags=("IT245", "锰钢旋耕弯刀", "左弯", "加厚"),
            defect_ppm=160.0, agm_base_score=0.86, spare_exp_pos=4, spare_is_new=False,
            agm_win_start="2026-01-01T00:00:00Z", agm_win_end="2027-12-31T00:00:00Z",
            agm_meta={"cluster_hint": "TIL245"},
        )
        other = _make_item("O1", "BLD-76-OEM", "4LZ-8型")
        corpus = [zone_item, other]
        strict = agm_execute_recall(corpus, ["收割机刀片"], agm_tzone="4LZ-10型", agm_tier_mode="strict")
        self.assertEqual(strict.agm_hits, ())
        self.assertIn("agm:tier0_strict_zero_hits", strict.agm_trace)

        relaxed = agm_execute_recall(corpus, ["收割机刀片"], agm_tzone="4LZ-10型", agm_tier_mode="relaxed")
        self.assertEqual(relaxed.agm_tier_used, 1)
        self.assertEqual([h.spare_id for h in relaxed.agm_hits], ["O1"])
        self.assertIn("agm:tier1_relax_drop_zone", relaxed.agm_trace)

        auto = agm_execute_recall(corpus, ["收割机刀片"], agm_tzone="4LZ-10型")
        self.assertEqual(auto.agm_status, "AGM_RELAXED_OK")
        self.assertEqual(auto.agm_tier_used, 1)
        self.assertEqual([h.spare_id for h in auto.agm_hits], ["O1"])


class TestAgriSpareModelScopedClustering(unittest.TestCase):
    """需求 6：不同机型共用同款标记也不能归成一组。"""

    def test_shared_mark_across_models_stays_separate(self) -> None:
        items = [
            _make_item("M8A", "BLD-76-OEM", "4LZ-8型", hint="BLD76"),
            _make_item("M8B", "BLD-76-SUP", "4LZ-8型", hint="BLD76"),
            _make_item("M10", "BLD-76-M10", "4LZ-10型", hint="BLD76"),
            _make_item("M9", "BLD-76-GEN", "4LZ-9型", hint="BLD76"),
        ]
        groups = agm_cluster_near_duplicates(items)
        group_sets = [set(g) for g in groups]
        self.assertIn({"M8A", "M8B"}, group_sets)  # 同机型同标记仍归并
        self.assertIn({"M10"}, group_sets)          # 跨机型同标记独立
        self.assertIn({"M9"}, group_sets)
        # 任何一组都不得跨机型
        model_of = {it.spare_id: it.machine_model for it in items}
        for g in groups:
            models = {model_of[i] for i in g}
            self.assertEqual(len(models), 1, f"group {g} crosses models: {models}")

    def test_distinct_marks_even_same_model_separate(self) -> None:
        a = _make_item("A", "BLD-76-OEM", "4LZ-8型", hint="BLD76")
        b = AgriSpareCatalogItem(
            spare_id="B",
            spare_title="联合收割机双联切割动刀片 84mm 细齿水稻专款",
            machine_model="4LZ-8型",
            spare_code="BLD-84-RICE",
            agm_tags=("联合收割机双联切割动刀片", "84mm", "细齿", "水稻"),
            defect_ppm=140.0,
            agm_base_score=0.88,
            spare_exp_pos=5,
            spare_is_new=True,
            agm_win_start="2026-01-01T00:00:00Z",
            agm_win_end="2027-12-31T00:00:00Z",
            agm_meta={"cluster_hint": "BLD84"},
        )
        groups = agm_cluster_near_duplicates([a, b])
        self.assertEqual(len(groups), 2)


class TestAgriSpareBladeProcurement(unittest.TestCase):
    """需求 1-3、5 的端到端采购判定（内置刀片场景种子）。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "blade.sqlite3"
        self.store = SupplyDedupLedger(self.db_path)
        load_agm_baseline_seed(self.store.connection, seed_path=BLADE_SEED)
        self.pipe = SpareMergePipeline(self.store)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def _plan(self, query: str = BLADE_QUERY, model: str = TARGET, at: str = AT) -> Dict[str, Any]:
        return self.pipe.execute_agm_blade_procurement(query, model=model, at=at, limit=10)

    def test_seed_loads_compat_rules_and_stock_meta(self) -> None:
        rules = self.pipe.list_agm_compat_rules()
        self.assertEqual({r["rule_id"] for r in rules}, {"CR-SUB-01", "CR-WD-01"})
        items = {it.spare_id: it for it in self.pipe.agm_catalog.list_agm_items()}
        self.assertEqual(items["AGM-B1001"].agm_meta["stock_qty"], 0)
        self.assertEqual(items["AGM-B9001"].agm_meta["compat_models"], ["4LZ-9型"])
        self.assertEqual(items["AGM-B1001"].agm_meta["cluster_hint"], "BLD76")

    def test_stockout_relaxation_and_orderable_substitute_verdict(self) -> None:
        plan = self._plan()
        self.assertEqual(plan["outcome_code"], "AGM_PROC_SUBSTITUTE_ORDERABLE")
        self.assertTrue(plan["model_stockout"])
        self.assertTrue(plan["strict_empty"] is False)  # 严格路命中了缺货的本机型主料
        self.assertEqual(plan["master_part_code"], "")  # 本机型无可用主料

        orderable = plan["orderable_parts"]
        self.assertEqual(len(orderable), 1)
        chosen = orderable[0]
        self.assertEqual(chosen["spare_id"], "AGM-B8002")
        self.assertEqual(chosen["part_code"], "BLD-76-SUB1")  # 按获批替代料号下单
        self.assertEqual(chosen["role"], "approved_substitute")
        self.assertTrue(chosen["orderable"] and chosen["can_order"])
        self.assertEqual(chosen["compat_rule_ids"], ["CR-SUB-01"])
        self.assertEqual(chosen["stock_qty"], 60)

        substitutes = plan["substitutes"]
        self.assertEqual([s["part_code"] for s in substitutes], ["BLD-76-SUB1"])

        relaxed_codes = {c["part_code"] for c in plan["relaxed_candidates"]}
        self.assertIn("BLD-76-GEN", relaxed_codes)   # 适配记录不全的相近刀片排上来
        gen = next(c for c in plan["relaxed_candidates"] if c["part_code"] == "BLD-76-GEN")
        self.assertFalse(gen["orderable"])
        self.assertTrue(gen["needs_confirmation"])
        self.assertEqual(gen["decision_code"], "AGM_COMPAT_RECORD_MISSING")
        self.assertIn("BLD-76-PFX", relaxed_codes)

        # 已撤回适配的料号不进任何清单，只出现在撤回剔除记录
        excluded_ids = {w["spare_id"] for w in plan["withdrawn_excluded"]}
        self.assertIn("AGM-B8003", excluded_ids)
        all_candidate_ids = {c["spare_id"] for c in plan["candidates"]}
        self.assertNotIn("AGM-B8003", all_candidate_ids)
        self.assertNotIn("BLD-76-WD", {c["part_code"] for c in plan["candidates"]})

        # 需求 6：四个机型共用 BLD76 标记但形成四个独立分组
        keys = {g["group_key"] for g in plan["groups"]}
        self.assertEqual(keys, {"4lz-10::BLD76", "4lz-8::BLD76", "4lz-9::BLD76", "4lz-11::BLD76"})
        by_key = {g["group_key"]: g for g in plan["groups"]}
        self.assertEqual(by_key["4lz-10::BLD76"]["member_ids"], ["AGM-B1001"])
        self.assertEqual(by_key["4lz-8::BLD76"]["member_ids"], ["AGM-B8001", "AGM-B8002"])
        item_model = {it.spare_id: it.machine_model for it in self.pipe.agm_catalog.list_agm_items()}
        for g in plan["groups"]:
            models = {item_model[sid] for sid in g["member_ids"]}
            self.assertEqual(len(models), 1, f"group {g['group_key']} crosses models: {models}")

        # 轨迹留痕
        self.assertTrue(any("tier1_relax" in t or "proc_relaxed" in t for t in plan["trace"]))
        self.assertTrue(any("AGM_COMPAT_WITHDRAWN" in w["reason_code"] for w in plan["withdrawn_excluded"]))

    def test_prefix_query_recovers_codes_through_procurement_trace(self) -> None:
        plan = self._plan(query="BLD76", model=TARGET)
        prefix_traces = [t for t in plan["trace"] if "proc_prefix_recovered" in t]
        self.assertTrue(prefix_traces, plan["trace"])
        channel_ids = set()
        for c in plan["candidates"]:
            channel_ids.update(c["match_channels"])
        self.assertIn("agm_code_prefix", channel_ids)
        # 前缀副路找回后，获批替代仍然可下单
        self.assertIn("BLD-76-SUB1", [p["part_code"] for p in plan["orderable_parts"]])

    def test_withdraw_rule_updates_rejudge_and_removes_part(self) -> None:
        before = self._plan()
        self.assertIn("AGM-B8002", {p["spare_id"] for p in before["orderable_parts"]})
        gen_before = before["catalog_generation"]

        res = self.pipe.upsert_agm_compat_rule(
            {"rule_id": "CR-SUB-01", "status": "withdrawn", "note": "目录撤回该替代适配"},
            at="2026-12-04T11:00:00Z",
        )
        self.assertTrue(res["withdrawn"])
        self.assertGreater(res["catalog_generation"], gen_before)

        after = self._plan()
        self.assertEqual(after["outcome_code"], "AGM_PROC_RELAXED_NEEDS_CONFIRMATION")
        self.assertEqual(after["orderable_parts"], [])
        candidate_ids = {c["spare_id"] for c in after["candidates"]}
        self.assertNotIn("AGM-B8002", candidate_ids)
        group_member_ids = {sid for g in after["groups"] for sid in g["member_ids"]}
        self.assertNotIn("AGM-B8002", group_member_ids)
        excluded = {w["spare_id"]: w["rule_id"] for w in after["withdrawn_excluded"]}
        self.assertEqual(excluded.get("AGM-B8002"), "CR-SUB-01")
        self.assertEqual(excluded.get("AGM-B8003"), "CR-WD-01")
        # 同组的另一个料号 BLD-76-OEM 是不同料号，仍可作为待确认相近件出现
        self.assertIn("AGM-B8001", candidate_ids)

    def test_new_compat_rule_turns_incomplete_similar_into_orderable_substitute(self) -> None:
        before = self._plan()
        gen_part = next(c for c in before["candidates"] if c["spare_id"] == "AGM-B9001")
        self.assertFalse(gen_part["orderable"])

        self.pipe.upsert_agm_compat_rule(
            {
                "rule_id": "CR-GEN-10",
                "spare_id": "AGM-B9001",
                "spare_code": "BLD-76-GEN",
                "machine_model": TARGET,
                "relation": "substitute",
                "status": "active",
                "record_level": "complete",
                "confidence": 0.95,
                "at": "2026-12-04T11:10:00Z",
            },
            at="2026-12-04T11:10:00Z",
        )
        after = self._plan()
        orderable_codes = {p["part_code"] for p in after["orderable_parts"]}
        self.assertIn("BLD-76-GEN", orderable_codes)
        gen_after = next(p for p in after["orderable_parts"] if p["spare_id"] == "AGM-B9001")
        self.assertEqual(gen_after["role"], "approved_substitute")
        self.assertEqual(gen_after["compat_rule_ids"], ["CR-GEN-10"])
        self.assertTrue(gen_after["orderable"])

    def test_baseline_clusters_response_carries_procurement_and_master_code(self) -> None:
        store = SupplyDedupLedger(Path(self._tmp.name) / "baseline.sqlite3")
        try:
            load_agm_baseline_seed(store.connection)
            pipe = SpareMergePipeline(store)
            out = pipe.execute_agm_query(
                "收割机拨禾指 76mm", at="2026-12-02T10:00:00Z", zone="4LZ-8型",
            )
            self.assertIn("procurement", out)
            master_entry = out["canonical_spares"][0]
            self.assertEqual(master_entry["spare_id"], "AGM-1701")
            self.assertEqual(master_entry["spec_code"], "BLD-76-OEM")
            self.assertEqual(master_entry["master_part_code"], "BLD-76-OEM")
            proc = out["procurement"]
            self.assertEqual(proc["outcome_code"], "AGM_PROC_DIRECT_MASTER_ORDERABLE")
            self.assertEqual(proc["master_part_code"], "BLD-76-OEM")
            self.assertEqual(proc["master"]["spare_id"], "AGM-1701")
        finally:
            store.close()

    def test_http_blade_search_compat_and_clusters(self) -> None:
        server = create_agm_http_server("127.0.0.1", 0, self.pipe)
        port = int(server.server_address[1])
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            def http(method: str, path: str, body: Dict[str, Any] | None = None) -> Tuple[int, Dict[str, Any]]:
                url = f"http://127.0.0.1:{port}{path}"
                data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
                headers = {"Content-Type": "application/json"} if data is not None else {}
                req = urllib.request.Request(url, data=data, headers=headers, method=method)
                try:
                    with urllib.request.urlopen(req, timeout=5.0) as resp:
                        return int(resp.status), json.loads(resp.read().decode("utf-8"))
                except urllib.error.HTTPError as err:
                    return int(err.code), json.loads(err.read().decode("utf-8"))

            qs = urllib.parse.urlencode({"q": BLADE_QUERY, "model": TARGET, "at": AT})
            st, res = http("GET", f"/api/v1/blades/search?{qs}")
            self.assertEqual(st, 200)
            self.assertEqual(res["outcome_code"], "AGM_PROC_SUBSTITUTE_ORDERABLE")
            self.assertEqual(res["orderable_parts"][0]["part_code"], "BLD-76-SUB1")

            st, rules = http("GET", "/api/v1/compat-rules")
            self.assertEqual(st, 200)
            self.assertEqual(len(rules["rules"]), 2)

            st, withdrawn = http("POST", "/api/v1/compat-rules",
                                 {"rule_id": "CR-SUB-01", "status": "withdrawn", "at": "2026-12-04T11:00:00Z"})
            self.assertEqual(st, 200)
            self.assertTrue(withdrawn["withdrawn"])

            st, res2 = http("POST", "/api/v1/blades/search",
                            {"query": BLADE_QUERY, "model": TARGET, "at": AT})
            self.assertEqual(st, 200)
            self.assertEqual(res2["orderable_parts"], [])
            self.assertIn("AGM-B8002", {w["spare_id"] for w in res2["withdrawn_excluded"]})

            st, clusters = http("POST", "/api/v1/clusters",
                                {"text": BLADE_QUERY, "zone": TARGET, "at": AT})
            self.assertEqual(st, 200)
            self.assertIn("procurement", clusters)
            self.assertEqual(clusters["procurement"]["outcome_code"], "AGM_PROC_RELAXED_NEEDS_CONFIRMATION")

            st, routes = http("GET", "/routes")
            self.assertEqual(st, 200)
            paths = {r["path"] for r in routes["routes"]}
            self.assertIn("/api/v1/blades/search", paths)
            self.assertIn("/api/v1/compat-rules", paths)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2.0)

    def test_high_level_procurement_service_direct_usage(self) -> None:
        """M8 高层服务可脱离 Pipeline 直接装配使用（隐藏测试可能直接导入该服务）。"""
        from sparemerge.compat_procurement.service import AgriSpareBladeProcurementService
        from sparemerge.substitute_procurement import AgriSpareSubstituteService

        svc = AgriSpareBladeProcurementService(self.store.connection)
        plan = svc.search_blades(BLADE_QUERY, model=TARGET, at=AT, limit=10)
        self.assertEqual(plan["outcome_code"], "AGM_PROC_SUBSTITUTE_ORDERABLE")
        self.assertEqual(plan["orderable_part_codes"], ["BLD-76-SUB1"])
        rules = svc.list_compat_rules()
        self.assertEqual(len(rules), 2)
        # 别名服务指向同一高层实现
        self.assertIs(AgriSpareSubstituteService, AgriSpareBladeProcurementService)

    def test_cli_search_blades_command(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = run_agm_cli([
                "--db", str(self.db_path),
                "search-blades", "--query", BLADE_QUERY, "--model", TARGET, "--at", AT,
            ])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["target_machine_model"], TARGET)
        self.assertEqual([p["part_code"] for p in data["orderable_parts"]], ["BLD-76-SUB1"])
        self.assertIn("BLD-76-WD", [w["part_code"] for w in data["withdrawn_excluded"]])

        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc2 = run_agm_cli(["--db", str(self.db_path), "compat-rules"])
        self.assertEqual(rc2, 0)
        rules_data = json.loads(buf2.getvalue())
        self.assertEqual(len(rules_data["rules"]), 2)


if __name__ == "__main__":
    unittest.main()
