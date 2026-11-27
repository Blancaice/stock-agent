import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Flame, RefreshCw } from "lucide-react";
import { api, type JsonMap } from "../api";
import { Badge, Delta, Empty, ErrorState, Loading, Panel, Segmented, SourceLine, Sparkline, fmt, tone } from "../components";
import { navigate } from "../router";

type Quote = {
  thscode: string;
  ticker?: string;
  name: string;
  last_price: number | null;
  change_pct: number | null;
  change?: number | null;
  turnover?: number | null;
};

type IndexItem = Quote & { spark: number[] };

type Concept = {
  thscode: string;
  name: string;
  change_pct: number;
  turnover: number | null;
};

type Overview = {
  as_of: number | null;
  trade_date?: number | null;
  fetched_at: string;
  source: string;
  indices: IndexItem[];
  breadth: {
    total: number;
    up: number;
    down: number;
    flat: number;
    limit_up: number;
    limit_down: number;
    up_ratio_pct: number | null;
    median_change_pct: number | null;
    amount: number | null;
  };
  distribution: { label: string; count: number }[];
  gainers: Quote[];
  losers: Quote[];
  active: Quote[];
  concepts: { total: number; median_change_pct: number | null; top: Concept[]; bottom: Concept[] };
  hot_stocks: { thscode: string; name: string; rank: number; heat: number | null; rank_change: number | null }[];
  limit_up_pool: {
    total: number;
    estimated?: boolean;
    items: { thscode: string; name: string; change_pct: number; limit_up_time: string; reason: string; streak: string; seal_money: number }[];
  };
  warnings: string[];
  disclaimer: string;
};

function ratio(value: number | null) {
  return typeof value === "number" ? `${value.toFixed(2)}%` : "—";
}

function BreadthBars({ distribution }: { distribution: { label: string; count: number }[] }) {
  const max = Math.max(...distribution.map((bucket) => bucket.count), 1);
  return (
    <div className="dist-chart" role="img" aria-label="全市场涨跌幅分布">
      {distribution.map((bucket, index) => {
        const height = Math.sqrt(bucket.count / max) * 100;
        const kind = index < 5 ? "down" : index === 5 ? "flat" : "up";
        return (
          <div className={`dist-col ${kind}`} key={bucket.label} title={`${bucket.label}：${bucket.count} 只`}>
            <span className="dist-count">{bucket.count > 999 ? `${(bucket.count / 1000).toFixed(1)}k` : bucket.count}</span>
            <i style={{ height: `${Math.max(bucket.count ? 4 : 0, height)}%` }} />
            <small>{bucket.label.replace(" ", "")}</small>
          </div>
        );
      })}
    </div>
  );
}

function IndexTape({ indices }: { indices: IndexItem[] }) {
  if (!indices.length) return <div className="index-tape empty-tape"><Empty>指数行情暂不可用</Empty></div>;
  return (
    <section className="index-tape" aria-label="主要指数">
      {indices.map((item) => (
        <article className={`tape-cell ${tone(item.change_pct)}`} key={item.thscode}>
          <header>
            <span className="tape-name">{item.name}</span>
            <span className="tape-code">{item.thscode}</span>
          </header>
          <div className="tape-value">{fmt.number(item.last_price)}</div>
          <div className="tape-foot">
            <Delta value={item.change_pct} showIcon />
            <Sparkline values={item.spark} width={86} height={28} />
          </div>
        </article>
      ))}
    </section>
  );
}

function Movers({ data }: { data: Overview }) {
  const [view, setView] = useState<"gainers" | "losers" | "active">("gainers");
  const rows = view === "gainers" ? data.gainers : view === "losers" ? data.losers : data.active;
  return (
    <Panel
      kicker="MOVERS"
      title="个股榜单"
      className="span-7"
      action={
        <Segmented
          label="个股榜单切换"
          value={view}
          onChange={setView}
          options={[
            { value: "gainers", label: "涨幅" },
            { value: "losers", label: "跌幅" },
            { value: "active", label: "成交额" },
          ]}
        />
      }
    >
      {rows.length ? (
        <div className="table-wrap movers-table">
          <table>
            <thead>
              <tr>
                <th scope="col">标的</th>
                <th scope="col" className="num">最新价</th>
                <th scope="col" className="num">{view === "active" ? "成交额" : "涨跌幅"}</th>
                <th scope="col" className="num">{view === "active" ? "涨跌幅" : "成交额"}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.thscode} onClick={() => navigate("stock", row.thscode)} className="clickable">
                  <td>
                    <div className="instrument">
                      <strong>{row.name}</strong>
                      <small>{row.thscode}</small>
                    </div>
                  </td>
                  <td className="num price">{fmt.number(row.last_price)}</td>
                  <td className={`num ${view === "active" ? "" : tone(row.change_pct)}`}>
                    {view === "active" ? fmt.compact(row.turnover) : fmt.signed(row.change_pct)}
                  </td>
                  <td className={`num ${view === "active" ? tone(row.change_pct) : ""}`}>
                    {view === "active" ? fmt.signed(row.change_pct) : fmt.compact(row.turnover)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty>全市场快照为空</Empty>
      )}
    </Panel>
  );
}

function ConceptBoard({ concepts }: { concepts: Overview["concepts"] }) {
  const max = Math.max(...[...concepts.top, ...concepts.bottom].map((item) => Math.abs(item.change_pct)), 0.5);
  const Row = ({ item }: { item: Concept }) => (
    <button type="button" className="concept-row" onClick={() => navigate("concept", item.name)}>
      <span className="concept-row-name">{item.name}</span>
      <span className="concept-track">
        <i className={item.change_pct >= 0 ? "up" : "down"} style={{ width: `${Math.max(3, (Math.abs(item.change_pct) / max) * 100)}%` }} />
      </span>
      <span className={`concept-row-pct ${tone(item.change_pct)}`}>{fmt.signed(item.change_pct)}</span>
    </button>
  );
  if (!concepts.top.length) return <Panel kicker="SECTORS" title="概念板块" className="span-5"><Empty>概念行情暂不可用</Empty></Panel>;
  return (
    <Panel
      kicker="SECTORS"
      title="概念板块"
      className="span-5"
      action={
        <button type="button" className="link-button" onClick={() => navigate("concept")}>
          地图 <ArrowRight size={13} />
        </button>
      }
    >
      <div className="concept-list">
        {concepts.top.slice(0, 6).map((item) => (
          <Row item={item} key={item.thscode} />
        ))}
        <div className="concept-divider">
          <span>领跌</span>
          <em>{concepts.total} 个概念</em>
        </div>
        {concepts.bottom.slice(0, 3).map((item) => (
          <Row item={item} key={item.thscode} />
        ))}
      </div>
    </Panel>
  );
}

export default function MarketOverview() {
  const query = useQuery({
    queryKey: ["market-overview"],
    queryFn: () => api.get<Overview>("/market/overview", 60_000),
    refetchInterval: 60_000,
    staleTime: 30_000,
  });
  const data = query.data;
  const refreshing = query.isFetching && !query.isLoading;

  if (query.isLoading) {
    return (
      <div className="page overview-page">
        <Loading label="正在聚合全市场行情" rows={5} />
      </div>
    );
  }
  if (query.error) {
    return (
      <div className="page overview-page">
        <ErrorState error={query.error} onRetry={() => query.refetch()} />
      </div>
    );
  }
  if (!data) return <div className="page overview-page"><Empty>暂无市场数据</Empty></div>;

  const breadth = data.breadth;
  const total = breadth.up + breadth.down + breadth.flat || 1;
  const upWidth = (breadth.up / total) * 100;
  const downWidth = (breadth.down / total) * 100;

  return (
    <div className="page overview-page">
      <header className="page-head overview-head">
        <div>
          <span className="eyebrow">MARKET CLOSE / {fmt.date(data.trade_date || data.as_of)}</span>
          <h1>今日盘面</h1>
          <p className="lede">
            全市场 <strong>{breadth.total.toLocaleString("zh-CN")}</strong> 只标的有成交，
            <strong className="up">{breadth.up} 涨</strong>，
            <strong className="down">{breadth.down} 跌</strong>，
            中位涨跌幅 <strong className={tone(breadth.median_change_pct)}>{fmt.signed(breadth.median_change_pct)}</strong>。
          </p>
        </div>
        <div className="page-head-actions">
          <span className="freshness">数据就绪 {fmt.time(data.as_of)}</span>
          <button className={refreshing ? "icon-button spinning" : "icon-button"} type="button" aria-label="刷新市场数据" title="刷新市场数据" onClick={() => query.refetch()}>
            <RefreshCw size={16} aria-hidden="true" />
          </button>
        </div>
      </header>

      <IndexTape indices={data.indices} />

      <div className="overview-grid">
        <Panel
          kicker="BREADTH"
          title="涨跌分布"
          className="span-8"
          action={<SourceLine asOf={fmt.time(data.as_of)} note="全市场快照，盘中每 60 秒刷新" />}
        >
          <div className="breadth-summary">
            <div className="breadth-ratio" aria-label="上涨与下跌家数占比">
              <div className="ratio-bar">
                <i className="up" style={{ width: `${upWidth}%` }} />
                <i className="flat" style={{ width: `${(breadth.flat / total) * 100}%` }} />
                <i className="down" style={{ width: `${downWidth}%` }} />
              </div>
              <div className="ratio-legend">
                <span className="up">上涨 {breadth.up.toLocaleString("zh-CN")}</span>
                <span className="flat">平盘 {breadth.flat}</span>
                <span className="down">下跌 {breadth.down.toLocaleString("zh-CN")}</span>
              </div>
            </div>
            <div className="breadth-tags">
              <span><em>涨停</em><strong className="up">{breadth.limit_up}</strong></span>
              <span><em>跌停</em><strong className="down">{breadth.limit_down}</strong></span>
              <span><em>成交额</em><strong>{fmt.compact(breadth.amount)}</strong></span>
            </div>
          </div>
          <BreadthBars distribution={data.distribution} />
        </Panel>

        <Panel kicker="TEMPERATURE" title="市场温度" className="span-4">
          <div className="temperature">
            <div className={`temp-value ${(breadth.up_ratio_pct || 0) >= 50 ? "up" : "down"}`}>
              {ratio(breadth.up_ratio_pct)}
            </div>
            <span className="temp-label">上涨占比</span>
            <div className="temp-scale" aria-hidden="true">
              <i style={{ width: `${breadth.up_ratio_pct || 0}%` }} />
            </div>
            <dl className="temp-stats">
              <div><dt>涨跌比</dt><dd>{(breadth.up / Math.max(1, breadth.down)).toFixed(2)}</dd></div>
              <div><dt>涨停 / 跌停</dt><dd>{breadth.limit_up} / {breadth.limit_down}</dd></div>
              <div><dt>中位涨幅</dt><dd className={tone(breadth.median_change_pct)}>{fmt.signed(breadth.median_change_pct)}</dd></div>
              <div><dt>全市场成交</dt><dd>{fmt.compact(breadth.amount)}</dd></div>
            </dl>
          </div>
          <p className="panel-note">
            {breadth.up_ratio_pct == null
              ? "宽度数据不足"
              : breadth.up_ratio_pct >= 60
                ? "上涨家数占优，风险偏好偏强。"
                : breadth.up_ratio_pct >= 40
                  ? "涨跌接近均衡，结构分化。"
                  : "下跌家数占优，注意仓位与回撤。"}
          </p>
        </Panel>

        <Movers data={data} />
        <ConceptBoard concepts={data.concepts} />

        <Panel
          kicker="LIMIT UP"
          title="涨停池"
          className="span-7"
          action={<Badge tone={data.limit_up_pool.estimated ? "warn" : "up"}>{data.limit_up_pool.estimated ? `估算 ${data.limit_up_pool.total} 只` : `${data.limit_up_pool.total} 只`}</Badge>}
        >
          {data.limit_up_pool.items.length ? (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th scope="col">标的</th>
                    <th scope="col">涨停时间</th>
                    <th scope="col">连板</th>
                    <th scope="col" className="num">封单</th>
                    <th scope="col">原因</th>
                  </tr>
                </thead>
                <tbody>
                  {data.limit_up_pool.items.map((row) => (
                    <tr key={row.thscode} className="clickable" onClick={() => navigate("stock", row.thscode)}>
                      <td>
                        <div className="instrument">
                          <strong>{row.name}</strong>
                          <small>{row.thscode}</small>
                        </div>
                      </td>
                      <td>{row.limit_up_time || "—"}</td>
                      <td>{row.streak || "首板"}</td>
                      <td className="num">{fmt.compact(row.seal_money)}</td>
                      <td className="reason-cell">{row.reason || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <Empty>涨停池接口未返回明细，涨停数为涨幅阈值估算</Empty>
          )}
        </Panel>

        <Panel kicker="ATTENTION" title="热股榜" className="span-5" action={<Flame size={15} aria-hidden="true" />}>
          {data.hot_stocks.length ? (
            <ol className="rank-list">
              {data.hot_stocks.slice(0, 7).map((row) => (
                <li key={row.thscode}>
                  <button type="button" onClick={() => navigate("stock", row.thscode)}>
                    <em>{String(row.rank).padStart(2, "0")}</em>
                    <span className="rank-name">{row.name}</span>
                    <span className="rank-heat">{fmt.compact(row.heat, 1)}</span>
                    <span className={`rank-change ${tone(row.rank_change)}`}>
                      {row.rank_change == null ? "—" : row.rank_change > 0 ? `↑${row.rank_change}` : row.rank_change < 0 ? `↓${Math.abs(row.rank_change)}` : "—"}
                    </span>
                  </button>
                </li>
              ))}
            </ol>
          ) : (
            <Empty>热股榜暂不可用</Empty>
          )}
        </Panel>
      </div>

      {data.warnings.length > 0 && (
        <div className="inline-warning">
          {data.warnings.map((warning) => (
            <span key={warning}>{warning}</span>
          ))}
        </div>
      )}

      <footer className="page-foot">
        <span>数据源 {data.source}</span>
        <span>快照时间 {fmt.time(data.as_of)}</span>
        <span>抓取时间 {new Date(data.fetched_at).toLocaleString("zh-CN", { timeZone: "Asia/Shanghai", hour12: false })}</span>
        <strong>{data.disclaimer}</strong>
      </footer>
    </div>
  );
}
