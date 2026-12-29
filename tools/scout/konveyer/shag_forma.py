#!/usr/bin/env python3
"""Шаг конвейера «ФОРМА» (P0-5 плана `priemka-astra/konveyer-75-plan-itog.md`, ночь 11→12.12; р.6).

Что делает. Берёт сырой GLB от генерации (`glb_syroy`) и по порядку: ПОВОРОТ в плане → РОВНО (низ горизонтален) → РАЗМЕР по карточке
(всё это — `tools/scout/mesh_rovno_razmer.apply`, без упаковки: упаковка — отдельный шаг `upak`), потом ПРОВЕРКИ как ворота:
  1. габариты ДО растяжки пишутся в числа шага (сырой как есть; после поворота и «ровно»; карточка; растяжка по каждой оси). Растяжка по оси > `rastyazhka_peredelka`
     (75 % от равного масштаба) — форма переделывается, размер её не маскирует (`ne_proshla`); от `rastyazhka_glazom` (20 %) — решает глаз (`ne_provereno`);
  2. сторож `mesh_rovno_razmer.check` (габарит ±3 % карточки, низ ≤ 1°, поворот и прямые углы в плане) и сторож углов формы — внутри `apply`;
  3. форма против фото — `forma_check.check` (подложка, лишние куски, дыры, углы, силуэт, пропорции по карточке, ниши, задняя стенка, спинка);
  4. ОПОРЫ: каждая ожидаемая ножка касается пола (допуск `noga_dopusk_mm`, исключения — подвесное, колёса, консоль) — `nozhki_kasayutsya` ниже;
  5. ножки против фото по маскам — `legs_check.legs_report` на масках силуэта `forma_check` (одна рамка у модели и фото).
Результат — `glb_forma` (только при `proshla`). Не прошла — старый `glb_forma` (если был) не трогаем, новый не пишем;
если постановка удалась (поворот найден, размер по карточке есть) — отдельный `glb_postavlen`, он идёт дальше вместо сырой (совет 329; `postavlennyj`).

Статус — одно из четырёх (`kontrakt.py`): proshla · ne_proshla (+причина) · ne_provereno · ne_primenyaetsya. Измерить нечем (нет карточки, фото, низ неясен, файл
не читается) — `ne_provereno`: «прошла» не бывает без проверки. Ковёр / картина / зеркало — `ne_primenyaetsya` («плоскость с фото», делается кодом).

Вход. Файлы — только `tovar.fayl("glb_syroy")` и `tovar.fayl("rgba")`. Карточка (роль, имя, поля «Размеры: … габаритная», либо готовые `razmery_sm` = [Ш, В, Г]) —
`kontekst.dop['kartochki'][nomer]`; нет — поле `vhod.razmery` {sh, g, v} из паспорта товара (читается из `pasport.json`, пишет его шаг `put`).
Пороги — словарь `DEFAULTS` (переопределяются `kontekst.dop['forma']`); ID товаров в коде нет. Деньги 0 долл., Salad не нужен.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
for _p in (HERE, os.path.join(SCOUT, 'salad', 'trellis'), SCOUT):     # HERE: соседей зовём и коротко (`import postanovka`), боевой запуск пути не даёт
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:                                                   # как пакет (`tools.scout.konveyer`) и как скрипт рядом с kontrakt.py
    from tools.scout.konveyer import kontrakt as K
    from tools.scout.konveyer import razmer_osi as RO
except ImportError:                                    # pragma: no cover
    import kontrakt as K  # type: ignore
    import razmer_osi as RO  # type: ignore

PROSHLA, NE_PROSHLA, NE_PROVERENO, NE_PRIMENYAETSYA = K.STATUSY

DEFAULTS = {
    'postanovka_obshchaya': True,      # общая постановка (postanovka.py, пороги и коды — rules/forma-postanovka.json) первым шагом; False — прежний путь (откат одной строкой)
    # растяжка по оси от равного масштаба. Единственное место полос шага: тот же предел получает apply (60 % из mesh-razmer.json — только для ручного mesh_rovno_razmer),
    # иначе на 60–75 % файла нет и смотреть глазу нечего
    'rastyazhka_glazom': 0.20,         # ≤ 20 % — годна; больше — глазом (то же имя читает splyushch.py как порог флага)
    'rastyazhka_peredelka': 0.75,      # > 75 % — брак, платная переделка. Годные по глазу — до 72 % (228055), негодные — 82 и 202 %; гипотеза по 3 точкам
    # ── три полосы вместо одного порога (план konveyer-dorabotka-02 § 4.1; замеры — T-20261212-10): «годна» — идёт дальше; «глазом» — ne_provereno, 0 долл.;
    # «брак» — ne_proshla, платная переделка. Все числа полос — только здесь (клин передаётся в forma_check через её правила).
    'noga_dopusk_mm': 4.0,             # нога «касается пола», если зазор ≤ max(noga_dopusk_mm, noga_dopusk_dolya × высота): у стола 76 см это 7,6 мм (TG 5032)
    'noga_dopusk_dolya': 0.01,
    'noga_brak_mm': 15.0,              # брак: зазор > max(noga_brak_mm, noga_brak_dolya × высота); между годной и браком — глазом. Годные глазом — до 11,9 мм (864005); 2 см — брак
    'noga_brak_dolya': 0.02,
    'noga_ne_noga_dolya': 0.75,        # пятно, низ которого выше этой доли полосы ножек И выше noga_ne_noga_mm, — не ножка: край полосы режет крестовину (кресло 768153, «90 мм»)
    'noga_ne_noga_mm': 50.0,
    'klin_glazom_grad': 8.0,           # противоположные грани не параллельны: ≤ 8° — годна; 8–12° — глазом (Дигарс 9,6° брак глазом, Ивейн 10,42° сомнение: градус один не разделяет)
    'klin_brak_grad': 12.0,            # > 12° — брак (TG 5038)
    # отказы выравнивания (mesh_rovno_razmer): отказ там без файла, здесь решаем — брак или глазом
    'stojki_brak_grad': 20.0,          # стойки вбок: до 20° глазом (раскинутые ножки — замысел: годные глазом 974405 — 13,5°, 353387 — 15,6°)
    'zad_brak_pct': 15.0,              # зад уже переда: до 15 % глазом
    'glazom_otkazy': ('оси карточки переставлены', 'сторож'),        # вопрос к карточке или к нашей обработке, а не к форме модели — переделка не поможет
    'ugol_brak_grad': 5.0,             # углы коробки косые: отклонение от 90° ≤ 5° — глазом (годные глазом: 2,1°, 2,6°, 3,5°), больше — брак
    # силуэт против фото целиком глазом: у годных по глазу «провал» до 4,9 % и «лишнее» до 34 % (182805, 074255, 122989, 138496), у настоящей дыры — 0,9–3,6 %: числом не разделить
    'glazom_proverki': ('силуэт не совпадает', 'в модели провал', 'в модели лишнее'),
    # только у растянутой (> rastyazhka_glazom): эти проверки смотрят на деформированную нами модель (годные 256505, 030238, 211918). Дыры и прочее — брак, как без растяжки
    'glazom_proverki_rastyanutoj': ('пропорции не сходятся', 'лишние куски', 'нет задней стенки'),
    'noga_zona': 0.12,                 # ножки ищем в нижней полосе такой доли высоты предмета
    'noga_max_dolya': 0.35,            # пятно шире этой доли габарита в плане — цоколь/корпус, не ножка
    'noga_min_nozhek': 2,              # меньше двух раздельных ножек — проверка не применима (цоколь, одна опора)
    'noga_yacheek': 120,               # сетка плана: ячеек по длинной стороне
    'noga_min_tochek': 6,              # меньше вершин в пятне — шум
    'nogi_ne_zhdem': ('подвес', 'навесн', 'настен', 'консол', 'полк', 'люстр', 'бра', 'колес', 'колёс', 'картин', 'зеркал', 'ковёр', 'ковер'),
    'nizy_neyasen_povtor': True,       # низ неясен (мягкое/круглое): повтор с главной нижней гранью (как «поворот принят глазом»), итог судят сторожа
    'myagkie_prichiny': ('рябь на плоской грани',),     # причины forma_check, которые не ворота: в числа (forma_myagkie), не в отказ
    'legs_match_zhestko': False,       # сверка ножек с фото по маскам: пока только число в отчёт (неделя режима отчёта), «ворота» — по слову директора
    'ploskie_roli': tuple(json.load(open(os.path.join(SCOUT, 'rules', 'asset-strategies.json'), encoding='utf-8'))['ploskie_roli']['forma']),
}
NE_MERIT_PRICHINY = ('низ неясен', 'не прочитан', 'affine', 'нет ширины/высоты/глубины', 'gltfpack')     # отказ apply, когда ИЗМЕРИТЬ нечем или сбоит инструмент, а не форма плоха


# ---------- вход ----------

def _rules(kontekst) -> dict:
    d = dict(DEFAULTS)
    d.update((getattr(kontekst, 'dop', None) or {}).get('forma', {}) or {})
    return d


def _pasport_razmery(tovar) -> list | None:
    """[Ш, В, Г] из паспорта (vhod.razmery {sh, g, v}); нет паспорта/полей — None."""
    try:
        with open(os.path.join(tovar.papka, 'pasport.json'), encoding='utf-8') as f:
            r = (json.load(f).get('vhod') or {}).get('razmery') or {}
        sh, v, g = r.get('sh'), r.get('v'), r.get('g')
        return [float(sh), float(v), float(g)] if sh and v and g else None
    except (OSError, ValueError, TypeError):
        return None


def _pole_karty(D, params: dict, imya: str):
    """«Длина»/«Ширина» карточки, см: сперва «Размеры: … габаритная», нет — плоское поле."""
    v = params.get(f'Размеры: {imya} габаритная')
    return D._cm(v) if v else D._cm_flat(params.get(imya))


def kartochka(tovar, kontekst) -> dict:
    """→ {'role', 'name', 'params', 'card_cm' [Ш, В, Г] или None, 'istochnik'}."""
    k = ((getattr(kontekst, 'dop', None) or {}).get('kartochki') or {}).get(tovar.nomer) or {}
    out = {'role': k.get('role') or '', 'name': k.get('name') or '', 'params': k.get('params') or None, 'card_cm': None, 'istochnik': '',
           'dims_source': k.get('dims_source')}                  # откуда числа карточки (products.dims_source): «prior…» — глубина из среднего по типу, подгонять нельзя (Z267)
    rz = k.get('razmery_sm')
    if rz and len(rz) == 3 and all(rz):
        out.update(card_cm=[float(x) for x in rz], istochnik='kontekst.razmery_sm')
        return out
    if out['params']:
        from . import razmery_istochniki as RI0
        krug = RI0.krug_karta(out['params'])                                       # круглое: Ш = Г = диаметр (Z167-n30), высота — своя
        if krug:
            out.update(card_cm=krug, istochnik='kontekst.params (круглая: Ш = Г = диаметр)')
            return out
        try:
            import mesh_c_dims as D
            # плоские поля «Длина/Ширина/Глубина/Высота» (нет «Размеры: …габаритная») разбирает card_dims_flat: Дл = наибольшая горизонталь → ширина;
            # у card_dims их нет, и карточка падала на паспорт, где sh/g — как подписаны в магазине (у банкетки «Длина 46, Ширина 122» — перепутаны)
            dl_gl_v, why = D.card_dims_flat(out['params'])
            if dl_gl_v:
                out.update(card_cm=[dl_gl_v[0], dl_gl_v[2], dl_gl_v[1]], istochnik='kontekst.params')
                from . import razmery_istochniki as RI
                rol = out['role'] or ((getattr(kontekst, 'dop', None) or {}).get('roli') or {}).get(tovar.nomer)
                if RI.krovat(rol, out['name']):                                     # card_dims берёт в ширину наибольшую горизонталь, а у кровати это длина — вглубь
                    dlina, shirina = _pole_karty(D, out['params'], 'Длина'), _pole_karty(D, out['params'], 'Ширина')
                    if dlina and shirina:
                        out['card_cm'] = [shirina, dl_gl_v[2], dlina]
                return out
        except ImportError:                                                         # pragma: no cover
            pass
    rz = _pasport_razmery(tovar)
    if rz:
        out.update(card_cm=rz, istochnik='pasport.vhod.razmery')
        return out
    import dimless as DL                                                            # единый источник правила «текстиль без высоты по природе» (подушка, плед, шторы)
    role = out['role'] or ((getattr(kontekst, 'dop', None) or {}).get('roli') or {}).get(tovar.nomer) or ''
    r2 = _pasport_razmery_2(tovar) if DL.mozhno_bez_razmerov(role) else None          # только декору третью меру даёт модель (TG 5663)
    if r2:
        out.update(card_cm=r2, istochnik='pasport.vhod.razmery (2 из 3; третья — с модели)')
    return out


def _pasport_razmery_2(tovar) -> list | None:
    """[Ш, В, Г] из паспорта с ровно одной неизвестной мерой (None): её дальше считают с модели (`vysota_s_modeli`, `gorizontal_s_modeli`)."""
    try:
        with open(os.path.join(tovar.papka, 'pasport.json'), encoding='utf-8') as f:
            r = (json.load(f).get('vhod') or {}).get('razmery') or {}
        sh, v, g = r.get('sh'), r.get('v'), r.get('g')
        tri = [float(x) if x else None for x in (sh, v, g)]
        return tri if tri.count(None) == 1 else None
    except (OSError, ValueError, TypeError):
        return None


def litso_podushki(card, syroj_sm, rol) -> tuple[list, int] | None:
    """Подушка с двумя числами в карточке [А, None, Б]: это лицо А × Б. → ([Ш, В, Г] с назначенной толщиной, ось толщины) или None (не тот случай).
    Лежит (тонкая ось сетки — вертикаль) — толщина идёт в высоту, иначе подушка стоит и толщина — в глубину."""
    import postanovka as PO
    if str(rol or '').strip().lower() != 'подушка' or card[1] is not None or not card[0] or not card[2]:
        return None
    try:
        x, y, z = (float(v) for v in syroj_sm)
    except (TypeError, ValueError):
        return None
    a, b = float(card[0]), float(card[2])
    t = round(PO.rules()['podushka_tolshchina_dolya'] * min(a, b), 1)
    return ([a, t, b], 1) if y < min(x, z) else ([a, b, t], 2)


def vysota_s_modeli(card, syroj_sm) -> float | None:
    """Высота текстиля с самой модели, не выдуманная: сырая форма (без прежней растяжки) масштабируется ОДНИМ числом так, чтобы её горизонтальные меры (X, Z) совпали по сумме
    с известными мерами карточки (ширина + глубина); высота — ВЕРТИКАЛЬНАЯ ось модели Y в этом масштабе (не «наименьшая мера»: стоящая подушка 45×45×15 — высота 45, не блин 15;
    директор 12.12, совет 293 P1). `card` = [Ш, None, Г]; `syroj_sm` = меры модели в см в порядке осей [X, Y, Z] (glTF: Y вверх; как `gab()` в `_vypolnit`)."""
    try:
        x, y, z = (float(v) for v in syroj_sm)
        p, q = float(card[0]), float(card[2])
    except (TypeError, ValueError):
        return None
    if min(x, y, z, p, q) <= 0:
        return None
    return round(y * (p + q) / (x + z), 1)


def _fake_params(card_cm) -> dict:
    sh, v, g = card_cm
    return {'Размеры: Длина габаритная': f'{sh:g}см', 'Размеры: Глубина габаритная': f'{g:g}см', 'Размеры: Высота габаритная': f'{v:g}см'}


def _sha_pravil() -> str:
    h = []
    for imya in ('mesh-razmer.json', 'forma-check.json', 'camera-check.json'):
        p = os.path.join(SCOUT, 'rules', imya)
        h.append(K.sha_fayla(p) if os.path.isfile(p) else 'net')
    return K.sha_dannyh(h)


def vneshnij_vhod(tovar, kontekst) -> dict:
    """Что, кроме `glb_syroy`, меняет результат: фото, карточка, пороги и пороги модулей (run.py кладёт это в хеш входа шага)."""
    k = kartochka(tovar, kontekst)
    rgba = tovar.fayly.get('rgba')
    return {'rgba': K.sha_fayla(rgba) if rgba and os.path.isfile(rgba) else 'net', 'role': k['role'], 'card_cm': k['card_cm'], 'params': k['params'],
            'pravila': _sha_pravil(), 'porogi': {a: b for a, b in _rules(kontekst).items()}}


# ---------- опоры: каждая ожидаемая ножка касается пола ----------

def _stoit_na_ostalnyh(chisla: dict) -> bool:
    """Общая постановка уже решила, что висящая ножка не брак: chisla[postanovka][shagi][opory][stoit_na_ostalnyh][stoit] (опоры постановки, правило R-NOGA-STOIT)."""
    o = ((((chisla.get('postanovka') or {}).get('shagi') or {}).get('opory')) or {})
    return bool((o.get('stoit_na_ostalnyh') or {}).get('stoit'))


def nozhki_kasayutsya(v: np.ndarray, f: np.ndarray | None = None, R: dict | None = None) -> dict:
    """Вершины v (метры, y вверх; пол — самая низкая вершина) и грани f. Ножки = раздельные пятна в плане нижней полосы `noga_zona` высоты:
    пятно = закрашенные треугольники граней, целиком лежащих в полосе (у ножки-бруска это её торец: боковым граням вершин в полосе может не хватать);
    касается = у пятна есть вершина ниже допуска max(`noga_dopusk_mm`, `noga_dopusk_dolya` × высота); висит выше max(`noga_brak_mm`, `noga_brak_dolya` × высота) —
    полоса 'brak', между ними — 'glazom'. Нет граней — берутся точки вершин (грубее). Цоколь/одно широкое пятно (шире `noga_max_dolya` габарита)
    и меньше `noga_min_nozhek` ножек — «не применимо», не отказ. → {'primenimo', 'nozhek', 'visyat', 'zazory_mm', 'ok', 'polosa', 'dopusk_mm', 'brak_mm', 'prichina'}."""
    from PIL import Image, ImageDraw
    from scipy import ndimage
    R = dict(DEFAULTS, **(R or {}))
    v = np.asarray(v, float)
    y0 = float(v[:, 1].min())
    H = float(v[:, 1].max()) - y0
    out = {'primenimo': False, 'nozhek': 0, 'visyat': 0, 'zazory_mm': [], 'ok': True, 'polosa': 'godna', 'prichina': ''}
    if H <= 0 or len(v) < 10:
        out['prichina'] = 'нет высоты'
        return out
    tol = max(R['noga_dopusk_mm'] / 1000.0, R['noga_dopusk_dolya'] * H)
    brak = max(R['noga_brak_mm'] / 1000.0, R['noga_brak_dolya'] * H)
    out.update(dopusk_mm=round(tol * 1000, 1), brak_mm=round(brak * 1000, 1))
    h = v[:, 1] - y0
    zmax = R['noga_zona'] * H
    ext = v.max(0) - v.min(0)
    side = max(float(ext[0]), float(ext[2]))
    cell = side / int(R['noga_yacheek'])
    lo = np.array([v[:, 0].min(), v[:, 2].min()])
    nx, nz = int(ext[0] / cell) + 3, int(ext[2] / cell) + 3

    def ij(p):
        return np.floor((np.asarray(p)[:, [0, 2]] - lo) / cell).astype(int) + 1

    img = Image.new('L', (nz, nx), 0)
    dr = ImageDraw.Draw(img)
    if f is not None and len(f):
        f = np.asarray(f)
        tri = f[(h[f] <= zmax).all(1)]
        for a, b, c in tri:
            p = ij(v[[a, b, c]])
            dr.polygon([(int(q[1]), int(q[0])) for q in p], fill=255)
        used = np.unique(tri) if len(tri) else np.array([], int)
        zv = v[used]
    else:
        zv = v[h <= zmax]
        for q in ij(zv):
            dr.point((int(q[1]), int(q[0])), fill=255)
    if len(zv) < R['noga_min_tochek']:
        out['prichina'] = 'нижняя полоса пуста'
        return out
    gz = ndimage.binary_dilation(np.array(img) > 0, iterations=1)
    lab, m = ndimage.label(gz, structure=np.ones((3, 3)))
    nogi = []
    for i in range(1, m + 1):
        ii, jj = np.nonzero(lab == i)
        if len(ii) < 4:
            continue
        w = max(ii.max() - ii.min() + 1, jj.max() - jj.min() + 1) * cell
        if w > R['noga_max_dolya'] * side:                                              # цоколь, корпус до пола
            continue
        nogi.append(lab == i)
    if len(nogi) < R['noga_min_nozhek']:
        out['prichina'] = f'раздельных ножек {len(nogi)} < {R["noga_min_nozhek"]}: проверка не применима (цоколь / одна опора)'
        return out
    out['primenimo'] = True
    out['nozhek'] = len(nogi)
    zq = ij(zv)
    zh = zv[:, 1] - y0
    zaz, cen = [], []
    for msk in nogi:
        vnutri = msk[zq[:, 0], zq[:, 1]]
        ii, jj = np.nonzero(msk)
        cen.append([round(float(lo[0] + (ii.mean() - 1 + 0.5) * cell), 4), round(float(lo[1] + (jj.mean() - 1 + 0.5) * cell), 4)])   # центр пятна в плане: (x, z), м
        if not vnutri.any():
            zaz.append(None)
        else:
            low = float(zh[vnutri].min())
            zaz.append(0.0 if low <= tol else round(low * 1000, 1))               # зазор: самая низкая вершина пятна над полом
    krai = max(R['noga_ne_noga_dolya'] * zmax, R['noga_ne_noga_mm'] / 1000.0)
    cen = [c for c, z in zip(cen, zaz) if z is None or z / 1000 <= krai]
    zaz = [z for z in zaz if z is None or z / 1000 <= krai]
    out['nozhek'] = len(zaz)
    if len(zaz) < R['noga_min_nozhek']:
        out.update(primenimo=False, prichina=f'ножек у пола {len(zaz)} < {R["noga_min_nozhek"]}: проверка не применима')
        return out
    out['zazory_mm'] = zaz
    out['centry_m'] = cen
    out['visyat'] = int(sum(1 for z in zaz if z != 0.0))
    out['ok'] = out['visyat'] == 0
    if not out['ok']:
        # пятно без единой вершины (None) — зазор не измерен: глазом, а не платная переделка
        out['polosa'] = 'brak' if any(z is not None and z / 1000 > brak for z in zaz) else 'glazom'
        out['prichina'] = (f'ножки не касаются пола: {out["visyat"]} из {out["nozhek"]} выше пола на {", ".join("?" if z is None else f"{z:g}" for z in zaz if z != 0.0)} мм '
                           f'(допуск {out["dopusk_mm"]:g}, брак от {out["brak_mm"]:g})')
    return out


# ---------- сверка ножек с фото ----------

def nozhki_s_foto(sil: dict | None) -> dict:
    """`legs_check.legs_report` на масках силуэта `forma_check` (модель `_M`, фото `_P` — в одной рамке). Нет масок/модуля — {'primenimo': None}."""
    if not sil or '_M' not in sil or '_P' not in sil:
        return {'primenimo': None, 'prichina': 'нет масок силуэта'}
    try:
        import legs_check as LC
        rep = LC.legs_report(np.asarray(sil['_M'], bool), np.asarray(sil['_P'], bool), LC.load_rules())
    except Exception as e:  # noqa: BLE001
        return {'primenimo': None, 'prichina': f'legs_check: {type(e).__name__}: {str(e)[:120]}'}
    return {'primenimo': bool(rep.get('applicable')), 'mismatch': bool(rep.get('mismatch')), 'nozhek_foto': rep.get('n_photo'), 'nozhek_forma': rep.get('n_mesh'),
            'oshibka_k_tolshchine': rep.get('err_over_w_max'), 'pol_dy_pct': rep.get('floor_dy_pct'), 'prichina': rep.get('why') or ''}


# ---------- ядро ----------

PROREZI_CHISLA = ('rol', 'korpusnaya', 'vyrovneno', 'fasad', 'gor_shvov', 'vert_shvov', 'gor_slabyh', 'vert_slabyh', 'shvov_vsego', 'slabyh_vsego',
                  'gor_glubina_mm', 'vert_glubina_mm', 'yachejka_mm')


def prorezi_merka(glb: str, role: str) -> dict:
    """Прорези (швы ящиков и дверец) выровненной формы → {'status', 'prichina', 'chisla'} для `chisla['prorezi']` паспорта. Мерка: никакой статус отсюда шаг НЕ отклоняет
    (`ne_proshla` «нет прорезей» — слово измерителя, глаз по листу решает, брак ли это); сбой измерения — `ne_provereno` с причиной, шаг идёт дальше.
    Пороги и корпусные роли — `rules/forma-check.json` (разделы `proreza`, `rear.roles`), в коде их нет. Деньги 0."""
    try:
        from . import proreza as PR
        r = PR.izmerit_glb(glb, role=role or '')
        c = r.get('chisla') or {}
        return {'status': r.get('status'), 'prichina': r.get('prichina') or '', 'chisla': {k: c[k] for k in PROREZI_CHISLA if k in c}}
    except Exception as e:  # noqa: BLE001 — мерка не должна ронять шаг формы
        return {'status': NE_PROVERENO, 'prichina': f'прорези не измерены: {type(e).__name__}: {str(e)[:160]}', 'chisla': {'rol': role or ''}}


def _okrugl(x, n=1):
    return None if x is None else [round(float(a), n) for a in x]


def _pravila_formy(FC, R: dict) -> dict:
    """Правила forma_check с полосами клина из DEFAULTS: у шага «форма» их числа одни, в forma-check.json их нет."""
    d = FC.rules()
    d['pryamo'] = dict(d.get('pryamo') or {}, parallel_eye=R['klin_glazom_grad'], parallel_tol=R['klin_brak_grad'])
    return d


def _otkaz_brak(why: str, rep: dict, R: dict) -> bool:
    """Отказ выравнивания → брак (True) или глазом (False). Незнакомый отказ — брак, как было."""
    if why.startswith(tuple(R['glazom_otkazy'])):
        return False
    if why.startswith('стойки наклонены'):
        return max(abs(float(a)) for a in rep.get('наклон_стоек_град') or [90.0]) > R['stojki_brak_grad']
    if why.startswith('зад уже переда'):
        return float(rep.get('зад_уже_переда_%', 100.0)) > R['zad_brak_pct']
    return True


def _postavit(glb_syroy: str, rgba: str, kar: dict, flat0: str, td: str, chisla: dict):
    """ОБЩАЯ постановка (postanovka.py — одна на все конвейеры, совет 307/312, владелец TG 5646): очистка → низ → поворот в плане → перёд к камере фото → мерки в своих осях.
    → (статус, причина, поставленный_glb, сомнения). Статус None — идём дальше (растяжка и ворота) по поставленному файлу; твёрдый брак — NE_PROSHLA; не измерить — NE_PROVERENO.
    Сомнения (коды из rules/forma-postanovka.json «somnenie») — не брак, «решает глаз». Поставленный файл — тот же сырой GLB с впечатанной матрицей (карты и UV целы)."""
    try:
        from tools.scout.konveyer import postanovka as PO
    except ImportError:                                        # pragma: no cover
        import postanovka as PO  # type: ignore
    import mesh_rovno_razmer as RR
    rabota = os.path.join(td, 'postanovka')
    os.makedirs(rabota, exist_ok=True)
    try:
        po = PO.postanovka(glb_syroy, rgba, kar, rabota=rabota)
    except Exception as e:  # noqa: BLE001
        chisla['postanovka'] = {'status': 'upala', 'oshibka': f'{type(e).__name__}: {str(e)[:160]}'}
        return NE_PROVERENO, f'постановка формы упала: {type(e).__name__}: {str(e)[:160]}', None, []
    chisla['postanovka'] = {k: v for k, v in PO._bez_massivov(po).items() if k in ('status', 'prichiny', 'glazom', 'ne_provereno', 'zametki', 'shagi', 'vremya_s')}
    if po.get('karta_sm'):
        chisla['karta_po_modeli'] = po['karta_sm']             # числа карточки, расставленные по осям модели (razmery_istochniki.osi_po_modeli): дальше — только они
    if po.get('M') is not None:
        chisla['_M'] = po['M']                                  # поворот найден — пригодится и при браке (`postavlennyj`); забирает `_vypolnit`
    tverd, somn = PO.razdelit(po.get('prichiny') or [], PO.DEFAULTS)
    chisla['postanovka_kody'] = sorted({p['kod'] for p in po.get('prichiny') or []})
    if tverd:
        chisla['postanovka_kod'] = tverd[0]['kod']
        return NE_PROSHLA, '; '.join(p['tekst'] for p in tverd), None, []
    if po.get('telo') is None or po.get('M') is None:
        return NE_PROVERENO, 'постановка: ' + '; '.join(po.get('ne_provereno') or ['тело не получено']), None, []
    posed = os.path.join(td, 'postavlen.glb')
    try:
        RR.P.bake(flat0, posed, po['M'], po['shift'])
    except Exception as e:  # noqa: BLE001
        return NE_PROVERENO, f'постановка: поставленный файл не записан ({type(e).__name__}: {str(e)[:120]})', None, []
    glazom = [f'{p["kod"]}: {p["tekst"]} — решает глаз' for p in somn] + [str(x) for x in (po.get('glazom') or [])] + [str(x) for x in (po.get('ne_provereno') or [])]
    return None, '', posed, glazom


def gorizontal_s_modeli(card, syroj_sm) -> float | None:
    """Нет ширины или глубины: масштаб по известной высоте; из двух горизонтальных осей модели та, что ближе к известной мере, — она и есть, другая — недостающая."""
    try:
        x, y, z = (float(v) for v in syroj_sm)
        vys, izv = float(card[1]), float(card[0] or card[2])
    except (TypeError, ValueError):
        return None
    if min(x, y, z, vys, izv) <= 0:
        return None
    a, b = x * vys / y, z * vys / y
    return round(b if abs(a - izv) <= abs(b - izv) else a, 1)


def _vypolnit(glb_syroy: str, rgba: str, dst: str, kar: dict, R: dict, force_level: bool = False, hran: dict | None = None) -> tuple[str, str, dict]:
    """Всё, кроме договора с `run.py`: → (статус, причина, числа). Файл `dst` пишется ТОЛЬКО при `proshla`."""
    import mesh_rovno_razmer as RR
    chisla: dict = {'karta_sm': kar['card_cm'], 'istochnik_karty': kar['istochnik'], 'rol': kar['role']}
    card = kar['card_cm']
    ro_n = RO.iz_nastroek(R)
    net_osi0 = RO.net_osi(card, kar.get('role'), ro_n) if RO.vkl(ro_n) else []         # Z322: нет Ш или В в карточке — до подстановки «с модели»
    with tempfile.TemporaryDirectory(prefix='forma-', dir=os.path.dirname(dst)) as td:
        try:
            gab = lambda v: (v.max(0) - v.min(0)) * 100  # noqa: E731
            chisla['syroj_sm'] = _okrugl(gab(RR.vertices(glb_syroy, td)))                          # габарит файла как есть (узлы с прежним масштабом считаются)
            flat0, cut0 = RR.flatten(glb_syroy, td)
            chisla['syroj_bez_masshtaba_sm'] = _okrugl(gab(RR.P.load(flat0)[0]))                    # форма нейросети без прежней растяжки узлами — до поворота и до размера
            chisla['masshtabov_snyato'] = cut0
        except Exception as e:  # noqa: BLE001
            return NE_PROVERENO, f'сырой файл не прочитан: {type(e).__name__}: {str(e)[:160]}', chisla
        lico = litso_podushki(card, chisla.get('syroj_bez_masshtaba_sm'), kar.get('role'))
        if lico is not None:                                                                  # подушка: два числа карточки — лицо, толщина — доля меньшей стороны
            card, os_t = lico
            kar = dict(kar, card_cm=card, os_tolshchiny=os_t)
            chisla['karta_sm'] = card
            chisla['tolshchina_podushki'] = {'sm': card[os_t], 'istochnik': 'доля меньшей стороны лица (карточка толщины не называет)'}
        if card[1] is None:                                                                   # текстиль без высоты по природе: высота — с модели (слово владельца TG 5048)
            vys = vysota_s_modeli(card, chisla.get('syroj_bez_masshtaba_sm'))
            if vys is None:
                return NE_PROVERENO, 'высота текстиля с модели не посчитана: меры сырой формы не прочитаны', chisla
            card = [card[0], vys, card[2]]
            kar = dict(kar, card_cm=card)
            chisla['karta_sm'] = card
            chisla['vysota_s_modeli'] = {'sm': vys, 'syroj_sm': chisla.get('syroj_bez_masshtaba_sm'), 'istochnik': 'размер с модели: высоты в карточке нет'}
        if None in card:                                                                      # декор без ширины или глубины
            mera = gorizontal_s_modeli(card, chisla.get('syroj_bez_masshtaba_sm'))
            if mera is None:
                return NE_PROVERENO, 'недостающая мера с модели не посчитана: меры сырой формы не прочитаны', chisla
            i = card.index(None)
            card = [mera if j == i else c for j, c in enumerate(card)]
            kar = dict(kar, card_cm=card)
            chisla['karta_sm'] = card
            chisla['mera_s_modeli'] = {'kakaya': ('ширина', 'высота', 'глубина')[i], 'sm': mera, 'pometka': 'размер не сверен'}
        out = os.path.join(td, 'glb_forma.glb')
        src_apply, glazom_po = glb_syroy, []
        if R.get('postanovka_obshchaya', True):                                                    # ОБЩАЯ постановка — первым шагом: боком/задом не оставляет (TG 5646)
            st_po, why_po, posed, glazom_po = _postavit(glb_syroy, rgba, kar, flat0, td, chisla)
            M = chisla.pop('_M', None)
            if chisla.get('karta_po_modeli'):
                card = chisla['karta_po_modeli']
                kar = dict(kar, card_cm=card)
                chisla['karta_sm'] = card
            if hran is not None and M is not None:
                hran['M'] = M
            if st_po is not None:
                return st_po, why_po, chisla
            src_apply = posed
        ro = RO.iz_nastroek(R)
        formula = ro if RO.vkl(ro) else None                                                  # Z267: формула размеров (судим Ш и В, глубина — подгонка или своя; брака нет)
        kw_f = {'formula': formula, 'dims_source': kar.get('dims_source')} if formula is not None else {}      # выключено — вызов apply ровно прежний
        rep = RR.apply(src_apply, out, card, kar['role'], force_level=force_level, pack=False, stretch_limit=R['rastyazhka_peredelka'], **kw_f)
        if not rep.get('готово') and 'низ неясен' in str(rep.get('причина')) and not force_level and R['nizy_neyasen_povtor']:
            chisla['nizy_neyasen'] = rep.get('причина')                                   # мягкое/круглое: нижней грани нет — ровняем по главной нижней, итог судят сторожа ниже
            rep = RR.apply(src_apply, out, card, kar['role'], force_level=True, pack=False, stretch_limit=R['rastyazhka_peredelka'], **kw_f)
        if hran is not None and rep.get('готово') and os.path.isfile(out):
            shutil.copyfile(out, hran['put'])                    # ровный, повёрнутый, по карточке — то, что было бы glb_forma при «прошла»
        chisla['ravnyj_sm'] = rep.get('габарит_ровный_см')
        chisla['povernuto_nizom_grad'] = rep.get('наклон_до_град')
        iskaz = rep.get('искажение_формы')
        if iskaz:
            chisla['rastyazhka_osi_pct'] = [round(100 * (float(x) - 1), 1) for x in iskaz]       # Ш, В, Г: + тянем, − сжимаем, от равного масштаба
        chisla['rastyazhka_max_pct'] = rep.get('растяжка_макс_%')
        chisla['apply_status'] = rep.get('статус')
        glazom: list[str] = []                                                                     # полоса «глазом»: не брак и не «годна» — ждёт вердикта, 0 долл.
        pct = rep.get('растяжка_макс_%')
        if kar.get('os_tolshchiny') is not None and iskaz:                                          # толщину подушки назначили мы: растяжку судим по лицу
            a, b = (float(x) for n, x in enumerate(iskaz) if n != kar['os_tolshchiny'])
            pct = round(100 * (max(a, b) / min(a, b) - 1), 1)
            chisla['rastyazhka_max_pct'] = pct
        if formula is not None and rep.get('формула'):                                            # приговор по формуле: только «проверить человеком», брака и отказа нет
            chisla['formula_razmerov'] = rep['формула']
            p_f, t_f = RO.prigovor(rep['формула']['otkloneniya'], rep['формула']['glubina'], formula)
            staroe = pct if (kar.get('os_tolshchiny') is not None and iskaz) else rep.get('прежняя_растяжка_макс_%')       # что дало бы прежнее правило (по лицу, если толщину назначили мы)
            lim = 100 * R['rastyazhka_peredelka']
            p_f, t_f = RO.staroe_brak_minimum(p_f, t_f, staroe is not None and staroe > lim,
                                              f'прежнее правило: растяжка {staroe:g} % > {lim:g} % — брак по размеру')       # формула брак в «годна» не переводит (a5 29.12)
            if p_f:
                glazom.append(t_f)
            pct = None
        if formula is not None and net_osi0:                                                      # Z322: ось без числа в карточке не судилась — только «проверить человеком»
            chisla['net_osi'] = net_osi0
            glazom.append(RO.tekst_net_osi(net_osi0))
        if pct is not None and pct > 100 * R['rastyazhka_glazom']:
            tekst = (f'растяжка по оси {pct:g} % > {100 * R["rastyazhka_glazom"]:g} % (брак от {100 * R["rastyazhka_peredelka"]:g} %), сырая без прежней растяжки '
                     f'{chisla["syroj_bez_masshtaba_sm"]} см, ровная {chisla["ravnyj_sm"]} см, карточка {card} см')
            if pct > 100 * R['rastyazhka_peredelka']:
                return NE_PROSHLA, tekst, chisla
            glazom.append(tekst + ' — решает глаз')
        if not rep.get('готово'):
            why = str(rep.get('причина') or 'apply без причины')
            if any(s in why for s in NE_MERIT_PRICHINY):
                return NE_PROVERENO, why, chisla
            if _otkaz_brak(why, rep, R):                                                           # растяжка не прощает чужой отказ: отказ по самой растяжке сюда не доходит
                return NE_PROSHLA, why, chisla
            glazom.append(why.split(': форма')[0] + ' — решает глаз')
            chisla['glazom'] = glazom
            return NE_PROVERENO, 'глазом: ' + '; '.join(glazom), chisla
        chisla['zamer_posle'] = rep.get('замер_после')
        chisla['ugly_formy'] = rep.get('углы_формы')
        # «проверить» от apply — только в числа: углы судит сторож `forma_check` (forma_pryamo) на выпрямленной форме, растяжку — порог выше;
        # свой, более жёсткий порог углов здесь отклонял годную Келу (перед–верх 87,8° при исходных 87,99°)
        chisla['zametki'] = [t for t in (rep.get('проверить') or []) if not t.startswith('растяжка')]
        # прорези корпусной мебели — МЕРКА, не ворота (совет 297; слово владельца TG 5030): число швов на фасаде пишем в паспорт, статус шага не меняем;
        # решает глаз по листу, а сверка эталонов (`sverka_etalon`) видит, что прорези проверены (и «нет прорезей» у ТВ-тумбы — тоже числом)
        chisla['prorezi'] = prorezi_merka(out, kar['role'])
        # форма корпуса против размеров каталога (Z99, владелец TG 4322/4326/4332): клин, дыра сзади, кривая крыша, габарит — БРАК КОДОМ.
        # Исключение из «бракует только человек» — слово владельца TG 4332 («код … определяет АВТОМАТОМ брак по форме»); мягкой мебели не касается.
        try:
            from tools.scout.konveyer import forma_razmery as FRZ
        except ImportError:                                        # pragma: no cover
            import forma_razmery as FRZ  # type: ignore
        frz = FRZ.proverit_glb(out, card, kar['role'], rabota=td)
        chisla['forma_razmery'] = {k: frz[k] for k in ('primenimo', 'ok', 'chisla')}
        if not frz['ok']:
            return NE_PROSHLA, frz['prichina'], chisla
        # форма против фото — ворота
        import forma_check as FC
        fc = FC.check(out, rgba, kar['role'] or None, R=_pravila_formy(FC, R), name=kar['name'] or None, dims_h_cm=card[1], card_params=kar['params'] or _fake_params(card))
        sil = fc.pop('_sil', None)
        chisla['forma_check'] = {'itog': fc.get('итог'), 'prichiny': fc.get('причины'), 'ne_provereno': fc.get('не_проверено'), 'podskazki': fc.get('подсказки'), 'versiya': fc.get('версия'),
                                 'siluet': {k: v for k, v in (fc.get('силуэт') or {}).items() if not k.startswith('_')}}
        zhestkie = [p for p in (fc.get('причины') or []) if not any(m in p for m in R['myagkie_prichiny'])]
        chisla['forma_myagkie'] = [p for p in (fc.get('причины') or []) if p not in zhestkie]       # рябь граней: лечится выравниванием (forma_flat.py), глазом годной не видна — в заметки
        glaz_proverki = R['glazom_proverki'] + (R['glazom_proverki_rastyanutoj'] if glazom else ())      # glazom здесь непуст только из-за растяжки
        perenos: list[str] = []
        if R.get('postanovka_obshchaya', True):                                                    # совет 312: спорные коды (пропорции, зад, перекос…) — сомнение, не брак; твёрдые уже отсеяла постановка
            try:
                from tools.scout.konveyer import postanovka as PO
            except ImportError:                                # pragma: no cover
                import postanovka as PO  # type: ignore
            somn = set(PO.DEFAULTS.get('somnenie') or ())
            perenos = [p for p in zhestkie if kod_prichiny(p) in somn]
            zhestkie = [p for p in zhestkie if p not in perenos]
            glazom.extend(p + ' — решает глаз (сомнение по правилам постановки)' for p in perenos)
        ugly = fc.get('углы') or {}
        otkl = max([abs(ugly[a] - 90.0) for a in ('перед_бок', 'перед_верх', 'бок_верх') if ugly.get(a) is not None] or [90.0])
        na_glaz = [p for p in zhestkie if any(m in p for m in glaz_proverki) or ('углы формы косые' in p and otkl <= R['ugol_brak_grad'])]
        zhestkie = [p for p in zhestkie if p not in na_glaz]
        glazom.extend(p + ' — решает глаз' for p in na_glaz)
        if fc.get('итог') == 'огрех' and zhestkie:
            return NE_PROSHLA, 'форма: ' + '; '.join(zhestkie), chisla
        if fc.get('итог') != 'ok' and not (fc.get('итог') == 'огрех' and (chisla['forma_myagkie'] or na_glaz or perenos) and not zhestkie):
            ne_prov = list(fc.get('не_проверено') or []) or ['огрех без причины' if fc.get('итог') == 'огрех' else 'нет причины']      # ждёт глаза, 0 долл., не переделка
        else:
            ne_prov = []
            glazom.extend(u for u in fc.get('не_проверено') or [] if 'не параллельны' in u)          # клин «глазом» не теряется, когда остальное — рябь (Дигарс 9,6°)
        # опоры
        zh = any(w in (kar['role'] + ' ' + kar['name']).lower() for w in R['nogi_ne_zhdem'])
        if zh:
            chisla['opory'] = {'primenimo': False, 'prichina': 'подвесное / колёса / консоль — ножек у пола не ждём'}
        else:
            ov, of = RR.P.load(RR.flatten(out, td, keep_scale=True)[0])
            chisla['opory'] = nozhki_kasayutsya(ov, of, R)
            if chisla['opory']['primenimo'] and chisla['opory']['polosa'] == 'brak' and _stoit_na_ostalnyh(chisla):
                # совет 322: сырая мерка видит висящую ножку, но общая постановка показала — тело стоит на остальных (центр массы внутри опоры): пометка, не брак (как в к2)
                chisla['opory']['polosa'] = 'glazom'
                chisla['opory']['prichina'] = (chisla['opory'].get('prichina') or '') + ' — тело стоит на остальных ножках (центр массы внутри их опоры), решает глаз'
            if chisla['opory']['primenimo'] and chisla['opory']['polosa'] == 'brak':
                return NE_PROSHLA, 'опоры: ' + chisla['opory']['prichina'], chisla
            if chisla['opory']['primenimo'] and chisla['opory']['polosa'] == 'glazom':
                glazom.append('опоры: ' + chisla['opory']['prichina'])
        lg = nozhki_s_foto(sil)
        chisla['nozhki_s_foto'] = lg
        if R['legs_match_zhestko'] and lg.get('primenimo') and lg.get('mismatch'):
            return NE_PROSHLA, f'ножки не как на фото: {lg.get("prichina") or "legs_match"}', chisla
        glazom.extend(glazom_po)                                                                   # сомнения общей постановки — к тем, что ждут глаза
        if ne_prov or glazom:                                                                      # опоры меряются и тут: сомнение по форме не прячет висящую ногу
            chisla['glazom'] = ne_prov + glazom
            kandidat = os.path.join(os.path.dirname(dst), 'glb_forma_glazom.glb')                  # глазу есть что смотреть; «годна» — брать этот файл
            shutil.copyfile(out, kandidat)
            chisla['glb_na_glaz'] = kandidat
            return NE_PROVERENO, ('форма не проверена: ' if ne_prov else 'глазом: ') + '; '.join(chisla['glazom']), chisla
        os.replace(out, dst + '.tmp')
    os.replace(dst + '.tmp', dst)
    return PROSHLA, '', chisla


# ---------- код причины отказа (совет 91, § 6 konveyer-noch-razbivka.md): по нему povtor.py выбирает путь переделки ----------
# Три группы пути для forma: А — (mv, другое фото, зерно +1); Б — (зерно +1, mv, другое фото); В — только повтор шага кодом.
# Коды — слова § 6 латиницей; словарь `povtor.py` (р.1) — единственный источник: при расхождении имён правится ЭТА таблица.
GRUPPA = {'ne_po_razmeram': 'A', 'dyra': 'A', 'net_polki': 'A', 'neverna_glubina': 'A', 'proporcii': 'A', 'trapeciya': 'A', 'visyashchaya_nozhka': 'A',
          'lishnij_kusok': 'B', 'naklon': 'B', 'perekos': 'B', 'povorot_v_plane': 'V', 'forma_drugoe': 'A'}
KODY_PO_SLOVAM = (                                    # порядок важен: берётся причина, чьё слово стоит в тексте РАНЬШЕ всех; ключ — подстрока (нижний регистр)
    ('не сходится с размерами каталога', 'ne_po_razmeram'),                                 # forma_razmery.py: брак кодом (владелец TG 4332), не мягкий
    ('опоры:', 'visyashchaya_nozhka'), ('ножки не как на фото', 'visyashchaya_nozhka'),
    ('повёрнут в плане', 'povorot_v_plane'), ('повернут в плане', 'povorot_v_plane'),
    ('растяжка по оси', 'proporcii'), ('пропорции не сходятся', 'proporcii'), ('габарит расходится', 'proporcii'), ('оси карточки переставлены', 'proporcii'),
    ('глубин', 'neverna_glubina'),
    ('зад уже переда', 'trapeciya'), ('трапец', 'trapeciya'),
    ('клином', 'perekos'), ('не параллельны', 'perekos'), ('вмятины', 'perekos'),            # клин и вмятины — группа Б (TG 5038)
    ('углы перед', 'perekos'), ('углы бок', 'perekos'), ('у круглой формы', 'perekos'),      # замечания «глазом» сторожа углов (forma_pryamo.py)
    ('верх от горизонта', 'naklon'), ('план повёрнут', 'povorot_v_plane'), ('какая из четырёх граней', 'povorot_v_plane'),
    ('нет задней стенки', 'dyra'), ('нет сиденья', 'dyra'), ('пустота внутри', 'dyra'),
    ('лишнее вне силуэта', 'lishnij_kusok'),
    ('splyushchivanie', 'proporcii'),                                                        # проверка «сплющивание» (splyushch.py)
    ('стойки наклонены', 'naklon'), ('низ наклонён', 'naklon'), ('наклон', 'naklon'),
    ('прямые углы', 'perekos'), ('углы формы косые', 'perekos'), ('сторож углов', 'perekos'), ('перекос', 'perekos'), ('рябь', 'perekos'),
    ('лишние куски', 'lishnij_kusok'), ('подложка', 'lishnij_kusok'),
    ('дыр', 'dyra'), ('сквозное окно', 'dyra'), ('провал', 'dyra'),
    ('ниши', 'net_polki'), ('пустая коробка', 'net_polki'), ('спинк', 'net_polki'), ('полк', 'net_polki'), ('перегородк', 'net_polki'),
    ('силуэт не совпадает', 'proporcii'),
)


def kod_prichiny(tekst: str) -> str:
    """Причина, чьё слово стоит в тексте раньше всех → код из GRUPPA; не узнали — forma_drugoe (путь группы А)."""
    t = (tekst or '').lower()
    nashli = [(t.find(k), n, kod) for n, (k, kod) in enumerate(KODY_PO_SLOVAM) if k in t]
    return min(nashli)[2] if nashli else 'forma_drugoe'


ZAMECHANIE_GLAZOM = ('глазом:', 'решает глаз', 'опоры:')       # замер есть, но он в полосе сомнения


def _prichiny_porozn(tekst: str) -> list[str]:
    """Причины через «;» — по отдельности; «;» внутри скобок («в 1,8 раза; порог 1.65») причину не режет, иначе хвост даёт ложный forma_drugoe."""
    out, nachalo, skobok = [], 0, 0
    for i, ch in enumerate(tekst or ''):
        skobok += (ch == '(') - (ch == ')')
        if ch == ';' and skobok <= 0:
            out.append(tekst[nachalo:i])
            nachalo = i + 1
    out.append((tekst or '')[nachalo:])
    return [x.strip() for x in out if x.strip()]


# Спорные коды: пропорции меряются на непоставленной (наклонённой) форме — возможна ложная растяжка (директор 19:4x, совет 312 В); переделка — только по жёстким кодам
MYAGKIE_KODY = ('proporcii', 'neverna_glubina', 'perekos', 'forma_drugoe', 'net_polki', 'trapeciya')


def vypolnit(glb_syroy: str, rgba: str, dst: str, kar: dict, R: dict, force_level: bool = False, hran: dict | None = None) -> tuple[str, str, dict]:
    """→ (статус, причина, числа). Полоса — в числах `polosa`: godna (proshla) · glazom (ne_provereno, ждёт глаза, 0 долл.) · brak (ne_proshla).
    При ne_proshla причина начинается с кода («proporcii: …»); в числах — prichina_kod, prichiny_kody, gruppa_peredelki (A/B/V). У «глазом» код тоже в числах, переделки нет."""
    st, why, chisla = _vypolnit(glb_syroy, rgba, dst, kar, R, force_level, hran)
    if st == NE_PROSHLA and (chisla.get('postanovka_kod') or kod_prichiny(why)) in MYAGKIE_KODY:          # сомнение, не жёсткий брак: решает глаз, автопеределки нет (совет 312 путь В)
        kod = chisla.get('postanovka_kod') or kod_prichiny(why)                                    # код твёрдого брака постановки главнее слов причины
        chisla['polosa'] = 'glazom'
        chisla['prichina_kod'] = kod
        chisla['prichiny_kody'] = sorted({kod_prichiny(x) for x in _prichiny_porozn(why)} | {kod})
        chisla['glazom'] = list(chisla.get('glazom') or []) + [why]
        chisla['myagkij_brak'] = True
        return NE_PROVERENO, f'решает глаз ({kod}): {why}', chisla
    if st == PROSHLA:
        chisla['polosa'] = 'godna'
    elif st == NE_PROSHLA:
        kod = chisla.get('postanovka_kod') or kod_prichiny(why)                                  # код твёрдого брака постановки уже известен — по словам не гадаем
        chisla['polosa'] = 'brak'
        chisla['prichina_kod'] = kod
        chisla['prichiny_kody'] = sorted({kod_prichiny(x) for x in _prichiny_porozn(why)} | {kod})
        chisla['gruppa_peredelki'] = GRUPPA[kod]
        why = f'{kod}: {why}'
    elif chisla.get('glazom'):
        chisla['polosa'] = 'glazom'
        kody = [kod_prichiny(x) for x in chisla['glazom'] if any(m in x for m in ZAMECHANIE_GLAZOM)]    # «не измерен», «не проверить» — кода нет: это нехватка замера, а не дефект
        if kody:
            chisla['prichina_kod'] = kody[0]
            chisla['prichiny_kody'] = sorted(set(kody))
    return st, why, chisla


def nuzhen_klyuch() -> bool:
    from tools.scout.konveyer import postanovka as PS
    return PS.nuzhen_klyuch()


PREZHNYAYA_MODEL = 'prezhnyaya-model'                                                      # та же папка, что в pasport.py: прежние модели не удаляем (директор 15.12)
FAJLY_FORMY = ('glb_forma.glb', 'glb_postavlen.glb', 'glb_forma_glazom.glb')              # что шаг пишет в папку товара и может переписать (глазу — кандидат `glb_forma_glazom`)


def sohranit_reshennye(tovar, kontekst) -> list:
    """Защита «ошибка → защита» (директор 16.12, стул 127484: пересчёт формы переписал `glb_forma_glazom.glb` b841b551, о котором директор уже сказал «годен»).
    Перед записью: файл формы в папке товара, о котором есть слово человека (`itogi`, kto директор/владелец, по sha), копируется в `prezhnyaya-model/<N>/<имя>` —
    пересчёт его перепишет, а решение привязано к sha. Тот же sha уже отложен — не копим. Строка в `prezhnyaya-model/zhurnal.txt`; → список записей (идёт в числа шага)."""
    from tools.scout.konveyer import reshenie_cheloveka as RC
    klyuch = RC.klyuch_po_shagam((getattr(kontekst, 'dop', None) or {}).get('put_shagov', ''))
    kor = os.path.join(tovar.papka, PREZHNYAYA_MODEL)
    zapisi, papka_n = [], None
    for imya in FAJLY_FORMY:
        put = os.path.join(tovar.papka, imya)
        if not os.path.isfile(put):
            continue
        r = RC.naiti(klyuch, tovar.nomer, [put])
        if not r or r['vid'] not in ('ok', 'brak'):
            continue
        sha = RC._sha(put)
        est = [os.path.join(kor, n, imya) for n in sorted(os.listdir(kor)) if os.path.isfile(os.path.join(kor, n, imya))] if os.path.isdir(kor) else []
        if any(RC._sha(x) == sha for x in est):
            continue
        if papka_n is None:
            n = 1
            while os.path.exists(os.path.join(kor, str(n))):
                n += 1
            papka_n = str(n)
        dst = os.path.join(kor, papka_n, imya)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(put, dst + '.chast')                                                   # обрезанная копия не должна сойти за целую
        os.replace(dst + '.chast', dst)
        zapisi.append({'fajl': imya, 'sha': sha, 'vid': r['vid'], 'kto': r['kto'], 'papka': os.path.join(PREZHNYAYA_MODEL, papka_n)})
        with open(os.path.join(kor, 'zhurnal.txt'), 'a', encoding='utf-8') as f:
            f.write(f'{time.strftime("%Y-%m-%d %H:%M")} {imya} {sha}: слово человека ({r["kto"]}, {r["vid"]}); форма пересчитывается и перепишет файл — '
                    f'прежний отложен в {PREZHNYAYA_MODEL}/{papka_n}/\n')
    return zapisi


def run(tovar, kontekst):
    t0 = time.time()
    from tools.scout.konveyer import kodom as KD        # внутри функции: файл запускают и скриптом
    if KD.est(tovar):
        return KD.propustit(tovar, 'glb_syroy', 'glb_forma', 'форма')
    R = _rules(kontekst)
    kar = kartochka(tovar, kontekst)
    if any(w == (kar['role'] or '').lower() for w in R['ploskie_roli']):
        return K.ne_primenyaetsya(f'{kar["role"]}: плоскость с фото, не меш — делается кодом', vremya_s=round(time.time() - t0, 2))
    src = tovar.fayl('glb_syroy')                                                           # нет файла — NetFayla, run.py ответит ne_provereno
    rgba = tovar.fayl('rgba')
    if not kar['card_cm']:
        return K.ne_provereno('нет размеров карточки (ширина/высота/глубина): ровно и размер не посчитать', vremya_s=round(time.time() - t0, 2))
    dst = tovar.novyj_put('glb_forma')
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    otlozheno = sohranit_reshennye(tovar, kontekst)                                         # до любой записи: решённую человеком модель пересчёт не теряет
    force = tovar.nomer in ((getattr(kontekst, 'dop', None) or {}).get('forma', {}) or {}).get('force_level', [])
    hran = {'put': dst + '.post'}
    st, why, chisla = vypolnit(src, rgba, dst, kar, R, force_level=force, hran=hran)
    rez = K.Rezultat(status=st, prichina=why, chisla=json.loads(json.dumps(chisla, ensure_ascii=False, default=str)), vremya_s=round(time.time() - t0, 2))
    if st == PROSHLA:
        rez.vyhod = {'glb_forma': dst}
    else:                                                                                  # «не проверено» и брак: поставленный файл есть всегда (6а); его вход у платных шагов отсекает run._bez_postavlen
        put = tovar.novyj_put('glb_postavlen')
        kak = postavlennyj(src, put, hran, chisla.get('karta_sm'))
        if kak:
            rez.vyhod = {'glb_postavlen': put}
            rez.chisla['postavlen'] = kak
    if os.path.exists(hran['put']):
        os.remove(hran['put'])
    if otlozheno:
        rez.chisla['prezhnyaya_model'] = otlozheno
    vertikal_korpusa(rez, kar, tovar)
    proverka_naklona(rez, kar, tovar)
    proverka_sverhu(rez, kar, tovar)
    proverka_krivo(rez, kar, tovar, kontekst=kontekst)
    proverka_reek(rez, kar, tovar)
    po_resheniyu_cheloveka(rez, tovar, kontekst)
    K.otmetit_net_klyucha(rez, (rez.chisla.get('postanovka') or {}).get('shagi'))
    return rez


def _reshaet_glaz(rez, tovar, status_glazom: str, put: str, prichina: str) -> None:
    """Программа модель не бракует, но и «годной» не называет: решает глаз."""
    rez.status, rez.prichina = status_glazom, f'решает глаз: {prichina}'
    rez.chisla['polosa'] = 'glazom'
    if status_glazom == NE_PROVERENO:                 # и при платном шаге за формой: «на глаз» не отдаёт glb_forma, вход платных шагов отсекает run._bez_postavlen
        put2 = tovar.novyj_put('glb_postavlen')
        os.replace(put, put2)
        rez.vyhod = {'glb_postavlen': put2}


def proverka_reek(rez, kar: dict, tovar, status_glazom: str = NE_PROVERENO) -> None:
    """Корпусная мебель с длинными прямыми рейками: кромки реек (нарисованы краской) меряются на готовом файле. До калибровки порога — только число в паспорте,
    статус формы не меняется (`rejki_reshaet_glaz`, otvet-58): 2 мм — это 1 пиксель снимка, по замерам комод (4,7 мм) и шкаф-купе (3,3–4,3) не разделяются."""
    put = (rez.vyhod or {}).get('glb_forma') or (rez.vyhod or {}).get('glb_postavlen')
    if not put or not os.path.isfile(put):
        return
    import postanovka as PO
    import rejki as RK
    try:
        shag, tekst = RK.proverit(put, kar, PO.rules())
    except Exception as e:  # noqa: BLE001 — мерка не посчиталась: это не брак товара
        shag, tekst = {'status': 'ne_provereno', 'pochemu': f'{type(e).__name__}: {str(e)[:120]}'}, None
    rez.chisla['rejki'] = shag
    if not tekst or not PO.rules().get('rejki_reshaet_glaz'):
        return
    rez.chisla['glazom'] = list(rez.chisla.get('glazom') or []) + [tekst]
    if rez.status == PROSHLA:
        _reshaet_glaz(rez, tovar, status_glazom, put, tekst)


def proverka_naklona(rez, kar: dict, tovar, status_glazom: str = NE_PROVERENO) -> None:
    """«Годной» наклонённая модель не бывает: главная горизонтальная плоскость готового файла (крышка, сиденье, диск опоры) не лежит ровно → решает глаз.
    Мягкое без плоского дна (`niz_po_karte_roli`) — вне проверки."""
    put = (rez.vyhod or {}).get('glb_forma') or (rez.vyhod or {}).get('glb_postavlen')
    if rez.status != PROSHLA or not put or not os.path.isfile(put):
        return
    import postanovka as PO
    R = PO.rules()
    if any((kar.get('role') or '').lower().startswith(w) for w in R.get('niz_po_karte_roli', [])):
        return
    try:
        import numpy as np
        import mesh_rovno_razmer as RR
        import ploskost as PL
        with tempfile.TemporaryDirectory(prefix='forma-naklon-') as td:
            V, F = RR.P.load(RR.flatten(put, td)[0])
        o = PL.ostatok(np.asarray(V, float), np.asarray(F), R)
    except Exception as e:  # noqa: BLE001 — не измерилось ≠ брак: пишем причину
        rez.chisla['naklon'] = {'oshibka': f'{type(e).__name__}: {str(e)[:160]}'}
        _reshaet_glaz(rez, tovar, status_glazom, put, f'наклон не измерен: {type(e).__name__}')     # сбой измерителя не оставляет успех
        return
    if o is not None:
        rez.chisla['naklon'] = o[1]
        _reshaet_glaz(rez, tovar, status_glazom, put, f'модель стоит с наклоном {o[1]["naklon_grad"]:g}° (главная плоскость не горизонтальна)')


def proverka_sverhu(rez, kar: dict, tovar) -> None:
    """«Годной» трапеция не бывает: у корпусной мебели передняя и задняя кромки сверху равны (`forma_sverhu.py`). Переделка за деньги сама не идёт."""
    put = (rez.vyhod or {}).get('glb_forma')
    if rez.status != PROSHLA or not put or not os.path.isfile(put):
        return
    import forma_sverhu as FS
    import postanovka as PO
    R = PO.rules()
    if not FS.korpus(kar, R):
        return
    try:
        import numpy as np
        import mesh_rovno_razmer as RR
        with tempfile.TemporaryDirectory(prefix='forma-sverhu-') as td:
            V, F = RR.P.load(RR.flatten(put, td)[0])
        s = FS.kromki(np.asarray(V, float), np.asarray(F))
    except Exception as e:  # noqa: BLE001 — не измерилось ≠ брак: пишем причину
        rez.chisla['sverhu'] = {'oshibka': f'{type(e).__name__}: {str(e)[:160]}'}
        return
    if s is None:
        return
    rez.chisla['sverhu'] = s
    why = FS.prigovor(s, R['korpus_sverhu_porog'])
    if why:
        rez.chisla.update(polosa='brak', prichina_kod='trapeciya', prichiny_kody=['trapeciya'], bez_peredelki='новое правило формы: платная переделка только по слову директора')
        rez.status, rez.prichina = NE_PROSHLA, f'trapeciya: {why}'


def proverka_krivo(rez, kar: dict, tovar, status_glazom: str = NE_PROVERENO, kontekst=None) -> None:
    """«Годной» кривая не бывает (владелец TG 2919–2928): низ не на полу, наклон корпуса или горизонтальных граней, повёрнутый фасад → решает глаз. Правило — `krivo.py`."""
    put = (rez.vyhod or {}).get('glb_forma') or (rez.vyhod or {}).get('glb_postavlen')
    if rez.status != PROSHLA or not put or not os.path.isfile(put):
        return
    import postanovka as PO
    if any((kar.get('role') or '').lower().startswith(w) for w in PO.rules().get('niz_po_karte_roli', [])):
        return
    from tools.scout.konveyer import krivo as KR
    ne = KR.pochemu_ne_trogat(tovar, kontekst, [getattr(tovar, 'fayly', {}).get('glb_syroy'), put])
    d = KR.izmerit(put, posle_dovorota=not ne)     # наклон, который уберёт запись поворота в файл (шаг upak), — не повод на глаз
    rez.chisla['krivo'] = d
    why = KR.prichiny(d)
    if why and ne:                                 # только пометка: статус и файл формы прежние, иначе пропали бы решение человека или платный шаг
        rez.chisla['krivo_ostavleno'] = f'{ne}; по замеру криво: {", ".join(why)}'
    elif why:
        _reshaet_glaz(rez, tovar, status_glazom, put, f'криво: {", ".join(why)}')


def po_resheniyu_cheloveka(rez, tovar, kontekst) -> None:
    """Слово человека об именно этой модели (по sha сырой или поставленной) главнее программы: «годен» → годна, «брак» → не прошла, даже если у программы годна.
    Причина программы остаётся рядом."""
    put = (rez.vyhod or {}).get('glb_forma') or (rez.vyhod or {}).get('glb_postavlen')
    from tools.scout.konveyer import reshenie_cheloveka as RC
    syroj = tovar.fayly.get('glb_syroy')
    r = RC.naiti(RC.klyuch_po_shagam((kontekst.dop or {}).get('put_shagov', '')), tovar.nomer, [p for p in (syroj, put) if p])
    if not r or r['vid'] not in ('ok', 'brak'):
        return
    if r['vid'] == 'brak':
        if rez.status != NE_PROSHLA:                            # свой брак программы остаётся как есть — со своим кодом и своей переделкой
            rez.chisla['po_resheniyu_cheloveka'] = {'vid': 'brak', 'kto': r['kto'], 'pochemu': r['pochemu'], 'programma': rez.prichina}
            rez.chisla.update(polosa='brak', bez_peredelki='брак человека: переделка только по его слову')
            rez.status, rez.prichina = NE_PROSHLA, f'брак ({r["kto"]}): {r["pochemu"] or "без пояснения"}; программа: {rez.prichina or rez.status}'
        return
    if rez.status == PROSHLA or not put or not os.path.isfile(put):
        return
    if 'glb_postavlen' in rez.vyhod:
        put2 = tovar.novyj_put('glb_forma')
        os.replace(put, put2)
        rez.vyhod = {'glb_forma': put2}
    rez.chisla['po_resheniyu_cheloveka'] = {'kto': r['kto'], 'pochemu': r['pochemu'], 'programma': rez.prichina}
    rez.status, rez.prichina = PROSHLA, f'{RC.pometka(r)}; программа: {rez.prichina}'


def vertikal_korpusa(rez, kar: dict, tovar, status_glazom: str = NE_PROVERENO) -> None:
    """Последнее действие формы: корпус с крышкой и стенками не остаётся наклонённым (`vertikal.py`, пороги — rules/forma-postanovka.json).
    Выровнять не вышло (наклон больше предела) — «годной» такая не бывает: решает глаз."""
    put = (rez.vyhod or {}).get('glb_forma') or (rez.vyhod or {}).get('glb_postavlen')
    if not put or not os.path.isfile(put):
        return
    import postanovka as PO
    import vertikal as VK
    R = PO.rules()
    try:
        rep = VK.vyrovnyat(put, f'{kar["role"]} {kar["name"]}', R)
    except Exception as e:  # noqa: BLE001 — не выровнялось ≠ брак: пишем причину, файл как был
        rez.chisla['vertikal'] = {'oshibka': f'{type(e).__name__}: {str(e)[:160]}'}
        return
    if rep is None:
        return
    rez.chisla['vertikal'] = rep
    if rez.status == PROSHLA and rep['dolya_ploskostej'] >= R['vertikal_dolya_ploskostej'] and rep['stalo_grad'] > R['vertikal_min_grad']:
        _reshaet_glaz(rez, tovar, status_glazom, put, f'корпус наклонён на {rep["stalo_grad"]:g}° ({rep["pochemu"]})')


def postavlennyj(src: str, put: str, hran: dict, karta) -> str:
    """Форма не принята, а дальше всё равно идёт модель с размером карточки и поворотом (совет 329 В1; директор 13.12): ровный файл, а если до него не дошло —
    поворот постановки и размер карточки. → чем поставлен; '' — поворот или размер неизвестен, дальше пойдёт сырая («без размера и поворота»)."""
    if os.path.isfile(hran['put']):
        os.replace(hran['put'], put)
        return 'rovno'
    if hran.get('M') is None or not karta or None in karta:
        return ''
    try:
        from tools.scout.konveyer import shag_forma_post as FP        # внутри функции: он сам импортирует этот модуль
        FP.postavit(src, put, {'M': hran['M']}, karta)
    except Exception:  # noqa: BLE001 — не поставили: остаётся сырая, приговор формы не меняется
        return ''
    return 'postanovka'


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description='Шаг «форма» на одном файле: поворот → ровно → размер → проверки. Файл glb_forma пишется только при proshla.')
    ap.add_argument('glb')
    ap.add_argument('rgba')
    ap.add_argument('dst')
    ap.add_argument('--cm', type=float, nargs=3, required=True, metavar=('SH', 'V', 'G'), help='карточка: ширина высота глубина, см')
    ap.add_argument('--role', default='')
    ap.add_argument('--name', default='')
    ap.add_argument('--params', default=None, help='JSON полей карточки')
    ap.add_argument('--force-level', action='store_true')
    a = ap.parse_args(argv)
    kar = {'role': a.role, 'name': a.name, 'params': json.loads(a.params) if a.params else None, 'card_cm': list(a.cm), 'istochnik': 'cli'}
    st, why, chisla = vypolnit(a.glb, a.rgba, a.dst, kar, dict(DEFAULTS), a.force_level)
    chisla.pop('zamer_posle', None)
    print(json.dumps({'status': st, 'prichina': why, 'chisla': chisla}, ensure_ascii=False, default=str))
    return {PROSHLA: 0, NE_PROSHLA: 3, NE_PROVERENO: 4, NE_PRIMENYAETSYA: 0}[st]


if __name__ == '__main__':
    sys.exit(main())
