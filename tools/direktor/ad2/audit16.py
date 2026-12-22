#!/usr/bin/env python3
"""AD2 · ВЫГРУЗКА ДЛЯ АУДИТА (kit/MIGRATION.md «Для этапа 16»; владелец TG 7989: после суток испытания — советнику владельца).

Состав (MIGRATION): ссылка на реализацию и точный SHA, обезличенный профиль, перечень изменений, отчёт тестов и пропусков, журналы
имитаторов, результат пробного восстановления, пример полной трассы «сообщение → решение → задача → выпуск → квитанция», счётчик суток.
НЕ передаётся: токены и ключи, необработанные базы, личная переписка (тексты сообщений — только длина и sha256), номер чата (маска).
Формат — как отчёт A: таблицы, у каждой строки источник.

    python audit16.py БАЗА ПАПКА_ЗАДАЧИ ПАПКА_ВЫГРУЗКИ --ot ISO --do ISO [--zhurnal-schet N]
        [--stend ПАПКА_СТЕНДА] [--transport ЖУРНАЛ…] [--vhody 8120,8122] [--dop ПАПКА_ПРИЛОЖЕНИЙ] [--zip]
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
import transport  # noqa: E402

CHAT = re.compile(r'(tg-[\w-]+/)\d+')
ADRESA = re.compile(r'\b\d{1,3}(?:\.\d{1,3}){3}\b|[\w.+-]+@[\w-]+\.[\w.]+')
CHATY = set()                                                              # номера чатов этой базы: маскируются в любом виде


def maska(t):
    t = ADRESA.sub('<адрес>', CHAT.sub(r'\1<чат>', t))
    for n in CHATY:
        t = re.sub(rf'(?<!\d){n}(?!\d)', '<чат>', t)
    return t


def chaty(c):
    r = {x.split('/')[-1] for (x,) in c.execute('SELECT DISTINCT recipient FROM reports')} | {x for (x,) in c.execute('SELECT DISTINCT chat FROM inbox')}
    return {x for x in r if x.isdigit() and len(x) >= 6}


def smena_roli(c):
    """События смены директора из журнала базы — по порядку, с номером строки."""
    return [dict(seq=q, vremya=at, sobytie=k, sessiya=a, podrobno=json.loads(d)) for q, at, k, a, d in c.execute(
        "SELECT seq,at,kind,actor,details FROM history WHERE kind IN ('draining','handover','transfer.basis','pereklyuchenie') ORDER BY seq")]


def marshrut(c, nomera):
    """Контрольные входы: сообщение → решение → задача. Текста и основания нет: в основании бывают слова владельца."""
    return [dict(nomer=n, vhod=[dict(polucheno=p, tip=k, redakciya=v, reshenie=d or 'НЕТ РЕШЕНИЯ', zadacha=t) for p, k, v, d, t in c.execute(
        'SELECT i.received,i.kind,i.rev,r.disposition,r.task FROM inbox i LEFT JOIN routing r ON r.msg=i.id WHERE i.mid=? ORDER BY i.received,r.item', (n,))]
        or 'в базе нет') for n in nomera]


def u_poluchatelya(db, zapisi):
    """Каждый выпуск — против ответа бота (журнал отправок), а не против квитанции базы."""
    import dostavka as dv
    with s.tx(db, True) as c:
        vyp = c.execute("""SELECT r.id,r.recipient,d.state,d.receipt FROM reports r JOIN deliveries d ON d.report=r.id
                           WHERE r.recipient LIKE 'tg-%' ORDER BY r.created""").fetchall()
    out = []
    for rid, kto, st, kv in vyp:
        dv.poluchatel(kto)
        v = dv.sverit(db, rid, zapisi)
        nomer = json.loads(kv)[1] if kv else None
        fakt = v['zapis']['nomera'] if v['zapis'] else None
        out.append(dict(vypusk=maska(rid)[-60:], v_baze=st, nomer_v_baze=nomer, nomer_u_bota=fakt, ishod=v['ishod'], tekst_tot_zhe=v['sovpalo'],
                        povtory=len(v['povtory']), sovpalo=bool(st == 'confirmed' and v['ishod'] == 'confirmed' and fakt and fakt[0] == nomer and not v['povtory'])))
    return dict(vsego=len(out), sovpalo=sum(x['sovpalo'] for x in out), povtornyh_otpravok=sum(x['povtory'] for x in out), vypuski=out)


def git(*a):
    return subprocess.run(['git', '-C', HERE, *a], capture_output=True, text=True).stdout.strip()


def trassa(c):
    """Одна полная трасса: последний подтверждённый выпуск ← задача из его строк ← решение routing ← сообщение. Обезличено."""
    vypuski = c.execute("""SELECT r.id, r.text, d.receipt FROM reports r JOIN deliveries d ON d.report=r.id WHERE d.state='confirmed'
                           AND r.recipient<>'demo-bot/demo-owner' ORDER BY r.created DESC""").fetchall()
    if not vypuski:
        return dict(net='подтверждённых выпусков нет')
    for r in vypuski:                                                       # от нового к старому: первый выпуск с привязанной задачей
        for zn in [a or b for a, b in re.findall(r'^\S+ (?:Z(\d+) · |(\d+)\\?\.)', r[1], re.M)]:   # Z104: новый вид строки и прежний (старые выпуски)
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


def vygruzit(db, zadacha, out, ot, do, zhurnal_schet=None, *, stend=None, zapisi=None, vhody=(), dop=None):
    zadacha, out = Path(zadacha), Path(out)
    with s.tx(db, True) as c:
        CHATY.clear()
        CHATY.update(chaty(c))
        roli, vh = smena_roli(c), marshrut(c, vhody)
    if stend:
        it = json.loads((Path(stend) / 'itog.json').read_text(encoding='utf-8'))
        s.check(it['sha'] == git('rev-parse', 'HEAD'), f"стенд снят на {it['sha'][:9]}, а код — другой: прогнать стенд на этом SHA")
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
    for imya, d in (('smena-roli.json', roli), ('kontrolnye-vhody.json', vh), ('dostavka-u-poluchatelya.json', u_poluchatelya(db, zapisi) if zapisi else None)):
        if d:
            (out / imya).write_text(maska(json.dumps(d, ensure_ascii=False, indent=1)), encoding='utf-8')
    for papka, kuda in ((stend, 'stend'), (dop, 'prilozheniya')):          # только текстовые файлы верхнего уровня; баз и срезов с перепиской не берём
        for f in sorted(Path(papka).iterdir()) if papka else []:
            if f.is_file() and f.suffix in ('.json', '.jsonl', '.md', '.txt'):
                (out / kuda).mkdir(exist_ok=True)
                (out / kuda / f.name).write_text(maska(f.read_text(encoding='utf-8')), encoding='utf-8')
    izm = git('log', '--oneline', 'origin/main..HEAD')
    est = lambda stroka, *puti: [stroka] if any((out / x).exists() for x in puti) else []   # noqa: E731  — в описи только то, что приложено
    md = [f'# AD2 · выгрузка для аудита (этап 16) · {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC', '',
          '| Что | Значение | Источник |', '|---|---|---|',
          f'| Реализация | ветка `{git("branch", "--show-current")}`, SHA `{git("rev-parse", "HEAD")}` | git |',
          f'| Комплект | AD25, файлы комплекта байт в байт (хеши — test_ad2_kak_komplekt) | tools/ops/tests |',
          f'| Профиль | узел директора · узел рабочих · одна SQLite (WAL, ≥ 3.51.3); приёмник Telegram — прежний бот, второго нет | обезличено |',
          f'| Режим на конец окна | {sost["mode"][0]}, epoch {sost["mode"][1]}; задачи {sost["zadachi"]}; выпуски {sost["vypuski"]}; операций {sost["operacii"]} | база |',
          f'| Окно испытания | {sch["okno"]["ot"]} … {sch["okno"]["do"]} | schetchik.json |',
          f'| Выпуски | {sch["vypuski"]["vsego"]} ({sch["vypuski"]["po_sostoyaniyam"]}), строк в выпуске не больше {sch["vypuski"]["strok_max"]} | schetchik.json |',
          f'| Пропуски слотов | {sch["propuski"]["vsego"]} | schetchik.json |',
          f'| ❗ всего / ложных | {sch["vosklicanij"]} / {sch["lozhnye"]["vsego"]} (причины — в файле) | schetchik.json |',
          f'| Слова без закрытия | AD2 {sch["bez_zakrytiya"]["ad2"]} (clarify {sch["bez_zakrytiya"]["iz_nih_clarify"]}), журнал {sch["bez_zakrytiya"]["zhurnal"]} | schetchik.json |',
          *est('| Стенд E01–E24 и вердикт (этот же SHA) | stend/itog.json, stend/E*.json | stend.py, verdict.js комплекта |', 'stend'),
          *est('| Стенд E01–E24 и вердикт (прежний) | stend-stroki.json, verdikt.json | verdict.js комплекта |', 'stend-stroki.json'),
          *est('| Тень (3 обхода) | ten-itog.md | MIGRATION п. 5 |', 'ten-itog.md'),
          *est('| Имитатор получателя | zhurnal-imitatora.jsonl | репетиция D |', 'zhurnal-imitatora.jsonl'),
          *est('| Пробное восстановление / откат | itog-otkata.json | g_otkat.py |', 'itog-otkata.json', 'prilozheniya/itog-otkata.json'),
          *est('| Доставка у получателя | dostavka-u-poluchatelya.json | ответы бота против базы |', 'dostavka-u-poluchatelya.json'),
          *est('| Смена роли | smena-roli.json | журнал событий базы |', 'smena-roli.json'),
          *est('| Контрольные входы и их маршрут | kontrolnye-vhody.json | база, без текстов |', 'kontrolnye-vhody.json'),
          *est('| Приложения: изменения по пунктам, включено/в тени, вопросы, внешний сторож | prilozheniya/ | папка задачи |', 'prilozheniya'),
          '| Полная трасса | trassa.json | база (обезличено) |', '',
          '## Изменения (коммиты ветки поверх main)', '', '```', izm, '```', '',
          'Не передаётся: токены, ключи, необработанные базы, тексты переписки, номер чата.']
    (out / 'README.md').write_text('\n'.join(md) + '\n', encoding='utf-8')
    sekret = re.compile(r'\d{8,10}:[A-Za-z0-9_-]{30,}|(?:API_KEY|TOKEN|SECRET)\s*=\s*\S{8,}|sk-[A-Za-z0-9]{20,}|tg-[\w-]+/\d{5,}')
    bad = [str(p.relative_to(out)) for p in out.rglob('*') if p.is_file() and (
        p.suffix in ('.sqlite', '.db') or sekret.search(t := p.read_text(errors='ignore')) or any(n in t for n in CHATY))]
    gl = os.path.expanduser('~/.local/bin/gitleaks')
    if os.path.exists(gl) and subprocess.run([gl, 'detect', '--no-git', '--source', str(out), '--no-banner'], capture_output=True).returncode:
        bad.append('gitleaks')
    s.check(not bad, f'в выгрузку попало запрещённое: {bad}')
    return out


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('db'); a.add_argument('zadacha'); a.add_argument('out')
    a.add_argument('--ot', required=True); a.add_argument('--do', required=True); a.add_argument('--zhurnal-schet', type=int)
    a.add_argument('--stend'); a.add_argument('--transport', nargs='*', default=[]); a.add_argument('--vhody', default=''); a.add_argument('--dop')
    a.add_argument('--zip', action='store_true')
    x = a.parse_args()
    zap = sorted((z for f in x.transport for z in transport.iz_fajla(f)), key=lambda z: transport.t(z['vremya']))
    p = vygruzit(x.db, x.zadacha, x.out, schetchik.vremya(x.ot), schetchik.vremya(x.do), x.zhurnal_schet, stend=x.stend, zapisi=zap,
                 vhody=[n for n in x.vhody.split(',') if n], dop=x.dop)
    print(shutil.make_archive(str(p), 'zip', p) if x.zip else p)
