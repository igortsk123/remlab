#!/usr/bin/env python3
"""Исходный GLB товара → лёгкая runtime-модель для браузера (план apartment-3d-configurator).

ЧТО ЛЕЧИМ (замер 28.09 по 330 моделям галереи):
  * текстуры 2048² лежат base64 ВНУТРИ JSON-чанка → +18 % веса и разбор мегабайтного JSON
    до первой геометрии; переносим в бинарный чанк;
  * две карты на модель, из них metallicRoughness (PNG) = 41 % веса галереи, а на сцене
    даёт почти ничего → тогда выкидывали, ставили скалярные roughness/metalness по роли. С T-20261123-10 карты материала
    источника СОХРАНЯЮТСЯ у моделей, прошедших этап 08 «материал» (он кладёт именно их и sheen/transmission; без них вид на сайте терялся);
    у старых (без отметки этапа 08 в самом GLB) — как раньше: карты долой, скаляры. Правило и числа — `rules/rt-weight.json:material`;
    не влезло в вес — лестница сперва уменьшает карты, потом цвет;
  * 2048² albedo без сжатия = ~16 МБ видеопамяти на модель (у 15 моделей — сотни мегабайт, телефон не переживёт) → сторона текстуры — правило
     (T-20261123-31: 2048 + KTX2 держит мелкий рисунок, 1024 съедала узор фасада ×5 и стоит те же ~2–3 МБ; KTX2 в видеопамяти ≈5 МБ),
    512 — для мобильной версии (-lite, своим ключом --size).
Геометрию (40k треугольников) НЕ трогаем: она в GLB весит ~1 МБ и не является узким местом —
и это же защищает силуэт товара, ради которого модель и делалась.

Запуск:
    ~/venvs/scout/bin/python tools/assets/runtime_mesh.py --ids-from data/flat3d/furniture.json \
        --out ~/scout-scenes/flat3d-rt --size 1024 --quality 82
    (--size 512 --suffix -lite  — облегчённый набор для телефона)

Идемпотентно: готовая копия пропускается, только если она собрана из ТОГО ЖЕ исходника (`src_sha` в манифесте —
отпечаток исходного GLB, план demo-01 п.5): исходник перегенерировали — копия пересобирается сама; --force — всё заново.

Демо (план demo-01): `--ids-from-demo ~/scout-scenes/flat215-demo/demo-data.json` — модели всех вариантов всех комнат витрины
и кандидаты лент: сколько — по типу комнаты (`rules/demo-swap.json:rt_feed_top`, T-20261106-77) или `--feed-top`; `--check` — ничего не собирать, только сказать, чего нет или что устарело
(код 1 — ворота публикации демо: без лёгких копий браузер тянул бы исходники по 4–10 МБ).
"""
from __future__ import annotations

import hashlib

import argparse
import base64
import io
import json
import re
import os
import shutil
import struct
import subprocess
import sys
import time
import urllib.request

from PIL import Image

SRC_BASE = "https://remont-lab.online/test/mesh-pilot10/"
CACHE = os.path.expanduser("~/scout-scenes/flat3d-src")
# gltfpack (meshoptimizer): квантование + сжатие геометрии и KTX2/BasisU для текстур.
# ВАЖНО: npm-сборка собрана БЕЗ BasisU — нужен НАТИВНЫЙ бинарь
# (github.com/zeux/meshoptimizer/releases, gltfpack-ubuntu.zip → ~/.local/bin/gltfpack).
GLTFPACK = os.environ.get("GLTFPACK", os.path.expanduser("~/.local/bin/gltfpack"))


def fetch_source(mesh_id: str) -> bytes:
    """Исходник берём из локальной галереи, иначе качаем с прода (и кэшируем)."""
    local = os.path.expanduser(f"~/scout-scenes/mesh-pilot-gallery/{mesh_id}/model.glb")
    if os.path.exists(local):
        return open(local, "rb").read()
    os.makedirs(CACHE, exist_ok=True)
    cached = os.path.join(CACHE, f"{mesh_id}.glb")
    if os.path.exists(cached) and os.path.getsize(cached) > 1024:
        return open(cached, "rb").read()
    url = f"{SRC_BASE}{mesh_id}/model.glb"
    with urllib.request.urlopen(url, timeout=120) as r:  # noqa: S310 — свой же прод
        data = r.read()
    with open(cached, "wb") as fh:
        fh.write(data)
    return data


def parse_glb(data: bytes) -> tuple[dict, bytes]:
    magic, _version, _length = struct.unpack_from("<III", data, 0)
    if magic != 0x46546C67:
        raise ValueError("не GLB")
    offset = 12
    js: dict | None = None
    bin_chunk = b""
    while offset < len(data):
        clen, ctype = struct.unpack_from("<II", data, offset)
        body = data[offset + 8 : offset + 8 + clen]
        if ctype == 0x4E4F534A:
            js = json.loads(body.decode("utf-8"))
        elif ctype == 0x004E4942:
            bin_chunk = body
        offset += 8 + clen + ((4 - clen % 4) % 4)
    if js is None:
        raise ValueError("в GLB нет JSON-чанка")
    return js, bin_chunk


def write_glb(js: dict, bin_chunk: bytes) -> bytes:
    js_bytes = json.dumps(js, separators=(",", ":")).encode("utf-8")
    js_pad = (4 - len(js_bytes) % 4) % 4
    js_bytes += b" " * js_pad
    bin_pad = (4 - len(bin_chunk) % 4) % 4
    bin_chunk = bin_chunk + b"\x00" * bin_pad
    total = 12 + 8 + len(js_bytes) + (8 + len(bin_chunk) if bin_chunk else 0)
    out = bytearray()
    out += struct.pack("<III", 0x46546C67, 2, total)
    out += struct.pack("<II", len(js_bytes), 0x4E4F534A) + js_bytes
    if bin_chunk:
        out += struct.pack("<II", len(bin_chunk), 0x004E4942) + bin_chunk
    return bytes(out)


def image_bytes(img: dict, js: dict, bin_chunk: bytes) -> bytes | None:
    uri = img.get("uri")
    if uri and uri.startswith("data:"):
        return base64.b64decode(uri.split(",", 1)[1])
    if "bufferView" in img:
        bv = js["bufferViews"][img["bufferView"]]
        start = bv.get("byteOffset", 0)
        return bin_chunk[start : start + bv["byteLength"]]
    return None


def material_refs(node, out: list | None = None) -> list[tuple[dict, str]]:
    """Все ссылки на текстуры внутри материала: поля `*Texture` с `index` — основные карты и карты расширений (sheenColorTexture,
    transmissionTexture, …). → [(родитель, ключ)]: по ним индексы правятся и висячие ссылки убираются."""
    out = [] if out is None else out
    if isinstance(node, dict):
        for k, v in list(node.items()):
            if k.endswith("Texture") and isinstance(v, dict) and isinstance(v.get("index"), int):
                out.append((node, k))
            else:
                material_refs(v, out)
    elif isinstance(node, list):
        for v in node:
            material_refs(v, out)
    return out


def stage_passed(js: dict, mrule: dict) -> bool:
    """Модель прошла этап 08 «материал»? Признак — отметка В САМОМ GLB (`asset.extras[key] == value`, пишет `material_stage.patch_glb`;
    key/value — `rules/rt-weight.json:material.stage_mark`), не ID и не папка. Правило без `stage_mark` ничего не требует (True).
    ЗАЧЕМ: карты MR есть и у старых моделей (Hunyuan) — их на сайте по-прежнему выбрасываем; карты этапа 08 — кладём."""
    sm = mrule.get("stage_mark")
    if not sm:
        return True
    extras = (js.get("asset") or {}).get("extras")
    if not isinstance(extras, dict):
        return False
    # вторая отметка `maps_mark` («карты исходника проверены глазом», T-20261216-render ❓43): карты остаются и у модели без полного этапа 08 — только мебель с глянцем и деревом, ставит `tools/assets/mark_maps.py`
    return any(mk and extras.get(mk["key"]) == mk["value"] for mk in (sm, mrule.get("maps_mark")))


def ostayutsya_karty(js: dict, mrule: dict) -> bool:
    """Останутся ли у модели карты материала в отдаваемой копии: правило `material.keep` и отметка этапа 08. Одно место для упаковки и мерки цвета."""
    return bool(mrule.get("keep")) and stage_passed(js, mrule)


def snyat_karty(m: dict) -> None:
    """Материал без карт, каким он уходит на сайт: металл/шероховатость и затенение долой, скаляры (metallic 0; roughness — свой, нет — 0,75)."""
    pbr = m.get("pbrMetallicRoughness", {})
    if "metallicRoughnessTexture" in pbr:
        pbr.pop("metallicRoughnessTexture")
        # скалярные значения вместо карты: мебель почти никогда не металл
        pbr["metallicFactor"] = 0.0
        pbr.setdefault("roughnessFactor", 0.75)
    m.pop("occlusionTexture", None)


def has_material_maps(data: bytes) -> bool:
    """У материалов исходника есть текстуры кроме цвета (metallicRoughness, sheen, …)? Нужно отпечатку копии: перевыпуск только тем, у кого карты есть."""
    try:
        js, _b = parse_glb(data)
    except ValueError:
        return False
    for m in js.get("materials", []):
        pbr = m.get("pbrMetallicRoughness") or {}
        for parent, key in material_refs(m):
            if not (parent is pbr and key == "baseColorTexture"):
                return True
    return False


def optimise(data: bytes, size: int, quality: int, drop_mr: bool | None = None, material: dict | None = None, mat_side: int | None = None) -> tuple[bytes, dict]:
    """Исходный GLB → GLB с текстурами в бинарном чанке. Цвет — JPEG до `size` (как раньше). Карты материала (metallicRoughness, sheen,
    transmission, …) — по правилу `rules/rt-weight.json:material`: keep=true — остаются, сжимаются как цвет (JPEG, сторона ≤ `mat_side`
    или правило.max_side, и не больше `size`); keep=false — прежнее: MR и occlusion долой, скаляры (metallic 0, roughness 0.75).
    `drop_mr` — прямое указание (True — прежнее поведение, False — оставить), None — решает правило; `material` — блок правила (None — файл правила)."""
    js, bin_chunk = parse_glb(data)
    images = js.get("images", [])
    materials = js.get("materials", [])
    mrule = material if material is not None else (weight_rule().get("material") or {})
    keep_maps = ostayutsya_karty(js, mrule) if drop_mr is None else not drop_mr
    mat_cap = min(int(mat_side or mrule.get("max_side") or size), size)

    base_tex: set[int] = set()
    for m in materials:
        pbr = m.get("pbrMetallicRoughness", {})
        base = pbr.get("baseColorTexture")
        if base is not None:
            base_tex.add(base["index"])
        if not keep_maps:
            snyat_karty(m)
    map_tex: set[int] = set()
    if keep_maps:
        map_tex = {m_[k]["index"] for mat in materials for m_, k in material_refs(mat)} - base_tex

    textures = js.get("textures", [])

    def images_of(tex_idx: set[int]) -> set[int]:
        return {texture_source(textures[t]) for t in tex_idx if t < len(textures) and texture_source(textures[t]) is not None}

    if any(_gt().rasshirenie_tekstury(textures[t]) for t in base_tex | map_tex if t < len(textures)):
        # Z167-n21 (рецепт Astra §4): AVIF/WebP уже сжаты лучше нашего JPEG q82 — перекодирование съест выигрыш рецепта, а без него картинка пропала бы молча
        raise ValueError("текстура AVIF/WebP: optimise её не перекодирует (копия для сайта из такого GLB — как есть, `build_light`)")

    base_img = images_of(base_tex)
    map_img = images_of(map_tex) - base_img
    keep_images = base_img | map_img

    new_bin = bytearray(bin_chunk)
    stats = {"images_in": len(images), "images_out": 0, "px": 0, "maps_out": 0, "map_px": 0}
    for idx, img in enumerate(images):
        if idx not in keep_images:
            img["uri"] = None
            continue
        raw = image_bytes(img, js, bin_chunk)
        if raw is None:
            continue
        pil = Image.open(io.BytesIO(raw)).convert("RGB")
        is_map = idx in map_img
        cap = mat_cap if is_map else size
        if max(pil.size) > cap:
            if is_map:                      # карта материала в UV общего листа: пропорции те же, что у исходной картинки
                k = cap / max(pil.size)
                pil = pil.resize((max(1, round(pil.size[0] * k)), max(1, round(pil.size[1] * k))), Image.LANCZOS)
            else:
                pil = pil.resize((size, size), Image.LANCZOS)
        buf = io.BytesIO()
        if is_map:
            pil.save(buf, format="JPEG", quality=int(mrule.get("quality", quality)), optimize=True, subsampling=int(mrule.get("subsampling", 0)))
        else:
            pil.save(buf, format="JPEG", quality=quality, optimize=True)
        payload = buf.getvalue()
        # кладём в бинарный чанк: base64 в JSON — это +33 % и разбор всего JSON до геометрии
        offset = len(new_bin)
        pad = (4 - offset % 4) % 4
        new_bin += b"\x00" * pad
        offset += pad
        new_bin += payload
        js.setdefault("bufferViews", []).append(
            {"buffer": 0, "byteOffset": offset, "byteLength": len(payload)}
        )
        img.pop("uri", None)
        img["bufferView"] = len(js["bufferViews"]) - 1
        img["mimeType"] = "image/jpeg"
        stats["images_out"] += 1
        if is_map:
            stats["maps_out"] += 1
            stats["map_px"] = max(stats["map_px"], max(pil.size))
        else:
            stats["px"] = max(stats["px"], pil.size[0])

    # выкидываем изображения и текстуры, на которые больше никто не смотрит; индексы текстур в материалах пересчитываем,
    # ссылки на выброшенные (в том числе в расширениях) убираем — висячая ссылка ломает разбор GLB
    if images:
        img_remap = {old: new for new, old in enumerate(sorted(keep_images))}
        old_tex = [i for i, t in enumerate(textures) if texture_source(t) in img_remap]
        tex_remap = {old: new for new, old in enumerate(old_tex)}
        js["images"] = [im for i, im in enumerate(images) if i in keep_images]
        js["textures"] = [_gt().perenumerovat(textures[i], img_remap) for i in old_tex]
        for mat in materials:
            for parent, key in material_refs(mat):
                if parent[key]["index"] in tex_remap:
                    parent[key]["index"] = tex_remap[parent[key]["index"]]
                else:
                    parent.pop(key)

    if js.get("buffers"):
        js["buffers"][0]["byteLength"] = len(new_bin)
        js["buffers"][0].pop("uri", None)
    stats["triangles"] = count_triangles(js)
    return write_glb(js, bytes(new_bin)), stats


def count_triangles(js: dict) -> int:
    """Треугольники по индексам примитивов (у упакованной meshopt-копии счётчики акцессоров те же)."""
    accessors = js.get("accessors", [])
    tri = 0
    for mesh in js.get("meshes", []):
        for prim in mesh.get("primitives", []):
            acc = prim.get("indices")
            if isinstance(acc, int) and acc < len(accessors):
                tri += int(accessors[acc].get("count", 0)) // 3
    return tri


def pack(src_path: str, dst_path: str, simplify: float = 0.0, ktx2: bool = True, tex_flags: tuple | list = (), error: float | None = None) -> tuple[bool, str]:
    """Сжатие геометрии (meshopt) и текстур (KTX2). Нет бинаря — честно говорим и не падаем. `tex_flags` — добавочные ключи gltfpack для текстур (например `-tu` UASTC),
    только вместе с KTX2; по умолчанию пусто — копии сайта собираются как раньше."""
    exe = GLTFPACK if os.path.exists(GLTFPACK) else shutil.which("gltfpack")
    if not exe:
        return False, "gltfpack не найден — модель осталась без сжатия геометрии"
    cmd = [exe, "-i", src_path, "-o", dst_path, "-cc"]
    if ktx2:
        cmd.append("-tc")
        cmd += list(tex_flags)
    if simplify > 0:
        cmd += ["-si", str(simplify)]
        if error is not None:                      # предел ошибки упрощения (доля габарита; у gltfpack 0.01): строже — мелкие детали живут (detail_guard.py)
            cmd += ["-se", str(error)]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return False, "gltfpack не уложился в 600 с"
    if res.returncode != 0 or not os.path.exists(dst_path):
        msg = (res.stderr or res.stdout or "").strip().splitlines()
        return False, msg[-1] if msg else f"gltfpack вернул {res.returncode}"
    return True, ""


def copy_problems(path: str, expect_texture: bool = True) -> list[str]:
    """Что не так с готовой копией: каждая картинка под картой цвета должна разбираться (`data:` — строгий base64) и нести
    подпись PNG/JPEG/KTX2 — тот же сторож, что у ночного отчёта по опубликованному (`scene_artifacts.glb_textures`).
    ЗАЧЕМ (T-20261107-15): gltfpack 0.24 пишет временные файлы KTX2 ЖЁСТКО в системный tmpfs (`gltfpack-temp<pid>-N.*`, TMPDIR не слушает — strace), и при
    квоте /tmp (ночь 07.11, 03:28) кладёт вместо текстуры `data:image/png;base64,ERR/` с кодом 0 — 14 моделей стали белыми на
    проде. `expect_texture` — у исходника были картинки: копия без единой годной тоже битая."""
    sys.path.insert(0, os.path.join(os.path.dirname(RULES)))
    import scene_artifacts as SA
    try:
        good, probs = SA.glb_textures(open(path, "rb").read())
    except Exception as e:  # noqa: BLE001 — не разобралась: это и есть поломка, называем её
        return [f"копия не разбирается: {str(e)[:60]}"]
    if expect_texture and not good and not probs:
        probs = ["текстура пропала при упаковке"]
    return probs


def build_copy(tmp: str, dst: str, simplify: float, ktx2: bool, expect_texture: bool, tex_flags: tuple | list = ()) -> tuple[bool, str, list[str]]:
    """Упаковать `tmp` → `dst` с проверкой картинок. (сжато, как, проблемы). Порядок: gltfpack с KTX2 → проверка; битая —
    перепаковка без KTX2 (JPEG, gltfpack тогда во временные файлы не пишет) → проверка; не упаковалось — `tmp` как есть
    (прежний путь «без сжатия, но рабочая») → проверка. Проблемы непустые — копия негодна, `dst` не тронут; файл `.new` убран."""
    new = dst[:-4] + ".new.glb"
    tries = [("KTX2", ktx2), ("без KTX2", False)] if ktx2 else [("без KTX2", False)]
    probs: list[str] = []
    for how, k in tries:
        packed, why = pack(tmp, new, simplify, k, tex_flags) if (k and tex_flags) else pack(tmp, new, simplify, k)   # флаги — только когда заданы: прежние вызовы и подмены `pack` в тестах не меняются
        if not packed:
            probs = [f"gltfpack {how}: {why}"]
            break                                   # не упаковалось вовсе — дальше только исходная копия
        probs = copy_problems(new, expect_texture)
        if not probs:
            os.replace(new, dst)
            return True, how, []
        print(f"  {os.path.basename(dst)}: {how} — битая текстура ({'; '.join(probs)[:120]})", file=sys.stderr)
    if os.path.exists(new):
        os.remove(new)
    raw = copy_problems(tmp, expect_texture)
    if not raw:
        shutil.copyfile(tmp, dst)
        return False, "без сжатия", []
    return False, "", probs + raw


def gltfpack_version() -> str:
    exe = GLTFPACK if os.path.exists(GLTFPACK) else (shutil.which("gltfpack") or "")
    try:
        out = subprocess.run([exe, "-v"], capture_output=True, text=True, timeout=10)
        return (out.stdout + out.stderr).strip().splitlines()[0][:60]
    except Exception:  # noqa: BLE001
        return "нет"


# ВЕРСИЯ СТОРОЖА КОПИЙ — часть рецепта (T-20261107-15/2). Ночью 07.11 белые копии ушли на /rt/ под тем же `?v=`, что и целые
# после перепаковки: маршрут immutable на неделю, и браузер, открывший демо в 03:28–10:20, держал бы белое до недели. Смена
# метки меняет отпечатки ВСЕХ копий → ближайшая ночь пересобирает их штатно, новая таблица уезжает с публикацией демо
# (`/demo/rt-meshes.json`, no-store) и браузер берёт файл заново. Поднимать при смене упаковки/сторожа, которая лечит уже
# выложенные копии.
GUARD_VERSION = "guard=tex-1"


def src_sha(data: bytes, recipe: str = "") -> str:
    """Отпечаток копии = исходник + рецепт сборки (размер, качество, упрощение, KTX2, версия gltfpack): смена
    параметров тоже должна пересобрать копию, а не только смена исходника (разбор Codex 14.10)."""
    return hashlib.sha256(data + recipe.encode()).hexdigest()[:16]


RULES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scout", "rules")


# ——— ПОРОГ ВЕСА КОПИИ И ЛЕСТНИЦА (П-4, владелец TG 2671; план painted-to-rt-01, T-20261120-150/1) ———
# Всё — данные `rules/rt-weight.json` (путь можно подменить `RT_WEIGHT_RULES` — тесты и пробы): ни порога, ни шагов лестницы в коде нет.
def weight_rule(path: str | None = None) -> dict:
    """Правило веса: `max_bytes`, `ladder`, `min_triangles`, `refuse_reason` + `fingerprint` (первые 8 знаков sha256 файла: отказ
    «не лезет» действителен, пока правило то же, — ослабили порог или лестницу, ближайший прогон пробует снова)."""
    p = path or os.environ.get("RT_WEIGHT_RULES") or os.path.join(RULES, "rt-weight.json")
    raw = open(p, "rb").read()
    r = json.loads(raw.decode("utf-8"))
    if not isinstance(r.get("max_bytes"), int) or r["max_bytes"] <= 0:
        raise ValueError(f"{p}: max_bytes — целое > 0")
    for s in r.get("ladder") or []:
        if sum(k in s for k in ("size", "simplify", "mat_size")) != 1:
            raise ValueError(f"{p}: шаг лестницы — ровно одно из size, mat_size, simplify: {s}")
    t = r.get("texture") or {}
    if not isinstance(t.get("size"), int) or t["size"] <= 0 or not isinstance(t.get("quality"), int) or not 1 <= t["quality"] <= 100:
        raise ValueError(f"{p}: texture — {{size: целое > 0, quality: 1..100}} (сторона текстуры первой попытки и JPEG-качество)")
    m = r.get("material")
    if m is not None:                                  # блок есть — числа в нём обязательны (кода-умолчаний нет); блока нет — карты не хранятся, как раньше
        if (not isinstance(m, dict) or not isinstance(m.get("keep"), bool) or not isinstance(m.get("max_side"), int) or m["max_side"] <= 0
                or not isinstance(m.get("quality"), int) or not 1 <= m["quality"] <= 100 or m.get("subsampling") not in (0, 1, 2)):
            raise ValueError(f"{p}: material — keep (bool), max_side (целое > 0), quality (1–100), subsampling (0, 1 или 2)")
        sm = m.get("stage_mark")
        if sm is not None and (not isinstance(sm, dict) or not all(isinstance(sm.get(k), str) and sm[k] for k in ("key", "value"))):
            raise ValueError(f"{p}: material.stage_mark — {{key: строка, value: строка}} (отметка этапа 08 в asset.extras GLB) или блока нет")
        mm = m.get("maps_mark")
        if mm is not None and (not isinstance(mm, dict) or not all(isinstance(mm.get(k), str) and mm[k] for k in ("key", "value"))):
            raise ValueError(f"{p}: material.maps_mark — {{key: строка, value: строка}} (отметка «карты исходника проверены» в asset.extras GLB) или блока нет")
    elif any("mat_size" in s for s in r.get("ladder") or []):
        raise ValueError(f"{p}: в лестнице есть mat_size, а блока material нет")
    nm = r.get("normals")
    if nm is not None and (not isinstance(nm, dict) or not isinstance(nm.get("max_faces"), int) or isinstance(nm.get("max_faces"), bool) or nm["max_faces"] <= 0):
        raise ValueError(f"{p}: normals — {{max_faces: целое > 0}} (нормали копии остаются только у копий реже этого числа граней) или блока нет")
    r["fingerprint"] = hashlib.sha256(raw).hexdigest()[:8]
    return r


def material_tag(rule: dict) -> str:
    """Метка правила карт материала для отпечатка копии (`src_sha`): пусто, если карты не хранятся (keep=false или блока нет)."""
    m = rule.get("material") or {}
    m = {k: v for k, v in m.items() if k != "maps_mark"}     # вторая отметка не меняет отпечаток: модели этапа 08 не перевыпускаются из-за её появления
    return "" if not m.get("keep") else "mat=" + hashlib.sha256(json.dumps(m, sort_keys=True).encode()).hexdigest()[:8]


# ——— НОРМАЛИ КОПИИ (T-64/3; замер порога — `rules/rt-weight.json:normals`) ———
# Исходник 08 с 24.11 (489cf1a5b) несёт NORMAL: без них three.js красит грани плоско. На густой сетке (~0,5 млн граней) плоское затенение глазом
# не отличить от гладкого, а нормали стоят ~9 % веса и съедают запас до 5 МБ. Поэтому у копии нормали остаются только там, где их видно, —
# по числу граней копии (после упрощения шага лестницы). Порог — данные правила, в коде числа нет; блока нет — нормали остаются, как раньше.
def has_normals(js: dict) -> bool:
    return any("NORMAL" in (pr.get("attributes") or {}) for m in js.get("meshes", []) for pr in m.get("primitives", []))


def strip_normals(data: bytes) -> bytes:
    """GLB без ссылок на NORMAL (только JSON-чанк; осиротевшие данные акцессоров gltfpack при упаковке выбрасывает)."""
    js, b = parse_glb(data)
    for m in js.get("meshes", []):
        for pr in m.get("primitives", []):
            (pr.get("attributes") or {}).pop("NORMAL", None)
    return write_glb(js, b)


def normals_dropped(rule: dict, faces: int) -> bool:
    """Нормали у копии с `faces` граней убрать: правило `normals.max_faces` есть и граней не меньше порога."""
    nm = rule.get("normals")
    return bool(nm) and faces >= int(nm["max_faces"])


def normals_tag(rule: dict) -> str:
    """Метка правила нормалей для отпечатка копии: пусто, если блока нет."""
    nm = rule.get("normals")
    return "" if not nm else f"nrm<{int(nm['max_faces'])}"


def keeps_material_maps(src: bytes, rule: dict) -> bool:
    """Карты материала ЭТОЙ модели попадут в копию для сайта: правило их хранит, модель прошла этап 08 (отметка в GLB) и карты в ней есть."""
    m = rule.get("material") or {}
    if not m.get("keep"):
        return False
    try:
        js, _b = parse_glb(src)
    except (ValueError, struct.error):
        return False
    return stage_passed(js, m) and has_material_maps(src)


def recipe_for(src: bytes, recipe: str, rule: dict) -> str:
    """Рецепт для отпечатка ЭТОГО исходника: метка карт материала добавляется ТОЛЬКО если у исходника такие карты есть. Копии моделей без карт
    (почти вся галерея — один цвет) остаются «свежими»: перевыпуск нужен тем, у кого результат изменился."""
    tag = material_tag(rule)
    out = f"{recipe};{tag}" if tag and keeps_material_maps(src, rule) else recipe
    ntag = normals_tag(rule)
    if ntag:                                              # метка нормалей — только у исходника, где они есть: прочие копии остаются «свежими»
        try:
            if has_normals(parse_glb(src)[0]):
                out = f"{out};{ntag}"
        except (ValueError, struct.error):
            pass
    return out


def _src_recipe(src: bytes, recipe: str, rule: dict) -> tuple[bytes, str]:
    """Аргументы `src_sha` для этого исходника (рецепт с меткой карт материала, если они есть)."""
    return src, recipe_for(src, recipe, rule)


def ladder_steps(rule: dict, size: int, simplify: float) -> list[tuple[str, int, float, int | None]]:
    """Шаги по порядку: (метка, сторона текстуры цвета, доля треугольников, сторона карт материала или None). Первый — запуск как есть;
    дальше шаги правила, которые что-то меняют: размер не легче текущего и упрощение не мягче текущего пропускаются (у -lite стартовые
    512 — шаги 1024/512 пустые). `mat_size` — сторона карт материала (есть блок material с keep=true): меньше текущей — шаг; а есть ли у
    модели такие карты и больше ли они этой стороны, знает только сборка (`build_light` такой шаг пропускает)."""
    m = rule.get("material") or {}
    cur_mat = int(m["max_side"]) if m.get("keep") else None
    lowered = False
    steps = [(f"{size}" + (f"+si{simplify:g}" if simplify else ""), size, simplify, cur_mat)]
    cur_size, cur_simp = size, simplify
    for s in rule.get("ladder") or []:
        if "size" in s:
            if int(s["size"]) >= cur_size:
                continue
            cur_size = int(s["size"])
        elif "mat_size" in s:
            if cur_mat is None or int(s["mat_size"]) >= cur_mat:
                continue
            cur_mat, lowered = int(s["mat_size"]), True
        else:
            v = float(s["simplify"])
            if 0 < cur_simp <= v:
                continue
            cur_simp = v
        steps.append((f"{cur_size}" + (f"+m{cur_mat}" if lowered else "") + (f"+si{cur_simp:g}" if cur_simp else ""), cur_size, cur_simp, cur_mat))
    return steps


def build_light(src: bytes, dst: str, size: int, quality: int, simplify: float, ktx2: bool, rule: dict, tex_flags: tuple | list = ()) -> dict:
    """Одна лёгкая копия по лестнице веса. Кандидат пишется в `<dst>.cand`, а не в `dst`: тяжёлый не затирает прежнюю годную копию.
    Шаг не вышел по весу (`> max_bytes`) — следующий; упаковка битая по текстуре — отказ сразу (это не вес, лестница не лечит).
    Рабочие файлы (`.srcN.glb`, `.cand`, `.new`) убираются при любом выходе, в том числе при ошибке.
    → {ok, kind: ''|'weight'|'texture', packed, how, probs, bytes, stats, tried: [{step, size, simplify, bytes|skip|problems}]}."""
    max_bytes, min_tri = rule["max_bytes"], int(rule.get("min_triangles") or 0)
    cand = dst[:-4] + ".cand.glb"
    cache: dict[tuple[int, int | None], tuple[str, dict]] = {}
    tried: list[dict] = []
    res: dict = {"ok": False, "kind": "weight", "packed": False, "how": "", "probs": [], "bytes": 0, "stats": {}, "tried": tried}
    material = rule.get("material") or {"keep": False}     # блока в правиле нет — карты не хранятся, как раньше
    prev: tuple[int, int | None] | None = None
    nn_cache: dict[tuple[int, int | None], str] = {}       # исходник без NORMAL по ключу (сторона цвета, сторона карт) — для густых копий
    try:
        if _gt().est_avif_webp(parse_glb(src)[0]):
            return _kak_est(src, dst, rule, res)
        src_normals = bool(rule.get("normals")) and has_normals(parse_glb(src)[0])
        for label, sz, simp, mat in ladder_steps(rule, size, simplify):
            if prev is not None and mat is not None and prev[1] is not None and mat < prev[1] and sz == prev[0]:
                # шаг только уменьшает карты материала: у модели без карт, или когда они и так не больше этой стороны, копия не изменится — шаг не делаем
                ps = cache[prev][1]
                if not ps.get("maps_out") or mat >= ps.get("map_px", 0):
                    continue
            key = (sz, mat)
            if key not in cache:
                out, stats = optimise(src, sz, quality, material=material, mat_side=mat)
                tmp = dst[:-4] + f".src{sz}" + (f"-m{mat}" if mat is not None and stats.get("maps_out") else "") + ".glb"   # gltfpack узнаёт формат ПО РАСШИРЕНИЮ, поэтому промежуточный файл тоже .glb
                with open(tmp, "wb") as fh:
                    fh.write(out)
                cache[key] = (tmp, stats)
            prev = key
            tmp, stats = cache[key]
            if not stats.get("maps_out"):
                label = re.sub(r"\+m\d+", "", label)       # у модели без карт материала метку шага карт не пишем (в таблицу идут только честные шаги)
            if simp and min_tri and stats["triangles"] * simp < min_tri:
                tried.append({"step": label, "size": sz, "simplify": simp, "skip": f"граней {stats['triangles']}×{simp:g} < {min_tri}"})
                break                                      # дальше упрощение только мельче — стоп (силуэт не едим)
            pack_src, nrm = tmp, None
            if src_normals:                                # нормали есть у исходника: у густой копии (граней ≥ порога правила) их убираем — плоское затенение там не видно
                nrm = "dropped" if normals_dropped(rule, int(stats["triangles"] * (simp or 1))) else "kept"
                if nrm == "dropped":
                    if key not in nn_cache:
                        nn_cache[key] = dst[:-4] + ".nn" + tmp[len(dst) - 4:]       # «x.nn.src2048.glb»: имя по-прежнему кончается на «.srcN.glb»
                        with open(nn_cache[key], "wb") as fh:
                            fh.write(strip_normals(open(tmp, "rb").read()))
                    pack_src = nn_cache[key]
            packed, how, probs = build_copy(pack_src, cand, simp, ktx2, stats["images_out"] > 0, tex_flags)
            if probs:
                tried.append({"step": label, "size": sz, "simplify": simp, "problems": probs[:2]})
                res.update(kind="texture", probs=probs, stats=stats)
                return res
            nbytes = os.path.getsize(cand)
            tried.append({"step": label, "size": sz, "simplify": simp, "bytes": nbytes, **({"normals": nrm} if nrm else {})})
            res.update(packed=packed, how=how, bytes=nbytes, stats=stats)
            if nbytes <= max_bytes:
                os.replace(cand, dst)
                res.update(ok=True, kind="")
                return res
            os.remove(cand)
        return res
    finally:
        for p in [cand, cand[:-4] + ".new.glb"] + [t for t, _s in cache.values()] + list(nn_cache.values()):
            if os.path.exists(p):
                os.remove(p)


def _kak_est(src: bytes, dst: str, rule: dict, res: dict) -> dict:
    """Исходник с AVIF/WebP-текстурой (Z167-n21): НЕ перекодируем (JPEG q82 / KTX2 съели бы выигрыш рецепта; gltfpack 0.24 AVIF не читает и молча выкидывает) —
    копия для сайта = сам файл, если не тяжелее порога (`max_bytes`); тяжелее — отказ по весу, как у любой копии. Картинка и сетка уже упакованы рецептом (`upak_kak_nesz`)."""
    from PIL import Image  # noqa: PLC0415
    js, bin_chunk = parse_glb(src)
    GT = _gt()
    texs = js.get("textures") or []
    px = 0
    for t in texs:
        i = GT.istochnik(t)
        raw = image_bytes(js["images"][i], js, bin_chunk) if i is not None and i < len(js.get("images") or []) else None
        if raw:
            px = max(px, Image.open(io.BytesIO(raw)).size[0])
    n = len(src)
    res["tried"].append({"step": "как есть (AVIF/WebP)", "size": px, "simplify": 0, "bytes": n})
    res.update(bytes=n, stats={"images_in": len(js.get("images") or []), "images_out": 1, "px": px, "maps_out": 0, "map_px": 0,
                               "triangles": count_triangles(js), "avif_webp": 1}, how="AVIF/WebP: как есть")
    if n <= rule["max_bytes"]:
        cand = dst[:-4] + ".cand.glb"
        with open(cand, "wb") as fh:
            fh.write(src)
        os.replace(cand, dst)
        res.update(ok=True, kind="")
    return res


def weight_entry(res: dict, rule: dict, sha: str, src: bytes = b"") -> dict:
    """Запись `rt_weight` манифеста: только то, что полезно человеку и сторожу (какие шаги, сколько весило, чем кончилось)."""
    steps = [[t["step"], t.get("bytes"), t.get("skip") or t.get("problems")] for t in res["tried"]]
    e = {"status": "ok" if res["ok"] else "refused", "limit": rule["max_bytes"], "bytes": res["bytes"], "steps": steps}
    if not res["ok"]:
        # glb_sha — первые 16 знаков sha256 ИСХОДНОГО файла, как `mesh-index.json` галереи: по нему галерея не берёт отказанную крашеную модель
        e.update(reason=rule.get("refuse_reason") or "rt_weight_over_limit", sha=sha, rule=rule["fingerprint"], glb_sha=hashlib.sha256(src).hexdigest()[:16])
    return e


def refused_here(entry: dict, suffix: str, sha: str, rule: dict) -> bool:
    """Отказ по весу уже есть для ТОГО ЖЕ исходника и ТОГО ЖЕ правила — заново гонять лестницу (до 4 упаковок) нет смысла."""
    w = entry.get(f"rt_weight{suffix}") or {}
    return w.get("status") == "refused" and w.get("sha") == sha and w.get("rule") == rule["fingerprint"]


def dark_rule(path: str | None = None) -> dict:
    """Правило «тёмная текстура» (`rules/rt-dark.json`, Z60 хвост 22.12): `enabled`, `min_y` (0…0,2), `stub_rgb` (цвет заглушки), `reason`. Числа — ТОЛЬКО в данных."""
    p = path or os.environ.get("RT_DARK_RULES") or os.path.join(RULES, "rt-dark.json")
    r = json.loads(open(p, "rb").read().decode("utf-8"))
    y = r.get("min_y")
    if isinstance(y, bool) or not isinstance(y, (int, float)) or not 0 < y <= 0.2:
        raise ValueError(f"{p}: min_y — число в (0; 0,2] (яркость текстуры 0…1, ниже — модель выкладывается заглушкой)")
    if r.get("enabled") not in (0, 1):
        raise ValueError(f"{p}: enabled — 0 или 1")
    s = r.get("stub_rgb")
    if not (isinstance(s, list) and len(s) == 3 and all(isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1 for v in s)):
        raise ValueError(f"{p}: stub_rgb — три числа 0…1 (цвет заглушки)")
    if not isinstance(r.get("reason"), str) or not r["reason"]:
        raise ValueError(f"{p}: reason — непустая строка (причина в таблице копий)")
    return r


def _gt():
    """Общий модуль текстур GLB (`tools/scout/glb_teksturi.py`, Z167-n21): ОДНО место на весь конвейер — какая картинка стоит под текстурой."""
    scout = os.path.abspath(os.path.dirname(RULES))
    if scout not in sys.path:
        sys.path.insert(0, scout)
    import glb_teksturi as GT  # noqa: PLC0415
    return GT


def texture_source(tex: dict) -> int | None:
    """Индекс картинки текстуры: basisu / AVIF / WebP первыми, иначе `source`."""
    return _gt().istochnik(tex)


def texture_luma(data: bytes) -> float | None:
    """Средняя светлота (L, 0…1) картинок под картой цвета GLB, по числу пикселей. None — измерять нечего (карты цвета нет или картинки не
    читаются PIL: KTX2, битая) — такая модель правилом не затрагивается, её ловят другие сторожа (`copy_problems`)."""
    from PIL import ImageStat
    js, bin_chunk = parse_glb(data)
    imgs, texs = js.get("images") or [], js.get("textures") or []
    used = sorted({((m.get("pbrMetallicRoughness") or {}).get("baseColorTexture") or {}).get("index") for m in js.get("materials") or []} - {None})
    total = weight = 0.0
    for ti in used:
        t = texs[ti] if isinstance(ti, int) and ti < len(texs) else {}
        si = texture_source(t)
        if not isinstance(si, int) or si >= len(imgs):
            continue
        try:
            raw = image_bytes(imgs[si], js, bin_chunk)
            im = Image.open(io.BytesIO(raw)).convert("L") if raw else None
        except Exception:  # noqa: BLE001 — не картинка для PIL: не меряем
            continue
        if im is None:
            continue
        n = im.size[0] * im.size[1]
        total += ImageStat.Stat(im).mean[0] / 255.0 * n
        weight += n
    return total / weight if weight else None


def dark_problem(src: bytes, rule: dict) -> dict | None:
    """Исходник `src` с текстурой темнее `min_y` → запись `rt_dark` для таблицы копий (status stub: модель выложена заглушкой, нужна перекраска); иначе None."""
    if not rule.get("enabled"):
        return None
    try:
        y = texture_luma(src)
    except Exception:  # noqa: BLE001 — исходник не разобрался: это не «тёмная», его ловят другие сторожа
        return None
    if y is None or y >= rule["min_y"]:
        return None
    return {"status": "stub", "reason": rule["reason"], "y": round(y, 4), "min_y": rule["min_y"], "stub_rgb": list(rule["stub_rgb"]),
            "glb_sha": hashlib.sha256(src).hexdigest()[:16],
            "note": "тёмная текстура, нужна перекраска: выложена заглушкой; это пометка, не «брак» (бракует только человек)"}


def stub_source(src: bytes, rgb: list) -> bytes:
    """ЗАГЛУШКА вместо тёмной модели: та же геометрия, из материалов убраны ВСЕ текстуры (цвет, карты материала), цвет — ровный `rgb`. Лишние картинки
    выбрасывает `optimise`/gltfpack при упаковке; подкраска под товар (`tintRgb` сцены) умножает ровный цвет, как у любой модели."""
    js, bin_chunk = parse_glb(src)
    for m in js.get("materials") or []:
        for parent, key in material_refs(m):
            parent.pop(key)
        pbr = m.setdefault("pbrMetallicRoughness", {})
        pbr["baseColorFactor"] = [float(rgb[0]), float(rgb[1]), float(rgb[2]), 1.0]
    js["textures"], js["images"] = [], []
    _gt().snyat_rasshireniya_bez_tekstur(js)        # текстур нет — расширений AVIF/WebP/basisu в extensionsUsed/Required быть не должно
    return write_glb(js, bin_chunk)


def heavy_files(folder: str, rule: dict | None = None) -> list[tuple[str, int]]:
    """Файлы `*.glb` в папке тяжелее порога (publish_rt.sh перед выкладкой: тяжёлое на /rt/ не едет)."""
    lim = (rule or weight_rule())["max_bytes"]
    out = [(f, os.path.getsize(os.path.join(folder, f))) for f in sorted(os.listdir(folder)) if f.endswith(".glb")]
    return [(f, n) for f, n in out if n > lim]


def heavy_in_manifest(manifest: dict, rule: dict | None = None) -> list[tuple[str, str, int]]:
    """Записи таблицы копий с весом выше порога: (id, ключ, байт) — по `size` и `size-lite`."""
    lim = (rule or weight_rule())["max_bytes"]
    return [(m, k, v) for m, e in sorted(manifest.items()) for k, v in e.items()
            if (k == "size" or k == "size-lite") and isinstance(v, int) and v > lim]


def base_role(role) -> str:
    return re.sub(r"\s+\d+$", "", str(role or ""))


def mesh_role(role, strategies: dict | None = None, mesh_strategies: tuple | None = None) -> bool:
    """Нужна ли роли 3D-модель — по канону стратегий ассета (`rules/asset-strategies.json`, Codex q27): стратегии из `mesh_strategies`
    канона (`hunyuan3d`, крашеная `stablegen_painted`) — модель; ковёр и картина — плоскость из вырезки, плед и шторы — спрайт: им
    лёгкая копия модели не нужна (T-20261106-77 Д1/Д3 — вместо особого случая «ковёр» в коде; T-20261120-150/1 — вместо литерала)."""
    if strategies is None:                              # единственный загрузчик канона — `tools/scout/asset_strategy.py`
        sys.path.insert(0, os.path.join(os.path.dirname(RULES)))
        import asset_strategy as AS
        return AS.has_mesh(role)
    return strategies.get(base_role(role), strategies.get("_default")) in (mesh_strategies or ("hunyuan3d",))


def room_type(room_id) -> str:
    """Тип комнаты витрины по её id: `living` → living, `bedroom-1` → bedroom (реестр комнат квартиры, `flat215_demo`)."""
    return re.sub(r"-\d+$", "", str(room_id or "living"))


def profile_roles(t: str) -> list:
    """Роли профиля типа комнаты (`rules/profiles/<тип>.json:roles`); профиля нет — пусто."""
    p = os.path.join(RULES, "profiles", f"{t}.json")
    return list(json.load(open(p, encoding="utf-8")).get("roles") or {}) if os.path.exists(p) else []


def feed_tops(d: dict, rule: dict | None = None, roles_of=profile_roles) -> dict:
    """Сколько первых товаров ленты роли держать с лёгкой копией (T-20261106-77 Д3): по типам комнат витрины — тех, чьи варианты
    есть в данных (`rules/demo-swap.json:rt_feed_top`, 0 — вся лента). Роль комнаты — из профиля её типа и из её вариантов.
    Роль в нескольких комнатах (комод — гостиная и спальня; лента общая) — больший охват. Ничья роль — правило `_default`."""
    r = rule if rule is not None else json.load(open(os.path.join(RULES, "demo-swap.json"), encoding="utf-8"))["rt_feed_top"]
    top = lambda t: int(r.get(t, r["_default"]))  # noqa: E731
    wider = lambda a, b: 0 if 0 in (a, b) else max(a, b)  # noqa: E731
    roles: dict = {}
    for v in d.get("variants") or []:
        t = room_type(v.get("room_id"))
        roles.setdefault(t, set(map(base_role, roles_of(t))))
        roles[t].update(base_role(it.get("role")) for it in v.get("items") or [])
    out: dict = {}
    for t, rs in roles.items():
        for b in rs:
            out[b] = top(t) if b not in out else wider(top(t), out[b])
    # ключ ленты комнаты «bedroom:кровать» (`demo_bedroom.room_key`, T-77/2) — правило своего типа комнаты; голый — как раньше
    return {b: top(b.rpartition(":")[0]) if ":" in b else out.get(base_role(b), top("_default")) for b in (d.get("feeds") or {})}


def demo_ids(path: str, feed_top: int | None = None, rule: dict | None = None,
             strategies: dict | None = None) -> tuple[list[str], list[str]]:
    """Модели демо: (варианты всех комнат витрины, кандидаты лент замен). Сколько кандидатов ленты — `feed_top` (число, 0 — вся
    лента) или, по умолчанию, правило по комнатам (`feed_tops`). Заглушки с «:» — не модели."""
    d = json.load(open(os.path.expanduser(path), encoding="utf-8"))
    mid = lambda x: (x.get("msid") or x.get("sid") or "") if isinstance(x, dict) else ""  # noqa: E731
    # МЯГКОЕ БЕЗ МОДЕЛИ (demo-24): подушки, шторы, плед — в списке и на фото нейросети, в 3D их нет и меша у них нет;
    # без этого ворота требовали копии несуществующих моделей и останавливали публикацию (23.10)
    soft = set(((d.get("rules") or {}).get("soft_roles")) or [])
    is_soft = lambda r: base_role(r) in soft  # noqa: E731
    model = lambda r: mesh_role(r, strategies) and not is_soft(r)  # noqa: E731
    var: list[str] = []
    for v in d.get("variants") or []:
        for it in v.get("items") or []:
            if not model(it.get("role")):
                continue                                # ковёр — плоскость из фото на полу, 3D-модели у него нет
            m = mid(it.get("sku") or {})
            if m and ":" not in m and m not in var:
                var.append(m)
    for v in d.get("variants") or []:                   # декор тоже на сцене (ваза на столике)
        for x in v.get("decor") or []:
            # «только в списке» (лампа спальни, T-77/2) — в 3D нет; роль без 3D-модели по канону стратегий (картина —
            # плоскость, T-20261112-26) — копия не нужна, как у items (T-20261112-44: иначе ворота ждали 31 картину → 404)
            if not model(x.get("role")) or x.get("list_only"):
                continue
            m = mid(x.get("sku") or {})
            if m and ":" not in m and m not in var:
                var.append(m)
    tops = feed_tops(d, rule) if feed_top is None else {}
    feed: list[str] = []
    for role, lst in (d.get("feeds") or {}).items():
        if not model(role.rpartition(":")[2]):         # «bedroom:ковёр» — роль после двоеточия (ковёр — плоскость, не модель)
            continue
        n = tops.get(base_role(role), 0) if feed_top is None else feed_top
        for x in [mid(f) for f in lst][:n or None]:
            if x and ":" not in x and x not in var and x not in feed:
                feed.append(x)
    return var, feed


def mesh_ids_from(path: str) -> list[str]:
    payload = json.load(open(path, encoding="utf-8"))
    ids: list[str] = []
    for o in payload.get("options", []):
        asset = o.get("asset") or {}
        if asset.get("kind") == "mesh" and asset.get("meshId"):
            ids.append(asset["meshId"])
    return sorted(set(ids))


def main() -> int:
    ap = argparse.ArgumentParser(description="лёгкие runtime-модели для 3D-конфигуратора")
    ap.add_argument("--ids-from", default="data/flat3d/furniture.json")
    ap.add_argument("--id", action="append", default=[])
    ap.add_argument("--out", default=os.path.expanduser("~/scout-scenes/flat3d-rt"))
    ap.add_argument("--size", type=int, default=None, help="сторона текстуры; по умолчанию — rules/rt-weight.json:texture.size (-lite для телефона задаёт свою, 512)")
    ap.add_argument("--quality", type=int, default=None, help="JPEG-качество до KTX2; по умолчанию — rules/rt-weight.json:texture.quality")
    ap.add_argument("--suffix", default="")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--manifest", default="data/flat3d/runtime-meshes.json")
    ap.add_argument("--simplify", type=float, default=0.0, help="доля оставляемых треугольников, напр. 0.6")
    ap.add_argument("--no-ktx2", action="store_true", help="оставить JPEG вместо KTX2")
    ap.add_argument("--ids-from-demo", default="", help="demo-data.json: модели вариантов всех комнат + кандидаты лент")
    ap.add_argument("--feed-top", type=int, default=None,
                    help="сколько кандидатов каждой ленты (0 — вся); по умолчанию — по комнатам, rules/demo-swap.json:rt_feed_top")
    ap.add_argument("--check", action="store_true", help="только проверить наличие и свежесть (код 1 — нет/устарело у вариантов)")
    ap.add_argument("--check-weight", action="store_true",
                    help="только проверить вес: все копии таблицы --manifest не тяжелее порога rules/rt-weight.json (код 1 — есть тяжелее; П-4)")
    ap.add_argument("--heavy-in", default="", help="папка с копиями: перечислить файлы тяжелее порога (код 1 — есть); зовёт publish_rt.sh")
    a = ap.parse_args()
    rule = weight_rule()
    dark = dark_rule()
    a.size = rule["texture"]["size"] if a.size is None else a.size
    a.quality = rule["texture"]["quality"] if a.quality is None else a.quality
    if a.heavy_in:
        bad = heavy_files(os.path.expanduser(a.heavy_in), rule)
        for f, n in bad[:50]:
            print(f"  тяжелее порога: {f} {n/1e6:.2f} МБ")
        print(f"вес копий в {a.heavy_in}: тяжелее порога {rule['max_bytes']/1e6:.2f} МБ — {len(bad)}")
        return 1 if bad else 0
    if a.check_weight:
        try:
            meshes = json.load(open(os.path.expanduser(a.manifest), encoding="utf-8")).get("meshes", {})
        except (OSError, ValueError) as e:
            print(f"WARN:rt_weight: таблица копий не читается ({a.manifest}: {str(e)[:80]}) — вес не проверен")
            return 1
        bad = heavy_in_manifest(meshes, rule)
        refused = [m for m, e in sorted(meshes.items()) for k, w in e.items() if k.startswith("rt_weight") and isinstance(w, dict) and w.get("status") == "refused"]
        print(f"вес копий: в таблице {len(meshes)} моделей, тяжелее порога {rule['max_bytes']/1e6:.2f} МБ — {len(bad)}, отказов лестницы — {len(refused)}")
        if bad or refused:
            print(f"WARN:rt_weight: копии тяжелее порога {rule['max_bytes']/1e6:.2f} МБ — {len(bad)}, отказ по весу — {len(refused)}: "
                  f"{' '.join([f'{m}{k[4:]}={v/1e6:.1f}МБ' for m, k, v in bad[:4]] + refused[:4])}")
        return 1 if bad or refused else 0

    var_ids: list[str] = []
    if a.ids_from_demo:
        var_ids, feed_ids = demo_ids(a.ids_from_demo, a.feed_top)
        ids = a.id or (var_ids + feed_ids)
    else:
        ids = a.id or mesh_ids_from(a.ids_from)
    os.makedirs(a.out, exist_ok=True)
    manifest: dict[str, dict] = {}
    if os.path.exists(a.manifest):
        try:
            manifest = json.load(open(a.manifest, encoding="utf-8")).get("meshes", {})
        except Exception:  # noqa: BLE001
            manifest = {}

    sha_key = f"src_sha{a.suffix or ''}"
    recipe = f"size={a.size};q={a.quality};simplify={a.simplify};ktx2={not a.no_ktx2};{gltfpack_version()};{GUARD_VERSION}"
    if a.check:
        bad_var, bad_feed = [], []
        for mid in ids:
            dst = os.path.join(a.out, f"{mid}{a.suffix}.glb")
            try:
                # свежая = того же исходника И цела (T-15: битая текстура с верным отпечатком — тоже «нет копии»)
                fresh = (os.path.exists(dst) and manifest.get(mid, {}).get(sha_key) == src_sha(*_src_recipe(fetch_source(mid), recipe, rule))
                         and os.path.getsize(dst) <= rule["max_bytes"]       # П-4: копия тяжелее порога — несвежая (собрать по лестнице)
                         and not copy_problems(dst, expect_texture=False))
            except Exception:  # noqa: BLE001 — исходник недоступен: копию не проверить, считаем несвежей
                fresh = False
            if not fresh:
                (bad_var if mid in var_ids else bad_feed).append(mid)
        print(f"лёгкие копии{a.suffix or ''}: проверено {len(ids)}, нет или устарели — варианты {len(bad_var)}, ленты {len(bad_feed)}")
        dark_ids = [m for m in ids if (manifest.get(m, {}).get(f"rt_dark{a.suffix or ''}") or {}).get("status") == "stub"]
        if dark_ids:       # Z60: тёмные выложены заглушкой — публикацию не останавливаем, список — в сводку
            print(f"WARN:rt_dark: тёмная текстура, нужна перекраска — {len(dark_ids)} из {len(ids)} выложены заглушкой — {' '.join(dark_ids)}")
        for m in bad_var[:20]:
            print(f"  вариант: {m}")
        return 1 if bad_var else 0

    ok = fail = skip = 0
    bad_tex: list[str] = []        # копия с битой текстурой не записана (T-20261107-15) — отказ и WARN в сводку
    fallback: list[str] = []       # KTX2 не вышел — копия с JPEG (сигнал: /tmp под квотой)
    healed: list[str] = []         # прежняя копия того же исходника была битой — пересобрана
    stubbed: list[str] = []        # тёмная текстура (rt-dark.json) — выложена заглушкой, нужна перекраска (Z60 хвост)
    bad_weight: list[str] = []     # лестница веса кончилась, копия тяжелее порога — не записана (П-4), WARN:rt_weight
    healed_w: list[str] = []       # копия собрана не с первого шага лестницы (облегчена: 512 / упрощение)
    t0 = time.time()
    for i, mid in enumerate(ids, 1):
        dst = os.path.join(a.out, f"{mid}{a.suffix}.glb")
        try:
            src = fetch_source(mid)
            dkey = f"rt_dark{a.suffix or ''}"
            dk = dark_problem(src, dark)             # Z60: тёмная текстура → вместо модели заглушка, публикация идёт дальше (sha — по настоящему исходнику)
            sha = src_sha(*_src_recipe(src, recipe, rule))
            # ПРОПУСК — ТОЛЬКО ДЛЯ КОПИИ ТОГО ЖЕ ИСХОДНИКА (demo-01 п.5): по одному факту существования файла
            # перегенерированная модель навсегда оставалась бы со старой копией. И только ЦЕЛОЙ копии (T-15): битая ночью
            # 07.11 копия числилась в таблице с верным отпечатком и пропускалась бы вечно
            # Запасная JPEG-копия (KTX2 не вышел) свежа для ворот, но в следующий прогон пробуем KTX2 снова
            jpeg_key = f"jpeg{a.suffix or ''}"
            wkey = f"rt_weight{a.suffix or ''}"
            if not a.force and refused_here(manifest.get(mid, {}), a.suffix or "", sha, rule):
                fail += 1                                       # отказ по весу для ТОГО ЖЕ исходника и правила — лестницу заново не гоняем
                bad_weight.append(mid)
                continue
            if os.path.exists(dst) and not a.force and manifest.get(mid, {}).get(sha_key) == sha:
                if copy_problems(dst, expect_texture=False):
                    healed.append(mid)
                elif os.path.getsize(dst) > rule["max_bytes"]:
                    pass                                        # П-4: прежняя копия тяжелее (порог ужесточили) — пересобрать по лестнице
                elif dk and (manifest[mid].get(dkey) or {}).get("glb_sha") != dk["glb_sha"]:
                    pass                                        # Z60: копия собрана до правила (с тёмной текстурой) — пересобрать заглушкой
                elif not dk and manifest[mid].get(dkey):
                    pass                                        # Z60: текстура не тёмная (перекрасили / правило выключено), а копия — заглушка: пересобрать обычной
                elif a.no_ktx2 or not manifest[mid].get(jpeg_key):
                    skip += 1
                    continue
            res = build_light(stub_source(src, dk["stub_rgb"]) if dk else src, dst, a.size, a.quality, a.simplify, not a.no_ktx2, rule)
            packed, how, probs, stats = res["packed"], res["how"], res["probs"], res["stats"]
            if res["kind"] == "weight":
                # ЛЕСТНИЦА КОНЧИЛАСЬ, А КОПИЯ ТЯЖЕЛЕЕ ПОРОГА: копии нет (кандидат убран), причина — в манифест, демо с такой моделью не
                # публикуется (ворота `--check`: нет свежей копии у модели варианта). Прежний файл на /rt/ не трогаем
                fail += 1
                bad_weight.append(mid)
                entry = manifest.get(mid, {})
                for k in (f"size{a.suffix or ''}", sha_key, jpeg_key):
                    entry.pop(k, None)
                entry[wkey] = weight_entry(res, rule, sha, src)
                manifest[mid] = entry
                steps = "; ".join(f"{t['step']}={t['bytes']/1e6:.2f}" if t.get("bytes") else f"{t['step']}: {t.get('skip')}" for t in res["tried"])
                print(f"[{i}/{len(ids)}] {mid}: ОТКАЗ — {rule.get('refuse_reason', 'rt_weight_over_limit')}: после лестницы "
                      f"{res['bytes']/1e6:.2f} МБ > {rule['max_bytes']/1e6:.2f} МБ ({steps})", file=sys.stderr)
                continue
            if probs:
                # КОПИЮ НЕ ПИШЕМ: битая прежняя тоже уходит из таблицы и с диска — сцена возьмёт исходник (`meshUrl`), а не белое
                fail += 1
                bad_tex.append(mid)
                if os.path.exists(dst) and copy_problems(dst, expect_texture=False):
                    os.remove(dst)
                    for k in (f"size{a.suffix or ''}", sha_key, jpeg_key):
                        manifest.get(mid, {}).pop(k, None)
                print(f"[{i}/{len(ids)}] {mid}: ОТКАЗ — битая текстура, копия не записана ({'; '.join(probs)[:160]})",
                      file=sys.stderr)
                continue
            if not a.no_ktx2 and how != "KTX2" and not stats.get("avif_webp"):     # AVIF/WebP как есть — не «KTX2 не вышел»
                fallback.append(mid)
            size = os.path.getsize(dst)
            entry = manifest.get(mid, {})
            entry[f"size{a.suffix or ''}"] = size
            entry["source_bytes"] = len(src)
            entry[sha_key] = sha
            entry[f"texture_px{a.suffix or ''}"] = stats["px"]
            entry["triangles"] = stats["triangles"]
            entry["packed"] = packed
            if dk:
                entry[dkey] = dk                                 # пометка: тёмная текстура, выложена заглушкой, нужна перекраска
                stubbed.append(mid)
                print(f"[{i}/{len(ids)}] {mid}: тёмная текстура {dk['y']*100:.2f} % < {dk['min_y']*100:g} % — заглушка (нужна перекраска; не «брак»)", file=sys.stderr)
            else:
                entry.pop(dkey, None)                            # текстура не тёмная (перекрасили) — пометка снята
            if len(res["tried"]) > 1:
                entry[wkey] = weight_entry(res, rule, sha)      # лестница шагала: какие шаги и что весили (первый шаг прошёл — записи нет)
                healed_w.append(mid)
            else:
                entry.pop(wkey, None)
            if fallback and fallback[-1] == mid:
                entry[jpeg_key] = True
            else:
                entry.pop(jpeg_key, None)
            manifest[mid] = entry
            ok += 1
            print(f"[{i}/{len(ids)}] {mid}: {len(src)/1e6:.2f} → {size/1e6:.2f} МБ")
        except Exception as exc:  # noqa: BLE001 — счётчик отказов обязателен, молчать нельзя
            fail += 1
            print(f"[{i}/{len(ids)}] {mid}: ОШИБКА {exc}", file=sys.stderr)

    os.makedirs(os.path.dirname(os.path.abspath(a.manifest)), exist_ok=True)
    with open(a.manifest, "w", encoding="utf-8") as fh:
        json.dump(
            {
                "_about": "Вес runtime-моделей. Собрано tools/assets/runtime_mesh.py.",
                "baseUrl": "/rt/",
                "meshes": manifest,
            },
            fh,
            ensure_ascii=False,
            indent=1,
        )
        fh.write("\n")
    total_src = sum(m.get("source_bytes", 0) for m in manifest.values())
    total_out = sum(m.get("size", 0) for m in manifest.values())
    print(
        f"\nготово: {ok}, пропущено: {skip}, отказов: {fail} (битая текстура {len(bad_tex)}, вес {len(bad_weight)}), без KTX2 {len(fallback)}, "
        f"пересобрано битых {len(healed)}, {time.time()-t0:.0f} с\n"
        f"вес: {total_src/1e6:.0f} → {total_out/1e6:.0f} МБ"
    )
    # строки WARN — в сводку ночи (контракт `refresh_daily.sh:step`), последними: `demo_rt.sh` берёт хвост вывода
    tag = a.suffix or ""
    if bad_weight:
        print(f"WARN:rt_weight: лёгкие копии{tag}: {len(bad_weight)} не легче порога {rule['max_bytes']/1e6:.2f} МБ даже после лестницы — "
              f"не записаны, демо с ними не публикуется — {' '.join(bad_weight[:4])}")
    if healed_w:
        print(f"WARN:rt_weight_ladder: лёгкие копии{tag}: {len(healed_w)} собраны облегчённо (не с первого шага лестницы) — {' '.join(healed_w[:4])}")
    if stubbed:
        print(f"WARN:rt_dark: лёгкие копии{tag}: тёмная текстура, нужна перекраска — {len(stubbed)} выложены заглушкой, публикация идёт дальше — {' '.join(stubbed)}")
    if bad_tex:
        print(f"WARN:rt_texture: лёгкие копии{tag}: {len(bad_tex)} с битой текстурой не записаны (сцена берёт исходник) — "
              f"{' '.join(bad_tex[:4])}; причина обычно квота /tmp у gltfpack")
    if fallback:
        print(f"WARN:rt_ktx2: лёгкие копии{tag}: {len(fallback)} без KTX2 (JPEG) — gltfpack не сжал текстуру, проверь /tmp "
              f"(gltfpack пишет туда жёстко) — {' '.join(fallback[:4])}")
    return 1 if fail and not ok else 0


if __name__ == "__main__":
    raise SystemExit(main())
