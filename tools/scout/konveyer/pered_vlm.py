"""Перёд нейросетью (З1 плана konveyer-75-vse-01, владелец TG 5296/5525/5529): спорный перёд решает VLM по фото и кадрам модели.

Когда зовётся (общая постановка, `postanovka.py`): (а) силуэт спереди и сзади не различается (ничья 180°, `vybor_180`);
(б) «перёд не решён» — ни камера, ни карточка, ни силуэт не выбрали сторону из четырёх.
Что делает: рисует модель с каждой из сторон-кандидатов (тот же ракурс камеры, что подобрал сторож силуэта), шлёт ОДНИМ запросом
фото + кадры, спрашивает «на каком кадре та же сторона, что на фото». Спрашивает дважды с обратным порядком кадров (защита от
смещения к первому/последнему): принимает только если оба ответа совпали и уверенность ≥ порога. Иначе — «не решён», перёд остаётся
спорным (ne_provereno, решает глаз). Деньги: цена шлюза из rules/openai_prices.json, дневной лимит и журнал — openai_budget (как orient_worker).
Правила: rules/forma-postanovka.json (vlm_pered, vlm_porog, vlm_model).
"""
from __future__ import annotations

import json
import os
import re
import sys

import numpy as np
from PIL import Image

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:                                   # соседа (`pered_kraska`) зовём коротко — не надеемся, что путь дал вызывающий
    sys.path.insert(0, _HERE)

MODEL = 'alibaba/qwen3-vl-instruct'
PX = 384
MAX_GRANEJ = 300000          # кадр — все грани (прореживание через шаг даёт «решето»); выше — только тогда прореживаем


def _foto_na_belom(rgba: np.ndarray, px: int = PX) -> Image.Image:
    """Фото-вырезка RGBA → RGB на белом, по рамке предмета, квадрат px×px."""
    a = rgba[..., 3] > 16
    ys, xs = np.where(a)
    im = Image.fromarray(rgba[..., :3].astype(np.uint8))
    mask = Image.fromarray((a * 255).astype(np.uint8))
    bg = Image.new('RGB', im.size, (255, 255, 255))
    bg.paste(im, (0, 0), mask)
    if len(ys):
        bg = bg.crop((int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1))
    return _v_kvadrat(bg, px)


def _v_kvadrat(img: Image.Image, px: int) -> Image.Image:
    w, h = img.size
    s = (px - 8) / max(w, h)
    img = img.resize((max(1, round(w * s)), max(1, round(h * s))), Image.LANCZOS)
    out = Image.new('RGB', (px, px), (255, 255, 255))
    out.paste(img, ((px - img.size[0]) // 2, (px - img.size[1]) // 2))
    return out


def kadr(V: np.ndarray, F: np.ndarray, yaw: float, el: float, px: int = PX, cvet: np.ndarray | None = None) -> Image.Image:
    """Модель своим цветом (cvet — цвета граней; перёд и спину коробчатой мебели различает только краска) или серым с простой тенью (ламберт от камеры и сверху), с камеры (yaw, el) — той же сетки, что у сторожа силуэта (forma_check.project)."""
    import cv2
    import forma_check as FC
    cam = ((V.min(0) + V.max(0)) / 2, float(np.linalg.norm(V.max(0) - V.min(0)) / 2))
    Vl, Fl = FC.thin(V, F, MAX_GRANEJ)
    xy, z = FC.project(Vl, yaw, el, 512, *cam)
    a, b, c = Vl[Fl[:, 0]], Vl[Fl[:, 1]], Vl[Fl[:, 2]]
    n = np.cross(b - a, c - a)
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    ye, ee = np.radians(yaw), np.radians(el)
    k = np.array([np.cos(ee) * np.sin(ye), np.sin(ee), np.cos(ee) * np.cos(ye)])            # от центра к камере
    sv = k + np.array([-0.35, 0.7, 0.0])
    sv /= np.linalg.norm(sv)
    lam = np.abs(n @ sv) * 0.7 + np.abs(n @ k) * 0.3                                         # |…|: ориентация граней у генерации не обязана быть единой
    if cvet is None:
        col = np.repeat((70 + 170 * np.clip(lam, 0, 1))[:, None], 3, axis=1).astype(np.uint8)
    else:
        if len(Fl) != len(F):
            import pered_kraska as PK
            cvet = PK.perenesti(V, F, cvet, Vl, Fl)
        col = np.clip(cvet * (0.7 + 0.3 * np.clip(lam, 0, 1))[:, None], 0, 255).astype(np.uint8)
    order = np.argsort(-z[Fl].mean(1))                                                       # дальние — первыми
    pts = np.round(xy[Fl] * 16).astype(np.int32)
    m = np.full((512, 512, 3), 255, np.uint8)
    ramka = np.zeros((512, 512), np.uint8)                                                   # белый товар на белом: обрезка по маске, не по цвету
    for i in order:
        cv2.fillConvexPoly(m, pts[i], tuple(int(x) for x in col[i]), lineType=cv2.LINE_8, shift=4)
        cv2.fillConvexPoly(ramka, pts[i], 255, lineType=cv2.LINE_8, shift=4)
    ys, xs = np.where(ramka > 0)
    img = Image.fromarray(m)
    if len(ys):
        img = img.crop((int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1))
    return _v_kvadrat(img, px)


def razbor(txt: str, n: int) -> tuple[int | None, float]:
    """Ответ VLM → (номер кадра 1..n | None, уверенность)."""
    try:
        m = re.search(r'\{.*\}', txt or '', re.S)
        d = json.loads(m.group(0))
        nom = int(d.get('nomer', d.get('номер', 0)))
        return (nom if 1 <= nom <= n else None), float(d.get('confidence', 0))
    except Exception:  # noqa: BLE001 — нет JSON/не число = нет ответа
        return None, 0.0


def sprosit_vlm(foto: Image.Image, kadry: list, role: str, model: str = MODEL) -> tuple[int | None, float]:
    """Один платный запрос: фото + кадры → (номер кадра 1..n, уверенность). Учёт — журналом `openai_budget`."""
    import urllib.request

    import draft_render as DR
    from openai_budget import log_spend
    n = len(kadry)
    prompt = (f'Первое изображение — фото товара ({role}), как оно выглядит в каталоге. Дальше {n} кадров 3D-модели этого же товара, '
              f'повёрнутой к камере разными сторонами: №1 … №{n}. Какой кадр показывает ту же сторону товара, что на фото '
              '(лицевую: фасад, дверцы, ящики, ручки; у мягкой мебели — сиденье и спинку со стороны посадки)? '
              'Ответь строго JSON: {"nomer": номер кадра, "confidence": 0..1}')
    content = [{'type': 'text', 'text': prompt}, {'type': 'image_url', 'image_url': {'url': DR._b64(foto, 85)}}]
    for i, im in enumerate(kadry, 1):
        content.append({'type': 'text', 'text': f'Кадр №{i}:'})
        content.append({'type': 'image_url', 'image_url': {'url': DR._b64(im, 85)}})
    body = {'model': model, 'max_tokens': 60, 'messages': [{'role': 'user', 'content': content}]}
    req = urllib.request.Request(DR.CHAT_URL, json.dumps(body).encode(), {'Authorization': 'Bearer ' + DR.gw_key(), 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=120) as r:
        out = json.loads(r.read())
    log_spend(model, out.get('usage'), 1, f'pered vlm {role}')
    return razbor(out['choices'][0]['message']['content'] or '', n)


def reshit(foto_rgba: np.ndarray, kadry: list, role: str, porog: float = 0.6, model: str = MODEL, sprosit=None) -> dict:
    """kadry — PIL-кадры кандидатов в порядке списка. → {'indeks': индекс кандidata | None, 'uverennost', 'otvety', 'prichina'}.
    Два запроса: прямой порядок кадров и обратный; принимается только при совпадении и уверенности ≥ порога."""
    sprosit = sprosit or sprosit_vlm
    n = len(kadry)
    rep = {'indeks': None, 'uverennost': 0.0, 'otvety': [], 'prichina': None, 'model': model, 'zaprosov': 0}
    try:
        from openai_budget import allow
        if sprosit is sprosit_vlm and not allow(model, 2, note=f'pered vlm ≤2 ({role})'):
            rep['prichina'] = 'дневной лимит расходов на нейросеть'
            return rep
    except Exception as e:  # noqa: BLE001
        rep['prichina'] = f'учёт расходов недоступен: {type(e).__name__}'
        return rep
    foto = _foto_na_belom(foto_rgba)
    otv = []
    for order in (list(range(n)), list(range(n))[::-1]):
        try:
            nom, conf = sprosit(foto, [kadry[i] for i in order], role) if sprosit is not sprosit_vlm else sprosit(foto, [kadry[i] for i in order], role, model)
        except (Exception, SystemExit) as e:  # noqa: BLE001 — сеть/ключ (gw_key при пустом ключе — SystemExit): перёд остаётся спорным
            rep['prichina'] = f'нейросеть недоступна: {type(e).__name__}: {str(e)[:80]}'
            return rep
        rep['zaprosov'] += 1
        otv.append((order[nom - 1] if nom else None, float(conf)))
        rep['otvety'].append({'poryadok': order, 'nomer': nom, 'kandidat': otv[-1][0], 'uverennost': conf})
    (a, ca), (b, cb) = otv
    rep['uverennost'] = round(min(ca, cb), 2)
    if a is not None and a == b and min(ca, cb) >= porog:
        rep['indeks'] = a
    else:
        rep['prichina'] = 'ответы разошлись или неуверенны' if a != b else f'уверенность {min(ca, cb):.2f} < {porog}'
    return rep
