#!/usr/bin/env python3
"""Таблица комнат /try, ход А (план `try-dva-hoda-01`, этап 1а; владелец TG 1948/1961; советник — ответ 87 ❓2, ❓3, ❓6).

Шаг после подписей листа (labels5) и до чтения геометрии; на выходе — `komnaty.json` задания: строка на КАЖДУЮ комнату листа (образец
владельца TG 1965, заменяет TG 3985: безымянная — «Помещение N», N по порядку всех комнат): длина, ширина, площадь. У каждой величины — откуда (`src`: plan | person | listing | calc)
и жёлтая ли клетка (`zhyoltoe`: null | net_nigde | nechitaemo | rashozhdenie). Шаг НИЧЕГО не чистит и не правит лист и подписи — только сводит.

Источники раздельны (ответ 87 ❓3 п.1): лист — читатель `labels6-try` (`reader_labels6_try.py`: задание labels5 слово в слово + запреты A8;
labels5 не трогаем, урок 1105) по одной картинке; слова человека и объявление — разбор кодом `listing.py` (вызов модели по тексту — не на этом этапе).
Запрет на выдумку — заданием читателя (владелец TG 1980: «OCR пока не надо… достаточно хорошего промпта»): числа листа идут как прочитаны.
Проверка по OCR листа (`proverka_ocr` в правилах, сейчас выкл.): число «с плана», которого нет среди чисел OCR, — «?» и `nechitaemo`;
независимо от неё `vydumano()` считает такие числа — мерка для отчёта. Длина = большее, ширина = меньшее. Площадь из сторон — `calc`
(обычной цифрой, в сверку не идёт). Сторона из площади — только при паре «a×b» на листе, а у пары обе стороны уже известны — досчёта стороны
на этапе 1а нет. Площадь полигона сюда не идёт (это сторож П7/П4).
Пороги — `komnaty_rules.json` (с `_why`). Сети нет; OCR — на наших ядрах подпроцессом в venv ocr-trial.

  python tools/floorplan/komnaty_tablica.py list --labels5 L6.json --sheet лист.png [--person-file …] [--listing-file …] [--ocr-cache …] --out komnaty.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
RULES_PATH = HERE / 'komnaty_rules.json'
WS_DIR_DEFAULT = HERE.parent / 'scout' / 'salad' / 'ocr' / 'frozen'      # замороженный words_on_sheet (= снимок voronka, md5 b1287e03)
OCR_PY_DEFAULT = '~/venvs/ocr-trial/bin/python'

ZH_NET = 'net_nigde'
ZH_NECH = 'nechitaemo'
ZH_RASH = 'rashozhdenie'
_NUM = re.compile(r'\d+(?:[.,]\d+)?')
_NUM_Q = re.compile(r'[\d?]+(?:[.,][\d?]+)?')


def rules(path: str | Path | None = None) -> dict:
    return json.loads(Path(path or RULES_PATH).read_text(encoding='utf-8'))


def rules_ver(path: str | Path | None = None) -> str:
    return hashlib.sha256(Path(path or RULES_PATH).read_bytes()).hexdigest()[:12]


# ── числа ────────────────────────────────────────────────────────────────────────────────────────────────────

def _dec(tok: str) -> int:
    m = re.search(r'[.,](\d+)$', tok)
    return len(m.group(1)) if m else 0


def chislo(text) -> dict | None:
    """Напечатанное число (как переписал читатель: «17,6 м²», «12,?», «3200») → {'tekst', 'znach': float|None, 'dec', 'q': есть «?»}.
    Берётся первое число строки; «?» в нём — нечитаемо (`znach` None). Нет числа — None."""
    if text is None:
        return None
    s = str(text).strip()
    m = _NUM_Q.search(s)
    if not m or not re.search(r'[\d?]', m.group(0)):
        return None
    tok = m.group(0)
    if '?' in tok:
        return {'tekst': s, 'znach': None, 'dec': _dec(tok.replace('?', '0')), 'q': True}
    return {'tekst': s, 'znach': float(tok.replace(',', '.')), 'dec': _dec(tok), 'q': False}


def polshaga(dec: int, mnozh: float = 1.0) -> float:
    """Половина единицы последнего знака (в единицах величины): «18» → 0,5; «17,6» → 0,05; мм-текст в метрах — × множитель."""
    return 0.5 * 10.0 ** (-dec) * mnozh


def rashoditsya(a: float, pa: float, b: float, pb: float, dolya: float) -> bool:
    """Жёлтое «расхождение» (ответ 87 ❓2, одна формула на площадь и стороны): |a − b| > max(доля × большее, полшага менее точного)."""
    return abs(a - b) > max(dolya * max(abs(a), abs(b)), max(pa, pb)) + 1e-9


def _dec_iz(raw: str | None, v: float) -> int:
    """Сколько знаков после запятой было у числа `v` в исходной строке текста; не нашли (мм → м) — по самому числу."""
    for t in _NUM.findall(raw or ''):
        if abs(float(t.replace(',', '.')) - v) < 1e-9:
            return _dec(t)
    s = ('%.3f' % v).rstrip('0').rstrip('.')
    return len(s.split('.')[1]) if '.' in s else 0


# ── OCR листа ────────────────────────────────────────────────────────────────────────────────────────────────

def ocr_chisla(lines, R: dict) -> dict:
    """Строки OCR [(текст, уверенность)] → {'chisla': {float}, 'cifry': {строка цифр}, 'pary': {(меньшее, большее)}, 'tekst': весь текст нижним регистром}.
    None (OCR нет) — пустые множества (каждая величина «с плана» станет «?»)."""
    out = {'chisla': set(), 'cifry': set(), 'pary': set(), 'tekst': ''}
    if not lines:
        return out
    sep = re.escape(R.get('para_razdeliteli') or 'x×')
    para = re.compile(r'(\d+(?:[.,]\d+)?)\s*[' + sep + r']\s*(\d+(?:[.,]\d+)?)')
    texts = []
    for ln in lines:
        t, sc = str(ln[0]), float(ln[1])
        if sc < float(R.get('ocr_min_conf', 0.5)):
            continue
        texts.append(t)
        for tok in _NUM.findall(t):
            out['chisla'].add(round(float(tok.replace(',', '.')), 4))
            out['cifry'].add(re.sub(r'\D', '', tok).lstrip('0') or '0')
        for m in para.finditer(t):
            a, b = float(m.group(1).replace(',', '.')), float(m.group(2).replace(',', '.'))
            out['pary'].add((round(min(a, b), 4), round(max(a, b), 4)))
    out['tekst'] = ' '.join(texts).lower().replace('ё', 'е')
    return out


def v_ocr(c: dict | None, O: dict) -> bool:
    return bool(c and c['znach'] is not None and round(c['znach'], 4) in O['chisla'])


def _cifry(c: dict) -> str:
    m = _NUM.search(str(c['tekst']))
    return (re.sub(r'\D', '', m.group(0)).lstrip('0') or '0') if m else ''


def plan_vel(c: dict | None, O: dict, R: dict, znach_m: float | None = None, predel=None) -> dict | None:
    """Величина «с плана»: число читателя + проверка OCR. → {'tekst', 'znach' (в м/м², None = «?»), 'polshaga', 'v_ocr', 'tolko_cifry', 'pochemu'}."""
    if c is None:
        return None
    if c['znach'] is None:
        return {'tekst': c['tekst'], 'znach': None, 'polshaga': None, 'v_ocr': False, 'tolko_cifry': False, 'pochemu': 'знак «?» у читателя'}
    z = c['znach'] if znach_m is None else znach_m
    mn = (z / c['znach']) if c['znach'] else 1.0
    if not R.get('proverka_ocr'):                   # владелец TG 1980: проверки OCR нет — число листа идёт как прочитано (v_ocr = None: не проверялось)
        if predel and not predel[0] <= z <= predel[1]:
            return {'tekst': c['tekst'], 'znach': None, 'polshaga': None, 'v_ocr': None, 'tolko_cifry': False, 'pochemu': 'вне разумных пределов'}
        return {'tekst': c['tekst'], 'znach': round(z, 4), 'polshaga': polshaga(c['dec'], mn), 'v_ocr': None, 'tolko_cifry': False, 'pochemu': None}
    ok = v_ocr(c, O)
    tc = (not ok) and bool(_cifry(c)) and _cifry(c) in O['cifry']
    if not ok and tc and R.get('ocr_tolko_cifry'):
        ok = True
    if predel and not predel[0] <= z <= predel[1]:
        return {'tekst': c['tekst'], 'znach': None, 'polshaga': None, 'v_ocr': ok, 'tolko_cifry': tc, 'pochemu': 'вне разумных пределов'}
    return {'tekst': c['tekst'], 'znach': round(z, 4), 'polshaga': polshaga(c['dec'], mn), 'v_ocr': ok, 'tolko_cifry': tc,
            'pochemu': None if ok else 'числа нет в OCR листа'}


def ocr_stroki(sheet: str | Path, cache: str | Path | None = None, ws_dir: str | Path | None = None, py: str | None = None,
               timeout: float = 600) -> list | None:
    """Строки OCR листа [(текст, уверенность)] — кэш по sha256 файла листа + версии правил OCR; промах — `ocr_stroki.py` в venv ocr-trial.
    Нет venv / сбой — None (таблица тогда честно ставит «?»)."""
    ws = Path(ws_dir or WS_DIR_DEFAULT)
    import ocr_stroki as OS
    hit = OS.cache_get(cache, sheet, ws) if cache else None
    if hit is not None:
        return hit
    pyx = os.path.expanduser(py or os.environ.get('OCR_TRIAL_PY') or OCR_PY_DEFAULT)
    if not os.path.exists(pyx):
        return None
    cmd = [pyx, '-I', str(HERE / 'ocr_stroki.py'), '--ws-dir', str(ws)] + (['--cache', str(cache)] if cache else []) + [str(sheet)]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env={**os.environ, 'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1'})
        last = [x for x in p.stdout.splitlines() if x.strip()]
        return json.loads(last[-1])['stroki'] if p.returncode == 0 and last else None
    except (subprocess.SubprocessError, OSError, ValueError, KeyError):
        return None


# ── сведение ─────────────────────────────────────────────────────────────────────────────────────────────────

def kletka(plan: dict | None, drugie: dict, R: dict, calc: float | None = None) -> dict:
    """Одна клетка таблицы. `drugie` — {'person': (знач, полшага)|None, 'listing': …}.
    Порядок показа: лист (подтверждён OCR) → человек → объявление → лист «?» → посчитано → пусто.
    Жёлтое: нет нигде; нечитаемо (лист есть, но «?» или числа нет в OCR, а других нет); лист ↔ человек/объявление разошлись."""
    k = {'znach': None, 'src': None, 'zhyoltoe': None, 'plan': plan, 'person': None, 'listing': None, 'calc': calc, 's_chem': []}
    for s in ('person', 'listing'):
        if drugie.get(s):
            k[s] = drugie[s][0]
    ok = bool(plan and plan['znach'] is not None and plan['v_ocr'] is not False)      # v_ocr None — проверка выключена, число как прочитано
    if ok:
        k['znach'], k['src'] = plan['znach'], 'plan'
        for s in ('person', 'listing'):
            d = drugie.get(s)
            if d and rashoditsya(plan['znach'], plan['polshaga'], d[0], d[1], float(R['dopusk_dolya'])):
                k['s_chem'].append(s)
        if k['s_chem']:
            k['zhyoltoe'] = ZH_RASH
    elif drugie.get('person'):
        k['znach'], k['src'] = drugie['person'][0], 'person'
    elif drugie.get('listing'):
        k['znach'], k['src'] = drugie['listing'][0], 'listing'
    elif plan:
        k['znach'], k['zhyoltoe'] = '?', ZH_NECH
    elif calc is not None:
        k['znach'], k['src'] = calc, 'calc'
    else:
        k['zhyoltoe'] = ZH_NET
    return k


def _metry(d: dict, c: dict) -> float:
    """Размерное число листа → метры: `value_m` читателя, иначе число (≥ 100 — мм)."""
    vm = d.get('value_m')
    if isinstance(vm, (int, float)) and not isinstance(vm, bool):
        return float(vm)
    return c['znach'] / 1000.0 if c['znach'] >= 100 else c['znach']


def _storony_plan(i: int, l5: dict, O: dict, R: dict, ploshchad: dict | None = None) -> tuple[dict | None, dict | None, bool]:
    """Стороны комнаты `i` с листа → (длина, ширина, пара «a×b»). Размерные числа labels5 этой комнаты (`dims[].room == i`):
    пара — два числа одной строкой «a×b» (OCR или, без OCR, рядом); иначе единственная пара, чьё произведение сходится с напечатанной
    площадью комнаты `ploshchad` (`para_po_ploshchadi`); иначе ровно два числа, одно вдоль горизонтали и одно вдоль вертикали
    (как `passport_load`); иначе сторон нет (не угадываем)."""
    ds = [d for d in (l5.get('dims') or []) if isinstance(d, dict) and d.get('room') == i and not isinstance(d.get('room'), bool)]
    cs = [(d, chislo(d.get('text'))) for d in ds]
    cs = [(d, c) for d, c in cs if c is not None]
    pick, para = None, False
    blizko = float(R.get('para_blizko') or 0)

    def ryadom(d1, d2):                         # «a×b» без OCR: два числа одной комнаты одной строкой — то же направление и центры рядом (сетка 0–1000)
        p1, p2 = d1.get('pt'), d2.get('pt')
        if not (isinstance(p1, (list, tuple)) and isinstance(p2, (list, tuple)) and len(p1) == 2 and len(p2) == 2):
            return False
        try:
            return d1.get('dir') == d2.get('dir') and math.hypot(float(p1[0]) - float(p2[0]), float(p1[1]) - float(p2[1])) <= blizko
        except (TypeError, ValueError):
            return False
    for x in range(len(cs)):
        for y in range(x + 1, len(cs)):
            a, b = cs[x][1], cs[y][1]
            v_ocr_pare = (a['znach'] is not None and b['znach'] is not None
                          and (round(min(a['znach'], b['znach']), 4), round(max(a['znach'], b['znach']), 4)) in O['pary'])
            if v_ocr_pare or (not R.get('proverka_ocr') and ryadom(cs[x][0], cs[y][0])):
                pick, para = (cs[x], cs[y]), True
                break
        if pick:
            break
    if not pick and ploshchad and R.get('para_po_ploshchadi'):
        # пара по площади (директор, приёмка 29.11): из чисел комнаты — пара, чьё произведение сходится с НАПЕЧАТАННОЙ площадью по той же
        # формуле допуска; берётся, только если такая пара единственная (две и больше — не угадываем)
        sk = []
        for x in range(len(cs)):
            for y in range(x + 1, len(cs)):
                a, b = cs[x][1], cs[y][1]
                if a['znach'] is None or b['znach'] is None:
                    continue
                va, vb = _metry(cs[x][0], a), _metry(cs[y][0], b)
                pa, pb = polshaga(a['dec'], va / a['znach'] if a['znach'] else 1.0), polshaga(b['dec'], vb / b['znach'] if b['znach'] else 1.0)
                if not rashoditsya(va * vb, va * pb + vb * pa, ploshchad['znach'], ploshchad['polshaga'], float(R['dopusk_dolya'])):
                    sk.append((cs[x], cs[y]))
        if len(sk) == 1:
            pick = sk[0]
    if not pick and len(cs) == 2 and {cs[0][0].get('dir'), cs[1][0].get('dir')} == {'h', 'v'}:
        pick = (cs[0], cs[1])
    if not pick:
        return None, None, False
    vs = [plan_vel(c, O, R, _metry(d, c) if c['znach'] is not None else None, R.get('storona_m')) for d, c in pick]
    if all(v['znach'] is not None for v in vs):
        vs.sort(key=lambda v: -v['znach'])
    else:                                       # одна сторона «?» — какая из них длина, не знаем: обе «?», число листа остаётся в `tekst`
        vs = [dict(v, znach=None, pochemu=v['pochemu'] or 'вторая сторона «?» — длину и ширину не различить') for v in vs]
    return vs[0], vs[1], para


def vidy(name: str) -> frozenset:
    """Все виды комнаты в имени (корни `listing.KIND_ROOTS`, кроме общего «комната»): «Кухня-гостиная» → {kitchen, living}, «Кухня 4 м2» → {kitchen}."""
    import listing
    out = set()
    for t in re.findall(r'[a-zа-яё]+', str(name or '').lower().replace('ё', 'е')):
        for kind, roots in listing.KIND_ROOTS:
            if kind != 'room' and any(t == r or (len(r) >= 3 and t.startswith(r)) for r in roots):
                out.add(kind)
                break
    return frozenset(out)


def sravnimy(imya_lista: str, tip: str | None, stroka_teksta: str, R: dict) -> bool:
    """Комнату листа и строку текста можно сравнивать? Объединённую комнату (тип из `obedinyonnye_tipy` или ≥ 2 видов в имени) — только
    со строкой о той же объединённой комнате (те же виды); и наоборот: строку о нескольких видах — только с такой же комнатой."""
    vl, vt = vidy(imya_lista), vidy(stroka_teksta)
    obed_l = tip in (R.get('obedinyonnye_tipy') or []) or len(vl) >= 2
    obed_t = len(vt) >= 2
    if not (obed_l or obed_t):
        return True
    return obed_l == obed_t and vl == vt


def _tekst_stroki(names: list[str], text: str, tipy: list | None = None, R: dict | None = None) -> list[dict]:
    """Слова человека / текст объявления → для каждой комнаты листа {'dims': (длина, ширина, полшага_д, полшага_ш)|None, 'area': (м², полшага)|None}
    — разбор кодом `listing.parse_listing` + `listing.match` (по имени, синонимам, виду и номеру; повтор имени — не берём). Пара, где одна
    сторона — объединённая комната, а другая — нет (`sravnimy`), отбрасывается: «кухня 4 м²» не сверяется с «Кухня-гостиная 17,9»."""
    import listing
    R = R or rules()
    tipy = tipy or [None] * len(names)
    out = [{'dims': None, 'area': None} for _ in names]
    if not (text or '').strip() or not names:
        return out
    rows = listing.parse_listing(text)
    if not rows:
        return out
    got, _orph = listing.match([{'name': n, 'dims': None} for n in names], rows)
    for i, g in enumerate(got):
        raw = g.get('text_row')
        if raw is not None and not sravnimy(names[i], tipy[i], raw, R):
            continue
        if g.get('dims_src') == 'text' and g.get('dims'):
            a, b = sorted((float(g['dims'][0]), float(g['dims'][1])), reverse=True)
            out[i]['dims'] = (a, b, polshaga(_dec_iz(raw, a)), polshaga(_dec_iz(raw, b)))
        if g.get('text_area_m2') is not None:
            v = float(g['text_area_m2'])
            out[i]['area'] = (v, polshaga(_dec_iz(raw, v)))
    return out


def _obshchaya_tekst(text: str) -> tuple | None:
    import listing
    t = listing.total_area(text or '')
    if not t:
        return None
    return (float(t['m2']), polshaga(_dec_iz(t.get('raw'), float(t['m2']))))


def _imya(r: dict) -> str:
    return ' '.join(str(r.get('name') or '').split())


def build(l5: dict | None, lines: list | None, person_text: str = '', listing_text: str = '', R: dict | None = None,
          chitatel: str = 'labels6-try') -> dict:
    """Подписи листа (ответ читателя `chitatel`, вид labels5) + строки OCR листа (нужны только при `proverka_ocr`) + слова человека + текст
    объявления → таблица комнат (`komnaty.json`). Чистая функция, без сети и диска."""
    R = R or rules()
    l5 = l5 or {}
    O = ocr_chisla(lines, R)
    rooms = [r for r in (l5.get('rooms') or []) if isinstance(r, dict)]
    # строки — ВСЕ комнаты листа (образец владельца TG 1965, заменяет TG 3985): безымянная — «Помещение N», N — номер по порядку всех комнат;
    # со словами человека/объявления сопоставляются только комнаты с названием на листе («Помещение N» — наше слово, его в тексте нет)
    named = [i for i, r in enumerate(rooms) if _imya(r)]
    tipy_n = [rooms[i].get('type') for i in named]
    per_n = _tekst_stroki([_imya(rooms[i]) for i in named], person_text, tipy_n, R)
    lis_n = _tekst_stroki([_imya(rooms[i]) for i in named], listing_text, tipy_n, R)
    pusto = {'dims': None, 'area': None}
    per = [per_n[named.index(i)] if i in named else pusto for i in range(len(rooms))]
    lis = [lis_n[named.index(i)] if i in named else pusto for i in range(len(rooms))]
    names = [_imya(r) or (R.get('bez_nazvaniya') or 'Помещение %d') % (i + 1) for i, r in enumerate(rooms)]
    stroki = []
    for i, r in enumerate(rooms):
        k = i
        ac = chislo(r.get('area_text'))
        if ac is None and isinstance(r.get('area_m2'), (int, float)) and not isinstance(r.get('area_m2'), bool):
            ac = chislo(str(r['area_m2']))
        ap = plan_vel(ac, O, R, None, R.get('ploshchad_m2'))
        dl, sh, para = _storony_plan(i, l5, O, R, ap if ap and ap['znach'] is not None and ap['v_ocr'] is not False else None)
        cells = {}
        for pole, pv, j in (('dlina', dl, 0), ('shirina', sh, 1)):
            dr = {}
            for s, src in (('person', per[k]), ('listing', lis[k])):
                if src['dims']:
                    dr[s] = (src['dims'][j], src['dims'][2 + j])
            cells[pole] = kletka(pv, dr, R)
        dl_v, sh_v = cells['dlina']['znach'], cells['shirina']['znach']
        calc = round(dl_v * sh_v, 2) if isinstance(dl_v, float) and isinstance(sh_v, float) else None
        dr = {s: src['area'] for s, src in (('person', per[k]), ('listing', lis[k])) if src['area']}
        cells['ploshchad'] = kletka(ap, dr, R, calc)                        # `calc` в клетке — подсказка «посчитано», в сверку не идёт
        name_ocr = all(w in O['tekst'] for w in re.findall(r'[а-яa-z]{3,}', names[k].lower().replace('ё', 'е'))) if O['tekst'] else False
        stroki.append({'nomer': i, 'nazvanie': names[k], 'imya_na_liste': bool(_imya(r)), 'tip': r.get('type'), 'pt': r.get('pt'),
                       'imya_v_ocr': name_ocr if _imya(r) else None, 'para': para, **cells})
    # общая площадь: подпись «общая» листа (как listing.sheet_area: с ключом — она, без ключа — единственная), человек, объявление
    import listing
    tot = [t for t in (l5.get('totals') or []) if isinstance(t, dict) and chislo(t.get('text'))]
    keyed = [t for t in tot if listing.TOTAL_KEY.search(str(t.get('label') or ''))]
    pick = keyed[0] if keyed else (tot[0] if len(tot) == 1 else None)
    tp = plan_vel(chislo(pick.get('text')), O, R, None, R.get('obshchaya_m2')) if pick else None
    dr = {s: v for s, v in (('person', _obshchaya_tekst(person_text)), ('listing', _obshchaya_tekst(listing_text))) if v}
    obsh = {'ploshchad': kletka(tp, dr, R), 'podpis': (pick or {}).get('label')}
    return {'versiya': 1, 'pravila': rules_ver(), 'chitatel': chitatel, 'proverka_ocr': bool(R.get('proverka_ocr')), 'zagolovok': R.get('zagolovok'), 'stolbcy': R.get('stolbcy'),
            'ocr': {'est': bool(lines), 'strok': len(lines or []), 'chisel': len(O['chisla'])},
            'stroki': stroki, 'obshchaya': obsh, 'schet': schet(stroki, obsh)}


def schet(stroki: list, obsh: dict) -> dict:
    """Счёт величин таблицы: откуда, сколько жёлтых по видам; «с плана, но не в OCR» и «совпало бы по одним цифрам» — мерка OCR."""
    c = {'velichin': 0, 'plan': 0, 'person': 0, 'listing': 0, 'calc': 0, ZH_NET: 0, ZH_NECH: 0, ZH_RASH: 0, 'zhyoltyh': 0,
         'plan_prochitano': 0, 'plan_ne_v_ocr': 0, 'plan_tolko_cifry': 0, 'plan_vopros': 0}
    cells = [r[p] for r in stroki for p in ('dlina', 'shirina', 'ploshchad')] + [obsh['ploshchad']]
    for k in cells:
        c['velichin'] += 1
        if k['src']:
            c[k['src']] += 1
        if k['zhyoltoe']:
            c[k['zhyoltoe']] += 1
            c['zhyoltyh'] += 1
        p = k.get('plan')
        if p:
            if p['znach'] is None:
                c['plan_vopros'] += 1
            else:
                c['plan_prochitano'] += 1
                if p['v_ocr'] is False:
                    c['plan_ne_v_ocr'] += 1
                    c['plan_tolko_cifry'] += int(bool(p.get('tolko_cifry')))
    c['strok'] = len(stroki)
    return c


def vydumano(tab: dict, lines: list | None, R: dict | None = None) -> list:
    """Независимая проверка «выдумано = 0»: каждая клетка `src: plan` — её напечатанное число есть среди чисел OCR листа. → список нарушений."""
    R = R or rules()
    O = ocr_chisla(lines, R)
    bad = []
    cells = [(r['nazvanie'], p, r[p]) for r in tab['stroki'] for p in ('dlina', 'shirina', 'ploshchad')] + [('общая', 'ploshchad', tab['obshchaya']['ploshchad'])]
    for name, pole, k in cells:
        if k['src'] != 'plan':
            continue
        c = chislo((k.get('plan') or {}).get('tekst'))
        if not v_ocr(c, O):
            bad.append({'komnata': name, 'pole': pole, 'tekst': (k.get('plan') or {}).get('tekst')})
    return bad


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest='cmd', required=True)
    a1 = sp.add_parser('list')
    a1.add_argument('--labels5', required=True)
    a1.add_argument('--sheet', required=True)
    a1.add_argument('--person-file')
    a1.add_argument('--listing-file')
    a1.add_argument('--ocr-cache')
    a1.add_argument('--ws-dir')
    a1.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    l5 = json.loads(Path(a.labels5).read_text(encoding='utf-8'))
    lines = ocr_stroki(a.sheet, a.ocr_cache, a.ws_dir) if (rules().get('proverka_ocr') or a.ocr_cache) else None   # OCR — по правилу или для мерки
    pt = Path(a.person_file).read_text(encoding='utf-8', errors='replace') if a.person_file else ''
    lt = Path(a.listing_file).read_text(encoding='utf-8', errors='replace') if a.listing_file else ''
    tab = build(l5, lines, pt, lt)
    if lines:
        tab['vydumano'] = vydumano(tab, lines)
    tmp = Path(a.out).with_name('.' + Path(a.out).name + '.tmp')
    tmp.write_text(json.dumps(tab, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, a.out)
    print(json.dumps({'out': a.out, **tab['schet'], 'vydumano': len(tab.get('vydumano') or [])}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
