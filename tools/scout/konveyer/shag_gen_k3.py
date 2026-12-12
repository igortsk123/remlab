"""Шаг gen конвейера 3 (T-20261212-18): форма Hunyuan покрашена графом ComfyUI-Trellis2 (режим воркера comfy-vbmv) В ПОЗЕ КАМЕРЫ ФОТО (`poza_k3.pod_kameru`).
Шаг: порог совмещения (IoU довёрнутой формы < 0,90 → брак `sovmeshchenie`, TG 5602) → обратный доворот покрашенной сетки в комнатную позу (`poza_k3.v_komnatu`,
TG 5597) → `glb_syroy`. Дальше общие шаги forma → cvet → upak → list (TG 5585–5587). Откуда брать: `kontekst.dop['k3_glb'][номер]` — покрашенный GLB,
`kontekst.dop['k3_forma'][номер]` — довёрнутая форма (рядом `.poza.json`). Порядок шагов — `shagi-k3.json`."""
from __future__ import annotations

import json
import os

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import poza_k3 as Z


def _put(kontekst, klyuch, nomer) -> str | None:
    p = ((getattr(kontekst, 'dop', None) or {}).get(klyuch) or {}).get(nomer)
    return os.path.expanduser(p) if p else None


def vneshnij_vhod(tovar, kontekst):
    out = {}
    for imya, p in (('sha', _put(kontekst, 'k3_glb', tovar.nomer)), ('forma', _put(kontekst, 'k3_forma', tovar.nomer))):
        out[imya] = K.sha_fayla(p) if p and os.path.isfile(p) else 'net'
    return out


def run(tovar, kontekst):
    forma = _put(kontekst, 'k3_forma', tovar.nomer)
    if not forma or not os.path.isfile(forma) or not os.path.isfile(forma + '.poza.json'):
        return K.ne_provereno('gen к3: нет довёрнутой формы с позой (dop.k3_forma[номер] + .poza.json)')
    with open(forma + '.poza.json', encoding='utf-8') as f:
        poza = json.load(f)
    chisla = {'iou_sovmeshcheniya': poza['iou'], 'iou_porog': Z.IOU_MIN, 'iou_rovnoj_formy': poza.get('iou_rovno'), 'azimut_kamery': poza['az'], 'vysota_kamery': poza['el']}
    if poza['iou'] < Z.IOU_MIN:
        return K.Rezultat(status='ne_proshla', prichina=f'совмещение формы с фото: IoU {poza["iou"] * 100:.0f} % < {Z.IOU_MIN * 100:.0f} %', chisla=chisla)
    p = _put(kontekst, 'k3_glb', tovar.nomer)
    if not p or not os.path.isfile(p):
        return K.ne_provereno('gen к3: нет покрашенного GLB (dop.k3_glb[номер])')
    dst = tovar.novyj_put('glb_syroy')
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    r = Z.v_komnatu(p, forma, dst)
    if not r['ok']:
        return K.ne_provereno('gen к3: ' + r['prichina'])
    chisla['nevyazka_osej'] = r['nevyazka']
    chisla['sha_glb_syroy'] = K.sha_fayla(dst)[:16]
    gen = {'graf_sha': 'visualbruno/ComfyUI-Trellis2@4c117c3 MeshTexturing with Pixal3D', 'vesa': 'TencentARC/Pixal3D', 'vetka': 'hunyuan-forma + pixal3d-mv-texturing',
           'seed': 12345, 'kamera': 'mv-config', 'gpu': '', 'zapros_sha': K.sha_dannyh({'glb': K.sha_fayla(p), 'forma': K.sha_fayla(forma)})}
    return K.Rezultat(status='proshla', vyhod={'glb_syroy': dst}, pasport={'gen': gen}, chisla=chisla)
