"""T-20261205-01 (план try-odno-mesto-01): «одно текущее место» и остаток привязки после поиска формы.

Проверяется стык в `try_etazhi.py`: выключатели (в репо ВЫКЛ; `odno_mesto` без `po_mestu` не действует), ворота «легло», один поиск и один повтор проверок на задание,
какой лист и какую привязку получают проёмы, окна и имена, перенос точек подписей на выправленный лист. Толщина в «одно место» не входит (снята, T-20261205-16: `tolshchina_po_pikselyam`
не принимает `om`). Сами замеры и поиск — свои тесты."""
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import test_try_polnyj as B


def _vyp_vkl(tmp_path):
    """T-20261207-28 Ф1: поиск формы в репозитории ВЫКЛ (владелец TG 4404) — тест включает его своим файлом правил."""
    R = json.loads((te.HERE / 'etazhi' / 'rules' / 'vypryamlenie.json').read_text(encoding='utf-8'))
    p = tmp_path / 'vypryamlenie-vkl.json'
    p.write_text(json.dumps(dict(R, vkl_poisk_formy=True), ensure_ascii=False), encoding='utf-8')
    return p


def _podt_vkl(tmp_path):
    """T-20261207-28 Ф1: подтяжка Б в репозитории ВЫКЛ (владелец TG 4404), одно место живёт за её выключателем — тест включает Б своим файлом."""
    R = json.loads((te.HERE / 'etazhi' / 'rules' / 'podtyazhka.json').read_text(encoding='utf-8'))
    p = tmp_path / 'podtyazhka-vkl.json'
    p.write_text(json.dumps(dict(R, vkl_b=True, vkl_b_polosa=True), ensure_ascii=False), encoding='utf-8')
    return p

te, tp = B.te, B.tp
PLAN = {'units': 'cm', 'levels': [{'walls': [{'id': 'w1', 'from': [0, 0], 'to': [200, 0]}, {'id': 'w2', 'from': [0, 0], 'to': [0, 200]}],
                                   'rooms': [{'id': 'r0', 'polygon': [[0, 0], [200, 0], [200, 200], [0, 200]]}], 'openings': []}]}
FIT = {'shift_px': [40.0, 40.0], 'scale_px_per_unit_cm': 1.0, 'sheet_px': [300, 300], 'inliers_share_le_3px': 0.9, 'residual_median_px': 30.0, 'vyrozhd': False}
W, H = 400, 320                                                             # выправленный лист нарочно другого размера
SDVIG = np.array([15.0, -10.0])                                             # выправленный → исходный


def fun(P):
    return np.asarray(P, float).reshape(-1, 2) + SDVIG


def poisk_zaglushka(rabota):
    g2 = np.full((H, W), 255, np.uint8)
    return {'g2': g2, 'fun': fun, 'sheet2': str(Path(rabota) / 'list-poisk.png'), 'fit_g2': dict(FIT, inliers_share_le_3px=0.8), 'fit2': {}, 'poisk_info': {}, 'dolya_g2': 0.8}


def pravila(tmp_path, **vkl):
    p = tmp_path / ('po-mestu-%s.json' % '-'.join(k for k, v in vkl.items() if v) or 'pusto')
    p.write_text(json.dumps({k: {'enabled': v} for k, v in vkl.items()}), encoding='utf-8')
    return p


def zadanie(tmp_path):
    import cv2
    opus = tmp_path / 'opus'
    (opus / 'overlay').mkdir(parents=True)
    (opus / 'po-mestu' / 'overlay').mkdir(parents=True)
    (opus / 'plan-clean.json').write_text(json.dumps(PLAN), encoding='utf-8')
    (opus / 'overlay' / 'fit.json').write_text(json.dumps(FIT), encoding='utf-8')
    (opus / 'overlay' / 'walls.csv').write_text('стена,класс\nw1,старое\n', encoding='utf-8')
    (opus / 'po-mestu' / 'overlay' / 'walls.csv').write_text('стена,класс\nw1,на линии\n', encoding='utf-8')
    sheet = tmp_path / 'sheet.png'
    cv2.imwrite(str(sheet), np.full((300, 300), 255, np.uint8))
    ctx = SimpleNamespace(opus=opus, wd=tmp_path, sheet=sheet, vdir=tmp_path / 'snap', t={}, shagi={})
    col = {'plan': str(opus / 'plan-clean.json'), 'fit': str(opus / 'overlay' / 'fit.json'), 'verdict': 'звонок Нал', 'guard': {}, 'overlay': {'overlay_status': 'не легло'}}
    return ctx, col


def vorota(tmp_path, monkeypatch, status='легло'):
    """задание с подставными поиском и повтором проверок → (ctx, col, om, счётчики)."""
    ctx, col = zadanie(tmp_path)
    schet = {'poisk': 0, 'po_mestu': 0}

    def poisk(plan, g, fit, Rv=None, rabota=None):
        schet['poisk'] += 1
        return poisk_zaglushka(rabota)

    def po_mestu(c, plan_mesta, sheet2, fit_g2):
        schet['po_mestu'] += 1
        if status == 'отказ':
            return 'полный путь не посчитан'
        return {'verdict': 'проверено', 'guard': {'исход': 'готово'}, 'overlay': {'overlay_status': status}, 'do': {}}
    import sys
    sys.path.append(str(te.HERE / 'etazhi'))
    import mesto_plana as MP
    import vypryamlenie as VYP
    monkeypatch.setattr(VYP, 'poisk_dlya_shaga1', poisk)
    monkeypatch.setattr(MP, 'fit_s_ostatkom', lambda plan, g, fit: dict(fit, residual_median_px=1.5))
    monkeypatch.setattr(tp, 'po_mestu', po_mestu)
    monkeypatch.setattr(tp, 'snimok_ne_repo', lambda vdir: [])
    om = te.odno_mesto(ctx, col, None, switch=_podt_vkl(tmp_path), vyp_switch=_vyp_vkl(tmp_path), po_switch=pravila(tmp_path, po_mestu=True, odno_mesto=True))
    return ctx, col, om, schet


def test_v_repozitorii_oba_vyklyucheny_i_bez_po_mestu_ne_dejstvuet(tmp_path):
    assert te.po_mestu_vkl() == {'ostatok': False, 'odno': False}
    assert te.po_mestu_vkl(pravila(tmp_path, odno_mesto=True)) == {'ostatok': False, 'odno': False}
    assert te.po_mestu_vkl(pravila(tmp_path, po_mestu=False, odno_mesto=True)) == {'ostatok': False, 'odno': False}
    assert te.po_mestu_vkl(pravila(tmp_path, po_mestu=True, odno_mesto=True, ostatok_posle_poiska=True)) == {'ostatok': True, 'odno': True}
    assert te.po_mestu_vkl(tmp_path / 'net.json') == {'ostatok': False, 'odno': False}


def test_vykl_nichego_ne_chitaet(monkeypatch):
    monkeypatch.setattr(te, '_vhod_podtyazhki', lambda *a: pytest.fail('читать нечего'))
    assert te.odno_mesto(None, {}, None) is None


@pytest.mark.parametrize('status,prinyato', [('легло', True), ('частично', False), ('не легло', False), ('не проверено', False), ('отказ', False)])
def test_vorota_i_odin_poisk(tmp_path, monkeypatch, status, prinyato):
    ctx, col, om, schet = vorota(tmp_path, monkeypatch, status)
    assert om['prinyato'] is prinyato and schet == {'poisk': 1, 'po_mestu': 1}
    assert om['poisk']['fit_g2']['residual_median_px'] == 1.5                       # остаток при «одном месте» пересчитан всегда
    assert ('fit' in om) is prinyato
    if prinyato:
        assert om['fit']['sheet_px'] == [W, H] and 'vyrozhd' not in om['fit'] and 'walls' not in om
    te.proverki_po_mestu(ctx, col, None, om=om)                                     # повтор тот же, второй раз не считается
    assert schet['po_mestu'] == 1
    assert col['verdict'] == ('проверено' if prinyato else 'звонок Нал')


def test_bez_poiska_shagi_po_staromu(tmp_path, monkeypatch):
    ctx, col, om, schet = vorota(tmp_path, monkeypatch)
    import vypryamlenie as VYP
    monkeypatch.setattr(VYP, 'poisk_dlya_shaga1', lambda *a, **k: None)
    om3 = te.odno_mesto(ctx, col, None, switch=_podt_vkl(tmp_path), vyp_switch=_vyp_vkl(tmp_path), po_switch=pravila(tmp_path, po_mestu=True, odno_mesto=True))
    assert om3 == {'poisk': None, 'r': None, 'prinyato': False}


def test_ostatok_tolko_po_svoemu_vyklyuchatelyu(tmp_path, monkeypatch):
    ctx, col, om, schet = vorota(tmp_path, monkeypatch)
    v = te._vhod_podtyazhki(ctx, col, None)
    bez = te._poisk_formy(ctx, v['plan'], v['g'], v['fit'], tmp_path / 'p', None, False)
    s = te._poisk_formy(ctx, v['plan'], v['g'], v['fit'], tmp_path / 'p', None, True)
    assert bez['fit_g2']['residual_median_px'] == 30.0 and s['fit_g2']['residual_median_px'] == 1.5


def test_ostatok_schitaetsya_po_vypryamlennomu_listu():
    """настоящий пересчёт: стены плана лежат на чернилах выправленного листа — «весь план мимо» по остатку снимается."""
    import sys
    sys.path.append(str(te.HERE / 'etazhi'))
    import cv2
    import mesto_plana as MP
    import podtyazhka as PT
    rng = np.random.default_rng(1)                  # бумага и линии с шумом: на двух чистых тонах маска чернил пуста
    g = rng.integers(225, 245, (300, 300), dtype=np.uint8)
    liniya = np.zeros_like(g)
    cv2.line(liniya, (40, 40), (240, 40), 1, 3)
    cv2.line(liniya, (40, 40), (40, 240), 1, 3)
    g[liniya == 1] = rng.integers(20, 60, int(liniya.sum()), dtype=np.uint8)
    R = {'ves_mimo_dolya_min': 0.4, 'ves_mimo_ostatok_max_px': 7}
    assert PT.ves_mimo(FIT, R)
    novyj = MP.fit_s_ostatkom(PLAN, g, FIT)
    assert novyj['residual_median_px'] < 2 and PT.ves_mimo(novyj, R) is None and FIT['residual_median_px'] == 30.0


@pytest.mark.parametrize('status', ['легло', 'частично'])
def test_proemy_okna_berut_najdennoe_mesto_tolko_za_vorotami(tmp_path, monkeypatch, status):
    ctx, col, om, schet = vorota(tmp_path, monkeypatch, status)
    import okna_tipovye as OT
    import proemy_lista as PL
    videli = {}

    def primenit(plan, g, fit, notes, pr):
        videli['proemy'] = g.shape
        return plan, {}

    def balkon(plan, podpisi, to_px, wh, pr=None):
        videli['balkon'] = (podpisi, wh)
        return [{'name': 'Балкон', 'pt': [100.0, 100.0]}]

    def okna(plan, g, fit, notes, pr):
        videli['okna'] = g.shape
        return plan, {'okna': []}
    monkeypatch.setattr(PL, 'primenit', primenit)
    monkeypatch.setattr(PL, 'balkon_propal', balkon)
    monkeypatch.setattr(OT, 'primenit', okna)
    l5 = {'rooms': [{'name': 'Балкон', 'type': 'balcony', 'pt': [500, 500]}]}
    assert 'om' not in te.tolshchina_po_pikselyam.__code__.co_varnames[:te.tolshchina_po_pikselyam.__code__.co_argcount]       # толщина «одно место» не читает
    rep = te.proemy_po_listu(ctx, col, None, l5, pr={'arka_ne_dver': True}, om=om)
    te.okna_po_ryadu(ctx, col, None, pr={'enabled': True}, om=om)
    legla = status == 'легло'
    razmer = (H, W) if legla else (300, 300)
    assert videli['proemy'] == razmer and videli['okna'] == razmer
    podpisi, wh = videli['balkon']
    assert wh == (razmer[1], razmer[0])
    ozhid = [(150 - 15) * 1000 / W, (150 + 10) * 1000 / H] if legla else [500, 500]        # точка (150, 150) исходного листа → выправленный
    assert podpisi[0]['pt'] == pytest.approx(ozhid, abs=0.2)
    assert rep['balkon_propal'][0]['pt'] == ([115.0, 90.0] if legla else [100.0, 100.0])   # в журнале — px исходного листа
    assert l5['rooms'][0]['pt'] == [500, 500]


@pytest.mark.parametrize('status', ['легло', 'не легло'])
def test_imena_po_tochkam_na_vypryamlennom_liste(tmp_path, monkeypatch, status):
    ctx, col, om, schet = vorota(tmp_path, monkeypatch, status)
    import nomera as NM
    import podgonka as PODG
    kom = {'stroki': [{'pt': [500, 500]}, {'nazvanie': 'без точки'}], 'nomera': {'nomera': [{'metka': '1', 'pt': [500, 500]}]}}
    (tmp_path / 'komnaty.json').write_text(json.dumps(kom), encoding='utf-8')
    videli = {}

    def sverit(nomera, tab, plan, fit=None, sheet_px=None, sheet=None):
        videli.update(n=nomera['nomera'][0]['pt'], s=tab['stroki'][0]['pt'], wh=sheet_px, sheet=str(sheet))
        return {}
    monkeypatch.setattr(NM, 'sverit', sverit)
    monkeypatch.setattr(PODG, 'proverit', lambda fit, *a, **k: fit)
    monkeypatch.setattr(te, 'imena_po_nomeram', lambda res, kom, nsv, derzhat: [])
    (Path(om['poisk']['sheet2']).parent).mkdir(parents=True, exist_ok=True)
    Path(om['poisk']['sheet2']).write_bytes(b'p')
    te.nomera_v_result(ctx, {}, col['plan'], col['fit'], om=om)
    if status == 'легло':
        ozhid = [(150 - 15) * 1000 / W, (150 + 10) * 1000 / H]
        assert videli['n'] == pytest.approx(ozhid, abs=0.2) and videli['s'] == pytest.approx(ozhid, abs=0.2)
        assert videli['wh'] == (W, H) and videli['sheet'] == om['sheet2']
    else:
        assert videli['n'] == [500, 500] and videli['wh'] == (300.0, 300.0) and videli['sheet'] == str(ctx.sheet)


def test_tochka_s_perspektivoj_i_neshodimost():
    import sys
    sys.path.append(str(te.HERE / 'etazhi'))
    import mesto_plana as MP
    import vypryamlenie as VYP
    f = VYP._fun_H([[1.1, 0.05, 20], [-0.03, 0.95, 5], [1e-4, -5e-5, 1]])
    p = np.array([120.0, 80.0])
    assert MP.na_vypryamlennyj(f, f([p])[0]) == pytest.approx(p, abs=0.1)
    ploskij = lambda P: np.zeros((len(np.asarray(P).reshape(-1, 2)), 2))              # noqa: E731 — вырожденное отображение: точки нет
    assert MP.na_vypryamlennyj(ploskij, [5, 5]) is None
    assert MP.podpisi_na_vypryamlennyj([{'pt': [500, 500]}], ploskij, (100, 100), (100, 100)) == [{'pt': None}]
    assert MP.podpisi_na_vypryamlennyj(None, ploskij, (1, 1), (1, 1)) is None
