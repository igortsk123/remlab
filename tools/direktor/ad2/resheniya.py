#!/usr/bin/env python3
"""AD2-5 · п. 5: ЖУРНАЛ САМОСТОЯТЕЛЬНЫХ РЕШЕНИЙ и РЕЖИМЫ ПУНКТОВ (владелец TG 8045/8047, советник 18.12 §149; plan-ad2-5.md).

Журнал — `~/.local/state/remlab/ad2/resheniya.jsonl` (AD2_RESHENIYA) + событие history `reshenie.ad2`: строка на решение —
время, пункт, что решил, почему (правило), на основании чего (SHA, строка хода, статус выкладки), откат (как вернуть / «не откатывается»),
тень или действие. В сводку — одна строка «🤖 решений за обход: N (…)».
Режимы — `~/.local/state/remlab/ad2/rezhimy.json` (AD2_REZHIMY): пункт → off | ten | predlozhenie | vkl. По умолчанию всё «ten», кроме PO_UMOLCHANIYU (workers_v2, napravleniya6 — vkl с 26.12)
(ночь 18→19.12 — только тень). Включает директор: `resheniya.py vklyuchit p1 predlozhenie --osnovanie "TG …"` — время включения
пишется в журнал решений и строкой в журнал испытания (hod.txt задачи): советник §149 — итоги суток делятся на «до» и «после».

    python resheniya.py vklyuchit p1 predlozhenie --osnovanie "директор 18.12 …"     python resheniya.py rezhimy
"""
import argparse
import collections
import json
import os
import sys
import uuid
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import store as s  # noqa: E402

PUNKTY = {'p1': 'прогресс', 'p2': 'зависшие и указания', 'p3': 'контроль указаний', 'p4': 'восстановление', 'p5': 'журнал решений', 'p6': 'этап выкладки',
          'workers_v2': 'рабочие и сторожа кодом (Z76)',
          'svodka_gotovoe': 'готовое в сводке — один раз',
          'budilnik_v1': 'журнал задач: эпизоды и будильник директору (T-20261223-zhurnal-budilnik)',
          'budilnik_vladelcu': 'будильник: беда «оплата» владельцу ботом машины, мимо директора (вне плана Astra-2; по умолчанию выключено)'}   # круг 2 Astra А7: режим зарегистрирован — vklyuchit его не стирает, off не становится ten
REZHIMY = ('off', 'ten', 'predlozhenie', 'vkl')
PUNKTY['svodka_napravleniya'] = 'сводка владельцу по направлениям (план советника 23.12, шаг 3)'     # по умолчанию тень: текст владельцу прежний
PUNKTY['napravleniya6'] = 'сводка владельцу строго по 6 направлениям из шапки glavnye-zadachi.txt + 9-е поле реестра (TG 5841; план r6-ad2-napravleniya-plan.md)'   # по умолчанию vkl (PO_UMOLCHANIYU); тень — vklyuchit … ten
PUNKTY['svodka_razbor'] = 'строка «Разбор 4 обходов» в сводке владельцу (план советника 23.12, шаг 4)'   # по умолчанию тень: владельцу ничего, строка — директору
# Режим пункта, которого НЕТ в файле rezhimy.json (директор Z118, 26.12: «включай vkl вместе с napravleniya6»): рабочие кодом и выпуск по 6 направлениям включены с этим коммитом.
# Записанное в файле — выше (vklyuchit … off|ten возвращает тень); битый файл и чужое значение — по-прежнему «ten» (безопасно).
PO_UMOLCHANIYU = {'workers_v2': 'vkl', 'napravleniya6': 'vkl'}
HOD = os.path.expanduser('~/remlab-logs/T-20261217-ai-director-2/hod.txt')


def boevoj_pod_pytest(p):
    """Тест пишет в БОЕВОЕ состояние (24.12, советник п. 8: тень сводки писала в живой svodka-gotovoe-ten.jsonl) — отказ, пока путь не задан переменной AD2_* или аргументом."""
    if os.environ.get('PYTEST_CURRENT_TEST') and os.path.abspath(p).startswith(os.path.expanduser('~/.local/state/remlab/')):
        raise RuntimeError(f'тест обращается к боевому пути {p}: задай AD2_*-переменную или путь (tmp_path)')
    return p


def put(imya, env):
    return os.environ.get(env) or boevoj_pod_pytest(os.path.expanduser(f'~/.local/state/remlab/ad2/{imya}'))


def rezhimy():
    try:
        r = json.load(open(put('rezhimy.json', 'AD2_REZHIMY'), encoding='utf-8'))
    except FileNotFoundError:
        return {p: PO_UMOLCHANIYU.get(p, 'ten') for p in PUNKTY}                  # файла режимов ещё нет — умолчания
    except (OSError, ValueError):
        return {p: 'ten' for p in PUNKTY}                                          # не читается / битый — всё «ten», как раньше (безопасно)
    if not isinstance(r, dict):                                                  # Z76 (Astra к1 п.9, A17): файл режимов — не словарь (список, строка, null) → всё «ten»
        return {p: 'ten' for p in PUNKTY}
    return {p: (r[p] if r.get(p) in REZHIMY else (PO_UMOLCHANIYU.get(p, 'ten') if p not in r else 'ten')) for p in PUNKTY}      # нет ключа — умолчание; чужое значение пункта («5», null, опечатка) — «ten», а не как есть


def zapisat(c, punkt, chto, pochemu, osnovanie, otkat, *, ten=None, now=None):
    """Одна строка журнала решений. ten — None: по режиму пункта (всё, кроме vkl/predlozhenie, — тень)."""
    s.check(punkt in PUNKTY and chto and pochemu, 'пункт, что и почему обязательны')
    if ten is None:
        ten = rezhimy()[punkt] in ('off', 'ten')
    z = dict(id=uuid.uuid4().hex[:12], vremya=(now or datetime.now(timezone.utc)).isoformat(timespec='seconds'), punkt=punkt,
             chto=chto, pochemu=pochemu, osnovanie=osnovanie, otkat=otkat, ten=bool(ten))
    os.makedirs(os.path.dirname(put('resheniya.jsonl', 'AD2_RESHENIYA')), exist_ok=True)
    with open(put('resheniya.jsonl', 'AD2_RESHENIYA'), 'a', encoding='utf-8') as f:
        f.write(json.dumps(z, ensure_ascii=False) + '\n')
    s.audit(c, 'reshenie.ad2', punkt, **z)
    return z


def schet(c, ot):
    """Решения с момента ot (UTC ISO): {пункт: число}, отдельно тень."""
    n = collections.Counter()
    for (d,) in c.execute("SELECT details FROM history WHERE kind='reshenie.ad2' AND at>=?", (ot,)):
        z = json.loads(d)
        n[('ten:' if z.get('ten') else '') + z['punkt']] += 1
    return n


def stroka_svodki(c, ot):
    n = schet(c, ot)
    dejstvij = {p: n[p] for p in PUNKTY if n[p]}
    teni = sum(v for k, v in n.items() if k.startswith('ten:'))
    if not dejstvij and not teni:
        return None
    chasti = [f'{PUNKTY[p]} {v}' for p, v in dejstvij.items()]
    return f'🤖 решений за обход: {sum(dejstvij.values())}' + (f' ({", ".join(chasti)})' if chasti else '') + (f' · в тени {teni}' if teni else '')


def vklyuchit(db, punkt, rezhim, osnovanie, *, hod=HOD):
    s.check(punkt in PUNKTY and rezhim in REZHIMY and osnovanie and osnovanie.strip(), 'пункт, режим и основание')
    r = rezhimy()
    bylo = r[punkt]
    r[punkt] = rezhim
    p = put('rezhimy.json', 'AD2_REZHIMY')
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(r, f, ensure_ascii=False)
    os.replace(p + '.tmp', p)
    with s.tx(db) as c:
        z = zapisat(c, 'p5', f'{punkt} ({PUNKTY[punkt]}): {bylo} → {rezhim}', 'включение пункта директором', osnovanie,
                    f'resheniya.py vklyuchit {punkt} {bylo}', ten=False)
    if hod:
        with open(hod, 'a', encoding='utf-8') as f:
            f.write(f"{datetime.now(timezone.utc).astimezone().strftime('%a %d.%m %H:%M')} AD2-5: ВКЛЮЧЕНИЕ {punkt} ({PUNKTY[punkt]}) "
                    f"{bylo} → {rezhim} — {osnovanie} (граница «до/после» для итогов суток)\n")
    return z


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    sub = a.add_subparsers(dest='cmd', required=True)
    v = sub.add_parser('vklyuchit'); v.add_argument('punkt', choices=list(PUNKTY)); v.add_argument('rezhim', choices=REZHIMY)
    v.add_argument('--osnovanie', required=True); v.add_argument('--db', default=os.path.expanduser('~/.local/state/remlab/ad2/ad2.sqlite'))
    sub.add_parser('rezhimy')
    x = a.parse_args()
    if x.cmd == 'vklyuchit':
        print(json.dumps(vklyuchit(x.db, x.punkt, x.rezhim, x.osnovanie), ensure_ascii=False))
    print(json.dumps(rezhimy(), ensure_ascii=False))
