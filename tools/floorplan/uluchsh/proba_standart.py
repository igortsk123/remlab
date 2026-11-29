"""T-proba21-A8 (рабочий common-1, 29.11) · проверка стандарта SVG перерисовки КОДОМ (ADR-0500: «стандарт проверяется кодом после ответа»).
Стандарт — текст ZADANIE-A8.md (md5 67b1d30f): каркас, группы по порядку, что в группе, связность. Прошла = ни одной жёсткой причины.
Жёсткие причины (лист в счёте П с пометкой «перерисовка не прошла стандарт», читателю — только исходник):
  Ф1 корень svg: viewBox «0 0 W H», width=W, height=H (допуск 0);  Ф2 первым — rect#fon; затем ровно 9 групп с id в порядке стандарта, других нет;
  Ф3 steny: только rect/polygon с заливкой (не none);  Ф4 okna: только g.okno с ровно двумя line;
  Ф5 dveri: только g.dver с line.proem + line.stvorka + path.duga и data-znak из 5 допустимых, ≥ 1 двери;
  Ф6 prohody: только line.proem;  Ф7 pomeshcheniya: только g.pomeshchenie с data-nomer/data-ploshchad/data-ot-ruki(da|net) и ≥ 1 text, ≥ 1 помещения;
  Ф8 somneniya: каждый элемент с data-chto;  Ф9 data-ploshchad не пусто → есть строка «Площадь … м²»; пусто → строки «Площадь» нет (формат из ZADANIE-A8; сверка цифр с листом — НЕ здесь, а отдельная проверка «портит»: площадь без OCR исходника);
  Ф10 связность (растр): стены+окна+контур балкона — преграды, проёмы дверей/проходов открыты; метка каждого помещения лежит в той же области
      (после закрытия щелей в 1 точку), что и все остальные метки; метка, оказавшаяся на преграде, — сдвиг до ближайшей свободной точки ≤ 15 точек, иначе причина.
Справочно (не причина): число элементов по группам, список площадей из схемы (для сверки с OCR листа — отдельный шаг).
Запуск: python -I proba_standart.py <svg> <W> <H> <out.json>   → печать «ПРОШЛА» / «НЕ ПРОШЛА: причины», rc 0/1. Импортом: proverit(svg_path, W, H) → dict."""
import json
import re
import sys
import xml.etree.ElementTree as ET

ORDER = ['steny', 'okna', 'dveri', 'prohody', 'balkony', 'pomeshcheniya', 'razmery', 'nadpisi', 'somneniya']
ZNAK = {'duga', 'zasechki', 'korobka', 'razryv', 'net'}
SNAP_R = 15      # техническое: метка помещения, попавшая на стену, сдвигается к ближайшей свободной точке не дальше SNAP_R


def tag(e):
    return e.tag.split('}')[-1] if isinstance(e.tag, str) else ''


def cls(e):
    return (e.get('class') or '').split()


def num(v, d=0.0):
    try:
        return float(str(v).replace(',', '.'))
    except (TypeError, ValueError):
        return d


def fill_ok(e, parent_fill):
    f = e.get('fill', parent_fill)
    return f is not None and f.strip().lower() != 'none'


def points(e):
    return [(num(a), num(b)) for a, b in re.findall(r'(-?[\d.]+)[ ,]+(-?[\d.]+)', e.get('points') or '')]


def raster(root, W, H):
    """преграды: стены (залитые rect/polygon), окна (толщина 3), контур балкона (толщина 3) → маска W×H (uint8, 255 = преграда)"""
    from PIL import Image, ImageDraw
    im = Image.new('L', (W, H), 0)
    d = ImageDraw.Draw(im)
    for g in root:
        gid = g.get('id')
        if gid == 'steny':
            for e in g:
                t = tag(e)
                if t == 'rect':
                    x, y, w, h = num(e.get('x')), num(e.get('y')), num(e.get('width')), num(e.get('height'))
                    d.rectangle([x, y, x + max(w, 1) - 0.01, y + max(h, 1) - 0.01], fill=255)
                elif t == 'polygon':
                    p = points(e)
                    if len(p) >= 3:
                        d.polygon(p, fill=255)
        elif gid == 'okna':
            for ln in g.iter('line'):
                d.line([num(ln.get('x1')), num(ln.get('y1')), num(ln.get('x2')), num(ln.get('y2'))], fill=255, width=3)
        elif gid == 'balkony':
            for e in g.iter():
                t = tag(e)
                if t == 'line':
                    d.line([num(e.get('x1')), num(e.get('y1')), num(e.get('x2')), num(e.get('y2'))], fill=255, width=3)
                elif t == 'rect':
                    x, y, w, h = num(e.get('x')), num(e.get('y')), num(e.get('width')), num(e.get('height'))
                    d.rectangle([x, y, x + w, y + h], outline=255, width=3)
                elif t in ('polygon', 'polyline'):
                    p = points(e)
                    if len(p) >= 2:
                        d.line(p + ([p[0]] if t == 'polygon' else []), fill=255, width=3)
    return im


def proverit(svg_path, W, H):
    why, info = [], {}
    try:
        root = ET.parse(svg_path).getroot()
    except ET.ParseError as e:
        return {'proshla': False, 'prichiny': ['Ф0 svg не разбирается как XML: %s' % e], 'info': {}}
    if tag(root) != 'svg':
        why.append('Ф1 корень не svg')
    vb = (root.get('viewBox') or '').replace(',', ' ').split()
    if [num(x, -1) for x in vb] != [0, 0, W, H]:
        why.append('Ф1 viewBox «%s» ≠ «0 0 %d %d»' % (root.get('viewBox'), W, H))
    if num(root.get('width'), -1) != W or num(root.get('height'), -1) != H:
        why.append('Ф1 width/height «%s×%s» ≠ %d×%d' % (root.get('width'), root.get('height'), W, H))
    kids = list(root)
    if not kids or tag(kids[0]) != 'rect' or kids[0].get('id') != 'fon':
        why.append('Ф2 первым элементом нет rect#fon')
    groups = [k for k in kids if not (tag(k) == 'rect' and k.get('id') == 'fon')]
    ids = [g.get('id') for g in groups]
    if ids != ORDER or any(tag(g) != 'g' for g in groups):
        why.append('Ф2 группы верхнего уровня: %s (нужно ровно %s по порядку, все — g)' % (ids, ORDER))
    G = {g.get('id'): g for g in groups if tag(g) == 'g' and g.get('id') in ORDER}
    info['элементов'] = {k: len(list(G[k])) for k in ORDER if k in G}

    g = G.get('steny')
    if g is not None:
        bad = [tag(e) for e in g if tag(e) not in ('rect', 'polygon') or not fill_ok(e, g.get('fill'))]
        if bad:
            why.append('Ф3 steny: не залитые rect/polygon: %s' % sorted(set(bad)))
    g = G.get('okna')
    if g is not None:
        for i, e in enumerate(g):
            if tag(e) != 'g' or 'okno' not in cls(e) or len([c for c in e if tag(c) == 'line']) != 2:
                why.append('Ф4 okna[%d]: не g.okno с двумя line' % i)
                break
    g = G.get('dveri')
    if g is not None:
        if not len(list(g)):
            why.append('Ф5 dveri: ни одной двери')
        for i, e in enumerate(g):
            cs = [(tag(c), tuple(cls(c))) for c in e]
            ok = (tag(e) == 'g' and 'dver' in cls(e) and e.get('data-znak') in ZNAK
                  and any(t == 'line' and 'proem' in c for t, c in cs) and any(t == 'line' and 'stvorka' in c for t, c in cs)
                  and any(t == 'path' and 'duga' in c for t, c in cs))
            if not ok:
                why.append('Ф5 dveri[%d]: нет g.dver с proem+stvorka+duga или data-znak не из %s (data-znak=%r)' % (i, sorted(ZNAK), e.get('data-znak')))
                break
    g = G.get('prohody')
    if g is not None:
        for i, e in enumerate(g):
            if tag(e) != 'line' or 'proem' not in cls(e):
                why.append('Ф6 prohody[%d]: не line.proem' % i)
                break
    rooms, plosh = [], []
    g = G.get('pomeshcheniya')
    if g is not None:
        if not len(list(g)):
            why.append('Ф7 pomeshcheniya: ни одного помещения')
        for i, e in enumerate(g):
            ts = [c for c in e if tag(c) == 'text']
            if (tag(e) != 'g' or 'pomeshchenie' not in cls(e) or e.get('data-nomer') is None or e.get('data-ploshchad') is None
                    or e.get('data-ot-ruki') not in ('da', 'net') or not ts):
                why.append('Ф7 pomeshcheniya[%d]: нет g.pomeshchenie с data-nomer/data-ploshchad/data-ot-ruki(da|net) и text' % i)
                continue
            txt = [''.join(c.itertext()).strip() for c in ts]
            pl = (e.get('data-ploshchad') or '').strip()
            line = next((t for t in txt if t.lower().startswith('площадь')), None)
            if pl:
                if not line:
                    why.append('Ф9 pomeshcheniya[%d]: data-ploshchad «%s», а строки «Площадь … м²» нет' % (i, pl))
                plosh.append(pl)
            elif line:
                why.append('Ф9 pomeshcheniya[%d]: data-ploshchad пусто, а строка «Площадь» есть: «%s»' % (i, line))
            rooms.append((num(ts[0].get('x')), num(ts[0].get('y')) - 5.0, e.get('data-nomer')))
    info['площади_схемы'] = plosh
    g = G.get('somneniya')
    if g is not None:
        for i, e in enumerate(g):
            if not e.get('data-chto'):
                why.append('Ф8 somneniya[%d]: нет data-chto' % i)
                break

    # Ф10 связность — только если каркас цел (иначе растр бессмыслен)
    if not why and len(rooms) >= 2:
        try:
            import cv2
            import numpy as np
            im = raster(root, W, H)
            bar = np.array(im)
            bar = cv2.dilate(bar, np.ones((3, 3), np.uint8))          # закрыть щели в 1 точку
            free = (bar == 0).astype(np.uint8)
            n, lab = cv2.connectedComponents(free, connectivity=4)
            comps, bad = {}, []
            for x, y, nomer in rooms:
                xi, yi = int(round(min(max(x, 0), W - 1))), int(round(min(max(y, 0), H - 1)))
                if not free[yi, xi]:
                    best = None
                    for r in range(1, SNAP_R + 1):
                        ys, xs = slice(max(yi - r, 0), min(yi + r + 1, H)), slice(max(xi - r, 0), min(xi + r + 1, W))
                        sub = free[ys, xs]
                        if sub.any():
                            yy, xx = np.argwhere(sub)[0]
                            best = (ys.start + yy, xs.start + xx)
                            break
                    if best is None:
                        bad.append('метка помещения %s на стене (ближайшая свободная точка дальше %d)' % (nomer, SNAP_R))
                        continue
                    yi, xi = best
                comps.setdefault(int(lab[yi, xi]), []).append(nomer)
            info['области_меток'] = {str(k): v for k, v in comps.items()}
            if bad:
                why.extend('Ф10 ' + b for b in bad)
            elif len(comps) > 1:
                why.append('Ф10 связность: помещения распались на %d областей без проёма между ними: %s' % (len(comps), sorted(comps.values(), key=len)))
        except Exception as e:  # noqa: BLE001
            why.append('Ф10 проверка связности не выполнилась: %s: %s' % (type(e).__name__, e))
    return {'proshla': not why, 'prichiny': why, 'info': info}


if __name__ == '__main__':
    r = proverit(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
    if len(sys.argv) > 4:
        json.dump(r, open(sys.argv[4], 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('ПРОШЛА' if r['proshla'] else 'НЕ ПРОШЛА: ' + ' | '.join(r['prichiny']))
    sys.exit(0 if r['proshla'] else 1)
