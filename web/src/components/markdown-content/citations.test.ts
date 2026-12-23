import { describe, expect, it } from "vitest";
import { holdBackTail, markerPattern, remarkCitations } from "./citations";

interface Node { type: string; value?: string; url?: string; index?: number; children?: Node[] }
const text = (value: string): Node => ({ type: "text", value });
const paragraph = (...children: Node[]): Node => ({ type: "paragraph", children });
const root = (...children: Node[]): Node => ({ type: "root", children });
/** Run the plugin and reduce the tree to `type:value` tokens for compact assertions. */
function run(tree: Node, known: Iterable<number> = [0, 3]): string[] {
  remarkCitations({ known: new Set(known) })(tree);
  const out: string[] = [];
  const walk = (node: Node) => {
    if (node.type === "citation") out.push(`cite:${node.index}`);
    else if (node.value !== undefined) out.push(`${node.type}:${node.value}`);
    else if (node.type === "link") out.push(`link:${node.url}`);
    node.children?.forEach(walk);
  };
  walk(tree);
  return out;
}

describe("streaming citation tails", () => {
  it.each(["#", "##", "##1", "##1$"])("holds the incomplete tail %s", (tail) => expect(holdBackTail(`answer ${tail}`, true)).toEqual({ shown: "answer ", held: tail }));
  it.each(["###", "####", "##1$$", "answer"])("keeps complete text %s", (value) => expect(holdBackTail(value, true)).toEqual({ shown: value, held: "" }));
  it("does not hold final text", () => expect(holdBackTail("answer ##1$", false)).toEqual({ shown: "answer ##1$", held: "" }));
  it("reassembles a marker split across deltas", () => expect(run(root(paragraph(text(holdBackTail("answer ##1$" + "$", true).shown))), [1])).toEqual(["text:answer ", "cite:1"]));
});

describe("remarkCitations on the parsed tree", () => {
  it("links sparse reference indices without renumbering", () => expect(run(root(paragraph(text("one##0$$ four##3$$"))))).toEqual(["text:one", "cite:0", "text: four", "cite:3"]));
  it("deletes unknown indices", () => expect(run(root(paragraph(text("one##2$$"))))).toEqual(["text:one"]));
  it("keeps adjacent markers adjacent", () => expect(run(root(paragraph(text("##0$$##3$$"))))).toEqual(["cite:0", "cite:3"]));
  it("supports CJK text", () => expect(run(root(paragraph(text("答案##3$$。"))))).toEqual(["text:答案", "cite:3", "text:。"]));
  it("leaves inline code and code blocks untouched", () => {
    expect(run(root(paragraph({ type: "inlineCode", value: "##0$$" }), { type: "code", value: "##3$$" }))).toEqual(["inlineCode:##0$$", "code:##3$$"]);
  });
  it("links markers in nested prose such as emphasis and table cells", () => {
    const tree = root({ type: "table", children: [{ type: "tableRow", children: [{ type: "tableCell", children: [{ type: "emphasis", children: [text("cell##3$$")] }] }] }] });
    expect(run(tree)).toEqual(["text:cell", "cite:3"]);
  });
  it("splits raw HTML (rendered as text) at markers", () => expect(run(root({ type: "html", value: "<div>##0$$</div>" }))).toEqual(["html:<div>", "cite:0", "html:</div>"]));
  it("hoists a citation out of link text and strips a marker from an autolink URL", () => {
    const tree = root(paragraph({ type: "link", url: "https://example.test/b##3$$", children: [text("see ##0$$ here")] }, text(".")));
    expect(run(tree)).toEqual(["link:https://example.test/b", "text:see ", "text: here", "cite:0", "text:."]);
  });
  it("handles a long text in one pass", () => {
    expect(run(root(paragraph(text("passage ".repeat(1250) + "##0$$"))))).toEqual([`text:${"passage ".repeat(1250)}`, "cite:0"]);
  });
  it("returns a fresh shared marker regex", () => {
    const first = markerPattern(); first.exec("##0$$"); expect(markerPattern().exec("##3$$")?.[1]).toBe("3");
  });
});
