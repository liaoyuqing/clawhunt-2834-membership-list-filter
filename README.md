# CRM 会籍列表筛选服务（工单 2834 / S2-CRM-027）

FastAPI + SQLAlchemy 2 实现的 `GET /api/crm/memberships`：到期区间、档位分布聚合、续约情况过滤、分页与白名单排序。所有数据均为虚构测试数据，不含客户名称与真实个人信息。

## 1. 依赖与运行环境

验证环境（docs/checks/env.log 实测）：

| 组件 | 版本 |
| --- | --- |
| Python | 3.11.9 |
| FastAPI | 0.115.6 |
| SQLAlchemy | 2.0.36 |
| Pydantic | 2.10.4 |
| Alembic | 1.14.0 |
| pytest | 8.3.4 |
| httpx | 0.28.1 |
| 测试数据库 | 默认 SQLite 内存库；设置 `CRM_DATABASE_URL` 后为 PostgreSQL 16.16 + pg_trgm 1.6（实测） |

连接串只从环境变量 `CRM_DATABASE_URL` 读取，仓库内不含任何口令。PostgreSQL 使用 `postgresql+psycopg://` 前缀；应用启动时不做隐式建表，由 Alembic 迁移负责。同一变量也决定测试库：未设置时 pytest 使用内存 SQLite；设置为 PostgreSQL 时 pytest 连接该库，不再 `create_all`，要求该库已由 `alembic upgrade head` 建好结构。

## 2. 安装、建表、启动

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:CRM_DATABASE_URL = "sqlite:///./crm_memberships.db"
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

预期输出：

- 安装结束打印 `Successfully installed ...`。
- 迁移打印 `Running upgrade  -> 0001, create CRM company and membership tables`。
- 启动打印 `Application startup complete.` 与 `Uvicorn running`（监听地址由 uvicorn 默认配置决定，可用 `--host` / `--port` 覆盖）。
- 健康检查 `GET /healthz` 返回 `{"status":"ok"}`。

迁移在 PostgreSQL 上会额外执行 `CREATE EXTENSION IF NOT EXISTS pg_trgm` 并建立 `gin (name gin_trgm_ops)` 索引；SQLite 上跳过这两步。PostgreSQL 实测先执行迁移、再跑整套 pytest：`CRM_DATABASE_URL` 指向目标库后运行 `.\.venv\Scripts\python.exe -m alembic upgrade head`，见 `docs/checks/pg16-alembic.log`。

## 3. 身份与数据范围（S2-IAM 接口桩）

当前用请求头解析身份，作为 S2-IAM 的对接点：

| 请求头 | 必填 | 说明 |
| --- | --- | --- |
| `X-Org-Id` | 是 | 组织 ID；缺失返回 401。所有查询自动追加该 org_id 条件 |
| `X-User-Id` | 否 | 操作者 ID，仅用于审计上下文 |

替换为正式令牌校验时，只需让 `app/deps.py` 的 `get_principal` 返回同样的 `Principal.org_id`，路由与查询无需改动。

## 4. 请求参数

分页：

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `page` | int | 1 | 页码，最小 1 |
| `page_size` | int | 20 | 每页条数，1–100；超过 100 返回 422 |

筛选（均可组合）：

| 参数 | 类型 | 说明 |
| --- | --- | --- |
| `status` | string，可重复 | 多值状态过滤，任一匹配 |
| `tier` | string，可重复 | 多值档位过滤，任一匹配 |
| `company_id` | UUID 字符串 | 按企业过滤 |
| `site_id` | UUID 字符串 | 按会籍站点过滤 |
| `start_from` / `start_to` | date | 开始日期闭区间 |
| `end_from` / `end_to` | date | 到期日期闭区间 |
| `expiring_within_days` | int | 仅接受 30 / 60 / 90；返回 `end_date` 落在今天至今天 + N 天（含两端）且 status 不为 terminated 的会籍；其他值返回 422 |
| `has_renewal` | bool | true：存在未删除的续约会籍（按 `renewal_of_id` 反查）；false：不存在 |
| `seat_min` / `seat_max` | int | 席位数闭区间，最小 0 |
| `q` | string | 企业名称关键字，join 企业表；PostgreSQL 走 pg_trgm `%` 运算 + ILIKE，SQLite 走 ILIKE |

参数校验失败（日期区间倒置、座位区间倒置、页码越界、未知排序键、非法到期窗口）统一返回 422。

## 5. 排序

白名单之外的 `sort` 返回 422。

| sort 值 | 含义 |
| --- | --- |
| `end_date`（传 expiring_within_days 时默认） | 到期日升序 |
| `-end_date` | 到期日降序 |
| `start_date` / `-start_date`（其余情况默认 `-start_date`） | 开始日升序 / 降序 |
| `annual_fee_fen` / `-annual_fee_fen` | 年费升序 / 降序 |
| `company_name` / `-company_name` | 企业名称升序 / 降序 |

所有排序都追加 `id` 升序作为稳定次序，分页不会跳行或重复。

## 6. facets 口径

响应中的 `facets.status` 与 `facets.tier` 是对**同一组筛选条件**（含 status / tier 自身条件、关键字、日期、续约、座位等全部条件）做的 group by 计数，不受分页影响；软删除会籍、软删除企业与其他 org 的记录不计入。测试逐条用“相同条件 + 单个 status/tier 过滤”的 `total` 与 facets 对应值比对，并额外与直接 group by 查询比对。

## 7. 响应

```json
{
  "items": [
    {
      "id": "0f5f0a0e-0000-4000-8000-000000000001",
      "company_id": "0f5f0a0e-0000-4000-8000-000000000002",
      "company_name": "Fictional Harbour Group",
      "tier": "gold",
      "start_date": "2025-12-13",
      "end_date": "2026-12-13",
      "days_to_end": 0,
      "status": "active",
      "seat_count": 12,
      "annual_fee_fen": 1200000,
      "renewal_id": null
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20,
  "total_pages": 1,
  "facets": {
    "status": {"active": 1},
    "tier": {"gold": 1}
  }
}
```

`days_to_end` 为 `end_date` 减服务端当天日期，可为负；`renewal_id` 为指向该会籍的未删除续约会籍 ID，没有则为 null。金额单位一律为分。

## 8. 测试与证据

默认未设置 `CRM_DATABASE_URL`：内存 SQLite，收集 21 项，原有 20 项全部通过，PG 专用项跳过。

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

预期：`20 passed, 1 skipped`、EXIT 0；跳过原因写明 PG 专用用例需要 `CRM_DATABASE_URL` 指向 PostgreSQL。

PostgreSQL 16 实测轨道（库结构先由 Alembic 迁移）：

```powershell
.\.venv\Scripts\python.exe -m pytest -v -s
```

在 `CRM_DATABASE_URL` 指向已执行 `alembic upgrade head` 的 PostgreSQL 16 库时，预期 `21 passed`、EXIT 0。`tests/test_pg_trgm_keyword.py` 仅在 PostgreSQL 轨道执行；每个用例前以 `TRUNCATE crm_memberships, crm_companies RESTART IDENTITY CASCADE` 清空业务表并保留 `alembic_version`，同时断言服务端版本为 PostgreSQL 16、`pg_trgm` 扩展存在、`alembic_version` 为 `0001`，不会用 `create_all` 代替迁移。

新增用例 `test_q_uses_pg_trgm_percent_match_and_gin_index_on_postgresql` 的实测点：

- 环境：`SHOW server_version` 为 16.16；`pg_extension` 中 `pg_trgm` 版本 1.6；`pg_indexes` 中 `ix_crm_companies_name_trgm` 定义为 `USING gin (name gin_trgm_ops)`。
- 真实 `%` 匹配：虚构企业 `Fictional Nebula Logistics`，关键字 `Nebula Logistcs`（少一个 i 的拼写差异），它不是企业名的子串（SQL 探针 `ILIKE` 为 false），`similarity` 为 0.483 高于默认阈值 0.3，`%` 运算为 true；`GET /api/crm/memberships?q=Nebula Logistcs` 经 OR 条件中的 `Company.name % :keyword` 返回该企业且只返回它，`total=1`、facets 为 `{"active":1}` / `{"gold":1}`。干扰企业 `Fictional Cobalt Ventures` 的 `%` 为 false 且不返回。
- 服务实际发出的 SQL：用例在 `before_cursor_execute` 捕获 q 请求的语句，确认查询包含 `crm_companies.name % ...`；同时保留大小写（关键字全小写仍命中）、英文子串 `ELEPHANT`、中文 `青禾` 与无结果关键字的行为断言。
- GIN 路径：用例对 `SELECT id, name FROM crm_companies WHERE name % :keyword` 在同一事务内 `SET LOCAL enable_seqscan = off` 后真实执行并 `EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT)`，计划为 `Bitmap Index Scan on ix_crm_companies_name_trgm`（`Index Cond: name % 'Nebula Logistcs'`），实际返回 1 行（目标企业）；四行小表默认会顺序扫描，所以只在 EXPLAIN 事务内关闭顺序扫描以强制走索引。

完整 21 条用例仍覆盖三条验收条件（到期 30 天边界与 31 天排除、has_renewal=false 仅返回无续约记录、facets 与逐条统计一致）、60/90 窗口、非法窗口与排序、多值筛选、分页稳定性、org 隔离、软删除、关键字、字段契约与鉴权，并新增 PostgreSQL 16 的 pg_trgm `%`/GIN 路径。

真实运行日志与证据：

| 文件 | 内容 |
| --- | --- |
| `docs/checks/pytest.log` | 默认 SQLite 轨道全量 21 项逐条结果（20 passed、1 skipped）与耗时 |
| `docs/checks/pytest-junit.xml` | 默认 SQLite 轨道的 JUnit 机器可读结果 |
| `docs/checks/pg16-pytest.log` | PostgreSQL 16.16 轨道全量 21 条逐条 PASS；含每用例数据库版本/清理行与新增用例的 similarity、`ILIKE=false`/`%`=true、GIN `EXPLAIN ANALYZE` 计划 |
| `docs/checks/pg16-pytest-junit.xml` | PostgreSQL 16 轨道的 JUnit 机器可读结果（21 tests、0 failures、0 skipped） |
| `docs/checks/pg16-alembic.log` | 空 PostgreSQL 库上 `alembic upgrade head` 的真实输出（`Running upgrade  -> 0001`） |
| `docs/checks/pg16-version.log` | `psql` 查询 PostgreSQL 16.16、`pg_trgm` 1.6、GIN 索引定义与 `alembic_version` 的真实输出 |
| `docs/checks/ac-evidence.log` | 冻结日期 2026-12-13 的 AC 实测值（包含/排除 ID、天数、facets 计数） |
| `docs/checks/env.log` | 解释器与依赖版本 |
| `docs/checks/alembic.log` | SQLite 迁移执行输出 |

重新生成 AC 证据：

```powershell
.\.venv\Scripts\python.exe scripts\generate_evidence.py
```

脚本使用内存 SQLite、固定日期 2026-12-13 和虚构数据，断言失败时 EXIT 非 0。

## 9. 目录

```
app/main.py                  FastAPI 应用入口
app/deps.py                  身份与日期依赖（S2-IAM 对接点）
app/models.py                Company / Membership（含统一审计列与软删除）
app/schemas.py               响应模型
app/routers/memberships.py   列表路由与参数校验
app/services/memberships.py  筛选、排序、分页、facets 与续约反查
alembic/versions/0001_*.py   建表与索引迁移
tests/                       pytest 用例（固定日期 2026-12-13；test_pg_trgm_keyword.py 为 PG16 专用）
scripts/generate_evidence.py AC 证据生成器
docs/checks/                 测试与证据日志
```

## 10. 说明

- 测试与示例数据全部为虚构名称；仓库不包含真实企业、个人信息、密钥或访问令牌。
- 本服务不调用任何外部 SDK，配置只从环境变量读取。
- 测试默认在内存 SQLite 上运行；设置 `CRM_DATABASE_URL` 指向已迁移的 PostgreSQL 16 库后，同一套用例（含 pg_trgm 专用项）在该库上运行，证据见 `docs/checks/pg16-pytest.log`。
- 依赖其他工单：S2-IAM 身份与数据范围，当前以请求头接口桩先行，见第 3 节。
