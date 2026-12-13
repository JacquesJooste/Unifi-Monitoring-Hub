import { Fragment, type ReactNode } from "react";

/** Minimal, safe Markdown for AI output: headings, lists, bold and inline code. No raw HTML. */
function inline(text: string): ReactNode[] {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((p, i) =>
    p.startsWith("**") && p.endsWith("**") ? <b key={i}>{p.slice(2, -2)}</b>
      : p.startsWith("`") && p.endsWith("`") ? <code key={i}>{p.slice(1, -1)}</code>
      : <Fragment key={i}>{p}</Fragment>,
  );
}

export function Markdown({ text }: { text: string | null | undefined }) {
  const out: ReactNode[] = [];
  let list: { type: "ul" | "ol"; items: ReactNode[]; start: number } | null = null;
  const flush = () => {
    if (list) {
      const L = list.type;
      // A numbered list interrupted by bullets carries on from the number written in the text.
      out.push(L === "ol" && list.start !== 1 ? <ol key={out.length} start={list.start}>{list.items}</ol> : <L key={out.length}>{list.items}</L>);
      list = null;
    }
  };
  for (const line of (text || "").split("\n")) {
    const ul = line.match(/^\s*[-*] (.*)/), ol = line.match(/^\s*(\d+)\. (.*)/), h = line.match(/^(#{1,3}) (.*)/);
    const want = ul ? "ul" : ol ? "ol" : null;
    if (list && want !== list.type) flush();
    if (want) {
      list = list || { type: want, items: [], start: ol ? Number(ol[1]) || 1 : 1 };
      list.items.push(<li key={list.items.length}>{inline(ul ? ul[1] : ol![2])}</li>);
    } else if (h) {
      const H = (`h${h[1].length + 1}`) as "h2" | "h3" | "h4";
      out.push(<H key={out.length}>{inline(h[2])}</H>);
    } else if (line.trim()) {
      out.push(<p key={out.length}>{inline(line)}</p>);
    }
  }
  flush();
  return <div className="md">{out}</div>;
}
