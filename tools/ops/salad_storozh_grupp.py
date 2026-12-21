#!/usr/bin/env python3
"""СТОРОЖ ГРУПП SALAD ПО АРЕНДЕ (рецепт Р11; советник otvet-309, otvet-common-3 §2; владелец TG 3910 «важно чтоб машина сама гасилась»).

ЗАЧЕМ. Машина Salad свою группу погасить не может (ключа на ноде нет и не будет), а вышедший воркер Salad перезапускает — деньги идут.
Гасить можно только снаружи, через API. Сторож на pakardev раз в 5 мин (таймер `infra/server/salad-storozh/`, включает директор), без модели.

АРЕНДА — запись держателя `~/remlab-logs/salad-arenda/<группа>.json` (`tools/scout/salad/holder_registry.py`): её пишет общий вход создания группы
`kit_driver.api_retry` у ВСЕХ драйверов, пульс `obnovleno` — раз в минуту.

ГАСИТ (stop, потом проверка stopped) любую группу проекта, у которой есть машины или подъём, если:
  • нет аренды;
  • аренда не обновлялась 10 мин (драйвер умер);
  • вышел `zhit_do`;
  • тёплая метка (`warm_until`, kit_driver keep-warm) истекла — это и есть `--sweep-warm` тем же ходом;
  • машина работает, а заданий нет дольше `idle_min` из `rules/loop5.json` (20) — по `zadanie_at` аренды (его пишет `kit_driver.Gateway`;
    драйвер со своим шлюзом, кто `zadanie_at` не пишет, по простою не судится — только по аренде и `zhit_do`).
0 машин (Salad тянет образ) — не трогает до `zhdat_mashinu_do` (новый digest — 3 ч, знакомый — 30 мин): машины нет — денег нет.
Тёплая метка в силе — не трогает (её срок уже ограничен `idle_min` и пределом жизни воркера).
Гашение — строка в журнал `~/remlab-logs/salad-arenda/storozh.log` и тревога директору (`ALERT_TO=director tools/scout/alert.sh`).
Digest, что дал машину, — в `_zapuskalis.json`: следующей группе с ним ждать 30 мин, не 3 ч.

    set -a; . ~/scout-scenes/salad.env; set +a; python3 tools/ops/salad_storozh_grupp.py           # только показать, что погасил бы ($0)
    … python3 tools/ops/salad_storozh_grupp.py --gasit                                              # гасить (так зовёт таймер)
    python3 tools/ops/salad_storozh_grupp.py --groups-file список.json --registry папка              # без сети (разбор)
Коды: 0 — всё в порядке / погашено и проверено; 3 — погасил группу с машинами; 5 — «стоп» не принят или не дошёл до stopped (идёт оплата);
2 — не проверил (нет ключа, список не получен). Ключ Salad не печатается никогда.
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'scout', 'salad'))
import holder_registry as HR  # noqa: E402
import salad_ceiling as SC  # noqa: E402

URL = 'https://api.salad.com/api/public/organizations/prodstore/projects/dmodel/containers'
UA = 'remlab-mesh/1.0'
LOOP5 = os.path.join(ROOT, 'tools', 'scout', 'rules', 'loop5.json')
ALERT = os.path.join(ROOT, 'tools', 'scout', 'alert.sh')
STALE_S = 10 * 60                     # аренда не обновлялась столько — драйвер умер
IDLE_MIN_DEFAULT = 20
JOURNAL = 'storozh.log'
STOP_CHECKS = (10, 20, 30, 60)        # паузы проверки stopped после /stop
DEAD_STATES = ('stopped', 'failed')


def idle_min(path: str = LOOP5) -> float:
    try:
        return float(json.load(open(path, encoding='utf-8'))['warm']['idle_min'])
    except (OSError, ValueError, KeyError, TypeError):
        return float(IDLE_MIN_DEFAULT)


def _counts(item: dict) -> dict:
    return ((item.get('current_state') or {}).get('instance_status_counts') or {})


def reshenie(item: dict, rec: dict | None, now: float, idle_m: float) -> tuple[str, str]:
    """Что делать с группой: ('gasit'|'zhdat'|'ok'|'mimo', причина). Без сети и без часов — для тестов."""
    status = (item.get('current_state') or {}).get('status')
    machines = SC.machines_by_group([item]).get(str(item.get('name')), 0)
    if status in DEAD_STATES and not machines:
        return 'mimo', f'{status}, машин нет'
    if not rec:
        return 'gasit', 'нет аренды'
    wu = rec.get('warm_until')
    if wu is not None:
        if float(wu) <= now:
            return 'gasit', f'тёплая метка истекла {int((now - float(wu)) // 60)} мин назад'
        return 'ok', f'тёплая нода до срока, осталось {int((float(wu) - now) // 60)} мин'
    fresh = max(float(rec.get('obnovleno') or 0), float(rec.get('heartbeat_at') or 0))   # heartbeat_at — драйверы до печати 2 (пульс раз в минуту тот же)
    if now - fresh > STALE_S:
        return 'gasit', f'аренда не обновлялась {int((now - fresh) // 60)} мин (драйвер умер)'
    if rec.get('zhit_do') and now >= float(rec['zhit_do']):
        return 'gasit', f'вышел срок жизни группы zhit_do ({int((now - float(rec["zhit_do"])) // 60)} мин назад)'
    if not machines:
        zd = rec.get('zhdat_mashinu_do')
        if zd and now >= float(zd):
            return 'gasit', f'машины не дождались к zhdat_mashinu_do ({int((now - float(zd)) // 60)} мин назад)'
        return 'zhdat', 'машин 0 — ждём машину' + (f' ещё {int((float(zd) - now) // 60)} мин' if zd else '')
    running = int(_counts(item).get('running_count') or 0)
    za = rec.get('zadanie_at')
    if running and za and now - float(za) > idle_m * 60:
        return 'gasit', f'машина работает без заданий {int((now - float(za)) // 60)} мин > {idle_m:g} мин (loop5 idle_min)'
    return 'ok', f'аренда жива, машин {machines}'


def obhod(listing: dict, registry: dict[str, dict], now: float, idle_m: float) -> list[tuple[str, str, str, int]]:
    """[(группа, вид, причина, машин)] по всем группам проекта."""
    out = []
    items = listing.get('items') or []
    machines = SC.machines_by_group(items)
    for x in items:
        name = str(x.get('name'))
        kind, why = reshenie(x, registry.get(name), now, idle_m)
        out.append((name, kind, why, machines.get(name, 0)))
    return out


def seen_now(listing: dict, registry: dict[str, dict]) -> set[str]:
    """digest групп, у которых машина уже работает: образ больше не новый."""
    out = set()
    for x in listing.get('items') or []:
        rec = registry.get(str(x.get('name'))) or {}
        if int(_counts(x).get('running_count') or 0) and rec.get('digest'):
            out.add(str(rec['digest']))
    return out


def _req(key: str, path: str, method: str = 'GET', timeout: int = 30):
    req = urllib.request.Request(URL + path, data=(b'' if method == 'POST' else None), method=method, headers={'Salad-Api-Key': key, 'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        b = r.read()
        return json.loads(b) if b else {}


def stop_and_check(name: str, stop_fn, state_fn, sleep=time.sleep) -> tuple[bool, str]:
    """/stop, потом ждём stopped (с 0 машин). → (дошла, последнее состояние)."""
    stop_fn(name)
    st = '?'
    for ps in STOP_CHECKS:
        sleep(ps)
        try:
            g = state_fn(name)
        except Exception as e:  # noqa: BLE001 — текст ошибки не печатаем: в запросе ключ
            st = f'не прочитано ({type(e).__name__})'
            continue
        st = str((g.get('current_state') or {}).get('status'))
        if st in DEAD_STATES and not SC.machines_by_group([g]).get(str(g.get('name') or name), 0):
            return True, st
    return False, st


def gasit_vse(rows, stop_fn, state_fn, sleep=time.sleep, clear_fn=HR.clear) -> tuple[list[str], int]:
    lines, rc = [], 0
    for name, kind, why, n in rows:
        if kind != 'gasit':
            continue
        try:
            ok, st = stop_and_check(name, stop_fn, state_fn, sleep)
        except Exception as e:  # noqa: BLE001
            ok, st = False, f'«стоп» не принят ({type(e).__name__})'
        if ok:
            clear_fn(name)
            rc = max(rc, 3 if n else 0)
            lines.append(f'погасил {name} — {why}; машин было {n}; состояние {st}')
        else:
            rc = 5
            lines.append(f'🔴 НЕ погасил {name} — {why}; машин {n}; состояние {st} — возможно, идёт оплата')
    return lines, rc


def zhurnal(lines: list[str], registry_dir: str | None = None) -> None:
    if not lines:
        return
    d = HR.holders_dir(registry_dir)
    os.makedirs(d, exist_ok=True)
    stamp = time.strftime('%Y-%m-%d %H:%M')
    with open(os.path.join(d, JOURNAL), 'a', encoding='utf-8') as f:
        for x in lines:
            f.write(f'{stamp} {socket.gethostname()} {x}\n')


def trevoga(lines: list[str]) -> None:
    if not lines:
        return
    try:
        subprocess.run(['bash', ALERT, 'Сторож групп Salad (Р11): ' + ' | '.join(lines)], env={**os.environ, 'ALERT_TO': 'director'}, timeout=60, check=False)
    except Exception as e:  # noqa: BLE001 — тревога не доставлена: строка в журнале уже есть
        print(f'тревога директору не отправлена: {type(e).__name__}', file=sys.stderr)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--gasit', action='store_true', help='гасить (без флага — только показать)')
    ap.add_argument('--groups-file', default='', help='список групп из файла вместо GET (без сети; гасить нельзя)')
    ap.add_argument('--registry', default='', help='папка аренды (по умолчанию $SALAD_HOLDERS_DIR или ~/remlab-logs/salad-arenda)')
    a = ap.parse_args(argv)
    if a.gasit and a.groups_file:
        ap.error('--gasit работает только по живому списку')
    key = os.environ.get('SALAD_API_KEY', '')
    try:
        if a.groups_file:
            listing = json.load(open(a.groups_file, encoding='utf-8'))
        else:
            if not key:
                print('нет SALAD_API_KEY: сперва `set -a; . ~/scout-scenes/salad.env; set +a`', file=sys.stderr)
                return 2
            listing = _req(key, '')
    except Exception as e:  # noqa: BLE001 — без текста ошибки: в запросе ключ
        print(f'список групп не получен: {type(e).__name__}', file=sys.stderr)
        return 2
    reg = HR.read_all(a.registry or None)
    now = time.time()
    rows = obhod(listing, reg, now, idle_min())
    for name, kind, why, n in rows:
        if kind != 'mimo':
            print(f'{"❗ " if kind == "gasit" else "   "}{name:<32} · машин {n} · {why}')
    if not a.groups_file:
        HR.mark_seen(seen_now(listing, reg), a.registry or None)
    if not a.gasit:
        return 0
    lines, rc = gasit_vse(rows, lambda nm: _req(key, f'/{nm}/stop', 'POST'), lambda nm: _req(key, f'/{nm}'), clear_fn=lambda nm: HR.clear(nm, a.registry or None))
    if lines:
        print('\n'.join(lines))
        zhurnal(lines, a.registry or None)
        trevoga(lines)
    return rc


if __name__ == '__main__':
    sys.exit(main())
