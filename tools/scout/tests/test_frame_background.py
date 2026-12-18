"""ФОН В КАДРЕ — брак сторожа (`frame_qa.background_finding`, порог `data/flat3d/frame-qa-rules.json: background`): по самому кадру, какой бы ни была причина
(T-20261217-z68-foto-kontur, e089-hall C1: справа за углом голубой фон). Blender не нужен: решение — чистая функция; долю кода 0 в маске считает сторож на машине рендера.
python tools/scout/tests/test_frame_background.py"""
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
check('порог в правилах — 0,5 %', R['background']['brakShare'] == 0.005)
check('4,3 % фона (расчёт по e089 C1 salad3) — брак с причиной', (Q.background_finding(0.043, R) or {}).get('level') == 'brak' and 'фон' in Q.background_finding(0.043, R)['why'])
check('ровно 0,5 % — брак', Q.background_finding(0.005, R) is not None)
check('0,19 % (худшая из 50 готовых масок) — чисто', Q.background_finding(0.0019, R) is None)
check('0 % — чисто', Q.background_finding(0.0, R) is None)
check('доля не измерена (нет маски) — не судим', Q.background_finding(None, R) is None)
check('правила без блока — не судим', Q.background_finding(0.5, {}) is None)
ev = Q.evaluate_frame({}, {}, {}, {}, lambda r, s: 0.0, R, bg=0.043)
check('вердикт кадра — brak, и ворота публикации его не пропускают', ev['verdict'] == 'brak' and [b['code'] for b in Q.blocking(ev, R)] == ['BACKGROUND_IN_FRAME'])
check('чистый кадр вердикт не портит', Q.evaluate_frame({}, {}, {}, {}, lambda r, s: 0.0, R, bg=0.0)['verdict'] == 'ok')
print('итог: ' + ('чисто' if not fails else f'упало {len(fails)}'))
raise SystemExit(1 if fails else 0)
