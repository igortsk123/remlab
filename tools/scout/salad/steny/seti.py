"""СЕТИ «МАСКА СТЕН» (T-20261205-18): MitUNet и OpenBIM M2-DA. Едет в env группы вместе с воркером (`kit_worker.bundle`), НЕ в образе: правка варианта образ не пересобирает.

Вход сети всегда 512×512 RGB, нормировка ImageNet (как albumentations в их коде). Предобработки листа нет (у OpenBIM — их `use_preprocessing=False`: иначе стирает цветные линии и инвертирует лист).
Вариант = как лист режется:
  full — весь лист → 512×512 (без сохранения пропорций), вероятности обратно к размеру листа (режим README обеих сетей);
  tile — окна `win`×`win` из листа родного масштаба → 512×512, шаг `win - overlap`, сборка вероятностей: равные веса или гауссовы (`gauss`, края окна весят меньше).
Порог применяется ПОСЛЕ сборки. Стена: MitUNet — sigmoid; OpenBIM — softmax, класс 1 (`probs[1]`); порог 'argmax' — класс стены крупнее остальных.

CubiCasa5k (третья сеть, как r5: T-20261205-17/cubicasa-maska/run_cc.py, пиксель в пиксель): лист читается PIL, длинная сторона → L (PIL BILINEAR), [-1, 1], белое поле до кратного 32,
повороты ×4 (`tta`), комнатные каналы 21:33, softmax, класс Wall = 2. `predict` отдаёт (2, H, W): [0] — вероятность Wall (обратно PIL BILINEAR), [1] — маска argmax (обратно PIL NEAREST).
Её код (floortrans) — в образе рядом с весами (`<веса>/cubicasa_src`)."""
from __future__ import annotations

import io
import os
import sys

import cv2
import numpy as np
import torch
import torch.nn.functional as F

NET = 512
MEAN = np.array((0.485, 0.456, 0.406), np.float32) * 255.0
RSTD = np.reciprocal(np.array((0.229, 0.224, 0.225), np.float32) * 255.0)
WEIGHTS = {'mitunet': 'mitunet.pth', 'openbim': 'openbim.pt', 'cubicasa': 'cubicasa.pt'}
MODES = {'mitunet': ('full', 'tile'), 'openbim': ('full', 'tile'), 'cubicasa': ('long',)}
ARGMAX_NETS = ('openbim', 'cubicasa')
VARIANTS = {                                              # именованные варианты; свой — словарём {'mode':'tile','win':…,'overlap':…,'gauss':…} или {'mode':'long','L':…,'tta':…}
    'full': {'mode': 'full'},
    't512': {'mode': 'tile', 'win': 512, 'overlap': 128, 'gauss': False},     # как r3 (T-20261205-17/mitunet/mitunet_run.py, режим tile)
    'g1024': {'mode': 'tile', 'win': 1024, 'overlap': 512, 'gauss': True},    # поправка 14:40 к T-17 (совет Astra § 3)
    'L768': {'mode': 'long', 'L': 768, 'tta': True},                          # cubicasa: как paket.sh r5
    'L1024': {'mode': 'long', 'L': 1024, 'tta': True},                        # основной масштаб r5
}
CC_CLASSES, CC_WALL = 44, 2


def build(net: str, src: str = ''):
    if net == 'cubicasa':
        if src not in sys.path:
            sys.path.insert(0, src)
        from floortrans.models.hg_furukawa_original import hg_furukawa_original
        m = hg_furukawa_original(n_classes=51)                                # без init_weights: всё перекрывает чекпойнт
        m.conv4_ = torch.nn.Conv2d(256, CC_CLASSES, bias=True, kernel_size=1)
        m.upsample = torch.nn.ConvTranspose2d(CC_CLASSES, CC_CLASSES, kernel_size=4, stride=4)
        return m
    import segmentation_models_pytorch as smp
    if net == 'mitunet':
        aux = smp.Segformer(encoder_name='mit_b4', encoder_weights=None)
        m = smp.Unet(encoder_name='mit_b4', encoder_weights=None, in_channels=3, classes=1, decoder_attention_type='scse')
        m.encoder = aux.encoder
        return m
    if net == 'openbim':
        return smp.Unet(encoder_name='resnet34', encoder_weights=None, in_channels=3, classes=4)
    raise ValueError(f'нет сети «{net}»')


def exact_math() -> None:
    """Полная точность fp32 на видеокарте: по умолчанию свёртки на RTX считают в TF32, и маска CubiCasa расходилась с эталоном CPU до 0,93 % пикселей листа (05.12, T-20261205-18)."""
    torch.backends.cudnn.allow_tf32 = False
    torch.backends.cuda.matmul.allow_tf32 = False


def load(net: str, path: str, device: str):
    exact_math()
    m = build(net, os.path.join(os.path.dirname(os.path.abspath(path)), 'cubicasa_src'))
    m.load_state_dict(torch.load(path, map_location='cpu', weights_only=True))
    return m.eval().to(device)


def decode(data: bytes, net: str) -> np.ndarray | None:
    """Лист → RGB тем же читателем, что у автора сети: cubicasa — PIL, остальные — cv2."""
    if net == 'cubicasa':
        from PIL import Image
        return np.asarray(Image.open(io.BytesIO(data)).convert('RGB'))
    im = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    return None if im is None else cv2.cvtColor(im, cv2.COLOR_BGR2RGB)


def predict_long(model, rgb: np.ndarray, v: dict, device: str, on_tile=None) -> np.ndarray:
    """CubiCasa: (2, H, W) — вероятность Wall и маска argmax. Построчно повторяет wall_prob из run_cc.py (r5)."""
    from PIL import Image
    h0, w0 = rgb.shape[:2]
    s = int(v['L']) / max(h0, w0)
    h1, w1 = max(32, round(h0 * s)), max(32, round(w0 * s))
    a = np.asarray(Image.fromarray(rgb).resize((w1, h1), Image.BILINEAR), dtype=np.float32) / 255.0
    a = 2 * a - 1
    a = np.pad(a, ((0, (-h1) % 32), (0, (-w1) % 32), (0, 0)), constant_values=1.0)
    x = torch.from_numpy(np.ascontiguousarray(a.transpose(2, 0, 1)))[None].to(device)
    ks = [0, 1, 2, 3] if v.get('tta') else [0]
    acc = None
    with torch.no_grad():
        for i, k in enumerate(ks):
            if on_tile:
                on_tile(i + 1, len(ks))
            p = model(torch.rot90(x, k, dims=(2, 3)))[:, 21:33]
            p = torch.rot90(p, -k, dims=(2, 3))
            p = F.interpolate(p, size=x.shape[2:], mode='bilinear', align_corners=True)
            acc = p if acc is None else acc + p
        acc = acc / len(ks)
        pr = F.softmax(acc[0], 0)[CC_WALL].float().cpu().numpy()[:h1, :w1]
        am = (acc[0].argmax(0) == CC_WALL).cpu().numpy()[:h1, :w1]
    pr = np.asarray(Image.fromarray(pr).resize((w0, h0), Image.BILINEAR))
    am = np.asarray(Image.fromarray(am.astype(np.uint8) * 255).resize((w0, h0), Image.NEAREST))
    return np.stack([pr, (am > 127).astype(np.float32)])


def probs512(model, net: str, rgb512: np.ndarray, device: str) -> np.ndarray:
    """(C, 512, 512): MitUNet — C=1, OpenBIM — C=4."""
    x = (rgb512.astype(np.float32) - MEAN) * RSTD
    t = torch.from_numpy(x.transpose(2, 0, 1).copy()).unsqueeze(0).to(device)
    with torch.no_grad():
        y = model(t)
        y = torch.sigmoid(y) if net == 'mitunet' else torch.softmax(y, dim=1)
    return y[0].float().cpu().numpy()


def _resize(p: np.ndarray, w: int, h: int) -> np.ndarray:
    return np.stack([cv2.resize(c, (w, h), interpolation=cv2.INTER_LINEAR) for c in p])


def gauss_weight(win: int) -> np.ndarray:
    g = np.exp(-0.5 * ((np.arange(win, dtype=np.float32) - (win - 1) / 2) / (win / 8.0)) ** 2)
    return np.maximum(np.outer(g, g), 1e-3).astype(np.float32)


def starts(size: int, win: int, step: int) -> list[int]:
    return sorted(set(range(0, max(size - win, 0) + 1, step)) | {size - win})


def predict(model, net: str, rgb: np.ndarray, v: dict, device: str, on_tile=None, fn=probs512) -> np.ndarray:
    """(C, H, W) вероятности размером листа. `fn` подменяется в тесте сборки окон (без сети)."""
    h, w = rgb.shape[:2]
    if v['mode'] == 'long':
        return predict_long(model, rgb, v, device, on_tile)
    if v['mode'] == 'full':
        p = fn(model, net, cv2.resize(rgb, (NET, NET), interpolation=cv2.INTER_LINEAR), device)
        return _resize(p, w, h)
    if v['mode'] != 'tile':
        raise ValueError(f'нет режима «{v["mode"]}»')
    win, step = int(v['win']), int(v['win']) - int(v['overlap'])
    if step <= 0:
        raise ValueError('overlap должен быть меньше окна')
    ph, pw = max(win, h), max(win, w)
    pad = cv2.copyMakeBorder(rgb, 0, ph - h, 0, pw - w, cv2.BORDER_REPLICATE)
    wt = gauss_weight(win) if v.get('gauss') else np.ones((win, win), np.float32)
    acc, cnt = None, np.zeros((ph, pw), np.float32)
    cells = [(y, x) for y in starts(ph, win, step) for x in starts(pw, win, step)]
    for i, (y, x) in enumerate(cells):
        if on_tile:
            on_tile(i + 1, len(cells))
        crop = pad[y:y + win, x:x + win]
        if win != NET:
            crop = cv2.resize(crop, (NET, NET), interpolation=cv2.INTER_AREA if win > NET else cv2.INTER_LINEAR)
        p = fn(model, net, crop, device)
        if win != NET:
            p = _resize(p, win, win)
        if acc is None:
            acc = np.zeros((p.shape[0], ph, pw), np.float32)
        acc[:, y:y + win, x:x + win] += p * wt
        cnt[y:y + win, x:x + win] += wt
    return (acc / cnt)[:, :h, :w]


def wall_prob(p: np.ndarray, net: str) -> np.ndarray:
    return p[1] if net == 'openbim' else p[0]


def mask(p: np.ndarray, net: str, thr) -> np.ndarray:
    """uint8 0/255 размером листа — формат, который ждёт podstavka.py (T-20261205-14)."""
    if thr == 'argmax':
        if net not in ARGMAX_NETS:
            raise ValueError(f'порог argmax — только для {ARGMAX_NETS}')
        m = p[1] > 0.5 if net == 'cubicasa' else p.argmax(axis=0) == 1
    else:
        m = wall_prob(p, net) > float(thr)
    return m.astype(np.uint8) * 255


def thr_name(thr) -> str:
    return 'argmax' if thr == 'argmax' else 't%03d' % round(float(thr) * 100)
