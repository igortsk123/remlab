"""Правило замены плана при втором проходе /try (T-20261205-28; совет 256 § 3, план `try-knopka-peredelat-01`).

ЗАЧЕМ. Второй проход рисует план заново (вариант А пилота перерисовки) для листов, где нынешний план «нехороший». Новый план заменяет нынешний ТОЛЬКО при явной победе:
нынешний «нехороший» по В3, новый «хороший» по В3 (та же `horoshij.ocenka`, режим Д — не копия) И новый прошёл проверки, НЕ зависящие от чернил листа
(мерка В3 смотрит чернила — «лучше по мерке, хуже глазом» этой проверкой не поймать). Иначе остаётся нынешний: хуже, чем сейчас, не станет; на хороших ничего не меняем.

Проверки (пороги записаны ДО счёта на пилоте, не подбирались):
  1. комнат не меньше, чем у нынешнего (`komnat`);
  2. площади комнат против подписей листа (`area` комнаты — число с листа): средняя относительная ошибка не хуже нынешней + `PLOSHCHAD_DOPUSK`; подписи есть у нынешнего, у нового
     нет — не прошла; у нынешнего подписей нет — «неприменимо» (проходит);
  3. наружный контур замкнут: стены `kind=exterior` без висячих концов, ≥ 3 стен, одна связная петля (≥ `KONTUR_ODNA_DOLYA` длины в крупнейшей компоненте);
  4. вход есть (проём `d_entrance`);
  5. окна не потеряны: каждое окно нынешнего плана (центр на листе, px) имеет окно нового в пределах max(`OKNO_ROVNO_PX_MIN`, `OKNO_ROVNO_DOLYA` × ширины окна);
     доля покрытой ширины ≥ `OKNA_DOLYA_MIN`; нет привязки у нынешнего или нового — проверка не прошла (отказ при сомнении). Остекление лоджии/балкона — те же `window`.
  6. комнатность из объявления (`komnatnost_proverka`): жилых комнат нового плана = числу в объявлении; числа нет (нет текста, студия, не нашли, имена комнат не читаются) —
     «нет данных», НЕ провал.
Вход для второго прохода — `reshit(old, new, pravila, listing_text)` (интерфейс T-27, `try_vtoroj_prohod.pravilo_zameny`). Мерка ОДНА: В3 из `ocenit` (метка `mera: 'В3'`);
оценка без метки, не булево `horoshij` или без вида листа — «не заменён: нет оценки В3» (отказ при сомнении, совет 260 п. 1). Лист 3D и отсутствие привязки (`fit`) у нынешнего
или нового — отказ (п. 3). old/new = {'plan', 'ocenka': результат `ocenit`, 'fit', 'celostnost': [{'kod', …}]}, у old ещё 'klassy' ({id стены: класс нынешней мерки}) и необязательно 'kind'.
Ключ `zamena_po_listu` (совет 267, T-20261206-22; умолчание ВЫКЛ — решения побайтно как были): со старым сравниваем только то, что у старого подтверждено листом — комнаты (п. 1) судятся при эталонном нынешнем
(статус «легло» и место верно), окна (п. 5) — окна нынешнего, которых новый не закрыл своим окном, но рядом (snap_m) нет и стены нового, «неприменимы», площади (п. 2) — по подписям, общим для обоих планов (меньше трёх — «неприменимо»);
плюс замок `v3_ne_huzhe`: доля стен на линии нового не ниже нынешней.
Пороги — только `zamena.json`; из `pravila` читается лишь `komnat_obyavl` (п. 4). Таблица (`tablica.py`) и бой зовут одну функцию — `reshit` (п. 2).

Чистые функции (план, привязка, оценки → решение), на диск не пишут; `izmerit` запускает боевой путь замера (overlay_po_poisku снимка + мерка сечений) как сборка тура."""
from __future__ import annotations

import csv
import json
import math
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import horoshij as HOR  # noqa: E402
import os_po_secheniyam as OS  # noqa: E402

POROGI_PATH = HERE / 'zamena.json'
POROGI = json.loads(POROGI_PATH.read_text(encoding='utf-8'))          # пороги — в json, не в коде (записаны до счёта; `_why` там же)
PLOSHCHAD_DOPUSK = float(POROGI['ploshchad_dopusk'])    # разброс формы нового ≤ нынешнего + 2 п. п.
MASSHTAB_MIN, MASSHTAB_MAX = float(POROGI['masshtab_min']), float(POROGI['masshtab_max'])    # медиана отношений площадь/подпись нового плана
OKNA_KLASSY = tuple(POROGI['okna_klassy'])              # окна нынешнего считаются только на стенах этих классов (нынешней мерки)
SNAP_M = float(POROGI['snap_m'])                        # концы наружных стен ближе — один узел
KONTUR_ODNA_DOLYA = float(POROGI['kontur_odna_dolya'])
OKNA_DOLYA_MIN = float(POROGI['okna_dolya_min'])
OKNO_ROVNO_DOLYA = float(POROGI['okno_rovno_dolya'])
OKNO_ROVNO_PX_MIN = float(POROGI['okno_rovno_px_min'])
KONTUR_VETKI_KLASSY = tuple(POROGI['kontur_vetki_klassy'])   # ветка наружных стен прощается, только если ВСЕ её стены этих классов в замере нового (совет 264 § 1: «легла на линию листа»)
ODNA_KOMNATA_DOLYA = float(POROGI['odna_komnata_dolya'])      # «одна комната может уйти на 25 % сверх общего сдвига»: допуск разброса растёт на эту долю / n
BALKON_IMENA = tuple(POROGI['balkon_imena'])                  # части имён лоджий/балконов/террас (нижний регистр)
VKL_KLYUCHI = ('kontur_vetki', 'ploshchad_odna_komnata', 'bez_balkonov')   # выключатели совета 264: умолчание ВЫКЛ (zamena.json), `reshit(..., vkl={ключ: bool})` переопределяет — для переигровки и тестов
KLYUCH_PO_LISTU = 'zamena_po_listu'                     # ключ совета 267 (T-20261206-22): со старым сравниваем только то, что у старого подтверждено листом; умолчание ВЫКЛ (zamena.json);
VSE_KLYUCHI = VKL_KLYUCHI + (KLYUCH_PO_LISTU,)          # он НЕ в VKL_KLYUCHI: `vkl_klyuchi()` по-прежнему отдаёт три ключа совета 264 (тесты test_zamena), а `vkl={...}` принимает и его
OBSHCHIH_PODPISEJ_MIN = 3                               # площади по листу: общих подписей (в обоих планах) меньше трёх — «неприменимо» (одна комната делится на свою же медиану: разброс 0 по арифметике)
MERA = 'В3'                                             # метка единственной мерки «хороший» (horoshij.ocenka, opredelenie='В3', режим Д)
VID_3D = HOR.VID_3D
VID_PLAN = 'floor_plan'


# --- чистые признаки плана ------------------------------------------------------------------------------------
def _urovni(plan: dict) -> list:
    return list(plan.get('levels') or [])


def _k_cm(plan: dict) -> float:
    return OS.MP.M_NA_CM.get(plan.get('units', 'cm'), 1.0)


def komnat(plan: dict) -> int:
    return sum(len(lv.get('rooms') or []) for lv in _urovni(plan))


def ploshchad_m2(polygon: list) -> float:
    s = 0.0
    for i, (x1, y1) in enumerate(polygon):
        x2, y2 = polygon[(i + 1) % len(polygon)]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def oshibka_ploshchadej(plan: dict) -> dict:
    """комнаты с подписью `area` (м² с листа): {'n': сколько, 'srednyaya': средняя |S − подпись| / подпись или None}. План в метрах (units m) или сантиметрах."""
    k2 = (_k_cm(plan) / 100.0) ** 2
    err = []
    for lv in _urovni(plan):
        for r in lv.get('rooms') or []:
            a, poly = r.get('area'), r.get('polygon') or []
            if a and float(a) > 0 and len(poly) >= 3:
                err.append(abs(ploshchad_m2(poly) * k2 - float(a)) / float(a))
    return {'n': len(err), 'srednyaya': (sum(err) / len(err)) if err else None}


def balkonnye_podpisi(*plany: dict) -> list:
    """подписи площади (м²) лоджий/балконов/террас: комнаты с именем из BALKON_IMENA в ЛЮБОМ из планов (имена при перенумерации и переименовании у нового могут не совпасть — комнату узнаём по подписи с листа,
    она у обоих планов одна и та же). Порядок не важен; пусто — таких комнат нет."""
    out = []
    for plan in plany:
        for lv in _urovni(plan or {}):
            for room in lv.get('rooms') or []:
                a = room.get('area')
                if a and float(a) > 0 and any(k in str(room.get('name') or '').lower() for k in BALKON_IMENA):
                    out.append(float(a))
    return out


def forma_ploshchadej(plan: dict, bez_podpisej: list | tuple = (), tolko_podpisi: list | tuple | None = None) -> dict:
    """площади по ФОРМЕ: отношения площадь_полигона/подпись по комнатам с подписью → {'n', 'mediana', 'razbros', 'otnosheniya'}; разброс — средняя |r/медиана − 1|.
    Ровный сдвиг всех площадей (контур по внешней кромке стены вместо внутренней) разброса не даёт; сдвиг масштаба виден по медиане. Нет подписей — mediana/razbros None.
    bez_podpisej — подписи (м²) комнат, которые в разброс и медиану НЕ входят (ключ `bez_balkonov`: лоджии/балконы/террасы, см. `balkonnye_podpisi`); комната с такой подписью (±0,01) исключается.
    tolko_podpisi — (ключ `zamena_po_listu`) в счёт идут ТОЛЬКО комнаты с подписью из этого списка (±0,01, каждая запись — одна комната; `obshchie_podpisi`); None — все."""
    k2 = (_k_cm(plan) / 100.0) ** 2
    r = []
    ostalos = None if tolko_podpisi is None else [float(x) for x in tolko_podpisi]
    for lv in _urovni(plan):
        for room in lv.get('rooms') or []:
            a, poly = room.get('area'), room.get('polygon') or []
            if a and float(a) > 0 and len(poly) >= 3:
                if any(abs(float(a) - float(x)) <= 0.01 for x in bez_podpisej):
                    continue
                if ostalos is not None:
                    i = next((i for i, x in enumerate(ostalos) if abs(float(a) - x) <= 0.01), None)
                    if i is None:
                        continue
                    del ostalos[i]
                r.append(ploshchad_m2(poly) * k2 / float(a))
    if not r:
        return {'n': 0, 'mediana': None, 'razbros': None, 'otnosheniya': []}
    s = sorted(r)
    med = s[len(s) // 2] if len(s) % 2 else (s[len(s) // 2 - 1] + s[len(s) // 2]) / 2.0
    return {'n': len(r), 'mediana': med, 'razbros': sum(abs(v / med - 1.0) for v in r) / len(r), 'otnosheniya': [round(v, 3) for v in r]}


def porogi_sha() -> str:
    import hashlib
    return hashlib.sha256(POROGI_PATH.read_bytes()).hexdigest()[:12]


def _stepen_i_petlya(rebra: list) -> tuple:
    """рёбра [(a, b, L, id)] → (степени узлов, доля длины крупнейшей связной части)."""
    step: dict = {}
    for a, b, _L, _i in rebra:
        step[a] = step.get(a, 0) + 1
        step[b] = step.get(b, 0) + 1
    rod = {i: i for i in step}

    def nayti(i):
        while rod[i] != i:
            rod[i] = rod[rod[i]]
            i = rod[i]
        return i
    for a, b, _L, _i in rebra:
        rod[nayti(a)] = nayti(b)
    dl: dict = {}
    for a, _b, L, _i in rebra:
        dl[nayti(a)] = dl.get(nayti(a), 0.0) + L
    vsego = sum(dl.values())
    return step, ((max(dl.values()) / vsego) if vsego else 0.0)


def _vetki(rebra: list) -> tuple:
    """итеративно отбросить концевые рёбра (есть узел степени 1) → (оставшиеся рёбра, отброшенные рёбра)."""
    otbr: list = []
    while True:
        step, _ = _stepen_i_petlya(rebra)
        leaf = [e for e in rebra if step[e[0]] == 1 or step[e[1]] == 1]
        if not leaf:
            return rebra, otbr
        otbr += leaf
        rebra = [e for e in rebra if e not in leaf]


def kontur(plan: dict, tol_m: float = SNAP_M, klassy: dict | None = None, vetki: bool = False) -> dict:
    """наружный контур: {'zamknut': bool, 'vislyachih': n, 'sten': n, 'dolya_krupnoj': доля длины, 'vetok': n, 'dlina_vetok_m': м}. Считается по каждому уровню, берётся худший.
    vetki=True (ключ `kontur_vetki`, совет 264 § 1): висячие ветки наружных стен отбрасываются итеративно, и контур считается замкнутым, если остался цикл (≥3 ребра, нет узлов степени 1,
    крупнейшая часть ≥ KONTUR_ODNA_DOLYA длины) — НО только когда ВСЕ стены отброшенных веток в `klassy` ({id стены: класс замера ЭТОГО плана}) имеют класс из KONTUR_VETKI_KLASSY («легла на линию листа»);
    стена ветки вне линий (или нет `klassy`) — отказ как без ключа."""
    hudshij = None
    for lv in _urovni(plan):
        ext = [w for w in lv.get('walls') or [] if w.get('kind') == 'exterior']
        tol = tol_m * 100.0 / _k_cm(plan)                                     # допуск в единицах плана
        reps: list = []

        def uzel(p):
            for i, q in enumerate(reps):
                if math.hypot(p[0] - q[0], p[1] - q[1]) <= tol:
                    return i
            reps.append(tuple(p))
            return len(reps) - 1
        rebra = [(uzel(w['from']), uzel(w['to']), math.hypot(w['to'][0] - w['from'][0], w['to'][1] - w['from'][1]), str(w.get('id'))) for w in ext]
        rebra = [e for e in rebra if e[0] != e[1]]
        step, dolya = _stepen_i_petlya(rebra)
        vis = sum(1 for n in step.values() if n == 1)
        r = {'zamknut': len(rebra) >= 3 and vis == 0 and dolya >= KONTUR_ODNA_DOLYA, 'vislyachih': vis, 'sten': len(rebra), 'dolya_krupnoj': round(dolya, 3), 'vetok': 0, 'dlina_vetok_m': 0.0}
        if vetki and not r['zamknut'] and vis > 0:
            ostalos, otbr = _vetki(rebra)
            if len(ostalos) >= 3:
                step2, dolya2 = _stepen_i_petlya(ostalos)
                na_linii = bool(klassy) and all(klassy.get(e[3]) in KONTUR_VETKI_KLASSY for e in otbr)
                if dolya2 >= KONTUR_ODNA_DOLYA and na_linii:
                    zhivye = {u for e in ostalos for u in e[:2]}
                    rod = {i: i for e in otbr for i in e[:2] if i not in zhivye}

                    def nayti(i):
                        while rod[i] != i:
                            rod[i] = rod[rod[i]]
                            i = rod[i]
                        return i
                    for a, b, _L, _i in otbr:
                        if a in rod and b in rod:
                            rod[nayti(a)] = nayti(b)
                    n_vetok = len({nayti(i) for e in otbr for i in e[:2] if i in rod})
                    r = {'zamknut': True, 'vislyachih': 0, 'sten': len(ostalos), 'dolya_krupnoj': round(dolya2, 3), 'vetok': n_vetok,
                         'dlina_vetok_m': round(sum(e[2] for e in otbr) * _k_cm(plan) / 100.0, 2)}
        if hudshij is None or (hudshij['zamknut'] and not r['zamknut']):
            hudshij = r
    return hudshij or {'zamknut': False, 'vislyachih': 0, 'sten': 0, 'dolya_krupnoj': 0.0, 'vetok': 0, 'dlina_vetok_m': 0.0}


def vhod_est(plan: dict) -> bool:
    return any(o.get('id') == 'd_entrance' for lv in _urovni(plan) for o in lv.get('openings') or [])


def okna_px(plan: dict, fit: dict, klassy: dict | None = None, razresheno: tuple = OKNA_KLASSY) -> list:
    """окна плана на листе: [(x, y, ширина_px)] — центр проёма вдоль стены от её начала (offset) через привязку.
    klassy — {id стены: класс нынешней мерки}: берутся только окна на стенах классов `razresheno` (окна на «выдуманных» и непроверенных стенах не идут); None — все окна."""
    topx, s = OS.TL.to_px_fn(fit)
    k = _k_cm(plan)
    out = []
    for lv in _urovni(plan):
        po_id = {w['id']: w for w in lv.get('walls') or []}
        for o in lv.get('openings') or []:
            w = po_id.get(o.get('wall'))
            if o.get('type') != 'window' or w is None:
                continue
            if klassy is not None and klassy.get(str(w['id'])) not in razresheno:
                continue
            A, B = [float(v) * k for v in w['from']], [float(v) * k for v in w['to']]
            L = math.hypot(B[0] - A[0], B[1] - A[1])
            if L <= 0:
                continue
            t = (float(o['offset']) + float(o['width']) / 2.0) * k / L
            c = topx([[A[0] + (B[0] - A[0]) * t, A[1] + (B[1] - A[1]) * t]])[0]
            out.append((float(c[0]), float(c[1]), float(o['width']) * k * s))
    return out


def okno_pokryto(okno: tuple, novye: list) -> bool:
    """окно нынешнего (x, y, ширина_px) закрыто окном нового рядом (тот же допуск, что у `okna_pokryto`)."""
    x, y, w = okno
    lim = max(OKNO_ROVNO_PX_MIN, OKNO_ROVNO_DOLYA * w)
    return any(math.hypot(x - u, y - v) <= lim for u, v, _ in novye)


def okna_so_stenoj_novogo(starye: list, novye: list, nov: dict, fit_nov: dict, snap_m: float = SNAP_M) -> tuple:
    """(ключ `zamena_po_listu`, совет 267) окна нынешнего [(x, y, ширина_px)], окна нового `novye` → (в сверку, неприменимо): окно НЕ идёт в сверку («неприменимо»), только если новый его не закрыл
    своим окном И у нового нет стены (оси) в пределах `snap_m` от центра окна на листе — разница не в окнах, а в стенах (её судят В3 и контур). Нынешний, лёгший на чужую часть листа, отпадает сам.
    Закрытое окно остаётся в сверке (оно только поднимает долю): правило снимает ложные отказы и не может создать новый.
    Геометрия — в ОБЩЕЙ системе листа: центр окна нынешнего уже в px листа (`okna_px` через привязку нынешнего), оси стен нового переводятся в px листа привязкой нового (`topx`); расстояние — до ОТРЕЗКА стены
    (ближайшая точка отрезка, не до прямой и не до концов), сырые координаты двух планов не сравниваются. `snap_m` (метры) → px листа: snap_m · 100 см/м · s, s = px листа на сантиметр у привязки нового."""
    topx, s = OS.TL.to_px_fn(fit_nov)
    k = _k_cm(nov)
    snap_px = snap_m * 100.0 * s
    seg = []
    for lv in _urovni(nov):
        for w in lv.get('walls') or []:
            a, b = topx([[float(v) * k for v in w['from']], [float(v) * k for v in w['to']]])
            seg.append((float(a[0]), float(a[1]), float(b[0]), float(b[1])))

    def blizko(x, y):
        for x1, y1, x2, y2 in seg:
            dx, dy = x2 - x1, y2 - y1
            L2 = dx * dx + dy * dy
            t = 0.0 if L2 <= 0 else max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / L2))
            if math.hypot(x - (x1 + t * dx), y - (y1 + t * dy)) <= snap_px:
                return True
        return False
    v_sverku = [w for w in starye if okno_pokryto(w, novye) or blizko(w[0], w[1])]
    return v_sverku, len(starye) - len(v_sverku)


def okna_pokryto(starye: list, novye: list) -> float:
    """доля ширины окон нынешнего (px листа), у которых есть окно нового рядом."""
    vsego = sum(w for _, _, w in starye)
    if vsego <= 0:
        return 1.0
    ok = 0.0
    for x, y, w in starye:
        lim = max(OKNO_ROVNO_PX_MIN, OKNO_ROVNO_DOLYA * w)
        if any(math.hypot(x - u, y - v) <= lim for u, v, _ in novye):
            ok += w
    return ok / vsego


# --- проверки и решение -----------------------------------------------------------------------------------------
def _p(imya: str, proshla: bool, podrobno: str) -> dict:
    return {'imya': imya, 'proshla': bool(proshla), 'podrobno': podrobno}


def vkl_klyuchi(vkl: dict | None = None) -> dict:
    """выключатели совета 264 из zamena.json (умолчание — ВЫКЛ), поверх — `vkl` (переигровка, тесты); лишние ключи в `vkl` — ошибка, чтобы опечатка не выключала правило молча."""
    lishnie = sorted(set(vkl or {}) - set(VSE_KLYUCHI))
    if lishnie:
        raise KeyError('неизвестные выключатели замены: %s (есть %s)' % (', '.join(lishnie), ', '.join(VSE_KLYUCHI)))
    res = {k: bool(POROGI.get(k, False)) for k in VKL_KLYUCHI}
    res.update({k: bool(v) for k, v in (vkl or {}).items() if k in VKL_KLYUCHI})
    return res


def po_listu(vkl: dict | None = None) -> bool:
    """ключ `zamena_po_listu` (совет 267): из zamena.json (умолчание ВЫКЛ), поверх — `vkl` (переигровка, тесты); опечатка в имени любого ключа `vkl` — KeyError, как у `vkl_klyuchi`."""
    vkl_klyuchi(vkl)
    return bool((vkl or {}).get(KLYUCH_PO_LISTU, POROGI.get(KLYUCH_PO_LISTU, False)))


def staryj_etalon(ocenka: dict | None) -> bool:
    """нынешний план — эталон: статус места «легло» (число по граням, совет 266) И место верно. Нет оценки — не эталон."""
    return bool(ocenka) and ocenka.get('status') == 'легло' and ocenka.get('mesto_verno') is True


def dolya_na_linii(ocenka: dict | None) -> float:
    """доля стен на линии по классам мерки сайта (sten_na_linii / sten из оценки В3); нет стен — 0."""
    o = ocenka or {}
    return (o['sten_na_linii'] / o['sten']) if o.get('sten') else 0.0


def obshchie_podpisi(star: dict, nov: dict, bez_podpisej: list | tuple = ()) -> list:
    """подписи площади (м²), которые есть В ОБОИХ планах: сопоставление по подписи ±0,01 с расходом (две комнаты по 12,0 — две общие подписи, только если и у нового их две);
    лоджии/балконы/террасы (`bez_podpisej`) выкинуты заранее. Возвращает подписи нынешнего, найденные у нового."""
    def podpisi(plan):
        out = []
        for lv in _urovni(plan):
            for room in lv.get('rooms') or []:
                a, poly = room.get('area'), room.get('polygon') or []
                if a and float(a) > 0 and len(poly) >= 3 and not any(abs(float(a) - float(x)) <= 0.01 for x in bez_podpisej):
                    out.append(float(a))
        return sorted(out)
    svobodnye = podpisi(nov)
    obshchie = []
    for a in podpisi(star):
        for i, b in enumerate(svobodnye):
            if abs(a - b) <= 0.01:
                obshchie.append(a)
                del svobodnye[i]
                break
    return obshchie


def proverki(star: dict, nov: dict, fit_star: dict | None = None, fit_nov: dict | None = None, klassy_star: dict | None = None,
             klassy_nov: dict | None = None, vkl: dict | None = None, ocenka_star: dict | None = None) -> list:
    """независимые от чернил проверки нового плана против нынешнего → [{'imya', 'proshla', 'podrobno'}] (шесть проверок, порядок фиксирован:
    комнат · площади · масштаб · контур · вход · окна).
    площади — по ФОРМЕ: разброс отношений площадь/подпись после деления на медиану (ровный сдвиг от толщины стены не штрафуется); масштаб — медиана этих отношений у нового в [MASSHTAB_MIN, MASSHTAB_MAX];
    окна — окна нынешнего только на стенах классов OKNA_KLASSY (`klassy_star` = {id стены: класс нынешней мерки}); без `klassy_star` — все окна нынешнего (строже, не мягче);
    нет привязки у нынешнего или нового — проверка окон НЕ прошла (отказ при сомнении). Пороги — только zamena.json."""
    dopusk, m_min, m_max, okna_min = PLOSHCHAD_DOPUSK, MASSHTAB_MIN, MASSHTAB_MAX, OKNA_DOLYA_MIN
    kl = vkl_klyuchi(vkl)
    listu = po_listu(vkl)                                                   # совет 267: со старым сравниваем только то, что у старого подтверждено листом
    res = []
    ks, kn = komnat(star), komnat(nov)
    if listu and not staryj_etalon(ocenka_star):
        o = ocenka_star or {}
        res.append(_p('комнат', True, 'неприменимо: нынешний не эталон (статус «%s», место %s) — комнаты судит комнатность объявления; новый %d, нынешний %d' % (
            o.get('status', 'н/д'), 'верно' if o.get('mesto_verno') else 'неверно', kn, ks)))
    else:
        res.append(_p('комнат', kn >= ks, 'новый %d, нынешний %d' % (kn, ks)))
    bez = balkonnye_podpisi(star, nov) if kl['bez_balkonov'] else []        # лоджии/балконы/террасы — из обоих разбросов симметрично (в `комнат` остаются)
    fs, fn = forma_ploshchadej(star, bez), forma_ploshchadej(nov, bez)
    fs_p, fn_p, obshie = fs, fn, None
    if listu and fs['n'] and fn['n']:                                       # разброс — по подписям, которые есть В ОБОИХ планах
        obshie = obshchie_podpisi(star, nov, bez)
        if len(obshie) >= OBSHCHIH_PODPISEJ_MIN:
            fs_p, fn_p = forma_ploshchadej(star, bez, obshie), forma_ploshchadej(nov, bez, obshie)
    if fs['n'] == 0:
        res.append(_p('площади', True, 'неприменимо: у нынешнего нет подписей площади'))
    elif fn['n'] == 0:
        if listu and fs['n'] < OBSHCHIH_PODPISEJ_MIN:
            res.append(_p('площади', True, 'неприменимо: общих подписей 0 (у нынешнего %d, у нового нет) — меньше %d' % (fs['n'], OBSHCHIH_PODPISEJ_MIN)))
        else:
            res.append(_p('площади', False, 'у нового нет подписей площади (у нынешнего %d)' % fs['n']))
    elif obshie is not None and len(obshie) < OBSHCHIH_PODPISEJ_MIN:
        res.append(_p('площади', True, 'неприменимо: общих подписей %d (у нынешнего %d, у нового %d) — меньше %d, форму не сравнить' % (
            len(obshie), fs['n'], fn['n'], OBSHCHIH_PODPISEJ_MIN)))
    else:
        if kl['ploshchad_odna_komnata']:
            dopusk = PLOSHCHAD_DOPUSK + ODNA_KOMNATA_DOLYA / fn_p['n']      # одна комната может уйти на 25 % сверх общего сдвига: среднее по n комнатам сдвигается на 0,25/n
        res.append(_p('площади', fn_p['razbros'] <= fs_p['razbros'] + dopusk,
                      'разброс формы новый %.0f %% (комнат с подписью %d), нынешний %.0f %% (%d)%s%s%s' % (
                          100 * fn_p['razbros'], fn_p['n'], 100 * fs_p['razbros'], fs_p['n'],
                          '; допуск %.1f п. п. (одна комната сверх сдвига)' % (100 * dopusk) if kl['ploshchad_odna_komnata'] else '',
                          '; без лоджий/балконов/террас (подписи %s)' % ', '.join('%g' % x for x in sorted(set(bez))) if bez else '',
                          '; по %d общим подписям листа' % len(obshie) if obshie is not None else '')))
    if fn['n'] == 0:
        res.append(_p('масштаб', True, 'нет данных: у нового нет подписей площади'))
    else:
        res.append(_p('масштаб', m_min <= fn['mediana'] <= m_max,
                      'медиана площадь/подпись у нового %.2f (допустимо %.1f–%.1f), у нынешнего %s' % (fn['mediana'], m_min, m_max, 'н/д' if fs['mediana'] is None else '%.2f' % fs['mediana'])))
    kn_ = kontur(nov, klassy=klassy_nov, vetki=kl['kontur_vetki'])
    res.append(_p('контур', kn_['zamknut'], 'стен %d, висячих концов %d, крупнейшая петля %.0f %%%s' % (
        kn_['sten'], kn_['vislyachih'], 100 * kn_['dolya_krupnoj'],
        '; отброшено веток %d длиной %.2f м (стены на линии листа)' % (kn_['vetok'], kn_['dlina_vetok_m']) if kn_['vetok'] else '')))
    res.append(_p('вход', vhod_est(nov), 'есть' if vhod_est(nov) else 'нет d_entrance'))
    if fit_star and fit_nov:
        sw = okna_px(star, fit_star, klassy_star)
        if klassy_star is not None and not sw:
            res.append(_p('окна', True, 'неприменимо: у нынешнего нет окон на стенах «%s»' % '/'.join(OKNA_KLASSY)))
        else:
            n_vse, neprim = len(sw), 0
            novye_okna = okna_px(nov, fit_nov)
            if listu:                                                       # окно нынешнего, не закрытое окном нового, судится, только если у нового есть стена рядом (≤ snap_m от центра окна)
                sw, neprim = okna_so_stenoj_novogo(sw, novye_okna, nov, fit_nov)
            if listu and not sw:
                res.append(_p('окна', True, 'неприменимо: у нынешнего окон на стенах «%s» %d, ни одно не закрыто окном нового и ни у одного нет стены нового в %.2f м — разница в стенах, не в окнах' % (
                    '/'.join(OKNA_KLASSY), n_vse, SNAP_M)))
            else:
                dolya = okna_pokryto(sw, novye_okna)
                res.append(_p('окна', dolya >= okna_min, 'окон у нынешнего %d%s%s; покрыто новым %.0f %% ширины' % (
                    len(sw), '' if klassy_star is None else ' (на стенах «%s»)' % '/'.join(OKNA_KLASSY),
                    ', неприменимо ещё %d (нет стены нового в %.2f м)' % (neprim, SNAP_M) if listu else '', 100 * dolya)))
    else:
        res.append(_p('окна', False, 'нет привязки к листу у %s — окна не сверены (отказ при сомнении)' % ('нынешнего' if not fit_star else 'нового')))
    return res


# --- интерфейс второго прохода (T-27, r3): reshit ---------------------------------------------------------------------
NEZHILYE = ('кухн', 'ванн', 'санузел', 'сан.', 'с/у', 'туалет', 'wc', 'коридор', 'прихож', 'холл', 'тамбур', 'лоджи', 'балкон', 'гардероб', 'кладов', 'постиров', 'котел', 'терраc', 'террас', 'вестибюл', 'лестниц')
ZHILYE = ('гостин', 'спальн', 'детск', 'кабинет', 'комнат', 'жил', 'студи', 'зал', 'bedroom', 'living')
_RE_KOMNATNOST = None


def komnatnost_obyavleniya(listing_text: str = '', pravila: dict | None = None) -> int | None:
    """число комнат из правил (`komnat_obyavl`) или текста объявления («2-комнатная», «комнат: 2», «3к»); студия, нет числа или не 1–12 — None («нет данных»)."""
    import re
    global _RE_KOMNATNOST
    v = (pravila or {}).get('komnat_obyavl')
    if isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 12:
        return v
    t = listing_text or ''
    if not t.strip() or re.search(r'студи', t, re.I):
        return None
    if _RE_KOMNATNOST is None:
        _RE_KOMNATNOST = re.compile(r'комнат\w*\s*[:=\-—]?\s*(\d{1,2})(?!\d)|(?<![\d,.])(\d{1,2})\s*[-‑–]?\s*(?:комн\b|комнатн|к\.?\s*кв|к\b)', re.I)
    m = _RE_KOMNATNOST.search(t)
    n = int(m.group(1) or m.group(2)) if m else 0
    return n if 1 <= n <= 12 else None


def zhilyh_komnat(plan: dict) -> int | None:
    """жилых комнат по именам (кухня, санузел, коридор, лоджия… — не жилые); имена не читаются (меньше половины комнат с опознанным именем, например «1», «2») — None."""
    imena = [str(r.get('name') or '').strip().lower() for lv in _urovni(plan) for r in lv.get('rooms') or []]
    zh = sum(1 for n in imena if any(k in n for k in ZHILYE))
    nezh = sum(1 for n in imena if n and not any(k in n for k in ZHILYE) and any(k in n for k in NEZHILYE))
    if not imena or (zh + nezh) * 2 < len(imena):
        return None
    return zh


def komnatnost_proverka(star: dict, nov: dict, n_obyavl: int | None) -> dict:
    """жилых комнат нового = числу в объявлении. Нет числа или имена не читаются — ok=True, текст «нет данных» (не провал)."""
    if n_obyavl is None:
        return _p('komnatnost', True, 'нет данных: в объявлении нет комнатности')
    zn = zhilyh_komnat(nov)
    if zn is None:
        return _p('komnatnost', True, 'нет данных: имена комнат нового плана не читаются (объявление: %d)' % n_obyavl)
    zs = zhilyh_komnat(star)
    return _p('komnatnost', zn == n_obyavl, 'жилых комнат: объявление %d, новый %d, нынешний %s' % (n_obyavl, zn, 'н/д' if zs is None else zs))


def _kod(imya: str) -> str:
    return {'комнат': 'komnat', 'площади': 'ploshchadi', 'масштаб': 'masshtab', 'контур': 'kontur', 'вход': 'vhod', 'окна': 'okna', 'komnatnost': 'komnatnost'}.get(imya, imya)


def reshit(old: dict, new: dict, pravila: dict | None = None, listing_text: str = '', vkl: dict | None = None) -> tuple:
    """Заменять ли нынешний план новым → (ok, pochemu, proverki=[{'kod', 'ok', 'tekst'}]). Интерфейс T-27 (`try_vtoroj_prohod.pravilo_zameny`).
    old/new = {'plan': dict, 'ocenka': результат `ocenit` (мерка В3, метка `mera`), 'fit': dict, 'celostnost': [{'kod', …}]}; у old ещё 'klassy' и необязательно 'kind'; `pravila` — блок правил
    второго прохода, из него читается только `komnat_obyavl` (пороги — zamena.json); `listing_text` — текст объявления ('' — нет); у new для ключа `kontur_vetki` ещё 'klassy' (замер нового: {id стены: класс});
    `vkl` — переопределение выключателей совета 264 (kontur_vetki, ploshchad_odna_komnata, bez_balkonov; умолчание — zamena.json) и совета 267 (zamena_po_listu, умолчание ВЫКЛ: комнаты — только при эталонном нынешнем,
    окна — только окна нынешнего со стеной нового рядом, площади — по общим подписям (меньше трёх — «неприменимо»), доля стен на линии нового не ниже нынешней) для переигровки и тестов.
    Заменить, только если мерка В3 у обоих, лист не 3D, нынешний НЕ хороший И новый хороший И все проверки прошли (включая привязки для окон); при любом сомнении — отказ.
    Строка «почему» — по-русски, для отказа начинается с «не заменён: »."""
    pravila = pravila or {}
    po, pn = old.get('ocenka'), new.get('ocenka')
    plan_o, plan_n = old.get('plan') or {}, new.get('plan') or {}
    ploho = [kto for kto, o in (('нынешнего', po), ('нового', pn)) if not ocenka_v3_ok(o)]
    if ploho:
        t = 'нет оценки В3 у %s (нужна `zamena.ocenit` с меткой mera=%s и булевым horoshij)' % (' и '.join(ploho), MERA)
        return False, 'не заменён: нет оценки В3', [{'kod': 'mera', 'ok': False, 'tekst': t}]
    kind_o, kind_n = old.get('kind') or po['kind'], new.get('kind') or pn['kind']
    prov = [{'kod': 'ne_3d', 'ok': VID_3D not in (kind_o, kind_n), 'tekst': 'вид листа: нынешний %s, новый %s (3D хорошим не бывает)' % (kind_o, kind_n)},
            {'kod': 'staryj_nehoroshij', 'ok': not po['horoshij'], 'tekst': 'нынешний %s (место %s, стен на линии %d из %d)' % (
                'хороший' if po['horoshij'] else 'нехороший', 'верно' if po['mesto_verno'] else 'неверно', po['sten_na_linii'], po['sten'])},
            {'kod': 'novyj_horoshij', 'ok': pn['horoshij'], 'tekst': 'новый %s (место %s, стен на линии %d из %d)' % (
                'хороший' if pn['horoshij'] else 'не хороший', 'верно' if pn['mesto_verno'] else 'неверно', pn['sten_na_linii'], pn['sten'])}]
    if po_listu(vkl):                                           # совет 267: новый ложится на лист не хуже нынешнего (доля стен на линии по классам мерки сайта) — второй замок против «хуже, но проходит»
        do_, dn_ = dolya_na_linii(po), dolya_na_linii(pn)
        prov.append({'kod': 'v3_ne_huzhe', 'ok': dn_ >= do_, 'tekst': 'стен на линии: новый %d из %d (%.0f %%), нынешний %d из %d (%.0f %%)' % (
            pn['sten_na_linii'], pn['sten'], 100 * dn_, po['sten_na_linii'], po['sten'], 100 * do_)})
    for p in proverki(plan_o, plan_n, old.get('fit'), new.get('fit'), old.get('klassy'), new.get('klassy'), vkl, ocenka_star=po):
        prov.append({'kod': _kod(p['imya']), 'ok': p['proshla'], 'tekst': p['podrobno']})
    k = komnatnost_proverka(plan_o, plan_n, komnatnost_obyavleniya(listing_text, pravila))
    prov.append({'kod': 'komnatnost', 'ok': k['proshla'], 'tekst': k['podrobno']})
    kz = [c for c in (new.get('celostnost') or []) if isinstance(c, dict) and c.get('kod') == 'kontur_ne_zamknut']
    if kz:                                                      # строгая проверка целостности (shapely) ловит то, что прошло мою — контур не замкнут
        for p in prov:
            if p['kod'] == 'kontur' and p['ok']:
                p['ok'], p['tekst'] = False, p['tekst'] + '; целостность плана: контур не замкнут вокруг жилых комнат'
    bad = [p['kod'] for p in prov if not p['ok']]
    if not prov[0]['ok']:
        return False, 'не заменён: 3D-картинка', prov
    if po['horoshij']:
        return False, 'не заменён: нынешний план уже хороший, хорошие не трогаем', prov
    if bad:
        return False, 'не заменён: не прошло — ' + ', '.join(bad), prov
    return True, 'заменён: нынешний нехороший, новый хороший, все проверки прошли', prov


# --- замер боевым путём ---------------------------------------------------------------------------------------------
def steny_csv(path: Path) -> dict:
    """walls.csv замера наложения → {id стены: класс} (строки без длины — не стены, как у сборки)."""
    if not Path(path).is_file():
        return {}
    with Path(path).open(encoding='utf-8') as f:
        return {r['стена']: r['класс'] for r in csv.DictReader(f) if r.get('длина_px')}


def izmerit(plan_path: str, sheet_path: str, fit_path: str, out_dir: str, snap: str, py: str = sys.executable, timeout: int = 1500) -> dict:
    """место (статус «легло»/…) и стены плана на листе БЕЗ поиска места, привязка `fit_path`: `overlay_po_poisku.py` снимка (как сборка тура) → колонка + walls.csv.
    → {'kolonka': {...}, 'nyneshnie': {id: класс}}; сбой замера — исключение с хвостом stderr."""
    r = subprocess.run([py, '-B', '-I', str(HERE.parent / 'overlay_po_poisku.py'), '--snap', snap, '--plan', plan_path, '--sheet', sheet_path, '--out', out_dir, '--fit', fit_path],
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise RuntimeError('замер упал: ' + (r.stderr or r.stdout)[-400:])
    kol = json.loads(r.stdout.strip().splitlines()[-1])
    return {'kolonka': kol, 'nyneshnie': steny_csv(Path(out_dir) / 'walls.csv')}


def ocenit(plan: dict, sheet_gray, fit: dict, status: str, nyneshnie: dict, kind: str = VID_PLAN) -> dict:
    """В3 по режиму Д одного плана: статус места (`status`) и классы нынешней мерки (`nyneshnie`) приходят из `izmerit`; здесь — мерка сечений (`os_po_secheniyam.izmerit`) и `horoshij.ocenka`.
    Единственный источник оценки для `reshit`: к результату `horoshij.ocenka` добавлены метка `mera` (= В3), вид листа, статус места и доля стен на линии."""
    novye = OS.izmerit(plan, sheet_gray, fit)['steny']
    o = HOR.ocenka(kind, status, nyneshnie, novye, plan=plan, vkl_d=True, opredelenie=MERA)
    return dict(o, mera=MERA, kind=kind, status=status, na_linii=round(o['sten_na_linii'] / o['sten'], 3) if o['sten'] else 0.0)


def ocenka_v3_ok(o) -> bool:
    """оценка пригодна для `reshit`: словарь с меткой мерки В3, булевым `horoshij`, видом листа и числами стен (иначе — отказ, не «нехороший»)."""
    return (isinstance(o, dict) and o.get('mera') == MERA and isinstance(o.get('horoshij'), bool) and isinstance(o.get('mesto_verno'), bool)
            and isinstance(o.get('kind'), str) and isinstance(o.get('sten_na_linii'), int) and isinstance(o.get('sten'), int))
