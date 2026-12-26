#!/usr/bin/env python3
"""AD2-5 · п. 4: ВОССТАНОВЛЕНИЕ ПОСЛЕ СБОЕВ (plan-ad2-5.md §4; советник 18.12 §149).

  • сбой шага обхода (ad2-obhod.sh: каждый шаг отдельно) — строка в `sboi.jsonl` (AD2_SBOI); в короткую сводку следующего выпуска —
    «❗ AD2: шаг … упал (код N)»; остальные шаги идут, дозапись и выпуск повторяются со следующего обхода (позиция и слот);
  • раз в час — резервная копия базы штатным backup (d_repeticiya.bekap) в `rezerv/` (AD2_REZERV), хранится 6 последних;
  • PRAGMA integrity_check не «ok» — код базу НЕ подменяет: готовит восстановление из последней целой копии в отдельную папку
    и пишет директору команду (включение восстановленной — только новым instance, решение директора — комплект);
  • счёт суток — шагом обхода: прошло 4 ч с прошлой строки «СЧЁТ СУТОК» в журнале испытания — пишет новую (в тени — только журнал решений);
  • свободной памяти < 1 ГБ — тяжёлые шаги (копия, счёт) откладываются со строкой.
Режим п. 4 (resheniya.rezhimy): ten — решения только в журнал (копия, счёт не делаются); vkl — делаются. Сбои пишутся всегда.

    python vosstanovlenie.py sboj <шаг> <код> [--hvost ТЕКСТ]      python vosstanovlenie.py obhod <база> [--hod hod.txt]
"""
import collections
import glob
import json
import os
import re
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import d_repeticiya as rep  # noqa: E402
import resheniya as rs  # noqa: E402
import store as s  # noqa: E402

HRANIT = 6
CHAS = 3600
SCHET_KAZHDYE = 4 * CHAS
PAMYAT_MIN_KB = 1024 * 1024
LONDON = ZoneInfo('Europe/London')
METKA_SCHETA = 'СЧЁТ СУТОК AD2'


def sboj(shag, kod, hvost='', now=None):
    """Строка о сбое шага — в файл (база может быть недоступна)."""
    f = rs.put('sboi.jsonl', 'AD2_SBOI')
    os.makedirs(os.path.dirname(f), exist_ok=True)
    hvost = hvost.encode('utf-8', 'replace').decode()              # `tail -c` режет русскую букву пополам — строка о сбое терялась (20.12)
    z = dict(vremya=(now or datetime.now(timezone.utc)).isoformat(timespec='seconds'), shag=shag, kod=int(kod), hvost=hvost[-300:])
    with open(f, 'a', encoding='utf-8') as fh:
        fh.write(json.dumps(z, ensure_ascii=False) + '\n')
    return z


def sboi_s(ot):
    try:
        zz = [json.loads(x) for x in open(rs.put('sboi.jsonl', 'AD2_SBOI'), encoding='utf-8') if x.strip()]
    except OSError:
        return []
    ot = datetime.fromisoformat(ot.replace('Z', '+00:00'))
    return [z for z in zz if datetime.fromisoformat(z['vremya']) >= ot]


STOP_SHAGI = ('sverka', 'srez', 'dozapis')          # упал — сводки нет; после остальных шагов обход идёт дальше (аудит 16)


def stroki_svodki(c, ot):
    """Строки AD2-5 в короткую сводку: ❗ сбои шагов с ot + «🤖 решений за обход…» (п. 5) + указания (п. 3)."""
    skolko = collections.Counter((z['shag'], z['kod']) for z in sboi_s(ot))
    out = [(f'❗ AD2: обход прерван на шаге «{shag}» (код {kod})' if shag in STOP_SHAGI else
            f'❗ AD2: шаг «{shag}» упал (код {kod}), остальные шаги прошли') + (f' ×{n}' if n > 1 else '') for (shag, kod), n in skolko.items()]
    import otmetka
    v = otmetka.stroka()                                          # внешний сторож сам замолчал (аудит 16 п. 4)
    if v:
        out.append(v)
    try:                                                          # Z140: сводка, сторож и будильник — не одним кодом (ad2-version-check) или сверка молчит → красная строка
        import version_check
        v = version_check.stroka_svodki()
    except Exception:  # noqa: BLE001 — сверка не готова/не заведена: сводка выходит как раньше
        v = ''
    if v:
        out.append(v)
    r = rs.stroka_svodki(c, ot)
    if r:
        import ukazaniya as uk
        u = uk.stroka(c, ot)
        out.append(r + (f' · {u}' if u else ''))
    return out


def pamyat_kb():
    try:
        for x in open('/proc/meminfo', encoding='utf-8'):
            if x.startswith('MemAvailable:'):
                return int(x.split()[1])
    except OSError:
        pass
    return None


def celaya(path):
    try:
        c = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
        try:
            return c.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        finally:
            c.close()
    except sqlite3.Error:
        return False


def kopii(papka):
    return sorted(glob.glob(os.path.join(papka, 'ad2-*.sqlite')))


def bekap(db, papka, now):
    """Копия раз в час; лишние сверх HRANIT — только свои файлы ad2-*.sqlite в своей папке. → путь или None (рано)."""
    k = kopii(papka)
    if k and now.timestamp() - os.stat(k[-1]).st_mtime < CHAS - 120:
        return None
    os.makedirs(papka, exist_ok=True)
    dst = os.path.join(papka, f'ad2-{now:%Y%m%d-%H%M}.sqlite')
    rep.bekap(db, dst)
    for star in kopii(papka)[:-HRANIT]:
        os.remove(star)
    return dst


def podgotovit_vosstanovlenie(papka, now):
    """Порченая база: последняя целая копия → отдельная папка vosst-<время>/; → (путь, команда директору) или (None, причина)."""
    for k in reversed(kopii(papka)):
        if celaya(k):
            d = os.path.join(papka, f'vosst-{now:%Y%m%d-%H%M}')
            os.makedirs(d, exist_ok=True)
            dst = os.path.join(d, 'ad2.sqlite')
            shutil.copy2(k, dst)
            return dst, (f'база AD2 порчена; восстановление готово: {dst} (из {os.path.basename(k)}). Включить — решение директора, '
                         f'только новым instance: заморозить старую, перенести, pereklyuchenie.py aktivirovat с новой сессией')
    return None, 'база AD2 порчена, целой копии нет — нужен директор'


def schet_nuzhen(hod, now):
    """Прошло ≥ 4 ч с прошлой строки «СЧЁТ СУТОК AD2» в журнале испытания (время — «дд.мм ЧЧ:ММ» в строке, по Лондону);
    строки пишут и шаг обхода, и прежний фоновый счётчик — дублей нет."""
    try:
        lines = [x for x in open(hod, encoding='utf-8', errors='replace') if METKA_SCHETA in x]
    except OSError:
        return False
    for x in reversed(lines):
        m = re.search(r'(\d{2})\.(\d{2}) (\d{2}):(\d{2})', x)
        if m:
            t = datetime(now.year, int(m[2]), int(m[1]), int(m[3]), int(m[4]), tzinfo=LONDON)
            return (now - t).total_seconds() >= SCHET_KAZHDYE - 120
    return True


def obhod(db, *, hod=rs.HOD, now=None, pamyat=pamyat_kb, schet=None):
    """Один обход п. 4. → dict(rezhim, celaya, kopiya, schet, otlozheno, direktoru)."""
    rezhim = rs.rezhimy()['p4']
    now = now or datetime.now(timezone.utc)
    papka = rs.put('rezerv', 'AD2_REZERV')
    it = dict(rezhim=rezhim, celaya=celaya(db), kopiya=None, schet=None, otlozheno=[], direktoru=None)
    if rezhim == 'off':
        return it
    if not it['celaya']:
        if rezhim == 'vkl':
            _, it['direktoru'] = podgotovit_vosstanovlenie(papka, now)
        else:
            it['direktoru'] = 'тень: база не прошла integrity_check — подготовил бы восстановление из копии'
        sboj('integrity_check', 1, it['direktoru'], now)
        return it                                                   # в порченую базу журнал решений не пишем
    mal = (pamyat() or PAMYAT_MIN_KB) < PAMYAT_MIN_KB
    k = kopii(papka)
    kopiya_nuzhna = not k or now.timestamp() - os.stat(k[-1]).st_mtime >= CHAS - 120
    nuzhen_schet = schet is not None and hod and schet_nuzhen(hod, now)
    with s.tx(db) as c:
        for imya, nuzhno in (('копия базы', kopiya_nuzhna), ('счёт суток', nuzhen_schet)):
            if not nuzhno:
                continue
            if mal:
                it['otlozheno'].append(imya)
                rs.zapisat(c, 'p4', f'{imya} отложена', 'свободной памяти < 1 ГБ', f'MemAvailable {pamyat()} КБ', 'повтор следующим обходом',
                           ten=rezhim != 'vkl')
                continue
            rs.zapisat(c, 'p4', imya, 'раз в час' if imya == 'копия базы' else 'прошло 4 ч с прошлой строки счёта', str(db),
                       'не откатывается (копия/строка лишь добавляются)', ten=rezhim != 'vkl')
    if rezhim == 'vkl' and not mal:
        if kopiya_nuzhna:
            it['kopiya'] = bekap(db, papka, now)
        if nuzhen_schet:
            stroka = schet(db, now)
            with open(hod, 'a', encoding='utf-8') as f:
                f.write(f"{now.astimezone(LONDON):%a %d.%m %H:%M} AD2 (обход): {METKA_SCHETA}: {stroka}\n")
            it['schet'] = stroka
    return it


def schet_ispytaniya(ot):
    """Счёт суток (schetchik.schitat) одной строкой — как schetchik-4ch.sh."""
    def f(db, now):
        import schetchik
        d = schetchik.schitat(db, ot, now.strftime('%Y-%m-%dT%H:%MZ'))
        v, p = d['vypuski'], d['propuski']
        return (f"выпуски {v['vsego']} {v['po_sostoyaniyam']} · строк ≤ {v['strok_max']} · пропуски {p['vsego']} · ❗ {d['vosklicanij']} "
                f"ложных {d['lozhnye']['vsego']}")
    return f


if __name__ == '__main__':
    import argparse
    a = argparse.ArgumentParser()
    sub = a.add_subparsers(dest='cmd', required=True)
    b = sub.add_parser('sboj'); b.add_argument('shag'); b.add_argument('kod', type=int); b.add_argument('--hvost', default='')
    o = sub.add_parser('obhod'); o.add_argument('db'); o.add_argument('--hod', default=rs.HOD)
    o.add_argument('--schet-ot', help='начало суток испытания (UTC ISO) — счёт шагом обхода; нет — счёт не делается')
    x = a.parse_args()
    if x.cmd == 'sboj':
        print(json.dumps(sboj(x.shag, x.kod, x.hvost), ensure_ascii=False))
    else:
        print(json.dumps(obhod(x.db, hod=x.hod, schet=schet_ispytaniya(x.schet_ot) if x.schet_ot else None), ensure_ascii=False))
