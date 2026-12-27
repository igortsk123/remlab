#!/usr/bin/env python3
"""Z167-n8 · УПАКОВКА «КАК НЕСЖАТЫЙ» для ветки VecShape/1.1 (совет Astra, otvet-szhatie §2). Наш код, процессор, платного нет.

ЗАЧЕМ. Пятна на сжатом кресле 287916 дал не сжимающий шаг, а цветокоррекция `cvet` перед упаковкой (`vyrovnyat` оставляет 15 % разброса в маске материала → ступени на плавных переходах).
Здесь упаковка берёт `B/syroj.glb` (после формы, краска 1.1 как есть), цвет не трогает вообще:
  1. исходный атлас (4096²) → JPEG ОДИН раз из PNG: качество q (лестница 95 → 94 → 92), 4:4:4 (subsampling=0), optimize — перекодировки нет;
  2. геометрия — `gltfpack -cc -si <доля> -sv -slb -se 0.0015 -vp 14 -vt 16 -vn 12` (атрибуты в весе упрощения, границы заперты, UV 16 бит, нормали 12 бит); развёртка та же, перепечки нет;
  3. цели по граням 200/150/100 тыс. (доля = цель / граней в исходнике, не больше 1); жёсткий предел файла 5 000 000 байт; не влезло на q95 — q94, потом q92; ниже не идём (WebP / 3072² — отдельным решением);
  4. по каждой цели — `szhatyj-<цель>.glb` + строка в `szhatie.json` (вес, грани, q, JPEG-байты сохранены, версия gltfpack). Приёмка (8 ракурсов, ΔE, SSIM, пятна) — `upak_priemka.py`.
Бракует и выбирает человек и приёмка; здесь только сборка.

  python3 upak_kak_nesz.py <syroj.glb> <папка_вывода> [--celi 200000,150000,100000] [--predel 5000000] [--q 95,94,92]"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
for _p in (os.path.join(SCOUT, 'salad', 'trellis'), SCOUT):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

CELI = (200000, 150000, 100000)
LESTNICA = (95, 94, 92)
PREDEL = 5_000_000
GLTFPACK = os.path.expanduser('~/.local/bin/gltfpack')
KLJUCHI = ['-cc', '-sv', '-slb', '-se', '0.0015', '-vp', '14', '-vt', '16', '-vn', '12']


def komanda(vhod: str, vyhod: str, dolya: float, gltfpack: str = GLTFPACK) -> list:
    """Команда gltfpack как в совете: сжатие -cc, упрощение до доли граней с весом атрибутов и запертыми границами, точность UV/нормалей повышена. Доля 1 — без упрощения."""
    return [gltfpack, '-i', vhod, '-o', vyhod, '-si', f'{min(1.0, dolya):.6f}'] + KLJUCHI


def jpeg_iz_png(png: bytes, q: int) -> bytes:
    from PIL import Image
    im = Image.open(io.BytesIO(png)).convert('RGB')
    b = io.BytesIO()
    im.save(b, 'JPEG', quality=int(q), subsampling=0, optimize=True)
    return b.getvalue()


def glb_s_jpeg(j: dict, binc: bytes, jpg: bytes):
    """GLB с атласом, замененным байтами JPEG (картинка одна, остальное — те же байты)."""
    import a1_tone as A
    nj, nb = A.swap_texture(j, binc, jpg)
    nj['images'][A.base_color_image(nj)]['mimeType'] = 'image/jpeg'
    return nj, nb


def chislo_granej(j: dict) -> int:
    return sum(j['accessors'][p['indices']]['count'] // 3 for m in j['meshes'] for p in m['primitives'] if 'indices' in p)


def granej_v_vyhode(log: str) -> int | None:
    """gltfpack -v печатает «output: … N triangles»; не нашли — None."""
    m = re.findall(r'(\d+)\s+triangles', log)
    return int(m[-1]) if m else None


def jpeg_v_vyhode(glb: str) -> bytes | None:
    import a1_tone as A
    j, b = A.read_glb(glb)
    return A.image_bytes(j, b, A.base_color_image(j))


def szhat(syroj: str, papka: str, celi=CELI, lestnica=LESTNICA, predel: int = PREDEL, gltfpack: str = GLTFPACK, zapusk=None) -> dict:
    """→ {'syroj', 'granej_vhod', 'varianty': {цель: {status, put, bajt, granej, q, jpeg_bez_perekodirovki, ...}}}. `zapusk(cmd)->(rc, log)` подменяется в тестах."""
    import a1_tone as A
    zapusk = zapusk or _zapusk
    os.makedirs(papka, exist_ok=True)
    j, binc = A.read_glb(syroj)
    ii = A.base_color_image(j)
    png = A.image_bytes(j, binc, ii)
    n0 = chislo_granej(j)
    rez = {'syroj': os.path.abspath(syroj), 'granej_vhod': n0, 'predel_bajt': predel, 'gltfpack': gltfpack, 'lestnica_q': list(lestnica), 'varianty': {}}
    jpgs: dict = {}
    for cel in celi:
        imya = os.path.join(papka, f'szhatyj-{cel // 1000}k.glb' if cel >= 1000 else f'szhatyj-{cel}.glb')
        info = {'cel_granej': cel, 'put': imya, 'popytki': []}
        for q in lestnica:
            if q not in jpgs:
                jpgs[q] = jpeg_iz_png(png, q)
            nj, nb = glb_s_jpeg(j, binc, jpgs[q])
            with tempfile.TemporaryDirectory(prefix='upak-nesz-', dir=papka) as td:
                vh = os.path.join(td, 'vhod.glb')
                A.write_glb(vh, nj, nb)
                rc, log = zapusk(komanda(vh, imya, cel / n0, gltfpack))
            if rc != 0 or not os.path.isfile(imya):
                info['popytki'].append({'q': q, 'rc': rc, 'log': log[-200:]})
                info.update(status='ne_proshla', prichina='gltfpack_upal')
                break
            ves = os.path.getsize(imya)
            info['popytki'].append({'q': q, 'bajt': ves})
            if ves <= predel:
                same = jpeg_v_vyhode(imya) == jpgs[q]
                info.update(status='proshla', bajt=ves, q=q, granej=granej_v_vyhode(log), jpeg_bez_perekodirovki=bool(same), jpeg_bajt=len(jpgs[q]))
                break
        else:
            info.update(status='ne_proshla', prichina='bolshe_predela', bajt=info['popytki'][-1]['bajt'])
        rez['varianty'][str(cel)] = info
    with open(os.path.join(papka, 'szhatie.json'), 'w', encoding='utf-8') as f:
        json.dump(rez, f, ensure_ascii=False, indent=1)
    return rez


def _zapusk(cmd: list):
    p = subprocess.run(cmd + ['-v'], capture_output=True, text=True)
    return p.returncode, (p.stdout or '') + (p.stderr or '')


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('syroj')
    ap.add_argument('papka')
    ap.add_argument('--celi', default=','.join(map(str, CELI)))
    ap.add_argument('--predel', type=int, default=PREDEL)
    ap.add_argument('--q', default=','.join(map(str, LESTNICA)))
    a = ap.parse_args(argv)
    r = szhat(a.syroj, a.papka, tuple(int(x) for x in a.celi.split(',')), tuple(int(x) for x in a.q.split(',')), a.predel)
    for k, v in r['varianty'].items():
        print(k, v.get('status'), v.get('bajt'), 'q', v.get('q'), 'граней', v.get('granej'), 'jpeg как был:', v.get('jpeg_bez_perekodirovki'))
    return 0 if all(v.get('status') == 'proshla' for v in r['varianty'].values()) else 1


if __name__ == '__main__':
    sys.exit(main())
