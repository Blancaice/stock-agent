import { useState } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkBreaks from "remark-breaks";
import remarkGfm from "remark-gfm";
import { Check, Copy } from "lucide-react";

const components: Components = {
  a: ({ node, ...props }) => {
    const external = typeof props.href === "string" && /^https?:\/\//.test(props.href);
    return <a {...props} target={external ? "_blank" : undefined} rel={external ? "noreferrer noopener" : undefined} />;
  },
  table: ({ node, ...props }) => (
    <div className="md-table-wrap">
      <table {...props} />
    </div>
  ),
};

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      // Clipboard API needs a secure context; fall back for LAN/HTTP previews.
      const area = document.createElement("textarea");
      area.value = text;
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      const ok = document.execCommand("copy");
      document.body.removeChild(area);
      setCopied(ok);
      if (ok) window.setTimeout(() => setCopied(false), 1600);
    }
  }

  return (
    <button type="button" className="copy-button" onClick={copy} aria-label={copied ? "已复制回答" : "复制回答"} title={copied ? "已复制" : "复制回答"}>
      {copied ? <Check size={13} aria-hidden="true" /> : <Copy size={13} aria-hidden="true" />}
      <span>{copied ? "已复制" : "复制"}</span>
    </button>
  );
}

export function MarkdownAnswer({ content }: { content: string }) {
  return (
    <div className="answer">
      <div className="answer-head">
        <span>研究助手</span>
        <CopyButton text={content} />
      </div>
      <div className="md-body">
        <ReactMarkdown remarkPlugins={[remarkGfm, remarkBreaks]} components={components}>
          {content}
        </ReactMarkdown>
      </div>
    </div>
  );
}
