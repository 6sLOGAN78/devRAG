# Plan 06-28 local implementation and verification

December 11, 2026. Tencent LKEAP and SoMark can be selected as operator-configured PDF parsers. DeepDoc runs a signed Tencent SSE request or a SoMark async submit and bounded poll, and the worker records the selected backend. The worker creates one task per cloud PDF, including documents with disjoint page selections, and requires an explicit restart after failure. The provider receives the full PDF once per task. The worker indexes only the requested pages. Provider credentials go only to DeepDoc. The optional `docker/compose.deepdoc-egress.yaml` attaches an egress network to DeepDoc while keeping the existing internal network.

- SoMark uses the documented v1 async dialect and scales returned pixel coordinates to the source PDF page dimensions. The local fixture covers pages 1 and 3 of a three-page PDF and excludes page 2. [SoMark async result](https://docs.somark.ai/api-reference/endpoint/async-check)
- Tencent uses the international `ReconstructDocumentSSE` contract and requests a page marker in the returned Markdown. The local fixture verifies page attribution, a keyless HTTPS COS download and rejection of private result addresses and redirects. The vendor’s exact archive and marker behavior still needs a live check. Tencent text has page provenance without bounding boxes. This slice does not import provider image assets. [Tencent API](https://www-sg.tencentcloud.com/document/product/1255/74251) · [Tencent SSE configuration](https://www.tencentcloud.com/document/api/1255/72877#ReconstructDocumentSSEConfig)
- In the staged 06-27 review, 54 Python tests and 113 frontend tests passed. The retained November stack evidence is 12 focused integration passes and 4 end-to-end passes. The full integration tier had six recorded failures under B-42. The December 11 follow-up restricted private PaddleOCR result URLs to the configured custom provider origin. Local tests covered denial of private cross-origin downloads and the same-origin local service.

## Verification

- Initial behavioral check failed for both named backends at the DeepDoc client and passed for an unsupported name. The focused regression set then passed 171 Python tests, and a separate settings, Compose and task-split set passed 172 tests. The two in-process DeepDoc integration tests passed with generated local PDFs and deterministic provider responses. The passing integration tests exercise the executor directly.
- The four focused frontend suites passed 114 tests. TypeScript, the production Vite build and all seven CI gates passed. Compose validated the optional overlay and the isolation of the egress network.
- Two Chrome tests collected. The first attempt timed out waiting for ingress, and the managed session cannot access the Docker socket. Rebuilt-stack browser and worker-to-index verification remain open. The broad Python suite reproduced the B-40 auth test failure in this session. Zero provider or paid submissions occurred. The 06-28 completion summary and R-259 remain pending under the plan’s evidence criteria.

## Open gates

- Phase 4 B-36 closed on December 12 after all three clean-room runs passed.
- Phase 5 passed its automated gate and the user accepted its validation exceptions on December 11.
- The rebuilt stack produced Chrome evidence for both saved parser selections with unavailable providers and passed the two deterministic DeepDoc fixture tests. Provider-specific worker-to-index evidence and live checks require the configured services and a new approved submission budget (previous actual count 9/8). The final 06-30 verification depends on that evidence. B-41 records optional runtime assets from the host rebuild.

## December 20 resume

The new budget packet is approved. The focused local run passed 32 tests in 38.49 s, followed by 585 Phase 6 local passes. Tencent LKEAP and SoMark credentials/endpoints remain unset; no cloud parser submissions were made for these services. After the OpenDataLoader test, the remaining four new parser slots stay available within the recorded allowance. See [gate evidence](06-GATE-LOG.md).
