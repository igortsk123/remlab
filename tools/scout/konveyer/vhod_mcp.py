#!/usr/bin/env python3
"""ВХОД КОНВЕЙЕРА ДЛЯ divan.ru — ИЗ MCP (слова владельца TG 5048, 5053, 5055–5060, 12.12; план `plans/divan-mcp-01.md`).

Правила (одно общее место, без номеров товаров):
  1. Размеры товара divan.ru — СНАЧАЛА из MCP (`characteristics`: Длина → ширина, Глубина/Ширина → глубина, Высота; у КРОВАТИ наоборот: Длина → глубина,
     Ширина → ширина — `razmery_iz_mcp(…, название)`). Карточка/фид — только по той мере, которую MCP не дал; MCP главнее.
  2. Размеров нет и в MCP (меньше трёх мер и не текстиль) → товар в конвейер НЕ ВХОДИТ: строка «нет размеров в MCP» на входе списка, а не «брак» внутри.
     Товара вообще нет в MCP (нет его записи) → тоже не входит: «нет в MCP».
  3. Исключение — текстиль без высоты по природе (`dimless.TEKSTIL_BEZ_VYSOTY`: подушка, плед, шторы): две меры достаточны, третью даёт модель на шаге «форма». Подставных размеров нет:
     приор роли, пропорция меша и правило формы (`dimless.NOT_REFERENCE_RX`) в конвейер не идут.
  4. Фото входа у divan.ru — первый кадр MCP, v0 (владелец TG 5604/5605; ADR-0452 «фото для меша — всегда самое крупное»): ворота ракурсов его не отвергают.
     Как его брать, решает КЛАСС кадра (`klass_foto.py`, TG 5608–5611): `gotovo` → родная альфа магазина без повторной вырезки (`divan_alpha.native_cut`, метка `divan-mcp-alpha`);
     `studiya` → наша вырезка сетью по тому же кадру (`cutout_one.make_input`); `interyer` → главным не идёт, товар в список «найти другие фото» (`itog['nayti_drugie_foto']`),
     прежней вырезкой не подменяем. При сомнении — строже, никогда «как есть»; роль со своим шагом вырезки (зеркало) родную альфу не берёт.
     Вырезка не вышла (сторож размера, негодная маска) / кадров в MCP нет → прежняя вырезка каталога, причина в `itog['staraya_iz_kataloga']`.
  5. Роли из канона `no_3d_roles` (`rules/asset-strategies.json`: ковёр, картина) — не нейросеть: плоскость рисует код (`procedural_plane` / `wall_art`; TG 4964/4611, 4349, 5056). Это не «не годен»,
     а «рисует код» — на входе не нужны; строка — `asset_strategy.NO_3D_LINE` + «плоскость рисует код». Своего списка ролей и своей строки здесь нет.
  6. Магазины MCP — из `rules/views-gate.json` (`mcp_shops`), не из кода; `--magaziny` только переопределяет для пробы.

`sobrat()` — чистая функция (без сети): MCP-ответы приходят уже разобранными (`razmery_iz_mcp`). Кэш и вежливая пауза запросов — у клиента MCP, не здесь.
CLI: python -m tools.scout.konveyer.vhod_mcp --spisok S --dop D.json --mcp-razmery M.json --foto75 DIR --papka-vhoda OUT [--magaziny A,B]
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import io
import json
import os
import zipfile
import re
import shutil
import sys

SCOUT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if SCOUT not in sys.path:
    sys.path.insert(0, SCOUT)
import dimless as DL  # noqa: E402
import asset_strategy as AS  # noqa: E402  канон `no_3d_roles`
import views_gate as VG  # noqa: E402  канон `mcp_shops`
from . import klass_foto as KF  # noqa: E402
from . import pasport as PS  # noqa: E402
from . import zamok as ZM  # noqa: E402

LINE_NET_RAZMEROV = 'нет размеров в MCP'
LINE_NET_V_MCP = 'нет в MCP'
LINE_NET_V_KARTE = 'нет размеров в карточке'            # магазин без MCP: 2 меры из 3 (не текстиль) — не входит
LINE_NET_VYREZKI = 'нет вырезки: ни в каталоге, ни в MCP'
LINE_NET_METKI = 'нет вырезки с меткой происхождения: в MCP кадры есть, вход единым модулем (make_inputs.py) не сделан'
LINE_NUZHNO_FOTO = 'нужно другое фото'
OSI = ('sh', 'g', 'v')


def _chislo(s) -> float:
    m = re.search(r'\d+(?:[.,]\d+)?', str(s))
    return float(m.group(0).replace(',', '.')) if m else 0.0


def razmery_iz_mcp(characteristics, nazvanie: str = '') -> dict:
    """`characteristics` MCP (список {name,value} или словарь) → {'sh','g','v'} в см; чего нет — 0. «Глубина» главнее «Ширины» (у зеркала «Ширина» может быть толщиной)."""
    items = characteristics.items() if isinstance(characteristics, dict) else [((c or {}).get('name') or (c or {}).get('title'), (c or {}).get('value')) for c in (characteristics or [])]
    from . import razmery_istochniki as RI
    out = {'sh': 0.0, 'g': 0.0, 'v': 0.0}
    gl = dlina = shirina = 0.0
    for k, v in items:
        k = str(k or '').strip().lower()
        if k.startswith('длина'):
            dlina = _chislo(v)
        elif k.startswith('ширина'):
            shirina = _chislo(v)
        elif k.startswith('глубина'):
            gl = _chislo(v)
        elif k.startswith('высота'):
            out['v'] = _chislo(v)
    out['sh'], out['g'] = (shirina, gl or dlina) if RI.krovat('', nazvanie) else (dlina, gl or shirina)
    return out


def _est(x) -> bool:
    try:
        return float(x) > 0
    except (TypeError, ValueError):
        return False


POMETKA_BEZ_RAZMERA = 'нет размера в MCP — размер не сверен'


def reshit(role, card: dict | None, mcp: dict | None, divan: bool) -> dict:
    """Решение по одному товару → {'reshenie': ok|tekstil|otsev|kodom, 'razmery': {...}|None, 'prichina': str}.
    mcp: None — товара нет в MCP (нет записи); {} или нули — MCP молчит по размерам. divan=False — не наш MCP-магазин: размеры карточки как есть, отсев делает шаг put прежним текстом."""
    r = str(role or '').strip().lower()
    if AS.is_no_3d(r):                                         # канон no_3d_roles: ковёр, картина — плоскость рисует код
        return {'reshenie': 'kodom', 'razmery': None, 'prichina': AS.NO_3D_LINE.format(role=r) + '; плоскость рисует код'}
    card = card or {}
    if not divan:
        z = {x: float(card.get(x) or 0) for x in OSI}
        svoi = card.get('istochnik') if isinstance(card.get('istochnik'), dict) else {}         # найденное вручную несёт свой источник
        z['istochnik'] = {x: svoi.get(x, 'karta') for x in OSI if _est(z[x])}
        n = sum(1 for x in OSI if _est(z[x]))
        if n == 3:
            return {'reshenie': 'ok', 'razmery': z, 'prichina': 'магазин без MCP: размеры карточки как есть'}
        if n == 2 and DL.bez_vysoty_po_prirode(r) and not _est(z['v']):
            return {'reshenie': 'tekstil', 'razmery': z, 'prichina': 'текстиль без высоты по природе: 2 из 3, высота — с модели'}
        if DL.mozhno_bez_razmerov(r):                              # декор можно без размеров, напольное — нет (владелец TG 5663)
            return {'reshenie': 'ok', 'razmery': z, 'prichina': '', 'pometka': POMETKA_BEZ_RAZMERA}
        return {'reshenie': 'otsev', 'razmery': None, 'prichina': f'{LINE_NET_V_KARTE}: известно {n} из 3 мер, не декор — ждёт размера'}
    if mcp is None:
        return {'reshenie': 'otsev', 'razmery': None, 'prichina': LINE_NET_V_MCP}
    z, ist = {}, {}
    svoi = card.get('istochnik') if isinstance(card.get('istochnik'), dict) else {}     # меры, найденные не в карточке (страница магазина, чертёж, вторая таблица)
    pust = not any(_est(mcp.get(x)) for x in OSI)                  # Д5 (Z457/Z478): MCP молчит по ВСЕМ мерам — одна карточка размер не подтверждает («размеры только из данных магазина»)
    otbr = pust and any(_est(card.get(x)) and x not in svoi for x in OSI)
    for x in OSI:
        if _est(mcp.get(x)):
            z[x], ist[x] = float(mcp[x]), 'mcp'
        elif _est(card.get(x)) and not (pust and x not in svoi):    # частичный MCP карточка по-прежнему дополняет
            z[x], ist[x] = float(card[x]), 'karta (MCP молчит по этой мере)'
        else:
            z[x] = 0.0
    if isinstance(card.get('istochnik'), dict):                # размер найден не в MCP (страница магазина, чертёж) — источник идёт в паспорт
        ist.update({x: card['istochnik'][x] for x in OSI if x in card['istochnik'] and ist.get(x) != 'mcp'})
    z['istochnik'] = ist
    n = sum(1 for x in OSI if _est(z[x]))
    if n == 3:
        return {'reshenie': 'ok', 'razmery': z, 'prichina': ''}
    if n == 2 and DL.bez_vysoty_po_prirode(r) and not _est(z['v']):
        return {'reshenie': 'tekstil', 'razmery': z, 'prichina': 'текстиль без высоты по природе: 2 из 3, высота — с модели'}
    if DL.mozhno_bez_razmerov(r):
        return {'reshenie': 'ok', 'razmery': z, 'prichina': '', 'pometka': POMETKA_BEZ_RAZMERA}
    return {'reshenie': 'otsev', 'razmery': None, 'prichina': f'{LINE_NET_RAZMEROV}: известно {n} из 3 мер, не декор — ждёт размера'
            + (' (MCP пуст, одной карточки мало)' if otbr else '')}


def _sdelannyj(papka, nomer: str, k: str):
    """(путь PNG, строка inputs.json) вырезки, сделанной единым модулем для товара, которого нет в каталоге dev; нет файла/метки/хеш не сошёлся — None."""
    if not papka:
        return None
    try:
        with open(os.path.join(papka, 'inputs.json'), encoding='utf-8') as f:
            row = (json.load(f) or {}).get(nomer)
    except (OSError, ValueError):
        return None
    p = os.path.join(papka, k + '.rgba.png')
    if not (row and row.get('origin') and row.get('input_png_sha256') and os.path.isfile(p)):
        return None
    from .kontrakt import sha_fayla
    return (p, row) if sha_fayla(p) == row['input_png_sha256'] else None


def _dlya_seti(raw: bytes, r: dict) -> bytes:
    """Кадр для вырезки сетью, прозрачное — на белом. Снимок с фоном (прямоугольник) — только сам снимок, без полей вокруг; предмет с уже снятым фоном поля сохраняет (сети нужен фон вокруг)."""
    from PIL import Image
    with Image.open(io.BytesIO(raw)) as src:
        im = src.convert('RGBA')
    if KF.ten(im) > KF.pravila(r)['ten_max']:                                 # тень впечатана в альфу — сеть не должна её видеть (З12)
        im.putalpha(im.getchannel('A').point(lambda v: v if v >= 200 else 0))
    a = im.getchannel('A')
    if KF.zapolnenie(a) >= KF.pravila(r)['pryamougolnik_ot']:
        im = im.crop(a.point(lambda v: 255 if v >= KF.ALFA else 0).getbbox())
    fon = Image.new('RGBA', im.size, (255, 255, 255, 255))
    fon.alpha_composite(im)
    out = io.BytesIO()
    fon.convert('RGB').save(out, 'PNG')
    return out.getvalue()


def vhod_iz_mcp(nomer: str, role: str, staraya: dict, foto75: str, dst: str, pravila_vorot=None, kadr: str = 'v0.png'):
    """Вход из v0 MCP → (строка inputs.json, '') и PNG в `dst`; не вышло → (None, причина простыми словами). Без сети: кадры уже скачаны в `foto75`."""
    foto = os.path.join(foto75, nomer.replace(':', '_', 1), kadr)
    if not os.path.isfile(foto):
        return None, 'в MCP нет фото'
    for d in ('salad', os.path.join('salad', 'trellis')):
        if os.path.join(SCOUT, d) not in sys.path:
            sys.path.append(os.path.join(SCOUT, d))
    from PIL import Image
    import divan_alpha as DA
    with open(foto, 'rb') as f:
        raw = f.read()
    r = VG.rules(pravila_vorot)
    orig = os.path.join(os.path.dirname(os.path.abspath(foto75)), 'raw', nomer.replace(':', '_', 1), kadr)          # тот же снимок до обрезки: только по нему видно касание рамки
    with Image.open(io.BytesIO(raw)) as kadr_im:
        kl, pochemu_kl, zamery = KF.klass(kadr_im, Image.open(orig) if os.path.isfile(orig) else None, r)
    pometka = ''
    if kl == 'interyer':                      # v0 divan.ru берём всегда (TG 5604, 5625): брак — пометкой, вырезка сетью, «как есть» не идёт
        kos = (zamery.get('kasanie') or 0) > KF.pravila(r)['kasanie_max']
        pometka = 'брак: кадр касается рамки' if kos else f'брак: кадр — интерьер ({pochemu_kl})'
    if pometka and kadr != 'v0.png':          # «берём всегда» — только про главный кадр (TG 5604); другой негодный кадр не берём
        return None, f'кадр {kadr}: {pometka}'
    import cutout_one as CO1                  # numpy — только когда вырезка действительно есть
    import cutout_origin as CO
    import mesh_photo as MP

    def proverit(shape, cut, info, origin):
        goden, pochemu = MP.check_size(list(cut.size), MP.load_rules())
        if not goden:
            return f'сторож размера: {pochemu}'
        if info.get('verdict') == 'bad':
            return f'маска не годна: {info.get("reason")}'
        oshibki = CO.check(origin, role=role)
        return f'метка для роли не проходит: {oshibki[0]}' if oshibki else ''

    res, metod = None, 'mcp_alpha'
    got = DA.native_cut(raw, DA.load_rules()) if kl == 'gotovo' else None
    if got is not None:
        res = CO1.make_input(None, role, native=(raw, *got))
        if proverit(*res):                    # роли со своим шагом вырезки (зеркало: стекло) родная альфа не заменяет — режем сетью
            res = None
    if res is None:
        metod = 'mcp_set'
        res = CO1.make_input(_dlya_seti(raw, r), role)
        pochemu = proverit(*res)
        if pochemu:
            return None, f'{pometka}; вырезка сетью не вышла: {pochemu}' if pometka else pochemu
        kl2, pochemu2 = KF.posle_vyrezki(res[0], r)
        if kl2 == 'interyer':
            kl, pometka = 'interyer', pometka or f'брак: после вырезки — интерьер ({pochemu2})'
        if not pometka:
            kl, pochemu_kl = 'studiya', pochemu_kl if kl == 'studiya' else f'{pochemu_kl}; родную альфу роль не берёт'
    shape, _cut, info, origin = res
    data = CO.png_bytes(shape, origin)
    _ubrat(dst)
    with open(dst, 'wb') as f:
        f.write(data)
    return {**{x: staraya[x] for x in ('name', 'hard', 'image_url') if x in staraya}, 'role': role, 'input_png_sha256': hashlib.sha256(data).hexdigest(),
            'input_hash_generator': origin['photo_sha256'][:16], 'size': list(shape.size), 'origin': origin,
            'mask': {x: info[x] for x in ('verdict', 'reason') if x in info}, 'metod': metod, 'kadr': kadr, 'klass': kl, 'klass_prichina': pochemu_kl, 'klass_zamery': zamery, **({'pometka': pometka} if pometka else {})}, ''


def foto_ok(nomer: str, foto75: str, pravila_vorot=None) -> dict:
    """З4 плана konveyer-75-vse-01: кадры MCP, которые ворота ракурсов признали годными (✓ кода) — для дороги «несколько фото» (mv), по одному списку на товар.
    → поля строки inputs.json: `foto_ok` [{view, path, sha256}] (главный кадр первым; кадр `card` не входит), `foto_ok_otvergnuty` [{view, reason}], `foto_ok_glazom` (вердикт глазом есть).
    Ворота не знают товара (нет в foto75) → {} (поля нет: шаг put считает по живым воротам). Без сети: кадры уже скачаны."""
    r = VG.rules(pravila_vorot)
    if os.path.isfile(os.path.join(foto75, 'index.json')):         # папка вызова — полный набор ворот; иначе (там только главные кадры входа) — канонический набор ворот, как у шага put
        r = dict(r, foto75_dir=foto75)
    pv = VG.product_views(nomer, {'image_url': '-'}, r)
    if not pv['known']:
        return {}
    from .kontrakt import sha_fayla
    spisok = [{'view': u['view'], 'path': u['path'], 'sha256': sha_fayla(u['path'])} for u in pv['usable'] if u['view'] != 'card' and os.path.isfile(u.get('path') or '')]
    if not spisok:
        return {}                                          # годных кадров нет: пустой список шаг put принял бы за «ни одного» — пусть считает по живым воротам (обход, глаз)
    return {'foto_ok': spisok, 'foto_ok_otvergnuty': [{'view': x['view'], 'reason': x['reason']} for x in pv['rejected']], 'foto_ok_glazom': bool(pv['eye'])}


def perenesti_mv(iz: str | None, v: str, rows: dict) -> list:
    """З4: из прежней папки входов mv в свою переносим только те готовые входы, где ВСЕ кадры из списка ✓ этого входа (`foto_ok`); с посторонним кадром —
    не берём (позы шаг put посчитает заново по ✓). Прежнюю папку не меняем; уже лежащий в своей файл не перетираем. → номера перенесённых."""
    if not iz or not os.path.isfile(os.path.join(iz, 'inputs.json')) or os.path.abspath(iz) == os.path.abspath(v):
        return []
    with open(os.path.join(iz, 'inputs.json'), encoding='utf-8') as f:
        starye = json.load(f)
    vzyato = {}
    for n, row in rows.items():
        ok = {e['view'] for e in row.get('foto_ok') or []}
        imya = n.replace(':', '_') + '.rgba.png'
        src, dst = os.path.join(iz, imya), os.path.join(v, imya)
        if not ok or n not in starye or not os.path.isfile(src) or os.path.exists(dst):
            continue
        try:
            with zipfile.ZipFile(src) as z:
                kadry = json.loads(z.read('transforms.json')).get('frames') or []
        except (zipfile.BadZipFile, KeyError, ValueError, OSError):
            continue
        vidy = {str(k.get('file_path') or '').split('_', 1)[-1] for k in kadry}      # «view01_v2.png» → кадр «v2.png»
        if not vidy or not vidy <= ok:
            continue
        os.makedirs(v, exist_ok=True)
        shutil.copyfile(src, dst)
        vzyato[n] = starye[n]
    if vzyato:
        put = os.path.join(v, 'inputs.json')
        with ZM.fajl(put):
            byli = {}
            if os.path.isfile(put):
                with open(put, encoding='utf-8') as f:
                    byli = json.load(f)
            PS.zapisat_json_atomno(put, {**byli, **vzyato})
    return sorted(vzyato)


def sobrat(nomera: list, dop: dict, mcp_razmery: dict, foto75: str, vyrezki_iz: str, vyrezki_v: str, magaziny=None, sdelannye=None) -> dict:
    """Фильтр списка на входе + новый dop-патч (размеры из MCP) + папка вырезок (у divan.ru — из кадров MCP, правило 4; остальное — из каталога).
    magaziny — магазины MCP; None → `mcp_shops` из rules/views-gate.json (единый источник).
    mcp_razmery: номер → None (нет в MCP) | {sh,g,v}. Файлы каталога копируются/линкуются как есть."""
    mcp_shops = {str(s) for s in (magaziny if magaziny is not None else VG.rules()['mcp_shops'])}
    roli = dop.get('roli') or {}
    karta = dop.get('razmery') or {}
    kart = dop.get('kartochki') or {}
    vh_iz = os.path.join(vyrezki_iz, 'inputs.json')
    inputs = {}
    if os.path.isfile(vh_iz):
        with open(vh_iz, encoding='utf-8') as f:
            inputs = json.load(f)
    os.makedirs(vyrezki_v, exist_ok=True)
    from . import kodom as KD
    from . import razmery_istochniki as RI
    itog = {'vhod': len(nomera), 'ok_iz_mcp': 0, 'ok_kartochka_magazin_bez_mcp': 0, 'tekstil': 0, 'otsev': {}, 'kodom': [], 'vyrezka_iz_mcp': [], 'staraya_iz_kataloga': {}, 'nayti_drugie_foto': {}, 'pometki': {}, 'razmer_iz_mcp_polnyj': 0, 'razmer_dopolnen_kartoy': 0}
    ostalis, otsev, novye_razmery, novye_inputs = [], {}, {}, {}
    for n in nomera:
        k = n.replace(':', '_', 1)
        role = roli.get(n) or (inputs.get(n) or {}).get('role') or (kart.get(n) or {}).get('role') or ''
        divan = n.split(':')[0] in mcp_shops
        card = dict(karta.get(n) or {})
        rz3 = (kart.get(n) or {}).get('razmery_sm')                       # шаг «форма» достраивает габариты из kartochki[номер].razmery_sm [Ш, В, Г] — вход это учитывает
        if rz3 and len(rz3) == 3 and all(rz3) and sum(1 for x in OSI if _est(card.get(x))) < 3:
            card = {'sh': float(rz3[0]), 'v': float(rz3[1]), 'g': float(rz3[2])}
        card = RI.dobrat(card, n, {**dop, 'razmery_mcp': mcp_razmery})     # чего нет в карточке: вторая таблица → MCP → страница магазина (TG 5667)
        if KD.ploskij(role, card):                                    # ковёр, плед, покрывало, полка-доска — плоскость с фото кодом (TG 5625, 5589)
            rz_k = KD.kover_vhod(foto75, k, vyrezki_v, card, (kart.get(n) or {}).get('name') or (inputs.get(n) or {}).get('name') or '')
            if rz_k:
                novye_razmery[n] = rz_k
                itog['pometki'][n] = KD.pometka(role)
                itog['kodom'].append(n)
                ostalis.append(n)
                continue
            if not KD.kover(role):                                    # ковёр без кадра отсеет канон «не 3D» ниже; остальным плоским — своя строка
                otsev[n] = f'{role} — только плоскостью кодом, а кадра или двух размеров нет'
                itog['kodom'].append(n)
                continue
        if KD.mozhet(role, (inputs.get(n) or {}).get('name') or (kart.get(n) or {}).get('name') or ''):      # модель сделает код: ни вырезка, ни три размера входу не нужны
            mc = mcp_razmery.get(n) or {}
            if divan and _est(mc.get('sh')) and _est(mc.get('v')):
                novye_razmery[n] = {'sh': float(mc['sh']), 'v': float(mc['v']), 'g': float(mc.get('g') or 0), 'istochnik': {'sh': 'mcp', 'v': 'mcp'}}
            itog['kodom'].append(n)
            ostalis.append(n)
            continue
        res = reshit(role, card, mcp_razmery.get(n), divan)
        if res['reshenie'] == 'kodom':
            otsev[n] = res['prichina']
            itog['kodom'].append(n)
            continue
        if res['reshenie'] == 'otsev':
            otsev[n] = res['prichina']
            itog['otsev'][res['prichina'].split(':')[0]] = itog['otsev'].get(res['prichina'].split(':')[0], 0) + 1
            continue
        src = os.path.join(vyrezki_iz, k + '.rgba.png')
        row = inputs.get(n)
        mcp_png = os.path.join(foto75, k, 'v0.png')
        dst = os.path.join(vyrezki_v, k + '.rgba.png')
        novaya, pochemu = None, ''
        if divan:
            opis = {'name': (kart.get(n) or {}).get('name'), 'image_url': (kart.get(n) or {}).get('image_url'), **(row or {})}
            novaya, pochemu = vhod_iz_mcp(n, role, {a: b for a, b in opis.items() if b is not None}, foto75, dst, dop.get('views_rules'))
        brak = (novaya or {}).get('pometka') or (pochemu if pochemu.startswith('брак:') else '')
        if brak:                                                      # взят с пометкой; список «найти другое фото» остаётся
            itog['pometki'][n] = itog['nayti_drugie_foto'][n] = brak
        if novaya:
            novye_inputs[n] = novaya
            itog['vyrezka_iz_mcp'].append(n)
        elif os.path.isfile(src) and row:
            _linkovat(src, dst)
            novye_inputs[n] = row
            if divan:
                itog['staraya_iz_kataloga'][n] = pochemu
        elif divan and os.path.isfile(mcp_png):
            # Вход формы без метки происхождения (`remlab.origin`) шаг gen отказывает на старте и роняет всю пачку (ОТКАЗ 08:54): сырой v0.png не годится. Нужна вырезка единого модуля
            # (`salad/trellis/make_inputs.py --set` с адресом главного фото из MCP) — её папка приходит в `sdelannye`; нет — товар не входит, строка называет причину.
            sd = _sdelannyj(sdelannye, n, k)
            if not sd:
                otsev[n] = LINE_NET_METKI
                itog['otsev'][LINE_NET_METKI] = itog['otsev'].get(LINE_NET_METKI, 0) + 1
                continue
            _ubrat(dst)
            shutil.copyfile(sd[0], dst)
            novye_inputs[n] = sd[1]
            itog['vyrezka_iz_mcp'].append(n)
        else:
            otsev[n] = LINE_NET_VYREZKI
            itog['otsev'][LINE_NET_VYREZKI] = itog['otsev'].get(LINE_NET_VYREZKI, 0) + 1
            continue
        ostalis.append(n)
        if divan and n in novye_inputs:
            novye_inputs[n] = {**novye_inputs[n], **foto_ok(n, foto75, dop.get('views_rules'))}      # З4: список ✓ кадров для «нескольких фото» — в строке входа и дальше в паспорт
        novye_razmery[n] = res['razmery']
        for zametka in (res.get('pometka'), ((dop.get('razmery_stranicy') or {}).get(n) or {}).get('pometka')):   # вторая — того, кто смотрел страницу товара
            if zametka:
                itog['pometki'][n] = '; '.join(x for x in (itog['pometki'].get(n), zametka) if x)
        if res['reshenie'] == 'tekstil':
            itog['tekstil'] += 1
        elif divan:
            itog['ok_iz_mcp'] += 1
            ist = res['razmery']['istochnik']
            if all(v == 'mcp' for v in ist.values()):
                itog['razmer_iz_mcp_polnyj'] += 1
            else:
                itog['razmer_dopolnen_kartoy'] += 1
        else:
            itog['ok_kartochka_magazin_bez_mcp'] += 1
    zapisat_inputs(vyrezki_v, nomera, novye_inputs)
    dop2 = dict(dop)
    dop2['vyrezki'] = vyrezki_v
    # З4: входы «нескольких фото» — своя папка этого входа (позы шаг put считает по кадрам foto_ok); готовые входы прежних дней он иначе берёт первыми, не глядя на ✓
    dop2['mv_vhody'] = os.path.join(os.path.dirname(os.path.abspath(vyrezki_v)), 'mv')
    with open(os.path.join(vyrezki_v, 'inputs.json'), encoding='utf-8') as f:
        itog['mv_gotovye'] = len(perenesti_mv(dop.get('mv_vhody'), dop2['mv_vhody'], json.load(f)))
    dop2['razmery'] = {**karta, **novye_razmery}
    return {'ostalis': ostalis, 'otsev': otsev, 'dop': dop2, 'itog': itog}


def zapisat_inputs(papka: str, nomera: list, novye: dict) -> None:
    """Строки ЭТОЙ подготовки заменяются (отсеянные убираются), строки других товаров того же файла остаются."""
    ij = os.path.join(papka, 'inputs.json')
    with ZM.fajl(ij):
        byli = {}
        if os.path.isfile(ij):
            with open(ij, encoding='utf-8') as f:
                byli = json.load(f)
        PS.zapisat_json_atomno(ij, {**{n: r for n, r in byli.items() if n not in set(nomera)}, **novye})


def _ubrat(dst: str) -> None:
    """Старый файл/ссылка на месте входа убирается до записи: запись поверх ссылки переписала бы вырезку каталога."""
    if os.path.lexists(dst):
        os.remove(dst)


def _linkovat(src: str, dst: str) -> None:
    _ubrat(dst)
    try:
        os.symlink(os.path.abspath(src), dst)
    except OSError:
        shutil.copyfile(src, dst)


def dopisat_istochnik(dop: dict, nomera: list, db=None) -> int:
    """Z269: формула размеров включена (`dop.forma.razmery_osi` или файл правил) → в `dop.kartochki[номер].dims_source` вписать `products.dims_source`,
    иначе шаг «форма» считает источник неизвестным и глубину не подгоняет. Выключена — dop не меняем (отпечатки шагов те же). Уже записанное вручную не затираем.
    → сколько номеров дополнено."""
    from . import razmer_osi as RO
    from . import razmery_istochniki as RI
    if not RO.vkl(RO.iz_nastroek((dop.get('forma') or {}))):
        return 0
    n_dop = 0
    kart = dop.setdefault('kartochki', {})
    for n, ds in RI.istochnik_razmerov(nomera, db).items():
        k = kart.setdefault(n, {})
        if not k.get('dims_source'):
            k['dims_source'] = ds
            n_dop += 1
    return n_dop


def dopisat_nalichie(dop: dict, nomera: list, db=None, segodnya: str | None = None) -> int:
    """Z4587 (доделка Z4569, ❓50): `products.in_stock` (только чтение) → `dop['nalichie'][номер] = {v_nalichii: bool, na_datu: 'ГГГГ-ММ-ДД'}` — запись, которую читает шаг `put`
    (`shag_put.nalichie_zapis`; рубильник `rules/put-nalichie.json`). Дата — день запроса (`segodnya` для тестов). Единственное место, где наличие читается из базы при сборке пачки.
    Нет строки товара или `in_stock` пусто — записи нет (put это «нет данных», не отказ); уже записанное вручную не затираем. Сбой базы — исключением, как у `vtoraya_tablica`:
    «не прочитали» не равно «есть в наличии». → сколько записей добавлено."""
    spisok = [n for n in nomera if re.fullmatch(r'\d+:\d+', n)]
    if not spisok:
        return 0
    if db is None:
        import dimless as DL
        db = DL.db
    data = segodnya or datetime.date.today().isoformat()
    sql = ("select shop_mid::text||':'||external_id::text, case when in_stock then 't' else 'f' end from products where shop_mid::text||':'||external_id::text in ("
           + ','.join(f"'{n}'" for n in spisok) + ') and in_stock is not null')
    zap = dop.setdefault('nalichie', {})
    dobavleno = 0
    for r in db(sql):
        if len(r) == 2 and r[1] in ('t', 'f') and r[0] not in zap:                  # psql отдаёт t/f; другое значение — записи нет, не угадываем
            zap[r[0]] = {'v_nalichii': r[1] == 't', 'na_datu': data}
            dobavleno += 1
    return dobavleno


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--spisok', required=True)
    ap.add_argument('--dop', required=True)
    ap.add_argument('--mcp-razmery', required=True, help='JSON: номер → null (нет в MCP) | {sh,g,v}')
    ap.add_argument('--foto75', required=True)
    ap.add_argument('--sdelannye', default=None, help='папка входов, сделанных make_inputs.py для товаров без вырезки в каталоге (inputs.json с origin)')
    ap.add_argument('--papka-vhoda', required=True, help='куда положить новую папку вырезок и результаты')
    ap.add_argument('--razmery-stranicy', default=None, help='JSON: номер → {sh,g,v,istochnik}: размеры со страницы товара магазина (чего нет во второй таблице и MCP)')
    ap.add_argument('--bez-stranic', action='store_true', help='не читать страницы магазина (последний источник размера, TG 5667): только вторая таблица и MCP')
    ap.add_argument('--magaziny', default=None, help='переопределить магазины MCP (через запятую); по умолчанию — mcp_shops из rules/views-gate.json')
    a = ap.parse_args(argv)
    nomera = [s.strip() for s in open(a.spisok, encoding='utf-8') if s.strip()]
    dop = json.load(open(a.dop, encoding='utf-8'))
    mcp = json.load(open(a.mcp_razmery, encoding='utf-8'))
    out = a.papka_vhoda
    os.makedirs(out, exist_ok=True)
    from . import razmery_istochniki as RI
    if 'razmery_vtoraya' not in dop:
        if SCOUT not in sys.path:
            sys.path.insert(0, SCOUT)
        dop['razmery_vtoraya'] = RI.vtoraya_tablica(nomera)             # база не ответила — прогон падает, а не теряет размер молча
    if SCOUT not in sys.path:
        sys.path.insert(0, SCOUT)
    dopisat_istochnik(dop, nomera)                                      # Z269: только при включённой формуле размеров; иначе вход прежний
    dopisat_nalichie(dop, nomera)                                       # Z4587: наличие на день сборки — put читает его за рубильником put-nalichie.json (выкл — на шаг не влияет)
    if a.razmery_stranicy:
        dop['razmery_stranicy'] = json.load(open(a.razmery_stranicy, encoding='utf-8'))
    if not a.bez_stranic:                                              # З5: страницу магазина код читает сам тем, кому не хватило мер после второй таблицы и MCP
        from . import razmery_stranica as RS
        ist = RS.dopolnit(dop, nomera, mcp)
        with open(os.path.join(out, 'razmery-stranicy-itog.json'), 'w', encoding='utf-8') as f:
            json.dump(ist, f, ensure_ascii=False, indent=1)
    res = sobrat(nomera, dop, mcp, os.path.expanduser(a.foto75), dop['vyrezki'], os.path.join(out, 'vyrezki'), (a.magaziny.split(',') if a.magaziny else None), a.sdelannye)
    with open(os.path.join(out, 'spisok.txt'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(res['ostalis']) + '\n')
    with open(os.path.join(out, 'otsev.txt'), 'w', encoding='utf-8') as f:
        for n, why in res['otsev'].items():
            f.write(f'{n}\t{why}\n')
    with open(os.path.join(out, 'zhdut-razmera.txt'), 'w', encoding='utf-8') as f:
        f.write(''.join(f'{n}\n' for n, why in res['otsev'].items() if why.endswith('ждёт размера')))
    with open(os.path.join(out, 'pometki.txt'), 'w', encoding='utf-8') as f:
        for n, why in res['itog']['pometki'].items():
            f.write(f'{n}\t{why}\n')
    with open(os.path.join(out, 'dop.json'), 'w', encoding='utf-8') as f:
        json.dump(res['dop'], f, ensure_ascii=False, indent=1)
    with open(os.path.join(out, 'itog.json'), 'w', encoding='utf-8') as f:
        json.dump(res['itog'], f, ensure_ascii=False, indent=1)
    print(json.dumps(res['itog'], ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
