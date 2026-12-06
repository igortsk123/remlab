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


def _zashchita(ctx, col, zvonki=None):
    """Защита подтяжки нового плана (`try_podtyazhka_novogo`) на готовой папке. Мерка — заглушка: пишет, по какому листу и привязке её позвали (`zvonki`), и сразу отвечает отказом
    («мера сайта не посчиталась: stop»); сборка — ловушка (до неё дело не доходит)."""
    import try_podtyazhka_novogo as PN
    zv = zvonki if zvonki is not None else []
    ov = Path(ctx.opus) / 'vtoroj-prohod' / 'polnyj'
    ov.mkdir(parents=True, exist_ok=True)
    (ov / 'ov-storozh.json').write_text('{}', encoding='utf-8')                                 # замер первого прохода нового плана (без него защита откажет раньше мерки)

    def mera(c, plan_path=None, out=None, mesto=None):
        zv.append(mesto)
        return 'stop'

    def ne_zvat(*a, **k):
        raise AssertionError('не должно звониться')
    return PN.sdelat(ne_zvat, polnyj_fn=mera, install_fn=ne_zvat)(ctx, col, {}, {})


def _gotova(tmp_path, gr, vkl):
    """Папка «как после шага 1 нового плана»: настоящий `podtyazhka_sten` (поиск формы вкл/выкл) + вход подтяжки (ДО)."""
    ctx, col, pc, fp, sw, vs = _mk(tmp_path, gr, vkl)
    ctx.opus, ctx.run = pc.parent, tmp_path / 'run'
    pc.with_name('plan-clean.do-podtyazhki.json').write_text(pc.read_text(encoding='utf-8'), encoding='utf-8')
    TE.podtyazhka_sten(ctx, col, None, switch=sw, vyp_switch=vs)
    return ctx, col, pc, fp


def test_zashchita_meryaet_po_vypryamlennomu_listu_pri_prinyatom_poiske(tmp_path):
    """T-30 fix 3+Б: шаг 1 пишет `fit-poisk.json` рядом с привязкой (`opus/overlay/`), защита раньше искала его рядом с планом (`opus/`) — не видела никогда и мерила по исходному листу
    с простой привязкой (s_FO31vwbW: 0.60 вместо 0.99 по найденному положению). Файл пишет НАСТОЯЩИЙ `podtyazhka_sten` (поиск принят на повёрнутом листе), защиту зовём на его выходе:
    мерку зовут с `poisk-formy/list-poisk.png` и `poisk-formy/fit-g2.json` (тот же лист и привязка, что у шага 1), не с исходным листом и простой привязкой;
    −контроль: поиск не принят (файла нет) — мерка по исходному листу и привязке нового плана, как раньше."""
    import plan_ruki as PRK
    gr = cv2.rotate(_sheet(), cv2.ROTATE_90_CLOCKWISE)
    ctx, col, pc, fp = _gotova(tmp_path, gr, True)
    fpf = fp.parent / 'fit-poisk.json'
    assert fpf.is_file() and json.loads(fpf.read_text(encoding='utf-8'))['istochnik'] == 'poisk-formy'
    assert not (pc.parent / 'fit-poisk.json').exists() and PRK.fit_poisk(fp) == fpf          # настоящий писатель и путь защиты — один и тот же файл
    zv: list = []
    with pytest.raises(RuntimeError, match='мера сайта не посчиталась: stop'):
        _zashchita(ctx, col, zv)
    assert zv and all(Path(m[1]) == pc.parent / 'poisk-formy' / 'list-poisk.png' and Path(m[2]) == pc.parent / 'poisk-formy' / 'fit-g2.json' for m in zv)
    assert Path(zv[0][1]) != Path(ctx.sheet) and Path(zv[0][1]).is_file() and Path(zv[0][2]).is_file()
    t2 = tmp_path / 'b'
    t2.mkdir()
    ctx2, col2, pc2, fp2 = _gotova(t2, gr, False)
    assert not (fp2.parent / 'fit-poisk.json').exists()
    zv2: list = []
    with pytest.raises(RuntimeError, match='мера сайта не посчиталась: stop'):
        _zashchita(ctx2, col2, zv2)
    assert zv2 and all(Path(m[1]) == Path(ctx2.sheet) and Path(m[2]) == fp2 for m in zv2)    # без поиска — исходный лист и привязка плана


def test_zashchita_otkaz_bez_vypryamlennogo_lista_ili_ne_toj_privyazki(tmp_path):
    """Отрицательный контроль Б: поиск принят, но нет `poisk-formy/list-poisk.png` или `fit-g2.json` не от привязки нового плана — отказ при сомнении, до мерки дело не доходит."""
    gr = cv2.rotate(_sheet(), cv2.ROTATE_90_CLOCKWISE)
    ctx, col, pc, fp = _gotova(tmp_path, gr, True)
    pf = pc.parent / 'poisk-formy'
    lst, fg = pf / 'list-poisk.png', pf / 'fit-g2.json'
    assert lst.is_file() and fg.is_file()
    fj = json.loads(fg.read_text(encoding='utf-8'))
    fg.write_text(json.dumps(dict(fj, scale_px_per_unit_cm=fj['scale_px_per_unit_cm'] * 1.07)), encoding='utf-8')      # привязка другого плана / другого k
    zv: list = []
    with pytest.raises(RuntimeError, match='не от привязки нового плана'):
        _zashchita(ctx, col, zv)
    assert zv == []
    fg.write_text(json.dumps(fj), encoding='utf-8')
    os.replace(lst, pf / 'list-poisk.bak')                                                       # выправленного листа нет
    with pytest.raises(RuntimeError, match='выправленный лист|выправленного листа'):
        _zashchita(ctx, col, zv)
    assert zv == []


def test_zashchita_poisk_ne_prinyat_ne_meshaet(tmp_path):
    """Поиск на прошлом проходе принят, на новом плане — нет: `podtyazhka_sten` переписывает файл как `{'found': 'ne_prinyat'}` — мерка по исходному листу и привязке плана (как у sochi, проба №4)."""
    gr = cv2.rotate(_sheet(), cv2.ROTATE_90_CLOCKWISE)
    ctx, col, pc, fp = _gotova(tmp_path, gr, True)                                              # ВКЛ: файл принят
    sw, vs = tmp_path / 'podtyazhka.json', tmp_path / 'vypryamlenie.json'                      # файлы правил из `_mk`
    vs.write_text(json.dumps(dict(V.load_rules(), vkl_poisk_formy=False)), encoding='utf-8')
    TE.podtyazhka_sten(ctx, col, None, switch=sw, vyp_switch=vs)             # ВЫКЛ: файл помечен «не принят»
    assert json.loads((fp.parent / 'fit-poisk.json').read_text(encoding='utf-8')) == {'found': 'ne_prinyat'}
    zv: list = []
    with pytest.raises(RuntimeError, match='мера сайта не посчиталась: stop'):
        _zashchita(ctx, col, zv)
    assert zv and all(Path(m[1]) == Path(ctx.sheet) and Path(m[2]) == fp for m in zv)
