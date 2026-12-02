# 公益导视贴纸残胶复擦分组

栖溪周末公益活动联络站的六人撤展班，负责回收活动导视牌的纯后端工作流。拆掉可移除指示贴后，撤展员抽测微区残胶覆盖、散点和棉布拖滞。按最黏读数派工会遗漏大块薄残胶和细碎斑，整张牌反复复擦又占用交接时间。向复擦工位发布按残留画像分组的微区工单，按可用工位数先覆盖不同板面和代表性工况。

## 本机启动

```bash
cp .env.example .env
python3 -c 'import pathlib,secrets; p=pathlib.Path(".env"); s=p.read_text(); p.write_text(s.replace("replace-with-a-random-string-of-32-or-more-characters",secrets.token_hex(32))); p.chmod(0o600)'
docker compose up -d --build --wait
curl --fail http://127.0.0.1:18310/healthz
curl --fail http://127.0.0.1:18310/api/workflow
```

直接访问 API 使用端口 19310，通过网关使用 18310，PostgreSQL 映射至 17810。所有对外端口绑定到回环地址。`/openapi.json` 提供请求与响应结构。Redis、PostgreSQL、API、后台作业和 Nginx 网关各自带健康检查。

首次启动会按 `SEED_DEMO=true` 准备 `qixi-wayfinding-rework-Q23.csv` 的合成观测及三种角色。可在容器里执行 `docker compose exec -T backend python -m scripts.seed_demo` 重跑装载。密码 `Local-sticker-2026!` 仅供本地演示。非演示部署应设置独立的 `JWT_SECRET` 和 `POSTGRES_PASSWORD`，禁用 `SEED_DEMO`，并按部署环境配置 TLS。手工清理使用 `docker compose down`。只有明确要清除本地数据时才加 `-v`。

| 用户 | 角色权限 |
|---|---|
| analyst | 导入观测、提交计算、浏览并下载已发布产物 |
| reviewer | 审核门槛、记录最终结论、读取审计、下载已发布产物 |
| reader | 查看观测、运行摘要和已发布产物 |

## 按班次交接

1. 分析员在 08:30 从 `POST /api/auth/login` 获得令牌。
2. 值班员通过 `GET /api/wayfinding-adhesive-coupons` 定位 `qixi-wayfinding-rework-Q23.csv`。自有批次通过 `POST /api/wayfinding-adhesive-coupons` 以名称和 JSON 行导入。
3. 通过 `POST /api/runs` 提交 `dataset_id` 及可选 `parameters`。重复请求复用 `Idempotency-Key`。
4. 运行从 `queued` 进入 `running`，最终保存 `succeeded` 或 `failed`。使用 `GET /api/runs/{id}` 获取结果。该结果的 `handoff.review_ids` 列出待复核项。
5. 审核员检查 K-means 聚类 指标 `holdout_silhouette`。门槛为 ≥ 0.46，低质量输出只能拒绝。
6. 审核员向 `PUT /api/runs/{id}/review` 写入 `approve` 或 `reject` 及说明。
7. 下游从 `GET /api/runs/{id}/release` 取带输入 SHA-256 的发布清单，并从同前缀的 `release.csv` 获取观测级或特征级交付。

登录请求样例

```bash
curl --fail http://127.0.0.1:18310/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"analyst","password":"Local-sticker-2026!"}'
```

后续请求需提供 `Authorization: Bearer <access_token>`。读接口使用 `limit`、`offset` 分页。数据名称在同一工程内唯一，重复上传相同内容返回同一批次 ID。

## 容量约束交接

审批通过后，`GET /api/runs/{id}/release/sign-removal-rework?capacity=5` 生成本班次计划。
容量接受 0–500 的整数。容量为 0 时交接项为空，同时保留本批的需求摘要。下游可用返回的输入 SHA-256 定位源批次。

撤展班用面积网格、散点计数和棉布拖滞读数快速检查可重复使用导视板。JSON 样本名为 `qixi-wayfinding-rework-Q23.csv`，包含 9 张板各 20 个微区。分析员跑完残胶画像后由品控员审批，复擦工位按板号和位置领单。

每列用拟合样本标准差缩放，K-means 以平方欧氏距离求质心。固定种子按 ID 划出五分之一留出样本，指标为留出分配的平均轮廓系数。记录最邻近与次邻近距离比，最邻近距离超过拟合分位数门槛或距离比达到 0.80 时转人工确认。重复板位或不足指定聚类数量的不同观测值会使作业失败。

`capacity` 计一次复擦或人工确认的微区额度。候选包含边界测点和有明显残留的微区。依次排序为已分得名额的画像数、板面数、是否需人工复看、覆盖读数，尽量让多个代表工况和板面进入本次工单。复擦后仍由值班员复测板面。

验证可比较容量 0、5 及覆盖全部候选时的积压量，核对同板位输入重复时报错，以及打乱行序后留出指标可复现。

## 两种擦法的成对试擦与推广

审批通过的运行可再开一张成对试擦单，比较旧法（`legacy`）与新法（`new`）。效果指标统一为擦后残胶覆盖率（百分点，越低越好）。

1. 分析员 `POST /api/cleaning-trials` 提交 `run_id` 与可选 `draw_seed`。系统在**同板同画像**微区内按稳定顺序两两配对，每对只抽一次签决定哪边用新法；抽签结果随单持久化，重试或补录都复用同一配对，不再重抽。落单微区进入 `unpaired_zone_ids`，不参加试擦。
2. 用 `PUT /api/cleaning-trials/{id}/pairs/{pair_no}/readings/{side}` 录入每边读数，`side` 为抽签归属。读数支持三种模式：`exact`（单点）、`range`（已知区间）、`missed`（漏测，给 `possible.low/high` 的可能读数范围，缺省 0–100）。差值按 `旧法 − 新法` 做区间传播：只有整段区间都大于 0 才算该对新法占优。
3. 临时换法在请求里带 `executed_method`，系统标记 `protocol_deviation` 并保留抽签分组（仍按原 `side` 归并），读数事件流可追溯实际擦法。
4. 同一 `(pair, side)` 再次提交即为更正：旧读数被覆盖，`trial_reading_events` 保留全部历史（`is_correction=true`），画像与总体结论按最新读数重算。
5. 推广门槛：某画像下**每个已完成配对的差值区间都为正**且聚合区间下限大于 0，该画像才是 `new_dominant`；只有试擦单内全部画像都占优，总体才是 `new_dominant`。否则为 `not_confirmed`，没有任何完整配对时为 `pending`。
6. 审核员对占优画像 `POST /api/cleaning-trials/{id}/rollout-orders` 签发推广单，按微区 `zone_ids` 派工；签发瞬间把当时的配对、区间和结论冻结进单据 `evidence`。
7. 晚到的复测更正若使某画像优势无法确认：**已开擦**（`started`）的推广单按原单收尾为 `new_finished`；**未开擦**（`issued`）的单据撤回为 `cancelled` 并把擦法改回旧法。更正接口的 `rollout_changes` 直接返回每张单据的处置。
8. 推广复测 `POST /api/rollout-orders/{id}/rechecks` 只挂在推广单上，不回写试擦数据；`GET /api/rollout-orders/{id}/rechecks` 同时回读签发时冻结的证据。未开擦单也可由审核员 `POST /api/rollout-orders/{id}/use-legacy` 主动切回旧法。

试擦与读数事件的审计动作分别带 `trial.`、`rollout.` 前缀，可在 `GET /api/audit` 复核。规则实现见 `backend/src/domain/trial.py`，表结构见 `backend/migrations/002_trial.sql`，无数据库的规则测试在 `backend/tests/`。

## 观测与算法

每行均需提供批次内唯一的 `id`。范围、参数默认值和错误由 `/api/workflow` 与 API 共同约束。

| 字段 | 输入范围 |
|---|---|
| `board` | 类别字符串 |
| `position` | 1–200 |
| `residue_area_pct` | 0–100 |
| `speck_count` | 0–100 |
| `cloth_drag_n` | 0.01–15 |

调优字段为 `cluster_count`。可查阅 `backend/src/domain/algorithm.py` 中的拟合、指标和导出字段。`fixture.py` 固定模拟数据随机种子，作业保存输入哈希及算法参数。演示数据用于验证代码和交接流程，门槛为该模拟团队的验收设置。

## 源码

- `backend/src/domain/` 定义观测、算法、复核门槛和样本。
- `backend/src/routes/`、`schemas/`、`services/`、`models/` 分别处理 HTTP、数据结构、业务和查询。
- `backend/src/worker.py` 执行后台任务。PostgreSQL 保存队列和领取租约，Redis 加速唤醒并执行请求配额。
- `backend/migrations/` 保存数据库约束。角色、作业状态及审核枚举同时见 `backend/src/enums.py`。

本地开发使用 Python 3.11.2，容器构建时验证补丁版本。安装 `backend/requirements.txt` 并设置 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET` 后，在 `backend/` 执行 `uvicorn src.app:app` 及 `python -m src.worker`。也可以直接通过 Compose 验证完整工作流。

License: MIT
