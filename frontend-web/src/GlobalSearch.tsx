import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { CornerDownLeft, Search } from "lucide-react";
import { api, unwrapItems, type JsonMap } from "./api";
import { useDebounced } from "./components";
import { navigate } from "./router";

type SearchItem = {
  thscode: string;
  ticker?: string;
  name?: string;
  exchange?: string;
  asset_type?: string;
};

const TYPE_LABEL: Record<string, string> = {
  "a-share": "股票",
  "a-share-index": "指数 / 板块",
};

export function GlobalSearch() {
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [highlight, setHighlight] = useState(0);
  const wrapRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const debounced = useDebounced(text.trim(), 220);
  const query = useQuery({
    queryKey: ["global-search", debounced],
    enabled: debounced.length > 0,
    queryFn: () =>
      api.post<JsonMap>(
        "/market/tickers/search",
        { keyword: debounced, asset_type: "a-share,a-share-index", limit: 8 },
        20_000,
      ),
    staleTime: 60_000,
  });
  const items = (unwrapItems(query.data) as SearchItem[]).slice(0, 8);

  useEffect(() => {
    setHighlight(0);
    setOpen(Boolean(debounced));
  }, [debounced]);

  useEffect(() => {
    const onClick = (event: MouseEvent) => {
      if (!wrapRef.current?.contains(event.target as Node)) setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      const tag = (event.target as HTMLElement)?.tagName;
      if (event.key === "/" && tag !== "INPUT" && tag !== "TEXTAREA") {
        event.preventDefault();
        inputRef.current?.focus();
        setOpen(Boolean(text));
      }
    };
    document.addEventListener("mousedown", onClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onClick);
      document.removeEventListener("keydown", onKey);
    };
  }, [text]);

  function choose(item: SearchItem) {
    if (item.asset_type === "a-share-index") {
      navigate("concept", item.name || item.thscode);
    } else {
      navigate("stock", item.thscode);
    }
    setText("");
    setOpen(false);
  }

  return (
    <div className="global-search" ref={wrapRef}>
      <Search size={15} aria-hidden="true" />
      <input
        ref={inputRef}
        value={text}
        name="global_search"
        autoComplete="off"
        aria-label="搜索股票、指数或板块"
        placeholder="搜索股票 / 指数 / 代码"
        onChange={(event) => setText(event.target.value)}
        onFocus={() => setOpen(Boolean(text))}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            setOpen(false);
            setText("");
          }
          if (event.key === "ArrowDown") {
            event.preventDefault();
            setHighlight((current) => Math.min(items.length - 1, current + 1));
          }
          if (event.key === "ArrowUp") {
            event.preventDefault();
            setHighlight((current) => Math.max(0, current - 1));
          }
          if (event.key === "Enter") {
            event.preventDefault();
            if (items[highlight]) choose(items[highlight]);
          }
        }}
      />
      <kbd>/</kbd>
      {open && (
        <div className="search-pop" role="listbox" aria-label="搜索结果">
          {query.isLoading && <div className="search-hint">正在检索标的…</div>}
          {!query.isLoading && !items.length && <div className="search-hint">未找到匹配的 A 股或指数</div>}
          {items.map((item, index) => (
            <button
              key={item.thscode}
              type="button"
              role="option"
              aria-selected={index === highlight}
              className={index === highlight ? "search-item active" : "search-item"}
              onMouseEnter={() => setHighlight(index)}
              onMouseDown={(event) => event.preventDefault()}
              onClick={() => choose(item)}
            >
              <span className="search-item-main">
                <strong>{item.name || item.thscode}</strong>
                <small>{item.thscode}</small>
              </span>
              <span className="search-item-type">{TYPE_LABEL[item.asset_type || ""] || item.asset_type || "标的"}</span>
            </button>
          ))}
          <div className="search-foot">
            <span>
              <CornerDownLeft size={12} aria-hidden="true" /> 打开
            </span>
            <span>↑↓ 选择</span>
            <span>Esc 关闭</span>
          </div>
        </div>
      )}
    </div>
  );
}
