#!/usr/bin/env python3
"""Ставит в КОПИЮ GLB вторую отметку «карты исходника проверены» (rules/rt-weight.json:material.maps_mark; T-20261216-render, директор ❓43).
ЗАЧЕМ: лёгкая копия для сайта (runtime_mesh.optimise) оставляет карты материала (metallicRoughness, normal, occlusion) только у моделей этапа 08;
у мебели с глянцем и деревом из TRELLIS.2 карты есть, этап 08 на них не проходит (нет частей этапа 3), а на сайте видно: глянец заметно, дерево слегка.
КАК: читает key/value из правила (в коде их нет), пишет в asset.extras новой копии; геометрия, картинки и их байты не тронуты; исходник не меняется.
Отказ (код 2, копия не пишется): в модели нет карт материала (метить нечего) или правило без maps_mark. Уже стоит — копия идентична (код 0).
Только для мебели с глянцем и деревом; ткань не метить (замер 16.12: карты почти не меняют кадр).
Запуск: python tools/assets/mark_maps.py --src исходник.glb --dst копия.glb [--rule путь/rt-weight.json]"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import runtime_mesh as RM  # noqa: E402


def mark(src_bytes: bytes, rule: dict) -> bytes:
    """GLB-байты с отметкой `material.maps_mark` в asset.extras; ValueError — нет правила отметки или нет карт материала."""
    mm = (rule.get("material") or {}).get("maps_mark")
    if not mm:
        raise ValueError("в правиле нет material.maps_mark")
    if not RM.has_material_maps(src_bytes):
        raise ValueError("в модели нет карт материала — метить нечего")
    js, binb = RM.parse_glb(src_bytes)
    js.setdefault("asset", {"version": "2.0"}).setdefault("extras", {})[mm["key"]] = mm["value"]
    return RM.write_glb(js, binb)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--dst", required=True)
    ap.add_argument("--rule", default=None)
    a = ap.parse_args(argv)
    if os.path.abspath(a.src) == os.path.abspath(a.dst):
        print("отказ: --dst совпадает с --src (исходник не перезаписываем)")
        return 2
    rule = RM.weight_rule(a.rule)
    try:
        out = mark(open(a.src, "rb").read(), rule)
    except ValueError as e:
        print("отказ:", e)
        return 2
    open(a.dst, "wb").write(out)
    print("ок:", a.dst, len(out), "байт")
    return 0


if __name__ == "__main__":
    sys.exit(main())
