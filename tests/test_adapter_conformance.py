"""Run upstream A2UI `core/adapter_conformance.yaml` (render_surface) cases against the NiceGUI adapter.

The view tree is read back from the NiceGUI elements (props, label text, input value), never from the
a2ui_core node tree, and interactions go through NiceGUI's simulated user (click / type).
Cases that need components or assertions outside this slice are skipped with the reason.
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from a2ui.core.basic_catalog import BasicCatalog
from a2ui.core.catalog import FunctionImplementation
from a2ui.core.processing import MessageProcessor
from nicegui import ui
from nicegui.testing import User

from nicegui_a2ui import A2uiSurface
from nicegui_a2ui.surface import CONTAINERS, LEAVES, widget_of

UPSTREAM = Path(__file__).parent.parent / 'a2ui-upstream'
CASES = yaml.safe_load((UPSTREAM / 'conformance/core/adapter_conformance.yaml').read_text())

def _outbound_schema() -> Any:
    """Validator for v1.0 renderer-to-agent envelopes, resolving the spec's relative $refs from disk."""
    import json

    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource
    folder = UPSTREAM / 'specification/v1_0/json'
    docs = {p.name: json.loads(p.read_text()) for p in folder.glob('*.json')}
    registry = Registry().with_resources(
        [(doc.get('$id', name), Resource.from_contents(doc)) for name, doc in docs.items()] +
        [(name, Resource.from_contents(doc)) for name, doc in docs.items()])
    return Draft202012Validator(docs['renderer_to_agent.json'], registry=registry)


OUTBOUND_SCHEMA = _outbound_schema()
SUPPORTED_TYPES = set(CONTAINERS) | LEAVES
SUPPORTED_OPS = {'process_messages', 'user_input', 'user_gesture', 'unmount_surface'}
SUPPORTED_EXPECT = {'expectViewTree', 'expectDataModel', 'expectActions', 'expectOutbound',
                    'expectSurfaceRemoved', 'expectActiveSubscriptions', 'expectSameViewIdentity'}


def _test_catalog():
    """Basic catalog plus the `incrementCounter` test function the harness guide asks adapters to register."""
    def inc(args: dict, ctx: Any = None, _sig: Any = None) -> None:
        path = args.get('path', '/count')
        ctx.data_model.set(path, (ctx.data_model.get(path) or 0) + args.get('step', 1))

    catalog = copy.copy(BasicCatalog('1.0'))
    catalog.functions = dict(catalog.functions or {})
    catalog.functions['incrementCounter'] = FunctionImplementation(
        name='incrementCounter', return_type='void',
        schema={'type': 'object', 'properties': {'path': {'type': 'string'}, 'step': {'type': 'number'}}},
        execute=inc,
    )
    return catalog


def _component_types(case: dict) -> set[str]:
    types: set[str] = set()
    for step in case['steps']:
        for msg in step.get('messages', []):
            for body in msg.values():
                if isinstance(body, dict):
                    types |= {c['component'] for c in body.get('components', [])}
    return types


def _skip_reason(case: dict) -> str | None:
    if case.get('catalogs') or case.get('strictMode') is not None:
        return 'inline catalogs / strictMode not in slice'
    missing = _component_types(case) - SUPPORTED_TYPES
    if missing:
        return f'components not in slice: {sorted(missing)}'
    for step in case['steps']:
        if step['op'] not in SUPPORTED_OPS:
            return f'op not in slice: {step["op"]}'
        extra = {k for k in step if k.startswith('expect')} - SUPPORTED_EXPECT
        if extra:
            return f'assertions not in slice: {sorted(extra)}'
    return None


def view_tree(element: ui.element) -> list[dict]:
    """Rendered A2UI views below `element`, read from NiceGUI element state."""
    out = []
    for child in element.default_slot.children:
        if 'data-a2ui-id' not in child.props:
            out.extend(view_tree(child))
            continue
        node: dict[str, Any] = {'id': child.props['data-a2ui-id'], 'type': child.props['data-a2ui-type'],
                                'state': child.props['data-a2ui-state']}
        widget = widget_of(child)
        if isinstance(widget, (ui.checkbox, ui.slider, ui.select)):
            node['value'] = widget.value
        if isinstance(widget, ui.radio):
            node['value'] = [] if widget.value is None else [widget.value]
        if isinstance(child, ui.separator):
            node['axis'] = 'vertical' if child.props.get('vertical') else 'horizontal'
        if isinstance(child, ui.label):
            node['text'] = child.text
        if isinstance(child, ui.input):
            node['value'] = child.value
        if 'data-a2ui-validation' in child.props:
            node['isValid'] = not child.props.get('error')
            node['validationErrors'] = child.props['error-message'].split('\n') if child.props.get('error') else []
            node['validationResults'] = child.props.get('data-a2ui-validation', [])
            node['hints'] = [h for h in child.props.get('hint', '').split('\n') if h]
        node['children'] = view_tree(child)
        out.append(node)
    return out


def assert_subset(expected: Any, actual: Any, path: str = '', exact: bool = False) -> None:
    if isinstance(expected, dict) and expected == {'$match': 'any'}:
        assert actual is not None, path
    elif isinstance(expected, dict):
        assert isinstance(actual, dict), f'{path}: expected object, got {actual!r}'
        if exact:
            assert set(actual) == set(expected), f'{path}: keys {sorted(actual)} != {sorted(expected)}'
        for key, value in expected.items():
            if key == 'children':
                assert len(actual.get('children', [])) == len(value), f'{path}/children: {actual.get("children")}'
            assert key in actual, f'{path}: missing {key!r} in {actual!r}'
            assert_subset(value, actual[key], f'{path}/{key}', exact)
    elif isinstance(expected, list):
        assert isinstance(actual, list) and len(actual) == len(expected), f'{path}: {actual!r} != {expected!r}'
        for i, (e, a) in enumerate(zip(expected, actual)):
            assert_subset(e, a, f'{path}/{i}', exact)
    else:
        assert actual == expected, f'{path}: {actual!r} != {expected!r}'


def send_input(user: User, target: str, value: Any) -> None:
    """Write `value` through the rendered control the way a person (or the browser) would."""
    interaction = user.find(marker=f'a2ui-{target}')
    widget = next(iter(interaction.elements))
    if isinstance(widget, ui.input):
        interaction.clear().type(str(value))
    elif isinstance(widget, ui.checkbox):
        if widget.value != value:
            interaction.click()
    elif isinstance(widget, ui.radio):  # click the option's label
        interaction.target = widget.options[value[0]]
        interaction.click()
    elif isinstance(widget, ui.slider):  # the event q-slider emits on drag
        interaction.trigger('update:model-value', value)
    else:
        raise TypeError(f'no input path for {type(widget).__name__}')


def find_view(surface: A2uiSurface, address: str) -> ui.element:
    """Resolve a node path like `root/children/0` against rendered elements."""
    tree_root = [e for e in surface.default_slot.children if 'data-a2ui-id' in e.props][0]
    element = tree_root
    parts = address.split('/')[1:]
    while parts:
        key = parts.pop(0)
        kids = _a2ui_children(element)
        element = kids[int(parts.pop(0))] if key == 'children' else kids[0]
    return element


def _a2ui_children(element: ui.element) -> list[ui.element]:
    out = []
    for child in element.default_slot.children:
        out.extend([child] if 'data-a2ui-id' in child.props else _a2ui_children(child))
    return out


# Upstream a2ui_core gap (pinned 11eeb90, still on main 2026-12-19): a formatString whose `value` interpolates
# `${...}` resolves once but never re-fires when the data changes; `{"@path": ...}` arguments do re-fire.
# Repro: docs/core-gap-formatstring.md. These cases run in full as strict xfail (so an upstream fix turns them
# red here), plus a variant that drops only the `text` checks on those interpolated Text nodes.
CORE_GAP = 'a2ui_core: formatString ${...} interpolation is not reactive'
CORE_GAP_CASES = {'dynamic_repeater_list_insert_delete_reorder_and_index',
                  'two_way_binding_inputs_checkbox_choice_slider_datetime'}


def _interpolated_ids(case: dict) -> set[str]:
    ids = set()
    for step in case['steps']:
        for msg in step.get('messages', []):
            for body in msg.values():
                for comp in body.get('components', []) if isinstance(body, dict) else []:
                    text = comp.get('text')
                    if isinstance(text, dict) and text.get('@call') == 'formatString' and '${' in str(text.get('args')):
                        ids.add(comp['id'])
    return ids


def _drop_text(tree: dict, ids: set[str]) -> dict:
    out = {k: v for k, v in tree.items() if not (k == 'text' and tree.get('id') in ids)}
    if 'children' in tree:
        out['children'] = [_drop_text(c, ids) for c in tree['children']]
    return out


PARAMS = []
for _case in CASES:
    if _case['name'] in CORE_GAP_CASES:
        PARAMS.append(pytest.param(_case, False, id=_case['name'], marks=pytest.mark.xfail(reason=CORE_GAP, strict=True)))
        PARAMS.append(pytest.param(_case, True, id=_case['name'] + '[minus-core-gap]'))
    else:
        PARAMS.append(pytest.param(_case, False, id=_case['name']))


@pytest.mark.parametrize('case, minus_core_gap', PARAMS)
async def test_case(user: User, case: dict, minus_core_gap: bool) -> None:
    if minus_core_gap:
        ids = _interpolated_ids(case)
        case = copy.deepcopy(case)
        for step in case['steps'][1:]:  # the first render is correct; the gap starts at the first data change
            if step.get('expectViewTree'):
                step['expectViewTree'] = _drop_text(step['expectViewTree'], ids)
    reason = _skip_reason(case)
    if reason:
        pytest.skip(reason)

    actions: list[dict] = []
    processor = MessageProcessor([_test_catalog()], action_handler=actions.append)
    holder: dict[str, A2uiSurface] = {}

    @ui.page('/')
    def page() -> None:
        holder['surface'] = A2uiSurface(processor, 'adapter_surface')

    await user.open('/')
    surface = holder['surface']
    identities: dict[str, ui.element] = {}

    for index, step in enumerate(case['steps']):
        where = f'step {index} ({step["op"]})'
        actions.clear()
        if step['op'] == 'process_messages':
            processor.process_messages(copy.deepcopy(step['messages']))
            surface.sync()
        elif step['op'] == 'user_input':
            send_input(user, step['targetNode'], step['inputValue'])
        elif step['op'] == 'user_gesture':
            user.find(marker=f'a2ui-{step["targetNode"]}').click()
        elif step['op'] == 'unmount_surface':
            surface.unmount()

        if 'expectViewTree' in step:
            trees = view_tree(surface)
            if step['expectViewTree'] is None:
                assert trees == [], where
            else:
                assert len(trees) == 1, f'{where}: {trees}'
                assert_subset(step['expectViewTree'], trees[0], where)
        if 'expectDataModel' in step:
            data = processor.model.get_surface('adapter_surface').data_model.get('/')
            assert_subset(step['expectDataModel'], data, f'{where} data')
        if 'expectActions' in step:
            got = [{k: a.get(k) for k in ('name', 'surfaceId', 'sourceComponentId', 'context')} for a in actions]
            assert_subset(step['expectActions'], got, f'{where} actions')
        if 'expectOutbound' in step:
            outbound = [{'version': '1.0', 'action': a} for a in actions]
            for envelope in outbound:
                OUTBOUND_SCHEMA.validate(envelope)
            assert_subset(step['expectOutbound'], outbound, f'{where} outbound', exact=True)
        if step.get('expectSurfaceRemoved'):
            assert processor.model.get_surface('adapter_surface') is None, where
            assert view_tree(surface) == [], where
        if 'expectActiveSubscriptions' in step:
            assert surface.active_subscriptions == step['expectActiveSubscriptions'], where
        for address in step.get('expectSameViewIdentity', []):
            assert address in identities, f'{where}: {address} did not exist before the step'
            assert find_view(surface, address) is identities[address], f'{where}: {address} remounted'
        for address in _known_addresses(surface):
            identities[address] = find_view(surface, address)


def _known_addresses(surface: A2uiSurface) -> list[str]:
    roots = [e for e in surface.default_slot.children if 'data-a2ui-id' in e.props]
    if not roots:
        return []
    out = ['root']
    stack = [('root', roots[0])]
    while stack:
        address, element = stack.pop()
        for i, child in enumerate(_a2ui_children(element)):
            out.append(f'{address}/children/{i}')
            stack.append((f'{address}/children/{i}', child))
    return out
