from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class AgriSpareRecallHit:
    spare_id: str
    agm_bm25: float
    agm_sec_raw: float
    agm_rrf: float
    agm_ips: float
    agm_matched: Tuple[str, ...]
    agm_ch_note: str
    agm_tier: int = 0
    agm_prefix: str = ""
    agm_channels: Tuple[str, ...] = field(default_factory=tuple)

    def serialize_agm_hit(self) -> Dict[str, Any]:
        agm_out: Dict[str, Any] = {
            "spare_id": self.spare_id,
            "bm25_raw": round(self.agm_bm25, 6),
            "secondary_raw": round(self.agm_sec_raw, 6),
            "rrf_score": round(self.agm_rrf, 6),
            "ips_weight": round(self.agm_ips, 6),
            "matched_terms": list(self.agm_matched),
            "channel_note": self.agm_ch_note,
            "relaxation_tier": self.agm_tier,
            "channels": list(self.agm_channels),
        }
        if self.agm_prefix:
            agm_out["prefix_match"] = self.agm_prefix
        return agm_out


@dataclass(frozen=True)
class AgriSpareRecallResult:
    agm_status: str
    agm_tier_used: int
    agm_trace: Tuple[str, ...] = field(default_factory=tuple)
    agm_hits: Tuple[AgriSpareRecallHit, ...] = field(default_factory=tuple)

    def serialize_agm_recall(self) -> Dict[str, Any]:
        return {
            "status_code": self.agm_status,
            "relaxation_tier": self.agm_tier_used,
            "relaxation_trace": list(self.agm_trace),
            "hits": [h.serialize_agm_hit() for h in self.agm_hits],
        }
