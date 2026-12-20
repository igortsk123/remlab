#!/usr/bin/env python3
"""Таблица комнат /try, ход А (план `try-dva-hoda-01`, этап 1; владелец TG 1948/1961/1965/1984/1987/1997/2000; советник — ответы 87, 88).

Шаг после подписей листа и до чтения геометрии; на выходе — `komnaty.json` задания: строка на КАЖДУЮ комнату листа (образец владельца
TG 1965: безымянная — «Помещение N») + строка «Общая площадь (без балкона и лоджии)» — всегда жёлтая (TG 1984, ответ 88 ❓2 п.2).
У каждой величины — откуда (`src`: ruki | person | plan | listing | calc) и жёлтая ли клетка (`zhyoltoe`). Шаг лист и подписи НЕ правит.

Источники раздельны (ответ 87 ❓3): лист — читатель `labels6-try` по одной картинке; слова человека — сперва кодом `listing.py`, неразобранное —
моделью ТОЛЬКО по тексту + списку строк листа (`razbor`, ответ 88 ❓1); лист модель разбора не видит, слова человека — читатель листа не видит.
Приоритет (ответ 88 ❓2; TG 2357): руками > текст человека > описание объявления > план > характеристики объявления > посчитано. Победа текста
или описания над планом — клетка жёлтая «на плане X» (+ цитата у текста); длина × ширина ≠ площади строки больше чем на 3 % — вся строка жёлтая (TG 2352);
число, расходящееся с планом в ≥ 3 раза или ровно в 10ⁿ, не побеждает — переспрос строкой под таблицей (без блокировки «Далее»).
OCR листа (TG 1997) — только подсветка: значение не меняет и не стирает; число «с плана», которого нет в OCR (лист + повороты 90°/270°, TG 1997а),
— жёлтое `ne_v_ocr`, если его не подтверждает арифметика (длина × ширина = площадь строки; сумма площадей = общая — TG 2000) и лист не «нечёткий»
(OCR почти ничего не видит — флаг листа `nechyotkij` и строка над таблицей вместо подсветки, TG 1997б).
Журнал правок руками — `pravki` (было → стало, время): вход `--edits` / `<задание>/komnaty-pravki.json` с экрана Э2 (`ekran` — документ экрана,
план try-skvoznoy-02). Пороги и слова — `komnaty_rules.json` (с `_why`).

  python tools/floorplan/komnaty_tablica.py list --labels5 L6.json --sheet лист.png [--person-file …] [--person-parsed razbor.json] [--edits pravki.json]
                                                [--listing-file …] [--ocr-cache …] --out komnaty.json
  python tools/floorplan/komnaty_tablica.py razbor --labels5 L6.json --person-file текст.txt --out razbor.json [--model …] [--trace trace-try.jsonl]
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
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
RULES_PATH = HERE / 'komnaty_rules.json'
WS_DIR_DEFAULT = HERE.parent / 'scout' / 'salad' / 'ocr' / 'frozen'      # замороженный words_on_sheet (= снимок voronka, md5 b1287e03)
OCR_PY_DEFAULT = '~/venvs/ocr-trial/bin/python'

ZH_NET = 'net_nigde'
ZH_NECH = 'nechitaemo'
ZH_RASH = 'rashozhdenie'
ZH_NE_V_OCR = 'ne_v_ocr'           # число листа есть, OCR его на листе не нашёл, арифметика не подтвердила — «проверьте» (TG 1997)
ZH_TEKST = 'iz_teksta'             # число — толкование текста человека моделью, лист его не подтверждает — видно цитату (ответ 88 ❓2 п.1)
ZH_PERESPROS = 'perespros'         # текст расходится с планом в ≥ 3 раза / ровно 10ⁿ — оставлен план, вопрос под таблицей
ZH_OBSH = 'obshchaya'              # общая площадь — жёлтая всегда (TG 1984)
ZH_DSH = 'dsh_ne_ploshchad'        # длина × ширина строки не равна её площади (> proverka_dsh_dolya) — вся строка «проверьте» (владелец TG 2352)
ZH_OPISANIE = 'iz_opisaniya'       # число из описания объявления, листа нет — «проверьте» (владелец TG 2357)
_NUM = re.compile(r'\d+(?:[.,]\d+)?')
_NUM_Q = re.compile(r'[\d?]+(?:[.,][\d?]+)?')
POLYA = ('dlina', 'shirina', 'ploshchad')


def rules(path: str | Path | None = None) -> dict:
    return json.loads(Path(path or RULES_PATH).read_text(encoding='utf-8'))


def rules_ver(path: str | Path | None = None) -> str:
    return hashlib.sha256(Path(path or RULES_PATH).read_bytes()).hexdigest()[:12]


def kvartir(l5: dict | None) -> int | None:
    """Число целых квартир на листе по ответу Gemini (`apartments`, labels8b; T-pravila-98-dobavki). Нет поля (ответ старых версий), не число, не целое, меньше 1 — None."""
    v = (l5 or {}).get('apartments')
    if isinstance(v, bool):
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, str) and v.strip().isdigit():
        v = int(v.strip())
    return v if isinstance(v, int) and v >= 1 else None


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


def pereprosit(a: float, b: float, R: dict) -> bool:
    """Ответ 88 ❓2 п.3 (правило try-ploshchadi п.3): числа расходятся в ≥ perespros_razy раз или ровно в 10ⁿ (145 ↔ 14,5; 3450 мм ↔ 3,45 м) —
    не опечатка ли? Тогда текст не побеждает, а переспрашиваем."""
    if not a or not b or a <= 0 or b <= 0:
        return False
    r = max(a, b) / min(a, b)
    if r >= float(R.get('perespros_razy') or 3):
        return True
    n = round(math.log10(r))
    return n >= 1 and abs(r / 10 ** n - 1) <= float(R['dopusk_dolya'])


def _dec_iz(raw: str | None, v: float) -> int:
    """Сколько знаков после запятой было у числа `v` в исходной строке текста; не нашли (мм → м) — по самому числу."""
    for t in _NUM.findall(raw or ''):
        if abs(float(t.replace(',', '.')) - v) < 1e-9:
            return _dec(t)
    s = ('%.3f' % v).rstrip('0').rstrip('.')
    return len(s.split('.')[1]) if '.' in s else 0


# ── OCR листа ────────────────────────────────────────────────────────────────────────────────────────────────

def ocr_chisla(lines, R: dict) -> dict:
    """Строки OCR [(текст, уверенность[, поворот°])] → {'est': OCR был, 'chisla': {float}, 'chisla0': {float без поворота}, 'cifry', 'pary', 'tekst'}.
    None — OCR не было (подсветки нет); [] — OCR был и ничего не нашёл."""
    out = {'est': lines is not None, 'chisla': set(), 'chisla0': set(), 'cifry': set(), 'pary': set(), 'tekst': ''}
    if not lines:
        return out
    sep = re.escape(R.get('para_razdeliteli') or 'x×')
    para = re.compile(r'(\d+(?:[.,]\d+)?)\s*[' + sep + r']\s*(\d+(?:[.,]\d+)?)')
    texts = []
    for ln in lines:
        t, sc = str(ln[0]), float(ln[1])
        pov = int(ln[2]) if len(ln) > 2 and ln[2] is not None else 0
        if sc < float(R.get('ocr_min_conf', 0.5)):
            continue
        texts.append(t)
        for tok in _NUM.findall(t):
            v = round(float(tok.replace(',', '.')), 4)
            out['chisla'].add(v)
            if pov == 0:
                out['chisla0'].add(v)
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
    """Величина «с плана»: число читателя как прочитано + отметка OCR (только подсветка, TG 1997).
    → {'tekst', 'znach' (в м/м², None = «?» или вне пределов), 'polshaga', 'v_ocr' (True/False; None — OCR не было или выключен), 'povorot', 'tolko_cifry', 'pochemu'}."""
    if c is None:
        return None
    if c['znach'] is None:
        return {'tekst': c['tekst'], 'znach': None, 'polshaga': None, 'v_ocr': False, 'povorot': False, 'tolko_cifry': False, 'pochemu': 'знак «?» у читателя'}
    z = c['znach'] if znach_m is None else znach_m
    mn = (z / c['znach']) if c['znach'] else 1.0
    ok, tc, pov = None, False, False
    if R.get('proverka_ocr') and O.get('est'):
        ok = v_ocr(c, O)
        tc = (not ok) and bool(_cifry(c)) and _cifry(c) in O['cifry']
        if not ok and tc and R.get('ocr_tolko_cifry'):
            ok = True
        pov = bool(ok) and round(c['znach'], 4) not in O['chisla0']          # нашёл только повёрнутый лист
    if predel and not predel[0] <= z <= predel[1]:
        return {'tekst': c['tekst'], 'znach': None, 'polshaga': None, 'v_ocr': ok, 'povorot': pov, 'tolko_cifry': tc, 'pochemu': 'вне разумных пределов'}
    return {'tekst': c['tekst'], 'znach': round(z, 4), 'polshaga': polshaga(c['dec'], mn), 'v_ocr': ok, 'povorot': pov, 'tolko_cifry': tc,
            'pochemu': 'числа нет в OCR листа' if ok is False else None}


def ocr_stroki(sheet: str | Path, cache: str | Path | None = None, ws_dir: str | Path | None = None, py: str | None = None,
               timeout: float = 900, povoroty=None) -> list | None:
    """Строки OCR листа [(текст, уверенность, поворот°)] — кэш по sha256 файла листа + версии правил OCR + поворотам; промах — `ocr_stroki.py`
    в venv ocr-trial. Повороты — `ocr_povoroty` правил. Нет venv / сбой — None (подсветки OCR тогда нет)."""
    ws = Path(ws_dir or WS_DIR_DEFAULT)
    pov = list(povoroty if povoroty is not None else (rules().get('ocr_povoroty') or [0]))
    import ocr_stroki as OS
    hit = OS.cache_get(cache, sheet, ws, pov) if cache else None
    if hit is not None:
        return hit
    pyx = os.path.expanduser(py or os.environ.get('OCR_TRIAL_PY') or OCR_PY_DEFAULT)
    if not os.path.exists(pyx):
        return None
    cmd = [pyx, '-I', str(HERE / 'ocr_stroki.py'), '--ws-dir', str(ws), '--povoroty', ','.join(str(p) for p in pov)] + \
          (['--cache', str(cache)] if cache else []) + [str(sheet)]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env={**os.environ, 'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1'})
        last = [x for x in p.stdout.splitlines() if x.strip()]
        return json.loads(last[-1])['stroki'] if p.returncode == 0 and last else None
    except (subprocess.SubprocessError, OSError, ValueError, KeyError):
        return None


# ── сведение одной клетки ────────────────────────────────────────────────────────────────────────────────────

def kletka(plan: dict | None, drugie: dict, R: dict, calc: float | None = None, ruki=None, svid: bool = False, nechyotkij: bool = False) -> dict:
    """Одна клетка. `drugie` — {'person': {'znach','polshaga','citata','primerno','iz': kod|model}|None, 'opisanie': (знач, полшага)|None,
    'listing': (знач, полшага)|None}; `ruki` — {'stalo': число|None} последней правки руками; `svid` — число листа подтверждено арифметикой;
    `nechyotkij` — лист нечёткий. `opisanie` — число из ТЕКСТА описания объявления, `listing` — характеристики карточки / прочий текст объявления.
    Приоритет: руками > текст человека > описание объявления > план > характеристики > «?» листа > посчитано > пусто (ответ 88 ❓2; описание выше
    листа — владелец TG 2357). Описание, расходящееся с планом, встаёт в клетку жёлтым «на плане N»; в ≥ 3 раза / 10ⁿ — скорее чужое число:
    план остаётся, клетка жёлтая. Характеристики при листе в клетку не идут — только сверка (жёлтое при расхождении, если описание не подтвердило)."""
    k = {'znach': None, 'src': None, 'zhyoltoe': None, 'plan': plan, 'person': None, 'opisanie': None, 'listing': None, 'calc': calc, 's_chem': [],
         'na_plane': None, 'citata': None, 'perespros': None, 'svidetel': bool(svid), 'polshaga': None}
    per, opi, lis = drugie.get('person'), drugie.get('opisanie'), drugie.get('listing')
    if per:
        k['person'], k['citata'] = per['znach'], per.get('citata')
    if opi:
        k['opisanie'] = opi[0]
    if lis:
        k['listing'] = lis[0]
    pz = plan['znach'] if plan and plan['znach'] is not None else None
    dol = float(R['dopusk_dolya'])
    if ruki is not None:                            # слово человека в клетке — подтверждено (журнал правок), не жёлтое
        k['znach'], k['src'], k['polshaga'] = ruki.get('stalo'), 'ruki', 0.0
        if pz is not None and (ruki.get('stalo') is None or abs(float(ruki['stalo']) - pz) > 1e-9):
            k['na_plane'] = plan['tekst']
        return k
    if pz is not None:
        k['znach'], k['src'], k['polshaga'] = pz, 'plan', plan['polshaga']
        podtv = False
        if per and not per.get('primerno'):
            if rashoditsya(pz, plan['polshaga'], per['znach'], per['polshaga'], dol):
                k['s_chem'].append('person')
                if pereprosit(pz, per['znach'], R):
                    k['zhyoltoe'], k['perespros'] = ZH_PERESPROS, per['znach']
                else:
                    k['znach'], k['src'], k['zhyoltoe'], k['na_plane'] = per['znach'], 'person', ZH_RASH, plan['tekst']
                    k['polshaga'] = per['polshaga']
                return k
            podtv = True
        opi_podtv = False
        if opi and not podtv:                       # слова человека подтвердили план — описание ниже их, не спорит
            if rashoditsya(pz, plan['polshaga'], opi[0], opi[1], dol):
                k['s_chem'].append('opisanie')
                k['zhyoltoe'] = ZH_RASH
                if not pereprosit(pz, opi[0], R):
                    k['znach'], k['src'], k['na_plane'], k['polshaga'] = opi[0], 'opisanie', plan['tekst'], opi[1]
                return k
            podtv = opi_podtv = True
        if lis and not opi_podtv:                   # описание подтвердило план — характеристики (ниже обоих) не красят
            if rashoditsya(pz, plan['polshaga'], lis[0], lis[1], dol):
                k['s_chem'].append('listing')
                k['zhyoltoe'] = ZH_RASH
                return k
            podtv = True
        if plan.get('v_ocr') is False and not (podtv or svid or nechyotkij):
            k['zhyoltoe'] = ZH_NE_V_OCR
        return k
    if per:
        k['znach'], k['src'], k['polshaga'] = per['znach'], 'person', per['polshaga']
        if per.get('iz') == 'model' or per.get('primerno'):
            k['zhyoltoe'] = ZH_TEKST
    elif opi:                                       # листа нет — число описания, жёлтое «из описания объявления» (TG 2357: число описания в клетке — жёлтое)
        k['znach'], k['src'], k['polshaga'], k['zhyoltoe'] = opi[0], 'opisanie', opi[1], ZH_OPISANIE
    elif lis:
        k['znach'], k['src'], k['polshaga'] = lis[0], 'listing', lis[1]
    elif plan:
        k['znach'], k['zhyoltoe'] = '?', ZH_NECH
    elif calc is not None:
        k['znach'], k['src'] = calc, 'calc'
    else:
        k['zhyoltoe'] = ZH_NET
    return k


def _chislo_kletki(k: dict) -> float | None:
    v = k.get('znach')
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def dsh_ne_ploshchad(cells: dict, R: dict) -> bool:
    """Правило строки (владелец TG 2352: «умножай длину на ширину; не сходится с площадью — подсвечивать всё жёлтым»): у строки есть длина, ширина
    и площадь (любой источник, кроме «посчитано» нами) и |Д×Ш − S| > max(proverka_dsh_dolya × S, полшага округления: Д·½ш + Ш·½д + ½S).
    Не «расхождение двух источников» (dopusk_dolya, 5 %) и не свидетель OCR (svidetel_dopusk_dolya, 0 — только снимает ne_v_ocr): своя доля, 3 %."""
    dolya = R.get('proverka_dsh_dolya')
    if dolya is None:
        return False
    d, s, p = (cells.get(x) or {} for x in POLYA)
    if any(k.get('src') in (None, 'calc') or _chislo_kletki(k) is None for k in (d, s, p)):
        return False
    dz, sz, pz = _chislo_kletki(d), _chislo_kletki(s), _chislo_kletki(p)
    pd, ps, pp = (float(k.get('polshaga') or 0.0) for k in (d, s, p))
    return abs(dz * sz - pz) > max(float(dolya) * pz, dz * ps + sz * pd + pp) + 1e-9


def dsh_pokrasit(cells: dict, R: dict) -> bool:
    """Длина × ширина ≠ площади → все три клетки строки жёлтые `ZH_DSH`; клетка, уже жёлтая по своей причине, её сохраняет (она точнее), клетка
    «руками» — нет (слово человека подтверждено журналом правок). → сработало ли правило (признак строки `dsh_ne_ploshchad`)."""
    if not dsh_ne_ploshchad(cells, R):
        return False
    for x in POLYA:
        k = cells[x]
        if k.get('src') != 'ruki' and not k.get('zhyoltoe'):
            k['zhyoltoe'] = ZH_DSH
    return True


_SS = None


def _s_sajta():
    """`etazhi/s_sajta.py` (метка части «описание» в тексте объявления с сайта — один источник, его правила) — по пути файла, под своим именем,
    как `_imya_plana`: в `sys.modules['s_sajta']` не попадает. Не загрузился — None (весь текст объявления — характеристики, как было)."""
    global _SS
    if _SS is None:
        try:
            import importlib.util
            sp = importlib.util.spec_from_file_location('komnaty_s_sajta', HERE / 'etazhi' / 's_sajta.py')
            _SS = importlib.util.module_from_spec(sp)
            sp.loader.exec_module(_SS)
        except Exception:  # noqa: BLE001
            _SS = False
    return _SS or None


def chasti_obyavleniya(listing_text: str) -> tuple[str, str]:
    """Текст объявления → (характеристики, описание) по метке `s_sajta` (TG 2357). Нет метки / модуля — (весь текст, '')."""
    ss = _s_sajta()
    if not ss or not (listing_text or '').strip():
        return listing_text or '', ''
    try:
        return ss.chasti(listing_text)
    except Exception:  # noqa: BLE001 — нет правил s_sajta: как было
        return listing_text or '', ''


# ── стороны листа ────────────────────────────────────────────────────────────────────────────────────────────

def _metry(d: dict, c: dict) -> float:
    """Размерное число листа → метры: `value_m` читателя, иначе число (≥ 100 — мм)."""
    vm = d.get('value_m')
    if isinstance(vm, (int, float)) and not isinstance(vm, bool):
        return float(vm)
    return c['znach'] / 1000.0 if c['znach'] >= 100 else c['znach']


def _storony_plan(i: int, l5: dict, O: dict, R: dict, ploshchad: dict | None = None) -> tuple[dict | None, dict | None, bool]:
    """Стороны комнаты `i` с листа → (длина, ширина, пара «a×b»). Размерные числа читателя этой комнаты (`dims[].room == i`):
    пара — два числа одной строкой «a×b» (строкой OCR или рядом у читателя); иначе единственная пара, чьё произведение сходится с напечатанной
    площадью `ploshchad` (`para_po_ploshchadi`); иначе ровно два числа h + v; иначе сторон нет (не угадываем)."""
    ds = [d for d in (l5.get('dims') or []) if isinstance(d, dict) and d.get('room') == i and not isinstance(d.get('room'), bool)]
    cs = [(d, chislo(d.get('text'))) for d in ds]
    cs = [(d, c) for d, c in cs if c is not None]
    pick, para = None, False
    blizko = float(R.get('para_blizko') or 0)

    def ryadom(d1, d2):                         # «a×b» у читателя: два числа одной комнаты одной строкой — то же направление и центры рядом (сетка 0–1000)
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
            if v_ocr_pare or ryadom(cs[x][0], cs[y][0]):
                pick, para = (cs[x], cs[y]), True
                break
        if pick:
            break
    if not pick and ploshchad and R.get('para_po_ploshchadi'):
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


# ── арифметика — второй свидетель (TG 2000) ─────────────────────────────────────────────────────────────────

def _est(p) -> bool:
    return bool(p) and p.get('znach') is not None


def ulica(nazvanie: str, tip, R: dict) -> bool:
    """Балкон/лоджия/терраса — по типу читателя или корню названия (правило `ulica_*`): в общую «без балкона и лоджии» не входит."""
    t = str(nazvanie or '').lower().replace('ё', 'е')
    return tip in (R.get('ulica_tipy') or []) or any(k in t for k in (R.get('ulica_korni') or []))


def svideteli(ryady: list, tp: dict | None, uli: list, R: dict) -> set:
    """Числа листа, подтверждённые арифметикой: {(i, pole)} и ('obshchaya', 'ploshchad').
    (1) длина × ширина сходится с площадью той же строки (полшага произведения = a·полшага_b + b·полшага_a);
    (2) сумма площадей строк (все или без балконов/лоджий) сходится с общей.
    «Сходится» — с точностью до округления печатных цифр (сумма полшагов обеих сторон) плюс доля `svidetel_dopusk_dolya` (0): допуск 5 % «расхождения»
    здесь не годится — 5 % от общей ≈ 2,5 м² прикрывали подменённое число комнаты (контроль +0,37: 18 из 96 не пойманы). Свидетель засчитывается числу, только если в том же равенстве
    есть другое число, найденное OCR (`svidetel_nuzhen_ocr`): три нечитаемых числа, сошедшихся друг с другом, — могла досчитать модель."""
    out = set()
    if not R.get('svidetel_arifmetika'):
        return out
    dol = float(R.get('svidetel_dopusk_dolya') or 0)
    nuzhen = bool(R.get('svidetel_nuzhen_ocr', True))

    def rashoditsya(a, pa, b, pb, dolya):                   # свидетель: ошибки округления обеих сторон складываются; доля — своя (svidetel_dopusk_dolya)
        return abs(a - b) > max(dolya * max(abs(a), abs(b)), pa + pb) + 1e-9

    def zachest(chleny):
        for key, p in chleny:
            if p.get('v_ocr') is False and (not nuzhen or any(q.get('v_ocr') is True for k2, q in chleny if k2 != key)):
                out.add(key)
    for i, (ap, dl, sh) in enumerate(ryady):
        if _est(ap) and _est(dl) and _est(sh):
            pr = dl['znach'] * sh['znach']
            if not rashoditsya(pr, dl['znach'] * sh['polshaga'] + sh['znach'] * dl['polshaga'], ap['znach'], ap['polshaga'], dol):
                zachest([((i, 'ploshchad'), ap), ((i, 'dlina'), dl), ((i, 'shirina'), sh)])
    if _est(tp):
        vse = [(i, ap) for i, (ap, _d, _s) in enumerate(ryady) if _est(ap)]
        for nabor in (vse, [(i, ap) for i, ap in vse if not uli[i]]):
            if not nabor:
                continue
            s = sum(ap['znach'] for _i, ap in nabor)
            ps = sum(ap['polshaga'] for _i, ap in nabor)
            if not rashoditsya(s, ps, tp['znach'], tp['polshaga'], dol):
                zachest([((i, 'ploshchad'), ap) for i, ap in nabor] + [(('obshchaya', 'ploshchad'), tp)])
                break
    return out


# ── слова человека: код (listing.py) ────────────────────────────────────────────────────────────────────────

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
    """Слова человека / текст объявления → для каждой комнаты листа {'dims': (длина, ширина, полшага_д, полшага_ш)|None, 'area': (м², полшага)|None,
    'raw': строка текста} — разбор кодом `listing.parse_listing` + `listing.match`. Объединённая ↔ одиночная (`sravnimy`) — не пара."""
    import listing
    R = R or rules()
    tipy = tipy or [None] * len(names)
    out = [{'dims': None, 'area': None, 'raw': None} for _ in names]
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
            out[i]['raw'] = raw
        if g.get('text_area_m2') is not None:
            v = float(g['text_area_m2'])
            out[i]['area'] = (v, polshaga(_dec_iz(raw, v)))
            out[i]['raw'] = raw
    return out


def _obshchaya_tekst(text: str) -> tuple | None:
    import listing
    t = listing.total_area(text or '')
    if not t:
        return None
    return (float(t['m2']), polshaga(_dec_iz(t.get('raw'), float(t['m2']))), t.get('raw'))


ITOG_NE_ZHILYE = ('kitchen', 'kitchen_living', 'bathroom', 'wc')     # кухни и санузлы — не жилая площадь (БТИ)
_ITOG_EDINICY = re.compile(r'(?:кв\.?\s*м|[мm]\s*[²2](?!\d))', re.I)


def itog(text, summa: float | None, summa_bez_kuhni: float | None, dolya: float) -> dict:
    """Итог листа из НЕСКОЛЬКИХ чисел («46.62/83.35/87.30» — жилая / общая / с балконами; директор router 30.11) → какое из них
    общая и какое жилая. Правило общее: «общая» — наименьшее число, не меньше суммы комнат листа (без балконов; допуск чтения `dolya`) и не больше
    наибольшего; «жилая» — наибольшее из прочих, меньше общей и не больше суммы комнат без кухонь и санузлов (`ITOG_NE_ZHILYE`, тот же допуск).
    Одно число, суммы нет или ни одно не подходит под общую — как было: первое число строки (`chislo`), жилой нет.
    → {'obshchaya': chislo|None, 'zhilaya': chislo|None}."""
    c0 = chislo(text)
    if c0 is None:
        return {'obshchaya': None, 'zhilaya': None}
    vse = [c for m in _NUM_Q.finditer(_ITOG_EDINICY.sub(' ', str(text))) for c in [chislo(m.group(0))] if c and c['znach'] is not None]
    if len(vse) < 2 or not summa or summa <= 0:
        return {'obshchaya': c0, 'zhilaya': None}
    mx = max(c['znach'] for c in vse)
    ob = [c for c in vse if summa * (1 - dolya) <= c['znach'] <= mx]
    if not ob:
        return {'obshchaya': c0, 'zhilaya': None}
    obsh = min(ob, key=lambda c: c['znach'])
    zh = [c for c in vse if c['znach'] < obsh['znach'] and summa_bez_kuhni and c['znach'] <= summa_bez_kuhni * (1 + dolya)]
    return {'obshchaya': obsh, 'zhilaya': max(zh, key=lambda c: c['znach']) if zh else None}


def _imya(r: dict) -> str:
    return ' '.join(str(r.get('name') or '').split())


def _komnaty(l5: dict | None) -> list:
    return [r for r in ((l5 or {}).get('rooms') or []) if isinstance(r, dict)]


def _nn():
    """`etazhi/neutral_names` по пути файла под своим именем (НЕ в `sys.modules['neutral_names']` — сторож `try_polnyj` проверяет, что `neutral_names`
    взят из снимка кода, и чужой модуль в процессе его бы остановил). Не загрузился (нет shapely) — False."""
    global _NN
    if _NN is None:
        try:
            import importlib.util
            sp = importlib.util.spec_from_file_location('komnaty_neutral_names', HERE / 'etazhi' / 'neutral_names.py')
            _NN = importlib.util.module_from_spec(sp)
            sp.loader.exec_module(_NN)
        except Exception:  # noqa: BLE001 — нет shapely и т.п.: имена как на листе
            _NN = False
    return _NN


def _imya_plana(name: str, tip=None) -> str:
    """Имя строки как в плане — ОДИН источник `etazhi/neutral_names.table_name` (голый «2» → «Комната 2», «Hall» → «Прихожая»; T-try-E8 (В)).
    Не загрузился (нет shapely) — имя как на листе."""
    nn = _nn()
    return nn.table_name(name, tip) if nn else name


def _imya_po_vidu(r: dict, R: dict) -> str:
    """Имя строки читателя БЕЗ подписи на листе по доказательству листа (совет 123 § 2, п.1–2 и 6; выключатель `bez_podpisi_po_pravilam`): две площади в полосе → «Лоджия»/«Балкон»
    по коэффициенту; иначе вид читателя из `TABLE_KINDS` (балкон, лоджия, терраса, санузел, туалет, кухня) → имя вида, как у голого номера. Нет доказательства или правило выкл — ''."""
    if _imya(r) or not bez_podpisi_po_pravilam():
        return ''
    dv = dve_stroki(r)
    if dv:
        return imya_ulicy(dv)
    nn = _nn()
    return nn.imya_po_vidu(r.get('type')) if nn else ''


_NN = None


def _imya_sopost(r: dict) -> str:
    """Имя комнаты для сопоставления со словами человека/объявления: имя вида по типу читателя («Кухня 3», «Балкон 2а»), иначе имя с листа —
    «кухня 11 м2» находит строку «3», которую читатель назвал кухней по виду."""
    d = _imya_plana(_imya(r), r.get('type'))
    return d if vidy(d) else _imya(r)


def _nazvaniya(rooms: list, R: dict) -> list:
    return [_imya_plana(_imya(r), r.get('type')) or _imya_po_vidu(r, R) or (R.get('bez_nazvaniya') or 'Помещение %d') % (i + 1) for i, r in enumerate(rooms)]


# ── слова человека: модель по тексту (ответ 88 ❓1) ─────────────────────────────────────────────────────────

RAZBOR_ID = 'try-razbor-teksta'
RAZBOR_VER = '1'
RAZBOR_ZADANIE = """Ты разбираешь текст, который человек написал о своей квартире. Даны СПИСОК СТРОК таблицы комнат (прочитаны с плана квартиры: номер строки, название, числа с плана) и ТЕКСТ человека.
Найди в тексте каждую фразу, где названа величина помещения этой квартиры: площадь (м²), длина или ширина (м); а также общую площадь квартиры и жилую площадь.

Правила:
1. Бери только то, что написано в тексте. Число переписывай как в тексте («10,87», «18»). Ничего не считай, не складывай, не округляй, не переводи единицы.
2. citata — дословный кусок текста (подряд, как есть), в котором стоят и название помещения, и это число.
3. ssylka — к какой строке списка относится фраза:
   - номер строки — если фраза точно о ней: по названию; строку без названия («Помещение N») — только если число фразы равно числу этой строки и других подходящих строк нет;
   - "neskolko" — одна величина сразу на несколько строк (например «кухня-гостиная 25», а в списке кухня и гостиная отдельно); тогда в stroki — номера этих строк;
   - "novaya" — такого помещения в списке нет;
   - "ne_ponyal" — неясно, к какой строке (подходят две и больше, или по названию не узнать). Не угадывай.
4. Не величины помещений квартиры — НЕ бери: высота потолков, диагональ телевизора, длина мебели или шкафа, номера домов, школ, садов, площадь подвала, кладовой вне квартиры, участка, двора, этажи, годы, цены, расстояния, время.
5. «более», «почти», «около», «примерно», «больше», «до» перед числом → primerno: true.
6. Общая площадь квартиры — только в obshchaya; если сказано, что она с балконом или лоджией, — s_balkonom: true. «Жилая площадь» — только в zhilaya, не в общую и не в комнату.
7. Одна фраза о двух помещениях («комнаты 16 и 11») — два элемента с одной цитатой.
8. Размеры «3,2 на 4,5» / «3,2×4,5» — dlina и shirina (как написано, порядок не важен).

Ответ — только JSON, без пояснений:
{"komnaty":[{"ssylka":3,"stroki":[],"nazvanie":"как в тексте","ploshchad":"14,8","dlina":null,"shirina":null,"primerno":false,"citata":"..."}],
 "obshchaya":{"znach":"55,7","s_balkonom":false,"primerno":false,"citata":"..."},
 "zhilaya":{"znach":"43","citata":"..."}}
Нет общей или жилой в тексте — null. Нет ни одной величины — "komnaty": []."""


def spisok_strok(l5: dict | None, R: dict | None = None) -> list:
    """Строки листа для модели разбора (ответ 88 ❓1: номер, название, числа с листа текстом; картинки нет). Номер — с 1."""
    R = R or rules()
    rooms = _komnaty(l5)
    names = _nazvaniya(rooms, R)
    out = []
    for i, r in enumerate(rooms):
        ch = [str(r.get('area_text'))] if r.get('area_text') not in (None, '') else []
        ch += [str(d.get('text')) for d in ((l5 or {}).get('dims') or []) if isinstance(d, dict) and d.get('room') == i and d.get('text') not in (None, '')]
        out.append({'nomer': i + 1, 'nazvanie': names[i], 'chisla': ch})
    return out


def _norm(s) -> str:
    s = str(s or '').lower().replace('ё', 'е')
    s = re.sub(r'[‐-―−]', '-', s).replace(' ', ' ').replace('«', '"').replace('»', '"')
    return ' '.join(s.split())


def _znach_teksta(v) -> dict | None:
    c = chislo(v) if v not in (None, '') else None
    return c if c and c['znach'] is not None else None


def proverit_razbor(otvet: dict | None, text: str, n_strok: int) -> dict:
    """Проверка ответа модели КОДОМ (выдумка не проходит): цитата — дословно из текста; каждое число элемента — среди чисел цитаты;
    ssylka — номер существующей строки / neskolko (≥ 2 существующих строк) / novaya / ne_ponyal, иначе ne_ponyal. → {'komnaty', 'obshchaya', 'zhilaya', 'otbrosheno'}."""
    T = _norm(text)
    out = {'komnaty': [], 'obshchaya': None, 'zhilaya': None, 'otbrosheno': []}
    otvet = otvet if isinstance(otvet, dict) else {}

    def cit_ok(cit, vals):
        c = _norm(cit)
        if not c or c not in T:
            return 'цитаты нет в тексте'
        cn = [float(x.replace(',', '.')) for x in _NUM.findall(c)]
        for v in vals:
            z = _znach_teksta(v)
            if z is None or not any(abs(z['znach'] - x) < 1e-9 for x in cn):
                return 'числа %r нет в цитате' % (v,)
        return None
    for it in otvet.get('komnaty') or []:
        if not isinstance(it, dict):
            continue
        vals = [it.get(f) for f in POLYA if it.get(f) not in (None, '')]
        if not vals:
            out['otbrosheno'].append({'element': it, 'pochemu': 'нет числа'})
            continue
        bad = cit_ok(it.get('citata'), vals)
        if bad:
            out['otbrosheno'].append({'element': it, 'pochemu': bad})
            continue
        s = it.get('ssylka')
        st = [x for x in (it.get('stroki') or []) if isinstance(x, int) and not isinstance(x, bool) and 1 <= x <= n_strok]
        if isinstance(s, str) and s.strip().isdigit():
            s = int(s.strip())
        if isinstance(s, int) and not isinstance(s, bool):
            s = s if 1 <= s <= n_strok else 'ne_ponyal'
        elif s == 'neskolko':
            s = s if len(set(st)) >= 2 else 'ne_ponyal'
        elif s not in ('novaya', 'ne_ponyal'):
            s = 'ne_ponyal'
        out['komnaty'].append({'ssylka': s, 'stroki': sorted(set(st)) if s == 'neskolko' else [], 'nazvanie': str(it.get('nazvanie') or ''),
                               **{f: (str(it[f]) if it.get(f) not in (None, '') else None) for f in POLYA},
                               'primerno': bool(it.get('primerno')), 'citata': str(it.get('citata'))})
    for pole in ('obshchaya', 'zhilaya'):
        o = otvet.get(pole)
        if isinstance(o, dict) and o.get('znach') not in (None, ''):
            bad = cit_ok(o.get('citata'), [o.get('znach')])
            if bad:
                out['otbrosheno'].append({'element': {pole: o}, 'pochemu': bad})
            else:
                out[pole] = {'znach': str(o['znach']), 'citata': str(o.get('citata')), 's_balkonom': bool(o.get('s_balkonom')),
                             'primerno': bool(o.get('primerno'))}
    return out


def _json_iz(raw: str):
    m = re.search(r'\{.*\}', raw or '', re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except ValueError:
        return None


def utc_iso(t: float | None = None) -> str:
    """Время шага трейса — UTC с поясом, ISO «…Z» с миллисекундами (директор 29.11, разведка router-1: иначе при выгрузке в generation_steps
    разъедется с прогоном)."""
    import datetime
    d = datetime.datetime.fromtimestamp(time.time() if t is None else t, datetime.timezone.utc)
    return d.isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def shag_trace(path, shag: dict) -> None:
    """Шаг трейсинга /try — строкой JSON в поля `generation_steps` (lib/trace/types.ts StepRow): stepName, kind, provider, model, promptId,
    promptVersion, promptText, params, inputText, outputText, status, errorKind, errorMessage, latencyMs, costUsd, startedAt, finishedAt.
    В БД /try не пишет (разрыв — директору 29.11); ключей и картинок в записи нет (картинка — путём и sha256)."""
    if not path:
        return
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'a', encoding='utf-8') as f:
        f.write(json.dumps(shag, ensure_ascii=False) + '\n')


def nuzhen_razbor(person_text: str, l5: dict | None, R: dict | None = None) -> bool:
    """Звать модель, только если код (`listing.py`) разобрал не всё: в тексте есть число вне строк, которые код сопоставил со строками листа."""
    R = R or rules()
    t = person_text or ''
    if not _NUM.search(t):
        return False
    rooms = _komnaty(l5)
    named = [i for i, r in enumerate(rooms) if _imya(r)]
    kod = _tekst_stroki([_imya_sopost(rooms[i]) for i in named], t, [rooms[i].get('type') for i in named], R)
    ost = t
    for g in kod:
        if g.get('raw'):
            ost = ost.replace(g['raw'], ' ')
    return bool(_NUM.search(ost))


def razbor(person_text: str, l5: dict | None, chat=None, model: str | None = None, R: dict | None = None, trace=None) -> dict:
    """Один вызов модели разбора по тексту человека + списку строк листа (ответ 88 ❓1). → {'model','usd','sec','otvet' (проверен кодом),
    'json_ok','finish'}. Сбой вызова — исключение наверх (шаг /try его ловит); трейс — `shag_trace`."""
    R = R or rules()
    model = model or R.get('razbor_model')
    spisok = spisok_strok(l5, R)
    text = (person_text or '')[:int(R.get('razbor_max_znakov') or 5000)]
    zad = RAZBOR_ZADANIE + '\n\nСПИСОК СТРОК:\n' + json.dumps(spisok, ensure_ascii=False) + '\n\nТЕКСТ:\n' + text
    if chat is None:
        sys.path.insert(0, str(HERE.parent / 'scout'))
        import llm_gateway
        chat = llm_gateway.chat
    params = {'temperature': 0, 'max_tokens': int(R.get('razbor_max_tok') or 4000), 'reasoning_effort': R.get('razbor_reasoning') or 'low'}
    t0 = time.time()
    st = utc_iso()
    shag = {'stepName': 'try_razbor_teksta', 'kind': 'text', 'provider': 'vercel-gateway', 'model': model, 'promptId': RAZBOR_ID, 'promptVersion': RAZBOR_VER,
            'promptText': RAZBOR_ZADANIE, 'params': params, 'inputText': json.dumps({'spisok': spisok, 'tekst': text}, ensure_ascii=False), 'startedAt': st}
    try:
        resp = chat(model, [{'role': 'user', 'content': zad}], timeout=120, tries=3, direct_fallback=False, **params)
    except Exception as e:  # noqa: BLE001 — записать шаг с ошибкой и отдать наверх
        shag_trace(trace, {**shag, 'outputText': None, 'status': 'error', 'errorKind': type(e).__name__, 'errorMessage': str(e)[:500],
                           'latencyMs': int((time.time() - t0) * 1000), 'costUsd': 0.0, 'finishedAt': utc_iso()})
        raise
    ch = resp['choices'][0]
    usage = resp.get('usage') or {}
    usd = float(usage.get('cost') or usage.get('total_cost') or 0.0)
    raw = ch['message']['content'] or ''
    j = _json_iz(raw)
    sec = round(time.time() - t0, 1)
    shag_trace(trace, {**shag, 'outputText': raw, 'status': 'ok' if j is not None else 'error', 'errorKind': None if j is not None else 'json',
                       'errorMessage': None, 'latencyMs': int(sec * 1000), 'costUsd': usd, 'finishedAt': utc_iso()})
    return {'model': model, 'versiya': RAZBOR_ID + '-' + RAZBOR_VER, 'usd': usd, 'sec': sec, 'finish': ch.get('finish_reason'), 'json_ok': j is not None,
            'syroe': raw, 'otvet': proverit_razbor(j, text, len(spisok))}


# ── сборка таблицы ───────────────────────────────────────────────────────────────────────────────────────────

def _per_kod(src: dict, j: int | None, pole: str) -> dict | None:
    if pole == 'ploshchad':
        a = src.get('area')
        return {'znach': a[0], 'polshaga': a[1], 'citata': src.get('raw'), 'primerno': False, 'iz': 'kod'} if a else None
    d = src.get('dims')
    return {'znach': d[j], 'polshaga': d[2 + j], 'citata': src.get('raw'), 'primerno': False, 'iz': 'kod'} if d else None


def _per_model(it: dict) -> dict:
    """Элемент разбора модели → {pole: person-dict} (длина — большее из двух сторон)."""
    out = {}
    p = _znach_teksta(it.get('ploshchad'))
    if p:
        out['ploshchad'] = {'znach': p['znach'], 'polshaga': polshaga(p['dec']), 'citata': it.get('citata'), 'primerno': it.get('primerno'), 'iz': 'model'}
    ss = [c for c in (_znach_teksta(it.get('dlina')), _znach_teksta(it.get('shirina'))) if c]
    ss.sort(key=lambda c: -c['znach'])
    for pole, c in zip(('dlina', 'shirina'), ss if len(ss) == 2 else []):
        out[pole] = {'znach': c['znach'], 'polshaga': polshaga(c['dec']), 'citata': it.get('citata'), 'primerno': it.get('primerno'), 'iz': 'model'}
    return out


def komnata_po_ploshchadi(it: dict, ploshchadi: list, names: list, zanyato: set, R: dict) -> int | None:
    """Слова человека «кухня 11 м²» (вид в названии, площадь — число) и ни одной комнаты с таким именем на листе → номер ЕДИНСТВЕННОЙ комнаты,
    чья площадь с плана в допуске ±`imya_po_ploshchadi_dolya` (10 %) от названной, без своего вида в имени («Комната 2», «2») или с тем же видом
    и ещё не занятой другой фразой; если комната этого вида на листе уже есть (по имени) — не ищем. Две и больше (или ни одной) → None: спрашивать,
    как раньше. Площадь — только с плана (клетка `plan_vel`), не из слов."""
    p = _znach_teksta(it.get('ploshchad'))
    kind = vidy(it.get('nazvanie'))
    if not p or not kind:
        return None
    if any(kind & vidy(n) for n in names):                  # такая комната на листе уже есть (по имени) — фраза о ней, вторую «кухню» не заводим
        return None
    dol = float(R['imya_po_ploshchadi_dolya'])
    hit = []
    for i, a in enumerate(ploshchadi):
        v = a.get('znach') if isinstance(a, dict) else None
        if i in zanyato or not isinstance(v, (int, float)) or abs(v - p['znach']) > dol * p['znach']:
            continue
        if not vidy(names[i]):                                # без своего вида в имени («Комната 2», «Помещение 3»); «Спальня», «Прихожая» — не трогаем
            hit.append(i)
    return hit[0] if len(hit) == 1 else None


def _pravki(edits) -> dict:
    """Журнал правок руками [{'stroka': nomer|'obshchaya', 'pole', 'bylo', 'stalo', 'vremya'}] → последняя правка на клетку {(stroka, pole): правка}."""
    out = {}
    for e in sorted([e for e in (edits or []) if isinstance(e, dict)], key=lambda e: str(e.get('vremya') or '')):
        if e.get('pole') in POLYA and (isinstance(e.get('stroka'), int) or e.get('stroka') == 'obshchaya'):
            out[(e['stroka'], e['pole'])] = e
    return out


def build(l5: dict | None, lines: list | None, person_text: str = '', listing_text: str = '', R: dict | None = None,
          chitatel: str = 'labels6-try', person_parsed: dict | None = None, edits: list | None = None) -> dict:
    """Подписи листа (ответ читателя `chitatel`, вид labels5) + строки OCR листа (подсветка) + слова человека (код + `person_parsed` — проверенный
    ответ `razbor`) + текст объявления + журнал правок руками → таблица комнат (`komnaty.json`). Чистая функция, без сети и диска."""
    R = R or rules()
    l5 = l5 or {}
    O = ocr_chisla(lines, R)
    rooms = _komnaty(l5)
    names = _nazvaniya(rooms, R)
    # со словами человека/объявления КОДОМ сопоставляются только комнаты с названием на листе («Помещение N» — наше слово, его в тексте нет)
    named = [i for i, r in enumerate(rooms) if _imya(r)]
    tipy_n = [rooms[i].get('type') for i in named]
    har_text, opi_text = chasti_obyavleniya(listing_text)          # объявление с сайта: характеристики (ниже листа) и описание (выше листа), TG 2357
    per_n = _tekst_stroki([_imya_sopost(rooms[i]) for i in named], person_text, tipy_n, R)
    lis_n = _tekst_stroki([_imya_sopost(rooms[i]) for i in named], har_text, tipy_n, R)
    opi_n = _tekst_stroki([_imya_sopost(rooms[i]) for i in named], opi_text, tipy_n, R)
    pusto = {'dims': None, 'area': None, 'raw': None}
    per = [per_n[named.index(i)] if i in named else pusto for i in range(len(rooms))]
    lis = [lis_n[named.index(i)] if i in named else pusto for i in range(len(rooms))]
    opi = [opi_n[named.index(i)] if i in named else pusto for i in range(len(rooms))]
    pp = person_parsed or {}
    per_m = [{} for _ in rooms]
    pereprosy, novye, otlozheno, imya_iz_slov = [], [], [], set()
    for it in pp.get('komnaty') or []:
        s = it.get('ssylka')
        if isinstance(s, int) and 1 <= s <= len(rooms):
            for pole, v in _per_model(it).items():
                per_m[s - 1].setdefault(pole, v)
        elif s == 'neskolko':
            p = _znach_teksta(it.get('ploshchad'))
            st = [x for x in it.get('stroki') or [] if 1 <= x <= len(rooms)]
            pereprosy.append({'vid': 'neskolko', 'stroki': [x - 1 for x in st], 'znach': p['znach'] if p else None, 'citata': it.get('citata')})
        elif _znach_teksta(it.get('ploshchad')) and vidy(it.get('nazvanie')):
            otlozheno.append((it, s == 'novaya'))        # «кухня 11 м²» без своей строки: ищем единственную подходящую комнату по площади (п.1б, после чисел листа)
        elif s == 'novaya':
            novye.append(it)
        else:
            pereprosy.append({'vid': 'ne_ponyal', 'citata': it.get('citata')})
    ruki = _pravki(edits)

    # 1) числа листа по строкам
    ryady = []
    dvs = [dve_stroki(r) if not _imya(r) else None for r in rooms]    # две площади без имени на листе (ulica_po_privedennoj): None — правило выкл / пары нет
    for i, r in enumerate(rooms):
        ac = chislo(r.get('area_text'))
        if dvs[i] and dvs[i]['poryadok_pereputan']:
            ac = chislo(dvs[i]['A_tekst'])                            # меньшее напечатано первым — площадь строки всё равно большее число
        if ac is None and isinstance(r.get('area_m2'), (int, float)) and not isinstance(r.get('area_m2'), bool):
            ac = chislo(str(r['area_m2']))
        ap = plan_vel(ac, O, R, None, R.get('ploshchad_m2'))
        dl, sh, para = _storony_plan(i, l5, O, R, ap if _est(ap) else None)
        ryady.append((ap, dl, sh, para))
    # 1б) слова человека о помещении, которого нет среди названий листа («кухня 11 м²», а на листе «2», «4»…): единственная комната с площадью в допуске
    #     ±imya_po_ploshchadi_dolya (10 %) и без вида в имени получает это имя и число; две и больше — как раньше (переспрос / новая строка)
    zanyato = {i for i in range(len(rooms)) if per[i]['area'] or per[i]['dims'] or per_m[i]}
    for it, novaya in otlozheno:
        i = komnata_po_ploshchadi(it, [ap for ap, _dl, _sh, _p in ryady], names, zanyato, R)
        if i is None:
            if novaya:
                novye.append(it)
            else:
                pereprosy.append({'vid': 'ne_ponyal', 'citata': it.get('citata')})
            continue
        zanyato.add(i)
        names[i] = str(it.get('nazvanie') or '').strip()[:1].upper() + str(it.get('nazvanie') or '').strip()[1:]
        imya_iz_slov.add(i)
        for pole, v in _per_model(it).items():
            per_m[i].setdefault(pole, v)
    import listing
    tot = [t for t in (l5.get('totals') or []) if isinstance(t, dict) and chislo(t.get('text'))]
    keyed = [t for t in tot if listing.TOTAL_KEY.search(str(t.get('label') or ''))]
    tpick = keyed[0] if keyed else (tot[0] if len(tot) == 1 else None)
    uli = [ulica(names[i], r.get('type'), R) or dvs[i] is not None for i, r in enumerate(rooms)]     # уличная: вид/имя читателя ИЛИ две площади в полосе (без имени на листе)
    s_pl = [(float(ryady[i][0]['znach']), r.get('type')) for i, r in enumerate(rooms)                 # площади комнат листа без балконов — для itog
            if _est(ryady[i][0]) and isinstance(ryady[i][0].get('znach'), (int, float)) and not uli[i]]
    it_l = itog(tpick.get('text'), sum(v for v, _ in s_pl) or None, sum(v for v, t in s_pl if t not in ITOG_NE_ZHILYE) or None,
                float(R['dopusk_dolya'])) if tpick else {'obshchaya': None, 'zhilaya': None}
    tp = plan_vel(it_l['obshchaya'], O, R, None, R.get('obshchaya_m2')) if tpick else None
    tz = plan_vel(it_l['zhilaya'], O, R, None, R.get('obshchaya_m2'))       # жилая из итога листа — когда в нём несколько чисел (itog)

    # 2) нечёткий лист и свидетели-арифметика (TG 1997б, TG 2000)
    vse_plan = [p for ap, dl, sh, _ in ryady for p in (ap, dl, sh) if _est(p)] + ([tp] if _est(tp) else [])
    proveryaemo = [p for p in vse_plan if p.get('v_ocr') is not None]
    naideno = sum(1 for p in proveryaemo if p['v_ocr'] is True)
    dolya_ocr = (naideno / len(proveryaemo)) if proveryaemo else None
    nechyotkij = bool(proveryaemo) and len(proveryaemo) >= int(R.get('nechyotkij_min_chisel') or 1) and dolya_ocr < float(R.get('nechyotkij_dolya') or 0)
    svid = svideteli([(ap, dl, sh) for ap, dl, sh, _ in ryady], tp, uli, R)

    # 3) клетки
    stroki = []
    for i, r in enumerate(rooms):
        ap, dl, sh, para = ryady[i]
        cells = {}
        for pole, pv, j in (('dlina', dl, 0), ('shirina', sh, 1)):
            dr = {}
            pk = _per_kod(per[i], j, pole) or per_m[i].get(pole)
            if pk:
                dr['person'] = pk
            if opi[i]['dims']:
                dr['opisanie'] = (opi[i]['dims'][j], opi[i]['dims'][2 + j])
            if lis[i]['dims']:
                dr['listing'] = (lis[i]['dims'][j], lis[i]['dims'][2 + j])
            cells[pole] = kletka(pv, dr, R, ruki=ruki.get((i, pole)), svid=(i, pole) in svid, nechyotkij=nechyotkij)
        dl_v, sh_v = cells['dlina']['znach'], cells['shirina']['znach']
        calc = round(dl_v * sh_v, 2) if isinstance(dl_v, float) and isinstance(sh_v, float) else None
        dr = {}
        pk = _per_kod(per[i], None, 'ploshchad') or per_m[i].get('ploshchad')
        if pk:
            dr['person'] = pk
        if opi[i]['area']:
            dr['opisanie'] = opi[i]['area'][:2]
        if lis[i]['area']:
            dr['listing'] = lis[i]['area'][:2]
        cells['ploshchad'] = kletka(ap, dr, R, calc, ruki=ruki.get((i, 'ploshchad')), svid=(i, 'ploshchad') in svid, nechyotkij=nechyotkij)
        dsh = dsh_pokrasit(cells, R)                 # длина × ширина ≠ площади → вся строка жёлтая (TG 2352)
        name_ocr = all(w in O['tekst'] for w in re.findall(r'[а-яa-z]{3,}', _imya(r).lower().replace('ё', 'е'))) if O['tekst'] else False      # слова С ЛИСТА, не наше «Комната»
        stroki.append({'nomer': i, 'nazvanie': names[i], 'imya_na_liste': bool(_imya(r)), 'imya_iz_slov': i in imya_iz_slov, 'iz_teksta': False,
                       'tip': r.get('type'), 'pt': r.get('pt'),
                       'ulica': uli[i], 'imya_v_ocr': name_ocr if _imya(r) else None, 'para': para, 'dsh_ne_ploshchad': dsh, **cells,
                       **({'privedennaya': dvs[i]['B'], 'koef': dvs[i]['koef']} if dvs[i] else {})})   # две площади: приведённая (меньшая) и их отношение — только когда пара есть
    for it in novye:                                 # помещение из текста, которого нет среди строк листа — новой строкой, жёлтой с цитатой
        i = len(stroki)
        pm = _per_model(it)
        cells = {pole: kletka(None, {'person': pm[pole]} if pole in pm else {}, R, ruki=ruki.get((i, pole))) for pole in POLYA}
        dsh = dsh_pokrasit(cells, R)
        stroki.append({'nomer': i, 'nazvanie': it.get('nazvanie') or (R.get('bez_nazvaniya') or 'Помещение %d') % (i + 1), 'imya_na_liste': False,
                       'iz_teksta': True, 'tip': None, 'pt': None, 'ulica': ulica(it.get('nazvanie'), None, R), 'imya_v_ocr': None, 'para': False,
                       'dsh_ne_ploshchad': dsh, **cells})

    # 4) общая площадь: лист / человек (код, затем модель; «с балконом» — не берём) / объявление; всегда жёлтая
    dr = {}
    pk = _obshchaya_tekst(person_text)
    mo = pp.get('obshchaya')
    if pk:
        dr['person'] = {'znach': pk[0], 'polshaga': pk[1], 'citata': pk[2], 'primerno': False, 'iz': 'kod'}
    elif mo and not mo.get('s_balkonom'):
        z = _znach_teksta(mo.get('znach'))
        if z:
            dr['person'] = {'znach': z['znach'], 'polshaga': polshaga(z['dec']), 'citata': mo.get('citata'), 'primerno': mo.get('primerno'), 'iz': 'model'}
    elif mo and mo.get('s_balkonom'):
        pereprosy.append({'vid': 's_balkonom', 'znach': (_znach_teksta(mo.get('znach')) or {}).get('znach'), 'citata': mo.get('citata')})
    la = _obshchaya_tekst(har_text)                  # общая — из характеристик; общую из описания часть «описание» не несёт (s_sajta.opisanie — помещения)
    if la:
        dr['listing'] = la[:2]
    ko = kletka(tp, dr, R, ruki=ruki.get(('obshchaya', 'ploshchad')), svid=('obshchaya', 'ploshchad') in svid, nechyotkij=nechyotkij)
    ko['zhyoltoe'] = ko['zhyoltoe'] or ZH_OBSH
    zh = pp.get('zhilaya')
    obsh = {'nazvanie': R.get('obshchaya_nazvanie'), 'ploshchad': ko, 'podpis': (tpick or {}).get('label'),
            'zhilaya': {'znach': (_znach_teksta(zh.get('znach')) or {}).get('znach'), 'citata': zh.get('citata')} if zh
            else ({'znach': tz['znach'], 'citata': None, 'iz': 'itog_lista'} if tz and tz.get('znach') is not None else None)}

    # 5) переспросы строкой под таблицей (без блокировки)
    for r in stroki:
        for pole in POLYA:
            if r[pole]['zhyoltoe'] == ZH_PERESPROS:
                pereprosy.append({'vid': 'razy', 'stroka': r['nomer'], 'pole': pole, 'na_plane': r[pole]['znach'], 'v_tekste': r[pole]['perespros'],
                                  'citata': r[pole]['citata']})
    if ko['zhyoltoe'] == ZH_PERESPROS:
        pereprosy.append({'vid': 'razy', 'stroka': 'obshchaya', 'pole': 'ploshchad', 'na_plane': ko['znach'], 'v_tekste': ko['perespros'], 'citata': ko['citata']})
    vz = [r['ploshchad']['znach'] for r in stroki if not r['ulica'] and isinstance(r['ploshchad']['znach'], (int, float))]
    if isinstance(ko['znach'], (int, float)) and vz and sum(vz) > ko['znach'] * (1 + float(R.get('summa_bolshe_obshchey_dolya') or 0.05)):
        pereprosy.append({'vid': 'summa', 'summa': round(sum(vz), 2), 'obshchaya': ko['znach']})
    for p in pereprosy:
        if p['vid'] == 'neskolko':
            vs = [stroki[x]['ploshchad']['znach'] for x in p['stroki']]
            p['summa_strok'] = round(sum(vs), 2) if all(isinstance(v, (int, float)) for v in vs) else None
            p['shoditsya'] = (p['summa_strok'] is not None and p['znach'] is not None
                              and not rashoditsya(p['summa_strok'], 0.05 * len(vs), p['znach'], 0.5, float(R['dopusk_dolya'])))
        p['tekst'] = tekst_perespros(p, stroki, R)
    zhurnal = [e for e in (edits or []) if isinstance(e, dict)]
    nk = kvartir(l5)                                 # несколько целых квартир на листе — строка и поле комментария под таблицей (98б § 5 п.2)
    return {'versiya': 2, 'pravila': rules_ver(), 'chitatel': chitatel, 'proverka_ocr': bool(R.get('proverka_ocr')), 'zagolovok': R.get('zagolovok'),
            'stolbcy': R.get('stolbcy'),
            'ocr': {'est': O['est'], 'chisel': len(O['chisla']), 'chisel_bez_povorota': len(O['chisla0']), 'proveryaemo': len(proveryaemo), 'naideno': naideno,
                    'dolya': None if dolya_ocr is None else round(dolya_ocr, 3)},
            'nechyotkij': nechyotkij, 'nad_tablicey': R.get('nechyotkij_tekst') if nechyotkij else None,
            'kvartir': nk, 'neskolko_kvartir': nk is not None and nk >= int(R.get('neskolko_kvartir_min') or 2),
            'stroki': stroki, 'obshchaya': obsh, 'pereprosy': pereprosy, 'pravki': zhurnal,
            'razbor': {k: pp.get(k) for k in ('model', 'versiya', 'otbrosheno') if k in pp} or None,
            'schet': schet(stroki, obsh)}


def _chislo_ru(v) -> str:
    if not isinstance(v, (int, float)):
        return str(v)
    return ('%.2f' % v).rstrip('0').rstrip('.').replace('.', ',')


def tekst_perespros(p: dict, stroki: list, R: dict) -> str:
    """Строка переспроса под таблицей — словами правил (`perespros_teksty`)."""
    T = R.get('perespros_teksty') or {}
    if p['vid'] == 'razy':
        name = 'Общая площадь' if p['stroka'] == 'obshchaya' else stroki[p['stroka']]['nazvanie']
        return (T.get('razy') or '%s: вы имели в виду %s?') % (name, _chislo_ru(p['na_plane']))
    if p['vid'] == 'summa':
        return (T.get('summa') or 'Общая %s меньше суммы комнат %s — проверьте') % (_chislo_ru(p['obshchaya']), _chislo_ru(p['summa']))
    if p['vid'] == 'neskolko':
        return (T.get('neskolko') or '%s — это %s вместе?') % (_chislo_ru(p['znach']), ' и '.join(stroki[x]['nazvanie'] for x in p['stroki']))
    if p['vid'] == 's_balkonom':
        return (T.get('s_balkonom') or 'Общая %s — с балконом? Укажите без балкона и лоджии') % _chislo_ru(p['znach'])
    return (T.get('ne_ponyal') or 'Не поняли, к какой комнате: «%s»') % (p.get('citata') or '')


def schet(stroki: list, obsh: dict) -> dict:
    """Счёт величин таблицы: откуда, сколько жёлтых по видам; мерка OCR: «с плана, но не в OCR», «нашёл только поворот», «подтвердила арифметика»."""
    c = {'velichin': 0, 'plan': 0, 'person': 0, 'opisanie': 0, 'listing': 0, 'calc': 0, 'ruki': 0, 'zhyoltyh': 0,
         'plan_prochitano': 0, 'plan_ne_v_ocr': 0, 'plan_povorot': 0, 'plan_svidetel': 0, 'plan_tolko_cifry': 0, 'plan_vopros': 0,
         'dsh_strok': sum(1 for r in stroki if r.get('dsh_ne_ploshchad'))}
    for z in (ZH_NET, ZH_NECH, ZH_RASH, ZH_NE_V_OCR, ZH_TEKST, ZH_PERESPROS, ZH_OBSH, ZH_DSH, ZH_OPISANIE):
        c[z] = 0
    cells = [r[p] for r in stroki for p in POLYA] + [obsh['ploshchad']]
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
                c['plan_povorot'] += int(bool(p.get('povorot')))
                if p['v_ocr'] is False:
                    c['plan_ne_v_ocr'] += 1
                    c['plan_svidetel'] += int(bool(k.get('svidetel')))
                    c['plan_tolko_cifry'] += int(bool(p.get('tolko_cifry')))
    c['strok'] = len(stroki)
    return c


def vydumano(tab: dict, lines: list | None, R: dict | None = None) -> list:
    """Мерка «число листа не найдено OCR»: каждая клетка с числом листа — есть ли её напечатанное число среди чисел OCR. → список."""
    R = R or rules()
    O = ocr_chisla(lines, R)
    bad = []
    cells = [(r['nazvanie'], p, r[p]) for r in tab['stroki'] for p in POLYA] + [('общая', 'ploshchad', tab['obshchaya']['ploshchad'])]
    for name, pole, k in cells:
        pl = k.get('plan') or {}
        if pl.get('znach') is None:
            continue
        c = chislo(pl.get('tekst'))
        if not v_ocr(c, O):
            bad.append({'komnata': name, 'pole': pole, 'tekst': pl.get('tekst')})
    return bad


EKRAN_V = 1


def _ekran_kletka(k: dict | None, R: dict) -> dict:
    """Клетка экрана Э2: число, жёлтая ли и почему (бытовыми словами `zhyoltoe_teksty`), откуда. Подробности (OCR, свидетель) — только в komnaty.json."""
    k = k or {}
    v = k.get('znach')
    v = round(float(v), 4) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None
    zh = k.get('zhyoltoe')
    why = None
    if zh:
        t = (R.get('zhyoltoe_teksty') or {}).get(zh) or 'проверьте'
        why = t.replace('{na_plane}', str(k.get('na_plane') or (k.get('plan') or {}).get('tekst') or '?')).replace('{citata}', str(k.get('citata') or '')[:120])
    return {'v': v, 'yellow': bool(zh), 'why': why, 'src': k.get('src')}


NEJTRALNOE_IMYA = re.compile(r'^(?:комната|помещение|room|space)(?:\s+[\d.,]+[a-zа-я]?)*$', re.I)   # «Комната», «Помещение 3», «Room 2» — слова вида нет
_HVOST_NOMER = re.compile(r'^(.*?\S)\s+[#№]?\s*\d+[a-zа-я]?$', re.I)                                   # «Спальня 2», «Санузел №4», «Спальня 12» → слово без номера
_PREFIKS_NOMER = re.compile(r'^\S{1,8} · (.+)$')                                                       # «1 · Спальня 12» (номер листа перед именем с другим числом)


IMENA_PATH = HERE / 'etazhi' / 'rules' / 'imena.json'


def imena_bez_nomera(R: dict | None = None) -> bool:
    """Выключатель `etazhi/rules/imena.json → imena_bez_nomera.enabled` (владелец 30.11, TG 2334): ВКЛ — имена со словом вида без номера листа (`bez_nomera`).
    `R` с ключом `imena_bez_nomera` (проверки) главнее файла. Нет ключа в файле — выкл. false — побайтно прежние имена: слово + номер листа."""
    if not (isinstance(R, dict) and 'imena_bez_nomera' in R):
        try:
            R = json.loads(IMENA_PATH.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return False
    return bool((R.get('imena_bez_nomera') or {}).get('enabled', False))


def imya_iz_tablicy(R: dict | None = None) -> bool:
    """Выключатель `etazhi/rules/imena.json → imya_iz_tablicy.enabled` (T-20261220-kod-vs-nejroset; TG 4528 «имена решает нейросеть»): ВКЛ — комната итога получает имя
    строки таблицы листа (`try_etazhi.imena_po_nomeram`: имя строки, «A + B», «Помещение N»). Выкл — имя нейросети, код только убирает номера (TG 2334).
    `R` с ключом (проверки) главнее файла. Нет файла или ключа — выкл."""
    if not (isinstance(R, dict) and 'imya_iz_tablicy' in R):
        try:
            R = json.loads(IMENA_PATH.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return False
    return bool((R.get('imya_iz_tablicy') or {}).get('enabled', False))


def skleyka_po_ploshchadi(R: dict | None = None) -> bool:
    """Выключатель `etazhi/rules/imena.json → skleyka_po_ploshchadi.enabled` (владелец 30.11, отметка 9000005): ВКЛ — две подписи в одной комнате плана без доказанной
    зоны — имя ОДНОЙ строки (площадь ближе), голое число в имени итога — «Помещение N» (`try_etazhi.imena_po_nomeram`). `R` с ключом (проверки) главнее файла.
    Нет файла или ключа — выкл: имена побайтно как были («A + B»)."""
    if not (isinstance(R, dict) and 'skleyka_po_ploshchadi' in R):
        try:
            R = json.loads(IMENA_PATH.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return False
    return bool((R.get('skleyka_po_ploshchadi') or {}).get('enabled', False))


def _blok_imen(klyuch: str, R: dict | None = None) -> dict:
    """Блок `klyuch` файла `imena.json`; `R` с этим ключом (проверки) главнее файла. Нет файла/ключа — пустой блок (выкл)."""
    if not (isinstance(R, dict) and klyuch in R):
        try:
            R = json.loads(IMENA_PATH.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}
    b = R.get(klyuch)
    return b if isinstance(b, dict) else {}


def ulica_po_privedennoj(R: dict | None = None) -> dict:
    """Блок `imena.json → ulica_po_privedennoj` (совет 123, T-20261130-dver-balkona) или {} — правило ВЫКЛ: тогда строка с двумя площадями ничем не отличается от прежней
    (уличная только по виду/имени читателя), побайтно как до правила."""
    b = _blok_imen('ulica_po_privedennoj', R)
    return b if b.get('enabled') else {}


def ulica_bez_ploshchadi(R: dict | None = None) -> bool:
    """Выключатель `imena.json → ulica_bez_ploshchadi.enabled` (T-20261203-14m): уличную строку без площади связывать с комнатой по номеру и/или точке подписи."""
    return bool(_blok_imen('ulica_bez_ploshchadi', R).get('enabled', False))


def bez_podpisi_po_pravilam(R: dict | None = None) -> bool:
    """Выключатель `imena.json → bez_podpisi_po_pravilam.enabled` (совет 123 § 2): имена комнатам БЕЗ подписи на листе по виду читателя и по проёмам/мебели плана."""
    return bool(_blok_imen('bez_podpisi_po_pravilam', R).get('enabled', False))


_PL_CH = r'(\d+(?:[.,]\d+)?)'
_PL_ED = r'(?:\s*(?:м\s*[²2]|кв\.?\s*м\.?))?'
_DVE_RE = re.compile(r'^\s*' + _PL_CH + _PL_ED + r'\s*(?:/|\(\s*(?:red\.?\s*)?)\s*' + _PL_CH + _PL_ED + r'\s*\)?\s*$', re.I)
_ODNA_RE = re.compile(r'^\s*' + _PL_CH + _PL_ED + r'\s*$', re.I)


def _polshaga_teksta(t: str) -> float:
    """Полшага последней напечатанной цифры («4,1» → 0,05; «13» → 0,5)."""
    s = t.replace(',', '.')
    d = len(s.split('.')[1]) if '.' in s else 0
    return 0.5 * 10 ** (-d)


def dve_ploshchadi(area_text, reduced_text=None) -> dict | None:
    """Две площади одной комнаты, как напечатал застройщик: «4,1/2,1», «4,48 (1,34)» (в одной строке `area_text`) или `area_text` + отдельное `area_reduced_text`
    (совет 123 § 1). → {'A' (большее), 'B' (меньшее), 'A_tekst', 'koef' = B/A, 'koef_lo/hi' (с полшагом печатных цифр), 'poryadok_pereputan' (меньшее напечатано первым)}
    или None: нет второго числа, числа равны, размеры «4,1×2,1» и «2/9» (оба целые — этажность, не площадь). Разбирает ТОЛЬКО то, что дали (строка комнаты);
    итоги листа сюда не подаются — «31.1 / 61.7» (жилая / общая, 0,504) выглядит как лоджия."""
    if area_text in (None, ''):
        return None
    m = _DVE_RE.match(str(area_text))
    if m:
        a_t, b_t = m.group(1), m.group(2)
    elif reduced_text not in (None, ''):
        ma, mb = _ODNA_RE.match(str(area_text)), _ODNA_RE.match(str(reduced_text))
        if not (ma and mb):
            return None
        a_t, b_t = ma.group(1), mb.group(1)
    else:
        return None
    if not any(c in a_t + b_t for c in ',.'):
        return None                                                  # «2/9»: два целых — этажность/дом, не две площади
    a, b = float(a_t.replace(',', '.')), float(b_t.replace(',', '.'))
    if not (0 < a < 1000 and 0 < b < 1000) or a == b:
        return None
    (big, big_t), (small, small_t) = ((a, a_t), (b, b_t)) if a > b else ((b, b_t), (a, a_t))
    hb, hs = _polshaga_teksta(big_t), _polshaga_teksta(small_t)
    return {'A': big, 'B': small, 'A_tekst': big_t, 'koef': round(small / big, 3), 'koef_lo': (small - hs) / (big + hb),
            'koef_hi': (small + hs) / max(big - hb, 1e-9), 'poryadok_pereputan': a < b}


def dve_v_polose(dv: dict | None, R: dict | None = None) -> dict | None:
    """Пара площадей `dv` лежит в полосе `ulica_po_privedennoj.polosa` (с полшагом печатных цифр) и правило включено → `dv`, иначе None."""
    b = ulica_po_privedennoj(R)
    if not dv or not b:
        return None
    lo, hi = (b.get('polosa') or [0.25, 0.55])[:2]
    return dv if dv['koef_hi'] >= lo and dv['koef_lo'] <= hi else None


def imya_ulicy(dv: dict | None, R: dict | None = None) -> str:
    """Имя уличной комнаты по коэффициенту пары площадей: от `lodzhiya_ot` — «Лоджия», ниже — «Балкон»."""
    ot = float((ulica_po_privedennoj(R) or {}).get('lodzhiya_ot') or 0.40)
    return 'Лоджия' if dv and dv['koef'] >= ot else 'Балкон'


def dve_stroki(r: dict, R: dict | None = None) -> dict | None:
    """Пара площадей строки читателя (комната `labels5/6`), годная для правила: в полосе, правило включено → dv, иначе None."""
    return dve_v_polose(dve_ploshchadi(r.get('area_text'), r.get('area_reduced_text')), R)


def stroka_ulicy(r: dict, R: dict | None = None) -> bool:
    """Строка читателя без имени на листе, у которой две площади в полосе, — уличная (балкон/лоджия) по правилу `ulica_po_privedennoj`."""
    return (not _imya(r)) and dve_stroki(r, R) is not None


def bez_nomera(imena: list, R: dict | None = None) -> list:
    """Имена комнат одной квартиры (таблица Э2 или итог плана), одна и та же правка для всех планов: слово вида — БЕЗ номера листа («Спальня 2» одна
    в квартире → «Спальня»); когда в квартире две и больше комнат с одним словом — «Спальня 1», «Спальня 2» (порядковый номер по порядку списка, не номер
    подписи листа — иначе «Спальня 5» при двух спальнях). Нейтральные «Комната N»/«Помещение N» и имена без букв не трогаем (номер — их отличие).
    Слитые через « + » — то же правило к каждой части. Выключатель выкл — список как есть. Чистая функция: список той же длины, пустые — как были."""
    if not imena_bez_nomera(R):
        return list(imena)
    chasti = []                                                    # на каждое имя — [(слово или None, исходная часть)]
    for s in imena:
        out = []
        for part in str(s or '').split(' + '):
            t = ' '.join(part.split())
            pm = _PREFIKS_NOMER.match(t)
            t = pm.group(1) if pm else t
            if not t or NEJTRALNOE_IMYA.match(t) or not re.search(r'[A-Za-zА-Яа-яЁё]', t):
                out.append((None, part))
                continue
            hm = _HVOST_NOMER.match(t)
            out.append(((hm.group(1) if hm else t), part))
        chasti.append(out)
    chislo: dict = {}
    for out in chasti:
        for slovo, _p in out:
            if slovo is not None:
                chislo[slovo.casefold()] = chislo.get(slovo.casefold(), 0) + 1
    idet: dict = {}
    itog = []
    for s, out in zip(imena, chasti):
        if not str(s or '').strip():
            itog.append(s)
            continue
        bits = []
        for slovo, part in out:
            if slovo is None:
                bits.append(part)
            elif chislo[slovo.casefold()] >= 2:
                idet[slovo.casefold()] = idet.get(slovo.casefold(), 0) + 1
                bits.append(f'{slovo} {idet[slovo.casefold()]}')
            else:
                bits.append(slovo)
        itog.append(' + '.join(bits))
    return itog


def imya_s_nomerom(r: dict, n: dict | None, R: dict | None = None) -> str:
    """Имя строки, как его видит человек (Э2 и комнаты итога — ОДИН источник; номера комнат, совет 96 ❓2): номер из `nomera` таблицы
    (`etazhi/nomera.sobrat`) после имени — «Спальня 2» (так же пишет лист, и тур переводит его с номером: «Bedroom 2», `trial_bundle.room_titles`);
    номер уже в имени («Комната 2», «Санузел 4») — имя как есть; в конце имени другое число («Спальня 12») — «1 · Спальня 12»; без имени на листе
    («Помещение N» по порядку строк) — «Помещение <номер>», чтобы не совпасть с чужим номером листа. Номера нет — имя строки как раньше."""
    s = ' '.join(str(r.get('nazvanie') or '').split())
    m = str((n or {}).get('metka') or '')
    if not m:
        return s
    if imena_bez_nomera(R) and re.search(r'[A-Za-zА-Яа-яЁё]', s) and not NEJTRALNOE_IMYA.match(s):
        return s                                                   # слово вида — без номера листа (TG 2334); порядковый номер при одноимённых — `bez_nomera` по всей квартире
    if not r.get('imya_na_liste') and not r.get('imya_iz_slov') and re.fullmatch(r'Помещение \S+', s):
        return 'Помещение ' + m
    if re.search(r'(?:^|\s)' + re.escape(m) + r'(?:$|\s)', s):
        return s
    if not s:
        return m
    return f'{m} · {s}' if re.search(r'\d\s*$', s) else f'{s} {m}'


def ekran(tab: dict | None, R: dict | None = None) -> dict:
    """Таблица комнат → документ экрана Э2 (`contracts/trial.ts:trialKomnatyDoc`, v=1): заголовок и столбцы по TG 1965, строка на комнату
    (`n` — номер строки таблицы, им же адресуется правка руками), общая — всегда жёлтая, переспросы строкой, «План нечёткий» над таблицей.
    Все слова — из правил (`komnaty_rules.json`); страница только рисует. Таблицы нет (подписи не прочитаны) — пустой экран с `empty`."""
    R = R or rules()
    tab = tab or {}
    stroki = tab.get('stroki') or []
    nom = {n['stroka']: n for n in ((tab.get('nomera') or {}).get('nomera') or []) if isinstance(n, dict) and n.get('metka') and n.get('pt')}
    imena = bez_nomera([imya_s_nomerom(r, nom.get(r['nomer']), R) for r in stroki], R)         # одноимённые — по порядку; слово вида одно — без номера (TG 2334)
    obsh = tab.get('obshchaya') or {}
    zh = obsh.get('zhilaya') or {}
    total = {'name': str(obsh.get('nazvanie') or R.get('obshchaya_nazvanie') or 'Общая площадь'), 'cell': _ekran_kletka(obsh.get('ploshchad'), R),
             'living': zh.get('znach') if isinstance(zh.get('znach'), (int, float)) else None}
    if tab:
        total['cell']['yellow'] = True                                   # общая — жёлтая всегда (TG 1984)
        total['cell']['why'] = total['cell']['why'] or (R.get('zhyoltoe_teksty') or {}).get(ZH_OBSH)
    return {'v': EKRAN_V, 'title': [str(x) for x in (tab.get('zagolovok') or R.get('zagolovok') or [])],
            'cols': [str(x) for x in (tab.get('stolbcy') or R.get('stolbcy') or [])][:4],
            'note': tab.get('nad_tablicey') or None, 'empty': None if stroki else R.get('ekran_pusto'),
            'rows': [{'n': int(r['nomer']), 'name': imena[i], 'outside': bool(r.get('ulica')),
                      'cells': {p: _ekran_kletka(r.get(p), R) for p in POLYA},
                      **({'metka': str(nom[r['nomer']]['metka'])[:8],                                   # кружок на листе Э2 (сетка листа 0–1000)
                          'pt': [round(min(max(float(x), 0.0), 1000.0), 1) for x in nom[r['nomer']]['pt']],
                          # место кружка внутри своей комнаты (`etazhi/kruzhki.py`, try_etazhi.nomera_v_tablicu); нет листа — страница ставит в pt
                          **({'kr': [round(min(max(float(x), 0.0), 1000.0), 1) for x in nom[r['nomer']]['kr']]}
                             if nom[r['nomer']].get('kr') else {})} if r['nomer'] in nom else {})}
                     for i, r in enumerate(stroki)],
            'total': total, 'asks': [str(p.get('tekst')) for p in tab.get('pereprosy') or [] if p.get('tekst')],
            **({'manyApts': True} if tab.get('neskolko_kvartir') else {})}


def _json_file(p):
    return json.loads(Path(p).read_text(encoding='utf-8')) if p else None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest='cmd', required=True)
    a1 = sp.add_parser('list')
    a1.add_argument('--labels5', required=True)
    a1.add_argument('--sheet', required=True)
    a1.add_argument('--person-file')
    a1.add_argument('--person-parsed', help='razbor.json (ответ `razbor`, проверенный кодом)')
    a1.add_argument('--edits', help='журнал правок руками: [{stroka, pole, bylo, stalo, vremya}]')
    a1.add_argument('--listing-file')
    a1.add_argument('--ocr-cache')
    a1.add_argument('--ws-dir')
    a1.add_argument('--out', required=True)
    a2 = sp.add_parser('razbor')
    a2.add_argument('--labels5', required=True)
    a2.add_argument('--person-file', required=True)
    a2.add_argument('--model')
    a2.add_argument('--trace')
    a2.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    l5 = json.loads(Path(a.labels5).read_text(encoding='utf-8'))
    pt = Path(a.person_file).read_text(encoding='utf-8', errors='replace') if a.person_file else ''
    if a.cmd == 'razbor':
        res = razbor(pt, l5, model=a.model, trace=a.trace)
        out = res
    else:
        lines = ocr_stroki(a.sheet, a.ocr_cache, a.ws_dir) if (rules().get('proverka_ocr') or a.ocr_cache) else None
        lt = Path(a.listing_file).read_text(encoding='utf-8', errors='replace') if a.listing_file else ''
        pp = _json_file(a.person_parsed)
        pp = {**(pp.get('otvet') or {}), 'model': pp.get('model'), 'versiya': pp.get('versiya')} if pp and 'otvet' in pp else pp
        out = build(l5, lines, pt, lt, person_parsed=pp, edits=_json_file(a.edits))
        if lines:
            out['ne_v_ocr_spisok'] = vydumano(out, lines)
    tmp = Path(a.out).with_name('.' + Path(a.out).name + '.tmp')
    tmp.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, a.out)
    print(json.dumps({'out': a.out, **(out.get('schet') or {'usd': out.get('usd'), 'json_ok': out.get('json_ok')})}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
