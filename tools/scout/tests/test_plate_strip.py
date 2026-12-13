#!/usr/bin/env python3
"""Срез плиты-подложки у черновиков TRELLIS (T-20261121-170/2): синтетика из trimesh, сети и чужих моделей нет.
Запуск: python3 tools/scout/tests/test_plate_strip.py   (нужны numpy, scipy, trimesh, Pillow)"""
import os
import re
import sys

import numpy as np
import trimesh

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import plate_strip as PS  # noqa: E402

R = PS.load_rules()
FAIL = 0


def ok(cond, name):
    global FAIL
    print(("  ✓ " if cond else "  ✗ ") + name)
    FAIL += 0 if cond else 1


def _box(sx, sy, sz, cx, cy, cz):
    m = trimesh.creation.box(extents=(sx, sy, sz))
    m.apply_translation((cx, cy, cz))
    return m


def _product():
    """Стол на 4 ножках и тонкая столешница-лист (отдельный кусок, высоко): всё это — товар, срезать нельзя."""
    parts = [_box(0.6, 0.01, 0.4, 0, 0.3, 0)]                                  # столешница: плоская, но не на дне и меньше плиты
    for sx in (-0.25, 0.25):
        for sz in (-0.15, 0.15):
            parts.append(_box(0.04, 0.3, 0.04, sx, 0.15, sz))
    return trimesh.util.concatenate(parts)


def _plates(n_crumbs=40, seed=3):
    """3 листа 1×0,002×1 на дне (y от −0,004 до 0) и мелкие плоские обломки на том же уровне."""
    rng = np.random.default_rng(seed)
    parts = [_box(1.0, 0.002, 1.0, 0, -0.001, 0), _box(0.95, 0.001, 0.9, 0, -0.002, 0), _box(1.0, 0.001, 1.0, 0, -0.003, 0)]
    for _ in range(n_crumbs):
        x, z = rng.uniform(-0.48, 0.48, 2)
        parts.append(_box(0.03, 0.001, 0.03, x, -0.0015, z))
    return trimesh.util.concatenate(parts)


def _with_plate():
    return trimesh.util.concatenate([_product(), _plates()])


def _plita_i_tovar(tovar_sh=1.0, tovar_gl=0.5, plita=2.0):
    """Тонкая плита и ящик, утопленный в неё дном, — одна сетка (у Hunyuan плита слита с товаром, отдельным куском не отрезать)."""
    a = trimesh.creation.box((plita, 0.03, plita)).subdivide().subdivide().subdivide()
    a.apply_translation((0, 0.015, 0))
    b = trimesh.creation.box((tovar_sh, 0.4, tovar_gl)).subdivide().subdivide()
    b.apply_translation((0, 0.22, 0))
    return trimesh.util.concatenate([a, b])


def test_merged_plate_cut_and_capped():
    m = _plita_i_tovar()
    V, F, rep = PS.cut_merged_plate(m.vertices, m.faces, R)
    assert rep["cut"], rep
    ext = V.max(axis=0) - V.min(axis=0)
    assert abs(ext[0] - 1.0) < 1e-6 and abs(ext[2] - 0.5) < 1e-6, ext          # плиты в габарите больше нет
    assert 0.02 < V[:, 1].min() < 0.05, V[:, 1].min()                           # срез по верху плиты, а не по середине товара
    assert trimesh.Trimesh(V, F, process=True).is_watertight                    # дно заделано


def test_merged_cut_leaves_own_base_and_clean_item():
    for m in (_plita_i_tovar(tovar_sh=1.9, tovar_gl=1.9), trimesh.creation.box((1.0, 0.4, 0.5)).subdivide()):
        V, F, rep = PS.cut_merged_plate(m.vertices, m.faces, R)
        assert not rep["cut"] and len(F) == len(m.faces), rep


def test_strip():
    m = _with_plate()
    prod = _product()
    out, rep = PS.strip_mesh(m, R)
    ok(rep["plate_found"] and rep["plates"] == 3 and rep["crumbs"] == 40 and not rep["refused"], "3 листа и 40 обломков найдены")
    ok(len(out.faces) == len(prod.faces), "осталось ровно столько граней, сколько в товаре")
    ok(np.allclose(np.sort(out.extents), np.sort(prod.extents), atol=1e-6), "габарит после = габарит товара (плита не в счёте)")
    ok(rep["extents_before"][0] > 0.99 and max(rep["extents_after"]) < 0.7, "габарит до ≈ 1 м, после — товар")
    ok(rep["up_axis"] == 1 and rep["footprint_ratio"] < 0.4, "вертикаль Y найдена сама; след товара вдвое–втрое меньше следа плиты")
    ok(0.0 <= rep["gap_to_plate_frac"] <= R["max_gap_to_plate_frac"], "товар стоит на плите (зазор в допуске)")
    ok(out.faces.max() < len(out.vertices), "лишние вершины выброшены, индексы целы")
    top = out.vertices[:, 1].max()
    ok(abs(top - prod.vertices[:, 1].max()) < 1e-9, "столешница (плоская, но высоко) осталась")
    mt = PS.plate_metrics(rep, R)
    ok(mt["remaining_face_share"]["value"] > 0.05 and mt["gap_to_plate_frac"]["op"] == "<=" and mt["plate_found"]["value"] is True, "мерки check.json на месте")


def test_no_plate_untouched():
    p = _product()
    out, rep = PS.strip_mesh(p, R)
    ok(out is p and not rep["plate_found"] and not rep["refused"], "чистый черновик: плиты нет, модель та же")
    ok(PS.plate_metrics(rep, R) == {"plate_found": {"value": False}}, "без плиты этап не краснеет (одна справочная мерка)")


def test_rug_is_not_plate():
    rug = _box(1.0, 0.02, 1.0, 0, 0.01, 0)                                      # толще порога — не лист
    out, rep = PS.strip_mesh(rug, R)
    ok(out is rug and not rep["plate_found"], "ковёр толщиной 2 % L — не плита")
    flat = trimesh.util.concatenate([_box(1.0, 0.002, 1.0, 0, 0, 0)])           # сама плоская вещь, кроме неё ничего нет
    out, rep = PS.strip_mesh(flat, R)
    ok(out is flat and rep["refused"], "модель целиком плоская: срез отказан с причиной, ничего не удалено")
    ok(PS.plate_metrics(rep, R)["refused"]["op"] == "==", "отказ виден в мерках (красный этап)")


def test_product_through_plate_and_canopy():
    lamp = trimesh.util.concatenate([_product(), _plates(), _box(0.2, 0.2, 0.2, 0, 0.05, 0)])        # основание торшера пронизывает лист: от −0,05 до 0,15
    out, rep = PS.strip_mesh(lamp, R)
    ok(rep["plate_found"] and rep["gap_to_plate_frac"] < 0 and rep["above_share"] >= R["min_above_share"], "основание ушло под лист — плита всё равно найдена, зазор отрицательный")
    ok(out.vertices[:, 1].min() < -0.04, "основание под листом сохранено")
    canopy = trimesh.util.concatenate([_box(1.0, 0.006, 1.0, 0, 1.0, 0), _box(0.6, 0.5, 0.4, 0, 0.5, 0), _box(0.05, 1.0, 0.05, 0.45, 0.5, 0.45)])
    out, rep = PS.strip_mesh(canopy, R)
    ok(out is canopy and not rep["plate_found"] and "flat_max" in rep, "лист сверху с товаром ПОД ним (балдахин) — не плита")
    table = trimesh.util.concatenate([_box(1.0, 0.008, 0.9, 0, 0.7, 0)] + [_box(0.05, 0.7, 0.05, sx, 0.35, sz) for sx in (-0.45, 0.45) for sz in (-0.4, 0.4)])
    out, rep = PS.strip_mesh(table, R)
    ok(out is table and not rep["plate_found"], "столешница-лист на ножках — не плита")


def test_pedestal_base_is_not_plate():
    """Стол-тюльпан: тонкий диск основания 0,65 м внизу, шире него — столешница. Диск не плита (товар не меньше листа) — режем нельзя."""
    rot = trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0])             # у trimesh ось цилиндра — Z; нам нужна Y
    base = trimesh.creation.cylinder(radius=0.325, height=0.008, sections=48)
    base.apply_transform(rot)
    base.apply_translation((0, 0.004, 0))
    stem = _box(0.08, 0.9, 0.08, 0, 0.45, 0)
    top = trimesh.creation.cylinder(radius=0.39, height=0.02, sections=48)
    top.apply_transform(rot)
    top.apply_translation((0, 0.99, 0))
    tulip = trimesh.util.concatenate([base, stem, top])
    out, rep = PS.strip_mesh(tulip, R)
    ok(out is tulip and not rep["plate_found"] and "основание" in rep["flat_max"].get("not_plate", ""), "тюльпан: диск основания не плита, модель не тронута")
    prof = np.array([[0, 0], [0.325, 0], [0.325, 0.008], [0.04, 0.012], [0.04, 0.97], [0.39, 0.98], [0.39, 1.0], [0, 1.0]])
    one = trimesh.creation.revolve(prof, sections=48)                                # цельный стол: диск основания — часть общей поверхности
    one.apply_transform(trimesh.transformations.rotation_matrix(-np.pi / 2, [1, 0, 0]))
    one = trimesh.Trimesh(one.vertices, one.faces, process=False)
    out, rep = PS.strip_mesh(trimesh.util.concatenate([one, _plates(n_crumbs=10)]), R)
    ok(rep["plate_found"] and rep["plates"] == 3 and len(out.faces) == len(one.faces), "цельный тюльпан с настоящей плитой под ним: плита срезана, основание цело")


def test_numpy_components_equal_scipy():
    m = _with_plate()
    a = PS._components(m.faces, len(m.vertices), use_scipy=True)
    b = PS._components(m.faces, len(m.vertices), use_scipy=False)
    same = len(np.unique(a)) == len(np.unique(b)) and len(np.unique(np.c_[a, b], axis=0)) == len(np.unique(a))
    ok(same, "куски без scipy (как в Blender) совпадают с scipy: те же разбиение и число кусков")
    rm_a, rep_a = PS.analyze(m.vertices, m.faces, R)
    ok(rep_a["plate_found"] and int(rm_a.sum()) > 0, "analyze отдаёт маску граней на удаление (для вызова из Blender)")


def test_axis_auto():
    m = _with_plate()
    zup = trimesh.Trimesh(vertices=m.vertices[:, [0, 2, 1]], faces=m.faces, process=False)   # вертикаль — Z
    out, rep = PS.strip_mesh(zup, R)
    ok(rep["up_axis"] == 2 and rep["plates"] == 3 and len(out.faces) == len(_product().faces), "модель с вертикалью Z: ось и плиты найдены сами")
    fixed = dict(R, up_axis=1)
    _rm, rep2 = PS.analyze(zup.vertices, zup.faces, fixed)
    ok(not rep2["plate_found"], "ось задана неверно вручную — плиты не нашли (правило подчиняется данным)")


def test_texture_kept():
    from PIL import Image
    base = _with_plate()
    uv = np.column_stack([(base.vertices[:, 0] + 0.5).clip(0, 1), (base.vertices[:, 2] + 0.5).clip(0, 1)])
    tex = Image.fromarray(np.random.default_rng(0).integers(0, 255, (16, 16, 4), dtype=np.uint8))
    base.visual = trimesh.visual.TextureVisuals(uv=uv, material=trimesh.visual.material.PBRMaterial(baseColorTexture=tex))
    out, rep = PS.strip_mesh(base, R)
    ok(rep["plate_found"] and len(out.visual.uv) == len(out.vertices), "UV остались по числу вершин")
    ok(getattr(out.visual.material, "baseColorTexture", None) is not None, "текстура цвета не потеряна")
    keep = np.unique(np.asarray(out.faces))
    ok(len(keep) == len(out.vertices), "нет вершин без граней")


def test_plate_left_guard():
    """Сторож «плита осталась» (T-20261124-07): ловит плиту на готовой модели, в т.ч. там, где срез по плоским кускам её не находит; ящик, кашпо, ковёр, стол — не трогает."""
    m = _with_plate()
    rep = PS.plate_left(m.vertices, m.faces, R)
    ok(rep["plate_left"] and rep["cover"] >= R["left_check"]["min_cover"] and rep["above_share"] <= R["left_check"]["max_above_share"], "плита под товаром найдена сторожем")
    ok(not PS.plate_left(_product().vertices, _product().faces, R)["plate_left"], "товар без плиты: сторож молчит")
    thick = trimesh.util.concatenate([_product(), _box(1.0, 0.015, 1.0, 0, -0.0075, 0)])      # «упитанный» лист 1,5 % L: уже не плоский кусок для среза (thin_frac 1 %)
    _o, rep_strip = PS.strip_mesh(thick, R)
    ok(not rep_strip["plate_found"] and PS.plate_left(thick.vertices, thick.faces, R)["plate_left"], "лист, который срез не берёт (не плоский), сторож находит по следу")
    pole = _box(0.02, 0.5, 0.02, 0, 0.25, 0)
    lamp = trimesh.util.concatenate([pole, _box(1.0, 0.002, 1.0, 0, 0.08, 0), _box(0.15, 0.05, 0.15, 0, 0.5, 0)])      # лист чуть ВЫШЕ дна (цоколь торчит под ним)
    rep_l = PS.plate_left(lamp.vertices, lamp.faces, R)
    ok(rep_l["plate_left"] and 0.05 < rep_l["level_rel"] < 0.1, "лампа: лист выше самой низкой точки найден (слой — по максимуму площади, не по дну)")
    walls = [_box(1.0, 0.5, 0.02, 0, 0.25, z) for z in (-0.49, 0.49)] + [_box(0.02, 0.5, 0.96, x, 0.25, 0) for x in (-0.49, 0.49)]
    planter = trimesh.util.concatenate(walls + [_box(1.0, 0.02, 1.0, 0, 0.01, 0)])
    rep_p = PS.plate_left(planter.vertices, planter.faces, R)
    ok(not rep_p["plate_left"] and rep_p["above_footprint"] > R["left_check"]["max_above_footprint"], "открытый ящик/кашпо: дно во весь след, но товар занимает весь след — не плита")
    rug = _box(1.0, 0.02, 1.0, 0, 0.01, 0)
    rep_r = PS.plate_left(rug.vertices, rug.faces, R)
    ok(not rep_r["plate_left"] and rep_r["above_footprint"] is None, "ковёр (над слоем пусто) — плоская вещь, не плита")
    ok(PS.plate_left(np.zeros((0, 3)), np.zeros((0, 3), int), R).get("refused"), "пустая модель: отказ с причиной, не падение")
    ok(PS.left_metrics(PS.plate_left(np.zeros((0, 3)), np.zeros((0, 3), int), R))["plate_left_refused"]["op"] == "==", "отказ сторожа виден в мерках (красный этап, не молчаливый зелёный)")
    mt = PS.left_metrics(rep)
    ok(mt["plate_left"] == {"value": 1, "threshold": 0, "op": "<="} and PS.left_metrics(PS.plate_left(_product().vertices, _product().faces, R))["plate_left"]["value"] == 0, "мерка check.json: плита осталась → 1 при пороге ≤ 0")


def _open_bottom(m, y_max=1e-6, normal_down=0.9):
    """Убирает грани-днища (нормаль вниз, у самого низа) — как срез плиты оставляет открытые торцы у ножек."""
    low = m.triangles_center[:, 1] <= m.bounds[0][1] + y_max
    return trimesh.Trimesh(m.vertices, m.faces[~(low & (m.face_normals[:, 1] < -normal_down))], process=False)


def test_cap_open_bottom():
    """T-20261124-10: открытые торцы ножек закрываются веером, нормалью вниз; широкое открытое дно (корпус), закрытая модель и модель без дна — не трогаются."""
    t = _open_bottom(_product())
    ok(len(t.faces) == len(_product().faces) - 8, "синтетика: 4 ножки без днищ (по 2 грани)")
    v, f, rep = PS.cap_open_bottom(t.vertices, t.faces, R)
    ok(rep["capped"] == 4 and rep["skipped_wide"] == 0 and rep["faces_added"] == len(f) and len(f) == 16 and len(v) == 4, f"4 ножки закрыты (контур 4 ребра → 4 грани веера): {rep}")
    allv = np.vstack([t.vertices, v])
    n = np.cross(allv[f[:, 1]] - allv[f[:, 0]], allv[f[:, 2]] - allv[f[:, 0]])
    ok((n[:, 1] < 0).all(), "нормали крышек смотрят вниз (дно)")
    closed = trimesh.Trimesh(np.vstack([t.vertices, v]), np.vstack([t.faces, f]), process=False)
    from collections import Counter
    wid = {tuple(r): i for i, r in enumerate(np.unique(np.round(closed.vertices, 6), axis=0))}           # вершины склеены по положению: крышка стыкуется со стенкой без щели
    wi = np.array([wid[tuple(r)] for r in np.round(closed.vertices, 6)])
    c = Counter(tuple(sorted((int(wi[a]), int(wi[b])))) for a, b in closed.edges)
    inv = {i: r for r, i in wid.items()}
    low = {e for e, k in c.items() if k == 1 and max(inv[e[0]][1], inv[e[1]][1]) < 0.01}
    ok(not low, "после закрытия открытых рёбер у дна нет")
    _v, _f, rep0 = PS.cap_open_bottom(_product().vertices, _product().faces, R)
    ok(rep0["loops"] == 0 and len(_f) == 0, "закрытая модель — ничего не добавлено")
    body = _open_bottom(_box(0.6, 0.5, 0.4, 0, 0.25, 0))
    _v, _f, rep_w = PS.cap_open_bottom(body.vertices, body.faces, R)
    ok(rep_w["skipped_wide"] == 1 and len(_f) == 0, "открытое дно корпуса шире 0,3·L — не закрываем (честный счёт skipped_wide)")
    off = dict(R, cap=dict(R["cap"], enabled=False))
    ok(len(PS.cap_open_bottom(t.vertices, t.faces, off)[1]) == 0, "правило выключено — пусто")
    t2 = _open_bottom(trimesh.util.concatenate([_product(), _box(0.04, 0.3, 0.04, 0.0, 0.65, 0.0)]))      # торец на высоте — вне нижней зоны
    ok(PS.cap_open_bottom(t2.vertices, t2.faces, R)[2]["capped"] == 4, "ножки закрыты и при постороннем теле выше; верхний край — не дно")


def test_rules_and_no_ids():
    ok(PS.check() == 0, "правила целы")
    src = open(os.path.join(HERE, "..", "plate_strip.py"), encoding="utf-8").read() + open(PS.RULES_PATH, encoding="utf-8").read()
    ok(not re.findall(r"\b\d{5,6}[_:]\d{10,}\b", src), "ID товаров в коде и правилах нет")


if __name__ == "__main__":
    for t in (test_merged_plate_cut_and_capped, test_merged_cut_leaves_own_base_and_clean_item, test_strip, test_no_plate_untouched, test_rug_is_not_plate, test_product_through_plate_and_canopy, test_pedestal_base_is_not_plate, test_numpy_components_equal_scipy, test_axis_auto, test_texture_kept, test_plate_left_guard, test_cap_open_bottom, test_rules_and_no_ids):
        print(t.__name__)
        t()
    print(f"plate_strip tests: ошибок {FAIL}")
    sys.exit(1 if FAIL else 0)
