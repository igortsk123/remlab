"""Замер результатов экспериментов Pixal3D (T-20261212-08, план владельца v2): по каждому GLB — размер, число граней, «сплющивание», «прорези», ΔE00 (прокси: средний цвет карты цвета и фото), время и пик VRAM из сводки.
Бесплатно, на процессоре. Запуск (pakardev, venv scout):
    python tools/scout/konveyer/izmer_pix.py ~/remlab-logs/T-20261212-08/pix --tsv итог.tsv
Честно: ΔE00 здесь — ПРОКСИ (средний Lab непустых текселей карты цвета против среднего Lab пикселей фото под маской), не мерка по камере фото (`color_fidelity`); годится для сравнения вариантов
одной модели между собой. Сырая форма (`*.raw.glb`) цвета не несёт — ΔE «—»."""
import argparse
import glob
import json
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
sys.path.append(os.path.join(ROOT, 'tools', 'scout', 'salad', 'trellis'))

# имя папки → (номер товара, карточка Ш×В×Г см, роль)
TOVARY = {
    'shkaf': ('112923_16949424525961196107', (87.0, 242.0, 52.0), 'шкаф'),
    'komod': ('112923_15809977583706059259', (80.0, 91.0, 40.0), 'комод'),
    'divan': ('112923_13755710248006612839', (205.0, 92.0, 112.0), 'диван'),
    'stul': ('112923_4931844241000074255', (60.0, 82.0, 60.0), 'стул'),
    'stol': ('112923_15180338770039859672', (140.0, 73.9, 60.0), 'стол обеденный'),
}
VYREZKI = os.path.expanduser('~/remlab-logs/T-20261211-konveyer/suho75/vyrezki')
COMFY_MODELI = os.path.expanduser('~/remlab-logs/T-20261211-konveyer/utro-modeli')   # второй baseline: модели прогона 52 (шаблон Comfy) этих же товаров


def rgb2lab(rgb):
    c = np.asarray(rgb, float) / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    m = np.array([[0.4124564, 0.3575761, 0.1804375], [0.2126729, 0.7151522, 0.0721750], [0.0193339, 0.1191920, 0.9503041]])
    xyz = c @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 216 / 24389, np.cbrt(xyz), (24389 / 27 * xyz + 16) / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def de00(l1, l2):
    """CIEDE2000 между двумя Lab (kL=kC=kH=1)."""
    L1, a1, b1 = l1
    L2, a2, b2 = l2
    C1, C2 = math.hypot(a1, b1), math.hypot(a2, b2)
    Cb = (C1 + C2) / 2
    G = 0.5 * (1 - math.sqrt(Cb ** 7 / (Cb ** 7 + 25 ** 7)))
    a1p, a2p = (1 + G) * a1, (1 + G) * a2
    C1p, C2p = math.hypot(a1p, b1), math.hypot(a2p, b2)
    h1p = math.degrees(math.atan2(b1, a1p)) % 360
    h2p = math.degrees(math.atan2(b2, a2p)) % 360
    dL, dC = L2 - L1, C2p - C1p
    dh = h2p - h1p
    if C1p * C2p == 0:
        dh = 0
    elif dh > 180:
        dh -= 360
    elif dh < -180:
        dh += 360
    dH = 2 * math.sqrt(C1p * C2p) * math.sin(math.radians(dh / 2))
    Lb, Cbp = (L1 + L2) / 2, (C1p + C2p) / 2
    if C1p * C2p == 0:
        hb = h1p + h2p
    elif abs(h1p - h2p) <= 180:
        hb = (h1p + h2p) / 2
    else:
        hb = (h1p + h2p + 360) / 2 if h1p + h2p < 360 else (h1p + h2p - 360) / 2
    T = 1 - 0.17 * math.cos(math.radians(hb - 30)) + 0.24 * math.cos(math.radians(2 * hb)) + 0.32 * math.cos(math.radians(3 * hb + 6)) - 0.20 * math.cos(math.radians(4 * hb - 63))
    dt = 30 * math.exp(-(((hb - 275) / 25) ** 2))
    Rc = 2 * math.sqrt(Cbp ** 7 / (Cbp ** 7 + 25 ** 7))
    Sl = 1 + 0.015 * (Lb - 50) ** 2 / math.sqrt(20 + (Lb - 50) ** 2)
    Sc, Sh = 1 + 0.045 * Cbp, 1 + 0.015 * Cbp * T
    Rt = -math.sin(math.radians(2 * dt)) * Rc
    return math.sqrt((dL / Sl) ** 2 + (dC / Sc) ** 2 + (dH / Sh) ** 2 + Rt * (dC / Sc) * (dH / Sh))


def lab_foto(sku):
    from PIL import Image
    im = np.asarray(Image.open(os.path.join(VYREZKI, sku + '.rgba.png')).convert('RGBA'))
    m = im[..., 3] > 128
    return rgb2lab(im[..., :3][m]).mean(0) if m.any() else None


def zagruzit(glb):
    """trimesh читает не всякую упаковку (сжатые буферы) — тогда файл распаковывается шагом `flatten`, как в конвейере."""
    import trimesh
    try:
        return trimesh.load(glb, force='mesh')
    except Exception:  # noqa: BLE001
        import mesh_rovno_razmer as RR
        import remlab_tmp
        with remlab_tmp.tmpdir('izmerpix-') as w:
            flat, _cut = RR.flatten(glb, w, keep_scale=True)
            return trimesh.load(flat, force='mesh')


def lab_modeli(glb):
    """Средний Lab непустых текселей карты цвета (фон/поля атласа — по цвету угла — не считаются). Нет текстуры → None."""
    try:
        sc = zagruzit(glb)
        tex = getattr(getattr(sc.visual, 'material', None), 'baseColorTexture', None)
        if tex is None:
            return None
        a = np.asarray(tex.convert('RGB'))
        bg = a[0, 0]
        m = np.any(a != bg, axis=-1)
        return rgb2lab(a[m]).mean(0) if m.sum() > 100 else None
    except Exception:  # noqa: BLE001
        return None


def svodka(papka):
    """job_id → метрики из summary*.json (любой формы: ищем словари с job_id и metrics)."""
    out = {}

    def walk(o):
        if isinstance(o, dict):
            if o.get('job_id') and isinstance(o.get('metrics'), dict):
                out[o['job_id']] = o
            for x in o.values():
                walk(x)
        elif isinstance(o, list):
            for x in o:
                walk(x)
    for p in glob.glob(os.path.join(papka, '**', 'summary*.json'), recursive=True):
        try:
            walk(json.load(open(p, encoding='utf-8')))
        except Exception:  # noqa: BLE001
            pass
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('koren')
    ap.add_argument('--tsv')
    a = ap.parse_args(argv)
    from tools.scout.konveyer import proreza as PR
    from tools.scout.konveyer import splyushch as SP
    rows = []
    for name, (sku, card, role) in TOVARY.items():
        papka = os.path.join(os.path.expanduser(a.koren), name)
        sv = svodka(papka)
        foto = lab_foto(sku)
        comfy = os.path.join(COMFY_MODELI, sku, 'slim.glb')
        spisok = sorted(glob.glob(os.path.join(papka, '*.glb'))) + ([comfy] if os.path.exists(comfy) else [])
        for glb in spisok:
            base = os.path.basename(glb)[:-4]
            jid, _, var = base.partition('.')
            step = jid.split(sku.replace('_', '_'), 1)[-1].lstrip('-') or jid
            if glb == comfy:
                step, var = 'comfy-шаблон', 'прогон 52 (после «форма», облегчённый)'
            sc = zagruzit(glb)
            sp =SP.izmerit_glb(glb, list(card), role)
            pr = PR.izmerit_glb(glb, role, karta_sm=list(card))
            lab = lab_modeli(glb)
            de = round(de00(lab, foto), 1) if lab is not None and foto is not None else None
            met = (sv.get(jid) or {}).get('metrics') or {}
            ss = met.get('stage_s') or {}
            rows.append({'tovar': name, 'shag': step, 'vid': var or 'itog', 'mb': round(os.path.getsize(glb) / 1048576, 2), 'granej': int(len(sc.faces)),
                         'splyushch': sp['status'], 'prorezi': pr['status'], 'shvov': '%s/%s' % (pr['chisla'].get('gor_shvov', '-'), pr['chisla'].get('vert_shvov', '-')),
                         'dE00': de, 'vram_gb': met.get('peak_vram_gb') if not var else None, 'run_s': ss.get('run') if not var else None, 'to_glb_s': ss.get('to_glb') if not var else None})
    cols = ['tovar', 'shag', 'vid', 'mb', 'granej', 'splyushch', 'prorezi', 'shvov', 'dE00', 'vram_gb', 'run_s', 'to_glb_s']
    lines = ['\t'.join(cols)] + ['\t'.join('' if r[c] is None else str(r[c]) for c in cols) for r in rows]
    print('\n'.join(lines))
    if a.tsv:
        open(os.path.expanduser(a.tsv), 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
