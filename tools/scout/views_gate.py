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

ГЛАВНОЕ ФОТО divan.ru (владелец TG 5604/5605, 12.12): первый кадр MCP (v0) идёт на вход ВСЕГДА — ни автомат, ни `reject` глазом его не отвергают (только пустой кадр);
фон срезает сам конвейер (`konveyer/vhod_mcp.py`: родная альфа, а если фон не снят — вырезка сетью). ДОПОЛНИТЕЛЬНЫЕ кадры (v1+) для «нескольких фото» —
только те, что прошли КОД: `accept` глазом их не добавляет, `reject` глазом по-прежнему убирает.

Источники: скачанное у divan.ru (`foto75/index.json` + `v1plus-vyrezki.json`, папка — `foto75_dir` в настройке или `VIEWS_GATE_FOTO75`)
и фото карточки (`inputs.json` → `image_url`: у чужих магазинов карточка — единственное фото, их данные известны сразу).
Фото «в задании» считаются по ФАЙЛУ, который реально уходит воркеру (`<каталог входов>/<товар>.rgba.png`): вырезка с приклеенным zip
(`transforms.json` + виды, как у build_mv) — сколько видов в zip, иначе одно. Поля-декларации в `inputs.json` (`photos`) не читаются: дописанное руками
ничего не открывает (приёмка 79).

Три исхода при ≥2 пригодных ракурсов (приёмка 79, TG 5377):
  • в задании ≥2 фото (настоящий zip) и вердикт глазом есть → идёт;
  • в задании одно фото → ОТКАЗ, кроме явного ключа `--zagotovka-mv АРТИКУЛ`: форма по одному фото — ЗАГОТОВКА для шага mv (по ней считаются позы),
    итоговой она не считается: `final_gate(sku, шаг_mv)` разрешает принять/выложить форму, только когда шаг «несколько фото» прошёл (ok) или отказал с причиной;
  • вердикта глазом по артикулу нет (`rules/views-gate.json → verdicts`) → ОТКАЗ «ракурсы не проверены глазом» (пригодность «не ракурса» — дверцы, подушка —
    код не видит).

Отключателя нет: «жёстко кодом». Снять отказ по артикулу — только обходом с причиной.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import zipfile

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
    d.setdefault('paint_models', [])
    d.setdefault('form_models', [])
    return d


def applies_to_model(model: str, r: dict | None = None) -> bool:
    """Ворота — для моделей ФОРМЫ. Покраска готовой формы (`paint_models` в views-gate.json) их не проходит: она берёт готовую модель, а не фото.
    Модель, которой нет ни в одном списке, ворота проходит (безопасная сторона); тест требует, чтобы каждая модель trellis_trial была в одном из двух списков."""
    r = r or rules()
    return str(model) not in [str(m) for m in r['paint_models']]


MARKER = 'zagotovka-mv.json'


def write_marker(out_dir: str, skus: list, say=print) -> None:
    """Рядом с результатом заготовки — метка `zagotovka-mv.json` ({товар: …}): форма по одному фото, итоговой не считается."""
    if not skus:
        return
    p = os.path.join(out_dir, MARKER)
    try:
        cur = json.load(open(p, encoding='utf-8'))
    except (OSError, ValueError):
        cur = {}
    for s in skus:
        cur[str(s)] = {'note': 'заготовка для mv: форма по одному фото, итоговой не считать (views_gate.final_gate)'}
    os.makedirs(out_dir, exist_ok=True)
    json.dump(cur, open(p, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    say(f'метка заготовки записана: {p}')


def folder_blocked(folder: str, sku: str, r: dict | None = None) -> str:
    """Папку результата с меткой заготовки НЕЛЬЗЯ ставить на страницу / в выкладку, пока `final_gate` не пустит: шаг mv — запись `mv-step.json`
    в той же папке (`{'статус': 'ok'|'отказ', 'причина': …}`, либо словарь {товар: запись}). → '' (можно) или причина запрета.
    Нет метки — не заготовка, можно."""
    try:
        mk = json.load(open(os.path.join(folder, MARKER), encoding='utf-8'))
    except (OSError, ValueError):
        return ''
    if str(sku) not in mk:
        return ''
    try:
        step = json.load(open(os.path.join(folder, 'mv-step.json'), encoding='utf-8'))
    except (OSError, ValueError):
        step = None
    if isinstance(step, dict) and str(sku) in step and isinstance(step[str(sku)], dict):
        step = step[str(sku)]
    ok_, why = final_gate(sku, step, r=r)
    return '' if ok_ else f'заготовка для mv: {why}'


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


def _fon_snyat(path: str, r: dict) -> bool:
    """Внутри рамки непрозрачного есть прозрачные пиксели → фон снят, это не прямоугольный кадр интерьера. Признак `rect_no_cutout` у товара-коробки ошибается.
    Порог — `v0_fill_max` в правилах (нет порога / кадр не прочитан — False, остаётся отказ)."""
    try:
        from PIL import Image
        a = Image.open(path).convert('RGBA').getchannel('A')
        bb = a.point(lambda v: 255 if v >= 96 else 0).getbbox()
        if not bb:
            return False
        c = a.crop(bb)
        return sum(c.histogram()[96:]) / (c.width * c.height) < float(r.get('v0_fill_max', 0.0))
    except Exception:  # noqa: BLE001
        return False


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
    out = {'sku': sku, 'key': key, 'known': False, 'usable': [], 'rejected': [], 'note': '', 'eye': False, 'sil_unread': 0}
    base = foto_dir(r)
    idx = _load(os.path.join(base, 'index.json')) if base else None
    ent = next((e for e in (idx or []) if norm(e.get('id', '')) == key), None)
    mcp_pusto = ent is not None and not ent.get('files')      # запись в index есть, кадров нет: MCP не отдал ракурсов — это не «ни один кадр не прошёл ворота» (слово владельца TG 5055)
    if ent is None or mcp_pusto:
        if (mcp_pusto or shop not in [str(s) for s in r['mcp_shops']]) and row and (row.get('image_url') or row.get('input_png_sha256')):
            out.update(known=True, note='фото карточки (MCP не отдал ракурсов)' if mcp_pusto else 'фото карточки (магазин не отдаёт ракурсов)')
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
    out['eye'] = bool(verd)               # запись в verdicts = товар смотрели глазом (годные кадры — `seen`, негодные — `reject`/`extra_rejected`)
    if verd:
        out['kto'] = 'нейросеть' if verd.get('nejroset') else 'человек'      # кто смотрел (T-20261212-06: нейросеть пишет вердикт в том же формате, что человек)
    taken_sil = []
    for f in sorted(ent.get('files', []), key=lambda f: (f['file'] != 'v0.png', f['file'])):
        name = f['file']
        path = os.path.join(base, key, name)
        why = ''
        if f.get('empty'):
            why = 'пусто после снятия тени'
        elif name == 'v0.png' and shop in [str(s) for s in r['mcp_shops']]:
            why = ''                                             # главное фото MCP — всегда (TG 5604): фон, если не снят, срежет шаг вырезки
        elif (verd.get('reject') or {}).get(name):
            why = verd['reject'][name]
        elif f.get('rect_no_cutout'):
            why = 'нет вырезки (прямоугольный кадр — интерьер/фон)'
        elif name != 'v0.png' and name not in v1:
            why = 'не прошёл правило альфы (v1plus): нет чистой вырезки'
        elif name != 'v0.png' and v1[name].get('tier') != 'whole':
            why = 'вырезка касается рамки кадра (предмет обрезан)'
        elif name != 'v0.png' and verd.get('extra_rejected'):
            why = verd['extra_rejected']
        if not why:
            sil = _silhouette(path)
            if sil is None:
                out['sil_unread'] += 1            # силуэт не прочитан (нет файла/PIL): «тот же угол» не проверен — видно в журнале
            else:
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


def job_photos(sku: str, inputs_dir: str | None) -> tuple[int, str]:
    """Сколько фото РЕАЛЬНО уходит в задание: файл входа `<inputs_dir>/<товар>.rgba.png` (его читает воркер, `trellis_trial.py` стр. «png = open(…rgba.png)»).
    Одиночная вырезка → 1; вырезка с приклеенным zip (`transforms.json` + виды, как у build_mv) → число видов, чей файл лежит в zip.
    Нет файла → 0 (запуск отказан). `inputs_dir=None` — вход без каталога заданий (старые входы Hunyuan: одно фото из БД) → 1.
    Поле `photos` в inputs.json НЕ читается — декларация ничего не открывает."""
    if not inputs_dir:
        return 1, 'одно фото из БД (вход без каталога заданий)'
    p = os.path.join(inputs_dir, str(sku).replace(':', '_') + '.rgba.png')
    if not os.path.isfile(p):
        return 0, f'нет файла входа {p}'
    try:
        with zipfile.ZipFile(p) as z:
            names = set(z.namelist())
            meta = json.loads(z.read('transforms.json')) if 'transforms.json' in names else None
    except (zipfile.BadZipFile, OSError, ValueError):
        return 1, 'одиночная вырезка'
    shas = set()                          # виды считаем по sha содержимого: копии одного кадра — один вид (приёмка 83, P3)
    try:
        with zipfile.ZipFile(p) as z:
            for f in (meta or {}).get('frames', []):
                if isinstance(f, dict) and f.get('file_path') in names:
                    shas.add(hashlib.sha256(z.read(f['file_path'])).hexdigest())
    except (zipfile.BadZipFile, OSError, KeyError):
        return 1, 'zip не читается — одна вырезка'
    return (len(shas), f'вырезка + zip: {len(shas)} разных видов (по sha)') if shas else (1, 'zip без видов — одна вырезка')


def parse_prep(items) -> tuple[set, list[str]]:
    """`--zagotovka-mv АРТИКУЛ` (повторяемый): форма по одному фото как ЗАГОТОВКА для шага mv, итоговой не считается."""
    keys, errs = set(), []
    for it in items or []:
        if not str(it).strip() or '=' in str(it):
            errs.append(f'заготовка для mv «{it}»: нужен один артикул без «=»')
            continue
        keys.add(norm(str(it).strip()))
    return keys, errs


def check_launch(skus: list[str], inputs: dict, bypass_items=None, r: dict | None = None, say=print,
                 inputs_dir: str | None = None, prep_items=None) -> tuple[list[str], list[dict]]:
    """Ворота платного запуска формы. → (ошибки, отчёт по каждому товару). Ошибки пусты — запуск разрешён.
    Отчёт: sku, available (пригодных ракурсов), taken (фото в файле входа), usable, rejected, eye, verdict (ok / zagotovka_mv / bypass / refused / unchecked), reason, final."""
    r = r or rules()
    bypass, errs = parse_bypass(bypass_items)
    prep, perrs = parse_prep(prep_items)
    errs += perrs
    keys = {norm(s) for s in skus}
    for k in sorted(set(bypass) - keys):
        errs.append(f'обход «{k}»: такого артикула нет в запуске — опечатка не должна молча «пройти»')
    for k in sorted(prep - keys):
        errs.append(f'заготовка для mv «{k}»: такого артикула нет в запуске')
    report = []
    for sku in skus:
        row = inputs.get(sku) if isinstance(inputs, dict) else None
        pv = product_views(sku, row, r)
        n_av = len(pv['usable'])
        n_job, jnote = job_photos(sku, inputs_dir)
        rep = {'sku': sku, 'available': n_av, 'taken': n_job, 'taken_from': jnote, 'usable': [u['view'] for u in pv['usable']], 'rejected': pv['rejected'],
               'known': pv['known'], 'eye': pv['eye'], 'verdict': 'ok', 'reason': '', 'final': True}
        key = norm(sku)
        if pv.get('kto'):
            rep['kto'] = pv['kto']
        why_bypass = bypass.get(key, '')
        multi = pv['known'] and n_av >= r['min_usable']
        zag = key in prep
        msg, bad = '', False
        if not pv['known']:
            msg, bad = f'{sku}: ракурсы не проверены ({pv["note"]})', True
        elif n_job < 1:
            msg, bad = f'{sku}: {jnote} — в задании нет фото', True
        elif multi and not pv['eye']:
            msg, bad = (f'{sku}: пригодных ракурсов {n_av} ({", ".join(rep["usable"])}), но ракурсы не проверены глазом — нет записи в '
                        f'tools/scout/rules/views-gate.json → verdicts (годные: "seen", негодные: "reject"/"extra_rejected"); кодом не видно «открытые дверцы», «лежащая подушка», «другое состояние»'), True
        elif multi and n_job < 2:
            if zag:
                rep.update(verdict='zagotovka_mv', final=False, reason=f'форма по одному фото — ЗАГОТОВКА для шага mv (пригодных ракурсов {n_av}); итоговой не считать')
                say(f'ВОРОТА «несколько фото»: {sku} — ЗАГОТОВКА для mv (ключ --zagotovka-mv): форма по одному фото НЕ итоговая; принять/выложить — только по `views_gate.final_gate` после шага mv')
            else:
                msg = (f'{sku}: в задании одно фото ({jnote}), а пригодных ракурсов {n_av}: {", ".join(rep["usable"])}'
                       + (f'; не взяты: ' + '; '.join(f'{x["view"]} — {x["reason"]}' for x in pv['rejected']) if pv['rejected'] else '')
                       + '; если это заготовка формы для шага mv — ключ `--zagotovka-mv АРТИКУЛ`')
                bad = True
        elif zag:
            errs.append(f'{sku}: заготовка для mv не нужна — пригодных ракурсов {n_av} (<{r["min_usable"]}) или в задании уже {n_job} фото; товар в очереди mv не стоит')
        if bad:
            if why_bypass:
                rep.update(verdict='bypass', reason=why_bypass, final=not multi)
                say(f'ВОРОТА «несколько фото»: {sku} — ОБХОД с причиной: {why_bypass} (было бы: {msg})')
            else:
                rep.update(verdict='refused' if pv['known'] else 'unchecked', reason=msg)
                errs.append(msg)
        report.append(rep)
        say(f'ракурсы {sku}: есть {n_av}, взято {n_job} ({jnote})'
            + (f', отвергнуто {len(pv["rejected"])} ({"; ".join(x["view"] + ": " + x["reason"] for x in pv["rejected"])})' if pv['rejected'] else '')
            + (f', ⚠ силуэт не прочитан у {pv["sil_unread"]} кадров: «тот же угол» не проверен' if pv.get('sil_unread') else '')
            + f' → {rep["verdict"]}')
    return errs, report


def final_gate(sku: str, mv_step: dict | None, row: dict | None = None, r: dict | None = None) -> tuple[bool, str]:
    """Можно ли ПРИНЯТЬ / ВЫЛОЖИТЬ форму по одному фото. Товар с ≥2 пригодными ракурсами — только когда шаг «несколько фото» (mv) прошёл (`ok`)
    или отказал С ПРИЧИНОЙ; не запускался / в работе / отказ без причины → нельзя. Товар с одним ракурсом — можно. Данных о ракурсах нет — нельзя.
    `mv_step` — запись шага из журнала (`{'статус'|'status': …, 'причина'|'reason': …}`)."""
    r = r or rules()
    pv = product_views(sku, row, r)
    if not pv['known']:
        return False, f'{sku}: ракурсы не проверены ({pv["note"]}) — итоговую форму не принимаем'
    n_av = len(pv['usable'])
    if n_av < r['min_usable']:
        return True, f'{sku}: ракурсов {n_av} — одно фото законно'
    if n_av >= r['min_usable'] and not pv['eye']:
        return False, f'{sku}: ракурсы не проверены глазом (нет записи в verdicts) — итоговую форму не принимаем'
    st = str((mv_step or {}).get('статус') or (mv_step or {}).get('status') or '').strip().lower()
    why = str((mv_step or {}).get('причина') or (mv_step or {}).get('reason') or '').strip()
    if st == 'ok':
        return True, f'{sku}: шаг «несколько фото» прошёл'
    if st in ('отказ', 'refused', 'rejected') and why:
        return True, f'{sku}: шаг «несколько фото» отказал с причиной: {why[:160]}'
    return False, f'{sku}: пригодных ракурсов {n_av}, шаг «несколько фото» {"не запускался" if not st else "в состоянии «" + st + "»" + ("" if why else " без причины")} — форму по одному фото не принимаем и не выкладываем'


def gate_jobs(items: list, sku_of, say=print, who: str = '') -> list:
    """Для входов старого пути (Hunyuan: `ssh_run`, `mesh_queue`, `mesh_pilot`; фото одно, из БД): оставить только те товары, по которым ворота разрешают одно фото.
    Остальные — громко, строкой на каждого, в журнал; обход — переменная окружения `VIEWS_BYPASS="АРТИКУЛ=причина;АРТИКУЛ=причина"` (явно, с причиной)."""
    items = list(items)
    skus = [str(sku_of(x)) for x in items]
    bypass_items = [p for p in os.environ.get('VIEWS_BYPASS', '').split(';') if p.strip()]
    try:
        errs, rep = check_launch(skus, {s: {'image_url': 'БД'} for s in skus}, [b for b in bypass_items if norm(b.partition('=')[0]) in {norm(s) for s in skus}], say=lambda m: None)
    except (OSError, ValueError, KeyError) as e:      # правила не прочитаны — не пускаем молча
        say(f'ВОРОТА «несколько фото»{who}: правила не прочитаны ({type(e).__name__}: {str(e)[:120]}) — запуск отказан')
        return []
    bad = {x['sku']: x for x in rep if x['verdict'] in ('refused', 'unchecked')}
    for x in rep:
        if x['verdict'] == 'bypass':                  # приёмка 83, P2-б: обход не молчит — строка «ОБХОД: артикул — причина» на каждого
            say(f'ОБХОД{who}: {x["sku"]} — {x["reason"]}')
    out = []
    for x, s in zip(items, skus):
        if s in bad:
            say(f'ВОРОТА «несколько фото»{who}: {s} НЕ ПУСКАЮ — {bad[s]["reason"]} (форма по одному фото из БД; для формы — trellis_trial; обход — VIEWS_BYPASS="АРТИКУЛ=причина")')
        else:
            out.append(x)
    return out


def main() -> int:
    """`views_gate.py АРТИКУЛ…` — ракурсы товара (только чтение): пригодные и причина отказа по каждому остальному."""
    for sku in sys.argv[1:]:
        pv = product_views(sku)
        print(json.dumps(pv, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
