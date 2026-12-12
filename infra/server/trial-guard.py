#!/usr/bin/env python3
"""СТОРОЖ БРОШЕННЫХ ПРОБ SALAD НА СЕРВЕРЕ (T-20261212-17, совет 301 п.2, владелец TG 5195/5220). Крон на сервере, по образцу `render-guard.py`, но для групп `trial-*`.

Зачем. Драйвер проб (`trellis_trial.py`) живёт на pakardev; сбой DNS/убитый процесс там — и платная группа остаётся без хозяина (12.12 ≈ 2 долл.). Сторож pakardev (`salad_live.py`) в этот момент
слеп тоже, поэтому гасит ещё и СЕРВЕР: драйвер раз в минуту кладёт на приёмник отметку «группу веду я» (`holder-<группа>.json`, `kit_driver.server_beat`), сервер читает её по mtime.
Правило: живая (платная) группа `trial-*`, у которой ОТМЕТКА ЕСТЬ, но старше `TRIAL_GUARD_STALE_MIN` (10, не меньше 10) минут, — сирота → `/stop` (повтор на каждом заходе крона, пока группа живая).
Группа БЕЗ отметки (старый драйвер, ручной запуск) НЕ трогается — этим сторож отличается от «нет отметки → стоп»: иначе он убил бы живые прогоны на прежнем коде. Такие ловит pakardev-сторож по реестру.
Отметка остановленной группы стирается (мусор). Остановка → ❗ владельцу в Telegram (как render-guard).

Крон (строку ставит директор): `* * * * *  root  /usr/bin/python3 /opt/remlab/scripts/trial-guard.py >> /var/log/trial-guard.log 2>&1`
Сухо: `TRIAL_GUARD_DRY=1 python3 trial-guard.py`. Отключить на время ручной работы: файл `TRIAL_GUARD_OFF` с временем UNIX, до которого сторож молчит. Без сети: `python3 trial-guard.py --selftest`."""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request

API = 'https://api.salad.com/api/public/organizations/prodstore/projects/dmodel/containers'
KEY_FILE = os.environ.get('SALAD_KEY_FILE', '/etc/remlab/salad.key')
MARK_DIR = os.environ.get('TRIAL_GUARD_DIR', '/opt/remlab/meshes/trialguard')
OFF = os.environ.get('TRIAL_GUARD_OFF', '/opt/remlab/trial-guard-off-until')
STALE_S = max(10, int(os.environ.get('TRIAL_GUARD_STALE_MIN', '10'))) * 60      # не меньше 10 мин: драйвер терпит сбой связи 300 с (совет 305 п.5)
TG_ENV = '/opt/remlab/catalog-watchdog/.env'
PREFIX = 'trial-'
DOWN = ('stopped', 'failed')
PAID = ('allocating', 'creating', 'running', 'stopping')


def machines(state: dict):
    counts = state.get('instance_status_counts')
    if not isinstance(counts, dict):
        return None
    got = [counts.get(f'{k}_count', counts.get(k)) for k in PAID]
    if all(v is None for v in got):
        return None
    return sum(int(v or 0) for v in got)


def is_live(status, n) -> bool:
    """Платим: группа не в stopped/failed, есть машины; `pending` без машин — не платим."""
    return status not in DOWN and (n is None or n > 0) and status != 'pending'


def decide(groups: dict, mark_age: dict, off_until, now: float) -> list:
    """groups — {имя: (статус, машин|None)}; mark_age — {группа: возраст отметки, с}. → группы к остановке: живая `trial-*`, у которой отметка ЕСТЬ и старше STALE_S. Чистая функция."""
    if off_until and off_until > now:
        return []
    return sorted(g for g, (st, n) in groups.items() if g.startswith(PREFIX) and is_live(st, n) and g in mark_age and mark_age[g] >= STALE_S)


def mark_ages(d: str = None) -> dict:
    """{группа: возраст отметки holder-<группа>.json, с} (по mtime)."""
    d = d or MARK_DIR
    out, now = {}, time.time()
    try:
        names = os.listdir(d)
    except OSError:
        return out
    for n in names:
        if n.startswith('holder-') and n.endswith('.json'):
            try:
                out[n[len('holder-'):-len('.json')]] = now - os.path.getmtime(os.path.join(d, n))
            except OSError:
                pass
    return out


def _req(path: str, key: str, method: str = 'GET') -> dict:
    r = urllib.request.Request(API + path, data=b'' if method == 'POST' else None, method=method, headers={'Salad-Api-Key': key, 'User-Agent': 'remlab-trial-guard/1.0'})
    with urllib.request.urlopen(r, timeout=30) as f:
        body = f.read()
    return json.loads(body) if body else {}


def groups(key: str) -> dict:
    out = {}
    for i in _req('', key).get('items', []):
        if str(i.get('name', '')).startswith(PREFIX):
            st = i.get('current_state') or {}
            out[i['name']] = (st.get('status'), machines(st))
    return out


def tg(text: str) -> None:
    env = {}
    try:
        for ln in open(TG_ENV, encoding='utf-8'):
            if '=' in ln and not ln.startswith('#'):
                k, v = ln.strip().split('=', 1)
                env[k] = v.strip().strip('"').strip("'")
        data = urllib.parse.urlencode({'chat_id': env['TG_CHAT_ID'], 'text': text}).encode()
        urllib.request.urlopen(f"https://api.telegram.org/bot{env['TG_BOT_TOKEN']}/sendMessage", data=data, timeout=20).read()
    except Exception as e:  # noqa: BLE001 — недоставка не отменяет остановку
        print(f'TG FAIL: {type(e).__name__}', flush=True)


def main() -> int:
    now = time.time()
    dry = bool(os.environ.get('TRIAL_GUARD_DRY'))
    key = open(KEY_FILE, encoding='utf-8').read().strip()
    gs = groups(key)
    ages = mark_ages()
    try:
        off = float(open(OFF, encoding='utf-8').read().strip()) if os.path.exists(OFF) else None
    except ValueError:
        off = None
    stamp = time.strftime('%F %T', time.localtime(now))
    live = {g: v for g, v in gs.items() if is_live(*v)}
    print(f"{stamp} trial-группы живые: {', '.join(f'{g} {v[0]}/{v[1]} отметка {int(ages[g])} с' if g in ages else f'{g} {v[0]}/{v[1]} без отметки' for g, v in sorted(live.items())) or 'нет'}", flush=True)
    for g in sorted(set(ages) - set(live)):                        # остановленная группа — отметка не нужна
        if not dry:
            try:
                os.remove(os.path.join(MARK_DIR, f'holder-{g}.json'))
            except OSError:
                pass
    to_stop = decide(gs, ages, off, now)
    if not to_stop:
        return 0
    if dry:
        print('СУХО: погасил бы', to_stop, flush=True)
        return 0
    done = []
    for g in to_stop:
        try:
            _req(f'/{urllib.parse.quote(g)}/stop', key, 'POST')
            done.append(g)
            print(f'{stamp} STOP (брошена: отметка драйвера старше {STALE_S // 60} мин) {g}', flush=True)
        except Exception as e:  # noqa: BLE001
            print(f'{stamp} НЕ УДАЛОСЬ погасить {g}: {type(e).__name__} {str(e)[:100]}', flush=True)
    tg(f"❗ Сторож проб Salad: драйвер не отмечался больше {STALE_S // 60} мин — группа брошена и платная, погасил {', '.join(done) or 'ничего (не вышло, повтор на следующей минуте)'}. "
       f"Причину искать в журнале драйвера на pakardev (сеть/DNS, убитый процесс).")
    return 0 if len(done) == len(to_stop) else 1


def _selftest() -> int:
    bad = []

    def ok(name, cond):
        print(('OK   ' if cond else 'FAIL ') + name)
        if not cond:
            bad.append(name)
    now = 1_000_000.0
    run = {'trial-a': ('running', 1)}
    ok('отметка свежая → не гасим', decide(run, {'trial-a': 60}, None, now) == [])
    ok('отметка 9 мин (драйвер терпит сбой связи 300 с) → не гасим', decide(run, {'trial-a': 540}, None, now) == [])
    ok('отметка старше 10 мин → гасим', decide(run, {'trial-a': 601}, None, now) == ['trial-a'])
    ok('граница 10 мин → гасим', decide(run, {'trial-a': 600}, None, now) == ['trial-a'])
    ok('порог не ниже 10 мин', STALE_S >= 600)
    ok('отметки НЕТ (старый драйвер) → не трогаем', decide(run, {}, None, now) == [])
    ok('ручное отключение → молчим', decide(run, {'trial-a': 999}, now + 100, now) == [])
    ok('отключение истекло → гасим', decide(run, {'trial-a': 999}, now - 1, now) == ['trial-a'])
    ok('остановленная группа с протухшей отметкой → не гасим', decide({'trial-a': ('stopped', 0)}, {'trial-a': 999}, None, now) == [])
    ok('pending без машин → не платим', decide({'trial-a': ('pending', 0)}, {'trial-a': 999}, None, now) == [])
    ok('deploying с машиной, отметка старая → гасим', decide({'trial-a': ('deploying', 1)}, {'trial-a': 999}, None, now) == ['trial-a'])
    ok('чужие префиксы (mesh-, render-) не трогаем', decide({'mesh-q': ('running', 3), 'render-x': ('running', 1)}, {'mesh-q': 999, 'render-x': 999}, None, now) == [])
    ok('смесь: гасим только протухшую', decide({'trial-a': ('running', 1), 'trial-b': ('running', 1)}, {'trial-a': 10, 'trial-b': 900}, None, now) == ['trial-b'])
    ok('machines: счётчики', machines({'instance_status_counts': {'running_count': 1, 'creating_count': 0}}) == 1 and machines({}) is None)
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d, 'holder-trial-x.json'), 'w').write('{}')
        os.utime(os.path.join(d, 'holder-trial-x.json'), (time.time() - 500, time.time() - 500))
        open(os.path.join(d, 'other.json'), 'w').write('{}')
        ages = mark_ages(d)
        ok('mark_ages читает holder-*.json по mtime, чужие файлы — нет', list(ages) == ['trial-x'] and 490 < ages['trial-x'] < 520)
    r = subprocess.run([sys.executable, os.path.abspath(__file__), '--help'], capture_output=True, text=True, timeout=30,
                       env={**os.environ, 'SALAD_KEY_FILE': '/нет/такого/ключа'})
    ok('--help: код 0, без traceback, ключ не читается', r.returncode == 0 and 'usage:' in r.stdout and 'Traceback' not in r.stderr)
    print('итог:', 'чисто' if not bad else f'ПРОВАЛЕНО {len(bad)}')
    return 1 if bad else 0


def parse_args(argv: list):
    ap = argparse.ArgumentParser(prog='trial-guard.py', description=(__doc__ or '').split('\n')[0], epilog='Сухо: TRIAL_GUARD_DRY=1; отключить: файл TRIAL_GUARD_OFF (время UNIX).')
    ap.add_argument('--selftest', action='store_true', help='проверки без сети и без ключа')
    return ap.parse_args(argv)


if __name__ == '__main__':
    sys.exit(_selftest() if parse_args(sys.argv[1:]).selftest else main())
