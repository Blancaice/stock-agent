import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, RefreshCw, Search } from "lucide-react";
import { api, unwrapItems, type JsonMap } from "../api";
import { Badge, Delta, Empty, ErrorState, Loading, Metric, Panel, SourceLine, fmt, tone } from "../components";
import { navigate } from "../router";

type SymbolItem = { thscode: string; ticker?: string; name?: string; exchange?: string; asset_type?: string };
type WatchRow = {
  thscode: string;
  name: string;
  ticker?: string;
  last_price?: number;
  price_change_ratio_pct?: number;
  high_price?: number;
  low_price?: number;
  turnover?: number;
  anomaly?: string;
  anomaly_tag?: string;
  keywords?: string[];
};

function anomalyFrom(records: any[]) {
  if (!records.length) return { text: "", tag: "", keywords: [] as string[] };
  const record = records[0];
  const raw = record.analysis_content || record.reason || record.anomaly_reason || record.description || "";
  const firstLine = String(raw).split("\n").map((line) => line.replace(/^\d+[、.]\s*/, "").trim()).filter(Boolean)[0] || "";
  return {
    text: firstLine,
    tag: record.tag_name || "异动",
    keywords: (record.keyword_list || []).slice(0, 3),
  };
}

async function resolveTicker(value: string): Promise<SymbolItem | null> {
  const data = await api.post<JsonMap>("/market/tickers/search", { keyword: value, asset_type: "a-share", limit: 10 }, 25_000);
  const items = (unwrapItems(data) as SymbolItem[]).filter((item) => item.asset_type === "a-share");
  const exact = items.filter((item) => item.name === value || item.ticker === value || item.thscode === value.toUpperCase());
  return exact.length === 1 ? exact[0] : items.length === 1 ? items[0] : null;
}

async function fetchWatchlist(codes: string[]) {
  const resolved = await Promise.all(
    codes.map(async (code) => {
      const symbol = await resolveTicker(code);
      return symbol ? { thscode: symbol.thscode, name: symbol.name || code, ticker: symbol.ticker } : null;
    }),
  );
  const failures = codes.filter((_, index) => !resolved[index]);
  const symbols = resolved.filter(Boolean) as { thscode: string; name: string; ticker?: string }[];
  if (!symbols.length) return { rows: [] as WatchRow[], failures, timestamp: Date.now(), anomalyError: "" };
  const thscodes = symbols.map((item) => item.thscode).join(",");
  const [snapshot, anomaly] = await Promise.all([
    api.post<JsonMap>("/market/a-share/snapshot", { thscodes }, 35_000),
    api.post<JsonMap>("/market/a-share/anomaly-analysis-stock", { thscodes }, 35_000).catch((error) => ({ error: error instanceof Error ? error.message : "异动接口请求失败" })),
  ]);
  const snapshotMap = new Map((unwrapItems(snapshot) as any[]).map((item) => [item.thscode, item]));
  const anomalyMap = new Map<string, any[]>();
  (unwrapItems(anomaly as JsonMap) as any[]).forEach((item) => {
    const key = item.thscode || item.stock_code || item.code;
    if (!key) return;
    anomalyMap.set(key, [...(anomalyMap.get(key) || []), item]);
  });
  return {
    rows: symbols.map((symbol) => {
      const quote = snapshotMap.get(symbol.thscode) || {};
      const anomalyInfo = anomalyFrom(anomalyMap.get(symbol.thscode) || []);
      return {
        ...symbol,
        last_price: Number(quote.last_price),
        price_change_ratio_pct: Number(quote.price_change_ratio_pct),
        high_price: Number(quote.high_price),
        low_price: Number(quote.low_price),
        turnover: Number(quote.turnover),
        anomaly: anomalyInfo.text,
        anomaly_tag: anomalyInfo.tag,
        keywords: anomalyInfo.keywords,
      };
    }),
    failures,
    anomalyError: (anomaly as JsonMap).error || "",
    timestamp: Number(snapshot.timestamp || Date.now()),
  };
}

export default function WatchlistAnomalies() {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [keyword, setKeyword] = useState("");
  const [onlyAnomaly, setOnlyAnomaly] = useState(false);
  const [sortBy, setSortBy] = useState<"change" | "turnover">("change");

  const watchlistQuery = useQuery({
    queryKey: ["watchlist-codes"],
    queryFn: () => api.get<{ codes: string[] }>("/user/watchlist/stock", 10_000),
  });
  const codes = watchlistQuery.data?.codes || [];
  const dataQuery = useQuery({
    queryKey: ["watchlist-anomalies", codes.join(",")],
    queryFn: () => fetchWatchlist(codes),
    enabled: codes.length > 0,
  });

  const rows = useMemo(() => {
    const search = keyword.trim().toLowerCase();
    return [...(dataQuery.data?.rows || [])]
      .filter((row) => !onlyAnomaly || Boolean(row.anomaly))
      .filter((row) => !search || row.name.toLowerCase().includes(search) || row.thscode.toLowerCase().includes(search) || (row.ticker || "").includes(search))
      .sort((a, b) => Number(b[sortBy === "change" ? "price_change_ratio_pct" : "turnover"] || -999) - Number(a[sortBy === "change" ? "price_change_ratio_pct" : "turnover"] || -999));
  }, [dataQuery.data?.rows, keyword, onlyAnomaly, sortBy]);

  const anomalyCount = (dataQuery.data?.rows || []).filter((row) => row.anomaly).length;
  const upCount = (dataQuery.data?.rows || []).filter((row) => Number(row.price_change_ratio_pct) > 0).length;

  async function save() {
    const tokens = Array.from(new Set(draft.split(/[，,\s]+/).map((item) => item.trim()).filter(Boolean))).slice(0, 20);
    setSaving(true);
    setSaveError(null);
    try {
      const resolved = await Promise.all(tokens.map((token) => resolveTicker(token).catch(() => null)));
      const next = Array.from(new Set(resolved.filter(Boolean).map((item) => (item as SymbolItem).thscode)));
      const failed = tokens.filter((_, index) => !resolved[index]);
      if (failed.length) setSaveError(`未唯一匹配：${failed.join("、")}`);
      const saved = await api.put<{ codes: string[] }>("/user/watchlist/stock", { codes: next }, 10_000);
      queryClient.setQueryData(["watchlist-codes"], saved);
      await queryClient.invalidateQueries({ queryKey: ["watchlist-anomalies"] });
      setDraft("");
    } catch (error) {
      setSaveError(error instanceof Error ? error.message : "保存失败");
    } finally {
      setSaving(false);
    }
  }

  async function remove(code: string) {
    const next = codes.filter((item) => item !== code);
    const saved = await api.put<{ codes: string[] }>("/user/watchlist/stock", { codes: next }, 10_000);
    queryClient.setQueryData(["watchlist-codes"], saved);
    await queryClient.invalidateQueries({ queryKey: ["watchlist-anomalies"] });
  }

  return (
    <div className="page watchlist-page">
      <header className="page-head">
        <div>
          <span className="eyebrow">WATCHLIST / ANOMALY</span>
          <h1>自选监控</h1>
          <p className="lede">关注列表保存在服务端数据库，集中查看快照与当日异动原因。</p>
        </div>
        <button className="icon-button" type="button" aria-label="刷新自选行情" title="刷新" onClick={() => dataQuery.refetch()}>
          <RefreshCw size={16} aria-hidden="true" />
        </button>
      </header>

      <Panel kicker="CONFIGURE" title="关注列表" action={<SourceLine source="MySQL / SQLite" note={`${codes.length} / 20`} />}>
        <form
          className="watch-form"
          onSubmit={(event) => {
            event.preventDefault();
            if (draft.trim()) save();
          }}
        >
          <label className="search-field">
            <Plus size={15} aria-hidden="true" />
            <input value={draft} name="watchlist_add" autoComplete="off" onChange={(event) => setDraft(event.target.value)} placeholder="添加股票，输入名称或代码，逗号分隔（如 600519, 同花顺）" aria-label="添加自选股" />
          </label>
          <button className="primary" type="submit" disabled={saving || !draft.trim()}>
            {saving ? "解析中…" : "添加并保存"}
          </button>
        </form>
        {saveError && <p className="form-error">{saveError}</p>}
        {codes.length === 0 && (
          <div className="watch-empty">
            <span>列表为空。可以先加入这三只常见标的：</span>
            <div>
              {["贵州茅台", "同花顺", "平安银行"].map((name) => (
                <button key={name} type="button" onClick={() => setDraft(name)}>
                  + {name}
                </button>
              ))}
            </div>
          </div>
        )}
      </Panel>

      {codes.length > 0 && (
        <>
          <div className="metric-grid four">
            <Metric label="自选标的" value={codes.length} detail="最多 20 只" />
            <Metric label="上涨家数" value={dataQuery.data ? `${upCount} / ${codes.length}` : "—"} detail="按最新快照" tone={upCount ? "up" : "neutral"} />
            <Metric label="异动匹配" value={dataQuery.data ? anomalyCount : "—"} detail="未返回不代表无事件" />
            <Metric label="行情时间" value={dataQuery.data ? fmt.time(dataQuery.data.timestamp).slice(6) : "—"} detail="Fuyao / HiThink" />
          </div>

          <div className="toolbar">
            <label className="search-field compact">
              <Search size={14} aria-hidden="true" />
              <input value={keyword} name="watchlist_filter" autoComplete="off" onChange={(event) => setKeyword(event.target.value)} placeholder="筛选名称或代码" aria-label="筛选自选股" />
            </label>
            <label className="select-field">
              <span>排序</span>
              <select value={sortBy} name="sort_by" onChange={(event) => setSortBy(event.target.value as "change" | "turnover")}>
                <option value="change">涨跌幅</option>
                <option value="turnover">成交额</option>
              </select>
            </label>
            <label className="toggle">
              <input type="checkbox" checked={onlyAnomaly} onChange={(event) => setOnlyAnomaly(event.target.checked)} />
              <span aria-hidden="true" />
              仅看异动
            </label>
            <span className="toolbar-count">{rows.length} 只可见</span>
          </div>

          <Panel kicker="QUOTES" title="自选明细" action={<span className="panel-meta">异动范围为当日</span>}>
            {dataQuery.isLoading ? (
              <Loading label="正在读取自选行情与异动" />
            ) : dataQuery.error ? (
              <ErrorState error={dataQuery.error} onRetry={() => dataQuery.refetch()} />
            ) : rows.length ? (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">标的</th>
                      <th scope="col" className="num">最新价</th>
                      <th scope="col" className="num">涨跌幅</th>
                      <th scope="col" className="num">日内区间</th>
                      <th scope="col" className="num">成交额</th>
                      <th scope="col">当日异动</th>
                      <th scope="col" />
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((row) => (
                      <tr key={row.thscode}>
                        <td>
                          <button type="button" className="instrument link" onClick={() => navigate("stock", row.thscode)}>
                            <strong>{row.name}</strong>
                            <small>{row.thscode}</small>
                          </button>
                        </td>
                        <td className="num price">{fmt.number(row.last_price)}</td>
                        <td className="num"><Delta value={row.price_change_ratio_pct} /></td>
                        <td className="num muted-cell">{fmt.number(row.low_price)} – {fmt.number(row.high_price)}</td>
                        <td className="num">{fmt.compact(row.turnover)}</td>
                        <td className="reason-cell">
                          {row.anomaly ? (
                            <div className="anomaly-cell">
                              <Badge tone="warn">{row.anomaly_tag}</Badge>
                              <span title={row.anomaly}>{row.anomaly}</span>
                              {row.keywords?.map((item: string) => (
                                <em key={item}>{item}</em>
                              ))}
                            </div>
                          ) : (
                            <span className="muted-cell">接口未返回匹配记录</span>
                          )}
                        </td>
                        <td className="num">
                          <button type="button" className="link-button danger" onClick={() => remove(row.thscode)}>
                            移除
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <Empty>当前筛选下没有标的</Empty>
            )}
          </Panel>

          {(dataQuery.data?.failures.length || dataQuery.data?.anomalyError) && (
            <div className="inline-warning">
              {[...(dataQuery.data?.failures || []).map((code) => `无法解析 ${code}`), dataQuery.data?.anomalyError ? `异动接口：${dataQuery.data.anomalyError}` : ""].filter(Boolean).join("；")}
            </div>
          )}
        </>
      )}

      {watchlistQuery.isLoading && <Panel><Loading label="正在读取关注列表" /></Panel>}
      {watchlistQuery.error && <ErrorState error={watchlistQuery.error} />}

      <footer className="page-foot">
        <span>持久化 watchlist_items</span>
        <span>异动范围 today-only</span>
        <span>数据源 Fuyao / HiThink</span>
        <strong>非投资建议</strong>
      </footer>
    </div>
  );
}
