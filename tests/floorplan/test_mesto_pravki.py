"""Правки мерки места (T-20261204-35, try-mesto-plana-01, совет 193 § 4): мебель не в знаменателе «покрыто»; бледный лист (за выключателем, по умолчанию ВЫКЛ) — чернила по местному контрасту;
пустой исходный лист — ни одна копия не даёт «легло»; стена в одну линию не «по внешней грани». Всё на синтетике, замер — копиями модулей снимка из etazhi/steny/work."""
import shutil
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
SNAP = ROOT / 'tools' / 'floorplan' / 'etazhi' / 'steny' / 'work'
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import mesto_plana as MP  # noqa: E402
import tolshchina as TL  # noqa: E402

FIT = {'found': 'fit', 'scale_px_per_unit_cm': 0.55, 'shift_px': [70.0, 80.0], 'rot_deg': 0.0, 'rot_center_cm': None, 'flipy': False,
       'sheet_px': [640, 560], 'residual_median_px': 1.0, 'residual_mean_px_capped': 1.0, 'inliers_share_le_3px': 0.9}
WALLS = [('w1', (0, 0), (800, 0)), ('w2', (800, 0), (800, 600)), ('w3', (800, 600), (0, 600)), ('w4', (0, 600), (0, 0)),
         ('w5', (400, 0), (400, 600)), ('w6', (0, 300), (800, 300))]


@pytest.fixture
def vkl(monkeypatch):
    monkeypatch.setattr(MP, 'BLEDNYJ_VKL', True)          # правило «бледный лист» по умолчанию ВЫКЛ


def _plan(dx=0.0, dy=0.0):
    return {'units': 'cm', 'levels': [{'walls': [{'id': i, 'from': [a[0] + dx, a[1] + dy], 'to': [b[0] + dx, b[1] + dy], 'kind': 'exterior', 'thickness': 15.0} for i, a, b in WALLS],
                                       'openings': [], 'rooms': []}]}


def _steny_maska(shirina=8):
    m = np.zeros((560, 640), np.uint8)
    topx, _s = TL.to_px_fn(FIT)
    for _i, a, b in WALLS:
        p, q = np.rint(topx(np.array([a, b], float))).astype(int)
        cv2.line(m, tuple(int(v) for v in p), tuple(int(v) for v in q), 1, shirina)
    return m.astype(bool)


def _list(bumaga=(225, 245), stena=(20, 60), seed=1):
    rng = np.random.default_rng(seed)
    g = rng.integers(*bumaga, (560, 640), dtype=np.uint8)
    m = _steny_maska()
    g[m] = rng.integers(*stena, int(m.sum()), dtype=np.uint8)
    return g


def _mebel(g):
    """в каждой комнате — сплошная тёмная кровать (пятно толще любой стены) и тонкие линии шкафов: чернил мебели больше, чем стен."""
    topx, _s = TL.to_px_fn(FIT)
    for x, y in ((40, 40), (440, 40), (40, 340), (440, 340)):
        (x0, y0), (x1, y1) = np.rint(topx(np.array([[x, y], [x + 240, y + 180]], float))).astype(int)
        g[y0:y1, x0:x1] = 40
        for k in range(1, 5):
            cv2.line(g, (int(x1) + 14 * k, int(y0)), (int(x1) + 14 * k, int(y1) + 40), 40, 1)
        for k in range(1, 4):
            cv2.line(g, (int(x0), int(y1) + 14 * k), (int(x1), int(y1) + 14 * k), 40, 1)
    return g


def _mera(tmp_path, g, plan=None, snap=SNAP):
    sheet = tmp_path / 'list.png'
    assert cv2.imwrite(str(sheet), g)
    return MP.mesto_po_granyam(plan or _plan(), sheet, FIT, snap, tmp_path / 'zamer')


def test_mebel_ne_v_znamenatele(tmp_path):
    r = _mera(tmp_path, _mebel(_list()))
    assert r['pokryto_vse'] < 0.35, r                     # по всем чернилам мерка сказала бы «мимо»
    assert r['est'] is True and r['pokryto'] >= 0.6, r


def test_sdvinutyj_plan_s_mebelyu_ne_prinyat(tmp_path):
    r = _mera(tmp_path, _mebel(_list()), plan=_plan(dx=120.0, dy=90.0))     # по обеим осям: сдвиг вдоль одной оставляет половину стен на своих линиях
    assert r['est'] is False, r


def _blednyj_list():
    """тусклая бумага (~170), стены чуть темнее неё (~140), тёмного мало: несколько коротких штрихов — как окна на фото бумаги."""
    g = _list(bumaga=(166, 176), stena=(136, 144))
    for x in (90, 230, 370):
        cv2.line(g, (x, 500), (x + 60, 500), 40, 3)
    return g


def test_blednoe_pravilo_po_umolchaniyu_vykl(tmp_path, monkeypatch):
    assert MP.BLEDNYJ_VKL is False
    monkeypatch.setattr(MP, 'blednyj', lambda *a: pytest.fail('выключатель ВЫКЛ, а «бледный» считается'))
    r = _mera(tmp_path, _blednyj_list())
    assert r['blednyj'] is None and r['est'] is not True, r


def test_mestnye_chernila_v_privyazke_ne_vklyucheny_iz_okruzheniya():
    import podgonka
    assert 'INK_LOCAL' in podgonka.ENV_OFF


def test_blednyj_list_po_mestnomu_kontrastu(tmp_path, vkl):
    g = _blednyj_list()
    r = _mera(tmp_path, g)
    assert r['blednyj'] is True and r['est'] is True and r['po_granyam'] >= 0.9, r


def test_obychnyj_list_ne_blednyj(tmp_path, vkl):
    r = _mera(tmp_path, _list())
    assert r['blednyj'] is False and r['est'] is True, r


def test_pustoj_ishodnyj_list_izmerit_nelzya(tmp_path):
    g = _list(bumaga=(228, 232), stena=(158, 162))         # линии видны местному контрасту, но обычная маска пуста (светлее 150)
    r = _mera(tmp_path, g)
    assert r['est'] is None and 'чернил не найдено' in r['prichina'] and r['blednyj'] is None, r


def test_snimok_bez_mestnogo_kontrasta_ne_merit_tiho(tmp_path, vkl):
    snap = tmp_path / 'snap'
    shutil.copytree(SNAP, snap)
    t = (snap / 'vetka_fit.py').read_text(encoding='utf-8')
    (snap / 'vetka_fit.py').write_text(t.replace('def ink_local(', 'def ink_local_net(').replace('return ink_local(g)', 'return ink_local_net(g)'), encoding='utf-8')
    r = _mera(tmp_path, _blednyj_list(), snap=snap)
    assert r['est'] is None and 'не умеет местный контраст' in r['prichina'], r


@pytest.mark.parametrize('pervyj,vhod,status', [
    ({'не_проверено': 'чернил не найдено'}, 'как есть (чернил нет)', 'не проверено'),     # урок 067: копия не судит пустой лист
    ({'на_линии': 0.2, 'покрыто': 0.2, 'покрыто_в_зоне': 0.2}, '4c', 'легло'),              # непустой бледный лист — запасной вход как раньше
])
def test_zapasnoj_vhod_4c(monkeypatch, tmp_path, pervyj, vhod, status):
    monkeypatch.syspath_prepend(str(SNAP))
    import overlay_status as OV
    horosho = {'на_линии': 0.9, 'покрыто': 0.8, 'покрыто_в_зоне': 0.8}
    monkeypatch.setattr(OV, '_measure_once', lambda p, sheet, d, cfg: dict(horosho if sheet.endswith('4c.png') else pervyj))
    monkeypatch.setattr(OV, '_pale', lambda sheet, cfg: True)
    monkeypatch.setattr(OV, '_make_4c', lambda sheet, out: out)
    cfg = OV.load_cfg()
    m = OV.measure('plan.json', 'list.png', str(tmp_path / 'o'), cfg)
    assert m['вход'] == vhod and OV.status_of(m, cfg) == status, m


# ---------- внешняя грань ----------

def _plan_kontur():
    st = [((0, 0), (800, 0)), ((800, 0), (800, 600)), ((800, 600), (0, 600)), ((0, 600), (0, 0))]
    return {'units': 'cm', 'levels': [{'walls': [{'id': 'w%d' % i, 'from': list(a), 'to': list(b), 'thickness': 30.0} for i, (a, b) in enumerate(st)], 'rooms': []}]}


def _na_ramku(x0, y0, x1, y1):
    return lambda Q: np.asarray(Q, float) * ((x1 - x0) / 800.0, (y1 - y0) / 600.0) + (x0, y0)


def _dvumya_liniyami():
    ink = np.zeros((500, 600), np.uint8)
    cv2.rectangle(ink, (80, 80), (500, 400), 1, 2)         # наружная грань
    cv2.rectangle(ink, (100, 100), (480, 380), 1, 2)       # внутренняя: стена 20 px
    return ink


@pytest.mark.parametrize('ramka,zhdu', [((90, 90, 490, 390), False), ((80, 80, 500, 400), True), ((100, 100, 480, 380), False), ((90, 90, 500, 390), True)])
def test_vneshnyaya_gran(ramka, zhdu):
    r = MP.po_vneshney_grani(_plan_kontur(), _dvumya_liniyami(), _na_ramku(*ramka))
    assert r['po_vneshney'] is zhdu, r


def test_zalitaya_stena_po_vneshnemu_krayu():
    ink = np.zeros((500, 600), np.uint8)
    cv2.rectangle(ink, (80, 80), (500, 400), 1, -1)
    cv2.rectangle(ink, (100, 100), (480, 380), 0, -1)
    assert MP.po_vneshney_grani(_plan_kontur(), ink, _na_ramku(80, 80, 500, 400))['po_vneshney'] is True


def test_stena_v_odnu_liniyu_ne_pomechaetsya():
    """одна линия, а внутри — разрозненное (мебель, подписи) на разной глубине: чернила внутрь есть почти везде, второй грани нет."""
    ink = np.zeros((500, 600), np.uint8)
    cv2.rectangle(ink, (80, 80), (500, 400), 1, 2)
    glubiny = [8, 33, 18, 40, 13, 28, 23, 37]
    for i, x in enumerate(range(80, 500, 14)):
        d = glubiny[i % len(glubiny)]
        ink[80 + d:80 + d + 3, x:x + 14] = 1
        ink[400 - d - 3:400 - d, x:x + 14] = 1
    for i, y in enumerate(range(80, 400, 14)):
        d = glubiny[i % len(glubiny)]
        ink[y:y + 14, 80 + d:80 + d + 3] = 1
        ink[y:y + 14, 500 - d - 3:500 - d] = 1
    r = MP.po_vneshney_grani(_plan_kontur(), ink, _na_ramku(80, 80, 500, 400))
    assert max(r['storony'].values()) >= 0.6, r            # прежнее правило пометило бы
    assert r['po_vneshney'] is False and max(r['vtoraya'].values()) < 0.6, r


def test_naruzhnyj_kontur_bez_vnutrennih_peregorodok():
    plan = _plan_kontur()
    plan['levels'][0]['walls'].append({'id': 'p', 'from': [400, 0], 'to': [400, 600], 'thickness': 10.0})
    T, N = MP.naruzhnyj_kontur(plan)
    assert len(T) > 100 and not np.any((np.abs(T[:, 0] - 400) < 1) & (T[:, 1] > 60) & (T[:, 1] < 540))
    assert np.all(np.einsum('ij,ij->i', N, T - (400, 300)) > 0)
