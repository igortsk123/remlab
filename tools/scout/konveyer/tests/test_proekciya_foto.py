"""К5.2 P3: `proekciya_foto.py` — эталон UV на тумбе-коробке с цветными метками (без нейросети) и ключ `cvet_tolko_merka_posle_proekcii`.
(нужны numpy, scipy, pillow, trimesh, opencv-python-headless):  python tools/scout/konveyer/tests/test_proekciya_foto.py

Эталон: метка на фасаде → пиксель фото → UV → тексель на СВОЕЙ грани (цвет фото = цвет метки); метки на заду и боку — W = 0, цвет задних текселей
не меняется побайтно, если группа не сдвигалась; группа со сдвигом — сдвиг и спереди, и сзади."""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.append(os.path.join(HERE, '..', '..'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_proekciya_foto')
import proekciya_foto as PF  # noqa: E402

TEX = 256
N = 8                                                    # квадов на сторону грани
RED, GREEN, BLUE = (230, 30, 30), (30, 200, 30), (30, 30, 230)
# (имя, начало, ось s, ось t, нормаль наружу): тумба 0,56 × 1,0 × 0,56
_X, _Y, _Z = 0.28, 0.5, 0.28
FACES = [
    ('front', (-_X, -_Y, _Z), (2 * _X, 0, 0), (0, 2 * _Y, 0)),
    ('back', (_X, -_Y, -_Z), (-2 * _X, 0, 0), (0, 2 * _Y, 0)),
    ('right', (_X, -_Y, _Z), (0, 0, -2 * _Z), (0, 2 * _Y, 0)),
    ('left', (-_X, -_Y, -_Z), (0, 0, 2 * _Z), (0, 2 * _Y, 0)),
    ('top', (-_X, _Y, _Z), (2 * _X, 0, 0), (0, 0, -2 * _Z)),
    ('bottom', (-_X, -_Y, -_Z), (2 * _X, 0, 0), (0, 0, 2 * _Z)),
]
BASE = {'front': (200, 190, 170), 'back': (196, 186, 166), 'right': (190, 180, 160), 'left': (190, 180, 160), 'top': (205, 195, 175), 'bottom': (180, 170, 150)}
MARKS = {'front': (RED, (0.4, 0.6, 0.6, 0.8)), 'back': (GREEN, (0.4, 0.6, 0.6, 0.8)), 'right': (BLUE, (0.4, 0.6, 0.6, 0.8))}   # (цвет, s0, s1, t0, t1)


def _cell(i):
    return (i % 3) / 3.0 + 0.02, (i // 3) / 2.0 + 0.02            # левый-верхний угол ячейки атласа (u, v_trimesh) и размер 0,29 × 0,46


def _tekstura(base=None):
    base = base or BASE
    tex = np.zeros((TEX, TEX, 3), np.uint8)
    for i, (nm, *_r) in enumerate(FACES):
        u0, v0 = _cell(i)
        x0, x1 = int(u0 * TEX), int((u0 + 0.29) * TEX)
        y1, y0 = int((1 - v0) * TEX), int((1 - v0 - 0.46) * TEX)        # trimesh при записи переворачивает v
        tex[y0:y1, x0:x1] = base[nm]
        if nm in MARKS:
            col, (s0, s1, t0, t1) = MARKS[nm]
            xa, xb = int((u0 + 0.29 * s0) * TEX), int((u0 + 0.29 * s1) * TEX)
            ya, yb = int((1 - v0 - 0.46 * t1) * TEX), int((1 - v0 - 0.46 * t0) * TEX)
            tex[ya:yb, xa:xb] = col
    return tex


def _tumba(path, tex):
    import trimesh
    from PIL import Image
    V, F, UV = [], [], []
    for i, (nm, o, a, b) in enumerate(FACES):
        o, a, b = np.array(o, float), np.array(a, float), np.array(b, float)
        u0, v0 = _cell(i)
        base = len(V)
        for ti in range(N + 1):
            for si in range(N + 1):
                s, t = si / N, ti / N
                V.append(o + a * s + b * t)
                UV.append((u0 + 0.29 * s, v0 + 0.46 * t))
        for ti in range(N):
            for si in range(N):
                p = base + ti * (N + 1) + si
                F += [(p, p + 1, p + N + 2), (p, p + N + 2, p + N + 1)]
    m = trimesh.Trimesh(np.array(V), np.array(F), visual=trimesh.visual.TextureVisuals(uv=np.array(UV), image=Image.fromarray(tex)), process=False)
    m.export(path)


def _foto(path, tex, glb):
    """Фото = кадр той же тумбы камерой графа (fov 0,1, перспектива, расстояние при fill 1/1,1): цвета берутся из ТЕКСТУРЫ, переданной в `tex` (она может отличаться от текстуры glb)."""
    import cv2
    import color_fidelity as CF
    from PIL import Image
    j, binc, ii, _t, V, F, uvc = CF.load_glb(glb)
    Vn = PF.normirovat(V)
    S = 800
    f, D = PF.kamera_graf(Vn, 1 / 1.1)
    xy, z = PF.proekciya(Vn, f, D, (1, 0, 0), S)
    col = CF.face_colors(tex, uvc)
    order = np.argsort(-z[F].mean(1))
    img = np.zeros((S, S, 3), np.uint8)
    msk = np.zeros((S, S), np.uint8)
    pts = np.round(xy[F[order]] * 16).astype(np.int32)
    for k in range(len(order)):
        cv2.fillConvexPoly(img, pts[k], tuple(int(c) for c in col[order[k]]), lineType=cv2.LINE_8, shift=4)
        cv2.fillConvexPoly(msk, pts[k], 255, lineType=cv2.LINE_8, shift=4)
    Image.fromarray(np.dstack([img, msk]), 'RGBA').save(path)


def _have_geo():
    try:
        import cv2  # noqa: F401
        import trimesh  # noqa: F401
        from scipy import ndimage  # noqa: F401
        return True
    except ImportError:
        return False


def _texel(face, s, t):
    i = [f[0] for f in FACES].index(face)
    u0, v0 = _cell(i)
    return int((1 - (v0 + 0.46 * t)) * TEX), int((u0 + 0.29 * s) * TEX)          # (строка, столбец)


def test_etalon_metka_na_fasade_pereshla_v_svoi_teksel_a_zad_i_bok_net():
    if not _have_geo():
        return
    with remlab_tmp.tmpdir('proekciya-') as d:
        tex = _tekstura()
        glb = os.path.join(d, 'tumba.glb')
        _tumba(glb, tex)
        r, c = _texel('front', 0.5, 0.7)
        assert tuple(tex[r, c]) == RED, 'эталон сам: метка стоит не там'            # проверка допущения про переворот v
        foto = os.path.join(d, 'foto.rgba.png')
        _foto(foto, tex, glb)
        K = PF.karty_pw(glb, foto)
        assert K['reg_info']['iou_posle'] > 0.98, K['reg_info']
        assert K['W0'][r, c] > 0.7, K['W0'][r, c]
        assert np.abs(K['P'][r, c].astype(int) - np.array(RED)).max() < 25, K['P'][r, c]       # пиксель → UV → тексель на своей грани
        rb, cb = _texel('back', 0.5, 0.7)
        assert K['W0'][rb, cb] == 0 and not K['vis'][rb, cb], 'задняя метка видна «сквозь» предмет'
        rr, cr = _texel('right', 0.5, 0.7)
        assert K['W0'][rr, cr] < 0.05, K['W0'][rr, cr]                                   # бок под скользящим углом
        # красная метка фасада не попала на заднюю грань и наоборот
        assert not (np.abs(K['P'][_texel('back', 0.5, 0.7)[0]:_texel('back', 0.5, 0.7)[0] + 1].astype(int) - np.array(RED)).max(-1) < 25).any() or K['W0'][rb, cb] == 0


def test_zad_bajty_ne_menyayutsya_esli_gruppa_ne_sdvigalas():
    if not _have_geo():
        return
    with remlab_tmp.tmpdir('proekciya-') as d:
        tex = _tekstura()
        glb = os.path.join(d, 'tumba.glb')
        _tumba(glb, tex)
        foto = os.path.join(d, 'foto.rgba.png')
        _foto(foto, tex, glb)                                                           # фото того же цвета, что краска: сдвиг группы ≈ 0
        K = PF.karty_pw(glb, foto)
        V = PF.varianty(K, None, glb)                                      # выравнивание яркости сознательно меняет и W = 0 (тень в краске) — здесь выкл
        assert np.abs(np.array(V['sdvigi'][0]['сдвиг'], float)).max() < 1.5, V['sdvigi']
        # у нулевого сдвига: задние тексели (W = 0) совпадают побайтно
        rb, cb = _texel('back', 0.5, 0.7)
        sl = (slice(rb - 6, rb + 6), slice(cb - 6, cb + 6))
        assert V['chisla']['тексели_W0_без_изменений_байт_ошибок'] == 0, V['chisla']
        assert (V['C'][sl] == K['tex'][sl]).all()
        assert tuple(V['C'][rb, cb]) == GREEN


def test_gruppa_so_sdvigom_dvigaet_i_pered_i_zad_a_foto_tolko_pered():
    if not _have_geo():
        return
    with remlab_tmp.tmpdir('proekciya-') as d:
        tex = _tekstura()
        glb = os.path.join(d, 'tumba.glb')
        _tumba(glb, tex)
        photo_tex = np.clip(tex.astype(int) + 22, 0, 255).astype(np.uint8)              # на фото всё светлее краски на ~L 8
        foto = os.path.join(d, 'foto.rgba.png')
        _foto(foto, photo_tex, glb)
        K = PF.karty_pw(glb, foto)
        V = PF.varianty(K, None, glb)
        dl = V['sdvigi'][0]['сдвиг'][0]
        assert 4 < dl <= 10 + 1e-6, V['sdvigi']                                          # сдвиг есть и ограничен (dl_max)
        import color_fidelity as CF
        rb, cb = _texel('back', 0.1, 0.2)                                               # задний тексель без метки: стал светлее на сдвиг группы
        L0, L1 = CF.rgb_to_lab(K['tex'][rb:rb + 1, cb:cb + 1].reshape(-1, 3))[0, 0], CF.rgb_to_lab(V['C'][rb:rb + 1, cb:cb + 1].reshape(-1, 3))[0, 0]
        assert abs((L1 - L0) - dl) < 1.5, (L0, L1, dl)
        rf, cf = _texel('front', 0.2, 0.3)                                              # спереди — ещё ближе к фото
        Lf = CF.rgb_to_lab(V['C'][rf:rf + 1, cf:cf + 1].reshape(-1, 3))[0, 0]
        Lp = CF.rgb_to_lab(photo_tex[rf:rf + 1, cf:cf + 1].reshape(-1, 3))[0, 0]
        assert abs(Lf - Lp) < abs(L0 - Lp)


def test_cvet_tolko_merka_posle_proekcii_ne_menyaet_fajl():
    """Ключ `cvet_tolko_merka_posle_proekcii`: шаг цвета с P['tolko_merka'] копирует вход байт в байт, сдвига нет; без ключа тот же вход сдвигается."""
    if not _have_geo():
        return
    import shag_cvet as S
    import test_shag_cvet as T
    with remlab_tmp.tmpdir('proekciya-') as d:
        istina = os.path.join(d, 'true.glb')
        T._dve_chasti(istina, (170, 170, 170), (95, 95, 95), d)
        foto = T._foto_iz(istina, d)
        glb = os.path.join(d, 'forma.glb')
        ch = T._dve_chasti(glb, (125, 125, 125), (125, 125, 125), d)
        out_a = os.path.join(d, 'cvet-a.glb')
        rep = S.vypolnit(glb, foto, out_a, chasti=ch, pcc=False, tur=T._tur(), P={'tolko_merka': True})
        assert open(out_a, 'rb').read() == open(glb, 'rb').read(), 'после проекции цвет не должен менять файл'
        assert all(m.get('сдвиг') in (None, [0.0, 0.0, 0.0]) for m in rep['материалы']), rep['материалы']
        out_b = os.path.join(d, 'cvet-b.glb')
        S.vypolnit(glb, foto, out_b, chasti=ch, pcc=False, tur=T._tur())
        assert open(out_b, 'rb').read() != open(glb, 'rb').read(), 'контроль: без ключа шаг сдвигает'


def _tovar(d, fayly):
    sys.path.insert(0, os.path.abspath(os.path.join(HERE, '..', '..', '..', '..')))
    from tools.scout.konveyer import kontrakt as K
    return K.Tovar(nomer='112923:99', papka=d, fayly=fayly), K


def test_shag_vyklyuchen_v_pravilah_i_ne_pishet_faylov(monkeypatch):
    """`rules/k5-2.json: proekciya_foto` выключен (владелец 21.12, «перенос пикселей плохо», TG 3780–3788; был включён директором 17.12):
    шаг отвечает ne_primenyaetsya и ничего не кладёт в папку товара; true в правилах — снова включён."""
    with remlab_tmp.tmpdir('proekciya-run-') as d:
        t, K = _tovar(d, {})
        pr = PF._pravila()
        assert pr['proekciya_foto'] is False and PF.vklyuchena(K.Kontekst(papka_progona=d)) is False
        monkeypatch.setattr(PF, '_pravila', lambda: {**pr, 'proekciya_foto': True})
        assert PF.vklyuchena(K.Kontekst(papka_progona=d)) is True
        monkeypatch.setattr(PF, '_pravila', lambda: pr)
        r = PF.run(t, K.Kontekst(papka_progona=d))
        assert r.status == 'ne_primenyaetsya' and not r.vyhod, (r.status, r.vyhod)
        assert os.listdir(d) == [], os.listdir(d)


def test_shag_vklyuchen_bez_pokrashennoj_setki_ne_proveren_s_prichinoj():
    """Включён словом директора (`dop.proekciya_foto`), но нет `k3/*.pokr.glb`: «не проверено» с причиной, файла нет (не «прошла»)."""
    with remlab_tmp.tmpdir('proekciya-run-') as d:
        forma, foto = os.path.join(d, 'glb_forma.glb'), os.path.join(d, 'rgba.png')
        open(forma, 'wb').write(b'x')
        open(foto, 'wb').write(b'x')
        t, K = _tovar(d, {'glb_forma': forma, 'rgba': foto})
        r = PF.run(t, K.Kontekst(papka_progona=d, dop={'proekciya_foto': True}))
        assert r.status == 'ne_provereno' and 'pokr' in r.prichina and not r.vyhod, (r.status, r.prichina)


def test_chisla_proekcii_zhivut_v_pravilah_a_ne_v_kode():
    """DEFAULTS целиком из `rules/k5-2.json: proekciya`; каждый ключ блока (без `_`) есть в DEFAULTS и наоборот."""
    blok = {k for k in PF._pravila()['proekciya'] if not k.startswith('_')}
    assert blok == set(PF.DEFAULTS), blok ^ set(PF.DEFAULTS)
    assert PF.FOV == PF.DEFAULTS['fov']


def test_kraj_podmeshivaniya_rastushevan_bez_kvadrata_zaplaty():
    """Подушка 38787992 (директор 17.12): край области подмешивания был резким квадратом. Вес у границы — плавно: соседние тексели отличаются меньше
    1/kraj_px·2, а внутри острова, не доходя до края, вес прежний; граница острова развёртки краем не считается."""
    P = dict(PF.DEFAULTS)
    cover = np.ones((200, 200), bool)
    W = np.zeros((200, 200), np.float32)
    W[40:160, 40:160] = 1.0
    W2 = PF.rastushevka_kraya(W, cover, P)
    assert np.abs(np.diff(W2, axis=1)).max() <= 2.0 / P['kraj_px'] + 1e-6, np.abs(np.diff(W2, axis=1)).max()
    assert W2[100, 100] == 1.0 and (W2[:, :40] == 0).all()
    ostrov = np.zeros((200, 200), bool)
    ostrov[40:160, 40:160] = True
    W3 = PF.rastushevka_kraya(np.where(ostrov, 1.0, 0.0).astype(np.float32), ostrov, P)
    assert (W3[ostrov] == 1.0).all()                        # граница острова — не край подмешивания


def test_filtr_dispersii_gasit_krapinu_a_volokno_ne_trogaet():
    """Стол 01979270 (директор 17.12): крапина на ящиках — шум фото-карты. Шахматный шум (sd ≫ disp_max) получает вес 0, гладкое «волокно» (sd < disp_max) — прежний."""
    P = dict(PF.DEFAULTS)
    rng = np.random.RandomState(0)
    Pl = np.zeros((120, 240, 3), np.float32)
    Pl[:, :120] = 50 + 4 * rng.randn(120, 120, 1)             # волокно: небольшой разброс
    Pl[:, 120:, 0] = 50 + 60 * (rng.rand(120, 120) > 0.5)     # шум: ±30
    W0 = np.ones((120, 240), np.float32)
    W, dolya = PF.filtr_dispersii(W0.copy(), Pl, W0, P)
    assert W[:, 10:110].min() > 0.99 and W[10:110, 130:230].max() < 0.05, (W[:, 10:110].min(), W[10:110, 130:230].max())
    assert 0.3 < dolya < 0.7


def test_dyry_zakryvayutsya_a_bolshaya_pustota_net():
    """Мелкая дыра среди валидных текселей получает цвет и вес соседей; большая пустота (не дыра) остаётся нулевой."""
    P = dict(PF.DEFAULTS)
    cover = np.ones((80, 80), bool)
    W0 = np.ones((80, 80), np.float32)
    Pimg = np.full((80, 80, 3), 120, np.uint8)
    W0[30:32, 30:32] = 0
    Pimg[30:32, 30:32] = 0
    W0[:, 60:] = 0                                            # большая пустота справа
    Pimg[:, 60:] = 0
    P2, W2, d = PF.zakryt_dyry(Pimg, W0, cover, P)
    assert (W2[30:32, 30:32] > 0.9).all() and (np.abs(P2[30:32, 30:32].astype(int) - 120) <= 2).all() and d > 0
    assert (W2[:, 66:] == 0).all()


def test_po_granyam_foto_i_ves_sidyat_v_tekselyah_svoej_grani():
    """Ящики стола: просмотрщик берёт цвет грани в тексele её центра. Метка на фасаде (эталон-коробка) должна лежать в тексele, который читает СВОЯ грань
    (центр грани floor(uv·размер)), с ненулевым весом — для каждой видимой грани фасада; без ключа `po_granyam` — как раньше."""
    if not _have_geo():
        return
    with remlab_tmp.tmpdir('proekciya-') as d:
        tex = _tekstura()
        glb = os.path.join(d, 'tumba.glb')
        _tumba(glb, tex)
        foto = os.path.join(d, 'foto.rgba.png')
        _foto(foto, tex, glb)
        K = PF.karty_pw(glb, foto)
        uvc, F, V = K['uvc'], K['F'], K['V']
    H, Wd = K['W0'].shape
    tx = np.clip((uvc[:, 0] * Wd).astype(int), 0, Wd - 1)
    ty = np.clip((uvc[:, 1] * H).astype(int), 0, H - 1)
    nr = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    nr = nr / np.maximum(np.linalg.norm(nr, axis=1, keepdims=True), 1e-12)
    pered = nr[:, 2] > 0.9                                    # грани фасада (нормаль +z)
    assert pered.sum() > 0 and (K['W0'][ty[pered], tx[pered]] > 0.3).mean() > 0.9, (K['W0'][ty[pered], tx[pered]] > 0.3).mean()
    zad = nr[:, 2] < -0.9
    assert (K['W0'][ty[zad], tx[zad]] == 0).all()           # зад — вес 0 и теперь


def test_melkaya_dyrka_vesa_ne_rastushevyvaetsya_a_bolshaya_oblast_da():
    """Стол 01979270 (директор 17.12): растушёвка считала краем каждую мелкую дырку веса и делала вокруг неё пятно. Мелкие (< kraj_min_plosh) — вес не тронут; большая область — плавно."""
    P = dict(PF.DEFAULTS)
    cover = np.ones((300, 300), bool)
    W = np.ones((300, 300), np.float32)
    W[100:103, 100:103] = 0                                   # мелкая дырка (9 текселей)
    W[:, 200:] = 0                                            # большая область нуля
    W2 = PF.rastushevka_kraya(W, cover, P)
    assert W2[100, 90] == 1.0 and W2[90, 100] == 1.0, (W2[100, 90], W2[90, 100])
    assert 0 < W2[150, 190] < 1.0 and W2[150, 100] == 1.0


def test_vorota_po_granyam_panel_ne_krapit():
    """Ворота по граням сетки: на плоской сетке половина граней «плохая» подряд — закрыты; одиночные плохие среди хороших — открыты (не крапина)."""
    P = dict(PF.DEFAULTS)
    n = 24
    xs, ys = np.meshgrid(np.arange(n + 1, dtype=np.float32), np.arange(n + 1, dtype=np.float32))
    V = np.stack([xs.ravel(), ys.ravel(), np.zeros(xs.size, np.float32)], 1)
    F = []
    for j in range(n):
        for i in range(n):
            a = j * (n + 1) + i
            F += [[a, a + 1, a + n + 1], [a + 1, a + n + 2, a + n + 1]]
    F = np.array(F)
    nf = len(F)
    T = 64
    f = np.arange(nf)
    uvc = np.stack([((f % T) + 0.5) / T, ((f // T) + 0.5) / T], 1)
    fid = -np.ones((T, T), np.int64)
    fid[f // T, f % T] = f
    quad = f // 2
    qi = quad % n
    bad_f = (qi < n // 2)                                     # левая половина — плохая
    rng = np.random.RandomState(1)
    bad_f = bad_f | ((qi >= n // 2) & (rng.rand(nf) < 0.04))   # + одиночные плохие справа
    Pl = np.zeros((T, T, 3), np.float32)
    Bl = np.zeros((T, T, 3), np.float32)
    Pl[f // T, f % T, 0] = np.where(bad_f, 30.0, 0.0)
    W0 = np.ones((T, T), np.float32)
    cover = fid >= 0
    K = {'uvc': uvc, 'F': F, 'V': V, 'fid': fid}
    W, dolya = PF.vorota_po_granyam(Pl, Bl, W0, cover, K, P)
    Wf = W[f // T, f % T]
    levo = qi < n // 4
    pravo = qi >= 3 * n // 4
    assert Wf[levo].max() < 0.1, Wf[levo].max()
    assert Wf[pravo].min() > 0.9, Wf[pravo].min()            # одиночные плохие справа — не крапина


def _panel_3d(n=24, T=64):
    """Плоская сетка n×n квадратов (по 2 грани), каждая грань — свой тексель в T×T; → K, число граней, индекс квадрата по x"""
    xs, ys = np.meshgrid(np.arange(n + 1, dtype=np.float32), np.arange(n + 1, dtype=np.float32))
    V = np.stack([xs.ravel(), ys.ravel(), np.zeros(xs.size, np.float32)], 1)
    F = []
    for j in range(n):
        for i in range(n):
            a = j * (n + 1) + i
            F += [[a, a + 1, a + n + 1], [a + 1, a + n + 2, a + n + 1]]
    F = np.array(F)
    f = np.arange(len(F))
    uvc = np.stack([((f % T) + 0.5) / T, ((f // T) + 0.5) / T], 1)
    return {'uvc': uvc, 'F': F, 'V': V}, f, (f // 2) % n


def test_tolko_cvet_snimaet_skladki_ostavlyaet_cvet_i_drugoj_material():
    """Мягкое (стул Лион, директор 17.12): проекция только цвет. Поправка к краске: полосы складок (волна поперёк панели) сглажены, общий сдвиг цвета остался, другой материал (ножки) и выключенный режим — байты прежние."""
    n, T = 24, 64
    K, f, qx = _panel_3d(n, T)
    ty, tx = f // T, f % T
    nogi = qx >= n - 3                                              # другой материал: оттенок далеко от основного
    lab0 = np.zeros((T, T, 3), np.float32)
    lab0[..., 0], lab0[..., 1], lab0[..., 2] = 60.0, -10.0, 20.0
    lab0[ty[nogi], tx[nogi]] = [30.0, 30.0, 10.0]
    labC = lab0.copy()
    volna = 8.0 * np.sin(2 * np.pi * qx / 4.0)                      # складки: период 4 клетки ≈ 0,12 диагонали, мельче tolko_cvet_sigma
    labC[ty, tx, 0] += volna
    labC[ty[~nogi], tx[~nogi], 1] += 6.0                            # честный сдвиг цвета фото
    labC[ty[nogi], tx[nogi], 0] += 5.0                              # у ножек тоже «поправка» — её трогать нельзя
    tex, texC = PF._rgb(lab0.reshape(-1, 3)).reshape(T, T, 3), PF._rgb(labC.reshape(-1, 3)).reshape(T, T, 3)
    gmap = np.zeros((T, T), np.int64)
    P = {**PF.DEFAULTS, 'tolko_cvet': 1, 'yark_k': 0}
    out, dolya, _sn, _yd, hf_do, hf_posle = PF.tolko_cvet(texC, tex, K, gmap, 1, P)
    assert hf_do > 3 * max(hf_posle, 0.05) and hf_posle <= P['tolko_cvet_dopusk'], (hf_do, hf_posle)   # автопроверка
    Lo = PF._lab(out)[ty, tx]
    Lc = PF._lab(texC)[ty, tx]
    La = PF._lab(tex)[ty, tx]
    osn = ~nogi
    assert (Lc[osn, 0] - La[osn, 0]).std() > 4.0                    # до: складки были
    assert (Lo[osn, 0] - La[osn, 0]).std() < 0.25 * (Lc[osn, 0] - La[osn, 0]).std()      # после: сглажены
    assert abs(float((Lo[osn, 1] - La[osn, 1]).mean()) - 6.0) < 1.0       # цвет (a) сохранён
    assert (out[ty[nogi], tx[nogi]] == texC[ty[nogi], tx[nogi]]).all()    # ножки — байты прежние
    off, d0, *_ = PF.tolko_cvet(texC, tex, K, gmap, 1, {**P, 'tolko_cvet': 0})
    assert d0 == 0.0 and (off == texC).all()                         # выключено — ничего не меняет (корпусные: швы и ручки на месте)


def test_myagkie_roli_ne_vklyuchayut_stol_i_korpusnye():
    """«Только цвет» включается для мягких ролей; у стола и корпусных проекция остаётся с деталями (швы, ручки фасада)."""
    R = set(PF.DEFAULTS['myagkie_roli'])
    assert {'стул', 'диван', 'кресло', 'подушка'} <= R
    assert not ({'стол', 'шкаф', 'комод', 'тумба'} & R)
    assert PF.DEFAULTS['tolko_cvet'] == 0                         # по умолчанию выключено: включает шаг по роли товара


def test_zapechyonnaya_ten_snimaetsya_tolko_u_myagkogo():
    """Тень краски (тёмное пятно внутри спинки, Лион): у мягкого (tolko_cvet) снимается; режим выключен (корпусные: тень внутри шкафа настоящая) — байты прежние."""
    n, T = 24, 64
    K, f, qx = _panel_3d(n, T)
    ty, tx = f // T, f % T
    Pc = K['V'][K['F']].mean(1)
    r2 = (Pc[:, 0] - 12.0) ** 2 + (Pc[:, 1] - 12.0) ** 2
    lab0 = np.zeros((T, T, 3), np.float32)
    lab0[..., 0], lab0[..., 1], lab0[..., 2] = 60.0, -10.0, 20.0
    labC = lab0.copy()
    labC[ty, tx, 0] -= 15.0 * np.exp(-r2 / (2 * 3.0 ** 2))              # запечённое пятно σ ≈ 0,09 диагонали
    tex, texC = PF._rgb(lab0.reshape(-1, 3)).reshape(T, T, 3), PF._rgb(labC.reshape(-1, 3)).reshape(T, T, 3)
    gmap = np.zeros((T, T), np.int64)
    P = {**PF.DEFAULTS, 'tolko_cvet': 1}
    glub = lambda o: float((PF._lab(o)[ty, tx, 0] - 60.0).min())            # глубина пятна в центре, L
    posle, *_ = PF.tolko_cvet(texC, tex, K, gmap, 1, P, np.ones((T, T), np.float32))
    assert glub(texC) < -13.0 and glub(posle) > -4.5, (glub(texC), glub(posle))
    vykl, d0, *_ = PF.tolko_cvet(texC, tex, K, gmap, 1, {**P, 'tolko_cvet': 0}, np.ones((T, T), np.float32))
    assert d0 == 0.0 and (vykl == texC).all()
