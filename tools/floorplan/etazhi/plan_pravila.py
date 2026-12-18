#!/usr/bin/env python3
"""Правила владельца к плану агента (plan.v1) перед 3D /try — высота потолка с листа и лестница подъезда (T-v98-kod-a, 29.11).
Владелец TG 2288 (диктовка) + TG 2310 «4. да, если есть и в пределах»; ответ Fable 98 § 5 п.2–3, § 6 п.6, решения — 98б.

1. Высота потолка. «H=2,55» на листе — высота потолка, её — в 3D. Источники по порядку:
   слова человека / объявление (`listing.ceiling_height`, как было) → `level.height` ответа Opus → «ceiling_height_text» таблицы Gemini.
   С листа (Opus, Gemini) берём только в пределах POTOLOK_M; вне пределов или нет — прежняя высота (объявление или стандартная).
   Выбранная высота пишется в `level.height` плана для 3D (просмотрщик Planwalk) и идёт в `ceilingCm` итога (тур, стены — `pipeline.apply_ceiling`):
   одно число для обоих 3D. Высота листа вне пределов из плана для 3D убирается (иначе Planwalk поднял бы стены, например, на 25,5 м).
2. Лестница. Один план квартиры — этаж многоквартирного дома: лестница на нём — подъезд. План, где комнаты есть только на одном уровне,
   и слова человека / объявление без «двухуровневая / двухэтажная / 2 уровня» → лестницы и уровни без комнат из плана убираем
   (остаётся уровень с комнатами), заметка — в журнал задания. Комнаты на двух уровнях или слова «двухуровневая» — без изменений.
   Слова, НАПЕЧАТАННЫЕ НА ЛИСТЕ (подписи Gemini: имена помещений и итоги; совет 102 п. «мелочи» (а), T-gemini-labels8b), — тоже: те же слова
   и ещё «антресоль», «второй свет», «2 уровень / уровень 2 / второй уровень» (`dva_urovnya_na_liste`). Ошибка в эту сторону безвредна:
   лестница остаётся, как было до правила.

3. (убрано 17.12.2026, владелец TG 6354: правило «узкая дверь < 0,5 м → минимум по виду» было выключено) Общие помощники «вид двери» остаются в `dveri_min.py`
   (их берут Ч1, Ч2, Ч6).
4. Окна балкона/лоджии, которых нет на плане, — код дорисовывает по наружным стенам (владелец 30.11) — модуль `okna_balkona.py` рядом
   (пороги и выключатель — `okna_balkona.json`, по умолчанию ВКЛ; окно помечено `src: okna_balkona_kodom`).
5. Дверь балкона/лоджии, которой нет на плане, — код ставит на общей стене: справа от окна, нет места — слева (владелец TG 2730/2732, `dver_balkona.py`;
   пороги и выключатель — `dver_balkona.json`, по умолчанию ВКЛ; дверь помечена `src: dver_balkona_kodom`).
6. Входная дверь без открывания в ответе нейросети — наружу (Ч6, владелец TG 4404, `vhod_naruzhu.py`; выключатель — `vhod_naruzhu.json`,
   ВКЛ; поле opens_to от Opus — как дал Opus; пометка `src: chistka_Ch6`).
7. Чистки ответа нейросети (владелец TG 4404), до правил 3–5: Ч1 — обрывки и столбики стен (`obryvki_sten.py`, `obryvki_sten.json`),
   Ч2 — слипшиеся двери (`slipshiesya_dveri.py`, `slipshiesya_dveri.json`); Ч1 ВЫКЛ (директор 07.12), Ч2 ВКЛ; пометки `src: chistka_Ch1/Ch2`, строка журнала на срабатывание.
8. Чистки Ч3 и Ч4 (владелец TG 4452), ПОСЛЕ правил 3–6 (дверь балкона уже стоит): Ч3 — стекло балкона/лоджии, у которых на наружной стороне нет окон
   (`steklo_balkona.py`, `steklo_balkona.json`; комнаты не трогает, открытый балкон не стеклит); затем Ч4 — окна одного фасада у помещений одного
   назначения, попадающие в один стандарт, — одной ширины (`okna_odinakovye.py`, `okna_odinakovye.json`). Обе ВКЛ; пометки `src: chistka_Ch3/Ch4`, строка журнала.
Модуль чистый: без внешних зависимостей; вход не меняет (возвращает копию). Зовёт `try_etazhi.plan_po_pravilam` (фаза build, до переходника).
Тест — tests/floorplan/test_plan_pravila.py (CI, job planner)."""
import copy
import json
import os
import re

import obryvki_sten  # рядом: Ч1 (TG 4404) — стена с двумя свободными концами и малый замкнутый контур удаляются, за флагом obryvki_sten.json
import slipshiesya_dveri  # рядом: Ч2 (TG 4404) — слипшиеся двери/проходы → один проём, за флагом slipshiesya_dveri.json
import okna_balkona  # рядом: правило 4 — окна балкона/лоджии без окон на плане дорисованы кодом по наружным стенам, за флагом okna_balkona.json
import vhod_naruzhu  # рядом: правило 6 (Ч6, TG 4404) — входная дверь без поля открывания открывается наружу, за флагом vhod_naruzhu.json
import dver_balkona  # рядом: правило 5 — у балкона/лоджии без двери код ставит дверь на общей стене (справа от окна, иначе слева), за флагом dver_balkona.json
import steklo_balkona  # рядом: Ч3 (TG 4452) — балкон/лоджия без окон на наружной стороне застекляются, за флагом steklo_balkona.json
import podgonka_proemov  # рядом: двери и окна ответа → стандартная ширина (TG 7427, ❓102), за флагом podgonka_proemov.json
import okna_odinakovye  # рядом: Ч4 (TG 4404/4452) — окна одного фасада одного стандарта — одной ширины, за флагом okna_odinakovye.json

# Пределы высоты потолка с ЛИСТА, м (владелец TG 2310, ответ 98б): жилая квартира 2,4–3,5 м. Вне — не высота (опечатка, размер, площадь «2,2»
# двери, «25,5» без запятой): берём прежнюю. Единственное место порога. У объявления свои пределы — `listing.CEIL_M` (2,2–4,0), их не меняем.
POTOLOK_M = (2.4, 3.5)
UNIT_M = {'m': 1.0, 'cm': 0.01, 'mm': 0.001}

# Слова «квартира в двух уровнях» в словах человека или объявлении (ru/en). «Двухуровневый потолок» — отделка, не уровни (см. NE_UROVNI).
DVA_UROVNYA = re.compile(r'двух\s*-?\s*уровн|(?<!\d)2\s*-?\s*(?:х\s*)?уровн|двух\s*-?\s*этажн|(?<!\d)2\s*-?\s*(?:х\s*)?этажн|'
                         r'\bв\s+(?:два|2)\s+(?:уровня|этажа)\b|\btwo[\s-]+(?:level|stor(?:e)?y)|\bduplex\b|\bmaisonette\b|\bsplit[\s-]+level', re.I)
NE_UROVNI = re.compile(r'^\w*\s+(?:натяжн\w*\s+)?потол', re.I)          # сразу после совпадения: «…уровневые (натяжные) потолки»
# Только для подписей НА ЛИСТЕ: помещение «Антресоль», зона «Второй свет», «1 уровень / 2-й уровень / уровень 2 / второй уровень».
# «2 этаж» на листе — номер этажа дома, не уровень квартиры (не здесь и не в DVA_UROVNYA).
NA_LISTE = re.compile(r'антресол|втор\w*\s+свет|(?<!\d)[12]\s*-?\s*(?:[йо]\s*)?уровен|уровень\s*[12](?!\d)|(?:перв|втор)\w*\s+уровен', re.I)
CHISLO = re.compile(r'(\d+(?:[.,]\d+)?)')


def v_predelah(m) -> float | None:
    """Высота, м, если в POTOLOK_M, иначе None."""
    try:
        v = float(m)
    except (TypeError, ValueError):
        return None
    return round(v, 3) if POTOLOK_M[0] <= v <= POTOLOK_M[1] else None


def vysota_teksta(t) -> float | None:
    """Высота из надписи листа как напечатана («H=2,55», «h=2.50 м», «2550», «255 см») → м в пределах, иначе None.
    Без единиц: ≥ 1000 — мм, ≥ 100 — см, иначе м. Несколько разных чисел — не угадываем (None)."""
    if t is None:
        return None
    if isinstance(t, (int, float)):
        t = str(t)
    vals = set()
    for m in CHISLO.finditer(str(t)):
        v = float(m.group(1).replace(',', '.'))
        vals.add(round(v / 1000 if v >= 1000 else v / 100 if v >= 100 else v, 3))
    return v_predelah(vals.pop()) if len(vals) == 1 else None


def urovni_s_komnatami(plan) -> list:
    return [lv for lv in (plan.get('levels') or []) if lv.get('rooms')]


def vysota_plana(plan) -> float | None:
    """`level.height` ответа Opus (в единицах плана) первого уровня с комнатами → м в пределах, иначе None."""
    k = UNIT_M.get(plan.get('units') or 'm')
    lv = (urovni_s_komnatami(plan) or [None])[0]
    if not k or not lv or lv.get('height') is None:
        return None
    try:
        return v_predelah(float(lv['height']) * k)
    except (TypeError, ValueError):
        return None


def dva_urovnya_v_tekste(tekst) -> bool:
    """Слова «двухуровневая / двухэтажная / 2 уровня / duplex…» есть (кроме «двухуровневые потолки»)."""
    t = tekst or ''
    return any(not NE_UROVNI.match(t[m.end():]) for m in DVA_UROVNYA.finditer(t))


def dva_urovnya_na_liste(podpisi) -> str | None:
    """Подписи листа (Gemini) говорят о двух уровнях → найденное слово (для журнала), иначе None."""
    t = podpisi or ''
    m = NA_LISTE.search(t)
    if m:
        return m.group(0)
    for m in DVA_UROVNYA.finditer(t):
        if not NE_UROVNI.match(t[m.end():]):
            return m.group(0)
    return None


def bez_lestnic(plan, tekst, podpisi=None) -> tuple[dict, str | None]:
    """Одноуровневый план без слов «двухуровневая» (в словах человека и объявлении — `tekst`, на листе — `podpisi`) → копия плана без лестниц
    и уровней без комнат + заметка; иначе тот же план и None (слова листа при лестнице на плане — заметка, почему лестница осталась)."""
    lvs = plan.get('levels') or []
    s_k = urovni_s_komnatami(plan)
    if not lvs or len(s_k) > 1 or dva_urovnya_v_tekste(tekst):
        return plan, None
    slovo = dva_urovnya_na_liste(podpisi)
    if slovo:
        est = sum(len(lv.get('stairs') or []) for lv in lvs) or len(lvs) > 1
        return plan, (f'на листе «{slovo}» — план двух уровней, лестницы и уровни не трогаю' if est else None)
    keep = s_k[0] if s_k else lvs[0]
    n_st = sum(len(lv.get('stairs') or []) for lv in lvs)
    lishnie = len(lvs) - 1
    if not n_st and not lishnie and keep.get('elevation') in (None, 0, 0.0):
        return plan, None
    p2 = {k: v for k, v in plan.items() if k != 'levels'}
    lv = copy.deepcopy(keep)
    if 'stairs' in lv:
        lv['stairs'] = []
    lv.pop('elevation', None)                    # один уровень квартиры стоит на полу, не на высоте второго этажа
    p2['levels'] = [lv]
    return p2, (f'лестниц убрано {n_st}, лишних уровней {lishnie} (уровень {lv.get("id") or "?"}): план одного уровня, '
                f'в словах человека и объявлении нет «двухуровневая» — лестница подъезда (владелец TG 2288)')


def lestnica_vklyucheno() -> bool:
    """Выключатель `lestnica_podezda.json → enabled` (рядом); нет файла или ключа — ВКЛ, как до выключателя.
    ВЫКЛ 08.12 — владелец TG 4562–4570: на /try только ответ нейросети, лестницу подъезда наш код не убирает."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'lestnica_podezda.json'), encoding='utf-8') as f:
            return bool(json.load(f).get('enabled', True))
    except (OSError, ValueError):
        return True


def s_vysotoj(plan, h_m) -> dict:
    """Копия плана: `level.height` каждого уровня = h_m (в единицах плана); h_m нет — высота вне пределов убирается, в пределах остаётся."""
    k = UNIT_M.get(plan.get('units') or 'm') or 1.0
    p2 = copy.deepcopy(plan)
    for lv in p2.get('levels') or []:
        if h_m is not None:
            lv['height'] = round(h_m / k, 4)
        elif lv.get('height') is not None:
            try:
                ok = v_predelah(float(lv['height']) * k) is not None
            except (TypeError, ValueError):
                ok = False
            if not ok:
                lv.pop('height')
    return p2


_NN = None


def _neutral_names():
    """`neutral_names` по пути файла под своим именем — НЕ в `sys.modules['neutral_names']` (как `nomera.py`/`komnaty_tablica.py`: сторож `try_polnyj` проверяет, что этот модуль взят из снимка)."""
    global _NN
    if _NN is None:
        import importlib.util
        import os
        sp = importlib.util.spec_from_file_location('plan_pravila_neutral_names', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'neutral_names.py'))
        _NN = importlib.util.module_from_spec(sp)
        sp.loader.exec_module(_NN)
    return _NN


def sanuzel_vklyucheno() -> bool:
    """Выключатель `rules/imena.json → sanuzel_malenkoe.enabled`; нет файла или ключа — выкл."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'rules', 'imena.json'), encoding='utf-8') as f:
            return bool((json.load(f).get('sanuzel_malenkoe') or {}).get('enabled', False))
    except (OSError, ValueError, AttributeError):
        return False


def dva_tualeta_vklyucheno() -> bool:
    """Выключатель `rules/imena.json → dva_tualeta.enabled`; нет файла или ключа — выкл."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'rules', 'imena.json'), encoding='utf-8') as f:
            return bool((json.load(f).get('dva_tualeta') or {}).get('enabled', False))
    except (OSError, ValueError, AttributeError):
        return False


NEJTR_IMYA = re.compile(r'^\s*(?:(?:комнат\w*|помещени\w*)\s*)?\d*\s*$', re.I)       # имя комнаты плана без слова вида: пусто, «4», «Комната 2», «Помещение»


def _ogr(plan, rid):
    """`neutral_names.ograzhdena` (T-20261202-10 ч.3) или None — судить нельзя / нет shapely: правило молчит, как было."""
    try:
        return _neutral_names().ograzhdena(plan, rid)
    except (ImportError, OSError):
        return None


def _pomeshchenie_vmesto_ulicy(r, rooms) -> str | None:
    """Новое имя комнаты, которую читатель назвал балконом ТОЛЬКО по виду и которую стена не огораживает: «Помещение N» с номером листа («2а», «Комната 4» → «Помещение 4»),
    без номера — первый свободный; имя со словом вида («Кладовая») не трогаем (None)."""
    was = str(r.get('name') or '')
    if not NEJTR_IMYA.match(was):
        return None
    m = re.search(r'\d+\S*', was)
    if m:
        return f'Помещение {m.group(0)}'
    return _neutral_names()._svobodnoe_pomeshchenie(rooms)


# Слово уличной комнаты в подписи/ответе агента → имя. Порядок не важен: берём, только если названо ровно одно.
ULICA_SLOVA = (('Лоджия', r'лодж\w*|loggia'), ('Балкон', r'балкон\w*|balcony'), ('Терраса', r'террас\w*|terrace'))
_DVOJNIKI = ('аa', 'еe', 'оo', 'сc', 'рp', 'хx')          # буквы-двойники кириллица/латиница в номере: «2а» ответа агента = «2a» читателя


def _metka(s) -> str:
    t = ''.join(str(s or '').split()).lower()
    for k, lat in _DVOJNIKI:
        t = t.replace(k, lat)
    return t


def slovo_agenta(metka, otvet) -> str | None:
    """Слово уличной комнаты из ответа агента рядом с номером («Loggia 2а»): только точный номер и только одно названное слово, иначе None."""
    if not metka:
        return None
    nomer = ''.join(next(('[%s]' % p for p in _DVOJNIKI if c in p), re.escape(c)) for c in _metka(metka))
    meta = (otvet or {}).get('meta') or {}
    tekst = ' '.join(str(x) for x in [(otvet or {}).get('name')] + list(meta.values()) if isinstance(x, str))
    est = [slovo for slovo, pat in ULICA_SLOVA if re.search(r'(?:%s)[\s«"„“(№#:-]*%s(?!\w)' % (pat, nomer), tekst, re.I)]
    return est[0] if len(est) == 1 else None


def slovo_ulicy(nazvanie, metka, otvet, tip) -> str:
    """Слово уличной комнаты: из имени строки таблицы → из ответа агента рядом с этим номером («Loggia 2а») → по виду читателя (лоджия/терраса, иначе «Балкон»)."""
    for slovo, pat in ULICA_SLOVA:
        if re.search(pat, str(nazvanie or ''), re.I):
            return slovo
    s_agenta = slovo_agenta(metka, otvet)
    if s_agenta:
        return s_agenta
    return {'loggia': 'Лоджия', 'terrace': 'Терраса'}.get(str(tip or '').lower(), 'Балкон')


def svyazat_ulicu_bez_ploshchadi(otvet, stroki, nomera, po_tochke, metka_imeni, zanyaty=()) -> dict:
    """Уличные строки таблицы БЕЗ площади → комнаты плана (T-20261203-14m, владелец TG 4514) → {id: строка для `pometit_ulicu`}.
    otvet — ответ агента `plan.json` (имена комнат там — номера листа; в plan-clean они уже перенумерованы); stroki — строки `komnaty.json`; nomera — их номера
    (`nomera.sobrat`: номер листа только при `otkuda: list`); po_tochke — {строка: (id комнаты, точка в ней одна)} той же привязкой, что сверка номеров;
    metka_imeni — `nomera.metka_lista`; zanyaty — комнаты, уже связанные по площади. Спорное не связываем: номер и точка показывают разные комнаты; номер у двух
    комнат или строк; только точка — а у комнаты в ответе свой номер, чужое слово или точка не одна; у комнаты напечатана площадь; две строки на одну комнату."""
    rooms = {r['id']: r for r in ((otvet or {}).get('levels') or [{}])[0].get('rooms') or [] if r.get('id')}
    nom = {n.get('stroka'): n for n in nomera or [] if isinstance(n, dict)}
    list_metki = [_metka(n.get('metka')) for n in nom.values() if n.get('otkuda') == 'list']
    take: dict = {}
    for s in stroki or []:
        if not s.get('ulica') or (s.get('ploshchad') or {}).get('znach') is not None:
            continue
        n = nom.get(s.get('nomer')) or {}
        metka = str(n.get('metka') or '') if n.get('otkuda') == 'list' else ''
        po_nomeru = []
        if metka and list_metki.count(_metka(metka)) == 1:
            po_nomeru = [i for i, r in rooms.items() if _metka(metka_imeni(r.get('name'))) == _metka(metka)]
        if len(po_nomeru) > 1:
            continue
        tochka, odna = (po_tochke or {}).get(s.get('nomer')) or (None, False)
        if po_nomeru:
            rid = po_nomeru[0]
            if tochka and tochka != rid:
                continue
            kak = 'по номеру и точке' if tochka else 'по номеру'
        else:
            rid, kak = tochka, 'по точке'
            r = rooms.get(rid) or {}
            imya = str(r.get('name') or '')
            if not odna or metka_imeni(imya) or not (NEJTR_IMYA.match(imya) or any(re.search(p, imya, re.I) for _w, p in ULICA_SLOVA)):
                continue
        r = rooms.get(rid)
        if r is None or rid in zanyaty or isinstance(r.get('area'), (int, float)):
            continue
        slovo = slovo_ulicy(s.get('nazvanie'), metka, otvet, s.get('tip'))
        take.setdefault(rid, []).append({'ulica': True, 'imya': slovo, 'koef': None, 'dve': None, 'bez_podpisi': False,          # имя — одно слово (TG 2334)
                                         'tip': s.get('tip'), 'kak': kak})
    return {rid: v[0] for rid, v in take.items() if len(v) == 1}


def pometit_ulicu(plan, stroki, notes, ne_ulica=None) -> dict:
    """ОДНА пометка «уличная» для всех правил (совет 123 § 3; T-20261130-dver-balkona): комнате плана, которую читатель листа назвал балконом/лоджией
    (`stroki` = {id комнаты: {'ulica': True, 'imya': «Лоджия»|«Балкон», 'koef': 0,51|None, 'dve': «4.1/2.1»|None}}, `try_etazhi.stroki_po_chitatelyu`), ставится `use: balcony`
    (если ещё нет ни `use` балкона, ни `ceiling:false`) и — когда в плане у неё нет слова вида («4», «Помещение 3») — имя по виду/коэффициенту. Дальше окна балкона, окно через
    лоджию, дверь балкона, имена (`neutral_names`), отказ от мебели и потолок в 3D читают одно и то же. Нечего ставить — тот же объект плана."""
    todo = {k: v for k, v in (stroki or {}).items() if isinstance(v, dict) and v.get('ulica')}
    if not todo:
        return plan
    out = copy.deepcopy(plan)
    changed = False
    for lv in out.get('levels') or []:
        for r in lv.get('rooms') or []:
            v = todo.get(r.get('id'))
            if not v:
                continue
            ready = okna_balkona.ulichnaya(r)                       # уже уличная: use/ceiling:false/слово «балкон|лоджия…» в имени — не трогаем (побайтно как было)
            was = r.get('name')
            if not ready and not v.get('dve') and v.get('koef') is None:      # улица ТОЛЬКО по виду читателя (ни слова в плане, ни двух площадей) — догадка: нужна стена (ч.3)
                og = _ogr(out, r.get('id'))
                if og is not None and not og['ok']:
                    if ne_ulica is not None:
                        ne_ulica.add(r.get('id'))
                    nm = _pomeshchenie_vmesto_ulicy(r, lv.get('rooms') or [])
                    if nm and nm != was:
                        r['name'] = nm
                        changed = True
                    notes.append(f'улица по виду без стены: комната {r.get("id")} «{was or ""}» → {r.get("name") or was or "Помещение"}, не балкон: стена закрывает {og["dolya"]:.0%} общей границы (< 80 %), use не ставлю')
                    continue
            if not ready:
                r['use'] = 'balcony'
            if v.get('imya') and NEJTR_IMYA.match(str(was or '')):
                r['name'] = v['imya']
                if v.get('kak'):
                    r['imya_ulicy'] = v['imya']                          # связана без площади: имя держим и в итоге (`imena_po_nomeram`)
            if not ready or r.get('name') != was:
                changed = True
                notes.append(f'улица по листу: комната {r.get("id")} «{was or ""}» → {r.get("name") or was} (use=balcony)'
                             + (f', две площади {v["dve"]}, коэффициент {v["koef"]}' if v.get('dve') else ', вид читателя')
                             + (f', подпись без площади — связь {v["kak"]}' if v.get('kak') else ''))
    return out if changed else plan


def primenit(plan, tekst='', h_teksta=None, gemini=None, podpisi=None, ulichnye=None, stroki=None, imena_opus=None) -> tuple[dict, float | None, str, list]:
    """Оба правила → (план для 3D, высота м или None, откуда высота, заметки для журнала).
    tekst — слова человека + объявление; h_teksta — `listing.ceiling_height` (прежний путь, м); gemini — «ceiling_height_text» как напечатано;
    podpisi — подписи листа (Gemini: имена помещений и итоги) одной строкой — слова о двух уровнях на листе;
    ulichnye — id комнат плана, названных читателем листа балконом/лоджией (правило 4, `okna_balkona`);
    stroki — строки таблицы читателя по комнатам плана (`pometit_ulicu`, `neutral_names.po_pravilam_bez_podpisi`; совет 123): None — как до правила;
    imena_opus — {id: имя из списка v3, как написал Opus} (`neutral_names.imena_opus` ответа агента, T-20261208-04): правила имён их не меняют (пометки use ставятся как были)."""
    notes = []
    p, n = bez_lestnic(plan, tekst, podpisi) if lestnica_vklyucheno() else (plan, None)
    if n:
        notes.append(n)
    ne_ulica = set()                                                      # улица только по виду читателя и без стены (ч.3): не «Балкон», окон и двери балкона не даём
    if stroki:
        p = pometit_ulicu(p, stroki, notes, ne_ulica)                      # ДО окон/двери балкона: они читают пометку use
        cand = [k for k, v in stroki.items() if isinstance(v, dict) and v.get('bez_podpisi') and not v.get('ulica')]
        if cand:
            try:
                NN = _neutral_names()                                       # shapely: нет — без этих имён (строка в журнал), план как был
                # только имя без слова вида ИЛИ проходное слово Opus по виду (Прихожая/Коридор/Холл без подписи на листе — догадка, T-20261202-10 ч.2):
                # «Студия», «Санузел 1» у Opus не трогаем (реплей ekz-20261128: «Студия»→«Кухня» ×3 — ложь)
                zal = {r.get('id') for lv in p.get('levels') or [] for r in lv.get('rooms') or []
                       if NEJTR_IMYA.match(str(r.get('name') or '')) or r.get('name') in NN.HALL_NAMES}
                bez = [k for k in cand if k in zal]
                if bez:
                    p, got = NN.po_pravilam_bez_podpisi(p, bez, snyat_dogadku=True)
                    for i, old, nm, why in got:
                        notes.append(f'имя без подписи на листе: комната {i} «{old or ""}» → «{nm}» ({why})')
            except (ImportError, OSError) as e:
                notes.append(f'имена без подписи на листе: не загрузился neutral_names ({e}) — как было')
        if ulichnye is None:
            ulichnye = {k for k, v in stroki.items() if isinstance(v, dict) and v.get('ulica')}
    if podpisi is not None and dva_tualeta_vklyucheno():                   # два «туалета» без слов на листе: больший — «Ванная», меньший — «Туалет» (ч.4 T-20261202-10)
        try:
            p, got = _neutral_names().dva_tualeta(p, podpisi)
            for i, old, nm, why in got:
                notes.append(f'два туалета: комната {i} «{old or ""}» → «{nm}» ({why})')
        except (ImportError, OSError) as e:
            notes.append(f'два туалета: не загрузился neutral_names ({e}) — как было')
    if sanuzel_vklyucheno():                                               # санузел не подписан и не нарисован → самое маленькое помещение «Санузел» (T-20261207-16, TG 4025/4030)
        try:
            p, got = _neutral_names().sanuzel_malenkoe(p, podpisi, krome=set(ulichnye or ()))
            for i, old, nm, why in got:
                notes.append(f'санузел: комната {i} «{old or ""}» → «{nm}» ({why})')
        except (ImportError, OSError) as e:
            notes.append(f'санузел: не загрузился neutral_names ({e}) — как было')
    if imena_opus:                                                         # имя из списка v3 — как написал Opus: после всех правил имён, ДО правил окон и дверей (T-20261208-04)
        try:
            p, got = _neutral_names().vernut_imena(p, imena_opus)
            for i, old, nm in got:
                notes.append(f'имя из списка v3 — как у Opus: комната {i} «{old or ""}» → «{nm}»')
        except (ImportError, OSError) as e:
            notes.append(f'имя из списка v3: не загрузился neutral_names ({e}) — как было')
    if ulichnye:                                                           # те же «улицы по виду»: из `ulichnye` (читатель листа) — снять не огороженные стеной (окна и дверь балкона им не нужны)
        keep = set()
        for rid in ulichnye:
            r = next((x for lv in p.get('levels') or [] for x in lv.get('rooms') or [] if x.get('id') == rid), None)
            sv = (stroki or {}).get(rid) or {}
            if rid in ne_ulica:
                continue
            if r is not None and not okna_balkona.ulichnaya(r) and not sv.get('dve') and sv.get('koef') is None:
                og = _ogr(p, rid)
                if og is not None and not og['ok']:
                    notes.append(f'улица по виду без стены: комната {rid} — окон и двери балкона не даю (стена закрывает {og["dolya"]:.0%} общей границы)')
                    continue
            keep.add(rid)
        ulichnye = keep
    h_op, h_gem = vysota_plana(p), vysota_teksta(gemini)
    if h_teksta:
        h, src = float(h_teksta), 'объявление'
    elif h_op is not None:
        h, src = h_op, 'лист (Opus)'
    elif h_gem is not None:
        h, src = h_gem, 'лист (Gemini)'
    else:
        h, src = None, 'нет'
    lvs = p.get('levels') or []
    syraya = [lv.get('height') for lv in lvs if lv.get('height') is not None]
    if h is None and (syraya or gemini):
        notes.append(f'высота с листа вне {POTOLOK_M[0]}–{POTOLOK_M[1]} м (Opus {syraya or "—"}, Gemini {gemini!r}) — прежняя')
    elif h is not None:
        notes.append(f'высота потолка {h} м — {src}')
    p1 = obryvki_sten.primenit(s_vysotoj(p, h), notes)                    # Ч1 обрывки стен (TG 4404): выкл — тот же объект плана
    p1 = slipshiesya_dveri.primenit(p1, notes)                            # Ч2 слипшиеся двери — до правил, смотрящих на двери
    p2 = okna_balkona.primenit(p1, notes, ulichnye=ulichnye)             # окна балкона без окон на плане (владелец 30.11): выкл — тот же объект плана
    p2 = dver_balkona.primenit(p2, notes, ulichnye=ulichnye)             # дверь балкона, если её нет (владелец TG 2730/2732): выкл — тот же объект плана
    p2 = vhod_naruzhu.primenit(p2, notes)                                # Ч6 входная дверь наружу (владелец TG 4404): выкл — тот же объект плана
    p2 = steklo_balkona.primenit(p2, notes)                              # Ч3 стекло балкона/лоджии (TG 4452): после двери балкона; выкл — тот же объект плана
    p2 = okna_odinakovye.primenit(p2, notes)                             # Ч4 одна ширина окон фасада: после Ч3; выкл — тот же объект плана
    p2 = podgonka_proemov.primenit(p2, notes)                            # подгонка проёмов к стандарту (TG 7427): последней; выкл — тот же объект плана
    return (p2 if p2 != plan else plan), h, src, notes
