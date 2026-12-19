# nicegui-a2ui

Render [A2UI](https://a2ui.org) surfaces (Google's agent-to-UI protocol, v1.0) with NiceGUI.

A tracer bullet, not a library yet. It covers six components and runs against the official adapter conformance cases. Nothing is published.

![streamed contact form](docs/demo-streamed.png)

## Why this is thin

The 2026-12-15 research notes (`~/agentic/a2ui-nicegui/notes.md`) planned a `surface.py` with its own validation, data model and bindings. That plan is out of date. Upstream now ships a Python core SDK, `a2ui_core`, which already handles messages, validation, the data model, JSON-pointer bindings, checks and actions (`MessageProcessor` and `NodeResolver`). So this package is only the adapter. It maps the resolved `ComponentNode` tree onto NiceGUI elements and keeps them in sync. The core code is in `nicegui_a2ui/surface.py`, about 190 lines.

Agent text is always rendered with `ui.label`, never as HTML or markdown.

## What works

| A2UI | NiceGUI |
|---|---|
| Column, Row, Card | `ui.column`, `ui.row`, `ui.card`; children are kept by node identity and reordered in place |
| Text | `ui.label`, updated when its binding changes |
| Button | `ui.button` wrapping its child; a click calls the core action (an event goes out to the agent; a local functionCall runs locally) |
| TextField | `ui.input`; typing writes through the writable `@path` binding |
| checks | an `error` severity sets Quasar `error`/`error-message`; `warning`/`info` set `hint` |
| pending, unknown or cyclic node | an empty placeholder `div` |

## Verification

`tests/test_adapter_conformance.py` reads upstream's `conformance/core/adapter_conformance.yaml` from a pinned checkout (a2ui-project/a2ui `11eeb90`, 2026-12-18; the YAML is not vendored). It runs each case on NiceGUI's simulated `User`. The view tree is read back from the NiceGUI elements, not from the core node tree. Input and clicks go through `user.find(...).type()/.click()`.

- 8 of 22 cases pass: tree order, inline v1.0 render, pending-placeholder upgrade, two-way binding, event vs local function action, validation severities, unmount teardown, deleteSurface.
- 14 are skipped, each with its reason (`pytest -rs`): components not built yet (List, Tabs, Modal, media, CheckBox/Slider/ChoicePicker/DateTimeInput, Divider), and assertions not implemented (expectErrors, expectAccessibilityTree, expectNewViewIdentity, expectDisposedNodes, inline catalogs, strictMode).
- Mutation check: eight deliberate adapter bugs each turn at least one passing case red. The bugs: reversed child order, a dropped binding write, no text update, no validation, no click, no subscription release, and a blank initial label, and a remount on every update.
- Real browser: `examples/demo.py` replays `examples/contact_form.ndjson` over the websocket, one message every 0.3 s. Chromium showed the streamed form with the email error. Typing a valid email cleared the error. Clicking Send emitted the outbound action with the typed context, and the fake agent's `updateDataModel` reply re-rendered the status text (`docs/demo-after-submit.png`).

`active_subscriptions` counts the adapter's own listeners, not the core's.

What the readback really reads: `text`, `value`, `isValid` (the Quasar `error` prop), validation errors, hints and child order are real widget state. `id`, `type`, `state` and `validationResults` come from `data-a2ui-*` tags that the adapter stamps on each element, so those checks are partly circular. `data-a2ui-validation` exists only for this readback. View-identity checks compare element objects. `expectOutbound` is an exact match: only `{"$match": "any"}` is a wildcard, and every envelope is validated against `specification/v1_0/json/renderer_to_agent.json`. A missing `surfaceId`, a wrong version and an extra key are all rejected. A mutant that remounts the tree on every update turns `progressive_arrival` red on root identity.

Second-lineage review: GLM-5.3, run in two turns with `twoturn-review`, stood in because Codex was out of quota. It ended **APPROVE_WITH_NOTES**. It withdrew 3 concerns once it saw real runs: falsy values (the core coerces bound values to strings, so `0` arrives as `'0'`), the pending-to-resolved upgrade (the core replaces the child node and the parent rebuilds it), and subscription counting. One fix came out of the review: a missing identity address is now an assertion. The data-tag circularity it flagged is disclosed above.

## Run

```bash
git clone https://github.com/a2ui-project/a2ui a2ui-upstream && git -C a2ui-upstream checkout 11eeb90
uv venv && uv pip install nicegui pyyaml pytest pytest-asyncio -e a2ui-upstream/python/a2ui_core
PYTHONPATH=. .venv/bin/python -m pytest tests -rs
PYTHONPATH=. .venv/bin/python examples/demo.py 8080
```

## Next, if worth it

1. List (repeater with `@index`) and Divider/CheckBox/Slider/ChoicePicker/DateTimeInput, which lift the skip count the most.
2. Surface errors (`UNKNOWN_COMPONENT_TYPE`, `CYCLIC_REFERENCE`) as a visible diagnostic.
3. A URL allowlist before Image/Video/AudioPlayer: upstream has a URL security policy, so use it rather than a bespoke one.
