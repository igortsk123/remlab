#!/usr/bin/env python3
"""AD2 · ЭПИЗОДЫ журнала задач и шаг будильника (план советника v2.2 § 3–5, § 9.6–9.7; T-20261223-zhurnal-budilnik).

Эпизод — «что-то не так, директору сказано и надо отметить». Рождается кодом из журнала задач (`zhurnal_zadach.py`) и снимков рабочих (`rabochie.sqlite`), живёт в таблице `epizody`
той же базы (запись эпизода и отметка порога — одна транзакция), гаснет СВОИМ условием для каждого вида (§ 9.7), а не «любым событием». Состояние неизвестно (снимок не свежий,
машина не прочиталась) — эпизод остаётся открытым.

Виды и пороги (постоянные первую неделю; пересчёт p75 — «потом»): novaya 15 мин · ne_prinyal 10 · bez_hoda 30 (повтор с ❗ с 55; только если окно не в ходе — иначе zhurnal_molchit, одна строка на поручение) · zhurnal_otstal (окно с задачей по брифу, которой нет в журнале — вместо «раздай») · vlito 30 (SHA окна был вне main, а теперь в main, и задача в журнале всё ещё «в работе» — закрой журнал) · «нет хода»/«журнал молчит» — ОДИН эпизод на поручение: вид меняется вслед за окном (смена держится ≥ 10 мин) · vopros 15 (было 5; повтор дня 23.12, решение директора 24.12) · priyomka 30 · stop сразу · zabyta 24 ч ·
okno_ushlo 15 · razdaj 15 · oplata (сразу, на машину, владельцу кодом) · prover_srok (срок ОСВОБОДИЛ) · vhod (5/10/20 мин, дальше раз в час) · zhurnal (повреждён / запись мимо команды / закрыто без приёмки) · storozh (перенос строк
таймера-сторожа). ЖДУ до срока молчит до `до`+10 мин. Закрытая и отменённая Z молчит, пока её не вернули (ВОЗВРАТ / НОВАЯ). ПАУЗА ВЛАДЕЛЬЦА молчит.

Отправка: ОДНА строка со всеми открытыми эпизодами, новый — сразу, повтор раз в 15 мин; не доставлено (диалог в окне, смена директора, перезапуск) — помечено и повтор через 2 мин;
адрес директора — из kto.py при каждой отправке. Квитанция `zadacha kvit <эпизод> dal <поручение> | zhdat <UTC> | zakryt | lozhnaya <почему>`:
  dal — гасит, только если ПРИНЯЛ этого поручения придёт за 10 мин, иначе эпизод открывается снова «квитанция без выдачи»;
  zhdat — молчим до срока, возраст эпизода прежний, перенесено ≤2 раз (третий — отказ + строка в утреннюю сводку);
  zakryt — только если код сам видит, что причина ушла.
Нет квитанции 60 мин — строка в утреннюю сводку (`utro_stroki`); владельца ночью не будят: адресат только директор.
Режим budilnik_v1: off — шаг молчит; ten — всё считается и пишется (budilnik-ten.jsonl: строки, что ушли бы директору), директору ничего не идёт; vkl — строка в окно директора."""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), os.path.join(HERE, 'db'), HERE]
import zhurnal_zadach as ZZ  # noqa: E402
import okna_imena  # noqa: E402

POROG = dict(novaya=15, ne_prinyal=10, bez_hoda=30, vlito=30, vopros=15, priyomka=30, zabyta=24 * 60, okno_ushlo=15, razdaj=15, zhdu_posle=10, oplata=0)
TEN_STARYJ_CH = 24                    # открытый эпизод тени старше стольких часов при работающем vkl — мёртвый (его уже никто не пересчитывает)
OKNO_RAB = okna_imena.OKNO_RAB                              # имена окон рабочих — один источник okna_imena (Z127: c3/c6/c7/rab2 прежний шаблон не знал)
VOSKLIC_MIN = 55                     # bez_hoda: повтор с ❗
FLIP_MIN = 10                         # окно сменило «в ходе»/«не в ходе» не раньше стольких минут назад — вид эпизода «нет хода»/«журнал молчит» прежний (дребезг окна не плодит строки)
RAB_STATUSY = ('PRINYAL', 'HOD', 'ZHDU', 'STOP')      # задача «в работе» у рабочего
STATUS_IMYA = dict(PRINYAL='ПРИНЯЛ', HOD='ХОД', ZHDU='ЖДУ', STOP='СТОП')
POVTOR_MIN = 15
POVTOR_NEDOSTAVLENO_MIN = 2
KVIT_DAL_MIN = 10
KVIT_ZHDAT_MAKS = 2
KVIT_ZHDAT_CH = 4
BEZ_KVITANCII_MIN = 60
BEZ_HODA_ZRELOST_CH = 24              # «нет хода» уходит директору, только когда в журнале есть записи ХОД суточной давности (иначе 100 % ложных: рабочие ещё не пишут)
LOZHNAYA_MOLCHAT_CH = 6               # «ложная» гасит ту же тревогу (вид + объект) на столько часов; вернулась после — новая строка
STOROZH_ZHIV_MIN = 75                 # состояние сторожа живо, пока строка о нём повторяется (сторож повторяет раз в 60 мин); не повторилась 75 мин — состояние ушло
VHOD_OPROS_MIN = 5                    # журналы владельца по ssh — не чаще
SVEZHO_SNIMOK_MIN = 2                 # «свободное окно»: снимок моложе
SVEZHO_MASHINY_MIN = 5
FON_MAKS_MIN = 180
VHOD_ZAKRYT_ZHDAT_MIN = 2             # решение записано, а строка владельца ещё открыта: команда может закрывать её прямо сейчас — не вмешиваться
PLOHIE_OKNA = ('pusto', 'propalo')
SHEMA = """
CREATE TABLE IF NOT EXISTS epizody(klyuch TEXT PRIMARY KEY, vid TEXT NOT NULL, z TEXT, por TEXT, start_n INTEGER NOT NULL, start_ts TEXT NOT NULL, rezhim TEXT NOT NULL,
    tekst TEXT NOT NULL, okno TEXT, sessiya TEXT, sostoyanie TEXT NOT NULL DEFAULT 'otkryt', pogashen_ts TEXT, pogashen_pochemu TEXT, posl_otpravka TEXT, posl_popytka TEXT,
    otpravok INTEGER NOT NULL DEFAULT 0, nedostavleno INTEGER NOT NULL DEFAULT 0, porog INTEGER, porog_otpr INTEGER, kvit_vid TEXT, kvit_ts TEXT, kvit_por TEXT, otlozhen_do TEXT,
    otlozhenij INTEGER NOT NULL DEFAULT 0, utro INTEGER NOT NULL DEFAULT 0);
"""
COLS = ('klyuch', 'vid', 'z', 'por', 'start_n', 'start_ts', 'rezhim', 'tekst', 'okno', 'sessiya', 'sostoyanie', 'pogashen_ts', 'pogashen_pochemu', 'posl_otpravka', 'posl_popytka',
        'otpravok', 'nedostavleno', 'porog', 'porog_otpr', 'kvit_vid', 'kvit_ts', 'kvit_por', 'otlozhen_do', 'otlozhenij', 'utro')


def t_(s):
    d = datetime.fromisoformat(str(s).replace('Z', '+00:00'))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def iso(d):
    return d.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def eid(klyuch):
    return 'E' + hashlib.sha256(klyuch.encode('utf-8')).hexdigest()[:5]


def klyuch(vid, z, por, start_n, rezh):
    return f'{vid}|{z or ""}|{por or ""}|{start_n}|{rezh}'


def minut(now, ts):
    return int((now - t_(ts)).total_seconds() // 60)


def oshibka_sqlite(e):
    """Z76 (26.12, prepush красный на origin/main 05e1a84f0: test_утро_нет_таблицы_пусто → «no such table: epizody» наружу): это ошибка SQLite — и стандартного `sqlite3`, и `sqlean`.
    `except sqlite3.OperationalError` ловил только тот класс, что импортирован раньше подмены sqlite_vybor (sys.modules['sqlite3'] = sqlean при SQLite < 3.51.3, venv scout/CI):
    при другом порядке импортов (pytest -n 6 раскладывает файлы по процессам по-разному) соединение — sqlean, а класс — стандартный, и «нет таблицы» не ловилось."""
    t = type(e)
    return t.__name__ == 'OperationalError' and t.__module__.split('.')[0] in ('sqlite3', 'sqlean')


def rezhim():
    """budilnik_v1 из rezhimy.json: off | ten | vkl (predlozhenie и прочее — ten)."""
    import resheniya
    r = resheniya.rezhimy().get('budilnik_v1', 'ten')
    return r if r in ('off', 'vkl') else 'ten'


def zagruzit(c):
    c.executescript(SHEMA)


def stroki_ep(c, uslovie='', args=()):
    cur = c.execute(f'SELECT {", ".join(COLS)} FROM epizody {uslovie}', args)
    return [dict(zip(COLS, r)) for r in cur.fetchall()]


# ── разбор журнала ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def po_zadacham(ev):
    """{Z: [события с полем _por — поручение, действовавшее на момент события]}."""
    out, por = {}, {}
    for e in ev:
        z = e.get('Z')
        if not z:
            continue
        if e['cmd'] == 'naznacheno':
            por[z] = e['poruchenie']
        e2 = dict(e, _por=por.get(z))
        if e['cmd'] == 'osvobodil':
            por[z] = None
        out.setdefault(z, []).append(e2)
    return out


def hod_posle_vlitiya(sob, ts_main):
    """Есть ли по задаче ХОД/ЖДУ позже, чем коммит увидели в main (sob — события задачи из po_zadacham)."""
    return any(e['cmd'] in ('hod', 'zhdu') and t_(e['ts']) >= t_(ts_main) for e in sob if e.get('ts'))


def posle(sob, n, cmds=None, por=None):
    return [e for e in sob if e['n'] > n and (cmds is None or e['cmd'] in cmds) and (por is None or e['_por'] == por)]


# ── окна ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def razbor_okna(okno):
    m, _, nm = (okno or '').partition('/')
    return m, nm


def mashina_svezha(ved, m, now, min_=SVEZHO_MASHINY_MIN):
    rows = [v for v in ved if v['mashina'] == m]
    return bool(rows) and all(v['sostoyanie'] != 'uzel' for v in rows) and (now - t_(rows[0]['ts'])).total_seconds() <= min_ * 60


def okno_sessiya(ved, okno):
    """Сессия окна по последнему снимку (для привязки ответа: в окне уже другая сессия — ответ ей не предназначался) | None."""
    m_, nm = razbor_okna(okno)
    v = next((x for x in ved if x['mashina'] == m_ and x['okno'] == nm), None)
    return v['sessiya'] if v else None


def kvit_drugoj(c, okno, z, ot_ts):
    """Окно очищено, но после `ot_ts` получило квитанцию ПРИНЯЛ по ДРУГОЙ задаче (его освободили и перенаправили) → True: «окно ушло» про z — не потеря работы (24.12, Z99 и окно рабочий 2)."""
    import rabochie as R_
    m, nm = razbor_okna(okno)
    kv = R_.kvit_okna(c, m, nm) if m else None
    try:
        return bool(kv and kv[1] != z and t_(kv[0]) > t_(ot_ts))
    except (ValueError, TypeError):
        return False


DVIZHENIE_OKNA = ('naznacheno', 'prinyal', 'hod', 'zhdu', 'sdal')


def okno_dvizhetsya_po_drugoj(c, zst, po_z, okno, z, ot_ts):
    """Z180-n14: «нет хода» считается по ОКНУ, а не по одному номеру Z. После `ot_ts` (событие, поставившее Z нынешний статус) окно получило новое поручение или ход по ДРУГОЙ задаче —
    в журнале (другая Z того же окна: НАЗНАЧЕНА/ПРИНЯЛ/ХОД/ЖДУ/СДАЛ) или квитанцией ПРИНЯЛ окна → номер этой другой Z | True (квитанция без номера в журнале) | None. Старое поручение окна новой выдачей закрыто,
    «нет хода» про него — ложь (Z135/Z180: рабочий пишет ХОД под новой Z, старая висит «принята»)."""
    if not okno or not ot_ts:
        return None
    try:
        for z2, zs2 in sorted(zst['z'].items()):
            if z2 == z or zs2.get('okno') != okno:
                continue
            if any(e['cmd'] in DVIZHENIE_OKNA and e.get('ts') and t_(e['ts']) > t_(ot_ts) for e in po_z.get(z2, [])):
                return z2
        return True if kvit_drugoj(c, okno, z, ot_ts) else None
    except (ValueError, TypeError):
        return None


REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))


def vlito_main(sha, repo=None, run=subprocess.run):
    """SHA в origin/main боевой копии? True/False; коммита в копии нет, git не ответил — None (неизвестно ≠ «нет»). Только чтение."""
    repo = repo or REPO
    try:
        if run(['git', '-C', repo, 'cat-file', '-e', f'{sha}^{{commit}}'], capture_output=True, timeout=15).returncode != 0:
            return None
        rc = run(['git', '-C', repo, 'merge-base', '--is-ancestor', sha, 'origin/main'], capture_output=True, timeout=15).returncode
    except (OSError, subprocess.SubprocessError):
        return None
    return True if rc == 0 else False if rc == 1 else None


def vlito_otmetki(c, zst, vlito, now):
    """SHA из событий окон (rabochie.sobytiya, вид sha) по задачам «в работе»: ЗАМЕЧЕН вне main (kursor sha_vne|…), потом оказался в main (sha_v_main|… — когда впервые увидели).
    Старые коммиты main, что рабочий просто упомянул, не считаются: сперва должны были быть вне main. → {(Z, sha): («машина/окно», время, когда увидели в main)}. Пишет только метки в kursor."""
    if vlito is None:
        return {}
    out = {}
    for z, zs in zst['z'].items():
        if zs['status'] not in RAB_STATUSY:
            continue
        for mash, okno, sha in c.execute("SELECT DISTINCT mashina, okno, lower(znach) FROM sobytiya WHERE zadacha=? AND vid='sha' AND znach IS NOT NULL ORDER BY uvideno", (z,)).fetchall():
            if not re.fullmatch(r'[0-9a-f]{9,40}', sha or ''):
                continue
            kv = c.execute('SELECT poz FROM kursor WHERE imya=?', ('sha_v_main|' + sha,)).fetchone()
            if kv:
                out[(z, sha)] = (f'{mash}/{okno}', iso(datetime.fromtimestamp(kv[0], timezone.utc)))
                continue
            r = vlito(sha)
            if r is False:
                c.execute('INSERT OR IGNORE INTO kursor VALUES(?,?)', ('sha_vne|' + sha, int(now.timestamp())))
            elif r is True and c.execute('SELECT 1 FROM kursor WHERE imya=?', ('sha_vne|' + sha,)).fetchone():
                c.execute('INSERT OR IGNORE INTO kursor VALUES(?,?)', ('sha_v_main|' + sha, int(now.timestamp())))
                out[(z, sha)] = (f'{mash}/{okno}', iso(now))
    return out


def v_propuske(mashina, okno):
    """Z180-ochered-s49: окно машины из pinok-propusk.txt (кроме ведущих по okna.yaml) — ОДНО условие с обходом (obhod_rabochie.okno_v_propuske); файлы лежат на router, AD2 читает их по ssh раз в минуту."""
    import obhod_rabochie as OB
    propusk, karta = OB.propusk_dannye(udalenno=True)
    return OB.okno_v_propuske(mashina, okno, propusk, karta)


def okna_zanyatye(zst, now):
    """Z135: окна, за которыми числится живое дело — «свободное окно простаивает» про них не пишется (ни при очереди, ни при пустой): поручение НАЗНАЧЕНА/ПРИНЯЛ/ХОД/СДАЛ/СТОП
    (СДАЛ — ждёт приёмки), ЖДУ с НЕИСТЁКШИМ сроком (ждёт ответа/машину — не шуметь; срок вышел — окно снова свободно и сторож зовёт директора), и окно-приёмщик открытой Z (zadacha priemka)."""
    out = set()
    for zs in zst['z'].values():
        s_ = zs['status']
        if s_ in ZZ.ZAKRYTYE:
            continue
        if zs['okno'] and (s_ in ('NAZNACHENA', 'PRINYAL', 'HOD', 'SDAL', 'STOP') or (s_ == 'ZHDU' and not (zs.get('do_utc') and now >= t_(zs['do_utc'])))):
            out.add(zs['okno'])
        out.update((zs.get('priemki') or {}).keys())
    return out


def okno_sostoyanie(c, ved, okno, now):
    """→ (состояние, с какого времени, сессия) | None, если машина не прочиталась или снимок не свежий (состояние неизвестно)."""
    m, nm = razbor_okna(okno)
    if not m or not mashina_svezha(ved, m, now):
        return None
    v = next((x for x in ved if x['mashina'] == m and x['okno'] == nm), None)
    if v is None:
        r = c.execute('SELECT max(ts), sessiya FROM snimki WHERE mashina=? AND okno=?', (m, nm)).fetchone()
        return ('propalo', r[0] or iso(now), r[1])
    since = v['ts']
    for ts, st in c.execute('SELECT ts, sostoyanie FROM snimki WHERE mashina=? AND okno=? ORDER BY ts DESC LIMIT 600', (m, nm)):
        if st != v['sostoyanie']:
            break
        since = ts
    return (v['sostoyanie'], since, v['sessiya'])


# ── обнаружение ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

MOST_SVEZH_MIN = 30                       # мост hod.txt ходил не раньше стольки минут назад — ему можно верить; старше/нет отметок — «не проверено», тревога идёт с пометкой


def most_prover(most_posl, ts, now):
    """«Не принял» — только если и hod.txt молчит (директор 24.12). most_posl: False — проверка выключена (прямой вызов шага) | None — моста не было | время последнего прохода.
    → '' (мост смотрел после срока — тревога без оговорок) | 'zhdem' (смотрел до срока — ждём следующего прохода) | « (…не проверено)» (мост не ходит — сказать честно)."""
    if most_posl is False:
        return ''
    if most_posl is None:
        return ' (мост hod.txt ещё не ходил — не проверено)'
    if now - most_posl > timedelta(minutes=MOST_SVEZH_MIN):
        return f' (мост hod.txt не ходил {minut(now, iso(most_posl))} мин — не проверено)'
    return '' if most_posl >= t_(ts) + timedelta(minutes=POROG['ne_prinyal']) else 'zhdem'


RX_OBESHCHANIE = re.compile(r'[^\n.]*\b(?:пришл(?:ю|ёт|ет)|вышл(?:ю|ет))\b[^\n.]*')


def obeshchanie_v_brife(por, d=None):
    """Z127: что директор ОБЕЩАЛ рабочему в брифе поручения (`brify/<поручение>.md`: «ключ nz пришлёт директор», «(пришлю)») → фраза | None. Бриф не прочитался — None."""
    try:
        with open(os.path.join(ZZ.puti(d)['brify'], f'{por}.md'), encoding='utf-8') as f:
            m = RX_OBESHCHANIE.search(f.read())
        return re.sub(r'\s+', ' ', m[0]).strip(' `*-')[:120] if m else None
    except (OSError, TypeError, ValueError):
        return None


def obnaruzhit(c, zst, ev, ved, now, rezh, vhod=None, bad_zhurnal=(), most_posl=False, vlito_ep=None, d=None):
    """→ [dict(vid, z, por, start_n, start_ts, tekst, okno, sessiya, porog)] — условия, которые сейчас выполняются."""
    out = []
    po_z = po_zadacham(ev)

    def kl_obekta(prefix):
        """Ключ «вид + объект» БЕЗ времени (24.12, Astra-2 шаг 5): пока эпизод открыт, он один; погас и тревога вернулась — следующий номер, новая строка."""
        molchit = iso(now - timedelta(hours=LOZHNAYA_MOLCHAT_CH))
        n_ = c.execute("SELECT count(*) FROM epizody WHERE klyuch LIKE ? AND rezhim=? AND sostoyanie!='otkryt' "
                       "AND (coalesce(kvit_vid, '')!='lozhnaya' OR pogashen_ts<=?)", (prefix + '|%', rezh, molchit)).fetchone()[0]
        return f'{prefix}|{n_}'

    def add(vid, z, por, start_n, start_ts, tekst, okno=None, sessiya=None, porog=None, kl=None):
        out.append(dict(vid=vid, z=z, por=por, start_n=start_n, start_ts=start_ts, tekst=tekst, okno=okno, sessiya=sessiya, porog=porog,
                        kl=kl or f'{vid}|{z or ""}|{por or ""}|{start_n}'))
    for z, zs in sorted(zst['z'].items(), key=lambda x: int(re.search(r'\d+', x[0])[0])):
        s_, sob = zs['status'], po_z.get(z)
        if not s_ or s_ in ZZ.ZAKRYTYE or s_ == 'PAUZA' or not sob:
            continue
        last_any = sob[-1]
        last = next((e for e in reversed(sob) if e['cmd'] in ZZ.STATUS_CMD), last_any)   # возраст — от события, что поставило нынешний статус (привязка TG и ответы его не сбрасывают)
        mn = minut(now, last['ts'])
        nm = (zs['tekst'] or '')[:50]
        por, okno = zs['por'], zs['okno']
        for oid, ob in (zs.get('obesh') or {}).items():                           # Z127: обещание директора, срок вышел, не отмечено — «забыто» (zadacha obeshchal / obeshchanie-sdelano)
            if ob['sdelano'] is None and now >= t_(ob['do_utc']):
                add('obeshchanie', z, None, ob['n'], ob['do_utc'], f'{z}: обещание директора «{ob["tekst"]}» ({ob["kogo"]}) — срок {ob["do_utc"]} вышел {minut(now, ob["do_utc"])} мин назад; '
                    f'сделай и отметь: zadacha obeshchanie-sdelano {z} --obeshchanie {oid} «что сделано»', kl=f'obeshchanie|{z}|{oid}')
        if s_ == 'NOVAYA' and mn >= POROG['novaya']:
            add('novaya', z, None, last['n'], last['ts'], f'{z} «{nm}»: НОВАЯ без решения {mn} мин — в очередь или в окно (zadacha ochered / naznacheno)')
        elif s_ == 'NAZNACHENA' and mn >= POROG['ne_prinyal']:
            prover = most_prover(most_posl, last['ts'], now)
            if prover == 'zhdem':
                continue                                  # мост hod.txt ещё не заглядывал после срока — молчим до его прохода (24.12: «r8 не принял Z101» было ложным, r8 писал в hod.txt)
            obesh = obeshchanie_v_brife(por, d)
            if obesh:                                            # Z127: ПРИНЯЛ без обещанного ключа не записать — это не «бриф не дошёл», а директор не выполнил своё обещание
                add('ne_prinyal', z, por, last['n'], last['ts'], f'{z}: окно {okno} не приняло {por} за {mn} мин — в брифе директор обещал: «{obesh}». Отправь рабочему обещанное (ключ nz поручения) — без него ПРИНЯЛ не записать{prover}', okno)
            else:
                add('ne_prinyal', z, por, last['n'], last['ts'], f'{z}: окно {okno} не приняло {por} за {mn} мин и в hod.txt по {z} пусто{prover} — бриф не дошёл: вставь его в окно заново (текст — zadacha povtor-brifa {z})', okno)
        elif s_ in ('PRINYAL', 'HOD') and mn >= POROG['bez_hoda'] and not okno_dvizhetsya_po_drugoj(c, zst, po_z, okno, z, last['ts']):
            o_ = okno_sostoyanie(c, ved, okno, now) if okno else None
            vid_n = 'zhurnal_molchit' if o_ and o_[0] == 'zanyat' else 'bez_hoda'          # окно по ведомости в ходе, а журнал молчит: «нет хода» — ложь (24.12, 7 из 7); строка «журнал не ведётся»
            sib = c.execute("SELECT klyuch, vid FROM epizody WHERE vid IN ('bez_hoda', 'zhurnal_molchit') AND z=? AND por=? AND start_n=? AND rezhim=? "
                            "ORDER BY (sostoyanie='otkryt') DESC, start_ts DESC LIMIT 1", (z, por, last['n'], rezh)).fetchone()
            kl_n = None
            if sib:                                                                        # один факт — один эпизод (25.12, ❓22): тот же ключ, вид меняется вслед за окном
                kl_n = sib[0].rsplit('|', 1)[0]
                if sib[1] != vid_n and o_ and minut(now, o_[1]) < FLIP_MIN:
                    vid_n = sib[1]                                                         # окно сменило состояние только что — дребезг не плодит строки
            if vid_n == 'zhurnal_molchit':
                add('zhurnal_molchit', z, por, last['n'], last['ts'], f'{z}: окно {okno} работает, а журнал {mn} мин молчит ({por}) — строку «ХОД …» в бриф рабочему', okno, o_[2] if o_ else None, kl=kl_n)
            else:
                add('bez_hoda', z, por, last['n'], last['ts'], f'{z}: нет хода {mn} мин ({okno}, {por})', okno, kl=kl_n)
        elif s_ == 'ZHDU':
            do = t_(zs['do_utc']) if zs['do_utc'] else None                      # ЖДУ без срока (старые записи после ВОЗВРАТа) — не падаем: отсчёт от самого события
            if do is None:
                do = t_(last['ts']) + timedelta(minutes=POROG['bez_hoda'] - POROG['zhdu_posle'])
            if now >= do + timedelta(minutes=POROG['zhdu_posle']) and not okno_dvizhetsya_po_drugoj(c, zst, po_z, okno, z, last['ts']):
                add('bez_hoda', z, por, last['n'], iso(do), f'{z}: ЖДУ «{zs["kogo"]}» истекло {zs["do_utc"]}, хода нет {minut(now, iso(do))} мин ({okno}, {por})', okno)
            if 'директор' in (zs['kogo'] or '').lower() and mn >= POROG['vopros']:
                add('vopros', z, por, last['n'], last['ts'], f'{z}: рабочий ждёт ответа директора {mn} мин («{zs["kogo"]}»)', okno, okno_sessiya(ved, okno))
        elif s_ == 'SDAL' and mn >= POROG['priyomka']:
            add('priyomka', z, por, last['n'], last['ts'], f'{z}: сдано {mn} мин назад ({(zs["sha"] or "")[:12]}), приёмки нет — ЗАКРЫТ или ВОЗВРАТ', okno)
        elif s_ == 'STOP':
            add('stop', z, por, last['n'], last['ts'], f'{z}: СТОП рабочего ({okno}): {last.get("tekst", "")[:120]}', okno)
        elif s_ == 'OCHERED' and zs['prover_do'] and now >= t_(zs['prover_do']):
            add('prover_srok', z, None, last['n'], zs['prover_do'], f'{z}: срок перепроверки {zs["prover_do"]} пришёл (окно освобождено) — смотри, делает ли кто')
        ma = minut(now, last_any['ts'])
        if ma >= POROG['zabyta']:
            add('zabyta', z, por, last_any['n'], last_any['ts'], f'{z}: забыта — {ma // 60} ч без событий')
        if s_ in ('PRINYAL', 'HOD', 'ZHDU') and okno:
            o = okno_sostoyanie(c, ved, okno, now)
            if o and o[0] in PLOHIE_OKNA and minut(now, o[1]) >= POROG['okno_ushlo'] and not (o[0] == 'pusto' and kvit_drugoj(c, okno, z, last['ts'])):
                add('okno_ushlo', z, por, last['n'], o[1], f'{z}: журнал говорит «{ZZ.IMENA[last["cmd"]]}», а окно {okno} {"очищено" if o[0] == "pusto" else "пропало"} {minut(now, o[1])} мин', okno, o[2],
                    kl=kl_obekta(f'okno_ushlo|{z}|{por}|{okno}'))          # без времени в ключе: ушло, вернулось, ушло снова — следующий номер
    ochered = sorted((z for z, zs in zst['z'].items() if zs['status'] in ('NOVAYA', 'OCHERED')), key=lambda z: (zst['z'][z]['mesto'] if zst['z'][z]['mesto'] is not None else 10 ** 6, int(re.search(r'\d+', z)[0])))
    # Z135: и при ПУСТОЙ очереди свободное окно — тревога (razdaj_pusto), а не молчание; «свободно» — okna_zanyatye (ЖДУ с неистёкшим сроком окно держит)
    derzhat = okna_zanyatye(zst, now)
    for v in ved:
        okno = f"{v['mashina']}/{v['okno']}"
        if v_propuske(v['mashina'], v['okno']):
            continue                                                           # Z180-ochered-s49: окно машины из pinok-propusk.txt (кроме ведущих) — ни «раздай», ни «очередь пуста»
        if okno in derzhat or not OKNO_RAB.fullmatch(v['okno'] or '') or v['sostoyanie'] not in ('zhdyot', 'pusto') or v.get('zhdyot_s') or not v.get('sessiya'):
            continue
        if not mashina_svezha(ved, v['mashina'], now, SVEZHO_SNIMOK_MIN) or _fon(c, v, now):
            continue
        o = okno_sostoyanie(c, ved, okno, now)
        if v.get('zadacha') and okno in ((zst['z'].get(v['zadacha']) or {}).get('priemki') or {}):
            continue                                                           # приёмщик: окно принимает результат этой Z (zadacha priemka) — ни «раздай», ни «запиши назначение»
        import rabochie as R_
        zad_ = v.get('zadacha')
        zsz = zst['z'].get(zad_) or {}
        if zad_ and zsz.get('status') in ZZ.ZAKRYTYE:                       # Z76 п.3в: бриф окна — про закрытую/снятую задачу (E712ee 25.12 21:20): «журнал не знает» — ложь, окно свободно → дальше «раздай»
            zad_, zsz = None, {}
        derzhit = zsz.get('okno') if zsz.get('status') in ZZ.OKNO_ZANYATO else None            # окно, за которым Z числится в журнале (если не это)
        uchastnik = bool(zad_ and derzhit and derzhit != okno and R_.rol_okna(c, v['mashina'], v.get('sessiya'), zad_))
        if uchastnik:
            pass                                                              # шапка брифа «приёмка/помощь»: окно участвует в чужой Z — «журнал о назначении не знает» не про него (свободным станет — «раздай»)
        elif zad_ and not ochered:
            continue                                                           # Z135: очередь пуста, а у окна по брифу есть своя задача — оно не свободно (zhurnal_otstal при пустой очереди не заводим, как и раньше)
        elif zad_ and o and minut(now, o[1]) >= POROG['razdaj']:             # у окна по брифу есть задача, а журнал о ней не знает: не «раздай», а «запиши назначение» (24.12, советник п. 7)
            if derzhit and derzhit != okno:
                chto = (f'окно {okno} работает над {zad_} (по брифу), а в журнале {zad_} за окном {derzhit}: переезд — zadacha perenos {zad_} --okno {okno}; '
                        f'приёмка — zadacha priemka {zad_} --okno {okno} --sha <хеш>; помощь/правка — zadacha pomoshch {zad_} --okno {okno}')
            else:
                chto = f'окно {okno} работает над {zad_} (по брифу), а журнал о назначении не знает — запиши: zadacha naznacheno {zad_} --okno {okno} --brief <файл брифа>'
            add('zhurnal_otstal', zad_, None, 0, o[1], chto, okno, o[2], kl=kl_obekta(f'zhurnal_otstal|{okno}|{zad_}'))
            continue
        if o and minut(now, o[1]) >= POROG['razdaj'] and not ochered:
            add('razdaj_pusto', None, None, 0, o[1], f'свободное окно {okno} простаивает {minut(now, o[1])} мин, очередь пуста — возьми следующую из плана (plan-zadach.md / реестр) или погаси окно',
                okno, o[2], kl=kl_obekta(f'razdaj_pusto|{okno}'))
        elif o and minut(now, o[1]) >= POROG['razdaj']:
            add('razdaj', None, None, 0, o[1], f'свободное окно {okno} простаивает {minut(now, o[1])} мин, в очереди {len(ochered)}: первая {ochered[0]} — раздай', okno, o[2], kl=kl_obekta(f'razdaj|{okno}'))
    for v in ved:                                                           # Z127: окно рабочего ждёт ответа директора (диалог/«❓ …») дольше порога — по СНИМКУ окна, не по журналу
        if not v.get('zhdyot_s') or not OKNO_RAB.fullmatch(v['okno'] or '') or not mashina_svezha(ved, v['mashina'], now, SVEZHO_SNIMOK_MIN):
            continue
        mn = minut(now, v['zhdyot_s'])
        okno = f"{v['mashina']}/{v['okno']}"
        zad_ = v.get('zadacha')
        zj = zst['z'].get(zad_) if zad_ else None
        if mn < POROG['vopros'] or (zj and zj['status'] == 'ZHDU' and 'директор' in (zj['kogo'] or '').lower()):
            continue                                                        # меньше порога; или то же ожидание уже ведёт `vopros` по журналу (ЖДУ «директор …») — второй строки не нужно
        add('vopros_okna', None, None, 0, v['zhdyot_s'], f'окно {okno}{f" ({zad_})" if zad_ else ""} ждёт ответа директора {mn} мин — ответь в окне', okno, v.get('sessiya'),
            kl=f'vopros_okna|{okno}|{v["zhdyot_s"]}')                       # одно ожидание — один эпизод; новое ожидание (другое «с») — новый
    pervyj_main = {}                                                        # Z → когда впервые увидели её коммит в main
    for (z, sha), (okno_v, ts_main) in (vlito_ep or {}).items():
        if z not in pervyj_main or t_(ts_main) < t_(pervyj_main[z]):
            pervyj_main[z] = ts_main
    for (z, sha), (okno_v, ts_main) in sorted((vlito_ep or {}).items()):                  # SHA окна влит в main, а задача в журнале «в работе»: сдача/закрытие забыты (24.12: Z121, Z122, «нет хода» сутками)
        zs = zst['z'].get(z)
        if not zs or zs['status'] not in RAB_STATUSY:
            continue
        if hod_posle_vlitiya(po_z.get(z, []), pervyj_main[z]):
            continue                                                        # после влития по задаче есть ХОД/ЖДУ — работа идёт дальше, второй влитый коммит — тоже шаг, не забытая сдача (r7 25.12)
        mn = minut(now, ts_main)
        if mn >= POROG['vlito']:
            add('vlito', z, zs['por'], 0, ts_main, f'{z}: коммит {sha[:9]} окна {okno_v} уже в main {mn} мин, а в журнале {z} «{STATUS_IMYA[zs["status"]]}» — рабочему закрыть: zadacha sdal {z} --sha <полный хеш>, '
                'потом директору zadacha zakryt; работа идёт дальше — строка «ХОД …»', okno_v, kl=f'vlito|{z}|{sha[:10]}')
    for b in bad_zhurnal:
        pref = 'zhurnal|' + hashlib.sha256(re.sub(r'\d+', '#', b['chto']).encode()).hexdigest()[:10]
        n_ = c.execute("SELECT count(*) FROM epizody WHERE vid='zhurnal' AND klyuch LIKE ? AND rezhim=? AND sostoyanie!='otkryt'", (pref + '|%', rezh)).fetchone()[0]       # сколько таких уже погасло
        add('zhurnal', None, None, 0, iso(now), 'журнал задач: ' + b['chto'], porog=0, kl=f'{pref}|{n_}')      # открытое держит свой номер; ушло и вернулось — следующий номер, новая строка
    if vhod:
        for r in vhod['sverka']['ne_razobrano']:
            p = _porog_vhoda(r['vozrast_min'])
            if p:
                add('vhod', None, None, 0, iso(now - timedelta(minutes=r['vozrast_min'])), f'{"правка слова владельца (ред. " + str(r["redakciya"]) + ")" if r.get("redakciya") else "слово владельца"} {r["klyuch"]} без разбора {r["vozrast_min"]} мин — «{r["nachalo"]}»: задача или нет?' + (f' Ключ для привязки и не-задачи — {r["klyuch"]} (не /0: правка — своя редакция)' if r.get("redakciya") else ''),
                    r['klyuch'], None, p, f'vhod|{r["klyuch"]}|neraz')
        for r in vhod['sverka']['rashozhdeniya']:
            add('vhod', None, None, 0, iso(now), f'вход {r["klyuch"]}: {r["chto"]}', r['klyuch'], None, 0, f'vhod|{r["klyuch"]}|{r["vid"]}')
        for r in vhod.get('neprikryto', []):
            add('vhod', None, None, 0, iso(now), f'слово владельца {r["klyuch"]}: решение «{r["adres"]}» в журнале задач есть, а строка владельца открыта — {r["pochemu"]}', r['klyuch'], None, 0, f'vhod|{r["klyuch"]}|neprikryta')
    for m in sorted({v['mashina'] for v in ved if v['sostoyanie'] == 'oplata'}):                 # беда машины, не окна: один эпизод на машину (24.12, три часа молчания common)
        okna = sorted(v['okno'] for v in ved if v['mashina'] == m and v['sostoyanie'] == 'oplata')
        ts = min(v['ts'] for v in ved if v['mashina'] == m)
        otkryt = c.execute("SELECT klyuch FROM epizody WHERE vid='oplata' AND okno=? AND rezhim=? AND sostoyanie='otkryt'", (m, rezh)).fetchone()
        kl = otkryt[0].rsplit('|', 1)[0] if otkryt else f'oplata|{m}|{ts}'          # открытый держит свой ключ; погас и вернулся — новый ключ, новая строка
        add('oplata', None, None, 0, ts, f'❗ {m}: подписка Claude не работает (оплата) — окна {", ".join(okna)} пишут «can\'t use your Claude subscription / payment is past due»; работа машины стоит, проверь оплату', m, None, 0, kl)
    return out


def _porog_vhoda(mn):
    import zhurnal_vhod
    return zhurnal_vhod.porog_vhoda(mn)


def _fon(c, v, now):
    r = c.execute('SELECT fon_ts, fon_konec_ts, ozhid FROM metki WHERE mashina=? AND sessiya=?', (v['mashina'], v['sessiya'])).fetchone()
    if not r or not r[0]:
        return False
    fon_ts, fon_k, ozh = r
    otkr = bool(ozh is not None or not fon_k or fon_ts > fon_k)
    return otkr and (now - t_(fon_ts)).total_seconds() / 60 < FON_MAKS_MIN


# ── погашение: своё условие у каждого вида ────────────────────────────────────────────────────────────────────────────────────────────

def ushlo(ep, c, zst, po_z, ved, now, vhod=None, bad_zhurnal=()):
    """→ причина погашения | None. Состояние неизвестно → None (эпизод открыт)."""
    vid, z, n = ep['vid'], ep['z'], ep['start_n']
    if vid == 'oplata':                                           # эпизод машины (в okno — имя машины): гаснет, когда ни одно её окно по свежему снимку не пишет про оплату
        rows = [v for v in ved if v['mashina'] == ep['okno']]
        if rows and not any(v['sostoyanie'] == 'oplata' for v in rows):
            return 'оплата прошла: окна машины снова работают'
        return None
    if vid in ('razdaj', 'razdaj_pusto') and '/' in (ep['okno'] or '') and v_propuske(*ep['okno'].split('/', 1)):
        return 'машина в списке пропуска (pinok-propusk.txt)'          # Z180-ochered-s49: уже открытые эпизоды про окна пропущенной машины гаснут, не висят и не повторяются
    if vid in ('vhod', 'zhurnal', 'razdaj', 'razdaj_pusto', 'storozh', 'zhurnal_otstal'):
        pass
    elif z:
        zs = zst['z'].get(z)
        if not zs or zs['status'] in ZZ.ZAKRYTYE:
            return 'задача закрыта/отменена'
    sob = po_z.get(z, []) if z else []
    por = ep['por']
    zs_ = zst['z'].get(z) if z else None
    if vid in ('okno_ushlo', 'bez_hoda', 'zhurnal_molchit') and zs_ and ep['okno'] and zs_['okno'] and zs_['okno'] != ep['okno'] and posle(sob, n, ('perenos',)):
        return 'задача перенесена в другое окно (zadacha perenos)'              # переезд окна: тревога про старое окно ложная
    if vid == 'okno_ushlo' and ep['okno'] and z and ep['start_ts'] and kvit_drugoj(c, ep['okno'], z, ep['start_ts']):
        return 'окно получило новое поручение по другой задаче (квитанция ПРИНЯЛ)'
    if vid == 'vlito':
        if not (zs_ and zs_['status'] in RAB_STATUSY):
            return 'в журнале задача уже не «в работе» (сдана/закрыта)'
        if ep['start_ts'] and hod_posle_vlitiya(sob, ep['start_ts']):
            return 'после влития пришло ХОД/ЖДУ — работа идёт дальше'
        return None
    if vid in ('bez_hoda', 'zhurnal_molchit'):                          # смена окна «в ходе»/«не в ходе» эпизод не гасит — меняет его вид (shag), строка одна на поручение
        if posle(sob, n, ('hod', 'zhdu', 'sdal'), por):
            return 'новое ХОД/ЖДУ/СДАЛ'
        if posle(sob, n, ('osvobodil',)):
            return 'ОСВОБОДИЛ'                                          # Z76 (Astra к1 п.9, A13): поручение снято — «нет хода N мин» по нему больше не повторяется
        drugaya = okno_dvizhetsya_po_drugoj(c, zst, po_z, ep['okno'], z, ep['start_ts'])
        if drugaya:                                                     # Z180-n14: окно получило новое поручение/ход по другой Z — старая выдача окна закрыта
            return f'окно получило новое поручение/ход по другой задаче{"" if drugaya is True else " (" + drugaya + ")"}'
        return None
    if vid == 'zhurnal_otstal':
        if any(zs['okno'] == ep['okno'] and zs['status'] in ('NAZNACHENA', 'PRINYAL', 'HOD', 'ZHDU', 'SDAL', 'STOP') for zs in zst['z'].values()):
            return 'назначение записано в журнал'
        if ep['okno'] in ((zst['z'].get(ep['z']) or {}).get('priemki') or {}):
            return 'приёмка записана в журнал'
        o_ = okno_sostoyanie(c, ved, ep['okno'], now) if ep['okno'] else None
        v_ = next((x for x in ved if f"{x['mashina']}/{x['okno']}" == ep['okno']), None)
        return 'окно уже без задачи по брифу' if o_ and (not v_ or not v_.get('zadacha') or o_[0] not in ('zhdyot', 'pusto', 'zanyat')) else None
    if vid == 'vopros':
        return 'ответ директора (zadacha otvet)' if any(e.get('epizod') == eid(ep['klyuch']) for e in posle(sob, n, ('otvet_vstavlen',))) else None
    if vid == 'stop':
        return 'ВОЗВРАТ/ОСВОБОДИЛ/ПАУЗА/ОТМЕНЕНА/ЗАКРЫТ' if posle(sob, n, ('vozvrat', 'osvobodil', 'pauza', 'otmenena', 'zakryt')) else None
    if vid == 'ne_prinyal':
        return 'ПРИНЯЛ' if posle(sob, n, ('prinyal',), por) else ('поручение снято' if posle(sob, n, ('osvobodil',)) else None)
    if vid == 'priyomka':
        return 'ЗАКРЫТ или ВОЗВРАТ' if posle(sob, n, ('zakryt', 'vozvrat')) else None
    if vid == 'novaya':
        return 'ОЧЕРЕДЬ/НАЗНАЧЕНА/ОТМЕНЕНА' if posle(sob, n, ('ochered', 'naznacheno', 'otmenena')) else None
    if vid == 'prover_srok':
        return 'событие директора по старой Z' if posle(sob, n, ZZ.DIREKTOR) else None
    if vid == 'zabyta':
        return 'есть событие' if posle(sob, n) else None
    if vid == 'obeshchanie':                                       # Z127: гаснет выполнением (obeshchanie-sdelano) или концом задачи; срок не продлевается — новое обещание = новая команда
        ob_ = next((o for o in ((zs_ or {}).get('obesh') or {}).values() if o['n'] == n), None)
        if ob_ and ob_['sdelano']:
            return 'обещание выполнено'
        return 'задача закрыта/отменена' if not zs_ or zs_['status'] in ZZ.ZAKRYTYE else None
    if vid == 'okno_ushlo':
        o = okno_sostoyanie(c, ved, ep['okno'], now)
        if posle(sob, n, ('osvobodil',)):
            return 'ОСВОБОДИЛ'
        return 'окно снова в ходе той же сессией' if o and o[0] == 'zanyat' and o[2] and o[2] == ep['sessiya'] else None
    if vid == 'vopros_okna':                                       # окно перестало ждать (ответили/сессия сменилась) или ушло; машина не прочиталась — открыт
        m_, nm_ = razbor_okna(ep['okno'])
        if not mashina_svezha(ved, m_, now, SVEZHO_SNIMOK_MIN):
            return None
        v_ = next((x for x in ved if x['mashina'] == m_ and x['okno'] == nm_), None)
        if v_ is None:
            return 'окно ушло'
        if v_.get('zhdyot_s') != ep['start_ts']:
            return 'окно больше не ждёт ответа (директор ответил)'
        return None
    if vid == 'razdaj':
        ochered = [zz for zz, zs in zst['z'].items() if zs['status'] in ('NOVAYA', 'OCHERED')]
        if not ochered:
            return 'очередь пуста'
        for zz, zs in zst['z'].items():
            if zs['okno'] == ep['okno'] and zs['status'] in ('PRINYAL', 'HOD', 'ZHDU', 'SDAL'):
                return 'окно получило НАЗНАЧЕНА+ПРИНЯЛ'
        o_ = okno_sostoyanie(c, ved, ep['okno'], now)                # Z127: окно уже в ходе или его больше нет (рабочих перевели на другую машину) — «раздай» про него не висит вечно
        if o_ and o_[0] in ('zanyat', 'propalo'):
            return 'окно уже в ходе' if o_[0] == 'zanyat' else 'окна больше нет'
        return None
    if vid == 'razdaj_pusto':                                       # Z135: окно простаивает, очередь пуста — гаснет, когда дело нашлось (задача окну, ЖДУ с неистёкшим сроком, окно в ходе/ушло) или очередь перестала быть пустой (дальше — «раздай»)
        if any(zs['status'] in ('NOVAYA', 'OCHERED') for zs in zst['z'].values()):
            return 'в очереди появилась задача (дальше — «раздай»)'
        if ep['okno'] in okna_zanyatye(zst, now):
            return 'окно получило задачу'
        o_ = okno_sostoyanie(c, ved, ep['okno'], now)
        if o_ and o_[0] in ('zanyat', 'propalo'):
            return 'окно уже в ходе' if o_[0] == 'zanyat' else 'окна больше нет'
        return None
    if vid == 'vhod':
        if vhod is None or ep['okno'].split('/')[0] in vhod['nedostupno']:
            return None
        gde = {r['klyuch']: 'ne_razobrano' for r in vhod['sverka']['ne_razobrano']}
        gde.update({r['klyuch'] + '|' + r['vid']: 'rashozhdenie' for r in vhod['sverka']['rashozhdeniya']})
        gde.update({r['klyuch'] + '|neprikryta': 'neprikryto' for r in vhod.get('neprikryto', [])})
        zhivo = ep['okno'] in gde if ep['klyuch'].split('|')[2] == 'neraz' else any(k.startswith(ep['okno'] + '|') and k.endswith(ep['klyuch'].split('|')[2]) for k in gde)
        return None if zhivo else 'строка закрыта, TG есть в журнале'
    if vid == 'zhurnal':
        chto = ep['tekst'][len('журнал задач: '):]
        return None if any(b['chto'] == chto for b in bad_zhurnal) else 'нарушение больше не видно'
    return None


# ── квитанции ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def kvit(c, ep_id, vid, arg, now, proverit_ushlo=None):
    """→ (ok, текст). proverit_ushlo(ep) → причина | None — свежая проверка для `zakryt`."""
    ep = next((e for e in stroki_ep(c, "WHERE sostoyanie='otkryt'") if eid(e['klyuch']) == ep_id), None)
    if not ep:
        return False, f'эпизода {ep_id} среди открытых нет'
    k = ep['klyuch']
    if vid == 'dal':
        if not arg or not re.fullmatch(r'Z\d+[а-я]?-n\d+', arg):
            return False, 'dal <поручение>: поручение вида Z107-n2'
        c.execute('UPDATE epizody SET kvit_vid=?, kvit_ts=?, kvit_por=? WHERE klyuch=?', ('dal', iso(now), arg, k))
        return True, f'{ep_id}: выдача {arg} принята к сведению; ПРИНЯЛ должен прийти за {KVIT_DAL_MIN} мин'
    if vid == 'zhdat':
        try:
            do = ZZ.razobrat_utc(arg, 'zhdat')
        except ZZ.Otkaz as e:
            return False, str(e)
        if ep['otlozhenij'] >= KVIT_ZHDAT_MAKS:
            c.execute('UPDATE epizody SET utro=1 WHERE klyuch=?', (k,))
            return False, f'{ep_id}: третий перенос запрещён — остаются dal, ОСВОБОДИЛ или ПАУЗА ВЛАДЕЛЬЦА (строка ушла в утреннюю сводку)'
        if not now < do <= now + timedelta(hours=KVIT_ZHDAT_CH):
            return False, f'срок переноса — позже сейчас и не дальше {KVIT_ZHDAT_CH} ч'
        c.execute('UPDATE epizody SET otlozhen_do=?, otlozhenij=otlozhenij+1, kvit_vid=?, kvit_ts=? WHERE klyuch=?', (arg, 'zhdat', iso(now), k))
        return True, f'{ep_id}: молчим до {arg} (перенос {ep["otlozhenij"] + 1} из {KVIT_ZHDAT_MAKS}); возраст эпизода прежний'
    if vid == 'zakryt':
        p = (proverit_ushlo or (lambda e: None))(ep)
        if not p:
            return False, f'{ep_id}: причина не ушла — закрыть нельзя (код видит её)'
        c.execute("UPDATE epizody SET sostoyanie='pogashen', pogashen_ts=?, pogashen_pochemu=? WHERE klyuch=?", (iso(now), 'квитанция zakryt: ' + p, k))
        return True, f'{ep_id}: закрыт ({p})'
    if vid == 'lozhnaya':
        pochemu = (arg or '').strip()
        if len(pochemu) < 10:
            return False, 'lozhnaya <почему>: причина не короче 10 знаков (что было не так: окно работало / срок не наступил / …)'
        c.execute("UPDATE epizody SET sostoyanie='pogashen', pogashen_ts=?, pogashen_pochemu=?, kvit_vid='lozhnaya', kvit_ts=? WHERE klyuch=?", (iso(now), 'ложная: ' + pochemu[:200], iso(now), k))
        return True, f'{ep_id}: закрыт как ложная тревога ({pochemu[:80]}); та же тревога молчит {LOZHNAYA_MOLCHAT_CH} ч'
    return False, 'квитанция: dal | zhdat | zakryt | lozhnaya <почему>'


# ── шаг ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

# Команда квитанции — путь от корня проекта (в PATH команды zadacha нет); ключ директора — файл на pakardev (24.12: «zadacha kvit» из пинка не запускалась)
KVIT_PODSKAZKA = 'python3 tools/direktor/bin/zadacha kvit <E…> dal <поручение>|zhdat <UTC>|zakryt|lozhnaya <почему> --dt @~/.local/state/remlab/direktor.klyuch'


NZ_PODSKAZKA = ('не задача: ~/remlab-logs/ne-zadacha.sh <N,N…> «причина от 10 знаков» (вручную: python3 tools/direktor/bin/zadacha ne-zadacha --id nz-<N> --tg <машина>/<бот>/<N>/0 --dt @~/.local/state/remlab/direktor.klyuch «причина»); '
                'задача: ~/remlab-logs/privyazat.sh <Z> <N,N…> — версию берёт сама (вручную: … zadacha privyazat <Z> --id pv-<Z>-<N> --tg <машина>/<бот>/<N>/0 --ver <ver из: … zadacha sostoyanie <Z>> --dt @…klyuch)')    # ревизия в ключе — 0 (сверка её не смотрит)


def voskl(ep, now):
    """Простой без хода дошёл до VOSKLIC_MIN — строка идёт с ❗ (и в одиночной строке, и в группе «тип × N»)."""
    return ep['vid'] == 'bez_hoda' and minut(now, ep['start_ts']) >= VOSKLIC_MIN


def stroka_ep(ep, now):
    pre = '❗ ' if voskl(ep, now) else ''
    return f'[{eid(ep["klyuch"])}] {pre}{ep["tekst"]}'


def narusheniya_zhurnala(d, ev, plohoj):
    """Живые нарушения журнала (свежая проверка): [dict(n, chto)] — для обнаружения, погашения и для квитанции zakryt (закрыть можно только ушедшее)."""
    bad = ZZ.proverit(d) if ev or plohoj else []
    return [b for b in bad] + ([dict(n=0, chto=f'журнал повреждён: {plohoj}')] if plohoj and not any('повреждён' in b['chto'] for b in bad) else [])


MAX_GRUPP = 10          # в одной строке директору — не больше стольких групп «тип × кол-во»
V_GRUPPE = 4            # номеров эпизодов в группе; остальные — «и ещё N»
POLNYH = 3              # эпизодов одного типа до этого числа идут полными строками, больше — «тип × N»


def stroki_gruppy(eps, now):
    """Эпизоды → части строки директору: по типу (`vid`), крупные группы первыми; один эпизод — его полная строка, несколько — «тип × N: E…, E…»; групп не больше MAX_GRUPP."""
    po = {}
    for e in eps:
        po.setdefault(e['vid'], []).append(e)
    gr = sorted(po.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    out, skryto = [], 0
    for vid, es in gr:
        if len(es) <= POLNYH:                                             # немного — полными строками (как раньше); уже показанный, у которого порог ВЫРОС, — «E… порог 5→15 мин»
            chasti = [f'[{eid(e["klyuch"])}] порог {e["porog_otpr"]}→{e["porog"]} мин' if e['otpravok'] and e['porog_otpr'] and (e['porog'] or 0) > e['porog_otpr'] else stroka_ep(e, now) for e in es]
        else:                                                             # много одного типа — «тип × N» с номерами первых; ❗ (55 мин простоя) не теряется: такие номера первыми и с ❗
            es = sorted(es, key=lambda e: not voskl(e, now))
            chasti = [f'{vid} × {len(es)}: ' + ', '.join(('❗' if voskl(e, now) else '') + f'[{eid(e["klyuch"])}]' for e in es[:V_GRUPPE]) + (f' и ещё {len(es) - V_GRUPPE}' if len(es) > V_GRUPPE else '')]
        if len(out) + len(chasti) <= MAX_GRUPP:
            out += chasti
        else:
            skryto += len(es)
    if skryto:
        out.append(f'ещё {skryto} (все — zadacha epizody)')
    return out


PEREPRO_VIDY = ('razdaj', 'razdaj_pusto', 'bez_hoda', 'zhurnal_molchit', 'zhurnal_otstal')          # тревоги про окно, которые ложны, если окно уже в ходе


def hod_zrelyj(ev, now, d=None):
    """Созрел ли вид «нет хода»: (1) в журнале есть записи ХОД суточной давности — самый ранний старше BEZ_HODA_ZRELOST_CH часов; (2) если задан каталог журнала `d` —
    ещё и сам мост hod.txt отработал сутки подряд без перерыва больше 3 ч (Astra, п.4: одной старой записи ХОД мало — мост мог стоять). Нет — «нет хода» остаётся в тени."""
    ts = [e.get('zapisano') or e['ts'] for e in ev if e.get('cmd') == 'hod' and e.get('ts')]       # время ЗАПИСИ события: мост пишет ХОД со временем строки hod.txt (вчерашняя строка ≠ сутки записей)
    if not (bool(ts) and t_(min(ts)) <= now - timedelta(hours=BEZ_HODA_ZRELOST_CH)):
        return False
    if d is None:
        return True
    import most_hod
    return most_hod.nablyudenie_sutki(d or ZZ.DIR, now)


def perepro_zhivoj(eps, ved, run=subprocess.run):
    """Свежий экран окна ПЕРЕД отправкой (24.12, Astra-2 шаг 5: база и снимок бывают старше нескольких минут): окно уже в ходе — тревогу про него не шлём сейчас.
    → {klyuch: причина} только для снятых; экран не прочитался — не снимаем (состояние неизвестно ≠ в ходе). Только чтение."""
    import puls
    import rabochie_uzel as U
    snyat = {}
    for e in eps:
        if e['vid'] == 'oplata' and e['okno']:                                    # беда машины: перед сообщением владельцу окна машины с «оплатой» читаются ещё раз (Astra, п.4)
            kto = [x for x in ved if x['mashina'] == e['okno'] and x['sostoyanie'] == 'oplata' and x['panel'] and x['panel'] != '*']
            ekrany = [puls.ekran_paneli(e['okno'], x['panel'], run=run) for x in kto]
            if any(t and U.est_oplata(t) for t in ekrany):
                continue                                                          # подтверждено свежим экраном — отправка идёт
            snyat[e['klyuch']] = ('свежий экран: оплата прошла' if ekrany and all(t is not None for t in ekrany) else 'свежий экран не прочитан — оплата не подтверждена')
            continue
        if e['vid'] not in PEREPRO_VIDY or not e['okno']:
            continue
        m, nm = razbor_okna(e['okno'])
        v = next((x for x in ved if x['mashina'] == m and x['okno'] == nm), None)
        if not v or not v['panel'] or v['panel'] == '*':
            continue
        t = puls.ekran_paneli(m, v['panel'], run=run)
        f = U.priznaki_teksta(t) if t else None
        if f and f['esc']:
            snyat[e['klyuch']] = 'свежий экран: окно в ходе'
    return snyat


def shag(c, d, ved, now, rezh, otpravit=None, vhod=None, ten_log=None, vstavit=None, vladelcu=None, perepro=None, v_teni=(), vladelcu_vkl=False, most_posl=False, vlito=None):
    """Один проход. c — открытая база рабочих (транзакцию ведёт вызывающий). → dict(novyh, ushlo, otpravleno, nedostavleno, strok_directoru, sluzhebnoe)."""
    zagruzit(c)
    ev, plohoj = ZZ.chitat(d)
    zst = ZZ.svernut(ev)
    po_z = po_zadacham(ev)
    bad_zhurnal = narusheniya_zhurnala(d, ev, plohoj)
    nov, uhod = [], []
    vlito_ep = vlito_otmetki(c, zst, vlito, now)
    for ob in obnaruzhit(c, zst, ev, ved, now, rezh, vhod, bad_zhurnal, most_posl, vlito_ep, d):
        k = f"{ob['kl']}|{rezh}"
        if not c.execute('SELECT 1 FROM epizody WHERE klyuch=?', (k,)).fetchone():
            c.execute('INSERT INTO epizody(klyuch, vid, z, por, start_n, start_ts, rezhim, tekst, okno, sessiya, porog) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                      (k, ob['vid'], ob['z'], ob['por'], ob['start_n'], ob['start_ts'], rezh, ob['tekst'], ob['okno'], ob['sessiya'], ob['porog']))
            nov.append(k)
        else:                                                     # тот же эпизод: текст обновляем (растёт «мин»), порог ввода — отдельно
            staryj, st_ts = c.execute('SELECT tekst, start_ts FROM epizody WHERE klyuch=?', (k,)).fetchone()
            if st_ts != ob['start_ts'] and ob['vid'] in ('razdaj', 'razdaj_pusto', 'okno_ushlo', 'zhurnal_otstal'):              # то же окно, но начало состояния другое: раньше был бы НОВЫЙ эпизод и новая строка — счётчик «склеено» за сутки (страховка: сверить с прежним счётом)
                sobytie = f'skleeno_sob|{k}|{ob["start_ts"]}'                  # считаем СОБЫТИЯ, а не проходы: одно и то же склеенное начало на каждом проходе (раз в 2 мин) — одно событие
                if c.execute('INSERT OR IGNORE INTO kursor VALUES(?,1)', (sobytie,)).rowcount:
                    c.execute('INSERT INTO kursor VALUES(?,1) ON CONFLICT(imya) DO UPDATE SET poz=poz+1', ('skleeno_' + iso(now)[:10],))
            suffix = ' · квитанция без выдачи' if staryj.endswith(' · квитанция без выдачи') else ''
            c.execute("UPDATE epizody SET tekst=?, porog=coalesce(?, porog) WHERE klyuch=? AND sostoyanie='otkryt'", (ob['tekst'] + suffix, ob['porog'], k))
            if ob['vid'] in ('bez_hoda', 'zhurnal_molchit'):                                   # окно сменило состояние: тот же эпизод меняет вид; «встало без ХОДа» — строка владельцу заново (одна на смену)
                staryj_vid = c.execute("SELECT vid FROM epizody WHERE klyuch=? AND sostoyanie='otkryt'", (k,)).fetchone()
                if staryj_vid and staryj_vid[0] != ob['vid']:
                    c.execute("UPDATE epizody SET vid=?, okno=? WHERE klyuch=?", (ob['vid'], ob['okno'], k))
                    if ob['vid'] == 'bez_hoda':
                        c.execute("UPDATE epizody SET otpravok=0, nedostavleno=0, posl_otpravka=NULL, posl_popytka=NULL WHERE klyuch=?", (k,))
            c.execute("UPDATE epizody SET sostoyanie='otkryt', pogashen_ts=NULL, pogashen_pochemu=NULL, otpravok=0, nedostavleno=0, posl_otpravka=NULL, posl_popytka=NULL, tekst=? "
                      "WHERE klyuch=? AND sostoyanie='pogashen' AND pogashen_pochemu LIKE 'окно в ходе%'", (ob['tekst'], k))          # окно снова не в ходе, а ХОДа нет — тревога возвращается (одна новая строка)
    for ep in stroki_ep(c, "WHERE sostoyanie='otkryt' AND rezhim=?", (rezh,)):
        if ep['kvit_vid'] == 'dal':                                 # квитанция «выдал»: ждём ПРИНЯЛ того поручения
            sob = po_z.get(ep['kvit_por'].split('-n')[0], [])                  # поручение называет свою Z (у «раздай» своей Z у эпизода нет)
            if any(e['cmd'] == 'prinyal' and e['_por'] == ep['kvit_por'] and e['ts'] >= ep['start_ts'] for e in sob):
                c.execute("UPDATE epizody SET sostoyanie='pogashen', pogashen_ts=?, pogashen_pochemu=? WHERE klyuch=?", (iso(now), f'квитанция dal: ПРИНЯЛ {ep["kvit_por"]}', ep['klyuch']))
                uhod.append(ep['klyuch'])
                continue
            if (now - t_(ep['kvit_ts'])).total_seconds() >= KVIT_DAL_MIN * 60:
                c.execute("UPDATE epizody SET kvit_vid=NULL, kvit_ts=NULL, kvit_por=NULL, tekst=?, otpravok=0, nedostavleno=0, posl_otpravka=NULL, posl_popytka=NULL WHERE klyuch=?",
                          (ep['tekst'] + ' · квитанция без выдачи', ep['klyuch']))
        p = ushlo(ep, c, zst, po_z, ved, now, vhod, bad_zhurnal)
        if p:
            c.execute("UPDATE epizody SET sostoyanie='pogashen', pogashen_ts=?, pogashen_pochemu=? WHERE klyuch=?", (iso(now), p, ep['klyuch']))
            uhod.append(ep['klyuch'])
    if rezh == 'vkl':                                               # Z127: эпизоды тени (ten) после включения боевого режима никто не пересчитывает — 38 штук висели с 24.12, как открытые (старше суток: тень рядом с боевым идёт минуты, не сутки)
        for (k_,) in c.execute("SELECT klyuch FROM epizody WHERE sostoyanie='otkryt' AND rezhim='ten' AND start_ts<?", (iso(now - timedelta(hours=TEN_STARYJ_CH)),)).fetchall():
            c.execute("UPDATE epizody SET sostoyanie='pogashen', pogashen_ts=?, pogashen_pochemu='тень закончилась: идёт боевой режим vkl' WHERE klyuch=?", (iso(now), k_))
    for ep in stroki_ep(c, "WHERE sostoyanie='otkryt' AND rezhim=? AND utro=0", (rezh,)):
        if minut(now, ep['start_ts']) >= BEZ_KVITANCII_MIN and not ep['kvit_vid']:
            c.execute('UPDATE epizody SET utro=1 WHERE klyuch=?', (ep['klyuch'],))
    otkr = stroki_ep(c, "WHERE sostoyanie='otkryt' AND rezhim=? ORDER BY start_ts, klyuch", (rezh,))
    k_otpravke = []
    for ep in otkr:
        if ep['kvit_vid'] == 'dal':
            continue
        if ep['otlozhen_do'] and now < t_(ep['otlozhen_do']):
            continue
        if ep['nedostavleno']:
            ok = (now - t_(ep['posl_popytka'])).total_seconds() >= POVTOR_NEDOSTAVLENO_MIN * 60
        elif not ep['otpravok']:
            ok = True
        else:                                                                # уже показанное не повторяем, пока не сменилось (24.12, приёмка vkl: один и тот же список каждые 4 мин):
            ok = bool(ep['porog']) and ep['porog'] > (ep['porog_otpr'] or 0)     # вырос порог (5→15 мин) — одной строкой; иначе молчим (60 мин без квитанции — в утреннюю сводку)
            sent = t_(ep['posl_otpravka']) if ep['posl_otpravka'] else None
            if sent and ep['kvit_vid'] == 'zhdat' and ep['otlozhen_do'] and now >= t_(ep['otlozhen_do']) and sent < t_(ep['otlozhen_do']):
                ok = True                                                    # срок «жду» вышел — один раз сказать снова
            if sent and ep['vid'] == 'bez_hoda' and minut(now, ep['start_ts']) >= VOSKLIC_MIN and sent < t_(ep['start_ts']) + timedelta(minutes=VOSKLIC_MIN):
                ok = True                                                    # с 55 мин простоя — один раз с восклицанием
        if ok:
            k_otpravke.append(ep)
    otlozheno = {}
    if perepro and k_otpravke:                                                    # перепроверка свежим экраном: окно уже работает — не шлём сейчас (эпизод остаётся открытым, решит следующий проход)
        otlozheno = perepro(k_otpravke) or {}
        k_otpravke = [e for e in k_otpravke if e['klyuch'] not in otlozheno]
    teni = [e for e in k_otpravke if e['vid'] in v_teni]                       # виды «в тени»: считаются и пишутся в теневой журнал, директору не идут (эпизод открыт — уйдёт, как только вид созреет)
    if teni:
        k_otpravke = [e for e in k_otpravke if e['vid'] not in v_teni]
        if ten_log:
            with open(ten_log, 'a', encoding='utf-8') as f:
                f.write(json.dumps(dict(ts=iso(now), v_teni=[eid(e['klyuch']) for e in teni], tekst='; '.join(e['tekst'] for e in teni)[:600]), ensure_ascii=False) + '\n')
    # «оплата» — владельцу ботом машины, мимо директора: ВНЕ ПЛАНА Astra-2, поэтому отправка владельцу выключена по умолчанию (пункт budilnik_vladelcu; включает только слово директора/владельца).
    # Выключена в vkl — эпизод идёт обычной строкой директору, как любой другой; в ten — по-прежнему пишется только в теневой журнал.
    k_oplata = [e for e in k_otpravke if e['vid'] == 'oplata'] if (vladelcu_vkl or rezh == 'ten') else []
    k_otpravke = [e for e in k_otpravke if e['vid'] != 'oplata' or not (vladelcu_vkl or rezh == 'ten')]
    otchet = dict(novyh=len(nov), ushlo=len(uhod), otkryto=len(otkr), k_otpravke=len(k_otpravke), otpravleno=0, nedostavleno=0, stroka=None, oplata=0, snyato=len(otlozheno), v_teni=len(teni))
    for ep in k_oplata:
        if rezh == 'ten':
            if ten_log:
                with open(ten_log, 'a', encoding='utf-8') as f:
                    f.write(json.dumps(dict(ts=iso(now), vladelcu=ep['okno'], epizody=[eid(ep['klyuch'])], tekst=ep['tekst']), ensure_ascii=False) + '\n')
            prichina = ''
        else:
            prichina = (vladelcu or (lambda m, t: 'нет функции отправки владельцу'))(ep['okno'], ep['tekst'])
        if prichina:
            c.execute('UPDATE epizody SET nedostavleno=1, posl_popytka=? WHERE klyuch=?', (iso(now), ep['klyuch']))
            otchet['prichina_oplata'] = prichina
        else:
            c.execute('UPDATE epizody SET nedostavleno=0, posl_otpravka=?, posl_popytka=?, otpravok=otpravok+1, porog_otpr=? WHERE klyuch=?', (iso(now), iso(now), ep['porog'], ep['klyuch']))
            otchet['oplata'] += 1
    if k_otpravke:
        # В строке — только то, что пора сказать (k_otpravke: новое и повторы в срок; отложенное квитанцией молчит до срока), по типам «тип × кол-во», не больше MAX_GRUPP групп
        # (24.12, первый пинок при vkl: «открыто 579» одной строкой со всей историей; весь список — `zadacha epizody`)
        novyh = sum(1 for e in k_otpravke if not e['otpravok'] or e['nedostavleno'])
        msg = ('[будильник журнала → директор] ' + now.strftime('%H:%M') + f' UTC · новых {novyh}' + (f', повторов {len(k_otpravke) - novyh}' if len(k_otpravke) > novyh else '')
               + f', открыто всего {len(otkr)}: ' + ' | '.join(stroki_gruppy(k_otpravke, now)))
        msg += ' · квитанция: ' + KVIT_PODSKAZKA.replace('<E…>', eid(k_otpravke[0]['klyuch']))          # готовая команда с настоящим номером первого эпизода пинка
        if any(e['vid'] == 'vhod' for e in k_otpravke):
            msg += ' · слово владельца — ' + NZ_PODSKAZKA
        otchet['stroka'] = msg
        if rezh == 'ten':
            if ten_log:
                with open(ten_log, 'a', encoding='utf-8') as f:
                    f.write(json.dumps(dict(ts=iso(now), strok=1, epizody=[eid(e['klyuch']) for e in k_otpravke], tekst=msg), ensure_ascii=False) + '\n')
            prichina = ''
        else:
            prichina = (otpravit or (lambda m: 'нет функции отправки'))(msg)
        for ep in k_otpravke:
            if prichina:
                c.execute('UPDATE epizody SET nedostavleno=1, posl_popytka=? WHERE klyuch=?', (iso(now), ep['klyuch']))
            else:
                c.execute('UPDATE epizody SET nedostavleno=0, posl_otpravka=?, posl_popytka=?, otpravok=otpravok+1, porog_otpr=? WHERE klyuch=?', (iso(now), iso(now), ep['porog'], ep['klyuch']))
        otchet['otpravleno' if not prichina else 'nedostavleno'] = len(k_otpravke)
        otchet['prichina'] = prichina
    return otchet


def dolya_lozhnyh(c, now, rezh=None, chasov=24):
    """Доля ложных тревог за сутки (директор отметил `kvit … lozhnaya`): среди эпизодов, которые хоть раз ушли директору (отправок > 0) и начались за `chasov` часов.
    → dict(vsego, lozhnyh, proc | None, po_vidam {вид: (всего, ложных)})."""
    rezh = rezh or rezhim()
    ot = iso(now - timedelta(hours=chasov))
    try:
        rows = c.execute("SELECT vid, kvit_vid FROM epizody WHERE rezhim=? AND otpravok>0 AND start_ts>=?", (rezh, ot)).fetchall()
    except Exception as e:
        if not oshibka_sqlite(e):
            raise
        rows = []
    po = {}
    for vid, kv in rows:
        a = po.setdefault(vid, [0, 0])
        a[0] += 1
        a[1] += kv == 'lozhnaya'
    vsego = len(rows)
    lozh = sum(a[1] for a in po.values())
    return dict(vsego=vsego, lozhnyh=lozh, proc=round(100 * lozh / vsego) if vsego else None, po_vidam={k: tuple(v) for k, v in po.items()})


def stroka_lozhnyh(c, now, rezh=None):
    """Строка для утренней сводки директору. Эпизодов за сутки не было — пустая строка (нечего считать)."""
    d = dolya_lozhnyh(c, now, rezh)
    if not d['vsego']:
        return ''
    vidy = ', '.join(f'{v} {a[1]}/{a[0]}' for v, a in sorted(d['po_vidam'].items(), key=lambda kv: -kv[1][1]) if a[1])
    return f'ложных тревог за сутки: {d["proc"]} % ({d["lozhnyh"]} из {d["vsego"]})' + (f' · {vidy}' if vidy else '') + ('' if d['lozhnyh'] else ' — никто не отметил (`zadacha kvit <E…> lozhnaya <почему>`)')


def utro_stroki(c, rezh=None):
    """Для утренней сводки (директору): эпизоды без квитанции 60 мин и «третий перенос» (utro=1, ещё открытые) ТОЛЬКО текущего режима:
    после vkl теневые эпизоды ten в сводку не идут, в ten — идут с пометкой «тень». off и нет таблицы — пусто."""
    rezh = rezh or rezhim()
    try:
        ep = stroki_ep(c, "WHERE sostoyanie='otkryt' AND utro=1 AND rezhim=? ORDER BY start_ts", (rezh,))
    except Exception as e:
        if not oshibka_sqlite(e):
            raise
        return []
    return [('тень: ' if rezh == 'ten' else '') + f'{e["tekst"]} (с {e["start_ts"][11:16]} UTC, без квитанции)' for e in ep]


# ── миграция сторожа ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────

# Строки сторожа, у которых уже есть СВОЙ эпизод или которые не будят (24.12, советник п. 3): «простаивает/ждёт директора/владелец ждёт … — порог N мин» (razdaj, vopros, vhod),
# «справка: …» и «N ч без удавшегося коммита» (место — сводка). Остальное (не видно, машина не видна, лимит, диалог, бриф без Z…) — состояние: один эпизод, пока оно держится.
RX_STOROZH_SVOJ = re.compile(r' — порог \d+ мин|^справка:|ч без удавшегося коммита')
RX_STOROZH_VREMYA = re.compile(r'\b\d{1,2}:\d{2}\b|\d+(?= (?:мин|ч)\b)')


def storozh_svoj(s):
    return bool(RX_STOROZH_SVOJ.search(s))


def storozh_lichnost(s):
    """Строка сторожа → ключ состояния без времени (часы:минуты и «N мин/ч» выброшены): та же тревога в другой час — то же состояние."""
    return hashlib.sha256(RX_STOROZH_VREMYA.sub('', s).encode('utf-8')).hexdigest()[:12]


def perenos_storozha(c, zhurnal, now, rezh):
    """Строки, что таймер записал в storozh.jsonl (старше суток не берём), → эпизоды `storozh`; свой курсор файла у каждого режима (kursor 'storozh_ep_<режим>', первый раз — курсор обхода 'storozh'). Эпизод гаснет квитанцией/сроком 60 мин
    (событие, не состояние: снова «ждёт 5 мин» через час — новая строка таймера, новый эпизод). → число новых."""
    if not os.path.isfile(zhurnal):
        return 0
    zagruzit(c)
    imya = f'storozh_ep_{rezh}'                                                           # свой курсор у каждого режима: тень не съедает строки будущего боевого
    svoj = c.execute('SELECT poz FROM kursor WHERE imya=?', (imya,)).fetchone()
    poz = svoj[0] if svoj else (c.execute("SELECT poz FROM kursor WHERE imya='storozh'").fetchone() or (0,))[0]     # первый раз — с курсора обхода: что директор уже получил, не повторяем
    if poz > os.path.getsize(zhurnal):
        poz = 0
    with open(zhurnal, 'rb') as f:
        f.seek(poz)
        data = f.read()
    konec = data.rfind(b'\n')
    if konec < 0:
        return 0
    n, gran = 0, now - timedelta(hours=24)
    for ln in data[:konec + 1].split(b'\n'):
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(e, dict) or t_(e.get('ts') or '1970-01-01T00:00:00Z') < gran:
            continue
        for s in e.get('stroki') or []:
            if storozh_svoj(s):
                continue                                                                     # у этой строки свой эпизод (или она в сводку, а не в пинок)
            lich = storozh_lichnost(s)
            c.execute('INSERT OR REPLACE INTO kursor VALUES(?, ?)', (f'storozh_zhiv|{lich}|{rezh}', int(t_(e['ts']).timestamp())))       # состояние снова видно сторожу
            if c.execute("SELECT 1 FROM epizody WHERE vid='storozh' AND rezhim=? AND sostoyanie='otkryt' AND klyuch LIKE ?", (rezh, f'storozh|{lich}|%')).fetchone():
                continue                                                                     # то же состояние уже открыто — повтор не новый эпизод
            k = f'storozh|{lich}|{e["ts"]}|0|{rezh}'
            if not c.execute('SELECT 1 FROM epizody WHERE klyuch=?', (k,)).fetchone():
                c.execute('INSERT INTO epizody(klyuch, vid, z, por, start_n, start_ts, rezhim, tekst) VALUES(?,?,?,?,?,?,?,?)', (k, 'storozh', None, None, 0, e['ts'], rezh, f'{s} · сторож {str(e["ts"])[11:16]}'))
                n += 1
    c.execute('INSERT OR REPLACE INTO kursor VALUES(?, ?)', (imya, poz + konec + 1))
    if rezh == 'vkl':                                                                     # обход при vkl сторожа не отдаёт; курсор обхода идёт следом — откат режима не повторит строки за сутки
        old = (c.execute("SELECT poz FROM kursor WHERE imya='storozh'").fetchone() or (0,))[0]
        c.execute("INSERT OR REPLACE INTO kursor VALUES('storozh', ?)", (max(old, poz + konec + 1),))
    return n


def pogasit_storozh(c, now):
    """Состояние сторожа живо, пока строка о нём повторяется: не повторялась STOROZH_ZHIV_MIN минут (kursor 'storozh_zhiv|…', иначе — старт эпизода) — гасим."""
    for kl, st in c.execute("SELECT klyuch, start_ts FROM epizody WHERE vid='storozh' AND sostoyanie='otkryt'").fetchall():
        ch = kl.split('|')
        r = c.execute('SELECT poz FROM kursor WHERE imya=?', (f'storozh_zhiv|{ch[1]}|{ch[-1]}',)).fetchone() if len(ch) >= 3 else None
        videl = max(int(t_(st).timestamp()), r[0] if r else 0)
        if now.timestamp() - videl >= STOROZH_ZHIV_MIN * 60:
            c.execute("UPDATE epizody SET sostoyanie='pogashen', pogashen_ts=?, pogashen_pochemu='событие сторожа: состояние не повторяется' WHERE klyuch=? AND sostoyanie='otkryt'", (iso(now), kl))


# ── вставка ответа в окно ──────────────────────────────────────────────────────────────────────────────────────────────────────────────

def vstavit_v_panel(mashina, panel, tekst, run=subprocess.run):
    """Строка в панель tmux окна рабочего — тем же путём, что пульс директору (puls.skript по ID панели): не в окно выбора. → '' | причина."""
    import puls
    try:
        r = run(puls.komanda(mashina, puls.skript(panel, 'otvet', shapka='', po_id=True)), input=tekst, capture_output=True, encoding='utf-8', errors='replace', timeout=90)
    except (KeyError, OSError, subprocess.SubprocessError) as e:
        return f'{type(e).__name__}: {e}'[:200]
    return '' if r.returncode == 0 else puls.KODY.get(r.returncode, f'код {r.returncode} {(r.stderr or "").strip()[-120:]}')


def proverit_v_panel(mashina, panel, tekst, run=subprocess.run):
    """Виден ли текст ответа на экране окна (повтор после обрыва: не вставить дважды). → True | False | None (экран не прочитан)."""
    import puls
    ekran = puls.ekran_paneli(mashina, panel, run=run)
    return None if ekran is None else tekst_na_ekrane(tekst, ekran)


def tekst_na_ekrane(tekst, ekran):
    """Начало и конец текста (без различия переносов и пробелов) есть на экране. Короткий — целиком."""
    n = ' '.join(tekst.split())
    ekran = ' '.join(ekran.split())
    chast = [n] if len(n) <= 160 else [n[:80], n[-80:]]
    return all(ch in ekran for ch in chast)


# ── живой шаг и команды ────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def baza_rabochih(baza=None):
    import rabochie as R
    return baza or R.put()


def _srez(c, d, now):
    """Свежие данные для решений: события журнала, свёртка, ведомость окон."""
    import rabochie as R
    ev, plohoj = ZZ.chitat(d)
    return ev, ZZ.svernut(ev), po_zadacham(ev), R.vedomost(c)


def dozakryt_vhod(vhod, ev, now, rezh, zakryt=None):
    """Обрыв между записью решения и закрытием строки владельца (`zadacha novaya --tg`): в журнале решение есть, а строка открыта (sverka['zakryt']).
    vkl — закрываю штатной командой сама; ten — только вижу. Что осталось открытым — vhod['neprikryto'] (эпизод «вход … neprikryta» в шаге).
    Решение моложе VHOD_ZAKRYT_ZHDAT_MIN не трогаю: команда как раз закрывает. → копия vhod."""
    if not vhod:
        return vhod
    import zhurnal_vhod
    zakryt = zakryt or zhurnal_vhod.zakryt_vhod
    kogda = {}
    for e in ev:
        if e.get('tg') and e['cmd'] in ('novaya', 'privyazat', 'otmenena', 'ne_zadacha'):
            kogda[e['tg']] = e['ts']
    ostalos = []
    for tg, adres in vhod['sverka']['zakryt']:
        if tg in kogda and minut(now, kogda[tg]) < VHOD_ZAKRYT_ZHDAT_MIN:
            continue
        try:
            m, bot, nomer, _ = zhurnal_vhod.razobrat_tg(tg)
            kl = f'{m}/{bot}/{nomer}'
        except ValueError:
            kl = tg
        if rezh == 'vkl':
            pr = zakryt(tg, adres)
            if not pr:
                continue
        else:
            pr = 'режим ten: сама не закрываю'
        ostalos.append(dict(klyuch=kl, tg=tg, adres=adres, pochemu=pr))
    return dict(vhod, neprikryto=ostalos)


def shag_zhivoj(now, d=None, baza=None, otpravit=None, run=subprocess.run, rezh=None, vhod_chitat=None, ten_log=None, storozh=None, vhod_zakryt=None, vladelcu=None, perepro=None, v_teni=None, vladelcu_vkl=None, most_posl=None, vlito=None):
    """Один проход будильника на боевых данных. Режим off — ничего. Журнала задач ещё нет (команда `nachat` не вызвана) — ничего. Ошибка шага не роняет сторожа будильника: её видит вызывающий.
    vhod_chitat() → dict(sverka=…, nedostupno=[…]) | None — чтение журналов владельца по ssh (не чаще VHOD_OPROS_MIN: время последнего чтения — в kursor)."""
    import rabochie as R
    rezh = rezh or rezhim()
    if rezh == 'off':
        return dict(rezhim='off')
    ev, plohoj = ZZ.chitat(d)
    if not ev and not plohoj:
        return dict(rezhim=rezh, zhurnal='ещё не начат')
    p = baza_rabochih(baza)
    if not os.path.isfile(p):
        return dict(rezhim=rezh, rabochie='базы рабочих нет')
    c = R.otkryt(p)
    try:
        with c:
            zagruzit(c)
            ved = R.vedomost(c)
            vhod = None
            if vhod_chitat:
                posl = (c.execute("SELECT poz FROM kursor WHERE imya='vhod_opros'").fetchone() or (0,))[0]
                if now.timestamp() - posl >= VHOD_OPROS_MIN * 60:
                    vhod = vhod_chitat()
                    if vhod is not None:
                        c.execute("INSERT OR REPLACE INTO kursor VALUES('vhod_opros', ?)", (int(now.timestamp()),))
                        vhod = dozakryt_vhod(vhod, ev, now, rezh, vhod_zakryt)
            perenos_storozha(c, storozh or os.path.join(os.path.dirname(p), 'storozh.jsonl'), now, rezh)
            pogasit_storozh(c, now)                                               # просроченное гасим ДО отправки (24.12, Astra-2 шаг 5: на пачке 09:46 из 23 просроченных уходило 23)
            if perepro is None and rezh == 'vkl' and os.environ.get('AD2_BEZ_SETI') != '1':
                perepro = lambda eps: perepro_zhivoj(eps, ved, run)               # noqa: E731
            if v_teni is None:                                                    # «нет хода» — в тени, пока у рабочих нет суток записей ХОД (мост hod.txt пишет их с первого прохода)
                v_teni = () if hod_zrelyj(ZZ.chitat(d)[0], now, d or ZZ.DIR) else ('bez_hoda',)
            if vladelcu_vkl is None:                                              # отправка беды владельцу кодом: по умолчанию выключена (вне плана), включается словом — resheniya.py vklyuchit budilnik_vladelcu vkl
                import resheniya
                vladelcu_vkl = resheniya.rezhimy().get('budilnik_vladelcu', 'off') == 'vkl'
            if vlito is None and os.environ.get('AD2_BEZ_SETI') != '1':           # git боевой копии: SHA в origin/main или нет (только чтение)
                vlito = vlito_main
            if most_posl is None:                                                 # когда мост hod.txt смотрел в последний раз: None — отметок нет (тревога «не принял» идёт с пометкой «не проверено»)
                import most_hod
                most_posl = most_hod.poslednij_progon(d or ZZ.DIR)
            r = shag(c, d, ved, now, rezh, otpravit=otpravit, vhod=vhod, ten_log=ten_log, vladelcu=vladelcu, perepro=perepro, v_teni=v_teni, vladelcu_vkl=vladelcu_vkl, most_posl=most_posl, vlito=vlito)
        return dict(r, rezhim=rezh)
    finally:
        c.close()


def vhod_chitat_zhivoj(d, now, run=subprocess.run):
    """Чтение журналов владельца и сверка (для шага): dict(sverka, nedostupno) | None, если журнал задач не начат."""
    import vhod_redakcii                                                          # очередь 4: чтение приращением и по редакциям; первые сутки — в тени (эпизоды строит прежнее чтение)
    ev, _ = ZZ.chitat(d)
    if not ev:
        return None
    return vhod_redakcii.vhod_chitat(ZZ.svernut(ev), ev[0]['ts'], now, run)


RABOCHEE_OKNO = OKNO_RAB
ZAN_V_TABLICE = ('NAZNACHENA', 'PRINYAL', 'HOD', 'ZHDU', 'SDAL', 'STOP')


def okna_sverka(zst, ved, now):
    """Таблица задач ↔ рабочие окна, что сейчас в ходе (владелец 24.12, TG 5355: «таблица не совпала с жизнью» — рабочие работают, а в таблице задачи нет).
    → (строки несовпадений, сколько окон в ходе, сколько совпало). Только чтение; тревог не создаёт (шумно — решает директор по этому списку)."""
    po_oknu = {}
    for z, zs in zst['z'].items():
        if zs['status'] in ZAN_V_TABLICE and zs['okno']:
            po_oknu.setdefault(zs['okno'], []).append(z)
    po_z = {z: zs['okno'] for z, zs in zst['z'].items() if zs['status'] in ZAN_V_TABLICE and zs['okno']}
    strok, vsego, sovpalo = [], 0, 0
    for v in sorted(ved, key=lambda r: (r['mashina'], r['okno'])):
        if v['sostoyanie'] != 'zanyat' or not RABOCHEE_OKNO.fullmatch(v['okno'] or ''):
            continue
        okno = f"{v['mashina']}/{v['okno']}"
        if not mashina_svezha(ved, v['mashina'], now):
            continue
        vsego += 1
        zb = v.get('zadacha')
        zapisano = po_oknu.get(okno, [])
        if zb and (zb in zapisano or okno in ((zst['z'].get(zb) or {}).get('priemki') or {})):      # исполнитель этой Z или её приёмщик (zadacha priemka)
            sovpalo += 1
            continue
        status = (zst['z'].get(zb) or {}).get('status') if zb else None
        za = ' (за этим окном в таблице ' + ', '.join(zapisano) + ')' if zapisano else ''
        if zb and zb in po_z:
            strok.append(f'{okno}: по брифу {zb}, в таблице {zb} за окном {po_z[zb]} — это часть {zb} в другом окне или таблица устарела')
        elif zb:
            strok.append(f'{okno}: работает над {zb}, а в таблице {zb} — {status or "нет в журнале"} без окна{za} — zadacha naznacheno {zb} --okno {okno} --brief <файл брифа>')
        elif zapisano:
            strok.append(f'{okno}: в таблице {", ".join(zapisano)}, а по брифу окно делает другое (бриф не назван)')
        else:
            strok.append(f'{okno}: в ходе, а задачи по брифу нет и в таблице окно не записано')
    return strok, vsego, sovpalo


def ekran_dlya(c, ep, now):
    """Строки экрана, по которым узел видел «лимит» в окне эпизода (с начала до погашения; окно — из текста «машина · окно — …»): [(ts, машина/окно, итог, строка)], подряд одинаковые слиты."""
    do = ep['pogashen_ts'] or iso(now)
    rows = c.execute('SELECT ts, mashina, okno, sostoyanie, stroka FROM ekran_limita WHERE ts >= ? AND ts <= ? ORDER BY ts', (ep['start_ts'], do)).fetchall()
    out = []
    for ts, m, o, s, ln in rows:
        if f'{m} · {o}' not in (ep['tekst'] or ''):
            continue
        if out and out[-1][1:] == (f'{m}/{o}', s, ln):
            continue
        out.append((ts, f'{m}/{o}', s, ln))
    return out


def komanda(cmd, x, d, now, out, baza=None, vstavka=None, otpravit=None, proverka=None):
    """`zadacha kvit <эпизод> dal <поручение> | zhdat <UTC> | zakryt`, `zadacha otvet <эпизод> «текст»`, `zadacha epizody` (открытые). Нужен --dt директора."""
    import rabochie as R
    now = ZZ.utc(now or datetime.now(timezone.utc))
    st, _ = ZZ.sostoyanie(d)
    ZZ._proverit_dt(st, x)
    p = baza_rabochih(baza)
    c = R.otkryt(p)
    try:
        zagruzit(c)
        if cmd == 'okna_sverka':
            _, zst_, _, ved_ = _srez(c, d, now)
            strok, vsego, sovpalo = okna_sverka(zst_, ved_, now)
            print(f'окон в ходе {vsego}, совпало с таблицей {sovpalo}, не совпало {len(strok)}', file=out)
            for s in strok:
                print('  ' + s, file=out)
            return 0
        if cmd == 'epizody':
            for e in stroki_ep(c, "WHERE sostoyanie='otkryt' ORDER BY start_ts"):
                ek = ekran_dlya(c, e, now)[-1:] if 'лимит' in (e['tekst'] or '') else []
                print(f'{eid(e["klyuch"])} {e["rezhim"]} {e["vid"]} с {e["start_ts"][:16]} · {e["tekst"]}' + (f' · экран: «{ek[0][3]}»' if ek else ''), file=out)
            return 0
        if cmd == 'ekran_limita':                                                     # `zadacha ekran-limita [E…]`: какие строки экрана дали тревогу «лимит» (без номера — все открытые «лимит»)
            vse = stroki_ep(c, '' if x.pos else "WHERE sostoyanie='otkryt'")
            vybrano = [e for e in vse if (eid(e['klyuch']) == x.pos[0] if x.pos else 'лимит' in (e['tekst'] or ''))]
            if x.pos and not vybrano:
                raise ZZ.Otkaz(f'{x.pos[0]}: такого эпизода нет')
            for e in vybrano:
                print(f'{eid(e["klyuch"])} с {e["start_ts"][:16]} · {e["tekst"]}', file=out)
                es = ekran_dlya(c, e, now)
                for ts, o, s, ln in es:
                    print(f'    {ts[11:16]} {o} итог «{R.IMENA.get(s, s)}»: «{ln}»', file=out)
                if not es:
                    print('    строка экрана не сохранена (эпизод до включения записи или узел не прислал)', file=out)
            return 0
        if not x.pos:
            raise ZZ.Otkaz(f'{cmd}: нужен номер эпизода (E…): zadacha epizody')
        ep_id = x.pos[0]
        ev, zst, po_z, ved = _srez(c, d, now)
        if cmd == 'kvit':
            plohie = narusheniya_zhurnala(d, ev, ZZ.chitat(d)[1])
            def proverit_ushlo(ep):
                return ushlo(ep, c, zst, po_z, ved, now, None, plohie)
            with c:
                vid_ = x.pos[1] if len(x.pos) > 1 else ''
                ok, tekst = kvit(c, ep_id, vid_, (' '.join(x.pos[2:]) if vid_ == 'lozhnaya' else x.pos[2] if len(x.pos) > 2 else None), now, proverit_ushlo)
            print(json.dumps(dict(ok=ok, otvet=tekst), ensure_ascii=False), file=out)
            return 0 if ok else 2
        ep = next((e for e in stroki_ep(c, "WHERE sostoyanie='otkryt'") if eid(e['klyuch']) == ep_id), None)         # otvet
        if not ep or ep['vid'] != 'vopros':
            raise ZZ.Otkaz(f'{ep_id}: открытого эпизода «вопрос рабочего» нет')
        tekst = ' '.join(x.pos[1:]).strip()
        if not tekst:
            raise ZZ.Otkaz('otvet: нужен текст ответа')
        m, nm = razbor_okna(ep['okno'])
        v = next((r for r in ved if r['mashina'] == m and r['okno'] == nm), None)
        if not v or not mashina_svezha(ved, m, now):
            raise ZZ.Otkaz(f'окно {ep["okno"]} не видно свежим снимком — ответ не вставлен')
        if v['sessiya'] != ep['sessiya'] and ep['sessiya']:
            raise ZZ.Otkaz(f'в окне {ep["okno"]} уже другая сессия — ответ не вставлен')
        oid = x.id or 'otvet-' + ep_id + '-' + ZZ.sha(tekst)[:8]
        otkuda = f'{os.uname().nodename}:{os.environ.get("TMUX_PANE", "")}'
        if any(e['cmd'] == 'otvet_vstavlen' and e.get('otvet_id') == oid for e in ev):
            print(json.dumps(dict(ok=True, povtor=True, vstavleno=ep['okno'], tekst='ответ уже вставлен — второй раз не вставляю'), ensure_ascii=False), file=out)
            return 0
        zs = zst['z'][ep['z']]
        a = dict(Z=ep['z'], epizod=ep_id, vopros=ep['start_n'], tekst=tekst, dt=x.dt.strip(), kto=x.kto or 'директор', ver=zs['ver'], id=oid)
        otv = ZZ.vypolnit('otvet', a, d, now, otkuda=otkuda)                          # 1. «отправляю» — В ЖУРНАЛ ДО вставки
        if otv.get('povtor'):                                                         # прошлый вызов дошёл до записи, а до отметки «вставлен» — неизвестно: смотрим экран окна
            est = (proverka or proverit_v_panel)(m, v['panel'], tekst)
            if est is None:
                raise ZZ.Otkaz(f'{oid}: был вызов «отправляю» без отметки «вставлен», экран окна {ep["okno"]} не прочитан — не знаю, вставлен ли ответ; повтори позже')
        else:
            est = False
        if not est:
            prichina = (vstavka or vstavit_v_panel)(m, v['panel'], tekst)             # 2. вставка
            if prichina:
                raise ZZ.Otkaz(f'ответ не вставлен в окно {ep["okno"]}: {prichina} (событие «отправляю» {oid} записано — повтор той же командой проверит экран)')
        ver = ZZ.svernut(ZZ.chitat(d)[0])['z'][ep['z']]['ver']
        otm = ZZ.vypolnit('otvet_vstavlen', dict(Z=ep['z'], epizod=ep_id, otvet_id=oid, tekst=tekst[:200], dt=x.dt.strip(), kto=x.kto or 'директор', ver=ver, id=oid + '-v'), d, now, otkuda=otkuda)   # 3. «вставлен»
        print(json.dumps(dict(otv, vstavlen=otm.get('n'), vstavleno=ep['okno']), ensure_ascii=False), file=out)
        return 0
    finally:
        c.close()


def main(argv=None):
    """Шаг из таймера напрямую (без будильника): `epizody.py shag [--proba]`. В бою зовёт budilnik.py (раз в 2 мин)."""
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['shag'])
    ap.add_argument('--proba', action='store_true', help='режим ten: считает и пишет строки в budilnik-ten.jsonl, директору не шлёт')
    a = ap.parse_args(argv)
    now = datetime.now(timezone.utc)
    import budilnik
    r = shag_zhivoj(now, otpravit=None if a.proba else budilnik.otpravit, rezh='ten' if a.proba else None,
                    vhod_chitat=lambda: vhod_chitat_zhivoj(None, now), ten_log=ten_put())
    print(json.dumps(r, ensure_ascii=False))
    return 0


def ten_put():
    return os.path.expanduser('~/.local/state/remlab/zhurnal-zadach/budilnik-ten.jsonl')


if __name__ == '__main__':
    sys.exit(main())
