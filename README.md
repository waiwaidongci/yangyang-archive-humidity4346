# 档案柜吸湿工况归类

南埠城市档案养护间的纯后端工作流。根据同一湿度扰动后的吸湿和回落耗时分出缓冲行为，用概率表达工况交界。给换干燥剂小组输出分量中心和低置信试片。

## 本机启动

```bash
cp .env.example .env
docker compose up -d --build --wait
curl --fail http://127.0.0.1:18246/healthz
curl --fail http://127.0.0.1:18246/api/workflow
```

直接访问 API 使用端口 19246，通过网关使用 18246，PostgreSQL 映射至 17746。所有对外端口绑定到回环地址。`/openapi.json` 提供请求与响应结构。Redis、PostgreSQL、API、后台作业和 Nginx 网关各自带健康检查。

首次启动会按 `SEED_DEMO=true` 准备 `drawer-k09-buffer.csv` 的合成观测及三种角色。可在容器里执行 `docker compose exec -T backend python -m scripts.seed_demo` 重跑装载。密码 `Local-archive-2026!` 仅供本地演示。非演示部署应设置独立的 `JWT_SECRET` 和 `POSTGRES_PASSWORD`，禁用 `SEED_DEMO`，并按部署环境配置 TLS。手工清理使用 `docker compose down`。只有明确要清除本地数据时才加 `-v`。

| 用户 | 角色权限 |
|---|---|
| analyst | 导入观测、提交计算、提交晚到更正、浏览并下载已发布产物 |
| reviewer | 审核门槛、记录最终结论、读取审计、下载已发布产物 |
| reader | 查看观测、运行摘要和已发布产物 |
| handler | 换干燥剂小组：按已发布分组领活、回填试片编号 |

## 按班次交接

1. 分析员在 08:30 从 `POST /api/auth/login` 获得令牌。
2. 值班员通过 `GET /api/humidity-cycles` 定位 `drawer-k09-buffer.csv`。自有批次通过 `POST /api/humidity-cycles` 以名称和 JSON 行导入。CSV 文件通过 `POST /api/humidity-cycles/csv?name=<文件名>` 上传，请求类型为 `text/csv`。
3. 通过 `POST /api/runs` 提交 `dataset_id` 及可选 `parameters`。重复请求复用 `Idempotency-Key`。
4. 运行从 `queued` 进入 `running`，最终保存 `succeeded` 或 `failed`。使用 `GET /api/runs/{id}` 获取结果。通过 `GET /api/runs/{id}/triage` 分页取得待复核项。
5. 审核员检查 高斯混合软聚类 指标 `ambiguous_fraction`。门槛为 ≤ 0.25，低质量输出只能拒绝。
6. 审核员向 `PUT /api/runs/{id}/review` 写入 `approve` 或 `reject` 及说明。
7. 下游从 `GET /api/runs/{id}/release` 取带输入 SHA-256 的发布清单，并从同前缀的 `release.csv` 获取观测级或特征级交付。

## 换干燥剂小组领活

已审核通过的运行会发布所在批次（lineage）的分组。小组按分组领活、完工回填试片编号，晚到更正会整批重拟合。

1. `GET /api/lineages/{lineage_id}` 查看可领活看板。`dataset` 详情里的 `lineage_id` 即批次谱系；可用 `group`、`state` 过滤，分页同其它读接口。
2. `POST /api/lineages/{lineage_id}/claims`，正文 `{"specimen_id": "..."}`，从已发布分组领取一件试片。低置信试片不可领。
3. `POST /api/lineages/{lineage_id}/claims/{claim_id}/complete`，正文 `{"specimen_no": "..."}` 回填编号。带 `Idempotency-Key` 的重试不会重复记完工。
4. `POST /api/humidity-cycles/{dataset_id}/corrections`，正文 `{"corrections": [{"id": "...", "rise_delta": ..., "note": "..."}]}` 提交晚到更正。整批重拟合并以新数据集版本进入同一谱系，期间已发布分组照常领活。
5. `GET /api/lineages/{lineage_id}/versions` 查看各版本状态、可领性（`eligible`）、组号对齐映射与分量中心。

重拟合完成时，改组或转为低置信的试片：已完工的保留原判定并标 `recheck`；未完工的收回（`withdrawn`）。这些试片要等新结果经审核通过且分组可信（`eligible`）才可再领。两版分组按“仍归原组试片数最多”做一一对应，组号对调不算改判。完工确认与改判并发时按生效先后判定，以先提交者为准。

登录请求样例

```bash
curl --fail http://127.0.0.1:18246/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"analyst","password":"Local-archive-2026!"}'
```

后续请求需提供 `Authorization: Bearer <access_token>`。读接口使用 `limit`、`offset` 分页。数据名称在同一工程内唯一，重复上传相同内容返回同一批次 ID。

## 观测与算法

每行均需提供批次内唯一的 `id`。范围、参数默认值和错误由 `/api/workflow` 与 API 共同约束。

| 字段 | 输入范围 |
|---|---|
| `rise_delta` | 0–35 |
| `decay_hours` | 0–100 |
| `temp_c` | 5–40 |

调优字段为 `components`。可查阅 `backend/src/domain/algorithm.py` 中的拟合、指标和导出字段。`fixture.py` 固定模拟数据随机种子，作业保存输入哈希及算法参数。演示数据用于验证代码和交接流程，门槛为该模拟团队的验收设置。

## 源码

- `backend/src/domain/` 定义观测、算法、复核门槛和样本。
- `backend/src/domain/alignment.py` 负责两版权重的一一对应，`workstate.py` 判定改判。
- `backend/src/services/workflow.py` 实现领活看板、重拟合版本与并发回填。
- `backend/src/routes/`、`schemas/`、`services/`、`models/` 分别处理 HTTP、数据结构、业务和查询。
- `backend/src/worker.py` 执行后台任务。PostgreSQL 保存队列和领取租约，Redis 加速唤醒并执行请求配额。
- `backend/migrations/` 保存数据库约束。角色、作业状态及审核枚举同时见 `backend/src/enums.py`。
- `backend/tests/` 含分组对齐与改判规则的单元测试，`python -m pytest` 可在无数据库时运行。

本地开发可在宿主机运行 Python 3.11。安装 `backend/requirements.txt` 并设置 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET` 后，在 `backend/` 执行 `uvicorn src.app:app` 及 `python -m src.worker`。也可以直接通过 Compose 验证完整工作流。

License: MIT
