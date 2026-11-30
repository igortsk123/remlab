"""П11т СНЯТ (T-v98-p11t-snyat; слово директора 29.11: мерка суженного П11т v98 — верных 0 из ≥ 3 на 15 шкафных). Тест на ОТСУТСТВИЕ: имя файла прежнее (его зовёт ci.yml, job planner).
Проверяет: ключа p11t в storozh_rules.json нет; функций with_p11t / p11t_sheet / _p11t_module в storozh нет; сторож П11т не зовёт (в коде нет ссылок на tolshchina);
with_walls не кладёт привязку fit.json и папку наложения; справки «П11т» и поля «толщина_стен» в исходе нет — и при подложенном ключе p11t.enabled; −контроль: проверка ловит справку «П11т», если её подложить.
Синтетика, $0, без сети; временное — TemporaryDirectory (убирается). Запуск: python tools/floorplan/etazhi/test_p11t_tolshchina.py"""
import json
import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
for _name in ('nc_eval', 'neutral_names', 'words_on_sheet', 'vetka_a_eval', 'vetka_a_cmp_bd'):      # модули чужих папок: в CI их нет, этим проверкам они не нужны
    sys.modules.setdefault(_name, types.ModuleType(_name))
os.environ['SB_RULES'] = HERE + '/storozh_rules.json'      # правила — свои, из репо
os.environ['LABELS_SRC'] = 'labels5'
import storozh as S  # noqa: E402

fails = []
n = 0


def check(name, ok, info=''):
    global n
    n += 1
    print(('OK    ' if ok else 'КРАСНЫЙ ') + name + ((' — ' + str(info)) if info else ''))
    if not ok:
        fails.append(name)


def dump(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, default=str)


def res0():
    return {'лист': 'x', 'вар': 'b', 'модель': 'opus', 'класс': 'с подписями'}


BASE_INFO = [('П4', 'сумма комнат вне полосы (синтетика)')]
raw_rules = open(HERE + '/storozh_rules.json', encoding='utf-8').read()
src = open(HERE + '/storozh.py', encoding='utf-8').read()

check('A1 в правилах нет ключа p11t (ни в разобранных, ни в тексте файла)', 'p11t' not in S.RULES and 'p11t' not in raw_rules.lower())
check('A2 в storozh нет with_p11t / p11t_sheet / _p11t_module', not any(hasattr(S, x) for x in ('with_p11t', 'p11t_sheet', '_p11t_module')))
check('A3 сторож П11т не зовёт: в storozh.py нет «tolshchina», «p11t», «П11т»', not any(w in src.lower() for w in ('tolshchina', 'p11t', 'п11т')))

with tempfile.TemporaryDirectory(prefix='p11t-snyat-') as tmp:
    od = os.path.join(tmp, 'overlay')
    os.makedirs(od)
    with open(os.path.join(od, 'walls.csv'), 'w', encoding='utf-8') as f:
        f.write('стена,длина_px,класс\ne1,1200,на линии\n')
    json.dump({'scale_px_per_unit_cm': 1.5, 'shift_px': [80, 80], 'rot_deg': 0.0, 'flipy': False}, open(os.path.join(od, 'fit.json'), 'w', encoding='utf-8'))
    ov = S.with_walls({'на_линии': 0.9}, od)
    check('A4 with_walls: стены читаются, привязки fit.json и папки наложения в ov нет', bool(ov.get('стены')) and 'fit' not in ov and 'каталог_наложения' not in ov, sorted(ov))
    old = S.RULES
    S.RULES = dict(old, p11t={'enabled': True})                 # подложили старый выключатель: код его больше не читает
    try:
        ov_inj = S.with_walls({'на_линии': 0.9}, od)
        res_inj = res0()
        out_inj = S.finish(res_inj, [], list(BASE_INFO), 'легло')
    finally:
        S.RULES = old
    check('A5 подложенный p11t.enabled ни на что не влияет: ov и исход как без него', dump(ov_inj) == dump(ov) and dump(out_inj) == dump(S.finish(res0(), [], list(BASE_INFO), 'легло')))

out = S.finish(res0(), [], list(BASE_INFO), 'легло')
res_chk = res0()
S.finish(res_chk, [], list(BASE_INFO), 'легло')
check('A6 исход: справки «П11т» нет, поля «толщина_стен» нет, прежняя справка на месте',
      'П11т' not in dump(out) and 'толщина_стен' not in res_chk and 'П4' in out['справка'], out['справка'])
fake = S.finish(res0(), [], list(BASE_INFO) + [('П11т', 'подозрение: мебель — w1: x')], 'легло')
check('A7 −контроль: проверка ловит справку «П11т», если её подложить (A6 не пустая)', 'П11т' in dump(fake) and 'П11т' not in dump(out))

import importlib.util  # noqa: E402
check('A8 модуля замера толщины нет: файла tolshchina.py в папке нет, импортировать нечего',
      not os.path.exists(HERE + '/tolshchina.py') and importlib.util.find_spec('tolshchina') is None)

print('\nпроверок %d, красных %d' % (n, len(fails)))
sys.exit(1 if fails else 0)
