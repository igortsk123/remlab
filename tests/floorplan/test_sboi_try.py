"""Набор воспроизведения сбоев /try (T-20261206-17, план uborka-try-01, ответ Astra otvet-1 § 2; разрешение владельца TG 3663 ❓1).
ОБЯЗАТЕЛЬНЫЙ: без skip (нет данных — ошибка, не пропуск); при правке любого файла tools/floorplan/** его гоняет prepush безусловно (tools/ops/prepush_check.py).
Каждый тест гоняет НАСТОЯЩЕГО писателя и НАСТОЯЩЕГО читателя (файл не кладётся руками по угаданному пути); заглушки — только внешние вызовы (мерка-шпион, сеть нет).
Данные: синтетика (дом 8×6 м, как в test_poisk_formy / test_mesto_plana) и настоящая папка итога kazan-14137580 (tests/floorplan/fixtures/kadr_itog_zamena: plan-clean.json, fit.json, fit-ruki.json, fit-poisk.json, лист).
Что ещё не починено (дыры Д1 и остаток после выправления, ждут стопку T-18) — `xfail(strict=True)` с причиной: починят — тест станет ошибкой XPASS(strict), xfail снять.

Случаи запроса Astra § 2 → тесты:
  1 сырое число между гранями ........ test_s1_*   2 путь fit-poisk ..................... test_s2_*   3 код задания ≠ назначенный ..... test_s3_*
  4 «no sheet fit» при fit-ruki ...... test_s4_*   5 заглушки скрыли связку .............. test_s5_*   6 выключатель умолчание ≠ репо ... test_s6_*
  7 старый остаток после выправления . test_s7_*   8 шум модели (протокол: код не шумит) .. test_s8_*
  + замена принята/отклонена ......... test_z_*    правки человека ....................... test_r_*   выправление / нет / чужой артефакт ... test_s2_*, test_s4_*, test_r_*"""
import importlib.util
import inspect
import json
import os
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import list_plana as LP  # noqa: E402
import mesto_plana as MP  # noqa: E402
import plan_ruki as PRK  # noqa: E402
import podtyazhka_posle as PP  # noqa: E402
import try_etazhi as TE  # noqa: E402
import try_vtoroj_prohod as VT  # noqa: E402
import vypryamlenie as V  # noqa: E402
import zamena as Z  # noqa: E402
from test_poisk_formy import FIT, RV, _plan, _sheet  # noqa: E402,F401  (синтетика поиска формы)
from test_poisk_shag1 import _gotova, _mk, _zashchita  # noqa: E402  (настоящий шаг 1 и защита подтяжки нового плана)
from test_mesto_plana import FIT as FIT_M, SNAP, WALLS, _list, _plan as _plan_m  # noqa: E402  (синтетика мерки)
import test_kadr_proverki as TK  # noqa: E402  (папка итога kazan-14137580 и перехват подписей кадра)
import tolshchina as TL  # noqa: E402

ITOG = TK.ITOG


def _est_dannye():
    """нет данных — ОШИБКА (не skip): обязательный набор не должен молча пропадать."""
    for p in (ITOG / 'plan-clean.json', ITOG / 'list.jpg', ITOG / 'overlay' / 'fit.json', ITOG / 'overlay' / 'fit-ruki.json', ITOG / 'overlay' / 'fit-poisk.json', SNAP / 'overlay_status_config.json'):
        assert p.is_file(), 'нет данных набора сбоев: %s' % p


def test_s0_dannye_na_meste():
    _est_dannye()


# --- 1. сырое число между гранями -------------------------------------------------------------------------------------------------------------------
def _dvojnoj_list(gap=14):
    """лист, где каждая стена — ДВЕ грани с просветом (как реальный чертёж); ось плана — посередине между ними."""
    rng = np.random.default_rng(3)
    g = rng.integers(225, 245, (560, 640), dtype=np.uint8)
    topx, _s = TL.to_px_fn(FIT_M)
    liniya = np.zeros_like(g)
    for _i, a, b in WALLS:
        p, q = np.asarray(topx(np.array([a, b], float)))
        d = np.array([q[1] - p[1], p[0] - q[0]], float)
        d = d / (np.hypot(*d) or 1.0) * gap / 2
        for s in (+1, -1):  # две грани по 3 px, просвет 14 px — стена плана (≈ 8 px) между гранями
            cv2.line(liniya, tuple(int(round(v)) for v in p + s * d), tuple(int(round(v)) for v in q + s * d), 1, 3)
    g[liniya == 1] = rng.integers(20, 60, int(liniya.sum()), dtype=np.uint8)
    return g


def test_s1_ploskost_mezhdu_granyami_zaschitana_v_dopuske_mesta(tmp_path):
    """настоящая мерка допуска места (`mesto_po_granyam`, снимок `etazhi/steny/work`): ось между двух граней — «легло» по граням."""
    list_png = tmp_path / 'list.png'
    cv2.imwrite(str(list_png), _dvojnoj_list())
    r = MP.mesto_po_granyam(_plan_m(), list_png, FIT_M, SNAP, tmp_path / 'out')
    assert r['est'] is True and r['po_granyam'] > 0.9, r


def _chislo_sajta(tmp_path, pravila=None, monkeypatch=None):
    """настоящая цепочка числа сайта: замер колонки (`mesto_po_granyam` пишет walls.csv, отдаёт `на_линии` — то, что кладёт в overlay.json) → настоящий читатель `try_vtoroj_prohod.mesto`
    (его число сравнивает защита подтяжки) с правилами РЕПО или подменёнными в tmp. → (число читателя, мерка по граням того же замера)."""
    list_png = tmp_path / 'list.png'
    cv2.imwrite(str(list_png), _dvojnoj_list())
    r = MP.mesto_po_granyam(_plan_m(), list_png, FIT_M, SNAP, tmp_path / 'out')
    assert r['est'] is True and r['po_granyam'] > 0.9, r
    ov = {'overlay_status': 'легло', 'на_линии': r['na_linii']}
    kw = {'walls_csv': tmp_path / 'out' / 'walls.csv'} if 'walls_csv' in inspect.signature(VT.mesto).parameters else {}      # в main читатель принимает только overlay (стопка T-18 добавляет walls_csv)
    if pravila is not None:
        monkeypatch.setattr(PP, 'load_rules', lambda *a, **k: pravila)
    return VT.mesto(ov, **kw)['na_linii'], r['po_granyam']


@pytest.mark.xfail(strict=True, raises=AssertionError, reason='Д-сырое число (совет 266, Astra § 3; советник 272 п.6): число сайта у настоящего читателя `try_vtoroj_prohod.mesto` при правилах репо (ключ `mera_po_granyam` '
                   'ВЫКЛ) — осевое, на двойной линии занижено (0.297 против 0.996). Включат ключ в репо (стопка T-18, T-14) — XPASS(strict), снять xfail.')
def test_s1_chislo_sajta_ne_zanizheno_na_dvojnoj_linii(tmp_path):
    chislo, po_granyam = _chislo_sajta(tmp_path)
    assert chislo >= po_granyam - 0.05, (chislo, po_granyam)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason='проверка ключа (советник 272 п.6): в main у читателя нет ветки «по граням» (`try_vtoroj_prohod.mesto` без walls_csv/ключа — стопка T-18, ветка '
                   'origin/T-20261206-18-fix2); на ветке стопки при ВКЛ в tmp-правилах тест ПРОХОДИТ. Влили стопку — XPASS(strict), снять xfail.')
def test_s1_klyuch_vkl_chislo_sajta_po_granyam(tmp_path, monkeypatch):
    chislo, po_granyam = _chislo_sajta(tmp_path, dict(PP.load_rules(), mera_po_granyam=True), monkeypatch)
    assert chislo >= po_granyam - 0.05, (chislo, po_granyam)


# --- 2. путь fit-poisk: писатель и читатель — один файл; выправление; нет/чужой артефакт ------------------------------------------------------------
def test_s2_pisatel_i_chitatel_fit_poisk_odin_fajl(tmp_path):
    """настоящий `podtyazhka_sten` (поиск принят) пишет; настоящие `plan_ruki.fit_poisk` и `list_plana.list_po_progonu` и защита подтяжки нового плана читают ТОТ ЖЕ файл."""
    gr = cv2.rotate(_sheet(), cv2.ROTATE_90_CLOCKWISE)
    ctx, col, pc, fp = _gotova(tmp_path, gr, True)
    fpf = fp.parent / 'fit-poisk.json'
    assert fpf.is_file() and PRK.fit_poisk(fp) == fpf and not (pc.parent / 'fit-poisk.json').exists()
    lp = LP.list_po_progonu(pc.parent, gr)
    assert lp['vypryamlen'] is True and lp['put'].endswith('list-poisk.png')
    zv: list = []
    with pytest.raises(RuntimeError, match='мера сайта не посчиталась: stop'):
        _zashchita(ctx, col, zv)
    assert zv and all(Path(m[1]) == pc.parent / 'poisk-formy' / 'list-poisk.png' and Path(m[2]) == pc.parent / 'poisk-formy' / 'fit-g2.json' for m in zv)


def test_s2_vypryamlenie_lista_dolya_na_chernilah_vyrosla(tmp_path):
    """выправление: лист g2 после принятого поиска ложится на план (доля стен на чернилах ≫ до), рабочий лист записан на диск."""
    gr = cv2.rotate(_sheet(), cv2.ROTATE_90_CLOCKWISE)
    d0 = V.dolya_na_chernilah(_plan(), gr, FIT)
    ctx, col, pc, fp = _gotova(tmp_path, gr, True)
    g2 = cv2.imread(str(pc.parent / 'poisk-formy' / 'list-poisk.png'), cv2.IMREAD_GRAYSCALE)
    fit2 = json.loads((pc.parent / 'poisk-formy' / 'fit-g2.json').read_text(encoding='utf-8'))
    assert V.dolya_na_chernilah(_plan(), g2, fit2) > d0 + 0.3


@pytest.mark.parametrize('chto', ['net_lista', 'chuzhaya_privyazka'])
def test_s2_net_ili_chuzhoj_artefakt_otkaz(tmp_path, chto):
    """нет выправленного листа / fit-g2 не от привязки нового плана — защита отказывает ДО мерки (отказ при сомнении)."""
    gr = cv2.rotate(_sheet(), cv2.ROTATE_90_CLOCKWISE)
    ctx, col, pc, fp = _gotova(tmp_path, gr, True)
    pf = pc.parent / 'poisk-formy'
    if chto == 'net_lista':
        os.replace(pf / 'list-poisk.png', pf / 'list-poisk.bak')
        zhdu = 'выправленн'
    else:
        fj = json.loads((pf / 'fit-g2.json').read_text(encoding='utf-8'))
        (pf / 'fit-g2.json').write_text(json.dumps(dict(fj, scale_px_per_unit_cm=fj['scale_px_per_unit_cm'] * 1.07)), encoding='utf-8')
        zhdu = 'не от привязки нового плана'
    zv: list = []
    with pytest.raises(RuntimeError, match=zhdu):
        _zashchita(ctx, col, zv)
    assert zv == []


# --- 3. код задания ≠ назначенный ------------------------------------------------------------------------------------------------------------------
def test_s3_pasport_zadaniya_nesyot_kod_relizu():
    """дыра Д3 закрыта T-19 (влита в main): содержательные проверки паспорта (SHA кода родителя/ребёнка/результата, «грязная» копия) — tests/floorplan/test_pasport_zadaniya.py; здесь только якорь набора: модуль на месте."""
    assert importlib.util.find_spec('pasport_zadaniya') is not None


# --- 4. «no sheet fit» при fit-ruki; нет артефакта ----------------------------------------------------------------------------------------------------
def test_s4_kadr_itoga_po_fit_ruki_a_ne_no_sheet_fit(tmp_path, monkeypatch):
    """настоящая папка итога kazan-14137580 (после правок человека и поиска) → настоящий `kadr_proverki.zapisat`: подпись «fit-ruki.json: 0.962 px/cm», не «no sheet fit»."""
    run, opus = TK.itog_run(tmp_path)
    got = TK.texts(monkeypatch)
    assert TK.K.zapisat(opus, run, 'try-X') is None
    assert not any('no sheet fit' in t for t in got) and any('fit-ruki.json: 0.962 px/cm' in t for t in got) and any('fit-poisk' in t for t in got)


def test_s4_net_privyazki_chestno_no_sheet_fit(tmp_path, monkeypatch):
    run, opus = TK.itog_run(tmp_path, bez=('fit-ruki.json', 'fit.json'))
    got = TK.texts(monkeypatch)
    assert TK.K.zapisat(opus, run, 'try-X') is None
    assert any('no sheet fit' in t for t in got) and not any('px/cm' in t for t in got)


# --- 5. заглушки скрыли сломанную связку: полный повтор через настоящих соседей ---------------------------------------------------------------------------
def test_s5_polnyj_povtor_shag1_potom_zashchita_v_konfiguracii_repo(tmp_path):
    """шаг 1 с ЖИВЫМИ правилами репозитория (пластилин, поиск формы как в main — без подмены выключателей) → защита читает его выход; план и привязка защиты — те, что записал шаг 1."""
    gr = cv2.rotate(_sheet(), cv2.ROTATE_90_CLOCKWISE)
    ctx, col, pc, fp = _gotova(tmp_path, gr, True)
    z = json.loads((pc.parent / 'podtyazhka.json').read_text(encoding='utf-8'))
    assert z.get('poisk'), 'поиск формы в журнале шага 1'
    zv: list = []
    with pytest.raises(RuntimeError, match='мера сайта не посчиталась: stop'):
        _zashchita(ctx, col, zv)
    assert zv and all(Path(m[1]).name == "list-poisk.png" and Path(m[2]).name == "fit-g2.json" and Path(m[0]).is_file() for m in zv)


# --- 6. выключатель: умолчание кода ≠ репо ---------------------------------------------------------------------------------------------------------


def test_s6_umolchanie_koda_vykl_a_repo_zadano_yavno(tmp_path):
    """нет файла правил / нет ключа → ВЫКЛ (умолчание кода); репо — то, что записано в `rules/try-po-mestu.json`; тест фиксирует ОБА и сочетание «остаток после поиска ВЫКЛ» (T-12: ВКЛ хуже по мере)."""
    assert TE.po_mestu_vkl(tmp_path / 'net.json') == {'ostatok': False, 'odno': False}
    f = tmp_path / 'bez-klyucha.json'
    f.write_text('{}', encoding='utf-8')
    assert TE.po_mestu_vkl(f) == {'ostatok': False, 'odno': False}
    repo = TE.po_mestu_vkl()
    assert repo['ostatok'] is False, 'T-20261206-12: ostatok_posle_poiska ВКЛ даёт cheboksary хуже по мере — включать только осознанно (обновить этот тест вместе с решением директора)'
    R = json.loads(TE.PO_MESTU_RULES.read_text(encoding='utf-8'))
    assert {k for k, v in R.items() if isinstance(v, dict) and 'enabled' in v} >= {'ostatok_posle_poiska', 'odno_mesto', 'po_mestu'}


# --- 7. старый остаток после выправления ------------------------------------------------------------------------------------------------------------
@pytest.mark.xfail(strict=True, raises=AssertionError, reason='остаток привязки после поиска формы (T-20261206-10/12): `ostatok_posle_poiska` ВЫКЛ → шаг 1 читает остаток НЕ с выправленного листа; контракт «остаток связан с листом и привязкой» — '
                   'T-15 (загрузчик состояния). Починят — снять xfail.')
def test_s7_ostatok_fit_g2_soglasovan_s_vypryamlennym_listom(tmp_path):
    gr = cv2.rotate(_sheet(), cv2.ROTATE_90_CLOCKWISE)
    ctx, col, pc, fp, sw, vs = _mk(tmp_path, gr, True)
    ctx.opus, ctx.run = pc.parent, tmp_path / 'run'
    ctx.py, ctx.vdir = sys.executable, SNAP                      # шаг «наложение по найденному положению» (T-16) берёт интерпретатор и снимок из ctx
    pc.with_name('plan-clean.do-podtyazhki.json').write_text(pc.read_text(encoding='utf-8'), encoding='utf-8')
    fit0 = json.loads(fp.read_text(encoding='utf-8'))
    fp.write_text(json.dumps(dict(fit0, residual_median_px=60.0, residual_mean_px_capped=40.0, inliers_share_le_3px=0.05)), encoding='utf-8')     # остаток ДО выправления: лист повёрнут, стены мимо
    TE.podtyazhka_sten(ctx, col, None, switch=sw, vyp_switch=vs)
    pf = pc.parent / 'poisk-formy'
    fit2 = json.loads((pf / 'fit-g2.json').read_text(encoding='utf-8'))
    g2 = cv2.imread(str(pf / 'list-poisk.png'), cv2.IMREAD_GRAYSCALE)
    plan = json.loads((pc.parent / 'plan-clean.do-podtyazhki.json').read_text(encoding='utf-8'))
    zanovo = MP.fit_s_ostatkom(plan, g2, fit2)
    assert abs(float(fit2['residual_median_px']) - float(zanovo['residual_median_px'])) < 0.5


# --- 8. шум: протокол — сам код после модели шума не добавляет ---------------------------------------------------------------------------------------
def test_s8_kod_posle_modeli_determinirovan_a_a(tmp_path):
    """A/A: одно и то же сохранённое чтение через настоящий шаг 1 дважды (репо-правила) → план побайтно один и тот же; значит разброс прогонов — от модели, а не от кода после неё."""
    gr = cv2.rotate(_sheet(), cv2.ROTATE_90_CLOCKWISE)
    a = tmp_path / 'a'
    b = tmp_path / 'b'
    a.mkdir()
    b.mkdir()
    ctx, col, pc, fp = _gotova(a, gr, True)
    ctx2, col2, pc2, fp2 = _gotova(b, gr, True)
    assert pc.read_bytes() == pc2.read_bytes()
    assert (fp.parent / 'fit-poisk.json').read_bytes() == (fp2.parent / 'fit-poisk.json').read_bytes()


# --- правки человека -------------------------------------------------------------------------------------------------------------------------------
def test_r_fit_ruki_soglasovan_s_zhurnalom_pravok(tmp_path):
    """привязка после правок: `fit-ruki.json` берётся, только если его масштаб = масштаб fit / k журнала (настоящая папка итога); чужой k — ошибка, нет журнала — по умолчанию fit-ruki."""
    ov = tmp_path / 'overlay'
    ov.mkdir()
    for n in ('fit.json', 'fit-ruki.json'):
        (ov / n).write_bytes((ITOG / 'overlay' / n).read_bytes())
    s0 = json.loads((ov / 'fit.json').read_text(encoding='utf-8'))['scale_px_per_unit_cm']
    s1 = json.loads((ov / 'fit-ruki.json').read_text(encoding='utf-8'))['scale_px_per_unit_cm']
    zh = tmp_path / 'ruki.json'
    zh.write_text(json.dumps({'k': s0 / s1}), encoding='utf-8')
    assert PRK.fit_posle_pravok(ov / 'fit.json', None, zh) == ov / 'fit-ruki.json'
    zh.write_text(json.dumps({'k': 1.0}), encoding='utf-8')
    with pytest.raises(ValueError, match='не от этих правок'):
        PRK.fit_posle_pravok(ov / 'fit.json', None, zh)
    assert PRK.fit_posle_pravok(ov / 'fit.json', {'fit': str(ov / 'fit-ruki.json')}, None) == ov / 'fit-ruki.json'
    assert PRK.fit_posle_pravok(ov / 'fit.json', None, None) == ov / 'fit.json'


def test_r_masshtab_plana_kak_pravka_cheloveka():
    """настоящая `plan_ruki.masshtab`: план × k — стены и привязка согласованы (длина стены × k), вход не изменён."""
    p = json.loads((ITOG / 'plan-clean.json').read_text(encoding='utf-8'))
    w = p['levels'][0]['walls'][0]
    L0 = float(np.hypot(w['to'][0] - w['from'][0], w['to'][1] - w['from'][1]))
    q = PRK.masshtab(p, 1.05)
    w1 = q['levels'][0]['walls'][0]
    assert abs(float(np.hypot(w1['to'][0] - w1['from'][0], w1['to'][1] - w1['from'][1])) - L0 * 1.05) < 1e-6
    assert p['levels'][0]['walls'][0] == w


# --- замена принята / отклонена: настоящая мерка (подпроцесс снимка) → В3 → решение ---------------------------------------------------------------------
def _ocenka(tmp_path, plan, tag):
    list_png, plan_p, fit_p = tmp_path / 'list.png', tmp_path / (tag + '-plan.json'), tmp_path / 'fit.json'
    cv2.imwrite(str(list_png), _list())
    plan_p.write_text(json.dumps(plan), encoding='utf-8')
    fit_p.write_text(json.dumps(FIT_M), encoding='utf-8')
    iz = Z.izmerit(str(plan_p), str(list_png), str(fit_p), str(tmp_path / tag), str(SNAP))
    st = iz['kolonka'].get('overlay_status') or iz['kolonka'].get('status')
    g = cv2.imread(str(list_png), cv2.IMREAD_GRAYSCALE)
    return {'plan': plan, 'fit': FIT_M, 'klassy': iz['nyneshnie'], 'ocenka': Z.ocenit(plan, g, FIT_M, st, iz['nyneshnie'])}


def test_z_zamena_reshaetsya_po_nastoyashchej_merke(tmp_path):
    """нынешний план сдвинут (нехороший), новый на своём месте: В3 считает настоящая цепочка (`izmerit` → `ocenit`), решает `reshit`; −контроль — хороший нынешний не трогают, плохой новый не ставят."""
    plohoj, horoshij = _ocenka(tmp_path, _plan_m(dx=65.0, dy=55.0), 'p'), _ocenka(tmp_path, _plan_m(), 'h')
    assert plohoj['ocenka']['horoshij'] is False and horoshij['ocenka']['horoshij'] is True, (plohoj['ocenka'], horoshij['ocenka'])
    ok, pochemu, prov = Z.reshit(plohoj, horoshij)
    kody = {p['kod']: p['ok'] for p in prov}
    assert kody['staryj_nehoroshij'] is True and kody['novyj_horoshij'] is True, (pochemu, kody)
    ok2, pochemu2, _ = Z.reshit(horoshij, plohoj)                 # наоборот: нынешний хороший, новый плохой — отказ
    assert ok2 is False and pochemu2.startswith('не заменён: ')
    ok3, pochemu3, _ = Z.reshit(horoshij, horoshij)               # хорошие не трогаем
    assert ok3 is False and 'хорошие не трогаем' in pochemu3
    assert ok is True or pochemu.startswith('не заменён: не прошло'), pochemu
