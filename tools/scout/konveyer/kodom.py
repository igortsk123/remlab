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

import io
import json
import os
import shutil
import sys

from . import kontrakt as K

SCOUT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ZAPIS = 'kodom.json'
ROLI = {'зеркало': 'mirror_plane', 'картина': 'wall_art'}          # роль → модуль, чьим кодом сделана модель (пишется в паспорт)
NE_NA_STENE = ('напольн', 'настольн')                             # такое зеркало не плоскость на стене
POCHEMU = {'зеркало': 'настенное зеркало кодом: рама и стекло по вырезке, размеры карточки (слово владельца TG 4348)',
           'картина': 'картина кодом, как на демо: подрамник Ш×В и фото товара на полотне (слово владельца TG 4349)'}
PODRAMNIK = 0x8c857b                                              # цвет и шероховатость подрамника — как в туре (`lib/viewer3d/kits/wall-plane.ts`)
ZAZOR_CM = 0.2                                                    # полотно перед подрамником, чтобы грани не мерцали (там же)
POLOTNO_PX = 900                                                  # длинная сторона фото на полотне — как `wall_art.cropped_image`


def mozhet(role, name: str = '') -> bool:
    """Делается ли товар с этой ролью и названием кодом."""
    r = str(role or '').strip().lower()
    return r in ROLI and not (r == 'зеркало' and any(w in str(name or '').lower() for w in NE_NA_STENE))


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
        if role == 'картина':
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
