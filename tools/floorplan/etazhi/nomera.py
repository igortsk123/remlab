#!/usr/bin/env python3
"""Номера комнат — один источник на весь путь /try (совет 96 ❓2, шаги 3–4; пробел кода 106 § 1, п.21; владелец TG 2217–2227; директор router 29.11).

Номер комнаты — точка на листе (кружок с цифрой). Из одного файла задания `nomera.json` берутся строки таблицы Э2, лист с кружками и имена комнат итога.

  sobrat — фаза komnaty (до экрана Э2): строка таблицы с точкой подписи → номер.
           Номер напечатан на листе («2», «2а», «5 (room)», «1ж», «с/у 4», «III») — берём его (`otkuda: list`). Нет или уже занят — наш:
           следующий свободный, по порядку сверху вниз, слева направо (`otkuda: nash`). Чужой «2» на листе не повторяем.
           Строка без точки (помещение из слов человека) номера не получает: сверить её с планом нечем.
  sverit — фаза build, после Opus и наложения: точки → метры плана ТОЙ ЖЕ привязкой, что сверка С5 (`try_sverka.privyazka`),
           комната плана ↔ номер. Сверена — точка ровно в одной комнате и в этой комнате ровно одна точка. Иначе строка расхождения:
             mimo          — точка не попала ни в одну комнату (`vne_plana` — и вне плана вообще: чужая квартира на листе или потерянная комната);
             slilis        — две и больше точек в одной комнате (Opus слил), когда не подошли перенос и зона:
               perenos — лишняя точка у края соседней комнаты Opus без точки (подпись легла за край), площадь строки сходится с той комнатой —
                         точка переходит туда, пара сверена (samara-10758858: «Кухня-ниша» в 0,3 м от своей комнаты); только если в
                         комнате-источнике точек ровно две — после переноса остаётся одна (три и больше — «слились», не угадываем; совет 114);
               zona    — открытое пространство: между точками на листе нет стены, сумма площадей строк ≈ площадь комнаты — номера сверены
                         с комнатой вместе («Кухня 1 + Комната 2»), не расхождение;
             bez_tochki    — комната не меньше порога без точки (Opus разрезал или нашёл новую): получает новый свободный номер;
             net_privyazki — привязки нет (не легло наложение и не набралось пар по площадям): ни один номер не сверен.
           Имя комнаты от Opus — только подсказка. Запрос Opus не меняем: сначала сверка кодом (feedback-etazhi-checks-not-model).
Чистые функции, без сети и моделей; входы не меняют. Пороги и тексты — `rules/nomera.json`. 0 долл.

  python tools/floorplan/etazhi/nomera.py sobrat --komnaty komnaty.json [--labels5 labels5.json] --out nomera.json
  python tools/floorplan/etazhi/nomera.py sverit --nomera nomera.json --komnaty komnaty.json --plan plan-clean.json [--fit fit.json]
         [--sheet-px W H] --out nomera-sverka.json
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent                     # tools/floorplan/etazhi
FP = HERE.parent                                           # tools/floorplan: try_sverka
for _p in (FP, FP.parent / 'ops'):
    if str(_p) not in sys.path:
        sys.path.append(str(_p))                           # в конец: модули вызывающего не заслоняем
try:
    from run_card import carded  # noqa: E402  (П1.161 шаг 5: карточка прогона RUN.json у CLI; сбой карточки прогон не валит)
except ImportError as _rc_err:  # файл скопирован плоско, без tools/ops
    print('nomera: карточка прогона недоступна (%s) — прогон идёт без неё' % _rc_err, file=sys.stderr)

    def carded(run_dir, task=None, intermediate=None):
        return lambda fn: fn
import try_sverka as TS  # noqa: E402

RULES_PATH = HERE / 'rules' / 'nomera.json'
NOMERA_V = 1
_NN = None


def _nn():
    """`neutral_names` по пути файла под своим именем — НЕ в `sys.modules['neutral_names']` (сторож `try_polnyj` проверяет, что этот модуль взят
    из снимка кода; как `komnaty_tablica._imya_plana`)."""
    global _NN
    if _NN is None:
        sp = importlib.util.spec_from_file_location('nomera_neutral_names', HERE / 'neutral_names.py')
        _NN = importlib.util.module_from_spec(sp)
        sp.loader.exec_module(_NN)
    return _NN


def rules(path=None) -> dict:
    return json.loads(Path(path or RULES_PATH).read_text(encoding='utf-8'))


def rules_ver(path=None) -> str:
    return hashlib.sha256(Path(path or RULES_PATH).read_bytes()).hexdigest()[:12]


def _pt(v) -> list | None:
    if isinstance(v, (list, tuple)) and len(v) == 2 and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v):
        return [float(v[0]), float(v[1])]
    return None


def _slova(s: str) -> bool:
    """В подписи есть слово (≥ 2 букв подряд, «1ж» — не слово)."""
    return bool(re.search(r'[A-Za-zА-Яа-яЁё]{2,}', s or ''))


# ── sobrat: номера до таблицы ───────────────────────────────────────────────────────────────────────────────

def metka_lista(name) -> str | None:
    """Номер комнаты, напечатанный на листе: «2» → '2', «2а»/«2 А» → '2а', «1ж» → '1', «5 (room)»/«17 Room»/«1 Комната» → '5'/'17'/'1',
    «с/у 4» → '4', «III» → 'III'. Слово без номера («Кухня»), площадь («11,5») — None."""
    s = ' '.join(str(name or '').split())
    if not s or re.search(r'\d\s*[,.]\s*\d', s):                  # «11,5», «14.2 м²» — площадь, не номер
        return None
    m = re.fullmatch(r'(\d{1,3})\s?([A-Za-zА-Яа-яЁё])?', s)
    if m:
        b = (m.group(2) or '').lower()
        return m.group(1) + ('' if b in ('', 'ж') else b)
    NN = _nn()
    rf = NN.rf_label(s)
    if rf and rf[1]:
        return rf[1]
    return NN.sheet_number(s)


def _metka_iz_imeni(nazvanie: str) -> str | None:
    """Без ответа читателя: номер из имени строки таблицы («Комната 2», «Балкон 2а», «Санузел III», «1 Комната»)."""
    s = ' '.join(str(nazvanie or '').split())
    m = re.search(r'(?:^|\s)(\d{1,3}[а-яa-z]?|[IVXL]{1,5})$', s) or re.match(r'^(\d{1,3}[а-яa-z]?)(?=\s)', s)
    return m.group(1) if m else None


def poryadok(items: list, ryad: float) -> list:
    """Порядок чтения точек: ряды сверху вниз (точка в пределах `ryad` от первой точки ряда по Y — тот же ряд), в ряду — слева направо."""
    rest = sorted(items, key=lambda t: (t['pt'][1], t['pt'][0]))
    out = []
    while rest:
        y0 = rest[0]['pt'][1]
        ryad_ = [t for t in rest if t['pt'][1] - y0 <= ryad]
        rest = [t for t in rest if t['pt'][1] - y0 > ryad]
        out += sorted(ryad_, key=lambda t: t['pt'][0])
    return out


def _svobodnye(zanyato: set):
    n = 1
    while True:
        if str(n) not in zanyato:
            yield str(n)
        n += 1


def sobrat(tab: dict | None, l5: dict | None = None, R: dict | None = None) -> dict:
    """Таблица комнат (`komnaty.json`) [+ ответ читателя labels5 — подписи листа как напечатаны] → документ `nomera.json`:
    {'v', 'pravila', 'nomera': [{'stroka', 'metka', 'pt' (сетка 0–1000), 'otkuda' list|nash, 'nazvanie_na_liste'}]} — в порядке чтения листа.
    `stroka` — номер строки таблицы (им адресуются правки руками Э2), `metka` — то, что человек видит в кружке и в строке."""
    R = R or rules()
    rooms = [r for r in ((l5 or {}).get('rooms') or []) if isinstance(r, dict)] if l5 else None
    est = []
    for r in (tab or {}).get('stroki') or []:
        if not isinstance(r, dict) or r.get('iz_teksta'):
            continue
        pt = _pt(r.get('pt'))
        i = r.get('nomer')
        if pt is None or not isinstance(i, int) or isinstance(i, bool):
            continue
        s_lista = r.get('imya_na_liste') and not r.get('imya_iz_slov')
        if rooms is not None and 0 <= i < len(rooms):
            syroe = ' '.join(str(rooms[i].get('name') or '').split())
            m = metka_lista(syroe)
            nazv = (str(r.get('nazvanie') or '') or None) if _slova(syroe) else None
        else:
            m = _metka_iz_imeni(r.get('nazvanie')) if s_lista else None
            nazv = (str(r.get('nazvanie') or '') or None) if s_lista and _slova(re.sub(r'\b(Комната|Помещение)\b', '', str(r.get('nazvanie') or ''))) else None
        est.append({'stroka': i, 'metka_lista': m, 'pt': pt, 'nazvanie_na_liste': nazv})
    est = poryadok(est, float(R['ryad']))
    zanyato, out = set(), []
    for t in est:                                    # номера листа — первыми по порядку чтения; повтор (две «2» на листе) — нашим
        m = t['metka_lista']
        if m and m not in zanyato:
            zanyato.add(m)
            t['metka'], t['otkuda'] = m, 'list'
    svob = _svobodnye(zanyato | {t['metka_lista'] for t in est if t['metka_lista']})
    for t in est:
        if 'metka' not in t:
            t['metka'], t['otkuda'] = next(svob), 'nash'
        out.append({'stroka': t['stroka'], 'metka': t['metka'], 'pt': t['pt'], 'otkuda': t['otkuda'], 'nazvanie_na_liste': t['nazvanie_na_liste']})
    return {'v': NOMERA_V, 'pravila': rules_ver(), 'nomera': out}


# ── sverit: номера ↔ комнаты плана Opus ─────────────────────────────────────────────────────────────────────

def _ided(plan: dict) -> dict:
    """Копия плана с id комнат «#j» уровня 0 (как `plan_ruki._ided`): привязка возвращает комнаты по id — так он однозначно ведёт к индексу j."""
    p = copy.deepcopy(plan)
    for li, lv in enumerate(p.get('levels') or []):
        for j, r in enumerate(lv.get('rooms') or []):
            r['id'] = '#%d' % j if li == 0 else '#%d.%d' % (li, j)
    return p


def _fm(v: float) -> str:
    return ('%.1f' % v).rstrip('0').rstrip('.').replace('.', ',')


def _mediana(xs: list):
    xs = sorted(xs)
    return xs[len(xs) // 2] if xs else None


def sverit(nomera: dict | None, tab: dict | None, plan: dict, *, fit: dict | None = None, sheet_px=None, total: float | None = None,
           R: dict | None = None, sheet=None) -> dict:
    """`nomera.json` + таблица (площади подписей для привязки по площадям) + план Opus (до правок человека) → `nomera-sverka.json`:
    {'v', 'pravila', 'privyazka' {kak, par, prichina}, 'komnaty' {j: {metka, stroka}} — только сверенные, 'slitye' {j: {metki, stroki}},
     'novye' {j: metka} — комнаты без точки с новым номером, 'zony' {j: {metki, stroki}} — открытое пространство (нужен `sheet`: лист или путь;
     без него зон нет — «слились»), 'sverennye' [stroka], 'raskhozhdeniya' [{vid, metki, stroki, j, tekst, …}], 'itog'}."""
    R = R or rules()
    RT = TS.rules()
    TX = R['teksty']
    spisok = [n for n in ((nomera or {}).get('nomera') or []) if isinstance(n, dict) and _pt(n.get('pt')) is not None]
    out = {'v': NOMERA_V, 'pravila': rules_ver(), 'privyazka': None, 'komnaty': {}, 'slitye': {}, 'novye': {}, 'zony': {}, 'sverennye': [],
           'raskhozhdeniya': [], 'itog': None}
    po_stroke = {n['stroka']: n for n in spisok}
    pv = TS.privyazka(tab, _ided(plan), sheet_px=sheet_px, fit=fit, total=total, R=RT)
    T = pv['T']
    out['privyazka'] = {'kak': T['how'] if T else ('вырождена' if pv['vyrozhdena'] else 'не привязать'), 'par': T.get('n') if T else None, 'prichina': pv['prichina']}
    vse_metki = {str(n['metka']) for n in spisok}

    def itog():
        rs = out['raskhozhdeniya']
        out['itog'] = {'tochek': len(spisok), 'svereno': len(out['sverennye']), 'mimo': sum(len(r['metki']) for r in rs if r['vid'] == 'mimo'),
                       'slilis': sum(len(r['metki']) for r in rs if r['vid'] == 'slilis'), 'bez_tochki': sum(1 for r in rs if r['vid'] == 'bez_tochki'),
                       'pereneseno': sum(len(r['metki']) for r in rs if r['vid'] == 'perenos'), 'v_zone': sum(len(z['metki']) for z in out['zony'].values()),
                       'net_privyazki': any(r['vid'] == 'net_privyazki' for r in rs)}
        out['itog']['sovpali_vse'] = bool(spisok) and out['itog']['svereno'] == len(spisok) and not out['itog']['bez_tochki']
        return out

    if T is None:
        if spisok:
            out['raskhozhdeniya'].append({'vid': 'net_privyazki', 'metki': [n['metka'] for n in spisok], 'stroki': [n['stroka'] for n in spisok], 'j': None,
                                          'tekst': TX['net_privyazki'].format(prichina=pv['prichina'])})
        return itog()

    rooms = pv['rooms']
    jj = [int(str(rm['id'])[1:]) for rm in rooms]              # индекс комнаты уровня 0 (vector_rooms пропускает контуры < 3 точек)
    svoi = {r['nomer'] for (r, *_rest) in pv['svoi']}
    okno = float(RT['okno_podpisi_m'])
    v_komnate = {}                                            # j → [номера строк]
    for n in spisok:
        s = n['stroka']
        if s in pv['obsh']:                                   # подпись = общая площадь объявления — не комната (как у сверки С5)
            continue
        p = pv['pts'].get(s)
        if p is None or s not in svoi:
            out['raskhozhdeniya'].append({'vid': 'mimo', 'vne_plana': True, 'metki': [n['metka']], 'stroki': [s], 'j': None,
                                          'tekst': TX['mimo_vne_plana'].format(metka=n['metka'])})
            continue
        kand = [(rm['geom'].distance(p), jj[q]) for q, rm in enumerate(rooms) if rm['geom'].buffer(okno).contains(p)]
        if not kand:
            out['raskhozhdeniya'].append({'vid': 'mimo', 'vne_plana': False, 'metki': [n['metka']], 'stroki': [s], 'j': None,
                                          'tekst': TX['mimo'].format(metka=n['metka'])})
            continue
        v_komnate.setdefault(min(kand)[1], []).append(s)
    porog = float(R['bez_tochki_min_m2'])
    po_j = {jj[q]: rm for q, rm in enumerate(rooms)}
    plosh = {r['nomer']: a for (r, _x, _y, a) in pv['svoi'] if a}
    k_lista = _mediana([plosh[ss[0]] / po_j[j]['geom'].area for j, ss in v_komnate.items()      # площадь строки / площадь комнаты Opus у одиночных
                        if len(ss) == 1 and ss[0] in plosh and po_j[j]['geom'].area > 0])
    PR, ZN = R['perenos'], R['zona']
    if k_lista is None or sum(1 for ss in v_komnate.values() if len(ss) == 1) < int(PR['mediana_min']):
        k_lista = 1.0

    def shoditsya(a, rm, dolya):                              # площадь строки ≈ площадь комнаты Opus (с поправкой на масштаб площадей листа)
        return rm['geom'].area > 0 and abs(a / (k_lista * rm['geom'].area) - 1) <= float(dolya)

    for j in sorted(list(v_komnate)):                         # перенос: лишняя точка — к соседней комнате без точки, ближайшая пара первой
        while len(v_komnate[j]) == 2:                         # совет 114: источник после переноса — ровно с одной точкой, иначе не переносим
            best = None
            for s in v_komnate[j]:
                for q, rm in po_j.items():
                    if q in v_komnate or rm['geom'].area < porog:
                        continue
                    d = rm['geom'].distance(pv['pts'][s])
                    ok = (d <= float(PR['do_m']) and shoditsya(plosh[s], rm, PR['ploshchad_dolya'])) if s in plosh else d <= float(PR['bez_ploshchadi_m'])
                    if ok and (best is None or d < best[0]):
                        best = (d, s, q)
            if best is None:
                break
            d, s, q = best
            v_komnate[j].remove(s)
            v_komnate[q] = [s]
            out['raskhozhdeniya'].append({'vid': 'perenos', 'metki': [po_stroke[s]['metka']], 'stroki': [s], 'j': q, 'iz_j': j, 'do_m': round(d, 2),
                                          'tekst': TX['perenos'].format(metka=po_stroke[s]['metka'], do_m=_fm(d), imya=po_j[q]['name'] or '—')})
    walls = None
    if sheet is not None and any(len(ss) > 1 for ss in v_komnate.values()):
        import kruzhki
        walls, _s, _p = kruzhki.steny(sheet)
        if walls is not None and float(walls.mean()) > float(kruzhki.rules()['steny_max_dolya']):   # стены не выделились — зон не ищем
            walls = None
    for j in sorted(v_komnate):
        ss = v_komnate[j]
        if len(ss) > 1 and walls is not None and all(s in plosh for s in ss) and shoditsya(sum(plosh[s] for s in ss), po_j[j], ZN['ploshchad_dolya']) \
                and not any(kruzhki.stena_mezhdu(walls, po_stroke[a]['pt'], po_stroke[b]['pt']) for i, a in enumerate(ss) for b in ss[i + 1:]):
            out['zony'][str(j)] = {'metki': [po_stroke[s]['metka'] for s in ss], 'stroki': ss}
            out['sverennye'] += ss
            continue
        if len(ss) == 1:
            out['komnaty'][str(j)] = {'metka': po_stroke[ss[0]]['metka'], 'stroka': ss[0]}
            out['sverennye'].append(ss[0])
        else:
            mm = [po_stroke[s]['metka'] for s in ss]
            out['slitye'][str(j)] = {'metki': mm, 'stroki': ss}
            out['raskhozhdeniya'].append({'vid': 'slilis', 'metki': mm, 'stroki': ss, 'j': j, 'tekst': TX['slilis'].format(metki=' и '.join(mm))})
    svob = _svobodnye(vse_metki)
    for q, rm in enumerate(rooms):                            # комнаты без точки — в порядке плана
        j = jj[q]
        if j in v_komnate or rm['geom'].area < porog:
            continue
        m = next(svob)
        out['novye'][str(j)] = m
        out['raskhozhdeniya'].append({'vid': 'bez_tochki', 'metki': [m], 'stroki': [], 'j': j, 'imya': rm['name'], 'balkon': TS.is_balcony(rm['name']),
                                      'ploshchad_m2': round(float(rm['geom'].area), 2),
                                      'tekst': TX['bez_tochki'].format(imya=rm['name'] or '—', ploshchad=_fm(rm['geom'].area), metka=m)})
    out['sverennye'].sort()
    return itog()


# ── CLI ─────────────────────────────────────────────────────────────────────────────────────────────────────

def _json(p):
    return json.loads(Path(p).read_text(encoding='utf-8')) if p else None


def _card_dir(*a, **kw):
    """папка прогона для карточки RUN.json = папка выходного файла (--out)"""
    argv = a[0] if a and a[0] is not None else sys.argv[1:]
    for i, x in enumerate(argv):
        if x == '--out' and i + 1 < len(argv):
            return str(Path(argv[i + 1]).resolve().parent)
        if x.startswith('--out='):
            return str(Path(x[6:]).resolve().parent)
    return '.'


@carded(_card_dir)
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('sobrat')
    a.add_argument('--komnaty', required=True)
    a.add_argument('--labels5')
    a.add_argument('--out', required=True)
    b = sub.add_parser('sverit')
    b.add_argument('--nomera', required=True)
    b.add_argument('--komnaty', required=True)
    b.add_argument('--plan', required=True)
    b.add_argument('--fit')
    b.add_argument('--sheet-px', nargs=2, type=float)
    b.add_argument('--out', required=True)
    x = ap.parse_args(argv)
    if x.cmd == 'sobrat':
        doc = sobrat(_json(x.komnaty), _json(x.labels5))
    else:
        doc = sverit(_json(x.nomera), _json(x.komnaty), _json(x.plan), fit=_json(x.fit), sheet_px=tuple(x.sheet_px) if x.sheet_px else None)
    Path(x.out).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    return 0


if __name__ == '__main__':
    sys.exit(main())
