"""Behaviour the upstream conformance cases do not cover."""
from typing import Any

import pytest
from a2ui.core.basic_catalog import BasicCatalog
from a2ui.core.processing import MessageProcessor
from nicegui import ui
from nicegui.testing import User

from nicegui_a2ui import A2uiSurface

CATALOG = 'https://a2ui.org/specification/v1_0/catalogs/basic/catalog.json'
REQUIRED = [{'condition': {'@path': '/ok'}, 'message': 'Required'}]
HOSTILE = '<img src=x onerror=alert(1)> " :label=alert(1)'


async def render(user: User, component: dict, data: dict) -> tuple[MessageProcessor, ui.element]:
    """Render one component as the root; return the processor and the root view."""
    processor = MessageProcessor([BasicCatalog('1.0')], action_handler=lambda action: None)
    holder: dict[str, A2uiSurface] = {}

    @ui.page('/')
    def page() -> None:
        holder['surface'] = A2uiSurface(processor, 's')

    await user.open('/')
    processor.process_messages([
        {'version': '1.0', 'createSurface': {'surfaceId': 's', 'catalogId': CATALOG, 'dataModel': data}},
        {'version': '1.0', 'updateComponents': {'surfaceId': 's', 'components': [
            {'id': 'root', **component}, {'id': 'caption', 'component': 'Text', 'text': 'Go'}]}},
    ])
    holder['surface'].sync()
    return processor, holder['surface'].default_slot.children[0]


def set_data(processor: MessageProcessor, path: str, value: Any) -> None:
    processor.process_messages([{'version': '1.0', 'updateDataModel': {'surfaceId': 's', 'path': path, 'value': value}}])


@pytest.mark.parametrize('variant, kind', [
    (None, 'text'), ('shortText', 'text'), ('obscured', 'password'), ('longText', 'textarea'), ('number', 'number')])
async def test_text_field_variant(user: User, variant: str | None, kind: str) -> None:
    component = {'component': 'TextField', 'label': 'L', 'value': {'@path': '/v'}, **({'variant': variant} if variant else {})}
    _, view = await render(user, component, {'v': '1'})
    assert view.props['type'] == kind


async def test_choice_picker_defaults_to_single_choice(user: User) -> None:
    component = {'component': 'ChoicePicker', 'options': [{'label': 'A', 'value': 'a'}, {'label': 'B', 'value': 'b'}],
                 'value': {'@path': '/v'}}
    await render(user, component, {'v': ['a']})
    assert next(iter(user.find(marker='a2ui-root').elements)).__class__ is ui.radio


async def test_slider_keeps_a_maximum_of_zero(user: User) -> None:
    await render(user, {'component': 'Slider', 'min': -10, 'max': 0, 'value': {'@path': '/v'}}, {'v': -5})
    assert next(iter(user.find(ui.slider).elements)).props['max'] == 0


@pytest.mark.parametrize('component, value', [
    ({'component': 'TextField', 'label': 'L'}, 'x'),
    ({'component': 'DateTimeInput', 'label': 'L', 'enableDate': True}, '2025-01-01'),
    ({'component': 'CheckBox', 'label': 'L'}, False),
    ({'component': 'Slider', 'label': 'L', 'max': 10}, 3),
    ({'component': 'ChoicePicker', 'label': 'L', 'options': [{'label': 'A', 'value': 'a'}]}, ['a']),
    ({'component': 'ChoicePicker', 'label': 'L', 'variant': 'multipleSelection', 'options': [{'label': 'A', 'value': 'a'}]}, ['a']),
])
async def test_failing_check_shows_on_every_input(user: User, component: dict, value: Any) -> None:
    processor, view = await render(user, {**component, 'value': {'@path': '/v'}, '@checks': REQUIRED}, {'v': value, 'ok': False})
    assert view.tag in {'q-field', 'nicegui-input', 'nicegui-select'}, f'{view.tag} cannot show an error message'
    assert view.props['error'] is True and view.props['error-message'] == 'Required'
    set_data(processor, '/ok', True)
    assert view.props['error'] is False


async def test_failing_check_disables_button(user: User) -> None:
    component = {'component': 'Button', 'child': 'caption', 'action': {'event': {'name': 'go'}}, '@checks': REQUIRED}
    processor, view = await render(user, component, {'ok': False})
    assert not view.enabled
    set_data(processor, '/ok', True)
    assert view.enabled


async def test_agent_text_stays_a_plain_string(user: User) -> None:
    component = {'component': 'Slider', 'label': HOSTILE, 'max': 10, 'value': {'@path': '/v'},
                 '@checks': [{'condition': {'@path': '/ok'}, 'message': HOSTILE}]}
    _, view = await render(user, component, {'v': 1, 'ok': False})
    assert view.props['label'] == view.props['error-message'] == HOSTILE
    assert ':label' not in view.props
