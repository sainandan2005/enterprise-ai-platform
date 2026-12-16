"use client";

import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Citation } from "@/lib/types";

/**
 * Assistant-answer renderer.
 *
 * The backend asks the model for `[Source N]` markers, but models and gateways
 * frequently emit the fullwidth `【Source N】` form, sometimes with a narrow
 * no-break space inside (the Python side matches the same variants). Both are
 * rewritten into `#citation-N` links here so they can render as superscript
 * chips instead of leaking through as literal text.
 *
 * GFM is on because answers regularly contain tables; without it the pipes are
 * printed verbatim. No typography plugin is installed, so the element styles
 * below are explicit rather than `prose` classes.
 */

const CITATION_RE = /[\[【][\s\u00a0\u202f]*source[\s\u00a0\u202f]*(\d+)[\s\u00a0\u202f]*[\]】]/gi;

function linkCitations(markdown: string): string {
  return markdown.replace(CITATION_RE, (_match, index: string) => `[${index}](#citation-${index})`);
}

function citationLabel(citations: Citation[] | undefined, index: number): string {
  const citation = citations?.[index - 1];
  const name = citation?.title ?? citation?.source;
  if (!name) return `Source ${index}`;
  const page = citation?.page != null ? `, p. ${citation.page}` : "";
  return `${name}${page}`;
}

export interface MarkdownProps {
  content: string;
  citations?: Citation[];
  className?: string;
}

export function Markdown({ content, citations, className = "" }: MarkdownProps) {
  const components: Components = {
    h1: ({ children }) => <h1 className="mt-4 mb-2 text-base font-semibold first:mt-0">{children}</h1>,
    h2: ({ children }) => <h2 className="mt-4 mb-2 text-sm font-semibold first:mt-0">{children}</h2>,
    h3: ({ children }) => <h3 className="mt-3 mb-1 text-sm font-semibold first:mt-0">{children}</h3>,
    h4: ({ children }) => <h4 className="mt-3 mb-1 text-sm font-semibold first:mt-0">{children}</h4>,
    p: ({ children }) => <p className="my-2 first:mt-0 last:mb-0">{children}</p>,
    ul: ({ children }) => <ul className="my-2 list-disc space-y-1 pl-5 first:mt-0 last:mb-0">{children}</ul>,
    ol: ({ children }) => <ol className="my-2 list-decimal space-y-1 pl-5 first:mt-0 last:mb-0">{children}</ol>,
    li: ({ children }) => <li className="pl-0.5 [&>p]:my-0">{children}</li>,
    strong: ({ children }) => <strong className="font-semibold text-ink">{children}</strong>,
    em: ({ children }) => <em className="italic">{children}</em>,
    del: ({ children }) => <del className="text-mute line-through">{children}</del>,
    hr: () => <hr className="my-4 border-hairline" />,
    blockquote: ({ children }) => (
      <blockquote className="my-2 border-l-2 border-hairline-strong pl-3 text-body">{children}</blockquote>
    ),
    code: ({ children, className: codeClassName }) => {
      const isBlock = /language-/.test(codeClassName ?? "");
      if (isBlock) return <code className={codeClassName}>{children}</code>;
      return (
        <code className="rounded-xs bg-canvas-soft-2 px-1 py-0.5 font-mono text-[12px] text-ink">
          {children}
        </code>
      );
    },
    pre: ({ children }) => (
      <pre className="my-3 overflow-x-auto rounded-sm bg-canvas-soft-2 p-3 font-mono text-[12px] leading-5">
        {children}
      </pre>
    ),
    table: ({ children }) => (
      <div className="my-3 overflow-x-auto rounded-sm border border-hairline">
        <table className="w-full border-collapse text-left text-[13px] leading-5">{children}</table>
      </div>
    ),
    thead: ({ children }) => <thead className="bg-canvas-soft-2">{children}</thead>,
    th: ({ children, style }) => (
      <th
        style={style}
        className="border-b border-hairline px-2.5 py-1.5 align-top font-medium text-ink"
      >
        {children}
      </th>
    ),
    td: ({ children, style }) => (
      <td style={style} className="border-b border-hairline px-2.5 py-1.5 align-top text-body">
        {children}
      </td>
    ),
    tr: ({ children }) => <tr className="last:[&>td]:border-b-0">{children}</tr>,
    a: ({ href, children }) => {
      const citation = /^#citation-(\d+)$/.exec(href ?? "");
      if (citation) {
        const index = Number(citation[1]);
        return (
          <sup>
            <span
              title={citationLabel(citations, index)}
              className="ml-0.5 inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-link-bg-soft px-1 align-super text-[10px] font-medium leading-none text-link-deep"
            >
              {children}
            </span>
          </sup>
        );
      }
      return (
        <a
          href={href}
          target="_blank"
          rel="noreferrer"
          className="text-link underline underline-offset-2 hover:text-link-deep"
        >
          {children}
        </a>
      );
    },
  };

  return (
    <div className={["text-sm leading-5 tracking-body-sm text-ink", className].join(" ").trim()}>
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {linkCitations(content)}
      </ReactMarkdown>
    </div>
  );
}

export default Markdown;
