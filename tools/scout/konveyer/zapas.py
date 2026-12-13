"""МОДЕЛЬ КОДОМ, КОГДА НЕЙРОСЕТЬ НЕ ДАЛА (план `konveyer-75-vse-01.md`: отказ put, два сбоя gen, потолок денег; З19 «каждый отказ — файл и пометка»).

Коробка Ш×В×Г по карточке, спереди (+Z) фото товара. Это не шаг конвейера и не «готово»: в паспорт пишется `zapas` {fayl, pochemu, sha},
файл — `<товар>/kodom/zapas.glb` (путь с «/kodom» счётчик страницы относит к «кодом»). Появилась настоящая модель — запись снимается.
Напольное без всех трёх мер коробку не получает (владелец TG 5663: напольное только с размерами) — остаётся в «не дошёл».
Ковру без кадра `.kover.png` или без Ш/Г — плоская плита с пометкой (директор 13.12, совет 318 P2); без Ш и Г размер плиты условный.
Декору без мер (`dimless.DEKOR_BEZ_RAZMEROV`) коробка по фото с пометкой «без размеров». Отказ put любого вида — коробка сразу: шаг бесплатный и даёт тот же ответ.
numpy, PIL и trimesh грузятся внутри функций.
"""
from __future__ import annotations

import io
import json
import os

from . import kontrakt as K
from . import pamyat as PM

MODELI = ('glb', 'glb_cvet', 'glb_forma', 'glb_postavlen', 'glb_syroy')
FAJL = os.path.join('kodom', 'zapas.glb')
SBOEV_DO_ZAPASA = 2                  # столько вызовов шага без результата — дальше модель кодом
FOTO_PX = 900
VYSOTA_BEZ_RAZMERA_SM = 40.0         # декор, у которого не известно ни высоты, ни ширины
TOLSHCHINA_KOVRA_SM = 1.0            # ковру вместо коробки — плоская плита: объёмом ковёр не делаем (слово владельца)
KOVER_BEZ_RAZMERA_SM = 100.0         # сторона условной плиты, когда не известны ни Ш, ни Г


def schitat_sboj(pas, imya: str, status: str, prichina: str = '') -> None:
    """Шаг ВЫЗВАЛИ, а результата нет. «Не запускался» (потолок, --suho, отказ выше) сюда не попадает — зовёт только место вызова.
    «Ждёт ресурса» — не сбой товара: иначе два забитых диска подменяли бы модель коробкой."""
    if PM.zhdet_li(prichina):
        return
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
        if PM.zhdet_li(prichina):
            continue
        ochered = potolok > 0 and ('потолок денег' in prichina or 'предохранитель' in prichina)
        if imya == 'put' or int(sboi.get(imya, 0)) >= SBOEV_DO_ZAPASA or (imya == 'gen' and ochered):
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


def rol(nomer: str, pas_d: dict, dop: dict) -> str:
    """Тип товара там же, где его берёт шаг put: вход вырезок, `dop['roli']`, паспорт."""
    try:
        with open(os.path.join(dop.get('vyrezki') or '', 'inputs.json'), encoding='utf-8') as f:
            iz_vhoda = json.load(f)[nomer]['role']
    except (OSError, ValueError, KeyError, TypeError):
        iz_vhoda = None
    return str(iz_vhoda or (dop.get('roli') or {}).get(nomer) or (pas_d.get('vhod') or {}).get('role') or '')


def razmery_dekora(nomer: str, pas_d: dict, dop: dict, kartinka: str | None) -> tuple:
    """Декор без всех мер: известное берём; высота, если не из чего, 40 см; ширина — по пропорции фото; глубина — половина меньшей стороны."""
    izv = {}
    for rz in ((dop.get('razmery') or {}).get(nomer), (pas_d.get('vhod') or {}).get('razmery')):
        for x in ('sh', 'v', 'g'):
            try:
                if float(rz[x]) > 0:
                    izv.setdefault(x, float(rz[x]))
            except (KeyError, TypeError, ValueError):
                pass
    prop = 1.0
    if kartinka:
        try:
            from PIL import Image
            with Image.open(kartinka) as im:
                a = im.convert('RGBA').getchannel('A').point(lambda p: 255 if p > 127 else 0)
                x0, y0, x1, y1 = a.getbbox() or (0, 0, *im.size)
            prop = (x1 - x0) / (y1 - y0)
        except Exception:  # noqa: BLE001 — без пропорции коробка квадратная
            pass
    v = izv.get('v') or (izv['sh'] / prop if 'sh' in izv else VYSOTA_BEZ_RAZMERA_SM)
    sh = izv.get('sh') or v * prop
    return round(sh, 1), round(v, 1), round(izv.get('g') or min(sh, v) / 2, 1)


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


def kover_bez_modeli(tovar, pas, dop: dict) -> tuple | None:
    """Ковёр, которому put плоскость не построил (нет кадра `.kover.png` или Ш/Г): → (пометка, (Ш, толщина, Г), размер условный?). Иначе None."""
    from . import kodom as KD
    z = pas.zapis('put')
    if not z or z['status'] not in ('ne_primenyaetsya', 'ne_proshla') or not KD.kover(rol(tovar.nomer, pas.d, dop)) or KD.est(tovar):
        return None
    if any(tovar.fayly.get(m) and os.path.isfile(tovar.fayly[m]) for m in MODELI):
        return None
    mery = {}
    for rz in ((dop.get('razmery') or {}).get(tovar.nomer), (pas.d.get('vhod') or {}).get('razmery')):
        for x in ('sh', 'g'):
            try:
                if float(rz[x]) > 0:
                    mery.setdefault(x, float(rz[x]))
            except (KeyError, TypeError, ValueError):
                pass
    net = []
    if not (dop.get('vyrezki') and os.path.isfile(os.path.join(dop['vyrezki'], tovar.nomer.replace(':', '_', 1) + '.kover.png'))):
        net.append('кадра')
    if len(mery) < 2:
        net.append('размера')
    if not net:
        return None
    sh = mery.get('sh') or mery.get('g') or KOVER_BEZ_RAZMERA_SM
    return 'не дошёл: нет ' + ' и '.join(net), (sh, TOLSHCHINA_KOVRA_SM, mery.get('g') or sh), len(mery) < 2


def zakryt(tovar, pas, dop: dict, potolok: float, log=print) -> None:
    """Зовётся в конце прогона по каждому товару: нужна коробка — строим, появилась настоящая модель — снимаем запись."""
    kover = kover_bez_modeli(tovar, pas, dop)
    pochemu = kover[0] if kover else pochemu_nuzhna(pas, tovar.fayly, potolok)
    if not pochemu:
        if pas.d.pop('zapas', None) is not None:
            pas.zapisat()
        return
    tri, neizvesten = (kover[1], kover[2]) if kover else (razmery(tovar.nomer, pas.d, dop), False)
    dst = os.path.join(tovar.papka, FAJL)
    kartinka = None if kover else foto(tovar.nomer, tovar.fayly, dop)      # плита: на торце в 1 см фото не видно
    if tri is None:
        from .. import dimless as DL
        if not DL.mozhno_bez_razmerov(rol(tovar.nomer, pas.d, dop)):
            log(f'   {K.korotkij_nomer(tovar.nomer)}: модели кодом нет — известны не все три меры ({pochemu})')
            return
        tri, pochemu, neizvesten = razmery_dekora(tovar.nomer, pas.d, dop, kartinka), pochemu[:380] + ' (без размеров)', True
    try:
        korobka_glb(kartinka, dst, *tri)
    except Exception as e:  # noqa: BLE001 — коробка не должна ронять прогон
        log(f'   {K.korotkij_nomer(tovar.nomer)}: модель кодом не построена ({type(e).__name__}: {str(e)[:120]})')
        return
    pas.d['zapas'] = {'fayl': FAJL, 'pochemu': pochemu[:400], 'sha': K.sha_fayla(dst), 'razmery_sm': list(tri)}
    if neizvesten:
        pas.d['zapas']['razmer_neizvesten'] = True      # razmery_sm тут — условная коробка по пропорции фото, не размер товара
    pas.zapisat()
