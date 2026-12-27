#!/usr/bin/env python3
"""AD2 · РАБОЧИЕ КОДОМ И СТОРОЖА (Z76 этапы 1–1б, 22.12; план — ~/remlab-logs/T-20261217-ai-director-2/astra-krug1/plan-direktoru.md, принят директором;
этап 1б — по кругу 2 Astra, astra-krug2/otvet.md, и требованию владельца TG 4533).

ЗАЧЕМ. Сводка писала «👷 нет свежих данных»: рабочих AD2 считала по назначениям базы, а директор выдаёт вставкой в tmux. Владелец 26 мин ждал
директора, рабочий 26 мин стоял на вопросе к директору — никто не заметил. Здесь код САМ видит:
  • окна tmux-сессии «рабочие» на каждой машине kto.MASHINY (скрипт rabochie_uzel.py одним ssh; советник — мимо). Ключ окна — панель tmux (%N)
    и сессия Claude Code, имя — только для показа (два окна с одним именем не затирают друг друга). Состояние: zanyat (ход) · dialog (ждёт
    разрешения) · limit · pusto (очищено) · zhdyot (ждёт ввода) · ne_vidno (экран/статус не прочитан) · propalo (панель была и исчезла) ·
    uzel (машина не ответила или tmux/реестр не прочитаны — НЕ «рабочих нет»);
  • поручения окна — с ВРЕМЕНЕМ: бриф «[рабочий N машина] Z… ·» задаёт задачу (нет номера и папки реестра — задачи нет, строка директору),
    слово «[директор] … Z…» — задачу, без номера — продолжает прежнюю. Событие отчёта (SHA, N passed, ❓, ПРИНЯЛ) получает задачу поручения,
    действовавшего В МОМЕНТ записи (не последнюю задачу окна); каждый вид — отдельно;
  • запись разговора читается с прошлой позиции (таблица pozicii), не хвостом каждый раз; начало раньше первого чтения — propusk, видно директору;
  • С УЗЛА ПРИХОДЯТ ТОЛЬКО номера, времена, SHA, число тестов, хеши — сырого текста ни в ответе ssh, ни в этой базе нет.
СТОРОЖА (раз в минуту — таймер ad2-storozh, директор 22.12 ❓6; и шагом обхода):
  • Т10.1 «владелец ждёт» — журнал владельца прямо с машин его ботов (ZHURNAL_MASHINY, как D05/D05p/D05c импорта): сообщение без
    закрытия ПОСЛЕ него (правка сообщения снова открывает), моложе 12 ч; пороги 5/10/20 мин;
  • «рабочий ждёт директора» (владелец TG 4533): окно ждёт ввода, а после последнего ввода директора рабочий написал ❓/«жду слова»,
    или окно ждёт разрешения — пороги 5 мин (директору) и 15 мин (строка в сводку владельцу «рабочий N ждёт директора M мин»).
  Режим — ключ workers_v2 в rezhimy.json (зарегистрирован в resheniya.PUNKTY: `resheniya.py vklyuchit workers_v2 vkl «основание»`):
  off — ничего; ten (по умолчанию) — только счёт и журнал, ключи тревог тени отдельно от боевых; vkl — строки директору и в сводку.

ГДЕ ПИШЕТ. Только свой файл: AD2_RABOCHIE, иначе rabochie.sqlite рядом с базой AD2. Основная база AD2 (001.sql, store.py закреплены комплектом)
только ЧИТАЕТСЯ: реестр (папки задач). Сводка читает этот файл только при vkl, по свежести КАЖДОЙ машины, и при любой его ошибке — как раньше.

    rabochie.py obhod <ad2.sqlite> [--slot ISO] [--esli-staree MIN]   снимок (если последний старше MIN) + сторожа → JSON
    rabochie.py storozh <ad2.sqlite>                                  то же для таймера раз в минуту: журнал storozh.jsonl рядом
    rabochie.py vid [--rabochie FILE]                                 ведомость «кто где что делает» (сверка с ручной)"""
import argparse
import bisect
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.realpath(__file__))     # Z140: настоящий каталог выпуска, не указатель current
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import rabochie_uzel as U  # noqa: E402  (разбор — тот же код, что на узле)
import okna_imena  # noqa: E402

PUT = '~/.local/state/remlab/ad2/rabochie.sqlite'
UZEL = os.path.join(HERE, 'rabochie_uzel.py')
SHEMA_VERSIYA = 3
HRANIT_DNEJ = 7                      # снимки старше — удаляются (11 окон × раз в минуту ≈ 16 тыс. строк в сутки; круг 3 Б4)
STOIT_CH = 2.0                       # «стоит» задачи при vkl: ход старше 2 ч и окно задачи не в ходе
ZHDYOT_MIN = (5, 10, 20)             # Т10.1: лист дел · окно директора · ❗ владельцу (директор 22.12, ❓4)
RAB_ZHDYOT_MIN = (5, 15)             # рабочий ждёт директора: тревога директору · строка в сводку владельцу (TG 4533)
ZHDYOT_PORYADOK = (5, 15, 30, 60, 180)   # «рабочий ждёт директора»: эскалация (Z76, круг 4 Astra Б); после 180 — раз в ZHDYOT_SHAG
ZHDYOT_SHAG = 180
PROSTOJ_MIN = (30, 60, 120, 240)         # окно ждёт ввода без вопроса: строка директору; после 240 — раз в PROSTOJ_SHAG
PROSTOJ_SHAG = 240
KOMMIT_MIN = (180, 360, 720, 1440)       # «по задаче нет git commit» (справка); после суток — раз в сутки
KOMMIT_SHAG = 1440
BEZ_OKNA_MIN = (60, 240, 1440)           # открытая Z без живого окна: строка директору; после суток — раз в сутки
BEZ_OKNA_SHAG = 1440
FON_MAKS_MIN = 180                      # фоновая команда без уведомления дольше этого — уже не «ждёт фон»
ZHDYOT_OKNO_CH = 12                 # слово владельца старше — не «ждёт сейчас»
VOPROS_BEZ_OTVETA_MIN = 10            # «❓ в хвосте окна без ответа директора» дольше — строка потерь владельцу (TG 5914); источник — тот же свежий снимок окон
SVEZHO_PROSTOI_MIN = 10              # для «простоев» снимок старше 10 мин — не свежий: простой не придумываем (Astra 26.12: 60 мин для получасового выпуска много)
SVEZHO_MIN = 60                      # снимок машины старше — для сводки его нет
UZEL_SROK_S = 60
ZHURNAL_MASHINY = ('algor', 'common', 'pakardev', 'router')   # боты, чьи журналы — слова владельца (import_tekushchee.ZHURNALY: D05 algor, D05c common, D05p pakardev, D05r router —
# Z166 п. 3, Astra ошибка №4: директор с 26.12 говорит с владельцем через бота router, а его журнала в сборе не было; нет файла — строка директору, не тишина)
SHEMA = """
CREATE TABLE IF NOT EXISTS shema(versiya INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS snimki(ts TEXT NOT NULL, mashina TEXT NOT NULL, panel TEXT NOT NULL, okno TEXT NOT NULL, sessiya TEXT,
    sostoyanie TEXT NOT NULL, zadacha TEXT, osnovanie TEXT, zhdyot_s TEXT, PRIMARY KEY(ts, mashina, panel));
CREATE TABLE IF NOT EXISTS mashiny(mashina TEXT PRIMARY KEY, ts TEXT NOT NULL, ok INTEGER NOT NULL, oshibki TEXT);
CREATE TABLE IF NOT EXISTS pozicii(mashina TEXT NOT NULL, klyuch TEXT NOT NULL, poz INTEGER NOT NULL, propusk INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(mashina, klyuch));
CREATE TABLE IF NOT EXISTS sessii(mashina TEXT NOT NULL, sessiya TEXT NOT NULL, vvod_ts TEXT, otvet_ts TEXT, otvet_vopros INTEGER,
    PRIMARY KEY(mashina, sessiya));
CREATE TABLE IF NOT EXISTS pokazano(stroka TEXT PRIMARY KEY, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS kursor(imya TEXT PRIMARY KEY, poz INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS ekran_limita(ts TEXT NOT NULL, mashina TEXT NOT NULL, panel TEXT NOT NULL, okno TEXT NOT NULL, sostoyanie TEXT NOT NULL, stroka TEXT NOT NULL,
    PRIMARY KEY(ts, mashina, panel));
CREATE TABLE IF NOT EXISTS metki(mashina TEXT NOT NULL, sessiya TEXT NOT NULL, kommit_ts TEXT, fon_ts TEXT, fon_konec_ts TEXT, stop_ts TEXT, ozhid TEXT,
    PRIMARY KEY(mashina, sessiya));
CREATE TABLE IF NOT EXISTS porucheniya(mashina TEXT NOT NULL, sessiya TEXT NOT NULL, ts TEXT NOT NULL, vid TEXT NOT NULL, zadacha TEXT,
    papki TEXT NOT NULL, PRIMARY KEY(mashina, sessiya, ts));
CREATE TABLE IF NOT EXISTS sobytiya(klyuch TEXT PRIMARY KEY, uvideno TEXT NOT NULL, mashina TEXT NOT NULL, sessiya TEXT, okno TEXT NOT NULL,
    zadacha TEXT, vid TEXT NOT NULL, znach TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS slova(mashina TEXT NOT NULL, bot TEXT NOT NULL, id TEXT NOT NULL, msg_ts TEXT, msg_off INTEGER, zakryt_off INTEGER,
    PRIMARY KEY(mashina, bot, id));
CREATE TABLE IF NOT EXISTS trevogi(klyuch TEXT PRIMARY KEY, ts TEXT NOT NULL, vid TEXT NOT NULL, porog INTEGER NOT NULL, obekt TEXT NOT NULL,
    rezhim TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS uchetki(mashina TEXT PRIMARY KEY, ts TEXT NOT NULL, p7 INTEGER, sbros7 INTEGER, p5 INTEGER, sbros5 INTEGER);
"""
# Z166 п. 2: учётка машины на 100 % недели (до сброса) — окна этой машины «стоят: лимит учётки», не «в ходе»; их задачи — без исполнителя (limit_ned нет в ZHIVYE).
# Таблица uchetki — новая (CREATE IF NOT EXISTS), версия схемы прежняя: старый файл рабочих читается как был.
LIMIT_NED_P = 100
IMENA = dict(limit_ned='стоит: лимит учётки (неделя 100 %)', zanyat='в ходе', dialog='ждёт разрешения', limit='лимит', kontekst='контекст полон — нужен /compact', oplata='подписка не работает (оплата)', pusto='очищено', zhdyot='ждёт ввода', ne_vidno='не видно (экран/статус)',
             propalo='окно пропало', uzel='машина не видна')


def put(ad2=None, env=None):
    e = (env or os.environ).get('AD2_RABOCHIE')
    if e:
        return os.path.expanduser(e)
    return os.path.join(os.path.dirname(os.path.abspath(ad2)), 'rabochie.sqlite') if ad2 else os.path.expanduser(PUT)


def rezhim():
    """workers_v2 из rezhimy.json через resheniya (зарегистрированный пункт): off | ten | vkl; predlozhenie и прочее — ten."""
    import resheniya
    r = resheniya.rezhimy().get('workers_v2', 'ten')
    return r if r in ('off', 'vkl') else 'ten'


def otkryt(path):
    c = sqlite3.connect(path, timeout=30)
    c.executescript(SHEMA)
    v = c.execute('SELECT versiya FROM shema').fetchone()
    if v is None:
        c.execute('INSERT INTO shema VALUES(?)', (SHEMA_VERSIYA,))
        c.commit()
    elif v[0] != SHEMA_VERSIYA:
        raise RuntimeError(f'rabochie.sqlite: схема {v[0]}, код ждёт {SHEMA_VERSIYA} — новый файл (AD2_RABOCHIE) или убрать старый')
    return c


def iso_ms(ms):
    try:
        return datetime.fromtimestamp(int(ms) / 1000, timezone.utc).isoformat(timespec='seconds')
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def dt(x):
    t = datetime.fromisoformat(str(x).replace('Z', '+00:00'))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def sostoyanie(w):
    """Окно → состояние. Экран не снят: busy — в ходе, иначе ne_vidno (не «ждёт ввода»); неизвестный статус — ne_vidno."""
    e, st = w.get('ekran'), w.get('status')
    if e is None:
        return 'zanyat' if st == 'busy' else 'ne_vidno'
    if e.get('dialog'):
        return 'dialog'
    if st == 'busy' or e.get('esc'):                                    # работающее окно «лимитом» не называем, даже если на экране слова о лимите (24.12, п. 4)
        return 'zanyat'
    if e.get('oplata'):                                                 # подписка не работает — раньше «контекста» и «лимита»: это беда всей машины
        return 'oplata'
    if e.get('kontekst'):
        return 'kontekst'
    if e.get('limit'):
        return 'limit'
    if st != 'idle':
        return 'ne_vidno'
    return 'pusto' if e.get('pusto') else 'zhdyot'


def papki_reestra(zz):
    """{папка T-…: Z} из колонки «где» реестра; папка у двух задач — не берём."""
    out, dvoe = {}, set()
    for z in zz:
        for p in U.PAPKA.findall(z['gde']):
            if p in out and out[p] != z['id']:
                dvoe.add(p)
            out[p] = z['id']
    return {p: z for p, z in out.items() if p not in dvoe}


def lenta(poruch, papki, kvit=()):
    """Поручения сессии по времени → [(ts, задача|None, основание)]: задача, действующая С этого времени.
    kvit — [(ts, Z)] квитанции ПРИНЯЛ этой сессии: после квитанции чужие упоминания (слово директора, папка) задачу окна не меняют — только новый бриф с номером.
    Z176 (8 ложных тревог 27.12: окна a2/a3/a5/a7, r12 «работают над Z163/Z165» по папке): последний ЯВНЫЙ номер — «[директор → aN] Zn …» или квитанция — главнее папки; слово/упоминание
    с папкой реестра, но без номера задачу окна не меняет (меняет только новый бриф — с номером, либо бриф без номера с папкой, это новая задача по папке)."""
    out, cur, po_kvit, yavno = [], None, False, False
    eh = [(ts, vid, z, pp) for ts, vid, z, pp in poruch] + [(ts, 'kvit', z, []) for ts, z in kvit]
    for ts, vid, z, pp in sorted(eh, key=lambda x: ((x[0] or ''), x[1] == 'kvit')):
        pz = next((papki[p] for p in pp if p in papki), None)
        if vid == 'kvit':
            cur, osn, po_kvit, yavno = z, 'kvitanciya', True, True
            out.append((ts or '', cur, osn))
            continue
        if po_kvit and vid in ('slovo', 'papka'):
            out.append((ts or '', cur, 'kvitanciya'))                     # «спасибо за пуш Z101» после квитанции по Z122 — окно по-прежнему на Z122 (24.12, r6)
            continue
        if vid in ('brif', 'rol'):
            po_kvit = False
        if z:
            cur, osn, yavno = z, 'nomer', True
        elif pz and yavno and cur and vid in ('slovo', 'papka'):
            osn = 'prezhnee'                        # Z176: явный номер главнее папки — упоминание папки в слове директора/чужом сообщении задачу окна не переносит
        elif pz:
            cur, osn, yavno = pz, 'papka', False
        elif vid in ('brif', 'rol'):
            cur, osn, yavno = None, 'net_nomera', False          # новый бриф (в том числе «приёмка»/«помощь») без номера — задачу не угадываем (r7 25.12)
        else:
            osn = 'prezhnee' if cur else 'net_nomera'   # слово директора без номера — продолжение прежней
        out.append((ts or '', cur, osn))
    return out


def zadacha_v(len_, ts):
    """Задача, действовавшая в момент ts (поручение с ts ≤ этого) → (задача, основание)."""
    i = bisect.bisect_right([x[0] for x in len_], ts or '') - 1
    return (len_[i][1], len_[i][2]) if i >= 0 else (None, 'net_porucheniya')


def snimok(poz_po_mashinam, run=subprocess.run, mashiny=None, srok=UZEL_SROK_S):
    """{машина: ответ узла | None — не ответила}. Параллельно; скрипт узла — stdin, перед ним POZ (позиции этой машины)."""
    if os.environ.get('AD2_BEZ_SETI') == '1':
        return {}
    import nablyudeniya as nab
    mashiny = nab.MASHINY if mashiny is None else mashiny
    kod = open(UZEL, encoding='utf-8').read()

    def odna(m, pre):
        try:
            r = run((pre + ['python3', '-']) if pre else ['python3', '-'], input=f'import json as _j\nPOZ = _j.loads({json.dumps(poz_po_mashinam.get(m, {}))!r})\n' + kod,
                    capture_output=True, text=True, timeout=srok)
            if r.returncode != 0:
                return None
            d = json.loads(r.stdout)
            return d if isinstance(d, dict) else None
        except Exception:  # noqa: BLE001 — машина не ответила: uzel
            return None
    with ThreadPoolExecutor(max(1, len(mashiny))) as ex:
        return dict(zip([m for m, _ in mashiny], ex.map(lambda x: odna(*x), mashiny)))


def pozicii(c, mashiny):
    """POZ для каждой машины: {sessionId: байт, 'zhurnal': байт|-1 (читать журнал, позиции нет)}; журнал — только машинам ZHURNAL_MASHINY."""
    out = {m: {} for m in mashiny}
    for m, k, p, pr in c.execute('SELECT mashina, klyuch, poz, propusk FROM pozicii'):
        if m in out:
            out[m][k] = p
            if pr and k != 'zhurnal':
                out[m][f'{k}:golova'] = 1          # старый propusk — узел дочитает начало записи ради поручений (брифа в хвосте нет; ложная тревога 23.12)
    for m, sid, oz in c.execute('SELECT mashina, sessiya, ozhid FROM metki WHERE ozhid IS NOT NULL'):
        if m in out and oz and oz != '{}':
            try:
                out[m][f'{sid}:ozhid'] = json.loads(oz)    # открытые вызовы (фон, коммит) с прошлых чтений — узел закроет их по id
            except ValueError:
                pass
    for m in out:
        if m in ZHURNAL_MASHINY:
            out[m].setdefault('zhurnal', -1)
        else:
            out[m].pop('zhurnal', None)
    return out


def zapisat(c, ts, otvety, papki=None):
    """Ответы узлов → таблицы. → (новых событий, строки-ошибки чтения директору)."""
    papki = papki or {}
    novyh, oshibki = 0, []
    for m, d in sorted(otvety.items()):
        okna = (d or {}).get('okna')
        osh = list((d or {}).get('oshibki') or []) if d else ['машина не ответила']
        c.execute('INSERT OR REPLACE INTO mashiny VALUES(?,?,?,?)', (m, ts, int(okna is not None), json.dumps(osh, ensure_ascii=False)))
        c.execute('DELETE FROM snimki WHERE ts=? AND mashina=?', (ts, m))   # снимок той же секунды (сторож и обход) — заменяется целиком
        oshibki += [f'{m}: {x}' for x in osh]
        uch = (d or {}).get('uchetka')
        if isinstance(uch, dict):
            c.execute('INSERT OR REPLACE INTO uchetki VALUES(?,?,?,?,?,?)', (m, ts, uch.get('p7'), uch.get('sbros7'), uch.get('p5'), uch.get('sbros5')))
        stoit_ned = limit_ned(uch, ts)
        if d and m in ZHURNAL_MASHINY:
            zh = d.get('zhurnal')
            if zh is None:
                oshibki.append(f'{m}: журнал владельца не прочитан — «владелец ждёт» по нему не видно')
            elif not zh.get('est'):
                oshibki.append(f'{m}: журнала владельца нет ({U.ZHURNAL}) — бот этой машины слова владельца не пишет, «владелец ждёт» по нему не видно')
            elif zh.get('est'):
                for vid, bot, i, mts, off in zh['sob']:
                    if vid == 'msg':                                     # правка после закрытия снова открывает; открытое — время первой редакции
                        c.execute("""INSERT INTO slova VALUES(?,?,?,?,?,NULL) ON CONFLICT(mashina,bot,id) DO UPDATE SET
                                     msg_ts=CASE WHEN msg_off IS NULL OR coalesce(zakryt_off,-1) > msg_off THEN excluded.msg_ts ELSE msg_ts END,
                                     msg_off=max(coalesce(msg_off,-1), excluded.msg_off)""", (m, bot, i, mts, off))   # закрытие раньше сообщения — не NULL навсегда (круг 3 Б6)
                    else:
                        c.execute("""INSERT INTO slova VALUES(?,?,?,NULL,NULL,?) ON CONFLICT(mashina,bot,id) DO UPDATE SET
                                     zakryt_off=max(coalesce(zakryt_off,-1), excluded.zakryt_off)""", (m, bot, i, off))
                c.execute('INSERT OR REPLACE INTO pozicii VALUES(?,?,?,?)', (m, 'zhurnal', zh['poz'], int(zh['propusk'])))
        if okna is None:
            c.execute("INSERT OR REPLACE INTO snimki VALUES(?,?,'*','*',NULL,'uzel',NULL,NULL,NULL)", (ts, m))
            continue
        prezhnij = c.execute("SELECT max(ts) FROM snimki WHERE mashina=? AND ts<?", (m, ts)).fetchone()[0]
        bylo = {r[0]: r[1:] for r in c.execute("""SELECT panel, okno, sessiya, zadacha, sostoyanie, zhdyot_s FROM snimki WHERE mashina=? AND ts=?
                                                  AND sostoyanie NOT IN ('propalo','uzel')""", (m, prezhnij))} if prezhnij else {}
        for w in okna:
            sid, z = w.get('sessiya') or '', w.get('zapis')
            if z is not None:
                for p_ts, vid, nomer, pp in z['poruch']:
                    c.execute('INSERT OR IGNORE INTO porucheniya VALUES(?,?,?,?,?,?)', (m, sid, p_ts or ts, vid, nomer, json.dumps(pp)))
                c.execute("""INSERT INTO sessii VALUES(?,?,?,?,?) ON CONFLICT(mashina,sessiya) DO UPDATE SET
                             vvod_ts=max(coalesce(vvod_ts,''), coalesce(excluded.vvod_ts,'')),
                             otvet_vopros=CASE WHEN coalesce(excluded.otvet_ts,'') > coalesce(otvet_ts,'') THEN excluded.otvet_vopros ELSE otvet_vopros END,
                             otvet_ts=max(coalesce(otvet_ts,''), coalesce(excluded.otvet_ts,''))""",
                          (m, sid, z['vvod_ts'], z.get('otvet_ts'), int(bool(z.get('otvet_vopros')))))
                ozh = {k: v for k, v in (z.get('ozhid') or {}).items() if v and v[1] and v[1] > (dt(ts) - timedelta(days=1)).strftime('%Y-%m-%dT%H:%M:%S')}   # старше суток — забытый вызов
                c.execute(f"""INSERT INTO metki VALUES(?,?,?,?,?,?,?) ON CONFLICT(mashina,sessiya) DO UPDATE SET
                             kommit_ts=nullif(max(coalesce(kommit_ts,''), coalesce(excluded.kommit_ts,'')), ''),
                             fon_ts={'excluded.fon_ts' if 'ozhid' in z else "nullif(max(coalesce(fon_ts,''), coalesce(excluded.fon_ts,'')), '')"},
                             fon_konec_ts=nullif(max(coalesce(fon_konec_ts,''), coalesce(excluded.fon_konec_ts,'')), ''), stop_ts=nullif(max(coalesce(stop_ts,''), coalesce(excluded.stop_ts,'')), ''),
                             ozhid=excluded.ozhid""",
                          (m, sid, z.get('kommit_ts'), z.get('fon_ts') if 'ozhid' not in z else min((v[1] for v in ozh.values() if v[0] == 'fon'), default=None),
                           z.get('fon_konec_ts'), z.get('stop_ts'), json.dumps(ozh) if 'ozhid' in z else None))
                c.execute('INSERT OR REPLACE INTO pozicii VALUES(?,?,?,?)', (m, sid, z['poz'],
                          0 if z.get('golova') else int(z['propusk']) or (c.execute('SELECT propusk FROM pozicii WHERE mashina=? AND klyuch=?', (m, sid)).fetchone() or (0,))[0]))
            kv = [(t_, mk[1]) for t_, zn in c.execute("SELECT uvideno, znach FROM sobytiya WHERE mashina=? AND sessiya=? AND vid='prinyal'", (m, sid)) if (mk := KVITANCIYA.match(zn or ''))]
            if z is not None:
                kv += [(e_ts or ts, mk[1]) for e_ts, vid, zn, hh in z['sob'] if vid == 'prinyal' and (mk := KVITANCIYA.match(zn or ''))]
            len_ = lenta([(t, v, n, json.loads(pp)) for t, v, n, pp in c.execute('SELECT ts, vid, zadacha, papki FROM porucheniya WHERE mashina=? AND sessiya=?', (m, sid))], papki, kv)
            if z is not None:
                for e_ts, vid, zn, hh in z['sob']:
                    zad, _ = zadacha_v(len_, e_ts)
                    mk = KVITANCIYA.match(zn or '') if vid == 'prinyal' else None
                    if mk:
                        zad = mk[1]                          # квитанция «ПРИНЯЛ Zn-rN-k …» сама называет задачу (поручение выдано poruchenie.vydat) — не зависит от шапки и от /clear (п. 5 плана)
                    k = hashlib.sha256(f'{m}\n{sid}\n{hh}\n{vid}'.encode()).hexdigest()[:24]
                    novyh += c.execute('INSERT OR IGNORE INTO sobytiya VALUES(?,?,?,?,?,?,?,?)', (k, e_ts or ts, m, sid, w['okno'], zad, vid, zn)).rowcount
            zad, osn = (len_[-1][1], len_[-1][2]) if len_ else (None, 'net_porucheniya')
            if zad is None and (c.execute('SELECT propusk FROM pozicii WHERE mashina=? AND klyuch=?', (m, sid)).fetchone() or (0,))[0]:
                osn = 'propusk'
            elif z is None:
                osn = 'net_zapisi'
            st = 'limit_ned' if stoit_ned else sostoyanie(w)        # учётка на 100 % недели: окно стоит, «busy» в реестре сессий — со старого хода (Z166 п. 2)
            ls_ = (w.get('ekran') or {}).get('limit_stroka')
            if ls_:                                                 # строка экрана, по которой узел увидел «лимит»: сохраняем и когда итог не «лимит» (в ходе) — ради разбора ложных; хранится 7 суток
                c.execute('INSERT OR REPLACE INTO ekran_limita VALUES(?,?,?,?,?,?)', (ts, m, w['panel'], w['okno'], st, str(ls_)[:160]))
                c.execute('DELETE FROM ekran_limita WHERE ts < ?', ((dt(ts) - timedelta(days=7)).strftime('%Y-%m-%dT%H:%M:%S'),))
            pr = bylo.get(w['panel'])
            c.execute('INSERT OR REPLACE INTO snimki VALUES(?,?,?,?,?,?,?,?,?)', (ts, m, w['panel'], w['okno'], sid, st, zad, osn,
                                                                             zhdyot_s(c, m, sid, st, ts, pr[3:] if pr and pr[1] == sid else None)))
        for p in sorted(set(bylo) - {w['panel'] for w in okna}):
            o, sid, zad = bylo[p][:3]
            c.execute("INSERT OR REPLACE INTO snimki VALUES(?,?,?,?,?,'propalo',?,NULL,NULL)", (ts, m, p, o, sid, zad))
    return novyh, oshibki


def limit_ned(uch, ts):
    """Ответ узла о лимите учётки (uchetka) → учётка на 100 % недели и сброс ещё не наступил (на момент снимка ts)? Нет данных — False (не выдумываем «стоит»)."""
    if not isinstance(uch, dict):
        return False
    try:
        return int(uch.get('p7') or 0) >= LIMIT_NED_P and int(uch.get('sbros7') or 0) > dt(ts).timestamp()
    except (TypeError, ValueError):
        return False


def limit_uchetok(c, now, svezho_min=SVEZHO_MIN):
    """Машины, чья учётка сейчас на 100 % недели (свежий замер, сброс впереди) → [(машина, %, сброс ISO, [задачи окон этой машины])]."""
    out = []
    for m, ts, p7, s7 in c.execute('SELECT mashina, ts, p7, sbros7 FROM uchetki ORDER BY mashina').fetchall():
        try:
            if (now - dt(ts)).total_seconds() > svezho_min * 60 or not limit_ned(dict(p7=p7, sbros7=s7), now.isoformat()):
                continue
        except (TypeError, ValueError):
            continue
        zad = sorted({v['zadacha'] for v in vedomost(c) if v['mashina'] == m and v['sostoyanie'] == 'limit_ned' and v['zadacha']}, key=lambda z: int(re.sub(r'\D', '', z) or 0))
        out.append((m, int(p7), datetime.fromtimestamp(int(s7), timezone.utc).isoformat(timespec='minutes'), zad))
    return out


def stroka_limita_uchetki(m, p7, sbros_iso, zad):
    """Строка «Что мешает работе»: «pakardev: рабочие стоят — лимит учётки 100 % недели, сброс чт 31.12 11:00 (Лондон); без исполнителя: Z1, Z2»."""
    from zoneinfo import ZoneInfo
    t = dt(sbros_iso).astimezone(ZoneInfo('Europe/London'))
    dni = ('пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс')
    return f'• {m}: рабочие стоят — лимит учётки {p7} % недели, сброс {dni[t.weekday()]} {t:%d.%m %H:%M} (Лондон)' + (f'; без исполнителя: {", ".join(zad)}' if zad else '')


def zhdyot_s(c, m, sid, st, ts, prezhde):
    """С какого времени рабочий ждёт директора (ISO) или None. Ждёт разрешения — с ПЕРВОГО снимка с этим диалогом (не со смены статуса:
    диалог после 20 мин работы не пересекает пороги сразу; круг 3 Б2). Ждёт ввода — если ПОСЛЕДНИЙ ответ рабочего с ❓/«жду слова» и он
    новее последнего ввода директора (закончил «готово» — не ждёт; круг 3 Б1). prezhde — (состояние, zhdyot_s) той же панели и сессии в прошлом снимке."""
    if st == 'dialog':
        return prezhde[1] if prezhde and prezhde[0] == 'dialog' and prezhde[1] else ts
    if st != 'zhdyot':
        return None
    r = c.execute('SELECT vvod_ts, otvet_ts, otvet_vopros FROM sessii WHERE mashina=? AND sessiya=?', (m, sid)).fetchone()
    if not (r and r[2] and r[1] and r[1] > (r[0] or '')):
        return None
    pr = prezhde[1] if prezhde and prezhde[0] == 'zhdyot' else None
    return pr if pr and pr > (r[0] or '') else r[1]        # несколько ❓ подряд без ответа директора — время ПЕРВОГО открытого вопроса (круг 4 Astra Б)


def vedomost(c, now=None, svezho_min=None):
    """Последний снимок каждой машины → [dict]; svezho_min — только машины со снимком не старше (сводка)."""
    out = []
    poslednij = dict(c.execute('SELECT mashina, ts FROM mashiny WHERE ok=1').fetchall())     # последний УДАВШИЙСЯ опрос машины
    for m, t in c.execute('SELECT mashina, max(ts) FROM snimki GROUP BY mashina ORDER BY mashina').fetchall():
        if poslednij.get(m, '') > t:                                                          # успешный опрос новее последнего снимка: окон на машине нет — пустой снимок = 0 окон, а не «не видно» по старой строке (algor 23.12 19:36, 24.12 10:44)
            continue
        if svezho_min is not None and (now - dt(t)).total_seconds() > svezho_min * 60:
            continue
        out += [dict(mashina=m, panel=p, okno=o, sostoyanie=st, zadacha=z, osnovanie=osn, zhdyot_s=zs, ts=t, sessiya=sid)
                for p, o, st, z, osn, zs, sid in c.execute('SELECT panel, okno, sostoyanie, zadacha, osnovanie, zhdyot_s, sessiya FROM snimki WHERE mashina=? AND ts=? ORDER BY okno, panel', (m, t))]
    return out


ZHIVYE = ('zanyat', 'zhdyot', 'dialog', 'limit', 'kontekst', 'oplata', 'ne_vidno')
KVITANCIYA = re.compile(r'(Z\d+)-r\d+-\d+\b')       # номер поручения poruchenie.vydat: Z задачи, редакция, порядок выдачи


def rol_okna(c, mashina, sessiya, zadacha):
    """Последнее поручение этой сессии по этой задаче было с меткой роли «приёмка/помощь» (шапка брифа)? — окно участвует в задаче, исполнителем не назначено."""
    r = c.execute('SELECT vid FROM porucheniya WHERE mashina=? AND sessiya=? AND zadacha=? ORDER BY ts DESC LIMIT 1', (mashina, sessiya, zadacha)).fetchone()
    return bool(r and r[0] == 'rol')


def kvit_okna(c, mashina, okno):
    """Последняя квитанция ПРИНЯЛ в этом окне (по любой сессии) → (ts, Z) | None: чем окно занималось в последний раз."""
    for ts, zn in c.execute("SELECT uvideno, znach FROM sobytiya WHERE mashina=? AND okno=? AND vid='prinyal' ORDER BY uvideno DESC LIMIT 20", (mashina, okno)):
        mk = KVITANCIYA.match(zn or '')
        if mk:
            return ts, mk[1]
    return None


def naznacheniya(ved):
    """{Z: {машина: окон}} — живые окна с задачей."""
    out = {}
    for v in ved:
        if v['zadacha'] and v['sostoyanie'] in ZHIVYE:
            out.setdefault(v['zadacha'], {}).setdefault(v['mashina'], 0)
            out[v['zadacha']][v['mashina']] += 1
    return out


def hod_zadach(c):
    """{Z: ISO последнего события рабочего по задаче}."""
    return dict(c.execute('SELECT zadacha, max(uvideno) FROM sobytiya WHERE zadacha IS NOT NULL GROUP BY zadacha'))


def stoit(hod_txt, hod_sob, zanyata, now, porog=STOIT_CH):
    """Часы «стоит» задачи или None: ход = новее из hod.txt (ISO|None) и события; окно задачи в ходе — не стоит."""
    t = max([x for x in (hod_txt, hod_sob) if x], default=None)
    if zanyata or t is None:
        return None
    ch = (now - dt(t)).total_seconds() / 3600
    return round(ch, 1) if ch >= porog else None


def rab_zhdut(ved, now, porog=RAB_ZHDYOT_MIN[0]):
    """[(машина, окно, минут, задача, панель, с какого времени)] — рабочие, ждущие директора ≥ porog мин, дольше — первыми."""
    out = [(v['mashina'], v['okno'], int((now - dt(v['zhdyot_s'])).total_seconds() // 60), v['zadacha'], v['panel'], v['zhdyot_s']) for v in ved if v['zhdyot_s']]
    return sorted([x for x in out if x[2] >= porog], key=lambda x: -x[2])


def prostoi_okon(ved, now, svobodnye_sp=(), period_min=35):
    """«Простои с причиной» для выпуска (план «по 6 направлениям», шаг 4): [(машина, окно, причина, минут | None)] по окнам рабочих, которые не в ходе.
    Причина — из состояния окна: ждёт ответа директора (с минутами), свободен без задачи (минуты — из открытого эпизода svobodnye), ждёт ввода по задаче Zn,
    лимит / диалог / контекст / оплата / окно пропало; ничего не подошло — «причина не определена» (видно, а не спрятано). Окна в ходе и чужие окна — не в списке."""
    ep = {x['rabochij']: x['minut'] for x in svobodnye_sp if x.get('otkryt')}
    out = []
    for v in ved:
        if not okna_imena.OKNO_RAB.fullmatch(v['okno'] or '') or v['sostoyanie'] in ('zanyat', 'uzel'):
            continue
        st = v['sostoyanie']
        mn = None
        if v.get('zhdyot_s'):
            mn, p = int((now - dt(v['zhdyot_s'])).total_seconds() // 60), 'ждёт ответа директора'
        elif f"{v['mashina']} · {v['okno']}" in ep:
            mn, p = ep[f"{v['mashina']} · {v['okno']}"], 'свободен без задачи'
        elif st in ('zhdyot', 'pusto') and v.get('zadacha'):
            p = f"ждёт ввода, задача {v['zadacha']}"
        elif st in ('zhdyot', 'pusto'):
            p = 'свободен без задачи (меньше 5 мин)'
        else:
            p = IMENA.get(st) or 'причина не определена'
        out.append((v['mashina'], v['okno'], p, mn))
    seichas = {(m, o) for m, o, _, _ in out}
    for x in svobodnye_sp:                                           # простой, закончившийся между выпусками (Astra п.3): эпизод закрыт за последние period_min минут — в выпуск, пока не показан давно
        zk = x.get('zakryto')
        if x.get('otkryt') or not zk:
            continue
        m, _, o = x['rabochij'].partition(' · ')
        try:
            davno = (now - dt(zk)).total_seconds() > period_min * 60
        except (TypeError, ValueError):
            continue
        if not davno and (m, o) not in seichas:
            out.append((m, o, 'был свободен без задачи, уже занят', x['minut']))
    return sorted(out)


def okna_svobodno(ved, now, d=None):
    """Z135: сколько окон рабочих сейчас без задачи — по тому же счёту, что сторож «свободное окно простаивает» (epizody.okna_zanyatye: журнал задач — поручение, ЖДУ с неистёкшим сроком,
    приёмка держат окно) и по снимку (не в ходе, не ждёт ответа директора, сессия жива). Журнал или счёт не прочитались — None (в сводке не пишем, а не «0»)."""
    try:
        sys.path[:0] = [os.path.dirname(HERE)]
        import epizody as E_
        import zhurnal_zadach as ZZ
        st, _ = ZZ.sostoyanie(d)
        zan = E_.okna_zanyatye(st, now)
        return sum(1 for v in ved if okna_imena.OKNO_RAB.fullmatch(v['okno'] or '') and v['sostoyanie'] in ('zhdyot', 'pusto') and not v.get('zhdyot_s') and v.get('sessiya')
                   and f"{v['mashina']}/{v['okno']}" not in zan)
    except Exception:  # noqa: BLE001 — сводка не падает из-за счёта свободных
        return None


def dlya_svodki(ad2, now, env=None):
    """Для сводки — только при vkl: dict(naznach, hod, zanyaty, zhdut) по машинам со свежим снимком; иначе и при любой ошибке файла — None
    (сводка как была; круг 2 Astra А5: испорченный файл рабочих не срывает выпуск)."""
    try:
        if rezhim() != 'vkl':
            return None
        p = put(ad2, env)
        if not os.path.isfile(p):
            return None
        c = sqlite3.connect(f'file:{p}?mode=ro', uri=True)
        try:
            if c.execute('SELECT versiya FROM shema').fetchone() != (SHEMA_VERSIYA,):
                return None
            ved = [v for v in vedomost(c, now, SVEZHO_MIN) if v['sostoyanie'] != 'uzel']
            if not ved:
                return None
            hod = {}
            for z, t in hod_zadach(c).items():                   # испорченная дата события — мимо, выпуск не срывается (круг 3 А5)
                try:
                    dt(t)
                    hod[z] = t
                except (TypeError, ValueError):
                    pass
            naznach = naznacheniya(ved)
            if budilnik_vkl():                                           # при vkl истина — журнал задач; окна дополняют Z, которых журнал не знает, и добавляют машины к Z журнала (Z76-n31: объединение, по машине max)
                naznach, hod = iz_zhurnala_naznach(naznach, hod)
            lim = limit_uchetok(c, now)
            stoyat = {x[0] for x in lim}                                 # Z166 п. 2: машина на 100 % недели — не исполнитель, даже если журнал задач пишет её окно
            naznach = {z: mm for z, mm in ((z, {m: n for m, n in mm.items() if m not in stoyat}) for z, mm in naznach.items()) if mm}
            svobodno = okna_svobodno(ved, now)
            ved_p = [v for v in vedomost(c, now, SVEZHO_PROSTOI_MIN) if v['sostoyanie'] != 'uzel']          # простои — только по свежим (10 мин) снимкам; нет свежих — «нет свежих данных»
            try:                                                         # Z137 (в): имена и минуты свободных — для сводки директору/владельцу; таблицы нет/не читается — без строки, выпуск не срывается
                import svobodnye
                sv_sp = svobodnye.spisok(c, now, tolko_chtenie=True)
                sv_stroka = svobodnye.svodka_stroka(sv_sp, now)
            except Exception:  # noqa: BLE001
                sv_sp, sv_stroka = (), None
            return dict(svobodnye_svodka=sv_stroka, prostoi=prostoi_okon(ved_p, now, sv_sp) if ved_p else None, rab_voprosy=rab_zhdut(ved_p, now, VOPROS_BEZ_OTVETA_MIN) if ved_p else None, naznach=naznach, hod=hod, zanyaty={v['zadacha'] for v in ved if v['zadacha'] and v['sostoyanie'] == 'zanyat'}, okna_svobodno=svobodno,
                        okna_zanyato=sum(1 for v in ved if v['sostoyanie'] == 'zanyat' and okna_imena.OKNO_RAB.fullmatch(v['okno'] or '')),     # Z76 (Astra к1 п.3): «в ходе N» — окна рабочих, а не номера Z (пять окон на Z101 были «1», окно без распознанной Z выпадало)
                        limit_uchetki=lim,                                   # Z166 п. 2: машины на 100 % недели — строкой «стоят: лимит учётки» в «Что мешает»
                        zhdut=rab_zhdut(ved, now, RAB_ZHDYOT_MIN[1]))
        finally:
            c.close()
    except Exception:  # noqa: BLE001
        return None


def chitat_reestr(ad2):
    """Строки реестра (id, gde) из базы AD2 — только чтение; не прочиталась — [] (привязка — по номерам в поручениях)."""
    try:
        import store as s
        import nablyudeniya as nab
        with s.tx(ad2, True) as c:
            return [dict(id=z, gde=f[6], pr=int(f[3]) if str(f[3]).strip().isdigit() else None) for z, f, _ in nab.zadachi(c)[1]]
    except Exception:  # noqa: BLE001
        return []


def vladelec_zhdyot(c, now, okno_ch=ZHDYOT_OKNO_CH):
    """Т10.1: слова владельца без закрытия после них, полученные за okno_ch ч → [(машина/бот/id, ISO, минут)], старейшее первым."""
    out = []
    for m, bot, i, ts, off in c.execute('SELECT mashina, bot, id, msg_ts, msg_off FROM slova WHERE msg_off IS NOT NULL AND msg_off > coalesce(zakryt_off, -1)'):
        try:
            mn = (now - dt(ts)).total_seconds() / 60
        except (TypeError, ValueError):
            continue
        if 0 <= mn <= okno_ch * 60:
            out.append((f'{m}/{bot}/{i}@{off}', ts, int(mn)))
    return sorted(out, key=lambda x: -x[2])


def trevoga(c, vid, obekt, porog, now, rezh):
    """Один раз на (вид, объект, порог, режим): тень и боевой — разные ключи (тень не расходует будущую тревогу)."""
    return c.execute('INSERT OR IGNORE INTO trevogi VALUES(?,?,?,?,?,?)', (f'{vid}/{obekt}/{porog}/{rezh}', now.isoformat(timespec='seconds'), vid, porog, obekt, rezh)).rowcount


def schet_teni(c, s_ts):
    """{вид: {порог: число}} тревог с s_ts — мерка тени."""
    out = {}
    for vid, porog, n in c.execute('SELECT vid, porog, count(*) FROM trevogi WHERE ts>=? GROUP BY vid, porog', (s_ts,)):
        out.setdefault(vid, {})[porog] = n
    return out


def zamok(path, zhdat_s):
    """Один писатель на файл рабочих (сторож раз в минуту и шаг обхода; круг 3 Б3): от чтения позиций до записи. → файл замка | None — занято."""
    import fcntl
    import time
    f = open(path + '.lock', 'a')
    konec = time.monotonic() + zhdat_s
    while True:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return f
        except BlockingIOError:
            if time.monotonic() >= konec:
                f.close()
                return None
            time.sleep(0.5)


def porogi(mn, bazovye, shag):
    """Пороги, пройденные эпизодом в mn минут: базовые, затем каждые shag минут после последнего."""
    out = [x for x in bazovye if mn >= x]
    k = 1
    while bazovye[-1] + shag * k <= mn:
        out.append(bazovye[-1] + shag * k)
        k += 1
    return out


def eskalaciya(c, vid, obekt, spisok, now, rezh):
    """Каждый пройденный порог записывается (один раз на ключ эпизода), строка — только за старший НОВЫЙ: после перерыва сторож не высыпает всё разом.
    → порог | None."""
    novyj = None
    for p in spisok:
        if trevoga(c, vid, obekt, p, now, rezh):
            novyj = p
    return novyj


def prostoj_s(c, v):
    """С какого времени окно непрерывно ждёт ввода (ISO) — по снимкам той же сессии и панели; /clear, смена сессии и задачи начинают новый эпизод. Эпизод от самого
    первого снимка — с последнего ответа рабочего, если он старше (начало наблюдения не прячет часы простоя)."""
    m, pa, sid = v['mashina'], v['panel'], v['sessiya']
    posl = c.execute("SELECT max(ts) FROM snimki WHERE mashina=? AND panel=? AND sessiya=? AND sostoyanie!='zhdyot' AND ts<?", (m, pa, sid, v['ts'])).fetchone()[0]
    if posl:
        s_ = c.execute('SELECT min(ts) FROM snimki WHERE mashina=? AND panel=? AND sessiya=? AND ts>?', (m, pa, sid, posl)).fetchone()[0]
    else:
        s_ = c.execute('SELECT min(ts) FROM snimki WHERE mashina=? AND panel=? AND sessiya=?', (m, pa, sid)).fetchone()[0]
    otv = (c.execute('SELECT otvet_ts FROM sessii WHERE mashina=? AND sessiya=?', (m, sid)).fetchone() or (None,))[0]
    try:
        if s_ and otv:        # ход короче минуты между снимками не виден — но ответ рабочего новее начала «ждёт» = простой считается с него; в первый взгляд — с ответа, если он старше
            return iso_otvet(otv) if (dt(otv) > dt(s_) or not posl) else s_
    except (TypeError, ValueError):
        pass
    return s_


def iso_otvet(t):
    return dt(t).isoformat(timespec='seconds')


def fon_sost(c, v, now):
    """Фоновая команда окна (одно место для «простаивает» и «свободен без задачи», Z137): → (ждёт фон, фон слишком стар, возраст фона в минутах).
    Узел ведёт открытые фоновые команды по id вызова (ozhid не пусто в базе): fon_ts — самая давняя ещё не закончившаяся; иначе (старые данные) — «последний старт новее конца»."""
    fon_ts, fon_k, ozh = c.execute('SELECT fon_ts, fon_konec_ts, ozhid FROM metki WHERE mashina=? AND sessiya=?', (v['mashina'], v.get('sessiya'))).fetchone() or (None,) * 3
    try:
        otkr = bool(fon_ts and (ozh is not None or not fon_k or fon_ts > fon_k))
        vozr = (now - dt(fon_ts)).total_seconds() / 60 if otkr else 0
        return otkr and vozr < FON_MAKS_MIN, otkr and vozr >= FON_MAKS_MIN, vozr
    except (TypeError, ValueError):
        return False, False, 0


def prostoi_stroki(c, ved, now, rezh, ten):
    """Строки директору о простое (круг 4 Astra А, В, Г; владелец TG 4717–4722: «простой рабочих должен решать ИИ-директор»):
    • окно ждёт ввода БЕЗ открытого вопроса (отчёт сдан / остановлен директором) дольше 30/60/120/240 мин, дальше раз в 4 ч. «До утра/стоп» от директора — метка
      «решить, пора ли», а не заглушка; нет задачи — «свободен»; фоновая команда, пока не пришло уведомление (до 3 ч) — не простой;
    • справка «по задаче нет git commit» 3/6/12/24 ч (бывают задачи без кода — информация, не приговор)."""
    out = []
    for v in ved:
        if v['sostoyanie'] not in ('zhdyot', 'zanyat') or not v.get('sessiya'):
            continue
        m, sid, zad = v['mashina'], v['sessiya'], v['zadacha']
        kom, stop = c.execute('SELECT kommit_ts, stop_ts FROM metki WHERE mashina=? AND sessiya=?', (m, sid)).fetchone() or (None,) * 2
        vvod = (c.execute('SELECT vvod_ts FROM sessii WHERE mashina=? AND sessiya=?', (m, sid)).fetchone() or (None,))[0]
        fon, fon_staryj, vozr = fon_sost(c, v, now)
        if v['sostoyanie'] == 'zhdyot' and not v['zhdyot_s'] and not fon:
            s_ = prostoj_s(c, v)
            if s_:
                mn = int((now - dt(s_)).total_seconds() // 60)
                por = eskalaciya(c, 'prostoj', f"{m}/{v['panel']}/{sid}/{s_}", porogi(mn, PROSTOJ_MIN, PROSTOJ_SHAG), now, rezh)
                if por:
                    ostanovlen = bool(stop and stop >= (vvod or ''))
                    out.append(f"{m} · {v['okno']} простаивает {mn} мин" + (f' ({zad})' if zad else ' (задачи нет — свободен)')
                               + (' — остановлен директором («до утра»/стоп): решить, пора ли' if ostanovlen else ' — вопроса нет, ход закончен')
                               + (f' — фоновая команда без конца уже {int(vozr // 60)} ч: статус фона неизвестен, проверить' if fon_staryj else '') + f' — порог {por} мин{ten}')
        if zad:
            p0 = (c.execute('SELECT min(ts) FROM porucheniya WHERE mashina=? AND sessiya=? AND zadacha=?', (m, sid, zad)).fetchone() or (None,))[0]
            svoj = bool(kom and (not p0 or kom >= p0))            # успешный коммит — по ЭТОЙ задаче (после её поручения), не по прошлой
            ref = kom if svoj else p0
            if ref:
                try:
                    mn = int((now - dt(ref)).total_seconds() // 60)
                except (TypeError, ValueError):
                    continue
                por = eskalaciya(c, 'bez_kommita', f'{m}/{sid}/{zad}/{ref}', porogi(mn, KOMMIT_MIN, KOMMIT_SHAG), now, rezh)
                if por:
                    out.append(f"{m} · {v['okno']} ({zad}): {mn // 60} ч без удавшегося коммита ({'с последнего' if svoj else 'с выдачи задачи'}), окно {IMENA[v['sostoyanie']]}"
                               f' — справка: бывают задачи без кода{ten}')
    return out


def zadachi_bez_okna(c, zz, ved, now, rezh, ten):
    """Сверка «от задачи к окнам» (круг 4 Astra, на потом): задача, открытая в реестре (< 100 %), которую за последние сутки поручили рабочему, а ни одно живое окно её
    сейчас не держит — очистили (/clear), закрыли, окно ушло или переназначено. Строка директору 60/240/1440 мин (дальше раз в сутки): «назначение не подтверждено».
    Машина, которую узел не прочитал (состояние uzel), — не вывод «окна нет», а «машина не видна»."""
    out = []
    otkryt = {z['id']: z.get('pr') for z in zz if z.get('pr') is not None and z['pr'] < 100}
    if not otkryt:
        return out
    gran = (now - timedelta(days=1)).isoformat(timespec='seconds')
    derzhat = {v['zadacha'] for v in ved if v['zadacha'] and v['sostoyanie'] in ZHIVYE}
    nevidno = {v['mashina'] for v in ved if v['sostoyanie'] == 'uzel'}
    for zad, m, sid, t in c.execute("""SELECT zadacha, mashina, sessiya, max(ts) FROM porucheniya WHERE zadacha IS NOT NULL AND vid='brif' AND ts > ?
                                       GROUP BY zadacha ORDER BY zadacha""", (gran,)).fetchall():
        if zad not in otkryt or zad in derzhat:
            continue
        r = c.execute('SELECT vvod_ts, otvet_ts FROM sessii WHERE mashina=? AND sessiya=?', (m, sid)).fetchone() or (None, None)
        ref = max([x for x in (t, r[0], r[1]) if x], default=t)
        try:
            mn = int((now - dt(ref)).total_seconds() // 60)
        except (TypeError, ValueError):
            continue
        por = eskalaciya(c, 'zadacha_bez_okna', f'{zad}/{m}/{sid}', porogi(mn, BEZ_OKNA_MIN, BEZ_OKNA_SHAG), now, rezh)
        if not por:
            continue
        tek = next((v for v in ved if v['mashina'] == m and v['sessiya'] == sid), None)
        gde = ('машина не видна' if m in nevidno else 'окно с этой сессией не найдено' if not tek else 'окно очищено' if tek['sostoyanie'] == 'pusto' else
               'окно стоит: лимит учётки (неделя 100 %) — задача без исполнителя' if tek['sostoyanie'] == 'limit_ned' else
               f"окно занято другой задачей ({tek['zadacha']})" if tek['zadacha'] else 'окно без номера задачи')
        out.append(f'{zad} (в реестре {otkryt[zad]} %) без окна {mn} мин: последний брал {m} — {gde}; назначение не подтверждено — порог {por} мин{ten}')
    return out


def net_zadachi(c, v, now, rezh):
    """Окно в ходе или ждёт ввода, а задачи у него нет → ОДНА строка директору, причина названа верно (п. 4 плана, Astra: «нет поручения», «бриф без Z» и «история неполна»
    были одной тревогой — в ночь 22→23.12 «нет Z» в 33 из 63 строк, три утренних «задача не видна» — пропущенное начало записи):
      • история неполна — поручение раньше прочитанной записи (propusk) или записи разговора нет (net_zapisi): задачу по записи не определить, это НЕ свойство брифа;
      • нет поручения — запись прочитана целиком, а брифа и слова директора в ней нет;
      • бриф без Z — бриф или слово директора есть, номера Z в шапке нет (P-071: первая строка «[рабочий N машина] Z… · фаза»).
    Повтор — раз на сессию окна; бриф без Z — раз на конкретный бриф (время поручения в ключе): второй бриф в том же окне — новая строка, тот же — тишина.
    Ключ тревоги (вид, окно, сессия[, бриф], режим) расходует тот, кто увидел первым (сторож) — директору обход его отдаёт из storozh.jsonl (dostavka_storozha). → строка | None."""
    m, sid, osn = v['mashina'], v['sessiya'] or '', v['osnovanie']
    obekt = f"{m}/{v['panel']}/{sid}"
    pre = f"{m} · {v['okno']} — "
    if osn == 'propusk':
        vid, tekst = 'istoriya_nepolna', 'история неполна: поручение раньше прочитанной записи — задачу по записи определить нельзя'
    elif osn == 'net_zapisi':
        vid, tekst = 'istoriya_nepolna', 'история неполна: записи разговора нет — задачу определить нельзя'
    elif osn == 'net_nomera':
        r = c.execute('SELECT ts, vid FROM porucheniya WHERE mashina=? AND sessiya=? ORDER BY ts DESC LIMIT 1', (m, sid)).fetchone() or ('', 'brif')
        obekt += f'/{r[0]}'
        chto = 'бриф' if r[1] == 'brif' else 'слово директора'
        hhmm = f' от {r[0][11:16]}' if len(r[0]) >= 16 and r[0][10:11] == 'T' else ''
        vid, tekst = 'brif_bez_z', f'{chto}{hhmm} без номера Z (P-071: первая строка «[рабочий N машина] Z… · фаза»), а прежней задачи у окна нет'
    else:
        vid, tekst = 'net_porucheniya', 'нет поручения: запись прочитана, ни брифа, ни слова директора с задачей в ней нет'
    return pre + tekst if trevoga(c, vid, obekt, 0, now, rezh) else None


def dostavka_storozha(c, zhurnal, now, uzhe):
    """Строки, что таймер записал в storozh.jsonl, а директору обход их не отдал: таймер расходует ключ тревоги первым, обход потом видит «уже было» (круг 4 Astra ВАЖНО).
    Курсор — байт файла (таблица kursor, только свой файл рабочих); старше суток не отдаём; строка, что обход уже несёт, — не повторяется."""
    if not os.path.isfile(zhurnal):
        return []
    poz = (c.execute("SELECT poz FROM kursor WHERE imya='storozh'").fetchone() or (0,))[0]
    if poz > os.path.getsize(zhurnal):
        poz = 0
    with open(zhurnal, 'rb') as f:
        f.seek(poz)
        data = f.read()
    konec = data.rfind(b'\n')
    if konec < 0:
        return []
    out, gran = [], (now - timedelta(hours=24)).isoformat(timespec='seconds')
    for ln in data[:konec + 1].split(b'\n'):
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(e, dict) or str(e.get('ts') or '') < gran:
            continue
        for s in e.get('stroki') or []:
            if s not in uzhe and s not in out:
                out.append(f"{s} · записано сторожем {str(e['ts'])[11:16]}")
    c.execute("INSERT OR REPLACE INTO kursor VALUES('storozh', ?)", (poz + konec + 1,))
    return out


def budilnik_vkl():
    """Журнал задач (budilnik_v1) — источник открытых задач и будильника: только при vkl; любая ошибка — «нет» (обход как был)."""
    try:
        import resheniya
        return resheniya.rezhimy().get('budilnik_v1', 'ten') == 'vkl'
    except Exception:  # noqa: BLE001
        return False


def zz_iz_zhurnala(d=None):
    """Открытые задачи из журнала задач в форме реестра (id, gde, pr<100) | None — журнал не начат или не читается (тогда реестр, как было)."""
    try:
        sys.path[:0] = [os.path.dirname(HERE)]
        import zhurnal_zadach as ZZ
        st, plohoj = ZZ.sostoyanie(d)
        if not st['z'] and not st['dt_h']:
            return None
        return [dict(id=z, gde='', pr=0) for z in ZZ.spisok_ploskij(st)]
    except Exception:  # noqa: BLE001
        return None


ZHIVYE_ZZ = ('NAZNACHENA', 'PRINYAL', 'HOD', 'ZHDU', 'SDAL', 'STOP', 'PAUZA')


def iz_zhurnala_naznach(naznach_okon, hod_sob, d=None):
    """(naznach, hod) для сводки из журнала задач: {Z: {машина: 1}} по полю окна живых задач журнала, ход — время последнего события Z в журнале
    (новее из журнала и событий рабочего); Z, которых в журнале нет совсем, — как в окнах. Z журнала, живая и с окнами в снимках (Z76-n31) — ОБЪЕДИНЕНИЕ:
    машина журнала ≥ 1 плюс окна этой Z на других машинах, по машине max(журнал, окна) (журнал знает одно окно задачи, а красят несколько).
    Журнал не начат/не читается — аргументы как были."""
    try:
        sys.path[:0] = [os.path.dirname(HERE)]
        import zhurnal_zadach as ZZ
        st, _ = ZZ.sostoyanie(d)
        if not st['z'] and not st['dt_h']:
            return naznach_okon, hod_sob
        naz = {z: {zs['okno'].split('/')[0]: 1} for z, zs in st['z'].items() if zs['status'] in ZHIVYE_ZZ and zs['okno'] and '/' in zs['okno']}
        for z, v in naznach_okon.items():
            if z not in st['z']:
                naz[z] = v
            elif z in naz:                                                          # Z76-n31: Z журнала — объединение: машина журнала ≥ 1 + окна этой Z на других машинах; по машине — max(журнал, окна)
                naz[z] = {m: max(naz[z].get(m, 0), v.get(m, 0)) for m in {*naz[z], *v}}
        hod = dict(hod_sob)
        for z, zs in st['z'].items():
            osvobozhdena = zs['status'] == 'OCHERED' and zs['prover_do']          # Z104 п. 3: ОСВОБОДИЛ (проверка до …) — тоже ход, иначе «стоит N ч» по окну рабочего
            if (z in naz or osvobozhdena) and zs['ts']:
                try:
                    if z not in hod or dt(zs['ts']) > dt(hod[z]):                  # форматы времени разные — сравниваем моментами, не строками
                        hod[z] = zs['ts']
                except (TypeError, ValueError):
                    pass
        return naz, hod
    except Exception:  # noqa: BLE001
        return naznach_okon, hod_sob


def utro_dlya_svodki(ad2, env=None):
    """Строки директору в сводку: тревоги журнала задач без квитанции 60 мин (epizody.utro_stroki) ТОЛЬКО текущего режима budilnik_v1.
    Файла/таблицы нет, режим off или любой сбой — [] (выпуск не срывается)."""
    try:
        p = put(ad2, env)
        if not os.path.isfile(p):
            return []
        import epizody
        c = sqlite3.connect(f'file:{p}?mode=ro', uri=True)
        try:
            return epizody.utro_stroki(c)
        finally:
            c.close()
    except Exception:  # noqa: BLE001
        return []


def obhod(ad2, now, *, otvety=None, rabochie=None, rezh=None, esli_staree=None, srok=UZEL_SROK_S, zhdat_s=90, povtor_min=None, dostavit=False):
    """Шаг обхода/сторожа: снимок → свой файл; сторожа → строки директору. Основную базу не пишет.
    zhdat_s — сколько ждать замка (сторож — 0: занято — пропускает минуту); povtor_min — строку, показанную за это время, не повторять."""
    rezh = rezh or rezhim()
    if rezh == 'off':
        return dict(rezhim='off', stroki=[])
    ts = now.isoformat(timespec='seconds')
    ten = '' if rezh == 'vkl' else ' [тень: не отправлено]'
    p = rabochie or put(ad2)
    z = zamok(p, zhdat_s)
    if z is None:
        return dict(rezhim=rezh, zanyato=True, stroki=[])
    c = otkryt(p)
    try:
        with c:
            posl = c.execute('SELECT max(ts) FROM mashiny').fetchone()[0]
            oprosheno = otvety is not None or esli_staree is None or not posl or (now - dt(posl)).total_seconds() > esli_staree * 60
            novyh, stroki, sost_l, zz = 0, [], [], []          # stroki — пороги (уникальны по ключу тревоги); sost_l — строки состояния (повторяются, глушатся по тексту)
            if oprosheno:
                if otvety is None:
                    import nablyudeniya as nab
                    otvety = snimok(pozicii(c, [m for m, _ in nab.MASHINY]), srok=srok)
                zz = chitat_reestr(ad2)
                novyh, osh = zapisat(c, ts, otvety, papki_reestra(zz))
                sost_l += [(x, povtor_min) for x in osh]
                c.execute('DELETE FROM snimki WHERE ts < ?', ((now - timedelta(days=HRANIT_DNEJ)).isoformat(timespec='seconds'),))
                c.execute('DELETE FROM trevogi WHERE ts < ?', ((now - timedelta(days=30)).isoformat(timespec='seconds'),))
            ved = vedomost(c)
            zhdut = vladelec_zhdyot(c, now)
            for obekt, _, mn in zhdut:
                for porog in ZHDYOT_MIN:
                    if mn >= porog and trevoga(c, 'vladelec', obekt, porog, now, rezh):
                        stroki.append(f'владелец ждёт ответа {mn} мин ({obekt}) — порог {porog} мин{ten}')
            rz = rab_zhdut(ved, now)
            for m, o, mn, zad, panel, s_ in rz:             # 5/15/30/60/180 мин, дальше раз в 3 ч; после перерыва — только старший новый порог (круг 4 Astra Б)
                por = eskalaciya(c, 'rabochij', f'{m}/{panel}/{s_}', porogi(mn, ZHDYOT_PORYADOK, ZHDYOT_SHAG), now, rezh)
                if por:
                    stroki.append(f'{m} · {o} ждёт директора {mn} мин' + (f' ({zad})' if zad else '') + f' — порог {por} мин{ten}')
            stroki += prostoi_stroki(c, ved, now, rezh, ten)
            if oprosheno:
                zb = (zz_iz_zhurnala() if budilnik_vkl() else None)      # при budilnik_v1=vkl «открыта ли задача» — по журналу (план v2.2 § 1), иначе по реестру
                stroki += zadachi_bez_okna(c, zz if zb is None else zb, ved, now, rezh, ten)
                # прочиталось (журнал, пусть и пустой, либо непустой реестр) — множество открытых, в том числе ПУСТОЕ («открытых нет вовсе» ≠ «не знаем»);
                # реестр при сбое отдаёт [] — это «не прочиталось»: None, свободных по нему не определяем (приёмка r7 п. 1)
                prochitano = zb is not None or bool(zz)
                otkrytye = {z['id'] for z in (zz if zb is None else zb) if z.get('pr') is not None and z['pr'] < 100} if prochitano else None
            else:
                otkrytye = None
            import svobodnye                                           # Z137 (б)+(в): свободные без задачи с 5-й минуты, постоянное начало, повтор и советник с 10-й, сверка тревог
            stroki += svobodnye.stroki(c, ved, now, rezh, ten, otkrytye=otkrytye, sovetniku=svobodnye.dostavit_sovetniku if rezh == 'vkl' else None)
            teni = schet_teni(c, (now - timedelta(hours=24)).isoformat(timespec='seconds'))
            sost = {}
            for v in ved:
                sost[v['sostoyanie']] = sost.get(v['sostoyanie'], 0) + 1
                if not oprosheno:
                    continue
                if v['sostoyanie'] in ('dialog', 'limit', 'limit_ned', 'kontekst', 'oplata', 'propalo', 'uzel', 'ne_vidno'):
                    sost_l.append((f"{v['mashina']} · {v['okno']} — {IMENA[v['sostoyanie']]}" + (f" ({v['zadacha']})" if v['zadacha'] else ''), povtor_min))
                elif v['sostoyanie'] in ('zanyat', 'zhdyot') and not v['zadacha']:
                    x = net_zadachi(c, v, now, rezh)           # три РАЗНЫЕ тревоги, каждая — раз на сессию (бриф без Z — раз на конкретный бриф); п. 4 плана «простой и проблемы суток»
                    if x:
                        stroki.append(x + ten)
            if povtor_min is not None:                         # сторож: та же строка состояния каждую минуту — не дописывать (круг 3 Б4); пороги сюда не входят (Д, круг 4)
                c.execute('DELETE FROM pokazano WHERE ts < ?', ((now - timedelta(minutes=povtor_min)).isoformat(timespec='seconds'),))
                for x, okno_min in sost_l:
                    r_ = c.execute('SELECT ts FROM pokazano WHERE stroka=?', (x,)).fetchone()
                    if r_ and dt(r_[0]) >= now - timedelta(minutes=okno_min):
                        continue
                    c.execute('INSERT OR REPLACE INTO pokazano VALUES(?,?)', (x, ts))
                    stroki.append(x)
            else:
                stroki += [x for x, _ in sost_l]
            if dostavit and not budilnik_vkl():                # обход директора: что таймер записал в storozh.jsonl и директору ещё не отдано (круг 4 Astra ВАЖНО);
                # при budilnik_v1=vkl эти строки идут эпизодами будильника (epizody.perenos_storozha) — обход их не дублирует
                stroki += dostavka_storozha(c, os.path.join(os.path.dirname(p), 'storozh.jsonl'), now, set(stroki))
        sv_sp = svobodnye.spisok(c, now)                                      # в этом же обходе: now обхода, не часы
        return dict(rezhim=rezh, oprosheno=oprosheno, okon=len(ved), sostoyaniya=sost, novyh_sobytij=novyh, vladelec_zhdut=len(zhdut),
                    vladelec_starejshee_min=(zhdut[0][2] if zhdut else 0), rabochie_zhdut=len(rz), ten_sutki=teni, stroki=stroki,
                    svobodnye=sv_sp, svobodnye_svodka=svobodnye.svodka_stroka(sv_sp, now))
    finally:
        c.close()
        z.close()


def vid_tekst(c):
    return [f"{v['mashina']} · {v['okno']} — {IMENA.get(v['sostoyanie'], v['sostoyanie'])}" + (f" · {v['zadacha']}" if v['zadacha'] else '')
            + (' (по прежнему поручению)' if v['osnovanie'] == 'prezhnee' else '') + (f" · ждёт директора с {v['zhdyot_s'][11:16]}" if v['zhdyot_s'] else '')
            + f" ({v['ts'][11:16]})" for v in vedomost(c)]


def storozh(ad2, now, zhurnal=None):
    """Таймер раз в минуту: obhod; в журнал storozh.jsonl рядом — только когда есть строки (тревоги, ошибки чтения)."""
    r = obhod(ad2, now, srok=40, zhdat_s=0, povtor_min=60)       # таймер даёт ходу 58 с; занято шагом обхода — минуту пропускаем
    if r.get('stroki'):
        p = zhurnal or os.path.join(os.path.dirname(put(ad2)), 'storozh.jsonl')
        with open(p, 'a', encoding='utf-8') as f:
            f.write(json.dumps(dict(ts=now.isoformat(timespec='seconds'), **r), ensure_ascii=False) + '\n')
    return r


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    sub = a.add_subparsers(dest='cmd', required=True)
    o = sub.add_parser('obhod'); o.add_argument('db'); o.add_argument('--slot'); o.add_argument('--esli-staree', type=float)
    s_ = sub.add_parser('storozh'); s_.add_argument('db')
    v = sub.add_parser('vid'); v.add_argument('--rabochie')
    x = a.parse_args()
    if x.cmd == 'obhod':
        now = dt(x.slot) if x.slot else datetime.now(timezone.utc)
        print(json.dumps(obhod(x.db, now, esli_staree=x.esli_staree, dostavit=True), ensure_ascii=False))
    elif x.cmd == 'storozh':
        try:                                                # Z140: отпечаток выпуска, на котором идёт сторож (сверка ad2-version-check); не записался — сторож работает
            import otpechatok
            otpechatok.zapisat('storozh')
        except Exception as e:  # noqa: BLE001
            print(f'otpechatok: {type(e).__name__}: {e}'[:200], file=sys.stderr)
        storozh(x.db, datetime.now(timezone.utc))
    else:
        cc = otkryt(x.rabochie or put())
        print('\n'.join(vid_tekst(cc)) or 'снимков нет')
