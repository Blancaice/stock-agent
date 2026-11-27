import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, RefreshCw, Search, ShieldAlert, Sparkles } from "lucide-react";
import { api, unwrapItems, type JsonMap } from "../api";
import {
  Badge,
  Delta,
  Empty,
  ErrorState,
  Loading,
  Metric,
  Panel,
  Segmented,
  SourceLine,
  buildDateWindow,
  fmt,
  moneyYi,
  pct,
  tone,
} from "../components";
import { navigate } from "../router";

type SymbolItem = { thscode: string; ticker?: string; name?: string; exchange?: string; asset_type?: string };
type KLine = {
  date_ms: number;
  open_price: number;
  high_price: number;
  low_price: number;
  close_price: number;
  volume?: number;
  turnover?: number;
  ma20?: number | null;
  ma60?: number | null;
  ma120?: number | null;
};
type FinanceRow = {
  period_end_ms: number;
  report_date_ms?: number;
  fiscal_year?: number;
  fiscal_period?: string;
  operating_income?: number | null;
  operating_costs?: number | null;
  net_profit?: number | null;
  parent_holder_net_profit?: number | null;
  basic_eps?: number | null;
  assets_total?: number | null;
  cash?: number | null;
  total_debt?: number | null;
  holder_equity_total?: number | null;
  act_cash_flow_net?: number | null;
};

const DEFAULT_QUERY = "贵州茅台";
const RANGE_DAYS = 380;
const MIN_VISIBLE = 35;

function movingAverage(rows: KLine[], window: number, index: number) {
  if (index + 1 < window) return null;
  let sum = 0;
  for (let i = index - window + 1; i <= index; i += 1) sum += rows[i].close_price;
  return sum / window;
}

function normalizeRows(rawRows: any[]): KLine[] {
  return rawRows
    .map((row) => ({
      date_ms: Number(row.date_ms ?? row.timestamp ?? row.date),
      open_price: Number(row.open_price ?? row.open),
      high_price: Number(row.high_price ?? row.high),
      low_price: Number(row.low_price ?? row.low),
      close_price: Number(row.close_price ?? row.close),
      volume: Number(row.volume),
      turnover: Number(row.turnover ?? row.amount),
    }))
    .filter((row) => Number.isFinite(row.date_ms) && Number.isFinite(row.close_price))
    .sort((a, b) => a.date_ms - b.date_ms)
    .map((row, index, rows) => ({
      ...row,
      ma20: movingAverage(rows, 20, index),
      ma60: movingAverage(rows, 60, index),
      ma120: movingAverage(rows, 120, index),
    }));
}

function maxDrawdown(rows: KLine[]) {
  let peak = -Infinity;
  let max = 0;
  for (const row of rows) {
    peak = Math.max(peak, row.close_price);
    if (peak > 0) max = Math.min(max, (row.close_price - peak) / peak);
  }
  return max * 100;
}

function avgTurnover(rows: KLine[]) {
  const values = rows.map((row) => Number(row.turnover)).filter(Number.isFinite);
  if (!values.length) return null;
  return values.reduce((sum, value) => sum + value, 0) / values.length;
}

function annualVolatility(rows: KLine[]) {
  const segment = rows.slice(-21);
  if (segment.length < 5) return null;
  const returns: number[] = [];
  for (let index = 1; index < segment.length; index += 1) {
    const previous = segment[index - 1].close_price;
    if (previous) returns.push((segment[index].close_price - previous) / previous);
  }
  const mean = returns.reduce((sum, value) => sum + value, 0) / returns.length;
  const variance = returns.reduce((sum, value) => sum + (value - mean) ** 2, 0) / returns.length;
  return Math.sqrt(variance) * Math.sqrt(252) * 100;
}

function periodLabel(row: FinanceRow) {
  return row.fiscal_year && row.fiscal_period ? `${row.fiscal_year}${row.fiscal_period}` : fmt.date(row.period_end_ms);
}

function FinancialBars({ rows, metric }: { rows: FinanceRow[]; metric: keyof FinanceRow }) {
  // 财报为年内累计口径；同一财年内做差分，得到可比较的单季值。
  // 首个 Q1 之前缺少同财年上期累计值，无法差分，因此不进入图表。
  const firstQuarter = rows.findIndex((row) => row.fiscal_period === "Q1");
  const seriesRows = firstQuarter > 0 ? rows.slice(firstQuarter) : rows;
  const single = seriesRows.map((row, index) => {
    const value = Number(row[metric]);
    const previous = seriesRows[index - 1];
    const previousValue = previous ? Number(previous[metric]) : NaN;
    if (previous && previous.fiscal_year === row.fiscal_year && row.fiscal_period !== "Q1" && Number.isFinite(value) && Number.isFinite(previousValue)) {
      return value - previousValue;
    }
    return value;
  });
  const max = Math.max(...single.filter(Number.isFinite).map((value) => Math.abs(value)), 1);
  return (
    <div className="finance-bars" role="img" aria-label="单季财务序列">
      {seriesRows.map((row, index) => {
        const value = single[index];
        const height = Number.isFinite(value) ? Math.max(3, (Math.abs(value) / max) * 100) : 0;
        return (
          <div key={row.period_end_ms} className="bar-col" title={`${periodLabel(row)} 单季 ${moneyYi(value)}`}>
            <span className="bar-value">{Number.isFinite(value) ? fmt.compact(value) : "—"}</span>
            <i className={value >= 0 ? "positive" : "negative"} style={{ height: `${height}%` }} />
            <small>{row.fiscal_period || "—"}</small>
          </div>
        );
      })}
    </div>
  );
}

function StockChart({ rows }: { rows: KLine[] }) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const [view, setView] = useState({ start: Math.max(0, rows.length - 120), end: rows.length });
  const [hoverIndex, setHoverIndex] = useState<number | null>(null);
  const drag = useRef<{ x: number; view: { start: number; end: number } } | null>(null);

  useEffect(() => {
    setView({ start: Math.max(0, rows.length - 120), end: rows.length });
  }, [rows.length]);

  const visible = rows.slice(view.start, view.end);
  const hover = hoverIndex == null ? null : rows[hoverIndex];
  const hoverX = hoverIndex == null ? 0 : ((hoverIndex - view.start + 0.5) / Math.max(1, visible.length)) * 100;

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

    const priceTop = 14;
    const priceHeight = Math.round(rect.height * 0.7);
    const volTop = priceTop + priceHeight + 20;
    const volHeight = rect.height - volTop - 20;
    const left = 8;
    const right = rect.width - 56;
    const chartWidth = right - left;
    const prices = visible.flatMap((row) => [row.high_price, row.low_price, row.ma20, row.ma60, row.ma120].filter((value): value is number => Number.isFinite(Number(value))));
    const maxPrice = Math.max(...prices);
    const minPrice = Math.min(...prices);
    const pad = Math.max((maxPrice - minPrice) * 0.08, 0.01);
    const y = (value: number) => priceTop + ((maxPrice + pad - value) / (maxPrice - minPrice + pad * 2)) * priceHeight;
    const x = (index: number) => left + (index + 0.5) * (chartWidth / visible.length);
    const bar = Math.max(2, Math.min(11, (chartWidth / visible.length) * 0.6));
    const maxVol = Math.max(...visible.map((row) => Number(row.volume) || 0), 1);

    ctx.strokeStyle = "#e7e7df";
    ctx.lineWidth = 1;
    ctx.font = '11px "Bahnschrift", "SF Mono", monospace';
    for (let i = 0; i <= 4; i += 1) {
      const gy = priceTop + (priceHeight / 4) * i;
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
      const color = up ? "#c8322b" : "#0e7a57";
      ctx.strokeStyle = color;
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.moveTo(cx, y(row.high_price));
      ctx.lineTo(cx, y(row.low_price));
      ctx.stroke();
      const openY = y(row.open_price);
      const closeY = y(row.close_price);
      const top = Math.min(openY, closeY);
      const height = Math.max(1, Math.abs(closeY - openY));
      if (up) ctx.fillRect(cx - bar / 2, top, bar, height);
      else ctx.strokeRect(cx - bar / 2, top, bar, height);
      const vh = ((Number(row.volume) || 0) / maxVol) * volHeight;
      ctx.globalAlpha = 0.28;
      ctx.fillRect(cx - bar / 2, volTop + volHeight - vh, bar, vh);
      ctx.globalAlpha = 1;
    });

    const drawLine = (key: "ma20" | "ma60" | "ma120", color: string) => {
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      let started = false;
      visible.forEach((row, index) => {
        const value = row[key];
        if (!Number.isFinite(Number(value))) return;
        if (!started) {
          ctx.moveTo(x(index), y(Number(value)));
          started = true;
        } else {
          ctx.lineTo(x(index), y(Number(value)));
        }
      });
      ctx.stroke();
    };
    drawLine("ma20", "#b7892b");
    drawLine("ma60", "#2f6fa9");
    drawLine("ma120", "#7a5aa6");

    if (hoverIndex != null && hoverIndex >= view.start && hoverIndex < view.end) {
      const cx = x(hoverIndex - view.start);
      ctx.strokeStyle = "#9a9e9a";
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      ctx.moveTo(cx, priceTop);
      ctx.lineTo(cx, volTop + volHeight);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    const ticks = [0, Math.floor(visible.length / 2), visible.length - 1];
    ctx.fillStyle = "#8a8f92";
    ticks.forEach((index, position) => {
      const row = visible[index];
      if (!row) return;
      const text = fmt.date(row.date_ms).slice(5);
      const cx = x(index);
      ctx.textAlign = position === 0 ? "left" : position === 2 ? "right" : "center";
      ctx.fillText(text, position === 0 ? left : position === 2 ? right : cx, rect.height - 4);
    });
    ctx.textAlign = "left";
  }, [visible, hoverIndex, view, rows.length]);

  function indexFromClientX(clientX: number) {
    const rect = canvasRef.current?.getBoundingClientRect();
    if (!rect || !visible.length) return null;
    const ratio = Math.max(0, Math.min(1, (clientX - rect.left - 8) / Math.max(1, rect.width - 64)));
    return Math.max(view.start, Math.min(view.end - 1, view.start + Math.floor(ratio * visible.length)));
  }

  return (
    <Panel
      className="stock-chart-panel"
      kicker="PRICE"
      title="前复权日 K"
      action={
        <div className="chart-actions">
          <div className="chart-toolbar" aria-label="区间切换">
            {[60, 120, 250].map((size) => (
              <button key={size} type="button" className={view.end - view.start === Math.min(size, rows.length) ? "active" : ""} onClick={() => updateView({ start: rows.length - size, end: rows.length })}>
                {size}日
              </button>
            ))}
            <button type="button" className={view.start === 0 && view.end === rows.length ? "active" : ""} onClick={() => updateView({ start: 0, end: rows.length })}>
              全部
            </button>
          </div>
          <div className="chart-zoom">
            <button type="button" className="icon-button compact" aria-label="放大图表" onClick={() => zoom(0.8)}>
              +
            </button>
            <button type="button" className="icon-button compact" aria-label="缩小图表" onClick={() => zoom(1.25)}>
              −
            </button>
          </div>
        </div>
      }
    >
      <div className="chart-legend">
        <span><i style={{ background: "#b7892b" }} />MA20</span>
        <span><i style={{ background: "#2f6fa9" }} />MA60</span>
        <span><i style={{ background: "#7a5aa6" }} />MA120</span>
        <em>滚轮缩放 · 拖拽平移</em>
      </div>
      <div
        ref={wrapRef}
        className="stock-canvas-wrap"
        tabIndex={0}
        role="img"
        aria-label="股票前复权 K 线图，可用鼠标滚轮缩放、拖拽平移，键盘左右键平移，加减键缩放"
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
          const width = view.end - view.start;
          if (event.key === "ArrowLeft") updateView({ start: view.start - 8, end: view.end - 8 });
          if (event.key === "ArrowRight") updateView({ start: view.start + 8, end: view.end + 8 });
          if (event.key === "+" || event.key === "=") zoom(0.85);
          if (event.key === "-" || event.key === "_") zoom(1.15);
          if (event.key === "Home") updateView({ start: 0, end: width });
          if (event.key === "End") updateView({ start: rows.length - width, end: rows.length });
        }}
      >
        <canvas ref={canvasRef} />
        {hover && (
          <div className="chart-tooltip" style={{ left: `${Math.max(8, Math.min(72, hoverX))}%` }}>
            <strong>{fmt.date(hover.date_ms)}</strong>
            <span>开 <em>{fmt.number(hover.open_price)}</em> 高 <em>{fmt.number(hover.high_price)}</em></span>
            <span>低 <em>{fmt.number(hover.low_price)}</em> 收 <em className={tone(hover.close_price - hover.open_price)}>{fmt.number(hover.close_price)}</em></span>
            <span>成交额 <em>{moneyYi(hover.turnover)}</em></span>
          </div>
        )}
      </div>
      {hover && (
        <div className="quote-strip">
          <span>{fmt.date(hover.date_ms)}</span>
          <span>开 {fmt.number(hover.open_price)}</span>
          <span>高 {fmt.number(hover.high_price)}</span>
          <span>低 {fmt.number(hover.low_price)}</span>
          <strong className={tone(hover.close_price - hover.open_price)}>收 {fmt.number(hover.close_price)}</strong>
          <span>额 {moneyYi(hover.turnover)}</span>
        </div>
      )}
    </Panel>
  );
}

function FinancePanel({ thscode }: { thscode: string }) {
  const [metric, setMetric] = useState<keyof FinanceRow>("operating_income");
  const query = useQuery({
    queryKey: ["stock-financial-summary", thscode],
    queryFn: () => api.post<JsonMap>("/market/a-share/financial-summary", { thscode, period: "quarterly", limit: 8 }, 45_000),
  });
  const rows = (query.data?.rows || []) as FinanceRow[];
  const latest = rows[rows.length - 1];
  const metrics = (query.data?.metrics || {}) as JsonMap;

  if (query.isLoading) return <Panel><Loading label="正在读取最近 8 期季度财报" /></Panel>;
  if (query.error) return <ErrorState error={query.error} onRetry={() => query.refetch()} />;
  if (!latest) return <Panel><Empty>财报接口暂无可展示数据</Empty></Panel>;

  return (
    <>
      <div className="metric-grid four">
        <Metric label="营收同比" value={fmt.signed(metrics.income_yoy_pct)} detail={moneyYi(latest.operating_income)} tone={tone(metrics.income_yoy_pct)} />
        <Metric label="净利润同比" value={fmt.signed(metrics.profit_yoy_pct)} detail={moneyYi(latest.net_profit)} tone={tone(metrics.profit_yoy_pct)} />
        <Metric label="毛利率" value={fmt.percent(metrics.gross_margin_pct)} detail={`净利率 ${fmt.percent(metrics.net_margin_pct)}`} tone={tone(metrics.gross_margin_pct)} />
        <Metric label="有息负债 / 资产" value={fmt.percent(metrics.debt_assets_pct)} detail={`报告期 ROE ${fmt.percent(metrics.roe_pct)}`} />
      </div>

      <Panel
        kicker="QUARTERS"
        title="单季财务序列"
        action={
          <Segmented
            label="财务指标切换"
            value={metric as string}
            onChange={(value) => setMetric(value as keyof FinanceRow)}
            options={[
              { value: "operating_income", label: "营收" },
              { value: "net_profit", label: "净利润" },
              { value: "act_cash_flow_net", label: "经营现金流" },
            ]}
          />
        }
      >
        <FinancialBars rows={rows} metric={metric} />
        <div className="finance-meta">
          <div><span>最新报告期</span><strong>{periodLabel(latest)}</strong></div>
          <div><span>披露日</span><strong>{latest.report_date_ms ? fmt.date(latest.report_date_ms) : "—"}</strong></div>
          <div><span>字段完整度</span><strong>{metrics.field_count ?? "—"}/6</strong></div>
          <p>图表为年内累计值差分后的单季口径；缺失字段保持空值，不补零，不生成行业均值或买卖评分。</p>
        </div>
      </Panel>

      <Panel kicker="STATEMENTS" title="报告期明细" action={<SourceLine asOf={periodLabel(latest)} note="单位：人民币" />}>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">报告期</th>
                <th scope="col" className="num">营业收入（累计）</th>
                <th scope="col" className="num">净利润（累计）</th>
                <th scope="col" className="num">经营现金流（累计）</th>
                <th scope="col" className="num">总资产</th>
                <th scope="col" className="num">有息负债</th>
              </tr>
            </thead>
            <tbody>
              {[...rows].reverse().map((row) => (
                <tr key={row.period_end_ms}>
                  <td>{periodLabel(row)}</td>
                  <td className="num">{moneyYi(row.operating_income)}</td>
                  <td className="num">{moneyYi(row.net_profit)}</td>
                  <td className="num">{moneyYi(row.act_cash_flow_net)}</td>
                  <td className="num">{moneyYi(row.assets_total)}</td>
                  <td className="num">{moneyYi(row.total_debt)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </>
  );
}

function stanceTone(stance: string) {
  if (stance === "positive") return "up";
  if (stance === "negative") return "down";
  return "neutral";
}

function AnalysisPanel({ thscode, name }: { thscode: string; name: string }) {
  const query = useQuery({
    queryKey: ["stock-analysis", thscode],
    queryFn: () => api.post<JsonMap>("/market/a-share/analysis", { thscode, name }, 90_000),
  });
  if (query.isLoading) return <Panel><Loading label="正在计算规则化研究结论" /></Panel>;
  if (query.error) return <ErrorState error={query.error} onRetry={() => query.refetch()} />;
  const data = query.data;
  if (!data || data.error) return <Panel><ErrorState error={new Error(data?.error || "分析暂不可用")} onRetry={() => query.refetch()} /></Panel>;

  const score = data.score || {};
  const components = data.components || [];
  const summary = data.summary || [];
  const risks = data.risks || [];

  return (
    <>
      <section className="analysis-hero">
        <div className={`score-dial ${(score.total || 0) >= 50 ? "positive" : "negative"}`}>
          <span className="score-number">{score.total ?? "—"}</span>
          <small>/ 100</small>
        </div>
        <div className="analysis-verdict">
          <span className="eyebrow">RULE-BASED VIEW</span>
          <h2>{score.label || "—"}</h2>
          <p>
            15 条公开规则对趋势、动量、波动与财务质量加权，因子覆盖率 <strong>{score.coverage_pct ?? 0}%</strong>。
            评分只解释已发生的数据，不预测价格。
          </p>
          <div className="verdict-tags">
            <Badge tone="accent">前复权日线</Badge>
            <Badge>报告期 {data.financial?.report_period || "—"}</Badge>
            <Badge>证据 {data.evidence?.history_points ?? 0} 个行情点</Badge>
          </div>
        </div>
      </section>

      <div className="metric-grid four">
        <Metric label="20 日涨跌" value={fmt.signed(data.trend?.return_20d)} tone={tone(data.trend?.return_20d)} detail={`60 日 ${fmt.signed(data.trend?.return_60d)}`} />
        <Metric label="RSI(14)" value={fmt.number(data.trend?.rsi14, 1)} detail="45–65 为中性区间" />
        <Metric label="20 日年化波动" value={fmt.percent(data.trend?.volatility_20d_pct)} tone="down" detail="历史波动，不代表未来" />
        <Metric label="近 250 日最大回撤" value={fmt.percent(data.trend?.max_drawdown_250d_pct)} tone="down" detail={`距一年高点 ${fmt.signed(data.price?.drawdown_from_high_pct)}`} />
      </div>

      <div className="analysis-components">
        {components.map((component: JsonMap) => {
          const rules = component.rules || [];
          const earned = rules.reduce((sum: number, rule: JsonMap) => sum + (rule.value != null ? rule.points : 0), 0);
          const possible = rules.reduce((sum: number, rule: JsonMap) => sum + (rule.value != null ? rule.max_points : 0), 0);
          return (
            <Panel key={component.key} kicker={`WEIGHT ${component.weight}%`} title={component.label} className="component-card">
              <div className="component-score">
                <strong>{possible ? Math.round((earned / possible) * 100) : "—"}</strong>
                <span>{possible ? `${earned.toFixed(1)} / ${possible}` : "无可用数据"}</span>
              </div>
              <ul className="rule-list">
                {rules.map((rule: JsonMap) => (
                  <li key={rule.key} className={rule.value == null ? "unavailable" : stanceTone(rule.stance)}>
                    <span className="rule-dot" aria-hidden="true" />
                    <span className="rule-label">{rule.label}</span>
                    <span className="rule-value">
                      {rule.value == null ? "—" : `${fmt.number(rule.value, Math.abs(Number(rule.value)) >= 100 ? 0 : 2)}${rule.unit || ""}`}
                    </span>
                    <span className="rule-points">{rule.value == null ? "缺失" : `${rule.points}/${rule.max_points}`}</span>
                    <small>{rule.note}</small>
                  </li>
                ))}
              </ul>
            </Panel>
          );
        })}
      </div>

      <div className="analysis-columns">
        <Panel kicker="READOUT" title="研究摘要">
          <ol className="readout">
            {summary.map((item: string, index: number) => (
              <li key={index}>{item}</li>
            ))}
          </ol>
          <div className="levels">
            <div><span>20 日支撑</span><strong>{fmt.number(data.price?.support_20d)}</strong></div>
            <div><span>20 日压力</span><strong>{fmt.number(data.price?.resistance_20d)}</strong></div>
            <div><span>MA20 / MA60</span><strong>{fmt.number(data.price?.ma20)} / {fmt.number(data.price?.ma60)}</strong></div>
          </div>
        </Panel>
        <Panel kicker="RISK" title="风险与边界" action={<ShieldAlert size={15} aria-hidden="true" />}>
          <ul className="risk-list">
            {risks.map((risk: string) => (
              <li key={risk}>{risk}</li>
            ))}
          </ul>
          <div className="analysis-warnings">
            {(data.warnings || []).map((warning: string) => (
              <span key={warning}>{warning}</span>
            ))}
          </div>
          <p className="disclaimer">{data.disclaimer}</p>
        </Panel>
      </div>
    </>
  );
}

export default function StockOverview({ param }: { param?: string }) {
  const initial = param?.trim() || DEFAULT_QUERY;
  const [queryText, setQueryText] = useState(initial);
  const [submitted, setSubmitted] = useState(initial);
  const [activeTab, setActiveTab] = useState<"trend" | "finance" | "analysis">("trend");

  useEffect(() => {
    if (!param) return;
    setQueryText(param);
    setSubmitted(param);
  }, [param]);

  const windowRange = useMemo(() => buildDateWindow(RANGE_DAYS), []);
  const symbolQuery = useQuery({
    queryKey: ["stock-symbol", submitted],
    queryFn: () => api.post<JsonMap>("/market/tickers/search", { keyword: submitted, asset_type: "a-share", limit: 10 }, 25_000),
  });
  const symbols = unwrapItems(symbolQuery.data) as SymbolItem[];
  const selected = useMemo(() => {
    if (!symbols.length) return null;
    const exact = symbols.filter(
      (item) =>
        item.asset_type === "a-share" &&
        (item.thscode === submitted.toUpperCase() || item.ticker === submitted || item.name === submitted),
    );
    if (exact.length === 1) return exact[0];
    if (symbols.length === 1) return symbols[0];
    return null;
  }, [symbols, submitted]);

  const snapshotQuery = useQuery({
    queryKey: ["stock-snapshot", selected?.thscode],
    enabled: Boolean(selected?.thscode),
    queryFn: () => api.post<JsonMap>("/market/a-share/snapshot", { thscodes: selected?.thscode }, 30_000),
  });
  const historyQuery = useQuery({
    queryKey: ["stock-history", selected?.thscode, windowRange.start, windowRange.end],
    enabled: Boolean(selected?.thscode),
    queryFn: () => api.post<JsonMap>("/market/a-share/history", { thscode: selected?.thscode, start_date: windowRange.start, end_date: windowRange.end, adjust: "forward" }, 45_000),
  });

  const snapshot = unwrapItems(snapshotQuery.data)[0] || {};
  const rows = useMemo(() => normalizeRows(unwrapItems(historyQuery.data)), [historyQuery.data]);
  const latest = rows[rows.length - 1];
  const first = rows[0];
  const rangePct = pct(first?.close_price, latest?.close_price);
  const avg20Turnover = avgTurnover(rows.slice(-20));
  const vol20 = annualVolatility(rows);
  const updatedAt = Number(snapshotQuery.data?.timestamp || historyQuery.data?.timestamp || latest?.date_ms || 0);

  function submit() {
    const next = queryText.trim() || DEFAULT_QUERY;
    setSubmitted(next);
    if (next !== param) navigate("stock", next);
  }

  const loading = symbolQuery.isLoading || (selected && (snapshotQuery.isLoading || historyQuery.isLoading));
  const error = symbolQuery.error || snapshotQuery.error || historyQuery.error;

  return (
    <div className="page stock-page">
      <header className="page-head">
        <div>
          <span className="eyebrow">SECURITY / RESEARCH</span>
          <h1>个股研究</h1>
          <p className="lede">行情、财务与规则化结论放在同一页，所有数字标注口径。</p>
        </div>
        <form
          className="search-form"
          onSubmit={(event) => {
            event.preventDefault();
            submit();
          }}
        >
          <Search size={15} aria-hidden="true" />
          <input value={queryText} name="stock_query" autoComplete="off" onChange={(event) => setQueryText(event.target.value)} placeholder="股票名称、代码或 thscode" aria-label="股票名称、代码或 thscode" />
          <button type="submit">查询</button>
        </form>
      </header>

      {symbolQuery.isLoading && <Panel><Loading label="正在检索标的" /></Panel>}
      {error && <ErrorState error={error} onRetry={() => { symbolQuery.refetch(); snapshotQuery.refetch(); historyQuery.refetch(); }} />}

      {!symbolQuery.isLoading && symbols.length > 1 && !selected && (
        <Panel kicker="DISAMBIGUATION" title="选择标的">
          <div className="candidate-list">
            {symbols.map((item) => (
              <button key={item.thscode} type="button" onClick={() => { setQueryText(item.thscode); setSubmitted(item.thscode); navigate("stock", item.thscode); }}>
                <strong>{item.name || item.thscode}</strong>
                <small>{item.thscode} · {item.exchange || item.asset_type}</small>
                <ArrowRight size={14} aria-hidden="true" />
              </button>
            ))}
          </div>
        </Panel>
      )}

      {!symbolQuery.isLoading && !symbols.length && (
        <Panel>
          <Empty>未找到 A 股标的，试试股票代码（如 600519）或完整名称。</Empty>
        </Panel>
      )}

      {loading && !error && <Panel><Loading label="正在读取行情与历史数据" /></Panel>}

      {!loading && selected && rows.length > 0 && (
        <>
          <section className={`quote-hero ${tone(snapshot.price_change_ratio_pct ?? rangePct)}`}>
            <div className="quote-identity">
              <div className="quote-name">
                <h2>{selected.name || submitted}</h2>
                <span>{selected.thscode}</span>
                <Badge tone="accent">前复权</Badge>
              </div>
              <p className="quote-meta">
                数据源 Fuyao / HiThink · {fmt.date(first.date_ms)} 至 {fmt.date(latest.date_ms)} · 行情时间 {fmt.time(updatedAt)}
              </p>
            </div>
            <div className="quote-price">
              <span>最新价</span>
              <strong>{fmt.number(snapshot.last_price ?? latest.close_price)}</strong>
              <Delta value={snapshot.price_change_ratio_pct ?? rangePct} showIcon />
            </div>
            <dl className="quote-facts">
              <div><dt>今开</dt><dd>{fmt.number(snapshot.open_price)}</dd></div>
              <div><dt>最高</dt><dd>{fmt.number(snapshot.high_price)}</dd></div>
              <div><dt>最低</dt><dd>{fmt.number(snapshot.low_price)}</dd></div>
              <div><dt>成交额</dt><dd>{moneyYi(snapshot.turnover ?? latest.turnover)}</dd></div>
            </dl>
          </section>

          <div className="stock-tabs">
            <Segmented
              label="个股视图切换"
              value={activeTab}
              onChange={setActiveTab}
              options={[
                { value: "trend", label: "行情趋势" },
                { value: "finance", label: "财务体检" },
                { value: "analysis", label: "研究结论" },
              ]}
            />
            <button className="icon-button" type="button" aria-label="刷新个股数据" onClick={() => { snapshotQuery.refetch(); historyQuery.refetch(); }}>
              <RefreshCw size={15} aria-hidden="true" />
            </button>
          </div>

          {activeTab === "trend" && (
            <>
              <div className="metric-grid four">
                <Metric label="区间涨跌幅" value={fmt.signed(rangePct)} detail={`${rows.length} 个交易日`} tone={tone(rangePct)} />
                <Metric label="均线位置" value={`${fmt.number(latest.ma20)} / ${fmt.number(latest.ma60)} / ${fmt.number(latest.ma120)}`} detail="MA20 / MA60 / MA120" />
                <Metric label="近 60 日最大回撤" value={fmt.percent(maxDrawdown(rows.slice(-60)))} detail="按收盘价计算" tone="down" />
                <Metric label="20 日平均成交额" value={moneyYi(avg20Turnover)} detail={`20 日年化波动 ${fmt.percent(vol20)}`} />
              </div>
              <StockChart rows={rows} />
            </>
          )}

          {activeTab === "finance" && <FinancePanel thscode={selected.thscode} />}
          {activeTab === "analysis" && (
            <>
              <div className="analysis-banner">
                <Sparkles size={15} aria-hidden="true" />
                <span>规则结论由确定性代码计算，LLM 只负责在问答中解释，不参与打分。</span>
              </div>
              <AnalysisPanel thscode={selected.thscode} name={selected.name || submitted} />
            </>
          )}

          <footer className="page-foot">
            <span>标的 {selected.thscode}</span>
            <span>行情时间 {fmt.time(updatedAt)}</span>
            <span>复权口径 前复权</span>
            <span>数据源 Fuyao / HiThink</span>
            <strong>仅供研究，不构成投资建议</strong>
          </footer>
        </>
      )}

      {!loading && selected && !rows.length && <Panel><Empty>该标的暂无可展示的历史行情</Empty></Panel>}
    </div>
  );
}
