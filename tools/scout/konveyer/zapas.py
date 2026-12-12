"""МОДЕЛЬ КОДОМ, КОГДА НЕЙРОСЕТЬ НЕ ДАЛА (план `konveyer-75-vse-01.md`: отказ put, два сбоя gen, потолок денег; З19 «каждый отказ — файл и пометка»).

Коробка Ш×В×Г по карточке, спереди (+Z) фото товара. Это не шаг конвейера и не «готово»: в паспорт пишется `zapas` {fayl, pochemu, sha},
файл — `<товар>/kodom/zapas.glb` (путь с «/kodom» счётчик страницы относит к «кодом»). Появилась настоящая модель — запись снимается.
Без всех трёх мер коробку не строим (владелец TG 5663: напольное только с размерами) — товар остаётся в «не дошёл».
numpy, PIL и trimesh грузятся внутри функций.
"""
from __future__ import annotations

import io
import os

from . import kontrakt as K

MODELI = ('glb', 'glb_cvet', 'glb_forma', 'glb_syroy')
FAJL = os.path.join('kodom', 'zapas.glb')
SBOEV_DO_ZAPASA = 2                  # столько вызовов шага без результата — дальше модель кодом
FOTO_PX = 900


def schitat_sboj(pas, imya: str, status: str) -> None:
    """Шаг ВЫЗВАЛИ, а результата нет. «Не запускался» (потолок, --suho, отказ выше) сюда не попадает — зовёт только место вызова."""
    sboi = pas.d.get('sboi') or {}
    if status in ('ne_proshla', 'ne_provereno'):
        pas.d['sboi'] = {**sboi, imya: int(sboi.get(imya, 0)) + 1}
    elif imya in sboi:                                    # получилось — счёт подряд начинается заново
        pas.d['sboi'] = {k: v for k, v in sboi.items() if k != imya}
    else:
        return
    pas.zapisat()


def pochemu_nuzhna(pas, fayly: dict, potolok: float) -> str:
    """'' — коробка не нужна; иначе пометка «не дошёл: шаг — почему»."""
    if any(fayly.get(m) and os.path.isfile(fayly[m]) for m in MODELI):
        return ''
    sboi = pas.d.get('sboi') or {}
    for imya in ('put', 'gen'):
        z = pas.zapis(imya)
        if not z or z['status'] not in ('ne_proshla', 'ne_provereno'):
            continue
        prichina = str(z.get('prichina') or 'причина не названа')
        ochered = potolok > 0 and ('потолок денег' in prichina or 'предохранитель' in prichina)
        if (imya == 'put' and z['status'] == 'ne_proshla') or int(sboi.get(imya, 0)) >= SBOEV_DO_ZAPASA or (imya == 'gen' and ochered):
            return f'не дошёл: {imya} — {prichina}'
    return ''


def razmery(nomer: str, pas_d: dict, dop: dict) -> tuple | None:
    """(Ш, В, Г) в см — из входа прогона, иначе из паспорта. Не все три — None."""
    for rz in ((dop.get('razmery') or {}).get(nomer), (pas_d.get('vhod') or {}).get('razmery')):
        try:
            tri = tuple(float(rz[x]) for x in ('sh', 'v', 'g'))
        except (KeyError, TypeError, ValueError):
            continue
        if min(tri) > 0:
            return tri
    return None


def foto(nomer: str, fayly: dict, dop: dict) -> str | None:
    for p in (fayly.get('rgba'), os.path.join(dop.get('vyrezki') or '', nomer.replace(':', '_', 1) + '.png') if dop.get('vyrezki') else None):
        if p and os.path.isfile(p):
            return p
    return None


def korobka_glb(kartinka: str | None, dst: str, sh: float, v: float, g: float) -> None:
    """Серая коробка по размеру; перед ней лист с фото (если есть), вписанный в грань без искажения. Центр — начало координат."""
    import numpy as np
    import trimesh
    from PIL import Image
    from trimesh.visual import TextureVisuals
    from trimesh.visual.material import PBRMaterial
    w, h, t = sh / 100, v / 100, g / 100
    korob = trimesh.creation.box(extents=(w, h, t))
    korob.visual = TextureVisuals(uv=np.zeros((len(korob.vertices), 2)),
                                  material=PBRMaterial(name='korobka', baseColorFactor=[0.55, 0.53, 0.5, 1.0], metallicFactor=0.0, roughnessFactor=0.9))
    scena = trimesh.Scene()
    scena.add_geometry(korob, geom_name='korobka', node_name='korobka')
    if kartinka:
        im = Image.open(kartinka).convert('RGBA')
        ramka = im.getchannel('A').point(lambda a: 255 if a > 127 else 0).getbbox()
        if ramka:
            im = im.crop(ramka)
            polotno = Image.new('RGB', im.size, (255, 255, 255))
            polotno.paste(im, mask=im.getchannel('A'))
            polotno.thumbnail((FOTO_PX, FOTO_PX))
            k = min(w / polotno.width, h / polotno.height)
            x, y, z = polotno.width * k / 2, polotno.height * k / 2, t / 2 + 0.002
            buf = io.BytesIO()
            polotno.save(buf, 'JPEG', quality=85)
            buf.seek(0)
            list_ = trimesh.Trimesh(vertices=[[-x, -y, z], [x, -y, z], [x, y, z], [-x, y, z]], faces=[[0, 1, 2], [0, 2, 3]], process=False)
            list_.visual = TextureVisuals(uv=np.array([[0, 0], [1, 0], [1, 1], [0, 1]], float),
                                          material=PBRMaterial(name='foto', baseColorTexture=Image.open(buf), metallicFactor=0.0, roughnessFactor=0.9))
            scena.add_geometry(list_, geom_name='foto', node_name='foto')
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    scena.export(dst)


def zakryt(tovar, pas, dop: dict, potolok: float, log=print) -> None:
    """Зовётся в конце прогона по каждому товару: нужна коробка — строим, появилась настоящая модель — снимаем запись."""
    pochemu = pochemu_nuzhna(pas, tovar.fayly, potolok)
    if not pochemu:
        if pas.d.pop('zapas', None) is not None:
            pas.zapisat()
        return
    tri = razmery(tovar.nomer, pas.d, dop)
    dst = os.path.join(tovar.papka, FAJL)
    if tri is None:
        log(f'   {K.korotkij_nomer(tovar.nomer)}: модели кодом нет — известны не все три меры ({pochemu})')
        return
    try:
        korobka_glb(foto(tovar.nomer, tovar.fayly, dop), dst, *tri)
    except Exception as e:  # noqa: BLE001 — коробка не должна ронять прогон
        log(f'   {K.korotkij_nomer(tovar.nomer)}: модель кодом не построена ({type(e).__name__}: {str(e)[:120]})')
        return
    pas.d['zapas'] = {'fayl': FAJL, 'pochemu': pochemu[:400], 'sha': K.sha_fayla(dst), 'razmery_sm': list(tri)}
    pas.zapisat()
