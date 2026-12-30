"""Шаг «лист» конвейера 75 (P0-7, план konveyer-75-plan-itog.md): лист товара для глаза директора и владельца.

Не рисует сам: собирает из готового `tools/assets/sides_sheet.py` (Chromium + three.js 0.186.1 — та же версия и те же числа света, что у просмотрщика сайта,
`data/flat3d/sides-sheet.json: site`, свет тура: экспозиция 0,9, RoomEnvironment + полусфера + солнце, Neutral tone mapping):
  • ряд 1 — фото и модель В КОМНАТЕ при свете тура (пол, стены, дверь для масштаба) + числа цвета ΔL/ΔE по частям из записи шага `cvet` и размер модели;
  • ряд «фото всех ракурсов» — всё, что ушло в модель (виды из файла входа), и другие фото карточки (канва, шаг 7);
  • «было → стало» — если модель переделана: кадр прошлой модели прямо над кадром новой (кадры храним в `<товар>/list-byl/`);
  • ряд 2 — «6 сторон без света»: фото + перед, 3/4, бок, зад, другой бок, верх при нейтральном свете подгонки (по цвету и форме, без игры света);
  • ряд 3 — те же 6 сторон при свете сайта (так модель видит покупатель);
  • ряд 4 — стыки крупно; тёмному товару свет ярче тура, чтобы швы были видны (правила `list_styki`);
  • вид «перед» — СТРОГО спереди (высота камеры 0°): камера на 12° сверху давала ложную «крышку» (приёмка 11.12); остальные виды — как в правилах листа.
Один лист = одна PNG `list.png`. Лист смотрит человек: статус шага `proshla` значит «нарисованы все кадры», а не «модель хорошая»;
не нарисовалось (нет playwright, нет файла, не все виды) — `ne_provereno` с причиной, никогда не `proshla`. Числа цвета не меряются здесь: чего нет
в паспорте, то на листе названо «не измерено».

Пакетную съёмку на машине кнопки «Сделать фото» НЕ гонять: тяжёлое (Chromium + SwiftShader) — под `tools/ops/heavy-slot.sh`.
Запуск без конвейера: `python -m tools.scout.konveyer.list <glb> <фото.png> <папка-выхода> [азимут_фото_град]` → строка JSON.
"""
from __future__ import annotations

import copy
import glob
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.abspath(os.path.join(HERE, '..', '..', 'assets'))
if ASSETS not in sys.path:
    sys.path.insert(0, ASSETS)


def _sides_sheet():
    """sides_sheet — из tools/assets: путь ставится ПЕРЕД каждым импортом, а не побочным эффектом импорта этого модуля (monkeypatch.syspath_prepend в conftest при откате возвращает sys.path и стирает ASSETS, пока list уже в sys.modules — тест красный по порядку, Z1672)."""
    if ASSETS not in sys.path:
        sys.path.insert(0, ASSETS)
    import sides_sheet  # noqa: PLC0415
    return sides_sheet

FRONT_ELEV = 0                 # вид «перед» строго спереди: 12° сверху давали ложную «крышку» на корпусе (владелец/директор 11.12)
FRONT_NAME = 'перед'
JPEG_Q = 92                    # лист в паспорте — JPEG (имя `list` в договоре — list.jpg); качество — чтобы глаз видел ткань
THREE_VERSION = '0.186.1'      # версия three.js тура — проверяется по правилам листа (libs.three), расхождение → «не проверено»

ISTORIYA = 'list-byl'           # в папке товара: seychas.png/json — кадр модели с последнего листа, ranshe.png — с модели до неё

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


def temnyj_tovar(foto: str | None, procentil: float, porog: float) -> bool:
    """Тёмный ли товар — по непрозрачным пикселям вырезки. Нет фото или не читается — False (свет остаётся туровым)."""
    if not foto:
        return False
    from PIL import Image
    try:
        im = Image.open(foto).convert('RGBA')
    except OSError:
        return False
    im.thumbnail((256, 256))
    px = sorted(y for y, a in zip(im.convert('L').tobytes(), im.getchannel('A').tobytes()) if a >= 128)
    return bool(px) and px[int((len(px) - 1) * procentil / 100)] < porog


def rules_for_styki(sh: dict, foto: str | None = None) -> dict:
    s = sh['list_styki']
    t = s['temnym']
    svet = dict(sh['site'].get('light', {}), **(t['light'] if temnyj_tovar(foto, t['procentil'], t['porog']) else {}))
    return dict(sh, views=s['views'], radius=s['radius'], site=dict(sh['site'], light=svet))


def rules_for_komnata(sh: dict) -> dict:
    k = sh['list_komnata']
    return dict(sh, size=k['size'], views=[{'name': 'в комнате', 'dtheta': k['dtheta'], 'elev': 0}], room=k)


def ryad_sveta_tura(shirina: int, vysota: int) -> tuple:
    """(y0, y1) ряда «6 сторон при свете тура» в готовом листе. Считается от низа: сверху бывает полоса со словом владельца. Новый лист — под рядом
    ещё стыки; старый (два ряда, выше половины ширины не бывает) — ряд самый нижний."""
    SS = _sides_sheet()
    sh = SS.load_rules()
    h = round(shirina / 7 * (sh['size'] + sh['header_px']) / sh['size'])              # в ряду фото + 6 видов
    y1 = vysota - h if vysota > shirina / 2 else vysota
    return y1 - h, y1


def porogi_cveta() -> dict:
    """Пороги мерки — из шага цвета (один источник)."""
    koren = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
    if koren not in sys.path:
        sys.path.append(koren)
    from tools.scout.konveyer.shag_cvet import DEFAULTS  # noqa: PLC0415
    return DEFAULTS


def _chislo(x) -> str:
    return '—' if x is None else f'{x:+.1f}'.replace('.', ',') if isinstance(x, (int, float)) else str(x)


CHERNYJ, ZELYONYJ, KRASNYJ, SERYJ = (0, 0, 0), (0, 120, 40), (190, 0, 0), (110, 110, 110)


def stroki_cveta(cvet: dict | None, gabarit: list | None = None) -> list:
    """Что написать рядом с кадром в комнате: [(строка, цвет)]. `cvet` — запись шага из паспорта {status, prichina, chisla} или None."""
    out = []
    if gabarit:
        out.append(('Размер модели Ш × В × Г: ' + ' × '.join(f'{v:.2f}'.replace('.', ',') for v in gabarit) + ' м', CHERNYJ))
        out.append(('', CHERNYJ))
    out.append(('ЦВЕТ: модель против фото', CHERNYJ))
    if not cvet:
        return out + [('не измерен: записи шага цвета в паспорте нет', KRASNYJ)]
    if cvet.get('status') == NE_PRIMENYAETSYA:
        return out + [(f'не меряется: {cvet.get("prichina") or "к этому товару не относится"}', SERYJ)]
    P = porogi_cveta()
    ch = cvet.get('chisla') or {}
    out.append((f'ΔL — минус значит темнее фото (нужно ≥ {P["dl_min"]:g}); ΔE — расхождение (нужно ≤ {P["de_max"]:g})', SERYJ))
    out.append(('свет: свет тура 0,9' if ch.get('svet_tura') == 'izmereno' else 'свет: БЕЗ света (при свете тура не измерено)', CHERNYJ))
    chasti = ch.get('части') or []
    for c in chasti:
        znak, cv = {'ok': ('✓', ZELYONYJ), 'ne_ok': ('✗', KRASNYJ)}.get(c.get('статус'), ('?', SERYJ))
        dolya = f', {100 * c["доля"]:.0f} % площади' if isinstance(c.get('доля'), (int, float)) else ''
        chisla = f'ΔL {_chislo(c.get("ΔL"))}   ΔE {_chislo(c.get("ΔE")).lstrip("+")}' if znak != '?' else 'не измерено'
        imya = c.get('имя', 'часть')
        out.append((f'{znak} {"весь товар" if imya == "cel" else imya}: {chisla}{dolya}', cv))       # 'cel' — служебное имя шага цвета, когда частей нет
    if not chasti:
        out.append(('по частям не измерено', KRASNYJ))
    itog = {PROSHLA: ('шаг цвета: прошёл', ZELYONYJ), NE_PROSHLA: ('шаг цвета: НЕ прошёл — ' + str(cvet.get('prichina', '')), KRASNYJ)}.get(
        cvet.get('status'), ('шаг цвета: не проверено — ' + str(cvet.get('prichina', '')), KRASNYJ))
    return out + [('', CHERNYJ), itog]


def panel(stroki: list, shirina: int, vysota: int, shrift: str):
    """Белый блок с переносом по словам; не влезающее снизу обрезается строкой «…»."""
    from PIL import Image, ImageDraw, ImageFont  # noqa: PLC0415
    px = 26
    try:
        font = ImageFont.truetype(shrift, px)
    except OSError:
        font = ImageFont.load_default()
    out = Image.new('RGB', (shirina, vysota), 'white')
    d = ImageDraw.Draw(out)
    y, shag = px, int(px * 1.45)
    ryady = []
    for tekst, cvet in stroki:
        stroka = ''
        for slovo in tekst.split(' '):
            proba = f'{stroka} {slovo}' if stroka else slovo
            if stroka and d.textlength(proba, font=font) > shirina - 2 * px:
                ryady.append((stroka, cvet))
                stroka = slovo
            else:
                stroka = proba
        ryady.append((stroka, cvet))
    for i, (tekst, cvet) in enumerate(ryady):
        if y + 2 * shag > vysota and i < len(ryady) - 1:
            d.text((px, y), '…', fill=CHERNYJ, font=font)
            break
        d.text((px, y), tekst, fill=cvet, font=font)
        y += shag
    return out


def foto_rakursov(rgba: str | None, drugie: list | tuple = ()) -> list:
    """Разные фото товара → [(картинка RGBA, ушла ли в модель)]: виды из zip, приклеенного ко входу (mv), или сама вырезка; затем другие фото карточки."""
    from PIL import Image  # noqa: PLC0415
    kadry, vidano = [], set()

    def vzyat(dannye: bytes, v_modeli: bool):
        h = hashlib.sha256(dannye).hexdigest()
        if h in vidano:
            return
        try:
            im = Image.open(io.BytesIO(dannye)).convert('RGBA')
        except (OSError, ValueError):
            return
        vidano.add(h)
        kadry.append((im, v_modeli))

    def fayl(put: str) -> bytes:
        try:
            with open(put, 'rb') as f:
                return f.read()
        except OSError:
            return b''

    if rgba and os.path.isfile(rgba):
        try:
            with zipfile.ZipFile(rgba) as z:
                meta = json.loads(z.read('transforms.json'))
                for k in meta.get('frames', []):
                    vzyat(z.read(k['file_path']), True)
        except (zipfile.BadZipFile, OSError, ValueError, KeyError, TypeError):
            pass
        if not kadry:
            vzyat(fayl(rgba), True)
    for p in drugie:
        vzyat(fayl(p), False)
    return kadry


def ryad_rakursov(kadry: list, shirina: int, yachejka: int, shrift: str):
    """Ряд «фото всех ракурсов»: в ширину листа, не влезло — переносим."""
    from PIL import Image, ImageDraw, ImageFont  # noqa: PLC0415
    try:
        font = ImageFont.truetype(shrift, 18)
    except OSError:
        font = ImageFont.load_default()
    v_ryad, shapka = max(1, shirina // yachejka), 32
    out = Image.new('RGB', (shirina, shapka + -(-len(kadry) // v_ryad) * yachejka), 'white')
    d = ImageDraw.Draw(out)
    d.text((8, 6), f'ФОТО ВСЕХ РАКУРСОВ: {len(kadry)}, в модель ушло {sum(v for _, v in kadry)}', fill=CHERNYJ, font=font)
    for i, (im, v_modeli) in enumerate(kadry):
        x, y = (i % v_ryad) * yachejka, shapka + (i // v_ryad) * yachejka
        k = im.copy()
        k.thumbnail((yachejka - 16, yachejka - 36))
        out.paste(k, (x + (yachejka - k.width) // 2, y + (yachejka - 28 - k.height) // 2), k)
        d.text((x + 8, y + yachejka - 24), f'{i + 1} · ' + ('в модели' if v_modeli else 'не в модели'), fill=CHERNYJ if v_modeli else SERYJ, font=font)
    return out


def byl_ryad(papka: str, glb_sha: str) -> str | None:
    """Кадр прошлой модели для «было»: с прошлого листа, если модель с тех пор сменилась, иначе тот, что был «было» тогда."""
    try:
        with open(os.path.join(papka, 'seychas.json'), encoding='utf-8') as f:
            prezhnij = json.load(f)['glb']
    except (OSError, ValueError, KeyError, TypeError):
        prezhnij = None
    p = os.path.join(papka, 'seychas.png' if prezhnij not in (None, glb_sha) else 'ranshe.png')
    return p if os.path.isfile(p) else None


def zapomnit_ryad(papka: str, glb_sha: str, png: str) -> None:
    os.makedirs(papka, exist_ok=True)
    seychas, meta = os.path.join(papka, 'seychas.png'), os.path.join(papka, 'seychas.json')
    try:
        with open(meta, encoding='utf-8') as f:
            prezhnij = json.load(f)['glb']
    except (OSError, ValueError, KeyError, TypeError):
        prezhnij = None
    if prezhnij not in (None, glb_sha) and os.path.isfile(seychas):
        os.replace(seychas, os.path.join(papka, 'ranshe.png'))
    shutil.copyfile(png, seychas)
    with open(meta, 'w', encoding='utf-8') as f:
        json.dump({'glb': glb_sha}, f)


def list_modeli(papka: str, sha_glb: str) -> str:
    """→ путь `list.jpg` товара, только если на нём нарисована модель `sha_glb` (12+ знаков; что рисовали, записано в `list-byl/seychas.json`), иначе '' — «нет свежего листа».
    Всякий список «ждут глаза» берёт лист только отсюда: 15.12 одиннадцать белых листов первой попытки приняты за поставленные модели."""
    try:
        with open(os.path.join(papka, ISTORIYA, 'seychas.json'), encoding='utf-8') as f:
            na_liste = str(json.load(f)['glb'])
    except (OSError, ValueError, KeyError, TypeError):
        return ''
    put = os.path.join(papka, 'list.jpg')
    return put if len(sha_glb or '') >= 12 and na_liste.startswith(sha_glb) and os.path.isfile(put) else ''


def list_drugoj_modeli(papka: str, sha_glb: str) -> bool:
    """В папке лист есть, но нарисован не с этой модели (или не записано, с какой): кадры из него брать нельзя."""
    return not list_modeli(papka, sha_glb) and os.path.exists(os.path.join(papka, 'list.jpg'))


def sdelat_list(glb: str, foto: str | None, papka: str, az: float = 0.0, batch=None, rules: dict | None = None, node: str = 'node', cvet: dict | None = None,
                drugie: list | tuple = (), byl: str | None = None) -> dict:
    """→ {status, prichina, chisla{}, vyhod{list: [путь, sha]}, ryad: кадр модели при свете тура}. `drugie` — другие фото карточки, `byl` — кадр прошлой модели.
    `batch` и `rules` — подмена для тестов (по умолчанию `sides_sheet.batch` и `sides-sheet.json`).
    `cvet` — запись шага цвета из паспорта (числа на лист)."""
    t0 = time.time()
    res = {'status': NE_PROVERENO, 'prichina': '', 'chisla': {}, 'vyhod': {}}
    if not os.path.exists(glb):
        res['prichina'] = P_VHOD
        return res
    SS = _sides_sheet()
    batch = batch or SS.batch
    sh = rules_for_list(SS.load_rules(rules))
    if not three_ok(sh):
        res['prichina'] = P_THREE
        return res
    os.makedirs(papka, exist_ok=True)
    n_views = len(sh['views'])
    rows = {}
    item = [{'id': 'm', 'glb': glb, 'photo': foto, 'az': az}]
    gabarit = None
    styki = rules_for_styki(sh, foto)
    yarche = styki['site']['light'] != sh['site'].get('light', {})
    for name, light, pravila in (('komnata', 'site', rules_for_komnata(sh)), ('bez_sveta', 'fit', sh), ('svet_sayta', 'site', sh), ('styki', 'site', styki)):
        sub = os.path.join(papka, name)
        t = batch(item, sub, node=node, rules=pravila, light=light)
        rep = t.get('m') or {}
        png = os.path.join(sub, 'm.png')
        rows[name] = {'ok': bool(rep.get('ok')) and os.path.exists(png), 'png': png, 'notes': rep.get('notes', [])}
        gabarit = gabarit or rep.get('gabarit')
    res['chisla'].update(vidov_v_ryadu=n_views, stykov=len(sh['list_styki']['views']), front_elev=FRONT_ELEV, three=THREE_VERSION, svet_sayta=sh['site'].get('light', {}),
                         gabarit_m=[round(v, 3) for v in gabarit] if gabarit else None, ryady={k: v['ok'] for k, v in rows.items()})
    if not all(r['ok'] for r in rows.values()):
        res['prichina'] = P_VID
        res['chisla']['zametki'] = {k: v['notes'] for k, v in rows.items() if v['notes']}
        res['chisla']['vremya_s'] = round(time.time() - t0, 1)
        return res
    from PIL import Image, ImageDraw, ImageFont
    komnata = Image.open(rows['komnata']['png']).convert('RGB')
    ryady = []
    try:
        font = ImageFont.truetype(sh['font'], 18)
    except OSError:
        font = ImageFont.load_default()
    for name, podpis in (('bez_sveta', 'без света'), ('svet_sayta', 'свет тура'), ('styki', 'стыки крупно, свет ярче тура' if yarche else 'стыки крупно')):
        img = Image.open(rows[name]['png']).convert('RGB')
        ImageDraw.Draw(img).text((8, img.height - 26), podpis, fill=CHERNYJ, font=font)       # что за ряд — в колонке фото
        if name == 'svet_sayta' and byl:                                                     # «было» — прямо над «стало»; свет тура остаётся вторым снизу
            staryj = Image.open(byl).convert('RGB')
            d = ImageDraw.Draw(staryj)
            d.rectangle([0, staryj.height - 30, 330, staryj.height], fill='white')
            d.text((8, staryj.height - 26), 'БЫЛО: прошлая модель', fill=KRASNYJ, font=font)
            ryady.append(staryj)
            d = ImageDraw.Draw(img)
            d.rectangle([0, img.height - 30, 330, img.height], fill='white')
            d.text((8, img.height - 26), 'СТАЛО · свет тура', fill=ZELYONYJ, font=font)
        ryady.append(img)
    shirina = max([komnata.width + 700] + [r.width for r in ryady])
    kadry = foto_rakursov(foto, drugie)
    if kadry:
        ryady.insert(0, ryad_rakursov(kadry, shirina, sh['size'], sh['font']))
    res['chisla'].update(rakursov=len(kadry), rakursov_v_modeli=sum(v for _, v in kadry), bylo_stalo=bool(byl))
    sheet = Image.new('RGB', (shirina, komnata.height + sum(r.height for r in ryady)), 'white')
    sheet.paste(komnata, (0, 0))
    sravnenie = 'Было → стало: ряды «было» и «стало» ниже' if byl else 'Было → стало: прошлой модели на листах нет, сравнить не с чем'
    sheet.paste(panel([(sravnenie, SERYJ), ('', CHERNYJ)] + stroki_cveta(cvet, gabarit), shirina - komnata.width, komnata.height, sh['font']), (komnata.width, 0))
    y = komnata.height
    for img in ryady:
        sheet.paste(img, (0, y))
        y += img.height
    dst = os.path.join(papka, 'list.png')
    sheet.save(dst)
    res['status'] = PROSHLA
    res['vyhod']['list'] = [dst, sha256_file(dst)]
    res['ryad'] = rows['svet_sayta']['png']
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


def zapis_cveta(tovar) -> dict | None:
    """Запись шага `cvet` из паспорта товара (только чтение): {status, prichina, chisla}; нет или не читается — None."""
    from . import pasport as P  # noqa: PLC0415
    try:
        z = P.Pasport.otkryt(tovar.papka, tovar.nomer).zapis('cvet')
    except (OSError, ValueError, KeyError):
        return None
    return {k: z.get(k) for k in ('status', 'prichina', 'chisla')} if z else None


def _az(kontekst) -> float:
    return float(((getattr(kontekst, 'dop', None) or {}).get('az')) or 0.0)


def vneshnij_vhod(tovar, kontekst=None) -> dict:
    """Кроме файлов лист зависит от чисел цвета в паспорте: пересчитали мерку при той же модели — лист перерисовывается."""
    return {'nomer': tovar.nomer, 'az': _az(kontekst), 'cvet': zapis_cveta(tovar), 'drugie': [sha256_file(p) for p in drugie_foto(tovar, kontekst)]}


def drugie_foto(tovar, kontekst=None) -> list:
    """Другие фото карточки, вырезанные входом (`<товар>.f<N>.rgba.png` в папке вырезок)."""
    vyrezki = (getattr(kontekst, 'dop', None) or {}).get('vyrezki')
    k = tovar.nomer.replace(':', '_', 1)
    return sorted(glob.glob(os.path.join(glob.escape(vyrezki), f'{k}.f*.rgba.png'))) if vyrezki else []


def run(tovar, kontekst=None):
    """Шаг по договору частей (`kontrakt.py`): вход — `glb` (основная копия после упаковки) и `rgba` (фото-вырезка), выход — `list` (JPEG, имя из договора). Паспорт не пишет.
    Рисует во временной папке, в папку товара кладёт лист и кадр для будущего «было» (`list-byl/`); не нарисовалось — `ne_provereno` без файлов."""
    from . import kontrakt as K  # noqa: PLC0415
    try:
        glb, foto = tovar.fayl('glb'), tovar.fayl('rgba')
    except K.NetFayla as e:
        return K.ne_provereno(str(e))
    from PIL import Image
    with tempfile.TemporaryDirectory(prefix='list-', dir=os.environ.get('SLIM_TMP') or None) as td:
        istoriya, glb_sha = os.path.join(tovar.papka, ISTORIYA), sha256_file(glb)
        r = sdelat_list(glb, foto, td, az=_az(kontekst), cvet=zapis_cveta(tovar), drugie=drugie_foto(tovar, kontekst), byl=byl_ryad(istoriya, glb_sha))
        vyhod = {}
        if r['status'] == PROSHLA:
            dst = tovar.novyj_put('list')
            img = Image.open(r['vyhod']['list'][0]).convert('RGB')
            from . import zhurnal_tovara as ZH  # noqa: PLC0415
            slovo = ZH.poslednee_slovo(tovar.nomer)
            if slovo:
                SS = _sides_sheet()
                img = podpisat(img, f'Владелец: «{slovo["slova"]}»' + (f' ({slovo["tg"]})' if slovo['tg'] else ''), SS.load_rules()['font'])
            img.save(dst, 'JPEG', quality=JPEG_Q)
            vyhod = {'list': dst}
            if r.get('ryad'):
                zapomnit_ryad(istoriya, glb_sha, r['ryad'])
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
