"""Геометрия комнат результата /try для снимков косых стен: `result.json` → `[{id, kind, w, d, openings, poly, poly_openings, annexes}]`.
Те же шаги, что у сборщика (`trial_bundle.core_geometry` → `shell_of` → `with_poly`), без мебели и сети.
    ~/venvs/scout/bin/python tools/flat3d/poly-snap/dump_geo.py <result.json> <out.json> [kind,kind]"""
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'scout'))
sys.path.insert(0, os.path.join(ROOT, 'services', 'planner-solver'))
import trial_bundle as TB  # noqa: E402
import trial_room as TR  # noqa: E402

res = json.load(open(sys.argv[1], encoding='utf-8'))
kinds = set((sys.argv[3] if len(sys.argv) > 3 else 'living,bedroom').split(','))
cfg = TR.rules()
out = []
for panel in res['panels']:
    for room in panel['rooms']:
        if room['kind'] not in kinds:
            continue
        try:
            geo = TB.core_geometry(panel, room, cfg)
        except TR.Refusal as e:
            print(room['id'], room['kind'], 'REFUSED', e.code)
            continue
        full = {'w': geo['w'], 'd': geo['d'], 'openings': geo['openings']}
        full['openings'], ax = TB.shell_of(panel, room, full, cfg)
        ax = TB.with_poly(panel, room, full, cfg, ax)
        full.update(id=room['id'], kind=room['kind'], annexes=ax)
        out.append(full)
        print(room['id'], room['kind'], 'core', full['w'], full['d'], 'poly', len(full.get('poly') or []), 'edge openings', len(full.get('poly_openings') or []))
json.dump(out, open(sys.argv[2], 'w', encoding='utf-8'), ensure_ascii=False)
