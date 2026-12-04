# 农机配件同款归并去重索引运行与验收手册

## 1. 本地直接运行（零装包）

```bash
PYTHONPATH=src python3 -m sparemerge init-db --force
PYTHONPATH=src python3 -m sparemerge status
PYTHONPATH=src python3 -m sparemerge search-spares --query "收割机拨禾指 76mm" --at "2026-12-02T10:00:00Z"
PYTHONPATH=src python3 -m sparemerge demo-dirty
```

## 2. 本地测试验证

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v
pytest -q
```

## 2.1 刀片机型替代采购（M8）验收

```bash
PYTHONPATH=src python3 -m sparemerge --db /tmp/blade.sqlite3 init-db --force \
  --seed sample_data/blade_substitute_seed.json
PYTHONPATH=src python3 -m sparemerge --db /tmp/blade.sqlite3 search-blades \
  --query "收割机刀片 76mm" --model "4LZ-10型" --at "2026-12-04T10:00:00Z"
# 期望：outcome_code=AGM_PROC_SUBSTITUTE_ORDERABLE；orderable_parts 仅 BLD-76-SUB1；
#       relaxed_candidates 含 BLD-76-GEN（orderable=false）；withdrawn_excluded 含 BLD-76-WD；
#       groups 同时存在 4lz-10::BLD76 与 4lz-8::BLD76 且成员不跨机型。
PYTHONPATH=src python3 -m sparemerge --db /tmp/blade-demo.sqlite3 demo-blades
# 期望：撤回 CR-SUB-01 后 outcome_code=AGM_PROC_RELAXED_NEEDS_CONFIRMATION，
#       BLD-76-SUB1 从 candidates/groups 消失并进入 withdrawn_excluded。
```

HTTP 验收：`GET /api/v1/blades/search?model=4LZ-10型&q=...`、`GET/POST /api/v1/compat-rules`。

## 3. 容器化启动与重启持久化检查

```bash
docker compose up -d --build
curl -s http://127.0.0.1:18256/healthz
curl -s http://127.0.0.1:18256/routes
docker compose restart
curl -s http://127.0.0.1:18256/api/v1/editions
docker compose down -v --remove-orphans
```

## 4. 常见问题排查

- **409 冲突（目录发布或回滚失败）**：先请求 `GET /api/v1/editions` 获取最新 `catalog` 世代号，再填入 `expected_generation`。
- **409 陈旧回执（反馈被拒）**：词典、目录、禁售约束或遥测读数之一发生过更新，需重新调用 `/api/v1/clusters` 获取新回执。
- **SQLite 路径覆盖**：通过环境变量 `SPAREMERGE_DB_PATH` 或命令行 `--db` 指定独立数据文件路径。
