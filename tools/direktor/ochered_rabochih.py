#!/usr/bin/env python3
"""Очередь задач рабочим (Z180-n33, фаза 2; владелец TG 873/890/903/904, Astra napr1 29.12 — T-20261229-astra-prostoj/otvet.md).

Один файл SQLite на router ВНЕ репозитория (`~/.local/share/remlab/ochered-rabochih.sqlite`) на все семь направлений. Единственный писатель — эта программа
(`ochered-rabochih`, запускается на router; с других машин — `ssh -o BatchMode=yes common@192.168.0.195 /home/common/.local/bin/ochered-rabochih …`; аргументы с пробелами и кириллицей — в кавычки, прямого ssh на router с algor/common может не быть — проверить заранее): каждая запись — одна транзакция BEGIN IMMEDIATE,
захват задачи неделимый — двое одновременно одну задачу не возьмут. Ведущий добавляет, рабочий берёт/сдаёт, сторож (obhod_rabochie) только читает.

Состояния: gotova → vzyata → na_priemke → prinyata | vozvrashchena (→ снова можно взять); gotova → snyata (snyat: ложная/устаревшая, пока не взята). Следующую задачу рабочий берёт сразу после сдачи, сданная ждёт приёмки;
пока ведущий недоступен, очередь работает без него. Две задачи на направление — целевой запас, не обязательный минимум (работу не придумываем).
Журнал — таблица sobytiya; снимки состояния окон от обхода — snimki (для мер часовой сводки: metriki)."""
import datetime
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import time
from urllib.parse import quote
from zoneinfo import ZoneInfo

DB = '/home/common/.local/share/remlab/ochered-rabochih.sqlite'      # абсолютный: у pakar/igortsk на router не должно быть своей пустой базы
HOST = 'router'
NAPR = range(1, 8)
CELEVOJ_ZAPAS = 2
SOSTOYANIYA = ('gotova', 'vzyata', 'na_priemke', 'prinyata', 'vozvrashchena')
SNYATA = 'snyata'      # вне основного жизненного цикла: ложную/устаревшую задачу, пока не взята, убирает snyat; строка остаётся (spisok --sost snyata), vzyat/zapas/spisok по умолчанию её не видят
SCHEMA = '''
CREATE TABLE IF NOT EXISTS zadachi (
  id INTEGER PRIMARY KEY AUTOINCREMENT, z TEXT NOT NULL UNIQUE, napr INTEGER NOT NULL, prioritet INTEGER NOT NULL DEFAULT 5,
  ispolnitel TEXT, sost TEXT NOT NULL DEFAULT 'gotova', shag_t INTEGER, shag TEXT, zhdet_prichina TEXT, srok TEXT, rezultat TEXT, tekst TEXT, sozd_t INTEGER NOT NULL, vozvrat TEXT);
CREATE TABLE IF NOT EXISTS sobytiya (id INTEGER PRIMARY KEY AUTOINCREMENT, t INTEGER NOT NULL, z TEXT NOT NULL, napr INTEGER, kto TEXT, dejstvie TEXT NOT NULL, tekst TEXT);
CREATE TABLE IF NOT EXISTS snimki (t INTEGER NOT NULL, mashina TEXT NOT NULL, okno TEXT NOT NULL, napr INTEGER, rol TEXT NOT NULL, vid TEXT NOT NULL, minuty INTEGER);
CREATE INDEX IF NOT EXISTS i_snimki_t ON snimki (t);
CREATE INDEX IF NOT EXISTS i_sobytiya_t ON sobytiya (t);
CREATE TABLE IF NOT EXISTS priemka_proverka (
  id INTEGER PRIMARY KEY AUTOINCREMENT, z TEXT NOT NULL, versiya INTEGER NOT NULL, proveryayushchij TEXT NOT NULL, vzyata_t INTEGER NOT NULL, priznak_t INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'aktivna', zakryta_t INTEGER, verdikt TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS u_priemka_versiya ON priemka_proverka (z, versiya) WHERE status='aktivna';
CREATE UNIQUE INDEX IF NOT EXISTS u_priemka_okno ON priemka_proverka (proveryayushchij) WHERE status='aktivna';
'''
# Z180-f3-naznachenie (f3c, Astra «закрепление задача↔окно одной операцией SQLite»): у окна не больше одной ВЗЯТОЙ задачи без «жду» — на уровне схемы. Ставится при открытии;
# если в живой базе уже есть окно с двумя такими (старые данные), индекса нет, а прежняя проверка в vzyat остаётся (indeks_est → False, показывает vydacha-pula).
INDEKS_OKNO = "CREATE UNIQUE INDEX IF NOT EXISTS u_okno_aktivnaya ON zadachi (ispolnitel) WHERE sost='vzyata' AND COALESCE(zhdet_prichina,'')=''"


def kto_norm(kto):
    """«A3», «work:remlab-a3», «remlab-a3» → «a3»: иначе самоприёмка и «сначала сдай первую» обходятся другим написанием."""
    k = str(kto or '').strip().lower()
    k = k.rsplit(':', 1)[-1]
    return k[7:] if k.startswith('remlab-') else k


RAB_OKNO_RE = re.compile(r'^[a-zа-я]\d{1,3}(?:w\d{1,2})?$')      # Z180-ochered-s52: короткое имя рабочего окна (p9, r14, c7, a5w1); ведущие/директор (tg-…, direktor) под сверку не попадают
OKNO_KOMANDY = ('vzyat', 'vzyat-priemku', 'shag', 'sdat', 'zhdet', 'priemka-priznak')      # команды, где --kto — само окно-исполнитель (osvobodit/prinyat/vernut делают и за другого — не сверяем)
SHAG_OBYAZ_MIN = 10      # Z180-ochered-s52: взята дольше стольких минут и шагов нет — перед «жду» и перед освобождением самим окном нужен shag


def okno_iz_tmux(env=None):
    """Z180-ochered-s52: короткое имя СВОЕГО окна — из $OCHERED_OKNO (звонят по ssh — имя передают так) или из панели $TMUX_PANE (`tmux display-message -p -t $TMUX_PANE '#S:#W'`; без -t tmux берёт
    ПОСЛЕДНЮЮ АКТИВНУЮ панель — отсюда «окно p1»). С явной OCHERED_DB (тесты) панель не читаем. Не определилось — None (не сверяем)."""
    env = os.environ if env is None else env
    if env.get('OCHERED_OKNO'):
        return kto_norm(env['OCHERED_OKNO'])
    if env.get('OCHERED_DB') or not env.get('TMUX_PANE'):
        return None
    try:
        p = subprocess.run(['tmux', 'display-message', '-p', '-t', env['TMUX_PANE'], '#S:#W'], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None
    return kto_norm(p.stdout.strip()) if p.returncode == 0 and p.stdout.strip() else None


def sverit_okno(kto, okno=None):
    """Z180-ochered-s52: --kto должен совпасть с окном, из которого вызвана команда (рабочее окно pN/rN/cN/aN); расхождение — отказ с пояснением (очередь сама ошибку имени не видит)."""
    okno = okno_iz_tmux() if okno is None else kto_norm(okno)
    if okno and RAB_OKNO_RE.match(okno) and kto_norm(kto) != okno:
        raise OcheredError(f'--kto {kto_norm(kto) or "(пусто)"} не совпадает с окном, откуда вызвана команда ({okno}): имя берут из своей панели — '
                           f'tmux display-message -p -t "$TMUX_PANE" \'#S:#W\' (не без -t); по ssh — OCHERED_OKNO=<имя> перед ochered-rabochih. Повтори с --kto {okno}')


class OcheredError(Exception):
    """Нарушено правило очереди (дубль, не то состояние, не тот исполнитель…) — код 4."""


class PetlyaError(OcheredError):
    """Z180-ochered-s20: окно крутит vzyat/osvobodit (3 и более освобождений за 5 мин) — vzyat ему на паузе 10 мин."""


class UzheVzyataError(OcheredError):
    """У окна уже есть взятая задача без пометки «жду» (Z180-f2-pauza-vzyata: обход по ней даёт окну паузу, а не строку каждый круг)."""


VZYATO_PREDEL_OKNA = 3      # Z180-ochered-s17: больше стольких взятых (с «жду» включительно) окно не берёт — перекос 19:46: a15 держал 9 «vzyata» в «ждёт», индекс u_okno_aktivnaya ждущих не считает


class PredelVzyatyhError(UzheVzyataError):
    """Z180-ochered-s17: у окна уже взято VZYATO_PREDEL_OKNA и больше (из них большинство «ждёт»). Наследник UzheVzyataError — обход и пул ставят окну ту же паузу и одну строку отказа."""


def put_db():
    return os.path.expanduser(os.environ.get('OCHERED_DB') or DB)


def dostupna():
    """Писать в очередь можно только на router (или в явно заданную OCHERED_DB — тесты)."""
    return bool(os.environ.get('OCHERED_DB')) or socket.gethostname() == HOST


def otkryt_chtenie(put=None):
    """Z180-f3-pravki-naznacheniya (замечание c7 1): соединение ТОЛЬКО ДЛЯ ЧТЕНИЯ — для сухих проб на боевой базе. Ничего не создаёт и не мигрирует: ни базы, ни схемы, ни индекса
    u_okno_aktivnaya; запись упадёт «readonly». Нет базы — OperationalError (проба пишет «очередь недоступна»), а не пустая новая база."""
    p = put or put_db()
    c = sqlite3.connect('file:' + quote(p) + '?mode=ro', uri=True, timeout=30, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA busy_timeout=30000')
    c.execute('PRAGMA query_only=1')
    return c


def _busy_ms():
    """Z3922: одно ожидание замка записи (мс; sqlite сам повторяет попытки внутри него). Переменная OCHERED_BUSY_MS — для тестов."""
    return int(os.environ.get('OCHERED_BUSY_MS') or 30000)


def _povtor_s():
    """Z3922: общий предел ожидания записи (с): после каждого «database is locked» BEGIN IMMEDIATE повторяется до этого срока. Под нагрузкой cpu1 (load > 100, 8 писателей, медленный fsync)
    очередь из одних только 30-секундных ожиданий не успевала — хвост получал «locked». Переменная OCHERED_POVTOR_S — для тестов."""
    return float(os.environ.get('OCHERED_POVTOR_S') or 300)


def otkryt(put=None):
    p = put or put_db()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    ms = _busy_ms()
    c = sqlite3.connect(p, timeout=ms / 1000, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute(f'PRAGMA busy_timeout={ms}')
    try:
        c.execute('PRAGMA journal_mode=WAL')
    except sqlite3.DatabaseError:
        pass
    c.executescript(SCHEMA)
    if 'vozvrat' not in {r[1] for r in c.execute('PRAGMA table_info(zadachi)')}:      # база, созданная до причины возврата
        try:
            c.execute('ALTER TABLE zadachi ADD COLUMN vozvrat TEXT')
        except sqlite3.OperationalError as e:
            if 'duplicate column' not in str(e):      # второй процесс успел раньше — это нормально
                raise
    try:
        c.execute(INDEKS_OKNO)
    except sqlite3.DatabaseError:      # в базе уже есть окно с двумя активными — индекс не ставим, работает прежняя проверка
        pass
    return c


def indeks_est(c):
    return bool(c.execute("SELECT 1 FROM sqlite_master WHERE type='index' AND name='u_okno_aktivnaya'").fetchone())


class _Tx:
    """Одна запись = одна транзакция BEGIN IMMEDIATE (писатели выстраиваются в очередь на уровне файла)."""

    def __init__(self, c):
        self.c = c

    def __enter__(self):
        srok = time.monotonic() + _povtor_s()
        while True:
            try:
                self.c.execute('BEGIN IMMEDIATE')
                return self.c
            except sqlite3.OperationalError as e:
                if 'locked' not in str(e) and 'busy' not in str(e).lower():
                    raise
                if time.monotonic() >= srok:
                    raise
                time.sleep(0.05 + (os.getpid() % 10) * 0.01)      # разводим писателей, чтобы не бить в замок одновременно

    def __exit__(self, tp, ex, tb):
        self.c.execute('ROLLBACK' if tp else 'COMMIT')
        return False


def _log(c, t, z, napr, kto, dejstvie, tekst=''):
    c.execute('INSERT INTO sobytiya (t, z, napr, kto, dejstvie, tekst) VALUES (?,?,?,?,?,?)', (t, z, napr, kto, dejstvie, tekst))


def _zadacha(c, z):
    r = c.execute('SELECT * FROM zadachi WHERE z=?', (z,)).fetchone()
    if not r:
        raise OcheredError(f'{z}: такой задачи нет в очереди')
    return r


def dobavit(c, z, napr, kto='', prioritet=5, srok='', tekst='', teper=None):
    """Ведущий кладёт задачу в очередь своего направления. Z уникален (дубль — отказ)."""
    t = int(teper if teper is not None else time.time())
    if int(napr) not in NAPR:
        raise OcheredError(f'направление {napr}: бывает 1–7')
    if not 1 <= int(prioritet) <= 9:
        raise OcheredError(f'приоритет {prioritet}: бывает 1 (первым) – 9')
    if not re.fullmatch(r'Z\d+[\w-]*', str(z)):
        raise OcheredError(f'номер задачи {z}: ожидаю вид Z180-n33')
    with _Tx(c):
        _polozhit(c, z, napr, kto, prioritet, srok, tekst, t)
    return dict(_zadacha(c, z))


def _polozhit(c, z, napr, kto, prioritet, srok, tekst, t):
    """Запись задачи в очередь; вызывать ВНУТРИ открытой транзакции (_Tx)."""
    st = c.execute('SELECT id, sost FROM zadachi WHERE z=?', (z,)).fetchone()
    if st and st['sost'] != SNYATA:
        raise OcheredError(f'{z}: уже есть в очереди')
    if st:      # снятую Z кладут заново: Z уникален, поэтому запись обновляется целиком (снятие остаётся в журнале sobytiya)
        c.execute("UPDATE zadachi SET napr=?, prioritet=?, ispolnitel=NULL, sost='gotova', shag_t=?, shag='добавлена', zhdet_prichina=NULL, srok=?, rezultat=NULL, tekst=?, sozd_t=?, vozvrat=NULL WHERE id=?",
                  (int(napr), int(prioritet), t, srok, tekst, t, st['id']))
    else:
        c.execute('INSERT INTO zadachi (z, napr, prioritet, srok, tekst, sozd_t, shag_t, shag) VALUES (?,?,?,?,?,?,?,?)', (z, int(napr), int(prioritet), srok, tekst, t, t, 'добавлена'))
    _log(c, t, z, int(napr), kto, 'dobavlena', tekst)


ZAMENA_Z = '{Z}'      # Z4230: в тексте задачи, выдаваемой с авто-номером, это место занимает выданный номер


def dobavit_avto(c, napr, kto='', prioritet=5, srok='', tekst='', teper=None, reestr='', hod=''):
    """Z4230: задача с АВТО-номером. Номер (на единицу больше самого большого в очереди, реестре и ХОД, см. novyj_nomer) и вставка строки — в ОДНОЙ транзакции BEGIN IMMEDIATE:
    два одновременных вызова не получат один номер (раньше novyj_nomer только читал, а dobavit клал позже — ведущие брали один номер). Очередь читается внутри замка;
    `reestr` и `hod` — уже прочитанный текст (ssh в замке не держим): это снимок на момент вызова. `{Z}` в тексте заменяется выданным номером. → dict задачи."""
    t = int(teper if teper is not None else time.time())
    if int(napr) not in NAPR:
        raise OcheredError(f'направление {napr}: бывает 1–7')
    if not 1 <= int(prioritet) <= 9:
        raise OcheredError(f'приоритет {prioritet}: бывает 1 (первым) – 9')
    with _Tx(c):
        z = novyj_nomer(c, reestr, hod)['z']
        _polozhit(c, z, napr, kto, prioritet, srok, str(tekst).replace(ZAMENA_Z, z), t)
    return dict(_zadacha(c, z))


PRIEMKA_RE = re.compile(r'-priemka\d*$')      # Z180-ochered-s3: «<Z>-priemka» — задача приёмки, её создаёт обход (priemka_zadachami.py)


KTO_PRIEMKI = 'obhod'      # автор события «dobavlena» у задач приёмки (их создаёт обход, priemka_zadachami.py); по нему, а не только по имени, приёмка отличается от обычной задачи


def eto_priemka(c, z):
    """Задача приёмки обхода: имя «<Z>-priemka[N]» И событие «dobavlena» от obhod (человеческая задача с похожим именем приёмкой не считается)."""
    if not PRIEMKA_RE.search(str(z)):
        return False
    return c.execute("SELECT 1 FROM sobytiya WHERE z=? AND dejstvie='dobavlena' AND kto=? LIMIT 1", (str(z), KTO_PRIEMKI)).fetchone() is not None


PRIEMKA_TEKST_RE = re.compile(r'^\s*(?:\[приёмка\]|приёмка\s+Z\d)', re.I)      # s38: и «приёмка Z1803 для a16 (не автор): …» — так заводят вручную
NAZVANA_Z_RE = re.compile(r'приёмк[аиу]\s+(Z\d+(?:-\w+)*)', re.I)      # s38: Z, названная в тексте приёмки


PRIEMKA_TEKST_NE_RE = re.compile(r'^\s*\[приёмщик[^\]]*\]\s*приёмка\s+Z\d', re.I)      # Z2469: «[приёмщик не автор: не p9, не p2] приёмка Z1930 …» — вручную, имя без «-priemka»
_OKNO_RE = r'(?:remlab-)?[a-zа-я]\d+(?:w\d+)?'
NE_OKNA_RE = re.compile(r'(?<!\w)не\s+(' + _OKNO_RE + r'(?:\s*/\s*' + _OKNO_RE + r')*)(?!\w)', re.I)      # «не p9», «не p2, не p17», «не p9/p2/p17»


def ne_okna_iz_teksta(tekst):
    """Z2469: окна из «не <окно>» в тексте ПРИЁМКИ (PRIEMKA_TEKST_RE или «[приёмщик …] приёмка Z…»); остальной текст и «Сдача …» исполнителя (данные: «НЕ r12» там — про код) не читаем. → {окно}."""
    t = str(tekst or '')
    if not (PRIEMKA_TEKST_RE.match(t) or PRIEMKA_TEKST_NE_RE.match(t)):
        return set()
    glava = re.split(r'\n\s*Сдача\b', t, maxsplit=1)[0]
    return {kto_norm(o) for m in NE_OKNA_RE.findall(glava) for o in re.split(r'\s*/\s*', m)}


def zadacha_priemki(c, z):
    """Z180-ochered-s31: приёмка для проверки АВТОРА и АДРЕСА — задача обхода (eto_priemka) ИЛИ «<Z>-priemka[N]», заведённая вручную с «[приёмка]» в начале текста (так пишут ведущие:
    «[приёмка] для a10 · принять Z177-q113 …», q113-priemka выдали a14, а адрес a10 не распознали). Предел s17 и пул проверок остаются на eto_priemka."""
    if eto_priemka(c, z):
        return True
    if not PRIEMKA_RE.search(str(z)):
        return False
    r = c.execute('SELECT tekst FROM zadachi WHERE z=?', (str(z),)).fetchone()
    return bool(r and PRIEMKA_TEKST_RE.match(str(r['tekst'] or '')))


def imya_priemki(z):
    """Z180-ochered-s36: любая задача с именем «<Z>-priemka[N]» (обхода или человека, и «…-priemka-priemka») — приёмка; своей приёмки ей не нужно: вердикт принимает ведущий."""
    return bool(PRIEMKA_RE.search(str(z or '')))


def avtor_priemki(c, z):
    """Для задачи приёмки «<Z>-priemka[N]» — окно, СДАВШЕЕ <Z> (ему свою приёмку брать нельзя): последняя «sdana» основной задачи, случившаяся до создания приёмки (журнал не стирается:
    после vernut/osvobodit поле ispolnitel пусто, а автор остаётся); нет такого события — последняя «sdana» вообще, потом ispolnitel. Для остальных задач и если автора не видно — None."""
    if not zadacha_priemki(c, z):
        return None
    osn = PRIEMKA_RE.sub('', str(z))
    zd = c.execute('SELECT sozd_t FROM zadachi WHERE z=?', (str(z),)).fetchone()
    ev = c.execute("SELECT kto FROM sobytiya WHERE z=? AND dejstvie='sdana' AND t<=? ORDER BY id DESC LIMIT 1", (osn, int(zd['sozd_t']) if zd else 0)).fetchone()
    if not ev:
        ev = c.execute("SELECT kto FROM sobytiya WHERE z=? AND dejstvie='sdana' ORDER BY id DESC LIMIT 1", (osn,)).fetchone()
    if ev and ev['kto']:
        return kto_norm(ev['kto'])
    r = c.execute('SELECT ispolnitel FROM zadachi WHERE z=?', (osn,)).fetchone()
    return kto_norm(r['ispolnitel']) if r and r['ispolnitel'] else None


def avtory_priemki(c, z):
    """Z180-ochered-s38: окна, которым приёмку брать нельзя, — сдавший <Z> по имени (avtor_priemki) И сдавший Z, названную в тексте («приёмка Z1803 для a16»:
    Z1807-priemka завёл r12 вручную, Z1807 сдал c7, Z1803 — r12; выдавалась r12). Не приёмка — пустое множество."""
    a = avtor_priemki(c, z)
    r = c.execute('SELECT tekst FROM zadachi WHERE z=?', (str(z),)).fetchone() if zadacha_priemki(c, z) else None
    m = NAZVANA_Z_RE.search(str(r['tekst'] or '')) if r else None
    ev = c.execute("SELECT kto FROM sobytiya WHERE z=? AND dejstvie='sdana' ORDER BY id DESC LIMIT 1", (m.group(1),)).fetchone() if m else None
    t = c.execute('SELECT tekst FROM zadachi WHERE z=?', (str(z),)).fetchone()
    return ({a} if a else set()) | ({kto_norm(ev['kto'])} if ev and ev['kto'] else set()) | ne_okna_iz_teksta(t['tekst'] if t else '')      # Z2469: и «не pN» из текста


KARANTIN_FAJL = '~/.local/state/remlab/pul-karantin.json'      # Z2715: пары (окно, Z), которые мерило пула поймало на повторной выдаче; {"<окно> <Z>": epoch конца}; не в git
KARANTIN_MIN = 60


def karantin_put():
    return os.path.expanduser(os.environ.get('PUL_KARANTIN') or KARANTIN_FAJL)


def karantin_chitat(teper=None):
    """Z2715: {(окно, Z)} с неистёкшим карантином; нет файла/битый — пусто (карантин — добавка к защите, а не её единственная часть)."""
    t = int(teper if teper is not None else time.time())
    try:
        with open(karantin_put(), encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        return set()
    out = set()
    for k, do in (d.items() if isinstance(d, dict) else ()):
        okno, _, z = str(k).partition(' ')
        if okno and z and isinstance(do, (int, float)) and do > t:
            out.add((kto_norm(okno), z))
    return out


def karantin_dobavit(pary, teper=None, minut=KARANTIN_MIN):
    """Z2715: поставить пары [(окно, Z)] в карантин на minut минут (протухшие записи по пути выбрасываются). → '' или текст ошибки записи."""
    t = int(teper if teper is not None else time.time())
    p = karantin_put()
    try:
        try:
            with open(p, encoding='utf-8') as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
        d = {k: v for k, v in (d.items() if isinstance(d, dict) else ()) if isinstance(v, (int, float)) and v > t}
        for okno, z in pary:
            d[f'{kto_norm(okno)} {z}'] = t + int(minut) * 60
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + f'.tmp{os.getpid()}'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(tmp, p)
        return ''
    except OSError as e:
        return f'{type(e).__name__}: {e}'[:120]


def proverivshie_versii(c, osn, versiya):
    """Z2715: окна, закрывшие проверку (s5) ЭТОЙ версии сдачи — вердикт (zakryta) или освобождение (perenaznachena); этой же версии тем же окнам не выдаём. Нет таблицы — пусто."""
    if not _tablica_est(c) or versiya is None:
        return set()
    return {kto_norm(p['proveryayushchij']) for p in c.execute("SELECT proveryayushchij FROM priemka_proverka WHERE z=? AND versiya=? AND status IN ('zakryta','perenaznachena')", (str(osn), versiya))} - {''}


def proverivshie_okna(c, z, teper=None):
    """Z2715 (директор 18:33, три выключения пула за 2,5 ч): ОКНА, которым пара (окно, z) повторно НЕ выдаётся — ОДНО условие для vzyat, vzyat_z, vzyat_priemku (priemka_vybrat) и расчёта пула.
    (а) приёмка «<Z>-priemka[N]»: окно, давшее priemka-verdikt (или освобождённое от проверки) по той версии сдачи основной Z, на которую завели приёмку (s5 и s3 — одна и та же пара в мериле);
    (б) приёмка (в т.ч. заведённая вручную «[приёмщик …] приёмка Z…»): окно, само освободившее её после последнего «dobavlena/vozvrashchena», — пока не добавят/не вернут заново; у обычной Z — только карантин (общий пул решает расчёт);
    (в) пара в карантине пула (karantin_chitat). Сданную приёмку (sdana) НЕ исключаем: возврат приёмки на доработку тому же окну — законный (s32)."""
    t = int(teper if teper is not None else time.time())
    z = str(z)
    out = set()
    posl = c.execute("SELECT MAX(id) FROM sobytiya WHERE z=? AND dejstvie IN ('dobavlena','vozvrashchena')", (z,)).fetchone()[0] or 0
    zt = c.execute('SELECT tekst FROM zadachi WHERE z=?', (z,)).fetchone()
    est_priemka = zadacha_priemki(c, z) or bool(zt and PRIEMKA_TEKST_NE_RE.match(str(zt['tekst'] or '')))
    for e in (c.execute("SELECT kto, tekst FROM sobytiya WHERE z=? AND dejstvie='osvobozhdena' AND id>?", (z, posl)) if est_priemka else ()):      # у обычной Z общий пул решает расчёт (тест_vzyat_petlya), тут — только приёмки; повторы обычных Z ловит карантин
        out.add(kto_norm(e['kto']))      # только само окно, освободившее; когда задачу у окна забрал директор/ведущий («была у aN»), окно не виновато (тест Z2490)
    if zadacha_priemki(c, z):
        osn = PRIEMKA_RE.sub('', z)
        zd = c.execute('SELECT sozd_t FROM zadachi WHERE z=?', (z,)).fetchone()
        ev = c.execute("SELECT id FROM sobytiya WHERE z=? AND dejstvie='sdana' AND t<=? ORDER BY id DESC LIMIT 1", (osn, int(zd['sozd_t']) if zd else 0)).fetchone()
        out |= proverivshie_versii(c, osn, ev['id'] if ev else _versiya_sdachi(c, osn)[0])
    out |= {o for o, zz in karantin_chitat(t) if zz == z}
    out.discard('')
    return out


METKA_VYDACHA = 'vydacha'      # Z180-f2-vkl-pravki (чужой глаз c7): событие vzyata, которое сделал обход (выдача кодом); рабочий сам берёт без метки — откат vydacha-vkl off отличает по ней


def vzyato_okna(c, kto):
    """Z180-ochered-s17: [(z, ждёт?)] взятых окном задач (sost='vzyata', с пометкой «жду» и без), КРОМЕ задач-приёмок «<Z>-priemka[N]» — их берёт пул проверок, предел на них не распространяется."""
    return [(x['z'], bool(x['zhdet_prichina'])) for x in c.execute("SELECT z, zhdet_prichina FROM zadachi WHERE ispolnitel=? AND sost='vzyata' ORDER BY id", (kto_norm(kto),)).fetchall()
            if not eto_priemka(c, x['z'])]


VNESH_SROK_MIN = 30      # Z180-ochered-s28: «до ЧЧ:ММ» — внешнее ожидание, только если срок не ближе стольких минут от сейчас
_VNESH_RE = re.compile(r'стенд|слов\w*\s+(?:директор|владельц)|жд[её]т\s+сборк|влив\w*\s+[cс]1', re.I)      # «стенд…», «слово директора|владельца», «ждёт сборку», «влив c1»
_DO_RE = re.compile(r'(?<![\w:])до\s+(\d{1,2}):(\d{2})(?!\d)', re.I)


def vneshnee_zhdet(prichina, t_zhdet=None, teper=None):
    """Z180-ochered-s28: ожидание НЕ зависит от окна (стенд, срок по часам, слово директора/владельца, сборка/влив c1) — такая «жду» в предел VZYATO_PREDEL_OKNA не входит.
    Внешнее, если причина: содержит «стенд» / «слово директора|владельца» / «ждёт сборку» / «влив c1»; ИЛИ «до ЧЧ:ММ» (Лондон), и ближайшее такое время после пометки «жду» (t_zhdet)
    наступит не раньше чем через VNESH_SROK_MIN мин от teper. Ошибка разбора срока («до 25:99») = внешнее. Пустая причина = не внешнее."""
    p = str(prichina or '')
    if _VNESH_RE.search(p):
        return True
    m = _DO_RE.search(p)
    if not m:
        return False
    try:
        ch, mi = int(m.group(1)), int(m.group(2))
        now = int(teper if teper is not None else time.time())
        base = int(t_zhdet if t_zhdet is not None else now)
        d = datetime.datetime.fromtimestamp(base, ZoneInfo('Europe/London')).replace(hour=ch, minute=mi, second=0, microsecond=0)
        if d.timestamp() <= base:
            d = d + datetime.timedelta(days=1)
        return d.timestamp() - now >= VNESH_SROK_MIN * 60
    except Exception:      # ошибка разбора срока (в т.ч. «до 25:99»: replace(hour=25) → ValueError) — считаем внешним: лучше пустить окно, чем зря держать за пределом
        return True


def vzyato_okna_vnesh(c, kto, teper=None):
    """Z180-ochered-s28: [(z, ждёт?, внешнее?)] взятых окном задач (кроме приёмок), как vzyato_okna + признак внешнего ожидания (по причине «жду» и времени последней пометки)."""
    rows = []
    for x in c.execute("SELECT z, zhdet_prichina, shag_t FROM zadachi WHERE ispolnitel=? AND sost='vzyata' ORDER BY id", (kto_norm(kto),)).fetchall():
        if eto_priemka(c, x['z']):
            continue
        zh = bool(x['zhdet_prichina'])
        vn = False
        if zh:
            e = c.execute("SELECT t FROM sobytiya WHERE z=? AND dejstvie='zhdet' ORDER BY id DESC LIMIT 1", (x['z'],)).fetchone()
            vn = vneshnee_zhdet(x['zhdet_prichina'], e['t'] if e else x['shag_t'], teper)
        rows.append((x['z'], zh, vn))
    return rows


def _predel_vzyatyh(c, kto, z, teper=None):
    """Z180-ochered-s17: окно с VZYATO_PREDEL_OKNA взятыми (включая ждущие) новую не берёт; задача-приёмка (пул) предел не проверяет. Вызывать внутри транзакции, до UPDATE.
    Z180-ochered-s28: внешнее ожидание (vneshnee_zhdet) в счёт предела не идёт; отказ называет оба числа — сколько взято всего и сколько в счёте."""
    if eto_priemka(c, z):
        return
    vz = vzyato_okna_vnesh(c, kto, teper)
    schet = sum(1 for _, _, vn in vz if not vn)
    if schet >= VZYATO_PREDEL_OKNA:
        vn = sum(1 for _, _, v in vz if v)
        raise PredelVzyatyhError(f'{kto}: у окна уже {len(vz)} взятых (из них ждут {sum(1 for _, zh, _ in vz if zh)}'
                                 + (f', внешнее ожидание {vn} в предел не входит; в счёте предела {schet}' if vn else '')
                                 + f'), предел {VZYATO_PREDEL_OKNA} — сдай, освободи (osvobodit) или верни лишние')


# Z180-ochered-s20 (директор 20:55, Z177-q74: окно d1 взяла и освободила одну задачу 12 раз за 5 с — «не моя, для a14», и тут же снова брала): три правила КОДОМ в vzyat.
OSVOB_ZAPRET_MIN = 60      # (1) Z, которую окно само освободило, ему не выдаётся 60 мин (Z3365; конфиг пула — osvob_zapret_min в raspredelenie-okon.yaml, 0 — запрет выключен)
SVOYA_OSVOB_MIN = OSVOB_ZAPRET_MIN      # прежнее имя (vzyat до Z3365 считал «свою освобождённую» сам); решение теперь одно — dopusk_okna → 'sama'
PETLYA_N = 3               # (2) столько и больше освобождений ОДНИМ окном…
PETLYA_OKNO_S = 300        #     …за 5 мин → отказ «петля» и пауза
PETLYA_PAUZA_MIN = 10
PETLYA_ZHURNAL_MIN = 30    # событие «petlya» (его читает обход — строка ведущему) — не чаще раза в 30 мин на окно
ADRES_RE = re.compile(r'^\s*(?:\[приёмка\]\s*)?(?:приёмка\s+Z\d+(?:-\w+)*\s+)?(?:бриф\s+)?для\s+(?:remlab-)?([a-z]\d{1,2}(?:w\d{1,2})?)(?![\w-])', re.I)      # (3) «для a14 …», «бриф для a14 …» в НАЧАЛЕ текста; --kto у dobavit — автор, не адрес


def adresat_zadachi(tekst):
    """«для a14: …» / «Бриф для a14 …» в начале текста → 'a14'; иначе None (слово «для» в середине текста адресом не служит)."""
    m = ADRES_RE.match(str(tekst or ''))
    return kto_norm(m.group(1)) if m else None


def _adres_snyat(c, z, adres):
    """Адрес «для aN» перестаёт действовать, когда адресат освободил Z сам или её освободили у него (журнал: osvobozhdena kto=aN либо «была у aN») после последнего добавления Z."""
    posl = c.execute("SELECT MAX(id) FROM sobytiya WHERE z=? AND dejstvie='dobavlena'", (z,)).fetchone()[0] or 0
    for e in c.execute("SELECT kto, tekst FROM sobytiya WHERE z=? AND dejstvie='osvobozhdena' AND id>?", (z, posl)):
        byl = kto_norm((e['tekst'] or '')[7:].split(';')[0]) if (e['tekst'] or '').startswith('была у ') else None
        if kto_norm(e['kto']) == adres or byl == adres:
            return True
    return False


_SROK_RE = re.compile(r'(?<![\w:])(?:до|после)\s+(\d{1,2}):(\d{2})(?!\d)', re.I)      # «до 05:15» / «после 05:20»


def _sroki_prichiny(prichina, t_prichiny, teper, strogo=False):
    """Z180-ochered-s29: [(epoch срока, 'ЧЧ:ММ')] из внешней причины (vneshnee_zhdet) — «до|после ЧЧ:ММ» (Лондон), ближайшее такое время после t_prichiny; только срок в будущем (> teper).
    strogo (причина освобождения/возврата — там «до ЧЧ:ММ» может быть обычным дедлайном правки): нужны слова внешнего ожидания (стенд, слово директора…), одного «до ЧЧ:ММ» мало.
    Причина не внешняя / нет «до|после ЧЧ:ММ» / ошибка разбора («после 25:99») → []: готовую задачу из-за непонятного срока не держим."""
    p = str(prichina or '')
    if not p or not (_VNESH_RE.search(p) if strogo else vneshnee_zhdet(p, t_prichiny, teper)):
        return []
    res = []
    for m in _SROK_RE.finditer(p):
        try:
            d = datetime.datetime.fromtimestamp(int(t_prichiny), ZoneInfo('Europe/London')).replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0)
        except ValueError:
            continue
        if d.timestamp() <= int(t_prichiny):
            d = d + datetime.timedelta(days=1)
        if d.timestamp() > teper:
            res.append((d.timestamp(), d.strftime('%H:%M')))
    return res


PAUZA_ZHDU_RE = re.compile(r'^\s*жду\b[\s:,—–-]*', re.I)      # Z180-ochered-s48: причина освобождения начинается со «жду» — выдача-ПАУЗА
DEJSTVIE_RAZBUDIL = 'razbudil'
PAUZA_METKA = 'пауза: '
_VEDUSHCHIJ_OKNO_RE = re.compile(r'[a-z]\d{1,3}')      # имя окна-работника (a5, c7, r13); директор/обход/ведущий-по-списку под него не подходят


SOBYTIYA_BEZ_VLIYANIYA = ('petlya',)      # Z180-ochered-s51: событие-сигнал обходу (петля vzyat/osvobodit) пишется на Z последнего освобождения, но выдачу и паузу не меняет


def _posl_sobytie(c, z):
    """Z180-ochered-s51: последнее событие Z, которое меняет её состояние выдачи (сигнал «petlya» не в счёт: иначе он, придя после «освобождена: жду …», стирал бы паузу и задачу выдавали бы снова)."""
    q = ','.join('?' * len(SOBYTIYA_BEZ_VLIYANIYA))
    return c.execute(f"SELECT t, dejstvie, tekst FROM sobytiya WHERE z=? AND dejstvie NOT IN ({q}) ORDER BY id DESC LIMIT 1", (z, *SOBYTIYA_BEZ_VLIYANIYA)).fetchone()


def pauza_prichina(c, r, teper=None):
    """Z180-ochered-s48 (r13, 31.12: освобождённые «жду: слово владельца / нет входа админа» пул отдавал следующему окну, и те снова вставали в «жду»):
    готовая задача, которую последним действием освободили (osvobodit) с причиной «жду …», НЕ выдаётся — ни пулом, ни кругом выдачи, ни vzyat/vzyat_z, ни прежнему окну — пока паузу не снимут
    (razbudit Z --kto K — ведущий направления или директор) либо не пройдёт срок из причины («жду … до ЧЧ:ММ», Лондон). Любое последующее действие (razbudil, vzyata…) паузу кончает: пауза читается из ПОСЛЕДНЕГО события.
    → причина без слова «жду» (строка; «без причины», если пусто) или None."""
    if r['sost'] not in ('gotova', 'vozvrashchena'):
        return None
    now = int(teper if teper is not None else time.time())
    last = _posl_sobytie(c, r['z'])
    if not last or last['dejstvie'] != 'osvobozhdena':
        return None
    tx = last['tekst'] or ''
    if tx.startswith('была у '):
        tx = tx.partition('; ')[2]
    m = PAUZA_ZHDU_RE.match(tx)
    if not m:
        return None
    sroki = []
    for mm in _SROK_RE.finditer(tx):
        try:
            d = datetime.datetime.fromtimestamp(int(last['t']), ZoneInfo('Europe/London')).replace(hour=int(mm.group(1)), minute=int(mm.group(2)), second=0, microsecond=0)
        except ValueError:      # «до 25:99» — срока нет, пауза до razbudit
            continue
        if d.timestamp() <= int(last['t']):
            d = d + datetime.timedelta(days=1)
        sroki.append(d.timestamp())
    if sroki and max(sroki) <= now:
        return None      # срок прошёл — задача как обычно
    return tx[m.end():].strip() or 'без причины'


def ozhidanie_tekst(sr):
    """Z180-ochered-s48: подпись ожидания для журнала выдачи: срок 'ЧЧ:ММ' → «ждёт срок ЧЧ:ММ», пауза (PAUZA_METKA…) → «ждёт: причина»."""
    sr = str(sr)
    return 'ждёт: ' + sr[len(PAUZA_METKA):] if sr.startswith(PAUZA_METKA) else f'ждёт срок {sr}'


def zhdet_srok(c, r, teper=None):
    """Z180-ochered-s29: готовая/возвращённая Z с внешним сроком в будущем не выдаётся (vzyat, vzyat_z, пул, круг выдачи). → 'ЧЧ:ММ' (самый поздний срок) или None.
    Срок — только из причины: (1) последнего освобождения (osvobodit) / возврата (vernut) и (2) последней пометки «жду» (zhdet) этого владения; поле --srok (дедлайн) и «до ЧЧ:ММ» в тексте брифа не смотрим.
    Причина должна быть внешней (vneshnee_zhdet: стенд, слово директора/владельца, сборка/влив c1, «до ЧЧ:ММ» ≥ 30 мин); срок прошёл — задача как обычно."""
    if r['sost'] not in ('gotova', 'vozvrashchena'):
        return None
    now = int(teper if teper is not None else time.time())
    last = _posl_sobytie(c, r['z'])
    kand = []
    if last and last['dejstvie'] in ('osvobozhdena', 'vozvrashchena'):
        tx = last['tekst'] or ''
        if last['dejstvie'] == 'osvobozhdena' and tx.startswith('была у '):
            tx = tx.partition('; ')[2]
        kand.append((tx, last['t'], True))
    vz = c.execute("SELECT COALESCE(MAX(id), 0) AS i FROM sobytiya WHERE z=? AND dejstvie='vzyata'", (r['z'],)).fetchone()['i']
    zh = c.execute("SELECT t, tekst FROM sobytiya WHERE z=? AND dejstvie='zhdet' AND id>? ORDER BY id DESC LIMIT 1", (r['z'], vz)).fetchone()
    if zh:
        kand.append((zh['tekst'], zh['t'], False))
    sroki = [s for tx, t, strogo in kand for s in _sroki_prichiny(tx, t, now, strogo)]
    if sroki:
        return max(sroki)[1]
    pz = pauza_prichina(c, r, now)      # Z180-ochered-s48: «жду …» без внешнего срока — пауза до razbudit
    return PAUZA_METKA + pz if pz else None


def prichina_nedostupna(c, r, teper=None, zhivye=None):
    """Z180-ochered-s54: ОДНО правило «задачу сейчас реально можно выдать» — для запаса наполнителя (R) и для порога пула. → причина, почему НЕТ (строка), или None — можно выдать.
    Не выдаётся: не готова/возвращена · приёмка (имя …-priemka[N] или задача приёмки) · пауза или внешний срок «жду» (zhdet_srok) · «для aN», где aN не жив (zhivye известны и его в них нет) ·
    возвращённая автору, которого нет среди живых окон. Зависимости: в очереди поля «зависит от» нет — незакрытые зависимости держит наполнитель до записи (ne_gotovy), в R они не попадают.
    zhivye — множество коротких имён живых окон (a3, c7) или None (неизвестно: адресата недоступным не считаем)."""
    if r['sost'] not in ('gotova', 'vozvrashchena'):
        return 'не готова'
    if PRIEMKA_RE.search(str(r['z'])) or zadacha_priemki(c, r['z']):
        return 'приёмка'
    srok = zhdet_srok(c, r, teper)
    if srok:
        return ('пауза: ' + srok[len(PAUZA_METKA):]) if srok.startswith(PAUZA_METKA) else f'ждёт срок {srok}'
    ad = adresat_zadachi(r.get('tekst'))
    ad = ad if ad and not _adres_snyat(c, r['z'], ad) else None
    if not ad:
        ad = vozvrat_chuzhomu(c, r, '-', teper)      # возвращённую сперва автору
    if ad and zhivye is not None and ad not in zhivye:
        return f'адресат {ad} недоступен'
    return None


def dostupnye_r(c, teper=None, zhivye=None, napr=None):
    """Z180-ochered-s54: [строки очереди] — независимые готовые задачи, которые реально можно выдать (prichina_nedostupna is None). R направления = их число."""
    zh = None if zhivye is None else {kto_norm(x) for x in zhivye}
    return [r for r in (dict(x) for x in c.execute("SELECT * FROM zadachi WHERE sost IN ('gotova','vozvrashchena') ORDER BY id"))
            if (napr is None or r['napr'] == int(napr)) and prichina_nedostupna(c, r, teper, zh) is None]


def dostupnye_po_napr(c, teper=None, zhivye=None):
    """Z180-ochered-s54: {напр: R} по всем направлениям (нули — тоже)."""
    res = {n: 0 for n in NAPR}
    for r in dostupnye_r(c, teper, zhivye):
        if r['napr'] in res:
            res[r['napr']] += 1
    return res


def zhivye_okna(c):
    """Z180-ochered-s54: короткие имена окон, не закрытых по последнему снимку обхода (snimki: vid<>'zakryt'); снимков нет — None (неизвестно)."""
    t = c.execute('SELECT MAX(t) FROM snimki').fetchone()[0]
    if t is None:
        return None
    return {kto_norm(r[0]) for r in c.execute("SELECT okno FROM snimki WHERE t=? AND vid<>'zakryt'", (t,))}


def zadachi_zhdut_srok(c, teper=None):
    """Z180-ochered-s29: [(Z, направление, 'ЧЧ:ММ')] готовых/возвращённых задач, которые ждут внешний срок (для строк «ждёт срок ЧЧ:ММ: Z…»)."""
    res = []
    for x in c.execute("SELECT * FROM zadachi WHERE sost IN ('gotova','vozvrashchena') ORDER BY id").fetchall():
        s = zhdet_srok(c, x, teper)
        if s:
            res.append((x['z'], x['napr'], s))
    return res


def adresat_zanyat(c, adres):
    """Z180-ochered-s31: адресат занят — у него взятая без «жду» (vzyat откажет) или предел взятых s17 (VZYATO_PREDEL_OKNA, «жду» считается)."""
    adres = kto_norm(adres)
    if c.execute("SELECT 1 FROM zadachi WHERE ispolnitel=? AND sost='vzyata' AND COALESCE(zhdet_prichina,'')=''", (adres,)).fetchone():
        return True
    return len(vzyato_okna(c, adres)) >= VZYATO_PREDEL_OKNA


def adres_vmesto(c, r, kto):
    """Z180-ochered-s31: r — приёмка с действующим адресом «для aN», N ≠ kto, и aN занят → её вправе взять другое окно (не автор — это проверяют до вызова) «вместо aN» → 'aN'; иначе None.
    «Жива ли» адресат — знает пул (otkrytye(zhivye=…)): очередь видит только занятость."""
    adres = adresat_zadachi(r['tekst'])
    if not adres or adres == kto_norm(kto) or _adres_snyat(c, r['z'], adres):
        return None
    return adres if zadacha_priemki(c, r['z']) and adresat_zanyat(c, adres) else None


def chuzhoj_adres(c, r, kto):
    """Z180-ochered-s25: «для aN» в начале текста задачи r и N ≠ kto, адрес ещё действует (адресат её не освобождал, не снята) → 'aN' (чужому окну задачу не отдаём); иначе None.
    Один источник правила для vzyat, vzyat_z, пула (otkrytye) и круга выдачи."""
    adres = adresat_zadachi(r['tekst'])      # r — dict или sqlite3.Row
    if adres and adres != kto_norm(kto) and not _adres_snyat(c, r['z'], adres) and not adres_vmesto(c, r, kto):      # s31: приёмка занятого адресата — любому не автору
        return adres
    return None


class FigmaError(OcheredError):
    """Z2414: задача «нужна Фигма» (или «для c5/c6», или приёмка такой основы) — только окнам из явного списка с Фигмой (Z2834: okna.yaml figma: да, запасной p3 p5 p13 p14 p16 p19 c5 c6); остальным нельзя (правило — raspredelenie_okon.okno_figma, один источник)."""


def _raspredelenie():
    """Модуль с признаком Фигмы (чистый, без зависимостей). Нет рядом — None: фильтр не действует (очередь не должна падать)."""
    try:
        import raspredelenie_okon as R
    except ImportError:
        return None
    return R


def figma_zadacha(c, z, tekst=None):
    """Z2414: «фигма»-задача: «НУЖНА ФИГМА» в начале текста, либо адрес «для c5/c6», либо это «<Z>-priemka[N]» основы с таким признаком. tekst — текст Z, если он уже прочитан."""
    R = _raspredelenie()
    if R is None:
        return False
    z = str(z)
    if tekst is None:
        r = c.execute('SELECT tekst FROM zadachi WHERE z=?', (z,)).fetchone()
        tekst = r['tekst'] if r else ''
    if R.figma_priznak(tekst, adresat_zadachi(tekst)):
        return True
    return figma_zadacha(c, PRIEMKA_RE.sub('', z)) if PRIEMKA_RE.search(z) else False


BEZ_FIGMY_CHASOV = 24      # Z2834: сколько часов окно, освободившее Фигма-задачу с причиной «нет записи в Фигму», считается «без Фигмы» (потом — как прежде, по списку)
NET_FIGMY_RE = re.compile(
    r'нет\s+(?:записи|доступа|прав\w*|возможности\s+(?:писать|записать|записывать))\s+(?:в|к|на)\s+фигм'      # «нет записи в Фигму», «нет доступа к Фигме»
    r'|нет\s+фигм'                                                                                              # «нет Фигмы»
    r'|фигм\w*\s+(?:не\s+(?:подключен\w*|доступн\w*|работает)|недоступн\w*)'                                     # «Фигма не подключена», «Фигма недоступна»
    r'|не\s+(?:могу|вижу|получается)\s+(?:писать|записать|записывать|работать)\s+(?:в|с)\s+фигм'                  # «не могу писать в Фигму»
    r'|нельзя\s+(?:писать|записывать)\s+в\s+фигм'                                                                # «нельзя писать в Фигму»
    r'|коннектор\w*\s+фигм\w*\s+(?:не\s|нет|отсутств|недоступн)', re.I)      # Z2834 (возврат p15): только отсутствие записи/доступа в Фигму; «жду: снимки для Фигмы, нет места на cpu1», «сделала запись в Фигму» — НЕ повод


def bez_figmy(c, kto, teper=None):
    """Z2834: окно kto само сказало, что записи в Фигму у него нет (освободило Фигма-задачу с такой причиной, событие bez_figmy) за последние BEZ_FIGMY_CHASOV ч → True: ни пул, ни vzyat, vzyat_z, vzyat_priemku Фигму ему не отдают."""
    t = int(teper if teper is not None else time.time())
    return c.execute("SELECT 1 FROM sobytiya WHERE dejstvie='bez_figmy' AND kto=? AND t>? LIMIT 1", (kto_norm(kto), t - BEZ_FIGMY_CHASOV * 3600)).fetchone() is not None


def okno_s_figmoj(c, kto, teper=None):
    """Z2834: у окна есть запись в Фигму — оно в явном списке (raspredelenie_okon.okno_figma: okna.yaml figma: да или запасной список) И не объявило «без Фигмы» (bez_figmy). Одно место решения для пула, vzyat, vzyat_z, vzyat_priemku."""
    R = _raspredelenie()
    return bool(R) and R.okno_figma(kto) and not bez_figmy(c, kto, teper)


def figma_chuzhoe(c, z, kto, tekst=None, teper=None):
    """Z2414/Z2834: задача z — «фигма», а у окна kto нет записи в Фигму (не в списке окон с Фигмой, либо само сказало «нет записи в Фигму») → ему её не отдаём (vzyat, vzyat_z, vzyat_priemku, пул)."""
    R = _raspredelenie()
    return bool(R) and not okno_s_figmoj(c, kto, teper) and figma_zadacha(c, z, tekst)      # Z3986: время решения — то же, что у dopusk_okna (teper), а не «сейчас»: окно «без Фигмы» 24 ч считается от момента вызова


def pometit_figma(c, rows):
    """Z2414: одним вызовом пометить открытые задачи пула (otkrytye) признаком r['figma'] — по нему круг выдачи (raspredelenie_okon.razreshennye_okna) отдаёт их только окнам с Фигмой."""
    for r in rows:
        r['figma'] = r['sost'] != 'vzyata' and figma_zadacha(c, r['z'], r.get('tekst') or None)
    return rows


# ── Z2534: ЕДИНАЯ функция допуска «можно ли окну kto выдать задачу zad» ───────────────────────────────────────────────────────────────────────────
# До Z2534 правило было размазано: пул (vydacha_pula.otkrytye/raspredelit) исключал для приёмки s5 только ПОСЛЕДНЕГО сдавшего, а vzyat_priemku — всех исполнителей, лимит проверяющих и Фигму;
# vzyat/vzyat_z/vzyat_priemku проверяли каждый свой набор. Из 26 отказов пула за час 17 были «проверка уже не доступна» — планировщик назначал то, что очередь отдать не могла.
# Теперь решение одно: dopusk_okna → (разрешено, КОД). Его зовут vzyat, vzyat_z, priemka_vybrat (vzyat_priemku) И планировщик пула (raspredelit(dopusk=…)).
# Чужое направление (vneshnee) и пересечение файлов — понятия круга (родное направление окна и задачи в работе этого круга): их считает raspredelenie_okon.raspredelit; «ресурсы машины» и «окно ведущего» —
# raspredelenie_okon.svobodnye (mashina_godna) — тоже до выбора окна; здесь — всё, что зависит от пары «задача × окно» и состояния очереди.
KODY_DOPUSKA = ('avtor', 'ne_okno', 'proveril', 'staryj_put', 'vozvrat', 'sama', 'figma', 'adres', 'srok', 'ne_gotova', 'aktivnaya', 'vedushchij', 'predel', 'zanyata', 'limit', 'napr', 'ne_ta_z', 'ne_udalos')


def dopusk_okna(c, zad, okno, sostoyanie=None):
    """Z2534: → (True, '') | (False, КОД из KODY_DOPUSKA). zad — строка очереди (dict/sqlite3.Row) ИЛИ сдача s5: dict(z, napr, s5=<строка priemka_ochered>) (так её даёт пул; priemka_vybrat — так же).
    sostoyanie (dict, необязателен): teper; rezhim — 'vzyat' (первая готовая), 'vzyat_z' (по имени), 'pul' (расчёт пула), 'priemka' (priemka_vybrat); sama — множество Z, освобождённых самим окном недавно (vzyat);
    vmesto — приёмка «вместо aN» (пул/vzyat_z); predel — проверять предел взятых s17 (по умолчанию True; vzyat/vzyat_z проверяют его сами позже и сами называют причину); naznacheno — [(Z, окно)] уже назначенные в ЭТОМ круге
    (для лимита проверяющих); isklyucheno — {(окно, Z)}, не удавшиеся в этом круге; napr, z — отбор priemka_vybrat; kesh — общий dict на круг (очередь s5 считается один раз).
    Порядок проверок один для всех путей; КОД — в тексте отказа пула и в тестах (одна пара (окно, задача) → один ответ во всех путях)."""
    st = sostoyanie if sostoyanie is not None else {}
    kto = kto_norm(okno)
    t = int(st['teper'] if st.get('teper') is not None else time.time())
    rezhim = st.get('rezhim', 'vzyat_z')
    zad = dict(zad)
    z = str(zad['z'])
    if (kto, z) in set(st.get('isklyucheno') or ()):
        return False, 'ne_udalos'
    kesh = st.setdefault('kesh', {})      # общий на круг/вызов: список ведущих и очередь s5 читаются один раз
    if rezhim in ('vzyat', 'pul'):
        if 'vedushchie' not in kesh:
            kesh['vedushchie'] = vedushchie_okna()
        if kto in kesh['vedushchie']:
            return False, 'vedushchij'
    x = zad.get('s5')
    if x is not None:      # ── сдача на проверку (s5) ──
        if _tablica_est(c) and c.execute("SELECT 1 FROM priemka_proverka WHERE status='aktivna' AND proveryayushchij=?", (kto,)).fetchone():
            return False, 'aktivnaya'
        if kto in set(x.get('ispolniteli') or ()):
            return False, 'avtor'
        if x.get('proveryayushchij'):
            return False, 'zanyata'
        if kto in okna_ne_vydavat_s5(c, x, t):      # Z2715: давшее вердикт/освобождённое по ЭТОЙ версии сдачи окно и пара в карантине пула — повторно не выдаём (то же условие, что у обычных Z и приёмок-задач)
            return False, 'proveril'
        if (st.get('napr') is not None and str(x['napr']) != str(st['napr'])):
            return False, 'napr'
        if st.get('z') is not None and x['z'] != st['z']:
            return False, 'ne_ta_z'
        if figma_chuzhoe(c, x['z'], kto, None, t):
            return False, 'figma'
        if 'limit' not in kesh:      # лимит проверяющих по очереди сдач: считается один раз на круг/вызов
            kesh['limit'] = priemka_aktivno_limit(c, st.get('spisok_s5'))
        aktivno, limit = kesh['limit']
        uzhe = sum(1 for zn, _k in (st.get('naznacheno') or ()) if str(zn).endswith('-priemka') or zn == x['z'])      # назначенные в этом круге сдачи s5 тоже занимают место проверяющих
        if aktivno + uzhe >= limit:
            return False, 'limit'
        return True, ''
    # ── обычная задача ──
    if c.execute("SELECT 1 FROM zadachi WHERE ispolnitel=? AND sost='vzyata' AND COALESCE(zhdet_prichina,'')=''", (kto,)).fetchone():
        return False, 'aktivnaya'      # у окна уже есть активная взятая (vzyat/vzyat_z отказывают исключением раньше; пул такое окно в расчёт не берёт)
    if zad.get('sost') not in ('gotova', 'vozvrashchena'):
        return False, 'ne_gotova'
    avt = avtory_priemki(c, z)
    if kto in avt:
        return False, ('ne_okno' if kto in ne_okna_iz_teksta(zad.get('tekst')) else 'avtor')      # сдавший задачу/названную в тексте Z — или «не pN» из текста приёмки (Z2469)
    if proverka_starym_putem_dlya_karty(c, z):      # Z3560: у сдачи, на которую заведена карточка «<Z>-priemka[N]», проверка уже взята/закрыта старым путём (priemka-vzyata) — один путь на версию, НИКОМУ не выдаём
        return False, 'staryj_put'
    if kto in proverivshie_okna(c, z, t):      # Z2715: ОДНО условие для vzyat, vzyat_z, vzyat_priemku и пула — пара (окно, Z) после вердикта/освобождения этим окном или в карантине пула не выдаётся
        return False, 'proveril'
    if vozvrat_chuzhomu(c, zad, kto, t):
        return False, 'vozvrat'
    if z in set(st.get('sama') or ()):
        return False, 'sama'
    if st.get('osvob_min') is None and 'osvob_min' not in kesh:      # Z3365: срок запрета — из конфига пула (раз на круг/вызов); пул и vzyat его не знают по-разному
        kesh['osvob_min'] = osvob_zapret_min_konf()
    nazad = osvob_nazad(c, z, kto, t, st['osvob_min'] if st.get('osvob_min') is not None else kesh['osvob_min'])
    if nazad is not None:      # Z3365: ОДНО условие для vzyat и пула — окно само освободило эту Z менее OSVOB_ZAPRET_MIN мин назад → другому окну; ручной выдаче (vzyat_z не от пула) — только предупреждение (prichiny)
        if st.get('prichiny') is not None:
            st['prichiny'][(kto, z)] = nazad
        if st.get('osvob_zapret', rezhim in ('vzyat', 'pul')):
            return False, 'sama'
    if figma_chuzhoe(c, z, kto, zad.get('tekst'), t):
        return False, 'figma'
    if not (st.get('vmesto') or zad.get('vmesto')) and chuzhoj_adres(c, zad, kto):
        return False, 'adres'
    if zhdet_srok(c, zad, t):
        return False, 'srok'
    if st.get('predel', True):
        try:
            _predel_vzyatyh(c, kto, z, t)
        except PredelVzyatyhError:
            return False, 'predel'
    return True, ''


def osvob_nazad(c, z, kto, t, minuty=None):
    """Z3365 (слово директора 21:58; p18 отпустила Z3201 в 21:46, круг пула 21:50 выдал её той же p18): → сколько минут назад (целых, ≥ 0) окно kto САМО освободило задачу z, если это было за последние
    minuty мин (по умолчанию OSVOB_ZAPRET_MIN); иначе None. Считается только `osvobozhdena` с kto=это окно (когда задачу у окна забрал обход/директор/ведущий, окно не виновато — как в proverivshie_okna);
    освобождение с причиной «жду …» (osvobodit --zhdet, выдача-ПАУЗА) не считается: задача остаётся у окна в ожидании. minuty ≤ 0 — запрет выключен."""
    kto = kto_norm(kto)
    m = OSVOB_ZAPRET_MIN if minuty is None else minuty
    if not kto or not m or m <= 0:
        return None
    # Z3953: освобождение ДО последнего возврата (vernut) — прошлая попытка; новую (после CHANGES) окно брать может — и в vzyat, и в пуле (одно условие)
    for e in c.execute("SELECT t, tekst FROM sobytiya WHERE z=? AND dejstvie='osvobozhdena' AND kto=? AND t>=? AND t<=? "
                       "AND id > COALESCE((SELECT MAX(v.id) FROM sobytiya v WHERE v.z=? AND v.dejstvie='vozvrashchena'), 0) ORDER BY id DESC", (str(z), kto, t - m * 60, t, str(z))):
        tx = str(e['tekst'] or '')
        prichina = tx.split('; ', 1)[1] if tx.startswith('была у ') and '; ' in tx else tx      # текст события: «была у <окно>; <причина>» (osvobodit)
        if PAUZA_ZHDU_RE.match(prichina):
            continue
        return max(0, int(t - e['t']) // 60)
    return None


def osvob_zapret_min_konf():
    """Z3365: срок запрета «окну не выдавать Z, которую оно само освободило» из конфига пула (osvob_zapret_min); нет модуля/файла/конфиг не принят — OSVOB_ZAPRET_MIN (запрет не слабее)."""
    R = _raspredelenie()
    try:
        konf, _p = R.chitat_konfig() if R is not None else (None, '')
    except Exception:
        konf = None
    return konf.get('osvob_zapret_min', OSVOB_ZAPRET_MIN) if konf else OSVOB_ZAPRET_MIN


def _petlya_pauza(c, kto, t):
    """→ (секунд паузы, последняя освобождённая Z): паузa PETLYA_PAUZA_MIN мин после ПЕРВОЙ же тройки освобождений окном kto в пределах PETLYA_OKNO_S сек; 0 — паузы нет.
    Считаются только освобождения самим окном (kto=окно); освобождения обходом и директором (kto=obhod/…) окно не штрафуют."""
    rows = c.execute("SELECT t, z FROM sobytiya WHERE dejstvie='osvobozhdena' AND kto=? AND t>=? ORDER BY t, id", (kto, t - PETLYA_PAUZA_MIN * 60 - PETLYA_OKNO_S)).fetchall()
    konec, zz = 0, ''
    for i in range(PETLYA_N - 1, len(rows)):
        if rows[i]['t'] - rows[i - PETLYA_N + 1]['t'] <= PETLYA_OKNO_S and rows[i]['t'] + PETLYA_PAUZA_MIN * 60 > konec:
            konec, zz = rows[i]['t'] + PETLYA_PAUZA_MIN * 60, rows[i]['z']
    return max(0, konec - t), zz


class VedushchijError(OcheredError):
    """Z180-ochered-s39: ведущий не берёт задачи из очереди без имени Z (vzyat): его дело — расписать шаги и принять вердикты."""


def vedushchie_okna():
    """Z180-ochered-s39: короткие имена окон-ведущих ('r12', 'c1') — ОДИН источник с пулом: obhod_rabochie.vedushchie() (sessii.tsv) и korotkoe(). Нет файла/сбой — пусто
    (очередь не должна падать из-за списка: тогда vzyat работает как раньше)."""
    try:
        import obhod_rabochie as O
        return {O.korotkoe(ok) for _m, ok in O.vedushchie().values()}
    except Exception:      # noqa: BLE001
        return set()


def eto_vedushchij(kto):
    return kto_norm(kto) in vedushchie_okna()


class PropuskError(OcheredError):
    """Z180-ochered-s50: окно машины из pinok-propusk.txt задач не берёт (слово владельца/директора), кроме ведущих."""


def mashina_okna_v_propuske(kto, put_propusk=None, put_okna=None):
    """Z180-ochered-s50 (владелец 31.12: пропуск algor постоянный, а окна a9, a10, a12, a13, a15 после снятия лимита взяли 5 задач вручную): имя МАШИНЫ окна kto, если она в
    pinok-propusk.txt (первое слово строки — машина) и окно не ведущий; иначе None. Машина окна — из okna.yaml (короткое имя окна → машина). Не знаем машину (нет карты, окна нет в карте, одно имя
    на двух машинах и не все в пропуске) или не удалось прочитать — None: очередь работает как раньше. Условие «в пропуске, кроме ведущих» — obhod_rabochie.okno_v_propuske, общее с s49 (три сторожа)."""
    kto = kto_norm(kto)
    try:
        import obhod_rabochie as O
        propusk = O.propuskaemye_mashiny(put_propusk)
        if not propusk or eto_vedushchij(kto):
            return None
        karta = O.okna_yaml(put_okna)
        mashiny = sorted({m for (m, ok) in (karta or {}) if ok == kto})
        if not mashiny:
            return None
        v = [m for m in mashiny if O.okno_v_propuske(m, kto, propusk, karta)]      # ведущих по okna.yaml исключает само условие s49
        return v[0] if v and len(v) == len(mashiny) else None
    except Exception:      # noqa: BLE001 — очередь не должна падать из-за чтения списков
        return None


def _otkaz_propusk(kto):
    m = mashina_okna_v_propuske(kto)
    if m:
        raise PropuskError(f'{kto_norm(kto)}: окно машины {m} в пропуске — задач не берёт (слово владельца/директора; pinok-propusk.txt)')


VEDUSHCHIJ_VZYAL = 'vedushchij_vzyal'      # Z180-ochered-s39: событие — ведущий взял задачу ПО ИМЕНИ (vzyat_z); обход пишет в ХОД «ведущий <окно> взял по имени <Z>»


KOPII_KESH_S = 60      # Z4368: ответ pakardev про запрет копий держим на круг выдачи (пул берёт подряд десятки окон) — не чаще одного ssh в минуту
KOPII_HOD_MIN = 30     # Z4368: строку «запрет копий не проверен» в ХОД — не чаще раза в 30 мин
KOPII_NE_PROVEREN = 'kopii_ne_proveren'
BEZ_KOPII = 'bez_kopii'
_kopii_kesh = {}


def _zapret_kopij(t):
    """Z4368: ЕДИНСТВЕННОЕ место, где выдача спрашивает pakardev про запрет новых копий (ssh ≤5 с, кеш KOPII_KESH_S). → (True|False|None, причина); None — не проверен (fail-open)."""
    if os.environ.get('OCHERED_KOPII_OFF'):      # выключатель (директор/тесты): не спрашивать pakardev, считать «запрета нет»
        return False, ''
    k = _kopii_kesh.get('v')
    if k and 0 <= t - k[0] < KOPII_KESH_S:
        return k[1], k[2]
    try:
        import kopii_ochered as KO
        zapret, prichina = KO.zapret_udalenno()
    except Exception as e:      # noqa: BLE001 — выдачу не валим никогда
        zapret, prichina = None, f'проверка не запустилась: {type(e).__name__}'
    _kopii_kesh['v'] = (t, zapret, prichina)
    return zapret, prichina


def _pometka_kopii(c, res, kto, t):
    """Z4368: после взятия (вне транзакции взятия) — запрет новых копий на pakardev → пометка в ТЕКСТЕ выдачи (в начале: тексты режутся по длине) и событие bez_kopii;
    не проверен → выдача идёт (fail-open), res['kopii_stroka'] — «❗ запрет копий не проверен…» для ХОД, не чаще раза в KOPII_HOD_MIN мин. В БД текст задачи не меняется."""
    zapret, prichina = _zapret_kopij(t)
    if zapret:
        import kopii_ochered as KO
        res['tekst'] = f'{KO.ZAPRET_POMETKA} · {res.get("tekst") or ""}'.rstrip(' ·')
        res['bez_novoj_kopii'] = True
        with _Tx(c):
            _log(c, t, res['z'], res['napr'], kto, BEZ_KOPII, KO.ZAPRET_POMETKA)
    elif zapret is None:
        with _Tx(c):
            if not c.execute('SELECT 1 FROM sobytiya WHERE dejstvie=? AND t>? LIMIT 1', (KOPII_NE_PROVEREN, t - KOPII_HOD_MIN * 60)).fetchone():
                stroka = f'❗ запрет копий не проверен: {prichina}'
                _log(c, t, res['z'], res['napr'], kto, KOPII_NE_PROVEREN, stroka)
                res['kopii_stroka'] = stroka
    return res


def vzyat(c, kto, napr=None, teper=None, metka='', kopii=False):
    """Рабочий берёт следующую готовую (или возвращённую) задачу СВОЕГО направления (--napr обязателен: чужое направление не берём); неделимо. Своя взятая без пометки «жду» — сначала её (отказ).
    → задача (dict; у возвращённой — причина в поле vozvrat) или None, если брать нечего."""
    t = int(teper if teper is not None else time.time())
    kto = kto_norm(kto)
    if not kto:
        raise OcheredError("укажи --kto (своё окно, например a8)")
    if not napr or not str(napr).isdigit() or int(napr) not in NAPR:
        raise OcheredError("укажи --napr N (своё направление 1–7): без него берётся чужое")
    if eto_vedushchij(kto):      # Z180-ochered-s39: ведущий берёт по имени (vzyat_z), из очереди «первую готовую» — нет
        raise VedushchijError(f'{kto}: ведущий — распиши ≥3 шага в план / прими вердикты (prinyat/vernut); vzyat без имени задачи ведущему не выдаётся '
                              '(свой пункт по имени закрепляет директор или ведущий — vzyat_z)')
    _otkaz_propusk(kto)      # Z180-ochered-s50: окно машины из пропуска задач не берёт
    pauza = 0
    with _Tx(c):
        pauza, zz = _petlya_pauza(c, kto, t)
        if pauza:      # (2) петля: отказ; событие «petlya» — чтобы обход написал ведущему (не чаще раза в 30 мин на окно); пишем внутри транзакции, исключение — после неё (иначе откат стёр бы запись)
            if not c.execute("SELECT 1 FROM sobytiya WHERE dejstvie='petlya' AND kto=? AND t>?", (kto, t - PETLYA_ZHURNAL_MIN * 60)).fetchone():
                _log(c, t, zz, int(napr), kto, 'petlya', f'{PETLYA_N}+ освобождений за {PETLYA_OKNO_S // 60} мин; пауза {PETLYA_PAUZA_MIN} мин')
        else:
            svoi = c.execute("SELECT z FROM zadachi WHERE ispolnitel=? AND sost='vzyata' AND COALESCE(zhdet_prichina,'')=''", (kto,)).fetchall()
            if svoi:
                raise UzheVzyataError(f'{kto}: уже взята {svoi[0]["z"]} — сначала сдай её (sdat) или пометь ожидание (zhdet)')
            kand = c.execute("SELECT * FROM zadachi WHERE sost IN ('gotova','vozvrashchena') AND napr=? ORDER BY prioritet, id", (int(napr),)).fetchall()
            kand = sorted(kand, key=lambda x: 0 if x['sost'] == 'vozvrashchena' and _byvshij(c, x['z']) == kto else 1)      # Z180-ochered-s32: возвращённую сперва её автору, раньше прочих (порядок прочих прежний)

            figma_propushena = []
            st_dopusk = dict(teper=t, rezhim='vzyat', predel=False)      # (1) «своя освобождённая» — внутри dopusk_okna (Z3365: одно условие с пулом)      # один dict на вызов — кеш списка ведущих общий

            def mozhno(x):      # Z2534: решение — единая dopusk_okna (автор/«не pN», возврат, своя освобождённая, срок, Фигма, чужой адрес); предел s17 проверяется ниже, после выбора
                ok, kod = dopusk_okna(c, x, kto, st_dopusk)
                if kod == 'figma':      # Z2414: «нужна Фигма» — окну без Фигмы нельзя
                    figma_propushena.append(x['z'])
                return ok
            r = next((x for x in kand if mozhno(x)), None)
            if not r:
                if figma_propushena:      # Z2414: другой работы нет, а «фигма»-задачи окну не положены — явный отказ, а не «очередь пуста»
                    raise FigmaError(f'{kto}: {_raspredelenie().FIGMA_OTKAZ} ({", ".join(figma_propushena[:3])}); своих не-Фигма задач в направлении {napr} нет')
                return None
            _predel_vzyatyh(c, kto, r['z'], t)      # Z180-ochered-s17: предел взятых на окно — после выбора задачи, до UPDATE
            vm = adres_vmesto(c, r, kto)
            n = _vzyat_stroku(c, kto, r['id'], t)
            if n != 1:
                return None
            _log(c, t, r['z'], r['napr'], kto, 'vzyata', metka)
            if vm:
                _log(c, t, r['z'], r['napr'], kto, 'vmesto', f'вместо {vm}')      # Z180-ochered-s31: обход пишет в ХОД «вместо aN»
    if pauza:
        raise PetlyaError(f'{kto}: петля: пауза {PETLYA_PAUZA_MIN} мин (ещё {-(-pauza // 60)} мин) — {PETLYA_N} и более освобождений за {PETLYA_OKNO_S // 60} мин; '
                          'не бери и не освобождай по кругу: чужая задача «для aN» — оставь её адресату и возьми следующую свою, нет своей — сообщи ведущему')
    res = dict(_zadacha(c, r['z']))
    return _pometka_kopii(c, res, kto, t) if kopii else res      # Z4368


def _vzyat_stroku(c, kto, id_, t):
    """Один UPDATE: задача → «взята» окном kto, только если ещё готова/возвращена; уникальный индекс не даёт второй активной у окна (→ UzheVzyataError)."""
    try:
        return c.execute("UPDATE zadachi SET sost='vzyata', ispolnitel=?, shag_t=?, shag='взята', zhdet_prichina=NULL WHERE id=? AND sost IN ('gotova','vozvrashchena')", (kto, t, id_)).rowcount
    except sqlite3.IntegrityError:
        raise UzheVzyataError(f'{kto}: уже взята другая задача — сначала сдай её (sdat) или пометь ожидание (zhdet)') from None


def vzyat_z(c, kto, z, teper=None, metka='', vmesto=None, kopii=False):
    """Закрепить КОНКРЕТНУЮ готовую задачу за окном одной транзакцией (общий пул окон: решает расчёт, а не «первая в направлении»). → задача | None (её уже взяли или она не готова).
    Окно с взятой без «жду» — UzheVzyataError; двойной выдачи быть не может: UPDATE срабатывает только из gotova/vozvrashchena, у окна — уникальный индекс."""
    t = int(teper if teper is not None else time.time())
    kto = kto_norm(kto)
    if not kto:
        raise OcheredError('укажи --kto (своё окно, например a8)')
    _otkaz_propusk(kto)      # Z180-ochered-s50: окно машины из пропуска задач не берёт (ведущие — как раньше)
    with _Tx(c):
        svoi = c.execute("SELECT z FROM zadachi WHERE ispolnitel=? AND sost='vzyata' AND COALESCE(zhdet_prichina,'')=''", (kto,)).fetchall()
        if svoi:
            raise UzheVzyataError(f'{kto}: уже взята {svoi[0]["z"]} — сначала сдай её (sdat) или пометь ожидание (zhdet)')
        r = _zadacha(c, z)
        if r['sost'] not in ('gotova', 'vozvrashchena'):
            return None
        prichiny = {}
        ok, kod = dopusk_okna(c, r, kto, dict(teper=t, rezhim='vzyat_z', vmesto=vmesto, predel=False, prichiny=prichiny, osvob_zapret=metka == METKA_VYDACHA))      # Z2534: одно решение с пулом и vzyat (автор/«не pN», возврат, Фигма, чужой адрес, срок); Z3365: «сама освободила» — отказ только выдаче кодом (метка пула), ручной — предупреждение
        if not ok:
            if kod == 'figma':
                raise FigmaError(f'{kto}: {_raspredelenie().FIGMA_OTKAZ} ({r["z"]})')      # Z2414: чужому окну — отказ, задача остаётся готовой
            return None      # остальное — задача остаётся готовой/возвращённой (s3, s25, s29, s32)
        vm = kto_norm(vmesto) if vmesto else adres_vmesto(c, r, kto)      # s31: пул сам решил «вместо aN» (адресат не жив/занят) либо адресат занят в очереди
        _predel_vzyatyh(c, kto, r['z'], t)
        if _vzyat_stroku(c, kto, r['id'], t) != 1:
            return None
        _log(c, t, r['z'], r['napr'], kto, 'vzyata', metka)
        if vm:
            _log(c, t, r['z'], r['napr'], kto, 'vmesto', f'вместо {vm}')
        if metka != METKA_VYDACHA and eto_vedushchij(kto):      # Z180-ochered-s39: ведущий взял по имени — след для строки в ХОД (рабочему — нет)
            _log(c, t, r['z'], r['napr'], kto, VEDUSHCHIJ_VZYAL, f'ведущий {kto} взял по имени {r["z"]}')
    res = dict(_zadacha(c, r['z']))
    if (kto, r['z']) in prichiny:      # Z3365: ручная выдача не блокируется — строка-предупреждение (её видно в ответе vzyat_z)
        res['preduprezhdenie'] = f'{r["z"]} освобождена этим окном {prichiny[(kto, r["z"])]} мин назад — выдано вручную, пул так не выдаёт'
    return _pometka_kopii(c, res, kto, t) if kopii else res      # Z4368


def _svoya(c, z, kto, sost):
    kto = kto_norm(kto)
    r = _zadacha(c, z)
    if r['sost'] != sost:
        raise OcheredError(f'{z}: сейчас «{r["sost"]}», а нужно «{sost}»')
    if not kto:
        raise OcheredError("укажи --kto (своё окно: без него не видно, кто пишет)")
    if sost == 'vzyata' and r['ispolnitel'] != kto:
        raise OcheredError(f'{z}: её ведёт {r["ispolnitel"]}, а не {kto}')
    if sost == 'na_priemke' and r['ispolnitel'] == kto:
        raise OcheredError(f'{z}: принимает не исполнитель — {kto} её сдавал(а), нужен приёмщик')
    return r


def shag(c, z, kto, tekst, teper=None):
    t = int(teper if teper is not None else time.time())
    with _Tx(c):
        r = _svoya(c, z, kto, 'vzyata')
        c.execute('UPDATE zadachi SET shag_t=?, shag=? WHERE id=?', (t, tekst, r['id']))
        _log(c, t, z, r['napr'], kto, 'shag', tekst)


def posl_shag(c, z):
    """Z180-ochered-s52: последний shag по Z из ЖУРНАЛА (sobytiya) — он не стирается ни освобождением, ни повторным взятием (поле zadachi.shag — статус «взята/освобождена…»). → dict(kto, t, tekst) | None."""
    r = c.execute("SELECT t, kto, tekst FROM sobytiya WHERE z=? AND dejstvie='shag' ORDER BY id DESC LIMIT 1", (str(z),)).fetchone()
    return dict(kto=r['kto'], t=r['t'], tekst=r['tekst'] or '') if r else None


def stroka_kontekst(c, z):
    """Z180-ochered-s52: строка для нового исполнителя рядом с брифом — «последний шаг (кто, ДД.ММ ЧЧ:ММ): текст»; шагов не было — пусто."""
    p = posl_shag(c, z)
    if not p:
        return ''
    vr = datetime.datetime.fromtimestamp(p['t'], ZoneInfo('Europe/London')).strftime('%d.%m %H:%M')
    return f'последний шаг ({kto_norm(p["kto"])}, {vr} Лондон): {p["tekst"]}'


def trebuetsya_shag(c, z, kto, chto, teper=None):
    """Z180-ochered-s52: перед «жду» и перед освобождением СВОЕЙ взятой задачи окно обязано записать shag (что сделано, где результат, что дальше): иначе новый исполнитель начинает с нуля.
    Нет задачи/не взята/чужая (освобождает ведущий, обход) или взята меньше SHAG_OBYAZ_MIN мин назад — не требуем; шаг после последнего взятия есть — ок. Иначе OcheredError."""
    t = int(teper if teper is not None else time.time())
    r = c.execute('SELECT sost, ispolnitel FROM zadachi WHERE z=?', (str(z),)).fetchone()
    if not r or r['sost'] != 'vzyata' or kto_norm(r['ispolnitel']) != kto_norm(kto):
        return
    vz = c.execute("SELECT id, t FROM sobytiya WHERE z=? AND dejstvie='vzyata' ORDER BY id DESC LIMIT 1", (str(z),)).fetchone()
    if not vz or t - int(vz['t']) < SHAG_OBYAZ_MIN * 60:
        return
    if c.execute("SELECT 1 FROM sobytiya WHERE z=? AND dejstvie='shag' AND id>? LIMIT 1", (str(z), vz['id'])).fetchone():
        return
    raise OcheredError(f'{z}: перед {chto} запиши шаг — что сделано, где лежит результат, что делать дальше: ochered-rabochih shag {z} --kto {kto_norm(kto)} ТЕКСТ '
                       f'(новый исполнитель увидит его рядом с брифом). Задача у тебя {(t - int(vz["t"])) // 60} мин, шагов с взятия нет')


def zhdet(c, z, kto, prichina, teper=None):
    """Пометить, чего ждёт взятая задача (фон, проверка); пустая причина — снять. Пока причина есть, рабочий может взять другую."""
    t = int(teper if teper is not None else time.time())
    with _Tx(c):
        r = _svoya(c, z, kto, 'vzyata')
        try:
            c.execute('UPDATE zadachi SET zhdet_prichina=?, shag_t=? WHERE id=?', (prichina or None, t, r['id']))
        except sqlite3.IntegrityError:      # снимаем «жду», а у окна уже взята другая активная
            raise OcheredError(f'{kto_norm(kto)}: у окна уже взята другая задача без «жду» — ожидание {z} не снято; сначала сдай ту') from None
        _log(c, t, z, r['napr'], kto, 'zhdet', prichina)


VOZVRAT_AVTORU_MIN = 30      # Z180-ochered-s32: возвращённую задачу столько минут держим для её автора, потом — любому из направления


def _byvshij(c, z):
    """Кого освободили последним (если задачу после этого никто не взял): из журнала «была у a5; …».
    Z180-ochered-s32: после возврата приёмщиком (vernut; ispolnitel пуст) — тот, кто её СДАЛ последним (событие sdana): автор возврата."""
    r = c.execute("SELECT dejstvie, tekst FROM sobytiya WHERE z=? AND dejstvie!=? ORDER BY id DESC LIMIT 1", (z, DEJSTVIE_RAZBUDIL)).fetchone()      # s48: снятие паузы «прежнего» не стирает
    if r and r['dejstvie'] == 'osvobozhdena' and (r['tekst'] or '').startswith('была у '):
        return kto_norm((r['tekst'] or '')[7:].split(';')[0])
    if r and r['dejstvie'] == 'vozvrashchena':
        s = c.execute("SELECT kto FROM sobytiya WHERE z=? AND dejstvie='sdana' ORDER BY id DESC LIMIT 1", (z,)).fetchone()
        return kto_norm(s['kto']) if s and s['kto'] else None
    return None


def vozvrat_chuzhomu(c, r, kto, teper=None):
    """Z180-ochered-s32: r — возвращённая задача (sost='vozvrashchena'), с возврата прошло < VOZVRAT_AVTORU_MIN мин, её автор ≠ kto → 'aN' (чужому окну пока не отдаём: сперва автору); иначе None.
    Один источник правила для vzyat, vzyat_z, пула (otkrytye) и круга выдачи."""
    if r['sost'] != 'vozvrashchena':
        return None
    ev = c.execute("SELECT t, dejstvie FROM sobytiya WHERE z=? ORDER BY id DESC LIMIT 1", (r['z'],)).fetchone()
    if not ev or ev['dejstvie'] != 'vozvrashchena':
        return None
    now = int(teper if teper is not None else time.time())
    if now - int(ev['t'] or 0) >= VOZVRAT_AVTORU_MIN * 60:
        return None
    a = _byvshij(c, r['z'])
    return a if a and a != kto_norm(kto) else None


def sdat(c, z, kto, rezultat, teper=None):
    """Рабочий сдаёт взятую задачу: «на приёмке». Принятой она не считается — это решает приёмщик.
    Если задачу освободили (osvobodit), а прежний исполнитель всё же доделал и задачу ещё никто не взял — его сдача принимается (результат не пропадает)."""
    t = int(teper if teper is not None else time.time())
    with _Tx(c):
        r0 = _zadacha(c, z)
        vosstanov = r0['sost'] in ('gotova', 'vozvrashchena') and kto_norm(kto) and _byvshij(c, z) == kto_norm(kto)      # s32: и возвращённую (vernut) прежний исполнитель сдаёт сам      # освободили, но он всё же доделал: без промежуточной «взята» (индекс окна не помешает)
        r = r0 if vosstanov else _svoya(c, z, kto, 'vzyata')
        c.execute("UPDATE zadachi SET sost='na_priemke', ispolnitel=COALESCE(?, ispolnitel), rezultat=?, shag_t=?, shag='сдана', zhdet_prichina=NULL, vozvrat=NULL WHERE id=?", (kto_norm(kto) if vosstanov else None, rezultat, t, r['id']))
        _log(c, t, z, r['napr'], kto, 'sdana', rezultat)


def stroka_rezultata(kto, napr, itog, z=None, srok='', prichina=''):
    """Z180-ochered-s15 (Astra по выдаче 30.12, §5): итог обращения окна к очереди — ОДНА строка для ХОД окна. «Принято, жду» результатом очереди не считается:
    ровно три исхода — «Z взята», «очередь пуста», «отказ: причина»."""
    kto = kto_norm(kto)
    if itog == 'vzyata':
        return f'{kto} → ВЗЯЛ {z} (напр {napr}) из очереди · срок {srok or "—"}'
    if itog == 'pusto':
        return f'{kto} → очередь пуста (напр {napr}) — работу не придумываем'
    return f'{kto} → отказ очереди (напр {napr}): {prichina}'


def sdat_i_vzyat(c, z, kto, rezultat, napr=None, teper=None):
    """Z180-ochered-s15: после сдачи окно САМО сразу берёт следующую (без 10 мин простоя и текстового пинка): sdat → vzyat в одном вызове.
    Сдача записывается всегда, если она допустима (ошибка sdat — исключение, ничего не берётся); следующая берётся из направления napr (по умолчанию — направление сданной).
    Двойного vzyat нет: у окна уже взятая без «жду» → отказ с причиной (индекс u_okno_aktivnaya и проверка в vzyat).
    → dict(z, napr, itog 'vzyata'|'pusto'|'otkaz', zadacha | None, prichina, stroka)."""
    t = int(teper if teper is not None else time.time())
    sdat(c, z, kto, rezultat, teper=t)
    n = str(napr) if napr else str(_zadacha(c, z)['napr'])
    zad, prichina, itog = None, '', 'pusto'
    try:
        zad = vzyat(c, kto, napr=n, teper=t, kopii=True)
        itog = 'vzyata' if zad else 'pusto'
    except OcheredError as e:      # UzheVzyataError — тоже OcheredError: окно с активной задачей; чужое/неверное направление — «укажи --napr N»
        itog, prichina = 'otkaz', str(e)
    return dict(z=z, napr=n, itog=itog, zadacha=zad, prichina=prichina,
                stroka=stroka_rezultata(kto, n, itog, z=(zad or {}).get('z'), srok=(zad or {}).get('srok') or '', prichina=prichina))


DEJSTVIE_ZAKRYTA = 'priemka-zakryta'      # Z180-ochered-s46b: событие закрытия «<Z>-priemka*» кодом (не 'prinyata': счётчик «принято» в metriki считает работу, а не закрытую бухгалтерию)
KTO_AVTOZAKRYTIE = 'avto-priemka'


def priemki_osnovy(c, z):
    """Z180-ochered-s46b: задачи приёмки «<z>-priemka[N]», чья основа — именно z (приёмка обхода или заведённая вручную с «[приёмка]»; задача с похожим именем без признака приёмки не в счёте)."""
    return [r for r in c.execute("SELECT * FROM zadachi WHERE z LIKE ? ORDER BY id", (str(z) + '-priemka%',))
            if PRIEMKA_RE.sub('', r['z']) == str(z) and zadacha_priemki(c, r['z'])]


def _zakryt_priemku(c, r, kto, prichina, t):
    """Закрывает сданную задачу приёмки (r — её строка; na_priemke → prinyata), основа которой принята. Неначатую (gotova) снимает прежний механизм обхода (priemka_zadachami: «исходная уже prinyata»),
    взятую, возвращённую, принятую и снятую не трогает. Строка не стирается; событие 'priemka-zakryta' (кто, причина, когда). → 'prinyata' | None. Вызывать внутри транзакции."""
    if r['sost'] != 'na_priemke':
        return None
    c.execute("UPDATE zadachi SET sost='prinyata', shag_t=?, shag='принята (основа принята)', vozvrat=NULL WHERE id=? AND sost='na_priemke'", (t, r['id']))
    _log(c, t, r['z'], r['napr'], kto, DEJSTVIE_ZAKRYTA, f'prinyata: {prichina}')
    return 'prinyata'


def stroka_zakrytiya(kto, osnova, zakryto):
    """Строка в ХОД о закрытых приёмках (одна на задачу)."""
    return [f'{kto_norm(kto)} → {x["z"]} закрыта кодом ({"принята" if x["itog"] == "prinyata" else "снята"}): основа {osnova} принята' for x in zakryto]


def prinyat(c, z, kto, teper=None, proverka=None):
    """Принимает сданную задачу. Z180-ochered-s46b: заодно закрывает её задачи приёмки «<z>-priemka*» (сданная → prinyata; неначатую снимает обход, как раньше; взятая/возвращённая — не трогает), строка в sobytiya на каждую.
    s53: proverka(c, строка задачи) — необязательная проверка ВНУТРИ транзакции (автоприём перечитывает версию/вердикты/CR); OcheredError из неё откатывает принятие.
    → [dict(z, itog)] закрытых приёмок (для строки в ХОД)."""
    t = int(teper if teper is not None else time.time())
    zakryto = []
    with _Tx(c):
        r = _svoya(c, z, kto, 'na_priemke')
        if proverka is not None:
            proverka(c, r)
        c.execute("UPDATE zadachi SET sost='prinyata', shag_t=?, shag='принята', vozvrat=NULL WHERE id=?", (t, r['id']))
        _log(c, t, z, r['napr'], kto, 'prinyata')
        ochered = [z]      # приёмка приёмки («Z1-priemka-priemka») закрывается вместе с закрытой приёмкой, не раньше
        while ochered:
            for p in priemki_osnovy(c, ochered.pop(0)):
                itog = _zakryt_priemku(c, p, KTO_AVTOZAKRYTIE, f'основа {z} принята ({kto_norm(kto)})', t)
                if itog:
                    zakryto.append(dict(z=p['z'], itog=itog))
                    ochered.append(p['z'])
    return zakryto


# --- Z180-ochered-s46b: РАЗОВАЯ уборка висящих приёмок: «<Z>-priemka*» в na_priemke, а основа <Z> уже prinyata ------------------------------------------------------------------
RE_VERDIKT_REZULTATA = re.compile(r'^\W*(PASS|CHANGES)', re.I)


def verdikt_osnovy(c, osnova, priemka):
    """PASS | CR | '' для строки уборки: из результата сдачи самой приёмки («PASS …» / «CHANGES REQUIRED …») и из закрытых вердиктов проверки основы (priemka_proverka). Любой CHANGES → CR
    (осторожно: основу приняли поверх возврата — такие уборка по умолчанию не трогает); иначе есть PASS → PASS; нет ничего → ''."""
    itogi = set()
    m = RE_VERDIKT_REZULTATA.match(str(priemka['rezultat'] or ''))
    if m:
        itogi.add(m.group(1).upper())
    if _tablica_est(c):
        for p in c.execute("SELECT verdikt FROM priemka_proverka WHERE z=? AND verdikt IS NOT NULL", (osnova,)):
            try:
                itogi.add(str(json.loads(p['verdikt']).get('itog', '')).upper())
            except (ValueError, AttributeError):
                pass
    return 'CR' if 'CHANGES' in itogi else 'PASS' if 'PASS' in itogi else ''


def uborka_spisok(c):
    """Висящие приёмки: задача приёмки в na_priemke, основа в prinyata. → [dict(priemka, osnova, kem, kogda, verdikt)] — кем и когда принята основа; только чтение."""
    out = []
    for r in c.execute("SELECT * FROM zadachi WHERE sost='na_priemke' ORDER BY id").fetchall():
        if not zadacha_priemki(c, r['z']):
            continue
        osn = PRIEMKA_RE.sub('', r['z'])
        b = c.execute('SELECT * FROM zadachi WHERE z=?', (osn,)).fetchone()
        if not b or b['sost'] != 'prinyata':
            continue
        ev = c.execute("SELECT kto, t FROM sobytiya WHERE z=? AND dejstvie='prinyata' ORDER BY id DESC LIMIT 1", (osn,)).fetchone()
        out.append(dict(priemka=r['z'], osnova=osn, kem=(ev['kto'] if ev else '') or '', kogda=int((ev['t'] if ev else b['shag_t']) or 0), verdikt=verdikt_osnovy(c, osn, r)))
    return out


def uborka_tsv(stroki):
    """Файл-список уборки: Z приёмки · основа · кем принята · когда принята (Лондон) · вердикт PASS/CR/пусто."""
    def kogda(t):
        return datetime.datetime.fromtimestamp(t, ZoneInfo('Europe/London')).strftime('%d.%m %H:%M') if t else ''
    return '\n'.join(['priemka\tosnova\tkem_prinyata\tkogda_prinyata\tverdikt'] + [f'{x["priemka"]}\t{x["osnova"]}\t{x["kem"]}\t{kogda(x["kogda"])}\t{x["verdikt"]}' for x in stroki]) + '\n'


def uborka_svodka(c, stroki=None):
    """Числа для директора: всего на приёмке, висящих, из них CR/PASS/без вердикта, сколько останется после уборки без CR и со всеми."""
    stroki = uborka_spisok(c) if stroki is None else stroki
    vsego = c.execute("SELECT COUNT(*) FROM zadachi WHERE sost='na_priemke'").fetchone()[0]
    cr = sum(1 for x in stroki if x['verdikt'] == 'CR')
    return dict(na_priemke=vsego, visyat=len(stroki), cr=cr, pass_=sum(1 for x in stroki if x['verdikt'] == 'PASS'), bez_verdikta=sum(1 for x in stroki if not x['verdikt']),
                ostanetsya_bez_cr=vsego - (len(stroki) - cr), ostanetsya_vse=vsego - len(stroki))


def rezerv_bazy(c, teper=None):
    """Копия файла базы рядом, с датой: sqlite backup (согласованная при живой записи). Не вышло — OcheredError, уборка не начинается. → путь копии."""
    t = int(teper if teper is not None else time.time())
    put = put_db()
    metka = datetime.datetime.fromtimestamp(t, ZoneInfo('Europe/London')).strftime('%Y%m%d-%H%M%S')
    kopiya = f'{put}.bak-{metka}-s46b'
    if os.path.exists(kopiya):
        raise OcheredError(f'копия {kopiya} уже есть — подожди секунду и повтори')
    try:
        dst = sqlite3.connect(kopiya)
        try:
            c.backup(dst)
        finally:
            dst.close()
        ok = sqlite3.connect(kopiya)
        try:
            n = ok.execute('SELECT COUNT(*) FROM zadachi').fetchone()[0]
        finally:
            ok.close()
    except sqlite3.Error as e:
        raise OcheredError(f'копия базы не сделана ({e}) — уборку не начинаю')
    if n != c.execute('SELECT COUNT(*) FROM zadachi').fetchone()[0]:
        raise OcheredError('копия базы не совпала по числу задач — уборку не начинаю')
    return kopiya


def uborka_primenit(c, slovo, s_cr=False, teper=None):
    """Применение уборки — ТОЛЬКО со словом директора (slovo — непустая строка, идёт в каждое событие): сперва копия базы, потом смена состояния (prinyata; не удаление), строка в sobytiya на каждую.
    CR-строки (основу приняли поверх CHANGES) без флага s_cr не трогаются. Перед каждой правкой состояние перечитывается (основа всё ещё prinyata, приёмка всё ещё na_priemke).
    → dict(kopiya, zakryto, propusheno_cr, spisok_zakrytyh)."""
    t = int(teper if teper is not None else time.time())
    slovo = str(slovo or '').strip()
    if not slovo:
        raise OcheredError('uborka --primenit только со словом директора: --slovo "что и когда сказал директор"')
    stroki = uborka_spisok(c)
    kopiya = rezerv_bazy(c, teper=t)
    zakryto, propusheno = [], 0
    with _Tx(c):
        for x in stroki:
            if x['verdikt'] == 'CR' and not s_cr:
                propusheno += 1
                continue
            r = c.execute('SELECT * FROM zadachi WHERE z=?', (x['priemka'],)).fetchone()
            b = c.execute('SELECT sost FROM zadachi WHERE z=?', (x['osnova'],)).fetchone()
            if not r or r['sost'] != 'na_priemke' or not b or b['sost'] != 'prinyata':
                continue
            if _zakryt_priemku(c, r, 'uborka-s46b', f'уборка висящих: основа {x["osnova"]} принята ({x["kem"] or "?"}); вердикт {x["verdikt"] or "—"}; слово директора: {slovo}', t):
                zakryto.append(x['priemka'])
    return dict(kopiya=kopiya, zakryto=len(zakryto), propusheno_cr=propusheno, spisok_zakrytyh=zakryto)


def nachalo_popytki(c, z):
    """Z3953: id последнего события «vozvrashchena» задачи z (0 — возвратов не было) — начало ТЕКУЩЕЙ попытки. Всё, что случилось с задачей раньше (освобождение самим окном, запрет пары после недоставки),
    относится к прошлой попытке: возвращённая приёмщиком (vernut) задача выдаётся заново как новая, а не залипает на старых ограничениях."""
    return int(c.execute("SELECT COALESCE(MAX(id), 0) FROM sobytiya WHERE z=? AND dejstvie='vozvrashchena'", (z,)).fetchone()[0])


def nomer_popytki(c, z):
    """Z3953: номер попытки задачи: 1 — ни разу не возвращалась приёмщиком, каждый vernut даёт +1."""
    return 1 + int(c.execute("SELECT COUNT(*) FROM sobytiya WHERE z=? AND dejstvie='vozvrashchena'", (z,)).fetchone()[0])


def vernut(c, z, kto, prichina, teper=None):
    """Приёмщик возвращает задачу: она снова готова к взятию (кем угодно из направления), причина остаётся.
    Z3953: возврат открывает НОВУЮ попытку (nachalo_popytki/nomer_popytki): прежние освобождения окна и запрет пары окно+Z прошлой попытки на неё не действуют."""
    t = int(teper if teper is not None else time.time())
    with _Tx(c):
        r = _svoya(c, z, kto, 'na_priemke')
        c.execute("UPDATE zadachi SET sost='vozvrashchena', ispolnitel=NULL, shag_t=?, shag='возвращена', zhdet_prichina=NULL, vozvrat=? WHERE id=?", (t, prichina, r['id']))
        _log(c, t, z, r['napr'], kto, 'vozvrashchena', prichina)


def osvobodit(c, z, kto, prichina='', teper=None, zhdet=False):
    """Ведущий/директор освобождает ВЗЯТУЮ задачу (окно упало, закрыто, стоит): снова «готова», исполнитель снимается, прежний — в журнале.
    Z180-ochered-s48: причина «жду …» (или zhdet=True — к причине добавится «жду: ») ставит ВЫДАЧА-ПАУЗУ (pauza_prichina): пока ждёт слово владельца/вход/счёт/ветку, задача никому не выдаётся; снимает razbudit или срок."""
    t = int(teper if teper is not None else time.time())
    kto = kto_norm(kto)
    if not kto:
        raise OcheredError("укажи --kto (кто освобождает)")
    prichina = str(prichina or '').strip()
    if zhdet and not PAUZA_ZHDU_RE.match(prichina):
        if not prichina:
            raise OcheredError('--zhdet: укажи, чего ждёт задача (слово владельца, вход на стенд, счёт, ветка…) — причина обязательна')
        prichina = 'жду: ' + prichina
    with _Tx(c):
        r = _zadacha(c, z)
        if r['sost'] != 'vzyata':
            raise OcheredError(f'{z}: сейчас «{r["sost"]}» — освобождать можно только взятую')
        # Z180-ochered-s51: явная пометка ожидания (окно само сказало `zhdet Z "причина"`) НЕ теряется, даже если освобождают с причиной без «жду»
        # («лимит algor», «окно упало»): прежнее ожидание переезжает в текст освобождения — пауза (pauza_prichina) и срок «до ЧЧ:ММ» читаются оттуда; снять — razbudit или срок.
        staroe = str(r['zhdet_prichina'] or '').strip()
        if staroe and not PAUZA_ZHDU_RE.match(prichina):
            prichina = f'жду: {staroe}' + (f' (освобождена: {prichina})' if prichina else '')
        c.execute("UPDATE zadachi SET sost='gotova', ispolnitel=NULL, shag_t=?, shag='освобождена', zhdet_prichina=NULL WHERE id=?", (t, r['id']))
        _log(c, t, z, r['napr'], kto, 'osvobozhdena', f'была у {r["ispolnitel"]}; {prichina}'.strip('; '))
        if r['ispolnitel'] and NET_FIGMY_RE.search(prichina) and figma_zadacha(c, z, r['tekst']):      # Z2834: Фигма-задачу вернули из-за отсутствия записи в Фигму — окно (прежний исполнитель) становится «без Фигмы»
            _log(c, t, z, r['napr'], kto_norm(r['ispolnitel']), 'bez_figmy', prichina)


def razbudit(c, z, kto, prichina='', teper=None):
    """Z180-ochered-s48: снять выдача-паузу готовой задачи (osvobodit «жду …»): ведущий направления или директор (окно-работник aN/cN/rN, не ведущий, — отказ). Событие razbudil; задача снова обычная готовая.
    Нет паузы — отказ (чтобы не плодить пустых записей)."""
    t = int(teper if teper is not None else time.time())
    kto = kto_norm(kto)
    if not kto:
        raise OcheredError("укажи --kto (кто снимает паузу)")
    if _VEDUSHCHIJ_OKNO_RE.fullmatch(kto) and not eto_vedushchij(kto):
        raise OcheredError(f'{kto}: паузу выдачи снимает ведущий направления или директор, не окно-работник')
    with _Tx(c):
        r = _zadacha(c, z)
        pz = pauza_prichina(c, r, t)
        if pz is None:
            raise OcheredError(f'{z}: выдача-паузы нет (сейчас «{r["sost"]}»; пауза ставится освобождением с причиной «жду …»)')
        _log(c, t, z, r['napr'], kto, DEJSTVIE_RAZBUDIL, str(prichina or '').strip() or f'пауза снята (была: {pz})')
    return r


# ---- Z4333: автопробуждение выдача-паузы s48 по принятым зависимостям ----------------------------------------------------------------------------------------------------
# Разбор r13 (01.01 19:25): 76 из 89 готовых стояли в паузе; часть ждала уже принятые Z (будил только razbudit руками), часть — снятые (вечная пауза).
# Правило (дополнение r13): будить кодом ТОЛЬКО если все названные в причине Z приняты И кроме них в причине нет других условий; сомнение — не будить, строка ведущему.
PAUZA_Z_RE = re.compile(r'(?<![\w-])Z\d+(?:-[0-9A-Za-zА-Яа-яЁё]+)*')      # названные Z (и «Z177-n67а», «Z4255-priemka»)
PAUZA_USLOVIE_RE = re.compile(      # всё, что кроме Z держит паузу: время и дата, слово людей, стенд/вход, машины и деньги, влив (коммит в main очередь не видит)
    r'не\s+раньше|(?<!\w)до\s+\d|(?<!\d)\d{1,2}:\d{2}(?!\d)|(?<![\d.])\d{1,2}\.\d{1,2}(?!\d)'
    r'|(?<!\w)(?:по\s+)?слов[оауе]?(?!\w)|директор|владел|стенд|вход|sudo|cpu1|azure|salad|без\s+прогонов|влив', re.I)
KTO_AVTOBUD = 'avtobud'      # автор события razbudil, которое пишет код (не ведущий и не директор)
PAUZA_ZRYA = ('budit', 'snyata')      # пауза «зря»: зависимости уже приняты без других условий, или ждёт снятую Z


def pauza_zavisimosti(c, r, teper=None):
    """Z4333: разбор выдача-паузы готовой задачи r. → None (паузы нет) или dict:
    prichina — причина паузы; zavisimosti — названные Z (без своей), по порядку; sost — {Z: состояние или None, если такой нет в очереди};
    usloviya — найденные условия кроме Z (время, слово, стенд, cpu1, влив…); snyatye — названные снятые Z;
    vid: 'budit' (все названные prinyata, других условий нет) · 'somnenie' (все приняты, но есть условие) · 'snyata' (среди названных снятая) ·
    'zhdet' (есть не принятая) · 'bez_z' (Z не названы)."""
    pz = pauza_prichina(c, r, teper)
    if pz is None:
        return None
    zz = []
    for z in PAUZA_Z_RE.findall(pz):
        if z != r['z'] and z not in zz:
            zz.append(z)
    st = {}
    for z in zz:
        x = c.execute('SELECT sost FROM zadachi WHERE z=?', (z,)).fetchone()
        st[z] = x['sost'] if x else None
    usl = [m.group(0) for m in PAUZA_USLOVIE_RE.finditer(PAUZA_Z_RE.sub(' ', pz))]
    snyatye = [z for z in zz if st[z] == SNYATA]
    if not zz:
        vid = 'bez_z'
    elif snyatye:
        vid = 'snyata'
    elif all(st[z] == 'prinyata' for z in zz):
        vid = 'somnenie' if usl else 'budit'
    else:
        vid = 'zhdet'
    return dict(z=r['z'], napr=r['napr'], prichina=pz, zavisimosti=zz, sost=st, usloviya=usl, snyatye=snyatye, vid=vid)


def pauzy_s48(c, teper=None):
    """Z4333: [pauza_zavisimosti] всех готовых/возвращённых задач в выдача-паузе (по направлению и id)."""
    res = []
    for r in c.execute("SELECT * FROM zadachi WHERE sost IN ('gotova','vozvrashchena') ORDER BY napr, id").fetchall():
        d = pauza_zavisimosti(c, r, teper)
        if d:
            res.append(d)
    return res


def pauza_mera(c, teper=None):
    """Z4333: мерило пула → (N в паузе, M из них зря: зависимости приняты без других условий или ждёт снятую Z)."""
    p = pauzy_s48(c, teper)
    return len(p), sum(1 for d in p if d['vid'] in PAUZA_ZRYA)


def pauza_mera_stroka(c, teper=None):
    n, m = pauza_mera(c, teper)
    return f'в паузе {n} (зря {m})'


def avto_razbudit(c, teper=None):
    """Z4333: снять кодом выдача-паузу задач, у которых все названные Z приняты и других условий нет (vid 'budit'); событие razbudil от KTO_AVTOBUD.
    Каждая — своей транзакцией с перепроверкой (между чтением и записью могли взять/разбудить). → [dict(z, napr, zavisimosti, hod)] — строка «РАЗБУДИЛ …» для ХОД."""
    t = int(teper if teper is not None else time.time())
    res = []
    for d in pauzy_s48(c, t):
        if d['vid'] != 'budit':
            continue
        with _Tx(c):
            r = _zadacha(c, d['z'])
            d2 = pauza_zavisimosti(c, r, t)
            if not d2 or d2['vid'] != 'budit':
                continue
            zs = ' '.join(d2['zavisimosti'])
            _log(c, t, d2['z'], r['napr'], KTO_AVTOBUD, DEJSTVIE_RAZBUDIL, f'кодом: зависимости {zs} приняты (была пауза: {d2["prichina"]})'[:1000])
        res.append(dict(z=d2['z'], napr=r['napr'], zavisimosti=d2['zavisimosti'], hod=f'РАЗБУДИЛ {d2["z"]} (зависимости {zs} приняты) · №{r["napr"]}, снова в выдаче'))
    return res


def pauza_stroki_vedushchemu(c, teper=None):
    """Z4333: [(ключ, направление, строка)] для ведущего направления: ждёт снятую Z — «перезавести зависимость или снять»;
    зависимости приняты, но в причине есть другое условие — «разбуди руками или оставь» (код в сомнении не будит)."""
    res = []
    for d in pauzy_s48(c, teper):
        if d['vid'] == 'snyata':
            res.append((f'pauza-snyata {d["z"]}', d['napr'], f'❗ {d["z"]} ждёт снятую {" ".join(d["snyatye"])}: перезавести зависимость или снять {d["z"]} (пауза: {d["prichina"][:120]})'))
        elif d['vid'] == 'somnenie':
            res.append((f'pauza-somnenie {d["z"]}', d['napr'], f'{d["z"]}: зависимости {" ".join(d["zavisimosti"])} приняты, но в причине есть условие «{", ".join(d["usloviya"][:4])}» — '
                                                              f'код не будит; выполнено — razbudit {d["z"]}, нет — оставь (пауза: {d["prichina"][:120]})'))
    return res


def snyat(c, z, kto, prichina, teper=None):
    """Ведущий/директор СНИМАЕТ из очереди ложную или устаревшую задачу, пока её никто не взял: только «gotova» (взятая/сданная/возвращённая — отказ «сначала osvobodit/vernut»).
    Строка не стирается: sost='snyata', кто/причина/когда — в журнале sobytiya; причина обязательна. vzyat/zapas/spisok снятую не видят (spisok(sost='snyata') покажет); dobavit той же Z после снятия — можно."""
    t = int(teper if teper is not None else time.time())
    kto = kto_norm(kto)
    prichina = str(prichina or '').strip()
    if not kto:
        raise OcheredError("укажи --kto (кто снимает)")
    if not prichina:
        raise OcheredError("укажи --prichina (почему снимается): без причины задачу не снимаем")
    with _Tx(c):
        r = _zadacha(c, z)
        if r['sost'] == SNYATA:
            raise OcheredError(f'{z}: уже снята')
        if r['sost'] != 'gotova':
            raise OcheredError(f'{z}: сейчас «{r["sost"]}» — не снимается, сначала osvobodit/vernut (снимают только готовую, которую никто не взял)')
        c.execute("UPDATE zadachi SET sost=?, shag_t=?, shag='снята' WHERE id=? AND sost='gotova'", (SNYATA, t, r['id']))
        _log(c, t, z, r['napr'], kto, 'snyata', prichina)


def zastoyalis(c, minut=60, teper=None):
    """Взятые задачи без шага дольше minut мин — кандидаты на osvobodit (окно упало или забыло); задачи с пометкой «жду» тоже (упавшее окно на «жду: фон» иначе не показалось бы никогда) — поле zhdet. → [dict(z, napr, ispolnitel, shag, minut)]."""
    t = int(teper if teper is not None else time.time())
    return [dict(z=r['z'], napr=r['napr'], ispolnitel=r['ispolnitel'], shag=r['shag'], zhdet=r['zhdet_prichina'] or '', minut=(t - (r['shag_t'] or r['sozd_t'])) // 60)
            for r in c.execute("SELECT * FROM zadachi WHERE sost='vzyata' ORDER BY shag_t")
            if (t - (r['shag_t'] or r['sozd_t'])) >= minut * 60]


def spisok(c, napr=None, sost=None, snyatye=False):
    """Задачи очереди; снятые (snyata) по умолчанию не показываются — их видно по sost='snyata' или snyatye=True (например, проверка дубля перед dobavit)."""
    q, a = 'SELECT * FROM zadachi WHERE 1=1', []
    if not snyatye and sost != SNYATA:
        q += " AND sost<>'snyata'"
    if napr:
        q += ' AND napr=?'
        a.append(int(napr))
    if sost:
        q += ' AND sost=?'
        a.append(sost)
    return [dict(r) for r in c.execute(q + ' ORDER BY napr, prioritet, id', a)]


def zapas(c):
    """По направлениям: сколько готово (запас), взято, на приёмке, и ниже ли запас целевых двух (info — не повод придумывать работу)."""
    out = {}
    for n in NAPR:
        d = {s: 0 for s in SOSTOYANIYA}
        for r in c.execute('SELECT sost, COUNT(*) k FROM zadachi WHERE napr=? AND sost<>\'snyata\' GROUP BY sost', (n,)):
            d[r['sost']] = r['k']
        d['zapas'] = d['gotova'] + d['vozvrashchena']
        d['nizhe_celi'] = d['zapas'] < CELEVOJ_ZAPAS
        out[n] = d
    return out


def okna_po_napr(c):
    """Z180-ochered-s6: {напр: число рабочих окон} по последнему снимку обхода (snimki: rol='rabochij', окно не закрыто, направление известно). Снимков нет — {} (число окон неизвестно)."""
    t = c.execute('SELECT MAX(t) FROM snimki').fetchone()[0]
    if t is None:
        return {}
    return {int(r[0]): int(r[1]) for r in c.execute("SELECT napr, COUNT(*) FROM snimki WHERE t=? AND rol='rabochij' AND vid<>'zakryt' AND napr>0 GROUP BY napr", (t,))}


def zapisat_snimki(c, stroki, teper=None, veduschie=()):
    """Снимок состояния окон от обхода (раз в обход): для мер часовой сводки. stroki — как у obhod_rabochie.sobrat; veduschie — множество «машина окно» ведущих."""
    t = int(teper if teper is not None else time.time())
    with _Tx(c):
        for s in stroki:
            k = f'{s["mashina"]} {s["okno"]}'
            n = s.get('napravlenie')
            c.execute('INSERT INTO snimki (t, mashina, okno, napr, rol, vid, minuty) VALUES (?,?,?,?,?,?,?)',
                      (t, s['mashina'], s['okno'], int(n) if str(n or '').isdigit() else 0, 'vedushchij' if k in veduschie else 'rabochij', s['vid'], s.get('minuty')))
        c.execute('DELETE FROM snimki WHERE t < ?', (t - 48 * 3600,))


RABOTAET = ('zanyat', 'fon', 'szhatie')
NE_UCHITYVAT = ('zakryt',)


def metriki(c, napr, chas=1, teper=None, rol='rabochij'):
    """Меры часовой сводки по направлению за последние `chas` ч: доля рабочего времени (процентов окон в работе по снимкам), минуты устранимого простоя
    (окна в простое от 6 мин × шаг между снимками), самый длинный простой (мин), сдано и принято задач. rol — «rabochij» или «vedushchij» (ведущих считаем отдельно)."""
    t = int(teper if teper is not None else time.time())
    ot = t - int(chas * 3600)
    sn = [dict(r) for r in c.execute('SELECT * FROM snimki WHERE t>? AND t<=? AND napr=? AND rol=? ORDER BY t', (ot, t, int(napr), rol))
          if r['vid'] not in NE_UCHITYVAT]
    momenty = sorted({r['t'] for r in c.execute('SELECT DISTINCT t FROM snimki WHERE t>? AND t<=?', (ot, t))})
    shag_s = 0
    if len(momenty) > 1:
        shag_s = (momenty[-1] - momenty[0]) / (len(momenty) - 1)
    rabota = sum(1 for r in sn if r['vid'] in RABOTAET)
    prostoj = [r for r in sn if r['vid'] in ('prostoj', 'hook') and (r['minuty'] or 0) >= 6]      # зависший хук — тоже устранимый простой
    sdano = c.execute("SELECT COUNT(*) FROM sobytiya WHERE napr=? AND t>? AND t<=? AND dejstvie='sdana'", (int(napr), ot, t)).fetchone()[0]
    prinyato = c.execute("SELECT COUNT(*) FROM sobytiya WHERE napr=? AND t>? AND t<=? AND dejstvie='prinyata'", (int(napr), ot, t)).fetchone()[0]
    return dict(napr=int(napr), rol=rol, snimkov=len(sn), dolya_raboty=round(100 * rabota / len(sn)) if sn else None,
                prostoj_min=round(len(prostoj) * shag_s / 60), samyj_dlinnyj_prostoj=max((r['minuty'] for r in prostoj), default=0), sdano=sdano, prinyato=prinyato)


def metriki_stroki(c, chas=1, teper=None):
    """Строка на направление для часовой сводки: доля рабочего времени рабочих, устранимый простой (мин), самый длинный простой, сдано/принято; ведущие — отдельно. → [str]."""
    out = []
    for n in list(NAPR) + [0]:
        r = metriki(c, n, chas=chas, teper=teper)
        if n == 0 and not r['snimkov']:
            continue
        v = metriki(c, n, chas=chas, teper=teper, rol='vedushchij')
        rab = f'{r["dolya_raboty"]} %' if r['dolya_raboty'] is not None else 'нет окон'
        ved = f'{v["dolya_raboty"]} %' if v['dolya_raboty'] is not None else '—'
        out.append(f'{"№" + str(n) if n else "без ведущего"}: рабочие в работе {rab} · простой {r["prostoj_min"]} мин (самый долгий {r["samyj_dlinnyj_prostoj"]}) · сдано {r["sdano"]} · принято {r["prinyato"]} · ведущий {ved}')
    return out


# ───────────── следующий свободный номер Z (Z180-f2-nomera: «Z419 дважды») ─────────────
REESTR_PUTI = ('~/.local/share/remlab/zadachi.tsv', '/home/pakar/.local/share/remlab/zadachi.tsv')
HOD_KOM = 'tail -n 3000 ~/remlab-logs/T-20261225-proverka/hod.txt'
HOD_SSH = 'pakar@192.168.0.44'
RE_NOMER = re.compile(r'(?<![\w-])Z(\d{2,4})(?!\d)')      # Z419, Z419-s1, Z180-f2 → 419, 419, 180
NOMER_MAX = 5000      # опечатка «Z99999» в ХОД не должна утащить счёт


def nomera_v_tekste(tekst):
    return {int(m.group(1)) for m in RE_NOMER.finditer(tekst or '') if int(m.group(1)) <= NOMER_MAX}


def zanyatye_nomera(c, reestr='', hod=''):
    """{номер: {источник…}}: «очередь» (все Z в zadachi и в событиях, в т.ч. снятые и принятые), «реестр» (zadachi.tsv), «ХОД» (любое упоминание Zn…)."""
    ist = {}
    for zz, in c.execute('SELECT z FROM zadachi UNION SELECT z FROM sobytiya'):
        for n in nomera_v_tekste(zz):
            ist.setdefault(n, set()).add('очередь')
    for istochnik, tekst in (('реестр', reestr), ('ХОД', hod)):
        for n in nomera_v_tekste(tekst):
            ist.setdefault(n, set()).add(istochnik)
    return ist


def novyj_nomer(c, reestr='', hod=''):
    """Следующий свободный номер: на единицу больше самого большого, замеченного в очереди, реестре и ХОД (подномера Z419-s1 считаются за 419). Номер не резервируется — задачу класть сразу (dobavit).
    → dict(z, posledniy, po_istochnikam={источник: наибольший номер там})."""
    ist = zanyatye_nomera(c, reestr, hod)
    if not ist:
        raise OcheredError('нет ни одного номера Z в очереди, реестре и ХОД — считать не от чего')
    mx = max(ist)
    po = {}
    for n, srcs in ist.items():
        for sr in srcs:
            po[sr] = max(po.get(sr, 0), n)
    return dict(z=f'Z{mx + 1}', posledniy=f'Z{mx}', po_istochnikam={k: f'Z{v}' for k, v in sorted(po.items())})


def _chitat_reestr(put=None):
    for p_ in ([put] if put else list(REESTR_PUTI)):
        try:
            with open(os.path.expanduser(p_), encoding='utf-8') as f:
                return f.read()
        except OSError:
            continue
    return ''


def _chitat_hod(fajl=None):
    """ХОД: файл (--hod-fajl, тесты) или ssh на pakardev. → (текст, прочитан ли)."""
    if fajl:
        try:
            with open(os.path.expanduser(fajl), encoding='utf-8') as f:
                return f.read(), True
        except OSError:
            return '', False
    try:
        import subprocess
        r = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5', HOD_SSH, HOD_KOM], capture_output=True, text=True, timeout=25)
        return (r.stdout, True) if r.returncode == 0 else ('', False)
    except Exception:  # noqa: BLE001 — ХОД недоступен: номер считаем по очереди и реестру и говорим об этом
        return '', False


# ───────────── командная строка ─────────────
def _arg(a, imya, po_umolchaniyu=None):
    if imya in a:
        i = a.index(imya)
        if i + 1 < len(a):
            v = a[i + 1]
            del a[i:i + 2]
            return v
    return po_umolchaniyu


# --- Z180-ochered-s5 (r14): приёмка — отдельная очередь кодом (дыра 1 Astra №2, plan-n1.md п.5) ------------------------------------------------------------------
# Сданная задача (na_priemke) — предмет приёмки; «версия сдачи» = номер события sdana (вернули и сдали снова — новая версия, старая проверка устарела). Проверяющего закрепляет
# `vzyat_priemku` одной транзакцией (частичный уникальный индекс: одна активная проверка на версию и одна на окно); автор и все, кто брал задачу, свою не берут; проверяющих одновременно — max(10, хвост сдач), не
# больше 25 (Z4324; раньше 10 при хвосте > 10 и 3 при хвосте ≤ 10); сперва сдачи, на которые кто-то ждёт («ждёт: …Z…»), затем старые. 15 мин без признака работы — проверка переназначается. Вердикт — структурированный
# (14 пунктов review-checklist, SHA, причина возврата): записывается, но задачу НЕ принимает и не возвращает — это делает ведущий (автопринятия по молчанию нет). Сводка вердиктов ведущему
# и эскалации 10/20 мин — шаг s10 (не здесь). Задачи-приёмки s3 («Z…-priemka») сами предметом приёмки не бывают.
PRIEMKA_ZA_RAZ_MIN, PRIEMKA_ZA_RAZ_MAX = 10, 25      # Z4324: предел проверяющих = max(10, хвост сдач), но не больше 25 — ЕДИНСТВЕННОЕ место констант (vzyat_priemku, пул и проба берут priemka_limit)
PRIEMKA_BEZ_PRIZNAKOV_MIN = 15
PRIEMKA_PREDEL_MIN = 90      # Д4 глаза c6: проверка без вердикта дольше — переназначается, даже если окно «занято» (признаки идут, а вердикта нет)
PUNKTOV_CHEKLISTA = 14
RE_SHA = re.compile(r'[0-9a-f]{7,40}')
ITOGI_VERDIKTA = ('PASS', 'CHANGES')


def priemka_limit(hvost):
    """Сколько проверяющих одновременно: max(10, хвост сдач), потолок 25 (Z4324: при хвосте 21 прежний предел 10 держал готовые карточки приёмки, окна стояли)."""
    return min(PRIEMKA_ZA_RAZ_MAX, max(PRIEMKA_ZA_RAZ_MIN, int(hvost)))


def priemka_aktivno_limit(c, spisok=None):
    """(сколько проверок идёт, предел) — одно вычисление для допуска окна (dopusk_okna) и для строки пула «ждёт: лимит проверяющих A/L». spisok — хвост сдач (уже посчитанный кругом) или None."""
    if spisok is None:
        spisok = priemka_ochered(c, tolko_zanyatye=True)
    aktivno = c.execute("SELECT COUNT(*) FROM priemka_proverka WHERE status='aktivna'").fetchone()[0] if _tablica_est(c) else 0
    return aktivno, priemka_limit(len(spisok))


def _versiya_sdachi(c, z):
    r = c.execute("SELECT id, t FROM sobytiya WHERE z=? AND dejstvie='sdana' ORDER BY id DESC LIMIT 1", (z,)).fetchone()
    return (r['id'], r['t']) if r else (None, None)


def _ispolniteli(c, z, ispolnitel=None):
    """Автор и все, кто брал задачу (в том числе соисполнители, взявшие после возврата): проверять свою работу они не могут."""
    kto = {kto_norm(r['kto']) for r in c.execute("SELECT kto FROM sobytiya WHERE z=? AND dejstvie IN ('vzyata','sdana','shag','zhdet')", (z,))}
    if ispolnitel:
        kto.add(kto_norm(ispolnitel))
    kto.discard('')
    return kto


def _ozhidaemye(c):
    """Множество Z, на которые кто-то ждёт: в причине «ждёт» не принятой и не снятой задачи названа эта Z (целое слово)."""
    prichiny = [r['zhdet_prichina'] for r in c.execute("SELECT zhdet_prichina FROM zadachi WHERE sost NOT IN ('prinyata','snyata') AND COALESCE(zhdet_prichina,'')<>''")]
    return prichiny


def _priemka_uborka(c, teper, suho=False):
    """Проверки, у которых задача больше не на приёмке или сдана заново (другая версия), — устарели. → число; suho — только считает."""
    n = 0
    for p in c.execute("SELECT * FROM priemka_proverka WHERE status='aktivna'").fetchall():
        z = c.execute('SELECT sost FROM zadachi WHERE z=?', (p['z'],)).fetchone()
        if z and z['sost'] == 'na_priemke' and _versiya_sdachi(c, p['z'])[0] == p['versiya']:
            continue
        n += 1
        if not suho:
            c.execute("UPDATE priemka_proverka SET status='ustarela', zakryta_t=? WHERE id=?", (teper, p['id']))
    return n


def _tablica_est(c):
    """Таблица проверок есть? Нет — старая схема (база открыта только для чтения до первой записи схемы): тогда проверок нет, читать нечего (Д3 глаза c6)."""
    return c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='priemka_proverka'").fetchone() is not None


def _est_priemka_s3_novee(c, z, ver, tolko_zanyatye=False):
    """Д2 глаза c6: есть «<Z>-priemka[N]» от обхода (канал s3), добавленная ПОСЛЕ последней сдачи Z, — эта сдача уже ушла в задачу-приёмку, второй независимой проверки не нужно
    (пока включён s3-путь; пул переключит s11). Сдали заново после возврата — событие сдачи новее приёмки, сдача снова наша."""
    pref = z + '-priemka'
    for r in c.execute("SELECT z, sost FROM zadachi WHERE substr(z, 1, ?)=?", (len(pref), pref)).fetchall():
        if r['sost'] == 'snyata' or (tolko_zanyatye and r['sost'] not in ('vzyata', 'na_priemke')):      # снятая s3-приёмка — не канал (иначе сдачу, которую уже проверяет s5, не видно в хвосте)
            continue      # s11: готовая никем не взятая s3-приёмка сдачу НЕ скрывает — пул забирает её в очередь s5 (vzyat_priemku снимает такую приёмку)
        if not re.fullmatch(re.escape(z) + r'-priemka\d*', r['z']) or not eto_priemka(c, r['z']):
            continue
        if c.execute("SELECT 1 FROM sobytiya WHERE z=? AND dejstvie='dobavlena' AND id>?", (r['z'], ver)).fetchone():
            return True
    return False

# ── Z3560: один путь проверки на версию сдачи ────────────────────────────────────────────────────────────────────────────────────────────────────
# Инцидент 31.12 23:55–00:09 (Z3198, p1): p1 взяла проверку СТАРЫМ путём (priemka-vzyata 23:55), а карточку «Z3198-priemka» (s3) завёл вручную ведущий v2 — не обход, поэтому
# eto_priemka() была ложной и очистка Z180-s11 в vzyat_priemku её не тронула; в 00:00 пул выдал p1 эту карточку, она записала вердикт, мерило увидело «повторную выдачу пары» и выключило пул.
# Теперь: карточка = «<Z>-priemka[N]» (обхода ИЛИ заведённая вручную как приёмка — zadacha_priemki), заведённая после последней сдачи Z; если у этой версии есть проверка старым путём
# (aktivna — идёт, zakryta — вердикт дан) — карточку не выдаём никому (dopusk_okna → 'staryj_put'), готовую снимаем, выданную тому же окну, что держит проверку, закрываем.
KARTA_S3_RE = re.compile(r'(.+)-priemka\d*')
STATUSY_STAROGO_PUTI = ('aktivna', 'zakryta')


def osnova_karty_s3(c, z):
    """Z3560: → (osnova, sozd_t) для карточки «<Z>-priemka[N]» (обхода или заведённой вручную как приёмка), иначе None. Имя «…-priemka-priemka» (приёмка приёмки) — не карточка сдачи."""
    m = KARTA_S3_RE.fullmatch(str(z))
    if not m or imya_priemki(m.group(1)) or not zadacha_priemki(c, z):
        return None
    r = c.execute('SELECT sozd_t FROM zadachi WHERE z=?', (str(z),)).fetchone()
    return (m.group(1), int(r['sozd_t'] or 0)) if r else None


def proverka_starym_putem(c, osn, versiya=None):
    """Z3560: {окно: статус} — проверки ТЕКУЩЕЙ (или данной) версии сдачи osn старым путём: aktivna (идёт) и zakryta (вердикт дан). Нет таблицы/сдачи — {}."""
    if not _tablica_est(c):
        return {}
    if versiya is None:
        versiya = _versiya_sdachi(c, osn)[0]
    if versiya is None:
        return {}
    return {kto_norm(p['proveryayushchij']): p['status'] for p in c.execute(
        "SELECT proveryayushchij, status FROM priemka_proverka WHERE z=? AND versiya=? AND status IN (?,?) ORDER BY id", (str(osn), versiya) + STATUSY_STAROGO_PUTI)}


def proverka_starym_putem_dlya_karty(c, z):
    """Z3560: → {окно: статус} | {}: карточка s3 «<Z>-priemka[N]» заведена ПОСЛЕ последней сдачи Z, и у этой версии уже есть проверка старым путём. Карточка прежней версии (до пересдачи) — не считается."""
    k = osnova_karty_s3(c, z)
    if not k:
        return {}
    ver, sdana_t = _versiya_sdachi(c, k[0])
    if ver is None or k[1] < int(sdana_t or 0):
        return {}
    return proverka_starym_putem(c, k[0], ver)


def _snyat_karty_starogo_puti(c, t, osn=None):
    """Z3560: (внутри транзакции вызывающего) готовые карточки s3 сдачи с проверкой старым путём — в «снята»; выданную (vzyata) ТОМУ ЖЕ окну, что держит проверку, — освободить и снять (событие osvobozhdena от обхода:
    окно не виновато, в счёт его освобождений/пауз не идёт). Выданную другому окну не трогаем — там работа. → [(z, что сделано)]."""
    res = []
    shablon = (str(osn) + '-priemka*') if osn else '*-priemka*'
    for r in c.execute("SELECT id, z, napr, sost, ispolnitel FROM zadachi WHERE z GLOB ? AND sost IN ('gotova','vzyata') ORDER BY id", (shablon,)).fetchall():
        pr = proverka_starym_putem_dlya_karty(c, r['z'])
        if not pr:
            continue
        kto_ = ', '.join(f'{o} ({"идёт" if st == "aktivna" else "вердикт дан"})' for o, st in sorted(pr.items()))
        if r['sost'] == 'gotova':
            c.execute("UPDATE zadachi SET sost=?, shag_t=?, shag='снята' WHERE id=? AND sost='gotova'", (SNYATA, t, r['id']))
            _log(c, t, r['z'], r['napr'], KTO_PRIEMKI, 'snyata', f'проверка взята старым путём: {kto_} — один путь на версию')
            res.append((r['z'], 'снята'))
        elif kto_norm(r['ispolnitel']) in pr:
            c.execute("UPDATE zadachi SET sost=?, ispolnitel=NULL, shag_t=?, shag='снята', zhdet_prichina=NULL WHERE id=? AND sost='vzyata'", (SNYATA, t, r['id']))
            _log(c, t, r['z'], r['napr'], KTO_PRIEMKI, 'osvobozhdena', f'была у {r["ispolnitel"]}; проверка этой сдачи у неё старым путём: {kto_}')
            _log(c, t, r['z'], r['napr'], KTO_PRIEMKI, 'snyata', f'проверка взята старым путём: {kto_} — карточка, выданная тому же окну, закрыта')
            res.append((r['z'], 'закрыта у ' + str(r['ispolnitel'])))
    return res


def snyat_karty_starogo_puti(c, teper=None, osn=None):
    """Z3560: публичная обёртка (своя транзакция): обход/пул зовёт в начале круга. → [(z, что сделано)]. Нет таблицы проверок — []."""
    if not _tablica_est(c):
        return []
    t = int(teper if teper is not None else time.time())
    with _Tx(c):
        return _snyat_karty_starogo_puti(c, t, osn)


def proveryal_starym_putem_okno(c, okno, z_karty):
    """Z3560: окно `okno` держит или держало (aktivna/zakryta/perenaznachena) проверку сдачи, на которую заведена карточка z_karty «<Z>-priemka[N]»? → статус | ''. Для мерила пула: повторная выдача такой пары — не петля."""
    m = KARTA_S3_RE.fullmatch(str(z_karty))
    if not m or not _tablica_est(c):
        return ''
    r = c.execute("SELECT status FROM priemka_proverka WHERE z=? AND proveryayushchij=? AND status IN ('aktivna','zakryta','perenaznachena') ORDER BY id DESC LIMIT 1", (m.group(1), kto_norm(okno))).fetchone()
    return r['status'] if r else ''


def priemka_s5_est(c, z):
    """Д5 глаза c6: у ТЕКУЩЕЙ версии сдачи z уже есть проверка по s5 — любого статуса (активная, с вердиктом, переназначенная: версию отдаёт s5, не s3) — второй путь (задача «<Z>-priemka» s3)
    не нужен. Нет таблицы — False."""
    if not _tablica_est(c):
        return False
    ver = _versiya_sdachi(c, z)[0]
    return ver is not None and c.execute("SELECT 1 FROM priemka_proverka WHERE z=? AND versiya=? LIMIT 1", (z, ver)).fetchone() is not None


def priemka_ochered(c, napr=None, tolko_zanyatye=False):
    """Сданные задачи, ждущие проверки: [dict(z, napr, versiya, sdana_t, ozhidayut, proveryayushchij, ispolniteli)] в порядке выдачи (сперва те, на кого ждут, затем старые). Только чтение.
    Не входят: задачи-приёмки s3, версии с вердиктом, сдачи, уже ушедшие в «<Z>-priemka» s3 (одна сдача — один канал); tolko_zanyatye=True (пул s11) — скрывает лишь сдачи, чью s3-приёмку уже взяли или сдали. Таблицы проверок нет (старая схема, база только для чтения) — проверок нет."""
    ozh = _ozhidaemye(c)
    est = _tablica_est(c)
    aktivnye = {(p['z'], p['versiya']): p['proveryayushchij'] for p in c.execute("SELECT z, versiya, proveryayushchij FROM priemka_proverka WHERE status='aktivna'")} if est else {}
    zakryty = {(p['z'], p['versiya']) for p in c.execute("SELECT z, versiya FROM priemka_proverka WHERE status='zakryta'")} if est else set()      # вердикт дан — версия ждёт решения ведущего (prinyat/vernut), не хвост проверки
    out = []
    for r in c.execute("SELECT * FROM zadachi WHERE sost='na_priemke' ORDER BY id").fetchall():
        if imya_priemki(r['z']) or (napr is not None and str(r['napr']) != str(napr)):      # s36: и человеческая приёмка проверки s5 не порождает
            continue
        ver, t = _versiya_sdachi(c, r['z'])
        if ver is None or (r['z'], ver) in zakryty or _est_priemka_s3_novee(c, r['z'], ver, tolko_zanyatye):
            continue
        zhdut = any(re.search(re.escape(r['z']) + r'(?![\w-])', p) for p in ozh)
        out.append(dict(z=r['z'], napr=r['napr'], versiya=ver, sdana_t=t, ozhidayut=zhdut, proveryayushchij=aktivnye.get((r['z'], ver)), ispolniteli=_ispolniteli(c, r['z'], r['ispolnitel']), prioritet=int(r['prioritet'] or 5)))
    out.sort(key=lambda x: (not x['ozhidayut'], x['sdana_t'], x['z']))
    return out


def okna_ne_vydavat_s5(c, x, teper=None):
    """Z2715: окна, которым сдачу x (s5) выдавать повторно нельзя: давшие вердикт/освобождённые по ЭТОЙ версии + карантин пары «<Z>-priemka» (так её видит мерило пула). Одно условие — для пула и vzyat_priemku."""
    t = int(teper if teper is not None else time.time())
    return proverivshie_versii(c, x['z'], x['versiya']) | {o for o, zz in karantin_chitat(t) if zz in (x['z'], x['z'] + '-priemka')}


def priemka_vybrat(c, kto, napr=None, z=None):
    """Что получил бы проверяющий kto сейчас — БЕЗ записи (для сухих проб и как ядро vzyat_priemku). → dict | None. У окна уже есть активная проверка — UzheVzyataError.
    z (s11) — пул назначил именно эту сдачу: берётся только она (занята / автор / лимит — None), а не первая по очереди."""
    kto = kto_norm(kto)
    if not kto:
        raise OcheredError('укажи --kto (своё окно, например a8)')
    est = _tablica_est(c)
    if est and c.execute("SELECT 1 FROM priemka_proverka WHERE status='aktivna' AND proveryayushchij=?", (kto,)).fetchone():
        raise UzheVzyataError(f'{kto}: уже проверяет сдачу — сначала вердикт (priemka-verdikt)')
    spisok = priemka_ochered(c, tolko_zanyatye=True)                       # (s11) готовая s3-приёмка сдачу не скрывает — её снимет vzyat_priemku; хвост считается по всем направлениям: проверяющие — общий пул окон
    st = dict(rezhim='priemka', napr=napr, z=z, spisok_s5=spisok, kesh={})
    for x in spisok:      # Z2534: решение по каждой сдаче — единая dopusk_okna (исполнители, занята, направление, Z, Фигма, лимит проверяющих) — то же, что видит планировщик пула
        if dopusk_okna(c, dict(z=x['z'], napr=x['napr'], s5=x), kto, st)[0]:
            return x
    return None


def vzyat_priemku(c, kto, napr=None, teper=None, z=None):
    """Закрепить проверяющего за версией сдачи одной транзакцией. → dict сдачи | None (проверять нечего или лимит проверяющих). Двое одну версию не возьмут, одно окно — одну проверку.
    Z180-ochered-s11: взяв версию, снимает ГОТОВЫЕ (никем не взятые) s3-приёмки «<Z>-priemka[N]» этой сдачи — один путь на версию (взятую окном s3-приёмку priemka_ochered уже не показывает)."""
    t = int(teper if teper is not None else time.time())
    with _Tx(c):
        _priemka_uborka(c, t)
        x = priemka_vybrat(c, kto, napr, z=z)
        if not x:
            return None
        c.execute("INSERT INTO priemka_proverka (z, versiya, proveryayushchij, vzyata_t, priznak_t, status) VALUES (?,?,?,?,?, 'aktivna')", (x['z'], x['versiya'], kto_norm(kto), t, t))
        _log(c, t, x['z'], x['napr'], kto_norm(kto), 'priemka-vzyata', f'версия сдачи {x["versiya"]}')
        for r in c.execute("SELECT id, z, napr, sozd_t FROM zadachi WHERE z GLOB ? AND sost='gotova'", (x['z'] + '-priemka*',)).fetchall():
            if re.fullmatch(re.escape(x['z']) + r'-priemka\d*', r['z']) and int(r['sozd_t']) >= int(x['sdana_t'] or 0) and eto_priemka(c, r['z']):
                c.execute("UPDATE zadachi SET sost=?, shag_t=?, shag='снята' WHERE id=? AND sost='gotova'", (SNYATA, t, r['id']))
                _log(c, t, r['z'], r['napr'], kto_norm(kto), 'snyata', f'сдачу {x["z"]} проверяет {kto_norm(kto)} через vzyat-priemku (s5), второй путь не нужен')
        _snyat_karty_starogo_puti(c, t, x['z'])      # Z3560: и карточки, заведённые вручную (не обходом), и уже выданная этому же окну
    return x


def priemka_otpustit(c, z, kto, prichina, teper=None):
    """Z180-ochered-s11: проверка не дошла до окна (пул) — закрыть её как «perenaznachena», версия снова свободна. → True, если активная проверка была."""
    t = int(teper if teper is not None else time.time())
    with _Tx(c):
        n = c.execute("UPDATE priemka_proverka SET status='perenaznachena', zakryta_t=? WHERE z=? AND proveryayushchij=? AND status='aktivna'", (t, z, kto_norm(kto))).rowcount
        if n:
            _log(c, t, z, None, kto_norm(kto), 'priemka-perenaznachena', str(prichina)[:200])
    return bool(n)


def priemka_priznak(c, kto, teper=None):
    """Признак работы проверяющего (обход видит его в ХОД/панели — priemka_zadachami.priemka_priznaki — или он сам отметился): сдвигает отсчёт 15 мин, назад не двигает.
    teper — время самого признака (строка в ХОД 10 мин назад — это teper−10 мин). → True, если у окна есть активная проверка."""
    t = int(teper if teper is not None else time.time())
    with _Tx(c):
        n = c.execute("UPDATE priemka_proverka SET priznak_t=MAX(priznak_t, ?) WHERE status='aktivna' AND proveryayushchij=?", (t, kto_norm(kto))).rowcount
    return bool(n)


def priemka_aktivnye(c):
    """Активные проверки: [dict(z, kto, priznak_t)]. Таблицы нет — пусто. Только чтение."""
    if not _tablica_est(c):
        return []
    return [dict(z=p['z'], kto=p['proveryayushchij'], priznak_t=p['priznak_t']) for p in c.execute("SELECT z, proveryayushchij, priznak_t FROM priemka_proverka WHERE status='aktivna' ORDER BY id")]


def priemka_perenaznachit(c, teper=None, minut=PRIEMKA_BEZ_PRIZNAKOV_MIN, suho=False, priznaki=None, predel=PRIEMKA_PREDEL_MIN):
    """Проверки без признаков работы ≥ minut мин (и устаревшие) закрываются — версия снова свободна для другого окна. → [dict(z, kto, minut, prichina)]. suho — только список, ничего не пишет.
    priznaki — {окно: время признака, найденного обходом, но ещё не записанного} (в сухом прогоне обход ничего не пишет, но и «переназначил бы» не должно врать).
    predel — проверка без вердикта дольше стольких минут от взятия закрывается и при живых признаках (окно «занято», а вердикта нет)."""
    t = int(teper if teper is not None else time.time())
    out = []
    try:
        aktivnye = c.execute("SELECT * FROM priemka_proverka WHERE status='aktivna' ORDER BY id").fetchall()
    except sqlite3.OperationalError:      # таблицы ещё нет (сухая проба на живой базе, открытой только для чтения, до первой записи схемы) — проверять нечего
        return out
    for p in aktivnye:
        z = c.execute('SELECT sost FROM zadachi WHERE z=?', (p['z'],)).fetchone()
        ustarela = not (z and z['sost'] == 'na_priemke' and _versiya_sdachi(c, p['z'])[0] == p['versiya'])
        m = int((t - max(p['priznak_t'], int((priznaki or {}).get(p['proveryayushchij'], 0)))) // 60)
        dolgo = int((t - int(p['vzyata_t'] or t)) // 60)
        if not ustarela and m < minut and dolgo < predel:
            continue
        prichina = 'задача уже не на приёмке или сдана заново' if ustarela else (f'{m} мин без признаков работы' if m >= minut else f'{dolgo} мин без вердикта (предел {predel})')
        out.append(dict(z=p['z'], kto=p['proveryayushchij'], minut=m, prichina=prichina))
        if suho:
            continue
        with _Tx(c):
            c.execute("UPDATE priemka_proverka SET status=?, zakryta_t=? WHERE id=? AND status='aktivna'", ('ustarela' if ustarela else 'perenaznachena', t, p['id']))
            _log(c, t, p['z'], None, p['proveryayushchij'], 'priemka-perenaznachena', out[-1]['prichina'])
    return out


def _proverit_verdikt(itog, sha, punkty, prichina):
    itog = str(itog or '').strip().upper()
    if itog not in ITOGI_VERDIKTA:
        raise OcheredError(f'итог вердикта: PASS или CHANGES, а не «{itog}»')
    sha = str(sha or '').strip().lower()
    if not RE_SHA.fullmatch(sha):
        raise OcheredError('нужен SHA проверенного коммита (7–40 шестнадцатеричных знаков)')
    if not isinstance(punkty, dict) or {str(k) for k in punkty} != {str(i) for i in range(1, PUNKTOV_CHEKLISTA + 1)}:
        raise OcheredError(f'вердикт — все {PUNKTOV_CHEKLISTA} пунктов review-checklist (1…{PUNKTOV_CHEKLISTA}); пустой пункт — «N/A: причина»')
    ok = {}
    for k, v in punkty.items():
        v = str(v).strip()
        if v.lower() in ('ok', 'netu'):
            ok[str(k)] = v.lower()
        elif re.fullmatch(r'(?i)n/a:\s*\S.{2,}', v):
            ok[str(k)] = v
        else:
            raise OcheredError(f'пункт {k}: «ok», «netu» или «N/A: причина» (а не «{v}»)')
    if itog == 'PASS' and 'netu' in ok.values():
        raise OcheredError('PASS с пунктом «netu» невозможен — это CHANGES')
    if itog == 'CHANGES' and not str(prichina or '').strip():
        raise OcheredError('CHANGES без причины возврата невозможен')
    return itog, sha, ok, str(prichina or '').strip()


def priemka_verdikt(c, z, kto, itog, sha, punkty, prichina='', teper=None):
    """Структурированный вердикт проверяющего (14 пунктов, SHA, причина возврата). Закрывает проверку; задачу НЕ принимает и не возвращает — это делает ведущий (prinyat / vernut)."""
    t = int(teper if teper is not None else time.time())
    itog, sha, punkty, prichina = _proverit_verdikt(itog, sha, punkty, prichina)
    with _Tx(c):
        p = c.execute("SELECT * FROM priemka_proverka WHERE z=? AND proveryayushchij=? AND status='aktivna'", (z, kto_norm(kto))).fetchone()
        if not p:
            raise OcheredError(f'{z}: у {kto_norm(kto)} нет активной проверки этой задачи (переназначена или не брал)')
        if _versiya_sdachi(c, z)[0] != p['versiya'] or _zadacha(c, z)['sost'] != 'na_priemke':
            raise OcheredError(f'{z}: сдача изменилась — проверка устарела, возьми заново (vzyat-priemku)')
        v = json.dumps(dict(itog=itog, sha=sha, punkty=punkty, prichina=prichina), ensure_ascii=False)
        c.execute("UPDATE priemka_proverka SET status='zakryta', zakryta_t=?, verdikt=? WHERE id=?", (t, v, p['id']))
        _log(c, t, z, _zadacha(c, z)['napr'], kto_norm(kto), 'priemka-verdikt', f'{itog} {sha}' + (f' · {prichina}' if prichina else ''))
        _snyat_karty_starogo_puti(c, t, z)      # Z3560: проверка этой версии дана старым путём — карточки «<Z>-priemka[N]» s3 ей не нужны (готовую снять, выданную этому окну закрыть)
    return json.loads(v)


def priemka_sostoyanie(c):
    """Сводка для пробы: хвост, лимит проверяющих, кто что проверяет, что ждёт. Только чтение."""
    spisok = priemka_ochered(c)
    return dict(hvost=len(spisok), limit=priemka_limit(len(spisok)), aktivno=sum(1 for x in spisok if x['proveryayushchij']),
                zhdut=[x['z'] for x in spisok if not x['proveryayushchij']], proveryayut={x['z']: x['proveryayushchij'] for x in spisok if x['proveryayushchij']})


# ── Z3186 (слово директора 21:21, замечание p20 к Z2887): задача кода без путей в «файлы:» → предупреждение при dobavit, не отказ ─────────────────────
FORMAT_FAJLOV = 'файлы: tools/a.py, tools/tests/test_b.py'
KOD_METKA_RE = re.compile(r'(?<!\w)КОД(?!\w)')      # «[без Фигмы] КОД · …» — явно задача кода
NE_KOD_RE = re.compile(r'(?i)только\s+чтени|служебн|замер|измер|чтени[ея]\s+(?:агент|лист)')      # чтение, замер, служебная — кода нет, путей не будет
NE_KOD_ZONA = 200      # смысл задачи — в начале текста; дальше бриф может упоминать «чтение/замер» (в том числе этот)
HOD_ZAPIS_KOM = '/home/pakar/igor/remlab/tools/direktor/bin/hod-zapis'      # метку [ЧЧ:ММ] по Лондону ставит он сам; текст — со stdin


def zadacha_koda(c, z, tekst):
    """Z3186: задача, где пути «файлы:» нужны: не пустая, не приёмка (имя «-priemka» или текст «приёмка Z…»), не Фигма, не чтение/замер/служебная (по началу текста;
    метка «КОД» в начале перевешивает)."""
    t = str(tekst or '')
    if not t.strip():
        return False
    if PRIEMKA_RE.search(str(z)) or PRIEMKA_TEKST_RE.match(t) or PRIEMKA_TEKST_NE_RE.match(t):
        return False
    if figma_zadacha(c, z, t):
        return False
    glava = t[:NE_KOD_ZONA]
    return bool(KOD_METKA_RE.search(glava)) or not NE_KOD_RE.search(glava)


def pred_bez_putej(c, z, tekst):
    """Z3186: строка предупреждения, если у задачи кода нет путей в «файлы:» (и нет метки «файлы: нет — причина»); иначе ''. Ничего не пишет."""
    R = _raspredelenie()
    if R is None or not zadacha_koda(c, z, tekst):
        return ''
    if R.fajly_est(tekst) or R.fajly_net_s_prichinoj(tekst):
        return ''
    return f'⚠ у {z} нет путей в «файлы:» — защита от пересечений не сработает; формат: «{FORMAT_FAJLOV}»'


def predupredit_bez_putej(c, r, kto, hod_tekst='', pisat=None):
    """Z3186: r — только что добавленная задача (результат dobavit). → (предупреждение или '', записано ли в ХОД). В ХОД — ОДНА строка на задачу: если такая уже есть в
    hod_tekst, повторно не пишем. pisat(строка) → bool — запись в ХОД (None — не писать)."""
    z = r['z']
    pred = pred_bez_putej(c, z, r.get('tekst'))
    if not pred:
        return '', False
    if pisat is None or f'⚠ у {z} нет путей' in str(hod_tekst or ''):
        return pred, False
    return pred, bool(pisat(f'{kto_norm(kto) if kto else "очередь"} → {pred}'))


def _hod_zapisat(stroka, hod_fajl=None):
    """Z3186: строку — в ХОД. hod_fajl (тесты, --hod-fajl) — дописать в этот файл; иначе ssh на pakardev → hod-zapis (текст со stdin). Сбой не роняет dobavit: False."""
    try:
        if hod_fajl:
            with open(os.path.expanduser(hod_fajl), 'a', encoding='utf-8') as f:
                f.write(stroka + '\n')
            return True
        r = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5', HOD_SSH, HOD_ZAPIS_KOM], input=stroka, capture_output=True, text=True, timeout=25)
        return r.returncode == 0
    except Exception:  # noqa: BLE001 — ХОД недоступен: задача уже в очереди, предупреждение остаётся на экране
        return False


def main(argv=None):
    """CLI. Замечание: любая команда открывает базу обычным otkryt() — он дописывает схему (CREATE TABLE/INDEX IF NOT EXISTS, данные не меняются), поэтому и `vzyat-priemku --suho`, и
    `priemka-spisok` «на запись» открываются; сами эти команды в таблицы ничего не пишут. Сухие пробы ОБХОДА открывают базу только для чтения (otkryt_chtenie) и таблицу проверок читают через _tablica_est."""
    a = list(sys.argv[1:] if argv is None else argv)
    if not a or a[0] in ('-h', '--help'):
        print('ochered-rabochih dobavit Z|- napr (без Z — номер выдаётся сам, в тексте {Z} = выданный номер) [--kto K] [--prior N] [--srok ЧЧ:ММ] [--tekst Т] (в тексте задачи кода — «' + FORMAT_FAJLOV + '»; без путей по смыслу — «файлы: нет — причина») | vzyat --kto K [--napr N] | shag Z --kto K ТЕКСТ | zhdet Z --kto K [ПРИЧИНА] | '
              'novyj-nomer [--bez-hod] | sdat Z --kto K [--dalshe [--napr N]] РЕЗУЛЬТАТ | prinyat Z --kto K | vernut Z --kto K ПРИЧИНА | spisok [--napr N] [--json] | zapas | metriki N [--chas H] [--vedushchie] | osvobodit Z --kto K [--zhdet] [ПРИЧИНА] | razbudit Z --kto K [ПРИЧИНА] | snyat Z --kto K --prichina ТЕКСТ (только готовую) | zastoyalis [--min M] | metriki-vse [--chas H]')
        return 0
    if not dostupna():
        print('очередь живёт на router: ssh -o BatchMode=yes common@192.168.0.195 /home/common/.local/bin/ochered-rabochih …')
        print('Z180-ochered-s52: своё окно очередь берёт из панели — по ssh передай его так: ssh -o BatchMode=yes common@192.168.0.195 "OCHERED_OKNO=$(tmux display-message -p -t $TMUX_PANE \'#S:#W\') /home/common/.local/bin/ochered-rabochih …"; '
              '--kto должен совпасть с этим окном')
        return 5
    kom = a.pop(0)
    kto = _arg(a, '--kto', '')
    try:
        if kom in OKNO_KOMANDY:
            sverit_okno(kto)      # Z180-ochered-s52: --kto — своё окно (панель $TMUX_PANE), а не «активное»
        c = otkryt()
        if kom == 'dobavit':
            prior, srok, tekst = _arg(a, '--prior', '5'), _arg(a, '--srok', ''), _arg(a, '--tekst', '')
            bez_hoda = '--bez-hod' in a
            if bez_hoda:
                a.remove('--bez-hod')
            hod_fajl, reestr_fajl = _arg(a, '--hod-fajl'), _arg(a, '--reestr')
            hod_tekst = ''
            if len(a) == 2 and a[0] in ('-', 'Z-avto') and a[1].isdigit():      # «dobavit - N …» — то же, что «dobavit N …»
                a = [a[1]]
            avto = len(a) == 1 and a[0].isdigit()      # «dobavit N …» без номера — следующий свободный Z (очередь + реестр + ХОД); Z4230: номер и вставка — одна транзакция BEGIN IMMEDIATE
            if avto:
                hod_tekst, hod_ok = ('', False) if bez_hoda else _chitat_hod(hod_fajl)
                if not hod_ok and not bez_hoda:
                    raise OcheredError('ХОД не прочитан — номер без него может совпасть с выданным вручную (Z420); повтори или явно --bez-hod')
                r = dobavit_avto(c, a[0], kto=kto, prioritet=prior, srok=srok, tekst=tekst, reestr=_chitat_reestr(reestr_fajl), hod=hod_tekst)
            else:
                r = dobavit(c, a[0], a[1], kto=kto, prioritet=prior, srok=srok, tekst=tekst)
            print(f'{r["z"]} добавлена' + (' (номер выдан автоматически)' if avto else '') + f': направление {r["napr"]}, приоритет {r["prioritet"]}')
            if not bez_hoda and not hod_tekst and pred_bez_putej(c, r['z'], r.get('tekst')):      # Z3186: нужна ли запись — смотрим ХОД, чтобы не писать второй раз
                hod_tekst = _chitat_hod(hod_fajl)[0]
            pred, zapisano = predupredit_bez_putej(c, r, kto, hod_tekst=hod_tekst, pisat=None if bez_hoda else (lambda s: _hod_zapisat(s, hod_fajl)))
            if pred:
                print(pred + (' — записано в ХОД' if zapisano else ' — в ХОД не записано'))
        elif kom == 'vzyat':
            napr_v = _arg(a, '--napr')
            r = vzyat(c, kto, napr=napr_v, kopii=True)      # Z4368: запрет новых копий — пометка в тексте
            if not r:
                print('строка в ХОД: ' + stroka_rezultata(kto, napr_v, 'pusto'))      # Z180-ochered-s15: «очередь пуста» — результат очереди
                print('нет готовых задач — работу не придумываем; бери первый незакрытый пункт плана направления (ХОД за час)')
                return 3
            print(f'{r["z"]}\tнаправление {r["napr"]}\t{r["tekst"] or ""}\tсрок {r["srok"] or "—"}' + (f'\tвозвращена: {r["vozvrat"]}' if r.get('vozvrat') else ''))
            if stroka_kontekst(c, r['z']):
                print(stroka_kontekst(c, r['z']))      # Z180-ochered-s52: контекст прежнего исполнителя — вместе с брифом
            if r.get('kopii_stroka'):
                print('строка в ХОД: ' + r['kopii_stroka'])      # Z4368: запрет копий не проверен — не чаще раза в 30 мин
            print('строка в ХОД: ' + stroka_rezultata(kto, r['napr'], 'vzyata', z=r['z'], srok=r['srok'] or ''))
        elif kom == 'vzyat-priemku':
            suho = '--suho' in a
            if suho:
                a.remove('--suho')
            napr = _arg(a, '--napr')
            r = priemka_vybrat(c, kto, napr) if suho else vzyat_priemku(c, kto, napr=napr)
            if not r:
                print('нет сдач для проверки (или проверяющих уже достаточно) — работу не придумываем')
                return 3
            print(('сухо: получил бы ' if suho else '') + f'{r["z"]}\tнаправление {r["napr"]}\tверсия сдачи {r["versiya"]}' + ('\tна неё ждут другие задачи' if r['ozhidayut'] else ''))
        elif kom == 'priemka-priznak':
            print('отмечено' if priemka_priznak(c, kto) else 'у окна нет активной проверки')
        elif kom == 'priemka-verdikt':
            itog, sha, prichina, ps = _arg(a, '--itog'), _arg(a, '--sha'), _arg(a, '--prichina', ''), _arg(a, '--punkty', '')
            punkty = dict(x.split('=', 1) for x in ps.split(';') if '=' in x)      # «1=ok;2=ok;5=N/A: нет тестов;…» — разделитель «;»
            print(json.dumps(priemka_verdikt(c, a[0], kto, itog, sha, punkty, prichina), ensure_ascii=False))
        elif kom == 'priemka-spisok':
            print(json.dumps(priemka_sostoyanie(c), ensure_ascii=False))
        elif kom == 'sdat' and '--dalshe' in a:      # Z180-ochered-s15: сдать и сразу взять следующую; последняя строка — для ХОД окна. Код: 0 взята, 3 очередь пуста, 4 отказ (сдача записана)
            a.remove('--dalshe')
            napr = _arg(a, '--napr')
            z, tekst = a[0], ' '.join(a[1:])
            o = sdat_i_vzyat(c, z, kto, tekst, napr=napr)
            print(f'{z}: sdat — записано')
            if o['zadacha']:
                r = o['zadacha']
                print(f'{r["z"]}\tнаправление {r["napr"]}\t{r["tekst"] or ""}\tсрок {r["srok"] or "—"}' + (f'\tвозвращена: {r["vozvrat"]}' if r.get('vozvrat') else ''))
                if stroka_kontekst(c, r['z']):
                    print(stroka_kontekst(c, r['z']))      # Z180-ochered-s52
                if r.get('kopii_stroka'):
                    print('строка в ХОД: ' + r['kopii_stroka'])      # Z4368
            print('строка в ХОД: ' + o['stroka'])
            return {'vzyata': 0, 'pusto': 3}.get(o['itog'], 4)
        elif kom in ('shag', 'sdat', 'vernut', 'zhdet', 'prinyat'):
            z, tekst = a[0], ' '.join(a[1:])
            if kom == 'zhdet' and tekst.strip():
                trebuetsya_shag(c, z, kto, 'ожиданием')      # Z180-ochered-s52: «жду» без шага = потеря контекста при передаче
            res = {'shag': lambda: shag(c, z, kto, tekst), 'sdat': lambda: sdat(c, z, kto, tekst), 'vernut': lambda: vernut(c, z, kto, tekst),
                   'zhdet': lambda: zhdet(c, z, kto, tekst), 'prinyat': lambda: prinyat(c, z, kto)}[kom]()
            print(f'{z}: {kom} — записано')
            for stroka in stroka_zakrytiya(kto, z, res or []):      # Z180-ochered-s46b: приёмки, закрытые кодом вместе с основой — по строке в ХОД
                print('строка в ХОД: ' + stroka)
        elif kom == 'spisok':
            sp = spisok(c, napr=_arg(a, '--napr'), sost=_arg(a, '--sost'))
            if '--json' in a:
                print(json.dumps(sp, ensure_ascii=False))
            else:
                for r in sp:
                    print(f'{r["z"]}\tнапр {r["napr"]}\tприор {r["prioritet"]}\t{r["sost"]}\t{r["ispolnitel"] or "—"}\t{r["shag"] or ""}' + (f'\tждёт: {r["zhdet_prichina"]}' if r['zhdet_prichina'] else ''))
        elif kom == 'novyj-nomer':
            hod_tekst, hod_ok = ('', False) if '--bez-hod' in a else _chitat_hod(_arg(a, '--hod-fajl'))
            r = novyj_nomer(c, _chitat_reestr(_arg(a, '--reestr')), hod_tekst)
            print(f'{r["z"]}\tпоследний занятый {r["posledniy"]} (' + ', '.join(f'{k} {v}' for k, v in r['po_istochnikam'].items()) + ')')
            if not hod_ok:
                print('❗ ХОД не прочитан — номер по очереди и реестру; перед записью найди Z в ХОД: ssh pakar@192.168.0.44 "grep -c Z' + r['z'][1:] + ' ~/remlab-logs/T-20261225-proverka/hod.txt"')
            print('номер не резервируется — между этим вызовом и dobavit его может занять другой ведущий (Z4230: три случая за час). Без гонки: «ochered-rabochih dobavit N --tekst \'… {Z} …\'» — номер выдаётся и задача кладётся одной транзакцией, первой строкой печатается выданный номер')
        elif kom == 'zapas':
            for n, d in zapas(c).items():
                print(f'направление {n}: готово {d["zapas"]} · взято {d["vzyata"]} · на приёмке {d["na_priemke"]} · принято {d["prinyata"]}' + (' · запас ниже целевых двух (работу не придумываем; но при направлении < 100 % и пустой очереди обход сам просит ведущего положить пункты сверки — Z436)' if d['nizhe_celi'] else ''))
        elif kom == 'osvobodit':
            zh = '--zhdet' in a
            if zh:
                a.remove('--zhdet')
            trebuetsya_shag(c, a[0], kto, 'освобождением (переносом)')      # Z180-ochered-s52: СВОЮ задачу окно освобождает только с шагом; ведущий/обход за другого — без требования
            osvobodit(c, a[0], kto, ' '.join(a[1:]), zhdet=zh)
            pz = pauza_prichina(c, _zadacha(c, a[0]))
            print(f'{a[0]}: освобождена — снова готова' + (f', но НЕ выдаётся: ждёт «{pz}» (снять — razbudit {a[0]} --kto <ведущий|директор>)' if pz else ''))
        elif kom == 'kontekst':      # Z180-ochered-s52: бриф задачи + последний шаг прежнего исполнителя (для передачи и пинка «продолжай Z»)
            r = _zadacha(c, a[0])
            print(f'{r["z"]}\tнаправление {r["napr"]}\t{r["tekst"] or ""}')
            print(stroka_kontekst(c, r['z']) or 'шагов по этой задаче ещё не записано')
        elif kom == 'razbudit':
            r = razbudit(c, a[0], kto, ' '.join(a[1:]))
            print(f'{r["z"]}: пауза выдачи снята — снова в очереди направления {r["napr"]}')
        elif kom == 'snyat':
            prichina = _arg(a, '--prichina', '')
            snyat(c, a[0], kto, prichina)
            print(f'{a[0]}: снята с очереди ({prichina})')
        elif kom == 'zastoyalis':
            for r in zastoyalis(c, minut=float(_arg(a, '--min', '60'))):
                print(f'{r["z"]}\tнапр {r["napr"]}\t{r["ispolnitel"]}\tбез шага {r["minut"]} мин\t{r["shag"] or ""}' + (f'\tжду: {r["zhdet"]}' if r['zhdet'] else ''))
        elif kom == 'uborka-priemok':      # Z180-ochered-s46b: без режима — сухо; --primenit только с --slovo
            primenit, s_cr, fajl, slovo = '--primenit' in a, '--s-cr' in a, _arg(a, '--fajl'), _arg(a, '--slovo', '')
            stroki = uborka_spisok(c)
            if fajl:
                with open(os.path.expanduser(fajl), 'w', encoding='utf-8') as f:
                    f.write(uborka_tsv(stroki))
            sv = uborka_svodka(c, stroki)
            print(f'висящих приёмок: {sv["visyat"]} из {sv["na_priemke"]} на приёмке · PASS {sv["pass_"]} · CR {sv["cr"]} · без вердикта {sv["bez_verdikta"]}' + (f' · список: {fajl}' if fajl else ''))
            print(f'после уборки на приёмке останется: {sv["ostanetsya_bez_cr"]} (CR не трогаем) / {sv["ostanetsya_vse"]} (с --s-cr)')
            if primenit:
                o = uborka_primenit(c, slovo, s_cr=s_cr)
                print(f'применено: закрыто {o["zakryto"]} · CR пропущено {o["propusheno_cr"]} · копия базы {o["kopiya"]}')
                sv2 = uborka_svodka(c)
                print(f'на приёмке осталось: {sv2["na_priemke"]}')
                print('строка в ХОД: ' + f'{kto_norm(kto) or "uborka"} → уборка висящих приёмок применена: закрыто {o["zakryto"]}, CR пропущено {o["propusheno_cr"]}, на приёмке осталось {sv2["na_priemke"]}, копия {o["kopiya"]}')
            else:
                import random
                for x in random.sample(stroki, min(5, len(stroki))):
                    print(f'  {x["priemka"]} · основа {x["osnova"]} · принял {x["kem"] or "?"} · {x["verdikt"] or "без вердикта"}')
                print('сухо: ничего не менялось')
        elif kom == 'avtopriem':      # Z180-ochered-s46: автопринятие по PASS; без --primenit — сухо, --primenit только при включённом ключе
            import avtopriem
            return avtopriem.cli(c, a, kto)
        elif kom == 'avtopriem-klyuch':      # on|off — включает/выключает директор
            import avtopriem
            if not kto or not a or a[0] not in ('on', 'off'):
                raise OcheredError('avtopriem-klyuch on|off --kto КТО')
            avtopriem.klyuch_postavit(a[0] == 'on')
            print('автопринятие: ключ ' + ('ВКЛ' if a[0] == 'on' else 'выкл') + f' (поставил {kto_norm(kto)})')
        elif kom == 'okna':
            print(json.dumps({str(n): k for n, k in okna_po_napr(c).items()}))
        elif kom == 'dostupnye':      # Z180-ochered-s54: R по направлениям (общее правило с пулом); --json — {"напр": R}
            r_ = dostupnye_po_napr(c, zhivye=zhivye_okna(c))
            print(json.dumps({str(n): k for n, k in r_.items()}) if '--json' in a else '\n'.join(f'напр {n}: R={k}' for n, k in r_.items()))
        elif kom == 'zapas-stat':      # Z2371: запас на 3 ч по статистике окон и длительности за 24 ч; --json — {"напр": {okna, t_min, popytok, istochnik, w, r}}
            import zapas_statistika as ZS
            st_ = ZS.po_napr(c)
            if '--json' in a:
                print(json.dumps({str(n): d for n, d in st_.items()}, ensure_ascii=False))
            else:
                print('\n'.join(f'напр {n}: R={d["r"]} из норма={d["w"]} · окон {d["okna"]} · T {d["t_min"]} мин ({d["popytok"]} попыток, {d["istochnik"]})' for n, d in st_.items()) or 'окон в снимках нет')
        elif kom == 'metriki-vse':
            print('\n'.join(metriki_stroki(c, chas=float(_arg(a, '--chas', '1')))))
        elif kom == 'metriki':
            chas = float(_arg(a, '--chas', '1'))
            print(json.dumps(metriki(c, a[0], chas=chas, rol='vedushchij' if '--vedushchie' in a else 'rabochij'), ensure_ascii=False))
        else:
            print(f'неизвестная команда {kom}')
            return 2
    except OcheredError as e:
        print(f'❗ {e}')
        return 4
    except (sqlite3.Error, OSError) as e:
        print(f'❗ база очереди недоступна: {e} ({put_db()}) — задачу не потеряли, повтори позже; директору — строкой')
        return 6
    except (IndexError, ValueError):
        print('не хватает или неверны параметры — ochered-rabochih --help')
        if kom == 'dobavit':
            print('dobavit Z|- napr [--kto K] [--prior N] [--srok ЧЧ:ММ] [--tekst Т]; в тексте задачи кода — пути: «' + FORMAT_FAJLOV + '» (без путей по смыслу — «файлы: нет — причина»)')
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
