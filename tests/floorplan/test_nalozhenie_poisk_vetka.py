"""T-20261202-6 (дефект ч. 1, директор 08:58): кадр наложения `overlay/overlay.png`, мерки `ink.json` и статус `overlay.json` считались по `fit.json` до подтяжки — на живом задании
шапка «привязка: fit», масштаб 1.516, проценты старой привязки, хотя шаг 1 и сайт шли по найденному положению (`fit-poisk.json`). Теперь после подтяжки при принятом поиске
их пересчитывает `try_etazhi.nalozhenie_poisk` (`overlay_po_poisku.py`: `overlay_status`/`vetka_fit` без подгонки, привязка выправленного листа).
Хороший молчит: верная привязка → «легло», покрытие ≈ 1. Плохой ловит (−контроль): сдвинутая на 60 px привязка → покрытие низкое, статус не «легло». Снимок воронки, модель, сеть не нужны."""
import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import overlay_po_poisku as OP  # noqa: E402
import try_etazhi as TE  # noqa: E402

SNAP = ROOT / 'tools' / 'floorplan' / 'etazhi' / 'steny' / 'work'     # в репо overlay_status.py и vetka_fit.py лежат рядом — как в снимке
S, TX, TY = 1.5, 40.0, 60.0
BOX = [(100, 120), (460, 120), (460, 380), (100, 380)]
FIT = {'found': 'fit', 'scale_px_per_unit_cm': S, 'shift_px': [TX, TY], 'flipy': False, 'rot_deg': 0.0, 'rot_center_cm': None, 'sheet_px': [600, 500],
       'residual_median_px': 1.0, 'inliers_share_le_3px': 0.97}


def sheet():
    """лист как скан: бумага ~235 с шумом, линии тёмно-серые (идеально белый лист с чёрными линиями маска чернил `vetka_fit` не принимает за скан — «чернил не найдено»)."""
    img = np.full((500, 600), 235, np.uint8)
    for a, b in zip(BOX, BOX[1:] + BOX[:1]):
        cv2.line(img, a, b, 40, 5)
    img = np.clip(img.astype(int) + np.random.default_rng(1).normal(0, 6, img.shape), 0, 255).astype(np.uint8)
    return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)


def plan():
    def m(p):
        return [round((p[0] - TX) / S, 3), round((p[1] - TY) / S, 3)]
    walls = [{'id': 'w%d' % i, 'from': m(a), 'to': m(b), 'kind': 'partition', 'thickness': 3.3} for i, (a, b) in enumerate(zip(BOX, BOX[1:] + BOX[:1]))]
    return {'units': 'cm', 'levels': [{'walls': walls, 'rooms': [], 'openings': []}]}


def podgotovit(tmp: Path):
    pl, sh = tmp / 'plan-clean.json', tmp / 'list.png'
    pl.write_text(json.dumps(plan()), encoding='utf-8')
    cv2.imwrite(str(sh), sheet())
    return pl, sh


def test_frame_args_perevod_privyazki_v_klyuchi_vetka_fit():
    a = OP.frame_args(dict(FIT, rot_deg=-1.08, rot_center_cm=[10.0, 20.0]))
    assert a[:2] == ['--no-fit', '--frame=%r,%r,%r' % (-TX / S, -TY / S, S)] and a[2:] == ['--rot=-1.08,10.0,20.0']      # значение с минусом — в одном аргументе, иначе argparse берёт его за ключ
    assert OP.frame_args(FIT) == a[:2] and OP.frame_args(dict(FIT, flipy=True))[-1] == '--flipy'


def test_kolonka_verna_privyazka_legla_sdvinutaya_net(tmp_path):
    pl, sh = podgotovit(tmp_path)
    ok = OP.kolonka(str(SNAP), str(pl), str(sh), str(tmp_path / 'ok'), FIT)
    assert ok['overlay_status'] == 'легло' and ok['покрыто'] >= 0.9 and ok['на_линии'] >= 0.9, ok
    bad = OP.kolonka(str(SNAP), str(pl), str(sh), str(tmp_path / 'bad'), dict(FIT, shift_px=[TX + 60, TY + 60]))     # по обеим осям: сдвиг вдоль стены оставил бы её на своей линии
    assert bad['overlay_status'] != 'легло' and bad.get('покрыто', 0.0) < 0.5 and bad.get('на_линии', 0.0) < 0.5, bad
    assert (tmp_path / 'ok' / 'overlay.png').is_file() and (tmp_path / 'ok' / 'ink.json').is_file()


class Ctx:
    py = sys.executable
    vdir = SNAP


def test_nalozhenie_poisk_zamenyaet_kadr_merki_status_i_hranit_prezhnie(tmp_path):
    opus = tmp_path / 'opus'
    (opus / 'overlay').mkdir(parents=True)
    (opus / 'poisk-formy').mkdir()
    pl, sh = opus / 'plan-clean.json', opus / 'poisk-formy' / 'list-poisk.png'
    pl.write_text(json.dumps(plan()), encoding='utf-8')
    cv2.imwrite(str(sh), sheet())
    (opus / 'overlay' / 'overlay.png').write_bytes(b'staryj-kadr')
    (opus / 'overlay' / 'ink.json').write_text('{"staroe": 1}', encoding='utf-8')
    (opus / 'overlay.json').write_text('{"overlay_status": "не легло", "покрыто": 0.2}', encoding='utf-8')
    poisk = {'sheet2': str(sh), 'fit_g2': FIT}
    assert TE.nalozhenie_poisk(Ctx, pl, poisk) is None
    ov = json.loads((opus / 'overlay.json').read_text(encoding='utf-8'))
    assert ov['overlay_status'] == 'легло' and ov['покрыто'] >= 0.9 and ov['privyazka'].startswith('найденное положение')
    assert (opus / 'overlay.do-poiska.json').read_text(encoding='utf-8') == '{"overlay_status": "не легло", "покрыто": 0.2}'
    assert (opus / 'overlay' / 'overlay.do-poiska.png').read_bytes() == b'staryj-kadr' and (opus / 'overlay' / 'ink.do-poiska.json').read_text(encoding='utf-8') == '{"staroe": 1}'
    new = cv2.imread(str(opus / 'overlay' / 'overlay.png'))
    assert new is not None and new.shape[1] == 600 and 'staroe' not in (opus / 'overlay' / 'ink.json').read_text(encoding='utf-8')
    assert TE.nalozhenie_poisk(Ctx, pl, poisk) is None                         # повтор: первые «до поиска» не затираются
    assert (opus / 'overlay' / 'overlay.do-poiska.png').read_bytes() == b'staryj-kadr' and json.loads((opus / 'overlay.do-poiska.json').read_text(encoding='utf-8'))['покрыто'] == 0.2


def test_nalozhenie_poisk_net_lista_prichina_strokoj_fajly_prezhnie(tmp_path):
    opus = tmp_path / 'opus'
    (opus / 'overlay').mkdir(parents=True)
    pl = opus / 'plan-clean.json'
    pl.write_text(json.dumps(plan()), encoding='utf-8')
    (opus / 'overlay' / 'overlay.png').write_bytes(b'staryj-kadr')
    why = TE.nalozhenie_poisk(Ctx, pl, {'sheet2': str(opus / 'net.png'), 'fit_g2': FIT})
    assert why and 'нет выправленного листа' in why and (opus / 'overlay' / 'overlay.png').read_bytes() == b'staryj-kadr'
