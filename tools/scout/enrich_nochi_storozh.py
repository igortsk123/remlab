#!/usr/bin/env python3
"""Сторож ночного обогащения (Z511, по отчёту Z493): «enrich за ночь = 0 или не шёл → строка директору с причиной и числами».

Читает последний завершённый прогон в refresh.log (только чтение) и говорит один из случаев:
  не шёл   — прогон дошёл до «готово», а шага enrich в нём нет (цепочка встала раньше; причина — строка перед «не идём»);
  мало     — «обогащено X/Y»: Y > 0 и (X = 0 или X < порог_доли × Y) (шаг при этом мог быть res=ok — так было 19.12);
  потолок  — «дневной лимит … ОТПРАВКА ОТМЕНЕНА» по enrich (своя причина: порцию не отправили, не авария шлюза); отмена — другая причина отмены платного шага;
  выкл     — платные шаги выключены (openai.off): enrich пропущен; упал — шаг enrich с rc≠0 без строки «обогащено»;
  норма    — иначе (молчим): «к обогащению: 0» (остаток 0 — штатная пустая ночь после добивки), «обогащено 0/0»; прогон ещё идёт — молчим.
Рубильник — файл правил enrich-nochi-storozh.json (enabled=false по умолчанию; env ENRICH_NOCHI_STOROZH=0 гасит всегда, =1 включает).
Выключен — ничего не печатает и не шлёт, код 0. Включён: печатает текст; с --alert шлёт его в DIR через alert.sh не чаще раза в сутки.
Код возврата: 0 — норма/выключен/идёт, 1 — тревога, 2 — ошибка запуска. Ничего не пишет в базу и не платит.

  python3 enrich_nochi_storozh.py [--log refresh.log] [--alert]
  python3 enrich_nochi_storozh.py --selftest
"""
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RUN_START = re.compile(r'^=== (\d{4}-\d\d-\d\d) \d\d:\d\d:\d\d старт ===')
RUN_END = re.compile(r'^=== \d{4}-\d\d-\d\d \d\d:\d\d:\d\d готово')
GOT = re.compile(r'^обогащено (\d+)/(\d+) за ')
OSTATOK = re.compile(r'^к обогащению: (\d+)')
OFF = 'платный шаг «enrich» пропущен'          # refresh_daily.sh:paid_step при openai.off
STOP = 'дальше по цепочке не идём'


def config() -> dict:
    """Правила + env: {'enabled': bool, 'porog_doli': float}."""
    try:
        cfg = json.load(open(os.path.join(HERE, 'rules', 'enrich-nochi-storozh.json'), encoding='utf-8'))
    except (OSError, ValueError):
        cfg = {}
    on = bool(cfg.get('enabled', False))
    env = os.environ.get('ENRICH_NOCHI_STOROZH')
    if env in ('0', '1'):
        on = env == '1'
    return {'enabled': on, 'porog_doli': float(cfg.get('porog_doli', 0.5))}


def last_run(lines: list[str]) -> tuple[str, list[str], bool] | None:
    """(дата, строки, завершён) последнего прогона; нет «старт» — None."""
    i = max((k for k, ln in enumerate(lines) if RUN_START.match(ln)), default=None)
    if i is None:
        return None
    block = lines[i:]
    return RUN_START.match(block[0]).group(1), block, any(RUN_END.match(ln) for ln in block)


def analiz(lines: list[str], porog_doli: float = 0.5) -> tuple[str, str] | None:
    """(вид, текст) тревоги по логу или None. Вид: 'ne_shel' | 'malo'."""
    r = last_run([ln.rstrip('\n') for ln in lines])
    if r is None or not r[2]:
        return None
    data, block, _ = r
    steps = [ln for ln in block if ln.startswith('STEPTIME ')]
    enr = next((ln for ln in steps if ' name=enrich ' in ln + ' '), None)
    if enr is None and any(OFF in ln for ln in block):
        return 'vykl', f'прогон {data}: enrich пропущен — платные шаги выключены (openai.off)'
    if enr is None:
        why = next((block[k - 1].strip() for k, ln in enumerate(block) if STOP in ln and k), '')
        last = re.search(r'name=(\S+)', steps[-1]).group(1) if steps else 'нет шагов'
        return 'ne_shel', f'прогон {data}: enrich НЕ шёл — цепочка встала после «{last}», выполнено {len(steps)} шагов' + (f'; причина: {why[:160]}' if why else '')
    got = [GOT.match(ln) for ln in block]
    got = [m for m in got if m]
    if got:
        x, y = int(got[-1].group(1)), int(got[-1].group(2))
        if y > 0 and (x == 0 or x < porog_doli * y):          # y=0 — брать нечего, не авария
            res = (re.search(r'res=(\S+)', enr) or [None, '?'])[1]
            return 'malo', f'прогон {data}: enrich обогатил {x} из {y} (порог {porog_doli:.0%}), шаг res={res} — проверь шлюз и ключ'
        return None
    # строки «обогащено X/Y» нет: шаг либо нечего делать (остаток 0 — штатная пустая ночь, молчим), либо отправку остановили, либо он упал
    rc = int((re.search(r'rc=(\d+)', enr) or [None, '0'])[1])
    n_ost = next((int(m.group(1)) for m in (OSTATOK.match(ln) for ln in block) if m), None)
    stop = next((ln.strip() for ln in block if 'ОТПРАВКА ОТМЕНЕНА' in ln and 'enrich' in ln), '')
    if stop:
        if 'дневной лимит' in stop or 'потолок дня не задан' in stop:
            return 'potolok', f'прогон {data}: enrich НЕ отправил порцию — потолок дня: {stop[:200]}' + (f'; в очереди было {n_ost}' if n_ost else '')
        return 'otmena', f'прогон {data}: enrich НЕ отправил порцию — отмена платного шага: {stop[:200]}' + (f'; в очереди было {n_ost}' if n_ost else '')
    if rc != 0:
        return 'upal', f'прогон {data}: шаг enrich упал (rc={rc})' + (f'; в очереди было {n_ost}' if n_ost else '')
    return None                                            # остаток 0 («к обогащению: 0») или всё уже обогащено — штатная пустая ночь


def main(argv: list[str]) -> int:
    if '--selftest' in argv:
        return selftest()
    cfg = config()
    if not cfg['enabled']:
        return 0
    log = argv[argv.index('--log') + 1] if '--log' in argv else os.path.join(HERE, 'refresh.log')
    try:
        lines = open(log, encoding='utf-8', errors='replace').read().splitlines()
    except OSError as e:
        print(f'не прочитан журнал: {type(e).__name__}', file=sys.stderr)
        return 2
    a = analiz(lines, cfg['porog_doli'])
    if a is None:
        return 0
    text = f'remlab: ❗ {a[1]} · лимит {os.environ.get("ENRICH_DAILY_LIMIT", "200")}'
    print(text)
    if '--alert' in argv:
        mark = os.path.join(HERE, 'enrich-nochi-storozh.sent')               # метка «сегодня уже слали»
        day = a[1].split()[1]
        if not (os.path.exists(mark) and open(mark, encoding='utf-8').read().strip() == day):
            subprocess.run(['bash', os.path.join(HERE, 'alert.sh'), text], env={**os.environ, 'ALERT_TO': 'director'}, check=False)
            open(mark, 'w', encoding='utf-8').write(day)
    return 1


def selftest() -> int:
    def run(*enr, end=True, stop=''):
        out = ['=== 2026-12-30 10:40:01 старт ===', 'STEPTIME name=load3 start=a end=b sec=32 rc=0 res=warn cpu=1.0']
        if stop:
            out += ['WARN:shrink: магазин пропущен', 'загрузка упала — ' + STOP]
        out += list(enr)
        return out + (['=== 2026-12-30 18:00:00 готово (фиды ok=9) ==='] if end else [])
    ok = run('обогащено 172/172 за 141 с; среднее качество 0.79', 'STEPTIME name=enrich start=a end=b sec=141 rc=0 res=ok cpu=8.0')
    zero = run('обогащено 0/177 за 257 с; среднее качество 0.00', 'STEPTIME name=enrich start=a end=b sec=257 rc=0 res=ok cpu=8.0')
    none = run(stop=True)
    assert analiz(ok) is None
    assert analiz(zero)[0] == 'malo' and '0 из 177' in analiz(zero)[1] and 'res=ok' in analiz(zero)[1]
    a = analiz(none)
    assert a[0] == 'ne_shel' and 'после «load3»' in a[1] and 'магазин пропущен' in a[1]
    assert analiz(run(end=False, stop=True)) is None                        # прогон ещё идёт — молчим
    assert analiz(['просто строки']) is None
    assert analiz(zero, 0.0) is not None and analiz(run('обогащено 80/177 за 1 с', 'STEPTIME name=enrich start=a end=b sec=1 rc=0 res=ok')) is not None
    print('selftest ok')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
