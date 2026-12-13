"""Швы фасада кодом (T-20261212-fasad-shvy, TG 5389/5421): линии на синтетике, сверка «швов на фото = на форме ±2 %» (ловит и лишний, и пропавший шов),
правила шага, самопроверка модуля целиком (разбиение без висячих узлов, канавка нужной глубины, выравнивание волны, откат при несовпадении).
    pytest tools/scout/konveyer/tests/test_fasad_shvy.py"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_fasad_shvy')

import numpy as np  # noqa: E402
from tools.scout.konveyer import fasad_shvy as FS  # noqa: E402


def test_pravila_chitayutsya_i_v_dopustimyh_predelah():
    R = FS.rules()
    assert R['version'].startswith('fs-')
    assert 0 < R['glubina_dolya'] < R['shirina_dolya'] < 0.02          # канавка узкая и мельче своей ширины
    assert 0 < R['provera_dopusk_dolya'] <= 0.02                       # допуск проверки «фото = форма» — не шире 2 %
    assert R['razmer_max_mb'] <= 5.0                                   # предел файла конвейера
    assert R['max_shvov'] >= 3


def test_linii_nahodit_dve_vertikali_i_gorizontal():
    R = FS.rules()
    m = np.zeros((600, 1400), np.uint8)
    m[:, 500:504] = 1
    m[:, 1040:1043] = 1
    m[300:303, 500:1040] = 1
    sh = FS.linii(m, R)
    vid = sorted(s['vid'] for s in sh)
    assert vid == ['h', 'v', 'v'], vid


def test_linii_ne_beret_pyatno_i_korotkuyu_cherty():
    R = FS.rules()
    m = np.zeros((600, 1400), np.uint8)
    m[200:260, 300:420] = 1        # пятно (тень, рисунок) — не линия
    m[100:130, 900:903] = 1        # короче порога длины — ручка/засечка
    assert FS.linii(m, R) == []


def test_sovpalo_lovit_lishniy_i_propavshiy_shov():
    nx, ny = 1000, 500
    a = [{'vid': 'v', 'pos': 280.0, 'lo': 15, 'hi': 485}, {'vid': 'h', 'pos': 260.0, 'lo': 280, 'hi': 700}]
    same = [{'vid': 'v', 'pos': 285.0, 'lo': 15, 'hi': 485}, {'vid': 'h', 'pos': 265.0, 'lo': 280, 'hi': 700}]
    assert FS.sovpalo(a, same, nx, ny, 0.02)
    assert not FS.sovpalo(a, same[:1], nx, ny, 0.02)                                                    # пропал шов
    assert not FS.sovpalo(a, same + [{'vid': 'v', 'pos': 900.0, 'lo': 0, 'hi': 500}], nx, ny, 0.02)    # лишний шов
    assert not FS.sovpalo(a, [{**same[0], 'pos': 320.0}, same[1]], nx, ny, 0.02)                        # сдвиг больше допуска 2 %


def test_samoproverka_modulya():
    assert FS.selftest() == 0


def test_belyj_spisok_kategorij():
    R = FS.rules()
    for ok in ("шкаф", "комод", "тв-тумба", "тумба прикроватная", "обувница", "стенка", "Шкаф-купе "):
        assert FS.kategoriya_podhodit(ok, R), ok
    for no in ("диван", "стул", "кровать", "стеллаж", "полка", "зеркало", "люстра", "ковёр", "стол обеденный", "консоль", "витрина", "", None):
        assert not FS.kategoriya_podhodit(no, R), no
    raw = json.load(open(os.path.join(ROOT, "tools", "scout", "rules", "fasad-shvy.json"), encoding="utf-8"))
    assert set(raw["_kategorii_chisla"]) == set(raw["kategorii"])


def _seam(vid, pos, lo, hi):
    return {"vid": vid, "pos": float(pos), "lo": float(lo), "hi": float(hi)}


def test_opora_snimaet_otrezok_posredi_paneli_i_ostavlyaet_stykovku():
    R = FS.rules()
    nx, ny = 1400, 600
    real = [_seam("v", 700, 0, 600), _seam("h", 300, 0, 1400), _seam("h", 150, 700, 1400)]    # две сквозные + ящичный шов, упирающийся в вертикаль и в кромку
    grain = _seam("h", 450, 200, 500)                                                    # рисунок дерева: оба конца посреди панели
    keep, out = FS.opora(real + [grain], nx, ny, R)
    assert grain in out and all(s in keep for s in real)


def test_opora_snimaet_cepochkoj():
    R = FS.rules()
    a = _seam("h", 300, 200, 500)                  # конец упирается в b, другой — в воздух
    b = _seam("v", 500, 250, 350)                  # b висит на a и не доходит до кромки
    keep, out = FS.opora([a, b], 1400, 600, R)
    assert keep == [] and len(out) == 2


def test_proverka_realizovan_i_lishnij():
    R = FS.rules()
    nx, ny, d = 1000, 400, 0.001
    hm = np.zeros((ny, nx))
    hm[:, 498:502] = -d                             # канавка на месте шва
    sh = [_seam("v", 500, 0, ny)]
    pv = FS.proverka(sh, [_seam("v", 500, 0, ny)], hm, d, nx, ny, R)
    assert pv["ok"] and pv["realizovano"][0] >= 0.99
    assert not FS.proverka([_seam("v", 300, 0, ny)], [], hm, d, nx, ny, R)["ok"]          # шов фото на форме не прорезан
    pv2 = FS.proverka(sh, [_seam("v", 500, 0, ny), _seam("h", 200, 0, nx)], hm, d, nx, ny, R)
    assert not pv2["ok"] and pv2["lishnie_s_oporoj"] == 1                                 # лишняя сквозная линия на форме


def test_opora_svetlyj_kraj_derzhit_yashchichnyj_shov():
    """96864005 (r4 12.12): ящичный шов упирается слева в стенку ниши — на фото она СВЕТЛЕЕ фона, швом не видна; без опорной линии шов отбрасывался."""
    R = FS.rules()
    nx, ny = 1400, 600
    yashchik = _seam("h", 300, 700, 1400)                                   # справа — кромка, слева — стенка ниши (x=697, только светлая линия)
    nisha = _seam("v", 697, 0, 600)
    keep, out = FS.opora([yashchik], nx, ny, R)
    assert keep == [] and out == [yashchik]                                 # без опоры — отброшен (как было)
    keep, out = FS.opora([yashchik], nx, ny, R, extra=[nisha])
    assert keep == [yashchik] and out == []                                 # со светлой опорой — остаётся; сама опора швом не становится
    grain = _seam("h", 450, 200, 500)
    keep, out = FS.opora([yashchik, grain], nx, ny, R, extra=[nisha])
    assert grain in out and yashchik in keep                                # рисунок дерева посреди панели светлая опора не спасает


def test_glubokie_linii_vidit_kraj_nishi_bez_vershin():
    """Ниша: вершины глубже 3 глубин канавки отброшены, на их месте дыра — её края — ступени формы (шов фото рядом не режем, иначе двойная линия; ТВ-тумба 96864005)."""
    R = FS.rules()
    a, b = np.meshgrid(np.arange(0.0, 1.0001, 0.004), np.arange(0.0, 0.4001, 0.004))
    ok = ~((a > 0.4) & (a < 0.6))
    V = np.stack([a[ok], b[ok], np.zeros(ok.sum())], 1)
    pl = {'a0': 0.0, 'a1': 1.0, 'b0': 0.0, 'b1': 0.4, 'ex': np.array([1.0, 0, 0]), 'ey': np.array([0, 1.0, 0]), 'nf': np.array([0, 0, 1.0]), 'off': 0.0, 'sigma_h': 0.0}
    gl = FS.glubokie_linii(V, pl, R, 1400)
    pos = sorted(g['pos'] / 1400 for g in gl if g['vid'] == 'v' and 0.1 < g['pos'] / 1400 < 0.9)
    assert len(pos) >= 2 and abs(pos[0] - 0.4) < 0.02 and abs(pos[-1] - 0.6) < 0.02, pos
    s = {'vid': 'v', 'pos': 0.41 * 1400, 'lo': 0.0, 'hi': 200.0}
    assert FS.sovpal_s_geometriej(s, gl, 1400, 560, R) is not None                 # шов у края ниши — уже в геометрии
    s2 = dict(s, pos=0.2 * 1400)
    assert FS.sovpal_s_geometriej(s2, gl, 1400, 560, R) is None                    # шов вдали от ступени — режем


def _setka(nxg=300, nyg=120):
    gx, gy = np.meshgrid(np.linspace(-0.5, 0.5, nxg + 1), np.linspace(-0.2, 0.2, nyg + 1))
    P = np.stack([gx.ravel(), gy.ravel(), np.zeros(gx.size)], 1)
    a = (np.arange(nyg)[:, None] * (nxg + 1) + np.arange(nxg)[None, :]).ravel()
    F = np.concatenate([np.stack([a, a + 1, a + nxg + 2], 1), np.stack([a, a + nxg + 2, a + nxg + 1], 1)])
    pl = {'nf': np.array([0, 0, 1.0]), 'ex': np.array([1.0, 0, 0]), 'ey': np.array([0, 1.0, 0]), 'off': 0.0, 'a0': -0.5, 'a1': 0.5, 'b0': -0.2, 'b1': 0.2}
    return P, F, pl


def test_prorezat_sdvigom_ne_menyaet_topologiyu_i_kanavka_na_shvu():
    """К2: раскрашенная модель — канавка только сдвигом вершин (текстура и UV целы): число вершин и грани те же, сдвиг лишь рядом со швом, в самом шве — глубина не меньше правила."""
    R = FS.rules()
    P, F, pl = _setka()
    seg = [(0.1, -0.2, 0.1, 0.2)]                                          # вертикальный шов x = 0,1
    V2, F2, rep = FS.prorezat(P, F, pl, seg, R, sdvig=True)
    assert len(V2) == len(P) and np.array_equal(F2, F) and rep['rezhim'] == 'sdvig' and rep['prirost_dolya'] == 0.0
    dz = V2[:, 2] - P[:, 2]
    Wf = pl['a1'] - pl['a0']
    assert dz.min() <= -R['sdvig_glubina_dolya'] * Wf * 0.95, dz.min()     # в шве канавка полной глубины
    far = np.abs(P[:, 0] - 0.1) > rep['shirina_w'] + 0.02
    inner = (np.abs(P[:, 0]) < 0.45) & (np.abs(P[:, 1]) < 0.15)
    assert np.abs(dz[far & inner]).max() < 1e-9                            # вдали от шва вершины не тронуты
    assert (np.abs(V2[:, :2] - P[:, :2]).max()) == 0.0                     # сдвиг только по нормали фасада
    assert rep['vershin_v_kanavke'] > 0


def test_tekstura_sdvigom_vkluchena_v_pravilah():
    R = FS.rules()
    assert R['tekstura_sdvigom'] is True and R['sdvig_poluchirina_shag'] >= 1.0 and 0 < R['sdvig_glubina_dolya'] <= 0.01



def test_sdvig_ne_vyravnivaet_i_rezhet_kanavku_po_vsemu_perekoshennomu_fasadu():
    V, F, pl = _setka(160, 70)
    V = V.copy()
    V[:, 2] = 0.09 * V[:, 0] * V[:, 1] + 0.02 * V[:, 0] + 0.002 * np.sin(2 * np.pi * (V[:, 0] + V[:, 1]) * 9)      # перекос и волна нейросети
    wf = pl['a1'] - pl['a0']
    shov = [(pl['a0'], 0.0, pl['a1'], 0.0)]
    na_shve = (np.abs(V[:, 1]) < 0.003) & (np.abs(V[:, 0]) < 0.45)
    dalko = np.abs(V[:, 1]) > 0.03
    R = FS.rules()
    p2, F2, rep = FS.prorezat(V, F, pl, shov, R, sdvig=True)
    assert np.array_equal(p2[dalko], V[dalko])                                   # вдали от шва форма не тронута: ни выравнивания, ни валиков
    assert np.array_equal(F2, F) and rep['volna_za_oknom_dolya'] == 0.0
    assert np.mean((V - p2)[na_shve, 2] > 0.001 * wf) > 0.98                     # канавка по всей длине шва
    ryadom = (np.abs(V[:, 1]) > 0.01) & (np.abs(V[:, 1]) < 0.02) & (np.abs(V[:, 0]) < 0.45)
    assert np.abs(rep['_dlya_proverki'][ryadom, 2]).max() < 1e-9                 # для проверки швов волна снята
    p0 = FS.prorezat(V, F, pl, shov, R, sdvig=False)[0]
    ryad = (np.abs(V[:, 1] - 0.012) < 0.003) & (np.abs(V[:, 0]) < 0.3)
    assert np.abs(p0[:len(V)][ryad, 2] - V[ryad, 2]).max() > 0.001               # контроль: без краски фасад по-прежнему выравнивается


def test_kopii_vershin_dvigayutsya_vmeste(monkeypatch):
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], float)     # 1=3 и 2=5 — шов развёртки
    F = np.array([[0, 1, 2], [3, 4, 5]])
    uv = np.arange(12, dtype=float).reshape(6, 2) / 12
    vidno = {}

    def fake(Vs, Fs, square, R, preview, sdvig, tekstura):
        vidno.update(vershin=len(Vs), uv=tekstura[0].shape)
        V2 = Vs.copy()
        V2[Vs[:, 0] > 0.5, 2] -= 0.01
        return V2, Fs, {'status': 'rezano'}

    monkeypatch.setattr(FS, '_shag', fake)
    V2, F2, _ = FS.shag(V, F, None, FS.rules(), sdvig=True, tekstura=(uv, None))
    assert vidno == {'vershin': 4, 'uv': (2, 3, 2)}
    assert np.array_equal(F2, F) and np.array_equal(V2[1], V2[3]) and np.array_equal(V2[2], V2[5])
    assert np.array_equal(V2[0], V[0]) and V2[1, 2] == -0.01


def test_shov_saditsya_na_shchel_v_teksture():
    R = FS.rules()
    tx = np.full((200, 1400), 150.0, np.float32)
    tx[:, 706:709] = 90.0                                                        # нарисованная щель в 7 px от шва фото
    tx[::4, 301:303] = 60.0                                                      # рваный рисунок дерева — не щель
    sh, zh = FS.shvy_po_shchelyam([_seam('v', 700.0, 0.0, 200.0), _seam('v', 296.0, 0.0, 200.0), _seam('v', 1000.0, 0.0, 200.0)], tx, R)
    assert [s['pos'] for s in sh] == [706.0, 296.0, 1000.0] and [z['sdvig_px'] for z in zh] == [6]
    sh0, zh0 = FS.shvy_po_shchelyam([_seam('v', 700.0, 0.0, 200.0)], tx, dict(R, shchel_poisk_dolya=0))
    assert sh0[0]['pos'] == 700.0 and not zh0


def _glb_s_normalyami(path):
    from tools.scout import mesh_c_glb as G
    V = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0], [0, 1, 0], [1, 1, 0], [2, 1, 0]], np.float32)
    N = np.tile(np.array([0.0, 0.0, 1.0], np.float32), (6, 1))
    T = np.tile(np.array([1.0, 0.0, 0.0, 1.0], np.float32), (6, 1))
    I = np.array([0, 1, 3, 1, 4, 3, 1, 2, 4, 2, 5, 4], np.uint32)
    chasti = [V.tobytes(), N.tobytes(), T.tobytes(), I.tobytes(), b'KARTINKA']
    vidy, off = [], 0
    for c in chasti:
        vidy.append({'buffer': 0, 'byteOffset': off, 'byteLength': len(c)})
        off += len(c)
    acc = [{'bufferView': i, 'componentType': ct, 'count': n, 'type': t} for i, (ct, n, t) in enumerate([(5126, 6, 'VEC3'), (5126, 6, 'VEC3'), (5126, 6, 'VEC4'), (5125, 12, 'SCALAR')])]
    j = {'asset': {'version': '2.0'}, 'buffers': [{'byteLength': off}], 'bufferViews': vidy, 'accessors': acc, 'nodes': [{'mesh': 0}],
         'meshes': [{'primitives': [{'attributes': {'POSITION': 0, 'NORMAL': 1, 'TANGENT': 2}, 'indices': 3}]}]}
    blok = b''.join(chasti)
    G.write_glb(path, j, len(blok).to_bytes(4, 'little') + b'BIN\x00' + blok)


def test_zapis_na_meste_menyaet_tolko_sdvinutye(tmp_path):
    from tools.scout import mesh_c_glb as G
    from tools.scout.konveyer import shag_shvy as SS
    src, dst = str(tmp_path / 'a.glb'), str(tmp_path / 'b.glb')
    _glb_s_normalyami(src)
    m, pochemu = SS._raskrashennaya(src)
    assert m is not None, pochemu
    V2 = m['V'].copy()
    V2[0, 2] = -0.5                                                              # сдвинута одна вершина первой грани
    n = SS._zapisat_na_meste(m, V2, dst)
    j, rest = G.read_glb(dst)
    b, b0 = G.bin_chunk(rest), G.bin_chunk(m['rest'])
    N, T = G.accessor(j, b, 1), G.accessor(j, b, 2)
    assert n == 3 and np.allclose(G.accessor(j, b, 0), V2) and j['accessors'][0]['min'] == [0.0, 0.0, -0.5]
    assert np.array_equal(N[[2, 4, 5]], np.tile([0.0, 0.0, 1.0], (3, 1))) and not np.allclose(N[0], [0, 0, 1]) and N[0, 2] > 0
    assert np.allclose(np.sum(T[:, :3] * N, axis=1), 0, atol=1e-6)
    assert len(b) == len(b0) and b[-56:] == b0[-56:]                             # индексы и картинка — байт в байт


def test_gotovuyu_kanavku_vtoroj_raz_ne_rezhem():
    V, F, pl = _setka(400, 100)
    V = V.copy()
    wf = pl['a1'] - pl['a0']
    V[:, 2] = 0.006 * np.sin(2 * np.pi * V[:, 0] * 3)                                        # плавная волна фасада — не канавка
    V[:, 2] -= 0.0018 * wf * np.clip(1 - np.abs(V[:, 0] - 0.008 - 0.01 * V[:, 1]) / 0.004, 0, 1)     # готовая канавка: чуть в стороне и под углом
    R = FS.rules()
    nx = 1400
    hf = pl['b1'] - pl['b0']
    ny = int(round(nx * hf / wf))
    est_na_forme = _seam('v', -pl['a0'] / wf * nx, 0.0, float(ny))
    gladko = _seam('v', (-0.25 - pl['a0']) / wf * nx, 0.0, float(ny))
    rezat, est = FS.gotovye_kanavki([est_na_forme, gladko], V, F, pl, R, nx)
    assert rezat == [gladko] and len(est) == 1 and est[0]['dolya_dliny'] > 0.9
    rezat, est = FS.gotovye_kanavki([est_na_forme, gladko], V, F, pl, dict(R, gotovaya_dolya_dliny=2), nx)
    assert len(rezat) == 2 and not est                                                        # контроль: проверка выключена
