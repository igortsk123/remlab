#!/usr/bin/env python3
"""Z180-f3-pul-okon (f3a расчёт потребности + f3b распределение --suho): общий пул окон рабочих — «мягкий минимум» (a16; владелец TG 1090/1094/1096; Astra
T-20261230-astra-n1-pul2/otvet.md, r13 №1 11:2x; схема — remlab-logs/T-20261230-z180f3/otchet-a16-pul.md, раздел «ПОПРАВКА»).

Что считает (чистые функции, без записи куда-либо):
  потребность направления N = min(минимум_N + добавки, число независимых частей работы), где части = готовые+возвращённые+взятые Z направления;
  минимум по умолчанию 2 (исключения по направлениям в конфиге); добавка — на КАЖДУЮ приоритетную задачу (prioritet 1 → +3, 2 → +2, остальные 0); слоты одной задачи
  «Z», «Z.2», «Z.3» — одна задача (добавка один раз по самому срочному слоту), но каждый слот — отдельная часть.
Распределение (вариант А, мягкий): круг 1 — каждому направлению довести до минимума (по одному окну по очереди, срочные первыми); круг 2 — добавки: приоритет 1 раньше 2, внутри приоритета по одному окну на задачу за проход, проходы повторяются, пока есть добавка и окно (+3/+2 выдаются полностью). Откуда окно: свои свободные окна направления → общий резерв (окно без определённого ведущего) → свободные СВЕРХ нужды
  других направлений → временно свободные у направлений без работы → «нужно новое окно» (только строка-просьба, окна не запускаются). Занятое окно не отбираем.
  В пул не входят: окна ведущих, пропускаемые машины, окна с взятой в очереди задачей, не простаивающие (<порога), машины без данных о ресурсах или ниже порогов.
Конфиг — YAML (читается через try import yaml; нет модуля/файла/битый — fail-closed: плана нет, прежняя выдача obhod_rabochie работает как раньше).
Z180-ochered-s7 (заимствование окон кодом, a16): порядок для окна — своё направление → окно без ведущего → чужое (круги 1–2 — как раньше; круг 3 — только с разрешением ведущего);
  третий круг — готовым с отметкой ведущего достаются чужие свободные окна (свои и общие окна потолок потребности не превышают); родное направление окна (`bylo_napr`) хранится отдельно от направления задачи (`napr`) и
  не меняется: взято — одна задача, после сдачи окно снова считается за родным направлением; разрешение — отметка «внешнее исполнение: да» в тексте задачи (шаг плана) или направление в `vneshnee` конфига;
  пересечение файлов с взятыми/назначенными задачами (отметка «файлы: a, b» в тексте) — чужому окну отказ, задача остаётся готовой.
Стыковки с obhod_rabochie / ochered_rabochih нет (отдельный шаг после трёх проверочных обходов). Запуск только `--suho`: ничего не берёт, не шлёт, не пишет."""
import argparse
import json
import os
import re
import sqlite3
import sys

try:
    import yaml
except ImportError:      # нет модуля (venv обхода/cpu1) — fail-closed, см. chitat_konfig
    yaml = None

KONFIG = '~/.local/state/remlab/raspredelenie-okon.yaml'      # на router (директор правит); переопределяется RASPREDELENIE_KONFIG
NAPR = tuple(str(i) for i in range(1, 8))
OTKRYTYE = ('gotova', 'vozvrashchena', 'vzyata')      # части работы: готовые к выдаче и уже выполняемые
GOTOVYE = ('gotova', 'vozvrashchena')
SLOT = re.compile(r'\.\d+$')
PRIEMKA_Z = re.compile(r'-priemka\d*$')      # Z180-ochered-s34: имя задачи приёмки («<Z>-priemka[N]») — как PRIEMKA_RE в ochered_rabochih


def prior_r(r, sdvig=0):
    """Z180-ochered-s34: срочность готовой задачи для расчёта пула — её приоритет; у приёмки на `priemka_sdvig` ступеней слабее (по умолчанию 0: как было), не дальше 9."""
    p = int(r.get('prioritet') or 5)
    return min(9, p + sdvig) if sdvig and PRIEMKA_Z.search(str(r.get('z') or '')) else p


def poryadok_vydachi(r, sdvig=0):
    """Z180-ochered-s34: ключ порядка готовых задач одного направления при выдаче окну: срочность (меньше — раньше); при равной — ОБЫЧНАЯ раньше приёмки (приёмка не вытесняет обычную);
    затем «для этого окна» (адресная) раньше безадресной; затем по номеру в очереди. Задача с адресом чужому окну по-прежнему не отдаётся (vydat пропускает её дальше)."""
    return (prior_r(r, sdvig), 1 if PRIEMKA_Z.search(str(r.get('z') or '')) else 0, 0 if r.get('tolko_okno') else 1, r.get('id') or 0)

UMOLCHANIE = dict(priemka_sdvig=0, priemka_bez_dobavki=False, minimum=2, iskljucheniya={}, dobavka={1: 3, 2: 2}, poroga=dict(ozu_gb=0.5, okno5ch_pct=80, nedelya_pusto_pct=97), period_min=5, prostoj_min=10, prostoj_min_pri_zapase=5, krug_vpered_min=1, osvob_zapret_min=60, imena={}, vneshnee=[], vneshnee_s_fajlami=[])


def kto_norm(s):
    k = str(s or '').strip().lower().rsplit(':', 1)[-1]
    return k[7:] if k.startswith('remlab-') else k


FIGMA_ZAPASNOJ = frozenset({'p3', 'p5', 'p13', 'p14', 'p16', 'p19', 'c5', 'c6'})      # Z2834 (слово директора 19:55): ЗАПАСНОЙ явный список окон с записью в Фигму, если в okna.yaml нет ни одного поля figma; p4 p6 p12 и остальные — без; ведущие не входят. Главный список — поле figma: да в okna.yaml (obhod_rabochie.okna_yaml) — единственное место, править там
FIGMA_OKNA = FIGMA_ZAPASNOJ      # прежнее имя (figma_priznak, тесты)
_FIGMA_KESH = {}      # (путь, mtime_ns) → множество окон из okna.yaml: файл читаем только когда он сменился


def okna_s_figmoj():
    """Z2834: множество коротких имён окон с записью в Фигму: окна с figma: да из okna.yaml, если поле есть хотя бы у одной записи; иначе FIGMA_ZAPASNOJ (файла нет, не читается, поля нет нигде)."""
    try:
        import obhod_rabochie as O
    except ImportError:
        return FIGMA_ZAPASNOJ
    p = os.path.expanduser(os.environ.get('OKNA_YAML_FILE') or O.OKNA_YAML)
    try:
        kl = (p, os.stat(p).st_mtime_ns)
    except OSError:
        return FIGMA_ZAPASNOJ
    if kl not in _FIGMA_KESH:
        try:
            karta = O.okna_yaml(p)
        except Exception:      # Z3986: битый/нечитаемый okna.yaml (UnicodeDecodeError и др.) — как «файла нет»: запасной список, без исключения; в кеш не кладём (починят файл — прочитается)
            return FIGMA_ZAPASNOJ
        est = [v for v in (karta or {}).values() if v.get('figma') is not None]
        _FIGMA_KESH.clear()
        _FIGMA_KESH[kl] = frozenset(ok for (_m, ok), v in karta.items() if v.get('figma')) if est else FIGMA_ZAPASNOJ
    return _FIGMA_KESH[kl]


FIGMA_ZONA = 100      # знаков с начала текста, где ищется «НУЖНА ФИГМА» (адрес «для cN · …» стоит в начале; слова в середине длинного описания, например в тексте самой Z2414, признаком не служат)
FIGMA_RE = re.compile(r'нужна\s+фигма', re.I)
FIGMA_PRICHINA = 'нужна Фигма (окну router/common нельзя)'      # журнал отсева пула: «не выдаю: нужна Фигма (окну router/common нельзя)»
FIGMA_OTKAZ = 'нужна Фигма: окну router/common нельзя'      # отказ vzyat / vzyat_z окну без Фигмы


def okno_figma(kto):
    """Z2414/Z2834: у окна есть запись в Фигму — оно в явном списке (okna_s_figmoj: okna.yaml figma: да, иначе запасной список). Pakardev целиком больше не считается: p4, p6, p12 — без Фигмы."""
    return kto_norm(kto) in okna_s_figmoj()


def figma_priznak(tekst, adres=None):
    """Z2414: задача «фигма» — «НУЖНА ФИГМА» (любой регистр) в начале текста ИЛИ адрес «для c5» / «для c6» (adres — уже разобранный адресат, ochered_rabochih.adresat_zadachi)."""
    return bool(FIGMA_RE.search(str(tekst or '')[:FIGMA_ZONA])) or bool(adres and kto_norm(adres).startswith('c') and okno_figma(adres))


def razreshennye_okna(zz):
    """Z2414: → условие «окно kto подходит» (функция kto → bool) для задачи zz (словарь пула) или None (любому). Адрес «для aN» — только aN; признак Фигмы (zz['figma']) — только окна с Фигмой
    (okno_figma); оба сразу — оба условия (адрес на окно без Фигмы — никому). Один источник правила для круга выдачи."""
    ad = kto_norm(zz.get('tolko_okno')) if zz.get('tolko_okno') else None
    if ad is None and not zz.get('figma'):
        return None
    return lambda kto: (ad is None or kto_norm(kto) == ad) and (not zz.get('figma') or okno_figma(kto))


def baza(z):
    """«Z180-f3-x.2» → «Z180-f3-x»: слоты одной приоритетной задачи — одна задача."""
    return SLOT.sub('', str(z or ''))


def napr_str(n):
    s = str(n).strip() if n is not None else ''
    return s if s in NAPR else None


# ── конфиг ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _chislo(v, lo, hi, imya):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
        raise ValueError(f'{imya}: нужно число {lo}…{hi}, а не {v!r}')
    return v


def proverit_konfig(d):
    """dict из YAML → нормальный конфиг (ключи направлений — строки '1'…'7'); ValueError с причиной — чужая структура не принимается."""
    if not isinstance(d, dict):
        raise ValueError('корень конфига — не словарь')
    k = json.loads(json.dumps(UMOLCHANIE))
    nezn = set(d) - {'priemka_sdvig', 'priemka_bez_dobavki', 'minimum', 'iskljucheniya', 'dobavka', 'poroga', 'period_min', 'prostoj_min', 'prostoj_min_pri_zapase', 'krug_vpered_min', 'osvob_zapret_min', 'imena', 'vneshnee', 'vneshnee_s_fajlami'}
    if nezn:
        raise ValueError('неизвестные ключи: ' + ', '.join(sorted(map(str, nezn))))
    if 'minimum' in d:
        k['minimum'] = int(_chislo(d['minimum'], 0, 10, 'minimum'))
    if 'priemka_bez_dobavki' in d:      # Z180-ochered-s34: true — приёмка не получает добавку окон (+3/+2 за приоритет 1/2): одно окно за раз, остальные окна — обычной срочной работе
        if not isinstance(d['priemka_bez_dobavki'], bool):
            raise ValueError('priemka_bez_dobavki: нужно true или false')
        k['priemka_bez_dobavki'] = d['priemka_bez_dobavki']
    if 'priemka_sdvig' in d:      # Z180-ochered-s34: на сколько ступеней приёмка считается слабее по срочности (0 — как у сданной задачи; 1 — p1 приёмки ≈ p2 обычной)
        k['priemka_sdvig'] = int(_chislo(d['priemka_sdvig'], 0, 5, 'priemka_sdvig'))
    for nm, lo, hi in (('period_min', 1, 120), ('prostoj_min', 0, 120), ('prostoj_min_pri_zapase', 0, 120), ('krug_vpered_min', 0, 120), ('osvob_zapret_min', 0, 1440)):      # Z3365: osvob_zapret_min — сколько минут окну не выдаётся Z, которую оно само освободило (по умолчанию 60; 0 — запрет выключен)
        if nm in d:
            k[nm] = _chislo(d[nm], lo, hi, nm)
    if 'iskljucheniya' in d:
        if not isinstance(d['iskljucheniya'], dict):
            raise ValueError('iskljucheniya: нужен словарь направление → минимум')
        k['iskljucheniya'] = {}
        for n, v in d['iskljucheniya'].items():
            if napr_str(n) is None:
                raise ValueError(f'iskljucheniya: направление {n!r} — бывает 1–7')
            k['iskljucheniya'][napr_str(n)] = int(_chislo(v, 0, 10, f'iskljucheniya[{n}]'))
    if 'dobavka' in d:
        if not isinstance(d['dobavka'], dict):
            raise ValueError('dobavka: нужен словарь приоритет → добавка')
        k['dobavka'] = {}
        for p, v in d['dobavka'].items():
            k['dobavka'][int(_chislo(p, 1, 9, f'dobavka: приоритет {p!r}'))] = int(_chislo(v, 0, 10, f'dobavka[{p}]'))
    else:
        k['dobavka'] = {int(p): v for p, v in k['dobavka'].items()}
    if 'poroga' in d:
        if not isinstance(d['poroga'], dict) or set(d['poroga']) - set(k['poroga']):
            raise ValueError('poroga: допустимы ozu_gb, okno5ch_pct, nedelya_pusto_pct')
        for nm, v in d['poroga'].items():
            k['poroga'][nm] = _chislo(v, 0, 1000 if nm == 'ozu_gb' else 100, f'poroga.{nm}')
    if 'vneshnee' in d:
        v = d['vneshnee']
        if not isinstance(v, list) or any(napr_str(x) is None for x in v):
            raise ValueError('vneshnee: нужен список направлений 1–7, чьи ведущие разрешают внешнее исполнение')
        k['vneshnee'] = sorted({napr_str(x) for x in v})
    if 'vneshnee_s_fajlami' in d:      # Z180-ochered-s23: направления, чьи задачи уходят ЧУЖОМУ окну только с отметкой «файлы: …» (можно проверить пересечение), напр. [3]
        v = d['vneshnee_s_fajlami']
        if not isinstance(v, list) or any(napr_str(x) is None for x in v):
            raise ValueError('vneshnee_s_fajlami: нужен список направлений 1–7, чьи задачи чужому окну отдаются только с отметкой «файлы: …»')
        k['vneshnee_s_fajlami'] = sorted({napr_str(x) for x in v})
    if 'imena' in d:
        if not isinstance(d['imena'], dict):
            raise ValueError('imena: нужен словарь направление → имя')
        k['imena'] = {napr_str(n): str(v) for n, v in d['imena'].items() if napr_str(n)}
    return k


def chitat_konfig(put=None):
    """→ (конфиг | None, причина). None = fail-closed: нет модуля yaml, нет файла, не читается, не разбирается, не проходит проверку."""
    if yaml is None:
        return None, 'нет модуля yaml на этой машине'
    p = os.path.expanduser(put or os.environ.get('RASPREDELENIE_KONFIG') or KONFIG)
    try:
        with open(p, encoding='utf-8') as f:
            d = yaml.safe_load(f)
    except OSError as e:
        return None, f'файл конфига не читается ({e.strerror or e})'
    except yaml.YAMLError as e:
        return None, f'конфиг не разбирается ({str(e).splitlines()[0] if str(e) else "YAML"})'
    try:
        return proverit_konfig(d), ''
    except (ValueError, TypeError) as e:
        return None, f'конфиг не принят: {e}'


# ── s7: заимствование — разрешение ведущего и пересечение файлов ───────────────────────────────────────────────────────────────────────────────────

OTMETKA_VNESHNEE = re.compile(r'(?i)внешн\w*\s*(?:исполнени\w*\s*)?[:—-]\s*да\b')
FAJLY = re.compile(r'(?i)файл\w*\s*[:—]\s*([^\n·|]+)')


def vneshnee_razresheno(r, konf):
    """Ведущий направления задачи разрешил исполнителю из другого направления: отметка в тексте шага плана («внешнее исполнение: да») или направление в konf['vneshnee']. Нет отметки — нет."""
    return bool(OTMETKA_VNESHNEE.search(str(r.get('tekst') or ''))) or napr_str(r.get('napr')) in set((konf or {}).get('vneshnee') or ())


PUT_RASSHIRENIYA = ('.ts', '.tsx', '.py', '.md', '.sh', '.json', '.yaml', '.yml', '.sql', '.css', '.mjs', '.cjs', '.txt', '.html')
KONEC_PREDLOZHENIYA = re.compile(r'\.\s')      # «…x.test.ts. Приёмка: …» — после точки с пробелом идёт проза, не список файлов


def put_iz_slova(slovo):
    """Z2887: слово из фразы после «файлы:» → путь в репозитории или None. Путь — слово с «/» или с расширением из PUT_RASSHIRENIYA (после обрезки «.,;:)» с конца
    и «(+-» с начала, кавычек по краям); «~/…», «/…», адрес «://» и «<команда>» — не путь репозитория; «+» перед новым файлом снимается."""
    t = slovo.strip('«»"\'`').rstrip('.,;:)').lstrip('(+-')
    if not t or t.startswith(('~', '/')) or '://' in t or '<' in t or '>' in t:
        return None
    t = t.lstrip('./')
    return t if t and ('/' in t or t.lower().endswith(PUT_RASSHIRENIYA)) else None


def fajly_iz_teksta(tekst):
    """Область правок из ТЕКСТА задачи («файлы: a/b.py, c/») → множество путей без «./» и пробелов; отметки нет — пусто. Z2887: фраза обрывается на конце
    предложения («. »), берутся только слова-пути (put_iz_slova): прежде в «файлы» попадала вся проза до «·» («в», «без», «~/remlab-logs/na-azure»…) и любые две
    задачи «пересекались». Z3186: одна функция на fajly_zadachi и на проверку при ochered dobavit (fajly_est) — регулярка «файлы:» не дублируется."""
    m = FAJLY.search(str(tekst or ''))
    if not m:
        return set()
    fraza = KONEC_PREDLOZHENIYA.split(m.group(1), 1)[0]
    return {p for p in (put_iz_slova(s) for s in re.split(r'[,;\s]+', fraza)) if p}


def fajly_est(tekst):
    """Z3186: в тексте есть «файлы: …» хотя бы с одним путём (с «/» или расширением) — иначе защита от пересечений (peresechenie_faylov) не сработает."""
    return bool(fajly_iz_teksta(tekst))


FAJLOV_NET = re.compile(r'(?i)(?:файл\w*\s*[:—-]\s*нет|без\s+файлов)\s*[—-]\s*\S')      # «файлы: нет — Фигма», «КОД без файлов — причина»: пути нет по смыслу, причина названа


def fajly_net_s_prichinoj(tekst):
    """Z3186: задача без путей по смыслу — метка «файлы: нет — причина» (или «без файлов — причина»); голое «файлы: нет» причины не называет — не принимается."""
    return bool(FAJLOV_NET.search(str(tekst or '')))


def fajly_zadachi(r):
    """Область правок задачи r (словарь с 'tekst') → множество путей; см. fajly_iz_teksta."""
    return fajly_iz_teksta(r.get('tekst'))


def peresechenie_faylov(a, b):
    """Пути пересекаются: совпали или один — каталог (с «/» на конце) другого."""
    return any(x == y or (x.endswith('/') and y.startswith(x)) or (y.endswith('/') and x.startswith(y)) for x in a for y in b)


# ── f3a: потребность ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def razobrat_zadachi(zadachi):
    """→ (по направлениям {'1':[строка…]}, без_направления [Z]); строки без направления 1–7 не выдаются никогда (направление обязательно при создании Z)."""
    po, bez = {n: [] for n in NAPR}, []
    for r in zadachi:
        n = napr_str(r.get('napr'))
        if n is None:
            if r.get('sost') in OTKRYTYE:
                bez.append(str(r.get('z')))
            continue
        if r.get('sost') in OTKRYTYE:
            po[n].append(r)
    return po, bez


def potrebnost(zadachi, konf):
    """f3a. → {'1': dict(minimum, gotovo, vzyato, chasti, prioritetnye [(базовая Z, prioritet, добавка)], dobavka_max, dobavka, potrebnost, nuzhno_min, nuzhno_dob)}."""
    po, _ = razobrat_zadachi(zadachi)
    out = {}
    for n in NAPR:
        rows = po[n]
        mn = konf['iskljucheniya'].get(n, konf['minimum'])
        gotovo = sum(1 for r in rows if r['sost'] in GOTOVYE)
        vzyato = sum(1 for r in rows if r['sost'] == 'vzyata')
        chasti = len(rows)
        luchshij = {}      # базовая Z → самый срочный prioritet среди её открытых слотов
        for r in rows:
            b, p = baza(r['z']), prior_r(r, konf.get('priemka_sdvig', 0))
            luchshij[b] = min(p, luchshij.get(b, 99))
        prior = sorted(((b, p, konf['dobavka'].get(p, 0)) for b, p in luchshij.items() if konf['dobavka'].get(p, 0) > 0 and not (konf.get('priemka_bez_dobavki') and PRIEMKA_Z.search(str(b)))), key=lambda t: (t[1], t[0]))
        dmax = sum(t[2] for t in prior)
        potr = min(mn + dmax, chasti)
        nuzhno_min = max(0, min(mn, chasti) - vzyato)
        nuzhno_dob = max(0, potr - vzyato) - nuzhno_min
        out[n] = dict(napr=n, minimum=mn, gotovo=gotovo, vzyato=vzyato, chasti=chasti, prioritetnye=prior, dobavka_max=dmax, dobavka=potr - min(mn, chasti), potrebnost=potr,
                      nuzhno_min=nuzhno_min, nuzhno_dob=nuzhno_dob)
    return out


# ── f3b: распределение (сухо) ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def razobrat_limity(tekst):
    """Вывод `limity-mashin` → {машина: dict(nedelya_pct, ozu_gb, okno5ch_pct|None)}; строка не разобралась — машины нет (fail-closed для неё)."""
    res = {}
    for ln in str(tekst or '').splitlines():
        m = re.match(r'^\s*(\w+)\s+(\d+(?:[.,]\d+)?)\s*%', ln)
        o = re.search(r'ОЗУ своб\s+(\d+(?:[.,]\d+)?)\s*ГБ', ln)
        if not (m and o):
            continue
        w = re.search(r'окно\s*5\s*ч\D{0,6}(\d+(?:[.,]\d+)?)\s*%', ln)
        f = lambda s: float(s.replace(',', '.'))  # noqa: E731
        res[m.group(1)] = dict(nedelya_pct=f(m.group(2)), ozu_gb=f(o.group(1)), okno5ch_pct=f(w.group(1)) if w else None)
    return res


def mashina_godna(r, konf):
    """→ причина отказа или ''. Нет данных — отказ; нет только окна 5 ч в источнике — не проверяется (отмечено в сводке)."""
    if not r:
        return 'нет данных о ресурсах машины'
    p = konf['poroga']
    if r['nedelya_pct'] >= p['nedelya_pusto_pct']:
        return f'неделя {r["nedelya_pct"]:g} % ≥ {p["nedelya_pusto_pct"]:g}'
    if r['ozu_gb'] < p['ozu_gb']:
        return f'ОЗУ своб {r["ozu_gb"]:g} ГБ < {p["ozu_gb"]:g}'
    if r.get('okno5ch_pct') is not None and r['okno5ch_pct'] >= p['okno5ch_pct']:
        return f'окно 5 ч {r["okno5ch_pct"]:g} % ≥ {p["okno5ch_pct"]:g}'
    return ''


def dostig_poroga(minuty, porog, vpered=0):
    """Z180-ochered-s54: ЕДИНОЕ сравнение «окно простаивает не меньше порога» — для пула (vydacha_prichina, svobodnye) и сторожа (prostoj_s_zadachej); минуты берутся из ОДНОЙ метки — s['minuty'] строки обхода.
    vpered — на сколько минут окно «дойдёт до порога раньше следующего круга» (круг пула раз в period_min): такое окно берём в ТЕКУЩИЙ круг, а не ждём следующий. Пул передаёт konf['krug_vpered_min'], сторож — 0."""
    return minuty is not None and minuty + max(0, vpered) >= porog


def porog_prostoya(stroki, zadachi, ved, konf, propusk=()):
    """Z180-ochered-s42: порог простоя окна. Готовых к выдаче задач ≥ числа простаивающих окон (запас) → порог prostoj_min_pri_zapase (не выше prostoj_min), иначе prostoj_min."""
    okna_ved = {(m, o) for m, o in (ved or {}).values()}
    prost = sum(1 for s in stroki if s.get('vid') == 'prostoj' and (s['mashina'], s['okno']) not in okna_ved and s['mashina'] not in propusk)
    gotovo = sum(1 for r in zadachi if r.get('sost') in GOTOVYE and not r.get('nedostupna'))      # s54: R — только реально выдаваемые (otkrytye ставит nedostupna: приёмка, адресат не жив)
    if prost and gotovo >= prost:
        return min(konf['prostoj_min'], konf.get('prostoj_min_pri_zapase', konf['prostoj_min']))
    return konf['prostoj_min']


def svobodnye(stroki, zadachi, ved, resursy, konf, propusk=(), zanyato=()):
    """Окна пула. → (годные [dict(mashina, okno, kto, napr|None, minuty, ozu)], отсев [(окно, причина)])."""
    okna_ved = {(m, o) for m, o in (ved or {}).values()}
    vzyaty = {}      # Z180-ochered-s24: окно занято только АКТИВНОЙ взятой задачей — vzyata БЕЗ zhdet_prichina (как u_okno_aktivnaya); задача в «жду» окно не держит
    for r in zadachi:
        if r.get('sost') == 'vzyata' and r.get('ispolnitel') and not r.get('zhdet_prichina'):
            vzyaty.setdefault(kto_norm(r['ispolnitel']), []).append(str(r.get('z') or '?'))
    zan_hod = {kto_norm(x) for x in zanyato}      # занятость из ХОД (вызывающий передаёт только окна с активной работой, без «ЖДУ до ЧЧ:ММ»)
    gody, otsev = [], []
    porog = porog_prostoya(stroki, zadachi, ved, konf, propusk)
    for s in stroki:
        nm = f'{s["mashina"]} {s["okno"]}'
        kto = kto_norm(s['okno'])
        if (s['mashina'], s['okno']) in okna_ved:
            otsev.append((nm, 'окно ведущего'))
        elif s['mashina'] in propusk:
            otsev.append((nm, 'машина в пропуске'))
        elif s.get('vid') != 'prostoj' or not dostig_poroga(s.get('minuty'), porog, konf.get('krug_vpered_min', 0)):
            otsev.append((nm, 'не простаивает ≥ порога'))
        elif kto in vzyaty:
            otsev.append((nm, f'за окном активная взятая задача очереди {", ".join(vzyaty[kto])} (без «жду»)'))
        elif kto in zan_hod:
            otsev.append((nm, 'за окном занято по ХОД'))
        elif mashina_godna(resursy.get(s['mashina']), konf):
            otsev.append((nm, mashina_godna(resursy.get(s['mashina']), konf)))
        else:
            gody.append(dict(mashina=s['mashina'], okno=s['okno'], kto=kto, napr=napr_str(s.get('napravlenie')), minuty=s['minuty'], ozu=resursy[s['mashina']]['ozu_gb'],
                             zapas=100 - resursy[s['mashina']]['nedelya_pct']))
    return gody, otsev


def _klyuch_okna(o):
    return (-o['ozu'], -o['zapas'], o['mashina'], o['okno'])      # больше ОЗУ, потом больше запаса недели, потом стабильный порядок


def raspredelit(zadachi, stroki, ved, resursy, konf, propusk=(), zanyato=(), dopusk=None):
    """f3b. Чистая функция → dict(ok, tablica {N: потребность+…}, naznacheniya [dict(okno, napr, z, istochnik, pochemu, raund)], prosba [(N, сколько)], otsev, bez_napravleniya, prostoj)."""
    if konf is None:
        return dict(ok=False, tablica={}, naznacheniya=[], prosba=[], otsev=[], otkazy=[], bez_napravleniya=[], prostoj={})
    po, bez = razobrat_zadachi(zadachi)
    sdvig = konf.get('priemka_sdvig', 0)      # Z2534: dopusk(zz, kto, naznacheno) → (разрешено, КОД) — ЕДИНАЯ функция допуска очереди (ochered_rabochih.dopusk_okna); нет — прежнее поведение
    tab = potrebnost(zadachi, konf)
    gody, otsev = svobodnye(stroki, zadachi, ved, resursy, konf, propusk, zanyato)
    ostalos = {n: sorted([r for r in po[n] if r['sost'] in GOTOVYE], key=lambda r: poryadok_vydachi(r, sdvig)) for n in NAPR}
    nazn, svobodno = [], list(gody)
    otkazy = []      # [(Z, причина)] — задачи, которые чужому окну не отданы (s7)
    otsev_limit = set()      # Z4324: направления, у которых кандидаты-окна были, но отсеяны кодом допуска limit (предел проверяющих)
    zanyatye_fajly = [fajly_zadachi(r) for n in NAPR for r in po[n] if r['sost'] == 'vzyata']      # файлы взятых + назначенных в этом расчёте
    nuzhno = {n: dict(min=tab[n]['nuzhno_min'], dob=tab[n]['nuzhno_dob']) for n in NAPR}

    def tolko_priemki(n):      # Z180-ochered-s34: самые срочные готовые задачи направления — только приёмки (обычной той же срочности нет)
        g = [r for r in po[n] if r['sost'] in GOTOVYE]
        if not g:
            return 0
        m = min(prior_r(r, sdvig) for r in g)
        return 0 if any(prior_r(r, sdvig) == m and not PRIEMKA_Z.search(str(r.get('z') or '')) for r in g) else 1

    srochn = {n: (min([prior_r(r, sdvig) for r in po[n]] or [99]), tolko_priemki(n), min([r.get('sozd_t') or 0 for r in po[n] if r['sost'] in GOTOVYE] or [0]), n) for n in NAPR}

    def srochnost(n):      # срочность направления постоянна в круге: самый срочный приоритет его открытых задач, затем давность самой старой готовой, затем номер
        return srochn[n]

    def zhdut(n):
        return len(ostalos[n]) > 0

    def zarezervirovano(n):      # свои свободные окна n нужны самому n, пока у него нехватка
        return nuzhno[n]['min'] + nuzhno[n]['dob'] if zhdut(n) else 0

    def vybrat(n, ne=None, chuzhoe=False, tolko_chuzhoe=False, tolko_okno=None, zz=None):
        """→ (окно, источник, пояснение) для направления n или None (нужно новое окно). ne — окно, которому эту задачу брать нельзя (своя сданная на приёмку, Z180-ochered-s3).
        chuzhoe — ведущий разрешил исполнителя из другого направления (s7): без этого окно с другим родным направлением задачу не получает."""
        dop = ((lambda k: k == tolko_okno) if tolko_okno else None) if isinstance(tolko_okno, str) else tolko_okno      # Z2414: строка (адрес), условие-функция (razreshennye_okna) или None
        sv = [o for o in svobodno if (not ne or kto_norm(o['kto']) not in ({ne} if isinstance(ne, str) else ne)) and (dop is None or dop(kto_norm(o['kto'])))]      # s25: «для aN» — только окну aN
        if dopusk is not None and zz is not None:      # Z2534: окно, которому очередь эту задачу не отдаст (автор, «не pN», все исполнители, лимит проверяющих, Фигма, адрес…), в выбор не входит — берём следующее окно / следующую Z
            zan = [(a['z'], a['kto']) for a in nazn]
            dop_ok = []
            for o in sv:
                razresheno, kod = dopusk(zz, kto_norm(o['kto']), zan)
                if razresheno:
                    dop_ok.append(o)
                elif kod == 'limit':      # Z4324: окно было, отсеял только предел проверяющих — это «ждёт: лимит», а не «нужно новое окно»
                    otsev_limit.add(n)
            sv = dop_ok
        svoi = [] if tolko_chuzhoe else sorted((o for o in sv if o['napr'] == n), key=_klyuch_okna)
        if svoi:
            return svoi[0], 'свое', f'свободное окно самого направления {n}'
        rez = [] if tolko_chuzhoe else sorted((o for o in sv if o['napr'] is None), key=_klyuch_okna)
        if rez:
            return rez[0], 'резерв', 'окно без определённого ведущего — наравне со всеми'
        for istochnik, uslovie, pojasn in (('сверх', lambda m: zhdut(m), 'сверх нужды направления {m}'), ('из минимума', lambda m: not zhdut(m), 'у направления {m} нет готовой работы — окно временно свободно')):
            ch = []
            for o in sv:
                m = o['napr']
                if m is None or m == n or not uslovie(m) or not chuzhoe:
                    continue
                if istochnik == 'сверх':
                    zan = sum(1 for x in svobodno if x['napr'] == m)
                    sverh = zan - zarezervirovano(m)      # свободных окон m больше, чем нужно самому m
                    if sverh <= 0:
                        continue
                ch.append(o)
            if ch:
                o = sorted(ch, key=_klyuch_okna)[0]
                return o, istochnik, pojasn.format(m=o['napr'])
        return None

    def vydat(n, raund):
        for i, zz in enumerate(ostalos[n]):      # первая задача, которую есть кому дать (приёмку своей сдачи окно не получает)
            w = vybrat(n, zz.get('ne_okno'), raund < 3 or vneshnee_razresheno(zz, konf), tolko_chuzhoe=raund == 3, tolko_okno=razreshennye_okna(zz), zz=zz)      # круги 1–2 — прежнее поведение; круг 3 (s7) — чужому окну только с разрешением ведущего; Z2414: адрес и/или «нужна Фигма» — набор окон
            if w is None and zz.get('tolko_okno'):      # Z180-ochered-s25: адресат занят/ведущий/не в списке — задача остаётся готовой, чужому окну не отдаём
                if not any(x[0] == zz['z'] for x in otkazy):
                    otkazy.append((zz['z'], f'для {zz["tolko_okno"]}, ждёт адресата'))
                continue
            if w is None and zz.get('figma'):      # Z2414: свободных окон с Фигмой нет — задача остаётся готовой, окну без Фигмы (router/common) не отдаём
                if not any(x[0] == zz['z'] for x in otkazy):
                    otkazy.append((zz['z'], 'не выдаю: ' + FIGMA_PRICHINA))
                continue
            if w is not None and w[0]['napr'] is not None and w[0]['napr'] != n and napr_str(n) in set((konf or {}).get('vneshnee_s_fajlami') or ()) and not fajly_zadachi(zz):
                otkazy.append((zz['z'], f'направление {n}: чужому окну — только с отметкой «файлы: …» (пересечение не проверить) — не отдаю'))      # s23: №3 после проверки совместимости файлов
                continue
            if w is not None and w[1] in ('сверх', 'из минимума') and any(peresechenie_faylov(fajly_zadachi(zz), f) for f in zanyatye_fajly):
                otkazy.append((zz['z'], 'пересечение файлов с задачей в работе — чужому окну не отдаю'))
                continue      # пересечение — отказ чужому окну; задача остаётся готовой (своё/резервное окно её возьмёт позже)
            if w is not None:
                break
        else:
            return False
        o, ist, poch = w
        z = ostalos[n].pop(i)
        svobodno.remove(o)
        zanyatye_fajly.append(fajly_zadachi(z))
        nazn.append(dict(okno=f'{o["mashina"]} {o["okno"]}', kto=o['kto'], napr=n, z=z['z'], istochnik=ist, pochemu=poch, raund=raund, ozu=o['ozu'], bylo_napr=o['napr'],
                         zaim=o['napr'] is not None and o['napr'] != n))
        return True

    nehvataet = {n: 0 for n in NAPR}
    # круг 1 — минимумы по Astra high: при нехватке СНАЧАЛА по одному окну каждому направлению с работой (у кого окон сейчас меньше), затем вторые по срочности и ожиданию;
    # шаг за шагом: выбираем направление с наименьшим числом окон (взятые + уже назначенные в этом круге), среди равных — срочнее и давнее
    naznacheno = {n: 0 for n in NAPR}
    while True:
        kand = [n for n in NAPR if nuzhno[n]['min'] > 0 and zhdut(n)]
        if not kand:
            break
        n = min(kand, key=lambda x: (tab[x]['vzyato'] + naznacheno[x],) + srochnost(x))
        if vydat(n, 1):
            nuzhno[n]['min'] -= 1
            naznacheno[n] += 1
        else:      # окон под это направление больше нет — нехватка; остальные направления пробуем дальше (у них может быть свой источник — своё окно)
            nehvataet[n] += nuzhno[n]['min']
            nuzhno[n]['min'] = 0
    # круг 2 — добавки (чужой глаз c7, Z180-f3-pul-okon): приоритетная задача получает до +3/+2 окон. Строго по срочности: сперва ВСЕ добавки приоритета 1, потом 2 (при нехватке окон
    # режется сперва добавка приоритета 2, потом 1); внутри одного приоритета — по одному окну на задачу за проход (по базовой Z), проходы повторяются, пока есть добавка и окно.
    ocher = sorted(((p, b, n) for n in NAPR for (b, p, _d) in tab[n]['prioritetnye']), key=lambda t: (t[0], 1 if PRIEMKA_Z.search(str(t[1])) else 0, t[1]))      # Z180-ochered-s34: при равной срочности обычная раньше приёмки
    ostatok = {(b, n): d for n in NAPR for (b, _p, d) in tab[n]['prioritetnye']}
    zakryto = set()      # направления, которым окна кончились (vydat не нашёл источник): здесь и только здесь остаток добавки — настоящая нехватка
    for uroven in sorted({p for p, _b, _n in ocher}):
        shag = True
        while shag:
            shag = False
            for p, b, n in ocher:
                if p != uroven or n in zakryto or ostatok[(b, n)] <= 0 or nuzhno[n]['dob'] <= 0 or not zhdut(n):
                    continue
                if vydat(n, 2):
                    nuzhno[n]['dob'] -= 1
                    ostatok[(b, n)] -= 1
                    shag = True
                else:
                    zakryto.add(n)
    for n in zakryto:      # окна кончились — недодано на добавки: «не хватает»; пока свободное окно есть, остаток никуда не уходит
        nehvataet[n] += nuzhno[n]['dob']
    # круг 3 (s7, заимствование) — потребность (минимум + добавки) остаётся потолком для своих и резервных окон, но чужие свободные окна при готовой работе не должны простаивать:
    # оставшиеся готовые задачи с отметкой ведущего получают ЧУЖИЕ окна (родное направление окна не меняется) по одной; сперва направление, где осталось больше готовых
    zakryto3 = set()
    while svobodno:
        kand = [n for n in NAPR if ostalos[n] and n not in zakryto3]
        if not kand:
            break
        n = min(kand, key=lambda x: (-len(ostalos[x]),) + srochnost(x))
        if not vydat(n, 3):
            zakryto3.add(n)
    # устранимый простой: свободное годное окно осталось, а готовая работа ждёт (где-то ещё есть готовые Z) — минуты окна
    gotovo_est = any(ostalos[n] for n in NAPR)
    prostoj = {}
    for o in svobodno:
        k = o['napr'] or '—'
        prostoj[k] = prostoj.get(k, 0) + (o['minuty'] if gotovo_est else 0)
    zhdet_limit = [n for n in NAPR if nehvataet[n] > 0 and n in otsev_limit]      # Z4324: нехватка только из-за предела проверяющих — новое окно не нужно, ждём освобождения проверки
    prosba = [(n, nehvataet[n]) for n in NAPR if nehvataet[n] > 0 and n not in otsev_limit]
    for n in NAPR:
        tab[n]['nehvataet'] = nehvataet[n]
        tab[n]['prostoj_min'] = prostoj.get(n, 0)
    return dict(ok=True, tablica=tab, naznacheniya=nazn, prosba=prosba, zhdet_limit=zhdet_limit, otsev=otsev, otkazy=otkazy, bez_napravleniya=bez, prostoj=prostoj, svobodno_ostalos=[f'{o["mashina"]} {o["okno"]}' for o in svobodno])


def stroka(d, konf=None):
    """«№N имя · минимум M · сейчас S · приоритетных P · добавка +D из Dmax · не хватает X · устранимый простой T мин» (строка владельцу/ХОД)."""
    imya = (konf or {}).get('imena', {}).get(d['napr'], '')
    return (f'№{d["napr"]}{" " + imya if imya else ""} · минимум {d["minimum"]} · сейчас {d["vzyato"]} · приоритетных {len(d["prioritetnye"])} · '
            f'добавка +{d["dobavka"]} из {d["dobavka_max"]} · не хватает {d.get("nehvataet", 0)} · устранимый простой {d.get("prostoj_min", 0)} мин')


def pechat(res, konf, pech=print):
    if not res['ok']:
        pech('конфиг не принят — новой выдачи нет, прежняя выдача (obhod_rabochie) работает как раньше')
        return
    for n in NAPR:
        pech(stroka(res['tablica'][n], konf))
    pech('— распределение (СУХО, ничего не назначено и не отправлено) —')
    for a in res['naznacheniya']:
        pech(f'{a["okno"]} ← {a["z"]} (направление {a["napr"]}{", взято взаймы: родное " + str(a["bylo_napr"]) if a.get("zaim") else ""}; круг {a["raund"]}; {a["istochnik"]}: {a["pochemu"]}; ОЗУ своб {a["ozu"]:g} ГБ)')
    if not res['naznacheniya']:
        pech('выдавать некому или нечего')
    for n, k in res['prosba']:
        pech(f'нужно новое окно: направление {n} · {k} (запускает человек/директор, код окон не запускает)')
    for n in res.get('zhdet_limit', []):
        pech(f'ждёт: лимит проверяющих · направление {n} (нового окна не нужно)')
    for nm, p in res['otsev']:
        pech(f'вне пула: {nm} — {p}')
    for z, p in res.get('otkazy', []):
        pech(f'не отдаю чужому окну: {z} — {p}')
    for z in res['bez_napravleniya']:
        pech(f'не выдаю: {z} — нет направления 1–7')


VKL = '~/.local/state/remlab/vydacha-pul.txt'      # включает реальную выдачу пула директор (позже, после 3 проверочных обходов); возврат к прежней выдаче — одна команда: printf off > файл


def pul_vkluchen(put=None):
    """True только если СОДЕРЖИМОЕ файла целиком (без пробелов и переводов строки по краям, регистр не важен) — «on». Нет файла / не читается / «off» / «on off» / «on мусор» / «yes» / пусто / что угодно
    другое — прежняя выдача (fail-closed): ошибочная строка не должна включать выдачу кодом по числу окон."""
    try:
        with open(os.path.expanduser(put or VKL), encoding='utf-8') as f:
            return f.read().strip().lower() == 'on'
    except (OSError, ValueError):
        return False


# ── CLI: только --suho; ничего не пишет ──────────────────────────────────────────────────────────────────────────────────────────────────────

def chitat_ochered(put):
    """Очередь — только чтение (sqlite mode=ro): ни схемы, ни журнала не создаёт."""
    c = sqlite3.connect('file:' + os.path.abspath(os.path.expanduser(put)) + '?mode=ro', uri=True, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in c.execute("SELECT * FROM zadachi WHERE sost IN ('gotova','vozvrashchena','vzyata')")]
    finally:
        c.close()


def main(argv=None, pech=print):
    ap = argparse.ArgumentParser(description='Общий пул окон — потребность и распределение. Только --suho (ничего не назначает).')
    ap.add_argument('--suho', action='store_true', help='обязателен: показать, кому какое окно было бы выдано')
    ap.add_argument('--ochered', required=True, help='файл очереди (sqlite) — читается только на чтение')
    ap.add_argument('--okna', required=True, help='JSON: строки окон как у obhod_rabochie.sobrat (mashina, okno, vid, minuty, napravlenie)')
    ap.add_argument('--limity', required=True, help='текст вывода limity-mashin')
    ap.add_argument('--konfig')
    ap.add_argument('--ved', help='JSON {"1": ["машина","сессия:окно"], …} — окна ведущих (исключаются)')
    ap.add_argument('--propusk', default='', help='машины через запятую')
    a = ap.parse_args(argv)
    if not a.suho:
        pech('только --suho: боевой режим не подключён (стыковка с выдачей — отдельным шагом)')
        return 2
    konf, pochemu = chitat_konfig(a.konfig)
    if konf is None:
        pech(f'конфиг не принят: {pochemu}')
    with open(a.okna, encoding='utf-8') as f:
        stroki = json.load(f)
    with open(a.limity, encoding='utf-8') as f:
        res_m = razobrat_limity(f.read())
    ved = {}
    if a.ved:
        with open(a.ved, encoding='utf-8') as f:
            ved = {k: tuple(v) for k, v in json.load(f).items()}
    res = raspredelit(chitat_ochered(a.ochered), stroki, ved, res_m, konf, propusk=tuple(x for x in a.propusk.split(',') if x))
    pechat(res, konf, pech)
    return 0 if res['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
