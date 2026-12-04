"""农机配件同款归并去重索引后端服务包。"""

from sparemerge.db_store import SupplyDedupLedger, resolve_agm_db_path
from sparemerge.pipeline import SpareMergePipeline
from sparemerge.seed_loader import load_agm_baseline_seed, load_agm_dirty_bundle
from sparemerge.compat_procurement import (
    AgriSpareCompatRule,
    AgriSpareCompatService,
    AgriSpareBladeProcurementService,
    AgriSpareProcurementCandidate,
    AgriSpareProcurementPlan,
    agm_build_procurement_plan,
)

PACKAGE_NAME = "sparemerge"
SERVICE_TITLE = "农机配件同款归并去重索引"
DEFAULT_PORT = 18256
DEFAULT_ENDPOINT = "/api/v1/clusters"
BLADE_PROCUREMENT_ENDPOINT = "/api/v1/blades/search"
COMPAT_RULES_ENDPOINT = "/api/v1/compat-rules"
METRIC_FIELD = "defect_ppm"
METRIC_UNIT = "ppm"
ALT_METRIC_UNIT = "pct"
ZONE_FIELD = "machine_model"
ARCHETYPE_MODE = "dedup"
RESULT_COLLECTION_KEY = "canonical_spares"


def describe_agm_package() -> dict[str, object]:
    """返回服务包元信息，便于自检与路由清单核对。"""
    return {
        "package": PACKAGE_NAME,
        "title": SERVICE_TITLE,
        "port": DEFAULT_PORT,
        "endpoint": DEFAULT_ENDPOINT,
        "blade_endpoint": BLADE_PROCUREMENT_ENDPOINT,
        "compat_endpoint": COMPAT_RULES_ENDPOINT,
        "metric": METRIC_FIELD,
        "unit": METRIC_UNIT,
        "zone_field": ZONE_FIELD,
        "mode": ARCHETYPE_MODE,
    }


__all__ = [
    "ARCHETYPE_MODE",
    "BLADE_PROCUREMENT_ENDPOINT",
    "COMPAT_RULES_ENDPOINT",
    "DEFAULT_ENDPOINT",
    "DEFAULT_PORT",
    "METRIC_FIELD",
    "METRIC_UNIT",
    "PACKAGE_NAME",
    "RESULT_COLLECTION_KEY",
    "SERVICE_TITLE",
    "ZONE_FIELD",
    "AgriSpareCompatRule",
    "AgriSpareCompatService",
    "AgriSpareProcurementCandidate",
    "AgriSpareProcurementPlan",
    "SupplyDedupLedger",
    "SpareMergePipeline",
    "agm_build_procurement_plan",
    "describe_agm_package",
    "load_agm_baseline_seed",
    "load_agm_dirty_bundle",
    "resolve_agm_db_path",
]
