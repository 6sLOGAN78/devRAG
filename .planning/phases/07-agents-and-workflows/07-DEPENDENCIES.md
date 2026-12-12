# Phase 7 — Dependency and Runtime Inventory

Metadata checked 2026-12-12. Acquisition is evaluated per slice. The lock-only npm resolution ran outside the checkout with lifecycle scripts disabled. Python and Docker checks used metadata only. No dependency, image, or model has been acquired for Phase 7.

| Plan | Candidate and pin | Scope and disposition |
|---|---|---|
| 07-06 | `@xyflow/react@12.10.0`, MIT. npm integrity `sha512-eOtz3whDMWrB4KWVatIBrKuxECHqip6PfA8fTpaS2RUGVpiEAe+nqDKsLqkViVWxDGreq0lWX71Xth/SPAzXiw==`. Release 2025-12-04. | React Flow v12 is specified by the project. Compatible peer range includes React 18. No install lifecycle scripts and no existing version changes in the proposed closure. Existing React, React DOM and Zustand remain available. Await acquisition decision when needed. |
| 07-15 | Existing `httpx==0.28.1`, pinned by `uv.lock`, and Python stdlib | Implement the documented, limited outbound client for registered legacy SSE or stdio service. No new SDK candidate needed at baseline. Confirm schema, limits and interoperability through the authorized local fixtures. |
| 07-18 | Existing `Google Chrome 159.0.8154.58` and Chrome CDP test helper | Local behavior verification can use the existing binary. A maintained, isolated deployable browser image and its exact digest remain an implementation-time acquisition decision. Check the browser license, origin, distribution and image requirements before making it a deployment dependency. |
| 07-19 | Existing openpyxl 3.1.5 and python-docx 1.2.0. Proposed ReportLab 4.5.1 BSD wheel, SHA-256 `06fce8cb56c83307cfa4909cdf4e6a2ddbb44e5d6ef4d2edca896d7e9769f091` | Native spreadsheet and DOCX support is already locked. Proposed PDF writer needs only the current Pillow and charset-normalizer pins for its core install. No optional acceleration/shaping extras are in scope. This is an exact candidate, pending the owning slice's audit and approval. |
| 07-20 | Docker Official Images `python:3.13-slim` Linux amd64 `sha256:e123d49d13f666b842ae2b925bf30703910481c67c89edc0a6b42e09d2b2168d` and `node:22-bookworm-slim` Linux amd64 `sha256:7d44e1134e45410e9d513b5b0ca605e0d5b2140eee40fcf77e85f3dded87e4ce` | Candidate base image manifests, queried without pulling. Review resulting images' full OS package inventory, component licenses, vulnerabilities and filesystem changes at build admission. Confirm resource limits work on the isolated runner control plane. |
| 07-21 | Existing app UI editor primitives and approved 07-20 RPC | Use an embedded keyboard-accessible Python input with existing fonts, controls and text editing. A richer code-editor dependency is unnecessary for the documented slice. |

## Canvas closure

| Release | License |
|---|---|
| `@xyflow/react@12.10.0`, `@xyflow/system@0.0.74`, `classcat@5.0.5` | MIT |
| `@types/d3-color@3.1.3`, `@types/d3-drag@3.0.7`, `@types/d3-interpolate@3.0.4`, `@types/d3-selection@3.0.14`, `@types/d3-transition@3.0.9`, `@types/d3-zoom@3.0.9` | MIT |
| `d3-color@3.1.1`, `d3-dispatch@3.0.2`, `d3-drag@3.0.1`, `d3-interpolate@3.0.2`, `d3-selection@3.0.1`, `d3-timer@3.0.2`, `d3-transition@3.0.2`, `d3-zoom@3.0.1` | ISC |
| `d3-ease@3.0.2` | BSD-3-Clause |

The lock-only npm resolution contains integrity hashes for all 18 new versions and reports no install lifecycle scripts. OSV returned zero entries for those versions and the ReportLab version in the metadata sample. That is a dated registry observation. Confirm the lock diff before applying any approved exact package pin. [npm registry](https://registry.npmjs.org/@xyflow%2freact/12.10.0) [React Flow repository](https://github.com/xyflow/xyflow) [OSV API](https://osv.dev/docs/) [ReportLab release](https://pypi.org/project/reportlab/4.5.1/)

Confirm browser, runner and protocol choices at the relevant implementation gates. [MCP transports](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) [Docker Python official image](https://hub.docker.com/_/python) [Docker Node official image](https://hub.docker.com/_/node) [Docker rootless mode](https://docs.docker.com/engine/security/rootless/)

## Provider scope

No Phase 7 paid or commercial provider budget is recorded. The Phase 4 ceiling and Phase 6 parser allowance cover their original runs. Use local deterministic test fixtures until the real model/tool selection and any required budget are recorded for 07-24. Provider credentials stay in the configured local secret store or ignored environment file.
