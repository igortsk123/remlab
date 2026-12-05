"""Встройка поиска формы в шаг 1 /try (T-20261202-34-vliv; `vypryamlenie.poisk_dlya_shaga1`, `try_etazhi.podtyazhka_sten(..., vyp_switch=)`; план try-podtyazhka-sten-01 § 17 п. 1).
Синтетика как в test_poisk_formy: прямоугольник 8×6 м, две внутренние стены крестом; лист 560×640 px.
«хороший молчит / плохой ловит»: выключатель ВЫКЛ — None и ни одного нового файла, шаг 1 побайтно как без поиска; верный лист при ВКЛ — не лучше порога, None;
лист повёрнут на 90° и ВКЛ — берём: лист g2 выправлен (доля стен на чернилах выросла), рядом `fit-poisk.json`, в журнале `poisk`; сбой поиска — шаг 1 как раньше."""
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan', 'etazhi'))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan'))
import podtyazhka as P  # noqa: E402
import try_etazhi as TE  # noqa: E402
import vypryamlenie as V  # noqa: E402

from test_poisk_formy import FIT, RV, _plan, _sheet  # noqa: E402


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _plastilin_vykl(tmp_path, monkeypatch):
    """Эти тесты проверяют шаг подтяжки/поиска как есть (синтетика, «побайтно»): пластилин (T-20261202-plastilin, в правилах ВКЛ) здесь явно ВЫКЛ — он двигал бы стены, которые тест не ждёт."""
    import plastilin as _pl
    f = tmp_path / "_plastilin-off.json"
    f.write_text(json.dumps(dict(_pl.load_rules(), vkl_plastilin=False)), encoding="utf-8")
    monkeypatch.setattr(_pl, "RULES_PATH", f)


def _mk(tmp_path, g, vyp_on):
    opus = tmp_path / 'opus'
    (opus / 'overlay').mkdir(parents=True)
    pc, fp, sh = opus / 'plan-clean.json', opus / 'overlay' / 'fit.json', tmp_path / 'sheet.png'
    pc.write_text(json.dumps(_plan(), ensure_ascii=False), encoding='utf-8')
    fp.write_text(json.dumps(dict(FIT, sheet_px=[int(g.shape[1]), int(g.shape[0])])), encoding='utf-8')
    cv2.imwrite(str(sh), g)
    sw, vs = tmp_path / 'podtyazhka.json', tmp_path / 'vypryamlenie.json'
    sw.write_text(json.dumps(dict(P.load_rules(), vkl_b=True)), encoding='utf-8')
    vs.write_text(json.dumps(dict(V.load_rules(), vkl_poisk_formy=vyp_on)), encoding='utf-8')
    return SimpleNamespace(wd=str(tmp_path), sheet=sh), {'plan': str(pc), 'fit': str(fp)}, pc, fp, sw, vs


def test_vyklyuchatel_vykl_none():
    """выключатель ВЫКЛ → None, причина названа, поиск не запускался (poisk_formy.prichina не меняется).
    В правилах репозитория поиск ВКЛ с 02.12 (владелец TG 3383/3384) — ВЫКЛ задаём здесь явно."""
    R = dict(V.load_rules(), vkl_poisk_formy=False)
    V.poisk_formy.prichina = 'не трогали'
    assert V.poisk_dlya_shaga1(_plan(), _sheet(), FIT, R) is None
    assert 'выключено' in V.poisk_dlya_shaga1.prichina and V.poisk_formy.prichina == 'не трогали'


def test_vkl_verhnyaya_privyazka_none():
    """ВКЛ, лист верный: заметно лучше нет — None, причина — из поиска."""
    assert V.poisk_dlya_shaga1(_plan(), _sheet(), FIT, RV) is None
    assert 'заметно лучше' in V.poisk_dlya_shaga1.prichina


def test_vkl_povernutyj_list_beryotsya(tmp_path):
    """лист повёрнут на 90°, ВКЛ: берём — g2 выправлен (доля стен на чернилах после ≫ до), рабочая картинка записана, fun совпадает с fit2."""
    gr = cv2.rotate(_sheet(), cv2.ROTATE_90_CLOCKWISE)
    d0 = V.dolya_na_chernilah(_plan(), gr, FIT)
    r = V.poisk_dlya_shaga1(_plan(), gr, FIT, RV, rabota=tmp_path / 'poisk')
    assert r is not None, V.poisk_dlya_shaga1.prichina
    assert r['g2'].shape == gr.shape and (tmp_path / 'poisk' / 'list-poisk.png').is_file()
    assert r['dolya_g2'] > d0 + 0.3, (d0, r['dolya_g2'])
    assert r['fit_g2']['inliers_share_le_3px'] == round(r['dolya_g2'], 4) and r['poisk_info']['ball_posle'] >= r['poisk_info']['ball_do'] + RV['poisk_prirost_ball']


def test_porog_iz_pravil_a_ne_iz_koda():
    """порог «лучше на ≥ N» — из rules/vypryamlenie.json: с недостижимым порогом повёрнутый лист не берётся, с обычным — берётся."""
    gr = cv2.rotate(_sheet(), cv2.ROTATE_90_CLOCKWISE)
    assert V.poisk_dlya_shaga1(_plan(), gr, FIT, dict(RV, poisk_prirost_ball=5.0)) is None
    assert V.poisk_dlya_shaga1(_plan(), gr, FIT, RV) is not None


def test_provodka_vykl_bez_novyh_faylov_i_tot_zhe_plan(tmp_path):
    """/try: поиск ВЫКЛ — план шага 1 побайтно как без vyp_switch, fit-poisk.json нет, в журнале нет `poisk`."""
    gr = cv2.rotate(_sheet(), cv2.ROTATE_90_CLOCKWISE)
    ctx, col, pc, fp, sw, vs = _mk(tmp_path, gr, False)
    TE.podtyazhka_sten(ctx, col, None, switch=sw, vyp_switch=vs)
    a = pc.read_bytes()
    assert not (fp.parent / 'fit-poisk.json').exists() and 'poisk' not in json.loads((pc.parent / 'podtyazhka.json').read_text(encoding='utf-8'))
    t2 = tmp_path / 'b'
    t2.mkdir()
    ctx2, col2, pc2, fp2, sw2, _ = _mk(t2, gr, False)
    TE.podtyazhka_sten(ctx2, col2, None, switch=sw2)
    assert pc2.read_bytes() == a


def test_provodka_vkl_povernutyj_pishet_fit_poisk(tmp_path):
    """/try: ВКЛ, лист повёрнут: fit-poisk.json рядом (гомография, источник), в журнале `poisk` с баллами; fit.json не тронут; выключили и прогнали снова — файл помечен «не принят»."""
    gr = cv2.rotate(_sheet(), cv2.ROTATE_90_CLOCKWISE)
    ctx, col, pc, fp, sw, vs = _mk(tmp_path, gr, True)
    fraw = fp.read_bytes()
    TE.podtyazhka_sten(ctx, col, None, switch=sw, vyp_switch=vs)
    fpf = fp.parent / 'fit-poisk.json'
    j = json.loads(fpf.read_text(encoding='utf-8'))
    assert j['istochnik'] == 'poisk-formy' and len(j['gomografiya']) == 3 and fp.read_bytes() == fraw
    z = json.loads((pc.parent / 'podtyazhka.json').read_text(encoding='utf-8'))
    assert z['poisk']['ball_posle'] > z['poisk']['ball_do']
    vs.write_text(json.dumps(dict(V.load_rules(), vkl_poisk_formy=False)), encoding='utf-8')
    TE.podtyazhka_sten(ctx, col, None, switch=sw, vyp_switch=vs)
    assert json.loads(fpf.read_text(encoding='utf-8')) == {'found': 'ne_prinyat'}


def test_provodka_sboj_poiska_shag1_kak_ranshe(tmp_path, monkeypatch):
    """поиск упал (исключение) — шаг 1 идёт как раньше, строка в журнал, fit-poisk.json не создан."""
    gr = cv2.rotate(_sheet(), cv2.ROTATE_90_CLOCKWISE)
    ctx, col, pc, fp, sw, vs = _mk(tmp_path, gr, True)

    def boom(*a, **k):
        raise RuntimeError('нет cv2')
    monkeypatch.setattr(V, 'poisk_formy', boom)
    zh = TE.podtyazhka_sten(ctx, col, None, switch=sw, vyp_switch=vs)
    assert zh is not None and not (fp.parent / 'fit-poisk.json').exists()
    assert np.array_equal(cv2.imread(str(ctx.sheet), cv2.IMREAD_GRAYSCALE), gr)


def test_provodka_otdayot_mesto_tolko_pri_prinyatom_poiske(tmp_path):
    """T-20261204-68 Б2: `podtyazhka_sten` отдаёт план ДО подтяжки, выправленный лист и привязку — только когда положение принято."""
    gr = cv2.rotate(_sheet(), cv2.ROTATE_90_CLOCKWISE)
    ctx, col, pc, fp, sw, vs = _mk(tmp_path, gr, True)
    do = json.loads(pc.read_text(encoding='utf-8'))
    m = TE.podtyazhka_sten(ctx, col, None, switch=sw, vyp_switch=vs)['mesto']
    assert json.loads(Path(m['plan']).read_text(encoding='utf-8')) == do
    assert Path(m['sheet2']).is_file() and 'shift_px' in m['fit']
    t2 = tmp_path / 'b'
    t2.mkdir()
    ctx2, col2, _, _, sw2, vs2 = _mk(t2, gr, False)
    assert 'mesto' not in TE.podtyazhka_sten(ctx2, col2, None, switch=sw2, vyp_switch=vs2)
