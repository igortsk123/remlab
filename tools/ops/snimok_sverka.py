#!/usr/bin/env python3
"""Сторож ЖИВОГО снимка кода /try (T-20261206-02, после аварии 06.12 01:21–01:25: чужой прогон записал `words_flags.json` в папку снимка, снимок перестал сходиться
с SHA256SUMS, и каждое задание сайта упало с pipeline_error).

Берёт снимок ТАК ЖЕ, как боевой /try: `try_etazhi.snapshot_dir` — TRIAL_ETAZHI_SNAP (папка или указатель), иначе указатель ZHIVOY (TRIAL_ETAZHI_ZHIVOY, умолчание
`ZHIVOY_DEFAULT` там же): одно место решает, какой снимок живой — ни ID, ни путей в этом файле. Сверяет то же, что `resolve_snapshot`: каждый файл из SHA256SUMS
(лишние файлы в папке не мешают, как и в бою), хеш самого SHA256SUMS с указателем, наличие `SNAP_NUZHNYE`. Модель, сеть и запись не использует — только чтение.

    python3 tools/ops/snimok_sverka.py [--snap ПУТЬ] [--zhivoy УКАЗАТЕЛЬ] [--json]
Выход: 0 — сошлось; 1 — нет (список файлов и причин: человеку — строками, `--json` — {"ok", "dir", "name", "files", "bad", "prichiny", "sums_sha", "vybor"}).

Сверка «стенд не отстал от прода» (Z101, 24.12): указатель снимка стенда (`stend_otstaet`, `STEND_ZHIVOY`) не должен быть на снимке, который прод уже сменил;
отстал — строка «❗ снимок СТЕНДА …» с командой обновления (`infra/test-env/stend-snimok.sh`). Стенд впереди прода (кандидат) — тихо. Код выхода не меняет.

Ещё одна сверка (советник 17 § 4, 13.12): выбор учёток (`porog.nedelya` файла UCHETKI_RULES) не выше действующего стопа читалки снимка (`vybor_vyshe_stopa`).
Выше сегодня — строка «❗ …» в выводе (её видит обход) и в журнале воркера при старте; выше только с завтрашнего дня (UTC: допуск кончается) — «❗ продлить
допуск». Код выхода она не меняет: 1 — только про снимок. Счётчик листов допуска (N) не сверяется: читалка считает его в журнале СВОЕГО задания
(<out>/vetka-a/calls.jsonl), общего счёта по /try нет."""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'floorplan'))
import try_etazhi as TE  # noqa: E402  (чтения в нём нет: только разбор путей и sha256; тяжёлого при импорте не берёт)


def proverit(spec: str | None = None, zhivoy: str | None = None) -> dict:
    """→ {'ok', 'dir', 'name', 'files', 'bad': [файлы, не сошедшиеся], 'prichiny': [строки], 'sums_sha'}; не бросает (снимка нет — ok False с причиной)."""
    r = {'ok': False, 'dir': None, 'name': None, 'files': None, 'bad': [], 'prichiny': [], 'sums_sha': None}
    try:
        d, ptr_sha = TE.snapshot_dir(spec, zhivoy)
    except TE.EtazhiError as e:
        r['prichiny'].append(e.detail)
        return r
    r['dir'], r['name'] = str(d), d.name
    n, bad = TE.verify_snapshot(d)
    r['files'], r['bad'] = n, list(bad)
    if n is None:
        r['prichiny'].append('нет SHA256SUMS: сверять нечем')
        return r
    if bad:
        r['prichiny'].append('не сошлось с SHA256SUMS: %d файл(ов)' % len(bad))
    r['sums_sha'] = TE.sha_file(d / 'SHA256SUMS')
    if ptr_sha and r['sums_sha'] != ptr_sha:
        r['prichiny'].append('SHA256SUMS снимка (%s…) ≠ указатель (%s…)' % (r['sums_sha'][:12], ptr_sha[:12]))
    for need in TE.SNAP_NUZHNYE:
        if not (d / need).exists():
            r['prichiny'].append('в снимке нет %s' % need)
    r['ok'] = not r['prichiny']
    return r


SLUZHBA = 'remlab-trial-worker'


def okruzhenie_sluzhby(unit: str = SLUZHBA) -> dict:
    """`Environment=` живой службы воркера: обход зовёт сторожа из своей оболочки, где UCHETKI_RULES и OPUS_AGENT_WEEK_* нет. Нет systemd или службы — {}."""
    try:
        out = subprocess.run(['systemctl', '--user', 'show', unit, '-p', 'Environment', '--value'], capture_output=True, text=True, timeout=10).stdout
        return dict(x.split('=', 1) for x in shlex.split(out) if '=' in x)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def razbor_dopuska(src: str):
    """`week_allow` из ТЕКСТА `opus_agent.py` снимка (им читает читалка), не из репозитория: формат допуска у снимка может отставать. Берутся только сам разбор,
    его образец и исключение — остальной модуль не исполняется и в папку снимка ничего не пишется."""
    nuzhny = [n for n in ast.parse(src).body
              if (isinstance(n, ast.ClassDef) and n.name == 'AgentStop') or (isinstance(n, ast.FunctionDef) and n.name == 'week_allow')
              or (isinstance(n, ast.Assign) and any(getattr(t, 'id', None) == 'ALLOW_RX' for t in n.targets))]
    ns = {'os': os, 're': re, 'time': time}
    exec(compile(ast.Module(body=nuzhny, type_ignores=[]), 'opus_agent.py снимка', 'exec'), ns)  # noqa: S102 — свой же снимок, сверенный по SHA256SUMS
    return ns['week_allow']


def stop_chitalki(src: str, env, now: float) -> tuple[int, str]:
    """С какого % недели читалка с таким `opus_agent.py` встаёт в день `now` (UTC) → (%, почему) — те же условия, что `opus_agent.gate`. Даты допуска —
    отдельные дни (одна или две), не диапазон: так читает `week_allow` снимка."""
    m = re.search(r'^WEEK_STOP\s*=\s*(\d+)', src, re.M)
    if not m:
        raise ValueError('в opus_agent.py снимка нет WEEK_STOP')
    stop = int(m.group(1))
    if 'def week_allow' not in src:
        return stop, 'WEEK_STOP снимка, разовых допусков он не знает'
    hard = int((env.get('OPUS_AGENT_WEEK_HARD') or '').strip() or stop)
    allow = razbor_dopuska(src)(env.get('OPUS_AGENT_WEEK_ALLOW') or '')
    if allow is None:
        return min(stop, hard), 'WEEK_STOP снимка, допуска нет'
    den = time.strftime('%Y-%m-%d', time.gmtime(now))
    if den not in allow['dates']:
        return min(stop, hard), 'допуск %s на %s — на %s не действует' % (allow['tg'], ' и '.join(allow['dates']), den)
    return hard, 'живой допуск %s, потолок OPUS_AGENT_WEEK_HARD' % allow['tg']


def vybor_vyshe_stopa(spec: str | None = None, env=None, now: float | None = None, zhivoy: str | None = None) -> str:
    """'' — тихо; иначе строка тревоги: учётки выбираются до большего % недели, чем тот, с которого читалка живого снимка встаёт. Только чтение, не бросает."""
    env = os.environ if env is None else env
    now = time.time() if now is None else now
    try:
        d, _ = TE.snapshot_dir(spec or env.get('TRIAL_ETAZHI_SNAP') or None, zhivoy or env.get('TRIAL_ETAZHI_ZHIVOY') or None)
        agent = Path(d) / 'tools' / 'floorplan' / 'opus_agent.py'
        if not agent.is_file():                                # снимок без читалки-агента падает на чтении сам, громко
            return ''
        src = agent.read_text(encoding='utf-8')
        stop, kak = stop_chitalki(src, env, now)
        zavtra, kak_zavtra = stop_chitalki(src, env, now + 86400)
        import uchetki
        vybor = uchetki.thresholds(uchetki.load_rules(env.get('UCHETKI_RULES') or uchetki.RULES_DEFAULT), env)[1]
    except Exception as e:  # noqa: BLE001
        return 'выбор учёток и стоп читалки не сверены: %s: %s' % (type(e).__name__, str(getattr(e, 'detail', e))[:200])
    if vybor > stop:
        return 'выбор учёток берёт учётку, пока неделя < %d %%, а читалка снимка %s встаёт с %d %% (%s) — задания упрутся в стоп' % (vybor, Path(d).name, stop, kak)
    if vybor > zavtra:
        return ('продлить допуск: с завтрашнего дня (UTC) читалка снимка %s будет вставать с %d %% (%s), а учётки берутся, пока неделя < %d %%'
                % (Path(d).name, zavtra, kak_zavtra, vybor))
    return ''


def pravila_vyshe_main(spec: str | None = None, zhivoy: str | None = None) -> str:
    """'' — тихо; иначе строка тревоги: правила живого снимка не такие, как в main (список — `snimok_pravila`; T-20261219-staryj-snimok). Не бросает."""
    try:
        import snimok_pravila as SP
        d, _ = TE.snapshot_dir(spec, zhivoy)
        r = SP.proverit(d, SP.chitat_main_git(os.environ.get('SNIMOK_PRAVILA_REF') or 'origin/main'))
    except Exception as e:  # noqa: BLE001
        return 'правила снимка и main не сверены: %s: %s' % (type(e).__name__, str(getattr(e, 'detail', e))[:200])
    if r['ok']:
        return ''
    return 'правила снимка %s не такие, как в main: %s%s — %s' % (Path(d).name, '; '.join(r['rashozhdeniya'][:4]), ' …(+%d)' % (len(r['rashozhdeniya']) - 4) if len(r['rashozhdeniya']) > 4 else '', SP.KOMANDA)


STEND_ZHIVOY_DEFAULT = '/mnt/test-sreda/stend/voronka/ZHIVOY'
STEND_KOMANDA = 'sudo bash infra/test-env/stend-snimok.sh proba, затем ustanovit (лист директору; воркер стенда перезапускается сам, только без задания)'


def _sha_ukazatelya(p: Path) -> str | None:
    """Строка 2 указателя ZHIVOY (sha256 SHA256SUMS снимка); нет файла/строки/не 64 hex — None."""
    try:
        s = p.read_text(encoding='utf-8').splitlines()
    except OSError:
        return None
    return s[1].strip() if len(s) > 1 and re.fullmatch(r'[0-9a-f]{64}', s[1].strip()) else None


def stend_otstaet(prod: str | None = None, stend: str | None = None, journal: str | None = None, env=None) -> str:
    """'' — тихо; иначе строка тревоги: прод уже сменил живой снимок, а указатель СТЕНДА остался на прежнем (Z101, 24.12: стенд на v17 без пути «API» при проде на z120 —
    задание стенда упало pipeline_error). Стенд впереди прода (кандидат на проверке: его sha в журнале прода ещё не встречался) — норма, тихо. Нет указателя стенда
    (машина без стенда), нет указателя/журнала прода — тихо (про прод скажет `proverit`). Только чтение, не бросает."""
    env = os.environ if env is None else env
    try:
        st = Path(stend or env.get('STEND_ZHIVOY') or STEND_ZHIVOY_DEFAULT)
        if not st.is_file():
            return ''
        pr = Path(os.path.expanduser(prod or env.get('TRIAL_ETAZHI_ZHIVOY') or TE.ZHIVOY_DEFAULT))
        zh = Path(journal) if journal else pr.parent / 'ZHIVOY-ZHURNAL.md'
        sp, ss = _sha_ukazatelya(pr), _sha_ukazatelya(st)
        if not sp or not ss or sp == ss:
            return ''
        if ss not in zh.read_text(encoding='utf-8'):           # стенд на снимке, которого прод не включал, — кандидат впереди прода
            return ''
    except Exception:  # noqa: BLE001 — сторож не роняет обход
        return ''
    return 'снимок СТЕНДА (%s…) отстал от прода (%s…): прод включил новый, стенд читает старым кодом — задания стенда не повторят прод. Обновить: %s' % (ss[:12], sp[:12], STEND_KOMANDA)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='сверка ЖИВОГО снимка /try с его SHA256SUMS (как боевой resolve_snapshot)')
    ap.add_argument('--snap', help='папка снимка или указатель (по умолчанию — как у боевого /try: TRIAL_ETAZHI_SNAP, иначе ZHIVOY)')
    ap.add_argument('--zhivoy', help='указатель ZHIVOY (по умолчанию — TRIAL_ETAZHI_ZHIVOY или ZHIVOY_DEFAULT)')
    ap.add_argument('--json', action='store_true', help='вывод одним JSON')
    a = ap.parse_args(argv)
    r = proverit(a.snap or os.environ.get('TRIAL_ETAZHI_SNAP') or None, a.zhivoy)
    r['vybor'] = vybor_vyshe_stopa(a.snap, {**os.environ, **okruzhenie_sluzhby()}, zhivoy=a.zhivoy)
    r['pravila'] = pravila_vyshe_main(a.snap, a.zhivoy)
    r['stend'] = stend_otstaet(a.zhivoy)
    if a.json:
        print(json.dumps(r, ensure_ascii=False))
    elif r['ok']:
        print('снимок %s сошёлся: %d файлов, SHA256SUMS %s…' % (r['name'], r['files'], r['sums_sha'][:12]))
    else:
        print('❗ снимок %s НЕ сходится: %s' % (r['name'] or '(не найден)', '; '.join(r['prichiny'])))
        for f in r['bad']:
            print('  - ' + f)
    if r['vybor'] and not a.json:
        print('❗ ' + r['vybor'])
    if r['pravila'] and not a.json:
        print('❗ ' + r['pravila'])
    if r['stend'] and not a.json:
        print('❗ ' + r['stend'])
    return 0 if r['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
