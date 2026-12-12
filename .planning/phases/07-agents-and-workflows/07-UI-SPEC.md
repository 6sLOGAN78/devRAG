---
phase: 7
slug: agents-and-workflows
status: verified
shadcn_initialized: true
preset: existing-devrag
created: 2026-12-12
---

# Phase 7 — UI Design Contract

## Surfaces

| View | Existing pattern | Required behavior |
|---|---|---|
| Agent list and templates `/agents` | Datasets list, search, creation dialog and existing app sidebar | List, search, paginate, create or start from a template. Show loading, no results, empty, permission and fetch-error states. |
| Agent canvas `/agent` | Full-bleed route, shadcn controls and dataset configuration sheet | Palette, zoom, nodes, explicit ports, current validation and dirty/save state. On narrow screens show palette, settings and history in separate dismissible sheets to preserve the canvas region. |
| Run and debug | Chat stream and source preview, parsing-details sheet | Run input, answer with citations, ordered trace, versions and sessions. Debug selected node without saving changes to the active version. Show status text alongside icons. |
| Shared agent `/agent/share` | Bare public layout and chat message controls | Only published title, description, disclosed capabilities and run interaction. Show accessible inaccessible-link, waiting, retry and rate-limited states. |

## Design system

Use the existing Vite shell and shadcn/Radix controls, Lucide icons, Tailwind spacing, and CSS variables in `web/src/index.css`. Use the native system body stack and current Chinese fallback stack. The React Flow graph loads only with the canvas. Use node labels and Lucide icons in place of external images or component templates.

| Role | Scale |
|---|---|
| Spacing | 4 px icon gap, 8 px compact controls, 16 px settings groups, 24 px sheet padding, 32 px section separation |
| Body | 14 px regular with 20 px line height |
| Label | 14 px medium with 20 px line height |
| Heading | 20 px semibold with 28 px line height |
| Code and trace | 14 px monospace with line wrap controls |
| Main surfaces | `background`, `foreground`, `card`, `border` in both themes |
| Accent | `primary` for primary action and selected node/port, `ring` for keyboard focus |
| Status | `success` for completed and `destructive` for failed or destructive actions, with visible status labels and icons |

## Interaction and copy

- Use “Create agent”, “Save workflow”, “Run workflow”, “Debug node”, “Continue run” and “Cancel run” for actions. Empty state reads “No agents yet” with “Create an agent or start from a template.” For an invalid graph, move focus to the first invalid node or connection, with its reason announced. For a conflict use “This workflow changed. Reload before saving again.” Discard confirmation identifies what edits will be lost.
- Use arrow-key navigation, focusable nodes and edges, a keyboard add action and labeled source/target selectors for connecting nodes. Return focus when closing a sheet. Ask for confirmation when leaving with unsaved changes. Enable deletion with reversible local undo where applicable.
- Use English and Chinese locale resources for node names, ports, states and errors. Confirm keyboard-only creation, editing, run and resume in Chrome. Announce run status as a concise live-region update and group repeated token changes. Honor reduced motion and preserve node status through labels when motion is off.
- Keep per-node settings in a schema-backed drawer. Represent required model and dataset bindings using authorized selectors. Display validated forms for branching, iteration, tools, artifacts, Fillup and the embedded Code editor. Publisher sees the explicit share grant and revocation control.
- Retain citation navigation and the current safe Markdown renderer. Traces show expected product outputs with authorization and redaction. Use scroll regions with labels and support 200% zoom without hiding required controls.

## Registry safety and design review

Existing local components supply cards, tables, buttons, tabs, dialogs and sheets. React Flow is an audited package candidate. No external design registry blocks are planned.

The inline design review checked action copy, icon and visual use, theme/status colors, typography, spacing and registry provenance against the existing shell. Browser and accessibility checks remain execution evidence in 07-06, 07-22 and 07-24.
