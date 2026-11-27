import { useEffect, useState, type ReactNode } from "react";
import { AlertCircle, ArrowDownRight, ArrowUpRight, Info, LoaderCircle, Minus } from "lucide-react";

export function Panel({
  title,
  kicker,
  action,
  children,
  className = "",
  flush = false,
}: {
  title?: ReactNode;
  kicker?: ReactNode;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
  flush?: boolean;
}) {
  return (
    <section className={`panel ${flush ? "panel-flush" : ""} ${className}`}>
      {(title || action) && (
        <header className="panel-head">
          <div className="panel-heading">
            {kicker && <span className="panel-kicker">{kicker}</span>}
            {title && <h2>{title}</h2>}
          </div>
          {action && <div className="panel-action">{action}</div>}
        </header>
      )}
      <div className="panel-body">{children}</div>
    </section>
  );
}

export function Metric({
  label,
  value,
  detail,
  tone = "neutral",
  help,
}: {
  label: string;
  value: ReactNode;
  detail?: ReactNode;
  tone?: "neutral" | "up" | "down";
  help?: ReactNode;
}) {
  return (
    <div className="metric">
      <span className="metric-label">
        {label}
        {help && (
          <span className="term-help" tabIndex={0} aria-label={`${label}解释`}>
            <Info size={11} aria-hidden="true" />
            <span className="term-tip" role="tooltip">
              {help}
            </span>
          </span>
        )}
      </span>
      <strong className={`metric-value ${tone}`}>{value}</strong>
      {detail && <small className="metric-detail">{detail}</small>}
    </div>
  );
}

export function Delta({ value, digits = 2, suffix = "%", showIcon = false }: { value: any; digits?: number; suffix?: string; showIcon?: boolean }) {
  const number = Number(value);
  if (!Number.isFinite(number)) return <span className="delta neutral">—</span>;
  const kind = tone(number);
  const Icon = kind === "up" ? ArrowUpRight : kind === "down" ? ArrowDownRight : Minus;
  return (
    <span className={`delta ${kind}`}>
      {showIcon && <Icon size={13} aria-hidden="true" />}
      {number > 0 ? "+" : ""}
      {number.toFixed(digits)}
      {suffix}
    </span>
  );
}

export function Badge({ children, tone = "neutral" }: { children: ReactNode; tone?: "neutral" | "up" | "down" | "warn" | "accent" | "good" }) {
  return <span className={`badge ${tone}`}>{children}</span>;
}

export function Sparkline({ values, width = 92, height = 30 }: { values: number[]; width?: number; height?: number }) {
  if (!values || values.length < 2) return <span className="spark-empty" aria-hidden="true" />;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const points = values
    .map((value, index) => {
      const x = (index / (values.length - 1)) * width;
      const y = height - 2 - ((value - min) / span) * (height - 4);
      return `${x.toFixed(2)},${y.toFixed(2)}`;
    })
    .join(" ");
  const up = values[values.length - 1] >= values[0];
  return (
    <svg className={`sparkline ${up ? "up" : "down"}`} viewBox={`0 0 ${width} ${height}`} width={width} height={height} aria-hidden="true">
      <polyline points={points} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}

export function Loading({ label = "正在读取数据", rows = 3 }: { label?: string; rows?: number }) {
  return (
    <div className="state loading" aria-live="polite" aria-busy="true">
      <div className="state-line">
        <LoaderCircle className="spin" size={15} aria-hidden="true" />
        <span>{label.endsWith("…") ? label : `${label}…`}</span>
      </div>
      <div className="skeleton-stack" aria-hidden="true">
        {Array.from({ length: rows }).map((_, index) => (
          <span key={index} style={{ width: `${88 - index * 13}%` }} />
        ))}
      </div>
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const message = error instanceof Error ? error.message : "请求失败";
  return (
    <div className="state error" role="alert">
      <AlertCircle size={16} aria-hidden="true" />
      <span>{message}</span>
      {onRetry && (
        <button type="button" className="link-button" onClick={onRetry}>
          重试
        </button>
      )}
    </div>
  );
}

export function Empty({ children = "暂无数据" }: { children?: ReactNode }) {
  return <div className="state muted">{children}</div>;
}

export function DataTable({
  rows,
  columns,
  empty = "暂无数据",
}: {
  rows: Record<string, any>[];
  columns: { key: string; label: string; align?: "left" | "right"; render?: (value: any, row: Record<string, any>) => ReactNode }[];
  empty?: string;
}) {
  if (!rows?.length) return <Empty>{empty}</Empty>;
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            {columns.map((column) => (
              <th key={column.key} scope="col" className={column.align === "right" ? "num" : ""}>
                {column.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={String(row.id ?? row.thscode ?? row[columns[0].key] ?? index)}>
              {columns.map((column) => (
                <td key={column.key} className={column.align === "right" ? "num" : ""}>
                  {column.render ? column.render(row[column.key], row) : String(row[column.key] ?? "-")}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Segmented<T extends string>({
  options,
  value,
  onChange,
  label,
}: {
  options: { value: T; label: string; count?: number }[];
  value: T;
  onChange: (value: T) => void;
  label?: string;
}) {
  return (
    <div className="segmented" role="tablist" aria-label={label}>
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          role="tab"
          aria-selected={value === option.value}
          className={value === option.value ? "active" : ""}
          onClick={() => onChange(option.value)}
        >
          {option.label}
          {option.count != null && <em>{option.count}</em>}
        </button>
      ))}
    </div>
  );
}

export function SourceLine({ source = "Fuyao / HiThink", asOf, note }: { source?: string; asOf?: ReactNode; note?: ReactNode }) {
  return (
    <div className="source-line">
      <span className="source-chip">{source}</span>
      {asOf && <span className="source-chip">数据 {asOf}</span>}
      {note && <span className="source-note">{note}</span>}
    </div>
  );
}

export function useDebounced<T>(value: T, delay = 250): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), delay);
    return () => window.clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

export const fmt = {
  number(value: any, digits = 2) {
    const number = Number(value);
    return Number.isFinite(number) ? number.toLocaleString("zh-CN", { minimumFractionDigits: digits, maximumFractionDigits: digits }) : "—";
  },
  compact(value: any, digits = 2) {
    const number = Number(value);
    if (!Number.isFinite(number)) return "—";
    if (Math.abs(number) >= 1e12) return `${(number / 1e12).toFixed(digits)}万亿`;
    if (Math.abs(number) >= 1e8) return `${(number / 1e8).toFixed(digits)}亿`;
    if (Math.abs(number) >= 1e4) return `${(number / 1e4).toFixed(digits)}万`;
    return number.toFixed(0);
  },
  percent(value: any, digits = 2) {
    const number = Number(value);
    return Number.isFinite(number) ? `${number.toFixed(digits)}%` : "—";
  },
  signed(value: any, digits = 2) {
    const number = Number(value);
    return Number.isFinite(number) ? `${number > 0 ? "+" : ""}${number.toFixed(digits)}%` : "—";
  },
  money(value: any) {
    const number = Number(value);
    return Number.isFinite(number) ? `¥${number.toLocaleString("zh-CN", { maximumFractionDigits: 2 })}` : "—";
  },
  date(value: any) {
    const number = Number(value);
    if (!Number.isFinite(number) || !number) return "—";
    return new Date(number).toLocaleDateString("zh-CN", { timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit" });
  },
  time(value: any) {
    const number = Number(value);
    if (!Number.isFinite(number) || !number) return "—";
    return new Date(number).toLocaleString("zh-CN", { timeZone: "Asia/Shanghai", hour12: false, month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
  },
};

export function tone(value: any): "up" | "down" | "neutral" {
  const number = Number(value);
  return number > 0 ? "up" : number < 0 ? "down" : "neutral";
}

export function dateText(ms: number) {
  return fmt.date(ms);
}

export function moneyYi(value: any) {
  const number = Number(value);
  return Number.isFinite(number) ? `${(number / 100000000).toFixed(2)}亿` : "—";
}

export function pct(from?: number, to?: number) {
  if (!from || !to) return null;
  return ((to - from) / from) * 100;
}

/** 构造截止今天的 N 天日期窗口（ISO yyyy-mm-dd）。 */
export function buildDateWindow(days: number) {
  const end = new Date();
  const start = new Date(end);
  start.setDate(start.getDate() - days);
  const iso = (date: Date) => {
    const offset = date.getTimezoneOffset() * 60_000;
    return new Date(date.getTime() - offset).toISOString().slice(0, 10);
  };
  return { start: iso(start), end: iso(end) };
}
