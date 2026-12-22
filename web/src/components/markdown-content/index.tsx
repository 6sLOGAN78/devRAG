import ReactMarkdown, { type Components, type Options } from "react-markdown";
import remarkGfm from "remark-gfm";
import type { ReferenceChunk } from "@/services/chat-service";
import { CitationPill } from "./citation-pill";
import { CodeBlock } from "./code-block";
import { holdBackTail, remarkCitations } from "./citations";

type PluggableList = NonNullable<Options["remarkPlugins"]>;

interface Props {
  text: string;
  chunks: ReferenceChunk[] | null;
  streaming?: boolean;
  openIndex?: number | null;
  onOpenSource: (index: number, element: HTMLElement) => void;
}
function externalLink(href: string): boolean {
  if (!/^https?:\/\//i.test(href) && !/^mailto:[^\s]+/i.test(href)) return false;
  try { return ["http:", "https:", "mailto:"].includes(new URL(href).protocol); } catch { return false; }
}
function imageName(src: string): string {
  const name = src.split(/[?#]/)[0]?.split("/").pop() ?? "";
  try { return decodeURIComponent(name); } catch { return name; }
}
const HEADING = "mb-2 mt-2 text-base font-semibold";
/** Overrides that do not depend on the message; built once instead of on every streamed token. */
const STATIC_COMPONENTS: Components = {
  a({ href = "", children }) {
    return externalLink(href) ? <a href={href} target="_blank" rel="noopener noreferrer" className="text-foreground underline underline-offset-4">{children}</a> : <>{children}</>;
  },
  img({ alt, src }) { return <>{alt || imageName(src ?? "")}</>; },
  pre({ children }) { return <CodeBlock>{children}</CodeBlock>; },
  code({ children }) { return <code className="rounded bg-muted px-1 font-mono text-sm">{children}</code>; },
  table({ children }) { return <div className="my-2 overflow-x-auto"><table className="w-full border-collapse text-base">{children}</table></div>; },
  th({ children }) { return <th className="border-b px-3 py-2 text-left text-xs font-semibold">{children}</th>; },
  td({ children }) { return <td className="border-b px-3 py-2 align-top">{children}</td>; },
  h1({ children }) { return <h1 className={HEADING}>{children}</h1>; },
  h2({ children }) { return <h2 className={HEADING}>{children}</h2>; },
  h3({ children }) { return <h3 className={HEADING}>{children}</h3>; },
  h4({ children }) { return <h4 className={HEADING}>{children}</h4>; },
  h5({ children }) { return <h5 className={HEADING}>{children}</h5>; },
  h6({ children }) { return <h6 className={HEADING}>{children}</h6>; },
  p({ children }) { return <p className="mb-2 last:mb-0">{children}</p>; },
  ul({ children }) { return <ul className="mb-2 list-disc pl-6">{children}</ul>; },
  ol({ children }) { return <ol className="mb-2 list-decimal pl-6">{children}</ol>; },
  blockquote({ children }) { return <blockquote className="my-2 border-l-2 pl-4 text-muted-foreground">{children}</blockquote>; },
};
export function MessageMarkdown({ text, chunks, streaming = false, openIndex = null, onOpenSource }: Props) {
  const references = new Map((chunks ?? []).map((chunk) => [chunk.index, chunk]));
  const answer = holdBackTail(text, streaming).shown;
  const remarkPlugins: PluggableList = [remarkGfm, [remarkCitations, { known: new Set(references.keys()) }]];
  const components: Components = {
    ...STATIC_COMPONENTS,
    cite({ node }) {
      const chunk = references.get(Number(node?.properties?.dataCiteIndex));
      return chunk ? <CitationPill chunk={chunk} open={openIndex === chunk.index} onOpenSource={onOpenSource} /> : null;
    },
  };
  return <div className="min-w-0 break-words text-base leading-relaxed"><ReactMarkdown remarkPlugins={remarkPlugins} components={components}>{answer}</ReactMarkdown></div>;
}
