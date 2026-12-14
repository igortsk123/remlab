#!/usr/bin/env python3
"""Перекраска списка моделей ТОЛЬКО шагом цвета — в отдельную папку (владелец TG 2987: «где краска налезает — исправишь эти модели»). 0 долл.

perekraska.py --spisok spisok.txt --out <папка>   (строка списка: «k<N> <путь к pasport.json прежнего прогона>»)
Прежние прогоны и паспорта не меняются, форма и хеш gen не трогаются: вход шага копируется в <out>/<k>_<товар>/.
Повторный запуск продолжает с места (готовые товары пропускает). Итог — <out>/svod.txt и листы kadry-N.png (фото | было | стало).
"""
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../../..')))


def odin(k: str, pasport: str, out: str) -> dict:
    from tools.scout.konveyer import kontrakt as K
    from tools.scout.konveyer import nalezanie as NZ
    from tools.scout.konveyer import shag_cvet, shag_cvet_k2
    src = os.path.dirname(pasport)
    imya = os.path.basename(src)
    d = os.path.join(out, f'{k}_{imya}')
    os.makedirs(d, exist_ok=True)
    fayly = {}
    for logich, f in K.IMYA_FAYLA.items():
        p = os.path.join(src, f)
        if logich in ('rgba', 'glb_syroy', 'glb_forma', 'glb_shvy', 'glb_postavlen') and os.path.isfile(p):
            fayly[logich] = shutil.copy(p, os.path.join(d, f))
    if os.path.isdir(src + '/chasti'):
        shutil.copytree(src + '/chasti', d + '/chasti', dirs_exist_ok=True)
    if not ('glb_shvy' in fayly or 'glb_forma' in fayly):
        return {'статус': 'нужна форма', 'причина': 'glb_forma/glb_shvy убраны чисткой — сперва шаг формы из glb_syroy'}
    tovar = K.Tovar(nomer=imya.replace('_', ':', 1), papka=d, fayly=fayly)
    ctx = K.Kontekst(papka_progona=out, dop={'cvet_odin_cvet_bez_chastej': True})
    r = (shag_cvet_k2 if k == 'k2' else shag_cvet).run(tovar, ctx)
    itog = {'статус': r.status, 'причина': r.prichina}
    novaya = next((p for p in (os.path.join(d, K.IMYA_FAYLA['glb_cvet']), d + '/cvet-neproverennyj.glb') if os.path.isfile(p)), None)
    staraya = os.path.join(src, K.IMYA_FAYLA['glb_cvet'])
    itog.update(novaya=novaya, staraya=staraya if os.path.isfile(staraya) else src + '/glb.glb', foto=fayly.get('rgba'))
    do = fayly.get('glb_shvy') or fayly.get('glb_forma')
    for klyuch, glb in (('налезание_было', staraya), ('налезание_стало', novaya)):
        try:
            itog[klyuch] = round(NZ.utyanuto(do, glb, None), 3)
        except Exception:  # noqa: BLE001 — другая сетка (поставленная) или нет файла: числа нет
            itog[klyuch] = None
    return itog


def list_kadrov(gotovye: list, out: str) -> None:
    import numpy as np
    from PIL import Image, ImageDraw
    from tools.scout.konveyer import shag_cvet_k2 as K2
    for part in range(0, len(gotovye), 12):
        s = Image.new('RGB', (2 * 920, 6 * 320), (255, 255, 255))
        for i, (imya, it) in enumerate(gotovye[part:part + 12]):
            ox, oy = (i % 2) * 920, (i // 2) * 320
            foto = Image.open(it['foto']).convert('RGBA')
            bg = Image.new('RGBA', foto.size, (255, 255, 255, 255))
            bg.alpha_composite(foto)
            bg.thumbnail((300, 300))
            s.paste(bg.convert('RGB'), (ox, oy + 18))
            for n, glb in enumerate((it['staraya'], it['novaya'])):
                try:
                    s.paste(Image.fromarray(np.asarray(K2.kadr_tura(glb, it['foto'], 25.0, 18.0, 300))[..., :3].astype(np.uint8)), (ox + 305 * (n + 1), oy + 18))
                except Exception as e:  # noqa: BLE001
                    print('нет кадра', imya, type(e).__name__, str(e)[:80], flush=True)
            ImageDraw.Draw(s).text((ox + 4, oy + 3), f'{part + i + 1}) {imya}: foto | bylo | stalo', fill=(0, 0, 0))
        s.save(f'{out}/kadry-{part // 12 + 1}.png')


def _metka(out: str, k: str, pasport: str) -> str:
    return os.path.join(out, f'{k}_{os.path.basename(os.path.dirname(pasport))}', 'itog.json')


def zapisat(metka: str, k: str, it: dict) -> None:
    os.makedirs(os.path.dirname(metka), exist_ok=True)
    with open(metka, 'w', encoding='utf-8') as f:
        json.dump(it, f, ensure_ascii=False, default=str)
    print(k, os.path.basename(os.path.dirname(metka)), it['статус'], str(it.get('причина'))[:100], it.get('налезание_было'), it.get('налезание_стало'), flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--spisok')
    ap.add_argument('--out', required=True)
    ap.add_argument('--odin', nargs=2, metavar=('K', 'PASPORT'), help='один товар (так main зовёт сам себя)')
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    if a.odin:
        try:
            it = odin(a.odin[0], a.odin[1], a.out)
        except Exception as e:  # noqa: BLE001 — один товар не валит список
            it = {'статус': 'сбой', 'причина': f'{type(e).__name__}: {str(e)[:200]}'}
        zapisat(_metka(a.out, *a.odin), a.odin[0], it)
        return 0
    for line in open(a.spisok, encoding='utf-8'):
        if not line.strip():
            continue
        k, pasport = line.split()
        metka = _metka(a.out, k, pasport)
        if os.path.isfile(metka):
            continue
        # отдельным процессом: тяжёлая модель (нехватка памяти) убивает только его, память между товарами освобождается
        rc = subprocess.run([sys.executable, '-u', os.path.abspath(__file__), '--odin', k, pasport, '--out', a.out]).returncode
        if not os.path.isfile(metka):
            zapisat(metka, k, {'статус': 'сбой', 'причина': f'процесс товара умер (rc={rc}; -9 — не хватило памяти)'})
    vse = [(os.path.basename(os.path.dirname(p)), json.load(open(p, encoding='utf-8'))) for p in sorted(glob.glob(a.out + '/*/itog.json'))]
    with open(a.out + '/svod.txt', 'w', encoding='utf-8') as f:
        for imya, it in vse:
            f.write(f"{imya}\t{it['статус']}\tбыло {it.get('налезание_было')}\tстало {it.get('налезание_стало')}\t{str(it.get('причина'))[:160]}\n")
    list_kadrov([(i, it) for i, it in vse if it.get('novaya') and it.get('foto')], a.out)
    print('готово', len(vse))
    return 0


if __name__ == '__main__':
    sys.exit(main())
