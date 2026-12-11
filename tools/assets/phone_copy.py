#!/usr/bin/env python3
"""Версия модели для телефона (T-20261211-szhatie; слова владельца TG 5211–5213; решение директора: 150 тыс. граней, KTX2 2048).

Шаг конвейера ПОСЛЕ сжатия (`glb_slim.py`): из готовой основной модели делает вторую рядом — ≤ `max_triangles` граней, текстура KTX2.
Основной файл НЕ меняется ни на байт (читаем, пишем только `<имя>-tel.glb`). Модель уже ≤ `max_triangles` граней — второй не нужна,
телефон берёт основную. Все числа — `tools/scout/rules/rt-phone.json` (в коде их нет), правило общее, без артикулов.

ПРОВЕРКА ЗАЩИТЫ (всегда): граней ≤ предела · габариты (мин/макс по каждой оси) совпадают с основной ≤ `bbox_rel` · число частей (примитивов) и
материалов то же · вес не больше основной · текстуры читаются (подпись KTX2, `runtime_mesh.copy_problems`). Не прошла — копия НЕ остаётся,
телефон берёт основную, причина — строкой в ответе (`reason`) и в журнале.

  phone_copy.py <основная.glb> [--json]   → пишет <основная>-tel.glb (если нужна и прошла проверку); код 0 — шаг отработал (даже если телефон берёт основную);
                                            код 2 — вход не разобрать
Из кода: `make(main_path)` → {'used': 'phone'|'main', 'path': что отдавать телефону, 'reason': строка, 'rows': [...], ...}; сбой шага никогда не роняет сборку основной.
"""
import contextlib
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import runtime_mesh as RM  # noqa: E402

RULE_PATH = os.path.join(HERE, '..', 'scout', 'rules', 'rt-phone.json')
SAFETY = 0.97        # запас к цели граней: gltfpack попадает в долю ±1 %, а предел жёсткий


def rule(path: str | None = None) -> dict:
    """Правило телефона — `rt-phone.json` (путь можно подменить `RT_PHONE_RULES`: пробы и тесты)."""
    p = path or os.environ.get('RT_PHONE_RULES') or RULE_PATH
    r = json.loads(open(p, 'rb').read().decode('utf-8'))
    for k in ('max_triangles', 'texture_side'):
        if not isinstance(r.get(k), int) or r[k] <= 0:
            raise ValueError(f'rt-phone.json: {k} — положительное целое')
    if not isinstance(r.get('bbox_rel'), (int, float)) or not 0 < r['bbox_rel'] < 1:
        raise ValueError('rt-phone.json: bbox_rel — число между 0 и 1')
    if not r.get('simplify_errors') or not str(r.get('suffix') or ''):
        raise ValueError('rt-phone.json: нужны simplify_errors и suffix')
    return r


def phone_path(main: str, r: dict | None = None) -> str:
    """Имя телефонной копии: рядом с основной, пометка перед `.glb`."""
    r = r or rule()
    base, ext = os.path.splitext(main)
    return base + r['suffix'] + ext


def facts(path: str) -> dict:
    """Что нужно проверке из самого GLB (без разжатия геометрии): грани, части, материалы, есть ли текстуры."""
    js, _b = RM.parse_glb(open(path, 'rb').read())
    prims = [p for m in js.get('meshes', []) for p in m.get('primitives', [])]
    return {'tris': RM.count_triangles(js), 'parts': len(prims), 'materials': len({p.get('material') for p in prims}),
            'images': len(js.get('images', [])), 'bytes': os.path.getsize(path)}


def _extents(path: str):
    import detail_guard as DG
    with tempfile.TemporaryDirectory(prefix='phone-box-') as td:
        V, _F = DG._load(path, td)
    return V.min(0), V.max(0)


def _lost(main: str, cand: str) -> dict:
    import detail_guard as DG
    return DG.lost_details(main, cand)


def sha256_file(path: str) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def stamp(path: str, main_sha: str) -> None:
    """sha256 основной модели — в `asset.extras.main_sha256` копии: устаревшая `-tel` (основную перенесли, копия осталась) видна сверкой. Остальное содержимое файла не меняется."""
    js, bin_chunk = RM.parse_glb(open(path, 'rb').read())
    js.setdefault('asset', {}).setdefault('extras', {})['main_sha256'] = main_sha
    with open(path, 'wb') as f:
        f.write(RM.write_glb(js, bin_chunk))


def stamped_sha(path: str) -> str | None:
    """Какой основной соответствует копия (None — метки нет)."""
    js, _b = RM.parse_glb(open(path, 'rb').read())
    return ((js.get('asset') or {}).get('extras') or {}).get('main_sha256')


def is_fresh(main: str, phone: str) -> bool:
    """Копия сделана от ЭТОЙ основной (метка совпадает с sha256 основной)."""
    try:
        return stamped_sha(phone) == sha256_file(main)
    except Exception:  # noqa: BLE001
        return False


def verify(main: str, cand: str, r: dict, extents=_extents, lost=None) -> list[str]:
    """Автопроверка телефонной копии `cand` против основной `main` → список проблем (пусто = годна). `lost` — сторож деталей (по умолчанию `detail_guard.lost_details`)."""
    probs: list[str] = []
    fm, fc = facts(main), facts(cand)
    if fc['tris'] > r['max_triangles']:
        probs.append(f"граней {fc['tris']} > {r['max_triangles']}")
    if fc['parts'] != fm['parts']:
        probs.append(f"частей {fc['parts']} вместо {fm['parts']}")
    if fc['materials'] != fm['materials']:
        probs.append(f"материалов {fc['materials']} вместо {fm['materials']}")
    if fc['bytes'] > fm['bytes']:
        probs.append(f"вес {fc['bytes']} Б больше основной {fm['bytes']} Б")
    probs += RM.copy_problems(cand, expect_texture=fm['images'] > 0)
    lo0, hi0 = extents(main)
    lo1, hi1 = extents(cand)
    scale = float((hi0 - lo0).max())
    if scale <= 0:
        probs.append('основная без габарита')
    else:
        dev = float(max(abs(lo1 - lo0).max(), abs(hi1 - hi0).max())) / scale
        if dev > r['bbox_rel']:
            probs.append(f"габариты расходятся на {dev * 100:.2f} % (допуск {r['bbox_rel'] * 100:.2f} %)")
    res = (lost or _lost)(main, cand)                         # тонкая ножка/ручка: габарит тот же, а пропала — сторож деталей меряет отклонение поверхности (приёмка 69, P1)
    if res.get('потеряно'):
        import detail_guard as DG
        probs.append('потеряно: ' + DG.names(res))
    return probs


@contextlib.contextmanager
def _tmp_in(folder: str):
    """Временное (gltfpack-проверка, разжатая копия) — рядом с готовой моделью, то есть на том же диске, не в /tmp."""
    old = tempfile.tempdir
    tempfile.tempdir = folder
    try:
        yield
    finally:
        tempfile.tempdir = old


def tex_flags(r: dict) -> list[str]:
    """Ключи gltfpack для текстур копии: сторона из `texture_side` + добавочные `tex_flags` правила (например `-tu color` — UASTC только для цвета)."""
    return ['-tl', str(r['texture_side'])] + [str(x) for x in r.get('tex_flags', [])]


def make(main: str, rule_path: str | None = None, pack=None, extents=_extents, force: bool = False, lost=None) -> dict:
    """Телефонная копия для `main`. Никогда не бросает исключение: любой сбой → телефон берёт основную, причина в `reason`."""
    out = {'main': main, 'used': 'main', 'path': main, 'phone': None, 'reason': '', 'rows': []}
    try:
        r = rule(rule_path)
        if not r.get('enabled', True) and not force:
            out['reason'] = 'шаг выключен (rt-phone.json:enabled)'
            return out
        fm = facts(main)
        out['main_tris'], out['main_bytes'] = fm['tris'], fm['bytes']
        if fm['tris'] <= r['max_triangles']:
            if os.path.exists(phone_path(main, r)):
                os.remove(phone_path(main, r))
            out['reason'] = f"основная уже ≤ {r['max_triangles']} граней ({fm['tris']}) — вторая не нужна"
            return out
        dst = phone_path(main, r)
        out['phone'] = dst
        pk = pack or RM.pack
        folder = os.path.dirname(os.path.abspath(dst))
        new = dst[:-4] + '.new.glb'
        reasons: list[str] = []
        with _tmp_in(folder):
            for err in r['simplify_errors']:
                ratio = min(1.0, r['max_triangles'] * SAFETY / fm['tris'])
                for step in range(2):                                   # второй заход — поправка доли, если gltfpack промахнулся мимо цели
                    ok, why = pk(main, new, simplify=ratio, ktx2=True, tex_flags=tex_flags(r), error=err)
                    if not ok or not os.path.exists(new):
                        reasons.append(f'gltfpack -se {err}: {why or "не собрал"}'[:140])
                        break
                    got = facts(new)['tris']
                    out['rows'].append({'se': err, 'доля': round(ratio, 4), 'граней': got})
                    if got <= r['max_triangles']:
                        main_sha = sha256_file(main)
                        stamp(new, main_sha)                            # метка увеличивает файл — вес проверяем уже у помеченного, того, что уйдёт телефону (приёмка 70, P2)
                        probs = verify(main, new, r, extents, lost)
                        if probs:
                            reasons.append('проверка: ' + '; '.join(probs))
                            break
                        out['main_sha256'] = main_sha
                        os.replace(new, dst)
                        out.update(used='phone', path=dst, reason='', **{'phone_tris': got, 'phone_bytes': os.path.getsize(dst)})
                        return out
                    ratio = max(0.01, ratio * r['max_triangles'] * SAFETY / got)
                    reasons.append(f'-se {err}: граней {got} > {r["max_triangles"]}')
                if os.path.exists(new):
                    os.remove(new)
        if os.path.exists(dst):                                     # прежняя телефонная копия от другого входа не должна остаться и выдать себя за годную
            os.remove(dst)
        out['reason'] = 'телефон берёт основную — ' + ' | '.join(reasons[-3:])
        return out
    except Exception as e:  # noqa: BLE001 — шаг необязательный: основная модель важнее
        out['reason'] = f'телефон берёт основную — сбой шага: {type(e).__name__}: {str(e)[:120]}'
        return out
    finally:
        if out.get('phone') and os.path.exists(out['phone'][:-4] + '.new.glb'):      # недоделанная копия не остаётся (исключение посреди сборки)
            os.remove(out['phone'][:-4] + '.new.glb')


def main(argv: list[str]) -> int:
    args = [a for a in argv[1:] if not a.startswith('--')]
    if len(args) != 1 or not os.path.exists(args[0]):
        print(__doc__)
        return 2
    res = make(args[0])
    if '--json' in argv:
        print(json.dumps(res, ensure_ascii=False))
    else:
        print(('ТЕЛЕФОН: ' + res['path'] + f" ({res.get('phone_tris')} граней, {res.get('phone_bytes')} Б)") if res['used'] == 'phone'
              else 'ТЕЛЕФОН = основная: ' + res['reason'])
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
