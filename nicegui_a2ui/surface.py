"""Render an A2UI surface with NiceGUI elements.

State, validation and data binding live in upstream ``a2ui_core`` (MessageProcessor, NodeResolver).
This module only maps the resolved ``ComponentNode`` tree onto NiceGUI elements and keeps them in sync.
"""
from __future__ import annotations

from typing import Any, Callable

from a2ui.core.processing import MessageProcessor
from a2ui.core.resolution import NodeResolver, ResolvedBinding, is_component_node, is_writable
from nicegui import ui


def _value(raw: Any) -> Any:
    return raw.value if isinstance(raw, ResolvedBinding) else raw


def _label(node: Any) -> str:
    return str(_value(node.props.get('label')) or '')


# A2UI component type -> NiceGUI container factory.
CONTAINERS: dict[str, Callable[[Any], ui.element]] = {
    'Column': lambda node: ui.column(),
    'Row': lambda node: ui.row(),
    'Card': lambda node: ui.card(),
    'List': lambda node: ui.row() if _value(node.props.get('direction')) == 'horizontal' else ui.column(),
}


def _text_input(node: Any) -> ui.input:
    kind = {'obscured': 'password', 'longText': 'textarea', 'number': 'number'}.get(_value(node.props.get('variant')), 'text')
    return ui.input(_label(node), placeholder=_value(node.props.get('placeholder'))).props(f'type={kind}')


def _date_input(node: Any) -> ui.input:
    date, time = _value(node.props.get('enableDate')), _value(node.props.get('enableTime'))
    kind = 'datetime-local' if date and time else 'time' if time else 'date'
    # ponytail: native browser picker; step=1 keeps the seconds of ISO values like 2025-01-01T08:00:00
    return ui.input(_label(node)).props(f'type={kind} stack-label' + (' step=1' if time else ''))


def _is_multiple(node: Any) -> bool:
    return _value(node.props.get('variant')) == 'multipleSelection'  # the catalog default is mutuallyExclusive


def _choice(node: Any) -> ui.element:
    options = {o['value']: o.get('label', o['value']) for o in _value(node.props.get('options')) or []}
    if _is_multiple(node):
        return ui.select(options, label=_label(node), multiple=True).classes('min-w-40')
    radio = ui.radio(options)
    radio.props['aria-label'] = _label(node)
    return radio


def _slider(node: Any) -> ui.slider:
    low, high = _value(node.props.get('min')) or 0, _value(node.props.get('max'))  # max is required by the catalog
    steps = _value(node.props.get('steps'))
    slider = ui.slider(min=low, max=high, step=(high - low) / steps if steps else 1)
    slider.props.update({'label': True, 'aria-label': _label(node)})
    return slider


def _is_single(view: ui.element) -> bool:
    return isinstance(view, ui.radio)


# Value-bearing A2UI types: factory, data-model value -> widget value, widget value -> data-model value.
INPUTS: dict[str, tuple[Callable[[Any], ui.element], Callable[[Any, ui.element], Any], Callable[[Any, ui.element], Any]]] = {
    'TextField': (_text_input, lambda v, w: '' if v is None else v, lambda v, w: v),
    'DateTimeInput': (_date_input, lambda v, w: v or '', lambda v, w: v),
    'CheckBox': (lambda node: ui.checkbox(_label(node)), lambda v, w: bool(v), lambda v, w: v),
    'Slider': (_slider, lambda v, w: v, lambda v, w: v),
    'ChoicePicker': (_choice,
                     lambda v, w: (v[0] if v else None) if _is_single(w) else list(v or []),
                     lambda v, w: ([] if v is None else [v]) if _is_single(w) else list(v or [])),
}
LEAVES = {'Text', 'Button', 'Divider', *INPUTS}


def _needs_field(node: Any) -> bool:
    """These Quasar controls cannot show an error or hint (nor, except the checkbox, a label) by themselves."""
    return node.type in {'CheckBox', 'Slider'} or (node.type == 'ChoicePicker' and not _is_multiple(node))


def widget_of(view: ui.element) -> ui.element:
    """The value-bearing widget of a rendered view: the view itself, or the control inside its q-field."""
    return getattr(view, '_a2ui_widget', view)


def _child_nodes(node: Any) -> list[Any]:
    """Child nodes in declared order: ``child`` first, then ``children``."""
    out: list[Any] = []
    for key in ('child', 'children'):
        raw = node.props.get(key)
        for item in raw if isinstance(raw, list) else [raw]:
            if is_component_node(item):
                out.append(item)
    return out


def _apply_validation(view: ui.element, node: Any) -> None:
    """Errors block (Quasar error state); warnings and info stay valid and show as hints."""
    view.props['error'] = not node.is_valid
    view.props['error-message'] = '\n'.join(node.validation_errors)
    hints = [r.get('message', '') for r in node.validation_results if r.get('severity') in ('warning', 'info')]
    view.props['hint'] = '\n'.join(hints)
    view.props['data-a2ui-validation'] = list(node.validation_results)
    view.update()


class A2uiSurface(ui.column):
    """A NiceGUI container that mounts one A2UI surface of a ``MessageProcessor``.

    Call :meth:`sync` after feeding messages to the processor; it mounts the surface once it exists
    and unmounts it once it has been deleted.
    """

    def __init__(self, processor: MessageProcessor, surface_id: str) -> None:
        super().__init__()
        self.processor = processor
        self.surface_id = surface_id
        self.resolver: NodeResolver | None = None
        self.views: dict[Any, ui.element] = {}  # ComponentNode -> element
        self._subs: list[Any] = []

    # ---- mount lifecycle -------------------------------------------------------------------
    def sync(self) -> None:
        surface = self.processor.model.get_surface(self.surface_id)
        if surface is None:
            self.unmount()
        elif self.resolver is None:
            self.resolver = NodeResolver(surface)
            self._subs.append(self.resolver.on_root_replaced.subscribe(lambda *_: self._render_root()))
            self._render_root()

    def unmount(self) -> None:
        for sub in self._subs:
            sub.unsubscribe()
        self._subs.clear()
        for node in list(self.views):
            self._forget(node)
        self.clear()
        if self.resolver is not None:
            self.resolver.dispose()
            self.resolver = None

    @property
    def active_subscriptions(self) -> int:
        return len(self._subs) + sum(len(getattr(v, '_a2ui_subs', [])) for v in self.views.values())

    # ---- rendering -------------------------------------------------------------------------
    def _render_root(self) -> None:
        for node in list(self.views):
            self._forget(node)
        self.clear()
        root = self.resolver.root if self.resolver else None
        if root is not None:
            with self:
                self._build(root)

    def _build(self, node: Any) -> ui.element:
        if node.state != 'resolved':
            view = ui.element('div')  # placeholder: pending, unknown-type or cyclic
        elif node.type in CONTAINERS:
            view = CONTAINERS[node.type](node)
        elif node.type in LEAVES:
            view = self._build_leaf(node)
        else:
            view = ui.element('div')
        view._a2ui_node = node  # type: ignore[attr-defined]
        view.props.update({'data-a2ui-id': node.component_id, 'data-a2ui-type': node.type, 'data-a2ui-state': node.state})
        widget_of(view).mark(f'a2ui-{node.component_id}')
        self.views[node] = view
        view._a2ui_subs = [  # type: ignore[attr-defined]
            node.on_updated.subscribe(lambda *_, n=node: self._update(n)),
            node.on_destroyed.subscribe(lambda *_, n=node: self._destroy(n)),
        ]
        if node.state == 'resolved' and (node.type in CONTAINERS or node.type == 'Button'):
            with view:
                for child in _child_nodes(node):
                    self._build(child)
        return view

    def _build_leaf(self, node: Any) -> ui.element:
        if node.type == 'Text':
            return ui.label(str(_value(node.props.get('text')) or ''))
        if node.type == 'Button':
            button = ui.button(on_click=lambda n=node: self._invoke(n))
            button.set_enabled(node.is_valid)  # spec: a failing check disables the button
            return button
        if node.type == 'Divider':
            divider = ui.separator()
            return divider.props('vertical') if _value(node.props.get('axis')) == 'vertical' else divider
        # Inputs: user input writes through the writable binding; core then re-emits dependents.
        factory, to_widget, from_widget = INPUTS[node.type]
        if _needs_field(node):
            view = ui.element('q-field').props('borderless stack-label')
            view.props['label'] = None if node.type == 'CheckBox' else _label(node) or None
            with view.add_slot('control'):
                widget = factory(node)
            view._a2ui_widget = widget  # type: ignore[attr-defined]
            if node.type == 'Slider':  # a slider has no width of its own, so the field must not shrink to fit it
                view.classes('w-full min-w-40')
        else:
            view = widget = factory(node)
        widget.value = to_widget(_value(node.props.get('value')), widget)  # type: ignore[attr-defined]
        widget.on_value_change(lambda e, n=node, w=widget: self._write(n, 'value', from_widget(e.value, w)))
        _apply_validation(view, node)
        return view

    def _invoke(self, node: Any) -> None:
        action = node.props.get('action')
        if callable(action):
            action()

    @staticmethod
    def _write(node: Any, prop: str, value: Any) -> None:
        binding = node.props.get(prop)
        if isinstance(binding, ResolvedBinding) and is_writable(binding) and binding.value != value:
            binding.set(value)

    def _update(self, node: Any) -> None:
        view = self.views.get(node)
        if view is None:
            return
        if node.type == 'Text':
            view.text = str(_value(node.props.get('text')) or '')  # type: ignore[attr-defined]
        elif node.type in INPUTS:
            widget = widget_of(view)
            value = INPUTS[node.type][1](_value(node.props.get('value')), widget)
            if widget.value != value:  # type: ignore[attr-defined]
                widget.value = value  # type: ignore[attr-defined]
            _apply_validation(view, node)
        elif node.type == 'Button':
            view.set_enabled(node.is_valid)  # type: ignore[attr-defined]
        if node.type in CONTAINERS or node.type == 'Button':
            self._reconcile_children(node, view)

    def _reconcile_children(self, node: Any, view: ui.element) -> None:
        """Keep views of retained child nodes, build new ones, and restore declared order."""
        wanted = _child_nodes(node)
        for child in wanted:
            if child not in self.views:
                with view:
                    self._build(child)
        for index, child in enumerate(wanted):
            self.views[child].move(view, target_index=index)
        keep = {id(self.views[c]) for c in wanted}
        for element in list(view.default_slot.children):
            if id(element) not in keep and hasattr(element, '_a2ui_node'):
                self._forget(element._a2ui_node)
                element.delete()

    def _destroy(self, node: Any) -> None:
        view = self.views.get(node)
        if view is not None:
            self._forget(node)
            if not view.is_deleted:
                view.delete()

    def _forget(self, node: Any) -> None:
        view = self.views.pop(node, None)
        if view is not None:
            for sub in getattr(view, '_a2ui_subs', []):
                sub.unsubscribe()
            view._a2ui_subs = []  # type: ignore[attr-defined]
