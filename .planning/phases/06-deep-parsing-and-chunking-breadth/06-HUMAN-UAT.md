# Phase 6 acceptance review

Date 2026-12-20. The user delegated routine decisions during execution. The assistant reviewed the below concrete evidence; human-only acceptance remains open.

| Behavior | Evidence reviewed | Assistant observation |
|---|---|---|
| Scanned PDF and OCR | `scan-page2-highlight.png`, actual scanned source, real cited answer | Both original lines (lighthouse height 52 metres and orchard harvest 9100 kg) match the chunk inspector. The page 2 selection and highlight cover the corresponding lines. |
| Reading order and page furniture | `layout-columns-highlight.png` and native layout integration | Alpha/Bravo form the left column followed by Charlie/Delta on the right. The source header/footer remains visible on the page image and is absent from the indexed passage. |
| Reconstructed tables | `structured-table-and-crop.png` and five repeated native table conversions | Header, numeric cells 9100 and 52, and the literal HTML-like source text match the source crop. The table is readable and the merged header is preserved. |
| Source highlight | Scanned-page screenshot and the Chrome source drawer regression | The shown region is aligned to the source text lines. Precise word-level human review is still required by the acceptance contract. |
| Chinese copy | English/Chinese chunking locale source, including method descriptions, selected parser errors and the new Office caption help; web unit suite | The inspected descriptions convey the expected behavior, including opt-in image captions. No new human Chinese review has been recorded for Phase 6. |
| Answer usefulness | Two real scanned-PDF question turns and rich PDF real BGE/TEI/cited answer | The asserted planted answers and citation references match the original sources. Human free-form usefulness assessment remains open. |

Screenshot paths are under `output/playwright/phase6-review/`; refreshed local captures are under `ragflow-logs/phase6-resume-20261220-screenshots/`. The [exit gate](06-GATE-LOG.md) details the automated and real-provider evidence.

## Roadmap criteria

1. OCR, table structures, reading order, furniture removal and page highlights have passing native/Chrome evidence and assistant visual review.
2. All fourteen methods have named feature fixtures and local verification; the earlier accepted ASR live spelling exception remains recorded.
3. Document-type parsing, Office extraction and dedup, real PDF/standalone/DOCX captions, and authorized image retrieval have evidence. Real PPTX caption confirmation remains pending under the exhausted vision cap.
4. Real enrichment and two-level RAPTOR with original leaves passed.
5. DeepDoc native processing is offloaded from the worker, and the five-repeat timing and memory guard and the real mixed-PDF end-to-end path passed.

Tencent, SoMark, PaddleOCR and Mistral evidence remains open. OpenDataLoader passed an isolated real conversion and separate application replay. No phase acceptance or requirement checkbox is inferred from this review.
