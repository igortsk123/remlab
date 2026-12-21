"""СТОРОЖ МЕСТА МЕБЕЛИ В ТУРЕ /try (Z107, владелец TG 3990/3991/3996/3998: «диван через стену на кровати спальни, тумбочка на диване, стулья вокруг стола
поехавшие»). Только ПРОВЕРКА и счёт — предметы не двигает и не убирает (сдвиг кодом — отдельное решение владельца, ❓52, до ответа не пишется).

Причина, по которой сторож нужен: расстановка нейросети рисуется «ровно где сказано» (`korobki.predmet` → `opus_mebel_tur.sdelat` → `plan.furniture`),
а правила «внутри комнаты» и «не наезжать» живут только в ручном перетаскивании страницы (`rsMove`, `RS_OVER`). Готовую расстановку не проверял никто,
кроме кроватей (`prizhat_krovati`), дверей (`opus_dveri`) и стульев (`opus_stulya`).

Что проверяется (правила `rules/opus-mebel-tur.json` → `storozh_mesta`, выключатель `enabled`):
  • «вышел» (`vyhod`) — пятно предмета на полу (прямоугольник ответа: центр, ширина, глубина, поворот — тот же, что у `opus_dveri._rect`) вылезает за контур
    СВОЕЙ комнаты (той, чей контур содержит центр; иначе ближайшей) больше `vyhod_cm2` см² И больше `vyhod_dolya` своей площади — через стену в соседнюю комнату или на улицу;
  • «наезд» (`nalozhenie`) — пятна двух предметов пересекаются больше `nalozhenie_cm2` см² (2 дм², как `RS_OVER` страницы) — ВО ВСЕЙ квартире (диван из гостиной
    через стену на кровати спальни — наезд двух предметов из РАЗНЫХ комнат). Не считаются: ковёр и прочее плоское (подложка, `ne_proveryat`), пары из `para_ok`
    (стул, задвинутый под стол, — по правилу стульев `opus_stulya`, пятно стула частично под столом по замыслу), настенное (`nastennoe`: зеркало, картина, полка).
Чистая функция: без сети и файлов. Проверяется `tools/scout/tests/test_opus_storozh_mebeli.py`; на настоящем туре — `python3 opus_storozh_mebeli.py <demo-data.json>`."""
from __future__ import annotations

import json
import os
import sys

from shapely.geometry import Point, Polygon

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opus_dveri as OD  # noqa: E402

RULES = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'rules', 'opus-mebel-tur.json')


def pravila() -> dict:
    with open(RULES, encoding='utf-8') as f:
        return json.load(f).get('storozh_mesta') or {}


def _tip(p: dict) -> str:
    """Вид предмета без номера роли («тумба прикроватная 2» → «тумба прикроватная»)."""
    s = str(p.get('type') or p.get('role') or '').strip().lower()
    while s and (s[-1].isdigit() or s[-1] == ' '):
        s = s[:-1]
    return s


def _plosk(p: dict, cfg: dict) -> bool:
    t = _tip(p)
    return bool(p.get('flat')) or t in (cfg.get('ne_proveryat') or []) or t in (cfg.get('nastennoe') or [])


def _komnata(pt: Point, komnaty: list):
    """Комната центра: из содержащих — наименьшая; иначе ближайшая (как `korobki.komnata_mesta`)."""
    vnutri = [(P.area, k, P) for k, P in komnaty if P.contains(pt)]
    if vnutri:
        a = min(vnutri, key=lambda z: z[0])
        return a[1], a[2]
    k, P = min(komnaty, key=lambda z: z[1].distance(pt))
    return k, P


def proverit(predmety: list, komnaty: list, cfg: dict | None = None) -> list:
    """predmety — [{'type'|'role', 'c':[x,y], 'w', 'd', 'rot', 'flat'?}] в сантиметрах ОДНОЙ системы с контурами; komnaty — [(ключ, Polygon)].
    → [{'chto': 'vyhod'|'nalozhenie', 'a': вид, 'b': вид|None, 'komnata': ключ, 'cm2': площадь, 'n': номер, 'm': номер|None}]; пусто — нарушений нет."""
    cfg = cfg or pravila()
    if not cfg.get('enabled', 1) or not predmety or not komnaty:
        return []
    out: list = []
    pyatna = []
    for n, p in enumerate(predmety):
        try:
            r = OD._rect((float(p['c'][0]), float(p['c'][1])), float(p['w']), float(p['d']), float(p.get('rot') or 0.0))
        except (KeyError, TypeError, ValueError, IndexError):
            pyatna.append(None)
            continue
        pyatna.append(r)
        if _plosk(p, cfg) or not r.is_valid or r.area <= 0:
            continue
        k, P = _komnata(Point(float(p['c'][0]), float(p['c'][1])), komnaty)
        vne = r.difference(P.buffer(float(cfg.get("dopusk_steny_cm") or 0))).area
        if vne > float(cfg['vyhod_cm2']) and vne > float(cfg['vyhod_dolya']) * r.area:
            out.append({'chto': 'vyhod', 'a': _tip(p), 'b': None, 'komnata': k, 'cm2': round(vne), 'n': n, 'm': None})
    para_ok = {tuple(sorted(z)) for z in (cfg.get('para_ok') or [])}
    for n in range(len(predmety)):
        if pyatna[n] is None or _plosk(predmety[n], cfg):
            continue
        for m in range(n + 1, len(predmety)):
            if pyatna[m] is None or _plosk(predmety[m], cfg):
                continue
            if tuple(sorted((_tip(predmety[n]), _tip(predmety[m])))) in para_ok:
                continue
            s = pyatna[n].intersection(pyatna[m]).area
            if s > float(cfg['nalozhenie_cm2']):
                k, _ = _komnata(Point(float(predmety[n]['c'][0]), float(predmety[n]['c'][1])), komnaty)
                out.append({'chto': 'nalozhenie', 'a': _tip(predmety[n]), 'b': _tip(predmety[m]), 'komnata': k, 'cm2': round(s), 'n': n, 'm': m})
    return out


def _plohoe(r, tip: str, P: Polygon, drugie: list, cfg: dict):
    """Нарушает ли пятно `r` вида `tip` в комнате `P` относительно `drugie` [(вид, пятно)]: 'vyhod' | 'nalozhenie' | None (те же пороги, что у `proverit`)."""
    vne = r.difference(P.buffer(float(cfg.get("dopusk_steny_cm") or 0))).area
    if vne > float(cfg['vyhod_cm2']) and vne > float(cfg['vyhod_dolya']) * r.area:
        return 'vyhod'
    para_ok = {tuple(sorted(z)) for z in (cfg.get('para_ok') or [])}
    for t2, r2 in drugie:
        if tuple(sorted((tip, t2))) in para_ok:
            continue
        if r.intersection(r2).area > float(cfg['nalozhenie_cm2']):
            return 'nalozhenie'
    return None


def _smeshcheniya(cfg: dict) -> list:
    shag, mx = float(cfg['shag_cm']), float(cfg['sdvig_max_cm'])
    n = int(mx // shag)
    pts = [(i * shag, j * shag) for i in range(-n, n + 1) for j in range(-n, n + 1) if (i or j) and (i * i + j * j) * shag * shag <= mx * mx + 1e-9]
    return sorted(pts, key=lambda p: (p[0] * p[0] + p[1] * p[1], abs(p[0]) + abs(p[1]), p))


def sdvinut(here: list, P: Polygon, pyatna_etazha: list, zona, cfg: dict | None = None, ploskie=()) -> tuple:
    """МИНИМАЛЬНЫЙ СДВИГ КОДОМ (владелец TG 4081, ❓52 «да»; как `rsMove` страницы): предмет комнаты `P`, чьё пятно вышло за контур или легло на другой предмет
    (этой комнаты или уже расставленных комнат этажа — `pyatna_etazha`), переносится на наименьшее смещение (сетка `shag_cm`, не дальше `sdvig_max_cm`, без поворота
    и без смены размера), при котором нарушения нет и зона двери `zona` занята не больше, чем была. Нет такого места — предмет остаётся где был (в `ne_sdvinuto_spisok`).
    Ничего не удаляется. `here` — предметы `korobki.predmet` (c, w, d, rot) в сантиметрах листа. Меняет `pyatna_etazha` (дописывает итоговые пятна комнаты).
    → (новый список предметов, {'sdvinuto', 'ne_sdvinuto', 'sdvinuto_spisok', 'ne_sdvinuto_spisok', 'zhurnal'})."""
    cfg = cfg or pravila()
    sc = {'sdvinuto': 0, 'ne_sdvinuto': 0, 'sdvinuto_spisok': [], 'ne_sdvinuto_spisok': [], 'zhurnal': []}
    if not cfg.get('enabled', 1) or not here:
        return here, sc
    ploskie = set(ploskie or ())
    out = [dict(it) for it in here]
    rects: list = []
    for it in out:
        try:
            r = OD._rect((float(it['c'][0]), float(it['c'][1])), float(it['w']), float(it['d']), float(it.get('rot') or 0.0))
        except (KeyError, TypeError, ValueError, IndexError):
            r = None
        rects.append(r)
    flat = [(it.get('type') in ploskie) or _plosk(it, cfg) for it in out]
    smesh = _smeshcheniya(cfg) if cfg.get('sdvig', 1) else []
    for n in sorted(range(len(out)), key=lambda i: (rects[i].area if rects[i] is not None else 0.0, i)):      # меньший предмет уступает первым: тумбочка съезжает с дивана, а не диван
        it = out[n]
        if rects[n] is None or flat[n] or not rects[n].is_valid or rects[n].area <= 0:
            continue
        tip = _tip(it)

        def drugie(skip=n):
            return [(_tip(out[m]), rects[m]) for m in range(len(out)) if m != skip and rects[m] is not None and not flat[m]] + list(pyatna_etazha)
        dr = drugie()
        chto = _plohoe(rects[n], tip, P, dr, cfg)
        if not chto:
            continue
        z0 = rects[n].intersection(zona).area if zona is not None else 0.0
        c, w, d, rot = it['c'], float(it['w']), float(it['d']), float(it.get('rot') or 0.0)
        nov = None
        for dx, dy in smesh:
            c2 = (float(c[0]) + dx, float(c[1]) + dy)
            r2 = OD._rect(c2, w, d, rot)
            if _plohoe(r2, tip, P, dr, cfg) is None and (zona is None or r2.intersection(zona).area <= z0 + 1.0):
                nov = (c2, r2, (dx * dx + dy * dy) ** 0.5)
                break
        if nov:
            it['c'] = [round(nov[0][0], 1), round(nov[0][1], 1)]
            rects[n] = nov[1]
            sc['sdvinuto'] += 1
            sc['sdvinuto_spisok'].append({'type': tip, 'chto': chto, 'cm': round(nov[2], 1)})
            sc['zhurnal'].append(f'«{tip}»: {"вышел за стену" if chto == "vyhod" else "наехал на другой предмет"} — сдвинут на {nov[2]:.0f} см')
        else:
            sc['ne_sdvinuto'] += 1
            sc['ne_sdvinuto_spisok'].append({'type': tip, 'chto': chto})
            sc['zhurnal'].append(f'«{tip}»: {"вышел за стену" if chto == "vyhod" else "наехал на другой предмет"} — места для сдвига нет, остался где был')
    pyatna_etazha.extend((_tip(out[m]), rects[m]) for m in range(len(out)) if rects[m] is not None and not flat[m])
    return out, sc


def iz_plana(furniture: list, rooms: list) -> tuple:
    """Данные этажа плана (то, что видит страница на 2D): furniture — [{'type','c','w','d','rot','flat'?}] в см листа; rooms — [{'id', 'contour': [[x,y]…]}] в см листа."""
    kom = []
    for r in rooms or []:
        try:
            P = Polygon(r['contour']).buffer(0)
        except (KeyError, TypeError, ValueError):
            continue
        if P.geom_type == 'MultiPolygon':
            P = max(P.geoms, key=lambda g: g.area)
        if not P.is_empty:
            kom.append((str(r.get('id')), P))
    return list(furniture or []), kom


def svodka(narusheniya: list) -> dict:
    """{'vyhod': N, 'nalozhenie': M, 'vsego': N+M} — для счётчиков сборки и отчёта."""
    v = sum(1 for z in narusheniya if z['chto'] == 'vyhod')
    nl = sum(1 for z in narusheniya if z['chto'] == 'nalozhenie')
    return {'vyhod': v, 'nalozhenie': nl, 'vsego': v + nl}


def main(argv: list) -> int:
    """`python3 opus_storozh_mebeli.py <demo-data.json>` — нарушения на готовом туре: этажи `trial.panels[]` (`furniture` + контуры комнат `rooms[].contour`). Код 0 — нет, 1 — есть."""
    if len(argv) < 2:
        print('использование: opus_storozh_mebeli.py <demo-data.json>')
        return 2
    with open(argv[1], encoding='utf-8') as f:
        data = json.load(f)
    plan = data.get('plan') or {}
    paneli = (data.get('trial') or {}).get('panels') or plan.get('levels') or []
    vsego = 0
    for p in paneli:
        pred, kom = iz_plana(p.get('furniture') or [], p.get('rooms') or [])
        bad = proverit(pred, kom)
        s = svodka(bad)
        vsego += s['vsego']
        print(f"этаж {p.get('id')}: предметов {len(pred)}, комнат {len(kom)}: вышел {s['vyhod']}, наезд {s['nalozhenie']}")
        for z in bad:
            print(f"  {z['chto']}: {z['a']}" + (f" × {z['b']}" if z['b'] else '') + f" · комната {z['komnata']} · {z['cm2']} см²")
    print(f'ИТОГО нарушений: {vsego}')
    return 1 if vsego else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
