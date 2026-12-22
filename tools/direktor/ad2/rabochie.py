#!/usr/bin/env python3
"""AD2 · РАБОЧИЕ КОДОМ (Z76 этап 1, 22.12; план — ~/remlab-logs/T-20261217-ai-director-2/astra-krug1/plan-direktoru.md, принят директором).

ЗАЧЕМ. Сводка писала «👷 нет свежих данных» у всех направлений: рабочих направления AD2 считает по назначениям базы, а их пишет только выдача через AD2,
директор же выдаёт вставкой в tmux. И «стоит 47 ч» — по mtime hod.txt, который рабочий пишет не всегда. Здесь код САМ видит рабочих:
  • снимок окон сессии tmux «рабочие» на каждой машине kto.MASHINY (одним ssh на машину; советник не в счёт) → состояние окна:
    zanyat (идёт ход) · dialog (ждёт разрешения) · limit (кончился лимит) · pusto (сессия очищена, «контекст 0%») · zhdyot (ждёт ввода) ·
    propalo (окно было и исчезло) · uzel (машина не ответила — НЕ «нет рабочих»);
  • задача окна — номер Z из последней строки-шапки `[директор] … Z…` / `[рабочий N машина] Z…` (шапка брифа обязательна по P-071);
  • события — новые строки отчёта рабочего: SHA коммита, «N passed», ❓, ПРИНЯЛ — один раз (ключ — хеш строки), с временем, когда код их впервые увидел;
  • ход задачи = последнее событие её рабочего или hod.txt — что новее; «стоит» — свой порог STOIT_CH (2 ч), окно в ходе — не стоит.
Т10.1 (заметка 10 владельца TG 4463, директор 22.12, ❓4): «владелец ждёт» — сообщение журнала владельца (inbox) без закрытия моложе 12 ч:
  > 5 мин — первая строка листа дел; > 10 мин — строка в окно директора; > 20 мин — ❗ владельцу «принял, директор занят». Первые сутки — ТЕНЬ:
  ничего не шлётся, считается, сколько раз ушло бы (таблица trevogi).

ГДЕ ПИШЕТ. Только свой файл: AD2_RABOCHIE, иначе rabochie.sqlite РЯДОМ с базой AD2 (боевая — ~/.local/state/remlab/ad2/), своя схема SHEMA_VERSIYA. Основная база AD2
(001.sql и store.py — закреплены комплектом) только ЧИТАЕТСЯ: реестр, журнал владельца. Режим — ключ «workers_v2» в rezhimy.json
(off | ten | vkl, по умолчанию ten); в сводку владельцу и назначения — только при vkl (после сверки тени директором).

    rabochie.py obhod <ad2.sqlite> [--slot ISO]      снимок + события + «владелец ждёт» → JSON (stroki — директору, не владельцу)
    rabochie.py vid [--rabochie FILE]               текущая ведомость «кто где что делает» (для сверки с ручной)"""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]

PUT = '~/.local/state/remlab/ad2/rabochie.sqlite'
SHEMA_VERSIYA = 1
STOIT_CH = 2.0                       # «стоит» задачи — свой порог (не SVEZHO_CH сводки): ход старше 2 ч и окно не в ходе
ZHDYOT_MIN = (5, 10, 20)             # Т10.1: лист дел · окно директора · ❗ владельцу (директор 22.12, ❓4)
ZHDYOT_OKNO_CH = 12                  # слова владельца старше — не «ждёт ответа сейчас» (старые незакрытые журнала — не тревога каждые 15 мин)
SHEMA = """
CREATE TABLE IF NOT EXISTS shema(versiya INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS snimki(ts TEXT NOT NULL, mashina TEXT NOT NULL, okno TEXT NOT NULL, sostoyanie TEXT NOT NULL, zadacha TEXT,
                                  hvost TEXT, PRIMARY KEY(ts, mashina, okno));
CREATE TABLE IF NOT EXISTS sobytiya(klyuch TEXT PRIMARY KEY, uvideno TEXT NOT NULL, mashina TEXT NOT NULL, okno TEXT NOT NULL, zadacha TEXT,
                                    vid TEXT NOT NULL, tekst TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS trevogi(klyuch TEXT PRIMARY KEY, ts TEXT NOT NULL, porog INTEGER NOT NULL, soobshchenie TEXT NOT NULL, rezhim TEXT NOT NULL);
"""

# Снимок — скрипт rabochie_uzel.py на узле (по ssh, stdin): реестр сессий Claude Code + хвост записи разговора + хвост экрана. Советник — мимо.
UZEL = os.path.join(HERE, 'rabochie_uzel.py')

SHAPKA = re.compile(r'\[(?:директор|рабочий[^\]]*|[рr]\d+[^\]]*)\]')   # поручение директора / шапка брифа (P-071): [директор] · [рабочий 2 router] · [р3 common]
SHAPKA_Z = re.compile(SHAPKA.pattern + r'[^\n.:;]{0,30}?\bZ(\d+)\b')   # до первого «:» — номер этой задачи, а не упомянутой дальше
PAPKA = re.compile(r'(?<![\w-])(T-\d{8}-[\w.-]*[\w])(?=[/\s`\'",):;]|$)')   # папка задачи ~/remlab-logs/T-…: в «где» реестра и в поручении
VIDY = (('sha', re.compile(r'(?i:\b(?:SHA|коммит)\b)[^0-9a-f\n]{0,12}[0-9a-f]{9,40}\b|\b[0-9a-f]{9,40}\b(?=[^\n]*(?i:\b(?:SHA|коммит)\b))')),   # «Коммит» с заглавной — тоже
        ('passed', re.compile(r'\b\d+ passed\b')),
        ('prinyal', re.compile(r'\bПРИНЯЛ\b')),
        ('vopros', re.compile(r'❓')))
LIMIT = re.compile(r'limit reached|usage limit|out of (?:extra )?usage|лимит (?:исчерпан|кончился)|5-hour limit|weekly limit', re.I)
DIALOG = re.compile(r'Do you want to|❯\s*1\.\s*Yes|Allow (?:once|always)|\(y/n\)', re.I)


def put(ad2=None, env=None):
    """Свой файл: AD2_RABOCHIE, иначе рядом с базой AD2 (копия базы — своя копия файла, тесты — во временной папке), иначе PUT."""
    e = (env or os.environ).get('AD2_RABOCHIE')
    if e:
        return os.path.expanduser(e)
    return os.path.join(os.path.dirname(os.path.abspath(ad2)), 'rabochie.sqlite') if ad2 else os.path.expanduser(PUT)


def rezhim(env=None):
    """«workers_v2» из rezhimy.json (как пункты resheniya): off | ten | vkl; нет файла/ключа — ten."""
    import resheniya
    try:
        r = json.load(open(resheniya.put('rezhimy.json', 'AD2_REZHIMY'), encoding='utf-8')).get('workers_v2', 'ten')
    except (OSError, ValueError):
        r = 'ten'
    return r if r in ('off', 'ten', 'vkl') else 'ten'


def otkryt(path):
    c = sqlite3.connect(path, timeout=30)
    c.executescript(SHEMA)
    v = c.execute('SELECT versiya FROM shema').fetchone()
    if v is None:
        c.execute('INSERT INTO shema VALUES(?)', (SHEMA_VERSIYA,))
    elif v[0] != SHEMA_VERSIYA:
        raise RuntimeError(f'rabochie.sqlite: схема {v[0]}, код ждёт {SHEMA_VERSIYA}')
    return c


def sostoyanie(w):
    """Окно → zanyat | dialog | limit | pusto | zhdyot. Диалог разрешения и лимит видны только на экране (status у них busy/idle);
    иначе busy — в ходе; idle: «контекст 0%» — очищено, прочее — ждёт ввода."""
    t = '\n'.join(w.get('ekran') or [])
    if DIALOG.search(t):
        return 'dialog'
    if LIMIT.search(t):
        return 'limit'
    if w.get('status') == 'busy' or 'esc to interrupt' in t:
        return 'zanyat'
    if 'контекст 0%' in t:
        return 'pusto'
    return 'zhdyot'


def papki_reestra(zz):
    """{папка T-…: Z} из колонки «где» реестра; папка у двух задач — не берём (не угадываем)."""
    out, dvoe = {}, set()
    for z in zz:
        for p in PAPKA.findall(z['gde']):
            if p in out and out[p] != z['id']:
                dvoe.add(p)
            out[p] = z['id']
    return {p: z for p, z in out.items() if p not in dvoe}


def zadacha(w, papki=None):
    """Задача окна по ПОСЛЕДНЕМУ поручению с привязкой: номер Z в поручении/шапке брифа, иначе папка T-… реестра в нём;
    нет в поручениях — папка из строк отчёта. Нет ничего — None (не угадываем)."""
    papki = papki or {}
    for _, t in reversed(w.get('vvod') or []):
        m = SHAPKA_Z.search(t)                                       # номер сразу за шапкой: «[р1 common] Z99 ·», «[директор] r4, Z113:»
        if m:
            return 'Z' + m[1]
        for p in reversed(PAPKA.findall(t)):
            if p in papki:
                return papki[p]
    for _, t in reversed(w.get('otchety') or []):
        for p in reversed(PAPKA.findall(t)):
            if p in papki:
                return papki[p]
    return None


def sobytiya(mashina, w, zad):
    """Строки отчёта рабочего → [dict(klyuch, ts, vid, tekst, zadacha)]. ts — время записи разговора (когда рабочий это сказал);
    ключ — хеш машины, сессии, времени и строки: та же строка в следующем снимке — не новое событие."""
    out = []
    for ts, x in w.get('otchety') or []:
        for vid, rx in VIDY:
            if rx.search(x):
                k = hashlib.sha256(f"{mashina}\n{w.get('sessiya')}\n{ts}\n{x}".encode()).hexdigest()[:24]
                out.append(dict(klyuch=k, ts=ts, vid=vid, tekst=x[:300], zadacha=zad))
                break
    return out


def snimok(run=subprocess.run, mashiny=None):
    """{машина: [окна] | None — не ответила}. Параллельно, ≤ 60 с на машину; скрипт узла — через stdin (python3 -)."""
    if os.environ.get('AD2_BEZ_SETI') == '1':
        return {}
    import nablyudeniya as nab
    mashiny = nab.MASHINY if mashiny is None else mashiny
    kod = open(UZEL, encoding='utf-8').read()

    def odna(pre):
        try:
            r = run((pre + ['python3', '-']) if pre else ['python3', '-'], input=kod, capture_output=True, text=True, timeout=60)
            if r.returncode != 0:
                raise RuntimeError(r.stderr[-200:])
            return [dict(w, okno=w['okno'] if w['okno'].startswith('рабочий') else f"рабочий {w['okno']}") for w in json.loads(r.stdout)]
        except Exception:  # noqa: BLE001 — машина не ответила: «uzel», не «нет рабочих»
            return None
    with ThreadPoolExecutor(max(1, len(mashiny))) as ex:
        return dict(zip([m for m, _ in mashiny], ex.map(odna, [p for _, p in mashiny])))


def zapisat(c, ts, okna, papki=None):
    """Снимок → таблицы snimki/sobytiya. propalo — окно было в прошлом снимке машины и пропало; машина не ответила — строка uzel.
    → (новых событий, [dict(mashina, okno, sostoyanie, zadacha)])."""
    novyh, ved = 0, []
    for m, spisok in sorted(okna.items()):
        prezhnij = c.execute("SELECT max(ts) FROM snimki WHERE mashina=? AND okno<>'*'", (m,)).fetchone()[0]
        if spisok is None:
            c.execute("INSERT OR REPLACE INTO snimki VALUES(?,?,'*','uzel',NULL,NULL)", (ts, m))
            ved.append(dict(mashina=m, okno='*', sostoyanie='uzel', zadacha=None))
            continue
        bylo = {o: z for o, z in c.execute("SELECT okno,zadacha FROM snimki WHERE mashina=? AND ts=? AND sostoyanie<>'propalo'", (m, prezhnij))} if prezhnij else {}
        for w in spisok:
            zad = zadacha(w, papki)
            st = sostoyanie(w)
            c.execute('INSERT OR REPLACE INTO snimki VALUES(?,?,?,?,?,?)', (ts, m, w['okno'], st, zad, '\n'.join((w.get('ekran') or [])[-3:])[:400]))
            ved.append(dict(mashina=m, okno=w['okno'], sostoyanie=st, zadacha=zad))
            for e in sobytiya(m, w, zad):
                novyh += c.execute('INSERT OR IGNORE INTO sobytiya VALUES(?,?,?,?,?,?,?)',
                                   (e['klyuch'], e['ts'] or ts, m, w['okno'], e['zadacha'], e['vid'], e['tekst'])).rowcount
        for o in sorted(set(bylo) - {w['okno'] for w in spisok}):
            c.execute("INSERT OR REPLACE INTO snimki VALUES(?,?,?,'propalo',?,NULL)", (ts, m, o, bylo[o]))
            ved.append(dict(mashina=m, okno=o, sostoyanie='propalo', zadacha=bylo[o]))
    return novyh, ved


def vedomost(c):
    """Последний снимок каждой машины → [dict(mashina, okno, sostoyanie, zadacha, ts)]."""
    return [dict(mashina=m, okno=o, sostoyanie=st, zadacha=z, ts=ts) for m, o, st, z, ts in c.execute(
        """SELECT s.mashina,s.okno,s.sostoyanie,s.zadacha,s.ts FROM snimki s
           JOIN (SELECT mashina, max(ts) t FROM snimki GROUP BY mashina) p ON p.mashina=s.mashina AND p.t=s.ts ORDER BY s.mashina,s.okno""")]


def naznacheniya(c):
    """{Z: {машина: число окон}} — живые окна (не pusto/propalo/uzel) с задачей по последнему снимку: «кто на задаче» с основанием (шапка в окне)."""
    out = {}
    for v in vedomost(c):
        if v['zadacha'] and v['sostoyanie'] in ('zanyat', 'zhdyot', 'dialog', 'limit'):
            out.setdefault(v['zadacha'], {}).setdefault(v['mashina'], 0)
            out[v['zadacha']][v['mashina']] += 1
    return out


SVEZHO_MIN = 60                      # снимок старше — для сводки его нет («нет свежих данных»), а не вчерашние рабочие


def rabotniki_dlya_svodki(zadachi_id, now, ad2=None, env=None):
    """Для svodka_shablon.rabotniki_napravleniya: только при режиме vkl и свежем снимке — {машина: окон на задачах направления}, иначе None
    (тень и off сводку не меняют). Файл не пишется: открывается только на чтение."""
    if rezhim(env) != 'vkl':
        return None
    p = put(ad2, env)
    if not os.path.isfile(p):
        return None
    c = sqlite3.connect(f'file:{p}?mode=ro', uri=True)
    try:
        t = c.execute('SELECT max(ts) FROM snimki').fetchone()[0]
        if not t or (now - datetime.fromisoformat(t)).total_seconds() > SVEZHO_MIN * 60:
            return None
        out = {}
        for z, po in naznacheniya(c).items():
            if z in zadachi_id:
                for m, k in po.items():
                    out[m] = out.get(m, 0) + k
        return dict(sorted(out.items())) or None
    finally:
        c.close()


def hod_zadach(c):
    """{Z: ISO последнего события рабочего по задаче} — «ход» кодом, без hod.txt."""
    return dict(c.execute('SELECT zadacha, max(uvideno) FROM sobytiya WHERE zadacha IS NOT NULL GROUP BY zadacha'))


def stoit(hod_txt, hod_sob, zanyata, now, porog=STOIT_CH):
    """Часы «стоит» задачи или None: ход = новее из hod.txt (ISO|None) и события; окно задачи в ходе (zanyata) — не стоит."""
    t = max([x for x in (hod_txt, hod_sob) if x], default=None)
    if zanyata or t is None:
        return None
    ch = (now - datetime.fromisoformat(t)).total_seconds() / 3600
    return round(ch, 1) if ch >= porog else None


def chitat_reestr(ad2):
    """Строки реестра (id, gde) из базы AD2 — только чтение; не прочиталась — [] (привязка останется по шапкам)."""
    try:
        import store as s
        import nablyudeniya as nab
        with s.tx(ad2, True) as c:
            return [dict(id=z, gde=f[6]) for z, f, _ in nab.zadachi(c)[1]]
    except Exception:  # noqa: BLE001
        return []


def vladelec_zhdyot(ad2, now, okno_ch=ZHDYOT_OKNO_CH):
    """Т10.1: слова владельца без закрытия, полученные за okno_ch часов → [(id, received ISO, минут ждёт)], старейшее первым.
    База AD2 только читается; не прочиталась — None («не видно», а не «всё отвечено»)."""
    try:
        import store as s
        from import_tekushchee import zakryt_sql
        with s.tx(ad2, True) as c:
            rows = c.execute(f"""SELECT i.id, i.received FROM inbox i WHERE NOT EXISTS(SELECT 1 FROM legacy l WHERE {zakryt_sql()})
                                 ORDER BY i.received""").fetchall()
    except Exception:  # noqa: BLE001
        return None
    out = []
    for i, rec in rows:
        try:
            t = datetime.fromisoformat(rec.replace('Z', '+00:00'))
        except ValueError:
            continue
        t = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
        mn = (now - t).total_seconds() / 60
        if 0 <= mn <= okno_ch * 60:
            out.append((i, t.isoformat(timespec='seconds'), int(mn)))
    return out


def trevogi_zhdyot(c, zhdut, now, rezh):
    """Пороги 5/10/20 мин по каждому слову — один раз на (слово, порог). В тени — только запись «ушло бы» (ничего не шлётся). → строки директору."""
    stroki = []
    for i, rec, mn in zhdut:
        for porog in ZHDYOT_MIN:
            if mn >= porog and c.execute('INSERT OR IGNORE INTO trevogi VALUES(?,?,?,?,?)',
                                         (f'{i}/{porog}', now.isoformat(timespec='seconds'), porog, i, rezh)).rowcount:
                stroki.append(f'владелец ждёт ответа {mn} мин (слово {i}) — порог {porog} мин' + (' [тень: не отправлено]' if rezh != 'vkl' else ''))
    return stroki


def schet_teni(c, s_ts):
    """Сколько тревог «владелец ждёт» ушло бы с s_ts: {порог: число} — мерка тени для директора (сутки до включения)."""
    return dict(c.execute('SELECT porog, count(*) FROM trevogi WHERE ts>=? GROUP BY porog', (s_ts,)))


def obhod(ad2, now, *, okna=None, rabochie=None, rezh=None):
    """Шаг обхода: снимок → свой файл; «владелец ждёт» → тень/строки. Основную базу не пишет. → dict для $E/rabochie.json."""
    rezh = rezh or rezhim()
    if rezh == 'off':
        return dict(rezhim='off', stroki=[])
    okna = snimok() if okna is None else okna
    ts = now.isoformat(timespec='seconds')
    c = otkryt(rabochie or put(ad2))
    try:
        with c:
            novyh, ved = zapisat(c, ts, okna, papki_reestra(chitat_reestr(ad2)))
            zhdut = vladelec_zhdyot(ad2, now)
            stroki = trevogi_zhdyot(c, zhdut, now, rezh) if zhdut is not None else ['журнал владельца не прочитан — «владелец ждёт» не видно']
            ten = schet_teni(c, (now - timedelta(hours=24)).isoformat(timespec='seconds'))
        sost = {}
        for v in ved:
            sost[v['sostoyanie']] = sost.get(v['sostoyanie'], 0) + 1
            if v['sostoyanie'] in ('dialog', 'limit', 'propalo', 'uzel'):
                stroki.append(f"{v['mashina']} · {v['okno']} — {IMENA[v['sostoyanie']]}" + (f" ({v['zadacha']})" if v['zadacha'] else ''))
            elif v['sostoyanie'] in ('zanyat', 'zhdyot') and not v['zadacha']:
                stroki.append(f"{v['mashina']} · {v['okno']} — в поручении нет номера Z (P-071: первая строка «[рабочий N машина] Z… · фаза»)")
        return dict(rezhim=rezh, okon=len(ved), sostoyaniya=sost, novyh_sobytij=novyh, zhdut=len(zhdut or []),
                    starejshee_min=(max(mn for _, _, mn in zhdut) if zhdut else 0), ten_sutki=ten, stroki=stroki)
    finally:
        c.close()


IMENA = dict(zanyat='в ходе', dialog='ждёт разрешения', limit='лимит', pusto='очищено', zhdyot='ждёт ввода', propalo='окно пропало', uzel='машина не ответила')


def vid_tekst(c):
    return [f"{v['mashina']} · {v['okno']} — {IMENA.get(v['sostoyanie'], v['sostoyanie'])}" + (f" · {v['zadacha']}" if v['zadacha'] else '') + f" ({v['ts'][11:16]})"
            for v in vedomost(c)]


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    sub = a.add_subparsers(dest='cmd', required=True)
    o = sub.add_parser('obhod'); o.add_argument('db'); o.add_argument('--slot')
    v = sub.add_parser('vid'); v.add_argument('--rabochie')
    x = a.parse_args()
    if x.cmd == 'obhod':
        now = datetime.fromisoformat(x.slot.replace('Z', '+00:00')) if x.slot else datetime.now(timezone.utc)
        print(json.dumps(obhod(x.db, now), ensure_ascii=False))
    else:
        cc = otkryt(x.rabochie or put())
        print('\n'.join(vid_tekst(cc)) or 'снимков нет')
