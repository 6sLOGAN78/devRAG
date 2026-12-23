/** A fresh instance prevents a previous match's lastIndex from leaking into another render. */
export const MARKER_PATTERN = /##(\d+)\$\$/g;
export const markerPattern = (): RegExp => new RegExp(MARKER_PATTERN.source, MARKER_PATTERN.flags);

/** The hast tag a citation node becomes; only `remarkCitations` emits it (raw HTML renders as text). */
export const CITATION_TAG = "cite";

export function holdBackTail(text: string, streaming: boolean): { shown: string; held: string } {
  if (!streaming) return { shown: text, held: "" };
  const match = /#{1,2}\d*\$?$/.exec(text);
  // A longer hash run is a Markdown heading rather than an incomplete citation.
  if (!match || text[match.index - 1] === "#") return { shown: text, held: "" };
  return { shown: text.slice(0, match.index), held: match[0] };
}

/*
 * Minimal mdast shapes. `@types/mdast` and `unist-util-visit` are only transitive dependencies, so the plugin
 * declares the few fields it touches and walks the tree by hand.
 */
interface MdNode {
  type: string;
  value?: string;
  url?: string;
  children?: MdNode[];
  data?: Record<string, unknown>;
}
/** The mdast node a known marker becomes. It renders as `<cite data-cite-index="N">`, mapped to `CitationPill`. */
export interface CitationNode extends MdNode {
  type: "citation";
  index: number;
}

const citationNode = (index: number): CitationNode => ({
  type: "citation", index, data: { hName: CITATION_TAG, hProperties: { dataCiteIndex: index }, hChildren: [] },
});
/** Nodes whose text is literal code. The parser, not a string scanner, decides what is code. */
const CODE = new Set(["code", "inlineCode"]);
/** Nodes that are rendered as their literal text: prose and, without rehype-raw, raw HTML. */
const LITERAL = new Set(["text", "html"]);
/** Interactive containers: a pill (a button) must not be nested inside an anchor. */
const LINKS = new Set(["link", "linkReference"]);

/** Blocks whose edge whitespace the parser already trimmed; removing a marker at an edge must not bring it back. */
const TRIMMED = new Set(["paragraph", "heading", "tableCell"]);

function trimEdges(nodes: MdNode[]): void {
  const first = nodes[0], last = nodes.at(-1);
  if (first?.type === "text") first.value = first.value?.trimStart();
  if (last?.type === "text") last.value = last.value?.trimEnd();
}

/** Split one literal node at its markers. Known markers become citations; unknown ones are dropped. */
function splitLiteral(node: MdNode, known: ReadonlySet<number>): MdNode[] | null {
  const value = node.value ?? "";
  const parts: MdNode[] = [];
  let last = 0, found = false;
  for (const match of value.matchAll(markerPattern())) {
    found = true;
    const start = match.index ?? 0;
    if (start > last) parts.push({ type: node.type, value: value.slice(last, start) });
    const index = Number(match[1]);
    if (known.has(index)) parts.push(citationNode(index));
    last = start + match[0].length;
  }
  if (!found) return null;
  if (last < value.length) parts.push({ type: node.type, value: value.slice(last) });
  return parts;
}

/**
 * Replace markers in `parent`'s descendants. Inside a link, citations are collected into `hoisted` so the caller
 * can place them right after the link instead of nesting a button in an anchor.
 */
function linkChildren(parent: MdNode, known: ReadonlySet<number>, hoisted: CitationNode[] | null): void {
  const children = parent.children;
  if (!children) return;
  const next: MdNode[] = [];
  for (const child of children) {
    if (CODE.has(child.type)) { next.push(child); continue; }
    if (LITERAL.has(child.type)) {
      const parts = splitLiteral(child, known);
      if (!parts) { next.push(child); continue; }
      for (const part of parts) {
        if (part.type === "citation" && hoisted) hoisted.push(part as CitationNode);
        else next.push(part);
      }
      continue;
    }
    if (LINKS.has(child.type)) {
      const collected: CitationNode[] = hoisted ?? [];
      // A GFM autolink literal swallows a marker typed right after the URL (`https://x##0$$`).
      if (typeof child.url === "string") child.url = child.url.replace(markerPattern(), "");
      linkChildren(child, known, collected);
      next.push(child);
      if (!hoisted) next.push(...collected);
      continue;
    }
    linkChildren(child, known, hoisted);
    next.push(child);
  }
  if (TRIMMED.has(parent.type)) trimEdges(next);
  parent.children = next;
}

export interface RemarkCitationsOptions {
  /** Zero-based reference indexes present in the answer's reference; other markers are removed. */
  known: ReadonlySet<number>;
}

/** Remark plugin: turn `##N$$` markers found in parsed prose into citation nodes, leaving code untouched. */
export function remarkCitations(options: RemarkCitationsOptions) {
  return (tree: MdNode): void => { linkChildren(tree, options.known, null); };
}
