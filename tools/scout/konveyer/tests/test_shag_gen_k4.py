"""Шаг `gen` конвейера 4 (`shag_gen_k4`, план konveyer4-wangp-01) — без сети, Salad и денег: подставной запуск драйвера.
  • команда: --model wangp, названная группа с --reuse, обход ворот «одно фото», гашение той же группы;
  • выход: glb_syroy — покрашенная модель, форма — в паспорте gen; форма без покраски → брак «не дошёл» с моделью; нет GLB → ne_provereno с причиной и деньгами; драйвер упал — гашение всё равно;
  • без образа, группы, вырезки — отказ без запуска; приёмка первой модели — только общие ворота run.py (своей паузы нет); две группы — две пачки; shagi-k4.json отличается от shagi.json только шагом gen.
    python3 tools/scout/konveyer/tests/test_shag_gen_k4.py          (или pytest)"""
import atexit
import json
import os
import re
import shutil
import sys
import tempfile
import types

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_shag_gen_k4')

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import shag_gen_k4 as G4  # noqa: E402
from tools.scout.konveyer import run as RUN  # noqa: E402
from tools.scout.konveyer import shag_gen as G  # noqa: E402

TMP = tempfile.mkdtemp(prefix='sh-k4-')
atexit.register(shutil.rmtree, TMP, ignore_errors=True)
VYR = os.path.join(TMP, 'vyrezki')
os.makedirs(VYR)
NOMERA = [f'112923:40000000000000000{i:02d}' for i in range(4)]
IMG = 'ghcr.io/x/mesh-wangp-trial@sha256:' + 'a' * 64

rows = {}
for n, nomer in enumerate(NOMERA):
    p = os.path.join(VYR, nomer.replace(':', '_') + '.rgba.png')
    im = Image.new('RGBA', (400, 300), (0, 0, 0, 0))
    ImageDraw.Draw(im).rectangle((60, 60, 340, 240), fill=(20 * n + 10, 80, 120, 255))
    im.save(p)
    rows[nomer] = {'role': 'диван', 'name': f'тест {n}', 'input_png_sha256': K.sha_fayla(p)}
with open(os.path.join(VYR, 'inputs.json'), 'w', encoding='utf-8') as f:
    json.dump(rows, f, ensure_ascii=False)


class Drajver:
    """Подставной trellis_trial: пишет GLB и сводку в --out; `net` — каких файлов не будет, `padaet` — исключение после первого товара."""

    def __init__(self, net=(), padaet=False):
        self.net, self.padaet, self.komandy = set(net), padaet, []

    def __call__(self, cmd, log, env, cwd):
        self.komandy.append(list(cmd))
        os.makedirs(os.path.dirname(log), exist_ok=True)
        if '--stop-only' in cmd:
            return 0
        out = cmd[cmd.index('--out') + 1]
        skus = cmd[cmd.index('--skus') + 1:cmd.index('--seed')]
        seed = cmd[cmd.index('--seed') + 1]
        for sku in skus:
            k = sku.replace(':', '_')
            for stadiya in ('forma', 'kraska'):
                if (sku, stadiya) not in self.net:
                    with open(os.path.join(out, f'{k}-{stadiya}-{seed}-0.glb'), 'wb') as f:
                        f.write(f'glTF {stadiya} {k}'.encode())
            if self.padaet:
                raise OSError('обрыв')
        with open(os.path.join(out, 'summary.json'), 'w', encoding='utf-8') as f:
            json.dump({'group': cmd[cmd.index('--reuse') + 1] if '--reuse' in cmd else 'clore', 'card': 'RTX 5090 (32 GB)', 'cost_usd_est': 0.1 * len(skus), 'stopped_by': 'done', 'jobs': []}, f)
        return 0


def kontekst(drajver=None, **dop):
    base = {'vyrezki': VYR, 'gen_image': IMG, 'gen_gruppy': ['trial-a'], 'gen_stop_pauza_s': 0, 'zapusk': drajver or Drajver()}
    return K.Kontekst(papka_progona=tempfile.mkdtemp(prefix='run-', dir=TMP), versiya_koda='t', dop={**base, **dop}, potolok=15.0)


def tovary(kt, nomera):
    out = []
    for n in nomera:
        t = K.Tovar(n, K.papka_tovara(kt.papka_progona, n))
        os.makedirs(t.papka, exist_ok=True)
        dst = t.novyj_put('rgba')
        shutil.copyfile(os.path.join(VYR, n.replace(':', '_') + '.rgba.png'), dst)
        t.fayly['rgba'] = dst
        out.append(t)
    return out


def test_komanda_i_vyhod():
    d = Drajver()
    kt = kontekst(d)
    res = G4.run_paket(tovary(kt, NOMERA[:2]), kt)
    start, stop = d.komandy
    assert start[start.index('--model') + 1] == 'wangp' and start[start.index('--image') + 1] == IMG
    assert start[start.index('--reuse') + 1] == 'trial-a' and '--reuse-image' not in start and '--apply' in start
    assert start[start.index('--cap') + 1] == '15.00'
    assert sum(1 for x in start if x == '--views-bypass') == 2 and 'одно фото' in start[start.index('--views-bypass') + 1]
    assert '--stop-only' in stop and stop[stop.index('--reuse') + 1] == 'trial-a' and stop[stop.index('--suffix') + 1] == start[start.index('--suffix') + 1]
    for n in NOMERA[:2]:
        r = res[n]
        assert r.status == 'proshla', r.prichina
        with open(r.vyhod['glb_syroy'], 'rb') as f:
            assert f.read().startswith(b'glTF kraska')                          # на выходе — покрашенная, не форма
        assert r.pasport['gen']['forma_glb'].endswith('-forma-42-0.glb') and r.pasport['gen']['kamera'] == 'hunyuan' and r.pasport['gen']['pogashena']
        assert abs(r.dollary - 0.1) < 1e-9


def test_net_pokraski_i_net_formy():
    d = Drajver(net={(NOMERA[0], 'kraska'), (NOMERA[1], 'kraska'), (NOMERA[1], 'forma')})
    kt = kontekst(d)
    res = G4.run_paket(tovary(kt, NOMERA[:3]), kt)
    r = res[NOMERA[0]]                                                          # форма есть, покраски нет — брак «не дошёл» с моделью без краски (З19)
    assert r.status == 'ne_proshla' and r.prichina.startswith('не дошёл: покраска — ') and r.prichina.endswith('модель без краски') and r.dollary > 0, r.prichina
    with open(r.vyhod['glb_syroy'], 'rb') as f:
        assert f.read().startswith(b'glTF forma')
    assert res[NOMERA[1]].status == 'ne_provereno' and not res[NOMERA[1]].vyhod and 'forma_glb' not in res[NOMERA[1]].pasport['gen']
    assert res[NOMERA[2]].status == 'proshla'


class GolayaForma(Drajver):
    """Форма — настоящий GLB без картинок и цвета вершин, покраски не будет ни у кого."""

    def __call__(self, cmd, log, env, cwd):
        rc = super().__call__(cmd, log, env, cwd)
        if '--stop-only' not in cmd:
            import trimesh
            out = cmd[cmd.index('--out') + 1]
            for imya in os.listdir(out):
                if '-forma-' in imya:
                    trimesh.Scene(trimesh.creation.box((0.8, 0.6, 0.4))).export(os.path.join(out, imya))
        return rc


def test_progon_i_stranica_u_tovara_bez_kraski_est_model_i_pometka(monkeypatch):
    from tools.scout.konveyer import run as RUN
    from tools.scout.konveyer import stranica_konvejerov as SK
    d = GolayaForma(net={(NOMERA[0], 'kraska')})
    kt = kontekst(d)

    def put(tovar, kontekst_):
        dst = tovar.novyj_put('rgba')
        os.makedirs(tovar.papka, exist_ok=True)
        shutil.copyfile(os.path.join(VYR, tovar.nomer.replace(':', '_') + '.rgba.png'), dst)
        return K.Rezultat(status='proshla', vyhod={'rgba': dst}, pasport={'put': {'put': 'odno'}})

    def upak(tovar, kontekst_):
        dst = tovar.novyj_put('glb')
        shutil.copyfile(tovar.fayl('glb_cvet'), dst)
        return K.Rezultat(status='proshla', vyhod={'glb': dst})

    with open(os.path.join(os.path.dirname(os.path.abspath(G4.__file__)), 'shagi-k4.json'), encoding='utf-8') as f:
        k4 = json.load(f)
    cfg = {'konvejer': 'k4', 'poryadok': ['put', 'gen', 'upak'], 'obyazatelnye': ['put', 'gen', 'upak'],
           'ostanovka_posle_otkaza': k4['ostanovka_posle_otkaza'], 'posle_otkaza': k4['posle_otkaza'], 'zamena_vhoda': k4['zamena_vhoda'],
           'shagi': {'put': {'modul': 'x', 'vyhod': ['rgba']}, 'gen': k4['shagi']['gen'], 'upak': {'modul': 'x', 'vhod': ['glb_cvet'], 'vyhod': ['glb']}}}
    svodka = RUN.vypolnit([NOMERA[0]], kt, cfg, {'put': (put, '1'), 'gen': (G4.run, '1'), 'upak': (upak, '1')}, lambda *a: None)
    with open(os.path.join(K.papka_tovara(kt.papka_progona, NOMERA[0]), 'pasport.json'), encoding='utf-8') as f:
        shagi = {z['imya']: z for z in json.load(f)['shagi']}
    assert shagi['gen']['status'] == 'ne_proshla' and shagi['upak']['status'] == 'proshla', (shagi, svodka['itogi'])
    zapuski = lambda: sum('--stop-only' not in c for c in d.komandy)
    assert zapuski() == 1, d.komandy                                           # 1 запуск задания на товар: форма оплачена, покраски нет — повтора нет
    with open(os.path.join(K.papka_tovara(kt.papka_progona, NOMERA[0]), 'pasport.json'), encoding='utf-8') as f:
        pas = json.load(f)
    assert pas['itog']['status'] == 'ne_gotovo' and 'не дошёл: покраска' in pas['itog']['prichina'], pas['itog']
    assert not [p for p in pas['popytki'] if 'parametry' in p], pas['popytki']                  # переделки не заводилось
    RUN.vypolnit([NOMERA[0]], kt, cfg, {'put': (put, '1'), 'gen': (G4.run, '1'), 'upak': (upak, '1')}, lambda *a: None)
    assert zapuski() == 1, d.komandy                                           # и повтор команды по той же папке не платит второй раз
    out = os.path.join(TMP, 'stranica')
    SK.sobrat({'sayt': {}, 'konvejery': [{'klyuch': 'k4', 'nazvanie': 'Конвейер 4', 'progony': [kt.papka_progona]}]}, out, szhimat=False)
    with open(os.path.join(out, 'index.html'), encoding='utf-8') as f:
        html = f.read()
    assert 'Не дошёл: покраска — ' in html and 'прежней попытки' not in html and 'Без модели' not in html       # голая форма показана с пометкой, не кубом
    assert 'одно фото — не дошёл ни один из 1' in html


def test_prichina_ne_doshel_prostymi_slovami():
    from tools.scout.konveyer import stranica_konvejerov as SK
    pr = 'не дошёл: покраска — drajver_bez_svodki: форма не получена — драйвер не оставил сводки (код выхода 2); лог /home/x/y/salad.log; модель без краски'
    assert SK.ne_doshel_slovami(pr) == 'Не дошёл: покраска — запуск сорвался.'
    assert SK.ne_doshel_slovami('не дошёл: швы /home/a/b/c.log; модель без краски') == 'Не дошёл: швы …/c.log.'


def test_ne_pogashena_stroka_direktoru_i_flag():
    class NeGasitsya(Drajver):
        def __call__(self, cmd, log, env=None, cwd=None):
            rc = super().__call__(cmd, log, env, cwd)
            return 1 if '--stop-only' in cmd else rc
    stroki = []
    kt = kontekst(NeGasitsya(), stroka_direktoru=stroki.append)
    res = G4.run_paket(tovary(kt, NOMERA[:1]), kt)
    assert res[NOMERA[0]].chisla['ne_pogashena'] is True, res[NOMERA[0]].chisla
    assert len(stroki) == 1 and 'гашение группы не подтверждено' in stroki[0] and 'к4' in stroki[0], stroki


def test_drajver_upal_gashenie_est():
    d = Drajver(padaet=True)
    kt = kontekst(d)
    res = G4.run_paket(tovary(kt, NOMERA[:2]), kt)
    assert '--stop-only' in d.komandy[-1]
    assert res[NOMERA[0]].status == 'proshla'                                    # что успело скачаться — не теряется
    assert res[NOMERA[1]].status == 'ne_provereno' and res[NOMERA[1]].prichina.startswith('drajver_upal')


def test_otkazy_bez_zapuska():
    for dop, chto in (({'gen_gruppy': []}, 'группа'), ({'vyrezki': TMP}, 'inputs.json')):
        d = Drajver()
        kt = kontekst(d, **dop)
        r = G4.run_paket(tovary(kt, NOMERA[:1]), kt)[NOMERA[0]]
        assert r.status == 'ne_provereno' and chto in r.prichina and not d.komandy and not r.dollary, (dop, r.prichina)


def test_dve_gruppy_dve_pachki():
    d = Drajver()
    kt = kontekst(d, gen_gruppy=['trial-a', 'trial-b'])
    res = G4.run_paket(tovary(kt, NOMERA), kt)
    starty = [c for c in d.komandy if '--apply' in c]
    assert sorted(c[c.index('--reuse') + 1] for c in starty) == ['trial-a', 'trial-b']
    assert all(res[n].status == 'proshla' for n in NOMERA)


def test_storozh_hoda_stoit_na_logu_drajvera_k4():
    """Совет 318 P2: без подмены запуска (боевой путь) лог драйвера k4 стережёт storozh_loga («молчит > 10 мин» — ❗, как у к1); гашение группы под сторожем не нужно, но тоже идёт."""
    import subprocess

    from tools.scout.konveyer import storozh_loga as SL
    storozha, zapuski = [], []

    class Storozh:
        def __init__(self, log, *a, **kw):
            self.log = log

        def __enter__(self):
            storozha.append(self.log)
            return self

        def __exit__(self, *a):
            return False

    class Rc:
        returncode = 0

    old_sl, old_run = SL.StorozhLoga, subprocess.run
    SL.StorozhLoga = Storozh
    subprocess.run = lambda cmd, **kw: (zapuski.append(list(cmd)), Rc())[1]
    try:
        kt = kontekst(None, zapusk=None)                                         # dop['zapusk'] пуст → боевой запуск по умолчанию
        res = G4.run_paket(tovary(kt, NOMERA[:1]), kt)
    finally:
        SL.StorozhLoga, subprocess.run = old_sl, old_run
    assert storozha and all(os.path.basename(x).startswith('salad-') and x.endswith('.log') for x in storozha), storozha        # сторож — на salad-<суффикс>.log пачки
    assert any('--model' in c and 'wangp' in c for c in zapuski) and any('--stop-only' in c for c in zapuski)                     # драйвер wangp и гашение прошли
    assert res[NOMERA[0]].status == 'ne_provereno'                                                                                 # подставной драйвер файлов не дал — не «готово»


def test_k4_pervaya_model_cherez_obshchie_vorota():
    """З20: настоящий шаг gen к4 под `run.vypolnit` с воротами: до ответа машина делает ОДИН товар и гасится; «брак» — остальные не запускаются;
    «годна» — идут остальные (первый из кэша). Своей паузы драйверу не даём, даже если старый dop несёт `gen_pokaz_fajl`."""
    from tools.scout.konveyer import run as RUN
    from tools.scout.konveyer import vorota as VR

    def zap(t, klyuch):
        put = t.novyj_put(klyuch)
        os.makedirs(os.path.dirname(put), exist_ok=True)
        with open(put, 'wb') as f:
            f.write(f'{klyuch} {t.nomer}'.encode())
        return K.Rezultat('proshla', vyhod={klyuch: put})

    def put(t, k):
        os.makedirs(t.papka, exist_ok=True)
        dst = t.novyj_put('rgba')
        shutil.copyfile(os.path.join(VYR, t.nomer.replace(':', '_') + '.rgba.png'), dst)
        return K.Rezultat('proshla', vyhod={'rgba': dst})

    def lst(t, k):
        return zap(t, 'list')

    imena, nomera = ['put', 'gen', 'list'], NOMERA[:3]
    with open(os.path.join(os.path.dirname(os.path.abspath(G4.__file__)), 'shagi-k4.json'), encoding='utf-8') as f:
        shag_gen = json.load(f)['shagi']['gen']                                  # боевое описание шага: модуль k4, машина
    cfg = {'konvejer': 'k4', 'poryadok': imena, 'obyazatelnye': imena, 'ostanovka_posle_otkaza': True,
           'shagi': {'put': {'modul': 'x.put', 'vhod': [], 'popytka': [], 'mashina': False, 'versiya': '1'}, 'gen': shag_gen,
                     'list': {'modul': 'x.list', 'vhod': ['glb_syroy'], 'popytka': [], 'mashina': False, 'versiya': '1'}}}
    podmena = {'put': (put, '1'), 'list': (lst, '1')}
    d = Drajver()
    kt = kontekst(d, gen_pokaz_fajl=os.path.join(TMP, 'staraya-pauza'), vorota=True, zamok_tovarov=False)
    otvety = ['брак: проба\n', 'годна\n']
    starty = lambda: [c for c in d.komandy if '--apply' in c]
    tovary_starta = lambda c: c[c.index('--skus') + 1:c.index('--seed')]

    def spat(_s):
        assert [tovary_starta(c) for c in starty()] == [nomera[:1]], 'до ответа машина делает только первый товар'
        assert '--stop-only' in d.komandy[-1], 'пока смотрят — группа погашена'
        with open(os.path.join(kt.papka_progona, VR.OTVET), 'w', encoding='utf-8') as f:
            f.write(otvety.pop(0))

    projti = VR.projti
    VR.projti = lambda *a, **kw: projti(*a, spat=spat, **kw)
    try:
        try:
            RUN.vypolnit(nomera, kt, cfg, podmena, log=lambda *a: None)
        except VR.VorotaStop as e:
            assert 'проба' in str(e)
        else:
            raise AssertionError('после «брак» прогон обязан остановиться')
        assert len(starty()) == 1
        sv = RUN.vypolnit(nomera, kt, cfg, podmena, log=lambda *a: None)
    finally:
        VR.projti = projti
    assert not otvety and [tovary_starta(c) for c in starty()] == [nomera[:1], nomera[1:]]
    assert not any(x.startswith('--hold') for c in d.komandy for x in c)
    assert sv['po_shagam']['gen'] == {'proshla': 3}


def test_malyj_obraz_clore_ne_menyaet_klyuch():
    """Образ запуска — из файла площадки (TG 2463): на Clore малый, на Salad прежний; ключ gen тот же."""
    G = G4.G
    with open(G.PLOSHCHADKA_FAYL['clore'], encoding='utf-8') as f:
        maly = json.load(f)['obrazy']['wangp']
    assert re.fullmatch(r'ghcr\.io/igortsk123/mesh-pixal3d-trial@sha256:[0-9a-f]{64}', maly) and maly != G4.IMAGE      # малая основа Clore — по digest
    tovar = tovary(kontekst(), NOMERA[:1])[0]
    obraz = lambda d: [c[c.index('--image') + 1] for c in G4.komanda(d, TMP, ['1'], TMP, 's', 1.0, 42, 'g')]
    assert obraz({'ploshchadka': 'clore'}) == [maly, maly]                                                   # запуск и гашение
    assert obraz({}) == obraz({'ploshchadka': 'salad'}) == [G4.IMAGE] * 2                                     # −контроль: Salad не трогаем
    assert obraz({'ploshchadka': 'clore', 'gen_image': IMG}) == [IMG] * 2                                    # явный образ главнее
    klyuch = lambda d: G4.vneshnij_vhod(tovar, K.Kontekst(papka_progona=TMP, versiya_koda='t', dop=d, potolok=1.0))
    assert klyuch({'ploshchadka': 'clore'}) == klyuch({})                                                    # готовые не пересчитываются
    assert klyuch({'gen_image': maly}) != klyuch({})                                                         # почему не через gen_image
    d = Drajver()
    kt = kontekst(d, gen_image=None, ploshchadka='clore')
    r = G4.run_paket(tovary(kt, NOMERA[:1]), kt)[NOMERA[0]]
    assert r.status == 'proshla', r.prichina
    assert d.komandy[0][d.komandy[0].index('--image') + 1] == maly
    assert r.pasport['gen']['obraz_zapuska'] == maly and r.pasport['gen']['vesa'] == G4.IMAGE


def test_u_kazhdoj_ploshchadki_svoj_env_i_ozhidanie(tmp_path):
    """Свой файл на площадку: добавки env и ожидание машины Salad не протекают на Clore и наоборот."""
    G = G4.G
    fayly = {}
    for p, d in (('salad', {'env': {'A_SALAD': '1'}, 'obrazy': {}, 'zhdat_mashinu_min': 7}), ('clore', {'env': {'B_CLORE': '2'}, 'obrazy': {}})):
        fayly[p] = str(tmp_path / f'{p}.json')
        with open(fayly[p], 'w', encoding='utf-8') as f:
            json.dump(d, f)
    bylo, G.PLOSHCHADKA_FAYL = G.PLOSHCHADKA_FAYL, fayly
    try:
        k1 = lambda dop: ' '.join(G.komanda('odno', dop, str(tmp_path), ['1'], str(tmp_path), 's', 1.0, 'fit')[0])
        na_salad, na_clore = k1({}), k1({'ploshchadka': 'clore'})
        assert '--worker-env A_SALAD=1' in na_salad and 'B_CLORE' not in na_salad and '--node-wait-min 7' in na_salad
        assert '--worker-env B_CLORE=2' in na_clore and 'A_SALAD' not in na_clore and '--node-wait-min' not in na_clore
        k4 = ' '.join(G4.komanda({'ploshchadka': 'clore'}, str(tmp_path), ['1'], str(tmp_path), 's', 1.0, 42, 'g')[0])
        assert '--worker-env B_CLORE=2' in k4 and 'A_SALAD' not in k4
    finally:
        G.PLOSHCHADKA_FAYL = bylo


def test_na_clore_pachka_delitsya_na_mashiny(tmp_path):
    """TG 6180: `clore_mashin` машин — столько заказов разом, товар ровно в одной пачке; мало товаров — машин меньше."""
    nomera = [f'112923:50000000000000000{i:02d}' for i in range(12)]
    rows = {}
    for nomer in nomera:
        p = os.path.join(VYR, nomer.replace(':', '_') + '.rgba.png')
        shutil.copyfile(os.path.join(VYR, NOMERA[0].replace(':', '_') + '.rgba.png'), p)
        rows[nomer] = {'role': 'диван', 'name': nomer, 'input_png_sha256': K.sha_fayla(p)}
    with open(tmp_path / 'inputs.json', 'w', encoding='utf-8') as f:
        json.dump(rows, f, ensure_ascii=False)
    for tovarov, mashin, razmery in ((12, 3, [4, 4, 4]), (12, 1, [12]), (7, 3, [7])):
        d = Drajver()
        kt = kontekst(d, vyrezki=str(tmp_path), gen_image=None, ploshchadka='clore', clore_mashin=mashin)
        r = G4.run_paket(tovary(kt, nomera[:tovarov]), kt)
        starty = [c for c in d.komandy if '--stop-only' not in c]
        pachki = [c[c.index('--skus') + 1:c.index('--seed')] for c in starty]
        assert sorted(map(len, pachki)) == razmery and sorted(sum(pachki, [])) == nomera[:tovarov]
        assert [x.status for x in r.values()] == ['proshla'] * tovarov
        assert len({c[c.index('--suffix') + 1] for c in starty}) == len(razmery)
        assert all(('--mashin' in c) == (mashin > 1) for c in starty)


def test_shagi_k4_otlichaetsya_tolko_gen():
    papka = os.path.dirname(os.path.abspath(G4.__file__))
    with open(os.path.join(papka, 'shagi.json'), encoding='utf-8') as f:
        a = json.load(f)
    with open(os.path.join(papka, 'shagi-k4.json'), encoding='utf-8') as f:
        b = json.load(f)
    for s in (a, b):
        s.pop('_about')
    dop = b.pop('dop')
    assert dop == {'cvet_tolko_po_chastyam': True, 'cvet_odin_cvet_bez_chastej': True, 'chasti_gruppa': 'trial-parts-partllm-k4', 'ploshchadka': 'clore', 'clore_konvejer': 'k4', 'clore_mashin': 1}   # настройки конвейера — не расхождение шагов
    assert set(a.pop('dop', {})) <= {'chasti_gruppa'}                   # у к1 настроек нет, кроме своей группы Salad — она законна у каждого конвейера (директор 14.12)
    b.pop('_dop')
    b['poryadok'].remove('chasti')                                      # шаг chasti (части PartLLM) — только в k3/k4; у shagi.json (к1) его нет (директор 13.12)
    b['shagi'].pop('chasti')
    for s in (a, b):
        s['shagi'] = {k: v for k, v in s['shagi'].items() if k in s['poryadok']}   # описание без места в poryadok (швы З15 у к1) прогон не меняет
    ga, gb = a['shagi'].pop('gen'), b['shagi'].pop('gen')
    for s in (a, b):                                                           # швы З15 стоят только у к2–к4 (в шаблоне к1 их нет): шаг швов и его след в соседних шагах сверяем отдельно
        s['poryadok'] = [k for k in s['poryadok'] if k != 'shvy']
        s['shagi'].pop('shvy', None)
        s['zamena_vhoda'] = {k: v for k, v in s['zamena_vhoda'].items() if k != 'glb_shvy'}
        s['zamena_vhoda']['glb_cvet'] = 'glb_forma'
        for imya in [x for x in ('chasti', 'cvet') if x in s['shagi']]:
            s['shagi'][imya]['vhod'] = [x if x != 'glb_shvy' else 'glb_forma' for x in s['shagi'][imya]['vhod']]
    fa, fb = a['shagi']['forma'].pop('versiya'), b['shagi']['forma'].pop('versiya')
    assert int(fb) > int(fa)                    # к4: перёд Hunyuan, pered_os_z — отпечаток формы не видит postanovka.py, версия шага поднята только у к4
    assert a == b
    assert gb['modul'] == 'tools.scout.konveyer.shag_gen_k4' and gb['vhod'] == ga['vhod'] and gb['mashina']


def test_disk_polon_ne_brak_k4(disk_polon):
    """TG 2671: heavy-slot не запустил драйвер к4 — «ждёт ресурса», не брак."""
    kt = kontekst(zapusk=G.zapusk_po_umolchaniyu, gen_python='/bin/true')
    sost = [types.SimpleNamespace(nomer=t.nomer, tovar=t) for t in tovary(kt, NOMERA[:2])]
    for r in RUN._vyzvat_paket(G4.run_paket, sost, kt).values():
        assert r.status == 'ne_provereno' and r.prichina.startswith('ждёт ресурса: ') and 'диск' in r.prichina and not r.vyhod, r


def test_otkaz_slota_k4_ne_gasit_nazvannuyu_gruppu():
    """Команду не пустили (код 75) — группу `gen_gruppy` не брали, гасить её нельзя: на ней может идти чужой прогон. Срок ожидания машины — тот же, что у к1."""
    calls = []
    kt = kontekst(lambda cmd, log, env=None, cwd=None: (calls.append(list(cmd)), 75)[1])
    G4.run_paket(tovary(kt, NOMERA[:1]), kt)
    assert len(calls) == 1 and '--stop-only' not in calls[0], calls
    assert calls[0][calls[0].index('--node-wait-min') + 1] == '30'


if __name__ == '__main__':
    for imya, fn in list(globals().items()):
        if imya.startswith('test_'):
            fn()
            print('  ✓', imya)
    print('ИТОГО: всё в норме')


class DrajverOtkaz(Drajver):
    def __call__(self, cmd, log, env, cwd):
        if '--stop-only' in cmd:
            return super().__call__(cmd, log, env, cwd)
        i = cmd.index('--skus') + 1
        os.makedirs(cmd[cmd.index('--out') + 1], exist_ok=True)
        with open(os.path.join(cmd[cmd.index('--out') + 1], 'otkazy-wangp-x.json'), 'w', encoding='utf-8') as f:
            json.dump({cmd[i]: 'ворота «несколько фото»: в задании одно фото'}, f, ensure_ascii=False)
        return super().__call__(cmd[:i] + cmd[i + 1:], log, env, cwd)


def test_otkaz_odnogo_tovara_ne_ronyaet_pachku():
    kt = kontekst(DrajverOtkaz())
    res = G4.run_paket(tovary(kt, NOMERA[:2]), kt)
    plohoj, horoshij = res[NOMERA[0]], res[NOMERA[1]]
    assert plohoj.status == 'ne_provereno' and plohoj.chisla['prichina_kod'] == 'otkaz_drajvera' and 'одно фото' in plohoj.prichina and plohoj.dollary == 0, plohoj
    assert horoshij.status == 'proshla' and abs(horoshij.dollary - 0.1) < 1e-9, horoshij
