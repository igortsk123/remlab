#!/usr/bin/env python3
"""Карточки семи направлений (Z166, этап 3): состояние направления одним файлом ≤150 строк — менеджер читает её вместо всей головы директора.

    napr_kartochka.py N        → <out>/N.md          (одно направление)
    napr_kartochka.py --vse    → <out>/1.md … 7.md + obshchij.md (карточка общего директора: сводка по семи + «Без направления»)

Вход (только чтение): реестр `zadachi.tsv` (9-е поле — направление, tools/direktor/ad2/reestr.py), шапка `glavnye-zadachi.txt` (список направлений —
napravleniya6.spisok_iz_shapki), `hod.txt` (общий и из папки задачи — столбец «где»), `fakty-vladeltsa.tsv` (решения и разрешения владельца),
`<out>/N-pamyat.md` (память менеджера: он дописывает, код только показывает хвост). Выход — файлы в <out>, запись атомарная. Модель не вызывается, сети нет.

Правила:
  • в карточку идут только открытые задачи (% < 100); закрытые — одним числом;
  • «поручение без рабочего»: задача с «назначена/в работе/раздано…» или начатая (0 < % < 100), а в «кто» нет ни одного рабочего (r8, c6, a1, rab2, d1…) и нет ❓ — строка ❗;
  • ждёт ответа владельца (в «кто» есть ❓N) — не ❗, а «⏳ ждёт владельца»;
  • задача без направления (9-е поле пусто или номера нет в шапке) — НЕ в карточке направления, а в разделе «Без направления» карточки общего директора (obshchij.md);
  • карточка не длиннее MAKS_STROK (150): каждый раздел обрезается с «… ещё N»."""
import argparse
import os
import re
import sys
import tempfile  # только для атомарной записи рядом с целью (не /tmp): tempfile.mkstemp(dir=<out>)
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, '..', 'ad2'), HERE):
    if os.path.isdir(_p) and os.path.abspath(_p) not in sys.path:
        sys.path.insert(0, os.path.abspath(_p))
import reestr  # noqa: E402
import napravleniya6 as n6  # noqa: E402

MAKS_STROK = 150
MAKS_ZADACH = 28
MAKS_HOD = 10
MAKS_FAKTOV = 12
MAKS_VOPROSOV = 8
MAKS_PAMYATI = 20
MAKS_RABOCHIH = 12
MAKS_SIM = 200                       # одна строка не длиннее
METKI = {1: '🧠 ИИ-директор', 2: '🧊 3D-модели', 3: '🗂 ЛК и API', 4: '🚀 Выкладка', 5: '🏠 Новый try', 6: '☁️ Azure', 7: '🛒 Конвейер товаров'}   # метка ответа менеджера (menedzher-N.txt); 7 направлений — Z180-n2 (деление Astra 28.12 + TG 7634)

VSTROENNYJ_SPISOK = [(1, 'ИИ директор'), (2, '3D-модели'), (3, 'ЛК и API партнёра'), (4, 'Инфраструктура и выкладка'), (5, 'Новый try'), (6, 'Azure расходы'), (7, 'Конвейер товаров')]   # имена = темы группы (gruppa-temy.tsv, 28.12); запас, если в шапке нет строки

BAZA = os.path.expanduser('~/.local/share/remlab')
LOGS = os.path.expanduser('~/remlab-logs')
HOD_OBSHCHIJ = 'T-20261225-proverka/hod.txt'

BUKVA = r'(?:rab|[rcadpрсад])'                                  # рабочий: r8, c6, a1, d1, p3, rab2; кириллические р/с/а/д встречаются в реестре («р3»)
RABOCHIJ = re.compile(rf'(?<![A-Za-zА-Яа-яЁё0-9_]){BUKVA}\d{{1,2}}(?![0-9A-Za-zА-Яа-яЁё])')
DIAPAZON = re.compile(rf'(?<![A-Za-zА-Яа-яЁё0-9_])({BUKVA})(\d{{1,2}})\s*[–—-]\s*({BUKVA})?(\d{{1,2}})(?![0-9A-Za-zА-Яа-яЁё])')
MASHINA = re.compile(r'\b(pakardev|algor|common|router)\b')
VOPROS = re.compile(r'❓\s*(\d{1,4})(?:\s*[–-]\s*(\d{1,4}))?')


def voprosy_iz(tekst):
    """«❓318–324 ждут, ❓366» → [318…324, 366]; диапазон длиннее 10 — только края. Вопрос в «сути» задачи не берётся: там он обычно уже отвечен («❓366 да»)."""
    out = []
    for m in VOPROS.finditer(tekst or ''):
        a, b = int(m[1]), int(m[2] or m[1])
        out += list(range(a, b + 1)) if 0 <= b - a < 10 else [a, b]
    return out
POTUHLO = re.compile(r'назнач|в работе|раздан|взял|делает|поручен', re.I)
OCHERED = re.compile(r'очеред', re.I)
TS = re.compile(r'\b(\d{2})\.(\d{2})\s+(\d{2}):(\d{2})\b')
TG_FAKT = re.compile(r'\bTG\s+(\d{3,5})\b')


def obr(t, n=MAKS_SIM):
    t = ' '.join((t or '').split())
    return t if len(t) <= n else t[:n - 1].rstrip() + '…'


def rabochie(kto):
    """Текст «кто» → список рабочих без повторов: «r8 (pakardev)», «a1–a4» → a1,a2,a3,a4. Машина — первая из названных в тексте."""
    kto = kto or ''
    nashli = []
    for m in DIAPAZON.finditer(kto):
        b1, a, b2, b = m[1], int(m[2]), m[3] or m[1], int(m[4])
        if b1 == b2 and 0 < b - a < 20:
            nashli += [f'{b1}{i}' for i in range(a, b + 1)]
    nashli += [m[0] for m in RABOCHIJ.finditer(kto)]
    out = []
    for x in nashli:
        if x not in out:
            out.append(x)
    return out


def sostoyanie(z):
    """Открытая задача → (метка, текст): 'rab' работает · 'ochered' в очереди · 'vladelec' ждёт владельца · 'bez' ❗ поручение без рабочего."""
    kto = z.get('kto') or ''
    pct = int(z['pct'])
    if rabochie(kto):
        return 'rab', ', '.join(rabochie(kto))
    if VOPROS.search(kto):
        return 'vladelec', 'ждёт ответа владельца ' + ', '.join(f'❓{n}' for n in voprosy_iz(kto))
    if POTUHLO.search(kto) or 0 < pct < 100 and not OCHERED.search(kto):
        return 'bez', 'поручение без рабочего'
    return 'ochered', 'в очереди' if OCHERED.search(kto) else 'не назначена'


def otkrytye(zz):
    return [z for z in zz if int(z['pct']) < 100]


def raskladka(zz, spisok):
    """({N: [задачи направления N]}, [открытые без направления]); закрытая без направления никуда не просится (как napravleniya6.raskladka)."""
    est = {n for n, _ in spisok}
    po, bez = {n: [] for n in est}, []
    for z in zz:
        s = (z.get('napr') or '').strip()
        if s.isdigit() and int(s) in est:
            po[int(s)].append(z)
        elif int(z['pct']) < 100:
            bez.append(z)
    return po, bez


def _ts_klyuch(line, prezhnij):
    m = TS.search(line)
    return (int(m[2]), int(m[1]), int(m[3]), int(m[4])) if m else prezhnij


def hod_stroki(z_nomer, fajly):
    """fajly — [(имя, [строки])]. Строки, где есть номер задачи (Z16 не ловит Z166), в порядке времени; без времени — как предыдущая строка файла."""
    rx = re.compile(rf'(?<![A-Za-z0-9]){re.escape(z_nomer)}(?![0-9])')
    out, i = [], 0
    for _, stroki in fajly:
        k = (0, 0, 0, 0)
        for s in stroki:
            k = _ts_klyuch(s, k)
            if rx.search(s):
                out.append((k, i, s.rstrip()))
            i += 1
    return out


def fakty_napravleniya(fakty, zadachi_n):
    """fakty — [(дата, 'TG 6677', текст[, направление])]. Решение относится к направлению, если его TG есть у задач направления, в тексте есть их Z или 4-й столбец == N."""
    tgs, zs = set(), {z['z'] for z in zadachi_n}
    for z in zadachi_n:
        tgs |= z.get('tg_nomera') or set()
    out = []
    for f in fakty:
        f = tuple(f) + ('',) * (3 - len(f))                    # Z180: строка из двух столбцов («дата · TG nnnn: текст») — третий пустой
        tekst = ' '.join(f[:3])
        tg = {int(x) for x in TG_FAKT.findall(f[1] + ' ' + f[2])}
        zt = set(re.findall(r'Z[0-9]+', tekst))
        if tg & tgs or zt & zs:
            out.append(f)
    return out


def razdel(zagolovok, stroki, maks, pusto):
    out = [f'## {zagolovok}']
    if not stroki:
        return out + [pusto]
    out += [obr(s) for s in stroki[:maks]]
    if len(stroki) > maks:
        out.append(f'… ещё {len(stroki) - maks}')
    return out


def sobrat(n, nazv, zz_n, ctx):
    """Текст карточки направления N. ctx — dict: now (str ЧЧ:ММ), hod [(имя,[строки])], fakty, voprosy_fajl [(N, napr, tekst)], pamyat [строки], zakryto (число)."""
    otkr = otkrytye(zz_n)
    sost = {z['z']: sostoyanie(z) for z in otkr}
    plohie = [z for z in otkr if sost[z['z']][0] == 'bez']
    out = [f'# {METKI.get(n, str(n))} · направление {n}: {nazv}',
           f'Собрано {ctx["now"]} (Лондон) кодом из реестра/hod/фактов; открытых задач {len(otkr)} · ❗ {len(plohie)} · закрыто {ctx.get("zakryto", 0)}. Память менеджера — {n}-pamyat.md (ниже хвост).']
    if ctx.get('preduprezhdenie'):
        out.append('❗ ' + ctx['preduprezhdenie'])
    if plohie:
        out += ['', '## ❗ Требует внимания'] + [f'❗ {z["z"]} — поручение без рабочего: {obr(z["kto"], 90)}' for z in plohie][:MAKS_ZADACH]
    poryadok = sorted(otkr, key=lambda z: ({'bez': 0, 'vladelec': 1, 'rab': 2, 'ochered': 3}[sost[z['z']][0]], -int(z['pct']), z['z']))
    out += [''] + razdel(f'Открытые задачи ({len(otkr)})',
                         [f'{z["z"]} · {z["pct"]}% · {obr(z["sut"], 110)} · кто: {sost[z["z"]][1]} · сейчас: {obr(z["kto"], 90)}' for z in poryadok],
                         MAKS_ZADACH, 'Открытых задач нет.')
    rab = {}
    for z in otkr:
        for r in rabochie(z['kto']):
            rab.setdefault(r, []).append(z['z'])
    mashiny = {}
    for z in otkr:
        m = MASHINA.search(z['kto'] or '')
        for r in rabochie(z['kto']):
            mashiny.setdefault(r, m[1] if m else None)
    out += [''] + razdel('Рабочие сейчас', [f'{r}' + (f' ({mashiny[r]})' if mashiny.get(r) else '') + ' — ' + ', '.join(v) for r, v in sorted(rab.items())],
                         MAKS_RABOCHIH, 'Никто из рабочих не назначен.')
    zs = {z['z'] for z in otkr}
    vh = []
    for z in otkr:
        vh += hod_stroki(z['z'], ctx['hod'])
    uniq = {}
    for k, i, s in vh:
        uniq.setdefault(s, (k, i))
    vh = sorted(((k, i, s) for s, (k, i) in uniq.items()))[-MAKS_HOD:]
    out += [''] + razdel(f'Ход: последние {MAKS_HOD} строк hod по задачам направления', [s for _, _, s in vh], MAKS_HOD, 'Строк hod по этим задачам нет.')
    fk = fakty_napravleniya(ctx['fakty'], zz_n)[-MAKS_FAKTOV:]
    out += [''] + razdel('Решения и разрешения владельца (по TG задач и номерам Z)', ['• ' + ' · '.join(x for x in f[:3] if x) for f in fk], MAKS_FAKTOV, 'Решений владельца по этим задачам нет.')
    vopr = {}
    for z in otkr:
        for v in voprosy_iz(z['kto']):
            vopr.setdefault(int(v), f'❓ {v} — {z["z"]}: {obr(z["kto"], 100)}')
    for v, napr, tekst in ctx.get('voprosy_fajl', []):
        if str(napr).strip() == str(n):
            vopr[int(v)] = f'❓ {v} — {obr(tekst, 140)}'
    out += [''] + razdel('Открытые ❓ направления (из строк реестра и файла voprosy-otkrytye.tsv)', [vopr[k] for k in sorted(vopr)], MAKS_VOPROSOV, 'Открытых ❓ нет.')
    pam = [s.rstrip() for s in ctx.get('pamyat', []) if s.strip()]
    out += [''] + razdel(f'Память менеджера ({n}-pamyat.md, хвост {MAKS_PAMYATI} строк)', pam[-MAKS_PAMYATI:], MAKS_PAMYATI, 'Память пуста — менеджер ещё ничего не записал.')
    return _ne_dlinnee(out)


def _ne_dlinnee(out):
    if len(out) > MAKS_STROK:
        out = out[:MAKS_STROK - 1] + [f'… карточка обрезана: ещё {len(out) - MAKS_STROK + 1} строк']
    return '\n'.join(out) + '\n'


def sobrat_obshchij(po, bez, spisok, ctx):
    """Карточка общего директора: по строке на направление и раздел «Без направления» (открытые задачи, которым не поставлено направление)."""
    out = ['# Общий директор · карточка семи направлений', f'Собрано {ctx["now"]} (Лондон). Каждое направление — файл N.md рядом.']
    vsego_bez = 0
    if ctx.get('preduprezhdenie'):
        out.append('❗ ' + ctx['preduprezhdenie'])
    for n, nazv in spisok:
        otkr = otkrytye(po[n])
        plohie = [z for z in otkr if sostoyanie(z)[0] == 'bez']
        vsego_bez += len(plohie)
        out.append(f'{METKI.get(n, n)} · {nazv}: открыто {len(otkr)}' + (f' · ❗ {len(plohie)}: ' + ', '.join(z['z'] for z in plohie[:6]) if plohie else ' · ❗ нет'))
    out += [''] + razdel(f'Без направления ({len(bez)}) — владелец/директор: проставь 9-е поле реестра',
                         [f'❗ {z["z"]} · {z["pct"]}% · {obr(z["sut"], 100)} · {obr(z["kto"], 60)}' for z in sorted(bez, key=lambda z: int(z['z'][1:]))],
                         MAKS_ZADACH, 'Все открытые задачи разложены по направлениям.')
    if vsego_bez:
        out += ['', f'❗ Поручений без рабочего: {vsego_bez} — смотри карточки направлений.']
    return _ne_dlinnee(out)


# ── ввод/вывод ─────────────────────────────────────────────────────────────────────────────────────────────
def _chitat(p):
    try:
        with open(p, encoding='utf-8', errors='replace') as f:
            return f.read()
    except OSError:
        return ''


def zagruzit(baza, logs, out_dir):
    """Файлы → (zz, spisok, ctx без now/pamyat). Реестр читается reestr.razobrat: ошибочные строки пропускаются (их видит AD2), список направлений — из шапки."""
    zz = [x for x in reestr.razobrat(_chitat(os.path.join(baza, 'zadachi.tsv'))) if x['vid'] == 'zadacha']
    try:
        spisok, preduprezhdenie = n6.kanon_spisok() or n6.spisok_iz_shapki(_chitat(os.path.join(baza, 'glavnye-zadachi.txt'))), None      # Z180-n2 К6: napravleniya.tsv, шапка — запасной
    except n6.Oshibka as e:                       # 27.12: на pakardev в glavnye-zadachi.txt строки «# НАПРАВЛЕНИЯ» нет (она только на algor) — карточки всё равно собираются, предупреждение в каждой
        spisok, preduprezhdenie = list(VSTROENNYJ_SPISOK), f'список направлений взят встроенный (в glavnye-zadachi.txt: {e})'
    fakty = []
    for line in _chitat(os.path.join(baza, 'fakty-vladeltsa.tsv')).splitlines():
        if line.strip() and not line.startswith('#'):
            fakty.append(tuple(line.split('\t')))
    vopr = []
    for line in _chitat(os.path.join(baza, 'voprosy-otkrytye.tsv')).splitlines():
        f = line.split('\t')
        if len(f) >= 3 and f[0].isdigit() and not line.startswith('#'):
            vopr.append((int(f[0]), f[1], f[2]))
    return zz, spisok, dict(fakty=fakty, voprosy_fajl=vopr, preduprezhdenie=preduprezhdenie)


def hod_fajly(zz_n, logs):
    """Общий hod + hod.txt из папок задач направления (столбец «где»: …/T-ГГГГММДД-имя/)."""
    imena = [HOD_OBSHCHIJ]
    for z in zz_n:
        for m in re.finditer(r'T-\d{8}-[\w-]+', z.get('gde') or ''):
            p = f'{m[0]}/hod.txt'
            if p not in imena:
                imena.append(p)
    out = []
    for im in imena:
        t = _chitat(os.path.join(logs, im))
        if t:
            out.append((im, t.splitlines()))
    return out


def zapisat(out_dir, imya, tekst):
    os.makedirs(out_dir, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=out_dir, prefix='.' + imya + '.')
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(tekst)
    os.chmod(tmp, 0o644)
    os.replace(tmp, os.path.join(out_dir, imya))
    return os.path.join(out_dir, imya)


def vypolnit(chto, baza=BAZA, logs=LOGS, out_dir=None, now=None):
    """chto — номер направления (int) или 'vse'. Возвращает список записанных путей."""
    out_dir = out_dir or os.path.join(baza, 'napravleniya')
    zz, spisok, ctx = zagruzit(baza, logs, out_dir)
    po, bez = raskladka(zz, spisok)
    ctx['now'] = (now or datetime.now(timezone.utc)).strftime('%H:%M')
    nomera = [n for n, _ in spisok] if chto == 'vse' else [int(chto)]
    zakryto = {n: sum(1 for z in zz if (z.get('napr') or '').strip() == str(n) and int(z['pct']) >= 100) for n, _ in spisok}
    if any(n not in po for n in nomera):
        raise SystemExit(f'направления {chto} нет в шапке glavnye-zadachi.txt (есть {sorted(po)})')
    nazv = dict(spisok)
    puti = []
    for n in nomera:
        c = dict(ctx, hod=hod_fajly(po[n], logs), pamyat=_chitat(os.path.join(out_dir, f'{n}-pamyat.md')).splitlines(), zakryto=zakryto[n])
        puti.append(zapisat(out_dir, f'{n}.md', sobrat(n, nazv[n], po[n], c)))
    if chto == 'vse':
        puti.append(zapisat(out_dir, 'obshchij.md', sobrat_obshchij(po, bez, spisok, ctx)))
    return puti


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('napravlenie', nargs='?', help='номер направления 1…N')
    ap.add_argument('--vse', action='store_true', help='все направления и obshchij.md')
    ap.add_argument('--baza', default=BAZA)
    ap.add_argument('--logs', default=LOGS)
    ap.add_argument('--out', default=None)
    a = ap.parse_args(argv)
    if not a.vse and not (a.napravlenie or '').isdigit():
        ap.error('нужен номер направления или --vse')
    for p in vypolnit('vse' if a.vse else int(a.napravlenie), a.baza, a.logs, a.out):
        print(p)
    return 0


if __name__ == '__main__':
    sys.exit(main())
