"""Текстуры GLB в форматах EXT_texture_avif / EXT_texture_webp (Z167-n21; рецепт Astra `T-20261227-astra-salad/otvet-polaya/otvet.md` §4–5).

ОДНО место, где сказано, КАКАЯ картинка стоит под текстурой GLB и чем её читать, для всех мест конвейера: `scene_artifacts.glb_textures` (ночной сторож),
`runtime_mesh.texture_luma` / `optimise` (копии для сайта), `konveyer/shag_upak.color_images` (SSIM упаковки), `mesh_render` (служба фото).

Браузер (three.js GLTFLoader) читает AVIF/WebP сам; наши питоновские загрузчики (trimesh в службе фото) — нет. Поэтому:
  • `istochnik(tex)` — индекс картинки текстуры с учётом расширений (раньше смотрели только `KHR_texture_basisu` и `source`);
  • `sovmestnaya_kopiya(glb)` — копия GLB, где AVIF/WebP перекодированы в PNG (для trimesh/службы фото); исходный файл не трогается;
  • `s_kartinkoj(glb, raw, rasshirenie)` — GLB с одной цветовой картинкой, заменённой на `raw` (AVIF/WebP/JPEG/PNG), по правилам расширений.
Только стандартная библиотека + PIL (лениво); без ID и без чисел качества — качество кодека задаёт вызывающий.
"""
from __future__ import annotations

import base64
import io
import json
import struct

AVIF, WEBP, BASISU = 'EXT_texture_avif', 'EXT_texture_webp', 'KHR_texture_basisu'
RASSHIRENIYA = (BASISU, AVIF, WEBP)                # порядок: что стоит над запасной `source`
NASHI = (AVIF, WEBP)                               # форматы, которые умеет открыть PIL (KTX2 — нет)
MIME = {AVIF: 'image/avif', WEBP: 'image/webp'}
_MAGIC_GLB = 0x46546C67


def istochnik(tex: dict) -> int | None:
    """Индекс картинки текстуры: расширение (basisu / avif / webp) первым, иначе обычный `source`. Нет картинки — None."""
    ext = (tex or {}).get('extensions') or {}
    for name in RASSHIRENIYA:
        s = (ext.get(name) or {}).get('source')
        if isinstance(s, int) and not isinstance(s, bool):
            return s
    s = (tex or {}).get('source')
    return s if isinstance(s, int) and not isinstance(s, bool) else None


def rasshirenie_tekstury(tex: dict) -> str | None:
    """Какое из расширений AVIF/WebP стоит у текстуры (None — обычная или KTX2)."""
    ext = (tex or {}).get('extensions') or {}
    for name in NASHI:
        if isinstance((ext.get(name) or {}).get('source'), int):
            return name
    return None


def perenumerovat(tex: dict, remap: dict) -> dict:
    """Копия текстуры с новыми индексами картинок (`remap` старый → новый): и обычный `source`, и `source` в расширениях basisu/avif/webp. Остальное то же."""
    t = {**tex}
    if isinstance(t.get('source'), int) and t['source'] in remap:
        t['source'] = remap[t['source']]
    ext = dict(t.get('extensions') or {})
    for name in RASSHIRENIYA:
        s = (ext.get(name) or {}).get('source')
        if isinstance(s, int) and s in remap:
            ext[name] = {**ext[name], 'source': remap[s]}
    if ext:
        t['extensions'] = ext
    return t


def format_po_bajtam(raw: bytes) -> str:
    """'avif' | 'webp' | 'png' | 'jpeg' | 'ktx2' | '' по подписи файла (не по mimeType: он может врать)."""
    if raw[4:12] in (b'ftypavif', b'ftypavis'):
        return 'avif'
    if raw[:4] == b'RIFF' and raw[8:12] == b'WEBP':
        return 'webp'
    if raw[:8] == b'\x89PNG\r\n\x1a\n':
        return 'png'
    if raw[:3] == b'\xff\xd8\xff':
        return 'jpeg'
    if raw[:12] == b'\xabKTX 20\xbb\r\n\x1a\n':
        return 'ktx2'
    return ''


# ——— разбор и сборка GLB (свои, чтобы модуль не тянул ни tools/assets, ни trimesh) ———

def razobrat(data: bytes) -> tuple[dict, bytes]:
    magic, _v, _l = struct.unpack_from('<III', data, 0)
    if magic != _MAGIC_GLB:
        raise ValueError('не GLB')
    off, js, binb = 12, None, b''
    while off + 8 <= len(data):
        ln, ct = struct.unpack_from('<II', data, off)
        body = data[off + 8: off + 8 + ln]
        if ct == 0x4E4F534A:
            js = json.loads(body.decode('utf-8'))
        elif ct == 0x004E4942:
            binb = body
        off += 8 + ln + ((4 - ln % 4) % 4)
    if js is None:
        raise ValueError('в GLB нет JSON-чанка')
    return js, binb


def sobrat(js: dict, binb: bytes) -> bytes:
    jb = json.dumps(js, separators=(',', ':')).encode('utf-8')
    jb += b' ' * ((4 - len(jb) % 4) % 4)
    binb = binb + b'\x00' * ((4 - len(binb) % 4) % 4)
    total = 12 + 8 + len(jb) + (8 + len(binb) if binb else 0)
    out = struct.pack('<III', _MAGIC_GLB, 2, total) + struct.pack('<II', len(jb), 0x4E4F534A) + jb
    if binb:
        out += struct.pack('<II', len(binb), 0x004E4942) + binb
    return out


def bajty_kartinki(img: dict, js: dict, binb: bytes) -> bytes | None:
    """Байты картинки GLB: из бинарного чанка или data-URI; внешний файл / нет картинки — None."""
    uri = str(img.get('uri') or '')
    if uri.startswith('data:'):
        head, _, body = uri.partition(',')
        return base64.b64decode(body) if head.endswith(';base64') else body.encode('latin-1')
    if 'bufferView' in img:
        bv = js['bufferViews'][img['bufferView']]
        s = int(bv.get('byteOffset') or 0)
        return binb[s: s + int(bv['byteLength'])]
    return None


def _dobavit_kartinku(js: dict, binb: bytearray, raw: bytes, mime: str) -> int:
    """Кладёт `raw` в конец бинарного чанка новым bufferView и новой записью images; → индекс картинки. Чужие смещения не двигаются (meshopt-вид цел)."""
    off = len(binb)
    binb += b'\x00' * ((4 - off % 4) % 4)
    off = len(binb)
    binb += raw
    js.setdefault('bufferViews', []).append({'buffer': 0, 'byteOffset': off, 'byteLength': len(raw)})
    js.setdefault('images', []).append({'bufferView': len(js['bufferViews']) - 1, 'mimeType': mime})
    if js.get('buffers'):
        js['buffers'][0]['byteLength'] = len(binb)
        js['buffers'][0].pop('uri', None)
    return len(js['images']) - 1


def _gde_dannye(bv: dict) -> tuple[int, int, int]:
    """(буфер, смещение, длина) РЕАЛЬНЫХ байт bufferView: у meshopt-вида они в расширении (само bufferView смотрит в пустой запасной буфер)."""
    e = (bv.get('extensions') or {}).get('EXT_meshopt_compression')
    if e:
        return int(e.get('buffer', 0)), int(e.get('byteOffset') or 0), int(e['byteLength'])
    return int(bv.get('buffer', 0)), int(bv.get('byteOffset') or 0), int(bv['byteLength'])


def perepakovat(js: dict, binb: bytes, zamena: dict | None = None) -> bytes:
    """Новый бинарный чанк: байты каждого bufferView буфера 0 по порядку смещений, выравнивание 4; `zamena` {индекс bufferView: новые байты}. Смещения (и
    `EXT_meshopt_compression.byteOffset`) и длины в `js` пересчитываются, не покрытые ничем байты (старая картинка) отбрасываются. Нужно, когда картинку меняют в уже
    упакованном GLB (рецепт Astra §5.4): прежняя `swap_texture` рассчитана на GLB с одним буфером и без meshopt."""
    zamena = zamena or {}
    views = js.get('bufferViews') or []
    byli = sorted((i for i, bv in enumerate(views) if _gde_dannye(bv)[0] == 0), key=lambda i: _gde_dannye(views[i])[1])
    out = bytearray()
    for i in byli:
        bv = views[i]
        _b, off, ln = _gde_dannye(bv)
        data = zamena[i] if i in zamena else binb[off: off + ln]
        out += b'\x00' * ((4 - len(out) % 4) % 4)
        e = (bv.get('extensions') or {}).get('EXT_meshopt_compression')
        if e:
            e['byteOffset'], e['byteLength'] = len(out), len(data)
        else:
            bv['byteOffset'], bv['byteLength'] = len(out), len(data)
        out += data
    if js.get('buffers'):
        js['buffers'][0]['byteLength'] = len(out)
        js['buffers'][0].pop('uri', None)
    return bytes(out)


def _snyat_rasshirenie(js: dict, names: tuple) -> None:
    """Расширение уходит из extensionsUsed/Required, только если его не использует ни одна текстура."""
    zhivye = {n for t in js.get('textures') or [] for n in (t.get('extensions') or {})}
    snyat = {n for n in names if n not in zhivye}
    for key in ('extensionsUsed', 'extensionsRequired'):
        if key in js:
            js[key] = [e for e in js[key] if e not in snyat]
            if not js[key]:
                js.pop(key)


def est_avif_webp(js: dict) -> bool:
    """Есть ли ЖИВАЯ текстура в AVIF/WebP (по самим текстурам, не по спискам расширений: заглушка без текстур со старым extensionsRequired — не AVIF-модель)."""
    return any(set(t.get('extensions') or ()) & set(NASHI) for t in js.get('textures') or [])


def zayavleno_avif_webp(js: dict) -> bool:
    """AVIF/WebP заявлено в extensionsUsed/Required (даже если текстур уже нет) — совместимая копия такие объявления чистит."""
    return bool(set(js.get('extensionsUsed') or []) & set(NASHI)) or bool(set(js.get('extensionsRequired') or []) & set(NASHI))


def snyat_rasshireniya_bez_tekstur(js: dict) -> None:
    """После правки текстур: AVIF/WebP/basisu, которых не использует ни одна текстура, — из extensionsUsed/Required."""
    _snyat_rasshirenie(js, (BASISU, *NASHI))


def sovmestnaya_kopiya(data: bytes) -> bytes:
    """GLB, который читает любой загрузчик: картинки текстур в AVIF/WebP декодированы PIL и положены в PNG, у текстуры — обычный `source`, расширения AVIF/WebP убраны
    из текстур и из extensionsUsed/Required. Нет таких текстур — те же байты (объект тот же). Исходный GLB не меняется; для службы фото (`mesh_render.chitaemyj`)."""
    js, binb0 = razobrat(data)
    texs = js.get('textures') or []
    todo = [t for t in texs if rasshirenie_tekstury(t)]
    if not todo and not zayavleno_avif_webp(js):
        return data
    from PIL import Image
    binb, sdelano = bytearray(binb0), {}
    for t in todo:
        name = rasshirenie_tekstury(t)
        src = t['extensions'][name]['source']
        if src not in sdelano:
            img = (js.get('images') or [])[src]
            raw = bajty_kartinki(img, js, bytes(binb))
            if not raw:
                raise ValueError(f'картинка {src} ({name}) не читается: нет байтов (внешний файл?)')
            buf = io.BytesIO()
            Image.open(io.BytesIO(raw)).convert('RGBA' if _est_alfa(raw) else 'RGB').save(buf, 'PNG')
            sdelano[src] = _dobavit_kartinku(js, binb, buf.getvalue(), 'image/png')
        t['source'] = sdelano[src]
        t['extensions'].pop(name)
        if not t['extensions']:
            t.pop('extensions')
    _snyat_rasshirenie(js, NASHI)
    return sobrat(js, bytes(binb))


def _est_alfa(raw: bytes) -> bool:
    from PIL import Image
    with Image.open(io.BytesIO(raw)) as im:
        return im.mode in ('RGBA', 'LA', 'PA') or 'transparency' in im.info


# Карты материала: цветовые (sRGB) и линейные (данные). Рецепт Astra § 9 (план ночи 27→28.12): normal и MR (и прочие карты данных) — пока PNG, AVIF/WebP — только цветовым
# (альбедо, sheenColor, emissive, specularColor): сжатие с потерями портит направления нормалей и пары «шероховатость/металл».
CVETOVYE_KARTY = ('baseColorTexture', 'emissiveTexture', 'sheenColorTexture', 'specularColorTexture', 'diffuseTexture')


def roli_tekstury(js: dict, tekstura: int) -> set:
    """Имена полей материалов (`baseColorTexture`, `normalTexture`, `metallicRoughnessTexture`, `sheenColorTexture` …), которые ссылаются на текстуру `tekstura`."""
    out = set()

    def hod(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k.endswith('Texture') and isinstance(v, dict) and v.get('index') == tekstura:
                    out.add(k)
                else:
                    hod(v)
        elif isinstance(node, list):
            for v in node:
                hod(v)
    hod(js.get('materials') or [])
    return out


def s_kartinkoj(data: bytes, raw: bytes, rasshirenie: str | None = None, tekstura: int | None = None, linejnaya: bool = False) -> bytes:
    """GLB, у которого цветовая картинка (`baseColorTexture` материала 0, либо текстура `tekstura`) заменена на `raw`.
    `rasshirenie` — 'EXT_texture_avif' | 'EXT_texture_webp' | None (обычная PNG/JPEG в `source`). Для AVIF/WebP: `source` у текстуры убирается, расширение
    пишется в extensionsUsed и extensionsRequired (запасной картинки нет — рецепт Astra §5.5), mimeType по расширению. Старая картинка остаётся в бинарном чанке
    брошенной (смещения чужих bufferView не двигаются: meshopt-упаковка и KHR_texture_transform целы)."""
    if rasshirenie not in (None, *NASHI):
        raise ValueError(f'расширение {rasshirenie}: ждали {NASHI} или None')
    js, binb0 = razobrat(data)
    if tekstura is None:
        pbr = ((js.get('materials') or [{}])[0].get('pbrMetallicRoughness') or {})
        tekstura = (pbr.get('baseColorTexture') or {}).get('index')
    texs = js.get('textures') or []
    if not isinstance(tekstura, int) or tekstura >= len(texs):
        raise ValueError('в GLB нет цветовой текстуры, картинку менять не на чем')
    nelinejnye = sorted(r for r in roli_tekstury(js, tekstura) if r not in CVETOVYE_KARTY)
    if rasshirenie and nelinejnye and not linejnaya:
        raise ValueError(f'текстура {tekstura} — карта данных ({", ".join(nelinejnye)}): AVIF/WebP с потерями ей не кладём (PNG; явно — linejnaya=True)')
    fmt = format_po_bajtam(raw)
    ozhid = {AVIF: 'avif', WEBP: 'webp'}.get(rasshirenie)
    if ozhid and fmt != ozhid:
        raise ValueError(f'байты — {fmt or "неизвестно что"}, а расширение {rasshirenie}')
    if not ozhid and fmt not in ('png', 'jpeg'):
        raise ValueError(f'без расширения кладём только PNG/JPEG, получили {fmt or "неизвестно что"}')
    binb = bytearray(binb0)
    mime = MIME[rasshirenie] if rasshirenie else f'image/{fmt}'
    t = texs[tekstura]
    old = istochnik(t)
    imgs = js.get('images') or []
    obshchaya = any(i != tekstura and istochnik(t2) == old for i, t2 in enumerate(texs))          # ту же картинку читает другая текстура — на месте не меняем (у неё нет расширения)
    if isinstance(old, int) and old < len(imgs) and 'bufferView' in imgs[old] and not obshchaya:
        idx = old                                           # картинка лежит в бинарном чанке — меняем её байты НА МЕСТЕ, чанк пересобирается без старой (вес падает)
        imgs[idx].pop('uri', None)
        imgs[idx]['mimeType'] = mime
        binb = bytearray(perepakovat(js, bytes(binb), {imgs[idx]['bufferView']: raw}))
    else:
        idx = _dobavit_kartinku(js, binb, raw, mime)
    ext = t.setdefault('extensions', {})
    for name in RASSHIRENIYA:
        ext.pop(name, None)
    if rasshirenie:
        t.pop('source', None)
        ext[rasshirenie] = {'source': idx}
        for key in ('extensionsUsed', 'extensionsRequired'):
            if rasshirenie not in js.setdefault(key, []):
                js[key].append(rasshirenie)
    else:
        t['source'] = idx
        _snyat_rasshirenie(js, (BASISU, *NASHI))
    if not ext:
        t.pop('extensions')
    return sobrat(js, bytes(binb))
