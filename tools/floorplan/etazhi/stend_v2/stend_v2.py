"""Стенд v2 подтяжки стен (план try-podtyazhka-sten-01 § 14.2–14.3; T-20261201-stend-v2). Инструмент, в /try не входит; модель не зовёт.
  sobrat  --out D                                  — 30 основ × виды (stend_v2.json `vidy`) → D/sluchai/<id>/case.json (+ лист)
  prognat --stend D --shag net|ideal|podtyazhka|modul:func [--wt WT] [--R '{json}'] --out RES.jsonl [--jobs 8] [--vidy 1,2] [--sluchai id,id]
  svod    RES.jsonl [--stend D]                    — по видам и всего (виды 1–5): доля порчи + граница 95 %, доля улучшенных, охват; с --stend
                                                     ещё «против своего чистого прогона» (истина — итог шага на виде 0 той же основы)
  kadry   --stend D --res RES.jsonl --out K [--vse] — кадры испорченных случаев и Воронежа (красное — было, зелёное — стало, синее — истина)
  vrn     --stend D --res RES.jsonl --out F.jpg     — Воронеж на чистой основе «было | шаг 0 | шаг 1», как /try
Шаг гоняется чёрным ящиком в своём процессе (≤ --jobs), модули стенда своих имён с подтяжкой не делят."""
import argparse
import json
import os
import sys
import time
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cv2  # noqa: E402
import numpy as np  # noqa: E402

import merka_v2 as MK  # noqa: E402
import stend_geom as G  # noqa: E402
import stend_porcha as SP  # noqa: E402
import stend_shagi as SH  # noqa: E402

VIDY = {0: 'чистая основа', 1: 'привязка: сдвиг/масштаб/поворот', 2: 'мелкий лист + размытие + JPEG', 3: 'обманки', 4: 'изгиб листа', 5: 'ошибки Клода'}
_F = None
_A = None


def _init(shag, wt, R_over):
    global _F, _A
    os.environ.setdefault('OMP_NUM_THREADS', '1')
    cv2.setNumThreads(1)
    _F = SH.fabrika(shag, wt, R_over)
    _A = (shag, wt, R_over)


def zagruzit(d):
    case = json.loads(Path(d, 'case.json').read_text(encoding='utf-8'))
    po = json.loads(Path(case['osnova']['plan']).read_text(encoding='utf-8'))
    fo = json.loads(Path(case['osnova']['fit']).read_text(encoding='utf-8'))
    return case, po, fo


def s_istiny(case, fo):
    s = float(fo['scale_px_per_unit_cm'])
    if case['karta']['tip'] == 'umen':
        s *= float(np.mean(case['karta']['k']))
    return s


def odin(d):
    M = SP.load_rules()['merka']
    case, po, fo = zagruzit(d)
    plan = case.get('plan') or po
    fit = case['fit']
    g = cv2.imread(case['sheet'], cv2.IMREAD_GRAYSCALE)
    ist = MK.istina_px(case, po, fo)
    s = s_istiny(case, fo)
    t0 = time.time()
    try:
        p2, f2, zh = _F(case, plan, g, fit, case['sheet'], ist)
        err = None
    except Exception as e:  # noqa: BLE001 — сбой шага = отказ шага, в своде строкой
        p2, f2, zh, err = plan, fit, {}, '%s: %s' % (type(e).__name__, e)
    sek = time.time() - t0
    m = MK.ocenit(case, ist, s, plan, fit, p2, f2, M)
    return dict(m, id=case['id'], vid=case['vid'], osnova=case['osnova']['key'], sek=round(sek, 2), sboj=err, zadano=case.get('zadano'),
                plan_po=p2 if p2 is not plan else None, fit_po=f2 if f2 is not fit else None, fit_shag0=zh.get('fit_shag0'), stroka=zh.get('stroka'))


def cmd_prognat(a):
    R_over = json.loads(a.R) if a.R else {}
    ds = sorted(str(p) for p in Path(a.stend, 'sluchai').iterdir() if p.is_dir())
    if a.vidy:
        vv = {int(x) for x in a.vidy.split(',')}
        ds = [d for d in ds if int(Path(d).name.split('-')[0][1:]) in vv]
    if a.sluchai:
        ss = set(a.sluchai.split(','))
        ds = [d for d in ds if Path(d).name in ss]
    t0 = time.time()
    with Pool(a.jobs, initializer=_init, initargs=(a.shag, a.wt, R_over)) as pool, open(a.out, 'w', encoding='utf-8') as fo:
        for j, r in enumerate(pool.imap_unordered(odin, ds)):
            fo.write(json.dumps(r, ensure_ascii=False, default=float) + '\n')
            fo.flush()
            print('%d/%d %s порча=%s улучш=%d/%d двинуто=%d/%d %.1f с%s' % (j + 1, len(ds), r['id'], r['porcha'], r['uluchsheno'], r['s_oshibkoj'], r['dvinuto'],
                                                                           r['sten'], r['sek'], ' СБОЙ ' + r['sboj'] if r['sboj'] else ''), flush=True)
    print('готово: %d случаев за %.0f с (шаг %s, wt %s, R %s)' % (len(ds), time.time() - t0, a.shag, a.wt, R_over), flush=True)


def _chitat(pp):
    """один или несколько RES.jsonl: случай из более позднего файла заменяет прежний (перегон одного вида)."""
    by = {}
    for p in ([pp] if isinstance(pp, str) else pp):
        for x in Path(p).read_text(encoding='utf-8').splitlines():
            if x.strip():
                r = json.loads(x)
                by[r['id']] = r
    return list(by.values())


def _protiv_bazy(rows, stend):
    """порча «против своего чистого прогона»: истина — итог шага на виде 0 той же основы, перенесённый на лист случая."""
    M = SP.load_rules()['merka']
    baza = {r['osnova']: r for r in rows if r['vid'] == 0}
    out = []
    for r in rows:
        if r['vid'] == 0 or r['osnova'] not in baza:
            continue
        case, po, fo = zagruzit(Path(stend, 'sluchai', r['id']))
        b = baza[r['osnova']]
        ist = MK.istina_px(case, b['plan_po'] or po, b['fit_po'] or fo)
        plan = case.get('plan') or po
        m = MK.ocenit(case, ist, s_istiny(case, fo), plan, case['fit'], r['plan_po'] or plan, r['fit_po'] or case['fit'], M)
        out.append(dict(m, vid=r['vid'], id=r['id'], osnova=r['osnova'], sek=r.get('sek', 0), plan_po=r['plan_po'], fit_po=r['fit_po'], zadano=r.get('zadano'),
                        ist_baza=(b['plan_po'], b['fit_po'])))
    return out


def _tablica(rows, zag):
    """печатает таблицу по видам → {вид: три числа + время} для json рядом с кодом."""
    print(zag)
    print('вид\tслучаев\tпорча\tдоля\tграница95\tулучшено (из стен с ошибкой)\tохват (двинуто стен)\tсек/лист ср/макс')
    out = {}
    for v in sorted({r['vid'] for r in rows}) + ['1–5']:
        rr = [r for r in rows if (r['vid'] == v if v != '1–5' else r['vid'] != 0)]
        if not rr:
            continue
        S = MK.svod(rr)
        sk = [r.get('sek', 0) for r in rr]
        out[str(v)] = dict(S, imya=VIDY.get(v, 'всего'), sek_sred=round(float(np.mean(sk)), 1), sek_maks=round(float(np.max(sk)), 1))
        print('%s %s\t%d\t%d\t%s\t%s\t%s (%d/%d)\t%s (%d/%d)\t%.1f/%.1f' % (
            v, VIDY.get(v, 'всего'), S['sluchaev'], S['porcha'], S['dolya_porchi'], S['granica_95'], S['dolya_uluchshennyh'], S['uluchsheno'],
            S['sten_s_oshibkoj'], S['ohvat'], S['dvinuto'], S['sten'], float(np.mean(sk)), float(np.max(sk))))
    return out


def cmd_svod(a):
    rows = _chitat(a.res)
    J = {'res': a.res, 'stend': a.stend, 'protiv_kloda': _tablica(rows, '== против истины основы (стены Клода на принятой привязке) ==')}
    sb = [r for r in rows if r.get('sboj')]
    if sb:
        print('сбоев шага: %d — %s' % (len(sb), '; '.join('%s %s' % (r['id'], r['sboj'][:80]) for r in sb[:5])))
    pr = {}
    for r in rows:
        for w, why in r['prichiny'].items():
            for x in why:
                kk = x.split(' ')[0]
                pr[kk] = pr.get(kk, 0) + 1
    print('причины порчи стен:', pr)
    print('испорчено:', ', '.join('%s[%s]' % (r['id'], ','.join(sorted(r['prichiny']))) for r in rows if r['porcha']))
    if a.stend and any(r['vid'] == 0 for r in rows):
        J['protiv_svoego_chistogo'] = _tablica(_protiv_bazy(rows, a.stend), '== против своего чистого прогона (истина — итог шага на виде 0 той же основы) ==')
    J['prichiny_porchi_sten'] = pr
    if a.json:
        Path(a.json).write_text(json.dumps(J, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print('ед. сверка: 0 из 149 → граница %.4f; 0 из 63 → %.4f; нужно случаев при 0/1/2 порчах для ≤ 2 %%: %s' % (
        MK.cp_verh(0, 149), MK.cp_verh(0, 63), [MK.nuzhno_sluchaev(x, 0.02) for x in (0, 1, 2)]))


# --- кадры (как /try: полосы стен полупрозрачные, двери зелёные, окна оранжевые) ---
def nalozhenie(img, plan, fit, cvet=(230, 90, 40)):
    a = img.copy()
    ov = a.copy()
    k = G.k_plana(plan)
    s = float(fit['scale_px_per_unit_cm'])
    S = G.steny_px(plan, fit)
    W = {w['id']: w for w in plan['levels'][0]['walls']}
    for i, (A, B) in S.items():
        cv2.line(ov, tuple(int(v) for v in A), tuple(int(v) for v in B), cvet, max(2, int(round(float(W[i].get('thickness') or 0.15) * k * s))))
    a = cv2.addWeighted(ov, 0.45, a, 0.55, 0)
    C = G.steny_cm(plan)
    for o in plan['levels'][0].get('openings', []) or []:
        w = o.get('wall')
        if w not in C:
            continue
        p0, p1 = C[w]
        u = (p1 - p0) / max(1e-9, float(np.hypot(*(p1 - p0))))
        off, wd = float(o.get('offset') or 0) * k, float(o.get('width') or 0) * k
        P = G.v_px(fit, np.array([p0 + u * off, p0 + u * (off + wd)]))
        cv2.line(a, tuple(int(v) for v in P[0]), tuple(int(v) for v in P[1]), (40, 170, 30) if o.get('type') == 'door' else (20, 140, 240), max(3, int(round(12 * s))))
    return a


def osi(img, S, cvet, th):
    for A, B in S.values():
        cv2.line(img, tuple(int(round(v)) for v in A), tuple(int(round(v)) for v in B), cvet, th, cv2.LINE_AA)


def _v(img, h=900):
    return cv2.resize(img, (int(img.shape[1] * h / img.shape[0]), h), interpolation=cv2.INTER_AREA if img.shape[0] > h else cv2.INTER_CUBIC)


def _podp(img, t):
    cv2.putText(img, t, (8, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 4)
    cv2.putText(img, t, (8, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 2)
    return img


def kadr_sluchaya(stend, r):
    case, po, fo = zagruzit(Path(stend, 'sluchai', r['id']))
    col = cv2.imread(case['sheet'], cv2.IMREAD_COLOR)
    up = max(1.0, 900.0 / col.shape[0])
    col = cv2.resize(col, None, fx=up, fy=up, interpolation=cv2.INTER_CUBIC) if up > 1 else col
    plan = case.get('plan') or po
    sc = lambda S: {i: (np.asarray(A) * up, np.asarray(B) * up) for i, (A, B) in S.items()}  # noqa: E731
    pb, fb = r.get('ist_baza') or (None, None)
    ist = sc(MK.istina_px(case, pb or po, fb or fo))
    do = sc(G.steny_px(plan, case['fit']))
    po_ = sc(G.steny_px(r['plan_po'] or plan, r['fit_po'] or case['fit']))
    base = (0.55 * col + 0.45 * 255).astype(np.uint8)
    a, b = base.copy(), base.copy()
    osi(a, ist, (230, 120, 0), 1)
    osi(a, do, (30, 30, 220), 2)
    osi(b, ist, (230, 120, 0), 1)
    osi(b, po_, (30, 160, 30), 2)
    for i in r['prichiny']:
        if i in po_:
            m = (np.asarray(po_[i][0]) + np.asarray(po_[i][1])) / 2
            cv2.circle(b, (int(m[0]), int(m[1])), 18, (0, 0, 255), 2)
    zd = json.dumps(r.get('zadano') or {}, ensure_ascii=False)[:90]
    return np.hstack([_podp(_v(a), 'bylo (krasnoe) %s' % r['id']), _podp(_v(b), 'stalo (zelenoe), porcha %d sten' % len(r['prichiny']))]), zd


def cmd_kadry(a):
    rows = _chitat(a.res)
    if a.baza:                                              # истина (синее) и порча — против своего чистого прогона
        rows = _protiv_bazy(rows, a.stend)
    os.makedirs(a.out, exist_ok=True)
    glavnye = SP.load_rules()['osnova']['obyazatelno']                 # главный лист проверки (владелец: Воронеж) — всегда в кадрах
    vse = [r for r in rows if r['porcha'] or a.vse or r['id'].split('-', 1)[1] in glavnye]
    for r in vse:
        im, zd = kadr_sluchaya(a.stend, r)
        cv2.imwrite(str(Path(a.out, r['id'] + '.jpg')), im, [cv2.IMWRITE_JPEG_QUALITY, 85])
        print(r['id'], 'порча' if r['porcha'] else '', r['prichiny'], zd)


def cmd_vrn(a):
    rows = _chitat(a.res)
    r = next(x for x in rows if x['id'] == 'v0-' + (a.key or SP.load_rules()['osnova']['obyazatelno'][0]))
    case, po, fo = zagruzit(Path(a.stend, 'sluchai', r['id']))
    col = cv2.imread(case['sheet'], cv2.IMREAD_COLOR)
    f0 = r['fit_shag0'] or fo
    p1, f1 = r['plan_po'] or po, r['fit_po'] or fo
    pan = [_podp(_v(nalozhenie(col, po, fo)), 'bylo'), _podp(_v(nalozhenie(col, po, f0)), 'shag 0 (%s)' % ('prinyat' if r['fit_shag0'] else 'net')),
           _podp(_v(nalozhenie(col, p1, f1)), 'shag 1: dvinuto %d iz %d, porcha %d' % (r['dvinuto'], r['sten'], len(r['prichiny'])))]
    cv2.imwrite(a.out, np.hstack(pan), [cv2.IMWRITE_JPEG_QUALITY, 88])
    print(r.get('stroka'), r['prichiny'])


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest='cmd', required=True)
    x = sp.add_parser('sobrat')
    x.add_argument('--out', required=True)
    x = sp.add_parser('prognat')
    x.add_argument('--stend', required=True)
    x.add_argument('--shag', required=True)
    x.add_argument('--wt')
    x.add_argument('--R')
    x.add_argument('--out', required=True)
    x.add_argument('--jobs', type=int, default=8)
    x.add_argument('--vidy')
    x.add_argument('--sluchai')
    x = sp.add_parser('svod')
    x.add_argument('res', nargs='+')
    x.add_argument('--stend')
    x.add_argument('--json', help='числа свода — в файл (рядом с кодом: stend_v2/rezultaty/<прогон>.json)')
    x = sp.add_parser('kadry')
    x.add_argument('--stend', required=True)
    x.add_argument('--res', required=True, nargs='+')
    x.add_argument('--out', required=True)
    x.add_argument('--vse', action='store_true')
    x.add_argument('--baza', action='store_true')
    x = sp.add_parser('vrn')
    x.add_argument('--stend', required=True)
    x.add_argument('--res', required=True, nargs='+')
    x.add_argument('--out', required=True)
    x.add_argument('--key', help='ключ основы; по умолчанию — первый из osnova.obyazatelno (stend_v2.json)')
    a = ap.parse_args()
    if a.cmd == 'sobrat':
        SP.sobrat(SP.load_rules(), a.out)
    else:
        {'prognat': cmd_prognat, 'svod': cmd_svod, 'kadry': cmd_kadry, 'vrn': cmd_vrn}[a.cmd](a)


if __name__ == '__main__':
    main()
