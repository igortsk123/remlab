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


# КОДЕК КАРТИНКИ (Z167-n21, рецепт Astra §3–5; владелец ❓443): по умолчанию JPEG, как раньше. 'avif' / 'webp' — картинка кодируется из ИСХОДНОГО PNG один раз и кладётся В УЖЕ УПАКОВАННЫЙ
# GLB (gltfpack AVIF/WebP не читает и выкидывает): расширение EXT_texture_avif/webp, запасной картинки нет. Качество — своя лестница (JPEG-q95 для AVIF не годится).
KODEKI = {'jpeg': LESTNICA, 'avif': (85,), 'webp': (95,)}
RASSHIRENIE = {'avif': 'EXT_texture_avif', 'webp': 'EXT_texture_webp'}


def kartinka_iz_png(png: bytes, kodek: str, q: int) -> bytes:
    """Картинка атласа из исходного PNG: 'jpeg' — `jpeg_iz_png` (как было); 'avif' — q, 4:4:4, speed 5 (≈ effort 4 у sharp); 'webp' — q, method 5. Атласы непрозрачные: RGB."""
    if kodek == 'jpeg':
        return jpeg_iz_png(png, q)
    if kodek not in RASSHIRENIE:
        raise ValueError(f'кодек {kodek!r}: ждали один из {sorted(KODEKI)}')
    from PIL import Image
    im = Image.open(io.BytesIO(png)).convert('RGB')
    b = io.BytesIO()
    if kodek == 'avif':
        im.save(b, 'AVIF', quality=int(q), subsampling='4:4:4', speed=5)
    else:
        im.save(b, 'WEBP', quality=int(q), method=5)
    return b.getvalue()


def kartinka_v_vyhode_obshchaya(glb: str) -> bytes | None:
    """Байты цветовой картинки готового GLB любого кодека (AVIF/WebP — через расширение текстуры; `a1_tone.base_color_image` их не знает)."""
    import glb_teksturi as GT
    j, b = GT.razobrat(open(glb, 'rb').read())
    ti = ((j['materials'][0].get('pbrMetallicRoughness') or {}).get('baseColorTexture') or {}).get('index')
    src = GT.istochnik(j['textures'][ti]) if isinstance(ti, int) else None
    return GT.bajty_kartinki(j['images'][src], j, b) if src is not None else None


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


def szhat(syroj: str, papka: str, celi=CELI, lestnica=None, predel: int = PREDEL, gltfpack: str = GLTFPACK, zapusk=None, kodek: str = 'jpeg') -> dict:
    """→ {'syroj', 'granej_vhod', 'varianty': {цель: {status, put, bajt, granej, q, jpeg_bez_perekodirovki, ...}}}. `zapusk(cmd)->(rc, log)` подменяется в тестах.
    `kodek` ('jpeg' | 'avif' | 'webp'; по умолчанию как раньше): не-JPEG — gltfpack упаковывает GLB с исходным PNG, потом картинка заменяется на AVIF/WebP в готовом файле
    (`glb_teksturi.s_kartinkoj`); `lestnica` по умолчанию — своя у кодека (`KODEKI`)."""
    import a1_tone as A
    zapusk = zapusk or _zapusk
    os.makedirs(papka, exist_ok=True)
    j, binc = A.read_glb(syroj)
    ii = A.base_color_image(j)
    png = A.image_bytes(j, binc, ii)
    n0 = chislo_granej(j)
    if kodek not in KODEKI:
        raise ValueError(f'кодек {kodek!r}: ждали один из {sorted(KODEKI)}')
    lestnica = tuple(lestnica) if lestnica is not None else KODEKI[kodek]
    rez = {'syroj': os.path.abspath(syroj), 'granej_vhod': n0, 'predel_bajt': predel, 'gltfpack': gltfpack, 'lestnica_q': list(lestnica), 'varianty': {}, **({'kodek': kodek} if kodek != 'jpeg' else {})}
    jpgs: dict = {}
    for cel in celi:
        imya = os.path.join(papka, f'szhatyj-{cel // 1000}k.glb' if cel >= 1000 else f'szhatyj-{cel}.glb')
        info = {'cel_granej': cel, 'put': imya, 'popytki': []}
        for q in lestnica:
            if q not in jpgs:
                jpgs[q] = kartinka_iz_png(png, kodek, q)
            nj, nb = glb_s_jpeg(j, binc, jpgs[q]) if kodek == 'jpeg' else (j, binc)      # не-JPEG: gltfpack получает исходный GLB с PNG (его он не трогает), картинку меняем после
            with tempfile.TemporaryDirectory(prefix='upak-nesz-', dir=papka) as td:
                vh = os.path.join(td, 'vhod.glb')
                A.write_glb(vh, nj, nb)
                rc, log = zapusk(komanda(vh, imya, cel / n0, gltfpack))
            if rc != 0 or not os.path.isfile(imya):
                info['popytki'].append({'q': q, 'rc': rc, 'log': log[-200:]})
                info.update(status='ne_proshla', prichina='gltfpack_upal')
                break
            if kodek != 'jpeg':
                import glb_teksturi as GT
                with open(imya, 'rb') as f:
                    upak = f.read()
                with open(imya, 'wb') as f:
                    f.write(GT.s_kartinkoj(upak, jpgs[q], RASSHIRENIE[kodek]))
            ves = os.path.getsize(imya)
            info['popytki'].append({'q': q, 'bajt': ves})
            if ves <= predel:
                same = (jpeg_v_vyhode(imya) if kodek == 'jpeg' else kartinka_v_vyhode_obshchaya(imya)) == jpgs[q]
                info.update(status='proshla', bajt=ves, q=q, granej=granej_v_vyhode(log), jpeg_bez_perekodirovki=bool(same), jpeg_bajt=len(jpgs[q]), **({'kodek': kodek} if kodek != 'jpeg' else {}))
                break
        else:
            info.update(status='ne_proshla', prichina='bolshe_predela', bajt=info['popytki'][-1]['bajt'])
        rez['varianty'][str(cel)] = info
    with open(os.path.join(papka, 'szhatie.json'), 'w', encoding='utf-8') as f:
        json.dump(rez, f, ensure_ascii=False, indent=1)
    return rez


VERSIYA = '1'                                  # в хеш входа шага upak (shag_upak.dop_vhod): сменился способ — готовое пересчитается
PROSHLA, NE_PROSHLA, NE_PROVERENO = 'proshla', 'ne_proshla', 'ne_provereno'
P_RAZMER, P_DETAL, P_VHOD = 'bolshe_predela', 'detal_poteryana_pri_szhatii', 'net_vhoda'


def _brat(imya: str):
    """Соседний модуль: из пакета конвейера (шаг) или как отдельный файл (скрипт, тесты)."""
    import importlib
    if __package__:
        try:
            return importlib.import_module(f'{__package__}.{imya}')
        except ImportError:
            pass
    return importlib.import_module(imya)


def upakovat(src: str, dst: str, limit: int = PREDEL, phone=None, kadr=None, szhat_f=None, priemka_f=None, rab=None, kodek: str = 'jpeg') -> dict:
    """ШАГ УПАКОВКИ конвейера (dop `upak_kak_nesz`, Z167-n13; вместо `shag_upak.upakovat`): src (форма + краска как есть, БЕЗ правки цвета) → три цели по граням
    (`szhat`) → автоприёмка против src (`upak_priemka.priemka`: 9 кадров + 2 крупных) → самый лёгкий прошедший → dst. Возврат — как у `shag_upak.upakovat`:
    {status, prichina, chisla{}, vyhod{glb[, glb_tel]}, popytki[], detali[]}. Нет ни одного прошедшего — `ne_proshla` (файлов нет); приёмку не снять (нет рендера) или мерка
    не измерена (`vybor.status = review`, Z167-n32) — `ne_provereno` с причиной (договор: непроверенное не выглядит готовым). Подмены `szhat_f`, `priemka_f`, `phone`, `kadr` — для тестов. Телефонная копия — как у прежней упаковки."""
    import shutil
    import tempfile
    import time
    SU = _brat('shag_upak')
    t0 = time.time()
    res = {'status': NE_PROVERENO, 'prichina': '', 'chisla': {}, 'vyhod': {}, 'popytki': [], 'detali': []}
    if not os.path.exists(src):
        res['prichina'] = P_VHOD
        return res
    szhat_f = szhat_f or szhat
    with tempfile.TemporaryDirectory(prefix='upak-nesz-', dir=os.environ.get('SLIM_TMP') or None) as td:
        papka = os.path.join(td, 'n')
        z = szhat_f(src, papka, predel=limit, **({'kodek': kodek} if kodek != 'jpeg' else {}))        # JPEG — вызов как раньше (подмены тестов без параметра кодека работают)
        res['chisla'].update(bytes_vhod=os.path.getsize(src), granej_vhod=z.get('granej_vhod'), predel_bajt=limit, rezhim='kak_nesz', **({'kodek': kodek} if kodek != 'jpeg' else {}))
        varianty = z.get('varianty') or {}
        for i, (cel, v) in enumerate(sorted(varianty.items(), key=lambda kv: -int(kv[0])), 1):
            row = {'stupen': i, 'cel_granej': int(cel), 'storona': 4096, 'kachestvo': v.get('q'), 'dolya_granej': round(min(1.0, int(cel) / max(1, z.get('granej_vhod') or 1)), 3), 'ok': v.get('status') == PROSHLA, 'bayt': v.get('bajt')}
            if not row['ok']:
                row['prichina'] = v.get('prichina') or P_RAZMER
            res['popytki'].append(row)
        if not any(x['ok'] for x in res['popytki']):
            res['status'] = NE_PROSHLA
            res['prichina'] = res['popytki'][0].get('prichina', P_RAZMER) if res['popytki'] else P_RAZMER
            res['chisla']['vremya_s'] = round(time.time() - t0, 1)
            return res
        try:
            priemka_f = priemka_f or _brat('upak_priemka').priemka
            m = priemka_f(src, papka, rab=rab or os.path.join(td, 'rab'))
        except Exception as e:  # noqa: BLE001 — нет рендера/браузера: приёмку не снять, готовым не называем
            res['prichina'] = f'приёмка кадров не снята: {type(e).__name__}: {str(e)[:160]}'
            res['chisla']['vremya_s'] = round(time.time() - t0, 1)
            return res
        vyb = (m.get('vybor') or {}).get('vybran')
        for x in res['popytki']:
            k = f"{x['cel_granej'] // 1000}k"
            if x['ok'] and k in m.get('varianty', {}):
                x['kadry_prochli'] = bool(m['varianty'][k]['vse_kadry_prochli'])
                x['plohie_kadry'] = m['varianty'][k]['plohie_kadry'][:4]
                if m['varianty'][k].get('ne_izmereno_kadry'):
                    x['ne_izmereno_kadry'] = m['varianty'][k]['ne_izmereno_kadry'][:4]
        if not vyb and (m.get('vybor') or {}).get('status') == 'review':     # Z167-n32: не измерено ≠ прошло и ≠ «деталь потеряна» — на проверку человеку
            ne_izm = sorted({p for x in res['popytki'] for p in x.get('ne_izmereno_kadry', [])})
            res['prichina'] = 'не измерено: ' + (', '.join(sorted({p.split(':', 1)[-1] for p in ne_izm})) or '?')
            res['detali'] = ne_izm[:6]
            res['chisla']['vremya_s'] = round(time.time() - t0, 1)
            return res
        if not vyb:
            res['status'] = NE_PROSHLA
            res['prichina'] = P_DETAL
            res['detali'] = sorted({p for x in res['popytki'] for p in x.get('plohie_kadry', [])})[:6]
            res['chisla']['vremya_s'] = round(time.time() - t0, 1)
            return res
        shutil.copyfile(m['varianty'][vyb]['put'], dst)
        kad = m['varianty'][vyb]['kadry']
        vz = varianty[str(int(vyb[:-1]) * 1000)]
        res['chisla'].update(bytes=os.path.getsize(dst), cel_granej=int(vyb[:-1]) * 1000, granej=vz.get('granej'), kachestvo_jpeg=vz.get('q'), jpeg_bez_perekodirovki=vz.get('jpeg_bez_perekodirovki'),
                             ssim_min=min(c['ssim'] for c in kad.values() if c.get('ssim') is not None), de_med_max=max(c['de_med'] for c in kad.values()),
                             de_p95_max=max(c['de_p95'] for c in kad.values()), iou_min=min(c['iou'] for c in kad.values()),
                             pyatno_max=max(max(c.get('svetloe_pyatno') or 0, c.get('temnoe_pyatno') or 0) for c in kad.values()), kadrov=len(kad), vybran=vyb)
    res['status'], res['prichina'] = PROSHLA, ''
    res['vyhod']['glb'] = [dst, SU.sha256_file(dst)]
    kadr = kadr or (SU.kadr_tel if phone is None else None)
    if phone is None:
        import phone_copy as PC
        phone = PC.make
    SU._telefon(res, dst, phone, kadr)
    res['chisla']['vremya_s'] = round(time.time() - t0, 1)
    return res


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
