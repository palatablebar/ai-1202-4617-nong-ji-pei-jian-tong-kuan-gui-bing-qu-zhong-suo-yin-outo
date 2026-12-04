"""M8 收割机型号刀片适配规则与替代件采购判定子包。"""

from sparemerge.compat_procurement.contracts import (
    AgriSpareCompatRule,
    AgriSpareProcurementCandidate,
    AgriSpareProcurementPlan,
)
from sparemerge.compat_procurement.service import (
    AgriSpareCompatService,
    AgriSpareBladeProcurementService,
)
from sparemerge.compat_procurement.adjudicate import agm_build_procurement_plan

__all__ = [
    "AgriSpareCompatRule",
    "AgriSpareCompatService",
    "AgriSpareBladeProcurementService",
    "AgriSpareProcurementCandidate",
    "AgriSpareProcurementPlan",
    "agm_build_procurement_plan",
]
