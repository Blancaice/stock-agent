import { useQuery } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { api, type JsonMap } from "../api";
import { Badge, DataTable, ErrorState, Loading, Metric, Panel, SourceLine } from "../components";

function yes(value: unknown) {
  return value ? "是" : "否";
}

function cacheMode(cache?: JsonMap) {
  if (!cache) return "检测中";
  if (cache.connected) return "Redis";
  if (cache.local_memory) return "进程内";
  return "关闭";
}

function ttl(seconds: number) {
  if (seconds >= 3600) return `${Math.round(seconds / 3600)} 小时`;
  if (seconds >= 60) return `${Math.round(seconds / 60)} 分钟`;
  return `${seconds} 秒`;
}

export default function DataStatus() {
  const health = useQuery({ queryKey: ["health"], queryFn: () => api.get<JsonMap>("/health", 8_000), refetchInterval: 30_000, retry: 1 });
  const status = useQuery({ queryKey: ["system-status"], queryFn: () => api.get<JsonMap>("/data-sources/status", 15_000), refetchInterval: 60_000, retry: 1 });
  const cache = status.data?.cache as JsonMap | undefined;
  const redis = (cache?.redis || {}) as JsonMap;
  const policies = (cache?.policies || {}) as Record<string, number>;
  const hitRate = cache?.hit_rate_pct;
  const rows = [
    { area: "后端 API", state: health.data ? "在线" : health.isLoading ? "检测中" : "离线", detail: health.data?.status || "—" },
    { area: "缓存", state: cacheMode(cache), detail: cache?.connected ? "Redis 跨进程复用" : "进程内缓存，重启后清空" },
    { area: "Fuyao / HiThink", state: status.data?.fuyao?.api_key_configured ? "已配置" : "未配置", detail: status.data?.fuyao?.base_url || "—" },
    {
      area: "数据库",
      state: status.data?.database?.enabled ? (status.data.database.backend === "mysql" ? "MySQL" : "SQLite") : "未连接",
      detail: status.data?.database?.url || "—",
    },
    { area: "Agent 工具", state: `${status.data?.agent?.tool_count ?? "—"} 个`, detail: "数据类回答应返回工具审计" },
  ];

  return (
    <div className="page status-page">
      <header className="page-head">
        <div>
          <span className="eyebrow">SYSTEM / HEALTH</span>
          <h1>数据状态</h1>
          <p className="lede">确认后端、缓存、数据源与 Agent 工具的就绪情况。</p>
        </div>
        <button className="icon-button" type="button" aria-label="刷新状态" title="刷新状态" onClick={() => { health.refetch(); status.refetch(); }}>
          <RefreshCw size={16} aria-hidden="true" />
        </button>
      </header>

      {status.isLoading ? (
        <Panel><Loading label="正在检查数据源状态" /></Panel>
      ) : status.error ? (
        <Panel><ErrorState error={status.error} onRetry={() => status.refetch()} /></Panel>
      ) : (
        <>
          <div className="metric-grid four">
            <Metric label="后端服务" value={health.data ? "在线" : "离线"} tone={health.data ? "up" : "down"} detail={`检查间隔 30 秒`} />
            <Metric label="缓存模式" value={cacheMode(cache)} detail={`命中率 ${hitRate ?? "—"}%${redis.version ? ` · v${redis.version}` : ""}`} />
            <Metric label="Fuyao Key" value={yes(status.data?.fuyao?.api_key_configured)} detail="只在服务端保存" />
            <Metric label="Agent 工具" value={status.data?.agent?.tool_count ?? "—"} detail="含市场总览与分析" />
          </div>

          <Panel kicker="CHECKS" title="运行检查" action={<SourceLine source="FastAPI" note="本地实例" />}>
            <DataTable
              rows={rows}
              columns={[
                { key: "area", label: "模块" },
                {
                  key: "state",
                  label: "状态",
                  render: (value) => (
                    <Badge tone={value === "离线" || value === "未配置" || value === "关闭" || value === "未连接" ? "warn" : "good"}>{value}</Badge>
                  ),
                },
                { key: "detail", label: "说明" },
              ]}
            />
          </Panel>

          <div className="status-columns">
            <Panel kicker="CACHE TTL" title="缓存策略">
              <div className="ttl-grid">
                {Object.entries(policies).map(([name, seconds]) => (
                  <div key={name}>
                    <span>{name}</span>
                    <strong>{ttl(seconds)}</strong>
                  </div>
                ))}
                {!Object.keys(policies).length && <p className="muted-cell">未返回缓存策略</p>}
              </div>
            </Panel>
            <Panel kicker="REDIS" title="Redis 运行状态" action={<Badge tone={cache?.connected ? "good" : "warn"}>{cache?.connected ? "已连接" : "内存兜底"}</Badge>}>
              <div className="ttl-grid">
                <div><span>模式</span><strong>{cache?.mode || cacheMode(cache)}</strong></div>
                <div><span>延迟</span><strong>{redis.latency_ms != null ? `${redis.latency_ms} ms` : "—"}</strong></div>
                <div><span>Key 数量</span><strong>{redis.keys ?? "—"}</strong></div>
                <div><span>内存占用</span><strong>{redis.used_memory_human || "—"}</strong></div>
                <div><span>命中 / 未命中</span><strong>{cache?.hits ?? 0} / {cache?.misses ?? 0}</strong></div>
                <div><span>重连次数</span><strong>{cache?.reconnects ?? 0}</strong></div>
                <div><span>单飞锁 获取 / 等待</span><strong>{cache?.lock_acquired ?? 0} / {cache?.lock_busy ?? 0}</strong></div>
                <div><span>锁超时 / 释放</span><strong>{cache?.lock_wait_timeout ?? 0} / {cache?.lock_released ?? 0}</strong></div>
                <div><span>Key 前缀</span><strong>{cache?.key_prefix || "—"}</strong></div>
                <div><span>地址</span><strong>{cache?.url || "—"}</strong></div>
              </div>
              {cache?.last_error && <p className="form-error">最近错误：{cache.last_error}</p>}
            </Panel>
            <Panel kicker="NOTES" title="部署边界">
              <ul className="notes-list">
                <li>生产环境只暴露前端入口，由 Nginx / Caddy 代理 <code>/api</code>。</li>
                <li>LLM Key、Fuyao Key 和 Redis 地址只放在后端环境变量，不进入浏览器。</li>
                <li>公开演示应限流，并使用模拟数据，避免上传真实账户记录。</li>
                <li>行情、财务、榜单刷新频率不同，页面分别标注时间口径。</li>
              </ul>
            </Panel>
          </div>

          <footer className="page-foot">
            <span>API {status.data?.fuyao?.base_url || "—"}</span>
            <span>缓存 {cache?.configured ? "开启" : "关闭"}</span>
            <strong>数据仅供研究参考，不构成投资建议</strong>
          </footer>
        </>
      )}
    </div>
  );
}
