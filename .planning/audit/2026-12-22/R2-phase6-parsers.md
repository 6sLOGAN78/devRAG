---
phase: 06-deep-parsing-and-chunking-breadth
reviewed: 2026-12-22T00:00:00Z
depth: deep
scope: "git diff 72a7c54 HEAD -- rag deepdoc; git diff -- rag (uncommitted figure.py, pipeline.py); git show 72a7c54 -- rag/parsers deepdoc"
files_reviewed: 38
files_reviewed_list:
  - rag/parsers/xlsx.py
  - rag/parsers/epub.py
  - rag/parsers/epub_archive.py
  - rag/parsers/ooxml_images.py
  - rag/parsers/docx.py
  - rag/parsers/pptx.py
  - rag/parsers/email.py
  - rag/parsers/email_types.py
  - rag/parsers/html.py
  - rag/parsers/markdown.py
  - rag/parsers/json.py
  - rag/parsers/csv.py
  - rag/parsers/image.py
  - rag/parsers/audio.py
  - rag/parsers/audio_segments.py
  - rag/parsers/records.py
  - rag/parsers/tables.py
  - rag/parsers/tabletext.py
  - rag/parsers/assets.py
  - rag/parsers/pdf.py
  - rag/parsers/deepdoc_client.py
  - rag/parsers/backend_registry.py
  - rag/parsers/backends/cloud.py
  - rag/parsers/backends/docling.py
  - rag/parsers/backends/mineru.py
  - rag/parsers/backends/opendataloader.py
  - rag/parsers/backends/somark.py
  - rag/parsers/backends/tcadp.py
  - rag/parsers/backends/mistral.py
  - rag/parsers/backends/paddleocr.py
  - rag/parsers/backends/figure.py
  - rag/llm/ocr_model.py
  - rag/llm/vision_model.py
  - rag/chunking/{naive,manual,book,paper,laws,qa,table,email}.py
  - rag/nlp/{tokenizer,token_offsets,chinese}.py
  - rag/svr/{pipeline,chunk_doc,embedding,enrichment}.py
  - deepdoc/{server,pdf_service,pdf,images,asr,geometry,native_runtime}.py
findings:
  critical: 5
  warning: 9
  info: 5
  total: 19
status: issues_found
---

# Phase 6 (parsing and chunking): adversarial code review (R2)

**Reviewed:** 2026-12-22
**Depth:** deep. I traced calls from `rag/svr/pipeline.py` through the parsers, the DeepDoc client and server, the backend adapters and the chunkers.
**Mode:** read-only. No source was edited and nothing was committed. I reproduced the findings marked **[reproduced]** with throwaway scripts in the session scratchpad. They imported project code but changed nothing in the repo.
**Context note:** the brief points to `06-CONTEXT.md`, but the phase directory has no such file. I used `06-CONTRACTS.md`, `06-RESEARCH.md` and the `06-*-PLAN.md` files instead.

## Summary

The defensive engineering is above average:
- Archive and XML guards: the DTD/ENTITY byte scan, ratio caps, symlink and encryption refusal, and member-path validation.
- No redirects and `trust_env=False` on every outbound client.
- Provider-supplied follow-up URLs are rebuilt locally (MinerU, PaddleOCR) or checked by the SSRF guard (TCADP, PaddleOCR result links).
- Strict wire validation of DeepDoc responses.
- The httpx and httpcore loggers are quieted in both the worker and DeepDoc.
- I found no stubs, TODOs or mocked stages on production paths.

The defects sit where those guards stop:
- **Memory:** two decompression-free memory DoS paths. One is an openpyxl merged-cell expansion, the other an lxml tree built before the node cap is checked.
- **Cost:** a quadratic paid-OCR amplification.
- **Silent data loss:** in HTML/email text extraction and in the General chunker.
- **Wrong rejections:** common, valid inputs are rejected or fail the task, either through over-tight caps or through whole-document fail-closed rules that apply per 12-page task.

## Critical Issues

### CR-01: XLSX "table" method: a 5 KB workbook exhausts worker memory through a merged-cell range [reproduced]

**File:** `rag/parsers/xlsx.py:104-128` (`_extract_tables`)
**Severity:** BLOCKER (untrusted-input DoS). **Confidence:** high.

**Issue:**
1. The probe pass (lines 107-116) counts only the cells that exist.
2. It then calls `openpyxl.load_workbook(..., read_only=False)` (line 117).
3. In openpyxl 3.1.5, `WorksheetReader.bind_merged_cells` calls `ws._clean_merge_range`, which creates one `MergedCell` object for every cell in every `<mergeCell ref=...>`.
4. Merge ranges are never counted or bounded before the load.
5. The later `total += rows * columns` check (line 125) runs only after the load has finished, which is too late.

**Failure scenario:** a member chooses the Table chunk method and uploads a 4.9 KB XLSX with 2x2 data plus `<mergeCell ref="C3:Z400000"/>`. Under `ulimit -v 2GB` the parse raised `MemoryError` after 22 s. Without a ulimit, the worker allocates about 9.6 M Python objects or more per such range, and a bigger range such as `A1:XFD1048576` is about 1.7e10. That gets the worker OOM-killed. The task is retried, so the failure repeats and other tenants' ingestion stalls.

**Fix:** bound merges before any non-read-only load. Parse `xl/worksheets/*.xml` `mergeCell@ref` with the existing guarded lxml path, or read `ws.merged_cells` from a `read_only=True` pass. Reject when the sum of merge areas exceeds `max_cells`. Alternatively, rebuild spans yourself from the read-only stream and never call `read_only=False`.
```python
from openpyxl.utils.cell import range_boundaries
area = 0
for ref in merge_refs:            # from a bounded XML read of the sheet part
    c0, r0, c1, r1 = range_boundaries(ref)
    area += (c1 - c0 + 1) * (r1 - r0 + 1)
    if area > max_cells:
        raise FileTooLarge()
```

### CR-02: EPUB XML guard builds the entire lxml tree before enforcing `MAX_NODES` [reproduced]

**File:** `rag/parsers/epub_archive.py:40-54`, called for every `.xml/.opf/.ncx/.xhtml` member at line 76
**Severity:** BLOCKER (untrusted-input DoS). **Confidence:** high.

**Issue:** `etree.fromstring(data, parser)` (line 43) materialises the whole tree. The depth and node-count walk runs only afterwards. Members can be up to 100 MiB each and 200 MiB in total. `check_archive` parses every XML-named member, including members the spine never references, before any `max_text_bytes` budget applies.

**Failure scenario:** `xml(b"<r>" + b"<a/>"*20_000_000 + b"</r>")`, which is 80 MB of markup, raised `MemoryError` under a 3 GB address-space limit before reaching the node check. With some per-element entropy, the member compresses at or below the 200:1 ratio cap, so a sub-megabyte EPUB can crash the worker.

**Fix:** count nodes during the parse. Use `etree.iterparse(io.BytesIO(data), events=("start","end"), resolve_entities=False, load_dtd=False, no_network=True, huge_tree=False)`, count `start` events and track depth, and raise `ArchiveLimitsExceeded` as soon as `nodes > MAX_NODES`. Alternatively, use a `XMLPullParser` fed in 1 MiB windows. Also cap the bytes per XML member at something like 8 MiB before parsing.

### CR-03: PaddleOCR OCRs, and bills, the whole PDF once for every 12-page task

**File:** `rag/parsers/backends/paddleocr.py:166-169` (submit carries no page selection) and `:122` (`len(results) != len(page_sizes)` requires every page). Interacts with `api/db/services/ingestion_service.py:196` (`split_pages(total, task_page_size=12)`) and `rag/parsers/pdf.py:39`.
**Severity:** BLOCKER (paid-spend amplification and timeouts). **Confidence:** high.

**Issue:**
1. For `layout_recognize="paddleocr"` with the General method, ingestion splits a PDF into ceil(N/12) tasks.
2. Each task calls `_parse_with_ocr`, which uploads the full PDF.
3. The PaddleOCR driver submits it with no page range, and `normalize` refuses any result that does not cover every page.
4. So every task pays for N pages, and `OcrResult.pages = len(results)` records N pages of usage.
5. The Mistral driver passes `pages`, so it is not affected.

**Failure scenario:** a 240-page scanned PDF creates 20 tasks, each OCRing 240 pages: 4,800 billed pages instead of 240. Each job must also finish inside the 120 s `DEADLINE_SECONDS`, so large documents time out on every task.

**Fix:** either treat `paddleocr` like the cloud backends, with one full-range task (add it to the `cloud_pdf` branch in `_page_ranges`), or send only the selected pages. One option is to split the PDF in DeepDoc and submit just those pages, then remap page numbers. Count usage as `len(selected)`.

### CR-04: HTML text extraction silently drops text outside block tags; email and EPUB now depend on it [reproduced]

**File:** `rag/parsers/html.py:57-71` (`parse_markup`), now also used by `rag/parsers/email.py:146` and `rag/parsers/epub.py:139`
**Severity:** BLOCKER (silent content loss, which defeats the core cited-answer value). **Confidence:** high.

**Issue:** only text inside `h1-h6, p, li, pre, blockquote, tr` is kept. The whole-document fallback runs only when *no* block tag exists. Text in `<div>`, `<span>`, `<td>` outside `<tr>`, or bare body text is discarded as soon as a single `<p>` or `<li>` appears anywhere. A `li` or `blockquote` that contains a nested `p` is skipped entirely, so its own lead text is lost.

**Failure scenario:** a typical Gmail HTML body `<div>Hi Bob, the invoice total is 4200 EUR.</div><div>Items:</div><ul><li>apples</li></ul>` yields `['apples']`; the invoice total is never indexed. `<ul><li>Lead text <p>inner para</p></li></ul>` yields `['inner para']`. Plain-text alternatives win in email, which narrows the blast radius, but HTML-only mail, HTML files and EPUB chapters that use `<div>` all lose text with no report note.

**Fix:** walk the tree and emit text for every block-level container, including `div`, `section`, `article`, `td`, `dd`, `dt`, `figcaption`, `body` and `main`. Emit each direct text run, then recurse into child blocks, so nested content is neither duplicated nor dropped. At minimum, collect leftover strings not covered by an emitted block. Add the two examples above as regression tests.

### CR-05: The "figure" layout fails every page-range task that contains no figure

**File:** `rag/parsers/backends/figure.py:47-48` (`if not captions: raise NoReadableText()`), called from `rag/svr/pipeline.py:150-159`
**Severity:** BLOCKER (incorrect task failure). **Confidence:** high.

**Issue:** `06-CONTRACTS.md:64` defines `figure` as a layout backend, so the text should still be parsed. With the General method, PDFs are split into 12-page tasks (`ingestion_service._page_ranges`), and `caption_figures` runs once per task. Any task range with zero Figure assets raises `NoReadableText`, even when the pages are full of text.

**Failure scenario:** a 40-page report with charts only on pages 3 and 30 creates 4 tasks. Tasks 2 and 3 fail with `no_readable_text`, so the document ends partially failed and pages 13-36 are never indexed.

**Fix:** remove the "no captions means failure" rule, or apply it only when the task produced no text at all. Return the blocks unchanged when there are no figures.

## Warnings

### WR-01: The General chunker drops image-only blocks, so PDF figures and DOCX image paragraphs are orphaned [reproduced]

**File:** `rag/chunking/naive.py:88-92`
**Confidence:** high.

**Issue:**
1. Blocks with empty text, such as DeepDoc `page_assets` and `_region_assets` figures, or image-only DOCX paragraphs when no `office_image_model` is set, give `split_units("")` units with no content.
2. Those units hit `continue` before `add_meta`, so `image_ids` and boxes are lost.
3. The pipeline still persists the assets (`pipeline.py:180-183`), so they land in MinIO and `document_asset` with no chunk referencing them.
4. A three-block test (text, image-only `image_ids=("img123",)`, text) gave one chunk with `image_ids=()`.

`one.py`, `manual.py` and the other chunkers keep image ids.

**Fix:** in `naive.chunk`, when `block.image_ids` is non-empty and the text is empty, call `cur.add_meta(block)` and set `cur.fresh = True` without adding text.

### WR-02: Manual, Book and Paper give every split piece the positions, tables, images and lines of the whole section

**File:** `rag/chunking/manual.py:48-58` (positions computed once, reused for every `part`); `rag/chunking/book.py:46-57`; `rag/chunking/paper.py:74-86`
**Confidence:** high.

**Issue:** when a section exceeds `chunk_token_num`, `split_at_tokens` produces N pieces, but each `Chunk` gets the union of all boxes, page sizes, tables, image ids and source lines in the section. Manual also adds the ancestors' boxes. Citation highlights and `page_num_int` for every piece then cover the entire section, sometimes several pages, so the inspector cannot show where a cited sentence actually is. The `position_int` rows also grow without bound.

**Fix:** split by block before splitting by tokens, and attach only the metadata of the blocks a piece came from. Track each block's character span in `body` and intersect it with each piece.

### WR-03: Q&A text pairs carry the whole document's geometry and lines on every pair

**File:** `rag/chunking/qa.py:76`
**Confidence:** high.

**Issue:** `pairs = [(text, question, blocks) for ...]` passes *all* blocks as the source of each pair. Every Q&A chunk's `source_lines`, positions, tables and images then describe the whole file, so the citation for pair 37 points to lines 1 to N.

**Fix:** have `_text_pairs` yield the line span it consumed. Use the line offsets inside the joined text, mapped back through each block's `line_range`. Set `source_lines` to that span only.

### WR-04: The Table method rejects ordinary spreadsheets as "damaged" because of the 64 KiB per-table text cap [reproduced]

**File:** `rag/parsers/tables.py:41` (`MAX_TABLE_TEXT = 65536`) together with `rag/parsers/xlsx.py:136-160`; the `ValueError` is mapped to `FileDamaged` by `_DAMAGE`
**Confidence:** high.

**Issue:** `_extract_tables` makes windows of up to `min(256, 4096 // columns)` rows. With 8 columns that is 255 rows. If the average cell exceeds about 32 characters, `Table.__post_init__` raises `ValueError`, which surfaces as `file_damaged`. Any single cell over 4,096 characters does the same, in XLSX and in PPTX tables (`pptx.py:32-34`).

**Failure scenario:** an 8-column, 300-row sheet of about 45-character notes returned `FileDamaged: the file is damaged or unreadable`.

**Fix:** size each window by text bytes as well as by cell count, flushing when the accumulated text would exceed the cap. Map genuine over-limit cells to `FileTooLarge` (or truncate with a report note), never to `FileDamaged`.

### WR-05: Markdown `line_range` drifts on `\f`, `\v`, `\x1c-\x1e`, `\x85`, `\u2028` and `\u2029` [reproduced]

**File:** `rag/parsers/markdown.py:33`; the same pattern appears in `rag/chunking/qa.py:40`
**Confidence:** high.

**Issue:** `str.splitlines()` treats these characters as line breaks, but editors and the source viewer count only `\n`. Each form feed shifts every later `line_range` by one. Test: `"Intro line\fstill line one\n\n# Heading\n\nTarget fact\n"` reported `# Heading` at line 4 and `Target fact` at line 6, when they are really on lines 3 and 5.

**Fix:** split with `text.split("\n")` and re-attach the `"\n"`, or use `re.split(r"(?<=\n)", text)`, after the existing CRLF normalisation.

### WR-06: Caption validation regex fails whole documents on harmless comparisons; office captioning now inherits it

**File:** `rag/parsers/backends/figure.py:12,15-19`; the new `caption_office_figures` path is in the uncommitted diff
**Confidence:** high.

**Issue:** `_TAG = r"<\s*/?\s*[A-Za-z][^>]*>"` matches `"revenue < budget and cost > plan"`. Any such caption, an empty caption, or one over 1,024 characters raises `NoReadableText`, failing the entire PDF or DOCX/PPTX as "no readable text". The uncommitted change also passes `figure_context`, so office images are described with the prompt "Describe this PDF figure" (`rag/llm/vision_model.py:20`).

**Fix:** require a tag-like token, for example `r"</?[A-Za-z][A-Za-z0-9-]*(\s[^<>]*)?/?>"` with no space after `<`, or escape the caption at render time instead of rejecting it. On a bad caption, drop that caption with a report note rather than failing the document. Make the prompt wording depend on the source type.

### WR-07: Docling, MinerU and OpenDataLoader calls have no total deadline and hold DeepDoc's only executor slot

**File:** `rag/parsers/backend_registry.py:52` (`timeout=50`) and `:84` (`timeout=35`); `deepdoc/server.py:30,170-175`
**Confidence:** medium.

**Issue:** httpx `timeout` limits each operation, not the whole request, so a backend that sends one byte every 49 s never times out. DeepDoc runs a single-worker executor, and after its 60 s `wait_for` it reports `native_timeout`, but the thread keeps the slot (`inflight` is not done). Every later DeepDoc call returns 503 `busy` until the backend closes, including OCR, page images, thumbnails and image normalisation for all tenants. Cloud backends get a `stopped` Event and a deadline; operator backends do not.

**Fix:** pass a `CloudRequest`-style deadline to `request_json` and `request_attachment`, check `remaining()` inside the `iter_bytes` loop, and set the `stopped` Event for all `OPERATOR_PDF_BACKENDS` in `server.py`.

### WR-08: The email chunker fails the whole message when the envelope prefix exceeds the chunk budget

**File:** `rag/chunking/email.py:21-24`, with `rag/parsers/email_types.py:20-27`
**Confidence:** high.

**Issue:** the prefix lists up to 64 recipients and one line per ignored attachment. A mailing-list message or one with many attachments easily goes past 512 tokens, so `budget < 1` raises `ChunkTooLong` and the email is never indexed.

**Fix:** truncate the prefix, for example to the first 5 recipients plus "+N more" and the first 5 attachments plus a count, so it stays within a fixed share such as 25% of `chunk_token_num`.

### WR-09: Auto keywords, questions, tags and metadata fail any task with more than 64 chunks

**File:** `rag/svr/enrichment.py:18`; enforced in `rag/svr/pipeline.py:301,322,338`
**Confidence:** high.

**Issue:** non-PDF documents run as one task, so a roughly 40-page DOCX with General at 512 tokens exceeds 64 chunks. With `auto_keywords > 0` the task fails with `file_too_large`. The document is not indexed at all, not merely left unenriched.

**Fix:** enrich in batches across all chunks under a spend budget, or skip enrichment past the cap with a progress note. Do not fail ingestion.

## Info

### IN-01: The DOCX image relationships part is hard-coded

**File:** `rag/parsers/docx.py:36`. `"word/document.xml"` is assumed. Packages whose main part has a different name, which is legal OPC, fail with `FileDamaged` once DeepDoc is configured. Resolve the part with `document.part.partname`.

### IN-02: Mistral accepts responses that silently omit selected pages

**File:** `rag/parsers/backends/mistral.py:75`. `len(pages) > len(selected)` allows fewer pages than requested, and the missing pages become `pages_without_text`. PaddleOCR requires full coverage, so the two drivers disagree. Require `{index+1} == selected`, or record a note.

### IN-03: `_JOB_ID` uses `$`, which also matches before a trailing newline

**File:** `rag/parsers/backends/paddleocr.py:26`. The id is URL-quoted, so this is not exploitable, but use `fullmatch`.

### IN-04: Audio ingestion is capped at 60 seconds

**File:** `rag/parsers/audio_segments.py:6`, `deepdoc/asr.py:37-50`. Any longer WAV/MP3 fails with `input_too_large`. Plan 06-16 mentions "duration" guards but no number, and I found no recorded decision fixing 60 s or telling users about it. Record the limit in DECISIONS.md and show it in the Audio form.

### IN-05: Literal markup is stored as chunk text

**File:** `rag/parsers/markdown.py`; also SoMark `html.unescape` after stripping tags (`somark.py:69-71`) and PaddleOCR `table_text` fallback. Raw `<script>`-like text from Markdown, or `&lt;script&gt;` unescaped to `<script>`, reaches `content_with_weight`. This is safe only if every renderer escapes or DOMPurifies it (CLAUDE.md requires DOMPurify with `rehype-raw`). I did not verify the front end in this review; it should be cross-checked.

## Verified non-issues (checked, not findings)

- **OOXML guards:** `check_ooxml_limits` refuses DOCTYPE/ENTITY declarations and UTF-16/32 parts, caps member count, sizes and ratios, and streams every member. External `TargetMode`, `r:link`, `..` and absolute or URL targets are all refused in `ooxml_images.py`.
- **EPUB paths:** member paths reject `..`, absolute paths, backslashes and NUL. Symlinked and encrypted members are refused. Nothing is extracted to disk.
- **Email:** part count (128), depth (16), header sizes and decoded bytes (1 MiB) are bounded. Attachments are never decoded.
- **TCADP:** the result URL is SSRF-checked and pinned to `*.myqcloud.com` over https. The page marker is random per request, so content cannot forge page splits.
- **Provider redirects:** MinerU 4.1 status and result paths and PaddleOCR status are rebuilt locally, so a provider cannot choose the next origin.
- **Credentials:** OCR keys are scrubbed from `safe_message`. The httpx and httpcore loggers are quieted in the worker (`task_executor.py:36`) and in DeepDoc.
- **DeepDoc boxes:** responses are validated: box inside page ±1 pt, page within range, table crop matching box×3, asset sha256 and PNG magic, and asset size and count.
- **Page caps:** the 1,000,000 cap is consistent between `MAXIMUM_TASK_PAGE_NUMBER` and the `PDFOptions` bounds.
- **pdfium thread safety:** the `pdf_service._parse` calls run outside `PDFIUM_LOCK`, but they are serialised by DeepDoc's single-worker executor.

## Verdict

**Not ready to ship as-is.**
- CR-01 and CR-02 let any member crash ingestion workers with a small upload.
- CR-03 multiplies paid OCR spend roughly by N/12.
- CR-04 and CR-05 silently lose content or fail correct documents.

The fixes are local and small: bound merges and use streaming XML parsing, put PaddleOCR on one full-range task, rewrite the HTML walker, and drop the "no figures" failure. None of them needs an architectural change. Fix the WR items (chunk geometry precision, the table text cap, Markdown line numbers) before calling Phase 6 citations accurate.

---

_Reviewed: 2026-12-22_
_Reviewer: Claude (gsd-code-reviewer, adversarial audit R2)_
_Depth: deep_
