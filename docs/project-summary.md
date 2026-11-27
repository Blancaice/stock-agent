# A-Research 项目改造总结

> 时间范围：2026-11-13 → 2026-11-20  
> 项目：A 股数据研究工作台（FastAPI + LangGraph + React）  
> 这份文档记录：发现的问题、做过的改动、验证结果、学习要点、仍然欠缺的部分。

---

## 0. 一页速览

改造前，它更像一个「接口演示页」：首页是营销落地页，真正的行情藏在二级页；热门图表不可读；Agent 只能查 10 类数据；缓存不可观测；聊天回答是原始 Markdown 文本。

改造后，它是一个可以演示、可以部署的 A 股研究工作台：

| 维度 | 改造前 | 改造后 |
|---|---|---|
| 首屏 | 营销页 | 真实市场总览（5,500+ 标的、指数、宽度、榜单） |
| 板块 | 只展示前 15 个成分 | 390 个概念涨跌榜 + 指数走势 + 成分股行情 |
| 热度 | 排名轴被压平 | 对数刻度 + 30 行完整榜单 |
| 个股 | 有 K 线，分析是开发路线图 | 行情 / 财务单季差分 / 15 条规则研究结论 |
| Agent | 10 个工具 | 17 个工具 + 结构化证据审计 |
| 缓存 | 单机内存，故障永久关闭 | L1 + Redis L2、自动重连、命中率、分布式单飞锁 |
| 聊天 | 纯文本显示 Markdown | GFM 渲染、表格、代码块、复制回答 |
| 部署 | 开发 compose，端口全暴露 | 生产 compose + Caddy/Nginx/HTTPS/限流/非 root |
| 工程 | 4 个测试文件、8 个用例，DB 入库 | 36 个用例（MySQL 集成测试 37），DB 移出版本控制 |

验证结果：

```text
pytest          36 passed + 1 skipped（设置 MYSQL_TEST_URL 后 37 passed）
tsc -b          0 errors
vite build      success
全市场快照      5,571 只有效标的
概念排行        390 个
Redis 跨进程    8003 写入，8004 读取 redis_hits=4
分布式单飞      两个进程只回源一次（0.89s / 1.07s）
Redis 故障      接口仍 200，mode=memory
```

---

## 1. 项目起点

原始项目已经删掉基金功能，只保留 A 股部分，但产品层仍停留在「把接口做成页面」：

- 页面能查数据，但没有首屏市场视图；
- 功能之间没有形成研究流程；
- 数据来源、时间口径、降级状态表达不完整；
- 有技术栈，但没有产品验证。

目标不是「再加几个页面」，而是把它变成：

1. 一个数据可追溯的 A 股研究工具；
2. 一个能体现后端能力的工程项目；
3. 一个可以继续迭代、部署、展示的作品。

---

## 2. 发现的显著问题

### 2.1 产品与信息架构

| 问题 | 证据 | 影响 |
|---|---|---|
| 首页是营销落地页 | `Home.tsx` 只有 slogan 和入口卡片 | A 股产品首屏没有行情，用户不知道今天市场发生了什么 |
| 板块页信息量过小 | 1,236 只成分股只展示前 15 个，无板块涨跌榜 | 「板块联动」无法真正比较 |
| 开发期文案泄漏 | 「灵感路线」「落到临时文件」「开源部署提示」 | 用户看到的是开发者笔记，不是产品 |
| 自选语义错误 | 把股票名称当 `code` 写进 SQLite | 数据不可靠，无法稳定关联行情 |
| 异动字段取错 | 只显示 `tag_name`，没展示 `analysis_content` | 用户看不到真正的异动原因 |

### 2.2 数据与图表

| 问题 | 证据 | 影响 |
|---|---|---|
| 热度图不可读 | 排名 y 轴 1–1458，前 3 条曲线贴顶 | 图表失去信息量 |
| 财务图口径错误 | 把年内累计值当单季：Q4 1,708 亿 vs Q1 506 亿 | 财务趋势被误读 |
| 非交易日误导 | 涨停池为空时直接显示 0 | 与快照里的涨跌数据矛盾 |
| 数据时间混杂 | `as_of` 与 `trade_date` 不区分 | 用户误以为周末数据是实时行情 |

### 2.3 Agent 与 AI

| 问题 | 证据 | 影响 |
|---|---|---|
| 工具缺口 | 只有 10 个工具，没有市场总览、热股、异动、指数历史 | 问「今天大盘怎么样」答不了 |
| 证据审计弱 | 工具失败/空结果与正常结果混在一起 | 回答的依据不可信 |
| 提示词约束不足 | 没有要求先取数、禁止编造买卖点 | 容易出现无依据结论 |
| 回答未渲染 | Markdown 被放进 `white-space: pre-wrap` | 表格、列表、标题全部变纯文本 |

### 2.4 缓存与并发

旧 `cache.py` 的四个典型问题：

1. **启动时 Redis 连不上，就永久关闭缓存**：
   ```python
   except Exception:
       self._enabled = False
   ```
2. **状态接口判断错误**：用未实际使用的 `_async_client` 判断连接。
3. **没有 key 命名空间和 TTL 抖动**。
4. **没有命中率、延迟、错误信息**。

另外，市场总览原本只有 `asyncio.Lock`，多 worker 冷启动会各自回源。

### 2.5 前端工程

| 问题 | 证据 | 影响 |
|---|---|---|
| CSS 膨胀 | 69KB / 545 个选择器，大量基金时代死样式 | 难维护、风格不统一 |
| API 地址写死 | `http://127.0.0.1:8003` | 手机/局域网访问不了 |
| 缺少全局搜索 | 每个页面各自维护搜索框 | 跨页面研究流程断裂 |
| 无 Markdown 样式 | 聊天回答是原始文本 | 可读性差 |
| 无真实用户状态 | 没有登录、反馈、埋点 | 无法做产品验证 |

### 2.6 部署与仓库卫生

- `docker-compose.yml` 把 8003、5173、6379 全部映射到公网；
- Redis 无密码；
- 没有 HTTPS、限流、安全响应头；
- `data/app.db` 被 Git 跟踪，每次启动产生二进制 diff；
- 没有生产部署文档。

### 2.7 产品验证缺口

- 没有明确的目标用户和访谈；
- 没有北极星指标、激活/留存定义；
- 没有 beta 用户和反馈闭环；
- 没有 AI 评测集；
- 没有数据授权与投顾合规说明。

这和第 2 节的技术问题不同：**技术完成度不等于产品完成度。**

---

## 3. 做过的改动

### 3.1 后端：从「接口集合」到「研究工作台」

新增：

| API | 作用 |
|---|---|
| `GET /market/overview` | 指数、涨跌家数、分布、涨跌榜、概念、涨停池、热股 |
| `GET /market/concepts/ranking` | 390 个概念按当日涨跌排序 |
| `POST /market/a-share/analysis` | 15 条规则的研究结论、覆盖率、风险 |

实现细节：

- `services/market_overview.py`：纯函数聚合，便于测试；
- `services/stock_analysis.py`：趋势 30% + 动量 20% + 风险 20% + 财务 30%；
- 规则缺失时从分母剔除，不补零；
- 新增 `trade_date`，区分行情日期与数据就绪时间；
- 非交易日涨停池为空时用涨幅阈值估算，并返回 `estimated`；
- 两个行情源都失败时抛 `UpstreamDataError`，**错误结果不写缓存**；
- `fuyao_source.py` 增加 `list_tickers`、全市场快照。

### 3.2 MySQL 持久化（2026-11-24）

`storage.py` 从手写 SQLite 改为 SQLAlchemy 2.0：

- 生产 `DATABASE_URL` 指向 MySQL 8（PyMySQL）；
- 未配置时回退 SQLite，保证本地测试不依赖 MySQL；
- `watchlist_items` 使用 `utf8mb4`、唯一约束、`(kind, sort_order, id)` 索引；
- API 的同步存储调用继续放在 `asyncio.to_thread`，不阻塞事件循环；
- `/data-sources/status` 返回 `database.backend`、脱敏 URL、行数；
- 生产 compose 增加 MySQL 8 服务、healthcheck、named volume；
- 新增 `scripts/migrate_sqlite_to_mysql.py` 迁移旧自选数据；
- 新增 SQLite 单元测试和可选的 MySQL 集成测试。

已知边界：当前用 `create_all` 建表，没有 Alembic；表结构继续变化时应补迁移系统。

### 3.3 缓存：L1 + Redis L2 + 可观测

`cache.py` 重写为 cache-aside：

```text
读：内存 L1 -> Redis L2 -> 回源 -> 写 L1 + Redis
写：L1 + Redis（TTL + 抖动）
```

修复与增强：

- Redis 故障不永久关闭，按 `CACHE_RECONNECT_SECONDS` 重连；
- key 前缀 `aresearch:v1`，便于共享 Redis 和整体失效；
- TTL 分层 + 0–10% 抖动，降低缓存雪崩；
- 命中率、延迟、版本、Key 数、内存、最近错误全部进 `/data-sources/status`；
- Redis 密码在状态接口中脱敏；
- 同步 redis-py 通过 `asyncio.to_thread` 调用，避免阻塞事件循环。

### 3.4 分布式单飞锁

新增 `cache.get_or_load()`：

```text
缓存 miss
  -> SET lock:<key> <token> NX EX 30
     -> 成功：双重检查 -> 回源 -> 写缓存 -> Lua 比较 token 后释放
     -> 失败：轮询缓存，最多等 20 秒；超时兜底回源
     -> Redis 不可用：不协调，直接回源 + 写 L1
```

- 锁 value 是随机 token；
- 释放用 Lua 比较 token，避免误删别人的锁；
- 等待间隔从 0.2 秒退避到 1 秒；
- 统计 `lock_acquired / lock_busy / lock_wait_timeout / lock_released`。

接入接口：市场总览、概念排行、个股分析。

### 3.5 Agent：工具补齐 + 证据审计

- 工具从 10 个补到 **17 个**：市场总览、单股分析、指数历史、热股、飙升、排名轨迹、异动等；
- 系统提示明确：先取数、先消歧、禁止编造、分析类问题必须用规则结果；
- `tool_audit` 增加 `empty` 状态，失败/空结果不再伪装成证据；
- 分析结果带 evidence（行情点数、报告期、快照时间）。

### 3.6 前端：从「接口页面」到「研究工作台」

- 重写设计系统：纸张灰 + 印章红、宋体标题、等宽数字、红涨绿跌；
- 新首页 `MarketOverview`：指数条、市场宽度、涨跌分布、榜单、概念、涨停、热股；
- 全局搜索：`/` 聚焦、键盘选择、`#stock/600519.SH` 深链；
- 个股页：候选消歧、K 线浮层、财务单季差分、研究结论；
- 板块页：390 概念排行 + 走势 + 前 30 成分股行情；
- 热度页：对数排名轨迹、完整 30 行、删除开发文案；
- 自选页：存 thscode、展示异动正文、移除；
- 状态页：Redis 命中率、锁计数、TTL；
- 聊天：Markdown 渲染、表格、代码块、复制回答；
- API 改为同源 `/api`，手机/局域网可用；
- CSS 从 69KB / 545 选择器降到约 45KB。

### 3.7 部署与工程

- `docker-compose.prod.yml`：Caddy + web + api(2 workers) + redis，仅暴露 80/443；
- `Dockerfile`：非 root 用户，`/app/data` 可写；
- `frontend-web/nginx.conf`：`/api` 反代、`/api/chat` 限流、静态缓存；
- `deploy/Caddyfile`：HTTPS、安全响应头、压缩；
- `docs/deploy.md`：服务器选型、Docker、域名、备份、排错；
- `docs/cloudflare.md`：Tunnel 方案与 Access；
- `docs/baota.md`：宝塔 Nginx + systemd 原生部署；
- `data/app.db*` 移出版本控制并加入 `.gitignore`；
- 测试从 4 个文件、8 个用例增加到 36 个用例（MySQL 集成测试另计 1 个）。

---

## 4. 验证结果

### 工程

```text
pytest tests        36 passed + 1 skipped（设置 MYSQL_TEST_URL 后 37 passed）
tsc -b              0 errors
vite build          success
docker compose config --quiet  success
```

### 功能

- 全市场有效标的：5,571；
- 概念排行：390；
- 市场总览命中缓存约 2.6s，冷启动曾 8–13s，后加后台预热与单飞；
- 个股分析约 0.65s（缓存/子缓存命中时）。

### Redis

- Redis 8.0.5，延迟约 1–2ms；
- 8003 写入，8004 读取：`memory_hits=0, redis_hits=4`；
- 停 Redis：接口 200，`mode=memory`，恢复后自动回到 `redis`；
- 两个进程同时分析同一只股票：8004 拿到锁 0.89s，8003 等待 1.07s，只有一次回源。

### 视觉

- `docs/screenshots/overview.png`
- `docs/screenshots/stock-analysis.png`
- `docs/screenshots/redis-status.png`
- `docs/screenshots/chat-markdown.png`
- `docs/screenshots/mobile-overview.png`

---

## 5. 你问过、但当时可能没完全懂的点

### 5.1 同步 vs 异步

- 同步：调用后当前线程停住等结果；
- 异步：遇到 I/O 先让出事件循环，`await` 恢复；
- FastAPI 是异步框架，但 Fuyao 和 redis-py 的同步客户端会阻塞，所以用 `asyncio.to_thread`；
- `asyncio.Lock` 只在同一事件循环/进程内有效。

### 5.2 单飞（single-flight）

同一份数据同时过期时，只让一个请求回源，其他请求等结果。  
本项目用「Redis 锁 + 轮询缓存」实现跨进程单飞。

### 5.3 分布式锁

把锁状态放在 Redis，所有进程都能看到：

```text
SET lock:key <token> NX EX 30
```

- `NX`：不存在才创建，保证互斥；
- `EX`：自动过期，防止死锁；
- 释放时用 Lua 比较 token，防止误删；
- TTL 必须大于回源时间，否则锁提前过期会重复回源。

### 5.4 缓存设计

- cache-aside：先查缓存，miss 再回源；
- L1 内存快，L2 Redis 可跨进程；
- TTL 按数据变化频率分层；
- TTL 抖动防止同一批 key 同时过期；
- Redis 故障要 fail-open，不能把缓存当数据库。

### 5.5 Markdown 渲染

- `react-markdown` 解析；
- `remark-gfm` 支持表格/任务列表；
- `remark-breaks` 保留中文单换行；
- 不启用 `rehype-raw`，避免 XSS；
- 表格外层加横向滚动容器。

### 5.6 Cloudflare / AutoDL / 宝塔

- **AutoDL**：GPU 算力租赁，适合训练/推理实验，不适合长期公网建站；
- **云服务器/VPS**：通用 Linux，适合 FastAPI + Redis + MySQL；
- **Cloudflare**：不是服务器；Tunnel 可以把本机服务映射到公网，但电脑必须开机；
- **宝塔**：服务器管理面板，不是操作系统；适合原生 Nginx + Python/Node，不适合再叠 Caddy 抢 80/443；
- **Cloudflare Pages/Workers**：不能原样跑这套 Python 后端。

### 5.7 产品岗视角

技术项目不等于产品项目。产品岗看的是：

```text
用户是谁 -> 痛点是否真实 -> 方案取舍 -> 指标 -> 上线结果 -> 反思
```

当前项目技术信号强，但用户验证、指标、合规、商业化还不足。

---

## 6. 做得好的点

1. **证据优先**：每个数据面板都有来源和时间，估算项明确标注。
2. **确定性分析**：规则评分可解释，缺失因子不补零。
3. **降级设计**：Redis 挂了、数据源失败、非交易日都有明确状态。
4. **跨进程单飞**：不是只加锁，而是锁 + 等待 + 兜底完整闭环。
5. **安全边界**：不接真实交易，不输出自动买卖指令；部署侧不暴露内部端口。
6. **可观测性**：缓存命中率、锁计数、延迟、Key 数、最近错误都能看到。
7. **工程闭环**：测试、构建、部署文档、截图齐全。
8. **产品表达**：将技术能力翻译成「研究工作流」，而不是功能列表。

---

## 7. 仍然不够的部分

### P0：产品验证

- 8–12 个目标用户访谈；
- 一页纸产品定义；
- 北极星指标、激活、留存、质量指标；
- 10–20 人 beta，收集反馈并迭代一轮。

### P1：AI 与合规

- 40–60 题评测集：消歧、无数据、工具失败、超范围、买卖建议；
- 记录工具正确率、证据覆盖率、幻觉率、延迟、成本；
- 数据授权：Fuyao/HiThink 是否允许公开/商用；
- 投顾边界：公开个股分析是否触及证券投资咨询；
- 隐私政策、用户协议、ICP。

### P1：技术边界

- 分布式锁没有 watchdog，构建超过 30 秒仍可能重复回源；
- `refresh=true` 并发时可能读到旧 L1；
- Redis 单节点，非强一致；
- L1 在 TTL 内可能比 Redis 旧；
- 数据源仍以 Fuyao 为主，无正式回退源；
- 前端无 E2E 测试；
- 依赖审计有 6 个 npm 漏洞提示，需要评估。

### P2：产品化功能

- 登录/多用户/数据隔离；
- 新手引导；
- 分析报告导出/分享；
- 反馈按钮与埋点；
- 移动端 PWA；
- 商业化假设与单位成本。

---

## 8. 文件地图

| 模块 | 文件 |
|---|---|
| 市场总览聚合 | `src/fund_agent/services/market_overview.py` |
| 单股规则分析 | `src/fund_agent/services/stock_analysis.py` |
| 财务三表对齐 | `src/fund_agent/services/financial_analysis.py` |
| API 入口 | `src/fund_agent/api.py` |
| 缓存/锁 | `src/fund_agent/cache.py` |
| 数据库 | `src/fund_agent/storage.py` |
| 缓存策略 | `src/fund_agent/cache_policy.py` |
| 配置 | `src/fund_agent/config.py` |
| Agent | `src/fund_agent/agents/graph.py` |
| 工具 | `src/fund_agent/tools/fuyao_tools.py` |
| 前端入口 | `frontend-web/src/App.tsx` |
| 市场总览页 | `frontend-web/src/pages/MarketOverview.tsx` |
| 个股页 | `frontend-web/src/pages/StockOverview.tsx` |
| 板块页 | `frontend-web/src/pages/IndexConstituents.tsx` |
| 热度页 | `frontend-web/src/pages/HeatRadar.tsx` |
| 自选页 | `frontend-web/src/pages/WatchlistAnomalies.tsx` |
| 聊天页 | `frontend-web/src/pages/Chat.tsx` |
| Markdown 渲染 | `frontend-web/src/MarkdownAnswer.tsx` |
| 设计系统 | `frontend-web/src/styles.css` |
| 生产编排 | `docker-compose.prod.yml` |
| 网关配置 | `deploy/Caddyfile`、`frontend-web/nginx.conf` |
| 部署文档 | `docs/deploy.md`、`docs/cloudflare.md`、`docs/baota.md` |
| 测试 | `tests/` |

---

## 9. 如果面向产品岗，下一步怎么讲

不要从「我用了 FastAPI、Redis、LangGraph」开始，而是：

```text
问题：个人研究者在行情、财务、公告之间切换成本高，AI 回答不可追溯
洞察：他们需要的不是更多数据，而是可验证的研究路径
方案：把行情、财务、规则结论、工具证据放在同一条链路上
取舍：不做真实交易、不做个性化荐股、优先保证数据口径
指标：有效研究流程完成率、W1 留存、证据展开率、P95 延迟
结果：beta 用户数、激活提升、反馈迭代（用真实数据）
反思：哪些假设被证伪，下一步做什么
```

技术细节（Redis 单飞、数据口径、工具审计）作为「我理解实现约束」的证据，而不是主线。

---

## 10. 一句话总结

这次改造把项目从「接口演示页」推进到了「可部署、可解释、可继续迭代的研究工作台」；  
技术上已经够硬，产品上还差最后一步：**真实用户、真实指标、真实迭代**。
