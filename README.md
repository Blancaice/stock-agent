# A-Research · A 股研究台

> 一个强调数据来源、时间口径与可复现结论的 A 股数据研究工作台。

A-Research 基于 **React + FastAPI + LangGraph** 构建，接入 Fuyao / HiThink 金融数据，提供市场全景、个股研究、概念板块、热度排行、自选监控与带工具证据的 AI 问答。

项目只处理公开市场数据，不接真实交易，不把规则评分包装成投资建议。

## 在线体验

**[http://8.137.208.49/](http://8.137.208.49/)**

当前是 IP + HTTP 的演示环境，尚未绑定域名和 HTTPS；服务器资源有限，首次打开或冷数据查询可能较慢。公开演示没有登录鉴权，请勿提交敏感信息。

![A-Research 前端界面](image.png)

## 为什么做这个项目

许多行情产品展示了大量数字，却很难回答三个问题：数据来自哪里、对应什么时间、结论能否复现。A-Research 将这三点作为产品约束：

- **证据优先**：接口统一返回数据日期、抓取时间和降级警告；AI 回答附带 `tool_audit`，可追溯到实际调用的工具。
- **结论可复现**：个股结论由 15 条确定性规则计算，展示每条规则的得分、依据和因子覆盖率。
- **降级可见**：数据缺失、上游失败、非交易日估算都显式标注，不用旧数据伪装实时结果。
- **研究而非荐股**：提供行情整理、财务对齐和风险提示，不给出自动买卖指令。

## 核心能力

| 模块 | 能力 |
| --- | --- |
| 市场总览 | 主要指数、市场宽度、涨跌分布、成交额、涨跌榜、概念排行、涨停池 |
| 个股研究 | 股票搜索、前复权 K 线、均线、波动与回撤、财务体检、15 条规则评分 |
| 板块地图 | 概念涨跌排行、概念指数走势、成分股快照与筛选 |
| 热度雷达 | 热股、飙升榜、24 小时 / 小时排行及排名轨迹 |
| 自选监控 | MySQL / SQLite 持久化、批量行情、当日异动 |
| 研究助手 | LangGraph 自主选择 20 个数据工具，支持新闻与公告正文查询，回答附数据源、时间与工具审计 |

### 个股评分

评分由趋势、动量、波动回撤和财务质量四组规则组成。缺失因子从有效分母中剔除，而不是按零分处理；前端同时展示覆盖率，避免数据不完整时产生虚假的精确结论。

财务图表会先按报告期对齐利润表、资产负债表和现金流量表，并将年内累计值差分为单季口径，避免把第四季度累计值误当作单季数据。

## 技术架构

```text
React 19 + TypeScript + Vite + TanStack Query
                         │
                         │ REST / JSON
                         ▼
FastAPI ───────── LangGraph Agent + 20 个数据工具
   │                     │
   ├── 市场聚合           ├── 工具调用审计
   ├── 个股规则评分       └── 证据有效性校验
   ├── 财务三表对齐
   └── cache-aside（进程内 L1 + Redis L2）
                         │
                         ▼
              Fuyao / HiThink REST API

持久化：MySQL（生产）/ SQLite（本地回退）
```

后端的关键模块：

```text
src/fund_agent/
├── api.py                         FastAPI 入口与路由
├── agents/graph.py                LangGraph Agent 与工具审计
├── data_sources/fuyao_source.py   Fuyao / HiThink REST 封装
├── services/
│   ├── market_overview.py         全市场聚合
│   ├── stock_analysis.py          15 条规则评分
│   └── financial_analysis.py      三表对齐与财务指标
├── tools/fuyao_tools.py           LangChain 数据工具
├── cache.py                       L1 / Redis L2 与分布式单飞
└── storage.py                     MySQL / SQLite 持久化
```

> `fund_agent` 是项目早期遗留的 Python 包路径。产品与发行名称已经统一为 A-Research；暂时保留内部路径，避免无业务价值的大范围导入兼容改动。

## 快速开始

### 1. 准备环境

- Python 3.12+
- Node.js 20+
- Fuyao / HiThink API Key
- OpenAI 兼容 API Key（仅研究助手需要）
- Redis、MySQL（可选；本地可使用进程缓存和 SQLite）

```bash
git clone <your-repository-url>
cd a-research
python -m venv venv
```

Windows PowerShell：

```powershell
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

在 `.env` 中至少配置：

```env
HITHINK_FINANCE_API_KEY=your-key
OPENAI_API_KEY=your-key
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_MODEL=gpt-4o-mini
```

未配置 `OPENAI_API_KEY` 时，除研究助手外的页面仍可使用。

### 2. 启动后端

```powershell
python -m uvicorn src.fund_agent.api:app --reload --port 8003
```

### 3. 启动前端

```powershell
cd frontend-web
npm install
npm run dev
```

访问 [http://localhost:5173](http://localhost:5173)。

## 主要 API

| 方法与路径 | 说明 |
| --- | --- |
| `GET /market/overview` | 指数、市场宽度、榜单、概念、涨停池与热股聚合 |
| `GET /market/concepts/ranking` | 概念板块涨跌排行 |
| `POST /market/a-share/analysis` | 单股规则评分、逐条依据与风险提示 |
| `POST /market/a-share/history` | 前复权日线行情 |
| `POST /market/a-share/financial-summary` | 三表对齐后的财务摘要 |
| `POST /market/index/constituents` | 指数或概念成分股 |
| `POST /market/a-share/hot-stock` | 热股排行 |
| `POST /market/a-share/skyrocket` | 飙升排行 |
| `GET/PUT /user/watchlist/stock` | 自选股读取与保存 |
| `POST /chat` | 带 `tool_audit` 的研究助手 |
| `GET /data-sources/status` | 数据源、缓存、数据库与工具状态 |

金融数据接口以 [`docs/fuyao-llms-full.txt`](docs/fuyao-llms-full.txt) 为契约；MCP 仅用于开发期验证，项目运行时直接调用 REST API。

公司公告工具按需查询巨潮资讯公开网页接口，返回标题、披露日期和原文 PDF 链接。具体发布时间未确认时留空。可在研究助手中输入「查 000001.SZ 最近 30 天的公告，列出披露日期和原文链接」。

新闻工具使用东方财富公开搜索接口，返回标题、短摘要、发布时间、来源和原文链接；只做标题/摘要级检索，不保证全文。结果带 10 分钟缓存、分页上限和重试，新闻情绪是词典基线，只用于排序和汇总，不代表价格方向。

公告正文工具会下载巨潮 PDF 并提取可选中文本，按 `[第N页]` 保留页码；扫描件或空文本会明确返回失败，不能根据标题补写正文。文本有 20MB/30 页/字符上限，并缓存一天。

## 缓存与可靠性

- 使用 cache-aside：进程内存作为 L1，Redis 作为多 worker 共享的 L2。
- 快照、榜单、历史行情和财报按数据变化频率配置不同 TTL。
- TTL 带随机抖动，降低同批缓存同时过期造成的回源峰值。
- Redis 通过 `SET NX EX` 和 token 校验实现跨进程 single-flight，减少冷缓存重复请求。
- Redis 故障时自动降级到进程内缓存，并按间隔重连。
- `/data-sources/status` 展示命中率、延迟、Key 数、重连次数和最近错误。

更完整的设计取舍和改造过程见 [`docs/project-summary.md`](docs/project-summary.md)。

## 数据分析

除了页面上的指标，仓库里有一份可复现的因子回测：

- [`docs/analysis/technical-score-backtest.md`](docs/analysis/technical-score-backtest.md)
- [`analysis/technical_score_backtest.py`](analysis/technical_score_backtest.py)

它检验个股技术评分（70 分部分）对未来 20 个交易日收益的横截面区分度：月末调仓、分五组、计算 Rank IC、分位收益、累计收益、回撤和近似交易成本。

当前样本（58 只高成交额股票，2024-02 至 2026-10）的结论是：

- 平均 Rank IC 约 **0.0053**，ICIR 约 **0.019**；
- 高分组 Q5 累计收益 **277.27%**，低于等权基准 **309.59%**；
- 分位收益不单调，评分没有稳定的预测能力。

因此产品里把它定位为「当前结构与风险的描述」，而不是预期收益或买卖信号。这是一份**负结果**报告，但比只看回测曲线更接近真实的数据分析。

```bash
python analysis/technical_score_backtest.py --limit 60
```

### 样本外验证

- 报告：[`docs/analysis/out-of-sample-validation.md`](docs/analysis/out-of-sample-validation.md)
- 脚本：[`analysis/out_of_sample_validation.py`](analysis/out_of_sample_validation.py)

按时间切成训练（2024-02 ~ 2025-06）、验证（2025-07 ~ 2025-12）和最终测试（2026-01 ~ 2026-10），并按 20 日收益窗口做 purge，避免标签跨边界。权重只在训练集拟合、验证集选择，测试集单独留出；本次开发中已查看过测试结果，后续改规则需要新的未来数据。

结果：

| 指标 | 默认权重 | 验证集选中权重 |
|---|---:|---:|
| 最终测试平均 Rank IC | 0.0518 | 0.0643 |
| IC bootstrap 95% 区间 | — | [-0.1518, 0.2811] |
| 训练集平均 IC | -0.0169 | -0.0067 |

点估计为正，但训练集为负、置信区间跨 0、测试只有 10 个月，**不能据此认为评分有效**。报告同时保留了这个不确定性。

```bash
python analysis/out_of_sample_validation.py
```

## 测试

```bash
pytest tests
```

测试默认使用构造数据，不访问外部网络，覆盖市场聚合、财务对齐、规则评分、缓存策略、数据缺失与降级场景。

## 部署

生产编排使用 [`docker-compose.prod.yml`](docker-compose.prod.yml)：

```text
Caddy（HTTP/HTTPS） → Nginx + React → FastAPI × 1（2G 演示机） → Redis
                                      └──────→ MySQL
```

当前演示实例：`http://8.137.208.49/`。生产环境可按机器配置调整 `API_WORKERS`；1.6G 内存建议 1，4G 以上可用 2。

```bash
cp .env.example .env
docker compose -f docker-compose.prod.yml up -d --build
```

部署细节见 [`docs/deploy.md`](docs/deploy.md)，宝塔面板见 [`docs/baota.md`](docs/baota.md)，本机公网访问见 [`docs/cloudflare.md`](docs/cloudflare.md)。

## 已知边界

- 只有公开行情快照，不包含逐笔成交或 Level-2 数据。
- 规则评分尚未覆盖估值分位、行业横向比较、公告、政策和资金流。
- 当前概念成分不能用于还原历史时点成分。
- 非交易日涨停池为空时，会按涨幅阈值估算并明确标记 `estimated`。
- 项目不接真实交易，所有结果仅供数据研究，不构成投资建议。




