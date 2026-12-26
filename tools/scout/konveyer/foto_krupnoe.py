"""ФОТО НА ВХОД — самое крупное годное (Z99 к6-10, владелец TG 4431, 22.12): любой товар, любой магазин с несколькими кадрами.

Правило (`rules/foto-krupnoe.json`, чисел в коде нет):
  • кадры по длинной стороне; «поровну» — в пределах `ravnye_dolya` (10 %) от самого крупного годного: из равных берётся первый по номеру, то есть главный кадр MCP
    (Z136: у тумбы кадр с открытыми дверцами обогнал закрытый на 5 % — другое состояние товара не должно выигрывать у главного кадра из-за пикселей);
  • берём первый, у которого длинная сторона ≥ `min_dlinnaya` и класс кадра (`klass_foto.klass`) из `klassy_godnye` — родная прозрачность (`gotovo`)
    или чистый однотонный фон (`studiya`); интерьер (фон не чистый, 2+ куска, касание рамки) не берём;
  • кадр не уменьшаем и не обрезаем: на вход идёт он же, на страницу — он же целиком;
  • крупных кадров нет — причина `foto_melkoe` (самый крупный N px < порога); крупные есть, чистого нет — `net_chistogo_kadra`; кадров нет — `net_foto`.
    Причина — до платного, строкой «брак: …» владельцу (код не бракует форму модели, это про вход).

`vybrat(kadry)` — чистая функция по списку {'i','size','klass'}; `razobrat(puti)` — кадры с диска (PIL + klass_foto), без сети.
"""
from __future__ import annotations

import json
import os
import sys

SCOUT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if SCOUT not in sys.path:
    sys.path.insert(0, SCOUT)

PRAVILA = os.path.join(SCOUT, 'rules', 'foto-krupnoe.json')
UMOLCHANIYA = {'enabled': True, 'min_dlinnaya': 1500, 'klassy_godnye': ['gotovo', 'studiya'], 'ravnye_dolya': 0.1}


def pravila(path: str | None = None) -> dict:
    with open(path or PRAVILA, encoding='utf-8') as f:
        return {**UMOLCHANIYA, **json.load(f)}


def dlinnaya(size) -> int:
    return max(int(size[0]), int(size[1]))


def vybrat(kadry: list, r: dict | None = None) -> dict:
    """kadry: [{'i': номер кадра, 'size': (w, h), 'klass': gotovo|studiya|interyer|None, 'pochemu': текст}] → {'i': номер или None, 'prichina': '' | код, 'tekst': пояснение, 'razbor': [...]}.
    Правило выключено — первый кадр как раньше."""
    r = r or pravila()
    razbor = [{'i': k['i'], 'dlinnaya': dlinnaya(k['size']), 'klass': k.get('klass'), 'pochemu': k.get('pochemu', '')} for k in kadry]
    if not kadry:
        return {'i': None, 'prichina': 'net_foto', 'tekst': 'в MCP нет фото', 'razbor': razbor}
    if not r['enabled']:
        return {'i': kadry[0]['i'], 'prichina': '', 'tekst': 'правило выключено — первый кадр', 'razbor': razbor}
    poryadok = sorted(razbor, key=lambda k: (-k['dlinnaya'], k['i']))
    krupnye = [k for k in poryadok if k['dlinnaya'] >= r['min_dlinnaya']]
    if not krupnye:
        return {'i': None, 'prichina': 'foto_melkoe', 'tekst': f'фото мелкое: самое крупное {poryadok[0]["dlinnaya"]} px по длинной стороне, нужно не меньше {r["min_dlinnaya"]}', 'razbor': razbor}
    godnye = [k for k in krupnye if k['klass'] in r['klassy_godnye']]
    if godnye:
        dolya = float(r.get('ravnye_dolya', UMOLCHANIYA['ravnye_dolya']))
        porog = godnye[0]['dlinnaya'] * (1 - dolya) - 1e-9          # godnye — от крупного к мелкому: первый самый крупный
        k = min((x for x in godnye if x['dlinnaya'] >= porog), key=lambda x: x['i'])
        return {'i': k['i'], 'prichina': '', 'tekst': f'кадр {k["i"]}: {k["dlinnaya"]} px, {k["klass"]}', 'razbor': razbor}
    return {'i': None, 'prichina': 'net_chistogo_kadra', 'tekst': 'крупные кадры есть, но ни одного с прозрачным или чистым фоном: ' + '; '.join(f'{k["i"]}: {k["klass"]} ({k["pochemu"]})' for k in krupnye), 'razbor': razbor}


def razobrat(puti: list, r: dict | None = None) -> list:
    """Кадры с диска → список для `vybrat` (размер, класс по `klass_foto`; оригинал = сам кадр, касание рамки проверяется по нему)."""
    from PIL import Image
    from . import klass_foto as KF

    out = []
    for i, p in enumerate(puti):
        with Image.open(p) as im:
            im.load()
            kl, pochemu, _ = KF.klass(im, im)
            out.append({'i': i, 'size': im.size, 'klass': kl, 'pochemu': pochemu})
    return out
