import { useMemo, useState } from "react";
import { useQueries, useQuery } from "@tanstack/react-query";
import { Flame, RefreshCw } from "lucide-react";
import { api, unwrapItems, type JsonMap } from "../api";
import { Badge, Empty, ErrorState, Loading, Metric, Panel, Segmented, SourceLine, buildDateWindow, fmt } from "../components";
import { navigate } from "../router";

type RankRow = {
  thscode: string;
  ticker?: string;
  name?: string;
  rank?: number;
  heat?: string | number;
  rank_change?: number;
  rank_trend?: string;
};

type TrendPoint = { date_ms: number; rank: number };

const viewOptions = [
  { value: "hot-day", label: "热股 24h" },
  { value: "hot-hour", label: "热股 1h" },
  { value: "sky-day", label: "飙升 24h" },
  { value: "sky-hour", label: "飙升 1h" },
] as const;

type View = (typeof viewOptions)[number]["value"];

function number(value: any) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function sortedTicks(maxRank: number) {
  return [1, 10, 100, 1000, 3000].filter((tick) => tick <= Math.max(maxRank, 1));
}

function TrendChart({ series }: { series: { name: string; thscode: string; points: TrendPoint[] }[] }) {
  const all = series.flatMap((item) => item.points);
  if (!all.length) return <Empty>暂无排名轨迹</Empty>;
  const width = 780;
  const height = 280;
  const top = 18;
  const left = 38;
  const bottom = height - 26;
  const right = width - 14;
  const minDate = Math.min(...all.map((point) => point.date_ms));
  const maxDate = Math.max(...all.map((point) => point.date_ms));
  const maxRank = Math.max(...all.map((point) => point.rank), 10);
  const logMax = Math.log10(maxRank);
  const x = (value: number) => left + ((value - minDate) / Math.max(1, maxDate - minDate)) * (right - left);
  const y = (value: number) => top + (Math.log10(Math.max(1, value)) / logMax) * (bottom - top);
  const dateTicks = [minDate, (minDate + maxDate) / 2, maxDate];
  const colors = ["#c8322b", "#2f6fa9", "#b7892b", "#7a5aa6", "#0e7a57"];
  return (
    <div className="trend-chart">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="热榜排名轨迹，纵轴为对数刻度，越靠上排名越高">
        <text x={left} y="11" fontSize="10" fill="#8a8f92">
          排名（对数刻度，越上越强）
        </text>
        {sortedTicks(maxRank).map((tick) => (
          <g key={tick}>
            <line x1={left} x2={right} y1={y(tick)} y2={y(tick)} stroke="#ecece5" strokeDasharray="3 4" />
            <text x="4" y={y(tick) + 4} fontSize="10" fill="#8a8f92">#{tick}</text>
          </g>
        ))}
        {dateTicks.map((tick, index) => (
          <g key={tick}>
            <line x1={x(tick)} x2={x(tick)} y1={top} y2={bottom} stroke="#f0f0ea" />
            <text x={x(tick)} y={height - 8} textAnchor={index === 0 ? "start" : index === dateTicks.length - 1 ? "end" : "middle"} fontSize="10" fill="#8a8f92">
              {fmt.date(tick).slice(5)}
            </text>
          </g>
        ))}
        {series.map((item, index) => {
          const path = item.points
            .map((point, pointIndex) => `${pointIndex === 0 ? "M" : "L"}${x(point.date_ms).toFixed(1)},${y(point.rank).toFixed(1)}`)
            .join(" ");
          const last = item.points[item.points.length - 1];
          return (
            <g key={item.thscode}>
              <path d={path} fill="none" stroke={colors[index % colors.length]} strokeWidth="1.8" strokeLinejoin="round" />
              {last && <circle cx={x(last.date_ms)} cy={y(last.rank)} r="3" fill={colors[index % colors.length]} />}
            </g>
          );
        })}
      </svg>
      <div className="trend-legend">
        {series.map((item, index) => (
          <span key={item.thscode}>
            <i style={{ background: colors[index % colors.length] }} />
            {item.name}
            <em>#{item.points[item.points.length - 1]?.rank ?? "—"}</em>
          </span>
        ))}
      </div>
    </div>
  );
}

export default function HeatRadar() {
  const [view, setView] = useState<View>("hot-day");
  const [board, period] = view.split("-") as ["hot" | "sky", "day" | "hour"];
  const queries = {
    "hot-day": useQuery({ queryKey: ["hot-stock", "day"], queryFn: () => api.post<JsonMap>("/market/a-share/hot-stock", { period: "day", limit: 30 }, 35_000) }),
    "hot-hour": useQuery({ queryKey: ["hot-stock", "hour"], queryFn: () => api.post<JsonMap>("/market/a-share/hot-stock", { period: "hour", limit: 30 }, 35_000) }),
    "sky-day": useQuery({ queryKey: ["skyrocket", "day"], queryFn: () => api.post<JsonMap>("/market/a-share/skyrocket", { period: "day" }, 35_000) }),
    "sky-hour": useQuery({ queryKey: ["skyrocket", "hour"], queryFn: () => api.post<JsonMap>("/market/a-share/skyrocket", { period: "hour" }, 35_000) }),
  };
  const rows = {
    "hot-day": unwrapItems(queries["hot-day"].data) as RankRow[],
    "hot-hour": unwrapItems(queries["hot-hour"].data) as RankRow[],
    "sky-day": unwrapItems(queries["sky-day"].data) as RankRow[],
    "sky-hour": unwrapItems(queries["sky-hour"].data) as RankRow[],
  };
  const currentRows = rows[view];
  const hotDay = rows["hot-day"];
  const skyDay = rows["sky-day"];
  const overlap = useMemo(() => {
    const codes = new Set(skyDay.map((row) => row.thscode));
    return hotDay.filter((row) => codes.has(row.thscode)).length;
  }, [hotDay, skyDay]);

  const trendWindow = buildDateWindow(30);
  const trendTargets = currentRows.slice(0, 5);
  const trendQueries = useQueries({
    queries: trendTargets.map((row) => ({
      queryKey: ["hot-stock-trend", row.thscode, trendWindow.start, trendWindow.end],
      enabled: Boolean(row.thscode),
      queryFn: () => api.post<JsonMap>("/market/a-share/hot-stock-trend", { thscode: row.thscode, start_date: trendWindow.start, end_date: trendWindow.end }, 45_000),
    })),
  });
  const series = trendTargets
    .map((row, index) => ({
      thscode: row.thscode,
      name: row.name || row.thscode,
      points: unwrapItems(trendQueries[index]?.data)
        .map((point) => ({ date_ms: Number(point.date_ms), rank: Number(point.rank) }))
        .filter((point) => Number.isFinite(point.date_ms) && Number.isFinite(point.rank))
        .sort((a, b) => a.date_ms - b.date_ms),
    }))
    .filter((item) => item.points.length);

  const topHeat = currentRows.length ? number(currentRows[0].heat) : null;
  const rising = currentRows.filter((row) => number(row.rank_change) != null && Number(row.rank_change) > 0).length;
  const loading = Object.values(queries).some((query) => query.isLoading) || trendQueries.some((query) => query.isLoading);
  const error = Object.values(queries).map((query) => query.error).find(Boolean) || trendQueries.map((query) => query.error).find(Boolean);

  return (
    <div className="page heat-page">
      <header className="page-head">
        <div>
          <span className="eyebrow">ATTENTION / HEAT</span>
          <h1>热度雷达</h1>
          <p className="lede">热股榜与飙升榜分开观察，排名轨迹采用对数刻度避免头部挤压。</p>
        </div>
        <div className="page-head-actions">
          <Segmented label="榜单视图" value={view} onChange={setView} options={viewOptions.map((option) => ({ value: option.value, label: option.label }))} />
          <button className="icon-button" type="button" aria-label="刷新榜单" title="刷新榜单" onClick={() => Object.values(queries).forEach((query) => query.refetch())}>
            <RefreshCw size={16} aria-hidden="true" />
          </button>
        </div>
      </header>

      {error ? (
        <ErrorState error={error} onRetry={() => Object.values(queries).forEach((query) => query.refetch())} />
      ) : loading ? (
        <Panel><Loading label="正在读取热股榜、飙升榜与排名轨迹" rows={4} /></Panel>
      ) : (
        <>
          <div className="metric-grid four">
            <Metric label="Top1 热度" value={fmt.compact(topHeat, 1)} detail={currentRows[0]?.name || "—"} />
            <Metric label="排名上升" value={`${rising} 只`} detail="与上一期榜单比较" tone={rising ? "up" : "neutral"} />
            <Metric label="热股 / 飙升重合" value={`${overlap} 只`} detail="24 小时榜口径" />
            <Metric label="代表轨迹" value={`${series.length} 只`} detail={`${trendWindow.start} 至 ${trendWindow.end}`} />
          </div>

          <div className="heat-layout">
            <Panel
              kicker={board === "hot" ? "HOT LIST" : "SKYROCKET"}
              title={board === "hot" ? "热股榜" : "飙升榜"}
              className="heat-trend-panel"
              action={<Badge tone="accent">{period === "day" ? "24 小时" : "小时"}</Badge>}
            >
              <TrendChart series={series} />
              <p className="panel-note">排名图为原始名次轨迹，只描述关注度变化，不构成买卖信号。</p>
            </Panel>

            <Panel
              kicker="WATCHLIST"
              title={board === "hot" ? "当前热股" : "当前飙升榜"}
              className="heat-list-panel"
              action={<span className="panel-meta">共 {currentRows.length} 只</span>}
            >
              {currentRows.length ? (
                <div className="heat-list">
                  {currentRows.map((row) => {
                    const change = number(row.rank_change);
                    return (
                      <button key={row.thscode} type="button" onClick={() => navigate("stock", row.thscode)}>
                        <em>{row.rank ?? "—"}</em>
                        <span className="heat-name">
                          <strong>{row.name || row.thscode}</strong>
                          <small>{row.thscode}</small>
                        </span>
                        <span className="heat-score">{fmt.compact(row.heat, 1)}</span>
                        <span className={`heat-move ${change == null ? "neutral" : change > 0 ? "up" : change < 0 ? "down" : "neutral"}`}>
                          {change == null ? "—" : change > 0 ? `↑${change}` : change < 0 ? `↓${Math.abs(change)}` : "持平"}
                        </span>
                      </button>
                    );
                  })}
                </div>
              ) : (
                <Empty>当前视图暂无榜单数据</Empty>
              )}
            </Panel>
          </div>

          <Panel kicker="BOUNDARY" title="榜单口径" action={<SourceLine asOf={fmt.date(Date.now())} />}>
            <div className="boundary-grid">
              <p>热股榜衡量搜索与浏览关注度，飙升榜衡量关注度增速；两者统计口径不同，不合并为单一评分。</p>
              <p>榜单为时点快照，排名变化受样本窗口影响。缺失 “—” 表示接口未返回该项，不代表没有发生事件。</p>
              <p>页面展示排行榜前 30 只；排名轨迹最多 5 只，避免图表过载。</p>
            </div>
          </Panel>

          <footer className="page-foot">
            <span>数据类型 热股 / 飙升榜</span>
            <span>数据源 Fuyao / HiThink</span>
            <span>趋势窗口 {trendWindow.start} 至 {trendWindow.end}</span>
            <strong>非投资建议</strong>
          </footer>
        </>
      )}
    </div>
  );
}
