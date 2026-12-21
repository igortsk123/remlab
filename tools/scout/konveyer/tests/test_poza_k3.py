"""Конвейер 3: доворот под камеру фото, обратный доворот в комнату и порог совмещения (TG 5597/5602). Без сети и денег."""
import json
import os
import sys
import types

import numpy as np
import pytest

pytest.importorskip('cv2')
pytest.importorskip('scipy')

from tools.scout.konveyer import povtor  # noqa: E402
from tools.scout.konveyer import kontrakt as KT  # noqa: E402
from tools.scout.konveyer import run as RUN  # noqa: E402
from tools.scout.konveyer import poza as Z  # noqa: E402
from tools.scout.konveyer import shag_gen_k3 as G  # noqa: E402


def _telo():
    """Несимметричная «тумба»: корпус, полка сверху слева и ножка спереди справа."""
    P, _ = Z._libs()
    chasti = [((1.4, 0.45, 0.4), (0.0, 0.3, 0.0)), ((0.4, 0.15, 0.4), (-0.5, 0.6, 0.0)), ((0.08, 0.1, 0.08), (0.6, 0.03, 0.16)), ((0.08, 0.1, 0.08), (-0.6, 0.03, -0.16))]
    V, F, n = [], [], 0
    for razmer, centr in chasti:
        v, f = P._box(np.array(razmer))
        v = v - (v.min(0) + v.max(0)) / 2 + np.array(centr)
        V.append(v)
        F.append(f + n)
        n += len(v)
    return np.vstack(V), np.vstack(F)


def _foto(path, V, F, az, el):
    """Вырезка «фото»: силуэт тела, снятого камерой (азимут, высота)."""
    import cv2
    from PIL import Image
    W = V @ Z.povorot(az, el).T
    xy = np.stack([W[:, 0], -W[:, 1]], 1)
    xy -= xy.min(0)
    pts = np.round((xy * 380 / xy.max() + 10) * 16).astype(np.int32)[F]
    m = np.zeros((400, 400), np.uint8)
    for t in pts:
        cv2.fillConvexPoly(m, t, 255, lineType=cv2.LINE_8, shift=4)
    Image.fromarray(np.dstack([m, m, m, m])).save(path)


def _normali(put):
    from tools.scout.konveyer import poza as PO
    P, _ = PO._libs()
    j, rest = P.G.read_glb(put)
    return P.G.accessor(j, bytes(P.G.bin_chunk(rest)), j["meshes"][0]["primitives"][0]["attributes"]["NORMAL"])[:, :3]


def _stol():
    """Стол: крышка и четыре тонкие ножки в глубину — без перспективы с фото совпадает плохо."""
    P, _ = Z._libs()
    chasti = [((1.0, 0.05, 0.9), (0.0, 0.72, 0.0))] + [((0.06, 0.7, 0.06), (x, 0.35, z)) for x in (-0.46, 0.46) for z in (-0.41, 0.41)]
    V, F, n = [], [], 0
    for razmer, centr in chasti:
        v, f = P._box(np.array(razmer))
        v = v - (v.min(0) + v.max(0)) / 2 + np.array(centr)
        V.append(v)
        F.append(f + n)
        n += len(v)
    return np.vstack(V), np.vstack(F)


def _foto_s_perspektivoj(path, V, F, az, el, fov):
    import cv2
    from PIL import Image
    W = V @ Z.povorot(az, el).T
    W = W - (W.min(0) + W.max(0)) / 2
    d = (np.linalg.norm(W.max(0) - W.min(0)) / 2) / np.sin(fov / 2)
    xy = np.stack([W[:, 0], -W[:, 1]], 1) * (d / (d - W[:, 2]))[:, None]
    xy -= xy.min(0)
    pts = np.round((xy * 380 / xy.max() + 10) * 16).astype(np.int32)[F]
    m = np.zeros((400, 400), np.uint8)
    for t in pts:
        cv2.fillConvexPoly(m, t, 255, lineType=cv2.LINE_8, shift=4)
    Image.fromarray(np.dstack([m, m, m, m])).save(path)


def test_perspektiva_kamery_kadra_i_obratno(tmp_path):
    """Стол 12032785772088559221: ворота мерили почти без перспективы (89,4 %), камера кадра — с ней. Покраска получает растянутую по глубине форму
    (камера узла видит тот же силуэт), после покраски растяжка снимается — размеры те же, что у ровной формы."""
    P, _ = Z._libs()
    V, F = _stol()
    forma, rgba = str(tmp_path / 'rovno.glb'), str(tmp_path / 'foto.png')
    P._glb(forma, V, F)
    _foto_s_perspektivoj(rgba, V, F, -20, 18, 0.5)
    poza = Z.pod_kameru(forma, rgba, str(tmp_path / 'kamera.glb'))
    assert poza['godna'] and poza['iou_bez_perspektivy'] < poza['porog'] <= poza['iou'] and poza['fov_kadra'] >= 0.35, poza
    _, K, G_ = Z.chitat(str(tmp_path / 'kamera.glb'), str(tmp_path))
    assert Z.iou_speredi(K, G_, Z.maska_foto(rgba)) >= poza['porog']          # узел покраски увидит то, что померили ворота
    pokr = str(tmp_path / 'pokr.glb')
    P.bake(str(tmp_path / 'kamera.glb'), pokr, np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], float) * 1.3, [0.2, 0.1, -0.3])
    r = Z.v_komnatu(pokr, str(tmp_path / 'kamera.glb'), str(tmp_path / 'komnata.glb'))
    assert r['ok'], r
    _, A, _ = Z.chitat(str(tmp_path / 'komnata.glb'), str(tmp_path))
    ga, gv = A.max(0) - A.min(0), V.max(0) - V.min(0)
    assert np.allclose(ga / ga.max(), gv / gv.max(), atol=0.01), (ga, gv)
    a = (A - (A.min(0) + A.max(0)) / 2) / ga.max()
    v = (V - (V.min(0) + V.max(0)) / 2) / gv.max()
    assert np.allclose(a, v, atol=0.01)                                          # вершина в вершину: растяжка снята полностью
    P._glb(str(tmp_path / "ishod.glb"), V, F)
    cos = (_normali(str(tmp_path / "komnata.glb")) * _normali(str(tmp_path / "ishod.glb"))).sum(1)
    assert cos.min() > np.cos(np.radians(3)), np.degrees(np.arccos(cos.min()))   # нормали тоже вернулись (свет в туре)
    assert np.allclose(np.linalg.norm(_normali(str(tmp_path / 'komnata.glb')), axis=1), 1, atol=1e-5)   # glTF требует единичных


def test_perspektiva_tolko_pri_vyigryshe(monkeypatch):
    """Совет 325: перспективу берём, только если она лучше камеры узла на 2 пункта и больше; иначе угол 0,1 и ворота по нему."""
    def zamer(luchshij):
        monkeypatch.setattr(Z, 'najti_kameru', lambda V, F, foto, fov=None: (luchshij, 1, 1) if fov == 0.35 else ((0.89, 2, 2) if fov else (0.894, 0, 0)))
        return Z._ocenit(None, None, None)

    assert zamer(0.906) == (0.894, 0, 0, 0.1, 0.894, False)
    assert zamer(0.93) == (0.93, 1, 1, 0.35, 0.894, False)


def _rastet_k_krayu(monkeypatch, spisok=None):
    if spisok:
        pr = dict(Z._pr(), poza_fov_kadra=spisok)
        monkeypatch.setattr(Z, '_pr', lambda: pr)
    monkeypatch.setattr(Z, 'najti_kameru', lambda V, F, foto, fov=None: (0.80 + (fov or 0.1) / 10, 0, 0))


def test_kraj_spiska_nizhe_predela_kamera_ne_ocenena(monkeypatch):
    """Совет 326: край списка ниже 0,7 и совмещение к нему растёт — камера не оценена; край, равный пределу, — честный результат."""
    assert Z._pr()['poza_fov_kadra'][-1] == Z._pr()['poza_fov_predel'] == 0.7
    _rastet_k_krayu(monkeypatch)
    assert Z._ocenit(None, None, None)[5] is False
    _rastet_k_krayu(monkeypatch, [0.25, 0.35, 0.5])
    iou, _az, _el, fov, bez, ne_ocenena = Z._ocenit(None, None, None)
    assert ne_ocenena and fov == 0.5
    assert Z._verdikt(0.95, fov, bez, ne_ocenena)['godna'] is False


def test_na_poroge_i_ne_ocenena_v_vorotah(tmp_path):
    def vorota(iou, ne_ocenena=False):
        forma = str(tmp_path / 'f.glb')
        with open(forma + '.poza.json', 'w', encoding='utf-8') as f:
            json.dump({'az': 0, 'el': 0, **Z._verdikt(iou, 0.7, 0.8, ne_ocenena)}, f)
        return G._porog(forma)

    chisla, brak = vorota(0.905)
    assert brak is None and 'глазом' in chisla['na_poroge']
    assert 'na_poroge' not in vorota(0.93)[0]
    assert vorota(0.894)[1].status == 'ne_proshla'                               # угол на пределе и ниже порога — честный брак
    brak = vorota(0.95, True)[1]
    assert brak.status == 'ne_provereno' and 'камера не оценена' in brak.prichina
    assert G._model_bez_kraski({'forma': str(tmp_path / 'f.glb')}, brak).vyhod in (None, {})


def test_kesh_po_staroj_merke(tmp_path, monkeypatch):
    forma = str(tmp_path / 'f.glb')

    def kesh(iou, novaya_iou):
        with open(forma + '.poza.json', 'w', encoding='utf-8') as f:
            json.dump({'az': 0, 'el': 0, 'iou': iou}, f)
        monkeypatch.setattr(Z, 'poza_foto', lambda g, r: {'iou': novaya_iou, 'fov_kadra': 0.7, 'godna': novaya_iou >= 0.9})
        return Z.peremerit(forma, 'foto.png')

    assert 'не годна' in kesh(0.894, 0.91)                                      # вердикт сменился — не красим и кэш не переписываем
    assert 'fov_spisok' not in json.load(open(forma + '.poza.json', encoding='utf-8'))
    assert kesh(0.95, 0.96) is None
    poza = json.load(open(forma + '.poza.json', encoding='utf-8'))
    assert poza['fov_kadra'] == 0.1 and poza['iou_bez_perspektivy'] == 0.95 and poza['peremerena']['fov_kadra'] == 0.7
    assert (poza['az'], poza['el'], poza['iou'], poza['merka']) == (0, 0, 0.95, Z.MERKA)   # записанная камера и IoU не тронуты: по ним разворачивают покрашенное
    monkeypatch.setattr(Z, 'poza_foto', lambda g, r: pytest.fail('померенное по этой мерке второй раз не считаем'))
    assert Z.peremerit(forma, 'foto.png') is None


def test_povorot_stavit_kameru_speredi():
    az, el = np.radians(-18), np.radians(7)
    kamera = np.array([np.cos(el) * np.sin(az), np.sin(el), np.cos(el) * np.cos(az)])
    assert np.allclose(kamera @ Z.povorot(-18, 7).T, [0, 0, 1], atol=1e-9)


def test_pod_kameru_i_obratno(tmp_path):
    P, _ = Z._libs()
    V, F = _telo()
    forma, rgba = str(tmp_path / 'rovno.glb'), str(tmp_path / 'foto.png')
    P._glb(forma, V, F)
    _foto(rgba, V, F, -16, 8)
    poza = Z.pod_kameru(forma, rgba, str(tmp_path / 'kamera.glb'))
    assert abs(poza['az'] + 16) <= 3 and abs(poza['el'] - 8) <= 3, poza
    assert poza['godna'] and poza['iou'] > 0.95 > poza['iou_rovno'], poza
    assert poza['fov_kadra'] == 0.1 and 'perekos' not in poza, poza           # фото без перспективы — камера узла, угол записан всё равно
    # «покраска» вернула сетку в других осях и масштабе — в комнате она всё равно ровная
    pokr = str(tmp_path / 'pokr.glb')
    P.bake(str(tmp_path / 'kamera.glb'), pokr, np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], float) * 1.3, [0.2, 0.1, -0.3])
    r = Z.v_komnatu(pokr, str(tmp_path / 'kamera.glb'), str(tmp_path / 'komnata.glb'))
    assert r['ok'], r
    _, A, _ = Z.chitat(str(tmp_path / 'komnata.glb'), str(tmp_path))
    ga, gv = A.max(0) - A.min(0), V.max(0) - V.min(0)
    assert np.allclose(ga / ga.max(), gv / gv.max(), atol=0.01), (ga, gv)
    assert abs(A[:, 1].min()) < 1e-5


def test_porog_sovmeshcheniya_brak_i_kod(tmp_path):
    forma = tmp_path / 'forma.glb'
    forma.write_bytes(b'x')
    (tmp_path / 'forma.glb.poza.json').write_text(json.dumps({'az': 0, 'el': 0, 'iou': 0.87, 'iou_rovno': 0.87}), encoding='utf-8')
    nomer = '1:2'
    r = G.run(types.SimpleNamespace(nomer=nomer), types.SimpleNamespace(dop={'k3_forma': {nomer: str(forma)}}))
    assert r.status == 'ne_proshla' and r.chisla['iou_sovmeshcheniya'] == 0.87 and r.chisla['iou_porog'] == 0.90
    assert povtor.PRICHINY['sovmeshchenie']['shag'] == 'gen'
    assert any(s in r.prichina.lower() for s in povtor.PRICHINY['sovmeshchenie']['slova'])


def _fake_tovar(tmp_path, nomer):
    papka = tmp_path / nomer.replace(':', '_')
    papka.mkdir()
    (papka / 'rgba.png').write_bytes(b'png')
    return types.SimpleNamespace(nomer=nomer, papka=str(papka), fayl=lambda imya: str(papka / 'rgba.png'),
                                 novyj_put=lambda imya: str(papka / 'gen' / 'syroy.glb'))


def test_paket_odin_zapusk_pokraski_i_gasim_tolko_vzyatuyu(tmp_path, monkeypatch):
    """Два годных товара — один запуск покраски на оба; брак по порогу в покраску не идёт; гасится только взятая этим запуском группа."""
    komandy = []

    def zapusk(cmd, log, env, cwd):
        komandy.append(cmd)
        if '--stop-only' not in cmd:
            out = cmd[cmd.index('--out') + 1]
            os.makedirs(out, exist_ok=True)
            for k in cmd[cmd.index('--skus') + 1:cmd.index('--suffix')]:
                open(os.path.join(out, k.replace(':', '_', 1) + '-1024-43-0-tex.glb'), 'wb').write(b'g')
            with open(log, 'a', encoding='utf-8') as f:
                f.write('группа trial-chuzhaya занята\nготовая группа trial-moya: взята под замок, окружение переписано\n')
        return 0

    def v_komnatu(pokr, forma, dst):
        open(dst, 'wb').write(b'k')
        return {'ok': True, 'nevyazka': 0.001}

    monkeypatch.setattr(Z, 'v_komnatu', v_komnatu)
    vyr = tmp_path / 'vyr'
    vyr.mkdir()
    nomera = ['1:11', '1:22', '1:33']
    (vyr / 'inputs.json').write_text(json.dumps({n: {'role': 'tumba'} for n in nomera}), encoding='utf-8')
    formy = {}
    for n, iou in zip(nomera, (0.95, 0.96, 0.87)):
        p = tmp_path / (n.replace(':', '_') + '-1024-43-0.clean.glb')
        p.write_bytes(b'f')
        (tmp_path / (p.name + '.poza.json')).write_text(json.dumps({'az': -18, 'el': 7, **Z._verdikt(iou, 0.1, iou, False)}), encoding='utf-8')
        formy[n] = str(p)
    kontekst = types.SimpleNamespace(dop={'zapusk': zapusk, 'k3_forma': formy, 'vyrezki': str(vyr)}, papka_progona=str(tmp_path / 'progon'), ostatok=lambda: 1.0)
    rez = G.run_paket([_fake_tovar(tmp_path, n) for n in nomera], kontekst)
    assert [rez[n].status for n in nomera] == ['proshla', 'proshla', 'ne_proshla']
    zapuski = [c for c in komandy if '--stop-only' not in c]
    gashenie = [c for c in komandy if '--stop-only' in c]
    assert rez['1:33'].vyhod['glb_syroy'].endswith('syroy.glb') and 'без покраски' in rez['1:33'].pasport['gen']['vetka']   # брак — модель с пометкой
    assert len(zapuski) == 1 and '--apply' in zapuski[0] and zapuski[0][zapuski[0].index('--skus') + 1:zapuski[0].index('--suffix')] == nomera[:2]
    assert 'PIXTEX_SHAPE_FROM=comfy-vbmv' in zapuski[0]
    assert [c[c.index('--reuse', c.index('--stop-only')) + 1] for c in gashenie] == ['trial-moya'] and '--shape-dir' in gashenie[0]
    # повтор того же прогона: покрашенное берётся с диска, машина не запускается
    komandy.clear()
    tovary = [types.SimpleNamespace(nomer=n, papka=str(tmp_path / n.replace(':', '_')), fayl=lambda imya: 'x', novyj_put=lambda imya, n=n: str(tmp_path / n.replace(':', '_') / 'gen' / 'syroy.glb'))
              for n in nomera[:2]]
    assert [r.status for r in G.run_paket(tovary, kontekst).values()] == ['proshla', 'proshla'] and komandy == []


def test_peredelka_berjot_novoe_zerno_i_ne_berjot_staruyu_formu(tmp_path):
    """Зерно +1 (povtor.py): своё зерно и своя папка; форма первой попытки и заготовки из dop не берутся."""
    staraya = tmp_path / 'k3-forma' / 'out-a'
    staraya.mkdir(parents=True)
    (staraya / '1_11-1024-42-0.glb').write_bytes(b'a')
    kontekst = types.SimpleNamespace(papka_progona=str(tmp_path), dop={'k3_formy_hy': str(tmp_path / 'k3-forma')})
    assert G._variant(types.SimpleNamespace()) == (42, '')
    seed, var = G._variant(types.SimpleNamespace(popytka={'seed_formy_plus': 1}))
    assert (seed, var) == (43, 'z43f0')
    assert G._gotovaya_forma_hy(kontekst, '1_11').endswith('1_11-1024-42-0.glb')
    assert G._gotovaya_forma_hy(kontekst, '1_11', var) is None
    novaya = tmp_path / 'k3-forma' / var / 'out-b'
    novaya.mkdir(parents=True)
    (novaya / '1_11-1024-43-0.glb').write_bytes(b'b')
    assert G._gotovaya_forma_hy(kontekst, '1_11', var).endswith('1_11-1024-43-0.glb')


def test_pered_generatora_ne_razvorachivaetsya():
    """Поза 18° оставляет перёд к камере; поза, взявшая зад, распознаётся и разворачивается до швов."""
    a = np.radians(18.0)
    poza = [[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]]
    krugom = [[-1, 0, 0], [0, 1, 0], [0, 0, -1]]
    assert not G._pered_otvernut(poza)
    assert G._pered_otvernut(poza, krugom)
    V = np.array([[0.0, 0.0, 0.0], [2.0, 1.0, 4.0], [0.5, 0.0, 3.0]])
    W = G._na_180(V)
    assert np.allclose(W[2], [1.5, 0.0, 1.0]) and np.allclose(G._na_180(W), V)


def test_stranica_pokazyvaet_sovpadenie_s_foto():
    from tools.scout.konveyer import stranica as S
    z = {'imya': 'gen', 'status': 'ne_proshla', 'prichina': 'совмещение формы с фото: IoU 87 % < 90 %', 'chisla': {'iou_sovmeshcheniya': 0.87, 'iou_porog': 0.9}}
    d = {'shagi': [z], 'itog': {'status': 'brak'}, 'popytki': []}
    assert S.razobrat(d, 'тв-тумба') == ('forma', 'Форма отклонена: не совпала с фото — не красили.')
    assert '87 %' in S.stroka_sovmeshcheniya(d) and '90 %' in S.stroka_sovmeshcheniya(d)
    assert S.stroka_sovmeshcheniya({'shagi': []}) == ''


def test_porcii_po_mashinam_ne_melche_chetyreh():
    assert [len(p) for p in G._porcii(list(range(73)), 3)] == [25, 24, 24]
    assert [len(p) for p in G._porcii(list(range(5)), 3)] == [5] and G._porcii([], 3) == []


def _posle_formy(tmp_path, monkeypatch):
    """Товар с готовой формой без машины: (модуль шага, словарь товара, ждём байты модели)."""
    from tools.scout.konveyer import shag_gen_k3 as S

    class Tovar:
        nomer = 'd:1'

        def novyj_put(self, imya):
            return str(tmp_path / 'out' / f'{imya}.glb')

    hy = tmp_path / 'hy.glb'
    hy.write_bytes(b'forma')
    x = {'tovar': Tovar(), 'nomer': 'd:1', 'k': 'd_1', 'dollary': 0.05, 'forma': str(hy), 'hy': str(hy), 'pokr': None, 'seed': 42, 'var': ''}
    monkeypatch.setattr(S, '_podgotovit', lambda t, kontekst: x)
    monkeypatch.setattr(S, '_krasit', lambda kontekst, tovary, ostatok: None)
    return S, x


class _Dengi:
    def ostatok(self):
        return 1.0


def _brak_s_modelyu_po_dogovoru(r, slova):
    r.proverit()                                                       # договор: файл у ne_provereno запрещён — run.py выбросил бы модель
    assert r.status == 'ne_proshla' and slova in r.prichina and r.dollary == 0.05
    assert open(r.vyhod['glb_syroy'], 'rb').read() == b'forma' and r.pasport['gen']['seed'] == 42


def test_sboj_koda_v_poze_ne_doshel_s_modelyu(tmp_path, monkeypatch):
    S, x = _posle_formy(tmp_path, monkeypatch)
    x['forma'] = None

    def upal(kontekst, x):
        raise RuntimeError('упал')

    monkeypatch.setattr(S, '_ustavit', upal)
    _brak_s_modelyu_po_dogovoru(S._odna_poza(None, x), 'не дошёл: gen к3: RuntimeError')


def test_kraska_ne_vernulas_zhdet_kraski_a_ne_brak(tmp_path, monkeypatch):
    S, x = _posle_formy(tmp_path, monkeypatch)
    x['tovar'].papka = str(tmp_path)
    r = S.run_paket([x['tovar']], _Dengi())['d:1']
    r.proverit()
    assert r.status == 'ne_provereno' and 'ждёт покраски' in r.prichina and not r.vyhod, r
    assert r.chisla['bez_kraski_raz'] == 1 and 'глаз' not in r.prichina
    assert (tmp_path / 'out' / 'glb_syroy.glb').read_bytes() == b'forma'          # форма без краски — файлом в папке товара: страница покажет её с «покраски нет»      # «глаз» в причине увёл бы товар в «ждут глаза»


def test_sboj_vozvrata_ne_doshel_s_modelyu(tmp_path, monkeypatch):
    S, x = _posle_formy(tmp_path, monkeypatch)
    x['pokr'] = x['forma']

    def upal(x):
        raise ValueError('оси')

    monkeypatch.setattr(S, '_v_komnatu', upal)
    _brak_s_modelyu_po_dogovoru(S.run_paket([x['tovar']], _Dengi())['d:1'], 'не дошёл: gen к3: возврат в комнату')


def test_vozvrat_v_komnatu_ne_vyshel_brak_s_modelyu(tmp_path, monkeypatch):
    S, x = _posle_formy(tmp_path, monkeypatch)
    x['pokr'] = x['forma']
    monkeypatch.setattr(S, '_porog', lambda forma: ({}, None))
    monkeypatch.setattr(S.Z, 'v_komnatu', lambda *a: {'ok': False, 'prichina': 'оси не сошлись'})
    _brak_s_modelyu_po_dogovoru(S._v_komnatu(x), 'возврат в комнату: оси не сошлись')


def test_chuzhaya_metka_vyrezki_ne_ronyaet_pachku(tmp_path):
    """Драйвер отказывает всей пачке из-за одной вырезки с чужой меткой — такой товар отсекается до машины."""
    vyr = tmp_path / 'vyr'
    vyr.mkdir()
    (vyr / 'inputs.json').write_text(json.dumps({'1:11': {'input_png_sha256': 'f' * 64}}), encoding='utf-8')
    rez = G._podgotovit(_fake_tovar(tmp_path, '1:11'), types.SimpleNamespace(dop={'vyrezki': str(vyr)}, papka_progona=str(tmp_path)))
    rez.proverit()
    assert rez.status == 'ne_provereno' and 'метка' in rez.prichina


def test_drajver_poluchaet_obhod_vorot_tolko_svoej_pachki():
    """Без ключа драйвер отказывал всей пачке: «в задании одно фото, а пригодных ракурсов 4» (12.12 23:35)."""
    kontekst = types.SimpleNamespace(dop={'obhod': {'1:11': 'к3 берёт один кадр', '1:99': 'чужой'}})
    assert G._obhod_vorot(kontekst, [{'nomer': '1:11'}, {'nomer': '1:22'}]) == ['--views-bypass', '1_11=к3 берёт один кадр']


@pytest.mark.parametrize('novye, vzyal', [(False, True), (True, False), (True, True)])
def test_drajver_novye_gruppy_bez_reuse_i_gasit_svoyu(tmp_path, novye, vzyal):
    """`k3_novye_gruppy` (T-20261220-salad-noch): готовой группы под новый профиль нет — драйвер без --reuse создаёт свою и гасится по суффиксу;
    без ключа — как прежде (--reuse и гашение только взятой группы)."""
    komandy = []

    def zapusk(cmd, log, env, cwd):
        komandy.append(cmd)
        if '--stop-only' not in cmd and vzyal:
            with open(log, 'a', encoding='utf-8') as f:
                f.write('готовая группа trial-moya: взята под замок, окружение переписано\n')
        return 0
    dop = {'zapusk': zapusk, **({'k3_novye_gruppy': True} if novye else {})}
    kontekst = types.SimpleNamespace(dop=dop)
    G._drajver(kontekst, str(tmp_path), 'sfx', ['--model', 'pixal3d-tex'], [{'nomer': '1:11'}], 1.0, str(tmp_path / 'out'))
    start = [c for c in komandy if '--stop-only' not in c]
    stop = [c for c in komandy if '--stop-only' in c]
    assert len(start) == 1 and ('--reuse' in start[0]) is (not novye)
    if vzyal:                                            # взятую группу гасим по имени — и с ключом, и без
        assert len(stop) == 1 and stop[0][-2:] == ['--reuse', 'trial-moya']
    else:                                                # своя новая группа — гашение по суффиксу запуска
        assert len(stop) == 1 and '--reuse' not in stop[0] and stop[0][stop[0].index('--suffix') + 1] == 'sfx'


def test_forma_dlya_kraski_nazvana_kak_ishchet_drajver(tmp_path, monkeypatch):
    """Драйвер ищет `<товар>-1024-42-0.clean.glb`; форма с зерном краски в имени — отказ всей пачке «нет формы»."""
    forma = tmp_path / 'd_1-1024-43-0.clean.glb'
    forma.write_bytes(b'f')
    rgba = tmp_path / 'rgba.png'
    rgba.write_bytes(b'png')
    vidno = []

    def drajver(kontekst, root, suf, klyuchi, tovary, potolok, out):
        d = klyuchi[klyuchi.index('--shape-dir') + 1]
        vidno.extend(sorted(os.listdir(d)))
        return 0.0

    monkeypatch.setattr(G, '_drajver', drajver)
    x = {'nomer': 'd:1', 'k': 'd_1', 'forma': str(forma), 'rgba': str(rgba), 'row': {}, 'dollary': 0.0, 'tovar': types.SimpleNamespace(papka=str(tmp_path / 't'))}
    G._krasit(types.SimpleNamespace(dop={}, papka_progona=str(tmp_path / 'progon')), [x], 1.0)
    assert vidno == ['d_1-1024-42-0.clean.glb'] and x['pokr'] is None


def test_shagi_k3_chasti_posle_formy_pered_cvetom_kak_v_obshchih():
    """Цвет по частям берёт части из шага chasti: без него цвет к3 правится одним сдвигом на модель (r4, 12.12)."""
    koren = os.path.join(os.path.dirname(__file__), '..')
    k3, k4 = (json.load(open(os.path.join(koren, f), encoding='utf-8')) for f in ('shagi-k3.json', 'shagi-k4.json'))
    assert k3['poryadok'] == ['put', 'gen', 'forma', 'chasti', 'dozalivka', 'cvet', 'upak', 'list']      # у shagi.json (к1) chasti нет (директор 13.12)
    a, b = k3['shagi']['chasti'], k4['shagi']['chasti']
    assert (a['modul'], a['mashina'], a['ocenka_dollary']) == (b['modul'], b['mashina'], b['ocenka_dollary']) and a['vhod'] == ['glb_forma']
    assert 'chasti' not in k3['obyazatelnye']                 # нет частей — не брак, товар идёт дальше


@pytest.mark.parametrize('dop,ozhidaem', [({}, None), ({'k3_tier_formy': 'low'}, None)])
def test_stupen_form_iz_dop(tmp_path, monkeypatch, dop, ozhidaem):
    rgba = tmp_path / 'rgba.png'
    rgba.write_bytes(b'png')
    vidno = []

    def drajver(kontekst, root, suf, klyuchi, tovary, potolok, out):
        vidno.append(klyuchi[klyuchi.index('--tier') + 1] if '--tier' in klyuchi else None)
        return 0.0

    monkeypatch.setattr(G, '_drajver', drajver)
    monkeypatch.setattr(G, '_gotovaya_forma_hy', lambda *a: None)
    x = {'nomer': 'd:1', 'k': 'd_1', 'var': '', 'seed': 42, 'rgba': str(rgba), 'row': {}, 'dollary': 0.0}
    G._formy_hy(types.SimpleNamespace(dop=dop, papka_progona=str(tmp_path / 'progon')), [x], 1.0)
    assert vidno == [ozhidaem]


@pytest.mark.parametrize('tarif', ['medium', 'high'])
def test_stupen_vyshe_low_otkaz(tmp_path, monkeypatch, tarif):
    monkeypatch.setattr(G, '_drajver', lambda *a: pytest.fail('драйвер не должен запускаться'))
    monkeypatch.setattr(G, '_gotovaya_forma_hy', lambda *a: None)
    rgba = tmp_path / 'rgba.png'
    rgba.write_bytes(b'png')
    x = {'nomer': 'd:1', 'k': 'd_1', 'var': '', 'seed': 42, 'rgba': str(rgba), 'row': {}, 'dollary': 0.0}
    with pytest.raises(ValueError, match='только low'):
        G._formy_hy(types.SimpleNamespace(dop={'k3_tier_formy': tarif}, papka_progona=str(tmp_path / 'progon')), [x], 1.0)


def test_zapis_modeli_s_vyrozhdennymi_granyami(tmp_path):
    """Стул 13076941648210127484: 2 вырожденные грани из 874844 роняли запись модели (`array is not broadcastable`)."""
    P, _ = Z._libs()
    V, F = _telo()
    F = np.vstack([F, [[0, 0, 1], [2, 2, 2]]])
    put = str(tmp_path / 'm.glb')
    P._glb(put, V, F)
    _, _, G_ = Z.chitat(put, str(tmp_path))
    assert len(G_) == len(F) - 2


def test_postanovka_meryaet_itogovoe_telo(tmp_path, monkeypatch):
    """Пуф 18436774490906293580: постановка разворачивала тело на 180° и мерила силуэт по развёрнутому («лишний кусок» 0,076 вместо 0,012).
    Шаг к3 говорит постановке, что сетка стоит в камере фото, и записывает ровно то тело, по которому вынесен вердикт."""
    from tools.scout.konveyer import postanovka as PS
    from tools.scout.konveyer import shag_forma as F
    from tools.scout.konveyer import shag_gen_k3 as S
    V, T = _telo()
    videno = {}

    class Tovar:
        papka = str(tmp_path)

        def novyj_put(self, imya):
            return str(tmp_path / 'out' / f'{imya}.glb')

    def kod(kontekst, cmd, log):
        if cmd[1].endswith('shape_align.py'):
            Z._libs()[0]._glb(cmd[cmd.index('--out') + 1], V, T)
            with open(cmd[cmd.index('--pose') + 1], 'w', encoding='utf-8') as f:
                f.write('{"R": [[1, 0, 0], [0, 1, 0], [0, 0, 1]]}')
            return 0
        return 3

    def postanovka(glb, rgba, kar, **kw):
        videno['v_kadre_kamery'] = kar.get('v_kadre_kamery')
        povorot = np.diag([-1.0, 1.0, -1.0])            # что бы ни вернула постановка — записываем это тело, а не разворачиваем после вердикта
        return {'status': 'brak', 'prichiny': [{'kod': 'k', 'tekst': 't'}], 'telo': (V @ povorot, T), 'M': povorot}

    monkeypatch.setattr(S, '_kod', kod)
    monkeypatch.setattr(PS, 'postanovka', postanovka)
    monkeypatch.setattr(F, 'kartochka', lambda t, k: {'role': 'пуф', 'name': '', 'params': None, 'card_cm': None})
    x = {'tovar': Tovar(), 'nomer': 'd:1', 'k': 'd_1', 'var': '', 'dollary': 0.0, 'hy': str(tmp_path / 'hy.glb'), 'rgba': str(tmp_path / 'r.png'), 'seed': 42}
    r = S._ustavit(type('K', (), {'dop': {}})(), x)
    assert videno['v_kadre_kamery'] is True and r.status == 'ne_proshla'
    _, W, _ = Z.chitat(r.vyhod['glb_syroy'], str(tmp_path))
    assert np.allclose(W.max(0), (V @ np.diag([-1.0, 1.0, -1.0])).max(0), atol=1e-5)


@pytest.mark.parametrize('smena', ['вердикт сменился', None])
def test_forma_i_kraska_so_storony_peremeryayutsya(tmp_path, monkeypatch, smena):
    """k3_glb из dop не обходит перемер позы по новой мерке (приёмка 327)."""
    forma, pokr, rgba = (tmp_path / n for n in ('f.glb', 'p.glb', 'rgba.png'))
    for f in (forma, pokr, rgba):
        f.write_bytes(f.name.encode())
    (tmp_path / 'f.glb.poza.json').write_text(json.dumps({'iou': 0.97, 'az': 0, 'el': 0}), encoding='utf-8')
    merili = []
    monkeypatch.setattr(G.Z, 'peremerit', lambda f, r: merili.append((f, r)) or smena)
    t = types.SimpleNamespace(nomer='1:2', fayl=lambda klyuch: str(rgba))
    x = G._podgotovit(t, types.SimpleNamespace(dop={'k3_forma': {'1:2': str(forma)}, 'k3_glb': {'1:2': str(pokr)}}))
    assert merili == [(str(forma), str(rgba))]
    if smena:
        assert x.status == 'ne_provereno' and 'старой мерке' in x.prichina
    else:
        assert x['pokr'] == str(pokr)


def test_poisk_pozy_po_uproshchennoj_kopii(tmp_path, monkeypatch):
    """Выключатель `poza_poisk_granej`: перебор идёт по копии, 0 — по всей форме; поворачивается всегда полная форма."""
    pytest.importorskip('fast_simplification')
    trimesh = pytest.importorskip('trimesh')
    from PIL import Image
    from tools.scout.konveyer import poza as Z
    import shape_align as SA

    m = trimesh.creation.icosphere(subdivisions=5)          # 20480 граней
    m.apply_scale([1.0, 0.6, 0.4])
    pravila = tmp_path / 'pozy.json'
    pravila.write_text('{"poza_poisk_granej": 2000, "poza_kamera_granej": 2000}')
    monkeypatch.setenv('POZY_RULES', str(pravila))
    V, F = SA.uproshit(m.vertices, m.faces)
    assert len(F) <= 2200 and len(V) < len(m.vertices)
    assert np.allclose(V.max(0) - V.min(0), m.extents, rtol=0.03)
    assert len(Z._kopiya_poiska(m.vertices, m.faces)[1]) == len(F)

    vidno = []
    monkeypatch.setattr(SA.W, 'fit_photo', lambda v, f, *a: vidno.append(len(f)) or {'yaw_deg': 0, 'pitch_deg': 0.0, 'up_deg': 0, 'iou': 0.9, 'joint': False})
    monkeypatch.setattr(SA, 'joint_pose', lambda v, f, rgba, fov, dist, fit: fit)
    monkeypatch.setattr(SA.W, 'crop_square_rgba', lambda im: im)
    gotovo, poza = SA.align(m, Image.new('RGBA', (8, 8)), min_iou=0.5)
    assert vidno == [len(F)] and poza['poisk_granej'] == len(F) and len(gotovo.faces) == len(m.faces)

    pravila.write_text('{"poza_poisk_granej": 0}')
    assert len(SA.uproshit(m.vertices, m.faces)[1]) == len(m.faces)


def _k3_na_diske(tmp_path, **dop):
    """Один товар к3 с вырезкой и меткой; драйвер и скрипты — /bin/true: настоящего запуска не будет, даже если слот вдруг пустит."""
    vyr = tmp_path / 'vyr'
    vyr.mkdir()
    (vyr / 'inputs.json').write_text(json.dumps({'1:11': {'role': 'tumba'}}), encoding='utf-8')
    kontekst = KT.Kontekst(papka_progona=str(tmp_path / 'progon'), potolok=5.0, dop={'vyrezki': str(vyr), 'gen_python': '/bin/true', **dop})
    t = _fake_tovar(tmp_path, '1:11')
    return kontekst, [types.SimpleNamespace(nomer=t.nomer, tovar=t)]


def _gotovaya_forma(tmp_path):
    p = tmp_path / '1_11-1024-43-0.clean.glb'
    p.write_bytes(b'f')
    (tmp_path / (p.name + '.poza.json')).write_text(json.dumps({'az': -18, 'el': 7, **Z._verdikt(0.95, 0.1, 0.95, False)}), encoding='utf-8')
    return {'1:11': str(p)}


def _zhdet(r):
    assert r.status == 'ne_provereno' and r.prichina.startswith('ждёт ресурса: ') and 'диск' in r.prichina and not r.vyhod, r


def test_disk_polon_ne_brak_k3_forma(tmp_path, disk_polon):
    kontekst, sost = _k3_na_diske(tmp_path)
    _zhdet(RUN._vyzvat_paket(G.run_paket, sost, kontekst)['1:11'])


def test_disk_polon_ne_brak_k3_pokraska(tmp_path, disk_polon):
    """Раньше: «не дошёл: покраска не вернула модель» — брак товара."""
    kontekst, sost = _k3_na_diske(tmp_path, k3_forma=_gotovaya_forma(tmp_path))
    _zhdet(RUN._vyzvat_paket(G.run_paket, sost, kontekst)['1:11'])


def test_disk_polon_ne_brak_k3_poza(tmp_path, disk_polon):
    """12.12: shape_align не запускался, а товар получал брак «поза формы по фото не найдена (rc=3)»."""
    hy = tmp_path / 'formy-hy'
    hy.mkdir()
    (hy / '1_11-1024-42-0.glb').write_bytes(b'f')
    kontekst, sost = _k3_na_diske(tmp_path, k3_formy_hy=str(hy))
    r = RUN._vyzvat_paket(G.run_paket, sost, kontekst)['1:11']
    _zhdet(r)
    assert 'shape_align.py не запускался' in r.prichina


def test_k3_mashinu_zhdem_ne_dolshe_sroka(tmp_path):
    """Директор 14.12: у к3 своя сборка команды — срок ожидания машины тот же, что у к1/к4."""
    komandy = []
    kt = KT.Kontekst(papka_progona=str(tmp_path), versiya_koda='t', dop={'zapusk': lambda cmd, log, env, cwd: (komandy.append(cmd), 0)[1]})
    G._drajver(kt, str(tmp_path), 's', ['--model', 'x'], [], 1.0, str(tmp_path / 'out'))
    assert komandy[0][komandy[0].index('--node-wait-min') + 1] == '30'


def test_disk_polon_na_shvah_k3_ne_krasim(tmp_path, disk_polon):
    """Отказ на прорезке швов читался как «не резали» (тот же код 3) — и неразрезанная форма уходила в платную покраску."""
    hy = tmp_path / 'formy-hy'
    hy.mkdir()
    (hy / '1_11-1024-42-0.glb').write_bytes(b'f')
    komandy = []

    def zapusk(cmd, log, env, cwd):
        komandy.append(list(cmd))
        if cmd[1].endswith('shape_align.py'):
            open(cmd[cmd.index('--out') + 1], 'wb').write(b'a')
            open(cmd[cmd.index('--pose') + 1], 'w').write(json.dumps({'R': [[1, 0, 0], [0, 1, 0], [0, 0, 1]]}))
            return 0
        return G.G.zapusk_po_umolchaniyu(cmd, log, env, cwd)

    kontekst, sost = _k3_na_diske(tmp_path, k3_formy_hy=str(hy), zapusk=zapusk)
    r = RUN._vyzvat_paket(G.run_paket, sost, kontekst)['1:11']
    _zhdet(r)
    assert 'fasad_shvy.py не запускался' in r.prichina
    assert [os.path.basename(c[1]) for c in komandy] == ['shape_align.py', 'fasad_shvy.py'], 'в покраску не пошли'


def test_proporcii_vidny_i_kamera_ne_uezzhaet_vverh(tmp_path):
    """Низкий длинный предмет, снятый спереди: при взгляде сверху он выше — это разные силуэты, и камера должна остаться спереди."""
    P, _ = Z._libs()
    V, F = P._box(np.array((2.0, 0.5, 0.9)))
    V = V - (V.min(0) + V.max(0)) / 2
    rgba = str(tmp_path / 'foto.png')
    _foto(rgba, V, F, 0, 0)
    foto = Z.maska_foto(rgba)
    assert Z.iou_speredi(V, F, foto) > 0.95
    assert Z.iou_speredi(V @ Z.povorot(0, 23).T, F, foto) < 0.8               # растянутые в квадрат эти два совпадали
    iou, az, el = Z.najti_kameru(V, F, foto)
    assert iou > 0.95 and abs(el) <= 2 and abs(az) <= 3, (iou, az, el)


def test_dva_k_odnomu_i_odin_k_odnomu_raznye_siluety():
    """Прямоугольник 2:1 против квадрата: при растяжке рамки в квадрат они совпадали полностью."""
    a, b = np.zeros((300, 300), bool), np.zeros((300, 300), bool)
    a[50:150, 20:220] = True
    b[50:150, 20:120] = True
    x, y = Z._ramka(a), Z._ramka(b)
    assert (x & y).sum() / (x | y).sum() < 0.9


def test_novaya_merka_peremeryaet_kesh_no_kameru_ne_perepisyvaet(tmp_path, monkeypatch):
    """Кэш с тем же списком углов, но без поля `merka` (рамка растягивалась): перемеряем один раз, записанные az/el остаются."""
    forma = str(tmp_path / 'f.glb')
    (tmp_path / 'f.glb.poza.json').write_text(json.dumps({'az': 0, 'el': 23, 'iou': 0.98, 'fov_kadra': 0.1, 'iou_bez_perspektivy': 0.98,
                                                          'fov_spisok': list(Z._pr()['poza_fov_kadra'])}), encoding='utf-8')
    monkeypatch.setattr(Z, 'poza_foto', lambda g, r: {'iou': 0.97, 'fov_kadra': 0.1, 'godna': True, 'az': -1, 'el': 0})
    assert Z.peremerit(forma, 'foto.png') is None
    poza = json.loads((tmp_path / 'f.glb.poza.json').read_text(encoding='utf-8'))
    assert (poza['az'], poza['el'], poza['iou'], poza['merka']) == (0, 23, 0.98, Z.MERKA)
    assert (poza['peremerena']['az'], poza['peremerena']['el']) == (-1, 0)


@pytest.mark.parametrize('az, el', [(55, 8), (10, 34)])
def test_upjorlis_v_kraj_setki_ischem_shire(tmp_path, az, el):
    """Снято сбоку или сверху — дальше обычной сетки (±32°, −8…24°): камера находится там, где снято, а не у края."""
    V, F = _telo()
    rgba = str(tmp_path / 'foto.png')
    _foto(rgba, V, F, az, el)
    iou, a, e = Z.najti_kameru(V, F, Z.maska_foto(rgba))
    assert iou > 0.95 and abs(a - az) <= 3 and abs(e - el) <= 3, (iou, a, e)


def test_zerkalo_po_konturu_ne_razlichit(tmp_path):
    """Коробка без деталей: силуэты при повороте az и −az одинаковы — угол не считаем решённым, пишем оба и зовём глаз."""
    from tools.scout.konveyer import stranica as S
    P, _ = Z._libs()
    V, F = P._box(np.array((1.0, 1.6, 0.5)))
    V = V - (V.min(0) + V.max(0)) / 2
    forma, rgba = str(tmp_path / "rovno.glb"), str(tmp_path / "foto.png")
    P._glb(forma, V, F)
    _foto(rgba, V, F, 20, 0)                                                     # прямо сбоку-спереди, без наклона: два поворота — один силуэт
    poza = Z.pod_kameru(forma, rgba, str(tmp_path / "kamera.glb"))
    a, b = (u["az"] for u in poza["zerkalo_ugly"])
    assert poza.get("zerkalo") == "?" and abs(a) > 5 and abs(a + b) <= 3 and a == poza["az"], poza
    assert Z.poza_foto(forma, rgba)["zerkalo"] == "?"
    chisla, brak = G._porog(str(tmp_path / "kamera.glb"))
    assert brak is None and "зеркало?" in chisla["zerkalo"]                      # не брак и не стоп: смотрит человек
    assert "Глаз: зеркало?" in S.stroka_sovmeshcheniya({"shagi": [{"imya": "gen", "chisla": chisla}]})


def test_zerkalo_ne_krichit_gde_storony_raznye_i_speredi(tmp_path):
    V, F = _telo()
    rgba = str(tmp_path / "foto.png")
    _foto(rgba, V, F, -16, 8)
    foto = Z.maska_foto(rgba)
    iou, az, el = Z.najti_kameru(V, F, foto)
    fov = Z._pr()["poza_fov_uzla"]
    assert Z.zerkalo(V, F, foto, iou, az, el, fov) == (iou, az, el, {})         # полка слева: с другой стороны силуэт другой
    assert Z.zerkalo(V, F, foto, iou, 4, el, fov) == (iou, 4, el, {})           # почти спереди: зеркалить нечего
    plohoj = Z._vokrug(V, F, foto, None, -az, el)
    luchshij = Z.zerkalo(V, F, foto, plohoj[0], plohoj[1], plohoj[2], fov)
    assert luchshij[1] < -5 and luchshij[0] > plohoj[0] and luchshij[3] == {}    # пришли не с той стороны: берём лучший и без отметки


def test_iz_dvuh_zerkalnyh_uglov_beretsya_luchshij(tmp_path, monkeypatch):
    """Обувница 112923:…275262: грубый перебор выбрал отражённый угол, а зеркальный совпадает лучше, хоть и меньше чем на 0,01 — берём его и всё равно зовём глаз."""
    P, _ = Z._libs()
    V1, F1 = P._box(np.array((1.0, 1.6, 0.5)))
    V2, F2 = P._box(np.array((0.04, 0.4, 0.3)))                                  # мелкая деталь сбоку: стороны почти, но не совсем одинаковы
    V = np.vstack([V1 - (V1.min(0) + V1.max(0)) / 2, V2 - (V2.min(0) + V2.max(0)) / 2 + np.array((-0.52, 0, 0))])
    F = np.vstack([F1, F2 + len(V1)])
    forma, rgba = str(tmp_path / "rovno.glb"), str(tmp_path / "foto.png")
    P._glb(forma, V, F)
    _foto(rgba, V, F, 18, 0)
    foto = Z.maska_foto(rgba)
    huzhe = Z._vokrug(V, F, foto, None, -18, 0)
    uzel = Z._pr()["poza_fov_uzla"]
    monkeypatch.setattr(Z, "_ocenit", lambda *_: (huzhe[0], huzhe[1], huzhe[2], uzel, huzhe[0], False))
    poza = Z.pod_kameru(forma, rgba, str(tmp_path / "kamera.glb"))
    vzyat, drugoj = poza["zerkalo_ugly"]
    assert poza["az"] > 5 and poza["iou"] > round(huzhe[0], 4) and poza["iou_bez_perspektivy"] == poza["iou"], poza
    assert poza["zerkalo"] == "?" and (vzyat["az"], vzyat["el"]) == (poza["az"], poza["el"]) and drugoj["az"] == huzhe[1] < -5, poza
    assert vzyat["iou"] > drugoj["iou"] and vzyat["iou"] - drugoj["iou"] < Z._pr()["poza_zerkalo_raznica"]
    with open(str(tmp_path / "kamera.glb") + ".poza.json", encoding="utf-8") as f:
        assert json.load(f)["az"] == poza["az"]


def test_zapisannaya_kamera_ne_menyaetsya_i_vhod_platnogo_shaga_tot_zhe(tmp_path, monkeypatch):
    """Условие вливания (ответ советника 21): у товара с записанным .poza.json новая мерка не меняет az/el — по ним разворачивают покрашенное, — и вход gen тот же."""
    P, _ = Z._libs()
    V, F = _telo()
    forma, rgba, rovnaya = str(tmp_path / "kamera.glb"), str(tmp_path / "foto.png"), str(tmp_path / "rovno.glb")
    P._glb(rovnaya, V, F)
    _foto(rgba, V, F, -16, 8)
    bylo = Z.pod_kameru(rovnaya, rgba, forma)
    staraya = {k: v for k, v in bylo.items() if k != "merka"}                     # запись до этой мерки
    with open(forma + ".poza.json", "w", encoding="utf-8") as f:
        json.dump(staraya, f)
    kontekst = KT.Kontekst(papka_progona=str(tmp_path), potolok=1.0, dop={})
    tovar = KT.Tovar("1:11", str(tmp_path), {"rgba": rgba})
    cfg = RUN.zagruzit_konfig(os.path.join(os.path.dirname(os.path.abspath(G.__file__)), "shagi-k3.json"))
    vhod = lambda: (G.vneshnij_vhod(tovar, kontekst), RUN.vhod_shaga("gen", cfg["shagi"]["gen"], "v", tovar, G.vneshnij_vhod, kontekst, bez_koda=True))
    do = vhod()
    monkeypatch.setattr(Z, "poza_foto", lambda g, r: {"iou": 0.99, "fov_kadra": 0.1, "godna": True, "az": 16, "el": 30, "zerkalo": "?", "zerkalo_ugly": []})
    assert G._po_staroj_merke({"forma": forma, "rgba": rgba}) is None
    stalo = json.loads((tmp_path / "kamera.glb.poza.json").read_text(encoding="utf-8"))
    assert {k: stalo[k] for k in staraya} == staraya and stalo["peremerena"]["az"] == 16
    chisla = G._porog(forma)[0]
    assert (chisla["azimut_kamery"], chisla["vysota_kamery"]) == (bylo["az"], bylo["el"]) and "zerkalo" not in chisla
    r = Z.v_komnatu(forma, forma, str(tmp_path / "komnata.glb"))
    assert r["ok"] and (r["az"], r["el"]) == (bylo["az"], bylo["el"]), r
    assert vhod() == do


@pytest.mark.parametrize('svodka,zhdet', [
    (None, True),                                                                        # драйвер сняли — сводки нет
    ({'stopped_by': 'no_machine', 'by_sku': {'1:11': {'status': 'not_run'}}}, True),       # машину не дали, задание не запускалось
    ({'stopped_by': 'done', 'by_sku': {'1:11': {'status': 'not_run'}}}, True),
    ({'stopped_by': 'done', 'by_sku': {'1:11': {'status': 'failed', 'fail_class': 'uvatlas'}}}, False),   # задание на машине упало — отказ товара
])
def test_kraska_bez_mashiny_zhdet_a_ne_brak(tmp_path, monkeypatch, svodka, zhdet):
    def zapusk(cmd, log, env, cwd):
        if '--stop-only' not in cmd and svodka is not None:
            out = cmd[cmd.index('--out') + 1]
            os.makedirs(out, exist_ok=True)
            with open(os.path.join(out, 'summary-trial-x.json'), 'w', encoding='utf-8') as f:
                json.dump(svodka, f)
        return 0

    vyr = tmp_path / 'vyr'
    vyr.mkdir()
    (vyr / 'inputs.json').write_text(json.dumps({'1:11': {'role': 'tumba'}}), encoding='utf-8')
    forma = tmp_path / '1_11-1024-43-0.clean.glb'
    forma.write_bytes(b'f')
    (tmp_path / (forma.name + '.poza.json')).write_text(json.dumps({'az': -18, 'el': 7, **Z._verdikt(0.95, 0.1, 0.95, False)}), encoding='utf-8')
    kontekst = types.SimpleNamespace(dop={'zapusk': zapusk, 'k3_forma': {'1:11': str(forma)}, 'vyrezki': str(vyr)}, papka_progona=str(tmp_path / 'progon'), ostatok=lambda: 1.0)
    r = G.run_paket([_fake_tovar(tmp_path, '1:11')], kontekst)['1:11']
    r.proverit()
    if zhdet:
        assert r.status == 'ne_provereno' and 'ждёт ресурса' in r.prichina and not r.vyhod
    else:
        assert r.status == 'ne_provereno' and 'ждёт покраски' in r.prichina and '(uvatlas)' in r.prichina and not r.vyhod


def test_kraska_bez_modeli_platim_ne_bolshe_dvuh_raz(tmp_path, monkeypatch):
    zapuski = []

    def zapusk(cmd, log, env, cwd):
        if '--stop-only' not in cmd:
            zapuski.append(cmd)
            out = cmd[cmd.index('--out') + 1]
            os.makedirs(out, exist_ok=True)
            with open(os.path.join(out, 'summary-trial-x.json'), 'w', encoding='utf-8') as f:
                json.dump({'stopped_by': 'done', 'by_sku': {'1:11': {'status': 'done'}}}, f)
        return 0

    vyr = tmp_path / 'vyr'
    vyr.mkdir()
    (vyr / 'inputs.json').write_text(json.dumps({'1:11': {'role': 'tumba'}}), encoding='utf-8')
    forma = tmp_path / '1_11-1024-43-0.clean.glb'
    forma.write_bytes(b'f')
    (tmp_path / (forma.name + '.poza.json')).write_text(json.dumps({'az': -18, 'el': 7, **Z._verdikt(0.95, 0.1, 0.95, False)}), encoding='utf-8')
    dop = {'zapusk': zapusk, 'k3_forma': {'1:11': str(forma)}, 'vyrezki': str(vyr)}
    kontekst = types.SimpleNamespace(dop=dop, papka_progona=str(tmp_path / 'progon'), ostatok=lambda: 1.0)
    tovar = _fake_tovar(tmp_path, '1:11')

    def raz():
        r = G.run_paket([tovar], kontekst)['1:11']
        r.proverit()
        assert r.status == 'ne_provereno' and 'ждёт покраски' in r.prichina
        return r

    assert [raz().chisla['bez_kraski_raz'] for _ in range(4)] == [1, 2, 2, 2] and len(zapuski) == 2
    assert 'k3_krasit_snova' in raz().prichina
    dop['k3_krasit_snova'] = {'1:11': '15.12'}
    assert [raz().chisla['bez_kraski_raz'] for _ in range(3)] == [1, 2, 2] and len(zapuski) == 4
    del dop['k3_krasit_snova']                                             # убранный ключ не повод платить снова
    assert raz().chisla['bez_kraski_raz'] == 2 and len(zapuski) == 4


def test_zapusk_ne_pustili_schet_mashin_ne_rastet(tmp_path, monkeypatch):
    """Код 75 (слот, диск): команду не пустили, машину не заказывали — счёт «машин не было» не растёт и не сбрасывается (otvet-35 п.1)."""
    vyr = tmp_path / 'vyr'
    vyr.mkdir()
    (vyr / 'inputs.json').write_text(json.dumps({'1:11': {'role': 'tumba'}}), encoding='utf-8')
    forma = tmp_path / '1_11-1024-43-0.clean.glb'
    forma.write_bytes(b'f')
    (tmp_path / (forma.name + '.poza.json')).write_text(json.dumps({'az': -18, 'el': 7, **Z._verdikt(0.95, 0.1, 0.95, False)}), encoding='utf-8')
    pustit = [False]
    otkazat = 'import os, sys; open(os.environ["HEAVY_SLOT_OTKAZ"], "w").write("слот занят"); sys.exit(75)'

    def zapusk(cmd, log, env, cwd):
        if '--stop-only' in cmd or pustit[0]:                          # пустили, но сводки нет — машину не дали
            return 0
        return G.PM.zapustit([sys.executable, '-c', otkazat, *cmd]).returncode

    monkeypatch.setattr(G.PM, 'OTKAZY', [])
    kontekst = types.SimpleNamespace(dop={'zapusk': zapusk, 'k3_forma': {'1:11': str(forma)}, 'vyrezki': str(vyr)}, papka_progona=str(tmp_path / 'progon'), ostatok=lambda: 1.0)
    tovar = _fake_tovar(tmp_path, '1:11')
    chas = [0.0]
    monkeypatch.setattr(G, 'time', types.SimpleNamespace(time=lambda: 1_700_000_000 + chas[0] * 3600))
    nado = [(0, False, 0), (2, False, 0), (4, False, 0), (5, True, 1), (9, False, 1), (10, True, 2)]     # (час, пустили, счёт)
    s = []
    for n, (h, da, raz) in enumerate(nado):
        chas[0], pustit[0] = h, da
        r = G.run_paket([tovar], kontekst)['1:11']
        r.proverit()
        assert (r.status, r.chisla['zhdet_raz']) == ('ne_provereno', raz), (n, r.prichina)
        assert 'ждёт ресурса' in r.prichina and ('слот занят' in r.prichina) == (not da)
        s.append(r.chisla['zhdet_s'])
        pas = G.P.Pasport.otkryt(tovar.papka, tovar.nomer)
        pas.zapisat_shag('gen', r, f'vhod-{n}', ['gen'])
        pas.zapisat()
    assert s[3] == 1_700_000_000 + 5 * 3600 and s[3:] == [s[3]] * 3            # начало ожидания — первый настоящий отказ машины


@pytest.mark.parametrize('chasy,itogi', [
    ((0, 0.5, 1), ('ne_provereno',) * 3),                              # три прогона за час — машин не было недолго
    ((0, 1.5, 3), ('ne_provereno', 'ne_provereno', 'ne_proshla')),    # три за 3 ч — «не дошёл»
    ((0, 4), ('ne_provereno',) * 2),                                    # долго, но только два раза
])
def test_zhdet_resursa_ne_beskonechno(tmp_path, monkeypatch, chasy, itogi):
    vyr = tmp_path / 'vyr'
    vyr.mkdir()
    (vyr / 'inputs.json').write_text(json.dumps({'1:11': {'role': 'tumba'}}), encoding='utf-8')
    forma = tmp_path / '1_11-1024-43-0.clean.glb'
    forma.write_bytes(b'f')
    (tmp_path / (forma.name + '.poza.json')).write_text(json.dumps({'az': -18, 'el': 7, **Z._verdikt(0.95, 0.1, 0.95, False)}), encoding='utf-8')
    kontekst = types.SimpleNamespace(dop={'zapusk': lambda *a: 0, 'k3_forma': {'1:11': str(forma)}, 'vyrezki': str(vyr)}, papka_progona=str(tmp_path / 'progon'), ostatok=lambda: 1.0)
    tovar = _fake_tovar(tmp_path, '1:11')
    chas = [0.0]
    monkeypatch.setattr(G, 'time', types.SimpleNamespace(time=lambda: 1_700_000_000 + chas[0] * 3600))

    def progon(metka):
        r = G.run_paket([tovar], kontekst)['1:11']
        r.proverit()
        pas = G.P.Pasport.otkryt(tovar.papka, tovar.nomer)              # как это делает run.py: ответ шага — в паспорт
        pas.zapisat_shag('gen', r, metka, ['gen'])
        pas.zapisat()
        return r

    for n, (h, status) in enumerate(zip(chasy, itogi), 1):
        chas[0] = h
        r = progon(f'vhod-{n}')
        assert (r.status, r.chisla['zhdet_raz']) == (status, n)
    if itogi[-1] != 'ne_proshla':
        return
    assert 'не дошёл: машин не было' in r.prichina and 'k3_zhdat_snova' in r.prichina
    assert 'не удалять' in r.prichina and 'не удалять' in G.vneshnij_vhod.__doc__
    bylo = G.vneshnij_vhod(tovar, kontekst)
    kontekst.dop['k3_zhdat_snova'] = {'1:11': '14.12'}                 # вернуть: вход шага этого товара меняется, счёт — заново
    assert G.vneshnij_vhod(tovar, kontekst) == {**bylo, 'snova': '14.12'}
    r = progon('vhod-snova')
    assert (r.status, r.chisla['zhdet_raz']) == ('ne_provereno', 1)

    from tools.scout.konveyer import stranica_konvejerov as ST           # на странице — не брак и отдельной строкой
    pochemu = ST.ne_doshel_slovami('не дошёл: машин не было: 3 раз подряд за 3 ч; модель без краски')
    assert pochemu.startswith(ST.BEZ_MASHIN)
    s = ST.schet_spiska(['1'], {'1': {'versii': {'a': {'vid': '?', 'pochemu': pochemu, 'sha': 'a', 'kogda': 1, 'odobrena': False, 'src': 'm.glb'}}}})
    assert (s['bez_mashin'], s['proverka'], s['brak']) == (1, 0, 0)
    assert '❗ не дошёл: машин не было 1' in ST.stroka_scheta('k5', s, 1)


def test_k3_otkaz_drajvera_ne_zhdet_mashinu_i_ne_stoit_deneg(tmp_path, monkeypatch):
    """Товар, не взятый драйвером в пачку, — отказ с причиной: ни формы, ни «ждёт машину», ни доли денег; соседу достаётся весь расход."""
    def drajver(kontekst, root, suf, klyuchi, tovary, potolok, out, clore=False):
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, 'otkazy-hunyuan21-x.json'), 'w', encoding='utf-8') as f:
            json.dump({'d:1': 'вход формы без актуальной метки происхождения'}, f, ensure_ascii=False)
        return 0.2
    monkeypatch.setattr(G, '_drajver', drajver)
    monkeypatch.setattr(G, '_gotovaya_forma_hy', lambda *a: None)
    monkeypatch.setattr(G, '_stage', lambda *a: str(tmp_path))
    xs = [{'nomer': n, 'k': n.replace(':', '_'), 'seed': 42, 'var': 'fit', 'dollary': 0.0} for n in ('d:1', 'd:2')]
    G._formy_hy(types.SimpleNamespace(dop={}, papka_progona=str(tmp_path / 'progon')), xs, 1.0)
    assert xs[0]['otkaz_drajvera'].startswith('вход формы') and xs[0]['dollary'] == 0 and abs(xs[1]['dollary'] - 0.2) < 1e-9, xs
    r = G._otkaz_drajvera(xs[0])
    assert r.status == 'ne_provereno' and r.chisla['prichina_kod'] == 'otkaz_drajvera' and r.dollary == 0


# ---------- допуск края у тонкого каркаса (стул, кресло; директор 21.12, паспорт типов P-034) ----------
def test_dopusk_kraya_proshchaet_sdvig_tonkoj_nozhki():
    """Ножка в 3 px, сдвинутая на 2 px, съедает совпадение; с допуском края та же форма совпадает, одинаковые силуэты — 1."""
    a = np.zeros((192, 192), bool)
    a[20:90, 40:150] = True
    b = a.copy()
    for x in (45, 140):
        a[90:180, x:x + 3] = True
        b[90:180, x + 2:x + 5] = True
    prostoj = float((a & b).sum() / (a | b).sum())
    assert Z.iou_s_dopuskom(a, b, 0.015) > prostoj
    assert Z.iou_s_dopuskom(a, a, 0.015) == 1.0


def test_dopusk_kraya_tolko_rolyam_iz_pravila():
    assert Z.dopusk_kraya("стул") > 0 and Z.dopusk_kraya(" Кресло ") > 0
    assert Z.dopusk_kraya("тумба прикроватная") == 0 and Z.dopusk_kraya("") == 0 and Z.dopusk_kraya(None) == 0


@pytest.mark.parametrize("iou, dopusk, rol, brak", [
    (0.85, 0.92, "стул", False),                  # тонкий каркас: с допуском прошёл — красим
    (0.85, 0.88, "стул", True),                   # и с допуском ниже порога — брак, порог тот же
    (0.85, 0.95, "тумба прикроватная", True),     # роль вне правила: допуск не действует (нет задней стенки и т. п. — брак)
    (0.85, None, "", True),                       # допуска не считали — как раньше
    (0.93, None, "", False),                      # прошедшие и без допуска — не хуже
])
def test_vorota_s_dopuskom_kraya(tmp_path, iou, dopusk, rol, brak):
    forma = str(tmp_path / "f.glb")
    poza = {"az": 0, "el": 0, **Z._verdikt(iou, 0.1, iou, False)}
    if dopusk is not None:
        poza.update(iou_dopusk=dopusk, dopusk_dolya=0.015, dopusk_rol=rol)
    with open(forma + ".poza.json", "w", encoding="utf-8") as f:
        json.dump(poza, f)
    chisla, otkaz = G._porog(forma)
    assert (otkaz is not None) == brak, (chisla, otkaz)
    if otkaz is not None:
        assert otkaz.status == "ne_proshla" and "совмещение формы с фото" in otkaz.prichina
    if dopusk is not None and not brak:
        assert chisla["iou_s_dopuskom"] == dopusk and "тонкий каркас" in chisla["dopusk_proshel"]


def test_dopusk_pishetsya_raz_i_kameru_ne_trogaet(tmp_path, monkeypatch):
    """Допуск считается по форме под камерой один раз и дописывается в .poza.json; az/el/iou — как были (по ним разворачивают покрашенное)."""
    P, _ = Z._libs()
    V, F = _telo()
    rovnaya, rgba, forma = str(tmp_path / "rovno.glb"), str(tmp_path / "foto.png"), str(tmp_path / "kamera.glb")
    P._glb(rovnaya, V, F)
    _foto(rgba, V, F, -16, 8)
    Z.pod_kameru(rovnaya, rgba, forma)
    assert Z.iou_dopusk(forma, rgba, "стул") is None                            # мерка и так прошла — не считаем
    with open(forma + ".poza.json", encoding="utf-8") as f:
        poza = json.load(f)
    poza["iou"] = 0.8
    with open(forma + ".poza.json", "w", encoding="utf-8") as f:
        json.dump(poza, f)
    assert Z.iou_dopusk(forma, rgba, "тумба прикроватная") is None             # роль вне правила
    val = Z.iou_dopusk(forma, rgba, "стул")
    stalo = json.loads((tmp_path / "kamera.glb.poza.json").read_text(encoding="utf-8"))
    assert val > 0.9 and stalo["iou_dopusk"] == val and stalo["dopusk_rol"] == "стул"
    assert {k: stalo[k] for k in poza} == poza                                  # прежние поля, камера в том числе, не тронуты
    monkeypatch.setattr(Z, "chitat", lambda *_: (_ for _ in ()).throw(AssertionError("второй раз не считаем")))
    assert Z.iou_dopusk(forma, rgba, "стул") == val


def test_sboj_dopuska_ne_ronyaet_tovar(tmp_path, monkeypatch):
    monkeypatch.setattr(Z, "iou_dopusk", lambda *_: 1 / 0)
    kontekst = types.SimpleNamespace(dop={"kartochki": {"1:11": {"role": "стул"}}})
    x = {"forma": str(tmp_path / "f.glb"), "rgba": "", "tovar": KT.Tovar("1:11", str(tmp_path), {}), "var": "fit"}
    assert G._dopusk(kontekst, x) is None
