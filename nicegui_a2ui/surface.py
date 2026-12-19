"""Render an A2UI surface with NiceGUI elements.

State, validation and data binding live in upstream ``a2ui_core`` (MessageProcessor, NodeResolver).
This module only maps the resolved ``ComponentNode`` tree onto NiceGUI elements and keeps them in sync.
"""
from __future__ import annotations

from typing import Any, Callable

from a2ui.core.processing import MessageProcessor
from a2ui.core.resolution import NodeResolver, ResolvedBinding, is_component_node, is_writable
from nicegui import ui

# A2UI component type -> NiceGUI container factory. Leaf types are handled in `_build_leaf`.
CONTAINERS: dict[str, Callable[[], ui.element]] = {
    'Column': ui.column,
    'Row': ui.row,
    'Card': ui.card,
}
LEAVES = {'Text', 'Button', 'TextField'}


def _value(raw: Any) -> Any:
    return raw.value if isinstance(raw, ResolvedBinding) else raw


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
            view = CONTAINERS[node.type]()
        elif node.type in LEAVES:
            view = self._build_leaf(node)
        else:
            view = ui.element('div')
        view._a2ui_node = node  # type: ignore[attr-defined]
        view.props.update({'data-a2ui-id': node.component_id, 'data-a2ui-type': node.type, 'data-a2ui-state': node.state})
        view.mark(f'a2ui-{node.component_id}')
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
            return ui.button(on_click=lambda n=node: self._invoke(n))
        # TextField: user input writes through the writable binding; core then re-emits dependents.
        field = ui.input(label=str(_value(node.props.get('label')) or ''), value=_value(node.props.get('value')) or '')
        field.on_value_change(lambda e, n=node: self._write(n, 'value', e.value))
        _apply_validation(field, node)
        return field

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
        elif node.type == 'TextField':
            value = _value(node.props.get('value')) or ''
            if view.value != value:  # type: ignore[attr-defined]
                view.value = value  # type: ignore[attr-defined]
            _apply_validation(view, node)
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
