#!/usr/bin/env python3
"""AD2 · УЧЁТ ПАЧЕК И ПЕРЕДАЧА c1 (Z180-pachka-p3; решение Астры napr1 31.12 23:09 — «гибрид»).

Приёмщик проверяет каждую задачу по одной. ПАЧКА — только для влива: ведущий направления собирает одобренные (PASS) задачи в общую копию от свежего origin/main, один na-azure
на копию, c1 вливает пачку ОДНИМ влитием. Этот модуль — хранилище пачек и передача c1; подбор состава — `pachka_podbor.py` (p1), делить пополам — p2.

Состояния (вперёд): sobiraetsya → proveryaetsya → odobrena → u_c1 → v_main → zakryta.
  • Одна Z — только в одной незакрытой пачке (уникальный индекс в базе, а не проверка в коде); в пачке 1…5 задач, без дублей Z и без одного SHA дважды.
  • Смена состава (добавить/убрать Z), SHA любой Z или исходного main снимает «одобрена» (→ proveryaetsya, проверки стираются: они были про другое дерево); с «у c1» состав менять нельзя.
  • Одобрить можно только с записанными проверками, все «ok», привязанными к SHA итогового дерева пачки и к исходному main.
  • Передача c1 — ОДНОЙ строкой «пачка N: Z…, SHA…, main …, проверки …»; ровно один раз (odobrena → u_c1 одним UPDATE; второй раз — отказ).
  • После влива: `vliv` сверяет `git cherry origin/main <SHA пачки>` (все «-» = уже в main) → v_main; `zakryt` — только при зелёном gate → закрыта, Z освобождаются, печатаются «принять Z…»
    (prinyat по каждой Z делает ведущий направления, не модуль).
Хранилище — таблицы pachki / pachka_z в базе очереди (те же и той же формы, что создаёт pachka_podbor: `CREATE … IF NOT EXISTS`, недостающие столбцы — `ALTER`), плюс pachka_zhurnal.
Очередь (zadachi, sobytiya, priemka_proverka) модуль не читает и не пишет; окон не трогает; Git — только `git cherry` (чтение).

    python pachka_uchet.py sozdat NAPR Z1=SHA1,Z2=SHA2 --main SHA [--srochno] [--db ФАЙЛ]
    python pachka_uchet.py sostav N [--dobavit Z=SHA,..] [--ubrat Z,..] [--sha Z=SHA,..] [--main SHA]
    python pachka_uchet.py na-proverku N | proverki N --sha SHA_PACHKI --main SHA --p typecheck=ok --p lint=ok --p testy=ok | odobrit N
    python pachka_uchet.py peredat N | vliv N [--cherry ФАЙЛ | --repo ПАПКА] | zakryt N --gate zelenyj | otmenit N --prichina ТЕКСТ | pokazat N | spisok [--vse]
Коды: 0 — сделано, 3 — отказ по правилу (PachkaError), 2 — ошибка запуска."""
import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
import time

SOSTOYANIYA = ('sobiraetsya', 'proveryaetsya', 'odobrena', 'u_c1', 'v_main', 'zakryta')
KONEC = ('v_main', 'zakryta')      # Z освобождаются (влита либо пачка закрыта)
MAX_V_PACHKE = 5
DB_PO_UMOLCHANIYU = '~/.local/share/remlab/ochered-rabochih.sqlite'
SHA_RE = re.compile(r'^[0-9a-f]{40}$')
Z_RE = re.compile(r'^Z\d+[\w-]*$')

SCHEMA = '''
CREATE TABLE IF NOT EXISTS pachki (
  id INTEGER PRIMARY KEY AUTOINCREMENT, napr INTEGER NOT NULL, sost TEXT NOT NULL DEFAULT 'sobiraetsya', sozd_t INTEGER NOT NULL, izm_t INTEGER NOT NULL,
  prichina TEXT, srochno INTEGER NOT NULL DEFAULT 0, main_sha TEXT);
CREATE TABLE IF NOT EXISTS pachka_z (
  pachka INTEGER NOT NULL, z TEXT NOT NULL, sha TEXT NOT NULL, poryadok INTEGER NOT NULL, aktivna INTEGER NOT NULL DEFAULT 1);
CREATE UNIQUE INDEX IF NOT EXISTS u_pachka_z_aktivnaya ON pachka_z (z) WHERE aktivna=1;
CREATE TABLE IF NOT EXISTS pachka_zhurnal (id INTEGER PRIMARY KEY AUTOINCREMENT, pachka INTEGER NOT NULL, t INTEGER NOT NULL, dejstvie TEXT NOT NULL, tekst TEXT);
'''
DOP_STOLBCY = (('pachki', 'sha_pachki', 'TEXT'), ('pachki', 'proverki', 'TEXT'), ('pachki', 'odobrena_t', 'INTEGER'), ('pachki', 'peredana_t', 'INTEGER'),
               ('pachki', 'peredacha', 'TEXT'), ('pachki', 'vliv_t', 'INTEGER'), ('pachki', 'zakryta_t', 'INTEGER'))


class PachkaError(Exception):
    pass


def otkryt(put=None):
    p = os.path.expanduser(put or os.environ.get('OCHERED_DB') or DB_PO_UMOLCHANIYU)
    c = sqlite3.connect(p, timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA busy_timeout=30000')
    migraciya(c)
    return c


def migraciya(c):
    c.executescript(SCHEMA)
    for tab, kol, tip in DOP_STOLBCY:
        if kol not in {r[1] for r in c.execute(f'PRAGMA table_info({tab})')}:
            try:
                c.execute(f'ALTER TABLE {tab} ADD COLUMN {kol} {tip}')
            except sqlite3.OperationalError:      # гонка: столбец только что добавил другой процесс
                if kol not in {r[1] for r in c.execute(f'PRAGMA table_info({tab})')}:
                    raise


def _teper(teper):
    return int(time.time()) if teper is None else int(teper)


def _sha(s, chto='SHA'):
    s = str(s or '').strip().lower()
    if not SHA_RE.match(s):
        raise PachkaError(f'{chto}: нужен полный SHA из 40 шестнадцатеричных знаков, получено «{s[:50]}»')
    return s


def _z(z):
    z = str(z or '').strip()
    if not Z_RE.match(z):
        raise PachkaError(f'«{z[:40]}» — не номер задачи (Z…)')
    return z


def _tx(c):
    """Одна запись-транзакция: кто первый взял блокировку, тот и пишет (BEGIN IMMEDIATE)."""
    class _T:
        def __enter__(s):
            c.execute('BEGIN IMMEDIATE')
            return c

        def __exit__(s, et, ev, tb):
            c.execute('ROLLBACK' if et else 'COMMIT')
            return False
    return _T()


def _zhurnal(c, n, t, dejstvie, tekst=''):
    c.execute('INSERT INTO pachka_zhurnal (pachka, t, dejstvie, tekst) VALUES (?,?,?,?)', (n, t, dejstvie, str(tekst)[:600]))


def _pachka(c, n):
    r = c.execute('SELECT * FROM pachki WHERE id=?', (int(n),)).fetchone()
    if not r:
        raise PachkaError(f'пачки {n} нет')
    return r


def _sostav(c, n):
    return [dict(r) for r in c.execute('SELECT z, sha, poryadok FROM pachka_z WHERE pachka=? AND aktivna=1 ORDER BY poryadok, z', (int(n),))]


def _proverit_sostav(pary):
    """[(Z, SHA)] → [(Z, SHA)] чистые; 1…5 задач, без дубля Z и без одного SHA дважды."""
    out, zs, shas = [], set(), set()
    for z, sha in pary:
        z, sha = _z(z), _sha(sha, f'SHA {z}')
        if z in zs:
            raise PachkaError(f'{z} указана дважды')
        if sha in shas:
            raise PachkaError(f'SHA {sha[:9]} указан дважды (дубль задачи под другим номером)')
        zs.add(z)
        shas.add(sha)
        out.append((z, sha))
    return out


def _svobodny(c, pary, n_svoya=None):
    """Z не должна лежать в другой незакрытой пачке — и в коде (понятная причина), и индексом в базе (гонка)."""
    for z, _ in pary:
        r = c.execute('SELECT p.id, p.sost FROM pachka_z x JOIN pachki p ON p.id=x.pachka WHERE x.z=? AND x.aktivna=1 AND p.sost NOT IN (?,?)', (z, *KONEC)).fetchone()
        if r and r['id'] != n_svoya:
            raise PachkaError(f'{z} уже в пачке {r["id"]} ({r["sost"]}): одна задача — одна пачка')


def sozdat(c, napr, pary, main_sha, srochno=False, teper=None):
    """Новая пачка в состоянии sobiraetsya. pary — [(Z, SHA)] в порядке влива. Возвращает номер."""
    t = _teper(teper)
    napr = int(napr)
    pary = _proverit_sostav(pary)
    if not 1 <= len(pary) <= MAX_V_PACHKE:
        raise PachkaError(f'в пачке от 1 до {MAX_V_PACHKE} задач, получено {len(pary)}')
    main_sha = _sha(main_sha, 'исходный main')
    with _tx(c):
        _svobodny(c, pary)
        cur = c.execute('INSERT INTO pachki (napr, sost, sozd_t, izm_t, srochno, main_sha) VALUES (?,?,?,?,?,?)', (napr, 'sobiraetsya', t, t, 1 if srochno else 0, main_sha))
        n = cur.lastrowid
        try:
            for i, (z, sha) in enumerate(pary, 1):
                c.execute('INSERT INTO pachka_z (pachka, z, sha, poryadok) VALUES (?,?,?,?)', (n, z, sha, i))
        except sqlite3.IntegrityError as e:
            raise PachkaError(f'{z}: уже в другой пачке (гонка): {e}')
        _zhurnal(c, n, t, 'sozdana', ', '.join(f'{z}={s[:9]}' for z, s in pary) + f' main {main_sha[:9]}')
    return n


def _snyat_odobrenie(c, n, t, pochemu):
    """Состав/SHA изменились: «одобрена» (и проверки) теряют силу. Проверки стираются — они про прежнее дерево."""
    c.execute("UPDATE pachki SET sost='proveryaetsya', sha_pachki=NULL, proverki=NULL, odobrena_t=NULL, izm_t=? WHERE id=?", (t, n))
    _zhurnal(c, n, t, 'odobrenie_snyato', pochemu)


def izmenit_sostav(c, n, dobavit=(), ubrat=(), novye_sha=None, novyj_main=None, teper=None):
    """Смена состава/SHA/исходного main. До «у c1» — можно (с «одобрена» и «проверяется» проверки стираются, одобрение снимается);
    с «у c1» и позже — нельзя. Возвращает True, если одобрение было снято."""
    t = _teper(teper)
    novye_sha = {_z(z): _sha(s, f'SHA {z}') for z, s in (novye_sha or {}).items()}
    dobavit = [(_z(z), _sha(s, f'SHA {z}')) for z, s in dobavit]
    ubrat = [_z(z) for z in ubrat]
    with _tx(c):
        p = _pachka(c, n)
        if p['sost'] in ('u_c1', 'v_main', 'zakryta'):
            raise PachkaError(f'пачка {n} уже «{p["sost"]}»: состав менять нельзя (c1 принял одну строку). Нужна другая пачка')
        tek = {r['z']: r['sha'] for r in _sostav(c, n)}
        izmenilos = []
        for z in ubrat:
            if z not in tek:
                raise PachkaError(f'{z} нет в пачке {n}')
            c.execute('UPDATE pachka_z SET aktivna=0, poryadok=0 WHERE pachka=? AND z=? AND aktivna=1', (n, z))      # poryadok=0 — «убрана из состава»
            del tek[z]
            izmenilos.append(f'-{z}')
        for z, s in novye_sha.items():
            if z not in tek:
                raise PachkaError(f'{z} нет в пачке {n}: SHA менять нечему')
            if tek[z] != s:
                c.execute('UPDATE pachka_z SET sha=? WHERE pachka=? AND z=? AND aktivna=1', (s, n, z))
                tek[z] = s
                izmenilos.append(f'{z}:{s[:9]}')
        if dobavit:
            _svobodny(c, dobavit, n_svoya=n)
            for z, s in dobavit:
                if z in tek:
                    raise PachkaError(f'{z} уже в пачке {n}')
                tek[z] = s
            poryadok = (c.execute('SELECT COALESCE(MAX(poryadok),0) FROM pachka_z WHERE pachka=?', (n,)).fetchone()[0])
            try:
                for i, (z, s) in enumerate(dobavit, 1):
                    c.execute('INSERT INTO pachka_z (pachka, z, sha, poryadok) VALUES (?,?,?,?)', (n, z, s, poryadok + i))
            except sqlite3.IntegrityError as e:
                raise PachkaError(f'{z}: уже в другой пачке (гонка): {e}')
            izmenilos += [f'+{z}' for z, _ in dobavit]
        _proverit_sostav(list(tek.items()))        # после правки — те же правила: без дублей
        if not 1 <= len(tek) <= MAX_V_PACHKE:
            raise PachkaError(f'в пачке от 1 до {MAX_V_PACHKE} задач, после правки {len(tek)}')
        if novyj_main is not None:
            nm = _sha(novyj_main, 'исходный main')
            if nm != p['main_sha']:
                c.execute('UPDATE pachki SET main_sha=? WHERE id=?', (nm, n))
                izmenilos.append(f'main:{nm[:9]}')
        if not izmenilos:
            return False
        snyato = p['sost'] in ('odobrena', 'proveryaetsya')
        c.execute('UPDATE pachki SET izm_t=? WHERE id=?', (t, n))
        _zhurnal(c, n, t, 'sostav', ' '.join(izmenilos))
        if snyato:
            _snyat_odobrenie(c, n, t, 'изменилось: ' + ' '.join(izmenilos))
        return p['sost'] == 'odobrena'


def na_proverku(c, n, teper=None):
    t = _teper(teper)
    with _tx(c):
        p = _pachka(c, n)
        if p['sost'] != 'sobiraetsya':
            raise PachkaError(f'пачка {n}: «{p["sost"]}», на проверку можно только из «sobiraetsya»')
        if not _sostav(c, n):
            raise PachkaError(f'пачка {n} пуста')
        c.execute("UPDATE pachki SET sost='proveryaetsya', izm_t=? WHERE id=?", (t, n))
        _zhurnal(c, n, t, 'na_proverku')


def zelenye(proverki):
    """Все проверки непусты и начинаются с «ok» (регистр не важен); пусто — не зелёное."""
    return bool(proverki) and all(str(v).strip().lower().startswith('ok') for v in proverki.values())


def zapisat_proverki(c, n, sha_pachki, main_sha, proverki, teper=None):
    """Результаты проверки итогового дерева пачки (typecheck/lint/объединённые тесты…) — привязаны к SHA дерева и к исходному main.
    main_sha должен совпасть с тем, от которого собирали (иначе проверяли не то). Красное тоже записывается (видно, что упало), одобрить его нельзя."""
    t = _teper(teper)
    sha_pachki, main_sha = _sha(sha_pachki, 'SHA пачки'), _sha(main_sha, 'исходный main')
    proverki = {str(k).strip(): str(v).strip() for k, v in (proverki or {}).items() if str(k).strip()}
    if not proverki:
        raise PachkaError('проверок нет: нечего записывать')
    with _tx(c):
        p = _pachka(c, n)
        if p['sost'] != 'proveryaetsya':
            raise PachkaError(f'пачка {n}: «{p["sost"]}», проверки пишутся только в «proveryaetsya»')
        if main_sha != p['main_sha']:
            raise PachkaError(f'пачка {n}: проверяли от main {main_sha[:9]}, а пачка собрана от {str(p["main_sha"])[:9]} — переобнови main (sostav --main) и проверь заново')
        c.execute('UPDATE pachki SET sha_pachki=?, proverki=?, izm_t=? WHERE id=?', (sha_pachki, json.dumps(proverki, ensure_ascii=False, sort_keys=True), t, n))
        _zhurnal(c, n, t, 'proverki', f'{sha_pachki[:9]} ' + ', '.join(f'{k}={v}' for k, v in sorted(proverki.items())))
    return zelenye(proverki)


def odobrit(c, n, teper=None):
    t = _teper(teper)
    with _tx(c):
        p = _pachka(c, n)
        if p['sost'] != 'proveryaetsya':
            raise PachkaError(f'пачка {n}: «{p["sost"]}», одобрить можно только из «proveryaetsya»')
        if not p['sha_pachki'] or not p['proverki']:
            raise PachkaError(f'пачка {n}: проверок итогового дерева нет — одобрять нечего')
        pr = json.loads(p['proverki'])
        if not zelenye(pr):
            raise PachkaError(f'пачка {n}: проверки не зелёные ({", ".join(f"{k}={v}" for k, v in sorted(pr.items()) if not str(v).lower().startswith("ok"))}) — одобрить нельзя')
        c.execute("UPDATE pachki SET sost='odobrena', odobrena_t=?, izm_t=? WHERE id=?", (t, t, n))
        _zhurnal(c, n, t, 'odobrena', p['sha_pachki'])


def stroka_c1(c, n):
    """«пачка N: Z…, SHA…, main …, проверки …» — одна строка, только для одобренной (и уже переданной — для показа)."""
    p = _pachka(c, n)
    if p['sost'] not in ('odobrena', 'u_c1', 'v_main', 'zakryta'):
        raise PachkaError(f'пачка {n}: «{p["sost"]}», строки для c1 нет — сначала проверка и одобрение')
    zs = ', '.join(r['z'] for r in _sostav_vse(c, n))
    pr = json.loads(p['proverki'] or '{}')
    s = f'пачка {n}: {zs}, SHA {p["sha_pachki"]}, main {p["main_sha"]}, проверки ' + ', '.join(f'{k} {v}' for k, v in sorted(pr.items()))
    return re.sub(r'\s+', ' ', s).strip()


def _sostav_vse(c, n):
    """Состав пачки, в том числе после освобождения Z (aktivna=0 от закрытия) — для показа и «принять Z…»; убранные до закрытия не считаются."""
    p = _pachka(c, n)
    if p['sost'] in KONEC:
        return [dict(r) for r in c.execute('SELECT z, sha, poryadok FROM pachka_z WHERE pachka=? AND poryadok>0 ORDER BY poryadok, z', (int(n),))]
    return _sostav(c, n)


def peredat_c1(c, n, teper=None):
    """Одобрена → у c1, ровно один раз: одним UPDATE … WHERE sost='odobrena' (второй вызов, в том числе гонкой, — отказ). Возвращает строку для c1."""
    t = _teper(teper)
    with _tx(c):
        p = _pachka(c, n)
        if p['sost'] != 'odobrena':
            if p['sost'] in ('u_c1', 'v_main', 'zakryta'):
                raise PachkaError(f'пачка {n} уже передана c1 ({p["peredana_t"]}): повторная передача невозможна')
            raise PachkaError(f'пачка {n}: «{p["sost"]}», передавать можно только «odobrena»')
        s = stroka_c1(c, n)
        cur = c.execute("UPDATE pachki SET sost='u_c1', peredana_t=?, peredacha=?, izm_t=? WHERE id=? AND sost='odobrena'", (t, s, t, n))
        if cur.rowcount != 1:
            raise PachkaError(f'пачка {n}: уже передана c1 (гонка)')
        _zhurnal(c, n, t, 'peredana_c1', s)
    return s


def razobrat_cherry(tekst):
    """Вывод `git cherry <upstream> <head>`: «- SHA» — такой коммит уже в upstream, «+ SHA» — ещё нет. → (влиты, нет)."""
    vlity, net = [], []
    for ln in str(tekst or '').splitlines():
        m = re.match(r'^\s*([+-])\s+([0-9a-f]{7,40})\b', ln)
        if m:
            (vlity if m.group(1) == '-' else net).append(m.group(2))
    return vlity, net


def git_cherry(repo, sha_pachki, upstream='origin/main', timeout=60):
    """`git cherry <upstream> <sha>` в репозитории (чтение). Ошибка git — PachkaError (влив не подтверждён)."""
    try:
        r = subprocess.run(['git', '-C', str(repo), 'cherry', upstream, sha_pachki], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise PachkaError(f'git cherry не выполнен: {e}')
    if r.returncode != 0:
        raise PachkaError(f'git cherry rc={r.returncode}: {r.stderr.strip()[:200]}')
    return r.stdout


def git_predok(repo, sha_pachki, upstream='origin/main', timeout=60):
    """True — SHA пачки уже предок upstream (fast-forward-влив: `git cherry` при этом ПУСТ); False — нет; иное — PachkaError."""
    try:
        r = subprocess.run(['git', '-C', str(repo), 'merge-base', '--is-ancestor', sha_pachki, upstream], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise PachkaError(f'git merge-base не выполнен: {e}')
    if r.returncode not in (0, 1):
        raise PachkaError(f'git merge-base rc={r.returncode}: {r.stderr.strip()[:200]}')
    return r.returncode == 0


def vliv(c, n, cherry_tekst, predok=False, teper=None):
    """Влив подтверждён: в выводе git cherry нет ни одного «+» и есть хотя бы один «-» (cherry-pick/rebase-влив), ЛИБО SHA пачки уже предок main (`predok=True`, ff-влив:
    cherry тогда пуст). Пустой cherry без predok — не подтверждение. u_c1 → v_main."""
    t = _teper(teper)
    vlity, net = razobrat_cherry(cherry_tekst)
    with _tx(c):
        p = _pachka(c, n)
        if p['sost'] != 'u_c1':
            raise PachkaError(f'пачка {n}: «{p["sost"]}», влив отмечается только у «u_c1»')
        if net:
            raise PachkaError(f'пачка {n}: в main ещё нет коммитов {", ".join(x[:9] for x in net)} (git cherry «+») — влив не подтверждён')
        if not vlity and predok is not True:
            raise PachkaError(f'пачка {n}: git cherry пуст и SHA пачки не предок main — влив не подтверждён (нужны коммиты пачки со знаком «-» либо сам SHA в main)')
        c.execute("UPDATE pachki SET sost='v_main', vliv_t=?, izm_t=? WHERE id=?", (t, t, n))
        _zhurnal(c, n, t, 'v_main', f'влито коммитов: {len(vlity)}' + ('; SHA пачки — предок main' if predok is True else ''))


def zakryt(c, n, gate_zelenyj, teper=None):
    """v_main → zakryta только при зелёном gate; Z освобождаются (aktivna=0) — индекс «одна Z — одна пачка» снова пропускает. Возвращает строки «принять Z…» для ведущего."""
    t = _teper(teper)
    if gate_zelenyj is not True:
        raise PachkaError(f'пачка {n}: gate не зелёный — закрывать нельзя (main сломан → revert пачки целиком)')
    with _tx(c):
        p = _pachka(c, n)
        if p['sost'] != 'v_main':
            raise PachkaError(f'пачка {n}: «{p["sost"]}», закрыть можно только после влива («v_main»)')
        zs = [r['z'] for r in _sostav(c, n)]
        c.execute("UPDATE pachki SET sost='zakryta', zakryta_t=?, izm_t=? WHERE id=?", (t, t, n))
        c.execute('UPDATE pachka_z SET aktivna=0 WHERE pachka=?', (n,))
        _zhurnal(c, n, t, 'zakryta', ' '.join(zs))
    return [f'принять {z} (prinyat делает ведущий направления {p["napr"]}; пачка {n}, SHA {str(p["sha_pachki"])[:9]})' for z in zs]


def otmenit(c, n, prichina, teper=None):
    """Пачку не отдали c1 (не прошла/развалилась): → zakryta с причиной, Z свободны. С «у c1» и позже — нельзя (c1 мог уже влить)."""
    t = _teper(teper)
    if not str(prichina or '').strip():
        raise PachkaError('причина обязательна')
    with _tx(c):
        p = _pachka(c, n)
        if p['sost'] in ('u_c1', 'v_main', 'zakryta'):
            raise PachkaError(f'пачка {n}: «{p["sost"]}», отменять поздно')
        c.execute("UPDATE pachki SET sost='zakryta', zakryta_t=?, izm_t=?, prichina=? WHERE id=?", (t, t, str(prichina).strip()[:300], n))
        c.execute('UPDATE pachka_z SET aktivna=0 WHERE pachka=?', (n,))
        _zhurnal(c, n, t, 'otmenena', prichina)


def pokazat(c, n):
    p = _pachka(c, n)
    d = dict(p)
    d['z'] = [{'z': r['z'], 'sha': r['sha']} for r in _sostav_vse(c, n)]
    d['proverki'] = json.loads(p['proverki']) if p['proverki'] else None
    return d


def spisok(c, vse=False):
    q = 'SELECT id, napr, sost, srochno, sha_pachki FROM pachki' + ('' if vse else ' WHERE sost NOT IN (?,?)') + ' ORDER BY id'
    return [dict(r) | {'z': [x['z'] for x in _sostav_vse(c, r['id'])]} for r in c.execute(q, () if vse else KONEC)]


def _pary(s):
    out = []
    for x in [x for x in str(s or '').replace(';', ',').split(',') if x.strip()]:
        z, _, sha = x.partition('=')
        out.append((z.strip(), sha.strip()))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog='pachka_uchet.py', description=__doc__.split('\n')[0])
    ap.add_argument('--db')
    sp = ap.add_subparsers(dest='kom', required=True)
    s = sp.add_parser('sozdat')
    s.add_argument('napr', type=int)
    s.add_argument('pary')
    s.add_argument('--main', required=True)
    s.add_argument('--srochno', action='store_true')
    s = sp.add_parser('sostav')
    s.add_argument('n', type=int)
    s.add_argument('--dobavit', default='')
    s.add_argument('--ubrat', default='')
    s.add_argument('--sha', default='')
    s.add_argument('--main')
    for k in ('na-proverku', 'odobrit', 'peredat', 'pokazat'):
        sp.add_parser(k).add_argument('n', type=int)
    s = sp.add_parser('proverki')
    s.add_argument('n', type=int)
    s.add_argument('--sha', required=True)
    s.add_argument('--main', required=True)
    s.add_argument('--p', action='append', default=[], help='имя=результат')
    s = sp.add_parser('vliv')
    s.add_argument('n', type=int)
    s.add_argument('--cherry', help='файл с выводом git cherry')
    s.add_argument('--repo', help='папка репозитория: git cherry origin/main <SHA пачки>')
    s = sp.add_parser('zakryt')
    s.add_argument('n', type=int)
    s.add_argument('--gate', required=True, choices=('zelenyj', 'krasnyj'))
    s = sp.add_parser('otmenit')
    s.add_argument('n', type=int)
    s.add_argument('--prichina', required=True)
    s = sp.add_parser('spisok')
    s.add_argument('--vse', action='store_true')
    a = ap.parse_args(argv)
    try:
        c = otkryt(a.db)
        if a.kom == 'sozdat':
            print(f'пачка {sozdat(c, a.napr, _pary(a.pary), a.main, a.srochno)} создана (sobiraetsya)')
        elif a.kom == 'sostav':
            snyato = izmenit_sostav(c, a.n, _pary(a.dobavit), [x.strip() for x in a.ubrat.split(',') if x.strip()], dict(_pary(a.sha)), a.main)
            print('состав обновлён' + ('; ОДОБРЕНИЕ СНЯТО — проверить заново' if snyato else ''))
        elif a.kom == 'na-proverku':
            na_proverku(c, a.n)
            print('на проверке')
        elif a.kom == 'proverki':
            pr = dict(x.split('=', 1) for x in a.p if '=' in x)
            print('проверки записаны, ' + ('зелёные' if zapisat_proverki(c, a.n, a.sha, a.main, pr) else 'НЕ зелёные'))
        elif a.kom == 'odobrit':
            odobrit(c, a.n)
            print('одобрена')
        elif a.kom == 'peredat':
            print(peredat_c1(c, a.n))
        elif a.kom == 'vliv':
            predok = False
            if a.cherry:
                tekst = open(a.cherry, encoding='utf-8').read()
            elif a.repo:
                sp_ = _pachka(c, a.n)['sha_pachki'] or ''
                tekst = git_cherry(a.repo, sp_)
                predok = git_predok(a.repo, sp_)
            else:
                raise PachkaError('нужен --cherry ФАЙЛ или --repo ПАПКА')
            vliv(c, a.n, tekst, predok=predok)
            print('влив подтверждён (v_main)')
        elif a.kom == 'zakryt':
            print('\n'.join(zakryt(c, a.n, a.gate == 'zelenyj')))
        elif a.kom == 'otmenit':
            otmenit(c, a.n, a.prichina)
            print('пачка закрыта (отменена)')
        elif a.kom == 'pokazat':
            print(json.dumps(pokazat(c, a.n), ensure_ascii=False, indent=1))
        elif a.kom == 'spisok':
            for r in spisok(c, a.vse):
                print(f'{r["id"]}\tнапр {r["napr"]}\t{r["sost"]}\t{"срочно" if r["srochno"] else ""}\t{" ".join(r["z"])}')
        return 0
    except PachkaError as e:
        print(f'отказ: {e}', file=sys.stderr)
        return 3


if __name__ == '__main__':
    sys.exit(main())
