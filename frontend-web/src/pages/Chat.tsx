import { useEffect, useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Bot, ChevronDown, Send, Trash2, User } from "lucide-react";
import { api, type JsonMap } from "../api";
import { Badge, ErrorState, Loading, Panel } from "../components";
import { MarkdownAnswer } from "../MarkdownAnswer";

type Evidence = {
  tool: string;
  source: string;
  status: "ok" | "error" | "empty";
  as_of?: string | number | null;
  fetched_at?: string | null;
  key_fields?: Record<string, string | number>;
  result_ref?: string | null;
  error?: string | null;
};

type ToolAudit = { tools?: string[]; data_sources?: string[]; has_tool_evidence?: boolean; evidence?: Evidence[] };
type Message = { role: "user" | "assistant"; content: string; toolAudit?: ToolAudit };

const SUGGESTIONS = [
  "今天大盘怎么样？涨跌家数如何？",
  "分析 600519.SH 的趋势与财务质量",
  "机器人概念最近有哪些成分股？",
  "今天有哪些股票涨停？",
];

function AuditBlock({ audit }: { audit?: ToolAudit }) {
  if (!audit) return null;
  const evidence = audit.evidence || [];
  return (
    <details className="audit">
      <summary>
        <span className={audit.has_tool_evidence ? "audit-dot ok" : "audit-dot"} />
        数据依据
        <em>{audit.tools?.length ? audit.tools.join(" · ") : "未调用工具"}</em>
        <ChevronDown size={13} aria-hidden="true" />
      </summary>
      <div className="audit-body">
        <div className="audit-meta">
          <span>数据源 {audit.data_sources?.length ? audit.data_sources.join(" / ") : "无"}</span>
          <span>{audit.has_tool_evidence ? "已取得工具返回" : "本轮无有效工具返回"}</span>
        </div>
        {evidence.length ? (
          <ul>
            {evidence.map((item) => (
              <li key={`${item.tool}-${item.result_ref || item.tool}`} className={item.status}>
                <Badge tone={item.status === "ok" ? "up" : item.status === "empty" ? "neutral" : "warn"}>
                  {item.status === "ok" ? "证据" : item.status === "empty" ? "空结果" : "失败"}
                </Badge>
                <strong>{item.tool}</strong>
                <span>{item.source}</span>
                {item.as_of != null && <span>截至 {String(item.as_of)}</span>}
                {item.error && <span>{item.error}</span>}
              </li>
            ))}
          </ul>
        ) : (
          <p>这个回答没有工具证据，只能作为概念解释阅读。</p>
        )}
      </div>
    </details>
  );
}

export default function Chat() {
  const [messages, setMessages] = useState<Message[]>(() => JSON.parse(sessionStorage.getItem("market-chat") || "[]"));
  const [question, setQuestion] = useState("");
  const endRef = useRef<HTMLDivElement>(null);
  const mutation = useMutation({
    mutationFn: (text: string) => api.post<JsonMap>("/chat", { question: text }, 180_000),
    onSuccess: (data) =>
      setMessages((current) => [
        ...current,
        { role: "assistant", content: data.answer || data.error || "未返回内容", toolAudit: data.tool_audit },
      ]),
  });

  useEffect(() => {
    sessionStorage.setItem("market-chat", JSON.stringify(messages));
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages]);

  function submit(event: React.FormEvent) {
    event.preventDefault();
    const text = question.trim();
    if (!text || mutation.isPending) return;
    setMessages((current) => [...current, { role: "user", content: text }]);
    setQuestion("");
    mutation.mutate(text);
  }

  return (
    <div className="page chat-page">
      <header className="page-head">
        <div>
          <span className="eyebrow">AGENT / EVIDENCE</span>
          <h1>研究助手</h1>
          <p className="lede">涉及数据的问题先查工具再回答，每个回答都能展开依据。</p>
        </div>
        <button className="icon-button" type="button" aria-label="清空对话" title="清空对话" onClick={() => setMessages([])}>
          <Trash2 size={16} aria-hidden="true" />
        </button>
      </header>

      <Panel className="chat-panel" flush>
        <div className="messages">
          {messages.length === 0 && (
            <div className="welcome-state">
              <span className="welcome-icon">
                <Bot size={22} aria-hidden="true" />
              </span>
              <h2>从一个可验证的问题开始</h2>
              <p>助手会自主选择行情、财务、板块或热度工具，回答下方可展开数据来源与工具调用。</p>
              <div className="suggestions">
                {SUGGESTIONS.map((item) => (
                  <button key={item} type="button" onClick={() => setQuestion(item)}>
                    {item}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((message, index) => (
            <article className={`message ${message.role}`} key={index}>
              <div className="avatar" aria-hidden="true">
                {message.role === "user" ? <User size={14} /> : <Bot size={14} />}
              </div>
              <div className="message-body">
                {message.role === "assistant" ? (
                  <MarkdownAnswer content={message.content} />
                ) : (
                  <div className="message-content user-text">{message.content}</div>
                )}
                {message.role === "assistant" && <AuditBlock audit={message.toolAudit} />}
              </div>
            </article>
          ))}

          {mutation.isPending && (
            <article className="message assistant">
              <div className="avatar" aria-hidden="true">
                <Bot size={14} />
              </div>
              <Loading label="Agent 正在调用数据工具" rows={2} />
            </article>
          )}
          {mutation.error && <ErrorState error={mutation.error} />}
          <div ref={endRef} />
        </div>

        <form className="chat-input" onSubmit={submit}>
          <label className="sr-only" htmlFor="chat-question">问题</label>
          <textarea
            id="chat-question"
            name="question"
            autoComplete="off"
            rows={2}
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                submit(event);
              }
            }}
            placeholder="问一只股票、一个板块或今天的市场…（Enter 发送，Shift+Enter 换行）"
          />
          <button className="primary icon-button" aria-label="发送" title="发送" disabled={!question.trim() || mutation.isPending}>
            <Send size={17} aria-hidden="true" />
          </button>
        </form>
      </Panel>

      <footer className="page-foot">
        <span>模型只使用工具返回的数据</span>
        <span>投资判断不构成建议</span>
        <strong>回答可能耗时 10–60 秒</strong>
      </footer>
    </div>
  );
}
