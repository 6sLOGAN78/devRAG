---
phase: 06-deep-parsing-and-chunking-breadth
plan: "29"
subsystem: pdf-parser-choices
requirements-completed: []
completed: 2026-12-25
---

# Plan 06-29: Select OpenDataLoader and figure-focused parsing

A member can choose OpenDataLoader (when the operator configures it) or Figure captions as the PDF parser. Office pictures can be captioned with a vision model the member picks.

## Real evidence

- **OpenDataLoader, December 20:** one isolated conversion of a one-page PDF, then a replay of its response through the app ([record](06-29-ODL-VERIFICATION.md)).
- **OpenDataLoader, December 25:** one uninterrupted run. Chrome saved the choice, the worker made one real conversion request, and the expected facts were indexed with positions inside the page (1 passed in 43.77 s). The converter had no network access and a 2 GiB memory limit. Normal settings were restored afterwards.
- **Captions:** real `openai/gpt-4o-mini` captions passed for a PDF figure, a standalone picture, DOCX and PPTX. The PPTX caption named both planted facts, 52 metres and 9100 kilograms, and the duplicate picture was stored once. Its wording was hedged ("likely includes").

## Limits

- OpenDataLoader is not in the Compose stack. An operator must run it and set its address.
- One simple page was converted. This does not measure accuracy on complex documents.
