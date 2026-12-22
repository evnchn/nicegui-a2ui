# Upstream gap: interpolated formatString is not reactive in Python a2ui_core

Found 2026-12-19 while building List and the input components, on upstream commit `11eeb90`. Still present in `a2ui-core` 0.10.0 from PyPI (checked 2026-12-22).

A `formatString` call whose `value` interpolates data (`"x=${/x}"`, `"${@index()}: ${name}"`) resolves correctly the first time. It never fires again when the data changes. The same function with an `{"@path": ...}` argument does fire again.

`examples/core_gap/formatstring_repro.py` (subscribes through `DataContext.subscribe_dynamic_value`, on a fresh surface each, then sets `/x` from 1 to 2):

```
plain @path              initial=1      after /x=2 -> callbacks=[2]
formatString ${/x}       initial='x=1'  after /x=2 -> callbacks=[]
formatString @path arg   initial='1'    after /x=2 -> callbacks=['2']
```

Effect on the official adapter cases:

- `two_way_binding_inputs_checkbox_choice_slider_datetime`: `summary_text` stays at the first values after every input.
- `dynamic_repeater_list_insert_delete_reorder_and_index`: after a reorder, a retained row keeps its old text (`1: Beta` where `1: Gamma` is expected).

The data model and the widget values are correct in both cases. Only the interpolated Text lags. The harness runs both cases in full as strict xfail, and a `[minus-core-gap]` variant that skips only the `text` checks on interpolated Text nodes.

Reported upstream on 2026-12-22: [a2ui-project/a2ui issue 4944](https://github.com/a2ui-project/a2ui/issues/4944).
