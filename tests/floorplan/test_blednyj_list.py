"""T-20261207-06: бледный лист → подгонка и наложение по копии с контрастом; небледный и выключатель ВЫКЛ — как было. Всё на синтетике."""
import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

FP = Path(__file__).resolve().parents[2] / 'tools' / 'floorplan'
sys.path[:0] = [str(FP), str(FP / 'etazhi')]
import blednyj_list as BL  # noqa: E402
import overlay_po_poisku as OP  # noqa: E402
import podgonka as PODG  # noqa: E402
import try_polnyj as TP  # noqa: E402

CFG = json.loads(BL.RULES_PATH.read_text(encoding='utf-8'))
VKL = dict(CFG, vkl=True)


def list_s_planom(bumaga: int, liniya: int, tolshchina: int = 4) -> np.ndarray:
    """лист 600×500: прямоугольник квартиры с перегородкой"""
    g = np.full((500, 600), bumaga, np.uint8)
    cv2.rectangle(g, (100, 100), (500, 400), int(liniya), tolshchina)
    cv2.line(g, (300, 100), (300, 400), int(liniya), tolshchina)
    return g


BLEDNYJ = lambda: list_s_planom(200, 125)          # noqa: E731 — штрих на 37 % темнее серой бумаги: потолок чернил 150 его почти не берёт
OBYCHNYJ = lambda: list_s_planom(245, 20)          # noqa: E731


def fajl(tmp_path, g, imya='sheet.png') -> str:
    p = tmp_path / imya
    assert cv2.imwrite(str(p), g)
    return str(p)


def test_v_repo_vyklyucheno():
    assert CFG['vkl'] is False


def test_blednyj_daet_kopiyu_s_tyomnymi_liniyami_na_beloj_bumage(tmp_path):
    sheet = fajl(tmp_path, BLEDNYJ())
    do = Path(sheet).read_bytes()
    put, meta = BL.podgotovit(sheet, tmp_path / 'k' / 'list-kontrast.png', VKL)
    assert put == str(tmp_path / 'k' / 'list-kontrast.png') and meta['sila_shtriha'] < meta['porog']
    k = cv2.imread(put, cv2.IMREAD_GRAYSCALE)
    assert k.shape == (500, 600) and k[100, 200] < 60 and k[250, 200] == 255, (k[100, 200], k[250, 200])
    assert Path(sheet).read_bytes() == do                      # исходный лист не тронут


def test_ten_na_blednom_ne_stanovitsya_chernilami(tmp_path):
    g = BLEDNYJ().astype(np.float32)
    g[:, :250] *= 0.7                                          # тень на левой части листа
    k, meta = BL.iz_serogo(g.astype(np.uint8), VKL)
    assert meta is not None and k[250, 150] == 255 and k[100, 150] < 150, (k[250, 150], k[100, 150])


@pytest.mark.parametrize('cfg, g', [(VKL, OBYCHNYJ()), (CFG, BLEDNYJ()), ({'vkl': False}, BLEDNYJ())], ids=['neblednyj', 'vykl', 'net-pravil'])
def test_kak_bylo(tmp_path, cfg, g):
    sheet = fajl(tmp_path, g)
    put, meta = BL.podgotovit(sheet, tmp_path / 'list-kontrast.png', cfg)
    assert put == sheet and meta is None and not (tmp_path / 'list-kontrast.png').exists()
    assert BL.iz_serogo(g, cfg)[0] is g


def test_sboj_chteniya_ne_ronyaet(tmp_path):
    put, meta = BL.podgotovit(str(tmp_path / 'net.png'), tmp_path / 'k.png', VKL)
    assert put == str(tmp_path / 'net.png') and 'sboj' in meta


def pravila(tmp_path, cfg) -> Path:
    p = tmp_path / 'blednyj_list.json'
    p.write_text(json.dumps(cfg), encoding='utf-8')
    return p


def test_polnyj_put_vykl_nichego_ne_zapuskaet(tmp_path, monkeypatch):
    monkeypatch.setattr(TP, 'BLEDNYJ_RULES', pravila(tmp_path, CFG))
    monkeypatch.setattr(TP.subprocess, 'run', lambda *a, **k: pytest.fail('выключатель ВЫКЛ, а процесс запущен'))
    assert TP.list_dlya_privyazki('sheet.png', str(tmp_path)) == ('sheet.png', None)


def test_polnyj_put_vkl_zovyot_otdelnyj_process_i_beryot_ego_otvet(tmp_path, monkeypatch):
    monkeypatch.setattr(TP, 'BLEDNYJ_RULES', pravila(tmp_path, VKL))
    zvali = []

    def run(cmd, **kw):
        zvali.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, json.dumps({'put': cmd[-1], 'meta': {'sila_shtriha': 0.4}}) + '\n', '')
    monkeypatch.setattr(TP.subprocess, 'run', run)
    assert TP.list_dlya_privyazki('sheet.png', str(tmp_path)) == (str(tmp_path) + '/list-kontrast.png', {'sila_shtriha': 0.4})
    assert zvali[0][-3].endswith('blednyj_list.py') and '-I' in zvali[0]


def test_zapusk_otdelnym_processom_pechataet_otvet(tmp_path):
    sheet = fajl(tmp_path, BLEDNYJ())
    r = subprocess.run([sys.executable, '-B', '-I', str(FP / 'etazhi' / 'blednyj_list.py'), sheet, str(tmp_path / 'k.png')], capture_output=True, text=True, timeout=300)
    assert r.returncode == 0 and json.loads(r.stdout.strip().splitlines()[-1]) == {'put': sheet, 'meta': None}       # в репо выключено


def test_povtornyj_zamer_beryot_kopiyu_tolko_u_blednogo(tmp_path, monkeypatch):
    monkeypatch.setattr(BL, 'rules', lambda path=None: VKL)
    bled, obych = fajl(tmp_path, BLEDNYJ(), 'b.png'), fajl(tmp_path, OBYCHNYJ(), 'o.png')
    put, meta = OP._list_dlya_privyazki(bled, str(tmp_path / 'out'))
    assert put == str(tmp_path / 'out' / 'list-kontrast.png') and meta
    assert OP._list_dlya_privyazki(obych, str(tmp_path / 'out2')) == (obych, None)


def test_vypravlennyj_list_sudit_ishodnyj(tmp_path):
    razmytyj = cv2.GaussianBlur(list_s_planom(245, 20, 2), (0, 0), 2.5)       # перерисовка размыла штрих: сам по себе — «бледный»
    assert BL.iz_serogo(razmytyj, VKL)[1] is not None
    for ishodnyj, bledn in ((OBYCHNYJ(), False), (BLEDNYJ(), True)):
        sheet2 = fajl(tmp_path, razmytyj, 'list-poisk.png')
        BL.otmetit_proizvodnyj(sheet2, ishodnyj, VKL)
        assert (BL.podgotovit(sheet2, tmp_path / 'k.png', VKL)[1] is not None) is bledn


def test_pometka_pri_vykl_ne_pishetsya(tmp_path):
    sheet2 = fajl(tmp_path, BLEDNYJ(), 'list-poisk.png')
    BL.otmetit_proizvodnyj(sheet2, BLEDNYJ(), CFG)
    assert [p.name for p in tmp_path.iterdir()] == ['list-poisk.png'] and BL.sila_istochnika(sheet2) is None


class FakeOV:
    """подставка замера снимка: «подгонка» кладёт fit.json с меткой листа, колонка — заранее заданная по листу"""

    def __init__(self, po_listu):
        self.po_listu = po_listu

    def measure(self, plan, sheet, out):
        Path(out).mkdir(parents=True, exist_ok=True)
        (Path(out) / 'fit.json').write_text(json.dumps({'found': 'fit', 'list': Path(sheet).name, 'shift_px': [1, 2], 'scale_px_per_unit_cm': 0.5}), encoding='utf-8')
        for n in ('walls.csv', 'ink.json', 'overlay.png'):
            (Path(out) / n).write_text('podgonka ' + Path(sheet).name, encoding='utf-8')
        return Path(sheet).name

    def column(self, m):
        return dict(self.po_listu[m])


def kol(status, na, pok, **kw):
    return {'overlay_status': status, 'на_линии': na, 'покрыто': pok, **kw}


@pytest.mark.parametrize('po_kopii, po_ish, vybor', [
    (kol('легло', 0.8, 0.6), kol('не легло', 1.0, 0.01, привязка_вырождена={'причина': 'точка'}), 'по копии'),      # neftekamsk
    (kol('не легло', 0.22, 0.23), kol('легло', 0.9, 0.6), 'по исходному листу'),                                       # ramenskoe-14206671
    (kol('легло', 0.9, 0.6), None, 'по копии'),                                                                         # замер исходной привязки не вышел
    (kol('не легло', 0.4, 0.2), kol('не легло', 1.0, 0.9, привязка_вырождена={'причина': 'точка'}), 'по копии'),
], ids=['kopiya', 'ishodnyj', 'net-mery', 'tochka-nizhe'])
def test_blednyj_beryot_luchshuyu_privyazku_po_odnoj_merke(tmp_path, monkeypatch, po_kopii, po_ish, vybor):
    wd = tmp_path / 'wd'
    wd.mkdir()

    def mera(snap, plan, sheet, out, fit):
        assert Path(sheet).name == 'sheet.png' and json.loads(Path(fit).read_text())['list'] == 'sheet.png'
        if po_ish is None:
            return None
        Path(out).mkdir(parents=True, exist_ok=True)
        for n in ('walls.csv', 'ink.json', 'overlay.png'):
            (Path(out) / n).write_text('mera', encoding='utf-8')
        return dict(po_ish)
    monkeypatch.setattr(TP, 'mera_po_privyazke', mera)
    ov = TP.nalozhenie_blednogo(FakeOV({'list-kontrast.png': po_kopii, 'sheet.png': po_kopii}), 'snap', str(wd), str(tmp_path / 'sheet.png'), str(wd / 'list-kontrast.png'),
                                {'sila_shtriha': 0.4})
    assert ov['blednyj_list'] == {'sila_shtriha': 0.4, 'privyazka': vybor}
    ozhid = po_ish if vybor == 'по исходному листу' else po_kopii
    assert {k: ov[k] for k in ozhid} == ozhid
    fit = json.loads((wd / 'overlay' / 'fit.json').read_text(encoding='utf-8'))
    assert fit['found'] == 'fit' and fit['list'] == ('sheet.png' if vybor == 'по исходному листу' else 'list-kontrast.png')
    assert (wd / 'overlay' / 'walls.csv').read_text() == ('mera' if vybor == 'по исходному листу' else 'podgonka list-kontrast.png')


@pytest.mark.parametrize('cfg, est', [(CFG, False), (VKL, True)], ids=['vykl', 'vkl'])
def test_chernila_podgonki_na_blednom(tmp_path, monkeypatch, cfg, est):
    monkeypatch.setattr(BL, 'rules', lambda path=None: cfg)
    g = cv2.GaussianBlur(list_s_planom(220, 170, 5), (0, 0), 0.8)     # размытые края, как на фото; штрих светлее потолка 150: по исходному листу чернил нет
    ch = PODG.chernila(fajl(tmp_path, g), (600, 500))
    if not est:
        assert ch is None
    else:
        assert ch is not None
        x0, y0, x1, y1 = ch[0]
        assert abs(x0 - 100) <= 6 and abs(x1 - 500) <= 6 and abs(y0 - 100) <= 6 and abs(y1 - 400) <= 6, ch[0]
