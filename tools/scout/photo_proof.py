#!/usr/bin/env python3
"""ДОКАЗАТЕЛЬСТВО ФОТО для товара С МЕШЕМ (совет 299 п.2, T-20261210). `--dry` — только отчёт; `--apply-sha` пишет адрес
ТОЛЬКО тем, у кого доказательство `sha` (меш не станет `stale`), — через `page_photo.apply` (копия строк, revert.sql,
compare-and-set) и сразу хеш в `product_photo_current` (`photo_hash.upsert_sql`, единственный писатель).

`page_photo` не меняет адрес фото у товара с мешем: меш сделан по конкретному кадру, и «похожее» фото со страницы — не доказательство.
Здесь для таких товаров берётся новый адрес со страницы (та же логика и вежливость, что в `page_photo.decide`) и сравнивается
с кадром, по которому делали меш (`input.png` рядом с моделью). Доказательство — только по самой картинке, первое сработавшее:
  sha      — байты нового фото те же, что на входе меша (`mesh_generations.source_sha`);
  phash    — pHash ≤ `proof.phash_same_max`, И цвет не разошёлся (`proof.colour_same_max`: один хеш не различает цвет обивки),
             И тот же предмет по своей рамке: пропорция (`proof.aspect_same_max`), форма (`proof.shape_same_max`) и тон
             (`proof.tone_same_max`). Одного кадра
             целиком мало: тонкие вещи на белом (торшеры) на нём неразличимы — разные давали расстояние 0.
Имя файла доказательством НЕ является (под тем же именем магазин отдаёт и другой предмет — Astra, ход 41): картинка не
доказана, а имя в новом адресе то же и не обезличенное (`proof.min_stem` знаков, есть цифра) → `filename`, КАНДИДАТ на
проверку глазом (кадр пары в `review/`, в поле `image` — что сказала картинка).
Иначе товар остаётся «held»: `review` (pHash до `proof.phash_review_max`, или форма та же, а цвет другой — кадр пары в `review/`),
`differs` (дальше), `no_frame` (кадра меша нет). Кадров несколько (разные принятые ревизии) — доказать надо каждый.

Почему пишется только `sha`: меш привязан к байтам входа (`source_sha`), поэтому смена адреса при `phash` сделает меш
`stale` (нужен перенос доказательства — отдельная задача).

  photo_proof.py --shop tvoydom.ru --out DIR (--dry | --apply-sha) [--limit N]
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import sys
import time
import urllib.parse

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

import page_photo as PP
import phash as PH

THUMB = 320
PROVEN = ('sha', 'phash')          # `filename` — кандидат на проверку, не доказательство


def _flat(im: Image.Image) -> Image.Image:
    """Прозрачный фон — на белый: кадр меша хранится в RGBA, фото магазина — на белом."""
    if im.mode in ('RGBA', 'LA', 'P'):
        im = im.convert('RGBA')
        bg = Image.new('RGBA', im.size, (255, 255, 255, 255))
        bg.alpha_composite(im)
        im = bg
    return im.convert('RGB')


def subject(im: Image.Image) -> Image.Image:
    """Рамка предмета: что отличается от фона (медиана четырёх углов). Мелкие отдельные куски (< 5 % площади предмета —
    логотип магазина, подпись мощности) в рамку не входят. Пустой кадр — как есть."""
    a = np.asarray(im, dtype=np.int16)
    bg = np.median(np.stack([a[0, 0], a[0, -1], a[-1, 0], a[-1, -1]]), axis=0)
    mask = np.abs(a - bg).max(axis=2) > 18
    lab, n = ndimage.label(mask, structure=np.ones((3, 3)))
    if n > 1:
        size = np.bincount(lab.ravel())[1:]
        mask = np.isin(lab, np.flatnonzero(size >= 0.05 * size.sum()) + 1) if (size >= 0.05 * size.sum()).any() else mask
    ys, xs = np.flatnonzero(mask.any(axis=1)), np.flatnonzero(mask.any(axis=0))
    return im.crop((int(xs[0]), int(ys[0]), int(xs[-1]) + 1, int(ys[-1]) + 1)) if len(xs) and len(ys) else im


def tone(box: Image.Image) -> list:
    """Средний цвет самого предмета (пиксели, отличные от белого фона и углов): цветовые варианты одной формы."""
    a = np.asarray(box, dtype=np.float32)
    bg = np.median(np.stack([a[0, 0], a[0, -1], a[-1, 0], a[-1, -1]]), axis=0)
    m = (np.abs(a - bg).max(axis=2) > 18) & (np.abs(a - 255).max(axis=2) > 18)
    return (a[m] if m.any() else a.reshape(-1, 3)).mean(axis=0).round(1).tolist()


def signature(data: bytes) -> dict:
    """{'sha', 'ph', 'rgb', 'shape', 'tone', 'aspect', 'thumb'} по байтам картинки; не картинка — {}."""
    try:
        im = _flat(Image.open(io.BytesIO(data)))
    except Exception:  # noqa: BLE001
        return {}
    t = im.copy()
    t.thumbnail((THUMB, THUMB))
    buf = io.BytesIO()
    t.save(buf, 'JPEG', quality=85)
    box = subject(im)
    return {'sha': hashlib.sha256(data).hexdigest(), 'ph': PH.phash(im), 'aspect': round(box.width / box.height, 4), 'tone': tone(box),
            'shape': np.asarray(box.convert('L').resize((32, 32), Image.BOX), dtype=np.float32).round().astype(int).tolist(),
            'rgb': np.asarray(im.resize((8, 8), Image.LANCZOS), dtype=np.float32).round(1).tolist(),
            'thumb': base64.b64encode(buf.getvalue()).decode()}


def distance(a: dict, b: dict) -> tuple[int, float]:
    """(расстояние pHash 0–64, среднее отличие цвета 0–255)."""
    return (bin(a['ph'] ^ b['ph']).count('1'),
            float(np.abs(np.asarray(a['rgb'], dtype=np.float32) - np.asarray(b['rgb'], dtype=np.float32)).mean()))


def shape_diff(a: dict, b: dict) -> float:
    """Среднее отличие яркости рамок предмета (0–255)."""
    return float(np.abs(np.asarray(a['shape'], dtype=np.float32) - np.asarray(b['shape'], dtype=np.float32)).mean())


def same_name(old: str, new: str, min_stem: int) -> bool:
    a, b = (os.path.basename(urllib.parse.urlparse(u).path).lower() for u in (old, new))
    stem = os.path.splitext(a)[0]
    return bool(a) and a == b and len(stem) >= min_stem and any(ch.isdigit() for ch in stem)


def prove(new: dict, old_url: str, new_url: str, frames: list[dict], proof: dict) -> dict:
    """frames: [{'sha': source_sha меша, 'sig': подпись кадра или None}]. Возврат: verdict ∈ PROVEN|filename|review|differs|no_frame."""
    if not frames:
        return {'verdict': 'no_frame'}
    if all(f['sha'] and new['sha'].startswith(f['sha']) for f in frames):
        return {'verdict': 'sha'}
    worst = {'verdict': 'phash', 'dist': 0, 'colour': 0.0, 'frame': 0}
    rank = {'phash': 0, 'no_frame': 1, 'review': 2, 'differs': 3}
    for i, f in enumerate(frames):
        if f['sha'] and new['sha'].startswith(f['sha']):
            continue
        if not f.get('sig'):
            v, d, c = 'no_frame', None, None
        else:
            d, c = distance(new, f['sig'])
            a = abs(new['aspect'] / f['sig']['aspect'] - 1)
            sh = shape_diff(new, f['sig'])
            if d <= proof['phash_same_max'] and c <= proof['colour_same_max'] and a <= proof['aspect_same_max'] \
                    and sh <= proof['shape_same_max'] and max(abs(x - y) for x, y in zip(new['tone'], f['sig']['tone'])) <= proof['tone_same_max']:
                v = 'phash'
            elif d <= proof['phash_review_max']:
                v = 'review'
            else:
                v = 'differs'
        if (rank[v], d or 0) >= (rank[worst['verdict']], worst['dist'] or 0):
            worst = {'verdict': v, 'dist': d, 'colour': None if c is None else round(c, 1), 'frame': i}
    if worst['verdict'] not in PROVEN and same_name(old_url, new_url, int(proof['min_stem'])):
        return {**worst, 'verdict': 'filename', 'image': worst['verdict']}
    return worst


# кадры меша: принятые ревизии (брак владельца и провалы не считаются); нет ревизий — последнее поколение
FRAMES_SQL = (
    "with rev as (select r.sku, g.source_sha, g.path from asset_revisions r join mesh_generations g "
    "on g.generation_key = r.current_generation_key where r.status not in ('owner_reject','failed')), "
    "last as (select distinct on (sku) sku, source_sha, path from mesh_generations order by sku, generated_at desc, generation_key desc) "
    "select p.shop_mid||':'||p.external_id, coalesce(x.source_sha,''), coalesce(x.path,''), coalesce(p.cat_role,'') from products p "
    "left join lateral (select source_sha, path from rev where rev.sku = p.shop_mid||':'||p.external_id "
    "union select source_sha, path from last where last.sku = p.shop_mid||':'||p.external_id "
    "and not exists (select 1 from rev where rev.sku = p.shop_mid||':'||p.external_id)) x on true "
    f"where p.in_stock and p.shop = {{shop}} and {PP.HELD_SQL}")


def load_frames(shop: str) -> tuple[dict, dict]:
    frames, roles = {}, {}
    for r in PP.psql(FRAMES_SQL.replace('{shop}', PP.lit(shop))):
        if len(r) != 4:
            continue
        sku, sha, path, role = r
        roles[sku] = role
        frames.setdefault(sku, [])
        if not path:
            continue
        sig = None
        try:
            with open(os.path.join(path, 'input.png'), 'rb') as fh:
                sig = signature(fh.read()) or None
        except OSError:
            pass
        frames[sku].append({'sha': sha, 'sig': sig})
    return frames, roles


def pair_png(path: str, old: dict, new: dict, title: str) -> None:
    w = Image.new('RGB', (THUMB * 2 + 10, THUMB + 20), 'white')
    for i, s in enumerate((old, new)):
        w.paste(Image.open(io.BytesIO(base64.b64decode(s['thumb']))).convert('RGB'), (i * (THUMB + 10), 20))
    ImageDraw.Draw(w).text((4, 4), title, fill='black')
    w.save(path)


def sha_replaces(results: list[dict]) -> list[dict]:
    """Что можно писать без последствий для меша: только доказательство `sha`."""
    out = []
    for r in results:
        if r.get('verdict') == 'sha' and r.get('new_hd') and r.get('new_sha'):
            mid, ext = r['sku'].split(':', 1)
            out.append({'sku': r['sku'], 'shop_mid': int(mid), 'external_id': ext, 'old_hd': r['old_hd'], 'new_hd': r['new_hd'],
                        'new_sha': r['new_sha']})
    return out


def apply_sha(results: list[dict], out_dir: str) -> dict:
    """Копия строк и revert.sql → compare-and-set → хеш фото тем, у кого адрес действительно сменился (иначе mesh_bind
    до ночного пересчёта хеша не увидит связи модели с новым адресом)."""
    import photo_hash as H
    reps = sha_replaces(results)
    written = PP.apply(reps, out_dir, held=True)
    if not reps:
        return {'к_записи': 0, 'записано': 0, 'хешей': 0}
    keys = ','.join(f"({r['shop_mid']},{PP.lit(r['external_id'])})" for r in reps)
    now = {(int(x[0]), x[1]): x[2] for x in PP.psql('select shop_mid, external_id, image_url_hd from products '
                                                    f'where (shop_mid, external_id) in ({keys})') if len(x) == 3}
    done = [r for r in reps if now.get((r['shop_mid'], r['external_id'])) == r['new_hd']]
    if done:
        PP.psql('begin;\n' + '\n'.join(H.upsert_sql(r['sku'], r['new_hd'], r['new_sha']) for r in done) + '\ncommit;\n')
    return {'к_записи': len(reps), 'записано': written, 'хешей': len(done)}


def run(rows: list[dict], frames: dict, roles: dict, rule: dict, rules: dict, f: PP.Fetcher, out_dir: str) -> dict:
    proof = rules['proof']
    os.makedirs(os.path.join(out_dir, 'review'), exist_ok=True)
    results = []
    t0 = time.time()
    for n, row in enumerate(rows, 1):
        sku = f"{row['shop_mid']}:{row['external_id']}"
        d = PP.decide({**row, 'held': False}, rule, f, rules)   # тот же поиск нового адреса; записи нет
        res = {'sku': sku, 'article': row.get('article') or '', 'role': roles.get(sku, ''), 'old_hd': d['old_hd'], 'new_hd': d['new_hd']}
        if d['status'] == 'kept':
            res['verdict'] = 'hd_alive'
        elif d['status'] != 'replace':
            res.update(verdict='no_candidate', reason=d['reason'])
        else:
            got = f.get(d['new_hd'], 'proof4', 12_000_000, signature)
            sig = got['data'] or {}
            if not sig:
                res.update(verdict='no_candidate', reason=f"new_image_{got['status']}")
            else:
                fr = frames.get(sku) or []
                res.update(prove(sig, d['old_hd'], d['new_hd'], fr, proof))
                res['new_sha'] = sig['sha']
                if res['verdict'] in ('review', 'filename') and fr and fr[res['frame']].get('sig'):
                    pair_png(os.path.join(out_dir, 'review', sku.replace(':', '_') + '.png'), fr[res['frame']]['sig'], sig,
                             f"{res['article']} d={res['dist']} colour={res['colour']}: mesh frame | page photo")
        results.append(res)
        if n % 50 == 0:
            print(f'{n}/{len(rows)} · запросов {f.requests} · из кэша {f.hits} · {int(time.time() - t0)} с', flush=True)
    with open(os.path.join(out_dir, 'report.jsonl'), 'w', encoding='utf-8') as fh:
        for r in results:
            fh.write(json.dumps(r, ensure_ascii=False) + '\n')

    def count(rs):
        by = {}
        for r in rs:
            by[r['verdict']] = by.get(r['verdict'], 0) + 1
        return by

    proven = [r for r in results if r['verdict'] in PROVEN]
    lamps = [r for r in results if r['role'] == 'торшер']
    summary = {'товаров_с_мешем': len(results), 'итоги': count(results), 'стало_бы_живыми': len(proven),
               'кандидатов_на_проверку': sum(r['verdict'] in ('filename', 'review') for r in results),
               'из_них_торшеров': sum(r['role'] == 'торшер' for r in proven), 'торшеры': count(lamps),
               'к_записи_sha': len(sha_replaces(results)), 'из_них_торшеров_sha': sum(r['role'] == 'торшер' and r['verdict'] == 'sha' for r in results)}
    json.dump(summary, open(os.path.join(out_dir, 'summary.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return summary


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--shop', required=True)
    ap.add_argument('--out', required=True)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument('--dry', action='store_true', help='только отчёт')
    mode.add_argument('--apply-sha', action='store_true', help='записать новый адрес только доказанным по байтам')
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--cache', default=os.environ.get('SCOUT_PAGE_PHOTO_CACHE') or os.path.join(PP.HERE, 'page-photo-cache'))
    a = ap.parse_args(argv)
    rules = PP.load_rules()
    rule = PP.shop_rule(rules, a.shop)
    if rule is None:
        raise SystemExit(f'магазин {a.shop!r} не описан в rules/page-photo.json')
    rows = [r for r in PP.fetch_rows(a.shop, 'all', 't0901') if r['held']]
    if a.limit:
        rows = rows[:a.limit]
    frames, roles = load_frames(a.shop)
    s = run(rows, frames, roles, rule, rules, PP.Fetcher(rules, a.cache), a.out)
    if a.apply_sha:
        with open(os.path.join(a.out, 'report.jsonl'), encoding='utf-8') as fh:
            s['запись'] = apply_sha([json.loads(x) for x in fh], a.out)
    print(json.dumps(s, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
