"""А3 «толщина стен как у нейросети» (T-20261130-kosye-steny-3d; план try-kosye-steny-3d-01 § 3.3–3.4, ответ советника 128; правило R-TRY-TOLSHCHINA-STEN).
Пары «хороший молчит / плохой ловит»: толщина берётся по порядку источников (пиксели → лист → агент → типовая «условная»); грань на t/2 от оси; площадь внутренней
грани = `area_flag.net_detail`; острый стык двух стен — без шипа; концы не сошлись — запасной способ, не отказ; ВЫКЛ — кадры как были.
Без сети и базы. Выключатели включаются здесь локально (`steny.json` не трогаем).
    ~/venvs/scout/bin/python -m pytest tools/scout/tests/test_trial_walls.py -q"""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import trial_bundle as TB  # noqa: E402
import trial_room as TR  # noqa: E402
import trial_walls as TW  # noqa: E402
from shapely.geometry import Polygon  # noqa: E402

RECT = [(0, 0), (500, 0), (500, 400), (0, 400)]
CUT_CORNER = [(0, 0), (600, 0), (600, 350), (450, 500), (0, 500)]          # гостиная 600×500 со срезанным под 45° углом
L_ROOM = [(0, 0), (600, 0), (600, 400), (250, 400), (250, 650), (0, 650)]


def cfg_on(inner_floor=False, **tc):
    c = dict(TR.rules())
    c['telo_sten'] = dict(c['telo_sten'], enabled=True)
    c['inner_floor'] = {'enabled': inner_floor}
    c['ortho_area_change_max'] = 0.001                  # косая стена — путь `true_frame` (как в тестах А1/А2)
    c.update(tc)
    return c


def axes_of(contour, t=40.0, ext=True, **kw):
    """Оси стен по рёбрам осевого контура (как на листе: стена на каждом ребре, концы в вершинах)."""
    return [dict({'a': list(contour[i]), 'b': list(contour[(i + 1) % len(contour)]), 'ext': ext, **({'t': t} if t else {})}, **kw)
            for i in range(len(contour))]


def room_of(contour):
    xs, ys = [p[0] for p in contour], [p[1] for p in contour]
    return {'id': 'r', 'name': 'Гостиная', 'kind': 'living', 'contour': [list(p) for p in contour],
            'bbox': {'x': min(xs), 'y': min(ys), 'w': max(xs) - min(xs), 'd': max(ys) - min(ys)}, 'areaM2': 0, 'flags': []}


def panel_of(contour, axes):
    return {'id': 'p0', 'title': '', 'rooms': [room_of(contour)], 'walls': [], 'openings': [], 'wallAxes': axes}


WC = TR.rules()['telo_sten']


# ───────────────────────── толщина: порядок источников ─────────────────────────

def test_thickness_source_order_pixel_lista_agent_typical():
    """Своя по пикселям (ok) → толщина листа → агент в пределах → типовая 0,40/0,15 с пометкой; `ok=false` берёт агента, вне пределов — типовую."""
    ax = [{'a': [0, 0], 'b': [300, 0], 'ext': True, 't': 40.0, 'tp': 22.0, 'ok': True},       # своя по пикселям
          {'a': [0, 0], 'b': [0, 300], 'ext': True, 't': 35.0, 'tp': 22.0, 'ok': False},      # пиксели негодны → агент
          {'a': [0, 300], 'b': [300, 300], 'ext': True, 't': 90.0},                           # агент вне 20–70 → типовая
          {'a': [100, 0], 'b': [100, 300], 'ext': False}]                                       # внутренняя без толщины → типовая
    got, _cond = TW.thickness_each(ax, WC)
    assert got[0] == (22.0, 'pixel') and got[1] == (35.0, 'agent')
    assert got[2] == (90.0, 'agent')                                                              # ❓107 (TG 7423): «странную» толщину не подменяем, берём как дала нейросеть
    none = TW.thickness_each([{'a': [0, 0], 'b': [300, 0], 'ext': True}], WC)[0][0]
    assert none[1] == 'typical' and none[0] in (40.0, 35.0)                                       # типовая — только когда толщины нет вовсе
    assert got[3][1] == 'typical' and got[3][0] in (15.0, 6.0)


def test_thickness_lista_fills_walls_without_own_pixels():
    """В квартире не должно быть ступенек: стена без своих пикселей берёт толщину ЛИСТА своего вида (медиана ok-стен), если их ≥ 3 и разброс мал."""
    ok = [{'a': [i * 100, 0], 'b': [i * 100 + 90, 0], 'ext': True, 't': 40.0, 'tp': 22.0, 'ok': True} for i in range(4)]
    bare = {'a': [0, 200], 'b': [300, 200], 'ext': True, 't': 40.0}
    got, _ = TW.thickness_each(ok + [bare], WC)
    assert got[-1] == (22.0, 'lista')


def test_facade_wall_thickness_beats_pixel_and_lista():
    """Z66: стена фасада (`fa` — переходник уже выровнял её с соседями по окнам) берёт `t` как есть, раньше пикселей и толщины листа;
    стена без `fa` — по-старому; `fa` без `t` ничего не ломает (падает в прежний порядок)."""
    ok = [{'a': [i * 100, 0], 'b': [i * 100 + 90, 0], 'ext': True, 't': 40.0, 'tp': 22.0, 'ok': True} for i in range(4)]
    fa = {'a': [0, 200], 'b': [300, 200], 'ext': True, 't': 34.0, 'tp': 22.0, 'ok': True, 'fa': True}
    plain = {'a': [0, 300], 'b': [300, 300], 'ext': True, 't': 34.0, 'tp': 22.0, 'ok': True}
    got, _ = TW.thickness_each(ok + [fa, plain], WC)
    assert got[-2] == (34.0, 'fasad') and got[-1] == (22.0, 'pixel')
    bare = {'a': [0, 400], 'b': [300, 400], 'ext': True, 'tp': 22.0, 'ok': True, 'fa': True}
    got, _ = TW.thickness_each(ok + [bare], WC)
    assert got[-1] == (22.0, 'pixel')


def test_typical_marks_room_conditional_and_own_does_not():
    """Нет своей толщины — «условная» (пометка), есть — нет."""
    a = TW.inner_contour(axes_of(RECT, t=0), RECT, WC)
    b = TW.inner_contour(axes_of(RECT, t=40), RECT, WC)
    assert a['cond'] is True and set(a['src']) == {'typical'}
    assert b['cond'] is False and b['src'] == {'agent': 4}


# ───────────────────────── грани: расстояние, площадь, острый стык ─────────────────────────

def test_inner_face_sits_half_thickness_from_axis():
    """«Плохой ловит»: толщина 40 даёт грань на 20 см от оси на каждой стороне; разная толщина — у каждой стены своя."""
    r = TW.inner_contour(axes_of(RECT, t=40), RECT, WC)
    assert r['mode'] == 'body' and Polygon(r['contour']).bounds == (20.0, 20.0, 480.0, 380.0)
    ax = axes_of(RECT, t=40)
    ax[0]['t'] = 30.0                                                                              # нижняя стена тоньше
    r2 = TW.inner_contour(ax, RECT, WC)
    assert Polygon(r2['contour']).bounds == (20.0, 15.0, 480.0, 380.0)


def _plan_of(contour, axes):
    """plan.v1 в см: те же стены и комната — для сверки с `area_flag.net_detail`."""
    return {'version': 1, 'units': 'cm', 'levels': [{'id': 'L', 'rooms': [{'id': 'r', 'polygon': [list(p) for p in contour]}],
            'walls': [{'from': w['a'], 'to': w['b'], 'kind': 'exterior' if w['ext'] else 'interior', **({'thickness': w['t']} if w.get('t') else {})}
                      for w in axes]}]}


def test_inner_area_equals_area_flag_net_detail():
    """Площадь внутренней грани = «чистая площадь» флажка (`area_flag.net_detail`): прямая и косая комната, разница ≤ 0,01 м²."""
    af = TW._mod('area_flag', 'area_flag.py')
    for contour in (RECT, CUT_CORNER):
        ax = axes_of(contour, t=40)
        r = TW.inner_contour(ax, contour, WC)
        assert abs(r['inner_m2'] - af.net_detail(_plan_of(contour, ax))['r']['area']) <= 0.01, contour


def test_sharp_joint_has_no_spike():
    """Шип на острых углах (совет 128 п. 4): две стены под 20° — ни одна вершина тела не дальше 2·t от точки стыка (острее ~30° угол срезается фаской)."""
    t = 40.0
    ang = math.radians(20)
    ax = [{'a': [0, 0], 'b': [400, 0], 'ext': True, 't': t}, {'a': [0, 0], 'b': [400 * math.cos(ang), 400 * math.sin(ang)], 'ext': True, 't': t}]
    wb = TW.WallBody(ax, WC)
    far = max(math.hypot(x, y) for geom in getattr(wb.body, 'geoms', [wb.body]) for x, y in geom.exterior.coords if math.hypot(x, y) < 100)
    assert far <= 2 * t
    # тупой стык (90°) — внешний угол залит полностью, без выемки: стыки стен под 90° — квадрат t/2 × t/2 снаружи
    sq = TW.WallBody(axes_of([(0, 0), (300, 0), (300, 300), (0, 300)], t=40), WC)
    assert abs(sq.body.area - (340 * 340 - 260 * 260)) < 1.0


def test_l_room_reflex_corner_is_filled_with_wall():
    """Вогнутая вершина Г-комнаты: стена выступает в комнату углом t/2 × t/2 — внутренний контур её не заливает (вершина на 20 см от оси по обеим осям)."""
    r = TW.inner_contour(axes_of(L_ROOM, t=40), L_ROOM, WC)
    pts = {tuple(p) for p in r['contour']}
    assert (230.0, 380.0) in pts                                            # угол стены (230, 380) залит: полосы без заливки оставили бы здесь выемку
    assert (250.0, 380.0) not in pts                                        # и нулевого шипа (230,380)–(250,380) вдоль стены в контуре нет (правило пола: обрезок уже 2 см выброшен)


def test_loose_ends_fall_back_to_strips_not_refusal():
    """Концы не сошлись: запасной способ (полосы на рёбрах, как `area_flag._net`) со строкой, комната строится."""
    ax = axes_of(RECT, t=40)
    ax[1]['a'] = [500, 130]                                                                         # конец правой стены не доходит до нижней на 130 см
    ax[1]['b'] = [500, 400]
    r = TW.inner_contour(ax, RECT, WC)
    assert r is not None and r['mode'] == 'strips' and r['note'] and 'не сходятся' in r['note']
    af = TW._mod('area_flag', 'area_flag.py')
    assert abs(r['inner_m2'] - af.net_detail(_plan_of(RECT, ax))['r']['area']) <= 0.01


def test_no_axes_or_junk_leaves_room_as_it_was():
    assert TW.inner_contour([], RECT, WC) is None
    assert TW.inner_contour([{'a': [900, 900], 'b': [1000, 900], 'ext': True, 't': 40.0}], RECT, WC) is None


# ───────────────────────── кадр комнаты: выключатели ─────────────────────────

def test_switch_off_frame_is_exactly_the_old_one():
    """−контроль, «хороший молчит»: выключатель ВЫКЛ (ставит сам тест, не читает репо) — `room_frame` = `ortho_frame` без поля `wall`, в том числе у косой комнаты с осями стен."""
    off = dict(TR.rules(), ortho_area_change_max=0.001)
    off['telo_sten'] = dict(off['telo_sten'], enabled=False)
    off['inner_floor'] = dict(off['inner_floor'], enabled=False)
    for contour in (RECT, CUT_CORNER):
        pn = panel_of(contour, axes_of(contour))
        a, b = TR.room_frame(pn, pn['rooms'][0], off), TR.ortho_frame(contour, off)
        assert 'wall' not in a and a['contour'] == b['contour'] and a['poly'].equals(b['poly']) and a['control'] == b['control']


def test_repo_switches_telo_sten_on_inner_floor_off():
    """Состояние в репо (с 01.12, ответ советника 136): `telo_sten` ВКЛ, `inner_floor` ВЫКЛ — косая комната строится по внутренним граням, прямая остаётся по осям."""
    r = TR.rules()
    assert r['telo_sten']['enabled'] is True and r['inner_floor']['enabled'] is False
    cfg = dict(r, ortho_area_change_max=0.001)
    skew, straight = panel_of(CUT_CORNER, axes_of(CUT_CORNER)), panel_of(RECT, axes_of(RECT))
    assert 'wall' in TR.room_frame(skew, skew['rooms'][0], cfg)
    assert 'wall' not in TR.room_frame(straight, straight['rooms'][0], cfg)


def test_skew_room_gets_inner_core_straight_room_does_not_until_inner_floor():
    """ВКЛ: косая комната — ядро по внутренним граням, внутри внутреннего контура; прямая — как была, пока не включён `inner_floor` (ответ 128 п. 2)."""
    cfg = cfg_on()
    pn = panel_of(CUT_CORNER, axes_of(CUT_CORNER))
    fr = TR.room_frame(pn, pn['rooms'][0], cfg)
    assert fr.get('true') and fr['wall']['mode'] == 'body'
    inner = Polygon([fr['T'](p) for p in TW.inner_contour(pn['wallAxes'], CUT_CORNER, WC)['contour']])
    assert inner.buffer(0.5).contains(fr['poly'])
    assert TR.ortho_frame(CUT_CORNER, cfg)['poly'].area > fr['poly'].area                          # ядро по осям было больше
    pr = panel_of(RECT, axes_of(RECT))
    assert 'wall' not in TR.room_frame(pr, pr['rooms'][0], cfg)
    fr2 = TR.room_frame(pr, pr['rooms'][0], cfg_on(inner_floor=True))
    assert fr2['wall']['inner_m2'] < fr2['wall']['axis_m2'] and abs(fr2['poly'].area - 460 * 360) < 1.0


def test_room_that_loses_its_core_inside_the_walls_stays_on_axes():
    """Узкая комната: по осям ядро есть, по внутренним граням (стены 50 см) — меньше `core_min_side_cm` → кадр по осям, не отказ `no_core` (прихожая Воронежа)."""
    narrow = [(0, 0), (240, 0), (240, 400), (0, 400)]
    cfg = cfg_on(inner_floor=True)
    pn = panel_of(narrow, axes_of(narrow, t=50))
    fr = TR.room_frame(pn, pn['rooms'][0], cfg)
    assert 'wall' not in fr and fr['poly'].bounds == TR.ortho_frame(narrow, cfg)['poly'].bounds
    wide = [(0, 0), (500, 0), (500, 400), (0, 400)]
    pw = panel_of(wide, axes_of(wide, t=50))
    assert 'wall' in TR.room_frame(pw, pw['rooms'][0], cfg)


def test_inner_contour_that_falls_apart_keeps_axis_frame(monkeypatch):
    """Внутренний контур после ортогонализации рассыпался (`MultiPolygon` без `.exterior`, мерка sb100, один лист запаса) — комната по осям, не падение."""
    cfg = cfg_on(inner_floor=True)
    pr = panel_of(RECT, axes_of(RECT))
    real = TR.ortho_frame
    calls = []

    def broken(contour, c=None):
        calls.append(1)
        if len(calls) > 1:
            raise AttributeError("'MultiPolygon' object has no attribute 'exterior'")
        return real(contour, c)
    monkeypatch.setattr(TR, 'ortho_frame', broken)
    fr = TR.room_frame(pr, pr['rooms'][0], cfg)
    assert 'wall' not in fr and fr['contour'] == real(RECT, cfg)['contour']


def test_result_without_wall_axes_stays_as_was():
    """Старый результат (до А3) без `wallAxes` — кадр как был, не отказ."""
    pn = panel_of(CUT_CORNER, axes_of(CUT_CORNER))
    del pn['wallAxes']
    assert 'wall' not in TR.room_frame(pn, pn['rooms'][0], cfg_on())


def test_with_poly_gives_wall_thickness_per_edge_and_old_core_falls_back():
    """В коробку: `poly` по внутренним граням и `poly_wall_cm` у каждого ребра (откосы 3D); готовая коробка со старым (осевым) ядром — прежний осевой `poly`."""
    cfg = cfg_on()
    pn = panel_of(CUT_CORNER, axes_of(CUT_CORNER, t=40))
    fr = TR.room_frame(pn, pn['rooms'][0], cfg)
    x0, y0, x1, y1 = fr['poly'].bounds
    geo = {'w': x1 - x0, 'd': y1 - y0, 'openings': []}
    TB.with_poly(pn, pn['rooms'][0], geo, cfg, [])
    assert len(geo['poly']) == 5 and geo['poly_wall_cm'] == [40.0] * 5 and geo['wall_mode'] == 'body' and geo['wall_cond'] is False
    ring = Polygon(geo['poly'])
    assert abs(ring.area / 1e4 - TW.inner_contour(pn['wallAxes'], CUT_CORNER, WC)['inner_m2']) < 0.01
    old = TR.ortho_frame(CUT_CORNER, cfg)
    ox0, oy0, ox1, oy1 = old['poly'].bounds
    geo2 = {'w': ox1 - ox0, 'd': oy1 - oy0, 'openings': []}
    TB.with_poly(pn, pn['rooms'][0], geo2, cfg, [])
    assert 'poly' in geo2 and 'poly_wall_cm' not in geo2                                            # ядро осевое → осевой контур А2


def test_edge_thickness_zero_when_no_wall_near():
    ring = [(0, 0), (500, 0), (500, 400), (0, 400)]
    assert TW.edge_thickness(ring, [((0, -20), (500, -20), 40.0)]) == [40.0, 0.0, 0.0, 0.0]


# ───────────────────────── ориентация внутреннего кадра (ответ 137 п. 2, R-TRY-TELO-ORIENT) ─────────────────────────

def _rotated(contour, deg, at=(1000.0, 1000.0)):
    a = math.radians(deg)
    return [(round(at[0] + x * math.cos(a) - y * math.sin(a), 1), round(at[1] + x * math.sin(a) + y * math.cos(a), 1)) for x, y in contour]


def _long_side_dir(fr):
    """Направление длинной стороны ядра в координатах листа (градусы 0…180): куда «смотрит» ширина комнаты."""
    x0, y0, x1, y1 = fr['poly'].bounds
    w = x1 - x0 >= y1 - y0
    a = math.radians(fr['control']['angle_deg'])
    v = (math.cos(a), math.sin(a)) if w else (-math.sin(a), math.cos(a))
    return math.degrees(math.atan2(v[1], v[0])) % 180.0


def test_inner_frame_keeps_axis_orientation_square_and_elongated_thick_walls():
    """Тест ответа 137: вытянутая и почти квадратная косые комнаты (стены 40–50 см, повёрнуты на 86,5° как гостиная Воронежа — сетка углов 5° этот угол
    пропускает) — длинная сторона ядра по внутренним граням вдоль той же стены, что по осям; размеры меньше на толщину, без поворота на четверть."""
    for base, t in (([(0, 0), (580, 0), (580, 370), (120, 370), (0, 250)], 50), ([(0, 0), (480, 0), (480, 450), (100, 450), (0, 350)], 40)):
        contour = _rotated(base, 86.5)
        pn = panel_of(contour, axes_of(contour, t=t))
        cfg = cfg_on()
        ax = TR.ortho_frame(contour, cfg)
        fr = TR.room_frame(pn, pn['rooms'][0], cfg)
        assert ax.get('true') and fr.get('true') and fr['wall']['mode'] == 'body'
        d = abs(_long_side_dir(ax) - _long_side_dir(fr)) % 180.0
        assert min(d, 180.0 - d) <= TR.ORIENT_TOL_DEG, (base, _long_side_dir(ax), _long_side_dir(fr))
        ax0, ay0, ax1, ay1 = ax['poly'].bounds
        x0, y0, x1, y1 = fr['poly'].bounds
        assert x1 - x0 <= ax1 - ax0 and y1 - y0 <= ay1 - ay0 and fr['poly'].area < ax['poly'].area     # не больше осевого ни по одной стороне
        assert 'повёрнут' not in (fr['wall']['note'] or '')


def test_keep_orientation_turns_quarter_back_and_logs_real_new_angle():
    """«Хороший молчит / плохой ловит»: ядро найдено на четверть оборота от осевого (угол тот же с точностью до 90°) — разворачивается обратно, точки листа
    переводятся в тот же прямоугольник (проём остаётся на своей стене); угол действительно другой (9°) — кадр как нашёлся + строка-причина; тот же угол — без изменений."""
    from shapely.geometry import Polygon as P
    from shapely.geometry.polygon import orient

    def frame(ang, w, d):
        a = math.radians(ang)

        def T(pt):
            x, y = pt
            return (x * math.cos(-a) - y * math.sin(-a), x * math.sin(-a) + y * math.cos(-a))
        T.shift_max_cm = 30.0
        return {'poly': orient(P([(0, 0), (w, 0), (w, d), (0, d)]), 1.0), 'contour': [[0, 0], [w, 0], [w, d], [0, d]], 'T': T,
                'control': {'angle_deg': ang}, 'true': True, 'raw': [(0, 0), (w, 0), (w, d), (0, d)]}
    ax = frame(88.0, 580, 370)                                           # углы `true_frame` — 0…90: 88° и 1° — почти та же прямая, но на четверть
    turned = frame(1.0, 345, 550)
    out, why = TR.keep_orientation(ax, turned)
    assert why is None and out['contour'][2] == [550, 345] and out['T'].shift_max_cm == 30.0
    x0, y0, x1, y1 = out['poly'].bounds
    assert (round(x1 - x0), round(y1 - y0)) == (550, 345) and out['control']['angle_deg'] == 91.0

    def heading(T, p, q):
        a, b = T(p), T(q)
        return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
    p, q = (1000.0, 300.0), (1000.0, 900.0)                              # отрезок листа: в развёрнутом кадре идёт туда же, что в осевом (±3°)
    assert abs(heading(out['T'], p, q) - heading(ax['T'], p, q)) < 3.5
    inside = [(x, y) for x, y in (out['T']((sx, sy)) for sx, sy in [(1000 + 20 * i, 300 + 20 * j) for i in range(30) for j in range(30)])
              if 0 < x < 550 and 0 < y < 345]
    old_in = [1 for x, y in (turned['T']((sx, sy)) for sx, sy in [(1000 + 20 * i, 300 + 20 * j) for i in range(30) for j in range(30)])
              if 0 < x < 345 and 0 < y < 550]
    assert len(inside) == len(old_in)                                    # те же точки листа внутри ядра — тот же прямоугольник
    same, why = TR.keep_orientation(ax, frame(88.0, 550, 345))
    assert why is None and same is not None and same['contour'][2] == [550, 345]
    other, why = TR.keep_orientation(ax, frame(10.0, 345, 530))           # 88 → 10: на 12° от четверти — угол действительно другой
    assert other['contour'][2] == [345, 530] and 'угол другой' in why


def test_room_marked_osi_net_stays_on_axes():
    """Перевыпуск с доклеенными осями: комната с пометкой `OSI_NET` (контур не сошёлся / в косой стоит мебель) — кадр по осям, как без осей."""
    pn = panel_of(CUT_CORNER, axes_of(CUT_CORNER))
    pn['rooms'][0][TR.OSI_NET] = 'контур не сошёлся'
    cfg = cfg_on()
    fr = TR.room_frame(pn, pn['rooms'][0], cfg)
    assert 'wall' not in fr and fr['contour'] == TR.ortho_frame(CUT_CORNER, cfg)['contour']


# ───────────────────────── переходник: оси стен в результате ─────────────────────────

def test_plan_to_result_writes_wall_axes():
    """`plan_to_result.convert_level` кладёт в панель оси стен: агент `t`, пиксели `tp`/`ok` (м → см); нет полей — нет ключей."""
    p2r = TW._mod('plan_to_result', 'etazhi', 'plan_to_result.py')
    lv = {'id': 'L', 'walls': [{'id': 'w1', 'from': [0, 0], 'to': [5, 0], 'kind': 'exterior', 'thickness': 0.4, 'thickness_px': 0.22, 'thickness_px_ok': True},
                               {'id': 'w2', 'from': [0, 0], 'to': [0, 4], 'kind': 'interior'}], 'rooms': [], 'openings': []}
    ax = p2r.convert_level(lv, 100.0, 0, [])['wallAxes']
    assert ax[0] == {'a': [0.0, 0.0], 'b': [500.0, 0.0], 'ext': True, 't': 40.0, 'tp': 22.0, 'ok': True}
    assert ax[1] == {'a': [0.0, 0.0], 'b': [0.0, 400.0], 'ext': False}


# ───────────────────────── пол без клиньев (А3-до-включения а) ─────────────────────────

WEDGE = [(0, 0), (600, 0), (600, 300), (0, 300), (0, 60), (-300, 40), (0, 20)]        # узкий (≈4°) клин-крыло слева от основной комнаты


def test_clean_floor_drops_sliver_and_tiny_piece():
    """«Плохой ловит»: шип шириной 1 см и осколок 5×5 см (25 см²) выбрасываются, основная часть цела; без правила `floor_defects` их находит."""
    body = Polygon([(0, 0), (400, 0), (400, 300), (0, 300)])
    spiky = body.union(Polygon([(400, 100), (480, 100), (480, 101), (400, 101)])).union(Polygon([(600, 0), (605, 0), (605, 5), (600, 5)]))
    assert TW.floor_defects([list(p) for p in spiky.geoms[0].exterior.coords][:-1], [(0, 0), (400, 0), (400, 300), (0, 300)], WC)['thin'] >= 1
    clean = TW.clean_floor(spiky, WC)
    assert clean is not None and abs(clean.area - body.area) < 1.0 and clean.bounds == body.bounds


def test_floor_defects_zero_on_skew_rooms_with_walls():
    """Косая и угловая комнаты с телом стен: внутренний пол целиком внутри осевого контура, обрезков уже 2 см и мельче 100 см² нет."""
    for contour in (CUT_CORNER, L_ROOM, WEDGE):
        r = TW.inner_contour(axes_of(contour, t=40), contour, WC)
        if r is None:                                                    # клин съеден стенами — комната остаётся на осях, пола нет → дефектов нет
            continue
        assert TW.floor_defects(r['contour'], contour, WC) == {'outside': 0, 'thin': 0, 'small': 0}
