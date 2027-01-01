#!/usr/bin/env python3
"""AD2 · ПОДБОР ПАЧКИ ДЛЯ ВЛИВА (Z180-pachka-p1; решение Астры napr1 31.12 23:09 — «гибрид»).

Приёмщик проверяет КАЖДУЮ задачу по одной, как раньше. Этот модуль — для следующего шага: из ОДОБРЕННЫХ (вердикт PASS по текущей версии сдачи), ещё не влитых задач направления он собирает
ПАЧКУ — ведущий направления делает общую копию от свежего origin/main, один прогон na-azure на копию, c1 вливает пачку одним влитием. Вердикты по задачам остаются отдельными.

Правило 3/15/5: пачка собирается, когда в направлении ≥ 3 готовых ИЛИ самая давно одобренная ждёт ≥ 15 мин; не больше 5; задача с приоритетом 1 — сразу, из того, что есть.
Порядок: приоритет (1 — первым), затем время сдачи; ЛК (направление 3) — первым среди направлений. Одна Z — только в одной пачке (индекс в базе).
Зависимые («после Z…» в тексте задачи) — в одну пачку только вместе (зависимая идёт после своей), а если та, после которой она, не одобрена/не влита — зависимая отдельно.
Задачи с общими файлами («файлы: …», `peresechenie_faylov`) без зависимости друг от друга в одну пачку не идут: поздняя (по порядку) — отдельно. Дубли (одна Z или тот же SHA дважды) исключены.

Состояния пачки: sobiraetsya → proveryaetsya → odobrena → u_c1 → v_main → zakryta; смена состава или SHA снимает одобрение (odobrena → proveryaetsya), позже u_c1 состав менять нельзя.
Хранилище — новые таблицы pachki / pachka_z в базе очереди (создаются здесь, `CREATE … IF NOT EXISTS`, как priemka_proverka); очередь (zadachi, sobytiya, priemka_proverka) модуль только ЧИТАЕТ.
Модуль никому не пишет и окон не трогает: «собери пачку: Z…» — строка для ХОД/окна ведущего, её отправляет директор.

    python pachka_podbor.py podbor  [--napr N] [--db ФАЙЛ] [--vlitye Z1,Z2] [--sozdat]      # предложения; --sozdat — завести пачки (состояние sobiraetsya) и напечатать подсказки
    python pachka_podbor.py sostoyanie N НОВОЕ [--db ФАЙЛ]                                    # перевод пачки вперёд по состояниям
"""
import argparse
import json
import os
import re
import sqlite3
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import ochered_rabochih as Q  # noqa: E402
import raspredelenie_okon as RO  # noqa: E402

MIN_GOTOVYH = 3          # собираем, когда одобренных в направлении не меньше
ZHDAT_MIN = 15           # …или самая давняя одобренная ждёт столько минут
MAX_V_PACHKE = 5
LK_NAPR = 3              # ЛК — первым
SOSTOYANIYA = ('sobiraetsya', 'proveryaetsya', 'odobrena', 'u_c1', 'v_main', 'zakryta')
KONEC = ('v_main', 'zakryta')      # после этого Z снова свободна (влита)
DB_PO_UMOLCHANIYU = '~/.local/share/remlab/ochered-rabochih.sqlite'

SCHEMA = '''
CREATE TABLE IF NOT EXISTS pachki (
  id INTEGER PRIMARY KEY AUTOINCREMENT, napr INTEGER NOT NULL, sost TEXT NOT NULL DEFAULT 'sobiraetsya', sozd_t INTEGER NOT NULL, izm_t INTEGER NOT NULL,
  prichina TEXT, srochno INTEGER NOT NULL DEFAULT 0, main_sha TEXT);
CREATE TABLE IF NOT EXISTS pachka_z (
  pachka INTEGER NOT NULL, z TEXT NOT NULL, sha TEXT NOT NULL, poryadok INTEGER NOT NULL, aktivna INTEGER NOT NULL DEFAULT 1);
CREATE UNIQUE INDEX IF NOT EXISTS u_pachka_z_aktivnaya ON pachka_z (z) WHERE aktivna=1;
'''
_ZAVISIT_RE = re.compile(r'(?i)\bпосле\s*:?\s*((?:Z\d+[\w-]*(?:\s*(?:,|;|и|\+)\s*)?)+)')
_Z_RE = re.compile(r'Z\d+[\w-]*')


class PachkaError(Exception):
    pass


def zavisit_ot(tekst):
    """Z, после которых задачу можно брать («после Z2844», «после Z10, Z11»): из текста задачи. Нет отметки — пусто."""
    m = _ZAVISIT_RE.search(str(tekst or ''))
    return set(_Z_RE.findall(m.group(1))) if m else set()


def put_bazy(put=None):
    return os.path.expanduser(put or os.environ.get('OCHERED_DB') or DB_PO_UMOLCHANIYU)


def otkryt(put=None, tolko_chtenie=False):
    """Открыть СУЩЕСТВУЮЩУЮ базу очереди (нет файла — PachkaError, пустая база не создаётся: ни у common, ни у других машин). tolko_chtenie — сухой режим: ни схемы, ни записи."""
    p = put_bazy(put)
    if not os.path.isfile(p):
        raise PachkaError(f'базы очереди нет: {p} (пустую не создаю)')
    if tolko_chtenie:
        return Q.otkryt_chtenie(p)
    c = sqlite3.connect(p, timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA busy_timeout=30000')
    return c


def migraciya(c):
    c.executescript(SCHEMA)


def _tablica(c, imya):
    return c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (imya,)).fetchone() is not None


_RE_ITOG = re.compile(r'^\W*(PASS|CHANGES)', re.I)
_RE_HEX = re.compile(r'(?<![0-9a-zA-Z])[0-9a-f]{7,40}(?![0-9a-zA-Z])')


def verdikty_tekushchej_versii(c, z, sdacha_id):
    """Вердикты ТЕКУЩЕЙ версии сдачи z (как avtopriem.verdikty_aktualnoj_versii) → [dict(istochnik, itog 'PASS'|'CHANGES', sha, t)].
    s5 — priemka_proverka с вердиктом, versiya ≥ id последней сдачи; s3 — вердикт текстом в сдаче «<Z>-priemka[N]» (Q.priemki_osnovy), сданной ПОЗЖЕ сдачи z.
    Вердикты прошлой версии не берутся. Только чтение."""
    out = []
    if _tablica(c, 'priemka_proverka'):
        for p in c.execute('SELECT * FROM priemka_proverka WHERE z=? AND verdikt IS NOT NULL ORDER BY id', (z,)).fetchall():
            try:
                v = json.loads(p['verdikt'])
            except (TypeError, ValueError):
                continue
            itog = str(v.get('itog', '')).upper()
            if itog in ('PASS', 'CHANGES') and int(p['versiya']) >= int(sdacha_id):
                out.append(dict(istochnik=f'проверка {p["proveryayushchij"]}', itog=itog, sha=str(v.get('sha') or '').lower(), t=int(p['zakryta_t'] or p['vzyata_t'] or 0)))
    for pr in Q.priemki_osnovy(c, z):
        s = c.execute("SELECT id, t, tekst FROM sobytiya WHERE z=? AND dejstvie='sdana' ORDER BY id DESC LIMIT 1", (pr['z'],)).fetchone()
        m = _RE_ITOG.match(str(s['tekst'] or '')) if s else None
        if m and int(s['id']) > int(sdacha_id):
            shas = [h for h in _RE_HEX.findall(str(s['tekst']).lower()) if re.search(r'\d', h)]
            out.append(dict(istochnik=pr['z'], itog=m.group(1).upper(), sha=shas[0] if shas else '', t=int(s['t'] or 0)))
    return out


def odobrennye(c, vlitye=()):
    """Одобренные (PASS по ТЕКУЩЕЙ версии сдачи: проверка s5 ИЛИ вердикт текстом в «<Z>-priemka», ни одного CHANGES среди текущих), ещё не влитые и не в активной пачке
    → [dict(z, napr, prioritet, sdana_t, odobrena_t, sha, tekst)] (порядок не задан). Карточки приёмки «<Z>-priemka[N]» сами в пачку не идут (кода для влива в них нет). Только чтение.
    vlitye — множество Z, уже влитых в main (знает c1/ведущий; очередь этого не хранит)."""
    vlitye = set(vlitye or ())
    zanyaty = {r['z'] for r in c.execute('SELECT z FROM pachka_z WHERE aktivna=1')} if _tablica(c, 'pachka_z') else set()
    out = []
    for r in c.execute("SELECT * FROM zadachi WHERE sost IN ('na_priemke', 'prinyata') ORDER BY id").fetchall():
        z = r['z']
        if Q.imya_priemki(z) or z in vlitye or z in zanyaty:
            continue
        s = c.execute("SELECT id, t FROM sobytiya WHERE z=? AND dejstvie='sdana' ORDER BY id DESC LIMIT 1", (z,)).fetchone()
        if not s:
            continue
        akt = verdikty_tekushchej_versii(c, z, s['id'])
        if not akt or any(x['itog'] == 'CHANGES' for x in akt):
            continue      # вердикта текущей версии нет (в том числе только на прошлую сдачу) или есть CHANGES — одобрением не считается
        pas = [x for x in akt if x['itog'] == 'PASS']
        out.append(dict(z=z, napr=int(r['napr']), prioritet=int(r['prioritet'] or 5), sdana_t=int(s['t'] or 0), odobrena_t=min(x['t'] for x in pas),
                        sha=next((x['sha'] for x in pas if x['sha']), ''), tekst=r['tekst'] or ''))
    return out


def _klyuch(x):
    return (x['prioritet'], x['sdana_t'], x['z'])


def _uporyadochit(kand):
    """Порядок пачки: приоритет, срок сдачи; зависимая — не раньше той, после которой она (устойчивая перестановка)."""
    kand = sorted(kand, key=_klyuch)
    zs = {x['z'] for x in kand}
    rez, gotovo = [], set()
    ostalo = list(kand)
    while ostalo:
        for x in ostalo:
            if (x['posle'] & zs) <= gotovo:
                rez.append(x)
                gotovo.add(x['z'])
                ostalo.remove(x)
                break
        else:      # цикл зависимостей — не должно быть; не теряем задачи
            rez.extend(ostalo)
            break
    return rez


def _gruppy(kand):
    """Связанные зависимостью («после») задачи — одна группа (идут в пачку только вместе)."""
    ind = {x['z']: i for i, x in enumerate(kand)}
    rod = list(range(len(kand)))

    def nayti(i):
        while rod[i] != i:
            rod[i] = rod[rod[i]]
            i = rod[i]
        return i
    for i, x in enumerate(kand):
        for zz in x['posle']:
            if zz in ind:
                rod[nayti(i)] = nayti(ind[zz])
    gr = {}
    for i, x in enumerate(kand):
        gr.setdefault(nayti(i), []).append(x)
    return [_uporyadochit(g) for g in gr.values()]


def _dubli(kand):
    videli_z, videli_sha, out, otkaz = set(), set(), [], []
    for x in sorted(kand, key=_klyuch):
        if x['z'] in videli_z or (x['sha'] and x['sha'] in videli_sha):
            otkaz.append((x['z'], 'дубль (та же Z или тот же SHA)'))
            continue
        videli_z.add(x['z'])
        if x['sha']:
            videli_sha.add(x['sha'])
        out.append(x)
    return out, otkaz


def podbor_napravleniya(kand, teper, vlitye=(), min_gotovyh=MIN_GOTOVYH, zhdat_min=ZHDAT_MIN, max_=MAX_V_PACHKE):
    """Пачки одного направления из одобренных kand (все — одного napr). → (список пачек [dict(napr, z, sha, srochno, prichina)], отдельные [(Z, причина)]). Чистая функция.
    Пачка собирается, когда: есть приоритет 1 (сразу, из того что есть) ИЛИ готовых ≥ min_gotovyh ИЛИ самая давняя одобренная ждёт ≥ zhdat_min мин; в пачке не больше max_; остальное — следующей пачкой по тому же правилу."""
    max_ = max(1, min(int(max_), MAX_V_PACHKE))
    vlitye = set(vlitye or ())
    kand = [dict(x, posle=zavisit_ot(x.get('tekst'))) for x in kand]
    kand, otdelno = _dubli(kand)
    zs = {x['z'] for x in kand}
    godnye = []
    for x in kand:
        zhdet = sorted(zz for zz in x['posle'] if zz not in vlitye and zz not in zs)      # «после Zx», а Zx не одобрена и не влита — ждёт её, пачке рано
        if zhdet:
            otdelno.append((x['z'], f'ждёт {", ".join(zhdet)} (после — не одобрена и не влита)'))
        else:
            godnye.append(x)
    pachki = []
    ostalos = godnye
    while ostalos:
        gr = sorted(_gruppy(ostalos), key=lambda g: _klyuch(g[0]))
        sostav, fajly_sostava, ne_voshli = [], [], []
        for g in gr:
            fg = [RO.fajly_zadachi(x) for x in g]
            if len(g) > max_:
                otdelno.extend((x['z'], f'группа зависимых из {len(g)} задач больше пачки {max_} — отдельно') for x in g)
                ne_voshli.extend(g)
                continue
            if len(sostav) + len(g) > max_:
                continue      # не влезла — в следующую пачку
            konflikt = None
            for f in fg:      # внутри группы зависимых общие файлы — норма (так и задумано: одна после другой); конфликт — с уже набранным составом
                for z0, f0 in fajly_sostava:
                    if f and f0 and RO.peresechenie_faylov(f, f0):
                        konflikt = z0
                        break
                if konflikt:
                    break
            if konflikt:
                otdelno.extend((x['z'], f'общие файлы с {konflikt} (не зависит от неё) — отдельно') for x in g)
                ne_voshli.extend(g)
                continue
            sostav.extend(g)
            fajly_sostava.extend((x['z'], f) for x, f in zip(g, fg))
        if not sostav:
            break
        srochno = any(x['prioritet'] == 1 for x in sostav)
        vozrast = max(0, int((teper - min(x['odobrena_t'] for x in sostav)) // 60))
        gotovo = len(sostav) >= min_gotovyh or vozrast >= zhdat_min or srochno
        if not gotovo:
            break
        pachki.append(dict(napr=sostav[0]['napr'], z=[x['z'] for x in sostav], sha={x['z']: x['sha'] for x in sostav}, srochno=srochno,
                           prichina='приоритет 1 — сразу' if srochno else (f'готовых {len(sostav)} ≥ {min_gotovyh}' if len(sostav) >= min_gotovyh else f'самая давняя ждёт {vozrast} мин ≥ {zhdat_min}')))
        vzyatye = {x['z'] for x in sostav} | {x['z'] for x in ne_voshli}
        ostalos = [x for x in ostalos if x['z'] not in vzyatye]
    return pachki, otdelno


def podbor(c, teper=None, napr=None, vlitye=(), **kw):
    """Предложения пачек по всем направлениям (или по napr): ЛК первым, затем по номеру направления. → dict(pachki=[…], otdelno=[(Z, причина)]). Только чтение."""
    t = int(teper if teper is not None else time.time())
    po_napr = {}
    for x in odobrennye(c, vlitye):
        if napr is None or str(x['napr']) == str(napr):
            po_napr.setdefault(x['napr'], []).append(x)
    pachki, otdelno = [], []
    for n in sorted(po_napr, key=lambda n: (n != LK_NAPR, n)):
        p, o = podbor_napravleniya(po_napr[n], t, vlitye, **kw)
        pachki.extend(p)
        otdelno.extend(o)
    return dict(pachki=pachki, otdelno=otdelno)


def sozdat(c, predlozhenie, teper=None, main_sha=''):
    """Завести пачку (sobiraetsya) из предложения podbor: уникальный номер, Z закреплены за ней (одна Z — одна активная пачка; занята — PachkaError, ничего не записано). → номер."""
    t = int(teper if teper is not None else time.time())
    migraciya(c)
    c.execute('BEGIN IMMEDIATE')
    try:
        cur = c.execute('INSERT INTO pachki (napr, sost, sozd_t, izm_t, prichina, srochno, main_sha) VALUES (?,?,?,?,?,?,?)',
                        (int(predlozhenie['napr']), 'sobiraetsya', t, t, predlozhenie.get('prichina', ''), 1 if predlozhenie.get('srochno') else 0, main_sha))
        n = cur.lastrowid
        for i, z in enumerate(predlozhenie['z']):
            c.execute('INSERT INTO pachka_z (pachka, z, sha, poryadok) VALUES (?,?,?,?)', (n, z, predlozhenie['sha'].get(z, ''), i))
    except sqlite3.IntegrityError as e:
        c.execute('ROLLBACK')
        raise PachkaError(f'задача уже в другой активной пачке: {e}') from e
    except BaseException:
        c.execute('ROLLBACK')
        raise
    c.execute('COMMIT')
    return n


def sostav(c, n):
    return [dict(z=r['z'], sha=r['sha']) for r in c.execute('SELECT z, sha FROM pachka_z WHERE pachka=? ORDER BY poryadok', (n,))]


def perevesti(c, n, novoe, teper=None):
    """Перевод пачки вперёд по состояниям (назад и прыжки нельзя; zakryta — из любого). v_main/zakryta освобождают Z (aktivna=0). → новое состояние."""
    t = int(teper if teper is not None else time.time())
    if novoe not in SOSTOYANIYA:
        raise PachkaError(f'состояние {novoe}: бывает {", ".join(SOSTOYANIYA)}')
    r = c.execute('SELECT sost FROM pachki WHERE id=?', (n,)).fetchone()
    if not r:
        raise PachkaError(f'пачки №{n} нет')
    i0, i1 = SOSTOYANIYA.index(r['sost']), SOSTOYANIYA.index(novoe)
    if novoe != 'zakryta' and i1 != i0 + 1:
        raise PachkaError(f'пачка №{n}: из {r["sost"]} в {novoe} нельзя (по порядку: {" → ".join(SOSTOYANIYA)})')
    if r['sost'] == 'zakryta':
        raise PachkaError(f'пачка №{n} уже закрыта')
    c.execute('BEGIN IMMEDIATE')
    c.execute('UPDATE pachki SET sost=?, izm_t=? WHERE id=?', (novoe, t, n))
    if novoe in KONEC:
        c.execute('UPDATE pachka_z SET aktivna=0 WHERE pachka=?', (n,))
    c.execute('COMMIT')
    return novoe


def smenit_sostav(c, n, novyj_sostav, teper=None):
    """Состав или SHA пачки изменились (novyj_sostav — [(Z, SHA)] в порядке пачки): одобрение снимается (odobrena → proveryaetsya); proveryaetsya/sobiraetsya остаются; u_c1 и дальше — менять нельзя.
    Состав тот же — ничего не меняется. → (изменилось?, состояние)."""
    t = int(teper if teper is not None else time.time())
    r = c.execute('SELECT sost FROM pachki WHERE id=?', (n,)).fetchone()
    if not r:
        raise PachkaError(f'пачки №{n} нет')
    staryj = [(x['z'], x['sha']) for x in sostav(c, n)]
    novyj = [(z, s) for z, s in novyj_sostav]
    if staryj == novyj:
        return False, r['sost']
    if SOSTOYANIYA.index(r['sost']) >= SOSTOYANIYA.index('u_c1'):
        raise PachkaError(f'пачка №{n} уже {r["sost"]} — состав менять нельзя (отзови и собери новую)')
    c.execute('BEGIN IMMEDIATE')
    try:
        c.execute('DELETE FROM pachka_z WHERE pachka=?', (n,))
        for i, (z, s) in enumerate(novyj):
            c.execute('INSERT INTO pachka_z (pachka, z, sha, poryadok) VALUES (?,?,?,?)', (n, z, s, i))
        novoe = 'proveryaetsya' if r['sost'] == 'odobrena' else r['sost']
        c.execute('UPDATE pachki SET sost=?, izm_t=? WHERE id=?', (novoe, t, n))
    except sqlite3.IntegrityError as e:
        c.execute('ROLLBACK')
        raise PachkaError(f'задача уже в другой активной пачке: {e}') from e
    except BaseException:
        c.execute('ROLLBACK')
        raise
    c.execute('COMMIT')
    return True, novoe


def podskazka(n, p):
    """Строка ведущему направления для ХОД/окна: «собери пачку: Z…»."""
    return (f'собери пачку №{n} (направление {p["napr"]}{", СРОЧНО" if p.get("srochno") else ""}): {", ".join(p["z"])} — общая копия от свежего origin/main, один na-azure на копию '
            f'(typecheck/lint + объединённые тесты); SHA: ' + ', '.join(f'{z} {p["sha"].get(z, "?")}' for z in p['z']) + f' · {p.get("prichina", "")}')


def main(argv=None, pech=print):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sp = ap.add_subparsers(dest='kom', required=True)
    a = sp.add_parser('podbor')
    a.add_argument('--napr')
    a.add_argument('--db')
    a.add_argument('--vlitye', default='')
    a.add_argument('--sozdat', action='store_true')
    b = sp.add_parser('sostoyanie')
    b.add_argument('n', type=int)
    b.add_argument('novoe')
    b.add_argument('--db')
    o = ap.parse_args(argv)
    suho = o.kom == 'podbor' and not o.sozdat
    try:
        c = otkryt(o.db, tolko_chtenie=suho)      # сухой режим — соединение только для чтения: ни таблиц, ни записи; нет базы — отказ, пустая не создаётся
    except (PachkaError, sqlite3.OperationalError) as e:
        pech(f'❗ {e}')
        return 4
    if not suho:
        migraciya(c)
    if o.kom == 'podbor':
        res = podbor(c, napr=o.napr, vlitye={z for z in o.vlitye.split(',') if z})
        for p in res['pachki']:
            if o.sozdat:
                n = sozdat(c, p)
                pech(podskazka(n, p))
            else:
                pech('сухо: ' + podskazka('?', p))
        for z, prichina in res['otdelno']:
            pech(f'отдельно: {z} — {prichina}')
        if not res['pachki']:
            pech('пачек нет (одобренных мало и ждут меньше 15 мин)')
        return 0
    try:
        pech(f'пачка №{o.n}: {perevesti(c, o.n, o.novoe)}')
    except PachkaError as e:
        pech(f'❗ {e}')
        return 4
    return 0


if __name__ == '__main__':
    sys.exit(main())
