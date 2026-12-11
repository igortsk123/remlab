#!/usr/bin/env python3
"""Ориентация плоских товаров (зеркало, картина) по вырезанному фото — общее правило (T-20261209-a1-noch, владелец TG 4348/4447).

Карточка магазина иногда путает Ширину и Высоту (Verda Арена: Ш 101 × В 51, а на фото вертикальный «стадион»). Данные карточки руками
не правим: если карточка и пропорция вырезки спорят о ориентации (одна «шире», другая «выше», порог — `rules/flat-orient.json`),
верим фото и меняем Ш и В местами. Почти квадрат (между 1/порог и порог) — карточке верим. Выключатель `enabled` — в том же json.

  from flat_orient import orient, photo_aspect, load_rules
  w, h, поменяли = orient(101, 51, photo_aspect('вырезка.png'))

  python3 flat_orient.py --selftest
  python3 flat_orient.py --catalog [--out таблица.tsv]   # было → стало по всем плоским товарам каталога (база DEV, вырезки из кэша)
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RULES = os.path.join(HERE, 'rules', 'flat-orient.json')
CACHE = os.path.expanduser(os.environ.get('CUTOUT_CACHE', '~/scout-scenes/cutouts'))


def load_rules(path: str = RULES) -> dict:
    return json.load(open(path, encoding='utf-8'))


def applies(role: str | None, rules: dict | None = None) -> bool:
    """Правило действует на роль товара (и включено)."""
    r = rules or load_rules()
    return bool(r.get('enabled')) and (role or '').strip().lower() in [x.lower() for x in r.get('roles', [])]


def orient(w: float, h: float, aspect_photo: float | None, rules: dict | None = None) -> tuple[float, float, bool]:
    """(ширина, высота, менял): карточка и фото спорят об ориентации — верим фото. Нет фото / выключено / квадрат — как в карточке."""
    r = rules or load_rules()
    if not r.get('enabled') or not aspect_photo or w <= 0 or h <= 0:
        return w, h, False
    p = float(r['porog'])
    ac = w / h
    if (ac > p and aspect_photo < 1 / p) or (ac < 1 / p and aspect_photo > p):
        return h, w, True
    return w, h, False


def oriented(role: str | None, w: float, h: float, aspect_photo: float | None, rules: dict | None = None) -> tuple[float, float, bool]:
    """То же, что `orient`, но с проверкой роли (как `orientedFlat` в `lib/configurator/flat-orient.ts`): роль не плоская — как есть."""
    r = rules or load_rules()
    if not applies(_base_role(role), r):
        return w, h, False
    return orient(w, h, aspect_photo, r)


def photo_aspect(png: str, rules: dict | None = None) -> float | None:
    """Ш/В вырезки по рамке непрозрачных пикселей; нет файла или вырезка пустая — None."""
    r = rules or load_rules()
    if not os.path.exists(png):
        return None
    import numpy as np
    from PIL import Image
    im = np.asarray(Image.open(png).convert('RGBA'))
    a = im[..., 3] > int(r.get('alpha_min', 127))
    if a.all():             # без прозрачности это не вырезка: на фото с серым фоном и полосами «не белое» даёт рамку всего снимка (картины витрины) — не угадываем
        return None
    ys, xs = np.where(a)
    if len(xs) < int(r.get('min_px', 50)):
        return None
    if pieces(a, r) > int(r.get('max_pieces', 1)):    # на фото набор (тумба + пенал, унитаз + тумба): рамка вырезки — не пропорция зеркала
        return None
    return (xs.max() - xs.min() + 1) / (ys.max() - ys.min() + 1)


def pieces(mask, rules: dict | None = None) -> int:
    """Сколько крупных кусков в маске вырезки (кусок — не меньше `piece_share` от всей непрозрачной площади; мелкий мусор и лампа не считаются)."""
    import numpy as np
    from scipy import ndimage
    r = rules or load_rules()
    lab, n = ndimage.label(mask)
    if n <= 1:
        return n
    sz = ndimage.sum(mask, lab, range(1, n + 1))
    return int(np.sum(np.asarray(sz) >= float(r.get('piece_share', 0.05)) * float(mask.sum())))


def _base_role(role: str | None) -> str:
    return re.sub(r'\s+\d+$', '', str(role or '')).strip().lower()


def cutout_lookup(sids: list[str]) -> dict[str, str]:
    """sid витрины («магазин_артикул») → путь к вырезке в кэше (`product_photo_current.source_sha` → `cutouts/<sha>.png`); нет вырезки — нет ключа."""
    sids = sorted({s for s in sids if re.fullmatch(r'[\w.\-]+', s or '')})
    if not sids:
        return {}
    skus = ','.join("'" + s.replace('_', ':', 1) + "'" for s in sids)
    out = {}
    for sku, sha in _psql(f'select sku, source_sha from product_photo_current where sku in ({skus})'):
        p = os.path.join(CACHE, sha + '.png')
        if sha and os.path.exists(p):
            out[sku.replace(':', '_', 1)] = p
    return out


def annotate_aspect(data: dict, rules: dict | None = None, lookup=None) -> tuple[int, int]:
    """Пропорция ВЫРЕЗКИ плоских предметов → `sku.img_aspect` (Ш/В) в предметах и декоре вариантов и в лентах (`feeds`) витрины: сцена
    (`lib/configurator/flat-orient.ts`, тот же `rules/flat-orient.json`) по ней решает, менять ли Ш и В карточки. Только по вырезке с
    прозрачностью: на фото витрины фон серый и с полосами — «не белое» даёт рамку всего снимка (картины 800×600 → ложные развороты).
    Нет вырезки — поле не пишем, сцена берёт карточку как есть. `lookup(sids) → {sid: путь}` (по умолчанию `cutout_lookup`, база DEV).
    → (записано, всего плоских)."""
    r = rules or load_rules()
    if not r.get('enabled'):
        return 0, 0
    roles = {x.lower() for x in r['roles']}
    targets: list[dict] = []
    for v in data.get('variants') or []:
        for it in (v.get('items') or []) + (v.get('decor') or []):
            if _base_role(it.get('role')) in roles and isinstance(it.get('sku'), dict):
                targets.append(it['sku'])
    for k, lst in (data.get('feeds') or {}).items():
        if _base_role(k.split(':')[-1]) in roles:
            targets += [p for p in lst if isinstance(p, dict)]
    paths = (lookup or cutout_lookup)([p.get('sid') or '' for p in targets])
    done, cache = 0, {}
    for p in targets:
        png = paths.get(p.get('sid') or '')
        if png and png not in cache:
            cache[png] = photo_aspect(png, r)
        if png and cache[png]:
            p['img_aspect'] = round(float(cache[png]), 4)
            done += 1
    return done, len(targets)


# ——— каталог: было → стало ———
def _psql(sql: str) -> list[list[str]]:
    cmd = ['docker', 'exec', '-i', 'remlab-devdb', 'psql', '-U', 'remlab', '-d', os.environ.get('REMLAB_DEVDB_NAME', 'remlab'),
           '-q', '-v', 'ON_ERROR_STOP=1', '-t', '-A', '-F', '\x1f']
    res = subprocess.run(cmd, input=sql, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(res.stderr[:400])
    return [ln.split('\x1f') for ln in res.stdout.strip().split('\n') if ln]


def catalog_rows(rules: dict) -> list[dict]:
    roles = ','.join("'" + x.replace("'", "''") + "'" for x in rules['roles'])
    sql = (f"select p.shop_mid||':'||p.external_id, p.cat_role, replace(p.name,E'\\n',' '), coalesce(p.w_cm::text,''), coalesce(p.h_cm::text,''), "
           f"coalesce(c.source_sha,'') from products p left join product_photo_current c on c.sku=p.shop_mid||':'||p.external_id "
           f"where p.cat_role in ({roles}) order by 1")
    return [dict(sku=r[0], role=r[1], name=r[2], w=float(r[3]) if r[3] else None, h=float(r[4]) if r[4] else None, sha=r[5]) for r in _psql(sql)]


def catalog_report(out_tsv: str | None = None) -> str:
    rules = load_rules()
    rows = catalog_rows(rules)
    by_role: dict[str, dict] = {}
    lines = ['sku\tроль\tбыло Ш×В\tстало Ш×В\tаспект фото\tназвание']
    for x in rows:
        s = by_role.setdefault(x['role'], dict(всего=0, без_размера=0, без_вырезки=0, проверено=0, перевернуто=0))
        s['всего'] += 1
        if not (x['w'] and x['h']):
            s['без_размера'] += 1
            continue
        a = photo_aspect(os.path.join(CACHE, x['sha'] + '.png'), rules) if x['sha'] else None
        if a is None:
            s['без_вырезки'] += 1
            continue
        s['проверено'] += 1
        w, h, sw = orient(x['w'], x['h'], a, rules)
        if sw:
            s['перевернуто'] += 1
            lines.append(f"{x['sku']}\t{x['role']}\t{x['w']:g}×{x['h']:g}\t{w:g}×{h:g}\t{a:.2f}\t{x['name']}")
    if out_tsv:
        open(out_tsv, 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    tot = {k: sum(v[k] for v in by_role.values()) for k in ('всего', 'без_размера', 'без_вырезки', 'проверено', 'перевернуто')}
    parts = [f"{role}: всего {v['всего']}, проверено {v['проверено']} (без размера {v['без_размера']}, без вырезки {v['без_вырезки']}), перевёрнуто {v['перевернуто']}"
             for role, v in sorted(by_role.items())]
    return (f"было → стало (порог {rules['porog']}, {'ВКЛ' if rules['enabled'] else 'ВЫКЛ'}): проверено {tot['проверено']} из {tot['всего']}, "
            f"перевёрнуто {tot['перевернуто']}" + (f"; таблица {out_tsv}" if out_tsv else '') + ' · ' + '; '.join(parts))


# ——— самопроверка ———
def selftest() -> int:
    import remlab_tmp  # временное селфтеста — на диске, не в /tmp (T-20261107-13)
    remlab_tmp.use('flat_orient-selftest')
    import tempfile

    import numpy as np
    from PIL import Image
    bad: list[str] = []

    def ok(name: str, cond: bool) -> None:
        print(('ok  ' if cond else 'FAIL') + ' ' + name)
        if not cond:
            bad.append(name)
    R = load_rules()
    ok('правило: включено, порог > 1, роли — список', R['enabled'] is True and R['porog'] > 1 and 'зеркало' in R['roles'] and 'картина' in R['roles'])
    ok('applies: зеркало и картина — да, диван — нет', applies('зеркало', R) and applies('Картина', R) and not applies('диван', R))
    ok('applies: выключено — нет', not applies('зеркало', {**R, 'enabled': False}))
    # Verda Арена: карточка 101×51, вырезка — вертикальный «стадион» (Ш/В ≈ 0.5)
    ok('Verda: 101×51 + фото 0.50 → 51×101, менял', orient(101, 51, 0.50, R) == (51, 101, True))
    # контроли: карточка и фото согласны
    ok('контроль Онежец: 80×170 + фото 0.47 → как есть', orient(80, 170, 0.47, R) == (80, 170, False))
    ok('контроль картина: 60×80 + фото 0.75 → как есть', orient(60, 80, 0.75, R) == (60, 80, False))
    ok('контроль широкая: 120×60 + фото 2.0 → как есть', orient(120, 60, 2.0, R) == (120, 60, False))
    ok('круглое: 80×80 + фото 1.0 → как есть', orient(80, 80, 1.0, R) == (80, 80, False))
    ok('картина «выше», фото «шире» → меняет', orient(50, 70, 1.4, R) == (70, 50, True))
    ok('почти квадрат (фото 1.10): карточке верим', orient(101, 51, 1.10, R) == (101, 51, False))
    ok('почти квадрат (карточка 1.1): верим карточке', orient(88, 80, 0.5, R) == (88, 80, False))
    ok('нет фото → как есть', orient(101, 51, None, R) == (101, 51, False))
    ok('выключатель: ВЫКЛ → как есть', orient(101, 51, 0.5, {**R, 'enabled': False}) == (101, 51, False))
    ok('порог в json, не в коде: порог 3 → Verda как есть', orient(101, 51, 0.5, {**R, 'porog': 3.0}) == (101, 51, False))
    ok('нулевой размер → как есть', orient(0, 51, 0.5, R) == (0, 51, False))
    with tempfile.TemporaryDirectory() as d:
        a = np.zeros((200, 100, 4), np.uint8)
        a[20:180, 30:80] = (60, 60, 60, 255)            # 50 × 160
        a[0, 0] = (255, 255, 255, 20)                    # полупрозрачный шум вне рамки не считается
        p = os.path.join(d, 'v.png')
        Image.fromarray(a, 'RGBA').save(p)
        asp = photo_aspect(p, R)
        ok('photo_aspect: рамка 50×160 → 0.3125', asp is not None and abs(asp - 50 / 160) < 1e-6)
        Image.fromarray(np.zeros((20, 20, 4), np.uint8), 'RGBA').save(os.path.join(d, 'e.png'))
        ok('photo_aspect: пустая вырезка → None', photo_aspect(os.path.join(d, 'e.png'), R) is None)
        ok('photo_aspect: нет файла → None', photo_aspect(os.path.join(d, 'нет.png'), R) is None)
        # на фото набор (два крупных куска, как БЕАТРИЧЕ и ЭКЛИПС): пропорция рамки не принадлежит зеркалу — не определяем, верим карточке
        two = np.zeros((200, 200, 4), np.uint8)
        two[10:190, 10:50] = (60, 60, 60, 255)
        two[120:190, 100:190] = (60, 60, 60, 255)
        Image.fromarray(two, 'RGBA').save(os.path.join(d, 'two.png'))
        ok('photo_aspect: два крупных куска → None', photo_aspect(os.path.join(d, 'two.png'), R) is None)
        ok('photo_aspect: два куска, но max_pieces=2 в json → считает', photo_aspect(os.path.join(d, 'two.png'), {**R, 'max_pieces': 2}) is not None)
        lamp = a.copy()
        lamp[2:6, 2:8] = (60, 60, 60, 255)                # мелкий кусок (лампа, пыль) < 5 % — не в счёт
        Image.fromarray(lamp, 'RGBA').save(os.path.join(d, 'lamp.png'))
        ok('photo_aspect: основной кусок + мелочь → считает', photo_aspect(os.path.join(d, 'lamp.png'), R) is not None)
        ok('сквозь: карточка 101×51 + эта вырезка → 51×101', orient(101, 51, asp, R)[2] is True)
    # общий список случаев с TS (tests/unit/flat-orient.test.ts читает тот же файл)
    cases = json.load(open(os.path.join(HERE, 'tests', 'flat_orient_cases.json'), encoding='utf-8'))['cases']
    for c in cases:
        w, h, sw = oriented(c['role'], c['w'], c['h'], c['aspect'], R)
        ok('случай: ' + c['name'], [w, h, sw] == c['expect'])
    ok('случаев в общем списке ≥ 10', len(cases) >= 10)
    with tempfile.TemporaryDirectory() as d:
        # снимок витрины без прозрачности: серый фон с полосами — не угадываем (иначе вся картина 800×600 «шире»)
        sheet = np.full((300, 400, 3), 243, np.uint8)
        sheet[:30] = 232
        sheet[270:] = 232
        sheet[50:250, 150:250] = (90, 90, 90)
        Image.fromarray(sheet).save(os.path.join(d, 'tile.png'))
        ok('photo_aspect: снимок без прозрачности → None (не вырезка)', photo_aspect(os.path.join(d, 'tile.png'), R) is None)
        cut = np.zeros((300, 400, 4), np.uint8)
        cut[50:250, 150:250] = (90, 90, 90, 255)
        Image.fromarray(cut, 'RGBA').save(os.path.join(d, 'cut.png'))
        paths = {'1_m': os.path.join(d, 'cut.png'), '1_pic': os.path.join(d, 'tile.png')}
        data = {'variants': [{'items': [{'role': 'зеркало', 'sku': {'sid': '1_m', 'w': 101, 'h': 51}}, {'role': 'диван', 'sku': {'sid': '1_m'}}],
                              'decor': [{'role': 'картина 2', 'sku': {'sid': '1_pic'}}, {'role': 'ваза', 'sku': {'sid': '1_m'}}]}],
                'feeds': {'жилая:зеркало': [{'sid': '1_m'}, {'sid': '1_нет'}], 'диван': [{'sid': '1_m'}]}}
        got = annotate_aspect(data, R, lambda sids: paths)
        v = data['variants'][0]
        ok('annotate_aspect: плоских 4 (зеркало, картина 2, две в ленте зеркал), записано 2 — картина без вырезки и «1_нет» не пишутся', got == (2, 4))
        ok('annotate_aspect: диван и ваза не тронуты', 'img_aspect' not in v['items'][1]['sku'] and 'img_aspect' not in v['decor'][1]['sku'])
        ok('annotate_aspect: у картины без вырезки поля нет — Ш×В как в карточке', 'img_aspect' not in v['decor'][0]['sku'])
        ok('annotate_aspect: пропорция вырезки 100×200 → 0,5', abs(v['items'][0]['sku']['img_aspect'] - 0.5) < 1e-6)
        ok('annotate_aspect: ВЫКЛ → ничего', annotate_aspect({'variants': []}, {**R, 'enabled': False}, lambda s: {}) == (0, 0))
    print(f"ИТОГ {'все пройдены' if not bad else 'ПАДЕНИЕ: ' + ', '.join(bad)}")
    return 1 if bad else 0


if __name__ == '__main__':
    if '--selftest' in sys.argv:
        sys.exit(selftest())
    if '--catalog' in sys.argv:
        o = sys.argv[sys.argv.index('--out') + 1] if '--out' in sys.argv else None
        print(catalog_report(o))
        sys.exit(0)
    print(__doc__)
