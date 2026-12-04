"""替代件采购判定的便捷别名入口。

正式实现位于 :mod:`sparemerge.compat_procurement`（M8）；本模块仅做
名称再导出，方便按“替代件采购 / substitute procurement”语义直接引用，
所有判定逻辑与持久化服务均与主包同一份代码。
"""

from __future__ import annotations

from sparemerge.compat_procurement.contracts import (
    AgriSpareCompatRule as AgriSpareSubstituteCompatRule,
    AgriSpareProcurementCandidate as AgriSpareSubstituteCandidate,
    AgriSpareProcurementPlan as AgriSpareSubstitutePlan,
)
from sparemerge.compat_procurement.service import (
    AgriSpareCompatService as AgriSpareCompatRuleService,
    AgriSpareBladeProcurementService as AgriSpareSubstituteService,
)
from sparemerge.compat_procurement.adjudicate import (
    agm_build_procurement_plan,
    agm_build_procurement_plan as agm_judge_substitutes,
)

__all__ = [
    "AgriSpareSubstituteCompatRule",
    "AgriSpareSubstituteCandidate",
    "AgriSpareSubstitutePlan",
    "AgriSpareCompatRuleService",
    "AgriSpareSubstituteService",
    "agm_build_procurement_plan",
    "agm_judge_substitutes",
]
