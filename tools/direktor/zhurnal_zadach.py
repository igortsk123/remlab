#!/usr/bin/env python3
"""ЖУРНАЛ ЗАДАЧ (план советника v2.2 «журнал + будильник», T-20261223-zhurnal-budilnik, § 1, 9.2–9.6): состояние каждой задачи Zn — свёртка одного дописываемого файла.

Пишет ТОЛЬКО эта команда (`zadacha`): проверка и запись — под одним flock; у события свой ID от вызывающего (повтор с тем же ID и тем же содержимым — прежний ответ без дубля,
тот же ID с другим содержимым — отказ «коллизия»); `--ver N` — сколько событий по этой Z видел вызывающий (не совпало — «перечитай»); ответ — после fsync;
битый хвост (нет «\\n») запрещает запись до `pochinit`. Полномочия: команды директора — `--dt` (ключ из ~/.local/state/remlab/direktor.klyuch, в журнале — только его sha256),
команды работника — `--nz` (ключ поручения, выдаётся при `naznacheno`, в журнале — sha256). Честно: все — сессии одной учётки, подписи нет; защита — от ошибки и срезанного угла,
запись мимо команды ОБНАРУЖИВАЕТСЯ (цепочка хешей + боковой индекс: `proverit`).

Файлы (каталог ZHURNAL_ZADACH_DIR или ~/.local/state/remlab/zhurnal-zadach): zhurnal.jsonl (события), indeks.jsonl (номер, хеш), brify/<поручение>.md (точный бриф), zhurnal.lock.
Сроки — полное время UTC «2026-12-24T03:30Z». Результат СДАЛ — неизменяемый: SHA коммита (40 hex) или sha256 файла (64 hex); ЗАКРЫТ сверяет тот же хеш.

  novaya Z «текст» [--tg М/БОТ/ID/REV]     ochered Z [--mesto N] [--prover-do ВРЕМЯ]      naznacheno Z --okno «М/окно» --brief Ф      prinyal Z --poruchenie П --otpechatok Х
  hod Z «что → дальше»      zhdu Z --kogo «…» --do ВРЕМЯ «…»      sdal Z --sha Х «…»      stop Z «…»      zakryt Z --sha Х --proverka «CI: … · живое: …» (у каждой метки — что проверено или N/A: причина)
  zakryt-po-sha Z --sha Х --proverka «…»   (Z180: принятое работой, что уже в main: SHA — предок origin/main, проверяет git; только из НОВАЯ/ОЧЕРЕДЬ)
  otmenena Z (--tg … | «не задача: причина»)      vozvrat Z «…»      pauza Z --tg …      osvobodil Z --prover-do ВРЕМЯ «…»      privyazat Z --tg …      ne-zadacha --tg … «причина»
  ekran-limita [E…] (строки экрана, давшие тревогу «лимит»)
  perenos Z --okno «М/новое окно» (окно задачи сменилось: переезд; статус не меняет)
  priemka Z --okno «М/окно» --sha Х (окно принимает результат Z; статус не меняет)
  pomoshch Z --okno «М/окно» (второе окно по Z — помощь или правка по приёмке, SHA не нужен; статус не меняет)
  obeshchal Z «что обещал» --kogo «кому» [--do ВРЕМЯ, по умолчанию +60 мин, не дальше 48 ч]   (Z127: обещание директора; срок вышел и не отмечено — эпизод «обещание», директору строка)
  obeshchanie-sdelano Z --obeshchanie ID-команды-obeshchal «что сделано» (обещание выполнено или снято)
  pohozhaya «текст» [--tsv Ф] (перед novaya: «уже есть Zn»; novaya --tg без --ne-dubl «чем отличается» при похожей отказывает кодом 4)
  most-hod [--papka ~/remlab-logs] [--dni 2] (hod.txt рабочих → ХОД)      vhod-spisok (закрытые «разобрано» без НЕ-ЗАДАЧИ + кандидаты адреса)      nachat | smena-dt --novyj КЛЮЧ      povtor-brifa Z      sostoyanie [Z]      spisok      proverit      pochinit      import --tsv zadachi.tsv
Код возврата: 0 — готово, 2 — отказ (переход, права, данные), 3 — «перечитай» (--ver), 5 — коллизия ID, 6 — журнал повреждён."""
import argparse
import difflib
import fcntl
import hashlib
import json
import os
import re
import secrets
import sys
from datetime import datetime, timedelta, timezone

DIR = os.environ.get('ZHURNAL_ZADACH_DIR') or os.path.expanduser('~/.local/state/remlab/zhurnal-zadach')
ZHDU_MAKS_CH = 4                         # «ЖДУ до» — не дальше 4 ч, потом продлить новой строкой
OSVOBODIL_MAKS_CH = 24
TEKST_MAKS = 300
RAB = ('prinyal', 'hod', 'zhdu', 'sdal', 'stop')
DIREKTOR = ('novaya', 'ochered', 'naznacheno', 'zakryt', 'otmenena', 'vozvrat', 'pauza', 'osvobodil', 'privyazat', 'priemka', 'pomoshch', 'perenos', 'ne_zadacha', 'smena_dt', 'nachat', 'import_novaya', 'otvet', 'otvet_vstavlen', 'obeshchal', 'obeshchanie_sdelano', 'import_zakryt', 'zakryt_po_sha')
OBESHCHANIE_UMOLCH_MIN = 60                  # Z127: срок обещания по умолчанию — через час (--do не задан)
OBESHCHANIE_MAKS_CH = 48                     # дальше — не обещание, а задача
STATUS_CMD = ('novaya', 'import_novaya', 'ochered', 'naznacheno', 'prinyal', 'hod', 'zhdu', 'sdal', 'stop', 'zakryt', 'otmenena', 'vozvrat', 'pauza', 'osvobodil', 'import_zakryt', 'zakryt_po_sha')   # события, что меняют статус Z
IMENA = dict(novaya='НОВАЯ', ochered='ОЧЕРЕДЬ', naznacheno='НАЗНАЧЕНА', prinyal='ПРИНЯЛ', hod='ХОД', zhdu='ЖДУ', sdal='СДАЛ', stop='СТОП', zakryt='ЗАКРЫТ',
             otmenena='ОТМЕНЕНА', vozvrat='ВОЗВРАТ', pauza='ПАУЗА ВЛАДЕЛЬЦА', osvobodil='ОСВОБОДИЛ', privyazat='ПРИВЯЗКА', priemka='ПРИЁМКА', pomoshch='ПОМОЩЬ', perenos='ПЕРЕНОС', ne_zadacha='НЕ-ЗАДАЧА', smena_dt='СМЕНА ДИРЕКТОРА',
             nachat='НАЧАЛО', import_novaya='НОВАЯ (импорт)', otvet='ОТВЕТ ДИРЕКТОРА', otvet_vstavlen='ОТВЕТ ВСТАВЛЕН', obeshchal='ОБЕЩАНИЕ', obeshchanie_sdelano='ОБЕЩАНИЕ ВЫПОЛНЕНО',
             import_zakryt='ЗАКРЫТ (импорт: сделано до журнала)', zakryt_po_sha='ЗАКРЫТ (по SHA в main)')
STATUSY = dict(novaya='NOVAYA', ochered='OCHERED', naznacheno='NAZNACHENA', prinyal='PRINYAL', hod='HOD', zhdu='ZHDU', sdal='SDAL', stop='STOP', zakryt='ZAKRYT', otmenena='OTMENENA')
ZAKRYTYE = ('ZAKRYT', 'OTMENENA')
ISTORIYA = (*RAB, 'naznacheno', 'vozvrat', 'osvobodil', 'zakryt', 'perenos')               # Z166-n1: события, после которых задача уже не «сделана до журнала» (счётчик `rabota`)
RABOCHIE = ('PRINYAL', 'HOD', 'ZHDU')
OKNO_ZANYATO = ('NAZNACHENA', 'PRINYAL', 'HOD', 'ZHDU', 'SDAL', 'STOP', 'PAUZA')       # окно держит задача в этих статусах
OKNO_DERZHIT = ('NAZNACHENA', 'PRINYAL', 'HOD', 'STOP', 'PAUZA')                     # Z76 (Astra к1 п.2, слово владельца: ожидание не блокирует рабочего): ЖДУ и СДАЛ окно не держат — новая НАЗНАЧЕНА/ПЕРЕНОС в него проходит; прежняя Z остаётся за окном
RX_SHA = re.compile(r'(?:[0-9a-f]{40}|[0-9a-f]{64})')
# Z166 п. 4: ключи с данными — какие берёт каждая команда; ключ, который команда не берёт, — ОТКАЗ (раньше молча терялся). --id/--dt/--nz/--ver/--kto/--poruchenie — у всех.
DANNYE = ('tg', 'okno', 'brief', 'otpechatok', 'sha', 'proverka', 'kogo', 'do', 'prover_do', 'mesto', 'novyj', 'ne_dubl', 'obeshchanie')
KLYUCHI_KOMANDY = dict(novaya=('tg', 'ne_dubl'), ochered=('mesto', 'prover_do'), naznacheno=('okno', 'brief'), prinyal=('otpechatok',), hod=(), zhdu=('kogo', 'do'), sdal=('sha',),
                       stop=(), zakryt=('sha', 'proverka'), zakryt_po_sha=('sha', 'proverka'), otmenena=('tg',), vozvrat=(), pauza=('tg',), osvobodil=('prover_do',), privyazat=('tg',), ne_zadacha=('tg',),
                       perenos=('okno',), priemka=('okno', 'sha'), pomoshch=('okno',), obeshchal=('kogo', 'do'), obeshchanie_sdelano=('obeshchanie',), nachat=('novyj',), smena_dt=('novyj',))


PROVERKA_PRIMER = '--proverka "CI: зелёный на SHA · живое: открыл страницу, увидел X" (нечего проверять — «CI: N/A: причина», «живое: N/A: причина»)'


def proverka_otkaz(tekst):
    """Z76 (Astra к1 п.8): ЗАКРЫТ — проверка названа по меткам «CI:» и «живое:», у каждой — содержание или «N/A: причина» (не просто «ок» и не 10 любых знаков).
    Возвращает текст отказа или None."""
    esli = []
    for metka in ('CI', 'живое'):
        m = re.search(r'(?i)(?<![\w])' + metka + r':\s*(.*?)(?=(?<![\w])(?:CI|живое):|\Z)', tekst, re.S)
        znach = m.group(1).strip(' \t\n·;,.—-') if m else ''
        if re.fullmatch(r'(?i)N/A:?', znach) or len(znach) < 2:
            esli.append(metka)
    if esli:
        return f'--proverka: нужны метки «CI:» и «живое:», у каждой — что проверено или «N/A: причина»; нет содержания у: {", ".join(esli)}. Например {PROVERKA_PRIMER}'
    return None


RX_Z = re.compile(r'Z\d+[а-я]?')
RX_UTC = re.compile(r'\d{4}-\d\d-\d\dT\d\d:\d\dZ')
RX_TG = re.compile(r'[\w.-]+/[\w.-]+/\d+/\d+')
TG_FORMAT = '--tg: машина/бот/номер/редакция, например common/tg-remlab/5667/0'   # Z76 п. 3а: отказ по --tg показывает формат с примером (раньше — только слова)


class Otkaz(Exception):
    def __init__(self, text, kod=2):
        super().__init__(text)
        self.kod = kod


def sha(x):
    return hashlib.sha256(x if isinstance(x, bytes) else str(x).encode('utf-8')).hexdigest()


def kanon(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def utc(x):
    return x.astimezone(timezone.utc)


def iso(t):
    return utc(t).strftime('%Y-%m-%dT%H:%M:%SZ')


def razobrat_utc(s, chto):
    if not (isinstance(s, str) and RX_UTC.fullmatch(s)):
        raise Otkaz(f'{chto}: нужно полное время UTC вида 2026-12-24T03:30Z, а не «{s}»')
    return datetime.strptime(s, '%Y-%m-%dT%H:%MZ').replace(tzinfo=timezone.utc)


# ── чтение и свёртка ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def puti(d=None):
    d = d or DIR
    return dict(zhurnal=os.path.join(d, 'zhurnal.jsonl'), indeks=os.path.join(d, 'indeks.jsonl'), zamok=os.path.join(d, 'zhurnal.lock'), brify=os.path.join(d, 'brify'))


def chitat(d=None):
    """→ (события, повреждён: None | текст). Нет файла — пусто. Последняя строка без «\\n» или нечитаемая строка — «повреждён» (запись запрещена, чтение — что прочиталось)."""
    p = puti(d)['zhurnal']
    if not os.path.isfile(p):
        return [], None
    data = open(p, 'rb').read()
    if not data:
        return [], None
    plohoj = None
    if not data.endswith(b'\n'):
        plohoj = 'хвост без перевода строки (запись оборвалась или правили руками)'
        data = data[:data.rfind(b'\n') + 1]
    out = []
    for i, ln in enumerate(data.split(b'\n')[:-1], 1):
        try:
            e = json.loads(ln)
            if not isinstance(e, dict):
                raise ValueError
            out.append(e)
        except ValueError:
            plohoj = plohoj or f'строка {i} не читается'
    return out, plohoj


def novoe_z(e=None):
    return dict(status=None, ver=0, por=None, otp=None, nz_h=None, okno=None, sha=None, do_utc=None, kogo=None, tg=[], ts=None, vozvrat=0, prover_do=None, mesto=None, nazn=0,
                tekst='', pered_pauzoj=None, pered_do=None, pered_kogo=None, proshlye=[], tg_ne_zadacha=[], priemki={}, okno_bylo=None, obesh={}, zakryt_importom=False, rabota=0, zakryta_ranshe=False)


def primenit(st, e):
    """Событие → состояние (чистая функция; события в журнале уже проверены). st: dict(z={Z: …}, dt_h, ids={id: (хеш, ответ)}, ne_zadacha={tg: причина}, tg={tg: Z})."""
    cmd, z = e['cmd'], e.get('Z')
    st['ids'][e['id']] = (e['ch'], e.get('otvet'))
    if cmd in ('nachat', 'smena_dt'):
        st['dt_h'] = e['dt_novyj_h']
        return st
    if cmd == 'ne_zadacha':
        st['ne_zadacha'][e['tg']] = e.get('tekst', '')
        return st
    zs = st['z'].setdefault(z, novoe_z())
    zs['ver'] += 1
    zs['ts'] = e['ts']
    if cmd in ISTORIYA:                                                          # Z166-n1 (28.12, Z131: возврат + 3 ХОД + ОСВОБОДИЛ, а импорт закрыл «сделано до журнала»)
        zs['rabota'] = zs.get('rabota', 0) + 1
    if cmd in ('zakryt', 'import_zakryt', 'zakryt_po_sha'):
        zs['zakryta_ranshe'] = True                                              # закрывалась — открытой её сделал возврат/новая; закрыть снова по реестру нельзя
    if e.get('tg') and e['tg'] not in zs['tg']:
        zs['tg'].append(e['tg'])
        st['tg'][e['tg']] = z
    if cmd in ('novaya', 'import_novaya'):
        zs.update(status='NOVAYA', tekst=e.get('tekst', ''), por=None, nz_h=None, okno=None, sha=None, do_utc=None, kogo=None, prover_do=None, zakryt_importom=False)
    elif cmd == 'ochered':
        zs.update(status='OCHERED', mesto=e.get('mesto', zs['mesto']))
        if e.get('prover_do'):                                                   # Z166 п. 4: директор переносит срок перепроверки задачи в очереди (раньше --prover-do у ochered молча терялся)
            zs['prover_do'] = e['prover_do']
    elif cmd == 'import_zakryt':                                                 # Z166 п. 2: сделано до журнала (реестр 100 %, в журнале без поручения) — закрыта импортом; результат — в тексте
        zs.update(status='ZAKRYT', zakryt_importom=True, prover_do=None, do_utc=None, kogo=None)
    elif cmd == 'zakryt_po_sha':                                                 # Z180: результат уже в main — закрыта с SHA (как после приёмки), без СДАЛ
        zs.update(status='ZAKRYT', sha=e['sha'], prover_do=None, do_utc=None, kogo=None)
    elif cmd == 'naznacheno':
        zs.update(status='NAZNACHENA', por=e['poruchenie'], otp=e['otpechatok'], nz_h=e['nz_h'], okno=e['okno'], nazn=max(zs['nazn'] + 1, int(e['poruchenie'].rsplit('-n', 1)[1])), sha=None, do_utc=None, kogo=None, prover_do=None)
    elif cmd in ('prinyal', 'hod', 'zhdu', 'sdal', 'stop', 'zakryt', 'otmenena'):
        zs['status'] = STATUSY[cmd]
        zs['do_utc'] = e.get('do_utc') if cmd == 'zhdu' else None
        zs['kogo'] = e.get('kogo') if cmd == 'zhdu' else None
        if cmd == 'sdal':
            zs['sha'] = e['sha']
        if cmd in ('zakryt', 'otmenena'):
            zs['prover_do'] = None
    elif cmd == 'obeshchal':                                                     # Z127: директор что-то ОБЕЩАЛ по задаче (кому, что, к какому сроку); статус Z не меняет
        zs['obesh'][e['id']] = dict(tekst=e.get('tekst', ''), kogo=e.get('kogo', ''), do_utc=e['do_utc'], n=e.get('n'), sdelano=None)
    elif cmd == 'obeshchanie_sdelano':
        if e['obeshchanie'] in zs['obesh']:
            zs['obesh'][e['obeshchanie']]['sdelano'] = e['ts']
    elif cmd == 'perenos':                                                       # окно задачи сменилось (переезд окон на другую машину): статус, поручение и ключ те же
        zs['okno_bylo'] = zs['okno']
        zs['okno'] = e['okno']
    elif cmd in ('priemka', 'pomoshch'):                                         # окно принимает чужой результат этой Z или помогает/правит по приёмке: статус задачи не меняется (участник — не исполнитель)
        zs['priemki'][e['okno']] = e.get('sha')
    elif cmd == 'vozvrat':
        zs['status'] = zs['pered_pauzoj'] if zs['status'] == 'PAUZA' and zs['pered_pauzoj'] else 'HOD'
        if zs['status'] in ('SDAL', 'STOP'):                                         # Z76 п.3б: СДАЛ/СТОП → ПАУЗА → ВОЗВРАТ возвращал СДАЛ/СТОП, а из них рабочий не может ни СДАЛ, ни ХОД; возврат = снова в ходе
            zs['status'] = 'HOD'
        zs['vozvrat'] += 1
        zs['pered_pauzoj'] = None
        if zs['status'] == 'ZHDU':                                                   # ЖДУ → ПАУЗА → ВОЗВРАТ: срок и адресат ожидания возвращаются (24.12, советник A8: раньше обнулялись и роняли проход будильника)
            zs['do_utc'], zs['kogo'] = zs['pered_do'], zs['pered_kogo']
        else:
            zs['do_utc'] = zs['kogo'] = None
        zs['pered_do'] = zs['pered_kogo'] = None
    elif cmd == 'pauza':
        zs['pered_pauzoj'] = zs['status']
        zs['pered_do'], zs['pered_kogo'] = zs['do_utc'], zs['kogo']
        zs['status'] = 'PAUZA'
    elif cmd == 'osvobodil':
        if zs['por']:
            zs['proshlye'].append(zs['por'])
        zs.update(status='OCHERED', por=None, nz_h=None, okno=None, sha=None, do_utc=None, kogo=None, prover_do=e['prover_do'])
    if cmd in ('naznacheno', 'vozvrat', 'osvobodil', 'zakryt', 'otmenena', 'zakryt_po_sha'):      # новое поручение/возврат/конец — прежние приёмки не действуют
        zs['priemki'] = {}
    return st


def svernut(sobytiya):
    st = dict(z={}, dt_h=None, ids={}, ne_zadacha={}, tg={})
    for e in sobytiya:
        primenit(st, e)
    return st


def sostoyanie(d=None):
    ev, plohoj = chitat(d)
    return svernut(ev), plohoj


# ── проверка команды ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def nz_dlya(dt, por):
    """Ключ поручения выводится из ключа директора: повтор выдачи (тот же ID) возвращает тот же `nz`, а в журнале лежит только его хеш."""
    return sha(f'{dt}:{por}')[:16]


def podskazka_rabochemu(z, por, nz, otp):
    """Блок для брифа (очередь 2, шаг 2 Astra): три команды рабочему с настоящими номерами — вставляется в бриф как есть. На любой машине `zadacha` ходит на pakardev сама."""
    k = f'--poruchenie {por} --nz {nz}'
    return (f'Журнал задач ({z}, поручение {por}). Три команды, одна строка каждая:\n'
            f'ПРИНЯЛ — сразу, как прочитал бриф: zadacha prinyal {z} {k} --otpechatok {otp[:12]} --kto <твой номер> --id prinyal-{por}\n'
            f'ХОД — каждые ≤30 мин и после каждого шага: zadacha hod {z} «что сделано» {k} --kto <твой номер> --id hod-$(date +%s)\n'
            f'ЖДУ — когда ждёшь ответ/машину (до {ZHDU_MAKS_CH} ч): zadacha zhdu {z} {k} --kogo «кого или чего» --do $(date -u -d "+2 hours" +%Y-%m-%dT%H:%MZ) --kto <твой номер> --id zhdu-$(date +%s)\n'
            f'Нет команды zadacha — то же через r: r \'python3 tools/direktor/bin/zadacha …\'. Молчание больше 60 мин директор видит как простой.')


def hod_ch(cmd, a):
    """Хеш СОДЕРЖИМОГО команды (без ID, ключей и версии): тот же ID с другим содержимым — коллизия."""
    return sha(kanon(dict(cmd=cmd, **{k: v for k, v in a.items() if k not in ('id', 'dt', 'nz', 'ver', 'otkuda', 'novyj') and v is not None})))


def proverit_prava(st, cmd, a, z):
    if cmd in DIREKTOR:
        dt = a.get('dt')
        if cmd == 'nachat':
            if st['dt_h']:
                raise Otkaz('ключ директора уже назначен (смена — smena-dt со старым ключом)')
            if not dt:
                raise Otkaz('нужен --dt: ключ директора')
            return
        if not dt or not st['dt_h'] or sha(dt) != st['dt_h']:
            raise Otkaz('команда директора: нужен верный --dt (ключ из direktor.klyuch)')
    else:
        if cmd not in RAB:                                                                # Z76 (26.12, директор набрал `otmenit` вместо `otmenena`): неизвестная команда не «команда работника», а отказ с подсказкой
            pohozhie = difflib.get_close_matches(cmd, [c for c in RAB + DIREKTOR if c != 'import_novaya'], n=2, cutoff=0.6)
            raise Otkaz(f'нет команды «{cmd.replace("_", "-")}»' + (f'; похожие: {", ".join(p.replace("_", "-") for p in pohozhie)}' if pohozhie else '') + ' (список — в шапке zhurnal_zadach.py)')
        zs = st['z'].get(z)
        nz = a.get('nz')
        if not zs or not zs['por'] or not nz or sha(nz) != zs['nz_h']:
            raise Otkaz('команда работника: нужен --nz действующего поручения этой Z (выдаётся при naznacheno)')
        if a.get('poruchenie') and a['poruchenie'] != zs['por']:
            raise Otkaz(f"поручение {a['poruchenie']} не действует (действует {zs['por']})")


def nuzhen(a, *imena):
    for i in imena:
        if not a.get(i):
            raise Otkaz(f'нужно: {i}' + (f' ({TG_FORMAT})' if i == 'tg' else ''))


def tekst_ok(a):
    t = a.get('tekst') or ''
    if len(t) > TEKST_MAKS:
        raise Otkaz(f'текст длиннее {TEKST_MAKS} знаков ({len(t)})')
    return t


def _bez_dublya(st, a, z, d):
    """Похожая задача уже есть (журнал + реестр zadachi.tsv) — отказ с её номером; директор уверен, что это другая, — `--ne-dubl «чем отличается»` (от 8 знаков)."""
    if a.get('ne_dubl'):
        if len(a['ne_dubl'].strip()) < 8:
            raise Otkaz('--ne-dubl: чем отличается от похожей — не короче 8 знаков')
        return
    sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
    import pohozhie
    najdeno = pohozhie.iskat(a.get('tekst'), st['z'], pohozhie.reestr_stroki(pohozhie.put_reestra(d)), isklyuchit=(z,))
    if najdeno:
        raise Otkaz('; '.join(pohozhie.stroka(r) for r in najdeno) + f""". Привяжи слово к ней: zadacha privyazat {najdeno[0]['Z']} --tg {a['tg']}; """
                    'другая задача — повтори с --ne-dubl «чем отличается»', 4)


def vetka_main():
    """Ветка, в которой должен лежать результат (Z180): ZHURNAL_ZADACH_MAIN, по умолчанию origin/main."""
    return os.environ.get('ZHURNAL_ZADACH_MAIN') or 'origin/main'


def v_main(sha_, vetka):
    """SHA — предок ветки `vetka` в репозитории этих инструментов (ZHURNAL_ZADACH_REPO или копия, где лежит скрипт); иначе Otkaz. Сеть не трогает: свежесть origin/main — git fetch до команды."""
    import subprocess
    repo = os.environ.get('ZHURNAL_ZADACH_REPO') or os.path.dirname(os.path.abspath(__file__))

    def git(*args):
        try:
            return subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True, timeout=60).returncode
        except (OSError, subprocess.SubprocessError) as ex:
            raise Otkaz(f'ЗАКРЫТ по SHA: git не ответил ({type(ex).__name__}) — SHA в {vetka} не проверен, ничего не записано', 7)
    if git('rev-parse', '--verify', '--quiet', vetka + '^{commit}') != 0:
        raise Otkaz(f'ЗАКРЫТ по SHA: в репозитории {repo} нет ветки {vetka} (git fetch?) — SHA не проверен, ничего не записано', 7)
    if git('cat-file', '-e', sha_ + '^{commit}') != 0:
        raise Otkaz(f'ЗАКРЫТ по SHA: коммита {sha_} в репозитории {repo} нет (git fetch?) — ничего не записано', 7)
    rc = git('merge-base', '--is-ancestor', sha_, vetka)
    if rc == 1:
        raise Otkaz(f'ЗАКРЫТ по SHA: {sha_} НЕ в {vetka} — «принято» без вливания не закрываем (после вливания и git fetch — повтори)', 7)
    if rc != 0:
        raise Otkaz(f'ЗАКРЫТ по SHA: git merge-base вернул {rc} — ничего не записано', 7)


def perehod(st, cmd, a, z, now, d):
    """Правила переходов; → поля события. Отказ — Otkaz. Состояние st не меняется (его меняет primenit уже по записанному событию)."""
    zs = st['z'].get(z) or novoe_z()
    s_ = zs['status']
    e = {}
    if cmd == 'ne_zadacha':
        nuzhen(a, 'tg')
        if not RX_TG.fullmatch(a['tg']):
            raise Otkaz(TG_FORMAT)
        if len(a.get('tekst') or '') < 10:
            raise Otkaz('не-задача: причина не короче 10 знаков')
        if st['tg'].get(a['tg']):
            raise Otkaz(f"{a['tg']} уже привязано к {st['tg'][a['tg']]} — одно слово владельца не бывает и задачей, и «не задачей»")
        return dict(tg=a['tg'], tekst=tekst_ok(a))
    if not z or not RX_Z.fullmatch(z):
        raise Otkaz(f'номер задачи Zn, а не «{z}»')
    if cmd in ('novaya', 'import_novaya'):
        if s_ not in (None, *ZAKRYTYE):
            raise Otkaz(f'{z} уже открыта ({s_})')
        if len(a.get('tekst') or '') < 3:
            raise Otkaz('нужна формулировка')
        e['tekst'] = tekst_ok(a)
        if cmd == 'novaya' and a.get('tg'):                                  # слово владельца → не заводить дубль: «уже есть Zn» вместо новой (владелец 24.12, TG 5355/5356)
            _bez_dublya(st, a, z, d)
        if a.get('tg'):
            if not RX_TG.fullmatch(a['tg']):
                raise Otkaz(TG_FORMAT)
            chuzhoj = st['tg'].get(a['tg'])
            if chuzhoj and chuzhoj != z:
                raise Otkaz(f"{a['tg']} уже привязано к {chuzhoj}")
            if a['tg'] in st['ne_zadacha']:
                raise Otkaz(f"{a['tg']} уже объявлено не-задачей — одно слово владельца не бывает и задачей, и «не задачей»")
            e['tg'] = a['tg']
    elif cmd == 'ochered':
        if s_ not in ('NOVAYA', 'OCHERED'):
            raise Otkaz(f'ОЧЕРЕДЬ только из НОВАЯ/ОЧЕРЕДЬ, а {z} — {s_}')
        if a.get('mesto') is not None:
            e['mesto'] = int(a['mesto'])
        if a.get('prover_do'):                                                            # Z166 п. 4 (Z102 27.12: срок 06:30Z прошёл, тревога каждые 2 мин): перенос срока перепроверки в очереди
            t = razobrat_utc(a['prover_do'], '--prover-do')
            if not now < t <= now + timedelta(hours=OSVOBODIL_MAKS_CH):
                raise Otkaz(f'срок перепроверки — позже сейчас и не дальше {OSVOBODIL_MAKS_CH} ч')
            e['prover_do'] = a['prover_do']
    elif cmd == 'import_zakryt':
        if s_ not in ('NOVAYA', 'OCHERED'):
            raise Otkaz(f'ЗАКРЫТ импортом — только задача без поручения (НОВАЯ/ОЧЕРЕДЬ), а {z} — {s_}: её закрывает приёмка (СДАЛ → ЗАКРЫТ)')
        if len(a.get('tekst') or '') < 10:
            raise Otkaz('ЗАКРЫТ импортом: в тексте — чем сделано (строка реестра «кто»), не короче 10 знаков')
        if zs.get('rabota') or zs.get('zakryta_ranshe'):
            raise Otkaz(f'ЗАКРЫТ импортом: по {z} в журнале уже есть работа или закрытие — это не «сделано до журнала», реестр отстал: верни % в реестре, '
                        'закрывает приёмка (СДАЛ → ЗАКРЫТ) или `zadacha zakryt`')
        if 'журнал задач' in (a.get('tekst') or '').lower():
            raise Otkaz('ЗАКРЫТ импортом: «кто» реестра ссылается на журнал задач — основание круговое (журнал закрывает по реестру, реестр — по журналу); нужно настоящее «чем сделано»')
    elif cmd == 'zakryt_po_sha':
        if s_ not in ('NOVAYA', 'OCHERED'):
            raise Otkaz(f'ЗАКРЫТ по SHA — только задача без поручения (НОВАЯ/ОЧЕРЕДЬ), а {z} — {s_}: сданную закрывает приёмка (СДАЛ → ЗАКРЫТ), занятую рабочим — сперва ОСВОБОДИЛ')
        nuzhen(a, 'sha', 'proverka')
        if not re.fullmatch(r'[0-9a-f]{40}', a['sha']):
            raise Otkaz('ЗАКРЫТ по SHA: нужен SHA коммита, 40 hex (ветка и короткий хеш не годятся)')
        if len(a['proverka']) < 10:
            raise Otkaz('--proverka: что проверено и итог (не короче 10 знаков)')
        pochemu_ = proverka_otkaz(a['proverka'])
        if pochemu_:
            raise Otkaz(pochemu_)
        vetka = vetka_main()
        v_main(a['sha'], vetka)
        e.update(sha=a['sha'], proverka=a['proverka'][:TEKST_MAKS], vetka=vetka)
    elif cmd == 'naznacheno':
        if s_ not in ('NOVAYA', 'OCHERED'):
            raise Otkaz(f'НАЗНАЧЕНА только из НОВАЯ/ОЧЕРЕДЬ, а {z} — {s_}')
        if not a.get('brief_tekst'):                                                     # brief_tekst — только из import_tsv (носитель: строка реестра), в командной строке его нет
            nuzhen(a, 'okno', 'brief')
        nuzhen(a, 'okno')
        for z2, zs2 in st['z'].items():                                                   # окно освобождается только событием ОСВОБОДИЛ (план § 3)
            if zs2['okno'] == a['okno'] and zs2['status'] in OKNO_DERZHIT:
                raise Otkaz(f"окно {a['okno']} занято {z2} ({zs2['status']}): сперва ОСВОБОДИЛ/СДАЛ→ЗАКРЫТ той задачи")
        if a.get('brief_tekst'):
            b = a['brief_tekst'].encode('utf-8')
        else:
            try:
                b = open(a['brief'], 'rb').read()
            except OSError as ex:
                raise Otkaz(f'бриф не прочитался: {ex}') from ex
        if not b.strip():
            raise Otkaz('бриф пустой')
        nomer = int(a.get('nomer') or 0)                                                  # Z166 п. 1: номер поручения из реестра («Z165-n2»), не меньше следующего
        por = f'{z}-n{max(zs["nazn"] + 1, nomer)}'
        e.update(poruchenie=por, otpechatok=sha(b), okno=a['okno'], nz_h=sha(nz_dlya(a['dt'], por)), brif_b=b)
    elif cmd == 'perenos':                                                            # окно задачи сменилось: ПЕРЕНОС Z --okno «новое»; без него переезд окна даёт ложную «окно пропало»
        if s_ not in OKNO_ZANYATO:
            raise Otkaz(f'ПЕРЕНОС только по задаче с окном (НАЗНАЧЕНА…СТОП), а {z} — {s_}')
        nuzhen(a, 'okno')
        if '/' not in a['okno']:
            raise Otkaz('--okno: машина/окно, например router/r7')
        if a['okno'] == zs['okno']:
            raise Otkaz(f"{z} уже в окне {a['okno']}")
        for z2, zs2 in st['z'].items():
            if z2 != z and zs2['okno'] == a['okno'] and zs2['status'] in OKNO_DERZHIT:
                raise Otkaz(f"окно {a['okno']} занято {z2} ({zs2['status']}): сперва ОСВОБОДИЛ/СДАЛ→ЗАКРЫТ той задачи")
        e['okno'] = a['okno']
    elif cmd == 'priemka':                                                            # приёмщик (r6 принимает SHA исполнителя): записать окно приёмки, чтобы будильник не звал «запиши назначение»
        if s_ not in OKNO_ZANYATO:
            raise Otkaz(f'ПРИЁМКА только по задаче в работе или сданной (НАЗНАЧЕНА…СТОП), а {z} — {s_}')
        nuzhen(a, 'okno', 'sha')
        if not re.fullmatch(r'[0-9a-f]{7,64}', a['sha']):
            raise Otkaz('--sha: хеш принимаемого результата (7–64 hex)')
        if a['okno'] == zs['okno']:
            raise Otkaz(f"окно {a['okno']} — исполнитель {z}, а не приёмщик: принимает другое окно")
        e.update(okno=a['okno'], sha=a['sha'])
    elif cmd == 'pomoshch':                                                           # второе окно по этой Z (помощь, правка по приёмке): тот же список окон, что у приёмки, только SHA нет
        if s_ not in OKNO_ZANYATO:
            raise Otkaz(f'ПОМОЩЬ только по задаче в работе или сданной (НАЗНАЧЕНА…СТОП), а {z} — {s_}')
        nuzhen(a, 'okno')
        if '/' not in a['okno']:
            raise Otkaz('--okno: машина/окно, например router/r7')
        if a['okno'] == zs['okno']:
            raise Otkaz(f"окно {a['okno']} — исполнитель {z}: помогает другое окно")
        e['okno'] = a['okno']
    elif cmd == 'privyazat':
        nuzhen(a, 'tg')
        if not RX_TG.fullmatch(a['tg']):
            raise Otkaz(TG_FORMAT)
        chuzhoj = st['tg'].get(a['tg'])
        if chuzhoj and chuzhoj != z:
            raise Otkaz(f"{a['tg']} уже привязано к {chuzhoj}")
        if a['tg'] in st['ne_zadacha']:
            raise Otkaz(f"{a['tg']} уже объявлено не-задачей — одно слово владельца не бывает и задачей, и «не задачей»")
        if s_ is None:
            raise Otkaz(f'{z} нет в журнале')
        e['tg'] = a['tg']
    elif cmd in RAB or cmd in ('zakryt', 'vozvrat', 'pauza', 'otmenena', 'osvobodil'):
        if s_ is None:
            raise Otkaz(f'{z} нет в журнале')
        if cmd == 'prinyal':
            if s_ != 'NAZNACHENA':
                raise Otkaz(f'ПРИНЯЛ только из НАЗНАЧЕНА, а {z} — {s_}')
            nuzhen(a, 'otpechatok')
            if not zs['otp'].startswith(a['otpechatok']) or len(a['otpechatok']) < 12:
                raise Otkaz('отпечаток брифа не тот: принят другой бриф')
            e['otpechatok'] = a['otpechatok']
        elif cmd in ('hod', 'zhdu', 'sdal', 'stop'):
            if s_ not in RABOCHIE:
                raise Otkaz(f'{IMENA[cmd]} только по принятому поручению (ПРИНЯЛ/ХОД/ЖДУ), а {z} — {s_}')
            if cmd == 'zhdu':
                nuzhen(a, 'kogo', 'do')
                t = razobrat_utc(a['do'], '--do')
                if not now < t <= now + timedelta(hours=ZHDU_MAKS_CH):
                    raise Otkaz(f'ЖДУ до — позже сейчас и не дальше {ZHDU_MAKS_CH} ч; продлевается новой строкой')
                e.update(kogo=a['kogo'], do_utc=a['do'])
            if cmd == 'sdal':
                nuzhen(a, 'sha')
                if not RX_SHA.fullmatch(a['sha']):
                    raise Otkaz('СДАЛ: нужен SHA коммита (40 hex) или sha256 файла (64 hex)')
                e['sha'] = a['sha']
        elif cmd == 'zakryt':
            if s_ != 'SDAL':
                raise Otkaz(f'ЗАКРЫТ только из СДАЛ, а {z} — {s_}')
            nuzhen(a, 'sha', 'proverka')
            if a['sha'] != zs['sha']:
                raise Otkaz(f'ЗАКРЫТ сверяет тот же результат: сдан {zs["sha"]}, назван {a["sha"]}')
            if len(a['proverka']) < 10:
                raise Otkaz('--proverka: что проверено и итог (не короче 10 знаков)')
            pochemu_ = proverka_otkaz(a['proverka'])
            if pochemu_:
                raise Otkaz(pochemu_)
            e.update(sha=a['sha'], proverka=a['proverka'][:TEKST_MAKS])
        elif cmd == 'otmenena':
            if s_ in ZAKRYTYE:
                raise Otkaz(f'{z} уже {s_}')
            if not a.get('tg') and not (a.get('tekst') or '').startswith('не задача: '):
                raise Otkaz(f'ОТМЕНЕНА — только с TG владельца или «не задача: причина». {TG_FORMAT}; либо текст «не задача: причина»')
            if a.get('tg'):
                if not RX_TG.fullmatch(a['tg']):
                    raise Otkaz(TG_FORMAT)
                e['tg'] = a['tg']
        elif cmd == 'vozvrat':
            if s_ not in ('SDAL', 'STOP', 'ZAKRYT', 'PAUZA'):
                raise Otkaz(f'ВОЗВРАТ из СДАЛ/СТОП/ЗАКРЫТ/ПАУЗА, а {z} — {s_}')
            if not zs['por'] and not (s_ == 'PAUZA' and zs['pered_pauzoj'] in ('NOVAYA', 'OCHERED')):
                raise Otkaz(f'у {z} нет действующего поручения: сначала НАЗНАЧЕНА')
        elif cmd == 'pauza':
            if s_ in (*ZAKRYTYE, 'PAUZA'):
                raise Otkaz(f'ПАУЗА ВЛАДЕЛЬЦА: {z} — {s_}')
            nuzhen(a, 'tg')
            if not RX_TG.fullmatch(a['tg']):
                raise Otkaz(TG_FORMAT)
            e['tg'] = a['tg']
        elif cmd == 'osvobodil':
            if s_ not in ('NAZNACHENA', *RABOCHIE, 'STOP', 'SDAL'):
                raise Otkaz(f'ОСВОБОДИЛ окно, которое держит {z}: она — {s_}')
            nuzhen(a, 'prover_do')
            t = razobrat_utc(a['prover_do'], '--prover-do')
            if not now < t <= now + timedelta(hours=OSVOBODIL_MAKS_CH):
                raise Otkaz(f'срок перепроверки — позже сейчас и не дальше {OSVOBODIL_MAKS_CH} ч')
            e['prover_do'] = a['prover_do']
    elif cmd == 'otvet':                                             # ответ директора на вопрос рабочего (эпизод «vopros»): состояние Z не меняет, но остаётся в журнале
        if not zs['por'] or s_ not in ('NAZNACHENA', *RABOCHIE, 'STOP', 'SDAL'):
            raise Otkaz(f'ответ: у {z} нет действующего поручения ({s_})')
        nuzhen(a, 'epizod', 'tekst')
        e.update(epizod=a['epizod'], por=zs['por'], tekst=tekst_ok(a))
        if a.get('vopros') is not None:
            e['vopros'] = a['vopros']
    elif cmd == 'otvet_vstavlen':                                    # отметка «текст ответа дошёл до окна»: пишется ПОСЛЕ вставки; без неё эпизод вопроса не гаснет, а повтор проверяет экран
        nuzhen(a, 'epizod', 'otvet_id')
        zapis = st['ids'].get(a['otvet_id'])
        if not zapis or (zapis[1] or {}).get('sobytie') != IMENA['otvet']:
            raise Otkaz(f"отметка «вставлен»: события «отправляю» {a['otvet_id']} в журнале нет")
        e.update(epizod=a['epizod'], otvet_id=a['otvet_id'])
    elif cmd == 'obeshchal':                                         # Z127: обещание директора — запись, чтобы оно не забылось; срок вышел и не отмечено — эпизод «обещание» (epizody.py)
        if not s_:
            raise Otkaz(f'обещание: задачи {z} в журнале нет')
        if s_ in ZAKRYTYE:
            raise Otkaz(f'обещание: {z} закрыта ({s_})')
        nuzhen(a, 'tekst', 'kogo')
        t = razobrat_utc(a['do'], '--do') if a.get('do') else (now + timedelta(minutes=OBESHCHANIE_UMOLCH_MIN)).replace(second=0, microsecond=0)
        if not now < t <= now + timedelta(hours=OBESHCHANIE_MAKS_CH):
            raise Otkaz(f'срок обещания — позже сейчас и не дальше {OBESHCHANIE_MAKS_CH} ч')
        e.update(tekst=tekst_ok(a), kogo=a['kogo'], do_utc=t.strftime('%Y-%m-%dT%H:%MZ'))
    elif cmd == 'obeshchanie_sdelano':
        nuzhen(a, 'obeshchanie', 'tekst')
        ob = zs['obesh'].get(a['obeshchanie'])
        if not ob:
            raise Otkaz(f"обещания {a['obeshchanie']} у {z} нет (смотри zadacha sostoyanie {z})")
        if ob['sdelano']:
            raise Otkaz(f"обещание {a['obeshchanie']} уже отмечено выполненным {ob['sdelano']}")
        e.update(obeshchanie=a['obeshchanie'], tekst=tekst_ok(a))
    elif cmd == 'ochered':
        pass
    else:
        raise Otkaz(f'неизвестная команда {cmd}')
    if cmd in RAB or cmd in ('zakryt', 'vozvrat', 'osvobodil', 'otmenena', 'pauza', 'ochered', 'import_zakryt', 'zakryt_po_sha'):
        e.setdefault('tekst', tekst_ok(a))
    return e


# ── запись ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def poslednyj_hash(sobytiya):
    return sobytiya[-1]['h'] if sobytiya else '0' * 64


def hash_sobytiya(prev, e):
    return sha(prev + '\n' + kanon({k: v for k, v in e.items() if k != 'h'}))


def dopisat(p, stroka, fsync=True):
    fd = os.open(p, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o640)
    try:
        os.write(fd, stroka.encode('utf-8'))
        if fsync:
            os.fsync(fd)
    finally:
        os.close(fd)


def vypolnit(cmd, a, d=None, now=None, otkuda=None, zapisano=None):
    """Одна команда: flock → полномочия → ID → --ver → переход → запись+fsync → (индекс). → ответ dict; Otkaz — отказ с кодом."""
    now = utc(now or datetime.now(timezone.utc))
    P = puti(d)
    os.makedirs(os.path.dirname(P['zamok']), exist_ok=True)
    with open(P['zamok'], 'a') as zf:
        fcntl.flock(zf, fcntl.LOCK_EX)
        ev, plohoj = chitat(d)
        if plohoj:
            raise Otkaz(f'журнал повреждён: {plohoj}; чинит директор: zadacha pochinit', 6)
        _dopisat_indeks(P, ev)                                                       # прошлая команда упала между журналом и индексом — догнать
        st = svernut(ev)
        z = a.get('Z')
        proverit_prava(st, cmd, a, z)                                                # 1. полномочия
        if not a.get('id'):
            raise Otkaz('нужен --id: ID события, заданный вызывающим (повтор после обрыва — тот же)')
        ch = hod_ch(cmd, dict(a, Z=z))
        if a['id'] in st['ids']:                                                     # 2. ID: тот же — прежний ответ, другой состав — коллизия
            ch0, otvet = st['ids'][a['id']]
            if ch0 != ch:
                raise Otkaz(f"ID {a['id']} уже записан с другим содержимым — коллизия", 5)
            return dict(otvet or {}, povtor=True, **_nz_povtor(cmd, a, otvet))
        zs = st['z'].get(z) if z else None
        if cmd not in ('ne_zadacha', 'smena_dt', 'nachat') and a.get('ver') is not None:     # 3. --ver
            if int(a['ver']) != (zs['ver'] if zs else 0):
                raise Otkaz(f"{z}: версия {zs['ver'] if zs else 0}, а вызывающий видел {a['ver']} — перечитай (zadacha sostoyanie {z})", 3)
        elif cmd in DIREKTOR and cmd not in ('ne_zadacha', 'smena_dt', 'nachat', 'obeshchal', 'obeshchanie_sdelano') and a.get('ver') is None:   # обещание — дописывание, версия не нужна
            raise Otkaz('команда директора по задаче требует --ver (последняя версия, которую вы видели)')
        if cmd in ('nachat', 'smena_dt'):
            nuzhen(a, 'novyj')
            e = dict(dt_novyj_h=sha(a['novyj']))
        else:
            e = perehod(st, cmd, a, z, now, d)
        brif = e.pop('brif_b', None)
        n = len(ev) + 1
        zs_ver = (zs['ver'] if zs else 0) + (1 if z and cmd not in ('ne_zadacha', 'smena_dt', 'nachat') else 0)
        ev_ = dict(n=n, id=a['id'], ch=ch, ts=iso(now), cmd=cmd, sobytie=IMENA[cmd], kto=a.get('kto') or '?', otkuda=otkuda or '', **e)
        if zapisano is not None:                                    # событие внесено задним числом (мост hod.txt пишет ХОД со временем строки): когда оно записано на самом деле
            ev_['zapisano'] = iso(utc(zapisano))
        if z:
            ev_['Z'] = z
            ev_['ver'] = zs_ver
        otvet = dict(n=n, Z=z, ver=zs_ver, sobytie=IMENA[cmd], status=_status_posle(st, ev_))
        if 'poruchenie' in e:
            otvet.update(poruchenie=e['poruchenie'], otpechatok=e['otpechatok'])
        ev_['otvet'] = otvet
        ev_['h'] = hash_sobytiya(poslednyj_hash(ev), ev_)
        if brif is not None:
            os.makedirs(P['brify'], exist_ok=True)
            with open(os.path.join(P['brify'], e['poruchenie'] + '.md'), 'wb') as f:
                f.write(brif)
                f.flush()
                os.fsync(f.fileno())
        dopisat(P['zhurnal'], json.dumps(ev_, ensure_ascii=False, sort_keys=True) + '\n')
        _dopisat_indeks(P, ev + [ev_])
        return dict(otvet, **_nz_povtor(cmd, a, otvet))


def _nz_povtor(cmd, a, otvet):
    return dict(nz=nz_dlya(a['dt'], otvet['poruchenie'])) if cmd == 'naznacheno' and otvet and a.get('dt') else {}


def _status_posle(st, e):
    import copy
    s2 = primenit(copy.deepcopy(st), e)
    z = e.get('Z')
    return s2['z'][z]['status'] if z in s2['z'] else None


def _dopisat_indeks(P, ev):
    """Боковой индекс (номер, хеш): недостающие хвостовые записи догоняются только если цепочка хешей к ним сходится."""
    est = []
    if os.path.isfile(P['indeks']):
        for ln in open(P['indeks'], encoding='utf-8'):
            try:
                est.append(json.loads(ln))
            except ValueError:
                pass
    nado = [e for e in ev if e['n'] > len(est)]
    if not nado:
        return
    prev = ev[len(est) - 1]['h'] if est else '0' * 64
    for e in nado:
        if hash_sobytiya(prev, e) != e['h']:
            return                                                                   # цепочка не сходится — индекс не догоняем: это найдёт `proverit`
        prev = e['h']
    dopisat(P['indeks'], ''.join(json.dumps(dict(n=e['n'], h=e['h'])) + '\n' for e in nado))


# ── проверки и обслуживание ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def proverit(d=None):
    """Запись мимо команды: цепочка хешей и индекс. → список нарушений [{n, chto}]."""
    P = puti(d)
    ev, plohoj = chitat(d)
    bad = [dict(n=0, chto=f'журнал повреждён: {plohoj}')] if plohoj else []
    prev = '0' * 64
    for e in ev:
        if e.get('h') != hash_sobytiya(prev, e):
            bad.append(dict(n=e.get('n'), chto='запись мимо команды: хеш цепочки не сходится'))
        prev = e.get('h') or prev
    est = {}
    if os.path.isfile(P['indeks']):
        for ln in open(P['indeks'], encoding='utf-8'):
            try:
                x = json.loads(ln)
                est[x['n']] = x['h']
            except (ValueError, KeyError):
                pass
    for e in ev:
        if est.get(e.get('n')) not in (e.get('h'), None):
            bad.append(dict(n=e.get('n'), chto='запись мимо команды: хеш не совпал с индексом'))
    for e in ev[:-1]:                                                                # последняя строка может ждать индекса (обрыв между журналом и индексом) — остальные нет
        if e.get('n') not in est:
            bad.append(dict(n=e.get('n'), chto='запись мимо команды: события нет в индексе'))
    for n in est:
        if n > len(ev):
            bad.append(dict(n=n, chto='в индексе есть событие, которого нет в журнале (удалена строка)'))
    st = svernut(ev)
    for z, zs in st['z'].items():
        if zs['status'] == 'ZAKRYT' and not zs['sha'] and not zs.get('zakryt_importom'):          # закрыта импортом (сделано до журнала) — без СДАЛ по правилу, не повреждение
            bad.append(dict(n=None, chto=f'{z}: закрыто без приёмки (нет СДАЛ с результатом)'))
    return bad


def pochinit(d=None, now=None):
    now = utc(now or datetime.now(timezone.utc))
    P = puti(d)
    with open(P['zamok'], 'a') as zf:
        fcntl.flock(zf, fcntl.LOCK_EX)
        if not os.path.isfile(P['zhurnal']):
            return dict(chto='журнала нет')
        data = open(P['zhurnal'], 'rb').read()
        if not data or data.endswith(b'\n'):
            ev, plohoj = chitat(d)
            return dict(chto='хвост цел' if not plohoj else f'повреждена середина: {plohoj} — правит человек')
        i = data.rfind(b'\n') + 1
        hv = os.path.join(os.path.dirname(P['zhurnal']), f"hvost-{now.strftime('%Y%m%dT%H%M%S')}.bad")
        with open(hv, 'wb') as f:
            f.write(data[i:])
        with open(P['zhurnal'], 'r+b') as f:
            f.truncate(i)
            os.fsync(f.fileno())
        return dict(chto='хвост убран', hvost=hv, bajt=len(data) - i)


def spisok(st):
    """Открытое по статусам: {статус: [Z]}."""
    out = {}
    for z, zs in sorted(st['z'].items(), key=lambda x: int(re.search(r'\d+', x[0])[0])):
        if zs['status'] and zs['status'] not in ZAKRYTYE:
            out.setdefault(zs['status'], []).append(z)
    return out


def stroki_tsv(path):
    """zadachi.tsv: {Z: dict(pct, kto, stroka)} по строкам «Zn<TAB>раздел<TAB>суть<TAB>%<TAB>кто…» (столбец 4 — %, 5 — «кто/что сейчас»)."""
    out = {}
    for ln in open(path, encoding='utf-8'):
        f = ln.rstrip('\n').split('\t')
        if f and RX_Z.fullmatch(f[0]) and len(f) > 3:
            try:
                out[f[0]] = dict(pct=int(re.sub(r'\D', '', f[3]) or 0), kto=f[4] if len(f) > 4 else '', stroka=ln.rstrip('\n'))
            except ValueError:
                continue
    return out


def razbor_tsv(path):
    """zadachi.tsv: {Z: % }."""
    return {z: x['pct'] for z, x in stroki_tsv(path).items()}


MASHINY_IMEN = ('pakardev', 'algor', 'common', 'router')                     # = kto.MASHINY (тест сверяет: один список машин)
RX_OKNA_DIAPAZON = re.compile(r'(?<![\w])(?:rab|[acdpr])\d{1,2}\s*[–—-]\s*(?:rab|[acdpr])?\d{1,2}(?![\w])')
RX_OKNO_KTO = re.compile(r'(?<![\w–—-])((?:rab|[acdpr])\d{1,2})(?![\w–—-])')     # окно рабочего в «кто»: r12, a4, c6, d1, rab2 (не «a1–a4», не «Z135-n1», не хеш)


def okno_iz_kto(z, kto):
    """«кто» строки реестра → (окно «машина/имя», номер поручения, причина). Окно — только когда в тексте ровно одно окно и ровно одна машина;
    иначе окна нет, а причина — для директора (спорное). Номер поручения — «Zn-nN» из того же текста (нет — 0)."""
    kto = kto or ''
    nomer = re.search(rf'(?<![\w]){re.escape(z)}-n(\d+)', kto)
    nomer = int(nomer[1]) if nomer else 0
    okna = sorted(set(RX_OKNO_KTO.findall(kto)))
    mashiny = sorted(m for m in MASHINY_IMEN if re.search(rf'(?<![\w]){m}(?![\w])', kto))
    dia = RX_OKNA_DIAPAZON.search(kto)
    if dia:                                                                       # «раздано algor a1–a4» — несколько окон: одно не выбираем
        return None, nomer, f'«кто» реестра: несколько окон ({dia[0]}) — назначь главное сам (naznacheno), остальным — pomoshch'
    if not okna:
        return None, nomer, None
    if len(okna) > 1 or len(mashiny) != 1:
        return None, nomer, f'«кто» реестра: окно не определено однозначно (окна {", ".join(okna)}; машины {", ".join(mashiny) or "не названа"}) — назначь сам'
    return f'{mashiny[0]}/{okna[0]}', nomer, None


def _ver(d, z):
    zs = sostoyanie(d)[0]['z'].get(z)
    return zs['ver'] if zs else 0


def import_tsv(path, a, d=None, now=None):
    """Сверка с паспортами в обе стороны (Z166 п. 1–3 — импорт не плодит тревог «новая»):
    открытая (< 100 %) Z без записи в журнале — заводится и СРАЗУ получает решение: «кто» реестра называет одно окно на одной машине и окно
    свободно → НАЗНАЧЕНА + ПРИНЯЛ (носитель брифа — строка реестра; ключ поручения выводится из ключа директора, как у naznacheno), иначе ОЧЕРЕДЬ;
    сделанная до журнала (реестр 100 %, в журнале НОВАЯ/ОЧЕРЕДЬ без поручения) — ЗАКРЫТ импортом; в работе со 100 % и прочее спорное — списком."""
    tsv = stroki_tsv(path)
    st, _ = sostoyanie(d)
    do = len(spisok_ploskij(st))
    sozdano, naznacheno, v_ochered, zakryto, spornye = [], [], [], [], []
    for z in sorted(tsv, key=lambda x: int(re.search(r'\d+', x)[0])):
        x = tsv[z]
        if x['pct'] < 100 and z not in st['z']:
            vypolnit('import_novaya', dict(a, Z=z, id=f'import-{z}', ver=0, tekst='импорт из zadachi.tsv'), d, now)
            sozdano.append(z)
            okno, nomer, pochemu = okno_iz_kto(z, x['kto'])
            if pochemu:
                spornye.append(dict(Z=z, chto=pochemu))
            if okno:
                try:
                    o = vypolnit('naznacheno', dict(a, Z=z, id=f'import-naz-{z}', ver=_ver(d, z), okno=okno, nomer=nomer or None,
                                                    brief_tekst=f'импорт из zadachi.tsv: поручение уже у окна {okno} по реестру\n{x["stroka"]}\n'), d, now)
                    vypolnit('prinyal', dict(Z=z, id=f'import-prin-{z}', poruchenie=o['poruchenie'], nz=nz_dlya(a['dt'], o['poruchenie']),
                                             otpechatok=o['otpechatok'][:16], kto='import', tekst=f'по реестру: {x["kto"]}'[:TEKST_MAKS]), d, now)
                    naznacheno.append(dict(Z=z, okno=okno, poruchenie=o['poruchenie']))
                    continue
                except Otkaz as ex:
                    spornye.append(dict(Z=z, chto=f'окно {okno} по «кто» не назначено: {ex}'))
            vypolnit('ochered', dict(a, Z=z, id=f'import-och-{z}', ver=_ver(d, z), tekst='импорт: в очередь (окна по реестру нет)'), d, now)
            v_ochered.append(z)
        elif x['pct'] >= 100 and z in st['z'] and st['z'][z]['status'] in ('NOVAYA', 'OCHERED'):
            try:
                vypolnit('import_zakryt', dict(a, Z=z, id=f'import-zak-{z}', ver=_ver(d, z), tekst=f'в реестре 100 %: {x["kto"]}'[:TEKST_MAKS]), d, now)
                zakryto.append(z)
            except Otkaz as ex:                                                  # Z166-n1: история в журнале / круговое основание — не закрываем, спорное директору
                spornye.append(dict(Z=z, chto=f'100 % в zadachi.tsv, но импортом не закрыта: {ex}'))
    st, _ = sostoyanie(d)
    uzhe = {x['Z'] for x in spornye}
    spornye += [dict(Z=z, chto=f'100 % в zadachi.tsv, в журнале не закрыта ({st["z"][z]["status"]}: закрывает приёмка — СДАЛ → ЗАКРЫТ)')
                for z in sorted(tsv) if tsv[z]['pct'] >= 100 and z in st['z'] and st['z'][z]['status'] not in ZAKRYTYE and z not in uzhe]
    spornye += [dict(Z=z, chto='в журнале есть, в zadachi.tsv строки нет') for z in sorted(st['z']) if z not in tsv and st['z'][z]['status'] not in ZAKRYTYE]
    return dict(otkrytyh_do=do, otkrytyh_posle=len(spisok_ploskij(st)), sozdano=sozdano, naznacheno=naznacheno, v_ochered=v_ochered, zakryto=zakryto, spornye=spornye)


def spisok_ploskij(st):
    return [z for z, zs in st['z'].items() if zs['status'] and zs['status'] not in ZAKRYTYE]


# ── командная строка ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _vhod_zakryt(tg, adres):
    import zhurnal_vhod
    return zhurnal_vhod.zakryt_vhod(tg, adres)


def main(argv=None, d=None, now=None, out=None, vhod=None, vhod_primenit=None, epizody_kw=None):
    out = out or sys.stdout
    ap = argparse.ArgumentParser(prog='zadacha', description='журнал задач')
    ap.add_argument('cmd')
    ap.add_argument('pos', nargs='*')
    for k in ('id', 'dt', 'nz', 'ver', 'kto', 'tg', 'okno', 'brief', 'poruchenie', 'otpechatok', 'sha', 'proverka', 'kogo', 'do', 'prover_do', 'mesto', 'novyj', 'tsv', 'papka', 'dni', 'ne_dubl', 'obeshchanie'):
        ap.add_argument('--' + k.replace('_', '-'), dest=k)
    x = ap.parse_intermixed_args(argv)          # Z166 п. 4 (27.12: «sdal Z137 --sha X «текст»» → unrecognized arguments): текст может стоять и после ключей
    for k in ('dt', 'nz', 'novyj'):                                   # «@путь» — ключ из файла: в командной строке (ps, история) его не видно; «@env:ИМЯ» — из окружения (так приходит по ssh)
        v = getattr(x, k)
        if v and v.startswith('@env:'):
            if not os.environ.get(v[5:]):
                print(f'ОТКАЗ: ключ {k}: переменной {v[5:]} нет', file=sys.stderr)
                return 2
            setattr(x, k, os.environ[v[5:]].strip())
        elif v and v.startswith('@'):
            put = os.path.expanduser(v[1:])
            try:
                rezhim = os.stat(put).st_mode & 0o777
                if rezhim & 0o077:                                        # Astra, п.5: ключ директора читают только владелец файла (0600); у остальных — предупреждение
                    if k == 'dt':
                        print(f'ОТКАЗ: ключ директора {put} доступен другим (права {rezhim:o}) — chmod 600', file=sys.stderr)
                        return 2
                    print(f'❗ ключ {k} {put}: права {rezhim:o}, нужны 600', file=sys.stderr)
                setattr(x, k, open(put, encoding='utf-8').read().strip())
            except OSError as ex:
                print(f'ОТКАЗ: ключ {k} из файла не прочитан: {ex}', file=sys.stderr)
                return 2
    cmd = x.cmd.replace('-', '_')
    try:
        if cmd in ('sostoyanie', 'spisok', 'proverit', 'pochinit', 'povtor_brifa', 'import', 'vhod_sverka', 'vhod_spisok', 'pohozhaya'):
            return _chtenie(cmd, x, d, now, out, vhod_primenit)
        if cmd == 'most_hod':                                              # hod.txt рабочих → ХОД журнала (очередь 2, 8.1); идёт от директора: --dt
            sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
            import most_hod
            return most_hod.komanda(x, d, now, out)
        if cmd in ('kvit', 'otvet', 'epizody', 'okna_sverka', 'ekran_limita'):                           # эпизоды будильника живут в базе рабочих (epizody.py); команда та же — `zadacha`
            sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ad2')]
            import epizody
            return epizody.komanda(cmd, x, d, now, out, **(epizody_kw or {}))
        z, tekst = None, None
        if cmd == 'ne_zadacha':
            tekst = ' '.join(x.pos) or None
        elif cmd in ('nachat', 'smena_dt'):
            pass
        else:
            z, tekst = (x.pos[0] if x.pos else None), (' '.join(x.pos[1:]) or None)
        a = dict(Z=z, tekst=tekst, id=x.id, dt=x.dt and x.dt.strip(), nz=x.nz, ver=x.ver, kto=x.kto, tg=x.tg, okno=x.okno, brief=x.brief, poruchenie=x.poruchenie, otpechatok=x.otpechatok,
                 sha=x.sha, proverka=x.proverka, kogo=x.kogo, do=x.do, prover_do=x.prover_do, mesto=x.mesto, novyj=x.novyj, ne_dubl=x.ne_dubl, obeshchanie=x.obeshchanie)
        a = {k: v for k, v in a.items() if v is not None}
        lishnie = [k for k in DANNYE if k in a and k not in KLYUCHI_KOMANDY.get(cmd, DANNYE)]
        if lishnie:                                                       # Z166 п. 4 (27.12: «ochered Z102 --prover-do …» прошёл, а срок молча потерялся)
            raise Otkaz(f'{cmd.replace("_", "-")} не использует {", ".join("--" + k.replace("_", "-") for k in lishnie)} — ключ потерялся бы молча; '
                        f'у {cmd.replace("_", "-")}: {", ".join("--" + k.replace("_", "-") for k in KLYUCHI_KOMANDY[cmd]) or "только --id/--ver/--dt/--nz/--kto/--poruchenie"}')
        otv = vypolnit(cmd, a, d, now, otkuda=f"{os.uname().nodename}:{os.environ.get('TMUX_PANE', '')}")
        if a.get('tg') and cmd in ('novaya', 'privyazat', 'otmenena', 'ne_zadacha'):          # решение уже в журнале; теперь — закрыть строку владельца (сверка доделает, если не вышло)
            adres = f'разобрано {a["tekst"]}' if cmd == 'ne_zadacha' else f'задача {a["Z"]}' if cmd != 'otmenena' else None
            if cmd == 'otmenena':
                adres = f'разобрано {a.get("tekst") or "отменена по слову владельца " + a["tg"]}'
            try:
                pr = (vhod or _vhod_zakryt)(a['tg'], adres)
            except Exception as ex:  # noqa: BLE001 — решение уже в журнале: сбой закрытия не должен ронять команду молча
                pr = f'{type(ex).__name__}: {ex}'[:200]
            otv['vhod'] = 'строка владельца закрыта' if not pr else (f'строка владельца НЕ закрыта ({pr}) — повтори ту же команду (тот же --id) или `zadacha vhod-sverka`; '
                                                                    'иначе её закроет будильник (vkl) или поднимет эпизодом (ten)')
            if pr:
                print(f'❗ решение {cmd} {a.get("Z") or a["tg"]} записано, а строка владельца {a["tg"]} не закрыта: {pr}', file=sys.stderr)
        if cmd == 'naznacheno' and otv.get('nz'):
            otv['rabochemu'] = podskazka_rabochemu(a['Z'], otv['poruchenie'], otv['nz'], otv['otpechatok'])    # не в журнале: только в ответе, для брифа
        print(json.dumps(otv, ensure_ascii=False), file=out)
        return 0
    except Otkaz as ex:
        print(f'ОТКАЗ: {ex}', file=sys.stderr)
        return ex.kod


def _chtenie(cmd, x, d, now, out, vhod_primenit=None):
    st, plohoj = sostoyanie(d)
    if cmd == 'vhod_spisok':                                                  # слова, закрытые «разобрано …» без НЕ-ЗАДАЧИ: список с кандидатами адреса (очередь 4); ничего не закрывает и не создаёт
        _proverit_dt(st, x)
        sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
        import vhod_redakcii
        ev, _ = chitat(d)
        n_ = utc(now or datetime.now(timezone.utc))
        r = (vhod_primenit or vhod_redakcii.spisok_razobrano)(st, ev[0]['ts'] if ev else iso(n_), n_)
        print(vhod_redakcii.tekst_spiska(r), file=out)
        return 0
    if cmd == 'vhod_sverka':                                                  # сверка со строками владельца: закрыть незакрытое, показать расхождения
        _proverit_dt(st, x)
        import zhurnal_vhod
        ev, _ = chitat(d)
        s_ts = ev[0]['ts'] if ev else iso(utc(now or datetime.now(timezone.utc)))
        r = (vhod_primenit or zhurnal_vhod.primenit)(st, s_ts, utc(now or datetime.now(timezone.utc)))
        print(json.dumps(r, ensure_ascii=False), file=out)
        return 0
    if cmd == 'pohozhaya':                                                    # перед заведением задачи из слова владельца: есть ли такая — «уже есть Zn»; ничего не пишет, ключ не нужен
        tekst = ' '.join(x.pos).strip()
        if len(tekst) < 3:
            raise Otkaz('pohozhaya: нужен текст слова/задачи')
        sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
        import pohozhie
        reestr = pohozhie.reestr_stroki(x.tsv or pohozhie.put_reestra(d))
        r = pohozhie.iskat(tekst, st['z'], reestr)
        print(json.dumps(dict(uzhe_est=[pohozhie.stroka(i) for i in r], pohozhie=r, reestr_zadach=len(reestr), v_zhurnale=len(st['z'])), ensure_ascii=False), file=out)
        return 0
    if cmd == 'sostoyanie':
        z = x.pos[0] if x.pos else None
        print(json.dumps(st['z'].get(z) if z else {k: v['status'] for k, v in st['z'].items()}, ensure_ascii=False, indent=1), file=out)
    elif cmd == 'spisok':
        print(json.dumps(spisok(st), ensure_ascii=False), file=out)
    elif cmd == 'proverit':
        bad = proverit(d)
        print(json.dumps(bad, ensure_ascii=False), file=out)
        return 2 if bad else 0
    elif cmd == 'pochinit':
        _proverit_dt(st, x)
        print(json.dumps(pochinit(d, now), ensure_ascii=False), file=out)
    elif cmd == 'povtor_brifa':
        _proverit_dt(st, x)
        zs = st['z'].get(x.pos[0]) if x.pos else None
        if not zs or not zs['por'] or zs['status'] != 'NAZNACHENA':
            raise Otkaz('повтор брифа — только пока НАЗНАЧЕНА без ПРИНЯЛ')
        print(open(os.path.join(puti(d)['brify'], zs['por'] + '.md'), encoding='utf-8').read(), end='', file=out)
    elif cmd == 'import':
        _proverit_dt(st, x)
        print(json.dumps(import_tsv(x.tsv, dict(dt=x.dt, kto=x.kto or 'import'), d, now), ensure_ascii=False), file=out)
    return 0


def _proverit_dt(st, x):
    if not x.dt or not st['dt_h'] or sha(x.dt.strip()) != st['dt_h']:
        raise Otkaz('команда директора: нужен верный --dt')


if __name__ == '__main__':
    sys.exit(main())
