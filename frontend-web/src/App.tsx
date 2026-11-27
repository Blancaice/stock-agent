import { lazy, Suspense, useState, type ComponentType } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  Bot,
  DatabaseZap,
  Flame,
  LayoutDashboard,
  LineChart,
  Menu,
  Network,
  X,
} from "lucide-react";
import { api, type JsonMap } from "./api";
import { Loading } from "./components";
import { GlobalSearch } from "./GlobalSearch";
import { useHashRoute } from "./router";

const MarketOverview = lazy(() => import("./pages/MarketOverview"));
const StockOverview = lazy(() => import("./pages/StockOverview"));
const WatchlistAnomalies = lazy(() => import("./pages/WatchlistAnomalies"));
const IndexConstituents = lazy(() => import("./pages/IndexConstituents"));
const HeatRadar = lazy(() => import("./pages/HeatRadar"));
const Chat = lazy(() => import("./pages/Chat"));
const DataStatus = lazy(() => import("./pages/DataStatus"));

const pages = [
  { id: "overview", group: "市场", label: "市场总览", hint: "指数 · 宽度 · 榜单", icon: LayoutDashboard, component: MarketOverview },
  { id: "heat", group: "市场", label: "热度雷达", hint: "热股 · 飙升", icon: Flame, component: HeatRadar },
  { id: "stock", group: "研究", label: "个股研究", hint: "行情 · 财务 · 结论", icon: LineChart, component: StockOverview },
  { id: "concept", group: "研究", label: "板块地图", hint: "概念 · 成分", icon: Network, component: IndexConstituents },
  { id: "watchlist", group: "研究", label: "自选监控", hint: "关注 · 异动", icon: Activity, component: WatchlistAnomalies },
  { id: "chat", group: "助手", label: "研究助手", hint: "带证据的问答", icon: Bot, component: Chat },
  { id: "data", group: "系统", label: "数据状态", hint: "接口 · 缓存", icon: DatabaseZap, component: DataStatus },
] as const;

function sessionState() {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: "Asia/Shanghai",
    weekday: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).formatToParts(new Date());
  const get = (type: string) => parts.find((part) => part.type === type)?.value || "";
  const weekday = get("weekday");
  const minutes = Number(get("hour")) * 60 + Number(get("minute"));
  const weekdayOk = weekday !== "Sat" && weekday !== "Sun";
  const morning = minutes >= 570 && minutes < 690;
  const afternoon = minutes >= 780 && minutes < 900;
  if (weekdayOk && (morning || afternoon)) return { label: "交易中", live: true };
  if (weekdayOk && minutes >= 690 && minutes < 780) return { label: "午间休市", live: false };
  return { label: "已收盘", live: false };
}

function cacheLabel(status: ReturnType<typeof useQuery<JsonMap>>, online: boolean) {
  const cache = status.data?.cache as JsonMap | undefined;
  if (!online || status.isLoading || !cache) return "检测中";
  if (cache.connected) return "Redis";
  return cache.local_memory ? "本地缓存" : "关闭";
}

export default function App() {
  const route = useHashRoute();
  const [mobileOpen, setMobileOpen] = useState(false);
  const session = sessionState();
  const health = useQuery({
    queryKey: ["health"],
    queryFn: () => api.get<JsonMap>("/health", 8_000),
    refetchInterval: 30_000,
    retry: 1,
  });
  const status = useQuery({
    queryKey: ["system-status"],
    queryFn: () => api.get<JsonMap>("/data-sources/status", 15_000),
    refetchInterval: 60_000,
    retry: 1,
    enabled: Boolean(health.data),
  });

  const active = pages.find((page) => page.id === route.page) || pages[0];
  const Page = active.component as ComponentType<{ param?: string; online?: boolean }>;

  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-workspace">
        跳到主内容
      </a>
      <aside className={mobileOpen ? "sidebar open" : "sidebar"} aria-label="主导航">
        <div className="brand">
          <a className="brand-link" href="#overview" aria-label="返回市场总览">
            <span className="brand-seal" aria-hidden="true">
              A
            </span>
            <span className="brand-copy">
              <strong>A-Research</strong>
              <small>A 股研究台</small>
            </span>
          </a>
          <button className="rail-close" type="button" aria-label="关闭导航" onClick={() => setMobileOpen(false)}>
            <X size={18} />
          </button>
        </div>

        <nav className="rail-nav">
          {pages.map((page, index) => {
            const Icon = page.icon;
            const showGroup = index === 0 || pages[index - 1].group !== page.group;
            return (
              <div className="nav-block" key={page.id}>
                {showGroup && <span className="nav-group">{page.group}</span>}
                <a
                  href={`#${page.id}`}
                  className={active.id === page.id ? "nav-link active" : "nav-link"}
                  aria-current={active.id === page.id ? "page" : undefined}
                  onClick={() => setMobileOpen(false)}
                >
                  <Icon size={16} aria-hidden="true" />
                  <span className="nav-text">
                    <b>{page.label}</b>
                    <small>{page.hint}</small>
                  </span>
                </a>
              </div>
            );
          })}
        </nav>

        <div className="rail-foot">
          <div className="rail-status">
            <span className={health.data ? "dot online" : "dot"} />
            <strong>{health.isLoading ? "检查服务…" : health.data ? "数据链路正常" : "后端离线"}</strong>
          </div>
          <dl>
            <div>
              <dt>缓存</dt>
              <dd>{cacheLabel(status, Boolean(health.data))}</dd>
            </div>
            <div>
              <dt>数据源</dt>
              <dd>{status.data?.fuyao?.api_key_configured ? "Fuyao" : "未配置"}</dd>
            </div>
            <div>
              <dt>工具</dt>
              <dd>{status.data?.agent?.tool_count ?? "—"}</dd>
            </div>
          </dl>
          <p className="rail-note">公开行情聚合，仅供研究，不构成投资建议。</p>
        </div>
      </aside>

      {mobileOpen && <button className="backdrop" type="button" aria-label="关闭导航" onClick={() => setMobileOpen(false)} />}

      <div className="workspace">
        <header className="topbar">
          <button className="rail-trigger" type="button" aria-label="打开导航" onClick={() => setMobileOpen(true)}>
            <Menu size={19} />
          </button>
          <div className="topbar-title">
            <span>{active.group}</span>
            <strong>{active.label}</strong>
          </div>
          <GlobalSearch />
          <div className="topbar-meta">
            <span className={session.live ? "session live" : "session"}>
              <i aria-hidden="true" />
              {session.label}
            </span>
            <span className="topbar-source">Fuyao / HiThink</span>
          </div>
        </header>
        <main id="main-workspace">
          <Suspense fallback={<Loading label="加载页面" />}>
            <Page param={route.param} online={Boolean(health.data)} />
          </Suspense>
        </main>
      </div>
    </div>
  );
}
