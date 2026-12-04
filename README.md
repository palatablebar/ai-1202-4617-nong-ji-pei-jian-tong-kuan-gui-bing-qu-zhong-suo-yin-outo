> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 农机配件同款归并去重索引（`sparemerge`）

面向**农机配件供应链目录专员**的纯 Python 3.11 标准库后端服务，围绕**多供应商重复上报的农机易损件目录条目**提供在线检索、目录暂存发布与回滚、禁售与窗口校验、双时点遥测兼容及回执审计能力，最终输出**经等价类归并并选定权威主料号的精简检索索引**。

## 核心特性

- **零第三方依赖**：全程仅使用 Python 3.11 标准库（`sqlite3`、`http.server.ThreadingHTTPServer`、`dataclasses`、`argparse`、`unittest`），无需联网装包。
- **持久化状态与版本传播**：内置 SQLite WAL 账本与原子 JSON 回执导出，维护 `lexicon`、`catalog`、`restriction`、`telemetry` 四维世代号。
- **双形态交互**：提供结构化 CLI 子命令与 JSON HTTP API，内置 `sample_data/baseline_seed.json` 与 `sample_data/dirty_scenario.json`。

## 模块结构

- **M1 `part_tokenizer`（配件文本归一与切词）**：规整全半角型号符号并保留用于主条核验的字符偏移。
- **M2 `supplier_catalog`（多商供货增量与回滚）**：隔离缺供应商编码的坏行并按乐观锁签发合并前目录。
- **M3 `recall_ban_gate`（召回停售批次拦截）**：在聚类与召回前剔除质量通报停售或超期保质配件。
- **M4 `shingle_matcher`（字符指纹与近似匹配）**：计算字符 shingle Jaccard 相似度并做双路检索与置换不变核验。
- **M5 `quality_signals`（退换货双时点质检）**：读取双时点合规的不良率读数作为权威主条择优依据。
- **M6 `canonical_merger`（顺序无关等价类归并）**：使用顺序无关并查集归并同款候选并按确定性规则选定主料号；同款标记按机型分区隔离，跨机型共用标记不并组。
- **M7 `merge_audit`（归并索引回执与审计）**：记录主从料号映射与版本指纹，源目录变更后拒用旧索引回执。
- **M8 `compat_procurement`（刀片机型适配替代采购判定）**：按收割机型号严格/放宽双路召回，读取目录适配规则与库存，逐料号判定可下单主料/获批替代/待确认相近件；料号前缀命中由副路找回；适配撤回料号归并前剔除并实时重判。

## 快速开始

```bash
# 1. 初始化数据并检查状态
PYTHONPATH=src python3 -m sparemerge init-db
PYTHONPATH=src python3 -m sparemerge status

# 2. 执行常规查询与脏数据退化演示
PYTHONPATH=src python3 -m sparemerge search-spares --query "收割机拨禾指 76mm" --at "2026-12-02T10:00:00Z"
PYTHONPATH=src python3 -m sparemerge demo-dirty

# 3. 启动 HTTP 服务（默认端口 18256）
PYTHONPATH=src python3 -m sparemerge serve --host 0.0.0.0 --port 18256
```

## 刀片按机型替代采购（M8 场景）

内置 `sample_data/blade_substitute_seed.json` 构造了完整业务边界：`4LZ-10型` 主料 `BLD-76-M10` 缺货（`stock_qty=0`），同标 `BLD76` 的 `4LZ-8/9/11型` 刀片分属不同机型分组；`BLD-76-SUB1` 有完整适配规则可替代 `4LZ-10型`，`BLD-76-GEN` 适配记录不全仅作待确认候选，`BLD-76-WD` 的适配已撤回。

```bash
# 用刀片场景种子初始化独立库
PYTHONPATH=src python3 -m sparemerge --db /tmp/blade.sqlite3 init-db --force \
  --seed sample_data/blade_substitute_seed.json

# 按机型找刀片并判定哪些替代件可下单（输出 master_part_code / orderable_parts /
# substitutes / relaxed_candidates / withdrawn_excluded / 机型隔离 groups）
PYTHONPATH=src python3 -m sparemerge --db /tmp/blade.sqlite3 search-blades \
  --query "收割机刀片 76mm" --model "4LZ-10型" --at "2026-12-04T10:00:00Z"

# 一键演示：首次判定 → 撤回 CR-SUB-01 → 重判后该料号剔除、无可下单替代
PYTHONPATH=src python3 -m sparemerge --db /tmp/blade-demo.sqlite3 demo-blades

# HTTP 等价入口
curl -s "http://127.0.0.1:18256/api/v1/blades/search?q=%E6%94%B6%E5%89%B2%E6%9C%BA%E5%88%80%E7%89%87%2076mm&model=4LZ-10%E5%9E%8B"
curl -s -X POST http://127.0.0.1:18256/api/v1/compat-rules \
  -H 'Content-Type: application/json' \
  -d '{"rule_id":"CR-SUB-01","status":"withdrawn","at":"2026-12-04T11:00:00Z"}'
```

常规 `search-spares` 与 `POST /api/v1/clusters` 的响应也会内嵌 `procurement` 判定块，且 `canonical_spares[].master_part_code` 直接给出归并选定的权威主料号。

## 运行测试

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v
pytest -q
```

## Docker Compose 部署

```bash
docker compose up -d --build
curl -s http://127.0.0.1:18256/healthz
```

更多契约与运维细节请参阅 `docs/SPEC.md`、`docs/DEPTH.md` 与 `docs/RUNBOOK.md`。
