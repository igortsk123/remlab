"""СЕТИ «МАСКА СТЕН» (T-20261205-18): MitUNet и OpenBIM M2-DA. Едет в env группы вместе с воркером (`kit_worker.bundle`), НЕ в образе: правка варианта образ не пересобирает.

Вход сети всегда 512×512 RGB, нормировка ImageNet (как albumentations в их коде). Предобработки листа нет (у OpenBIM — их `use_preprocessing=False`: иначе стирает цветные линии и инвертирует лист).
Вариант = как лист режется:
  full — весь лист → 512×512 (без сохранения пропорций), вероятности обратно к размеру листа (режим README обеих сетей);
  tile — окна `win`×`win` из листа родного масштаба → 512×512, шаг `win - overlap`, сборка вероятностей: равные веса или гауссовы (`gauss`, края окна весят меньше).
Порог применяется ПОСЛЕ сборки. Стена: MitUNet — sigmoid; OpenBIM — softmax, класс 1 (`probs[1]`); порог 'argmax' — только OpenBIM (класс стены крупнее остальных трёх)."""
from __future__ import annotations

import cv2
import numpy as np
import torch

NET = 512
MEAN = np.array((0.485, 0.456, 0.406), np.float32) * 255.0
RSTD = np.reciprocal(np.array((0.229, 0.224, 0.225), np.float32) * 255.0)
WEIGHTS = {'mitunet': 'mitunet.pth', 'openbim': 'openbim.pt'}
VARIANTS = {                                              # именованные варианты; свой — словарём {'mode':'tile','win':…,'overlap':…,'gauss':…}
    'full': {'mode': 'full'},
    't512': {'mode': 'tile', 'win': 512, 'overlap': 128, 'gauss': False},     # как r3 (T-20261205-17/mitunet/mitunet_run.py, режим tile)
    'g1024': {'mode': 'tile', 'win': 1024, 'overlap': 512, 'gauss': True},    # поправка 14:40 к T-17 (совет Astra § 3)
}


def build(net: str):
    import segmentation_models_pytorch as smp
    if net == 'mitunet':
        aux = smp.Segformer(encoder_name='mit_b4', encoder_weights=None)
        m = smp.Unet(encoder_name='mit_b4', encoder_weights=None, in_channels=3, classes=1, decoder_attention_type='scse')
        m.encoder = aux.encoder
        return m
    if net == 'openbim':
        return smp.Unet(encoder_name='resnet34', encoder_weights=None, in_channels=3, classes=4)
    raise ValueError(f'нет сети «{net}»')


def load(net: str, path: str, device: str):
    m = build(net)
    m.load_state_dict(torch.load(path, map_location='cpu', weights_only=True))
    return m.eval().to(device)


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
    return p[0] if net == 'mitunet' else p[1]


def mask(p: np.ndarray, net: str, thr) -> np.ndarray:
    """uint8 0/255 размером листа — формат, который ждёт podstavka.py (T-20261205-14)."""
    if thr == 'argmax':
        if net != 'openbim':
            raise ValueError('порог argmax — только для openbim')
        m = p.argmax(axis=0) == 1
    else:
        m = wall_prob(p, net) > float(thr)
    return m.astype(np.uint8) * 255


def thr_name(thr) -> str:
    return 'argmax' if thr == 'argmax' else 't%03d' % round(float(thr) * 100)
