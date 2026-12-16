"""Шаг к3 «дозаливка непрокрашенного» после покраски — для всех типов товаров (T-20261212-18, правило директора 13.12). Бесплатно, на наших ядрах.

Отдельный шаг `dozalivka` в `shagi-k3.json` (перед `cvet`): шаг gen и его кэш краски не трогает, готовые товары платно не пересчитываются. Вход — `glb_forma` (нет — `glb_syroy` по
`zamena_vhoda`), выход — `glb_shvy` (свой файл, чужой не переписывается) и только если что-то залито; `cvet` и `upak` берут его вместо формы.

Непрокрашенный тексель — «белёсый»: светлее и бесцветнее материала самой модели (L − медиана > `dl` и хрома < `hroma_k` × медианной). Светлое бесцветное бывает и настоящим цветом товара (белые
ножки, ручки, ящики), поэтому модель сверяется с фото: есть такое на фото (доля ≥ `foto_max`) — отличить нельзя, файл не трогаем, `ne_provereno`. Иначе дозаливка соседним цветом той же
поверхности (`salad/trellis/tex_fill.py` `fill`). У бесцветного товара (белый, серый, чёрный) проверка своя: заметно светлых мест на модели
нет — чисто, есть — глазом, заливки нет, и в GLB меняется ТОЛЬКО картинка цвета: карта блеска, материал, нормали и сетка остаются как были (`tex_fill.write_glb` их выбрасывает).
Пороги — `rules/dozalivka.json`.
"""
from __future__ import annotations

import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
for _p in (os.path.join(SCOUT, 'salad', 'trellis'), os.path.join(os.path.dirname(SCOUT), 'assets')):
    if _p not in sys.path:
        sys.path.append(_p)

ITOG_CHISTO, ITOG_ZALITO, ITOG_BRAK, ITOG_NE = 'chisto', 'zalito', 'brak', 'ne_provereno'


def pravila() -> dict:
    with open(os.path.join(SCOUT, 'rules', 'dozalivka.json'), encoding='utf-8') as f:
        return json.load(f)


def _lab(rgb):
    import tex_fill as TF
    return TF.rgb2lab(rgb.reshape(-1, 3))


def _belyosye(lab, mediany: tuple, R: dict):
    import numpy as np
    mL, mC = mediany
    return (lab[:, 0] - mL > R['dl']) & (np.hypot(lab[:, 1], lab[:, 2]) < mC * R['hroma_k'])


def _mediany(lab) -> tuple:
    import numpy as np
    return float(np.median(lab[:, 0])), float(np.median(np.hypot(lab[:, 1], lab[:, 2])))


def _zamenit_cvet(src: str, dst: str, kartinka) -> None:
    """Тот же GLB с другой картинкой базового цвета (одна на файл); остальные куски бинарника переносятся байт в байт."""
    import material_stage as MS
    from PIL import Image
    doc, binb = MS.read_glb(src)
    bazy = {doc['textures'][m['pbrMetallicRoughness']['baseColorTexture']['index']]['source']
            for m in doc.get('materials', []) if 'baseColorTexture' in m.get('pbrMetallicRoughness', {})}
    if len(bazy) != 1:
        raise ValueError(f'картинок цвета {len(bazy)}, ждём одну')
    img = doc['images'][bazy.pop()]
    buf = io.BytesIO()
    Image.fromarray(kartinka).save(buf, format='PNG')
    novyj = bytearray()
    for i, v in sorted(enumerate(doc['bufferViews']), key=lambda p: p[1].get('byteOffset', 0)):
        o = v.get('byteOffset', 0)
        kusok = buf.getvalue() if i == img['bufferView'] else binb[o:o + v['byteLength']]
        novyj += b'\0' * (-len(novyj) % 4)
        v['byteOffset'], v['byteLength'] = len(novyj), len(kusok)
        novyj += kusok
    img['mimeType'] = 'image/png'
    doc['buffers'][0]['byteLength'] = len(novyj)
    MS.write_glb(dst, doc, bytes(novyj))


def proverit(glb: str, rgba: str, R: dict | None = None) -> dict:
    """Меряет и при нужде дозаливает `glb` НА МЕСТЕ → {'itog': chisto | zalito | brak | ne_provereno, 'prichina', 'chisla'}. Файл меняется только при `zalito` (и `brak` после заливки)."""
    import numpy as np
    from PIL import Image
    from scipy import ndimage

    import tex_coverage as TC
    import tex_fill as TF
    R = R or pravila()
    chisla = {'nepokrasheno_porog': R['brak_ot']}

    def itog(kod, prichina=''):
        chisla['nepokrasheno_itog'] = kod
        return {'itog': kod, 'prichina': prichina, 'chisla': chisla}

    im = np.asarray(Image.open(rgba).convert('RGBA'))
    vnutri = ndimage.binary_erosion(im[..., 3] > 200, iterations=int(R['erozia_foto_px']))
    if not vnutri.any():
        return itog(ITOG_NE, 'в вырезке нет товара — сверить не с чем')
    foto = _lab(im[..., :3][vnutri])
    med_foto = _mediany(foto)
    bescvetnyj = med_foto[1] < R['hroma_min']                                    # белый/серый/чёрный: по хроме непрокрашенное не отличить — своя проверка по светлоте
    svetlye = lambda lab, med: float((lab[:, 0] - med[0] > R['bescvetnyj_dl']).mean())      # заметно светлее материала
    chisla['nepokrasheno_foto'] = round(svetlye(foto, med_foto) if bescvetnyj else float(_belyosye(foto, med_foto, R).mean()), 4)

    geoms = TC.load_geoms(glb)
    if len(geoms) != 1:
        return itog(ITOG_NE, f'в модели {len(geoms)} сеток, ждём одну')
    g = geoms[0]
    ctr, size = TF.frame_of(geoms)
    T = TF._grid(g)
    ti = TF.Tex(g, (g['V'] - ctr) / size, T, None).ti                            # тексели внутри островков развёртки
    tex = g['tex'] if g['tex'].shape[:2] == (T, T) else np.asarray(Image.fromarray(g['tex']).resize((T, T), Image.BILINEAR))
    lab = _lab(tex.reshape(-1, 3)[ti])
    mediany = _mediany(lab)
    if bescvetnyj:                                                              # заливки тут нет: светлое может быть деталью товара. Чисто — только если светлых пятен нет вовсе
        dolya = svetlye(lab, mediany)
        chisla['nepokrasheno_do'] = chisla['nepokrasheno_posle'] = round(dolya, 4)
        if max(med_foto[0], mediany[0]) > R['belyj_l']:                        # белое: непрокрас не светлее материала настолько, чтобы его увидеть
            return itog(ITOG_NE, 'товар белый: непрокрашенное по светлоте не отличить — посмотреть глазом')
        if dolya <= R['brak_ot']:
            return itog(ITOG_CHISTO)
        return itog(ITOG_NE, f"товар бесцветный: на модели {dolya * 100:.1f} % заметно светлых мест (на фото {chisla['nepokrasheno_foto'] * 100:.1f} %) — посмотреть глазом")
    bel = _belyosye(lab, mediany, R)
    chisla['nepokrasheno_do'] = round(float(bel.mean()), 4)
    if chisla['nepokrasheno_foto'] >= R['foto_max']:
        return itog(ITOG_NE, f"на фото есть светлое бесцветное ({chisla['nepokrasheno_foto'] * 100:.1f} %) — непрокрашенное от него не отличить")
    if bel.mean() < R['zalivat_ot']:
        chisla['nepokrasheno_posle'] = chisla['nepokrasheno_do']
        return itog(ITOG_CHISTO)
    if bel.mean() > R['dolya_max']:
        chisla['nepokrasheno_posle'] = chisla['nepokrasheno_do']
        return itog(ITOG_BRAK, f'непрокрашено: белёсого {bel.mean() * 100:.0f} % — заливать неоткуда')

    ostrov, pyatno = np.zeros(T * T, bool), np.zeros(T * T, bool)
    ostrov[ti] = True
    pyatno[ti[bel]] = True
    pyatno = ndimage.binary_dilation(pyatno.reshape(T, T), iterations=int(R['kaima_px']))      # кайма пятна — тоже не образец цвета
    res = TF.fill(geoms, [ostrov.reshape(T, T) & ~pyatno])
    zalitaya = np.asarray(res['tex'][0])[..., :3]
    posle = float(_belyosye(_lab(zalitaya.reshape(-1, 3)[ti]), mediany, R).mean())
    chisla['nepokrasheno_posle'] = round(posle, 4)
    _zamenit_cvet(glb, glb + '.doz', zalitaya)
    os.replace(glb + '.doz', glb)
    if posle > R['brak_ot']:
        return itog(ITOG_BRAK, f"непрокрашено: после дозаливки белёсого {posle * 100:.1f} % (порог {R['brak_ot'] * 100:.0f} %)")
    return itog(ITOG_ZALITO)


def run(tovar, kontekst):
    """Шаг «dozalivka» по договору `kontrakt.py`: `glb_forma` + `rgba` → `glb_shvy` (только если залито); числа до/после и порог — в паспорт."""
    import shutil

    from tools.scout.konveyer import kodom as KD
    from tools.scout.konveyer import kontrakt as K
    if KD.est(tovar):
        return K.ne_primenyaetsya('модель строит код — краски генератора нет')
    try:
        try:                                                                    # К5.2 P3: после проекции фото в развёртку (шаг proekciya) заливаем её результат, а не форму до проекции
            src = tovar.fayl('glb_proekciya')
        except (K.NetFayla, K.KontraktError):
            src = tovar.fayl('glb_forma')
        foto = tovar.fayl('rgba')
    except K.NetFayla as e:
        return K.ne_provereno(str(e))
    dst = tovar.novyj_put('glb_shvy')
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(src, dst)
    try:
        r = proverit(dst, foto)
    except Exception as e:  # noqa: BLE001 — сбой проверки не брак товара: «не проверено» ≠ «чисто»
        r = {'itog': ITOG_NE, 'prichina': f'сбой дозаливки: {type(e).__name__}: {str(e)[:120]}', 'chisla': {'nepokrasheno_itog': ITOG_NE}}
    zalito = r['itog'] in (ITOG_ZALITO, ITOG_BRAK) and K.sha_fayla(dst) != K.sha_fayla(src)
    if not zalito:
        os.remove(dst)                                                          # копия без изменений дальше не нужна: идёт прежний файл
    vyhod = {'glb_shvy': dst} if zalito else {}
    if r['itog'] == ITOG_NE:
        return K.ne_provereno('непрокрашено не проверено: ' + r['prichina'], chisla=r['chisla'])
    status = 'ne_proshla' if r['itog'] == ITOG_BRAK else 'proshla'
    return K.Rezultat(status=status, prichina=r['prichina'], chisla=r['chisla'], vyhod=vyhod)
