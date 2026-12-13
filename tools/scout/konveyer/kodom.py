"""Плоские товары — КОДОМ: настенное зеркало и картина, без нейросети, без машины и без денег.

Слово владельца: ковёр — плоскость с фото, не меш (TG 4341); картина — кодом, как на демо (TG 4349); настенное зеркало делаем кодом (TG 4348).
Как такой товар идёт по шагам (порядок — shagi.json):
  put        — карточка и вырезка из каталога (ракурсы не нужны), метка `kodom.json` в папке товара → ne_primenyaetsya + rgba;
  gen        — строит модель (зеркало — `mirror_plane.build`, картина — `kartina_glb`) → proshla + glb_syroy; в паспорте `gen.model` и `gen.prichina`;
  forma, cvet — ne_primenyaetsya, тот же файл идёт дальше без изменений (мерить и красить нечего);
  upak       — ne_primenyaetsya: ≤ 5 МБ → glb и glb_tel как есть (сжатие ломает имена материалов стекла);
  list       — как у всех.
Ковёр сюда НЕ входит: его рисует тур (`procedural_plane`), файла модели нет. Напольное и настольное зеркало — не плоскость на стене: идут прежним путём.
Тяжёлые библиотеки (numpy, PIL, trimesh) грузятся внутри функций: шаги конвейера импортируют этот модуль и там, где их нет.
"""
from __future__ import annotations

import glob
import io
import json
import os
import re
import shutil
import sys

from . import kontrakt as K

SCOUT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ZAPIS = 'kodom.json'
ROLI = {'зеркало': 'mirror_plane', 'картина': 'wall_art', 'ковёр': 'rug_plane',            # роль → модуль, чьим кодом сделана модель (пишется в паспорт)
        'ковер': 'rug_plane', 'плед': 'rug_plane', 'покрывало': 'rug_plane', 'полка': 'rug_plane'}
with open(os.path.join(SCOUT, 'rules', 'asset-strategies.json'), encoding='utf-8') as _f:
    PLOSKIE = tuple(json.load(_f)['ploskie_roli']['kodom'])      # в 3D не делаем: всегда плоскость с фото (владелец TG 4341, 5589)
DOSKA_CM = 8                                                     # полка тоньше этого — доска (плоскость); толще — короб с полками, обычная 3D-модель
VID_SVERHU_DOPUSK = 0.12                                         # пропорции кадра и размеров расходятся сильнее — это не вид сверху, берём лоскут ткани
POMETKA_KOVER = 'ковёр — кодом'
KOVER_OTLICHIE = 12                                              # насколько пиксель отличается от фона кадра, чтобы считаться ковром (из 255)
NE_NA_STENE = ('напольн', 'настольн')                             # такое зеркало не плоскость на стене
POCHEMU = {'зеркало': 'настенное зеркало кодом: рама и стекло по вырезке, размеры карточки (слово владельца TG 4348)',
           'картина': 'картина кодом, как на демо: подрамник Ш×В и фото товара на полотне (слово владельца TG 4349)',
           'ковёр': 'ковёр кодом: плоскость по размеру с фото товара сверху (слово владельца TG 4341, 5625)',
           'плед': 'плед кодом: плоскость по размеру с тканью с фото (слово владельца TG 5589)',
           'покрывало': 'покрывало кодом: плоскость по размеру с тканью с фото (слово владельца TG 5589)',
           'полка': 'полка-доска кодом: плоскость по размеру с фото (слово владельца TG 5589)'}
PODRAMNIK = 0x8c857b                                              # цвет и шероховатость подрамника — как в туре (`lib/viewer3d/kits/wall-plane.ts`)
ZAZOR_CM = 0.2                                                    # полотно перед подрамником, чтобы грани не мерцали (там же)
POLOTNO_PX = 900                                                  # длинная сторона фото на полотне — как `wall_art.cropped_image`


def kover(role) -> bool:
    return str(role or '').strip().lower() in ('ковёр', 'ковер')


def ploskij(role, rz: dict | None = None) -> bool:
    """Тип, который кодом кладётся плоскостью: ковёр, плед, покрывало — по роли; полка — только доска (все три меры известны, толщина мала)."""
    r = str(role or '').strip().lower()
    if r in PLOSKIE:
        return True
    if r != 'полка':
        return False
    sh, g, v = (float((rz or {}).get(x) or 0) for x in ('sh', 'g', 'v'))
    return 0 < v <= DOSKA_CM and sh > v and g > v


def pometka(role) -> str:
    r = str(role or '').strip().lower()
    return POMETKA_KOVER if kover(r) else f'{"полка-доска" if r == "полка" else r} — кодом'


def mozhet(role, name: str = '') -> bool:
    """Делается ли товар с этой ролью и названием кодом."""
    r = str(role or '').strip().lower()
    return r in ROLI and r not in PLOSKIE and r != 'полка' and not (r == 'зеркало' and any(w in str(name or '').lower() for w in NE_NA_STENE))


def zapis(tovar) -> dict | None:
    """Метка «этот товар делается кодом», которую положил шаг put; нет — None."""
    try:
        with open(os.path.join(tovar.papka, ZAPIS), encoding='utf-8') as f:
            z = json.load(f)
    except (OSError, ValueError, TypeError):
        return None
    return z if isinstance(z, dict) and z.get('role') in ROLI else None


def est(tovar) -> bool:
    """`bez_mashiny` для run.py: у такого товара платный шаг не берёт машину и не резервирует деньги."""
    return zapis(tovar) is not None


def zabyt(tovar) -> None:
    """Товар больше не «кодовый» (сменилась роль) — метка не должна вести его мимо нейросети."""
    try:
        os.remove(os.path.join(tovar.papka, ZAPIS))
    except FileNotFoundError:
        pass


def _scout() -> None:
    if SCOUT not in sys.path:
        sys.path.insert(0, SCOUT)


def _karta(nomer: str, dop: dict) -> dict | None:
    """Карточка каталога {role, name, params, sha, verdict}: из `dop['kod_karty']` (тесты, прогон без базы) или из базы тем же запросом, что `mirror_step`."""
    if 'kod_karty' in dop:
        return (dop['kod_karty'] or {}).get(nomer)
    _scout()
    import mirror_step
    return mirror_step.load_cards([nomer]).get(nomer)


def _vyrezka(sha: str, dop: dict) -> str:
    papka = dop.get('kod_vyrezki')
    if not papka:
        _scout()
        import mirror_step
        papka = mirror_step.CUTOUT_CACHE
    return os.path.join(papka, f'{sha}.png')


def _razmery(nomer: str, card: dict, dop: dict) -> tuple[list, str] | None:
    """[Ш, В, толщина], см. Ш и В из MCP, когда обе оттуда (TG 5053); иначе разбор карточки (`mirror_plane.parse_card_dims`, общий с `mirror_step`)."""
    _scout()
    import mirror_plane as MP
    role = str(card.get('role') or '').strip().lower()
    rz = (dop.get('razmery') or {}).get(nomer) or {}
    ist = rz.get('istochnik')
    karta = MP.parse_card_dims(card.get('params') or {}, card.get('name') or '')
    if isinstance(ist, dict) and ist.get('sh') == 'mcp' and ist.get('v') == 'mcp':
        w, h, d, otkuda = float(rz['sh']), float(rz['v']), karta[2] if karta else 3.0, 'MCP'
    elif karta:
        (w, h, d), otkuda = karta, 'карточка'
    else:
        return None
    if role == 'картина':
        import wall_art
        return [w, h, float(wall_art.rules()['depth_cm'])], otkuda
    return [w, h, float(MP.sane_depth(w, h, d))], otkuda


def vhod(tovar, kontekst, role: str) -> K.Rezultat | None:
    """Ответ шага put. None — товар кодом не делается (напольное зеркало): идёт прежним путём."""
    dop, nomer = kontekst.dop or {}, tovar.nomer
    role = str(role or '').strip().lower()
    try:
        card = _karta(nomer, dop)
    except Exception as e:  # noqa: BLE001 — нет базы ≠ брак товара
        return K.ne_provereno(f'{role}: карточка каталога не читается ({type(e).__name__}: {str(e)[:120]}) — модель кодом строить не из чего')
    if not card:
        return K.ne_provereno(f'{role}: товара нет в каталоге — модель кодом строить не из чего')
    if not mozhet(role, card.get('name')):
        return None
    zabyt(tovar)
    if card.get('verdict') != 'ok':
        return K.ne_provereno(f'{role}: фото товара не принято оценщиком (verdict «{card.get("verdict") or "нет оценки"}») — вырезке верить нельзя')
    try:
        foto = _vyrezka(card.get('sha') or '', dop)
        rz = _razmery(nomer, {**card, 'role': role}, dop)
    except Exception as e:  # noqa: BLE001
        return K.ne_provereno(f'{role}: вход для кода не собран ({type(e).__name__}: {str(e)[:120]})')
    if not card.get('sha') or not os.path.isfile(foto):
        return K.ne_provereno(f'{role}: нет вырезки товара в каталоге ({foto})')
    if not rz:
        return K.Rezultat(status='ne_proshla', prichina=f'{role}: нет размеров в карточке — ширины и высоты нет, модель по размеру не построить')
    sm, otkuda = rz
    dst = tovar.novyj_put('rgba')
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(foto, dst)
    with open(os.path.join(tovar.papka, ZAPIS), 'w', encoding='utf-8') as f:
        json.dump({'role': role, 'name': card.get('name'), 'params': card.get('params') or {}, 'sm': sm, 'razmery_iz': otkuda, 'sha_foto': card.get('sha')}, f, ensure_ascii=False, indent=1)
    pochemu = f'{role}: форму строит код ({ROLI[role]}) на шаге gen, ракурсы и нейросеть не нужны'
    sha = K.sha_fayla(dst)
    return K.ne_primenyaetsya(pochemu, vyhod={'rgba': dst}, chisla={'razmery_sm': sm},
                              pasport={'vhod': {'foto': [sha], 'maska': sha, 'istochnik': 'вырезка каталога',
                                                'razmery': {'sh': sm[0], 'v': sm[1], 'g': sm[2], 'istochnik': otkuda}},
                                       'put': {'put': 'kod', 'prichina': pochemu}})


def kartina_glb(foto: str, dst: str, w_cm: float, h_cm: float) -> dict:
    """Картина как в туре: коробка-подрамник Ш×В×толщина и лист с фото товара перед ней. Начало координат — центр, лицо на +Z (как у зеркала кодом)."""
    _scout()
    import numpy as np
    import trimesh
    from PIL import Image
    from trimesh.visual import TextureVisuals
    from trimesh.visual.material import PBRMaterial

    import flat_orient
    import mirror_plane as MP
    import wall_art
    im = Image.open(foto).convert('RGBA')
    ramka = im.getchannel('A').point(lambda a: 255 if a > 127 else 0).getbbox()
    if not ramka:
        raise ValueError('вырезка пустая: на маске нет ни одного пикселя товара')
    im = im.crop(ramka)
    polotno = Image.new('RGB', im.size, (255, 255, 255))
    polotno.paste(im, mask=im.getchannel('A'))
    w_cm, h_cm, perevernuta = flat_orient.orient(float(w_cm), float(h_cm), polotno.width / polotno.height)      # карточка и фото спорят об ориентации — верим фото
    polotno.thumbnail((POLOTNO_PX, POLOTNO_PX))
    buf = io.BytesIO()
    polotno.save(buf, 'JPEG', quality=wall_art.ART_JPEG_Q)
    buf.seek(0)
    tex = Image.open(buf)                                          # формат JPEG сохраняется в GLB: PNG того же фото весит в разы больше
    d = float(wall_art.rules()['depth_cm'])
    w, h, t, z = w_cm / 100, h_cm / 100, d / 100, (d / 2 + ZAZOR_CM) / 100
    korob = trimesh.creation.box(extents=(w, h, t))
    korob.visual = TextureVisuals(uv=np.zeros((len(korob.vertices), 2)),
                                  material=PBRMaterial(name='podramnik', baseColorFactor=MP._hex_lin(f'#{PODRAMNIK:06x}') + [1.0], metallicFactor=0.0, roughnessFactor=0.8))
    list_ = trimesh.Trimesh(vertices=[[-w / 2, -h / 2, z], [w / 2, -h / 2, z], [w / 2, h / 2, z], [-w / 2, h / 2, z]], faces=[[0, 1, 2], [0, 2, 3]], process=False)
    list_.visual = TextureVisuals(uv=np.array([[0, 0], [1, 0], [1, 1], [0, 1]], float),
                                  material=PBRMaterial(name='polotno', baseColorTexture=tex, metallicFactor=0.0, roughnessFactor=0.9))
    scena = trimesh.Scene()
    scena.add_geometry(korob, geom_name='podramnik', node_name='podramnik')
    scena.add_geometry(list_, geom_name='polotno', node_name='polotno')
    scena.export(dst)
    return {'ш_в_г_см': [w_cm, h_cm, d], 'поворот_по_фото': perevernuta, 'фото_px': list(polotno.size), 'байт': os.path.getsize(dst)}


def kover_vhod(foto75: str, k: str, vyrezki_v: str, rz: dict | None = None, name: str = '') -> dict | None:
    """Вход плоскости: кадр + две меры → копия кадра в папку вырезок и размеры. Кадр — первый «вид сверху» среди `v*.png`, нет такого — `v0.png`. Меры: `kover.json` {sh, g, istochnik} в папке кадров,
    иначе карточка `rz`, иначе «120x170» из названия. Нет кадра или мер — None."""
    foto, zap = os.path.join(foto75, k, 'v0.png'), os.path.join(foto75, k, 'kover.json')
    z = {}
    try:
        with open(zap, encoding='utf-8') as f:
            z = json.load(f)
    except (OSError, ValueError):
        pass
    sh, g, ist = 0.0, 0.0, ''
    m = re.search(r'(?<!\d)(\d{2,3})\s*[xх×]\s*(\d{2,3})(?!\d)', str(name or '').lower())
    for slovar, otkuda in ((z, 'карточка'), (rz or {}, 'карточка'), ({'sh': m.group(1), 'g': m.group(2)} if m else {}, 'название товара')):
        try:
            sh, g = float(slovar['sh']), float(slovar['g'])
        except (ValueError, TypeError, KeyError):
            continue
        if sh > 0 and g > 0:
            ist = slovar.get('istochnik')
            ist = ist if isinstance(ist, str) and ist else otkuda
            break
    if not (os.path.isfile(foto) and sh > 0 and g > 0):
        return None
    from PIL import Image
    kadry = sorted(glob.glob(os.path.join(glob.escape(os.path.join(foto75, k)), 'v*.png')), key=lambda p: (len(p), p))
    for kandidat in kadry:
        with Image.open(kandidat) as im:
            if vid_sverhu(im, max(sh, g), min(sh, g)) is not None:
                foto = kandidat
                break
    shutil.copyfile(foto, os.path.join(vyrezki_v, k + '.kover.png'))
    try:
        v = float((rz or {}).get('v') or 0)                      # толщина доски: по ней put отличает доску от полки-короба
    except (TypeError, ValueError):
        v = 0.0
    return {'sh': sh, 'g': g, 'v': v, 'istochnik': ist}


def _predmet(im):
    """(RGB на белом, маска предмета, есть ли родная прозрачность). Прозрачный фон — маска по нему (белые полосы пледа не теряются), иначе — отличие от фона."""
    from PIL import Image, ImageChops
    if im.mode == 'RGBA' or 'transparency' in im.info:
        rgba = im.convert('RGBA')
        alfa = rgba.getchannel('A')
        if alfa.getextrema()[0] < 128:
            rgb = Image.new('RGB', rgba.size, (255, 255, 255))
            rgb.paste(rgba, mask=alfa)
            return rgb, alfa.point(lambda v: 255 if v > 127 else 0), True
    rgb = im.convert('RGB')
    raznica = ImageChops.difference(rgb, Image.new('RGB', rgb.size, rgb.getpixel((2, 2)))).convert('L')
    return rgb, raznica.point(lambda v: 255 if v > KOVER_OTLICHIE else 0), False


def vid_sverhu(im, dlinnaya: float, korotkaya: float):
    """Кадр «изделие лежит плашмя на пустом фоне» → вырезанный прямоугольник, иначе None: предмет не касается краёв кадра, заполняет свою рамку
    и имеет пропорции изделия (сложенный плед, крупный план и комната не проходят)."""
    rgb, maska, prozrachnyj = _predmet(im)
    ramka = maska.getbbox()
    if not ramka or ramka[0] <= 1 or ramka[1] <= 1 or ramka[2] >= rgb.width - 1 or ramka[3] >= rgb.height - 1:
        return None
    if maska.crop(ramka).histogram()[255] < 0.9 * (ramka[2] - ramka[0]) * (ramka[3] - ramka[1]):
        return None
    vyr = rgb.crop(ramka) if prozrachnyj else obrezat_kover(rgb)
    return vyr if abs(max(vyr.size) / max(1, min(vyr.size)) / (dlinnaya / korotkaya) - 1) <= VID_SVERHU_DOPUSK else None


def tekstura_ploskosti(im, dlinnaya: float, korotkaya: float):
    """(картинка для плоскости, откуда она). Вид сверху — кадр целиком. Иначе сплошной цвет изделия с фото: рисунок из складок не выдумываем."""
    from PIL import Image
    vyr = vid_sverhu(im, dlinnaya, korotkaya)
    if vyr is not None:
        return vyr, 'вид сверху'
    rgb, maska, _ = _predmet(im)
    malo, m = rgb.resize((160, 160), Image.BOX), maska.resize((160, 160), Image.NEAREST)
    pikseli = [c for c, a in zip(malo.getdata(), m.getdata()) if a > 127] or list(malo.getdata())
    cvet = tuple(sorted(c[i] for c in pikseli)[len(pikseli) // 2] for i in range(3))
    return Image.new('RGB', (256, max(1, round(256 * korotkaya / dlinnaya))), cvet), 'только цвет с фото: кадра сверху нет, рисунок не перенесён'


def obrezat_kover(im):
    """Ковёр из кадра «вид сверху на ровном фоне»: прямоугольник рядов и столбцов, где больше половины точек не фон (тень по краю уже половины и не попадает)."""
    from PIL import Image, ImageChops
    rgb = im.convert('RGB')
    raznica = ImageChops.difference(rgb, Image.new('RGB', rgb.size, rgb.getpixel((2, 2)))).convert('L').point(lambda v: 255 if v > KOVER_OTLICHIE else 0)
    stolbcy = [i for i, v in enumerate(raznica.resize((rgb.width, 1), Image.BOX).tobytes()) if v > 127]
    ryady = [i for i, v in enumerate(raznica.resize((1, rgb.height), Image.BOX).tobytes()) if v > 127]
    if not stolbcy or not ryady:
        raise ValueError('на кадре ковра нет предмета, отличного от фона')
    levo, verh, pravo, niz = stolbcy[0], ryady[0], stolbcy[-1] + 1, ryady[-1] + 1
    seroe = ImageChops.difference(rgb, Image.new('RGB', rgb.size, rgb.getpixel((2, 2)))).convert('L').crop((levo, verh, pravo, niz))
    po_x = list(seroe.resize((seroe.width, 1), Image.BOX).tobytes())
    po_y = list(seroe.resize((1, seroe.height), Image.BOX).tobytes())

    def srezat(ryad):                                             # тень вдоль всей стороны тянется на всю длину, но заметно бледнее ковра: край до 3 % срезаем
        porog, predel = sorted(ryad)[len(ryad) // 2] / 3, int(len(ryad) * 0.03)
        a = next((i for i in range(predel) if ryad[i] >= porog), predel)
        b = next((i for i in range(predel) if ryad[-1 - i] >= porog), predel)
        return a, len(ryad) - b

    x0, x1 = srezat(po_x)
    y0, y1 = srezat(po_y)
    return rgb.crop((levo + x0, verh + y0, levo + x1, verh + y1))


def vhod_kover(tovar, kontekst, role: str = 'ковёр') -> K.Rezultat | None:
    """Ответ шага put по плоскому изделию (ковёр, плед, полка-доска) с кадром; кадра нет — None."""
    role = 'ковёр' if kover(role) else str(role).strip().lower()
    dop, nomer = kontekst.dop or {}, tovar.nomer
    kadr = os.path.join(dop.get('vyrezki') or '', nomer.replace(':', '_', 1) + '.kover.png')
    rz = (dop.get('razmery') or {}).get(nomer) or {}
    if not dop.get('vyrezki') or not os.path.isfile(kadr):
        return None
    zabyt(tovar)
    sh, g = float(rz.get('sh') or 0), float(rz.get('g') or 0)
    if not (sh > 0 and g > 0):
        return K.Rezultat(status='ne_proshla', prichina=f'{role}: нет размеров — плоскость по размеру не построить')
    try:
        from PIL import Image
        dst = tovar.novyj_put('rgba')
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with Image.open(kadr) as im:
            vyr, otkuda = tekstura_ploskosti(im, max(sh, g), min(sh, g))
        vyr.convert('RGBA').save(dst, 'PNG')
    except Exception as e:  # noqa: BLE001
        return K.ne_provereno(f'{role}: вход для кода не собран ({type(e).__name__}: {str(e)[:120]})')
    sm = [max(sh, g), min(sh, g)] if vyr.width >= vyr.height else [min(sh, g), max(sh, g)]      # длинная сторона фото — длинный размер
    with open(os.path.join(tovar.papka, ZAPIS), 'w', encoding='utf-8') as f:
        json.dump({'role': role, 'sm': [sm[0], sm[1], 0], 'razmery_iz': rz.get('istochnik'), 'pometka': pometka(role), 'tekstura': otkuda}, f, ensure_ascii=False, indent=1)
    sha = K.sha_fayla(dst)
    pochemu = f'{pometka(role)}: плоскость строит код на шаге gen ({otkuda}), ракурсы и нейросеть не нужны'
    return K.ne_primenyaetsya(pochemu, vyhod={'rgba': dst}, chisla={'razmery_sm': sm},
                              pasport={'vhod': {'foto': [sha], 'maska': sha, 'istochnik': f'кадр из MCP: {otkuda}', 'razmery': {'sh': sm[0], 'v': 0, 'g': sm[1], 'istochnik': rz.get('istochnik')}},
                                       'put': {'put': 'kod', 'prichina': pochemu}})


def kover_glb(foto: str, dst: str, x_cm: float, z_cm: float) -> dict:
    """Плоскость на полу X×Z с фото ковра; начало координат — центр, верх снимка смотрит на −Z."""
    import numpy as np
    import trimesh
    from PIL import Image
    from trimesh.visual import TextureVisuals
    from trimesh.visual.material import PBRMaterial
    im = Image.open(foto).convert('RGB')
    im.thumbnail((POLOTNO_PX, POLOTNO_PX))
    buf = io.BytesIO()
    im.save(buf, 'JPEG', quality=88)
    buf.seek(0)
    x, z = x_cm / 200, z_cm / 200
    list_ = trimesh.Trimesh(vertices=[[-x, 0, z], [x, 0, z], [x, 0, -z], [-x, 0, -z]], faces=[[0, 1, 2], [0, 2, 3]], process=False)
    list_.visual = TextureVisuals(uv=np.array([[0, 0], [1, 0], [1, 1], [0, 1]], float),
                                  material=PBRMaterial(name='kover', baseColorTexture=Image.open(buf), metallicFactor=0.0, roughnessFactor=1.0, doubleSided=True))
    scena = trimesh.Scene()
    scena.add_geometry(list_, geom_name='kover', node_name='kover')
    scena.export(dst)
    return {'ш_г_см': [x_cm, z_cm], 'фото_px': list(im.size), 'байт': os.path.getsize(dst)}


def model(tovar, kontekst) -> K.Rezultat:
    """Ответ шага gen: модель кодом, 0 долл. Исключение наружу не выходит (пачка gen общая)."""
    z = zapis(tovar)
    if not z:
        return K.ne_provereno('нет метки «делается кодом» от шага put')
    role = z['role']
    try:
        foto = tovar.fayl('rgba')
        dst = tovar.novyj_put('glb_syroy')
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        w, h, d = z['sm']
        if role in PLOSKIE or role == 'полка':
            chisla = kover_glb(foto, dst, w, h)                     # sm плоскости = [X, Z, 0]
        elif role == 'картина':
            chisla = kartina_glb(foto, dst, w, h)
        else:
            _scout()
            import mirror_plane as MP
            p = z.get('params') or {}
            metal = 'метал' in str(p.get('Материал рамы', '') + p.get('Материал', '')).lower()
            r = MP.build(foto, dst, w, h, d, metal=metal, strict=True, colors=MP.card_color_text(p))
            chisla = {k: r[k] for k in ('frame_rgb', 'frame_cm', 'glass_share', 'МБ', 'замечания', 'notes') if k in r}
            if r.get('статус') != 'готов':
                return K.Rezultat(status='ne_proshla', prichina=f'зеркало кодом не построено: {"; ".join(r.get("причина") or ["причина не названа"])}', chisla=chisla)
    except K.NetFayla as e:
        return K.ne_provereno(str(e))
    except Exception as e:  # noqa: BLE001
        return K.ne_provereno(f'{role} кодом: сбой ({type(e).__name__}: {str(e)[:150]})')
    return K.Rezultat(status='proshla', prichina=f'{ROLI[role]}: {POCHEMU[role]}', vyhod={'glb_syroy': dst}, chisla={**chisla, 'dollary': 0.0},
                      pasport={'gen': {'model': ROLI[role], 'prichina': POCHEMU[role], 'vetka': 'kod', 'razmery_sm': z['sm'], 'razmery_iz': z.get('razmery_iz')}})


def propustit(tovar, iz: str, v: str, shag: str) -> K.Rezultat:
    """«forma» и «cvet» у модели из кода: мерить и красить нечего, файл идёт дальше как есть."""
    try:
        src = tovar.fayl(iz)
    except K.NetFayla as e:
        return K.ne_provereno(str(e))
    dst = tovar.novyj_put(v)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(src, dst)
    return K.ne_primenyaetsya(f'{zapis(tovar)["role"]}: модель из кода — шаг «{shag}» не нужен', vyhod={v: dst})


def upakovka(tovar, limit: int) -> K.Rezultat:
    """«upak» у модели из кода: сжимать нечего; предел веса тот же, что у всех."""
    try:
        src = tovar.fayl('glb_cvet')
    except K.NetFayla as e:
        return K.ne_provereno(str(e))
    n = os.path.getsize(src)
    if n > limit:
        return K.Rezultat(status='ne_proshla', prichina=f'модель из кода тяжелее предела: {n} байт из {limit}', chisla={'байт': n})
    vyhod = {}
    for imya in ('glb', 'glb_tel'):
        vyhod[imya] = tovar.novyj_put(imya)
        os.makedirs(os.path.dirname(vyhod[imya]), exist_ok=True)
        shutil.copyfile(src, vyhod[imya])
    return K.ne_primenyaetsya(f'{zapis(tovar)["role"]}: модель из кода, {n} байт — сжимать нечего', vyhod=vyhod, chisla={'байт': n})
