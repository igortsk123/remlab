"""Шаги `put` и `gen` (P0-4/P0-2, T-20261211-konveyer): выбор пути по воротам ракурсов ветки p6 и обвязка генерации — без сети, Salad и денег (подставной запуск драйвера).
  put: одно фото законно · несколько + вердикт глазом + готовый вход mv → mv · нет вердикта / нет входа mv / нет вырезки / метка не совпала / нет данных → ne_provereno ·
       обход только с причиной · хеш входа меняется с вырезкой и правилами.
  gen: команда шаблона владельца (pixal3d-tex, fit, вход и куб-заглушка), деньги из сводки, гашение группы ВСЕГДА (в т. ч. при падении драйвера; не погашена — видно),
       сбой/нет GLB → ne_provereno с причиной и деньгами, mv без драйвера → ne_provereno (по одному фото не подставляем), развёрнутый на 180° выход mv; сквозной прогон через run.py: повтор = 0.
    python3 tools/scout/konveyer/tests/test_shag_put_gen.py          (или pytest)"""
import atexit
import importlib
import types
import io
import json
import os
import shutil
import struct
import sys
import tempfile

import pytest
import zipfile

import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_shag_put_gen')

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import pasport as P  # noqa: E402
from tools.scout.konveyer import run as R  # noqa: E402
from tools.scout.konveyer import shag_gen as G  # noqa: E402
from tools.scout.konveyer import shag_put as S  # noqa: E402

TMP = tempfile.mkdtemp(prefix='sh-pg-')
atexit.register(shutil.rmtree, TMP, ignore_errors=True)
F75, VYR, MVV = (os.path.join(TMP, d) for d in ('foto75', 'vyrezki', 'mv-vhody'))
for d in (F75, VYR, MVV):
    os.makedirs(d)

A, B, F, G_, U = ('112923_200000000000000000' + str(i) for i in range(1, 6))     # A: 2 ракурса + вердикт + вход mv · B: один · F: 2 без вердикта · G_: 2 с вердиктом, входа mv нет · U: не в foto75
CARPET, NODIM, EMPTY = '112923_2000000000000000' + '91', '112923_2000000000000000' + '92', '112923_2000000000000000' + '93'   # ковёр (роль не 3D) · нет размеров · пустая маска
PACK = [f'112923_3000000000000000{i:02d}' for i in range(8)]                 # 8 товаров с одним фото — пачка
ZERO = '112923_200000000000000094'                                              # 0 пригодных кадров: единственный кадр пуст (v0 divan.ru отсеивает только это, TG 5604)
SK = {x: x.replace('_', ':', 1) for x in (A, B, F, G_, U, CARPET, NODIM, EMPTY, ZERO, *PACK)}
RAZ = {'sh': 80, 'g': 40, 'v': 70, 'istochnik': 'тест'}


def png(path, shape='rect', size=(400, 300), colour=(200, 50, 50, 255)):
    im = Image.new('RGBA', size, (0, 0, 0, 0))
    box = {'rect': (60, 60, 340, 240), 'tall': (150, 10, 250, 290), 'wide': (10, 110, 390, 190)}[shape]
    ImageDraw.Draw(im).rectangle(box, fill=colour)
    im.save(path)


idx, v1 = [], []
for key, files, vp in ((A, [('v0.png', 'rect'), ('v1.png', 'tall')], {'v1.png': 'whole'}), (B, [('v0.png', 'rect')], {}),
                       (F, [('v0.png', 'rect'), ('v1.png', 'tall')], {'v1.png': 'whole'}), (G_, [('v0.png', 'rect'), ('v1.png', 'tall')], {'v1.png': 'whole'}), (ZERO, [('v0.png', 'rect')], {}),
                       *[(p, [('v0.png', 'rect')], {}) for p in PACK]):
    os.makedirs(os.path.join(F75, key))
    for n, shp in files:
        png(os.path.join(F75, key, n), shp)
    idx.append({'id': SK[key], 'files': [{'file': n, 'size': [400, 300], 'fill_bbox': 0.8, 'rect_no_cutout': key == ZERO, 'empty': key == ZERO} for n, _ in files]})
    v1.append({'id': SK[key], 'v1plus_cutouts': [{'view': n, 'tier': t} for n, t in vp.items()]})
json.dump(idx, open(os.path.join(F75, 'index.json'), 'w'))
json.dump({'products': v1}, open(os.path.join(F75, 'v1plus-vyrezki.json'), 'w'))
RULES = os.path.join(TMP, 'rules.json')
VRASHCH = json.load(open(os.path.join(os.path.dirname(__file__), '..', '..', 'rules', 'views-gate.json'), encoding='utf-8'))['vrashchayushcheesya']   # боевое правило
json.dump({'foto75_dir': F75, 'min_usable': 2, 'same_angle_iou': 0.97, 'mcp_shops': ['112923'], 'paint_models': [], 'vrashchayushcheesya': VRASHCH,
           'verdicts': {A: {'seen': 'тест: годен'}, G_: {'seen': 'тест: годен'}}}, open(RULES, 'w'))


def make_inputs():
    rows = {}
    for i, key in enumerate((A, B, F, G_, U, CARPET, NODIM, EMPTY, ZERO, *PACK)):
        p = os.path.join(VYR, key + '.rgba.png')
        if key == EMPTY:
            Image.new('RGBA', (400, 300), (0, 0, 0, 0)).save(p)                  # маска без единого пикселя товара
        else:
            png(p, 'rect', colour=(10 * i + 5, 80, 120, 255))
        rows[SK[key]] = {'role': 'ковёр' if key == CARPET else 'диван', 'name': f'тест {i}', 'image_url': f'https://x/{i}.jpg', 'input_png_sha256': K.sha_fayla(p)}
    alt = os.path.join(VYR, B + '.f1.rgba.png')                                  # второе фото карточки B (запасное для переделки) со своей меткой
    png(alt, 'wide', colour=(30, 160, 60, 255))
    rows[SK[B]]['foto_dop'] = {'1': {'input_png_sha256': K.sha_fayla(alt)}}
    json.dump(rows, open(os.path.join(VYR, 'inputs.json'), 'w'), ensure_ascii=False)
    # вход mv для A: вырезка + приклеенный zip с двумя разными видами (как у build_mv)
    data = open(os.path.join(VYR, A + '.rgba.png'), 'rb').read()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('transforms.json', json.dumps({'frames': [{'file_path': 'view0.png'}, {'file_path': 'view1.png'}]}))
        z.writestr('view0.png', b'view-zero')
        z.writestr('view1.png', b'view-one')
    open(os.path.join(MVV, A + '.rgba.png'), 'wb').write(data + buf.getvalue())
    json.dump({SK[A]: {'role': 'диван', 'name': 'тест mv', 'input_png_sha256': K.sha_fayla(os.path.join(MVV, A + '.rgba.png'))}},   # у входа mv своя метка: файл ≠ одиночной вырезке
              open(os.path.join(MVV, 'inputs.json'), 'w'), ensure_ascii=False)


make_inputs()


def kont(**dop):
    base = {'vyrezki': VYR, 'mv_vhody': MVV, 'views_rules': RULES, 'razmery': {n: RAZ for x, n in SK.items() if x != NODIM}}
    return K.Kontekst(papka_progona=tempfile.mkdtemp(prefix='run-', dir=TMP), versiya_koda='t', dop={**base, **dop}, potolok=15.0)


def tovar(key, kt, popytka=None):
    t = K.Tovar(SK[key], K.papka_tovara(kt.papka_progona, SK[key]))
    t.popytka = popytka                                                              # как делает run.py: плоский словарь povtor.parametry_popytki
    return t


# ---------------------------------------------------------------- put
def test_put_odno_foto_zakonno():
    kt = kont()
    t = tovar(B, kt)
    r = S.run(t, kt).proverit()
    assert r.status == 'proshla' and os.path.isfile(r.vyhod['rgba']), r
    p = r.pasport
    assert p['put']['put'] == 'odno' and p['put']['rakursy']['est'] == 1 and p['put']['obhod'] is False, p
    assert p['vhod']['foto'] == [K.sha_fayla(r.vyhod['rgba'])] and p['vhod']['maska'] == p['vhod']['foto'][0]


def test_put_mv_s_verdiktom_i_gotovym_vhodom():
    kt = kont()
    r = S.run(tovar(A, kt), kt).proverit()
    assert r.status == 'proshla' and r.pasport['put']['put'] == 'mv', r
    assert len(r.pasport['vhod']['foto']) == 2 and r.chisla['foto_v_zadanii'] == 2 and r.pasport['put']['rakursy']['est'] == 2
    assert 'вердикт глазом есть' in r.pasport['put']['prichina']
    assert K.sha_fayla(r.vyhod['rgba']) == K.sha_fayla(os.path.join(MVV, A + '.rgba.png')), 'в rgba должен лежать вход mv, а не одиночная вырезка'


@pytest.mark.parametrize('rol,imya,odno', [('стул рабочий', 'Офисное кресло Шерман', True), ('кресло', 'Кресло поворотное Мило', True), ('кресло', 'Кресло Мило', False),
                                           ('пуф', 'Пуф поворотный Киби', False), ('диван', 'тест mv', False)])
def test_put_vrashchayushcheesya_kreslo_ne_uhodit_v_mv(rol, imya, odno):
    """Совет 318: 2+ годных фото и готовый вход mv есть, но кресло крутится — модель по одному фото с пометкой."""
    d = tempfile.mkdtemp(prefix='vy-', dir=TMP)
    shutil.copyfile(os.path.join(VYR, A + '.rgba.png'), os.path.join(d, A + '.rgba.png'))
    row = dict(json.load(open(os.path.join(VYR, 'inputs.json')))[SK[A]], role=rol, name=imya)
    json.dump({SK[A]: row}, open(os.path.join(d, 'inputs.json'), 'w'), ensure_ascii=False)
    kt = kont(vyrezki=d)
    r = S.run(tovar(A, kt), kt).proverit()
    p = r.pasport['put']
    assert r.status == 'proshla' and p['put'] == ('odno' if odno else 'mv') and p['vrashchayushcheesya'] is odno, r
    assert (p.get('ne_mv', '').startswith('вращающееся кресло')) is odno


def test_put_bez_verdikta_glazom_ne_provereno():
    kt = kont()
    r = S.run(tovar(F, kt), kt).proverit()
    assert r.status == 'ne_provereno' and 'глазом' in r.prichina and not r.vyhod, r


def test_put_mv_bez_gotovogo_vhoda_poza_ne_poschitana_modelj_po_odnomu_foto_s_pometkoj():
    """Совет 315 P1 (TG 5625: брак до модели): 2+ годных кадра, вердикт глазом есть, позы не посчитались → модель по ОДНОМУ фото с пометкой «не mv: причина»; в счёт mv не идёт."""
    kt = kont()
    r = S.run(tovar(G_, kt), kt).proverit()
    assert r.status == 'proshla' and r.vyhod.get('rgba'), r
    put = r.pasport['put']
    assert put['put'] == 'odno' and put['ne_mv'] and put['prichina'].startswith('не mv: ') and put['rakursov_raznyh'] == put['foto_vsego'], put
    kt2 = kont()
    kt2.dop['pozy'] = False                                                       # позы не считали вовсе (папка mv есть, входа нет)
    r2 = S.run(tovar(G_, kt2), kt2).proverit()
    assert r2.pasport['put']['put'] == 'odno' and 'готового входа mv нет' in r2.pasport['put']['ne_mv'], r2.pasport['put']


def test_put_net_vyrezki_net_metki_metka_ne_sovpala_net_dannyh():
    k0 = kont(vyrezki=os.path.join(TMP, 'pusto'))
    assert 'нет вырезки' in S.run(tovar(B, k0), k0).prichina
    kt2 = kont()
    p = os.path.join(VYR, B + '.rgba.png')
    orig = open(p, 'rb').read()
    try:
        png(p, 'wide')                                                           # файл подменили после записи метки
        r = S.run(tovar(B, kt2), kt2)
        assert r.status == 'ne_provereno' and 'метка' in r.prichina, r
    finally:
        open(p, 'wb').write(orig)
    r = S.run(tovar(U, kt2), kt2)
    assert r.status == 'ne_provereno' and 'ракурсы не проверены' in r.prichina, r
    k1 = kont(vyrezki='')
    assert S.run(tovar(B, k1), k1).status == 'ne_provereno'


def test_put_obhod_tolko_s_prichinoj():
    kt = kont(obhod={F: 'тест: второй кадр — открытые дверцы'})
    r = S.run(tovar(F, kt), kt).proverit()
    assert r.status == 'proshla' and r.pasport['put']['put'] == 'odno' and r.pasport['put']['obhod'] is True, r
    assert 'открытые дверцы' in r.pasport['put']['prichina']
    k2 = kont(obhod={F: ''})
    r2 = S.run(tovar(F, k2), k2)
    assert r2.status == 'ne_provereno', 'обход без причины — не обход'


def test_put_obhod_pri_neskolkih_tovarah_chuzhoj_klyuch_ne_valit():
    """Приёмка 97 P1-1: в dop.obhod несколько ключей (в т.ч. чужих) — put каждого товара берёт только свой; чужой ключ ворота не должны считать опечаткой."""
    obhod = {F: 'тест: открытые дверцы', ZERO: 'тест: v0 годен', 'ne-sushchestvuet': 'тест: чужой'}
    kt = kont(obhod=obhod)
    for chuzhoj in (B, A):                                                      # товар без обхода — как без обхода вообще
        r = S.run(tovar(chuzhoj, kt), kt).proverit()
        assert r.status == 'proshla' and r.pasport['put']['obhod'] is False, (chuzhoj, r)
    rf = S.run(tovar(F, kt), kt).proverit()
    assert rf.status == 'proshla' and rf.pasport['put']['obhod'] is True and 'открытые дверцы' in rf.pasport['put']['prichina'], rf
    ba = S.run(tovar(B, kont()), kont()).proverit()
    assert ba.status == 'proshla'


def test_put_obhod_pri_nule_prigodnyh():
    """Приёмка 97 P1-2: ноль пригодных кадров + обход этого товара → путь «одно фото», obhod=true, причина в паспорте; без обхода — отказ."""
    k0 = kont()
    r0 = S.run(tovar(ZERO, k0), k0)
    assert r0.status == 'ne_proshla' and 'нет пригодного фото' in r0.prichina, r0
    kt = kont(obhod={ZERO: 'тест: вердикт директора — v0 годен, правило ошиблось', F: 'тест: чужой'})
    r = S.run(tovar(ZERO, kt), kt).proverit()
    assert r.status == 'proshla' and r.pasport['put']['put'] == 'odno' and r.pasport['put']['obhod'] is True, r
    assert 'v0 годен' in r.pasport['put']['prichina'] and r.pasport['put']['rakursy']['est'] == 0, r.pasport['put']
    ke = kont(obhod={ZERO: ''})
    assert S.run(tovar(ZERO, ke), ke).status in ('ne_provereno', 'ne_proshla'), 'обход без причины не отпирает ворота'


def test_put_vneshnij_vhod_menyaetsya():
    kt = kont()
    a = S.vneshnij_vhod(tovar(B, kt), kt)
    assert a == S.vneshnij_vhod(tovar(B, kt), kt)
    kx = kont(obhod={B: 'x'})
    assert S.vneshnij_vhod(tovar(B, kx), kx) != a
    assert S.vneshnij_vhod(tovar(A, kt), kt)['mv'] != 'net' and a['mv'] == 'net'


# ---------------------------------------------------------------- gen
class Zapusk:
    """Подставной драйвер Salad: на запуск кладёт сводку группы и GLB (или нет), на `--stop-only` отвечает кодом гашения."""

    def __init__(self, glb=True, stopped_by=None, upast=False, stop_rc=0, tcost=0.041, job_error=None):
        self.calls, self.glb, self.stopped_by, self.upast, self.stop_rc, self.cost, self.job_error = [], glb, stopped_by, upast, stop_rc, tcost, job_error

    def __call__(self, cmd, log, env=None, cwd=None):
        self.calls.append(list(cmd))
        if '--stop-only' in cmd:
            return self.stop_rc
        if self.upast:
            raise OSError('сеть хоста пропала')
        out, i = cmd[cmd.index('--out') + 1], cmd.index('--skus') + 1
        skus = []
        while i < len(cmd) and not cmd[i].startswith('--'):
            skus.append(cmd[i])
            i += 1
        seed = cmd[cmd.index('--seed') + 1]
        os.makedirs(out, exist_ok=True)
        jobs = [{'job_id': s.replace(':', '_', 1) + f'-1024-{seed}-0', 'sku': s, 'status': 'failed' if self.job_error else 'done', 'error': self.job_error} for s in skus]
        json.dump({'group': 'trellis-g1', 'card': 'RTX 5090 (32 GB)', 'cost_usd_est': self.cost, 'jobs': jobs, 'stopped_by': self.stopped_by}, open(os.path.join(out, 'summary-1.json'), 'w'))
        if self.glb:
            for s in skus:
                k = s.replace(':', '_', 1)
                if '--model' in cmd and cmd[cmd.index('--model') + 1] == 'pixal3d-tex':
                    open(os.path.join(out, f'{k}-1024-{seed}-0-tex.glb'), 'wb').write(b'glb-odno')
                else:
                    v = np.array([[1, 2, 3], [-4, 5, 6], [7, -8, 9]], np.float32)
                    open(os.path.join(out, f'{k}-1024-{seed}-0.glb'), 'wb').write(G._glb_bytes(v, [0, 1, 2], normals=np.array([[0, 0, 1]] * 3, np.float32)))
        return 0


def put_i_gen(key, **dop):
    kt = kont(gen_stop_pauza_s=0, **dop)
    t = tovar(key, kt)
    rp = S.run(t, kt).proverit()
    assert rp.status == 'proshla', rp
    t.fayly = dict(rp.vyhod)
    return kt, t


@pytest.mark.parametrize('klyuch', ['gen_tier', 'k3_tier_formy', 'k3_tier_kraski'])
def test_tarif_vyshe_low_otkaz_s_prichinoj(klyuch):
    """Владелец 13.12 TG 5947: Salad только low — ключ конвейера с тарифом выше не проходит молча."""
    from tools.scout.konveyer import shag_gen as SG
    for tarif in ('medium', 'high'):
        with pytest.raises(ValueError, match='только low'):
            SG.tolko_low({klyuch: tarif}, klyuch)
    SG.tolko_low({klyuch: 'low'}, klyuch)
    with pytest.raises(ValueError, match='только low'):
        SG.komanda('odno', {'gen_tier': 'high'}, '/nigde', ['d:1'], '/nigde', 's', 1.0, 'b')


def test_storozh_tarifa_bez_klyuchej_smotrit_vse_tier(tmp_path):
    from tools.scout.konveyer import tarif
    with pytest.raises(tarif.TarifVyshe, match='только low'):
        tarif.tolko_low({'k3_tier_kraski': 'low', 'lyuboj_novyj_tier': 'medium'})
    tarif.tolko_low({'gen_tier': 'low', 'tier_wait_min': 30, 'gen_image': 'high'})
    p = tmp_path / 'r.json'
    p.write_text('{"tier_ladder": ["low", "batch", "medium"]}')
    assert tarif.razreshennye(str(p)) == ['low', 'medium'] and tarif.razreshennye(str(tmp_path / 'net.json')) == []


def test_gen_odno_komanda_dengi_gashenie():
    z = Zapusk()
    kt, t = put_i_gen(B, zapusk=z)
    r = G.run(t, kt).proverit()
    assert r.status == 'proshla' and os.path.isfile(r.vyhod['glb_syroy']) and open(r.vyhod['glb_syroy'], 'rb').read() == b'glb-odno', r
    assert abs(r.dollary - 0.041) < 1e-9 and r.pasport['gen']['gpu'].startswith('RTX 5090') and len(r.pasport['gen']['zapros_sha']) == 64 and r.pasport['gen']['pogashena'] is True
    start, stop = z.calls
    assert '--apply' in start and '--stop-only' in stop and '--apply' not in stop
    assert start[start.index('--model') + 1] == 'pixal3d-tex' and start[start.index('--tex-align') + 1] == 'fit' and 'PIXTEX_SHAPE_FROM=comfy' in start
    assert start[start.index('--suffix') + 1] == stop[stop.index('--suffix') + 1], 'гасим ту же группу'
    assert float(start[start.index('--cap') + 1]) == 15.0, 'предела на товар нет — остаток прогона'
    stage = start[start.index('--inputs') + 1]
    assert os.path.isfile(os.path.join(stage, B + '.rgba.png')) and os.path.isfile(os.path.join(stage, 'inputs.json'))
    assert os.path.isfile(os.path.join(stage, 'forma-c', f'{B}-1024-42-0.clean.glb')), 'куб-заглушка для --shape-dir'


class ZapuskZapas(Zapusk):
    """Сводка, где воркер посчитал форму запасным вниманием (`metrics.vnimanie`)."""

    def __call__(self, cmd, log, env=None, cwd=None):
        rc = super().__call__(cmd, log, env, cwd)
        if '--stop-only' not in cmd:
            f = os.path.join(cmd[cmd.index('--out') + 1], 'summary-1.json')
            with open(f, encoding='utf-8') as fh:
                s = json.load(fh)
            for j in s['jobs']:
                j['metrics'] = {'vnimanie': 'причина: D3K1024 «must be contiguous»'}
            with open(f, 'w', encoding='utf-8') as fh:
                json.dump(s, fh)
        return rc


def test_gen_zapasnoe_vnimanie_vidno_v_pasporte():
    """T-20261213-noch-k2: в паспорте строка «запасное sdpa, причина» — только у товара, посчитанного запасным путём."""
    kt, t = put_i_gen(B, zapusk=ZapuskZapas())
    assert G.run(t, kt).proverit().pasport['gen']['vnimanie'] == 'запасное sdpa, причина: D3K1024 «must be contiguous»'
    kt, t = put_i_gen(B, zapusk=Zapusk())
    assert 'vnimanie' not in G.run(t, kt).proverit().pasport['gen']


def test_gen_obhod_put_peredaetsya_drajveru_views_bypass():
    """Обход ворот принят шагом put (паспорт put.obhod) — драйвер проверяет ворота сам и без `--views-bypass АРТИКУЛ=причина` откажет «в задании одно фото» (р.1, 12.12)."""
    z = Zapusk()
    kt, t = put_i_gen(F, zapusk=z, obhod={F: 'тест: второй кадр — открытые дверцы'})
    rp = S.run(t, kt).proverit()
    assert rp.pasport['put']['obhod'] is True
    with open(os.path.join(t.papka, 'pasport.json'), 'w', encoding='utf-8') as f:       # run.py пишет паспорт после каждого шага; здесь — как он лежит к началу gen
        json.dump({'put': rp.pasport['put']}, f, ensure_ascii=False)
    r = G.run(t, kt).proverit()
    assert r.status == 'proshla', r
    start, stop = z.calls
    i = start.index('--views-bypass')
    assert start[i + 1].startswith(f'{F}=') and 'открытые дверцы' in start[i + 1] and '--views-bypass' not in stop
    assert G.vneshnij_vhod(t, kt)['obhod'] and 'открытые дверцы' in G.vneshnij_vhod(t, kt)['obhod']
    z2 = Zapusk()
    kt2, t2 = put_i_gen(B, zapusk=z2)
    G.run(t2, kt2).proverit()
    assert '--views-bypass' not in z2.calls[0], 'без обхода ключа нет'


def test_gen_gruppa_gasitsya_dazhe_pri_padenii_i_net_glb():
    z = Zapusk(upast=True)
    kt, t = put_i_gen(B, zapusk=z)
    r = G.run(t, kt).proverit()
    assert r.status == 'ne_provereno' and 'драйвер упал' in r.prichina and not r.vyhod, r
    assert any('--stop-only' in c for c in z.calls), 'после падения драйвера группа обязана гаситься'
    z2 = Zapusk(glb=False, stopped_by='no_machine', tcost=0.0)
    kt, t = put_i_gen(B, zapusk=z2)
    r = G.run(t, kt)
    assert r.status == 'ne_provereno' and 'no_machine' in r.prichina, r
    assert r.prichina.startswith("net_mashiny:") and r.chisla.get("prichina_kod") == "net_mashiny", r      # код причины — первым словом и в числах (c6, 12.12)
    z3 = Zapusk(glb=False, job_error='CUDA out of memory', tcost=0.03)
    kt, t = put_i_gen(B, zapusk=z3)
    r = G.run(t, kt)
    assert 'CUDA' in r.prichina and abs(r.dollary - 0.03) < 1e-9, 'потраченное записывается и при отказе'


def test_gen_ne_pogashena_vidno():
    z = Zapusk(stop_rc=1)
    kt, t = put_i_gen(B, zapusk=z)
    r = G.run(t, kt)
    assert r.status == 'proshla' and r.pasport['gen']['pogashena'] is False and 'predupr' in r.pasport['gen']
    assert sum('--stop-only' in c for c in z.calls) == G.STOP_TRIES


def test_gen_ne_pogashena_stroka_direktoru_i_flag():
    stroki = []
    kt, t = put_i_gen(B, zapusk=Zapusk(stop_rc=1))
    kt.dop['stroka_direktoru'] = stroki.append
    r = G.run(t, kt)
    assert r.chisla['ne_pogashena'] is True, r.chisla
    assert len(stroki) == 1 and 'гашение группы не подтверждено' in stroki[0] and 'gen' in stroki[0], stroki


def test_gen_predupr_pogasheniya_snimaetsya_novym_zapuskom():
    """13.12: паспортные поля шага СЛИВАЮТСЯ — предупреждение «гашение не подтверждено» от сорвавшегося запуска жило в паспорте после удачного. Теперь удачный запуск перекрывает его пустым."""
    z1 = Zapusk(stop_rc=1)
    kt1, t1 = put_i_gen(B, zapusk=z1)
    r1 = G.run(t1, kt1)
    assert r1.pasport['gen']['pogashena'] is False and r1.pasport['gen']['predupr']
    z2 = Zapusk()
    kt2, t2 = put_i_gen(B, zapusk=z2)
    r2 = G.run(t2, kt2)
    assert r2.pasport['gen']['pogashena'] is True and r2.pasport['gen']['predupr'] == ''
    slito = {**r1.pasport['gen'], **r2.pasport['gen']}                  # как pasport.slit_polya
    assert not slito['predupr'], 'старое предупреждение пережило удачный запуск'


def test_gen_mv_bez_drivera_ne_provereno_i_s_driverom_razvorot():
    z = Zapusk()
    kt, t = put_i_gen(A, zapusk=z, mv_skript=os.path.join(TMP, 'net-takogo-drivera.py'))
    r = G.run(t, kt)
    assert r.status == 'ne_provereno' and 'нет файла драйвера mv' in r.prichina and z.calls == [], 'нет драйвера mv — ни запуска, ни подмены одним фото'
    skript = os.path.join(TMP, 'build_mv_fake.py')
    open(skript, 'w').write('# подставной драйвер\n')
    kt, t = put_i_gen(A, zapusk=z, mv_skript=skript)
    r = G.run(t, kt).proverit()
    assert r.status == 'proshla' and r.chisla['put'] == 'mv' and r.chisla['fotografij'] == 2, r
    assert z.calls[0][2] == skript and z.calls[0][z.calls[0].index('--model') + 1] == 'pixal3d'
    stage = z.calls[0][z.calls[0].index('--inputs') + 1]
    row = json.load(open(os.path.join(stage, 'inputs.json'), encoding='utf-8'))[SK[A]]
    assert row['input_png_sha256'] == K.sha_fayla(os.path.join(stage, A + '.rgba.png')), 'метка во входе драйвера — у файла mv, а не у одиночной вырезки (пробу 11.12 отклонил драйвер)'
    raw =open(os.path.join(z.calls[0][z.calls[0].index('--out') + 1], f'{A}-1024-42-0.glb'), 'rb').read()
    pos_raw, pos_new = _positions(raw), _positions(open(r.vyhod['glb_syroy'], 'rb').read())
    assert np.allclose(pos_new[:, 0], -pos_raw[:, 0]) and np.allclose(pos_new[:, 2], -pos_raw[:, 2]) and np.allclose(pos_new[:, 1], pos_raw[:, 1])


def test_gen_mv_drajver_po_umolchaniyu_iz_repo_i_obraz_mv():
    """T-20261212-09: ≥ 2 пригодных ракурса → драйвер из РЕПОЗИТОРИЯ без ключа mv_skript, образ mv (с весами _mv), одно фото → trellis_trial и образ шаблона."""
    assert os.path.isfile(G.MV_DRIVER) and G.MV_DRIVER.startswith(ROOT) and G.MV_DRIVER.endswith(os.path.join('salad', 'trellis', 'mv_driver.py')), G.MV_DRIVER
    z = Zapusk()
    kt, t = put_i_gen(A, zapusk=z)
    r = G.run(t, kt).proverit()
    assert r.status == 'proshla' and r.chisla['put'] == 'mv', r
    start, stop = z.calls
    assert start[2] == G.MV_DRIVER and stop[2] == G.MV_DRIVER, 'драйвер mv — из репозитория, подмена не нужна'
    assert start[start.index('--image') + 1] == G.MV_IMAGE and stop[stop.index('--image') + 1] == G.MV_IMAGE
    assert start[start.index('--model') + 1] == 'pixal3d' and '--apply' in start and '--stop-only' in stop
    z1 = Zapusk()
    kt1, t1 = put_i_gen(B, zapusk=z1)
    G.run(t1, kt1).proverit()
    assert z1.calls[0][2] == G.TRELLIS and z1.calls[0][z1.calls[0].index('--image') + 1] == G.IMAGE, 'одно фото — прежний драйвер и образ'
    # образ mv: боевой dop дал digest — берём его; хеш входа шага меняется только у товаров пути mv
    dg = 'ghcr.io/igortsk123/mesh-pixal3d-trial@sha256:' + 'a' * 64
    z2 = Zapusk()
    kt2, t2 = put_i_gen(A, zapusk=z2, mv_image=dg)
    G.run(t2, kt2).proverit()
    assert z2.calls[0][z2.calls[0].index('--image') + 1] == dg
    for tv, put in ((t2, 'mv'), (t1, 'odno')):      # паспорт пишет run.py после шага put; здесь — как он
        os.makedirs(tv.papka, exist_ok=True)
        json.dump({'put': {'put': put}}, open(os.path.join(tv.papka, 'pasport.json'), 'w'))
    assert G.vneshnij_vhod(t2, kt2)['mv_image'] == dg and 'mv_image' not in G.vneshnij_vhod(t1, kont(mv_image=dg)), 'готовые «одно фото» от смены образа mv не пересчитываются'


def test_mv_obraz_po_umolchaniyu_digest_a_ne_teg_i_hesh_gotovogo_ne_menyaetsya():
    """Защита TG 2671 (T-20261213-noch-k1): у товара пути mv в dop НЕТ `mv_image` — драйвер всё равно получает боевой digest, не тег (13.12 20:47 драйвер отказал по тегу, дорога оборвалась);
    запрос gen (хеш входа шага) без `mv_image` в dop остаётся прежним — готовые mv-товары за деньги не пересчитываются."""
    import re
    assert re.fullmatch(r'ghcr\.io/igortsk123/mesh-pixal3d-trial@sha256:[0-9a-f]{64}', G.MV_IMAGE), G.MV_IMAGE
    assert ':pixal3d-mv' not in G.MV_IMAGE
    # (а) dop без mv_image: и запуск, и гашение — по digest из одного источника
    z = Zapusk()
    kt, t = put_i_gen(A, zapusk=z)
    assert 'mv_image' not in (kt.dop or {})
    G.run(t, kt).proverit()
    assert len(z.calls) == 2, z.calls
    for c in z.calls:
        img = c[c.index('--image') + 1]
        assert img == G.MV_IMAGE and '@sha256:' in img and not img.endswith(':pixal3d-mv'), img
    # (б) хеш входа gen готового mv-товара без mv_image в dop — как до защиты (ключа `mv_image` во входе нет)
    os.makedirs(t.papka, exist_ok=True)
    json.dump({'put': {'put': 'mv'}}, open(os.path.join(t.papka, 'pasport.json'), 'w'))
    res = G.vneshnij_vhod(t, kt)
    assert 'mv_image' not in res, res
    ranshe = {'variant': (kt.dop or {}).get('gen_tex_align', 'fit'), 'image': (kt.dop or {}).get('gen_image') or G.IMAGE, 'mv_skript': (kt.dop or {}).get('mv_skript') or '', 'obhod': G.obhod_iz_pasporta(t)}
    assert {k: v for k, v in res.items() if k != 'gotovyj'} == ranshe, 'вход шага gen без mv_image в dop изменился — готовые mv пересчитались бы за деньги'
    assert K.sha_dannyh({k: v for k, v in res.items() if k != 'gotovyj'}) == K.sha_dannyh(ranshe)


def test_mv_drajver_bez_zashityh_putej_i_bez_pip():
    """Драйвер и бэкенд mv в репо: нет путей к remlab-logs/рабочим копиям, на машине нет pip и докачки, список весов образа = список воркера."""
    trellis = os.path.join(ROOT, 'tools', 'scout', 'salad', 'trellis')
    drv = open(os.path.join(trellis, 'mv_driver.py'), encoding='utf-8').read()
    assert 'remlab-logs' not in drv and '/home/' not in drv and '/mnt/' not in drv, 'в драйвере зашитых путей быть не должно'
    wk = open(os.path.join(trellis, 'worker_trellis.py'), encoding='utf-8').read()
    cls = wk[wk.index('class Pixal3DMVBackend'):wk.index('# ——— `pixal3d-tex`: КРАСКА')]
    assert 'subprocess' not in cls and "'install'" not in cls, 'бэкенд mv не ставит пакеты на машине'
    assert 'MV_ALLOW_DOWNLOAD' in cls and 'mv_weights_missing' in cls, 'веса _mv проверяются в кэше образа; докачка только явным ключом'


def _positions(glb: bytes):
    n = struct.unpack_from('<I', glb, 12)[0]
    j = json.loads(glb[20:20 + n])
    acc = j['accessors'][j['meshes'][0]['primitives'][0]['attributes']['POSITION']]
    view = j['bufferViews'][acc['bufferView']]
    return np.frombuffer(glb, np.float32, acc['count'] * 3, 20 + n + 8 + view['byteOffset']).reshape(-1, 3)


def test_turn_mv_dvazhdy_ravno_ishodnomu_i_cube():
    d = tempfile.mkdtemp(dir=TMP)
    a, b, c = (os.path.join(d, x) for x in ('a.glb', 'b.glb', 'c.glb'))
    open(a, 'wb').write(G._glb_bytes([[1, 2, 3], [4, 5, 6], [7, 8, 9]], [0, 1, 2], normals=[[0, 0, 1]] * 3))
    G.turn_mv(a, b)
    G.turn_mv(b, c)
    assert open(a, 'rb').read() == open(c, 'rb').read() and open(a, 'rb').read() != open(b, 'rb').read()
    cube = G.cube_glb(os.path.join(d, 'cube.glb'))
    raw = open(cube, 'rb').read()
    assert raw[:4] == b'glTF' and struct.unpack_from('<I', raw, 8)[0] == len(raw) and _positions(raw).shape == (8, 3)


# ---------------------------------------------------------------- put: отказы ДО генерации и попытка переделки (совет 92, P1-Б)
def test_put_tip_ne_3d_i_net_razmerov_i_pustaya_maska_ne_proshla():
    kt = kont()
    r = S.run(tovar(CARPET, kt), kt).proverit()
    assert r.status == 'ne_primenyaetsya' and 'не 3D' in r.prichina and 'рисует код' in r.prichina and not r.vyhod, r      # ковёр — канон no_3d_roles: рисует код, не «не годен»
    kz = kont(roli={SK[U]: 'ковёр'}, vyrezki=os.path.join(TMP, 'pusto'))                 # роль из dop['roli']: вырезки у ковра нет, и она не нужна
    rz_ = S.run(tovar(U, kz), kz).proverit()
    assert rz_.status == 'ne_primenyaetsya' and 'не 3D' in rz_.prichina, rz_
    r = S.run(tovar(NODIM, kt), kt).proverit()
    assert r.status == 'ne_proshla' and 'нет размеров' in r.prichina, r
    r = S.run(tovar(EMPTY, kt), kt).proverit()
    assert r.status == 'ne_proshla' and 'вырезка пустая' in r.prichina, r             # слова словаря povtor.py: «вырезка пуст» → рычаг «следующее фото»
    kd = kont(razmery={SK[B]: {'sh': 50, 'g': 30, 'v': 0}})                         # как 112923:17736135220876328671 (прогон A 12.12): два габарита из трёх — форма откажет «нет размеров карточки»
    rd = S.run(tovar(B, kd), kd).proverit()
    assert rd.status == 'ne_proshla' and 'нет размеров в карточке' in rd.prichina and 'известно 2 из 3' in rd.prichina and not rd.vyhod, rd
    kk = kont(razmery={SK[B]: {'sh': 50, 'g': 30, 'v': 0}}, kartochki={SK[B]: {'razmery_sm': [50, 40, 30]}})   # форма достроит габариты из kartochki — put пропускает
    assert S.run(tovar(B, kk), kk).proverit().status == 'proshla'
    kt3 = kont(razmery={SK[B]: {'sh': 50, 'g': 30, 'v': 40}})
    assert S.run(tovar(B, kt3), kt3).proverit().chisla['razmerov_iz_3'] == 3
    k2 = kont(razmery=None)
    del k2.dop['razmery']
    r = S.run(tovar(B, k2), k2)
    assert r.status == 'ne_provereno' and 'размеры не переданы' in r.prichina, 'нет данных — это не «нет размеров»'


def test_put_razmer_raskhozhdenie_s_istochnikom_v_pasporte_kartochka_ostaetsya():
    """Z4494: карточка 50/30/— спорит со страницей магазина 60/30/40 → добрана только высота, Ш остаётся 50, расхождение — в числах паспорта."""
    kt = kont(razmery={SK[B]: {"sh": 50, "g": 30, "v": 0}}, razmery_stranicy={SK[B]: {"sh": 60, "g": 30, "v": 40, "istochnik": "чертёж"}})
    r = S.run(tovar(B, kt), kt).proverit()
    assert r.status == "proshla" and r.chisla["razmerov_iz_3"] == 3, r
    rs = r.chisla["razmery_rashozhdeniya"]
    assert set(rs) == {"sh"} and (rs["sh"]["karta"], rs["sh"]["istochnik"]) == (50.0, 60.0) and "оставлена карточка" in rs["sh"]["reshenie"], rs
    assert "razmery_rashozhdeniya" not in S.run(tovar(B, kont()), kont()).chisla


def _vhod_s_rolyu(role):
    """Копия вырезки B с другой ролью в inputs.json (подушка, картина) — вход без правки общих фикстур."""
    d = tempfile.mkdtemp(prefix='vy-', dir=TMP)
    shutil.copyfile(os.path.join(VYR, B + '.rgba.png'), os.path.join(d, B + '.rgba.png'))
    row = dict(json.load(open(os.path.join(VYR, 'inputs.json')))[SK[B]], role=role)
    json.dump({SK[B]: row}, open(os.path.join(d, 'inputs.json'), 'w'), ensure_ascii=False)
    return d


def test_put_tekstil_bez_vysoty_dve_mery_dostatochno_ostalnye_net():
    """Слово владельца TG 5048: подушка/шторы без высоты — норма (два габарита из трёх), высота — с модели; мебель с двумя — отказ как прежде."""
    dva = {'sh': 50, 'g': 30, 'v': 0}
    kt = kont(vyrezki=_vhod_s_rolyu('плед'), razmery={SK[B]: dva})                  # плед с 12.12 — только плоскостью (TG 5589): без кадра для неё в 3D не идёт
    r = S.run(tovar(B, kt), kt).proverit()
    assert r.status == 'ne_proshla' and 'плоскостью' in r.prichina and not r.vyhod, r
    for role in ('подушка', 'шторы'):
        kt = kont(vyrezki=_vhod_s_rolyu(role), razmery={SK[B]: dva})
        r = S.run(tovar(B, kt), kt).proverit()
        assert r.status == 'proshla' and r.chisla['razmerov_iz_3'] == 2 and 'tretij_s_modeli' in r.chisla, (role, r)
    kt = kont(vyrezki=_vhod_s_rolyu('диван'), razmery={SK[B]: dva})
    assert S.run(tovar(B, kt), kt).proverit().status == 'ne_proshla'
    kt = kont(vyrezki=_vhod_s_rolyu('подушка'), razmery={SK[B]: {'sh': 50, 'g': 0, 'v': 0}})            # декор идёт и без размеров — с пометкой (TG 5663)
    r = S.run(tovar(B, kt), kt).proverit()
    assert r.status == 'proshla' and 'не сверен' in r.chisla['pometka'], r
    for role in ('стенка', 'кровать', 'шкаф'):                                                          # напольное с двумя мерами не идёт
        kt = kont(vyrezki=_vhod_s_rolyu(role), razmery={SK[B]: dva})
        r = S.run(tovar(B, kt), kt).proverit()
        assert r.status == 'ne_proshla' and 'ждёт размера' in r.prichina, (role, r)


def test_put_kartina_i_kover_kodom_po_kanonu_no_3d_roles():
    """Канон `no_3d_roles` (asset-strategies.json), совет 293 P2: картина и ковёр — одно решение «плоскость рисует код» (ne_primenyaetsya), своего списка ролей в шаге нет."""
    kp = tempfile.mkdtemp(prefix='kv-', dir=TMP)                                                        # вырезки каталога для «кодом»
    shutil.copyfile(os.path.join(VYR, B + '.rgba.png'), os.path.join(kp, 'sha1.png'))
    karta = {'role': 'картина', 'name': 'Картина Тест 60x80', 'params': {}, 'sha': 'sha1', 'verdict': 'ok'}
    kt = kont(vyrezki=_vhod_s_rolyu('картина'), kod_karty={SK[B]: karta}, kod_vyrezki=kp)
    tv = tovar(B, kt)
    r = S.run(tv, kt).proverit()
    assert r.status == 'ne_primenyaetsya' and 'код' in r.prichina and 'wall_art' in r.prichina and r.vyhod.get('rgba'), r
    assert not hasattr(S, '_KODOM_ROLI') and not hasattr(S, '_KODOM_TEKST'), 'своих списков и строк нет'
    kz = kont(roli={SK[U]: 'картина'}, vyrezki=os.path.join(TMP, 'pusto'), kod_karty={SK[U]: karta}, kod_vyrezki=kp)      # роль из dop['roli'], вырезка конвейера не нужна
    assert S.run(tovar(U, kz), kz).proverit().status == 'ne_primenyaetsya'
    kc = kont()
    rc = S.run(tovar(CARPET, kc), kc).proverit()
    assert rc.status == 'ne_primenyaetsya' and 'не 3D' in rc.prichina and 'ковёр' in rc.prichina and 'рисует код' in rc.prichina, rc


def test_vorota_pustoj_mcp_ne_otkaz_a_foto_kartochki():
    """Слово владельца TG 5055: MCP не отдал ни одного кадра (папка пуста) — это не «ни один кадр не прошёл ворота»: путь odno по вырезке карточки."""
    f75 = tempfile.mkdtemp(prefix='f75-', dir=TMP)
    pusto, est = '112923_200000000000000501', '112923_200000000000000502'
    json.dump([{'id': '112923:200000000000000501', 'files': []},
               {'id': '112923:200000000000000502', 'files': [{'file': 'v0.png', 'size': [400, 300], 'fill_bbox': 0.8, 'empty': True}]}], open(os.path.join(f75, 'index.json'), 'w'))
    json.dump({'products': []}, open(os.path.join(f75, 'v1plus-vyrezki.json'), 'w'))
    rules = S.VG.rules(None)
    rules.update(foto75_dir=f75, mcp_shops=['112923'], verdicts={})
    row = {'role': 'лампа', 'image_url': 'https://x/lamp.jpg', 'input_png_sha256': 'abc'}
    pv = S.VG.product_views(pusto.replace('_', ':', 1), row, rules)
    assert pv['known'] and [u['view'] for u in pv['usable']] == ['card'] and 'MCP не отдал' in pv['note'], pv
    pv2 = S.VG.product_views(est.replace('_', ':', 1), row, rules)                                   # кадр есть, но пуст: это настоящее «не прошёл ворота»
    assert pv2['known'] and not pv2['usable'] and pv2['rejected'], pv2
    pv3 = S.VG.product_views(pusto.replace('_', ':', 1), {'role': 'лампа'}, rules)                   # у карточки нет и своего фото — путь не придумываем
    assert not pv3['usable'], pv3


def test_put_sleduyushchee_foto_po_popytke():
    kt = kont()
    r = S.run(tovar(B, kt, {'foto_glavnoe': 1, 'seed_formy_plus': 0, 'seed_tekstury_plus': 0, 'put': None}), kt).proverit()
    alt = os.path.join(VYR, B + '.f1.rgba.png')
    assert r.status == 'proshla' and K.sha_fayla(r.vyhod['rgba']) == K.sha_fayla(alt), 'вход шага — второе фото, а не первое'
    assert 'другое главное фото №1' in r.pasport['put']['prichina'] and r.pasport['put']['popytka']['foto'] == 1 and r.pasport['put']['obhod'] is False, 'один ракурс — ворота не отказывают, обход не нужен'
    k2 = kont()
    r2 = S.run(tovar(B, k2, {'foto_glavnoe': 2}), k2)
    assert r2.status == 'ne_proshla' and 'нет пригодного фото' in r2.prichina, r2
    k3 = kont()                                                                      # mv потребовали, а ракурс один
    assert S.run(tovar(B, k3, {'put': 'mv'}), k3).status == 'ne_proshla'
    k4 = kont()                                                                      # старые ключи и dop['popytka'] не читаются — договор один
    k4.dop['popytka'] = {SK[B]: {'foto': 1, 'foto_glavnoe': 1}}
    assert S.run(tovar(B, k4, {'foto': 1}), k4).pasport['put']['popytka']['foto'] == 0


def test_put_pole_paspota_dlya_povtora_i_popytka_v_hesh():
    kt = kont()
    r = S.run(tovar(A, kt), kt).proverit()
    p = r.pasport['put']
    assert p['rakursov_raznyh'] == 2 and p['foto_vsego'] == 2 and p['vrashchayushcheesya'] is False and r.pasport['vhod']['razmery'] == RAZ
    assert S.vneshnij_vhod(tovar(A, kt, {'seed_formy_plus': 1}), kt) == S.vneshnij_vhod(tovar(A, kt), kt), 'попытку в хеш кладёт run.py по shagi.json, не шаг'
    kr = kont(razmery={SK[A]: {**RAZ, 'sh': 81}})
    assert S.vneshnij_vhod(tovar(A, kt), kt) != S.vneshnij_vhod(tovar(A, kr), kr), 'смена размеров пересчитывает put (P3 приёмки 92)'


# ---------------------------------------------------------------- put: foto_vsego видит foto_dop (Z4492, №7 цель 1; ❓41 Z4484)
def vyrezki_s_dop(key, dop):
    """Своя папка вырезок: вырезка товара + inputs.json со строкой, где foto_dop = dop ({номер: метка или None}); вырезки f<N> кладём для каждого номера с меткой."""
    papka = tempfile.mkdtemp(prefix='vyr-dop-', dir=TMP)
    shutil.copyfile(os.path.join(VYR, key + '.rgba.png'), os.path.join(papka, key + '.rgba.png'))
    foto_dop = {}
    for n, est in dop.items():
        if est is None:
            continue
        f = os.path.join(papka, f'{key}.f{n}.rgba.png')
        png(f, 'wide', colour=(30, 160, 60 + 10 * int(n), 255))
        foto_dop[str(n)] = {'input_png_sha256': K.sha_fayla(f)} if est else {}
    row = {'role': 'диван', 'name': 'тест dop', 'image_url': 'https://x/dop.jpg', 'input_png_sha256': K.sha_fayla(os.path.join(papka, key + '.rgba.png'))}
    if foto_dop or dop == {}:
        row['foto_dop'] = foto_dop
    json.dump({SK[key]: row}, open(os.path.join(papka, 'inputs.json'), 'w'), ensure_ascii=False)
    return papka


def put_dop(key, dop):
    kt = kont(vyrezki=vyrezki_s_dop(key, dop))
    r = S.run(tovar(key, kt), kt).proverit()
    assert r.status == 'proshla', r
    return r.pasport['put']


def test_put_foto_vsego_schitaet_foto_dop_kartochki():
    """У товара одно годное фото по воротам (tvoydom/hoff), а в inputs.json ещё 3 других фото карточки → foto_vsego 4; ракурсы для mv от них не растут."""
    p = put_dop(B, {1: True, 2: True, 3: True})
    assert p['foto_vsego'] == 4 and p['rakursov_raznyh'] == 1 and p['put'] == 'odno' and p['rakursy']['est'] == 1, p
    assert put_dop(B, {1: True})['foto_vsego'] == 2


def test_put_foto_vsego_bez_foto_dop_kak_ranshe():
    assert put_dop(B, {})['foto_vsego'] == 1, 'пустой foto_dop'
    kt = kont()
    r = S.run(tovar(G_, kt), kt).proverit()
    assert r.pasport['put']['foto_vsego'] == 2 == r.pasport['put']['rakursov_raznyh'], 'два ракурса ворот, foto_dop нет — как раньше'
    r = S.run(tovar(A, kt), kt).proverit()
    assert r.pasport['put']['foto_vsego'] == 2 and r.pasport['put']['put'] == 'mv', 'путь mv и счёт ракурсов не тронуты'
    papka = vyrezki_s_dop(B, {})
    row = json.load(open(os.path.join(papka, 'inputs.json'), encoding='utf-8'))
    del row[SK[B]]['foto_dop']                                                      # поля foto_dop в строке нет вовсе
    json.dump(row, open(os.path.join(papka, 'inputs.json'), 'w'), ensure_ascii=False)
    k2 = kont(vyrezki=papka)
    assert S.run(tovar(B, k2), k2).proverit().pasport['put']['foto_vsego'] == 1


def test_put_foto_vsego_ne_obeshchaet_nedostizhimoe():
    """Считаем только подряд идущие №1, №2… с меткой: дыра в нумерации и запись без метки обрывают счёт (рычаг ходит по порядку и другие номера не возьмёт)."""
    assert put_dop(B, {1: True, 3: True})['foto_vsego'] == 2, 'нет №2 — №3 недостижим'
    assert put_dop(B, {1: True, 2: False, 3: True})['foto_vsego'] == 2, 'у №2 нет метки input_png_sha256'
    assert put_dop(B, {2: True, 3: True})['foto_vsego'] == 1, 'нет №1 — нечего брать'


def test_put_foto_vsego_ne_skladyvaet_foto_dop_s_rakursami_vorot():
    """Два годных кадра по воротам (G_) и 1 foto_dop: другое фото одно — foto_vsego 2, а не 3; 3 других → 4 (не 5)."""
    assert put_dop(G_, {1: True})['foto_vsego'] == 2
    p = put_dop(G_, {1: True, 2: True, 3: True})
    assert p['foto_vsego'] == 4 and p['rakursov_raznyh'] == 2, p


def test_put_foto_dop_vkluchaet_rychag_sleduyushchee_foto():
    """Сквозь повтор: отказ формы при одном годном ракурсе — с foto_dop из 3 рычаг «другое главное фото №1» включается, а без foto_dop — нет (зерно)."""
    from tools.scout.konveyer import kontrakt as KK
    from tools.scout.konveyer import povtor as PV
    otvety = {}
    for imya, dop in (('s_dop', {1: True, 2: True, 3: True}), ('bez_dop', {})):
        d = P.novyj(SK[B], 'test')
        d['put'] = put_dop(B, dop)
        d['shagi'] = [{'imya': 'forma', 'status': 'ne_proshla', 'prichina': 'дыра в боковине', 'chisla': {'n': 1}}]
        d['dollary_vsego'] = 0.12
        otvety[imya] = PV.reshit(d, KK.Kontekst(papka_progona='/nonexistent'))
    assert (otvety['s_dop'].reshenie, otvety['s_dop'].rychag) == ('popytka', 'drugoe_foto') and otvety['s_dop'].parametry['foto_glavnoe'] == 1, otvety['s_dop']
    assert otvety['bez_dop'].rychag == 'zerno_plus1', otvety['bez_dop']


# ---------------------------------------------------------------- gen: пачка
def put_vse(keys, popytki=None, **dop):
    kt = kont(gen_stop_pauza_s=0, **dop)
    ts = []
    for key in keys:
        t = tovar(key, kt, (popytki or {}).get(key))
        rp = S.run(t, kt).proverit()
        assert rp.status == 'proshla', (key, rp)
        t.fayly = dict(rp.vyhod)
        ts.append(t)
    return kt, ts


def test_gen_paket_na_clore_delitsya_na_mashiny():
    """TG 6180: к1/к2 на Clore — `clore_mashin` машин; без ключа — по-прежнему одна."""
    for mashin, razmery in ((2, [4, 4]), (1, [8])):
        z = Zapusk(tcost=0.16)
        kt, ts = put_vse(PACK, zapusk=z, ploshchadka='clore', clore_mashin=mashin)
        rez = G.run_paket(ts, kt)
        starty = [c for c in z.calls if '--stop-only' not in c]
        pachki = [c[c.index('--skus') + 1:c.index('--skus') + 1 + n] for c, n in zip(starty, razmery)]
        assert len(starty) == len(razmery) and sorted(sum(pachki, [])) == sorted(SK[p] for p in PACK)
        assert all(r.status == 'proshla' for r in rez.values()) and len(rez) == 8
        assert all(('--mashin' in c) == (mashin > 1) for c in starty)


def test_gen_paket_8_tovarov_odin_zapusk_8_zapisej():
    z = Zapusk(tcost=0.16)
    kt, ts = put_vse(PACK, zapusk=z)
    rez = G.run_paket(ts, kt)
    zapuski = [c for c in z.calls if '--stop-only' not in c]
    assert len(zapuski) == 1, f'пачка = один запуск драйвера, а было {len(zapuski)}'
    start = zapuski[0]
    i = start.index('--skus') + 1
    assert start[i:i + 8] == [SK[p] for p in PACK], 'все 8 товаров в одном --skus'
    assert sum('--stop-only' in c for c in z.calls) == 1, 'группа гасится один раз'
    assert len(rez) == 8 and all(r.status == 'proshla' and r.proverit() for r in rez.values())
    assert all(abs(r.dollary - 0.02) < 1e-9 for r in rez.values()), 'деньги пачки (0,16) поделены поровну между 8'
    assert all(r.pasport['gen']['paket'] == 8 and r.pasport['gen']['pogashena'] and len(r.pasport['gen']['zapros_sha']) == 64 for r in rez.values())
    assert len({r.pasport['gen']['zapros_sha'] for r in rez.values()}) == 8, 'у каждого товара свой zapros_sha'
    assert float(start[start.index('--cap') + 1]) == 15.0, 'предела на товар нет — пачке идёт остаток прогона (здесь 15)'
    for p in PACK:
        assert open(rez[SK[p]].vyhod['glb_syroy'], 'rb').read() == b'glb-odno'


def test_gen_paket_chast_otkaz_chast_ok_i_porcii_i_zerna():
    z = Zapusk()
    kt, ts = put_vse(PACK[:6], zapusk=z, paket={'min': 4, 'max': 4, 'grupp': 4})
    rez = G.run_paket(ts, kt)
    zapuski = [c for c in z.calls if '--stop-only' not in c]
    assert len(zapuski) == 2 and sorted(len(c[c.index('--skus') + 1:c.index('--seed')]) for c in zapuski) == [3, 3], 'шесть при максимуме 4 → 3 + 3, а не 4 + 2 (хвост < 4 не оставляем)'
    assert all(r.status == 'proshla' for r in rez.values())
    # у части товаров попытка с другим зерном → отдельная пачка с другим вариантом и своим хешем входа
    pop = {PACK[0]: {'seed_formy_plus': 1}, PACK[1]: {'seed_formy_plus': 1}, PACK[2]: {'seed_tekstury_plus': 1}}
    z2 = Zapusk()
    kt, ts = put_vse(PACK[:4], popytki=pop, zapusk=z2)
    rez = G.run_paket(ts, kt)
    st = [c for c in z2.calls if '--stop-only' not in c]
    assert len(st) == 3, 'группы: обычное зерно / зерно формы +1 / зерно текстуры +1'
    var = {tuple(c[c.index('--skus') + 1:c.index('--seed')]): (c[c.index('--tex-align') + 1], c[c.index('--seed') + 1]) for c in st}
    assert var[(SK[PACK[0]], SK[PACK[1]])] == ('fit+d1', '42') and var[(SK[PACK[2]],)] == ('fit', '43') and var[(SK[PACK[3]],)] == ('fit', '42')
    assert rez[SK[PACK[0]]].pasport['gen']['popytka']['seed'] == 1 and rez[SK[PACK[2]]].pasport['gen']['seed'] == 43
    assert G.vneshnij_vhod(ts[0], kt) == G.vneshnij_vhod(ts[3], kt), 'попытка в vneshnij_vhod не кладётся: хеш считает run.py по shagi.json'


def test_gen_paket_otkaz_po_vhodu_ne_stoit_deneg_i_potolok_po_umolchaniyu():
    z = Zapusk()
    kt, ts = put_vse(PACK[:2], zapusk=z)
    ts.append(K.Tovar(SK[U], K.papka_tovara(kt.papka_progona, SK[U])))                 # у третьего нет файла rgba
    rez = G.run_paket(ts, kt)
    assert rez[SK[U]].status == 'ne_provereno' and rez[SK[U]].dollary == 0
    assert len([c for c in z.calls if '--stop-only' not in c]) == 1 and rez[SK[PACK[0]]].status == 'proshla'
    kt.potracheno = kt.potolok - 0.1                                                  # остаток 0,1 → потолок пачки не больше остатка
    z3 = Zapusk()
    kt3, ts3 = put_vse(PACK[:2], zapusk=z3)
    kt3.potracheno = kt3.potolok - 0.1
    G.run_paket(ts3, kt3)
    assert float(z3.calls[0][z3.calls[0].index('--cap') + 1]) <= 0.1 + 1e-9


# ---------------------------------------------------------------- сквозной прогон через run.py
CFG = {'poryadok': ['put', 'gen'], 'obyazatelnye': ['put', 'gen'], 'ostanovka_posle_otkaza': True,
       'shagi': {'put': {'modul': 'tools.scout.konveyer.shag_put', 'vhod': [], 'mashina': False, 'versiya': '1'},
                 'gen': {'modul': 'tools.scout.konveyer.shag_gen', 'vhod': ['rgba'], 'mashina': True, 'ocenka_dollary': 0.12, 'versiya': '1'}}}


def test_skvoznoj_progon_povtor_stoit_nol_i_suho():
    z = Zapusk()
    kt = kont(zapusk=z, gen_stop_pauza_s=0)
    r1 = R.vypolnit_tovar(SK[B], kt, CFG, log=lambda *a: None)
    assert r1['shagi'] == {'put': 'proshla', 'gen': 'proshla'} and abs(r1['dollary'] - 0.041) < 1e-9, r1
    n = len(z.calls)
    r2 = R.vypolnit_tovar(SK[B], kt, CFG, log=lambda *a: None)
    assert r2['schitano'] == [] and len(z.calls) == n and r2['dollary'] == 0, 'повтор той же команды: 0 пересчётов, 0 долл.'
    pas = json.load(open(os.path.join(K.papka_tovara(kt.papka_progona, SK[B]), 'pasport.json'), encoding='utf-8'))
    assert pas['put']['put'] == 'odno' and pas['gen']['vetka'] == 'pixal3d-tex/comfy' and pas['vhod']['maska']
    z2 = Zapusk()
    ks = kont(zapusk=z2)
    ks.suho = True
    rs = R.vypolnit_tovar(SK[B], ks, CFG, log=lambda *a: None)
    assert rs['shagi'] == {'put': 'proshla', 'gen': 'ne_provereno'} and z2.calls == [], rs


def test_gen_komanda_create_wait_min_iz_dop():
    """Образ с весами (≈23,5 ГиБ) создаётся дольше 10 мин: dop.gen_create_wait_min → `--create-wait-min` драйверу пробы; без ключа команда прежняя, гашение ключа не получает."""
    s0, _ = G.komanda('odno', {}, '/st', [B], '/out', 'a', 0.3, 'fit')
    s1, p1 = G.komanda('odno', {'gen_create_wait_min': 40}, '/st', [B], '/out', 'a', 0.3, 'fit')
    assert '--create-wait-min' not in s0 and s1[s1.index('--create-wait-min') + 1] == '40' and '--create-wait-min' not in p1
    assert [x for x in s1 if x not in ('--create-wait-min', '40')] == s0


def test_gen_komanda_node_wait_min_iz_dop():
    """`--node-wait-min` драйверу: без ключа — срок площадки (30 мин, директор 14.12), `dop.gen_node_wait_min` его меняет; гашение ключа не получает."""
    s0, p0 = G.komanda('odno', {}, '/st', [B], '/out', 'a', 0.3, 'fit')
    s1, p1 = G.komanda('odno', {'gen_node_wait_min': 45}, '/st', [B], '/out', 'a', 0.3, 'fit')
    i = s0.index('--node-wait-min')
    assert s0[i + 1] == '30' and s1[i + 1] == '45' and '--node-wait-min' not in p0 + p1
    assert s1[:i + 1] + ['30'] + s1[i + 2:] == s0


def test_gen_otkaz_slota_nichego_ne_gasit():
    """Команду не пустили (код 75: слот или диск) — машину не заказывали: гашения нет и «не подтверждено» не пишем."""
    for dop in ({}, {'gen_reuse': 'trial-a'}):
        calls = []

        def z(cmd, log, env=None, cwd=None):
            calls.append(list(cmd))
            return 75
        kt, t = put_i_gen(B, zapusk=z, **dop)
        r = G.run(t, kt)
        assert len(calls) == 1 and '--stop-only' not in calls[0], calls
        assert 'гашение' not in r.prichina and r.pasport['gen']['pogashena'] is True, r


def main() -> int:
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
            n += 1
            print('ok', name)
    print(f'{n} passed')
    return 0


@pytest.mark.parametrize('konvejer', ['shag_gen', 'shag_gen_k2'])
def test_disk_polon_ne_brak_k1_k2(konvejer, disk_polon):
    """TG 2671: heavy-slot не запустил драйвер (диск) — «ждёт ресурса», не брак и не «гашение не подтверждено, причина неизвестна»."""
    modul = importlib.import_module(f'tools.scout.konveyer.{konvejer}')
    kt, t = put_i_gen(B, gen_python='/bin/true')
    r = R._vyzvat_paket(modul.run_paket, [types.SimpleNamespace(nomer=t.nomer, tovar=t)], kt)[t.nomer]
    assert r.status == 'ne_provereno' and r.prichina.startswith('ждёт ресурса: ') and 'диск' in r.prichina and not r.vyhod, r


if __name__ == '__main__':
    sys.exit(main())


def test_put_drugoe_foto_rezhet_sam_i_metka_idet_s_vyrezkoj(monkeypatch):
    """Переделка «другое фото»: готовой вырезки .f1 нет — put режет пригодный ракурс сам, форма и краска получают метку именно этой вырезки."""
    from tools.scout.konveyer import vhod_mcp as VM
    vzyato = []

    def rezka(nomer, role, staraya, foto75, dst, pravila_vorot=None, kadr='v0.png'):
        vzyato.append(kadr)
        png(dst, 'wide', colour=(200, 200, 10, 255))
        return {**staraya, 'role': role, 'input_png_sha256': K.sha_fayla(dst), 'kadr': kadr}, ''

    monkeypatch.setattr(VM, 'vhod_iz_mcp', rezka)
    kt = kont()
    t = tovar(A, kt, {'foto_glavnoe': 1, 'put': None})
    r = S.run(t, kt).proverit()
    assert r.status == 'proshla' and vzyato and vzyato[0] != 'v0.png', (r, vzyato)
    glavnaya = json.load(open(os.path.join(VYR, 'inputs.json')))[SK[A]]
    svoya = S.stroka_popytki(t, glavnaya, r.vyhod['rgba'])
    assert svoya['input_png_sha256'] == K.sha_fayla(r.vyhod['rgba']) != glavnaya['input_png_sha256'] and svoya['kadr'] == vzyato[0]
    assert S.stroka_popytki(t, glavnaya, os.path.join(VYR, A + '.rgba.png')) == glavnaya, 'главное фото — строка входа'
    assert S.stroka_popytki(t, glavnaya, os.path.join(VYR, B + '.rgba.png')) == glavnaya, 'чужой файл метку не получает — сверка откажет'
    r9 = S.run(tovar(A, kont(), {'foto_glavnoe': 9}), kont())
    assert r9.status == 'ne_proshla' and 'нет пригодного фото' in r9.prichina and len(vzyato) == 1, r9


def test_put_drugoe_foto_negodnyj_kadr_ne_berem(monkeypatch):
    from tools.scout.konveyer import vhod_mcp as VM
    monkeypatch.setattr(VM, 'vhod_iz_mcp', lambda *a, **kw: (None, 'кадр v1.png: брак: кадр касается рамки'))
    kt = kont()
    r = S.run(tovar(A, kt, {'foto_glavnoe': 1}), kt)
    assert r.status == 'ne_proshla' and 'касается рамки' in r.prichina, r


def test_gen_berjot_vyrezku_drugogo_foto_s_eyo_metkoj():
    """Второе место обрыва: даже готовую вырезку .f1 генерация не принимала — в задание уходила метка главного фото."""
    zapusk = Zapusk()
    kt = kont(gen_stop_pauza_s=0, zapusk=zapusk)
    t = tovar(B, kt, {'foto_glavnoe': 1})
    rp = S.run(t, kt).proverit()
    assert rp.status == 'proshla', rp
    t.fayly = dict(rp.vyhod)
    rg = G.run(t, kt)
    zapuski = [c for c in zapusk.calls if '--inputs' in c]
    assert zapuski, rg
    stage = zapuski[0][zapuski[0].index('--inputs') + 1]
    v_zadanii = json.load(open(os.path.join(stage, 'inputs.json')))[SK[B]]
    assert v_zadanii['input_png_sha256'] == K.sha_fayla(rp.vyhod['rgba']) == K.sha_fayla(os.path.join(stage, B + '.rgba.png'))


class ZapuskOtkaz(Zapusk):
    """Драйвер не взял в пачку товары `plohie` (пишет `otkazy-*.json`), остальные считает; `vse` — отклонил всех: сводки группы нет, код 2."""

    def __init__(self, plohie=1, **kw):
        super().__init__(**kw)
        self.plohie, self.otbrosheny = plohie, []

    def __call__(self, cmd, log, env=None, cwd=None):
        if '--stop-only' in cmd:
            return super().__call__(cmd, log, env, cwd)
        out, i = cmd[cmd.index('--out') + 1], cmd.index('--skus') + 1
        n = 0
        while i + n < len(cmd) and not cmd[i + n].startswith('--'):
            n += 1
        k = min(self.plohie, n)
        self.otbrosheny = cmd[i:i + k]
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, 'otkazy-pixal3d-tex-x.json'), 'w', encoding='utf-8') as f:
            json.dump({s: 'ворота «несколько фото»: в задании одно фото' for s in self.otbrosheny}, f, ensure_ascii=False)
        if k == n:
            self.calls.append(list(cmd))
            return 2
        return super().__call__(cmd[:i] + cmd[i + k:], log, env, cwd)


def test_gen_otkaz_odnogo_tovara_ne_ronyaet_pachku():
    """15.12: один товар с одним фото при двух ракурсах уронил пачку из 6 — машину не взяли."""
    z = ZapuskOtkaz(tcost=0.14)
    kt, ts = put_vse(PACK, zapusk=z)
    rez = G.run_paket(ts, kt)
    (bad,) = z.otbrosheny
    r = rez[bad]
    assert r.status == 'ne_provereno' and r.chisla['prichina_kod'] == 'otkaz_drajvera' and 'в задании одно фото' in r.prichina and r.dollary == 0, r
    ostalnye = [v for k, v in rez.items() if k != bad]
    assert len(ostalnye) == 7 and all(v.status == 'proshla' and v.proverit() for v in ostalnye)
    assert all(abs(v.dollary - 0.02) < 1e-9 for v in ostalnye), 'деньги пачки поделены только между теми, кого считали'


@pytest.mark.parametrize('dop', [{}, {'gen_reuse': 'trellis-g1'}])
def test_gen_otkloneny_vse_bez_lozhnogo_preduprezhdeniya_o_gruppe(dop):
    z = ZapuskOtkaz(plohie=99)
    kt, ts = put_vse(PACK[:2], zapusk=z, **dop)
    rez = G.run_paket(ts, kt)
    assert all(r.chisla['prichina_kod'] == 'otkaz_drajvera' and r.dollary == 0 and r.pasport['gen']['pogashena'] for r in rez.values()), rez
