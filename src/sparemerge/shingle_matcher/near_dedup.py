import math
import re
from typing import Dict, List, Sequence, Tuple

from sparemerge.supplier_catalog.contracts import AgriSpareCatalogItem
from sparemerge.shingle_matcher.contracts import AgriSpareRecallHit, AgriSpareRecallResult

_AGM_DOC_TOK_RE = re.compile(r"[0-9a-zA-Z\u4e00-\u9fff]+")


def agm_doc_tokens(spare_part: AgriSpareCatalogItem) -> List[str]:
    agm_pass = str(spare_part.agm_meta.get("passage", ""))
    agm_comb = f"{spare_part.spare_title} {spare_part.spare_code} {' '.join(spare_part.agm_tags)} {agm_pass}".lower()
    agm_base = _AGM_DOC_TOK_RE.findall(agm_comb)
    agm_pcs = list(agm_base)
    for agm_tk in agm_base:
        if any("\u4e00" <= ch <= "\u9fff" for ch in agm_tk) and len(agm_tk) >= 2:
            for agm_bi in range(len(agm_tk) - 1):
                agm_pcs.append(agm_tk[agm_bi:agm_bi + 2])
    return agm_pcs


def agm_query_subterms(agm_terms: Sequence[str]) -> List[str]:
    agm_out: List[str] = []
    agm_seen = set()
    for agm_tm in agm_terms:
        agm_cl = agm_tm.lower().strip()
        if agm_cl and agm_cl not in agm_seen:
            agm_seen.add(agm_cl)
            agm_out.append(agm_cl)
        if any("\u4e00" <= ch <= "\u9fff" for ch in agm_cl) and len(agm_cl) >= 2:
            for agm_bi in range(len(agm_cl) - 1):
                agm_bg = agm_cl[agm_bi:agm_bi + 2]
                if agm_bg not in agm_seen:
                    agm_seen.add(agm_bg)
                    agm_out.append(agm_bg)
    return agm_out


def agm_bm25_scores(
    spare_parts: Sequence[AgriSpareCatalogItem],
    agm_qterms: Sequence[str],
    agm_bscale: float = 1.0,
) -> Tuple[Dict[str, float], Dict[str, Tuple[str, ...]]]:
    agm_ndocs = len(spare_parts)
    if agm_ndocs == 0:
        return {}, {}
    agm_exp_q = agm_query_subterms(agm_qterms)
    agm_tok_map = {it.spare_id: agm_doc_tokens(it) for it in spare_parts}
    agm_avg = sum(len(t) for t in agm_tok_map.values()) / float(agm_ndocs)
    if agm_avg <= 0.0:
        return {}, {}
    agm_df: Dict[str, int] = {}
    for agm_tlist in agm_tok_map.values():
        for agm_ut in set(agm_tlist):
            agm_df[agm_ut] = agm_df.get(agm_ut, 0) + 1

    agm_scores: Dict[str, float] = {}
    agm_m_map: Dict[str, Tuple[str, ...]] = {}
    for spare_part in spare_parts:
        agm_dtoks = agm_tok_map[spare_part.spare_id]
        agm_dlen = len(agm_dtoks)
        agm_tf: Dict[str, int] = {}
        for agm_t in agm_dtoks:
            agm_tf[agm_t] = agm_tf.get(agm_t, 0) + 1
        agm_tot = 0.0
        agm_matched: List[str] = []
        agm_blob = f"{spare_part.spare_title} {spare_part.spare_code} {' '.join(spare_part.agm_tags)} {spare_part.agm_meta.get('passage', '')}".lower()
        for agm_qt in agm_exp_q:
            agm_fr = agm_tf.get(agm_qt, 0)
            if agm_fr == 0 and agm_qt in agm_blob:
                agm_fr = 1
            if agm_fr > 0:
                agm_matched.append(agm_qt)
                agm_dfv = agm_df.get(agm_qt, 1)
                agm_idf = math.log(1.0 + (agm_ndocs - agm_dfv + 0.5) / (agm_dfv + 0.5))
                agm_den = agm_fr + 1.5 * (0.25 + 0.75 * (agm_dlen / agm_avg))
                agm_tot += agm_idf * (agm_fr * 2.5) / agm_den
        if agm_tot > 0.0:
            agm_scores[spare_part.spare_id] = agm_tot * agm_bscale
            agm_m_map[spare_part.spare_id] = tuple(sorted(set(agm_matched)))
    return agm_scores, agm_m_map


def agm_char_shingles(agm_text: str, agm_w: int = 2) -> set:
    agm_cmp = "".join(agm_text.lower().split())
    if len(agm_cmp) < agm_w:
        return {agm_cmp} if agm_cmp else set()
    return {agm_cmp[i:i + agm_w] for i in range(len(agm_cmp) - agm_w + 1)}


def agm_shingle_jaccard(agm_left: str, agm_right: str) -> float:
    agm_sa, agm_sb = agm_char_shingles(agm_left), agm_char_shingles(agm_right)
    if not agm_sa or not agm_sb:
        return 0.0
    return len(agm_sa & agm_sb) / float(len(agm_sa | agm_sb))


def agm_secondary_channel_score(
    spare_part: AgriSpareCatalogItem,
    agm_qterms: Sequence[str],
    agm_tzone: str,
    agm_sscale: float = 1.0,
) -> Tuple[float, str]:
    agm_qj = " ".join(agm_qterms)
    agm_jac = agm_shingle_jaccard(agm_qj, spare_part.spare_title + " " + spare_part.spare_code)
    agm_zb = 0.25 if (agm_tzone and spare_part.machine_model == agm_tzone) else 0.0
    return (agm_jac + agm_zb) * agm_sscale, "agm_shingle_jaccard"


_AGM_CODE_RUN_RE = re.compile(r"[0-9a-zA-Z][0-9a-zA-Z._/\-]*")
_AGM_HAS_LETTER_RE = re.compile(r"[a-zA-Z一-鿿]")
_AGM_HAS_DIGIT_RE = re.compile(r"\d")


def agm_normalize_code_text(agm_text: str) -> str:
    """去除料号中的标点/空白并小写，使 ``BLD-76`` 与 ``BLD76`` 可按前缀对齐。"""
    return re.sub(r"[^0-9a-z一-鿿]+", "", str(agm_text).lower())


def agm_extract_code_probes(agm_qterms: Sequence[str]) -> List[str]:
    """从查询词中抽取料号前缀探针（同时含字母与数字的编码片段），长探针优先。"""
    agm_probes: List[str] = []
    agm_seen = set()
    for agm_term in agm_qterms:
        agm_raw = str(agm_term).strip()
        if not agm_raw:
            continue
        agm_cands = [agm_raw]
        agm_cands.extend(_AGM_CODE_RUN_RE.findall(agm_raw))
        for agm_cand in agm_cands:
            if not (_AGM_HAS_LETTER_RE.search(agm_cand) and _AGM_HAS_DIGIT_RE.search(agm_cand)):
                continue
            agm_norm = agm_normalize_code_text(agm_cand)
            if len(agm_norm) >= 3 and agm_norm not in agm_seen:
                agm_seen.add(agm_norm)
                agm_probes.append(agm_norm)
    return sorted(agm_probes, key=lambda p: (-len(p), p))


def agm_code_prefix_probe(
    spare_part: AgriSpareCatalogItem,
    agm_probes: Sequence[str],
) -> str:
    """返回命中该配件料号前缀的最长探针；未命中返回空串。

    判定按去标点归一化后的料号做前缀匹配（查询给前缀、目录存完整料号），
    覆盖主路 BM25 因 ``BLD76`` 与 ``BLD-76-OEM`` 分词/子串差异而漏召回的情形。
    """
    agm_code_norm = agm_normalize_code_text(spare_part.spare_code)
    if not agm_code_norm:
        return ""
    for agm_probe in agm_probes:  # 探针已按长度降序
        if agm_code_norm.startswith(agm_probe):
            return agm_probe
        agm_segments = [
            agm_normalize_code_text(seg)
            for seg in re.split(r"[^0-9a-zA-Z一-鿿]+", str(spare_part.spare_code))
            if seg
        ]
        if any(seg and seg.startswith(agm_probe) for seg in agm_segments):
            return agm_probe
    return ""


def agm_permutation_invariant_cluster_score(
    agm_pred: Sequence[Sequence[str]],
    agm_gold: Sequence[Sequence[str]],
) -> float:
    agm_ps = [set(c) for c in agm_pred if c]
    agm_gs = [set(c) for c in agm_gold if c]
    if not agm_ps and not agm_gs:
        return 1.0
    if not agm_ps or not agm_gs:
        return 0.0
    agm_tot = sum(len(g) for g in agm_gs)
    if agm_tot == 0:
        return 1.0
    agm_np, agm_ng = len(agm_ps), len(agm_gs)
    agm_best = 0

    def agm_dfs(agm_idx: int, agm_mask: int, agm_acc: int) -> None:
        nonlocal agm_best
        if agm_idx == agm_np:
            if agm_acc > agm_best:
                agm_best = agm_acc
            return
        agm_dfs(agm_idx + 1, agm_mask, agm_acc)
        for agm_j in range(agm_ng):
            if not (agm_mask & (1 << agm_j)):
                agm_ov = len(agm_ps[agm_idx] & agm_gs[agm_j])
                agm_dfs(agm_idx + 1, agm_mask | (1 << agm_j), agm_acc + agm_ov)

    agm_dfs(0, 0, 0)
    return round(agm_best / float(agm_tot), 6)


def agm_ips_weight(agm_exp_pos: int) -> float:
    agm_p = max(1, int(agm_exp_pos))
    agm_prop = 1.0 / math.log2(agm_p + 1.0)
    return min(2.0, 1.0 / agm_prop)


def _agm_dual_pass(
    agm_vis_items: Sequence[AgriSpareCatalogItem],
    agm_qterms: Sequence[str],
    agm_tzone: str,
    agm_bscale: float,
    agm_sscale: float,
    agm_tier: int,
    agm_extra_probes: Sequence[str] = (),
) -> List[AgriSpareRecallHit]:
    agm_pool = [it for it in agm_vis_items if not agm_tzone or it.machine_model == agm_tzone]
    if not agm_pool:
        return []
    agm_bmap, agm_mmap = agm_bm25_scores(agm_pool, agm_qterms, agm_bscale=agm_bscale)

    agm_smap: Dict[str, float] = {}
    agm_nmap: Dict[str, str] = {}
    for spare_part in agm_pool:
        if spare_part.spare_id in agm_bmap:
            agm_sv, agm_nt = agm_secondary_channel_score(spare_part, agm_qterms, agm_tzone, agm_sscale=agm_sscale)
            agm_smap[spare_part.spare_id] = agm_sv
            agm_nmap[spare_part.spare_id] = agm_nt

    agm_probes = agm_extract_code_probes(agm_qterms)
    for agm_extra in agm_extra_probes:
        agm_en = agm_normalize_code_text(agm_extra)
        if len(agm_en) >= 3 and agm_en not in agm_probes:
            agm_probes.append(agm_en)
    agm_pfmap: Dict[str, str] = {}
    for spare_part in agm_pool:
        agm_probe = agm_code_prefix_probe(spare_part, agm_probes)
        if agm_probe:
            agm_pfmap[spare_part.spare_id] = agm_probe

    agm_bord = sorted(agm_bmap, key=lambda iid: (-agm_bmap[iid], iid))
    agm_sord = sorted(agm_smap, key=lambda iid: (-agm_smap[iid], iid))
    agm_pford = sorted(
        agm_pfmap,
        key=lambda iid: (-len(agm_pfmap[iid]), _agm_item_code(agm_pool, iid), iid),
    )
    agm_brk = {iid: idx + 1 for idx, iid in enumerate(agm_bord)}
    agm_srk = {iid: idx + 1 for idx, iid in enumerate(agm_sord)}
    agm_pfrk = {iid: idx + 1 for idx, iid in enumerate(agm_pford)}
    agm_imap = {it.spare_id: it for it in agm_pool}

    agm_union: List[str] = []
    agm_union_seen = set()
    for agm_iid in list(agm_bord) + list(agm_pford):
        if agm_iid not in agm_union_seen:
            agm_union_seen.add(agm_iid)
            agm_union.append(agm_iid)

    agm_out: List[AgriSpareRecallHit] = []
    for agm_iid in agm_union:
        agm_channels: List[str] = []
        agm_rrf = 0.0
        if agm_iid in agm_brk:
            agm_rrf += 1.0 / (60.0 + agm_brk[agm_iid])
            agm_channels.append("agm_bm25")
        if agm_iid in agm_srk:
            agm_rrf += 1.0 / (60.0 + agm_srk[agm_iid])
            agm_channels.append("agm_shingle")
        if agm_iid in agm_pfrk:
            agm_rrf += 1.0 / (60.0 + agm_pfrk[agm_iid])
            agm_channels.append("agm_code_prefix")
        agm_iw = agm_ips_weight(agm_imap[agm_iid].spare_exp_pos)
        agm_prefix = agm_pfmap.get(agm_iid, "")
        if agm_prefix and "agm_code_prefix" not in agm_channels:
            agm_channels.append("agm_code_prefix")
        if agm_iid in agm_pfmap and agm_iid not in agm_bmap:
            agm_ch_note = "agm_code_prefix"
        else:
            agm_ch_note = agm_nmap.get(agm_iid, "agm_rrf")
        agm_out.append(
            AgriSpareRecallHit(
                spare_id=agm_iid,
                agm_bm25=agm_bmap.get(agm_iid, 0.0),
                agm_sec_raw=agm_smap.get(agm_iid, 0.0),
                agm_rrf=agm_rrf * (0.85 + 0.15 * agm_iw),
                agm_ips=agm_iw,
                agm_matched=agm_mmap.get(agm_iid, ()),
                agm_ch_note=agm_ch_note,
                agm_tier=agm_tier,
                agm_prefix=agm_prefix,
                agm_channels=tuple(agm_channels),
            )
        )
    agm_out.sort(key=lambda h: (-h.agm_rrf, h.spare_id))
    return agm_out


def _agm_item_code(agm_pool: Sequence[AgriSpareCatalogItem], agm_iid: str) -> str:
    for agm_it in agm_pool:
        if agm_it.spare_id == agm_iid:
            return agm_it.spare_code
    return agm_iid


def agm_execute_recall(
    agm_vis_items: Sequence[AgriSpareCatalogItem],
    agm_qterms: Sequence[str],
    agm_tzone: str = "",
    agm_all_masked: bool = False,
    agm_mreason: str = "",
    agm_bscale: float = 1.0,
    agm_sscale: float = 1.0,
    agm_tier_mode: str = "auto",
) -> AgriSpareRecallResult:
    if agm_all_masked:
        return AgriSpareRecallResult(
            agm_status=agm_mreason or "AGM_ALL_MASKED",
            agm_tier_used=0,
            agm_trace=("agm:all_candidates_masked",),
            agm_hits=(),
        )
    if not agm_vis_items:
        return AgriSpareRecallResult(
            agm_status="AGM_CORPUS_EMPTY",
            agm_tier_used=0,
            agm_trace=("agm:visible_corpus_empty",),
            agm_hits=(),
        )
    agm_mode = agm_tier_mode if agm_tier_mode in ("auto", "strict", "relaxed") else "auto"
    agm_trc: List[str] = ["agm:tier0_strict_visible_recall"]
    agm_t0 = _agm_dual_pass(agm_vis_items, agm_qterms, agm_tzone, agm_bscale, agm_sscale, agm_tier=0)

    if agm_mode == "strict":
        if agm_t0:
            return AgriSpareRecallResult(
                agm_status="AGM_OK",
                agm_tier_used=0,
                agm_trace=tuple(agm_trc),
                agm_hits=tuple(agm_t0),
            )
        agm_trc.append("agm:tier0_strict_zero_hits")
        return AgriSpareRecallResult(
            agm_status="AGM_ZERO_RELEVANT_HITS",
            agm_tier_used=0,
            agm_trace=tuple(agm_trc),
            agm_hits=(),
        )

    if agm_mode == "relaxed":
        agm_trc.append("agm:tier1_relax_drop_zone")
        agm_t1 = _agm_dual_pass(agm_vis_items, agm_qterms, "", agm_bscale, agm_sscale, agm_tier=1)
        if agm_t1:
            return AgriSpareRecallResult(
                agm_status="AGM_RELAXED_OK",
                agm_tier_used=1,
                agm_trace=tuple(agm_trc),
                agm_hits=tuple(agm_t1),
            )
        agm_trc.append("agm:zero_relevant_hits")
        return AgriSpareRecallResult(
            agm_status="AGM_ZERO_RELEVANT_HITS",
            agm_tier_used=1,
            agm_trace=tuple(agm_trc),
            agm_hits=(),
        )

    if agm_t0:
        return AgriSpareRecallResult(
            agm_status="AGM_OK",
            agm_tier_used=0,
            agm_trace=tuple(agm_trc),
            agm_hits=tuple(agm_t0),
        )

    if agm_tzone:
        agm_trc.append("agm:tier1_relax_drop_zone")
        agm_t1 = _agm_dual_pass(agm_vis_items, agm_qterms, "", agm_bscale, agm_sscale, agm_tier=1)
        if agm_t1:
            return AgriSpareRecallResult(
                agm_status="AGM_RELAXED_OK",
                agm_tier_used=1,
                agm_trace=tuple(agm_trc),
                agm_hits=tuple(agm_t1),
            )

    agm_trc.append("agm:zero_relevant_hits")
    return AgriSpareRecallResult(
        agm_status="AGM_ZERO_RELEVANT_HITS",
        agm_tier_used=0,
        agm_trace=tuple(agm_trc),
        agm_hits=(),
    )
