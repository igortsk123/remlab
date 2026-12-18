"""Помощники «вид двери» (dveri_min.py; их берут Ч1/Ч2/Ч6) и защита от возврата убранного правила «узкая дверь → минимум» (17.12.2026).
Запуск: python tools/floorplan/etazhi/tests/test_dveri_min.py"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dveri_min as DM  # noqa: E402
import plan_pravila as PP  # noqa: E402
import vhod_naruzhu as VN  # noqa: E402
import podgonka_proemov as PG  # noqa: E402

bad = []


def check(cond, msg):
    print(('ок: ' if cond else 'НЕ ОК: ') + msg)
    if not cond:
        bad.append(msg)


def plan(ops, units='m', s=1.0):
    """Три комнаты в ряд 4×4 м: A (0..4) — Комната 1, B (4..8) — Комната 2, C (8..12) — Санузел; наружная стена w_out (низ A, y=0)."""
    def sq(x0):
        return [[x0 * s, 0], [(x0 + 4) * s, 0], [(x0 + 4) * s, 4 * s], [x0 * s, 4 * s]]
    walls = [{'id': 'w_out', 'from': [0, 0], 'to': [4 * s, 0]},
             {'id': 'w_ab', 'from': [4 * s, 0], 'to': [4 * s, 4 * s]},
             {'id': 'w_bc', 'from': [8 * s, 0], 'to': [8 * s, 4 * s]}]
    return {'version': 'plan.v1', 'units': units, 'levels': [{'id': 'L0', 'walls': walls, 'openings': ops,
            'rooms': [{'id': 'A', 'name': 'Комната 1', 'polygon': sq(0)}, {'id': 'B', 'name': 'Комната 2', 'polygon': sq(4)},
                      {'id': 'C', 'name': 'Санузел', 'polygon': sq(8)}]}]}


def op(i, wall, off, w, t='door', s=1.0):
    return {'id': i, 'type': t, 'wall': wall, 'offset': off * s, 'width': w * s}


lv = plan([])['levels'][0]
check(DM.vid(lv, (2.0, 0.0), 1.0) == 'vhod', 'центр проёма на наружной стене комнаты A (касается одной) — вход')
check(DM.vid(lv, (4.0, 2.0), 1.0) == 'mezhkomnatnaya', 'стена между A и B — межкомнатная')
check(DM.vid(lv, (8.0, 2.0), 1.0) == 'sanuzel', 'стена между B и санузлом — санузел')
check(DM.vid(plan([], 'cm', 100)['levels'][0], (200.0 * 0.01, 0.0), 0.01) == 'vhod', 'единицы см: вид тот же')
check(DM.PRAVILA['min_m'] =={'vhod': 0.8, 'sanuzel': 0.6, 'mezhkomnatnaya': 0.7}, 'ширины стандартной двери по виду: вход 0,8 / санузел 0,6 / межкомнатная 0,7')

# защита от возврата: правила «узкая дверь → минимум» нет ни в модуле, ни в настройках, ни в плане правил
check(not hasattr(DM, 'primenit') and not hasattr(DM, 'storona'), 'dveri_min: функций primenit/storona нет (правило убрано)')
check(not any(k in DM.PRAVILA for k in ('enabled', 'uzhe_m', 'ne_dver_m', 'otstup_m', 'zazor_m')), 'dveri_min.json: выключателя и порогов правила нет')
check(not hasattr(PP, 'dveri_min'), 'plan_pravila не зовёт dveri_min (правило 3 убрано)')
src = plan([op('d1', 'w_out', 1.0, 0.35), op('d2', 'w_ab', 1.0, 0.4)])
raw = json.dumps(src, ensure_ascii=False, sort_keys=True)
VN.PRAVILA['enabled'] = False                                               # Ч6 (вход наружу) пишет opens_to — здесь проверяем только, что узкие двери не тронуты
PG.PRAVILA['enabled'] = False                                               # подгонка проёмов (17.12) подтягивает узкие к стандарту — у неё свой тест
p, h, _s, _n = PP.primenit(src)
check(json.dumps(p, ensure_ascii=False, sort_keys=True) == raw, 'plan_pravila.primenit: узкие двери 0,35 и 0,4 м остались как были')

print('ИТОГ:', 'всё ок' if not bad else 'ЕСТЬ ОШИБКИ (%d)' % len(bad))
sys.exit(1 if bad else 0)
