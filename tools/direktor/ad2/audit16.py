#!/usr/bin/env python3
"""AD2 · ВЫГРУЗКА ДЛЯ АУДИТА (kit/MIGRATION.md «Для этапа 16»; владелец TG 7989: после суток испытания — советнику владельца).

Состав (MIGRATION): ссылка на реализацию и точный SHA, обезличенный профиль, перечень изменений, отчёт тестов и пропусков, журналы
имитаторов, результат пробного восстановления, пример полной трассы «сообщение → решение → задача → выпуск → квитанция», счётчик суток.
НЕ передаётся: токены и ключи, необработанные базы, личная переписка (тексты сообщений — только длина и sha256), номер чата (маска).
Формат — как отчёт A: таблицы, у каждой строки источник.

    python audit16.py БАЗА ПАПКА_ЗАДАЧИ ПАПКА_ВЫГРУЗКИ --ot ISO --do ISO [--zhurnal-schet N]
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import schetchik  # noqa: E402
import store as s  # noqa: E402

CHAT = re.compile(r'(tg-[\w-]+/)\d+')


def maska(t):
    return CHAT.sub(r'\1<чат>', t)


def git(*a):
    return subprocess.run(['git', '-C', HERE, *a], capture_output=True, text=True).stdout.strip()


def trassa(c):
    """Одна полная трасса: последний подтверждённый выпуск ← задача из его строк ← решение routing ← сообщение. Обезличено."""
    vypuski = c.execute("""SELECT r.id, r.text, d.receipt FROM reports r JOIN deliveries d ON d.report=r.id WHERE d.state='confirmed'
                           AND r.recipient<>'demo-bot/demo-owner' ORDER BY r.created DESC""").fetchall()
    if not vypuski:
        return dict(net='подтверждённых выпусков нет')
    for r in vypuski:                                                       # от нового к старому: первый выпуск с привязанной задачей
        for zn in re.findall(r'^\S+ (\d+)\\?\.', r[1], re.M):
            z = 'Z' + zn
            m = c.execute("""SELECT i.id, i.mid, i.received, i.kind, rt.disposition, rt.basis FROM routing rt JOIN inbox i ON i.id=rt.msg
                             WHERE rt.task=? ORDER BY i.received DESC LIMIT 1""", (z,)).fetchone()
            if not m:
                continue
            t_ = c.execute('SELECT state, version, rev FROM tasks WHERE id=?', (z,)).fetchone()
            hist = [k for (k,) in c.execute('SELECT kind FROM history WHERE subject IN (?,?,?) ORDER BY seq', (m[0], z, r[0]))]
            return dict(soobshchenie=dict(nomer=m[1], polucheno=m[2], tip=m[3], tekst='не передаётся (личная переписка)'),
                        reshenie=dict(disposition=m[4], osnovanie=m[5][:160]), zadacha=dict(id=z, state=t_[0], version=t_[1], rev=t_[2]),
                        vypusk=dict(id=maska(r[0])[-60:], strok=len(r[1].splitlines()), sha256=hashlib.sha256(r[1].encode()).hexdigest()),
                        kvitanciya='номер сообщения бота: ' + json.loads(r[2])[1] if r[2] else None, sobytiya=hist)
    return dict(net='ни в одном подтверждённом выпуске нет задачи с привязанным сообщением')


def vygruzit(db, zadacha, out, ot, do, zhurnal_schet=None):
    zadacha, out = Path(zadacha), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    sch = schetchik.schitat(db, ot, do, zhurnal_schet)
    for v in sch['vypuski']['spisok']:
        v['kvitanciya'] = 'есть' if v.get('kvitanciya') else None
    (out / 'schetchik.json').write_text(json.dumps(sch, ensure_ascii=False, indent=1), encoding='utf-8')
    with s.tx(db, True) as c:
        tr = trassa(c)
        sost = dict(mode=c.execute('SELECT mode, epoch FROM project').fetchone(),
                    zadachi=dict(c.execute('SELECT state, count(*) FROM tasks GROUP BY state').fetchall()),
                    vypuski=dict(c.execute('SELECT state, count(*) FROM deliveries GROUP BY state').fetchall()),
                    operacii=c.execute('SELECT count(*) FROM operations').fetchone()[0])
    (out / 'trassa.json').write_text(json.dumps(tr, ensure_ascii=False, indent=1), encoding='utf-8')
    for src, dst in ((zadacha / 'perenos' / 'verdikt-stroki.json', 'stend-stroki.json'), (zadacha / 'perenos' / 'verdikt.json', 'verdikt.json'),
                     (zadacha / 'perenos' / 'TEN-ITOG.md', 'ten-itog.md'), (zadacha / 'ten' / 'repeticiya-d-1' / 'zhurnal-imitatora.jsonl',
                     'zhurnal-imitatora.jsonl'), (zadacha / 'ten' / 'otkat-1' / 'itog-otkata.json', 'itog-otkata.json'),
                     (zadacha / 'G-e01-e24.json', 'matrica-e01-e24-ishodnaya.json')):
        if src.is_file():
            (out / dst).write_text(maska(src.read_text(encoding='utf-8')), encoding='utf-8')
    izm = git('log', '--oneline', 'origin/main..HEAD')
    md = [f'# AD2 · выгрузка для аудита (этап 16) · {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC', '',
          '| Что | Значение | Источник |', '|---|---|---|',
          f'| Реализация | ветка `aidir-2-main`, SHA `{git("rev-parse", "HEAD")}` | git |',
          f'| Комплект | AD25, файлы комплекта байт в байт (хеши — test_ad2_kak_komplekt) | tools/ops/tests |',
          f'| Профиль | узел директора · узел рабочих · одна SQLite (WAL, ≥ 3.51.3); приёмник Telegram — прежний бот, второго нет | обезличено |',
          f'| Режим на конец окна | {sost["mode"][0]}, epoch {sost["mode"][1]}; задачи {sost["zadachi"]}; выпуски {sost["vypuski"]}; операций {sost["operacii"]} | база |',
          f'| Окно испытания | {sch["okno"]["ot"]} … {sch["okno"]["do"]} | schetchik.json |',
          f'| Выпуски | {sch["vypuski"]["vsego"]} ({sch["vypuski"]["po_sostoyaniyam"]}), строк в выпуске не больше {sch["vypuski"]["strok_max"]} | schetchik.json |',
          f'| Пропуски слотов | {sch["propuski"]["vsego"]} | schetchik.json |',
          f'| ❗ всего / ложных | {sch["vosklicanij"]} / {sch["lozhnye"]["vsego"]} (причины — в файле) | schetchik.json |',
          f'| Слова без закрытия | AD2 {sch["bez_zakrytiya"]["ad2"]} (clarify {sch["bez_zakrytiya"]["iz_nih_clarify"]}), журнал {sch["bez_zakrytiya"]["zhurnal"]} | schetchik.json |',
          '| Стенд E01–E24 и вердикт | stend-stroki.json, verdikt.json | verdict.js комплекта |',
          '| Тень (3 обхода) | ten-itog.md | MIGRATION п. 5 |', '| Имитатор получателя | zhurnal-imitatora.jsonl | репетиция D |',
          '| Пробное восстановление / откат | itog-otkata.json | g_otkat.py |', '| Полная трасса | trassa.json | база (обезличено) |', '',
          '## Изменения (коммиты ветки поверх main)', '', '```', izm, '```', '',
          'Не передаётся: токены, ключи, необработанные базы, тексты переписки, номер чата.']
    (out / 'README.md').write_text('\n'.join(md) + '\n', encoding='utf-8')
    sekret = re.compile(r'\d{8,10}:[A-Za-z0-9_-]{30,}|(?:API_KEY|TOKEN|SECRET)\s*=\s*\S{8,}|sk-[A-Za-z0-9]{20,}|tg-[\w-]+/\d{5,}')
    bad = [p.name for p in out.iterdir() if p.suffix in ('.sqlite', '.db') or sekret.search(p.read_text(errors='ignore'))]
    gl = os.path.expanduser('~/.local/bin/gitleaks')
    if os.path.exists(gl) and subprocess.run([gl, 'detect', '--no-git', '--source', str(out), '--no-banner'], capture_output=True).returncode:
        bad.append('gitleaks')
    s.check(not bad, f'в выгрузку попало запрещённое: {bad}')
    return out


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('db'); a.add_argument('zadacha'); a.add_argument('out')
    a.add_argument('--ot', required=True); a.add_argument('--do', required=True); a.add_argument('--zhurnal-schet', type=int)
    x = a.parse_args()
    print(vygruzit(x.db, x.zadacha, x.out, schetchik.vremya(x.ot), schetchik.vremya(x.do), x.zhurnal_schet))
