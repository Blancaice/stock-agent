import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowDownUp, RefreshCw, Search } from "lucide-react";
import { api, unwrapItems, type JsonMap } from "../api";
import {
  Badge,
  Delta,
  Empty,
  ErrorState,
  Loading,
  Metric,
  Panel,
  SourceLine,
  buildDateWindow,
  dateText,
  fmt,
  moneyYi,
  pct,
  tone,
} from "../components";

const DEFAULT_QUERY = "机器人概念";
const RANGE_DAYS = 120;
const MIN_VISIBLE = 20;

type IndexItem = { thscode: string; ticker?: string; name?: string; exchange?: string; asset_type?: string };
type IndexBar = { date_ms: number; open_price: number; high_price: number; low_price: number; close_price: number };
type RankingItem = { thscode: string; name: string; change_pct: number; turnover: number | null; last_price: number | null };
type Quote = { thscode: string; name?: string; last_price?: number; price_change_ratio_pct?: number; turnover?: number };

function normalizeHistory(rows: any[]): IndexBar[] {
  return rows
    .map((row) => ({
      date_ms: Number(row.date_ms ?? row.timestamp),
      open_price: Number(row.open_price ?? row.open),
      high_price: Number(row.high_price ?? row.high),
      low_price: Number(row.low_price ?? row.low),
      close_price: Number(row.close_price ?? row.close),
    }))
    .filter((row) => Number.isFinite(row.date_ms) && Number.isFinite(row.close_price))
    .sort((a, b) => a.date_ms - b.date_ms);
}

function volatility20(rows: IndexBar[]) {
  const segment = rows.slice(-20);
  if (segment.length < 2) return null;
  const returns = segment.slice(1).map((row, index) => {
    const prev = segment[index].close_price;
    return prev ? (row.close_price - prev) / prev : 0;
  });
  const mean = returns.reduce((sum, value) => sum + value, 0) / returns.length;
  const variance = returns.reduce((sum, value) => sum + (value - mean) ** 2, 0) / returns.length;
  return Math.sqrt(variance) * 100;
}

function SectorChart({ rows }: { rows: IndexBar[] }) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const [view, setView] = useState({ start: Math.max(0, rows.length - 60), end: rows.length });
  const [hoverIndex, setHoverIndex] = useState<number | null>(null);
  const drag = useRef<{ x: number; view: { start: number; end: number } } | null>(null);

  useEffect(() => {
    setView({ start: Math.max(0, rows.length - 60), end: rows.length });
  }, [rows.length]);

  const visible = rows.slice(view.start, view.end);
  const hover = hoverIndex == null ? null : rows[hoverIndex];

  function updateView(next: { start: number; end: number }) {
    const width = next.end - next.start;
    const clampedWidth = Math.max(MIN_VISIBLE, Math.min(rows.length, width));
    const start = Math.max(0, Math.min(rows.length - clampedWidth, next.start));
    setView({ start, end: start + clampedWidth });
  }

  function zoom(factor: number) {
    const width = view.end - view.start;
    const nextWidth = Math.round(width * factor);
    const center = view.start + width / 2;
    updateView({ start: Math.round(center - nextWidth / 2), end: Math.round(center + nextWidth / 2) });
  }

  useEffect(() => {
    const canvas = canvasRef.current;
    const wrap = wrapRef.current;
    if (!canvas || !wrap || !visible.length) return;
    const rect = wrap.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.max(1, Math.floor(rect.width * dpr));
    canvas.height = Math.max(1, Math.floor(rect.height * dpr));
    canvas.style.width = `${rect.width}px`;
    canvas.style.height = `${rect.height}px`;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.scale(dpr, dpr);
    ctx.clearRect(0, 0, rect.width, rect.height);

    const top = 12;
    const bottom = rect.height - 22;
    const left = 8;
    const right = rect.width - 56;
    const chartWidth = right - left;
    const prices = visible.flatMap((row) => [row.high_price, row.low_price]);
    const maxPrice = Math.max(...prices);
    const minPrice = Math.min(...prices);
    const pad = Math.max((maxPrice - minPrice) * 0.08, 0.01);
    const priceHeight = bottom - top;
    const y = (value: number) => top + ((maxPrice + pad - value) / (maxPrice - minPrice + pad * 2)) * priceHeight;
    const x = (index: number) => left + (index + 0.5) * (chartWidth / visible.length);
    const bar = Math.max(2, Math.min(11, (chartWidth / visible.length) * 0.6));

    ctx.font = '11px "Bahnschrift", "SF Mono", monospace';
    for (let i = 0; i <= 4; i += 1) {
      const gy = top + (priceHeight / 4) * i;
      ctx.strokeStyle = "#e7e7df";
      ctx.beginPath();
      ctx.moveTo(left, gy);
      ctx.lineTo(right, gy);
      ctx.stroke();
      const label = maxPrice + pad - ((maxPrice - minPrice + pad * 2) / 4) * i;
      ctx.fillStyle = "#8a8f92";
      ctx.fillText(label.toFixed(2), right + 8, gy + 4);
    }

    visible.forEach((row, index) => {
      const cx = x(index);
      const up = row.close_price >= row.open_price;
      ctx.strokeStyle = up ? "#c8322b" : "#0e7a57";
      ctx.fillStyle = up ? "#c8322b" : "#0e7a57";
      ctx.beginPath();
      ctx.moveTo(cx, y(row.high_price));
      ctx.lineTo(cx, y(row.low_price));
      ctx.stroke();
      const openY = y(row.open_price);
      const closeY = y(row.close_price);
      const boxTop = Math.min(openY, closeY);
      const boxHeight = Math.max(1, Math.abs(closeY - openY));
      if (up) ctx.fillRect(cx - bar / 2, boxTop, bar, boxHeight);
      else ctx.strokeRect(cx - bar / 2, boxTop, bar, boxHeight);
    });

    if (hoverIndex != null && hoverIndex >= view.start && hoverIndex < view.end) {
      const cx = x(hoverIndex - view.start);
      ctx.strokeStyle = "#9a9e9a";
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      ctx.moveTo(cx, top);
      ctx.lineTo(cx, bottom);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    const ticks = [0, Math.floor(visible.length / 2), visible.length - 1];
    ctx.fillStyle = "#8a8f92";
    ticks.forEach((index, position) => {
      const row = visible[index];
      if (!row) return;
      const cx = x(index);
      ctx.textAlign = position === 0 ? "left" : position === 2 ? "right" : "center";
      ctx.fillText(fmt.date(row.date_ms).slice(5), position === 0 ? left : position === 2 ? right : cx, rect.height - 4);
    });
    ctx.textAlign = "left";
  }, [hoverIndex, rows.length, view, visible]);

  function indexFromClientX(clientX: number) {
    const rect = canvasRef.current?.getBoundingClientRect();
    if (!rect || !visible.length) return null;
    const ratio = Math.max(0, Math.min(1, (clientX - rect.left - 8) / Math.max(1, rect.width - 64)));
    return Math.max(view.start, Math.min(view.end - 1, view.start + Math.floor(ratio * visible.length)));
  }

  return (
    <Panel kicker="CONCEPT" title="概念指数走势" action={<Badge>1D OHLC</Badge>}>
      <div className="chart-toolbar standalone">
        {[20, 60, 120].map((size) => (
          <button key={size} type="button" className={view.end - view.start === Math.min(size, rows.length) ? "active" : ""} onClick={() => updateView({ start: rows.length - size, end: rows.length })}>
            {size}日
          </button>
        ))}
        <button type="button" className={view.start === 0 && view.end === rows.length ? "active" : ""} onClick={() => updateView({ start: 0, end: rows.length })}>
          全部
        </button>
      </div>
      <div
        ref={wrapRef}
        className="stock-canvas-wrap short"
        tabIndex={0}
        role="img"
        aria-label="概念指数日 K 图，支持滚轮缩放和拖拽平移"
        onWheel={(event) => {
          event.preventDefault();
          zoom(event.deltaY < 0 ? 0.85 : 1.15);
        }}
        onMouseMove={(event) => {
          if (drag.current) {
            const dx = event.clientX - drag.current.x;
            const step = Math.round((-dx / Math.max(1, event.currentTarget.clientWidth - 64)) * (drag.current.view.end - drag.current.view.start));
            updateView({ start: drag.current.view.start + step, end: drag.current.view.end + step });
          }
          setHoverIndex(indexFromClientX(event.clientX));
        }}
        onMouseLeave={() => {
          setHoverIndex(null);
          drag.current = null;
        }}
        onMouseDown={(event) => {
          drag.current = { x: event.clientX, view };
        }}
        onMouseUp={() => {
          drag.current = null;
        }}
        onKeyDown={(event) => {
          if (event.key === "ArrowLeft") updateView({ start: view.start - 8, end: view.end - 8 });
          if (event.key === "ArrowRight") updateView({ start: view.start + 8, end: view.end + 8 });
          if (event.key === "+" || event.key === "=") zoom(0.85);
          if (event.key === "-" || event.key === "_") zoom(1.15);
        }}
      >
        <canvas ref={canvasRef} />
      </div>
      {hover && (
        <div className="quote-strip">
          <span>{dateText(hover.date_ms)}</span>
          <span>开 {fmt.number(hover.open_price)}</span>
          <span>高 {fmt.number(hover.high_price)}</span>
          <span>低 {fmt.number(hover.low_price)}</span>
          <strong className={tone(pct(hover.open_price, hover.close_price))}>收 {fmt.number(hover.close_price)}</strong>
        </div>
      )}
    </Panel>
  );
}

export default function IndexConstituents({ param }: { param?: string }) {
  const [queryText, setQueryText] = useState(param || DEFAULT_QUERY);
  const [submitted, setSubmitted] = useState(param || DEFAULT_QUERY);
  const [filterText, setFilterText] = useState("");
  const [sortDesc, setSortDesc] = useState(true);
  const range = useMemo(() => buildDateWindow(RANGE_DAYS), []);

  useEffect(() => {
    if (!param) return;
    setQueryText(param);
    setSubmitted(param);
  }, [param]);

  const rankingQuery = useQuery({
    queryKey: ["concept-ranking"],
    queryFn: () => api.get<JsonMap>("/market/concepts/ranking", 45_000),
    refetchInterval: 120_000,
  });
  const ranking = (rankingQuery.data?.items || []) as RankingItem[];

  const selected = useMemo(() => {
    const keyword = submitted.trim();
    const exact = ranking.filter((item) => item.name === keyword || item.thscode === keyword.toUpperCase());
    if (exact.length === 1) return exact[0];
    return ranking.find((item) => item.name.includes(keyword)) || null;
  }, [ranking, submitted]);

  const snapshotQuery = useQuery({
    queryKey: ["index-snapshot", selected?.thscode],
    enabled: Boolean(selected?.thscode),
    queryFn: () => api.post<JsonMap>("/market/index/snapshot", { thscodes: selected?.thscode }, 35_000),
  });
  const historyQuery = useQuery({
    queryKey: ["index-history", selected?.thscode, range.start, range.end],
    enabled: Boolean(selected?.thscode),
    queryFn: () => api.post<JsonMap>("/market/index/history", { thscode: selected?.thscode, start_date: range.start, end_date: range.end }, 45_000),
  });
  const constituentsQuery = useQuery({
    queryKey: ["index-constituents", selected?.thscode],
    enabled: Boolean(selected?.thscode),
    queryFn: () => api.post<JsonMap>("/market/index/constituents", { thscode: selected?.thscode }, 35_000),
  });

  const history = normalizeHistory(unwrapItems(historyQuery.data));
  const latest = history[history.length - 1];
  const first = history[0];
  const changePct = pct(first?.close_price, latest?.close_price);
  const snapshot = unwrapItems(snapshotQuery.data)[0] || {};
  const allConstituents = (unwrapItems(constituentsQuery.data) as IndexItem[]).filter((item) => {
    const keyword = filterText.trim().toLowerCase();
    return !keyword || (item.name || "").toLowerCase().includes(keyword) || item.thscode.toLowerCase().includes(keyword) || (item.ticker || "").includes(keyword);
  });
  const visibleConstituents = allConstituents.slice(0, 30);
  const quoteQuery = useQuery({
    queryKey: ["concept-quotes", selected?.thscode, visibleConstituents.map((item) => item.thscode).join(",")],
    enabled: visibleConstituents.length > 0,
    queryFn: () =>
      api.post<JsonMap>("/market/a-share/snapshot", { thscodes: visibleConstituents.map((item) => item.thscode).join(",") }, 35_000),
  });
  const quotes = new Map((unwrapItems(quoteQuery.data) as Quote[]).map((item) => [item.thscode, item]));
  const constituentRows = visibleConstituents
    .map((item) => ({ ...item, quote: quotes.get(item.thscode) }))
    .sort((a, b) => {
      const left = Number(a.quote?.price_change_ratio_pct ?? -999);
      const right = Number(b.quote?.price_change_ratio_pct ?? -999);
      return sortDesc ? right - left : left - right;
    });

  const loading = rankingQuery.isLoading || (selected && (snapshotQuery.isLoading || historyQuery.isLoading || constituentsQuery.isLoading));
  const error = rankingQuery.error || snapshotQuery.error || historyQuery.error || constituentsQuery.error;
  const rankingMax = Math.max(...ranking.slice(0, 30).map((item) => Math.abs(item.change_pct)), 0.5);

  return (
    <div className="page concept-page">
      <header className="page-head">
        <div>
          <span className="eyebrow">SECTORS / CONCEPT MAP</span>
          <h1>板块地图</h1>
          <p className="lede">390 个同花顺概念按当日涨跌排序，选中后查看指数走势与成分股横截面。</p>
        </div>
        <form
          className="search-form"
          onSubmit={(event) => {
            event.preventDefault();
            setSubmitted(queryText.trim() || DEFAULT_QUERY);
          }}
        >
          <Search size={15} aria-hidden="true" />
          <input value={queryText} name="concept_query" autoComplete="off" onChange={(event) => setQueryText(event.target.value)} placeholder="概念名称或代码" aria-label="概念名称或代码" />
          <button type="submit">定位</button>
        </form>
      </header>

      {error && <ErrorState error={error} onRetry={() => rankingQuery.refetch()} />}

      <div className="concept-layout">
        <Panel
          kicker="RANKING"
          title="概念涨跌榜"
          className="ranking-panel"
          action={
            <span className="panel-meta">
              中位 {fmt.signed(rankingQuery.data?.median_change_pct)} · {ranking.length} 个
            </span>
          }
        >
          {rankingQuery.isLoading ? (
            <Loading label="正在读取概念行情" rows={6} />
          ) : ranking.length ? (
            <div className="ranking-scroll">
              {ranking.map((item) => (
                <button
                  key={item.thscode}
                  type="button"
                  className={`ranking-row ${selected?.thscode === item.thscode ? "active" : ""}`}
                  onClick={() => {
                    setSubmitted(item.name);
                    setQueryText(item.name);
                    setFilterText("");
                  }}
                >
                  <span className="ranking-name">{item.name}</span>
                  <span className="ranking-track">
                    <i className={item.change_pct >= 0 ? "up" : "down"} style={{ width: `${Math.max(2, (Math.abs(item.change_pct) / rankingMax) * 100)}%` }} />
                  </span>
                  <span className={`ranking-pct ${tone(item.change_pct)}`}>{fmt.signed(item.change_pct)}</span>
                </button>
              ))}
            </div>
          ) : (
            <Empty>概念行情暂不可用</Empty>
          )}
        </Panel>

        <div className="concept-detail">
          {loading && <Panel><Loading label="正在读取概念指数与成分股" /></Panel>}
          {!loading && !selected && <Panel><Empty>未匹配到概念，试试“机器人概念”“半导体”或输入 885xxx.TI</Empty></Panel>}
          {!loading && selected && history.length > 0 && (
            <>
              <section className={`concept-hero ${tone(snapshot.price_change_ratio_pct ?? changePct)}`}>
                <div>
                  <span className="eyebrow">THS CONCEPT INDEX</span>
                  <h2>{selected.name}</h2>
                  <p>{selected.thscode} · 数据区间 {fmt.date(first.date_ms)} 至 {fmt.date(latest.date_ms)}</p>
                </div>
                <div className="concept-price">
                  <strong>{fmt.number(snapshot.last_price ?? latest.close_price)}</strong>
                  <Delta value={snapshot.price_change_ratio_pct ?? changePct} showIcon />
                </div>
                <dl className="concept-facts">
                  <div><dt>区间涨跌</dt><dd className={tone(changePct)}>{fmt.signed(changePct)}</dd></div>
                  <div><dt>20 日波动</dt><dd>{fmt.percent(volatility20(history))}</dd></div>
                  <div><dt>成分股</dt><dd>{allConstituents.length || "—"}</dd></div>
                  <div><dt>成交额</dt><dd>{moneyYi(snapshot.turnover)}</dd></div>
                </dl>
              </section>

              <div className="metric-grid four">
                <Metric label="选中概念" value={selected.name} detail={selected.thscode} />
                <Metric label="当日涨跌" value={fmt.signed(selected.change_pct)} tone={tone(selected.change_pct)} detail="概念指数快照" />
                <Metric label="名单数量" value={allConstituents.length} detail={`展示前 ${visibleConstituents.length} 只`} />
                <Metric label="来源" value="Fuyao" detail="同花顺概念指数" />
              </div>

              <SectorChart rows={history} />

              <Panel
                kicker="CONSTITUENTS"
                title="成分股横截面"
                action={
                  <div className="table-actions">
                    <label className="inline-search">
                      <Search size={13} aria-hidden="true" />
                      <input value={filterText} name="constituent_filter" autoComplete="off" onChange={(event) => setFilterText(event.target.value)} placeholder="筛选名称或代码" aria-label="筛选成分股" />
                    </label>
                    <button type="button" className="icon-button compact" aria-label="切换涨跌幅排序" title="切换涨跌幅排序" onClick={() => setSortDesc((current) => !current)}>
                      <ArrowDownUp size={14} aria-hidden="true" />
                    </button>
                    <button type="button" className="icon-button compact" aria-label="刷新成分股" title="刷新" onClick={() => { constituentsQuery.refetch(); quoteQuery.refetch(); }}>
                      <RefreshCw size={14} aria-hidden="true" />
                    </button>
                  </div>
                }
              >
                {constituentRows.length ? (
                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th scope="col">标的</th>
                          <th scope="col" className="num">最新价</th>
                          <th scope="col" className="num">涨跌幅</th>
                          <th scope="col" className="num">成交额</th>
                          <th scope="col">市场</th>
                        </tr>
                      </thead>
                      <tbody>
                        {constituentRows.map((row) => (
                          <tr key={row.thscode}>
                            <td>
                              <div className="instrument">
                                <strong>{row.name || "—"}</strong>
                                <small>{row.thscode}</small>
                              </div>
                            </td>
                            <td className="num price">{fmt.number(row.quote?.last_price)}</td>
                            <td className={`num ${tone(row.quote?.price_change_ratio_pct)}`}>{fmt.signed(row.quote?.price_change_ratio_pct)}</td>
                            <td className="num">{moneyYi(row.quote?.turnover)}</td>
                            <td>{row.exchange || row.thscode.split(".")[1] || "—"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <Empty>当前筛选下没有成分股</Empty>
                )}
                {allConstituents.length > visibleConstituents.length && (
                  <div className="table-foot">仅展示前 {visibleConstituents.length} 只，可用筛选缩小范围；完整名单请通过 API 获取。</div>
                )}
              </Panel>

              <div className="inline-warning">当前成分不代表历史成分；指数涨跌不能反推单只股票的概念贡献度。</div>
              <footer className="page-foot">
                <span>指数代码 {selected.thscode}</span>
                <span>数据日期 {fmt.date(latest.date_ms)}</span>
                <span>数据源 Fuyao / HiThink</span>
                <strong>非投资建议</strong>
              </footer>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
