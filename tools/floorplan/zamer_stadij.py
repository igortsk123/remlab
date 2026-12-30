#!/usr/bin/env python3
"""Замер «стадия → секунды» по каждому заданию /try (Z183-zamer, цель №5 «скорость — только по замеру, не на глаз»; задание ведущего №5 r12, 30.12).

ЗАЧЕМ. План на стенде строится 6–8 минут, но что именно занимает эти минуты — не знали: времена стадий лежали в четырёх разных местах и нигде вместе.
Теперь воркер и конвейер дописывают по строке «стадия, начало, конец, секунды» в `zamer.jsonl` В ПАПКЕ ЗАДАНИЯ (рядом с `pipeline.log`, `stage`, `result.json`);
этот скрипт собирает из неё и из того, что уже писалось раньше, ОДНУ таблицу «стадия | сек | доля» по заданию и медиану по N заданий. Ни сети, ни сервера, ни платных вызовов.

ОТКУДА БЕРУТСЯ ВРЕМЕНА (группа в таблице):
  • `stage`    — стадии воркера (raster, labels, walls, verify, redraw, export…): смена файла `<папка>/stage`, пишет `Heartbeat.run` в `zamer.jsonl` (начало, конец, секунды);
  • `konveyer` — процессы конвейера (`pipeline`, `living`, `bedrooms`, `bundle-<n>-<метка>` — сборка версии тура с ракурсами): пишет `conveyor._stage` в `zamer.jsonl`;
  • `shagi`    — секунды шагов чтения плана (подписи, таблица, агент, толщина, проёмы…) из строки `[try_etazhi] время шагов: {…}` в `pipeline.log` (были и раньше; ВЛОЖЕНЫ в stage);
  • `zhurnal`  — старые задания без `zamer.jsonl`: строка `conveyor <id>: итог: …, время {…}` из ЖУРНАЛА ВОРКЕРА (`--zhurnal`) — living_s, bedrooms_s, v1_s, fon_s, total_s;
  • `ozhidanie` — ОЖИДАНИЕ, не работа (Z183-zamer2): очередь тяжёлых — `heavy-slot-agent`, `heavy-slot-walls`, `heavy-slot-polnyj` (try_etazhi, pipeline, try_polnyj), `heavy-slot-trial-<…>` (trial_demo), `heavy-slot-cams`
                  (ракурсы bundle-N); пишет `ozhidanie_slota` в момент ПОЛУЧЕНИЯ слота, отказ очереди (SlotTimeout) — строкой с `prichina`; дочерние процессы — через `ZAMER_DIR` (ставит conveyor._stage);
                  ожидание фона (`ozhidanie_fona` из «времени шагов»); очередь задания на сервере (`--api`: queued → старт первой стадии; повторные queued после возврата в очередь не считаются);
                  слот из «времени шагов» берётся ТОЛЬКО сверх строк агента/стен (попытка без строки замера не теряется, двойного счёта нет); ожидание > «всего» не зажимается — пометка «!»;
                  итог «работа / ожидание / всего» — строкой в конце таблицы и медианой по N заданиям. НЕ измеряется: готовность кадров тура (метку пишет сервис кадров), ожидание ответа нейросети внутри агента (это его работа);
  • `server`   — ответ `GET /api/trial/<id>` (`--api файл.json`): `stages=[{stage, at}]` — момент старта стадии на сервере, конец стадии = старт следующей.
Доля — от общего времени задания: сумма по попыткам (для каждой папки `aN-…` — размах от первого начала до последнего конца её записей); разрыв без записей дольше PAUZA_FAZ_S (120 с — человек
жмёт «Далее» между фазами komnaty и build в одной папке) в «всего» НЕ входит и показывается строкой «пауза … — не считается»; паузы между попытками тоже не считаются. Нет `zamer.jsonl` — от
createdAt до finishedAt из `--api`, потом `total_s` из журнала; нет и этого — `-`. Группы вложены друг в друга (шаги чтения идут внутри `labels`, процессы конвейера — внутри стадий), поэтому
доли РАЗНЫХ групп не складываются в 100 %. Итоги-ключи (`vsego_processa`, `faza`, `total_s`) — не шаги и в таблицу строкой не попадают.
СТАДИЯ, ОБОРВАННАЯ ПОСРЕДИ (воркер убит SIGKILL, перезапуск): строка-«начало» пишется сразу (`konec: null`), закрывающая — при смене; без закрывающей стадия считается ОТКРЫТОЙ: конец = последняя
отметка времени в папке (конец записей замера или mtime любого файла папки), в таблице — строка «⚠ не закрыта».
ГРАНИЦА СТАДИИ — mtime файла `stage` (момент смены), не «когда цикл заметил». ОГРАНИЧЕНИЯ: стадии короче опроса (stage_poll_s, 0,25 с) и промежуточные между двумя опросами не видны; в первые доли секунды
повторной фазы в той же папке (prior) может мелькнуть старое значение файла `stage`; очередь задания (createdAt→claim) воркер не знает — только `--api`.

Запуск (по папке задания воркера; у стенда она закрыта для pakar — читает тот, у кого есть доступ, см. отчёт Z183-zamer):
  python tools/floorplan/zamer_stadij.py <папка задания> [<папка> …] [--zhurnal worker.log] [--api otvet.json] [--json]
  с несколькими папками — таблица по каждой и медиана по N заданиям. Папка задания — та, что содержит `aN-ЧЧММСС/` (попытки); берутся файлы и самой папки, и подпапок первого уровня.
Запись (`zapisat`) НИКОГДА не бросает исключение и не меняет поведение конвейера. Атомарность строк (O_APPEND + один write) рассчитана на ЛОКАЛЬНУЮ файловую систему: на sshfs/NFS
не гарантируется — рабочие папки воркеров лежат на локальном диске, замер там не включать."""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import statistics
import sys
import time

FILE = 'zamer.jsonl'
PAUZA_FAZ_S = 120.0                                         # разрыв без записей длиннее — не работа (человек между фазами), в «всего» не входит
NE_SHAGI = ('faza', 'vsego_processa', 'total_s')           # итоги и подписи в «времени шагов» / итоге журнала — не шаги
PAPKA_POPYTKI = re.compile(r'^[aro]\d+-')                    # aN-ЧЧММСС (попытка), rN-… (пересборка), oN-… (правка областью); остальные подпапки (копии логов) не читаем
JID_POPYTKA = re.compile(r'^a\d+-\d{6}$')
VREMYA_SHAGOV = re.compile(r'время шагов:\s*(\{.*\})\s*$')
ITOG_ZHURNALA = re.compile(r'conveyor\s+(\S+):\s+итог:.*?время\s+(\{.*?\})')
GRUPPY = ('stage', 'konveyer', 'shagi', 'zhurnal', 'server', 'ozhidanie')
GRUPPA_TEXT = {'stage': 'стадии воркера (смена `stage`)', 'konveyer': 'процессы конвейера', 'shagi': 'шаги чтения плана (pipeline.log, вложены в стадии)',
               'zhurnal': 'итог конвейера из журнала воркера (старые задания)', 'server': 'стадии на сервере (GET /api/trial/<id>, старт → старт)',
               'ozhidanie': 'ОЖИДАНИЕ (не работа): очередь тяжёлых, ждём фон, очередь задания на сервере (секунды слота и фона — те же, что в [shagi]: группы не складывать)'}
# Z183-zamer2: шаги чтения плана из «время шагов», которые на самом деле ожидание (нет `ozhidanie:*` в zamer.jsonl — берём отсюда, старые задания тоже)
OZHIDANIE_IZ_SHAGOV = {'slot_wait': 'heavy-slot (очередь тяжёлых)', 'ozhidanie_fona': 'фон (ждём мебель по ответу нейросети)'}
OCHERED_SERVER = 'ochered-zadaniya (сервер: queued → старт)'
SLOT_V_SHAGAH = ('heavy-slot-agent', 'heavy-slot-walls')      # эти два слота уже входят в `slot_wait` «времени шагов» (agent — try_etazhi, walls — pipeline)


# ── запись (зовут воркер и конвейер) ───────────────────────────────────────────────────────────────────────────────────

def zapisat(papka, stadiya: str, nachalo: float, konec: float | None = None, **dop) -> None:
    """Дописать строку {stadiya, nachalo, konec, sek[, …]} в `<папка>/zamer.jsonl` (время — epoch-секунды). Одна строка — одним write (режим добавления): строки
    двух потоков не перемешиваются. Любая ошибка (нет папки, диск, не число) глотается: замер не должен уронить задание."""
    try:
        konec = time.time() if konec is None else konec
        rec = {'stadiya': str(stadiya), 'nachalo': round(float(nachalo), 2), 'konec': round(float(konec), 2), 'sek': round(max(0.0, float(konec) - float(nachalo)), 1)}
        for k, v in dop.items():
            if v is not None:
                rec[k] = v
        _dopisat(papka, rec)
    except Exception:  # noqa: BLE001
        pass


def zapisat_nachalo(papka, stadiya: str, nachalo: float) -> None:
    """Строка-«начало» стадии сразу при её старте (`konec: null`): воркер убит посреди стадии — стадия не пропадёт (читатель считает её открытой). Закрывающая `zapisat` с тем же `nachalo` её заменяет."""
    try:
        _dopisat(papka, {'stadiya': str(stadiya), 'nachalo': round(float(nachalo), 2), 'konec': None, 'sek': 0.0, 'otkryta': True})
    except Exception:  # noqa: BLE001
        pass


def _dopisat(papka, rec: dict) -> None:
    data = (json.dumps(rec, ensure_ascii=False) + '\n').encode('utf-8')
    fd = os.open(os.path.join(str(papka), FILE), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def zapisat_ozhidanie(papka, chto: str, waited_s, konec: float | None = None, **dop) -> None:
    """Z183-zamer2: ожидание, которое только что кончилось (очередь тяжёлых и т. п.): строка `ozhidanie:<что>` с началом = конец − waited_s. Меньше 0,05 с — не пишем (шум). Не бросает."""
    try:
        w = float(waited_s or 0.0)
        if w < 0.05:
            return
        konec = time.time() if konec is None else float(konec)
        zapisat(papka, f'ozhidanie:{chto}', konec - w, konec, **dop)
    except Exception:  # noqa: BLE001
        pass


def zapisat_ozhidanie_env(chto: str, waited_s) -> None:
    """То же для дочернего процесса конвейера: папка задания — из `ZAMER_DIR` (ставит `conveyor._stage`); нет переменной — ничего."""
    d = os.environ.get('ZAMER_DIR')
    if d:
        zapisat_ozhidanie(d, chto, waited_s)


@contextlib.contextmanager
def ozhidanie_slota(papka, chto: str, cm):
    """Обёртка вокруг менеджера очереди (`heavy_slot(...)`): `with ozhidanie_slota(папка, 'heavy-slot-walls', slot) as info:` ведёт себя как `with slot as info:`, а ожидание пишет строкой
    `ozhidanie:<chto>` в момент ПОЛУЧЕНИЯ слота (начало = конец − waited_s: положение на оси времени верное). Отказ очереди (`SlotTimeout` — самое долгое ожидание, до 15 мин) — строка с
    `prichina=<имя исключения>` и временем от входа до отказа; исключение идёт дальше как было. `papka=None` — из `ZAMER_DIR` (дочерний процесс конвейера); нет и её — только `cm`. Запись не бросает."""
    t0 = time.time()
    voshli = False

    def pisat(w, **dop):
        try:
            kuda = papka or os.environ.get('ZAMER_DIR')
            if kuda:
                zapisat_ozhidanie(kuda, chto, w, **dop)
        except Exception:  # noqa: BLE001
            pass
    try:
        with cm as info:
            voshli = True
            w = info.get('waited_s') if isinstance(info, dict) else None
            pisat(time.time() - t0 if w is None else w)
            yield info
    except BaseException as e:
        if not voshli:
            pisat(time.time() - t0, prichina=type(e).__name__)
        raise


# ── чтение ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _papki(papka: str) -> list:
    """Сама папка и подпапки первого уровня — только попытки/пересборки (`aN-…`, `rN-…`, `oN-…`): копия `pipeline.log` в другой подпапке не считается дважды."""
    out = [papka]
    try:
        out += sorted(os.path.join(papka, d) for d in os.listdir(papka) if PAPKA_POPYTKI.match(d) and os.path.isdir(os.path.join(papka, d)))
    except OSError:
        pass
    return out


def _posledn_metka(d: str, zakryto: list) -> float:
    """Последняя отметка времени папки: конец записей замера или mtime любого её файла (лог, `stage`, сам `zamer.jsonl`) — до неё считается открытая стадия."""
    t = max([k for k in zakryto if isinstance(k, (int, float))] or [0.0])
    try:
        for e in os.scandir(d):
            if e.is_file():
                t = max(t, e.stat().st_mtime)
    except OSError:
        pass
    return t


def chitat_zamer(papka: str) -> list:
    """Записи замера всех папок задания. Строка-«начало» (`konec: null`) без закрывающей с тем же (стадия, начало) — ОТКРЫТАЯ: конец = `_posledn_metka`, `otkryta: True`. У каждой записи `_papka`."""
    recs = []
    for d in _papki(papka):
        p = os.path.join(d, FILE)
        if not os.path.isfile(p):
            continue
        syrye = []
        for ln in open(p, encoding='utf-8', errors='replace'):
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if isinstance(r, dict) and 'stadiya' in r and isinstance(r.get('sek'), (int, float)):
                syrye.append(r)
        zakryt = {(r['stadiya'], r.get('nachalo')) for r in syrye if r.get('konec') is not None}
        konci = [r.get('konec') for r in syrye]
        for r in syrye:
            if r.get('konec') is None:
                if (r['stadiya'], r.get('nachalo')) in zakryt or not isinstance(r.get('nachalo'), (int, float)):
                    continue
                k = max(_posledn_metka(d, konci), r['nachalo'])
                r = {**r, 'konec': k, 'sek': round(k - r['nachalo'], 1), 'otkryta': True}
            recs.append({**r, '_papka': d})
    return recs


def chitat_shagi(papka: str) -> dict:
    """Секунды шагов из строк `время шагов: {…}` всех `pipeline.log` (повторные прогоны суммируются); `faza`, `vsego_processa` и None — не шаги."""
    out: dict = {}
    for d in _papki(papka):
        p = os.path.join(d, 'pipeline.log')
        if not os.path.isfile(p):
            continue
        for ln in open(p, encoding='utf-8', errors='replace'):
            m = VREMYA_SHAGOV.search(ln)
            if not m:
                continue
            try:
                j = json.loads(m.group(1))
            except ValueError:
                continue
            for k, v in j.items():
                if k in NE_SHAGI or isinstance(v, bool) or not isinstance(v, (int, float)):
                    continue
                out[k] = round(out.get(k, 0.0) + float(v), 1)
    return out


def chitat_zhurnal(path: str, jid: str | None) -> dict:
    """Итог конвейера из журнала воркера: последняя строка `conveyor <jid>: итог: …, время {json}` (jid не задан — любая последняя)."""
    last: dict = {}
    for ln in open(path, encoding='utf-8', errors='replace'):
        m = ITOG_ZHURNALA.search(ln)
        if not m or (jid and m.group(1) != jid):
            continue
        try:
            last = {k: float(v) for k, v in json.loads(m.group(2)).items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
        except ValueError:
            continue
    return last


def _iso(s) -> float | None:
    try:
        from datetime import datetime
        return datetime.fromisoformat(str(s).replace('Z', '+00:00')).timestamp()
    except (ValueError, TypeError):
        return None


def chitat_api(path: str) -> tuple:
    """(стадии [(имя, сек)], общее время или None) из JSON ответа /api/trial/<id>: сек стадии = старт следующей − свой старт; последняя (done) — без длительности."""
    try:
        j = json.load(open(path, encoding='utf-8'))
    except ValueError as e:
        raise ValueError(f'--api: {path} — не JSON ({e})') from None
    j = j.get('job', j) if isinstance(j, dict) else {}
    st = [(s.get('stage'), _iso(s.get('at'))) for s in (j.get('stages') or []) if isinstance(s, dict)]
    rows = [(a[0], round(b[1] - a[1], 1)) for a, b in zip(st, st[1:]) if a[1] is not None and b[1] is not None and a[0]]
    c, f = _iso(j.get('createdAt')), _iso(j.get('finishedAt'))
    return rows, (round(f - c, 1) if c is not None and f is not None else None)


# ── свод ───────────────────────────────────────────────────────────────────────────────────────────────────────────────

def razmah(recs: list) -> tuple:
    """(всего, пауза между фазами, пауза между попытками): «всего» — сумма по папкам-попыткам; в каждой — размах объединения интервалов БЕЗ разрывов длиннее PAUZA_FAZ_S (они — в паузу между фазами)."""
    po_papkam: dict = {}
    for r in recs:
        if isinstance(r.get('nachalo'), (int, float)) and isinstance(r.get('konec'), (int, float)):
            po_papkam.setdefault(r.get('_papka'), []).append((float(r['nachalo']), float(r['konec'])))
    vsego, pauza_faz, spany = 0.0, 0.0, []
    for iv in po_papkam.values():
        iv.sort()
        start, kraj, bolshie = iv[0][0], iv[0][1], 0.0
        for a, b in iv[1:]:
            if a - kraj > PAUZA_FAZ_S:
                bolshie += a - kraj
            kraj = max(kraj, b)
        vsego += kraj - start - bolshie
        pauza_faz += bolshie
        spany.append((start, kraj))
    spany.sort()
    pauza_popytok = sum(max(0.0, b[0] - a[1]) for a, b in zip(spany, spany[1:]))
    return round(vsego, 1), round(pauza_faz, 1), round(pauza_popytok, 1)


def svod(papka: str, zhurnal: str | None = None, api: str | None = None) -> dict:
    """{'imya', 'obshchee' (сек или None), 'stroki': {(группа, стадия): сек}, 'pauza_faz', 'pauza_popytok', 'otkrytye'} по одному заданию."""
    stroki: dict = {}
    pauza_faz = pauza_popytok = 0.0
    otkrytye: list = []
    zh_total = None

    def add(g, name, sek):
        stroki[(g, name)] = round(stroki.get((g, name), 0.0) + float(sek), 1)
    recs = chitat_zamer(papka)
    for r in recs:
        name = str(r['stadiya'])
        g, _, short = name.partition(':')
        if g not in ('stage', 'konveyer', 'ozhidanie') or not short:
            g, short = 'konveyer', name
        add(g, short, r['sek'])
        if r.get('otkryta'):
            otkrytye.append((f'{g}:{short}', r['sek']))
    obshchee = None
    iz_zamera = False
    if recs:
        vsego, pauza_faz, pauza_popytok = razmah(recs)
        if any(isinstance(r.get('nachalo'), (int, float)) and isinstance(r.get('konec'), (int, float)) for r in recs):
            obshchee = vsego
            iz_zamera = True
    shagi = chitat_shagi(papka)
    for k, v in shagi.items():
        add('shagi', k, v)
    own = sum(v for (g, n), v in stroki.items() if g == 'ozhidanie' and n in SLOT_V_SHAGAH)
    for k, nm in OZHIDANIE_IZ_SHAGOV.items():                 # ожидание из «времени шагов»: слот — только то, чего нет в строках замера (попытка без строки; иначе двойной счёт), фон — всегда
        v = round((shagi.get(k) or 0.0) - (own if k == 'slot_wait' else 0.0), 1)
        if v > 0.05:
            add('ozhidanie', nm, v)
    ochered = 0.0
    if zhurnal and not any(g == 'konveyer' for g, _ in stroki):          # старые задания: конвейер только строкой журнала воркера
        for k, v in chitat_zhurnal(zhurnal, os.path.basename(os.path.normpath(papka))).items():
            if k in NE_SHAGI:                                       # total_s — итог процесса, не слагаемое: идёт в «всего», а не строкой
                zh_total = v
                continue
            add('zhurnal', k, v)
    if api:
        rows, total = chitat_api(api)
        for name, sek in rows:
            add('server', name, sek)
        if rows and rows[0][0] == 'queued' and rows[0][1] > 0:     # очередь задания на сервере: createdAt → старт первой стадии воркера
            ochered = rows[0][1]
            add('ozhidanie', OCHERED_SERVER, ochered)
        if obshchee is None:
            obshchee = total
        elif iz_zamera and ochered:
            obshchee = round(obshchee + ochered, 1)                # время воркера + очередь до него (в zamer.jsonl её нет: воркер createdAt не знает)
    if obshchee is None and zh_total:
        obshchee = zh_total
    if obshchee is None and any(g == 'stage' for g, _ in stroki):
        obshchee = round(sum(v for (g, _), v in stroki.items() if g == 'stage'), 1)
    ozh = round(sum(v for (g, _), v in stroki.items() if g == 'ozhidanie'), 1)
    itog = None
    if obshchee:
        itog = {'rabota': round(max(0.0, obshchee - ozh), 1), 'ozhidanie': ozh, 'vsego': obshchee}      # ожидание НЕ зажимаем: больше «всего» — двойной счёт или пересечения, пометка ниже
        if ozh > obshchee + 0.05:
            itog['proverit'] = True
    return {'imya': os.path.basename(os.path.normpath(papka)) or papka, 'obshchee': obshchee, 'stroki': stroki, 'itog': itog,
            'pauza_faz': pauza_faz, 'pauza_popytok': pauza_popytok, 'otkrytye': otkrytye}


def _dolya(sek, obshchee) -> str:
    return f'{100.0 * sek / obshchee:.0f} %' if obshchee else '-'


def tablica(s: dict) -> str:
    """Текст «стадия | сек | доля» по одному заданию, по группам; внутри группы — по убыванию секунд."""
    out = [f'Задание {s["imya"]}: всего {s["obshchee"]} с' if s['obshchee'] else f'Задание {s["imya"]}: общее время неизвестно']
    if s.get('pauza_faz'):
        out.append(f'  пауза между фазами {s["pauza_faz"]:.0f} с — не считается (разрыв без записей дольше {PAUZA_FAZ_S:.0f} с)')
    if s.get('pauza_popytok'):
        out.append(f'  пауза между попытками {s["pauza_popytok"]:.0f} с — не считается')
    for n, v in s.get('otkrytye') or []:
        out.append(f'  ⚠ не закрыта: {n} — {v:.0f} с до последней записи в папке (воркер остановлен посреди стадии или задание ещё идёт)')
    for g in GRUPPY:
        rows = sorted(((n, v) for (gg, n), v in s['stroki'].items() if gg == g), key=lambda x: -x[1])
        if not rows:
            continue
        out.append(f'  [{g}] {GRUPPA_TEXT[g]}')
        w = max(len(n) for n, _ in rows)
        for n, v in rows:
            out.append(f'    {n:<{w}} | {v:>8.1f} | {_dolya(v, s["obshchee"]):>6}')
    if not any(x.startswith('  [') for x in out):
        out.append('  записей нет (ни zamer.jsonl, ни «время шагов» в pipeline.log)')
    t = s.get('itog')
    if t:
        out.append(f'  ИТОГО: работа {t["rabota"]:.1f} с ({_dolya(t["rabota"], t["vsego"])}) / ожидание {t["ozhidanie"]:.1f} с ({_dolya(t["ozhidanie"], t["vsego"])}) / всего {t["vsego"]:.1f} с')
    if t and t.get('proverit'):
        out.append('  ! ожидание больше «всего» — двойной счёт или пересекающиеся интервалы (параллельные ожидания), цифры проверь')
    return '\n'.join(out)


def mediana(svody: list) -> str:
    """Медиана секунд и доли по N заданиям: стадия берётся по заданиям, где она была (n — сколько таких)."""
    sek: dict = {}
    dol: dict = {}
    for s in svody:
        for key, v in s['stroki'].items():
            sek.setdefault(key, []).append(v)
            if s['obshchee']:
                dol.setdefault(key, []).append(100.0 * v / s['obshchee'])
    tot = [s['obshchee'] for s in svody if s['obshchee']]
    out = [f'Медиана по {len(svody)} заданиям' + (f': всего {statistics.median(tot):.1f} с (n={len(tot)})' if tot else '')]
    it = [s['itog'] for s in svody if s.get('itog')]
    if it:
        m = {k: statistics.median(x[k] for x in it) for k in ('rabota', 'ozhidanie', 'vsego')}
        dol_itog = {k: statistics.median(100.0 * x[k] / x['vsego'] for x in it) for k in ('rabota', 'ozhidanie')}         # медиана ДОЛЕЙ по заданиям (медианы секунд в сумме доли не дают); имя не `dol` — иначе затирает доли стадий (колонка «доля» была «-»)
        out.append(f'  ИТОГО (медиана, n={len(it)}): работа {m["rabota"]:.1f} с ({dol_itog["rabota"]:.0f} %) / ожидание {m["ozhidanie"]:.1f} с ({dol_itog["ozhidanie"]:.0f} %) / всего {m["vsego"]:.1f} с')
    for g in GRUPPY:
        rows = sorted(((n, vs) for (gg, n), vs in sek.items() if gg == g), key=lambda x: -statistics.median(x[1]))
        if not rows:
            continue
        out.append(f'  [{g}] {GRUPPA_TEXT[g]}')
        w = max(len(n) for n, _ in rows)
        out.append(f'    {"стадия":<{w}} | {"медиана":>8} | {"доля":>6} | {"мин":>7} | {"макс":>7} | n')
        for n, vs in rows:
            d = dol.get((g, n))
            out.append(f'    {n:<{w}} | {statistics.median(vs):>8.1f} | {(f"{statistics.median(d):.0f} %" if d else "-"):>6} | {min(vs):>7.1f} | {max(vs):>7.1f} | {len(vs)}')
    return '\n'.join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='Замер «стадия → секунды» по заданиям /try')
    ap.add_argument('papki', nargs='+', help='папка(и) задания воркера')
    ap.add_argument('--zhurnal', help='журнал воркера (для старых заданий без zamer.jsonl)')
    ap.add_argument('--api', help='JSON ответа GET /api/trial/<id> (только для одной папки)')
    ap.add_argument('--json', action='store_true', help='вывести свод JSON-ом')
    a = ap.parse_args(argv)
    if a.api and len(a.papki) != 1:
        print('--api — только для одной папки задания', file=sys.stderr)
        return 2
    svody = []
    for p in a.papki:
        if not os.path.isdir(p):
            print(f'нет папки {p}', file=sys.stderr)
            return 2
        if a.zhurnal and JID_POPYTKA.match(os.path.basename(os.path.normpath(p))):
            print(f'{p}: передана папка ПОПЫТКИ (aN-ЧЧММСС), нужна папка ЗАДАНИЯ (с номером задания в имени): журнал воркера ищет итог по номеру задания', file=sys.stderr)
            return 2
        try:
            svody.append(svod(p, a.zhurnal, a.api))
        except (OSError, ValueError) as e:
            print(f'ошибка чтения: {e}', file=sys.stderr)
            return 2
    if a.json:
        print(json.dumps([{'imya': s['imya'], 'obshchee': s['obshchee'], 'itog': s.get('itog'), 'pauza_faz': s['pauza_faz'], 'pauza_popytok': s['pauza_popytok'], 'otkrytye': s['otkrytye'],
                           'stroki': {f'{g}:{n}': v for (g, n), v in s['stroki'].items()}} for s in svody], ensure_ascii=False, indent=1))
        return 0
    for s in svody:
        print(tablica(s))
        print()
    if len(svody) > 1:
        print(mediana(svody))
    return 0


if __name__ == '__main__':
    sys.exit(main())
