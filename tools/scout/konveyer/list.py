"""Шаг «лист» конвейера 75 (P0-7, план konveyer-75-plan-itog.md): лист товара для глаза директора и владельца.

Не рисует сам: собирает из готового `tools/assets/sides_sheet.py` (Chromium + three.js 0.186.1 — та же версия и те же числа света, что у просмотрщика сайта,
`data/flat3d/sides-sheet.json: site`, свет тура: экспозиция 0,9, RoomEnvironment + полусфера + солнце, Neutral tone mapping):
  • ряд 1 — «6 сторон без света»: фото + перед, 3/4, бок, зад, другой бок, верх при нейтральном свете подгонки (по цвету и форме, без игры света);
  • ряд 2 — те же 6 сторон при свете сайта (так модель видит покупатель);
  • вид «перед» — СТРОГО спереди (высота камеры 0°): камера на 12° сверху давала ложную «крышку» (приёмка 11.12); остальные виды — как в правилах листа.
Один лист = одна PNG `list.png` (два ряда друг под другом). Лист смотрит человек: статус шага `proshla` значит «нарисованы все 12 кадров», а не «модель хорошая»;
не нарисовалось (нет playwright, нет файла, не все виды) — `ne_provereno` с причиной, никогда не `proshla`.

Пакетную съёмку на машине кнопки «Сделать фото» НЕ гонять: тяжёлое (Chromium + SwiftShader) — под `tools/ops/heavy-slot.sh`.
Запуск без конвейера: `python -m tools.scout.konveyer.list <glb> <фото.png> <папка-выхода> [азимут_фото_град]` → строка JSON.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.abspath(os.path.join(HERE, '..', '..', 'assets'))
if ASSETS not in sys.path:
    sys.path.insert(0, ASSETS)

FRONT_ELEV = 0                 # вид «перед» строго спереди: 12° сверху давали ложную «крышку» на корпусе (владелец/директор 11.12)
FRONT_NAME = 'перед'
JPEG_Q = 92                    # лист в паспорте — JPEG (имя `list` в договоре — list.jpg); качество — чтобы глаз видел ткань
THREE_VERSION = '0.186.1'      # версия three.js тура — проверяется по правилам листа (libs.three), расхождение → «не проверено»

PROSHLA, NE_PROSHLA, NE_PROVERENO, NE_PRIMENYAETSYA = 'proshla', 'ne_proshla', 'ne_provereno', 'ne_primenyaetsya'
P_VHOD = 'net_vhoda'
P_VID = 'ne_vse_vidy_narisovany'
P_THREE = 'versiya_three_ne_ta'


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for blk in iter(lambda: f.read(1 << 20), b''):
            h.update(blk)
    return h.hexdigest()


def rules_for_list(sh: dict) -> dict:
    """Правила листа на этот шаг: те же, что `sides-sheet.json`, но «перед» — строго спереди. Исходные правила не меняются."""
    r = copy.deepcopy(sh)
    for v in r['views']:
        if v['name'] == FRONT_NAME:
            v['elev'] = FRONT_ELEV
    return r


def three_ok(sh: dict) -> bool:
    return f'three@{THREE_VERSION}/' in json.dumps((sh.get('site') or {}).get('libs') or {})


def sdelat_list(glb: str, foto: str | None, papka: str, az: float = 0.0, batch=None, rules: dict | None = None, node: str = 'node') -> dict:
    """→ {status, prichina, chisla{}, vyhod{list: [путь, sha]}}. `batch` и `rules` — подмена для тестов (по умолчанию `sides_sheet.batch` и `sides-sheet.json`)."""
    t0 = time.time()
    res = {'status': NE_PROVERENO, 'prichina': '', 'chisla': {}, 'vyhod': {}}
    if not os.path.exists(glb):
        res['prichina'] = P_VHOD
        return res
    import sides_sheet as SS
    batch = batch or SS.batch
    sh = rules_for_list(SS.load_rules(rules))
    if not three_ok(sh):
        res['prichina'] = P_THREE
        return res
    os.makedirs(papka, exist_ok=True)
    n_views = len(sh['views'])
    rows = {}
    item = [{'id': 'm', 'glb': glb, 'photo': foto, 'az': az}]
    for name, light in (('bez_sveta', 'fit'), ('svet_sayta', 'site')):
        sub = os.path.join(papka, name)
        t = batch(item, sub, node=node, rules=sh, light=light)
        rep = t.get('m') or {}
        png = os.path.join(sub, 'm.png')
        rows[name] = {'ok': bool(rep.get('ok')) and os.path.exists(png), 'png': png, 'notes': rep.get('notes', [])}
    res['chisla'].update(vidov_v_ryadu=n_views, front_elev=FRONT_ELEV, three=THREE_VERSION, svet_sayta=sh['site'].get('light', {}), ryady={k: v['ok'] for k, v in rows.items()})
    if not all(r['ok'] for r in rows.values()):
        res['prichina'] = P_VID
        res['chisla']['zametki'] = {k: v['notes'] for k, v in rows.items() if v['notes']}
        res['chisla']['vremya_s'] = round(time.time() - t0, 1)
        return res
    from PIL import Image
    a, b = (Image.open(rows[k]['png']).convert('RGB') for k in ('bez_sveta', 'svet_sayta'))
    sheet = Image.new('RGB', (max(a.width, b.width), a.height + b.height), 'white')
    sheet.paste(a, (0, 0))
    sheet.paste(b, (0, a.height))
    dst = os.path.join(papka, 'list.png')
    sheet.save(dst)
    res['status'] = PROSHLA
    res['vyhod']['list'] = [dst, sha256_file(dst)]
    res['chisla']['vremya_s'] = round(time.time() - t0, 1)
    return res


def podpisat(img, tekst: str, shrift: str):
    """Белая полоса над листом с переносом по словам: лист не уходит на показ без последнего слова владельца по товару (T-20261212-15)."""
    from PIL import Image, ImageDraw, ImageFont  # noqa: PLC0415
    px = max(14, img.width // 80)
    try:
        font = ImageFont.truetype(shrift, px)
    except OSError:
        font = ImageFont.load_default()
    mera = ImageDraw.Draw(img).textlength
    stroki = ['']
    for slovo in tekst.split():
        proba = f'{stroki[-1]} {slovo}'.strip()
        if stroki[-1] and mera(proba, font=font) > img.width - 2 * px:
            stroki.append(slovo)
        else:
            stroki[-1] = proba
    vysota = int(px * 1.4) * len(stroki) + px
    out = Image.new('RGB', (img.width, img.height + vysota), 'white')
    d = ImageDraw.Draw(out)
    for i, s in enumerate(stroki):
        d.text((px, px // 2 + i * int(px * 1.4)), s, fill='black', font=font)
    out.paste(img, (0, vysota))
    return out


def run(tovar, kontekst=None):
    """Шаг по договору частей (`kontrakt.py`): вход — `glb` (основная копия после упаковки) и `rgba` (фото-вырезка), выход — `list` (JPEG, имя из договора). Паспорт не пишет.
    Рисует во временной папке, в папку товара кладёт один файл; не нарисовалось — `ne_provereno` без файлов."""
    from . import kontrakt as K  # noqa: PLC0415
    try:
        glb, foto = tovar.fayl('glb'), tovar.fayl('rgba')
    except K.NetFayla as e:
        return K.ne_provereno(str(e))
    from PIL import Image
    with tempfile.TemporaryDirectory(prefix='list-', dir=os.environ.get('SLIM_TMP') or None) as td:
        r = sdelat_list(glb, foto, td, az=float(((getattr(kontekst, 'dop', None) or {}).get('az')) or 0.0))
        vyhod = {}
        if r['status'] == PROSHLA:
            dst = tovar.novyj_put('list')
            img = Image.open(r['vyhod']['list'][0]).convert('RGB')
            from . import zhurnal_tovara as ZH  # noqa: PLC0415
            slovo = ZH.poslednee_slovo(tovar.nomer)
            if slovo:
                import sides_sheet as SS  # noqa: PLC0415
                img = podpisat(img, f'Владелец: «{slovo["slova"]}»' + (f' ({slovo["tg"]})' if slovo['tg'] else ''), SS.load_rules()['font'])
            img.save(dst, 'JPEG', quality=JPEG_Q)
            vyhod = {'list': dst}
    return K.Rezultat(status=r['status'], prichina=r['prichina'], chisla=r['chisla'], vyhod=vyhod, vremya_s=r['chisla'].get('vremya_s', 0.0), dollary=0.0).proverit()


def main(argv: list) -> int:
    if len(argv) < 3:
        print(__doc__.split('\n')[0])
        return 2
    r = sdelat_list(argv[0], argv[1], argv[2], float(argv[3]) if len(argv) > 3 else 0.0)
    print(json.dumps(r, ensure_ascii=False))
    return 0 if r['status'] == PROSHLA else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
