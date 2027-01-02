"""Z4577 (план Z4561, №7 цель 1): put — «главное фото не товар» (упаковка, отражение вместо предмета, набор с вещами, не тот тип) → следующее фото / ждёт глаза. Код за рубильником
`rules/views-gate.json → ne_tovar.on` (по умолчанию выкл). Без сети, Salad и денег.
  · признаки формы (fill, black) — PIL, на синтетических кадрах;
  · 7 найденных глазом (векторы признаков с реальных вырезок Z4561) → подозрение у 3 по форме, у 4 (набор, не тот тип) код-слой молчит — граница зафиксирована;
  · хорошие → нет; три известные ложные тревоги (обувница, тумба, стеллаж) → подозрение допустимо, но итог `ne_provereno`, не брак;
  · рубильник выкл → шаг как раньше, в паспорте нет ключа; вкл и подозрение → следующее годное foto_dop, иначе `ne_provereno` «нужен глаз директора».
    python3 tools/scout/konveyer/tests/test_ne_tovar.py          (или pytest)"""
import atexit
import copy
import json
import os
import shutil
import sys
import tempfile

import pytest
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_ne_tovar')

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import shag_put as S  # noqa: E402

TMP = tempfile.mkdtemp(prefix='sh-nt-')
atexit.register(shutil.rmtree, TMP, ignore_errors=True)
BOEVOE = json.load(open(os.path.join(ROOT, 'tools', 'scout', 'rules', 'views-gate.json'), encoding='utf-8'))
RAZ = {'sh': 80, 'g': 40, 'v': 70, 'istochnik': 'тест'}

# --- векторы признаков реальных вырезок (Z4561, priznaki.json): (роль, fill, black, что на кадре)
NAYDENNYE = {
    'gauss-korobka':   ('лампа', 0.924, 0.634),     # розничная коробка светильника
    'slide-otrazhenie': ('шкаф', 0.631, 0.214),      # в кадре отражение комнаты
    'slide-polovina':  ('шкаф', 0.630, 0.160),      # половина шкафа + отражение
}
NE_LOVIT_FORMOJ = {                                   # набор с вещами и «не тот тип» форма не видит вообще — ловит только глаз-слой или человек
    'titan-nabor-1':   ('гардеробная система', 0.579, 0.162),
    'titan-nabor-2':   ('гардеробная система', 0.477, 0.016),
    'panel-ne-lyustra-1': ('люстра', 0.871, 0.001),
    'panel-ne-lyustra-2': ('люстра', 0.829, 0.000),
}
HOROSHIE = {                                          # предмет целиком на чистой вырезке
    'divan': ('диван', 0.853, 0.008), 'shkaf': ('шкаф', 0.967, 0.0), 'krovat': ('кровать', 0.516, 0.003), 'vaza': ('ваза', 0.839, 0.005),
    'komod': ('комод', 0.884, 0.004), 'stol': ('стол обеденный', 0.252, 0.155), 'bra': ('бра', 0.716, 0.001), 'lampa': ('лампа', 0.176, 0.0), 'lyustra': ('люстра', 0.336, 0.0),
}
LOZHNYE = {                                           # известные ложные тревоги по форме (Z4561 § 2): узкая обувница, ажурный стеллаж, пара тумб
    'obuvnica': ('обувница', 0.591, 0.0), 'stellazh': ('стеллаж', 0.283, 0.0), 'tumby': ('тумба прикроватная', 0.613, 0.018),
}
CFG = BOEVOE['ne_tovar']


def pr(fill, black):
    return {'fill': fill, 'black': black}


# ---------------------------------------------------------------- правило в боевом файле
def test_boevoe_pravilo_vykl_po_umolchaniyu_i_poroghi_po_tipam():
    assert CFG['on'] is False, 'рубильник включает директор, по умолчанию выкл'
    assert (CFG.get('glaz') or {}).get('on') is False, 'глаз-слой — только заготовка, выкл'
    roli = {r for sloj in CFG['kod'] for r in sloj['roli']}
    assert {'люстра', 'бра', 'лампа', 'шкаф', 'комод', 'стеллаж', 'обувница'} <= roli and 'диван' not in roli, 'тип без слоя код не трогает'


# ---------------------------------------------------------------- признаки формы (PIL)
def kadr(path, risunok, temno=False, size=(400, 300)):
    im = Image.new('RGBA', size, (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cvet = (10, 10, 10, 255) if temno else (210, 60, 60, 255)
    for box in risunok:
        d.rectangle(box, fill=cvet)
    im.save(path)
    return path


def test_priznaki_formy_na_sinteticheskih_kadrah():
    polnyj = S.priznaki_ne_tovar(kadr(os.path.join(TMP, 'p1.png'), [(50, 50, 349, 249)], temno=True))
    assert polnyj == {'fill': 1.0, 'black': 1.0}, polnyj
    svetlyj = S.priznaki_ne_tovar(kadr(os.path.join(TMP, 'p2.png'), [(50, 50, 349, 249)]))
    assert svetlyj == {'fill': 1.0, 'black': 0.0}, svetlyj
    dve_polosy = S.priznaki_ne_tovar(kadr(os.path.join(TMP, 'p3.png'), [(50, 50, 99, 249), (300, 50, 349, 249)]))     # две полосы по краям рамки: внутри рамки пусто
    assert dve_polosy['fill'] < 0.4 and dve_polosy['black'] == 0.0, dve_polosy
    assert S.priznaki_ne_tovar(os.path.join(TMP, 'net.png')) is None, 'нет файла'
    Image.new('RGBA', (40, 40), (0, 0, 0, 0)).save(os.path.join(TMP, 'pusto.png'))
    assert S.priznaki_ne_tovar(os.path.join(TMP, 'pusto.png')) is None, 'пустая маска'


# ---------------------------------------------------------------- код-слой по векторам реальных вырезок
@pytest.mark.parametrize('imya', sorted(NAYDENNYE))
def test_nayden_ne_tovar_kod_sloj_daet_podozrenie(imya):
    rol, fill, black = NAYDENNYE[imya]
    da, pch = S.ne_tovar_kod(rol, pr(fill, black), CFG)
    assert da and 'заполнение рамки' in pch, (imya, pch)


@pytest.mark.parametrize('imya', sorted(NE_LOVIT_FORMOJ))
def test_nabor_i_ne_tot_tip_kod_sloj_molchit_granica(imya):
    rol, fill, black = NE_LOVIT_FORMOJ[imya]
    assert S.ne_tovar_kod(rol, pr(fill, black), CFG) == (False, ''), 'их ловит только глаз-слой / человек — граница зафиксирована'


@pytest.mark.parametrize('imya', sorted(HOROSHIE))
def test_horoshij_kadr_bez_podozreniya(imya):
    rol, fill, black = HOROSHIE[imya]
    assert S.ne_tovar_kod(rol, pr(fill, black), CFG)[0] is False, imya


@pytest.mark.parametrize('imya', sorted(LOZHNYE))
def test_lozhnye_trevogi_dopustimy_no_eto_tolko_podozrenie(imya):
    rol, fill, black = LOZHNYE[imya]
    assert S.ne_tovar_kod(rol, pr(fill, black), CFG)[0] is True, 'узкий/ажурный прямоугольный тип: заполнение < 0,75 → подозрение (итог в тестах run ниже — ne_provereno, не брак)'


def test_porogi_tochno_i_tip_bez_sloya():
    assert S.ne_tovar_kod('лампа', pr(0.85, 0.5), CFG)[0] is True and S.ne_tovar_kod('лампа', pr(0.849, 0.9), CFG)[0] is False and S.ne_tovar_kod('лампа', pr(0.99, 0.499), CFG)[0] is False
    assert S.ne_tovar_kod('шкаф', pr(0.749, 0.0), CFG)[0] is True and S.ne_tovar_kod('шкаф', pr(0.75, 0.0), CFG)[0] is False
    assert S.ne_tovar_kod('диван', pr(0.1, 0.9), CFG)[0] is False and S.ne_tovar_kod(None, pr(0.1, 0.9), CFG)[0] is False, 'тип без слоя не трогаем'
    assert S.ne_tovar_kod('Шкаф', pr(0.5, 0.0), CFG)[0] is True, 'регистр роли не важен'
    assert S.ne_tovar_kod('шкаф', {}, CFG)[0] is False and S.ne_tovar_kod('шкаф', pr(0.5, 0.0), {})[0] is False, 'нет признаков или слоёв — нет подозрения'


def test_glaz_sloj_zagotovka_nichego_ne_govorit():
    assert S.ne_tovar_glaz('x.png', 'шкаф', {'glaz': {'on': True}}) == (False, '')


# ---------------------------------------------------------------- шаг put сквозь run
def gotovit(imya, rol, risunok, dop=(), temno=False, ne_tovar=None, bez_klyucha=False):
    """Товар `imya`: вырезка (рисунок) + foto_dop (список рисунков; None в списке = метки нет) + ворота (одно фото) + правила с ne_tovar (или без ключа)."""
    papka = tempfile.mkdtemp(prefix='nt-', dir=TMP)
    vyr, f75 = os.path.join(papka, 'vyrezki'), os.path.join(papka, 'foto75')
    key = '112923_' + imya
    sku = '112923:' + imya
    os.makedirs(vyr)
    os.makedirs(os.path.join(f75, key))
    cut = kadr(os.path.join(vyr, key + '.rgba.png'), risunok, temno)
    kadr(os.path.join(f75, key, 'v0.png'), [(60, 60, 340, 240)])
    json.dump([{'id': sku, 'files': [{'file': 'v0.png', 'size': [400, 300], 'fill_bbox': 0.8, 'rect_no_cutout': False, 'empty': False}]}], open(os.path.join(f75, 'index.json'), 'w'))
    json.dump({'products': [{'id': sku, 'v1plus_cutouts': []}]}, open(os.path.join(f75, 'v1plus-vyrezki.json'), 'w'))
    foto_dop = {}
    for i, ris in enumerate(dop, 1):
        if ris is None:
            foto_dop[str(i)] = {}
            continue
        f = kadr(os.path.join(vyr, f'{key}.f{i}.rgba.png'), ris)
        foto_dop[str(i)] = {'input_png_sha256': K.sha_fayla(f)}
    row = {'role': rol, 'name': 'тест ' + imya, 'image_url': 'https://x/' + imya + '.jpg', 'input_png_sha256': K.sha_fayla(cut)}
    if foto_dop:
        row['foto_dop'] = foto_dop
    json.dump({sku: row}, open(os.path.join(vyr, 'inputs.json'), 'w'), ensure_ascii=False)
    pravila = {'foto75_dir': f75, 'min_usable': 2, 'same_angle_iou': 0.97, 'mcp_shops': ['112923'], 'paint_models': [], 'vrashchayushcheesya': BOEVOE['vrashchayushcheesya'], 'verdicts': {}}
    if ne_tovar is not None:
        pravila['ne_tovar'] = ne_tovar
    rules = os.path.join(papka, 'rules.json')
    json.dump(pravila, open(rules, 'w'))
    kt = K.Kontekst(papka_progona=os.path.join(papka, 'run'), versiya_koda='t', dop={'vyrezki': vyr, 'views_rules': rules, 'razmery': {sku: RAZ}}, potolok=15.0)
    t = K.Tovar(sku, K.papka_tovara(kt.papka_progona, sku))
    return t, kt, cut


def vkl(**kw):
    c = copy.deepcopy(CFG)
    c['on'] = True
    c.update(kw)
    return c


PLOHOJ_SHKAF = [(50, 50, 99, 249), (300, 50, 349, 249)]       # две полосы по краям рамки: заполнение ≈ 0,3 — «отражение вместо шкафа»
HOROSHIJ_SHKAF = [(50, 50, 349, 249)]
KORPUS_TEMNYJ = [(10, 10, 389, 289)]


def test_vykl_shag_kak_ranshe_i_bez_klyucha_v_pasporte():
    """Плохой шкаф, но рубильник выкл (и вариант «ключа в правиле нет вовсе») → шаг пропускает как до задачи: тот же паспорт, ключа ne_tovar в нём нет."""
    a_t, a_k, a_cut = gotovit('900000000001', 'шкаф', PLOHOJ_SHKAF, ne_tovar=copy.deepcopy(CFG))
    b_t, b_k, b_cut = gotovit('900000000001', 'шкаф', PLOHOJ_SHKAF, ne_tovar=None)
    a, b = S.run(a_t, a_k).proverit(), S.run(b_t, b_k).proverit()
    assert a.status == b.status == 'proshla', (a, b)
    assert 'ne_tovar' not in a.pasport['put'] and 'ne_tovar' not in b.pasport['put'], 'при выкл в паспорте нет нового ключа'
    assert a.pasport['vhod']['foto'] == [K.sha_fayla(a_cut)] and a.pasport['put']['popytka'] == b.pasport['put']['popytka']
    assert {k: v for k, v in a.pasport['put'].items()} == {k: v for k, v in b.pasport['put'].items()}, 'выкл и «нет ключа» — один и тот же результат'


def test_vkl_horoshij_kadr_prohodit_s_pometkoj_bez_podozreniya():
    t, kt, cut = gotovit('900000000002', 'шкаф', HOROSHIJ_SHKAF, ne_tovar=vkl())
    r = S.run(t, kt).proverit()
    assert r.status == 'proshla' and r.pasport['vhod']['foto'] == [K.sha_fayla(cut)], r
    assert r.pasport['put']['ne_tovar']['podozrenie'] is False and 'foto_vzyato' not in r.pasport['put']['ne_tovar']


def test_vkl_podozrenie_bez_foto_dop_ne_provereno_a_ne_brak():
    t, kt, _ = gotovit('900000000003', 'шкаф', PLOHOJ_SHKAF, ne_tovar=vkl())
    r = S.run(t, kt)
    assert r.status == 'ne_provereno' and r.status != 'ne_proshla', r
    assert 'главное фото — не товар' in r.prichina and 'нужен глаз директора' in r.prichina and 'бракует только человек' in r.prichina, r.prichina
    assert r.chisla['ne_tovar']['podozrenie'] is True and r.chisla['ne_tovar']['sloi'] == ['kod'] and r.chisla['ne_tovar']['priznaki']['fill'] < 0.75


def test_vkl_podozrenie_berem_sleduyushchee_foto():
    t, kt, cut = gotovit('900000000004', 'шкаф', PLOHOJ_SHKAF, dop=[HOROSHIJ_SHKAF], ne_tovar=vkl())
    alt = os.path.join(kt.dop['vyrezki'], '112923_900000000004.f1.rgba.png')
    r = S.run(t, kt).proverit()
    assert r.status == 'proshla', r
    assert r.pasport['vhod']['foto'] == [K.sha_fayla(alt)] and K.sha_fayla(alt) != K.sha_fayla(cut), 'вход следующего шага — второе фото, а не плохое главное'
    nt = r.pasport['put']['ne_tovar']
    assert nt['podozrenie'] is True and nt['foto_vzyato'] == 1 and nt['sloi'] == ['kod'], nt
    assert r.pasport['put']['popytka']['foto'] == 0, 'счётчик попыток повтора не тронут — это решение шага, не переделка'
    assert 'другое главное фото №1' in r.pasport['put']['prichina']


def test_vkl_sleduyushchee_tozhe_plohoe_berem_vtoroe_i_dyra_v_nomerah_obryvaet():
    t, kt, _ = gotovit('900000000005', 'шкаф', PLOHOJ_SHKAF, dop=[PLOHOJ_SHKAF, None, HOROSHIJ_SHKAF], ne_tovar=vkl())
    r = S.run(t, kt)
    assert r.status == 'ne_provereno' and 'нужен глаз директора' in r.prichina, 'у №2 нет метки — нумерация обрывается (Z4492), до №3 не идём; №1 плохое'
    t2, k2, _ = gotovit('900000000006', 'шкаф', PLOHOJ_SHKAF, dop=[PLOHOJ_SHKAF, HOROSHIJ_SHKAF], ne_tovar=vkl())
    r2 = S.run(t2, k2).proverit()
    assert r2.status == 'proshla' and r2.pasport['put']['ne_tovar']['foto_vzyato'] == 2, r2
    assert any('№1' in x and 'тоже подозрение' in x for x in r2.pasport['put']['ne_tovar']['otkloneno']), r2.pasport['put']['ne_tovar']


def test_vkl_sleduyushchee_foto_s_chuzhoj_metkoj_ne_berem():
    """Файл следующего фото менялся после записи метки (sha не совпал) — чужую вырезку не берём, даже если кадр хороший."""
    t, kt, _ = gotovit('900000000014', 'шкаф', PLOHOJ_SHKAF, dop=[HOROSHIJ_SHKAF], ne_tovar=vkl())
    kadr(os.path.join(kt.dop['vyrezki'], '112923_900000000014.f1.rgba.png'), [(40, 40, 359, 259)])
    r = S.run(t, kt)
    assert r.status == 'ne_provereno' and 'нужен глаз директора' in r.prichina, r
    assert any('метка не совпала' in x for x in r.chisla['ne_tovar']['otkloneno']), r.chisla


def test_vkl_vse_foto_plohie_ne_provereno():
    t, kt, _ = gotovit('900000000007', 'шкаф', PLOHOJ_SHKAF, dop=[PLOHOJ_SHKAF, PLOHOJ_SHKAF], ne_tovar=vkl())
    r = S.run(t, kt)
    assert r.status == 'ne_provereno' and 'другого годного фото нет' in r.prichina, r


def test_vkl_tip_bez_sloya_ne_trogaem():
    t, kt, cut = gotovit('900000000008', 'диван', PLOHOJ_SHKAF, ne_tovar=vkl())
    r = S.run(t, kt).proverit()
    assert r.status == 'proshla' and r.pasport['put']['ne_tovar']['podozrenie'] is False and r.pasport['vhod']['foto'] == [K.sha_fayla(cut)]


def test_vkl_svet_temnyj_korpus_na_ves_kadr_podozrenie():
    t, kt, _ = gotovit('900000000009', 'лампа', KORPUS_TEMNYJ, temno=True, ne_tovar=vkl())
    r = S.run(t, kt)
    assert r.status == 'ne_provereno' and 'не товар' in r.prichina, r


def test_vkl_popytka_prosit_foto_kotoroe_tozhe_ne_tovar_ne_provereno():
    """Переделка (рычаг povtor) сама просит фото №1; оно подозрительное → не берём молча."""
    t, kt, _ = gotovit('900000000010', 'шкаф', HOROSHIJ_SHKAF, dop=[PLOHOJ_SHKAF], ne_tovar=vkl())
    t.popytka = {'foto_glavnoe': 1, 'seed_formy_plus': 0, 'seed_tekstury_plus': 0, 'put': None}
    r = S.run(t, kt)
    assert r.status == 'ne_provereno' and 'фото №1 — тоже не товар' in r.prichina, r
    t2, k2, _ = gotovit('900000000011', 'шкаф', HOROSHIJ_SHKAF, dop=[HOROSHIJ_SHKAF], ne_tovar=vkl())
    t2.popytka = {'foto_glavnoe': 1, 'seed_formy_plus': 0, 'seed_tekstury_plus': 0, 'put': None}
    r2 = S.run(t2, k2).proverit()
    assert r2.status == 'proshla' and r2.pasport['put']['popytka']['foto'] == 1 and r2.pasport['put']['ne_tovar']['podozrenie'] is False, r2


def test_vkl_mv_popytka_foto_ne_podmenyaetsya():
    """Попытка «mv» требует именно ракурсы; подмены другим фото нет — при подозрении сразу ne_provereno."""
    t, kt, _ = gotovit('900000000012', 'шкаф', PLOHOJ_SHKAF, dop=[HOROSHIJ_SHKAF], ne_tovar=vkl())
    t.popytka = {'foto_glavnoe': 0, 'seed_formy_plus': 0, 'seed_tekstury_plus': 0, 'put': 'mv'}
    r = S.run(t, kt)
    assert r.status == 'ne_provereno' and 'нужен глаз директора' in r.prichina, r


def test_vkl_glaz_sloj_zagotovka_ne_meshaet():
    t, kt, cut = gotovit('900000000013', 'шкаф', HOROSHIJ_SHKAF, ne_tovar=vkl(glaz={'on': True}))
    r = S.run(t, kt).proverit()
    assert r.status == 'proshla' and r.pasport['put']['ne_tovar']['podozrenie'] is False and r.pasport['vhod']['foto'] == [K.sha_fayla(cut)]


# ---------------------------------------------------------------- Z4577, возврат приёмки (п.6): границы порогов признаков — на крошечных PNG (≤ 100 КБ)
def png(imya, razmer, risunok):
    """risunok — список (рамка, цвет RGBA); пустое место прозрачное. Возвращает путь."""
    im = Image.new('RGBA', razmer, (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for box, cvet in risunok:
        d.rectangle(box, fill=cvet)
    p = os.path.join(TMP, imya)
    im.save(p)
    assert os.path.getsize(p) <= 100 * 1024
    return p


def test_porog_chernogo_39_chernoe_40_net():
    """«Почти чёрное» — максимум каналов СТРОГО меньше 40: (39,39,39) — чёрное, (40,0,0) и (0,0,40) — нет (мутант «порог 40→80» и «< → <=» не проходят)."""
    assert S.priznaki_ne_tovar(png('ch39.png', (60, 40), [((0, 0, 59, 39), (39, 39, 39, 255))])) == {'fill': 1.0, 'black': 1.0}
    assert S.priznaki_ne_tovar(png('ch40k.png', (60, 40), [((0, 0, 59, 39), (40, 0, 0, 255))])) == {'fill': 1.0, 'black': 0.0}
    assert S.priznaki_ne_tovar(png('ch40s.png', (60, 40), [((0, 0, 59, 39), (0, 0, 40, 255))]))['black'] == 0.0
    assert S.priznaki_ne_tovar(png('ch40z.png', (60, 40), [((0, 0, 59, 39), (0, 40, 0, 255))]))['black'] == 0.0


def test_dolya_chernogo_tolko_vnutri_siluehta_chetvert():
    """Чёрная четверть силуэта (25×40 из 100×40) и светлые три четверти: black = 0.25; прозрачное чёрное (альфа 0) в силуэт не входит."""
    p = png('chet.png', (100, 40), [((0, 0, 24, 39), (0, 0, 0, 255)), ((25, 0, 99, 39), (200, 200, 200, 255))])
    assert S.priznaki_ne_tovar(p) == {'fill': 1.0, 'black': 0.25}
    assert S.priznaki_ne_tovar(png('chet0.png', (100, 40), [((0, 0, 99, 39), (200, 200, 200, 255)), ((0, 0, 24, 39), (0, 0, 0, 0))])) == {'fill': 1.0, 'black': 0.0}      # рамка сузилась до видимых 75 колонок, прозрачная «чернота» не считается


def test_porog_alfy_128_v_siluete_127_net():
    """Маска — альфа СТРОГО больше 127: силуэт с альфой 128 виден (заполнение 1.0), с альфой 127 — пустая маска → None (мутант «порог альфы 127→10» и «> → >=» не проходят)."""
    assert S.priznaki_ne_tovar(png('a128.png', (60, 40), [((0, 0, 59, 39), (210, 60, 60, 128))])) == {'fill': 1.0, 'black': 0.0}
    assert S.priznaki_ne_tovar(png('a127.png', (60, 40), [((0, 0, 59, 39), (210, 60, 60, 127))])) is None
    assert S.priznaki_ne_tovar(png('a10.png', (60, 40), [((0, 0, 59, 39), (210, 60, 60, 10))])) is None


def test_poluprozrachnoe_za_silujetom_ne_rastyagivaet_ramku():
    """Тень с альфой 127 справа от предмета (альфа 255) в рамку не входит: заполнение 1.0, а не доля от рамки вместе с тенью."""
    p = png('ten.png', (100, 40), [((0, 0, 29, 39), (210, 60, 60, 255)), ((60, 0, 99, 39), (0, 0, 0, 127))])
    assert S.priznaki_ne_tovar(p) == {'fill': 1.0, 'black': 0.0}


def test_zapolnenie_ramki_izvestnoj_figury_rovno_ozhidaemomu():
    """Г-образная фигура в квадрате 100×100: блок 50×100 + блок 50×50 = 7500 из рамки 10000 → 0.75; две равные плашки с пустым зазором 20×40+20×40 из рамки 60×40 → 0.667."""
    g = png('g.png', (100, 100), [((0, 0, 49, 99), (210, 60, 60, 255)), ((50, 0, 99, 49), (210, 60, 60, 255))])
    assert S.priznaki_ne_tovar(g) == {'fill': 0.75, 'black': 0.0}
    dve = png('dve.png', (60, 40), [((0, 0, 19, 39), (210, 60, 60, 255)), ((40, 0, 59, 39), (210, 60, 60, 128))])
    assert S.priznaki_ne_tovar(dve)['fill'] == round(1600 / 2400, 3) == 0.667


def test_razmer_px_iz_pravila_dohodit_do_priznakov(monkeypatch):
    """Подмена: ne_tovar отдаёт признакам именно `razmer_px` правила; нет ключа или 0 → 480 (мутант «размер жёстко 480» не проходит)."""
    videno = []
    monkeypatch.setattr(S, 'priznaki_ne_tovar', lambda path, size=480: videno.append(size) or {'fill': 1.0, 'black': 0.0})
    cut = png('rz.png', (60, 40), [((0, 0, 59, 39), (210, 60, 60, 255))])
    S.ne_tovar(cut, 'шкаф', {'on': True, 'razmer_px': 123, 'kod': []})
    S.ne_tovar(cut, 'шкаф', {'on': True, 'kod': []})
    S.ne_tovar(cut, 'шкаф', {'on': True, 'razmer_px': 0, 'kod': []})
    assert videno == [123, 480, 480]


def test_razmer_px_menyaet_miniatyuru_a_ne_tolko_peredaetsya():
    """Настоящий эффект: рамка из линий в 2 px на кадре 1000×1000 при размере 1000 читается (тонкое заполнение), при размере 48 линии на миниатюре бледнеют ниже порога альфы → None."""
    ris = [((0, 0, 999, 1), (210, 60, 60, 255)), ((0, 998, 999, 999), (210, 60, 60, 255)), ((0, 0, 1, 999), (210, 60, 60, 255)), ((998, 0, 999, 999), (210, 60, 60, 255))]
    p = png('ramka.png', (1000, 1000), ris)
    polnyj = S.priznaki_ne_tovar(p, 1000)
    assert polnyj is not None and polnyj['fill'] < 0.02
    assert S.priznaki_ne_tovar(p, 48) is None


if __name__ == '__main__':
    sys.exit(pytest.main([os.path.abspath(__file__), '-q', '-p', 'no:cacheprovider']))
