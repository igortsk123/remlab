#!/usr/bin/env python3
"""ЖИВЫЕ ГРУППЫ SALAD И ИХ ДЕРЖАТЕЛИ (T-20261124-42/1, урок 929). Без флагов — только чтение: один GET списка контейнеров, ничего не создаёт и не гасит. $0.

БРОШЕННЫЕ ПЕРЕСЧЁТЫ (`--stop-orphans`, T-20261204-24, совет 197): группа `trial-recount-*` без живого держателя получает `/stop` — драйвер убит (SIGKILL, OOM,
перезагрузка) и своё гашение не выполнил. Другие группы не трогает. Зовёт cron `tools/scout/salad/idle_guard.sh` раз в 10 мин; каждый заход с полученным списком
ставит отметку `<реестр>/orphan-guard.beat` — без свежей отметки `salad_recount.py --apply` платно не стартует.
Коды: 0 нечего гасить · 3 погасил брошенную с машинами · 5 брошенная с машинами не приняла «стоп» · 2 не проверил (список не получен или сбой разбора; отметку не
ставит). 1 этот режим сам не возвращает: так падает python, и тревогу «идёт оплата» по нему не поднимают.

Строка на живую группу: `trial-x · живых 1 · держатель pid 1234 / T-… · жив · молчит 3 мин`; итог `ЖИВО машин всего (оценка): N · из них проба … · ❗ без держателя: K`.
❗ — группа с МЁРТВЫМ держателем, без записи в реестре или с истёкшей тёплой меткой. «чужая машина» (запись с другого host) проверить нельзя — не ❗, но видно.
Код выхода: 1 при K>0 (обход замечает), 0 иначе, 2 — список не получен.

    set -a; . ~/scout-scenes/salad.env; set +a; python3 tools/ops/salad_live.py        # ключ — из окружения, не печатается
    python3 tools/ops/salad_live.py --groups-file список.json --registry папка          # без сети (тесты/разбор)
Реестр пишут `kit_driver.create_and_start` и `batch_show.ensure_group_started` (`tools/scout/salad/holder_registry.py`).
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'scout', 'salad'))
import holder_registry as HR  # noqa: E402
import salad_ceiling as SC  # noqa: E402 — единый счёт живых машин (тот же, что в воротах предела)

URL = 'https://api.salad.com/api/public/organizations/prodstore/projects/dmodel/containers'
UA = 'remlab-mesh/1.0'
ORPHAN_PREFIX = 'trial-recount-'          # группы пересчётов /try (`salad_recount.py`): записи нет — тоже сирота (их драйвер пишет держателя до create)
TRIAL_PREFIX = 'trial-'                   # ВСЕ пробы (T-20261212-17, совет 301): гасим по реестру держателей — мёртвый держатель / истёкшая тёплая метка. Записи нет — НЕ гасим
                                          # (прежний драйвер или ручной запуск не писал держателя; судить нельзя — их ловит серверный сторож по отметке infra/server/trial-guard.py)
BEAT_FILE = 'orphan-guard.beat'           # не *.json — реестр держателей его не читает
BEAT_MAX_S = 25 * 60                      # cron */10: два пропущенных захода — сторожа нет


FETCH_TIMEOUT_S = 30                      # срок ответа списка групп; AD2 берёт его отсюда (Z76 этап 0, 22.12: в AD2 было своё 20 с — «нет ответа за 20 с» в сводке)


def fetch_groups(key: str, timeout: int = FETCH_TIMEOUT_S) -> dict:
    req = urllib.request.Request(URL, headers={'Salad-Api-Key': key, 'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b'{}')


def live_groups(listing: dict) -> list[dict]:
    """Живые/поднимающиеся группы. ЧИСЛО машин — ОДНА функция с воротами предела: `salad_ceiling.live_by_group` (T-20261124-58/2: прежде здесь был свой счёт, и stopped-группа
    показывалась «живых 1», а ворота её не считали). Группа без живых машин (stopped, failed, stopping с 0) в строки не попадает."""
    items = listing.get('items') or []
    live = SC.live_by_group(items)
    rows = []
    for x in items:
        n = live.get(str(x.get('name')), 0)
        if n:
            cs = x.get('current_state') or {}
            ic = cs.get('instance_status_counts') or {}
            rows.append({'name': x.get('name'), 'status': cs.get('status'), 'replicas': x.get('replicas'), 'running': ic.get('running_count'), 'live': n})
    return rows


def verdict(rec: dict | None, now: float, host: str | None = None, alive_fn=None) -> tuple[str, str]:
    """(вид, текст). Виды: ok | warm | foreign | dead | norec | warm_expired. ❗ — dead, norec, warm_expired."""
    if not rec:
        return 'norec', 'НЕТ ЗАПИСИ (держатель неизвестен)'
    who = f'держатель pid {rec.get("pid")} / {rec.get("task") or "?"}'
    quiet = max(0, int((now - float(rec.get('heartbeat_at') or rec.get('started_at') or now)) // 60))
    wu = rec.get('warm_until')
    if wu is not None:
        left = int((float(wu) - now) // 60)
        if float(wu) > now:
            return 'warm', f'{who} · тёплая нода, осталось {left} мин (гасит sweep)'
        return 'warm_expired', f'{who} · тёплая метка ИСТЕКЛА {-left} мин назад'
    st = HR.holder_state(rec, host, alive_fn)
    if st == 'alive':
        return 'ok', f'{who} · жив · молчит {quiet} мин'
    if st == 'foreign':
        return 'foreign', f'{who} · чужая машина ({rec.get("host")}), не проверить · молчит {quiet} мин'
    return 'dead', f'{who} · МЁРТВ · молчит {quiet} мин'


def report(rows: list[dict], registry: dict[str, dict], now: float, host: str | None = None, alive_fn=None) -> tuple[list[str], int]:
    lines, bad = [], 0
    for r in rows:
        kind, text = verdict(registry.get(r['name']), now, host, alive_fn)
        flag = '❗ ' if kind in ('dead', 'norec', 'warm_expired') else '   '
        bad += flag.startswith('❗')
        lines.append(f'{flag}{str(r["name"]):<32} · живых {r["live"]} ({r["status"]}) · {text}')
    live_names = {r['name'] for r in rows}
    stale = sorted(g for g in registry if g not in live_names)
    if stale:
        lines.append(f'   записи без живой группы (после стопа не через драйвер, мусор, в итог не входят): {", ".join(stale)}')
    total = sum(r['live'] for r in rows)
    trial = sum(r['live'] for r in rows if str(r['name']).startswith('trial-'))
    lines.append(f'ЖИВО машин всего (оценка): {total} · из них проба (trial-*): {trial} · ❗ без держателя: {bad}')
    return lines, bad


def beat_age(registry_dir: str | None = None, now: float | None = None) -> float | None:
    """Сколько секунд назад сторож брошенных групп отмечался на этой машине; ни разу — None."""
    mtimes = []
    for folder in [HR.holders_dir(registry_dir)] + ([HR._legacy_dir(registry_dir)] if HR._legacy_dir(registry_dir) else []):   # переход на папку аренды (печать 2): свежая из двух
        try:
            mtimes.append(os.path.getmtime(os.path.join(folder, BEAT_FILE)))
        except OSError:
            pass
    if not mtimes:
        return None
    return (time.time() if now is None else now) - max(mtimes)


def write_beat(registry_dir: str | None = None) -> None:
    d = HR.holders_dir(registry_dir)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, BEAT_FILE), 'w', encoding='utf-8') as f:
        f.write(f'{time.time():.0f}\n')


def stop_request(key: str, name: str, timeout: int = 30) -> None:
    req = urllib.request.Request(f'{URL}/{name}/stop', data=b'', method='POST', headers={'Salad-Api-Key': key, 'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        r.read()


def stop_orphans(listing: dict, registry: dict[str, dict], now: float, stop_fn, host: str | None = None, alive_fn=None) -> tuple[list[str], int]:
    """`/stop` каждой живой группе пересчётов без живого держателя; «чужую машину» не трогаем — проверить нельзя. → (строки журнала, код выхода)."""
    paid = SC.machines_by_group(listing.get('items') or [])      # поднимающаяся без машин денег не стоит — о ней не тревожим
    lines, stopped, refused = [], False, False
    for r in live_groups(listing):
        name = str(r['name'])
        recount = name.startswith(ORPHAN_PREFIX)
        if not recount and not name.startswith(TRIAL_PREFIX):
            continue
        kind, text = verdict(registry.get(name), now, host, alive_fn)
        if kind not in (('dead', 'norec', 'warm_expired') if recount else ('dead', 'warm_expired')):
            continue
        n = paid.get(name, 0)
        try:
            stop_fn(name)
        except Exception as e:  # noqa: BLE001 — текст ошибки не печатаем: в запросе ключ
            refused = refused or n > 0
            lines.append(f'брошенная группа {name} ({text}), машин {n}: «стоп» НЕ принят ({type(e).__name__})')
            continue
        stopped = stopped or n > 0
        lines.append(f'брошенная группа {name} ({text}), машин {n}: «стоп» послан')
    return lines, 5 if refused else 3 if stopped else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--groups-file', default='', help='список групп из файла вместо GET (без сети)')
    ap.add_argument('--registry', default='', help='папка реестра (по умолчанию $SALAD_HOLDERS_DIR или ~/remlab-logs/salad-arenda; прежняя ~/.local/state/remlab/salad-holders читается запасной)')
    ap.add_argument('--stop-orphans', action='store_true', help='погасить группы пересчётов без живого держателя и отметиться (для cron)')
    a = ap.parse_args(argv)
    if a.stop_orphans and a.groups_file:
        ap.error('--stop-orphans работает только по живому списку, не по --groups-file')
    try:
        if a.groups_file:
            with open(a.groups_file, encoding='utf-8') as f:
                listing = json.load(f)
        else:
            key = os.environ.get('SALAD_API_KEY')
            if not key:
                print('нет SALAD_API_KEY: сперва `set -a; . ~/scout-scenes/salad.env; set +a`', file=sys.stderr)
                return 2
            listing = fetch_groups(key)
    except Exception as e:  # noqa: BLE001 — текст ошибки без заголовков запроса (ключ там)
        print(f'список групп не получен: {type(e).__name__}', file=sys.stderr)
        return 2
    if a.stop_orphans:
        try:
            lines, rc = stop_orphans(listing, HR.read_all(a.registry or None), time.time(), lambda name: stop_request(key, name), socket.gethostname())
        except Exception as e:  # noqa: BLE001 — битая запись, чужой ответ: «не проверил», а не «идёт оплата»
            print(f'брошенные пересчёты не проверены: {type(e).__name__}', file=sys.stderr)
            return 2
        if lines:
            print('\n'.join(lines))
        try:
            write_beat(a.registry or None)
        except OSError as e:                                   # без отметки драйвер платно не стартует; уже сделанное гашение не теряем
            print(f'отметка сторожа не записана: {type(e).__name__}', file=sys.stderr)
        return rc
    lines, bad = report(live_groups(listing), HR.read_all(a.registry or None), time.time(), socket.gethostname())
    print('\n'.join(lines))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
