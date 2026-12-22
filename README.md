# nicegui-a2ui

Render [A2UI](https://a2ui.org) v1.0 surfaces, the agent-to-UI protocol started by Google, with [NiceGUI](https://nicegui.io). An agent streams JSON messages; they become live NiceGUI elements, and clicks and typing go back to the agent.

Early and unofficial: not affiliated with Zauberzeug or the A2UI project, and not on PyPI. It covers 12 of the 18 basic-catalog components.

![A contact form streamed by a fake agent, with a validation error on the email field](docs/demo-streamed.png)

## Try it

```bash
git clone https://github.com/evnchn/nicegui-a2ui && cd nicegui-a2ui
uv run examples/demo.py 8080                         # contact form
uv run examples/demo.py 8080 examples/inputs.ndjson  # every input widget
```

Open http://localhost:8080. The "agent" is a script that replays an NDJSON file, so no API key is needed.

## Use it

```python
from a2ui.core.basic_catalog import BasicCatalog
from a2ui.core.processing import MessageProcessor
from nicegui import ui
from nicegui_a2ui import A2uiSurface

@ui.page('/')
def page():
    processor = MessageProcessor([BasicCatalog('1.0')], action_handler=print)  # user actions, to send to your agent
    surface = A2uiSurface(processor, 'demo')  # the surfaceId your agent uses

    def on_message(message: dict):  # call this for each A2UI message from your agent
        processor.process_messages([message])
        surface.sync()  # mounts the surface once it exists, unmounts it once deleted
```

Upstream's [`a2ui-core`](https://pypi.org/project/a2ui-core/) does the protocol work: messages, validation, data model, bindings and actions. This package is only the adapter, one file of about 270 lines: [`nicegui_a2ui/surface.py`](nicegui_a2ui/surface.py). Agent text is always rendered with `ui.label`, never as HTML or markdown.

## Components

| A2UI | NiceGUI |
|---|---|
| Column, Row, Card | `ui.column`, `ui.row`, `ui.card` |
| List | `ui.column`, or `ui.row` when horizontal; rows keep their element across inserts, deletes and reorders |
| Text | `ui.label` |
| Button | `ui.button`; sends an event to the agent or runs a local function; disabled while one of its checks fails |
| TextField | `ui.input`; the `obscured`, `longText` and `number` variants become a password, multi-line and number field |
| CheckBox | `ui.checkbox` |
| ChoicePicker | `ui.radio`, or a multi-select `ui.select` when `multipleSelection` |
| Slider | `ui.slider` |
| DateTimeInput | `ui.input` with the browser's native date, time or date-time picker |
| Divider | `ui.separator` |
| validation checks on inputs | errors show as the field's error state; warnings and info show as hints |

Known gaps:

- Not built: Tabs, Modal, Image, Icon, Video, AudioPlayer. A component that is not supported renders as an empty placeholder.
- Ignored properties: `justify` and `align` on containers, `variant` on Text and Button, `displayStyle` and `filterable` on ChoicePicker, `min` and `max` on DateTimeInput, and `accessibility` everywhere. Markdown in Text shows as plain text.
- After the first render, only values, text, validation and children update. A later change to, say, a slider's `min`/`max` or a picker's `options` has no effect until the surface remounts.
- Text built with an interpolated `formatString` (`"Hello ${/name}"`) does not update when the data changes. This is a bug in `a2ui-core` 0.10.0, not in the adapter: [details and repro](docs/core-gap-formatstring.md).

## Conformance

`tests/test_adapter_conformance.py` runs upstream's own adapter conformance cases on NiceGUI's simulated user. `tests/test_adapter.py` covers what those cases do not. Of 22 cases:

- **9 pass** in full.
- **2 fail** because of the `formatString` bug above. They are marked as strict expected failures, so an upstream fix will turn them red here. A second variant of each, which skips only the affected text checks after the first data change, passes.
- **11 are skipped**, each with a reason: components not built yet, or assertion types the harness does not check yet.

```bash
git clone https://github.com/a2ui-project/a2ui a2ui-upstream && git -C a2ui-upstream checkout 11eeb90
uv run pytest -rsx
```

The harness reads values, text, validation errors and child order from the real widgets. Component id, type, state and `validationResults` are read from `data-a2ui-*` tags that the adapter itself writes, so those checks are weaker evidence.

## License

[MIT](LICENSE)
