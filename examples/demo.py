"""Fake agent: replays an NDJSON file (default contact_form.ndjson) one message at a time, then answers `submit`.

Usage: python examples/demo.py [PORT] [FILE.ndjson]
"""
import asyncio
import json
import sys
from pathlib import Path

from a2ui.core.basic_catalog import BasicCatalog
from a2ui.core.processing import MessageProcessor
from nicegui import ui

from nicegui_a2ui import A2uiSurface

FILE = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).parent / 'contact_form.ndjson'
LINES = FILE.read_text().splitlines()


@ui.page('/')
async def page() -> None:
    def on_action(action: dict) -> None:
        print('OUTBOUND', json.dumps(action), flush=True)
        name = action.get('context', {}).get('name')
        processor.process_messages([{'version': '1.0', 'updateDataModel': {
            'surfaceId': 'demo', 'path': '/status', 'value': f'Agent got submit from {name}.'}}])

    processor = MessageProcessor([BasicCatalog('1.0')], action_handler=on_action)
    surface = A2uiSurface(processor, 'demo')
    await ui.context.client.connected()  # stream over the websocket, not into the first HTML response
    for line in LINES:  # stream: each message renders as it arrives
        await asyncio.sleep(0.3)
        processor.process_messages([json.loads(line)])
        surface.sync()


if __name__ in {'__main__', '__mp_main__'}:
    ui.run(port=int(sys.argv[1]) if len(sys.argv) > 1 else 8080, show=False, reload=False, title='nicegui-a2ui demo')
