"""Ширины окон к типовым, только если новые края не дальше 15 см от краёв окна на листе (T-20261203-14m, владелец TG 4514). Листы нарисованы здесь же, без сети,
моделей и данных DEV (CI, job floorplan). «Плохой ловится»: без правила окно 1,43 оставалось 1,43; при краях дальше 15 см или без замера по листу — не трогаем.
  `etazhi/okna_tipovye.primenit` → `try_etazhi.okna_po_ryadu` (копия входа, журнал, отметка подтяжки, повторный проход, выключатель)."""
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import okna_tipovye as OT  # noqa: E402
import try_etazhi as TE  # noqa: E402

cv2 = pytest.importorskip('cv2')

PPM = 100          # px на метр
SDVIG = 100        # px
FIT = {'scale_px_per_unit_cm': 1.0, 'shift_px': [SDVIG, SDVIG]}
T = 0.3            # толщина стены, м
DLINA = 6.0


def px(m):
    return int(round(SDVIG + m * PPM))


def list_zalivka(okna):
    """Стена по y=0 залита, окна `okna` [(от, до)] — белые с двумя линиями рамы."""
    g = np.full((600, 800), 235, np.uint8)
    g[px(-T / 2):px(T / 2), px(0):px(DLINA)] = 40
    for a, b in okna:
        g[px(-T / 2):px(T / 2), px(a):px(b)] = 235
        for y in (-0.05, 0.05):
            g[px(y):px(y) + 2, px(a):px(b)] = 60
    return g


def list_kontur(okna, cherty=True):
    """Стена двумя тонкими линиями (план БТИ); окно — линии рамы внутри и черты поперёк на краях."""
    g = np.full((600, 800), 235, np.uint8)
    for y in (-T / 2, T / 2):
        g[px(y):px(y) + 2, px(0):px(DLINA)] = 30
    for a, b in okna:
        for y in (-0.05, 0.05):
            g[px(y):px(y) + 2, px(a):px(b)] = 30
        if cherty:
            for x in (a, b):
                g[px(-T / 2):px(T / 2), px(x) - 1:px(x) + 1] = 30
    return g


def plan(okna, rooms=None):
    """`okna` [(центр, ширина как прочитано)] на стене w1 вдоль y=0; комната — по одну сторону."""
    return {'version': 1, 'units': 'm', 'levels': [{'id': 'L0', 'walls': [{'id': 'w1', 'from': [0, 0], 'to': [DLINA, 0], 'thickness': T}],
            'openings': [{'id': 'win%d' % i, 'type': 'window', 'wall': 'w1', 'offset': round(c - w / 2, 4), 'width': w} for i, (c, w) in enumerate(okna)],
            'rooms': rooms if rooms is not None else [{'id': 'r1', 'name': 'Комната', 'polygon': [[0, 0.15], [DLINA, 0.15], [DLINA, 3.5], [0, 3.5]]}]}]}


def shiriny(p):
    return [o['width'] for o in p['levels'][0]['openings']]


def centry(p):
    return [round(o['offset'] + o['width'] / 2, 3) for o in p['levels'][0]['openings']]


def test_privodit_k_tipovoj_centr_na_meste():
    p = plan([(2.0, 1.43)])
    notes = []
    p2, rep = OT.primenit(p, list_zalivka([(1.25, 2.75)]), FIT, notes)
    assert shiriny(p2) == [1.5] and centry(p2) == [2.0]
    assert (rep['privedeno'], rep['ostavleno']) == (1, 0) and 'типовая' in notes[0]
    assert shiriny(p) == [1.43]                                                    # вход не меняется
    assert rep['okna'][0]['list'] == pytest.approx([-0.035, 0.035], abs=0.03)


def test_do_lista_bolshe_15_sm_ne_trogaem():
    p2, rep = OT.primenit(plan([(2.0, 1.43)]), list_zalivka([(1.5, 2.8)]), FIT)    # окно на листе сдвинуто на 15 см: ни одна типовая вокруг того же центра не встаёт
    assert shiriny(p2) == [1.43] and rep['okna'][0]['prichina'] == 'до листа больше 15 см'


@pytest.mark.parametrize('prochitano', [1.65, 1.6])                       # 1,6 — ближайшая к прочитанной 1,5, но по листу 1,8
def test_shirina_po_listu_a_ne_po_prochitannoj(prochitano):
    p2, rep = OT.primenit(plan([(2.0, prochitano)]), list_zalivka([(1.17, 2.84)]), FIT)          # на листе 1,66 → 1,8 (худший край 7 см), не 1,5 (8 см)
    assert shiriny(p2) == [1.8] and rep['privedeno'] == 1


def test_uzhe_tipovaya():
    p = plan([(2.0, 1.5)])
    p2, rep = OT.primenit(p, list_zalivka([(1.25, 2.75)]), FIT)
    assert p2 is p and rep['uzhe'] == 1 and rep['privedeno'] == 0


def test_pochti_ravnye_na_odnoj_stene_odnoj_shiriny():
    p2, rep = OT.primenit(plan([(1.5, 1.38), (4.0, 1.48)]), list_zalivka([(0.8, 2.2), (3.25, 4.75)]), FIT)          # на листе 1,40 и 1,50: худший край по обоим меньше у 1,5
    assert shiriny(p2) == [1.5, 1.5] and centry(p2) == [1.5, 4.0] and rep['privedeno'] == 2
    odno, _r = OT.primenit(plan([(1.5, 1.38)]), list_zalivka([(0.8, 2.2)]), FIT)
    assert shiriny(odno) == [1.35]                                                 # то же окно без соседа — своя по листу


def test_osteklenie_balkona_ne_okno():
    rooms = [{'id': 'b', 'name': 'Лоджия', 'use': 'balcony', 'polygon': [[0, 0.15], [DLINA, 0.15], [DLINA, 1.2], [0, 1.2]]}]
    p2, rep = OT.primenit(plan([(2.0, 1.43)], rooms), list_zalivka([(1.25, 2.75)]), FIT)
    assert shiriny(p2) == [1.43] and rep['okna'][0]['prichina'] == 'остекление балкона'


def test_na_meste_okna_stena_ne_trogaem():
    p2, rep = OT.primenit(plan([(2.0, 1.43)]), list_zalivka([]), FIT)
    assert shiriny(p2) == [1.43] and rep['okna'][0]['list'] is None


def test_kontur_s_chertami_meritsya():
    p2, rep = OT.primenit(plan([(2.0, 1.43)]), list_kontur([(1.25, 2.75)]), FIT)
    assert rep['okna'][0]['vid'] == 'контур' and shiriny(p2) == [1.5] and centry(p2) == [2.0]


def test_kontur_bez_chert_ne_trogaem():
    p2, rep = OT.primenit(plan([(2.0, 1.43)]), list_kontur([(1.25, 2.75)], cherty=False), FIT)
    assert shiriny(p2) == [1.43] and rep['okna'][0]['prichina'].startswith('контуром')


def test_melkij_list_ne_merim():
    fit = {'scale_px_per_unit_cm': 0.08, 'shift_px': [SDVIG, SDVIG]}               # 8 px на метр
    p2, rep = OT.primenit(plan([(2.0, 1.43)]), list_zalivka([(1.25, 2.75)]), fit)
    assert shiriny(p2) == [1.43] and rep['okna'][0]['prichina'] == 'лист мелкий'


def zadanie(tmp_path):
    op = tmp_path / 'opus'
    op.mkdir()
    cv2.imwrite(str(tmp_path / 'sheet.png'), list_zalivka([(1.25, 2.75)]))
    txt = json.dumps(plan([(2.0, 1.43)]), ensure_ascii=False)
    (op / 'plan-clean.json').write_text(txt, encoding='utf-8')
    (op / 'fit.json').write_text(json.dumps(FIT), encoding='utf-8')
    (op / 'podtyazhka.json').write_text(json.dumps({'vyhod_sha': hashlib.sha256(txt.encode('utf-8')).hexdigest()}), encoding='utf-8')
    return SimpleNamespace(wd=tmp_path, sheet=None), {'plan': str(op / 'plan-clean.json'), 'fit': str(op / 'fit.json')}, op, txt


def test_shag_kopiya_zhurnal_otmetka_povtor(tmp_path):
    ctx, col, op, vhod = zadanie(tmp_path)
    rep = TE.okna_po_ryadu(ctx, col, None, pr=dict(OT.pravila(), enabled=True))      # T-20261207-28 Ф1: в репозитории ВЫКЛ (владелец TG 4404) — тест включает сам
    vyhod = (op / 'plan-clean.json').read_text(encoding='utf-8')
    assert rep['privedeno'] == 1 and shiriny(json.loads(vyhod)) == [1.5]
    assert (op / 'plan-clean.do-okon.json').read_text(encoding='utf-8') == vhod
    sha = hashlib.sha256(vyhod.encode('utf-8')).hexdigest()
    assert json.loads((op / 'okna-tipovye.json').read_text(encoding='utf-8'))['vyhod_sha'] == sha
    assert json.loads((op / 'podtyazhka.json').read_text(encoding='utf-8'))['vyhod_sha'] == sha          # подтяжка не потянет стены второй раз
    TE.okna_po_ryadu(ctx, col, None, pr=dict(OT.pravila(), enabled=True))
    assert (op / 'plan-clean.json').read_text(encoding='utf-8') == vyhod
    assert (op / 'plan-clean.do-okon.json').read_text(encoding='utf-8') == vhod


def test_shag_vyklyuchen(tmp_path):
    ctx, col, op, vhod = zadanie(tmp_path)
    assert TE.okna_po_ryadu(ctx, col, None, pr=dict(OT.pravila(), enabled=False)) is None
    assert (op / 'plan-clean.json').read_text(encoding='utf-8') == vhod
    assert not (op / 'okna-tipovye.json').exists() and not (op / 'plan-clean.do-okon.json').exists()
