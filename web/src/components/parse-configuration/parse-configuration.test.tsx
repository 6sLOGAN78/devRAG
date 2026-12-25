import { zodResolver } from "@hookform/resolvers/zod";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useForm } from "react-hook-form";
import { describe, expect, it, vi } from "vitest";
import { Form } from "@/components/ui/form";
import { ParseConfiguration } from ".";
import { fromEscaped, toEscaped } from "./delimiters";
import { chunkFormSchema, type ChunkFormInput } from "./schema";

vi.mock("@/hooks/use-llm-request", () => ({ useModelsRequest: () => ({ data: [] }) }));

const VALID = { method: "m", chunkSize: "512", delimiters: "\\n", overlap: "0" };

function parse(over: Partial<Record<keyof ChunkFormInput, unknown>>) {
  return chunkFormSchema.safeParse({ ...VALID, ...over });
}

function messageOf(over: Partial<Record<keyof ChunkFormInput, unknown>>, path: string): string | undefined {
  const result = parse(over);
  if (result.success) return undefined;
  return result.error.issues.find((issue) => issue.path[0] === path)?.message;
}

describe("delimiter conversion", () => {
  it("shows a line break as \\n and takes it back", () => {
    expect(toEscaped("\n!?")).toBe("\\n!?");
    expect(fromEscaped("\\n!?")).toBe("\n!?");
  });

  it("converts \\t to a tab and \\\\ to one backslash", () => {
    expect(fromEscaped("\\t")).toBe("\t");
    expect(fromEscaped("\\\\")).toBe("\\");
    expect(toEscaped("\t")).toBe("\\t");
    expect(toEscaped("\\")).toBe("\\\\");
  });

  it("keeps a lone trailing backslash and an unknown escape as typed", () => {
    expect(fromEscaped("a\\")).toBe("a\\");
    expect(fromEscaped("\\x")).toBe("\\x");
  });

  it("round-trips 200 random strings of the allowed characters", () => {
    const alphabet = ["\n", "\t", "\\", "n", "t", "!", "?", ";", "。", " ", "a"];
    let seed = 12345;
    const next = () => {
      seed = (seed * 1103515245 + 12345) % 2147483648;
      return seed;
    };
    for (let run = 0; run < 200; run += 1) {
      const length = next() % 12;
      let text = "";
      for (let index = 0; index < length; index += 1) text += alphabet[next() % alphabet.length];
      expect(fromEscaped(toEscaped(text))).toBe(text);
    }
  });
});

describe("parse configuration schema", () => {
  it("accepts the defaults and coerces strings to numbers", () => {
    const result = parse({});
    expect(result.success).toBe(true);
    if (result.success) expect(result.data).toMatchObject({ chunkSize: 512, delimiters: "\n", overlap: 0 });
  });

  it("accepts numbers as well as strings", () => {
    expect(parse({ chunkSize: 1, overlap: 50 }).success).toBe(true);
    expect(parse({ chunkSize: "8192" }).success).toBe(true);
  });

  it.each(["0", "8193", "1.5", "", "abc"])("refuses chunk size %j with sizeRange", (value) => {
    expect(messageOf({ chunkSize: value }, "chunkSize")).toBe("errors.chunking.sizeRange");
  });

  it("refuses an empty delimiter and one over 64 characters after conversion", () => {
    expect(messageOf({ delimiters: "" }, "delimiters")).toBe("errors.chunking.delimitersRequired");
    expect(messageOf({ delimiters: "a".repeat(65) }, "delimiters")).toBe("errors.chunking.delimitersMax");
    expect(parse({ delimiters: "a".repeat(64) }).success).toBe(true);
    // 33 escaped line breaks are 66 typed characters but 33 real ones.
    expect(parse({ delimiters: "\\n".repeat(33) }).success).toBe(true);
    expect(messageOf({ delimiters: "\\n".repeat(65) }, "delimiters")).toBe("errors.chunking.delimitersMax");
  });

  it.each(["-1", "51", "2.5", ""])("refuses overlap %j with overlapRange", (value) => {
    expect(messageOf({ overlap: value }, "overlap")).toBe("errors.chunking.overlapRange");
  });
});

const ocrModel = (name: string, provider: string) => ({ id: `${name}@${provider}`, name, provider, type: "ocr", dimension: null, maxTokens: 8192, instance: "default", usedTokens: 0 });

function Probe({ initial = VALID, availableBackends = [], ocrModels = [], officeFigures = false }: { initial?: ChunkFormInput; availableBackends?: Parameters<typeof ParseConfiguration>[0]["availableBackends"]; ocrModels?: ReturnType<typeof ocrModel>[]; officeFigures?: boolean }) {
  const form = useForm<ChunkFormInput>({ resolver: zodResolver(chunkFormSchema, undefined, { raw: true }), defaultValues: initial });
  return (
    <Form {...form}>
      <form>
        <ParseConfiguration control={form.control} availableBackends={availableBackends} ocrModels={ocrModels} officeFigures={officeFigures} />
      </form>
    </Form>
  );
}

describe("ParseConfiguration", () => {
  it("offers an optional caption model for Office documents", () => {
    render(<Probe officeFigures />);
    expect(screen.getByTestId("field-office-image-model")).toHaveValue("");
    expect(screen.getByText(/Leave it unset to extract images without generating captions/)).toBeInTheDocument();
  });
  it("offers one-based PDF page selection and validates ranges", async () => {
    render(<Probe />);
    expect(screen.getByLabelText("PDF pages")).toBeInTheDocument();
    const result = parse({ pageRanges: "2-4, 13-30" });
    expect(result.success && result.data.pageRanges).toEqual([[2, 4], [13, 30]]);
    expect(parse({ pageRanges: "0-3" }).success).toBe(false);
    expect(parse({ pageRanges: "9-3" }).success).toBe(false);
    expect(parse({ pageRanges: "" }).success).toBe(true);
  });
  it("offers a working layout checkbox with a persisted boolean value", async () => {
    render(<Probe />);
    const input = screen.getByRole("checkbox", { name: "Use layout analysis" });
    expect(input).toBeChecked();
    await userEvent.click(input);
    expect(input).not.toBeChecked();
    const result = parse({ layoutRecognize: false });
    expect(result.success && result.data.layoutRecognize).toBe(false);
  });
  it("offers only configured external parsers and stores the selected name", async () => {
    render(<Probe availableBackends={["docling"]} />);
    const selector = screen.getByRole("combobox", { name: "PDF parser" });
    expect(screen.getByRole("option", { name: "Docling" })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "MinerU" })).toBeNull();
    await userEvent.selectOptions(selector, "docling");
    expect(selector).toHaveValue("docling");
  });
  it("shows a saved parser when its operator service is missing", () => {
    render(<Probe initial={{ ...VALID, layoutRecognize: "mineru" }} />);
    expect(screen.getByRole("status")).toHaveTextContent("MinerU isn't available in this workspace");
    expect(screen.getByRole("option", { name: "MinerU" })).toBeDisabled();
  });
  it("preserves an unavailable selection until a configured parser is chosen", async () => {
    render(<Probe initial={{ ...VALID, layoutRecognize: "mineru" }} availableBackends={["docling"]} />);
    const selector = screen.getByRole("combobox", { name: "PDF parser" });
    expect(selector).toHaveValue("mineru");
    expect(screen.getByRole("option", { name: "MinerU" })).toBeDisabled();
    expect(screen.getByRole("status")).toHaveTextContent("MinerU isn't available in this workspace");
    await userEvent.selectOptions(selector, screen.getByRole("option", { name: "Docling" }));
    expect(selector).toHaveValue("docling");
    expect(screen.queryByRole("status")).toBeNull();
  });
  it("offers separate OpenDataLoader and Figure choices and shows the vision model only for Figure", async () => {
    render(<Probe availableBackends={["opendataloader", "figure"]} />);
    const selector = screen.getByRole("combobox", { name: "PDF parser" });
    await userEvent.selectOptions(selector, "opendataloader");
    expect(selector).toHaveValue("opendataloader");
    expect(screen.queryByTestId("field-image-model")).toBeNull();
    await userEvent.selectOptions(selector, "figure");
    expect(selector).toHaveValue("figure");
    expect(screen.getByTestId("field-image-model")).toBeInTheDocument();
  });
  it("offers Mistral as the only OCR service, and only while a Mistral model is configured", async () => {
    const { unmount } = render(<Probe availableBackends={["docling"]} />);
    expect(screen.queryByRole("option", { name: "Mistral OCR (your OCR model)" })).toBeNull();
    unmount();
    render(<Probe ocrModels={[ocrModel("mistral-ocr-2505", "Mistral")]} />);
    const selector = screen.getByRole("combobox", { name: "PDF parser" });
    expect(screen.getByRole("option", { name: "Mistral OCR (your OCR model)" })).toBeInTheDocument();
    expect(screen.getAllByRole("option").map((option) => option.getAttribute("value"))).toEqual(["deepdoc", "mistral"]);
    expect(screen.queryByTestId("field-ocr-model")).toBeNull();
    await userEvent.selectOptions(selector, "mistral");
    expect(selector).toHaveValue("mistral");
    expect(screen.getByTestId("field-ocr-model")).toBeInTheDocument();
  });
  it("lists only OCR models of the selected provider and stores the choice", async () => {
    render(<Probe initial={{ ...VALID, layoutRecognize: "mistral" }} ocrModels={[ocrModel("other-ocr", "OtherOCR"), ocrModel("mistral-ocr-2505", "Mistral")]} />);
    const picker = screen.getByTestId("field-ocr-model");
    expect(screen.getByRole("option", { name: "mistral-ocr-2505" })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "other-ocr" })).toBeNull();
    await userEvent.selectOptions(picker, "mistral-ocr-2505@Mistral");
    expect(picker).toHaveValue("mistral-ocr-2505@Mistral");
    const result = parse({ layoutRecognize: "mistral", ocrModel: "mistral-ocr-2505@Mistral" });
    expect(result.success && result.data.ocrModel).toBe("mistral-ocr-2505@Mistral");
    expect(parse({ ocrModel: "x".repeat(129) }).success).toBe(false);
  });
  it("shows the missing-model refusal for a saved OCR choice with no model of that provider", () => {
    render(<Probe initial={{ ...VALID, layoutRecognize: "mistral" }} ocrModels={[ocrModel("other-ocr", "OtherOCR")]} />);
    expect(screen.getByTestId("ocr-model-missing")).toHaveTextContent("Choose an OCR model in workspace settings.");
    expect(screen.queryByRole("option", { name: "other-ocr" })).toBeNull();
  });
  it("renders the three fields with labels, helpers and a Mono delimiter input", () => {
    render(<Probe />);
    expect(screen.getByLabelText("Chunk size (tokens)")).toHaveValue(512);
    expect(screen.getByText("The largest size of one chunk. The default is 512.")).toBeInTheDocument();
    const delimiters = screen.getByLabelText("Delimiters");
    expect(delimiters).toHaveValue("\\n");
    expect(delimiters).toHaveClass("font-mono");
    expect(screen.getByText("A chunk ends early at any of these characters. Write \\n for a line break.")).toBeInTheDocument();
    expect(screen.getByLabelText("Overlap (%)")).toHaveValue(0);
    expect(screen.getByTestId("field-chunk-size")).toHaveAttribute("inputmode", "numeric");
  });

  it("offers bounded keyword and question counts with off defaults", () => {
    render(<Probe />);
    expect(screen.getByTestId("field-auto-keywords")).toHaveValue(0);
    expect(screen.getByTestId("field-auto-keywords")).toHaveAttribute("max", "32");
    expect(screen.getByTestId("field-auto-questions")).toHaveValue(0);
    expect(screen.getByTestId("field-auto-questions")).toHaveAttribute("max", "16");
    expect(screen.queryByTestId("parse-config-unavailable")).toBeNull();
  });

  it("shows a range message under the field after an invalid entry", async () => {
    const user = userEvent.setup();
    function Submitting() {
      const form = useForm<ChunkFormInput>({ resolver: zodResolver(chunkFormSchema, undefined, { raw: true }), defaultValues: VALID });
      return (
        <Form {...form}>
          <form noValidate onSubmit={form.handleSubmit(() => {})}>
            <ParseConfiguration control={form.control} />
            <button type="submit">go</button>
          </form>
        </Form>
      );
    }
    render(<Submitting />);
    await user.clear(screen.getByTestId("field-chunk-size"));
    await user.type(screen.getByTestId("field-chunk-size"), "9000");
    await user.click(screen.getByRole("button", { name: "go" }));
    expect(await screen.findByText("Enter a whole number from 1 to 8192.")).toBeInTheDocument();
  });
});
