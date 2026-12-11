#!/usr/bin/env python3
"""ЕДИНЫЙ МОДУЛЬ ВЫРЕЗКИ (T-20261127-175/9, Fable 29 шаги 1–2): фото + сырая маска + роль → вырезка полного холста + отчёт.

Раньше путей было три (старый `preprocess._cut_chain`, «последний» `cutout_sync.chain_shape`, августовский `viz_paste.cutout`), и вход формы можно было сделать любым.
Тело цепочки `chain_shape` перенесено сюда БЕЗ изменения байтов (проверка — `tests_cutout_one.py`: замороженные фото, эталон старого кода, равенство массивов RGBA);
`cutout_sync.chain_shape` / `chain` / `crop_box` / `mask_local` стали вызовами этого модуля. Ночной шаг оценки пула (`cutout_sync`) идёт по тем же шагам и тем же результатом.

ЧТО ЗДЕСЬ
  mask_cpu(img)                       — ЕДИНСТВЕННАЯ копия сырой маски на ЦП: полная BiRefNet, float32, ревизия закреплена (`cutout_origin.BIREFNET_REVISION`).
                                        (прежние копии: `cutout_sync.mask_local` и `trellis/make_inputs.cpu_cutout` — теперь вызывают её)
  cut_shape(src, net, role, steps=()) — цепочка до обрезки: гибрид → связность → заливка дыр → (счётчик «срезал бы» хвосты у пола) → щели → студийный белый фон → коллаж → кромка →
                                        (главный предмет) → мягкий край → тень на полу внутри вырезки («состав», `floor_shadow`, T-20261208-38) → возврат съеденной чистками
                                        кромки (белое на белом, хром; `edge_keep`, T-20261208-42). Возвращает (RGBA на полном холсте, info).
  chain_cut(src, net, role, steps=()) — то же + обрезанная копия, вердикт маски, `photo` (то, что раньше делал `cutout_sync.chain`): (shape, cut, info).
  crop_box(shape)                     — рамка обрезки (зеркало `PRE.trim_alpha`).

ШАГИ СТАРОЙ ЦЕПОЧКИ (решение Fable 27.11 по замеру 9.3, `~/remlab-logs/fable-1126/reshenie-t175-93.md`):
  'main_object' — за флагом `steps` (ночная оценка байт-в-байт прежняя; вход формы включает): пара ОДИНАКОВЫХ предметов в кадре → оставить один; только роль «стул»
                  (`MAIN_OBJECT_ROLES`, флаг `main_object` в паспорте типа). Выбор предсказуемый: при равных площадях (меньший ≥ EQUAL_SHARE большего) — ЛЕВЫЙ по bbox.x
                  (иначе один и тот же вход давал разные вырезки от запуска к запуску), иначе — больший (передний). Что взято — `info['picked']` и `origin['pick']`.
  «хвосты у пола» (`components.prune_attached`) — из цепочки УБРАНЫ везде, и у входа формы: на трудных фото хвостов не нашёл ни одного, зато срезал настоящие ножки
                  (кресло Alex — 5 % площади, ножка дивана — 188 px). Не терять наблюдение: `info['attached_prune_would']` — сколько шаг срезал бы, если бы работал (маску НЕ меняет);
                  считает ночная оценка и вход формы — на 200 фото (9.6) и в ночи покажет настоящий хвост, если он есть. Вернуть шаг — только с условием «срез вне зоны ножек».
Старый боевой генератор форм (`preprocess._cut_chain`) до шага 9.6 продолжает резать старой цепочкой — этим модулем не затронут.

Версия цепочки — `cutout_origin.CHAIN_VERSION` (НЕ `preprocess.ASSESSOR_VERSION`: та — ключ кэша оценок пула).
"""
from __future__ import annotations

import io
import json
import os
import time

import numpy as np
from PIL import Image

import collage
import components
import edge_keep
import floor_shadow
import hybrid_mask
import preprocess as PRE
import soft_edge
import studio_bg
import cutout_origin as CO
import mask_cache as MC

BIREFNET_REPO = CO.BIREFNET_REPO
BIREFNET_REVISION = CO.BIREFNET_REVISION

# Роли, у которых работает шаг «главный предмет» (одобрено владельцем 30.08 — только стулья). Читает тест паспортов: у типа с флагом `main_object` в `chain_flags` роль обязана быть здесь, и наоборот.
MAIN_OBJECT_ROLES = ('стул',)
EQUAL_SHARE = 0.95      # меньший компонент ≥ этой доли большего — «равные» (пара одинаковых): берётся левый, а не больший

_LOCAL = None


def mask_cpu(img: Image.Image) -> Image.Image:
    """Сырая маска товара: ПОЛНАЯ BiRefNet на процессоре (float32; fp16 на ЦП не считается), ревизия закреплена. Возвращает RGBA: цвета фото, альфа — маска.
    Единственная копия этого кода (вход формы и режим `local` ночного шага). Потоки — переменная THREADS (по умолчанию 12)."""
    global _LOCAL
    src = img.convert('RGB')
    cfg = MC.rules()
    tag = MC.env_tag(BIREFNET_REPO, BIREFNET_REVISION) if cfg['enabled'] else ''
    if cfg['enabled']:       # дисковый кэш сырой маски (T-175/mask-cache): по умолчанию ВЫКЛЮЧЕН; попадание модель не грузит. Только ЦП-маска — видеокарта сюда не заходит
        hit = MC.get(src, tag, cfg)
        if hit is not None:
            out = src.convert('RGBA')
            out.putalpha(hit)
            return out
    if _LOCAL is None:
        import torch
        from torchvision import transforms
        from transformers import AutoModelForImageSegmentation
        m = AutoModelForImageSegmentation.from_pretrained(BIREFNET_REPO, trust_remote_code=True, revision=BIREFNET_REVISION)
        m.float().eval()
        torch.set_num_threads(int(os.environ.get('THREADS', '12')))
        _LOCAL = (torch, m, transforms.Compose([
            transforms.Resize((1024, 1024)), transforms.ToTensor(),
            transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225])]))
    torch, m, tf = _LOCAL
    with torch.no_grad():
        pred = m(tf(src).unsqueeze(0))[-1].sigmoid()[0].squeeze()
    out = src.convert('RGBA')
    alpha = Image.fromarray((pred.numpy() * 255).astype(np.uint8)).resize(src.size)
    out.putalpha(alpha)
    if cfg['enabled']:
        MC.put(alpha, src, tag, cfg)         # не бросает: нет места/не пишется — строка, результат остаётся
    return out


def mask_net(img: Image.Image) -> tuple[Image.Image, str, str | None]:
    """Сырая маска для входа формы → (RGBA, источник, отпечаток весов или None). Маска с видеокарты Salad берётся ТОЛЬКО из своего хранилища (`mask_cache.gpu_rules`, ключ
    `env_tag_gpu`; по умолчанию выключено) и только если фото уже там; нет — считаем на ядрах (`mask_cpu`), источник честно ядерный. Модель здесь не грузится при попадании.
    Хранилище пишет `salad/trellis/mask_import.py` после сверки весов ноды с закреплённой ревизией."""
    src = img.convert('RGB')
    g = MC.gpu_rules()
    if g['enabled']:
        hit = MC.get(src, MC.env_tag_gpu(BIREFNET_REPO, BIREFNET_REVISION, g['weights']), g)
        if hit is not None:
            out = src.convert('RGBA')
            out.putalpha(hit)
            return out, CO.MASK_SOURCE_GPU, g['weights']
    return mask_cpu(img), CO.MASK_SOURCE, None


def pick_main_object(cut: Image.Image) -> tuple[Image.Image, dict]:
    """Шаг «главный предмет»: пара одинаковых предметов (два крупных компонента, меньший ≥ 40 % большего, их bbox по X почти не пересекаются — как у старого
    `preprocess._pick_main_object`) → оставить ОДИН. Отличие от старого: при РАВНЫХ площадях (меньший ≥ EQUAL_SHARE большего) берётся ЛЕВЫЙ по bbox.x — результат
    не зависит от того, какой из двух стульев случайно на несколько пикселей больше; иначе — больший (передний), как раньше. Не пара → (cut, {})."""
    from scipy import ndimage
    a = np.asarray(cut)[..., 3] > 40
    lab, n = ndimage.label(a)
    if n < 2:
        return cut, {}
    sizes = ndimage.sum(a, lab, range(1, n + 1))
    order = np.argsort(sizes)[::-1]
    if sizes[order[1]] < 0.40 * sizes[order[0]]:
        return cut, {}
    boxes = ndimage.find_objects(lab)
    i1, i2 = int(order[0]), int(order[1])
    b1, b2 = boxes[i1], boxes[i2]
    x1a, x1b, x2a, x2b = b1[1].start, b1[1].stop, b2[1].start, b2[1].stop
    if max(0, min(x1b, x2b) - max(x1a, x2a)) / max(1, min(x1b - x1a, x2b - x2a)) > 0.25:
        return cut, {}
    share = float(sizes[i2] / sizes[i1])
    if share >= EQUAL_SHARE:
        keep, picked = (i1 if (x1a, x1b, i1) <= (x2a, x2b, i2) else i2) + 1, 'left_of_two'
    else:
        keep, picked = i1 + 1, 'larger_of_two'
    arr = np.asarray(cut).copy()
    arr[..., 3] = np.where(lab == keep, arr[..., 3], 0)
    return Image.fromarray(arr, 'RGBA'), {'dual_object_trimmed': True, 'second_share': round(share, 2), 'picked': picked}


def cut_shape(src: Image.Image, net: Image.Image, role: str | None = None, steps=()) -> tuple[Image.Image, dict]:
    """Цепочка до обрезки: полнокадровая RGBA-вырезка + info. Отдельно от `chain_cut`, чтобы замеры считали маску в координатах кадра.
    `steps` — необязательные шаги старой цепочки (см. docstring модуля); пустой набор = прежняя цепочка `cutout_sync.chain_shape` байт-в-байт."""
    steps = frozenset(steps)
    bad = sorted(steps - set(CO.STEPS_ALL) - set(CO.STEPS_OPTIONAL))
    if bad:
        raise ValueError(f'неизвестные шаги цепочки {bad}: допустимо {CO.STEPS_ALL + CO.STEPS_OPTIONAL}')
    try:
        refined, info = hybrid_mask.refine(src, net, role=role)
    except Exception as e:  # noqa: BLE001 — гибрид не должен ронять шаг; факт отказа виден
        refined, info = net, {'hybrid_error': f'{type(e).__name__}: {str(e)[:100]}'}
    a = np.asarray(refined)[..., 3].astype(np.float32) / 255.0
    cleaned, comp = components.clean(a)
    # «Известный студийный фон» (T-20261119-104/5, Ч.1): строгий признак ровного белого фона по кольцу кадра; Rcore/Rsoft — заливка от рамки.
    # Считаем ВСЕГДА (для замера «загрязнения» по шагам); правим вырезку только при включённом правиле. bg_mode: white_flat | net_only (+ причина).
    src_rgb = np.asarray(src)
    ms = {}
    t0 = time.time()
    bg, st = studio_bg.detect(src_rgb)
    rcore = rsoft = None
    act = studio_bg.enabled() and bg is not None
    info['bg_mode'] = 'white_flat' if bg is not None else 'net_only'
    info['studio'] = dict(st)
    if bg is not None:
        rcore, rsoft = studio_bg.regions(src_rgb, bg, st['t_core'], st['t_soft'])
        info['studio']['pollution'] = {'raw': studio_bg.pollution(np.asarray(net)[..., 3].astype(np.float32) / 255.0, rcore),
                                       'hybrid': studio_bg.pollution(a, rcore), 'clean': studio_bg.pollution(cleaned, rcore)}
    if not studio_bg.enabled():
        info['studio']['applied'] = False
        info['studio']['skipped'] = 'выключено CUTOUT_STUDIO_BG=0'
    ms['detect_regions'] = round(time.time() - t0, 3)
    # Дырки, внутри которых НЕ фон, — это потерянная основа товара (серый ковёр, узор которого
    # сеть удержала, а поле потеряла). Просветы проволоки и реек внутри показывают фон и
    # остаются нетронутыми — различаем по содержимому, а не по размеру (урок 307).
    cleaned, holes = components.fill_holes_unlike_bg(cleaned, np.asarray(src), role=role)
    comp.update(holes)
    # дыры внутри тела корпусной мебели (светлые фасады «как фон», T-20261119-104/3): замкнутые телом возвращаются; стул/стеллаж/стол не трогаются
    cleaned, bh = components.fill_body_holes(cleaned, np.asarray(refined)[..., :3], role=role)
    comp.update(bh)
    # СЧЁТЧИК «срезал бы» (решение Fable 27.11): шаг «хвосты у пола» из цепочки убран (резал ножки), но наблюдение сохранено — считаем, сколько он срезал бы, МАСКУ НЕ МЕНЯЕМ
    # (результат шага выбрасывается). `would_cut_px` — сколько срезал бы; `blocked_px` — нашёл куски, но их больше потолка шага (8 % маски) — не срезал бы; 0 у обоих — не нашёл.
    wc, wi = components.prune_attached(cleaned, role=role)
    fgpx = int((np.asarray(cleaned) > 0.5).sum())
    sh = float(wi.get('attached_share', 0.0))
    info['attached_prune_would'] = {'applied': False, 'pieces': int(wi.get('attached_pruned', 0)), 'would_cut_px': int(round(sh * fgpx)) if wi.get('attached_pruned') else 0,
                                    'blocked_px': int(round(sh * fgpx)) if wi.get('attached_skip') == 'cut_share' else 0, 'skip': wi.get('attached_skip'), 'mask_px': fgpx}
    del wc
    # щели 1–2 px у кромки (светлое на белом рвётся «пунктиром», T-20261119-104/2); внутренние дырки и пустоты от 3 px остаются.
    # С известным фоном — только пикселями «не фон» (T-104/5: белая крупа вокруг трубки торшера склеивалась в «бусины»).
    t0 = time.time()
    cleaned, rgb, gap = components.close_edge_gaps(cleaned, np.asarray(refined)[..., :3], rcore=rcore if act else None)
    comp.update(gap)
    ms['close_gaps'] = round(time.time() - t0, 3)
    if rcore is not None:
        info['studio']['pollution']['closing'] = studio_bg.pollution(cleaned, rcore)
    # Ч.2 (T-104/5): осторожно вернуть крупное потерянное тело (белый щит на белом); до вычитателя — он потом чистит и край добавки
    if act:
        t0 = time.time()
        cleaned, prop = studio_bg.propose(cleaned, np.asarray(net)[..., 3].astype(np.float32) / 255.0, src_rgb, bg, rsoft)
        info['studio'].update(prop)
        ms['propose'] = round(time.time() - t0, 3)
        info['studio']['pollution']['proposal'] = studio_bg.pollution(cleaned, rcore)
    # вычитатель — ПОСЛЕДНИЙ из растущих шагов: чистый фон у кромки, связанный с краем кадра, в полосе ≤ 2 px (T-104/5)
    if act:
        t0 = time.time()
        cleaned, sub = studio_bg.subtract(cleaned, src_rgb, bg, rcore)
        info['studio'].update(sub)
        ms['subtract'] = round(time.time() - t0, 3)
        info['studio']['pollution']['subtract'] = studio_bg.pollution(cleaned, rcore)
        # Ч.3: белые островки цвета фона у тёмного тела, отделённые от рамки тенью (не в Rcore)
        cleaned, cc = studio_bg.contrast_cut(cleaned, src_rgb, bg, rsoft)
        info['studio'].update(cc)
        # клин пола между ножками под плотным телом (T-104/7)
        cleaned, hw = studio_bg.hang_wedge(cleaned, src_rgb, bg, rsoft)
        info['studio'].update(hw)
    info['components'] = comp
    refined = Image.fromarray(np.dstack([rgb, (np.clip(cleaned, 0, 1) * 255).astype(np.uint8)]), 'RGBA')
    is_col, why, feats = collage.is_collage(np.asarray(src).astype(np.float32), cleaned)
    info['collage'] = {'verdict': bool(is_col), 'why': why, 'features': feats}
    shape = PRE.defringe(refined, info)
    # (шаг старой цепочки, только steps∋main_object) пара одинаковых предметов в кадре → один, при равных — левый; срез одобрен владельцем только для стульев (30.08)
    if 'main_object' in steps and ((role or '').split() or [''])[0] in MAIN_OBJECT_ROLES:
        shape, dual = pick_main_object(shape)
        info.update(dual)
    shape, rs = role_steps(shape, role, steps)          # шаги по роли (зеркало: залить стекло; стенка: только тумба) — только если включены явно
    info.update(rs)
    # мягкий край по известному белому фону (аналитика, T-104/5): α = min(α, α_цвет) в полосе кромки, цвет — F; F ≈ B → α сети не трогаем
    if act:
        t0 = time.time()
        sa = np.asarray(shape)
        al, rg, soft = studio_bg.soft_alpha(sa[..., 3].astype(np.float32) / 255.0, sa[..., :3], bg, rsoft)
        shape = Image.fromarray(np.dstack([rg, (np.clip(al, 0, 1) * 255).astype(np.uint8)]), 'RGBA')
        info['studio'].update(soft)
        ms['soft'] = round(time.time() - t0, 3)
        if soft_edge.enabled():                       # опциональный A/B pymatting (по умолчанию выключен)
            shape = soft_edge.apply(shape, src_rgb, bg, info)
    if rcore is not None:
        info['studio']['pollution']['final'] = studio_bg.pollution(np.asarray(shape)[..., 3].astype(np.float32) / 255.0, rcore)
    info['studio']['applied'] = bool(act)
    info['studio']['ms'] = ms
    # тень на полу внутри вырезки (T-20261208-38, владелец TG 4933): только где найдена — низ из BiRefNet-matting; иначе вырезка и отчёт те же
    shape, floor = floor_shadow.apply(src, shape, role)
    if floor:
        info['floor_shadow'] = floor
    # кромка, съеденная чистками выше (T-20261208-42): где сеть уверена в товаре, выкусы и точки цвета товара возвращаются; нечего вернуть — вырезка и отчёт те же
    shape, kept = edge_keep.apply(src, net, shape, role, info)
    if kept:
        info['edge_keep'] = kept
    if steps:      # только у входа формы: ночная оценка (steps пуст) своих отчётов не меняет
        info['chain'] = {'version': CO.CHAIN_VERSION, 'steps': sorted(steps)}
    return shape, info


# Шаги по роли (T-20261210-forma75, CO.STEPS_OPTIONAL): включает правило rules/cutout-role-steps.json (make_input берёт их по умолчанию для роли) или явный steps; роли вне правила — вырезка прежняя байт-в-байт.
def step_roles(step: str) -> tuple:
    return CO.step_roles(step)


def role_step_names(role: str | None) -> tuple:
    """Дополнительные шаги (CO.STEPS_OPTIONAL), включённые правилом для этой роли."""
    return CO.required_steps(role)


GLASS_ARC_COVER = 0.6                # достройка круга снаружи — только если тело занимает ≥ 60 % окружности; замкнутые отверстия рамки заливаются ВСЕГДА (приёмка 11.12, 303)
GLASS_RGB = (176, 184, 190)      # нейтральный серо-голубой тон стекла: твёрдая панель, не «пустое»


def fill_glass(shape: Image.Image) -> tuple[Image.Image, dict]:
    """Залить стекло зеркала в вырезке: (1) замкнутые дыры рамки; (2) незамкнутая дуга (кольцо с разрывом) — выпуклая оболочка минус маска; (3) светлое малонасыщенное
    пятно ВНУТРИ маски, не касающееся её края (стекло цвета фона). Альфа → 255, цвет → GLASS_RGB. Нечего заливать — вырезка та же, info={}."""
    import cv2
    from scipy import ndimage
    arr = np.array(shape.convert('RGBA'))
    a = arr[..., 3] > 127
    if a.sum() < 100:
        return shape, {}
    holes = ndimage.binary_fill_holes(a) & ~a
    ys, xs = np.where(a)
    arc = np.zeros_like(a)
    if ys.size > 50:                                                      # дуга (кольцо с разрывом): тело ≪ своей выпуклой оболочки и лежит на окружности
        pts = np.column_stack([xs, ys]).astype(np.float32)
        (cx, cy), r = cv2.minEnclosingCircle(pts)
        dist = np.hypot(xs - cx, ys - cy)
        hull_area = cv2.contourArea(cv2.convexHull(pts))
        ang = np.floor((np.arctan2(ys - cy, xs - cx) + np.pi) / (2 * np.pi) * 72).astype(int) % 72
        cover = len(np.unique(ang)) / 72.0                                  # какую долю окружности занимает тело: дуга с разрывом ≥ 60 %, лучи/волна — меньше
        if a.sum() < 0.5 * hull_area and np.median(dist) >= 0.9 * r and cover >= GLASS_ARC_COVER:       # дуга лежит на окружности: достроить КРУГ; радиус — по телу (75-й перцентиль), не по кончикам лучей
            yy, xx = np.mgrid[:a.shape[0], :a.shape[1]]
            arc = (np.hypot(xx - cx, yy - cy) <= float(np.percentile(dist, 75)) * 1.02) & ~a
    rgb = arr[..., :3].astype(np.float32) / 255.0
    mx, mn = rgb.max(-1), rgb.min(-1)
    light = a & (mx > 0.78) & ((mx - mn) < 0.12 * np.maximum(mx, 1e-3))
    light = ndimage.binary_opening(light, iterations=4)
    lab, n = ndimage.label(light)
    inner = np.zeros_like(a)
    edge = ~ndimage.binary_erosion(a, iterations=max(3, int(0.01 * max(a.shape))))        # полоса у края маски
    for i in range(1, n + 1):
        c = lab == i
        if c.sum() >= 0.02 * a.sum() and not (c & edge).any():
            inner |= c
    glass = holes | arc | inner
    if glass.sum() < 0.01 * a.sum():
        return shape, {}
    arr[glass, :3] = GLASS_RGB
    arr[glass, 3] = 255
    return Image.fromarray(arr, 'RGBA'), {'fill_glass_px': int(glass.sum()), 'fill_glass_share': round(float(glass.sum() / max(1, (a | glass).sum())), 3)}


def keep_lowest(shape: Image.Image) -> tuple[Image.Image, dict]:
    """Оставить только нижний предмет: куски крупнее 2 % маски, целиком лежащие ВЫШЕ верхней кромки самого нижнего крупного куска (ТВ над тумбой), убираются. Мелкий сор не трогаем."""
    from scipy import ndimage
    arr = np.array(shape.convert('RGBA'))
    a = arr[..., 3] > 8
    lab, n = ndimage.label(a, structure=np.ones((3, 3)))
    if n < 2:
        return shape, {}
    tot = int(a.sum())
    boxes = ndimage.find_objects(lab)
    sizes = [int((lab == i).sum()) for i in range(1, n + 1)]
    big = [i for i in range(n) if sizes[i] >= 0.02 * tot]
    low = max(big, key=lambda i: boxes[i][0].stop)
    drop = [i for i in big if i != low and boxes[i][0].stop <= boxes[low][0].start]
    if not drop:
        return shape, {}
    for i in drop:
        arr[lab == i + 1, 3] = 0
    return Image.fromarray(arr, 'RGBA'), {'keep_lowest_dropped': len(drop), 'keep_lowest_px': int(sum(sizes[i] for i in drop))}


def role_steps(shape: Image.Image, role: str | None, steps) -> tuple[Image.Image, dict]:
    """Шаги STEPS_OPTIONAL над готовой вырезкой: применяется каждый шаг, названный в steps (метка пишет ровно то, что сделано). Набор по роли решает make_input (правило cutout-role-steps.json); явный steps — решение вызывающего, правило его не гасит."""
    info = {}
    r = ((role or '').split() or [''])[0]
    if 'fill_glass' in steps:
        shape, i = fill_glass(shape)
        info.update(i)
    if 'keep_lowest' in steps:
        shape, i = keep_lowest(shape)
        info.update(i)
    return shape, info


def crop_box(shape: Image.Image, pad: int = 8) -> tuple[int, int, int, int]:
    """Рамка обрезки, ЗЕРКАЛО `PRE.trim_alpha` (альфа > 8, поле `pad`, в пределах кадра; пустая альфа → весь кадр) — а не `getbbox()`.
    Смещение вырезки в исходном кадре (`photo.object_xy` = левый верх рамки) нужно сторожам паспортов (К1: сравнить исходник с вырезкой без поиска совмещения).
    Совпадение с `trim_alpha` по байтам держит тест (`shape.crop(crop_box(shape)).tobytes() == trim_alpha(shape).tobytes()`)."""
    a = np.asarray(shape)[..., 3]
    ys, xs = np.where(a > 8)
    if not len(ys):
        return 0, 0, shape.width, shape.height
    return (int(max(0, xs.min() - pad)), int(max(0, ys.min() - pad)),
            int(min(shape.width, xs.max() + pad + 1)), int(min(shape.height, ys.max() + pad + 1)))


def chain_cut(src: Image.Image, net: Image.Image, role: str | None = None, steps=()) -> tuple[Image.Image, Image.Image, dict]:
    """Цепочка целиком: (RGBA на полном холсте, обрезанная копия, info) — обрезка, вердикт маски (в т.ч. «коллаж»), `photo` (размеры, доля кадра, смещение).

    `role` нужен точечным правкам: рост по связности — только коврам, заливка силуэта — только вазам/кашпо/статуэткам. Остальные 95% товаров идут как раньше."""
    shape, info = cut_shape(src, net, role=role, steps=steps)
    cut = PRE.trim_alpha(shape)
    box = crop_box(shape)
    info.update(PRE.mask_verdict(cut))
    if info['collage']['verdict']:
        info.update(verdict='bad', reason='фото-коллаж: ' + ', '.join(info['collage']['why'][1:] or ['баннер']))
    fw, fh = src.size
    cw, ch = cut.size
    info['photo'] = {'frame_wh': [fw, fh], 'object_wh': [cw, ch],
                     'object_share': round(cw * ch / max(fw * fh, 1), 4),
                     'object_rel_side': round(max(cw, ch) / max(max(fw, fh), 1), 3),
                     'object_min_side': int(min(cw, ch)),
                     'object_xy': [box[0], box[1]]}   # смещение вырезки в кадре — для сторожей паспортов (фаза 1 «тень»)
    return shape, cut, info


def chain_native(shape: Image.Image, meta: dict) -> tuple[Image.Image, dict]:
    """Хвост цепочки для «готовой альфы магазина» (`divan_alpha`): вырезка полного холста уже сделана (порог тени снят) — обрезка, вердикт маски, `photo`, как у `chain_cut`.
    Сети, гибрида и чисток нет: альфа магазина не пересчитывается. Коллажа не бывает (кадр с прозрачными краями — одиночный предмет): `collage.verdict` False.
    Возвращает (обрезанная копия, info); `info['alpha_source']` — метка источника, порог и замер краёв."""
    cut = PRE.trim_alpha(shape)
    box = crop_box(shape)
    info = dict(PRE.mask_verdict(cut))
    info['collage'] = {'verdict': False, 'why': [], 'features': {}}
    info['alpha_source'] = dict(meta)
    fw, fh = shape.size
    cw, ch = cut.size
    info['photo'] = {'frame_wh': [fw, fh], 'object_wh': [cw, ch],
                     'object_share': round(cw * ch / max(fw * fh, 1), 4),
                     'object_rel_side': round(max(cw, ch) / max(max(fw, fh), 1), 3),
                     'object_min_side': int(min(cw, ch)),
                     'object_xy': [box[0], box[1]]}
    return cut, info


def make_input(raw: bytes, role: str | None, steps=None, net: Image.Image | None = None, native: tuple | None = None):
    """ВХОД ФОРМЫ из байтов фото: сырая маска (`mask_cpu`; `net` — готовая, только для тестов) → `chain_cut` → запись происхождения.
    `native` = (байты PNG, shape, meta) из `divan_alpha.native_for` — «готовая альфа магазина»: сети и чисток нет, `chain_native`, в метке источник `divan-mcp-alpha`
    (допущен только записью в `rules/cutout-mask-sources.json`; без неё `cutout_origin.check` вход откажет). Тогда `raw` не используется: исходное фото — PNG.
    Возвращает (shape RGBA полного холста, обрезанная копия, info, origin). Решать «годен ли» (размер, коллаж, сбой гибрида) — вызывающему: отчёт в `info`."""
    if native is not None:
        raw_png, shape, meta = native
        cut, info = chain_native(shape, meta)
        origin = CO.build(raw_png, (), shape=shape, pick='none', mask_source=meta['source'], mask_repo=meta['repo'], mask_revision=meta['revision'])
        return shape, cut, info, origin
    src = Image.open(io.BytesIO(raw)).convert('RGB')
    cache = None
    mask_src, mask_w = CO.MASK_SOURCE, None
    if net is None:
        net, mask_src, mask_w = mask_net(src)
        if mask_src == CO.MASK_SOURCE:
            cache = MC.label()         # правила кэша масок — в метке (только когда кэш включён и маска реально шла через `mask_cpu`; выключен — метка прежняя)
    if steps is None:
        steps = tuple(CO.STEPS_ALL) + role_step_names(role)         # набор по умолчанию + шаги, включённые правилом для роли (зеркало, стенка/тв-тумба)
    shape, cut, info = chain_cut(src, net, role=role, steps=steps)
    origin = CO.build(raw, steps, shape=shape, pick=info.get('picked', 'none'), mask_cache=cache,
                      **({'mask_source': mask_src, 'mask_weights': mask_w} if mask_src != CO.MASK_SOURCE else {}))
    if (info.get('floor_shadow') or {}).get('applied'):
        origin['floor_shadow'] = info['floor_shadow']['matting']       # метка: низ этой вырезки — из matting
    if (info.get('edge_keep') or {}).get('applied'):
        origin['edge_keep'] = info['edge_keep']['returned_px']         # метка: сколько точек кромки возвращено
    return shape, cut, info, origin
