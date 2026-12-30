#!/usr/bin/env python3
"""Z180-ochered-s13: основная копия /home/pakar/igor/remlab не должна быть грязной по ОТСЛЕЖИВАЕМЫМ файлам.
Грабля 30.12 19:03: одна строка заголовка в .memory_bank/plan-zadach.md, записанная в основную копию в 07:34:02 (не коммитом), не дала push-direktora обновить копию — она отстала на 45 коммитов.
Проверка в обходе (раз в круг, только чтение): `git status --porcelain -uno` непусто дольше 10 мин → ОДНА строка директору со списком файлов и возрастом (не чаще раза в 30 мин — задаёт вызывающий).
Сама ничего не откатывает, не пишет и не берёт замков (--no-optional-locks: даже индекс не обновляется). Сбой git / нет ответа / нет репозитория — молчим (не роняем обход).
Файлы-мусор (`__pycache__`, `*.pyc`) не считаются. «Мешает обновлению» — файл изменён и в origin/main (HEAD..origin/main): ff-слияние на нём упадёт (как plan-zadach.md)."""
from __future__ import annotations

import re
import shlex

PUT = '/home/pakar/igor/remlab'
VOZRAST_MIN = 10            # грязь старше 10 мин — тревога
RAZ_MIN = 30                # одна и та же строка директору — не чаще раза в 30 мин
MAKS_V_STROKE = 8
METKA = '@@ЧУЖОЕ@@'
MUSOR = re.compile(r'(^|/)__pycache__/|\.pyc$')
KLUCH = 'dir osn-kopiya'
PREFIKS_SOST = 'osn '


def komanda(put: str = PUT) -> str:
    """Одна команда на pakardev: «статус|mtime|путь» по отслеживаемым изменённым (без неотслеживаемых и без замков), потом метка и имена, изменённые в origin/main."""
    q = shlex.quote(put)
    return (f'cd {q} || exit 3; git -c core.quotepath=off --no-optional-locks status --porcelain -z -uno | tr "\\0" "\\n" | head -80 | '
            f'while IFS= read -r l; do st=${{l:0:2}}; f=${{l:3}}; echo "$st|$(stat -c %Y -- "$f" 2>/dev/null || echo 0)|$f"; done; '
            f'echo {METKA}; git -c core.quotepath=off --no-optional-locks diff --name-only HEAD origin/main 2>/dev/null | head -2000')


def razobrat(vyvod: str) -> tuple[list[tuple[str, int, str]], set[str]]:
    """→ ([(статус, mtime, путь)], {пути, изменённые в origin/main}); мусор (__pycache__, .pyc) отброшен."""
    golova, _, hvost = (vyvod or '').partition(METKA)
    fajly = []
    for s in golova.splitlines():
        p = s.split('|', 2)
        if len(p) != 3 or not p[2].strip():
            continue
        try:
            mt = int(p[1])
        except ValueError:
            mt = 0
        if MUSOR.search(p[2]):
            continue
        fajly.append((p[0].strip() or '?', mt, p[2].strip()))
    return fajly, {x.strip() for x in hvost.splitlines() if x.strip()}


def stroka(vyvod: str, teper: float, sost: dict, vozrast_min: int = VOZRAST_MIN) -> str | None:
    """Строка директору или None (чисто / моложе vozrast_min). sost — общее состояние обхода: «когда впервые увидели» файл без mtime (удалён, смена типа) и очистка выздоровевших."""
    fajly, chuzhoe = razobrat(vyvod)
    zhivye = set()
    stari = []
    for st, mt, f in fajly:
        k = f'{PREFIKS_SOST}{st} {f}'
        zhivye.add(k)
        pervyj = float(sost.get(k) or 0) or float(teper)
        sost[k] = pervyj
        vozrast = int((teper - (mt if mt > 0 else pervyj)) // 60)
        if vozrast >= vozrast_min:
            stari.append((st, f, vozrast))
    for k in [k for k in sost if isinstance(k, str) and k.startswith(PREFIKS_SOST) and k not in zhivye]:
        del sost[k]
    if not stari:
        return None
    stari.sort(key=lambda x: (x[1] not in chuzhoe, -x[2]))      # мешающие обновлению — первыми, потом старшие
    chasti = [f'{f} ({st}, {v} мин' + (', мешает обновлению до main' if f in chuzhoe else '') + ')' for st, f, v in stari[:MAKS_V_STROKE]]
    esche = f' и ещё {len(stari) - MAKS_V_STROKE}' if len(stari) > MAKS_V_STROKE else ''
    return (f'❗ основная копия {PUT} грязная по отслеживаемым файлам ({len(stari)} шт. дольше {vozrast_min} мин): ' + '; '.join(chasti) + esche
            + ' — push-direktora не обновит копию, пока они не сохранены/возвращены; правку делать только в своей копии git (git worktree) и коммитом через push-direktora. Сама ничего не откатываю')


def proverit(zapusk_vyvod, teper: float, sost: dict, put: str = PUT) -> tuple[str, str] | None:
    """zapusk_vyvod(машина, команда, вход) → (код, вывод). → (ключ, строка) для директора или None. Любой сбой — None (обход продолжается)."""
    try:
        rc, out = zapusk_vyvod('pakardev', komanda(put), '')
        if rc != 0:
            return None
        s = stroka(out, teper, sost)
        return (KLUCH, s) if s else None
    except Exception:      # noqa: BLE001
        return None
