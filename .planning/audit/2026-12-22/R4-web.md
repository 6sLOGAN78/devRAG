---
phase: 05-06-web
reviewed: 2026-12-22T12:20:32Z
depth: deep
scope: "git diff 14e3954 HEAD -- web ':!web/src/interfaces/openapi.d.ts' ':!web/openapi' plus uncommitted git diff -- web"
files_reviewed: 179
files_reviewed_list:
  - web/package.json
  - web/package-lock.json
  - web/src/components/markdown-content/index.tsx
  - web/src/components/markdown-content/citations.ts
  - web/src/components/markdown-content/citation-pill.tsx
  - web/src/components/markdown-content/code-block.tsx
  - web/src/components/markdown-content/source-markdown.tsx
  - web/src/components/markdown-content/structured-table.tsx
  - web/src/components/source-drawer/index.tsx
  - web/src/components/source-drawer/source-model.ts
  - web/src/components/parse-configuration/index.tsx
  - web/src/components/parse-configuration/schema.ts
  - web/src/components/chunk-method-dialog/chunk-method-form.tsx
  - web/src/components/chunk-method-dialog/index.tsx
  - web/src/components/ui/choice-group.tsx
  - web/src/components/ui/checkbox.tsx
  - web/src/components/ui/range-field.tsx
  - web/src/constants/api-paths.ts
  - web/src/constants/app-paths.ts
  - web/src/hooks/use-chat-request.ts
  - web/src/hooks/use-retrieval-request.ts
  - web/src/hooks/use-assistant-permissions.ts
  - web/src/services/sse.ts
  - web/src/services/chat-turn.ts
  - web/src/services/chat-service.ts
  - web/src/services/retrieval-service.ts
  - web/src/services/dataset-service.ts
  - web/src/services/document-service.ts
  - web/src/pages/chat/index.tsx
  - web/src/pages/chat/conversation.tsx
  - web/src/pages/chat/conversation-header.tsx
  - web/src/pages/chat/message-list.tsx
  - web/src/pages/chat/message-item.tsx
  - web/src/pages/chat/message-input.tsx
  - web/src/pages/chat/source-chips.tsx
  - web/src/pages/chat/live-region.tsx
  - web/src/pages/chat/feedback-buttons.tsx
  - web/src/pages/chat/assistant-rail.tsx
  - web/src/pages/chat/chat-list.tsx
  - web/src/pages/chat/delete-dialogs.tsx
  - web/src/pages/chat/use-chat-params.ts
  - web/src/pages/chat/use-stick-to-bottom.ts
  - web/src/pages/chat/errors.ts
  - web/src/pages/chat/assistant-dialog/index.tsx
  - web/src/pages/chat/assistant-dialog/assistant-form.tsx
  - web/src/pages/chat/assistant-dialog/schemas.ts
  - web/src/pages/chat/assistant-dialog/avatar-picker.tsx
  - web/src/pages/chat/assistant-dialog/dataset-checklist.tsx
  - web/src/pages/chat/assistant-dialog/blocked-form.tsx
  - web/src/pages/chat/assistant-dialog/errors.ts
  - web/src/pages/dataset/testing/index.tsx
  - web/src/pages/dataset/testing/retrieval-controls.tsx
  - web/src/pages/dataset/testing/retrieval-results.tsx
  - web/src/pages/dataset/testing/hit-card.tsx
  - web/src/pages/dataset/testing/errors.ts
  - web/src/locales/** (en and zh, all areas)
  - web/src/test/live/provider-key.ts
  - all changed *.test.ts(x) and *.live.test.ts files (scanned for sleeps, skips and vacuous assertions)
findings:
  critical: 1
  warning: 3
  info: 8
  total: 12
status: issues_found
---

# R4: Web UI audit, Phases 5 and 6

**Reviewed:** 2026-12-22T12:20:32Z
**Depth:** deep (renderer, SSE client and chat hooks traced into the Python SSE producer and RAPTOR reference builder)
**Status:** issues_found
**Source changes:** none. This audit only read code. It ran no tests and edited no source files.

## Summary

The XSS posture holds. Answers and source passages go through react-markdown 10.1.0 + remark-gfm, with no `rehype-raw` and no `dangerouslySetInnerHTML`. The library's default URL sanitising is backed by an explicit http/https/mailto allow list. No `<img>` element is ever created from Markdown, and avatars render only when they are raster `data:` URLs. The SSE client is careful: it handles split UTF-8, split CRLF, comments, `[DONE]`, abort, the idle watchdog and stale-token 401s, and each case has a test. Every query key is workspace-scoped (`["ws", tenantId, …]`), with `placeholderData` guarded against showing another workspace's data. The npm additions all have recorded approval.

The real defect is in the citation linker, the most visible part of the core value. It rewrites `##N$$` markers into Markdown link syntax with string operations, so ordinary surrounding text breaks it. One unmatched backtick anywhere in an answer stops every later citation from being linked, and the raw `##N$$` markers appear in the answer. A marker right after `!` turns into an image and shows as a stray zero-based digit. I reproduced both against the real code and the real Markdown parser.

## Narrative findings (AI reviewer)

## Critical Issues

### CR-01: Citation linker breaks on ordinary answer text: raw markers or stray digits instead of citation pills

**File:** `web/src/components/markdown-content/citations.ts:14-36`, consumed at `web/src/components/markdown-content/index.tsx:25,33`
**Severity:** BLOCKER. **Confidence:** high on the mechanism (reproduced); medium on how often it happens.

`linkMarkers` turns each known marker into the text `[N](#cite-N)` before Markdown parsing. It tracks code context with a hand-written scanner. Three triggers give wrong output:

1. **Unmatched backtick.** `inlineLength` is declared once, outside the per-line `map` (line 15). Nothing resets it at a line break or paragraph break. One stray backtick, for example in "press the ` key", leaves the scanner thinking it is inside inline code for the rest of the answer. Every later marker is skipped, and the fence check at line 27 (`inlineLength === 0`) stops working as well. Running the real function under Node:
   `linkMarkers("Use the ` key.##0$$\n\nSecond paragraph cites ##1$$ and ##2$$.", {0,1,2})` returns the input unchanged. The answer then shows literal `##0$$ … ##1$$ … ##2$$` and has no pills. In CommonMark an inline code span cannot cross a blank line, so this disagrees with how the parser will actually render the text.
2. **Marker right after `!`.** `"Great!##0$$"` becomes `"Great![0](#cite-0)"`, which CommonMark parses as an image. `mdast-util-from-markdown` from `web/node_modules` gives `["text:Great","image:#cite-0:alt=0"]`. The `img` override (index.tsx:33) renders the alt text, so the reader sees a stray **0** (the zero-based index, not the 1-based pill number) and the citation is lost.
3. **Backslash before a marker.** `"\##0$$"` becomes `"\[0](#cite-0)"`, an escaped bracket, and shows as the literal text `[0](#cite-0)`.

The Sources row under the answer still lists the chunks, so sources remain reachable. But the inline citations, which are the core-value deliverable and the UI-SPEC pipeline (UI-SPEC line 263), render wrongly. Answers that discuss code or keyboard keys are a normal workload for this product.

**Fix:** stop rewriting strings. Link markers on the parsed tree with a small remark plugin. `inlineCode` and `code` nodes are not `text` nodes, so code context comes from the parser:

```ts
// remark-citations.ts
import type { Root, Text, Link } from "mdast";
import { visit, SKIP } from "unist-util-visit"; // already present transitively via remark-gfm; import from mdast-util-find-and-replace if a direct dep is not approved
export function remarkCitations(known: ReadonlySet<number>) {
  return () => (tree: Root) => {
    visit(tree, "text", (node: Text, index, parent) => {
      if (!parent || index === undefined) return;
      const parts: (Text | Link)[] = []; let last = 0;
      for (const m of node.value.matchAll(markerPattern())) {
        if (m.index! > last) parts.push({ type: "text", value: node.value.slice(last, m.index) });
        const n = Number(m[1]);
        if (known.has(n)) parts.push({ type: "link", url: `#cite-${n}`, children: [{ type: "text", value: String(n) }] });
        last = m.index! + m[0].length;
      }
      if (!parts.length) return;
      if (last < node.value.length) parts.push({ type: "text", value: node.value.slice(last) });
      parent.children.splice(index, 1, ...parts); return [SKIP, index + parts.length];
    });
  };
}
```

`mdast-util-find-and-replace` (already in the lock) does the same split with no new dependency. Add regression tests for an unmatched backtick across paragraphs, `!##0$$`, and `\##0$$`.

## Warnings

### WR-01: The 1 MiB per-event cap can reject a legitimate final frame with RAPTOR references

**File:** `web/src/services/sse.ts:17` (default `maxBufferBytes = 1048576`), `sse.ts:72-80` (byte counter)
**Severity:** WARNING. **Confidence:** medium (worked out from the server code; no real frame was measured).

The final SSE frame carries the full reference (`api/apps/sse_frames.py` `final_frame`, `chat_turn_service.final_view`). When a cited chunk is a RAPTOR summary, `api/db/services/raptor_visibility.py` attaches up to `MAX_LEAVES_PER_SUMMARY = 200` source leaves per summary, each holding up to 512 characters of content plus position fields, with up to `MAX_LOOKUP_LEAVES = 2000` leaves in total. A few summaries with full leaf sets, or CJK text at 3 bytes per character, push one `data:` line past 1 MiB. The client then throws `networkError` partway through the final frame. The turn shows "failed" and the live region announces "The answer couldn't be completed", even though the server saved a complete answer. The refetch in `useChatTurn`'s `finally` later reconciles to the stored message, so the failure is transient and misleading, not data loss.

**Fix:** keep the cap, but set it from the server's own bound. Either send only leaf ids (or the first N leaves) in the chat final frame and load the rest when the drawer opens, or raise `maxBufferBytes` for `chatCompletionsPath` to a documented ceiling such as 8 MiB, with a server-side assertion that the final frame stays under it.

### WR-02: Re-render storm: every streamed delta re-renders and re-parses every message in the conversation

**File:** `web/src/pages/chat/message-list.tsx:52`, `web/src/pages/chat/message-item.tsx:23`, `web/src/components/markdown-content/index.tsx:23-48`
**Severity:** WARNING (you asked about this; pure performance is otherwise outside v1 scope). **Confidence:** high on the mechanism; the impact was not measured.

Each `frame` dispatch changes `turn.state`, which re-renders `Conversation`, then `MessageList`, then every `MessageItem`. None of them is memoised. Every item builds a fresh `onOpenSource`/`onFeedback` closure, and `MessageMarkdown` rebuilds its `components` object and re-runs ReactMarkdown on the whole message. A session showing its 50-message page re-parses 50 Markdown documents per token, and the streaming answer's own parse grows with its length.

**Fix:** wrap `MessageItem` in `React.memo`, keyed on `message` identity, `streaming` and `openIndex`. Pass stable callbacks that take `(messageId, index, trigger)` instead of per-item closures. Hoist the static parts of `components` to module scope, keeping only `a` dynamic through context. Optionally throttle delta dispatches to one per animation frame.

### WR-03: The disabled "Whole team" radio points `aria-describedby` at the badge, not the reason line required by the UI-SPEC

**File:** `web/src/components/ui/choice-group.tsx:68`, `web/src/pages/chat/assistant-dialog/assistant-form.tsx:104`
**Severity:** WARNING (accessibility contract). **Confidence:** high.

UI-SPEC line 344 requires the disabled radio to have `aria-describedby` pointing at the reason line "Remove the datasets that only you can see, or share them first." The radio actually points only at the badge ("Needs shared datasets"). The reason `<p data-testid="assistant-share-reason">` has no `id` and nothing references it. A screen-reader user hears that the option needs shared datasets but not how to fix that.

**Fix:** add an optional `describedBy` to `ChoiceOption` and render `aria-describedby={[badgeId, option.describedBy].filter(Boolean).join(" ")}`. Give the reason line an id (for example `${base}-share-reason`) and pass it in for the team option.

## Info

### IN-01: CLAUDE.md stack table is stale for the approved packages
**File:** `CLAUDE.md:46,119`. The table still says react-markdown 9.1.0 and eventsource-parser 1.1.2. R-217 approved 10.1.0 and 4.1.2. Update the rows so the next agent does not "fix" the pins back down.

### IN-02: R-217's status cell contradicts its own content
**File:** `.planning/DECISIONS.md:277`. The status reads "accepted (auto, not user-reviewed)", while the row text and `05-PACKAGES.md:141-145` record the user's verbatim approval ("approved and resume the phase5"). The approval is real; the status label is wrong.

### IN-03: The Office figure model field appears for every method in dataset mode, and a server refusal on it has no field mapping
**File:** `web/src/components/chunk-method-dialog/chunk-method-form.tsx:258` (uncommitted), `web/src/pages/dataset/errors.ts:103-115`. `officeFigures` is true for every dataset-mode dialog, including the audio, picture and Q&A methods. `invalidFieldOf` has no `office_image_model` (or `image_model`) mapping, so a 400 `parser_config_invalid` on that field falls back to the generic alert instead of an inline error. Low impact.

### IN-04: The zh `assistant.default.system` string is never used
**File:** `web/src/pages/chat/assistant-dialog/assistant-form.tsx:44`. The prefill always reads the English JSON. R-222 says this is deliberate, because it must equal `DEFAULT_SYSTEM`. Prologue and empty response are localised, though, and the zh system string is dead copy that translators will keep maintaining. Remove it or add a comment.

### IN-05: Two exported `chatPath` functions mean different things
**File:** `web/src/constants/app-paths.ts:32` (SPA route) vs `web/src/constants/api-paths.ts:152` (API URL). Importing the wrong one compiles cleanly. Rename one of them, for example `chatApiPath`.

### IN-06: `toISOString()` on an unbounded server number can throw while rendering
**File:** `web/src/pages/chat/chat-list.tsx:24`. `count()` does not bound the value. A `Date` outside ±8.64e15 ms throws `RangeError` and takes down the rail. The server is trusted, so this is low risk; guard it with `Number.isFinite(new Date(x).getTime())`.

### IN-07: An unescaped id is interpolated into `querySelector`
**File:** `web/src/pages/chat/conversation.tsx:82`. `selectedSource.messageId` goes into an attribute selector without escaping. Ids are 32-hex today; use `CSS.escape` so a malformed id cannot throw inside the focus-restore handler.

### IN-08: The duplicate-send test is weak
**File:** `web/src/pages/chat/conversation-turn.test.tsx` ("sends once for a repeated click"). It asserts `peer.calls.length === 1` as soon as the first call lands, so a second fetch issued a tick later would still pass. Assert again after the turn settles, or after releasing the held stream.

## Checks with no findings

- **XSS:** the forbidden-sink gate (`constants/phase5-source-gate.test.ts`) covers `dangerouslySetInnerHTML`, `iframe`, `rehype-raw` and `EventSource`. Answer and source Markdown links are limited to http/https/mailto with `rel="noopener noreferrer"`. `img` renders alt text only. Source figures load through authenticated blob URLs into `<img>`. Avatars must match a raster `data:` URL (`avatar-initials.tsx`). Retrieval hits, captions, table cells and metadata are text nodes.
- **SSE:** CRLF split across chunks, UTF-8 split per byte, multi-line data, comments, non-JSON data, `[DONE]` and nothing after it, a truncated stream, the idle timeout, abort mid-frame (the reader is cancelled), the content-type check, cross-origin refusal, and a stale-token 401 that does not purge the session are all handled and unit-tested. The listeners and timer are cleared in `finally`. In `useChatTurn`, a generation counter drops late frames, the controller aborts on unmount, workspace switch or assistant switch, and a draft's first session id goes into the URL without aborting the stream. The server persists the assistant message only at completion (`completion_api.py:85`), so reconciliation cannot show a half-saved row.
- **Workspace isolation:** every chat, retrieval, source-asset and dataset-option key starts with `["ws", tenantId]`. `placeholderData` compares the previous key's tenant (and chat or dataset id). `useChatParams` clears `chat`/`session` on a switch. The retrieval page is keyed by `tenantId:datasetId`.
- **npm packages since 14e3954:** 3 direct packages (`eventsource-parser@4.1.2`, `react-markdown@10.1.0`, `remark-gfm@4.0.1`) and 95 transitive entries, 98 lock entries in total (`@types/unist` appears twice). No existing locked version changed, nothing was removed, and the worktree lock matches HEAD. All three are approved in `DECISIONS.md` R-217 and `05-PACKAGES.md` (human checkpoint 2026-10-26). The transitive set matches the audited scratch resolution. The uncommitted `package.json` change only adds a `test:ingress` script.
- **Tests:** none of the changed tests uses a fixed sleep, `.skip`, `.only` or `.todo`. Timing uses fake timers or `waitUntil` (the permitted polling helper). Tests that end in `waitUntil` still fail on timeout.
- **i18n:** en and zh each have 1298 keys and match exactly (`locales.test.ts` enforces this). Every literal `t("…")` key in the changed production files exists, and so does every template-key family I checked (`chat.live.*`, `retrieval.score.*`, `datasets.chunking.field.*`).

## Verdict

**FAIL until CR-01 is fixed. After that, a conditional pass.** CR-01 garbles inline citations, the Phase 5 core-value surface, on plausible model output, and it should be fixed with regression tests before the cited-chat gate is considered held. WR-01 to WR-03 should be scheduled; none of them is a security issue. XSS, auth-token handling, workspace isolation, package approvals, test hygiene and locale parity all pass.

---

_Reviewed: 2026-12-22T12:20:32Z_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: deep_
