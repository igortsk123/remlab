#!/usr/bin/env python3
"""Z85 · СТРОКА «НА КАКОМ ЭТАПЕ ВЫКЛАДКА» в сводке (владелец TG 7088/7235 «ускоритель выкладки — на каком этапе»; директор 21.12 08:45).

Шаг обхода AD2 (`ad2-obhod.sh`, шаг vykladka), раз за обход:
  прод позади main?  — `tools/ops/deploy-need.sh --status`: код выхода 0 (не позади), 1 (позади/впереди), иное — не прочитан; по тексту —
                       «только документы» (выкладка не нужна) и «не читается/не нашёлся/не удалось» (прод не прочитан);
  этап               — если позади: последние прогоны «CI gate» и «Deploy prod» с head_sha = origin/main (публичный API без токена,
                       `tools/ops/ci_status.fetch`; подмена для проверок — CI_STATUS_FIXTURE).
Итог — файл `~/.local/state/remlab/ad2/vykladka.json` (AD2_VYKLADKA): {vremya, main, znak, tekst}. Сводка (`svodka_iz_bazy`) только читает его.

БЕЗ ЛОЖНЫХ ❗: ❗ — только по ЗАВЕРШЁННОМУ факту: CI или Deploy этого SHA закончились красным; CI зелёный, а Deploy не начат дольше
POROG_MIN мин (пока AVTODEPLOJ_VYKLYUCHEN — не ❗, а «ждёт кнопки владельца»); Deploy зелёный, а прод позади дольше POROG_MIN мин. «Идёт» — ⏳, никогда не ❗. deploy-need или GitHub не ответили, версия
прода не читается, прогон отменён — «?» без ❗. Файлу больше SVEZHO_CH ч — «нет данных с ЧЧ:ММ» (старое не выдаём за текущее).
Прод впереди main — текст `--status` как есть, без ❗. Режим p6 (`resheniya.rezhimy`): off — строки в сводке нет. AD2_BEZ_SETI=1 — шаг ничего не пишет.

    python vykladka.py obhod [--repo ПАПКА]     один замер → файл, печать JSON
    python vykladka.py pokazat                  строка, как в сводке
"""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, '..', '..', 'ops')]
import ci_status  # noqa: E402

LONDON = ZoneInfo('Europe/London')
POROG_MIN = 15          # Deploy стартует через 0–0,2 мин после CI и идёт около 2 мин (замер Z85 18.12) — 15 мин тишины уже факт
SVEZHO_CH = 3
AVTODEPLOJ_VYKLYUCHEN = True   # с 21.12 (ADR-0571, `.memory_bank/deployment.md`): deploy.yml выключен, прод ТОЛЬКО кнопкой владельца; включат обратно — False
CI, DEPLOY = 'CI gate', 'Deploy prod'
KRASNYE = {'failure', 'timed_out', 'startup_failure'}
NEIZVESTNO = re.compile(r'не читается|не нашёлся|не найден|не удалось|нет origin/main')


def put():
    return os.environ.get('AD2_VYKLADKA') or os.path.expanduser('~/.local/state/remlab/ad2/vykladka.json')


def _ts(s):
    return datetime.fromisoformat(s.replace('Z', '+00:00'))


def _min(a, b):
    return max(0, round((b - a).total_seconds() / 60))


def _chm(t):
    return t.astimezone(LONDON).strftime('%H:%M')


def _start(r):
    return _ts(r.get('run_started_at') or r['created_at'])


def posl(runs, imya, sha):
    rs = [r for r in runs if r.get('name') == imya and r.get('head_sha') == sha]
    rs.sort(key=lambda r: r.get('created_at') or '', reverse=True)
    return rs[0] if rs else None


def etap(rc, tekst, main, runs, now):
    """Чистая функция → (znak, tekst); znak: ok | idyot | krasn | neizv.
    rc, tekst — `deploy-need.sh --status` (rc None — не ответил); main — полный SHA origin/main; runs — прогоны API (None — не ответил)."""
    tekst = tekst or ''
    if rc not in (0, 1) or not main:
        return 'neizv', 'прод не прочитан (deploy-need не ответил)'
    k = main[:9]
    if rc == 0:
        if 'только документы' in tekst:
            return 'ok', f'на сайте код main {k} (после него только доки — выкладка не нужна)'
        d = posl(runs or [], DEPLOY, main)
        s = f' с {_chm(_ts(d["updated_at"]))}' if d and d.get('conclusion') == 'success' and d.get('updated_at') else ''
        return 'ok', f'на сайте main {k}{s}'
    if 'ВПЕРЕДИ' in tekst:
        return 'neizv', tekst.strip()
    prichina = tekst.split(':', 1)[1].strip() if ':' in tekst else ''
    if NEIZVESTNO.search(tekst):
        return 'neizv', f'прод не прочитан ({prichina or tekst.strip()})'
    if runs is None:
        return 'neizv', f'прод позади main {k}, этап не прочитан (GitHub не ответил)'
    ci = posl(runs, CI, main)
    if not ci:
        return 'idyot', f'прод позади main {k}, CI ещё не виден'
    if ci.get('status') != 'completed':
        return 'idyot', f'CI идёт {_min(_start(ci), now)} мин · main {k}'
    if ci.get('conclusion') in KRASNYE:
        return 'krasn', f'CI красный на {k} — выкладка стоит'
    if ci.get('conclusion') != 'success':
        return 'neizv', f'CI на {k}: {ci.get("conclusion")} — выкладки этого SHA не будет'
    d = posl(runs, DEPLOY, main)
    if not d:
        m = _min(_ts(ci['updated_at']), now)
        if AVTODEPLOJ_VYKLYUCHEN:                                    # Z104 п. 5: прод — только кнопкой владельца, «Deploy не начат» — норма, не тревога
            return 'idyot', f'CI зелёный, прод позади main {k} — ждёт кнопки владельца'
        if m > POROG_MIN:
            return 'krasn', f'CI зелёный {m} мин назад, а Deploy не начат · main {k}'
        return 'idyot', f'CI зелёный, ждёт Deploy · main {k}'
    if d.get('status') != 'completed':
        return 'idyot', f'Deploy идёт {_min(_start(d), now)} мин · main {k}'
    if d.get('conclusion') in KRASNYE:
        return 'krasn', f'Deploy упал на {k}'
    if d.get('conclusion') == 'success':
        m = _min(_ts(d['updated_at']), now)
        if m > POROG_MIN:
            return 'krasn', f'Deploy зелёный {m} мин назад, а прод позади main {k}' + (f' ({prichina})' if prichina else '')
        return 'idyot', f'Deploy закончен, сайт обновляется · main {k}'
    return 'neizv', f'Deploy на {k}: {d.get("conclusion")}'


def stroka(z):
    """Запись файла → строка сводки."""
    if z['znak'] == 'krasn':
        return f"❗ Выкладка: {z['tekst']}"
    return '🚀 Выкладка: ' + {'idyot': '⏳ ', 'neizv': '? '}.get(z['znak'], '') + z['tekst']


def rezhim():
    try:
        import resheniya as rs
        return rs.rezhimy().get('p6', 'ten')
    except Exception:  # noqa: BLE001 — режимы не прочитаны: строку показываем (её можно только выключить)
        return 'ten'


def stroka_svodki(now):
    """Строка в сводку или None (выключено / шаг ещё не писал)."""
    if rezhim() == 'off':
        return None
    try:
        z = json.load(open(put(), encoding='utf-8'))
        t = datetime.fromisoformat(z['vremya'])
    except (OSError, ValueError, KeyError):
        return None
    if (now - t).total_seconds() / 3600 > SVEZHO_CH:
        return f'🚀 Выкладка: ? нет данных с {t.astimezone(LONDON):%d.%m %H:%M}'
    return stroka(z)


def zamer(repo):
    sh = os.path.join(repo, 'tools/ops/deploy-need.sh')
    try:
        p = subprocess.run([sh, '--status'], cwd=repo, capture_output=True, text=True, timeout=90)
        rc, tekst = p.returncode, p.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        rc, tekst = None, ''
    try:
        main = subprocess.run(['git', 'rev-parse', 'origin/main'], cwd=repo, capture_output=True, text=True, timeout=20).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        main = ''
    try:
        runs = ci_status.fetch(f'/repos/{ci_status.repo_here()}/actions/runs?branch=main&per_page=30')['workflow_runs']
    except Exception:  # noqa: BLE001 — нет сети/API: этап «?», не ❗
        runs = None
    return rc, tekst, main, runs


def obhod(repo, now=None):
    if os.environ.get('AD2_BEZ_SETI') == '1' or rezhim() == 'off':
        return dict(propusk=True)
    now = now or datetime.now(timezone.utc)
    rc, tekst, main, runs = zamer(repo)
    znak, t = etap(rc, tekst, main, runs, now)
    z = dict(vremya=now.isoformat(timespec='seconds'), main=main, rc=rc, status=tekst, znak=znak, tekst=t)
    f = put()
    os.makedirs(os.path.dirname(f), exist_ok=True)
    with open(f + '.tmp', 'w', encoding='utf-8') as o:
        json.dump(z, o, ensure_ascii=False)
    os.replace(f + '.tmp', f)
    return z


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    o = sub.add_parser('obhod')
    o.add_argument('--repo', default=os.path.expanduser('~/igor/remlab'))
    o.add_argument('--slot')
    sub.add_parser('pokazat')
    a = ap.parse_args(argv)
    if a.cmd == 'obhod':
        print(json.dumps(obhod(a.repo), ensure_ascii=False))
    else:
        print(stroka_svodki(datetime.now(timezone.utc)) or '(строки нет)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
