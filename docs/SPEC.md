# 农机配件同款归并去重索引接口与数据契约规范

## 1. 服务定位

- **包名**：`sparemerge`
- **使用角色**：农机配件供应链目录专员
- **主业务对象**：多供应商重复上报的农机易损件目录条目
- **主业务结果**：经等价类归并并选定权威主料号的精简检索索引
- **核心指标字段**：`defect_ppm`（标准单位 `ppm`，兼容辅助单位 `pct`，换算倍率 `10000.0`）
- **业务分区字段**：`machine_model`

## 2. SQLite WAL 数据表清单

| 表名 | 角色 | 主键 / 唯一约束 |
| --- | --- | --- |
| `agm_edition_ledger` | 四维世代台账（lexicon/catalog/restriction/telemetry） | `PRIMARY KEY (agm_domain_slot)` |
| `agm_lexicon_rules` | 词典映射与生效时间窗规则 | `PRIMARY KEY (agm_rule_id)` |
| `agm_active_spares` | 在线主目录记录 | `PRIMARY KEY (spare_id)` |
| `agm_staged_spares` | 暂存待发布批次（坏行已隔离） | `PRIMARY KEY (agm_batch_id, spare_id)` |
| `agm_catalog_snapshots` | 历史目录世代全量快照 | `PRIMARY KEY (agm_generation)` |
| `agm_restriction_rules` | 禁售/停权独立约束表（不随目录回滚覆盖） | `PRIMARY KEY (spare_id, agm_win_start)` |
| `agm_telemetry_feed` | 双时点（采样/到达）遥测与实验观测流水 | 索引 `(spare_id, agm_sampled_at)` |
| `agm_issued_receipts` | 已签发回执与四维世代摘要台账 | `PRIMARY KEY (agm_receipt_id)` |
| `agm_runtime_state` | 授权凭据、Schema 版本与熔断开关状态 | `PRIMARY KEY (agm_state_key)` |
| `agm_compat_rules` | 目录机型适配规则（料号↔机型、替代关系、完整度、active/withdrawn 状态与生效窗） | `PRIMARY KEY (agm_rule_id)` |

## 3. HTTP API 端点与状态码

- `GET /healthz` → `200 OK`：返回 WAL 模式、各表计数、四维世代与熔断状态。
- `GET /routes` → `200 OK`：返回全部已注册路由清单。
- `GET /api/v1/editions` → `200 OK`：返回当前四维世代号与有效 Schema。
- `GET|POST /api/v1/clusters` → `200 OK`：执行主查询，返回 `canonical_spares`、词典解析、可见性决策、召回轨迹、遥测摘要及绑定世代的 `receipt`。
- `POST /api/v1/lexicon` → `200 OK` / `400 Bad Request`：写入或更新词典规则并递增 `lexicon` 世代。
- `POST /api/v1/catalog/stage` → `200 OK`：校验待发布批次，合法行写入暂存表，非法行原样返回至 `rejected`。
- `POST /api/v1/catalog/publish` → `200 OK` / `409 Conflict`：校验 `expected_generation` 乐观锁后签发新世代。
- `POST /api/v1/catalog/restore` → `200 OK` / `409 Conflict`：按历史快照恢复主目录并继续递增目录世代号，保留独立禁售约束。
- `POST /api/v1/restrictions` / `POST /api/v1/grants` / `POST /api/v1/telemetry` → `200 OK`：分别推进 `restriction`（禁售/授权）与 `telemetry` 世代。
- `GET|POST /api/v1/blades/search` → `200 OK`：按收割机型号（`model`/`zone`/`machine_model`）检索刀片，返回 `outcome_code`、`master_part_code`（主料号）、`orderable_parts`（可下单主料/获批替代）、`substitutes`、`relaxed_candidates`（适配记录不全、`orderable=false` 待确认）、`stockout_parts`、`withdrawn_excluded`（撤回适配料号剔除）、机型隔离 `groups` 与严格/放宽轨迹。别名路由 `/api/v1/substitutes`、`/api/v1/blade-search` 等价。
- `GET|POST /api/v1/compat-rules` → `200 OK` / `400 Bad Request`：列出或写入/撤回目录机型适配规则；`status=withdrawn`（或 `withdrawn=true`/`action=withdraw`）撤回适配并递增 `catalog` 世代，下一次检索立即重判。别名路由 `/api/v1/compat`、`/api/v1/catalog/compat-rules` 等价。
- `GET /api/v1/receipts/<receipt_id>` → `200 OK`（有效） / `409 Conflict`（世代已漂移） / `404 Not Found`。
- `POST /api/v1/receipts/<receipt_id>/feedback` → `200 OK` / `409 Conflict`（陈旧回执拦截）。

## 4. CLI 子命令约定

- `python3 -m sparemerge init-db [--force]`：建表并幂等装载 `sample_data/baseline_seed.json`。
- `python3 -m sparemerge status`：打印当前数据库状态与四维世代。
- `python3 -m sparemerge search-spares --query "..." [--at ...] [--zone ...]`：执行单次查询并输出结构化 JSON（响应内嵌 `procurement` 刀片替代采购判定块，`canonical_spares[].master_part_code` 给出权威主料号）。
- `python3 -m sparemerge search-blades --query "收割机刀片 76mm" --model "4LZ-10型" [--at ...] [--limit ...]`：M8 刀片型号替代采购判定专用入口（别名 `blade-search`、`search-substitutes`）。
- `python3 -m sparemerge compat-rules` / `upsert-compat --input rule.json`：列出适配规则或写入/撤回适配规则（别名 `list-compat`、`set-compat`）。
- `python3 -m sparemerge demo-blades [--seed sample_data/blade_substitute_seed.json]`：一键演示本机型缺货→放宽召回→获批替代下单→撤回适配后重判剔除→跨机型同款标记不并组。
- `python3 -m sparemerge demo-dirty`：一键演示脏查询退化、零结果轨迹与坏行隔离。
- `python3 -m sparemerge stage / publish / restore / verify-receipt / feedback`：直接从终端验证目录发布、回滚与回执防漂移。

## 5. 刀片机型替代采购判定契约（M8）

- **机型隔离**：等价类归并的同款标记（`cluster_hint`/`same_mark`/`style_mark`）只在同一 `machine_model` 内生效；`4LZ-8型` 与 `4LZ-10型` 即使共用 `BLD76` 标记也输出为不同 `group_key`（`<归一化机型>::<标记>`）。
- **严格→放宽层级**：`strict` 路只在目标机型分区内召回（含料号前缀副路）；本机型主料全部 `stock_qty=0`（或严格零命中）时进入 `relaxed` 路跨机型召回相近刀片，轨迹记录 `agm:tier0_*` / `agm:tier1_relax_drop_zone` / `agm:proc_*`。
- **可下单判定**：`orderable=true` 仅授予①目标机型自身等价类中库存可用的权威主料（`role=direct_master`，下单码为归并主条或有库存主条料号）；②被 `active`、窗口有效且 `record_level=complete` 的适配规则（或等价完整 meta 记录）确认、库存可用的替代料号（`role=approved_substitute`）。适配记录缺失/不全的相近刀片为 `role=relaxed_similar`、`orderable=false`、`needs_confirmation=true`。
- **前缀副路**：查询中同时含字母与数字的编码探针（如 `BLD76`）按去标点归一化料号做前缀匹配，可找回 BM25 主路因 `BLD76` 与 `BLD-76-OEM` 分词/子串差异漏掉的料号，命中带 `channels=["agm_code_prefix"]` 与 `prefix_match`。
- **撤回即剔除**：目标机型下 `status=withdrawn` 的适配规则绑定料号在归并前剔除，不出现在 `candidates`/`orderable_parts`/`groups` 成员中，仅进入 `withdrawn_excluded`；规则变更递增 `catalog` 世代，后续检索每次实时重判（无缓存），绑定旧世代的回执随之漂移。
- **种子数据**：`init-db --seed <json>` 支持顶层 `compat_rules`（及 `compatibility_rules`/`fitment_rules` 等别名）与条目顶层 `stock_qty`、`compat_models`、`cluster_hint` 等采购字段（自动并入 `extra_meta`）。内置场景见 `sample_data/blade_substitute_seed.json`。
