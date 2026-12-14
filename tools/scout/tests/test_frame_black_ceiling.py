"""ЧЁРНЫЙ ПОТОЛОК В КАДРЕ — брак сторожа (`frame_qa.ceiling_finding`, пороги `data/flat3d/frame-qa-rules.json: ceiling`): по самому кадру, какой бы ни была причина.
Blender не нужен: решение — чистая функция; съёмку лучами проверяет сторож на машине рендера.
python tools/scout/tests/test_frame_black_ceiling.py"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'cycles_probe'))
import frame_qa as Q  # noqa: E402

fails = []


def check(name, cond):
    print(('OK   ' if cond else 'FAIL ') + name)
    if not cond:
        fails.append(name)


R = Q.load_rules()
check('чёрный потолок — брак', (Q.ceiling_finding([True] * 200, R) or {}).get('level') == 'brak')
check('треть потолка чёрная — тоже брак', Q.ceiling_finding([True] * 70 + [False] * 130, R) is not None)
check('светлый потолок — чисто', Q.ceiling_finding([False] * 200, R) is None)
check('потолка в кадре почти нет — не судим', Q.ceiling_finding([True] * 5, R) is None)
ev = Q.evaluate_frame({}, {}, {}, {}, lambda r, s: 0.0, R, ceil=[True] * 100)
check('вердикт кадра — brak, и ворота публикации его не пропускают', ev['verdict'] == 'brak' and [b['code'] for b in Q.blocking(ev, R)] == ['BLACK_CEILING'])
check('светлый потолок вердикт не портит', Q.evaluate_frame({}, {}, {}, {}, lambda r, s: 0.0, R, ceil=[False] * 100)['verdict'] == 'ok')
print('итог: ' + ('чисто' if not fails else f'упало {len(fails)}'))
raise SystemExit(1 if fails else 0)
