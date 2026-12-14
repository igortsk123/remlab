"""Позы для входа mv сами (T-20261212-pozy): геометрия, проверка согласия по маскам, запасной путь по силуэту, сборка входа, шаг put — без сети, torch и денег.

Сцена теста — ящик 1,55 × 1 × 0,36 (ширина × высота × глубина). Маски кадров — силуэты этого ящика с заданных углов; «VGGT» — подставная функция, которая
отдаёт повороты и облако так, как их отдаёт настоящий `pozy_vggt.py` (массивы R, fov, pts, conf, kv).
Нужны numpy и pillow: в CI — в задании с этими пакетами (не в общем `konveyer/tests` без них).
    python3 tools/scout/konveyer/tests/test_pozy.py          (или pytest)"""
import json
import os
import types
import time
import threading
import sys
import tempfile
import shutil
import atexit

import pytest

np = pytest.importorskip('numpy')                     # в общем job конвейера (только pytest) пропускается; считается в job с numpy/pillow (ci.yml, рядом с test_kodom)
pytest.importorskip('PIL')
from PIL import Image  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_pozy')

from tools.scout.konveyer import pozy as P  # noqa: E402
from tools.scout.konveyer import pozy_geom as G  # noqa: E402
from tools.scout.konveyer import pozy_vggt as V  # noqa: E402
import views_gate as VG  # noqa: E402

TMP = tempfile.mkdtemp(prefix='pozy-t-')
atexit.register(shutil.rmtree, TMP, ignore_errors=True)
RUL = P.pravila()
D_FOV = 30.0


def _poverkhnost(centre, half, n, rng):
    face = rng.integers(0, 6, n)
    p = rng.uniform(-1, 1, (n, 3)) * half
    ax = face % 3
    p[np.arange(n), ax] = np.where(face < 3, 1, -1) * half[ax]
    return p + centre


def yashchik(n=150000, seed=1):
    """Несимметричный «диван» в системе кадра 0 (OpenCV: x вправо, y вниз, z вперёд): сиденье 1,55 × 1 × 0,36 и спинка сзади слева (иначе ящик одинаков со всех сторон
    и неверная камера не видна по силуэту)."""
    rng = np.random.default_rng(seed)
    a = _poverkhnost(np.zeros(3), np.array([0.775, 0.5, 0.18]), n * 3 // 4, rng)
    b = _poverkhnost(np.array([-0.4, -0.8, 0.1]), np.array([0.375, 0.3, 0.08]), n // 4, rng)
    return np.concatenate([a, b])


def scena(papka, angles, el=10.0):
    """PNG RGBA кадров (силуэт ящика камерой az, el) + подставной ответ VGGT. → (views, vggt, poses)"""
    X = yashchik()
    world = G.normalize_cloud(X)
    d = G.d_from_fov(D_FOV)
    views, Rs, poses = [], [], []
    for i, az in enumerate(angles):
        B = G.cam(az, 0.0 if i == 0 else el)                    # кадр 0 — начало отсчёта (у VGGT его поворот единичный): az 0, el 0
        sil = G.silhouette(world, B, d)
        im = np.zeros((384, 384, 4), np.uint8)
        big = np.asarray(Image.fromarray((sil * 255).astype(np.uint8)).resize((384, 384), Image.NEAREST)) > 0
        im[big] = (180, 60, 60, 255)
        path = os.path.join(papka, f'v{i}.png')
        Image.fromarray(im, 'RGBA').save(path)
        views.append({'view': f'v{i}.png', 'path': path})
        poses.append(B)
        Q = G.S @ G.B0.T @ B @ G.S                               # Q0 = I → R_i = Q_iᵀ
        Rs.append(Q.T)
    return views, stub(views, X, Rs), poses


def stub(views, X, Rs):
    S_ = len(views)
    pts = np.zeros((S_, V.SZ, V.SZ, 3), np.float32)
    kv = np.zeros((S_, V.SZ, V.SZ), bool)
    for i, v in enumerate(views):
        _, m = V.kvadrat(v['path'])
        idx = np.flatnonzero(m)[:len(X)]                           # у настоящего VGGT точка есть в каждом пикселе; здесь — в первых len(X) пикселях маски
        pts.reshape(S_, -1, 3)[i, idx] = X[:len(idx)]
        flat = np.zeros(V.SZ * V.SZ, bool)
        flat[idx] = True
        kv[i] = flat.reshape(V.SZ, V.SZ)
    return {'R': np.stack(Rs), 'fov': np.full(S_, D_FOV), 'pts': pts, 'conf': np.ones((S_, V.SZ, V.SZ), np.float32), 'kv': kv}


def papka(name):
    p = os.path.join(TMP, name)
    os.makedirs(p, exist_ok=True)
    return p


def sverka_pose():
    return None


def test_rel_pose_obratno():
    for az, el in ((0, 0), (40, 10), (-70, 25), (120, 5)):
        B = G.cam(az, el)
        R = (G.S @ G.B0.T @ B @ G.S).T
        assert np.allclose(G.rel_pose(np.eye(3), R), B, atol=1e-9), (az, el)


def test_az_el_krug():
    for az, el in ((0, 0), (33, 12), (-90, 20), (170, -5)):
        a, e = G.az_el(G.cam(az, el))
        assert abs(a - az) < 1e-6 and abs(e - el) < 1e-6


def test_vggt_tri_kadra_vse_vzyaty_i_vhod_mv_sobran():
    pp = papka('tri')
    views, vg, _ = scena(pp, [0, 40, 100])
    mv = papka('tri-mv')
    cut = os.path.join(pp, 'cut.rgba.png')
    Image.new('RGBA', (64, 64), (1, 2, 3, 255)).save(cut)
    r = P.posty('112923:1', views, cut, {'role': 'диван', 'name': 'т'}, mv, RUL, zapusk=lambda paths, rr: vg)
    assert r['status'] == 'ok' and r['istochnik'] == 'vggt', r
    assert [v['vzyat'] for v in r['vidy']] == [True] * 3 and min(v['iou'] for v in r['vidy']) >= RUL['iou_min'], r['vidy']
    dst = os.path.join(mv, '112923_1.rgba.png')
    assert r['vhod'] == dst and os.path.isfile(dst)
    assert VG.job_photos('112923:1', mv)[0] == 3                                   # ворота считают три разных вида в задании
    row = json.load(open(os.path.join(mv, 'inputs.json'), encoding='utf-8'))['112923:1']
    assert row['input_png_sha256'] == G.sha(open(dst, 'rb').read()) and row['role'] == 'диван'      # метка происхождения совпала с файлом
    meta = json.load(open(os.path.join(mv, 'set', '112923_1', 'transforms.json')))
    assert len(meta['frames']) == 3 and meta['frames'][0]['file_path'].startswith('view00_')


def test_vggt_plokhoj_kadr_otbrasyvaetsya():
    pp = papka('plokhoj')
    views, vg, poses = scena(pp, [0, 40, 100])
    bad = (G.S @ G.B0.T @ G.cam(-80, 10) @ G.S).T                                   # камера третьего кадра «сошла с ума»
    vg['R'][2] = bad
    cut = os.path.join(pp, 'cut.rgba.png')
    Image.new('RGBA', (8, 8), (1, 2, 3, 255)).save(cut)
    r = P.posty('112923:2', views, cut, {}, papka('plokhoj-mv'), RUL, zapusk=lambda paths, rr: vg)
    assert r['status'] == 'ok', r
    assert [v['vzyat'] for v in r['vidy']] == [True, True, False] and 'IoU' in r['vidy'][2]['prichina'], r['vidy']
    assert VG.job_photos('112923:2', papka('plokhoj-mv'))[0] == 2


def test_vggt_ne_soshlos_net_vhoda_prichina():
    pp = papka('nesoshlos')
    views, vg, _ = scena(pp, [0, 40])
    vg['R'][1] = (G.S @ G.B0.T @ G.cam(-100, 10) @ G.S).T
    cut = os.path.join(pp, 'cut.rgba.png')
    Image.new('RGBA', (8, 8), (1, 2, 3, 255)).save(cut)
    mv = papka('nesoshlos-mv')
    r = P.posty('112923:3', views, cut, {}, mv, RUL, zapusk=lambda paths, rr: vg)
    assert r['status'] == 'ne_poschitano' and 'VGGT: годных кадров 1' in r['prichina'] and not os.path.exists(os.path.join(mv, '112923_3.rgba.png')), r


def test_sboj_vggt_ne_padenie():
    pp = papka('sboj')
    views, _, _ = scena(pp, [0, 40])

    def upal(paths, rr):
        raise RuntimeError('нет весов')
    r = P.posty('112923:4', views, os.path.join(pp, 'v0.png'), {}, papka('sboj-mv'), RUL, zapusk=upal)
    assert r['status'] == 'ne_poschitano' and 'VGGT не отработал: RuntimeError' in r['prichina'] and 'готовой формы для запасного пути нет' in r['prichina'], r


def test_odin_kadr_pozy_ne_nuzhny():
    pp = papka('odin')
    views, vg, _ = scena(pp, [0])
    r = P.posty('112923:5', views, os.path.join(pp, 'v0.png'), {}, papka('odin-mv'), RUL, zapusk=lambda p, rr: vg)
    assert r['status'] == 'ne_poschitano' and '< 2' in r['prichina']


def test_poisk_silueta_nahodit_ugol():                                              # запасной путь: силуэт готовой формы
    world = G.normalize_cloud(yashchik())
    d = G.d_from_fov(D_FOV)
    for az, el in ((40, 10), (-60, 18)):
        mask = G.norm_mask(G.silhouette(world, G.cam(az, el, 10.0), d))
        a, e, v = P.poisk_silueta(world, mask, d, 10.0)
        assert v >= 0.95 and abs(a - az) <= 4 and abs(e - el) <= 4, (az, el, a, e, v)


def _glb(path):
    """Ящик сцены как GLB (Y вверх, перёд +Z) — обратный переход к тому, что делает `etalon`."""
    trimesh = pytest.importorskip('trimesh')
    rng = np.random.default_rng(1)
    chasti = [(np.zeros(3), np.array([0.775, 0.5, 0.18])), (np.array([-0.4, -0.8, 0.1]), np.array([0.375, 0.3, 0.08]))]
    mir = G.normalize_cloud(np.concatenate([_poverkhnost(c, h, 4000, rng) for c, h in chasti]))
    X = yashchik()
    lo, hi = X.min(0), X.max(0)
    boxes = []
    for c, h in chasti:
        ugly = np.array([c + h * np.array([x, y, z]) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)])
        w = G.normalize_cloud(np.concatenate([ugly, [lo, hi]]))[:8]
        boxes.append(trimesh.PointCloud(np.stack([w[:, 0], w[:, 2], -w[:, 1]], 1)).convex_hull)
    trimesh.util.concatenate(boxes).export(path)
    return mir


def test_silyuet_formy_s_podskazkoj_vggt():
    pp = papka('forma')
    views, vg, _ = scena(pp, [0, 40])
    forma = os.path.join(pp, 'forma.glb')
    _glb(forma)
    fotos = {v['view']: G.photo(v['path']) for v in views}
    names = [v['view'] for v in views]
    verno = {'v0.png': G.cam(0, 0), 'v1.png': G.cam(40, 10)}
    rul = {**RUL, 'tilt_umolch': 0}                                               # кадры сцены сняты без наклона вертикали
    res = P.provesti_silyuetom(names, fotos, forma, rul, verno)
    assert abs(res['vidy'][1]['az'] - 40) <= 6 and res['vidy'][1]['vzyat'], res['vidy']
    chuzhoe = {'v0.png': G.cam(0, 0), 'v1.png': G.cam(-140, 10)}                 # подсказка «сзади»: искать можно только там
    res = P.provesti_silyuetom(names, fotos, forma, rul, chuzhoe)
    assert abs((res['vidy'][1]['az'] + 140 + 180) % 360 - 180) <= RUL['okno_podskazki'], res['vidy']


def test_vggt_ne_proshel_pozy_po_forme_vhod_mv_sobran():
    pp = papka('po-forme')
    views, vg, _ = scena(pp, [0, 40])
    forma = os.path.join(pp, 'forma.glb')
    _glb(forma)
    vg['pts'] = np.random.default_rng(3).uniform(-1, 1, vg['pts'].shape).astype(np.float32)      # облако VGGT негодно, повороты верные
    cut = os.path.join(pp, 'cut.rgba.png')
    Image.new('RGBA', (8, 8), (1, 2, 3, 255)).save(cut)
    mv = papka('po-forme-mv')
    r = P.posty('112923:9', views, cut, {}, mv, {**RUL, 'tilt_umolch': 0}, forma_glb=forma, zapusk=lambda paths, rr: vg)
    assert r['status'] == 'ok' and r['istochnik'] == 'silhuet', r
    assert 'VGGT: годных кадров' in r['prichina'] and os.path.isfile(os.path.join(mv, '112923_9.rgba.png')), r


def test_silyuet_formy_bez_vggt_ne_primenyaetsya():
    pp = papka('bez-vggt')
    views, _, _ = scena(pp, [0, 40])
    forma = os.path.join(pp, 'forma.glb')
    _glb(forma)

    def upal(paths, rr):
        raise RuntimeError('нет весов')
    r = P.posty('112923:6', views, os.path.join(pp, 'v0.png'), {}, papka('bez-vggt-mv'), RUL, forma_glb=forma, zapusk=upal)
    assert r['status'] == 'ne_poschitano' and 'не различает перёд и зад' in r['prichina'], r


def test_forma_dlya_poz_iz_papok():
    from tools.scout.konveyer import shag_put as SP
    a, b = papka('formy-a'), papka('formy-b')
    for p in (os.path.join(b, '112923_7-1024-42-0.glb'), os.path.join(b, '112923_70.glb')):
        with open(p, 'wb') as f:
            f.write(b'x')
    assert SP._forma_dlya_poz('112923:7', {'pozy_formy': [a, b]}) == os.path.join(b, '112923_7-1024-42-0.glb')
    assert SP._forma_dlya_poz('112923:7', {'pozy_forma': {'112923:7': '/x.glb'}, 'pozy_formy': [b]}) == '/x.glb'
    assert SP._forma_dlya_poz('112923:8', {'pozy_formy': [a, b]}) == '' and SP._forma_dlya_poz('112923:7', {}) == ''


def test_pravila_v_json_a_ne_v_kode():
    r = P.pravila()
    assert r['iou_min'] == 0.85 and r['heavy_gb'] == 4 and r['vggt_dir'].endswith('models/vggt') and not r['vggt_dir'].startswith('~')


def test_kesh_vggt_povtor_ne_gonyaet_vggt():
    pp = papka('kesh')
    views, vg, _ = scena(pp, [0, 40])
    vdir = papka('kesh-vggt-dir')
    os.makedirs(os.path.join(vdir, 'code', 'vggt'), exist_ok=True)
    r = dict(RUL, vggt_dir=vdir, kesh_dir=papka('kesh-dir'))
    paths = [v['path'] for v in views]
    f = P.kesh_put(paths, r)
    assert f.startswith(r['kesh_dir']) and f == P.kesh_put(paths, r)                 # ключ стабилен
    np.savez_compressed(f, **vg)
    got = P.zapusk_vggt(paths, r)                                                    # файл кэша есть — heavy-slot не зовётся (его в тесте нет)
    assert np.allclose(got['R'], vg['R']) and got['pts'].shape == vg['pts'].shape
    assert P.kesh_put(paths[::-1], r) != f                                           # другой набор/порядок кадров — другой ключ
    assert P.kesh_put(paths, dict(r, kesh_dir='')) == ''


def test_net_vesov_prichina_a_ne_traceback():
    r = dict(RUL, vggt_dir=os.path.join(TMP, 'net-takoj-papki'))
    with pytest.raises(RuntimeError, match='нет весов'):
        P.zapusk_vggt(['x.png'], r)


def _medlennoe_chtenie(monkeypatch, modul):
    """Чтение inputs.json тянется 0,2 с — без замка два писателя прочтут одно и то же и один затрёт другого."""
    def load(f):
        d = json.load(f)
        time.sleep(0.2)
        return d
    monkeypatch.setattr(modul, 'json', types.SimpleNamespace(load=load, loads=json.loads, dumps=json.dumps, dump=json.dump))


def _razom(*dela):
    potoki = [threading.Thread(target=d) for d in dela]
    for p in potoki:
        p.start()
    for p in potoki:
        p.join()


def test_dva_vhoda_razom_sohranyayut_obe_stroki(tmp_path, monkeypatch):
    (tmp_path / 'inputs.json').write_text('{}', encoding='utf-8')
    (tmp_path / 'cut.png').write_bytes(b'c')
    monkeypatch.setattr(P.G, 'sobrat_vhod', lambda cut, *a: (b'vhod', None))
    _medlennoe_chtenie(monkeypatch, P)
    res = {'poses': {}, 'pts': None, 'd': 1}
    pisat = lambda n: lambda: P.zapisat_vhod(n.replace(':', '_'), n, str(tmp_path / 'cut.png'), {'role': 'x'}, [], res, {}, str(tmp_path))
    _razom(pisat('1:1'), pisat('2:2'))
    assert set(json.loads((tmp_path / 'inputs.json').read_text(encoding='utf-8'))) == {'1:1', '2:2'}


if __name__ == '__main__':
    sys.exit(pytest.main([__file__, '-q', '-p', 'no:cacheprovider']))
