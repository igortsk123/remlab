"""Мерка А2 «косые стены»: по всем результатам /try (`result.json`) коробка комнаты с `poly` и без (выключатель `poly.enabled`).
Прямые комнаты обязаны совпасть побайтно (−контроль); косые — получить контур (`poly`) или остаться как были, с причиной.
    ~/venvs/scout/bin/python tools/flat3d/poly-snap/mera_poly.py <папка с заданиями> [kind,kind]"""
import glob
import json
import os
import sys
from collections import Counter

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'scout'))
sys.path.insert(0, os.path.join(ROOT, 'services', 'planner-solver'))
import trial_bundle as TB  # noqa: E402
import trial_room as TR  # noqa: E402

base = sys.argv[1]
kinds = set((sys.argv[2] if len(sys.argv) > 2 else 'living,bedroom').split(','))
on = TR.rules()
off = dict(on, poly=dict(on['poly'], enabled=False))
cnt = Counter()
for path in sorted(glob.glob(os.path.join(base, '*', '*', 'result.json'))):
    try:
        res = json.load(open(path, encoding='utf-8'))
    except (OSError, ValueError):
        continue
    for panel in res.get('panels', []):
        for room in panel.get('rooms', []):
            if room.get('kind') not in kinds:
                continue
            try:
                geo = TB.core_geometry(panel, room, on)
            except TR.Refusal as e:
                cnt['refused:' + e.code] += 1
                continue
            cnt['rooms'] += 1
            outs = []
            for cfg in (off, on):
                full = {'w': geo['w'], 'd': geo['d'], 'openings': [dict(o) for o in geo['openings']]}
                try:
                    full['openings'], ax = TB.shell_of(panel, room, full, cfg)
                    ax = TB.with_poly(panel, room, full, cfg, list(ax))
                except TR.Refusal as e:
                    outs.append(None)
                    cnt['shell_refused:' + e.code] += 1
                    break
                outs.append(json.dumps([full, ax], sort_keys=True, ensure_ascii=False))
            if len(outs) < 2:
                continue
            if outs[0] == outs[1]:
                try:
                    true = bool(TR.ortho_frame(room['contour'], on).get('true'))
                except TR.Refusal:
                    true = False
                cnt['same:true_frame_no_poly' if true else 'same:straight'] += 1
            else:
                cnt['poly'] += 1
print(json.dumps(dict(cnt), ensure_ascii=False, sort_keys=True, indent=1))
