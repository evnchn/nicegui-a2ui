"""a2ui_core: an interpolated formatString resolves once but does not re-fire when the data changes."""
from a2ui.core.basic_catalog import BasicCatalog
from a2ui.core.processing import MessageProcessor
from a2ui.core.resolution import DataContext

C = 'https://a2ui.org/specification/v1_0/catalogs/basic/catalog.json'
CASES = [('plain @path', {'@path': '/x'}),
         ('formatString ${/x}', {'@call': 'formatString', 'args': {'value': 'x=${/x}'}}),
         ('formatString @path arg', {'@call': 'formatString', 'args': {'value': {'@path': '/x'}}})]

for label, expr in CASES:  # fresh surface per expression, x starts at 1 and is set to 2
    p = MessageProcessor([BasicCatalog('1.0')])
    p.process_messages([{'version': '1.0', 'createSurface': {'surfaceId': 's', 'catalogId': C, 'dataModel': {'x': 1},
                         'components': [{'id': 'root', 'component': 'Text', 'text': 'r'}]}}])
    surface = p.model.get_surface('s')
    got: list = []
    sub = DataContext(surface, path='/').subscribe_dynamic_value(expr, got.append)
    surface.data_model.set('/x', 2)
    print(f'{label:24} initial={sub.value!r:6} after /x=2 -> callbacks={got}')
