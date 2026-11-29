#!/usr/bin/env python3
"""Подбор порогов определителя качества листа (ред.3) — ТОЛЬКО скриптом, ТОЛЬКО по половине A разметки владельца.

Вход: файл A (88 листов; лист · ответ_владельца плохой/годный · группа) + картинки листов (только чтение);
правила — rules/kachestvo-lista.json (виды флагов фиксированы человеком по правилу владельца, скрипт двигает только пороги).
Запуск (из корня репо):
  python tools/floorplan/etazhi/kachestvo_lista_podbor.py --a <polovina-A-podbor.tsv> [--feat кэш.json] [--write правила.json] [--check]
  --feat   кэш признаков (нет файла — считаются по картинкам и сохраняются; признаки не зависят от порогов)
  --write  записать подобранные пороги в файл правил (остальное в файле не трогается)
  --check  код 1, если пороги в файле правил не равны подобранным (так директор сверяет)

ПРОЦЕДУРА (она же в OTCHET-red3.md):
 1. Ось (правило владельца 28.11): считаются только замечания про резкость линий и «фото, не скан» —
    blur, blur_strong, thin_stroke, small_text, small_certain, photo_bg, not_drawing, skew, skew_strong, perspective, perspective_strong.
    Остальное (small_sheet, no_text, no_digits, multi_plan, ink_outside, cut) — справка, в вердикт не идёт: вид kind=info в правилах.
 2. Двигаются только пороги из TUNE (сетка значений ниже); виды флагов, small_certain, skew_strong (= порог доворота планировщика)
    и срез чёрных полей не двигаются.
 3. Критерий на A: «названо» = вердикт «плохой»; точность = доля «плохой» у владельца среди названных.
    Допустимо: точность ≥ 0,85 (цель владельца ≥ 0,80 + запас 5 пунктов на шум половины в 88 листов). Среди допустимых — больше всего названных «плохих» владельца (TP); если допустимых нет — выше точность.
 4. Перебор — покоординатный: параметры в порядке TUNE, у каждого — все значения сетки при остальных зафиксированных, выбирается лучшее по критерию;
    круги по всем параметрам повторяются, пока что-то меняется (не более 10 кругов). Старт — пороги ред.1 (START).
 5. Равенство: меньше ложных «плохой» (FP) → ближе к стартовому значению → меньшее значение.
 6. Печатается: найденные пороги; точность и пропуски на A как есть и с весами групп (вес группы = число листов группы в индексе / число в A:
    плохих 110, граница 194, хороших 932 из 1238); таблица по флагам (владелец да/нет); ложные и пропущенные листы.
"""
import argparse
import collections
import copy
import csv
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kachestvo_lista as K  # noqa: E402

W = '/home/pakar/remlab-logs/etazhi-walls'
PRECISION_MIN = 0.85
MAX_ROUNDS = 10
A_MD5 = 'cd8d85de'
GROUP_INDEX_N = {'116-ред1-плохой': 110, '60-ред1-граница': 194, '60-ред1-хороший': 932}   # на индексе 1238: плохих 110, граница 194, хороших 932

# (флаг, параметр, сетка, старт = порог ред.1)
def _grid(a, b, st):
    n = int(round((b - a) / st))
    return [round(a + i * st, 4) for i in range(n + 1)]

TUNE = [
    ('blur', 'min_edge_w_px', _grid(2.2, 3.4, 0.1), 2.7),
    ('blur_strong', 'min_edge_w_px', _grid(3.0, 5.0, 0.25), 3.5),
    ('thin_stroke', 'min_stroke', _grid(2.0, 6.0, 0.25), 3.0),
    ('small_text', 'min_glyph_h', _grid(5.0, 10.0, 0.5), 7.0),
    ('skew', 'min_deg', _grid(1.0, 4.0, 0.5), 2.0),
    ('perspective', 'min_worst', _grid(2.0, 6.0, 0.5), 3.0),
    ('perspective_strong', 'min_worst', _grid(4.0, 9.0, 0.5), 5.0),
    ('photo_bg', 'min_bg_range', _grid(0.4, 0.9, 0.05), 0.6),
    ('not_drawing', 'min_tone_share', _grid(0.0, 0.4, 0.05), 0.0),
]


def load_a(path):
    raw = open(path, 'rb').read()
    if not hashlib.md5(raw).hexdigest().startswith(A_MD5):
        sys.exit('файл A не тот: md5 %s, нужен %s…' % (hashlib.md5(raw).hexdigest(), A_MD5))
    rows = list(csv.DictReader(open(path, encoding='utf-8'), delimiter='\t'))
    if len(rows) != 88:
        sys.exit('в файле A %d листов, нужно 88' % len(rows))
    return rows


def features_for(rows, cache, rules):
    if cache and os.path.exists(cache):
        data = json.load(open(cache, encoding='utf-8'))
        if [d['лист'] for d in data] == [r['лист'] for r in rows]:
            return data
    import cv2
    idx = {}
    for r in csv.DictReader(open(W + '/ru-plans-svezhie2/index.csv', encoding='utf-8')):
        idx.setdefault(K.sheet_name(r), r)
    rez = {r['лист']: r for r in csv.DictReader(open(W + '/kachestvo-lista/kachestvo-rezerv74.tsv', encoding='utf-8'), delimiter='\t')}
    out = []
    for r in rows:
        name = r['лист']
        p = os.path.join(W, idx[name]['папка'], name, idx[name]['plan_file']) if name in idx else os.path.join(W, rez[name]['источник'])
        img = cv2.imread(p, cv2.IMREAD_COLOR)
        if img is None:
            sys.exit('не читается картинка: %s' % p)
        out.append({'лист': name, 'ответ': r['ответ_владельца'], 'группа': r['группа'], 'f': K.features(img, rules.get('border_strip'))})
    if cache:
        json.dump(out, open(cache, 'w', encoding='utf-8'), ensure_ascii=False)
    return out


def with_values(rules, values):
    r = copy.deepcopy(rules)
    for (flag, par, _g, _s), v in zip(TUNE, values):
        r['flags'][flag][par] = v
    return r


def score(data, rules):
    named = tp = 0
    for d in data:
        if K.verdict(d['f'], rules)['verdict'] == 'плохой':
            named += 1
            tp += d['ответ'] == 'плохой'
    prec = tp / named if named else 0.0
    return named, tp, prec


def key(data, rules, value, start):
    named, tp, prec = score(data, rules)
    ok = prec >= PRECISION_MIN
    return (ok, tp if ok else prec, -(named - tp), -abs(value - start), -value)


def fit(data, rules):
    values = [s for (_f, _p, _g, s) in TUNE]
    for _round in range(MAX_ROUNDS):
        changed = False
        for i, (flag, par, grid, start) in enumerate(TUNE):
            best = None
            for v in grid:
                trial = list(values)
                trial[i] = v
                k = key(data, with_values(rules, trial), v, start)
                if best is None or k > best[0]:
                    best = (k, v)
            if best[1] != values[i]:
                values[i] = best[1]
                changed = True
        if not changed:
            break
    return values


def report(data, rules, title):
    gn = collections.Counter(d['группа'] for d in data)
    wt = {g: GROUP_INDEX_N[g] / gn[g] for g in gn}
    per = collections.defaultdict(lambda: [0, 0])
    verd = collections.Counter()
    fp, miss = [], []
    named = tp = 0
    wn = wtp = wbad = wmiss = 0.0
    for d in data:
        v = K.verdict(d['f'], rules)
        own = d['ответ'] == 'плохой'
        w = wt[d['группа']]
        verd[(v['verdict'], own)] += 1
        for x in v['flags']:
            per[(x['key'], x['kind'])][0 if own else 1] += 1
        if own:
            wbad += w
        if v['verdict'] == 'плохой':
            named += 1
            wn += w
            if own:
                tp += 1
                wtp += w
            else:
                fp.append('%s [%s] %s' % (d['лист'], d['группа'], ','.join(x['key'] for x in v['flags'])))
        elif own:
            wmiss += w
            miss.append('%s [%s] %s %s' % (d['лист'], d['группа'], v['verdict'], ','.join(x['key'] for x in v['flags'])))
    nbad = sum(1 for d in data if d['ответ'] == 'плохой')
    print('\n=== %s' % title)
    print('КАК ЕСТЬ (88 листов; «плохой» у владельца %d): названо плохим %d, из них владелец «плохой» %d → точность %.0f %% (%d из 10); не названо «плохих» владельца %d из %d (%.0f %%)' % (
        nbad, named, tp, 100.0 * tp / max(named, 1), round(10.0 * tp / max(named, 1)), nbad - tp, nbad, 100.0 * (nbad - tp) / nbad))
    print('С ВЕСАМИ ГРУПП (вес = листов в индексе / в A: %s): точность %.0f %%; не названо «плохих» владельца %.0f %%' % (
        ', '.join('%s ×%.1f' % (g, wt[g]) for g in sorted(wt)), 100.0 * wtp / max(wn, 1e-9), 100.0 * wmiss / max(wbad, 1e-9)))
    print('вердикт / владелец: ' + ', '.join('%s/%s %d' % (k[0], 'плохой' if k[1] else 'годный', n) for k, n in sorted(verd.items())))
    print('флаг (вид): владелец да / нет')
    for k, v in sorted(per.items(), key=lambda kv: -sum(kv[1])):
        print('  %-20s %-5s %3d / %d' % (k[0], k[1], v[0], v[1]))
    print('ложно «плохой» (владелец «годный»):')
    for x in fp:
        print('   ', x)
    print('не названы (владелец «плохой»):')
    for x in miss:
        print('   ', x)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--a', required=True)
    ap.add_argument('--feat')
    ap.add_argument('--rules', default=os.path.join(HERE, 'rules', 'kachestvo-lista.json'))
    ap.add_argument('--write')
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()
    rules = json.load(open(a.rules, encoding='utf-8'))
    rows = load_a(a.a)
    data = features_for(rows, a.feat, rules)
    start = with_values(rules, [s for (_f, _p, _g, s) in TUNE])
    values = fit(data, rules)
    fitted = with_values(rules, values)
    report(data, start, 'СТАРТ: пороги ред.1 (ось ред.3)')
    report(data, fitted, 'ПОДОБРАНО скриптом')
    print('\nПОДОБРАННЫЕ ПОРОГИ:')
    for (flag, par, _g, s), v in zip(TUNE, values):
        print('  %s.%s = %s   (старт %s)' % (flag, par, v, s))
    if a.write:
        json.dump(fitted, open(a.write, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
        print('правила записаны:', a.write)
    if a.check:
        diff = [(f, p, rules['flags'][f][p], v) for (f, p, _g, _s), v in zip(TUNE, values) if rules['flags'][f][p] != v]
        if diff:
            print('ПОРОГИ В ФАЙЛЕ ПРАВИЛ ≠ ПОДОБРАННЫМ:', diff)
            sys.exit(1)
        print('пороги в файле правил = подобранным')


if __name__ == '__main__':
    main()
