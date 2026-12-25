#!/usr/bin/env python3
"""AD2 · ПЕРЕОСНОВА ПОЗИЦИИ ЖУРНАЛА после правки уже принятых строк (Z76, 25.12).

Дозапись (`dozapis.py`) помнит у каждого журнала позицию: байты и SHA принятого начала файла. Журнал дописывают — позиция
сдвигается; журнал ПЕРЕПИСАЛИ — отказ «переписан или откачен, а не дописан», обход не собирается. Так случилось 25.12 ~07:10:
в `journal-common.jsonl` (D05c) в одной уже принятой строке заменили токен бота на «<токен скрыт>» (число строк то же, дописано
ещё 422). Содержательно ничего не потеряно, но SHA начала другой.

Этот инструмент честно подтверждает такую правку и сдвигает позицию — одним событием `ad2.poziciya` с пометкой `pereosnova`:
  • принятые строки журнала (первые `strok` по позиции) сверяются со строками, дословно сохранёнными в `legacy` при приёме;
  • текст `nachalo` вправе измениться ТОЛЬКО заменой токена бота (число, двоеточие, от 30 знаков букв/цифр/«_»/«-») на «<токен скрыт>»: старый текст после такой маскировки
    должен совпасть с новым (пробелы сразу после метки — добивка до прежней длины — не в счёт); обрезка, пустое, другой текст, null, другой токен — отказ;
  • отличаться может только то, что разрешено явно (`--polya`, по умолчанию одно поле `nachalo` — текст сообщения): тот же набор
    ключей, те же значения остальных полей. Иное (другая строка, удалена, добавлена посреди, файл короче) — отказ, ничего не пишется;
  • без `--da` — только показ (что разойдётся и какая будет новая позиция); с `--da` — одна запись в базу.
Старые строки в `legacy` не трогаются (их правка — отдельное решение владельца базы).

    python pereosnova.py БАЗА --istochnik D05c --fayl journal-common.jsonl [--polya nachalo] [--da]
"""
import argparse
import json
import os
import re
import shutil
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import dozapis as dz  # noqa: E402
import store as s  # noqa: E402


TOKEN = re.compile(r'\d+:[\w-]{30,}')                               # токен Telegram-бота: число, двоеточие, 35 знаков [A-Za-z0-9_-]
SKRYT = '<токен скрыт>'
TEKST = 'nachalo'                                                 # текст сообщения: меняться может ТОЛЬКО заменой токена на SKRYT (остальные явно разрешённые поля — по слову директора как есть)


def maskirovat(t: str) -> str:
    return TOKEN.sub(SKRYT, t)


def bez_otbivki(t: str) -> str:
    """Пробелы сразу после метки не считаются: при скрытии 25.12 метку добивали пробелами (D05c, строка 2008: токен 46 знаков → метка и 23 пробела)."""
    return re.sub(re.escape(SKRYT) + ' +', SKRYT, t)


def tolko_zamena_tokena(staroe, novoe) -> bool:
    """Новый текст — старый, где каждый токен бота заменён на «<токен скрыт>» (после метки допустимы добивочные пробелы), и в старом токен БЫЛ.
    Обрезка, пустое, другой текст, null, ДРУГОЙ токен вместо прежнего — нет."""
    return (isinstance(staroe, str) and isinstance(novoe, str) and staroe != novoe and bool(TOKEN.search(staroe))
            and maskirovat(novoe) == novoe and bez_otbivki(maskirovat(staroe)) == bez_otbivki(novoe))


def plan(c, zs: str, zh: bytes, polya=('nachalo',)):
    """(новая позиция, [изменённые строки]) или Conflict. Только чтение."""
    s.check(zs in dz.ZHURNALY, f'источник {zs} — не журнал владельца ({", ".join(dz.ZHURNALY)})')
    bajty0, sha0, strok0 = dz.poziciya(c, zs)
    s.check(strok0 > 0, f'у {zs} нет принятых строк — переосновывать нечего')
    stroki = zh.split(b'\n')
    polnyh = zh.count(b'\n')
    s.check(polnyh >= strok0, f'в файле {polnyh} целых строк, принято {strok0} — файл короче принятого, это откат, а не правка')
    rasx = dz.raskhozhdeniya(c, zs, zh, strok0, predel=10 ** 9)
    izm = []
    for k, staraya, novaya in rasx:
        s.check(staraya is not None, f'строка {k}: в базе нет принятого текста — сверить вручную')
        try:
            a, b = json.loads(staraya), json.loads(novaya)
        except ValueError:
            s.check(False, f'строка {k}: не разобрать как JSON — сверить вручную')
        s.check(isinstance(a, dict) and isinstance(b, dict) and set(a) == set(b),
                f'строка {k}: набор полей другой — это не правка текста, сверить вручную')
        raznye = sorted(x for x in a if a[x] != b[x])
        s.check(raznye and all(x in polya for x in raznye),
                f'строка {k}: разошлись поля {raznye}, разрешено только {list(polya)} — сверить вручную')
        s.check(TEKST not in raznye or tolko_zamena_tokena(a[TEKST], b[TEKST]),
                f'строка {k}: поле {TEKST} изменено не только заменой токена на «{SKRYT}» (обрезка, пустое, другой текст) — это порча, а не скрытие токена; сверить вручную')
        izm.append({'strok': k, 'polya': raznye})
    pref = b''.join(x + b'\n' for x in stroki[:strok0])
    return {'bajty': len(pref), 'sha': s.sha(pref), 'strok': strok0, 'bylo': {'bajty': bajty0, 'sha': sha0}, 'izmeneny': izm}, pref


def kopiya_do(db, sha: str) -> str:
    """Копия базы рядом (<база>.do-pereosnovy-<sha12>.sqlite) средствами sqlite (согласованная, в том числе при живой записи). Нет места/не записалось — Conflict."""
    dst = f'{db}.do-pereosnovy-{sha[:12]}.sqlite'
    s.check(not os.path.exists(dst), f'копия {dst} уже есть — не перезаписываю, сверить вручную')
    try:
        s.check(shutil.disk_usage(os.path.dirname(os.path.abspath(db))).free > os.path.getsize(db) * 1.5, 'мало места для копии базы — переоснова не делается')
        src = sqlite3.connect(f'file:{db}?mode=ro', uri=True)
        try:
            out = sqlite3.connect(dst)
            try:
                src.backup(out)
            finally:
                out.close()
        finally:
            src.close()
        chk = sqlite3.connect(f'file:{dst}?mode=ro', uri=True)
        try:
            s.check(chk.execute('PRAGMA integrity_check').fetchone() == ('ok',), 'копия базы не прошла проверку целостности')
        finally:
            chk.close()
    except (OSError, sqlite3.Error) as e:
        raise s.Conflict(f'копия базы не сделана ({e}) — переоснова не делается')
    return dst


def pereosnova(db, zs: str, fayl, polya=('nachalo',), da=False):
    zh = open(fayl, 'rb').read()
    with s.tx(db, read=True) as c:                                   # сперва только чтение: разбор и решение «писать ли»
        p, _ = plan(c, zs, zh, tuple(polya))
    if not da:
        return p, 'proba'
    if p['sha'] == p['bylo']['sha']:
        return p, 'uzhe_verno'                                       # начало файла и так совпадает — делать нечего
    p['kopiya_do'] = kopiya_do(db, p['sha'])                         # копия базы ДО записи; не сделалась (нет места) — отказ, ничего не пишется
    with s.tx(db) as c:
        p2, _ = plan(c, zs, zh, tuple(polya))                        # между копией и записью база могла сдвинуться — план пересчитан под замком записи
        s.check(p2['sha'] == p['sha'] and p2['bylo'] == p['bylo'], 'база изменилась между разбором и записью — повторить')
        s.audit(c, 'ad2.poziciya', 'pereosnova:' + p['sha'][:12], 'direktor', istochnik=zs, bajty=p['bajty'], sha=p['sha'],
                strok=p['strok'], pereosnova={'stroki': [x['strok'] for x in p['izmeneny']], 'polya': list(polya),
                                              'bylo_bajty': p['bylo']['bajty'], 'bylo_sha': p['bylo']['sha']})
    return p, 'zapisano'


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('db')
    a.add_argument('--istochnik', required=True)
    a.add_argument('--fayl', required=True)
    a.add_argument('--polya', default='nachalo', help='какие поля вправе отличаться (через запятую)')
    a.add_argument('--da', action='store_true', help='записать (без него — только показ)')
    x = a.parse_args()
    try:
        p, status = pereosnova(x.db, x.istochnik, x.fayl, [t for t in x.polya.split(',') if t], x.da)
    except s.Conflict as e:
        print('ОТКАЗ: ' + str(e), file=sys.stderr)
        sys.exit(2)
    print(json.dumps({'result': status, **p}, ensure_ascii=False, indent=1, sort_keys=True))
