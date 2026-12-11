#!/usr/bin/env python3
"""ВОРОТА «НЕСКОЛЬКО ФОТО» (T-20261211-vorota-mv; слово владельца TG 5377: «системно, чтобы это было в конвейере жёстко, кодом.
Если есть несколько фото, обязан брать несколько фото»).

Было: 7 моделей волны 1 ушли на Salad по одному фото, хотя у divan.ru скачано по несколько ракурсов без фона.

  product_views(sku, row)  → «ракурсы товара»: какие фото пригодны (`usable`) и почему отвергнуто каждое остальное (`rejected`);
  check_launch(skus, inputs, bypass) → ворота платного запуска формы: пригодных ракурсов ≥ 2, а в задании одно фото → ОТКАЗ
      (артикул и список фото в тексте); данных о ракурсах нет → тоже отказ «ракурсы не проверены» (не молча);
  parse_bypass(items)      → обход ТОЛЬКО явным ключом `--views-bypass АРТИКУЛ=причина` на каждый артикул; без причины — отказ,
      причина пишется в журнал прогона и в итог.

Не ракурс (правила а3, 10.12 21:12–23:11; `rules/views-gate.json` → `verdicts`): открытые дверцы/ящики, повтор того же угла (кодом — по силуэту),
лежащая подушка, интерьер без вырезки (прямоугольник), другое состояние товара. Автопроверки «дверцы открыты» нет — это вердикты глазом,
по артикулу, в `verdicts`; повтор угла и «касается рамки» считает код.

Источники: скачанное у divan.ru (`foto75/index.json` + `v1plus-vyrezki.json`, папка — `foto75_dir` в настройке или `VIEWS_GATE_FOTO75`)
и фото карточки (`inputs.json` → `image_url`: у чужих магазинов карточка — единственное фото, их данные известны сразу).
Фото «в задании» — `inputs[sku]['photos']` (список вырезок; нет ключа — одно фото `input_png_sha256`).

Отключателя нет: «жёстко кодом». Снять отказ по артикулу — только обходом с причиной.
"""
from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RULES = os.path.join(HERE, 'rules', 'views-gate.json')
MIN_USABLE = 2


def norm(sku: str) -> str:
    """«112923:123@r2» / «112923_123» → «112923_123» (суффикс после @ — вариант формы, не товар)."""
    return str(sku).split('@')[0].replace(':', '_')


def rules(path: str | None = None) -> dict:
    p = path or os.environ.get('VIEWS_GATE_RULES') or RULES
    d = json.load(open(p, encoding='utf-8'))
    d.setdefault('min_usable', MIN_USABLE)
    d.setdefault('same_angle_iou', 0.97)
    d.setdefault('mcp_shops', ['112923'])
    d.setdefault('verdicts', {})
    return d


def foto_dir(r: dict) -> str:
    return os.path.expanduser(os.environ.get('VIEWS_GATE_FOTO75') or r.get('foto75_dir') or '')


def _load(path: str):
    try:
        return json.load(open(path, encoding='utf-8'))
    except (OSError, ValueError):
        return None


def _silhouette(path: str, side: int = 64):
    """Силуэт (альфа) по рамке предмета, сжатый до side×side, → список 0/1; нет файла/PIL — None."""
    try:
        from PIL import Image
        im = Image.open(path).convert('RGBA').getchannel('A')
        bb = im.point(lambda v: 255 if v >= 96 else 0).getbbox()
        if not bb:
            return None
        im = im.crop(bb)
        k = side / max(im.size)                                 # пропорции сохраняем: сплющивание в квадрат делало бы любой предмет «тем же углом»
        im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))))
        canvas = Image.new('L', (side, side), 0)
        canvas.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
        return list(canvas.point(lambda v: 1 if v >= 96 else 0).tobytes())
    except Exception:  # noqa: BLE001 — нет файла/PIL: повтор угла не считаем, остальное решают другие правила
        return None


def _iou(a, b) -> float:
    inter = sum(1 for x, y in zip(a, b) if x and y)
    union = sum(1 for x, y in zip(a, b) if x or y)
    return inter / union if union else 0.0


def product_views(sku: str, row: dict | None = None, r: dict | None = None) -> dict:
    """Ракурсы товара: `{'sku', 'known', 'usable': [{'view','path'}], 'rejected': [{'view','reason'}], 'note'}`.
    known=False — данных нет (divan.ru вне `foto75`): ракурсы не проверены."""
    r = r or rules()
    key = norm(sku)
    shop = key.split('_')[0]
    out = {'sku': sku, 'key': key, 'known': False, 'usable': [], 'rejected': [], 'note': ''}
    base = foto_dir(r)
    idx = _load(os.path.join(base, 'index.json')) if base else None
    ent = next((e for e in (idx or []) if norm(e.get('id', '')) == key), None)
    if ent is None:
        if shop not in [str(s) for s in r['mcp_shops']] and row and (row.get('image_url') or row.get('input_png_sha256')):
            out.update(known=True, note='фото карточки (магазин не отдаёт ракурсов)')
            out['usable'].append({'view': 'card', 'path': str(row.get('image_url') or '')})
            return out
        out['note'] = 'товара нет в foto75/index.json — ракурсы не проверены' if idx is not None else f'нет {os.path.join(base, "index.json")} — ракурсы не проверены'
        return out
    out['known'] = True
    v1p = _load(os.path.join(base, 'v1plus-vyrezki.json'))
    v1 = {}
    for p in (v1p or {}).get('products', []):
        if norm(p.get('id', '')) == key:
            v1 = {c.get('view'): c for c in p.get('v1plus_cutouts', [])}
    verd = r['verdicts'].get(key) or {}
    taken_sil = []
    for f in sorted(ent.get('files', []), key=lambda f: (f['file'] != 'v0.png', f['file'])):
        name = f['file']
        path = os.path.join(base, key, name)
        why = ''
        if f.get('empty'):
            why = 'пусто после снятия тени'
        elif f.get('rect_no_cutout'):
            why = 'нет вырезки (прямоугольный кадр — интерьер/фон)'
        elif name != 'v0.png' and name not in v1:
            why = 'не прошёл правило альфы (v1plus): нет чистой вырезки'
        elif name != 'v0.png' and v1[name].get('tier') != 'whole':
            why = 'вырезка касается рамки кадра (предмет обрезан)'
        elif (verd.get('reject') or {}).get(name):
            why = verd['reject'][name]
        elif name != 'v0.png' and verd.get('extra_rejected'):
            why = verd['extra_rejected']
        if not why:
            sil = _silhouette(path)
            if sil is not None:
                for s2 in taken_sil:
                    if _iou(sil, s2) >= r['same_angle_iou']:
                        why = 'повтор того же угла (силуэт совпал)'
                        break
        if why:
            out['rejected'].append({'view': name, 'reason': why})
        else:
            out['usable'].append({'view': name, 'path': path})
            sil = _silhouette(path)
            if sil is not None:
                taken_sil.append(sil)
    return out


def parse_bypass(items) -> tuple[dict, list[str]]:
    """`--views-bypass АРТИКУЛ=причина` (повторяемый) → ({ключ: причина}, ошибки). Без причины — ошибка (обход «просто так» не бывает)."""
    res, errs = {}, []
    for it in items or []:
        sku, _, why = str(it).partition('=')
        if not sku.strip() or not why.strip():
            errs.append(f'обход «{it}»: нужна форма АРТИКУЛ=причина, причина не пустая')
            continue
        res[norm(sku.strip())] = why.strip()
    return res, errs


def job_photos(row: dict | None) -> int:
    """Сколько фото едет в задании: `photos` (список) в строке inputs.json, иначе одно."""
    ph = (row or {}).get('photos')
    return len(ph) if isinstance(ph, (list, tuple)) and ph else 1


def check_launch(skus: list[str], inputs: dict, bypass_items=None, r: dict | None = None, say=print) -> tuple[list[str], list[dict]]:
    """Ворота платного запуска формы. → (ошибки, отчёт по каждому товару). Ошибки пусты — запуск разрешён.
    Отчёт: sku, available (пригодных ракурсов), taken (фото в задании), usable, rejected, verdict (ok / bypass / refused / unchecked), reason."""
    r = r or rules()
    bypass, errs = parse_bypass(bypass_items)
    report = []
    for sku in skus:
        row = inputs.get(sku) if isinstance(inputs, dict) else None
        pv = product_views(sku, row, r)
        n_av, n_job = len(pv['usable']), job_photos(row)
        rep = {'sku': sku, 'available': n_av, 'taken': n_job, 'usable': [u['view'] for u in pv['usable']], 'rejected': pv['rejected'], 'known': pv['known'], 'verdict': 'ok', 'reason': ''}
        key = norm(sku)
        why_bypass = bypass.get(key, '')
        if not pv['known']:
            msg = f'{sku}: ракурсы не проверены ({pv["note"]})'
            bad = True
        elif n_av >= r['min_usable'] and n_job < 2:
            msg = (f'{sku}: в задании одно фото, а пригодных ракурсов {n_av}: {", ".join(rep["usable"])}'
                   + (f'; не взяты: ' + '; '.join(f'{x["view"]} — {x["reason"]}' for x in pv['rejected']) if pv['rejected'] else ''))
            bad = True
        else:
            msg, bad = '', False
        if bad:
            if why_bypass:
                rep.update(verdict='bypass', reason=why_bypass)
                say(f'ВОРОТА «несколько фото»: {sku} — ОБХОД с причиной: {why_bypass} (было бы: {msg})')
            else:
                rep.update(verdict='refused' if pv['known'] else 'unchecked', reason=msg)
                errs.append(msg)
        report.append(rep)
        say(f'ракурсы {sku}: есть {n_av}, взято {n_job}'
            + (f', отвергнуто {len(pv["rejected"])} ({"; ".join(x["view"] + ": " + x["reason"] for x in pv["rejected"])})' if pv['rejected'] else '')
            + f' → {rep["verdict"]}')
    return errs, report


def main() -> int:
    """`views_gate.py АРТИКУЛ…` — ракурсы товара (только чтение): пригодные и причина отказа по каждому остальному."""
    for sku in sys.argv[1:]:
        pv = product_views(sku)
        print(json.dumps(pv, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
