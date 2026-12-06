"""Мера сайта «по граням» в защите подтяжки (T-20261206-14, совет 266, владелец TG 3596). $0, без сети.
Настоящие замеры шага 1 первого прохода (T-20261206-12, r5): `tests/floorplan/fixtures/mera_po_granyam/<лист>/{do,posle}/{overlay.json,walls.csv}` — мера сайта плана ДО и ПОСЛЕ подтяжки.
Ось стены, которую подтяжка/пластилин ставит в СЕРЕДИНУ двойной/толстой линии листа, сырое число сайта `на_линии` (чернила ПОД осью) штрафует до 0; `на_линии_по_граням` засчитывает такую стену целиком.
ТЕНЬ (директор 06.12 по Astra: «по граням» засчитывает и стену между своей и чужой линией): ключ `mera_po_granyam` ВЫКЛ — решает сырое число, по граням лежит рядом свидетелем; ВКЛ — решает по граням.
ramenskoe: сырое 0,646 → 0,169, по граням 0,770 → 0,869 (при ВКЛ не хуже); cheboksary: статус «легло» → «не легло» — откат остаётся и при ВКЛ; kazan-7723203: по граням падает — откат остаётся;
krasnodar (стен «между гранями» нет): число то же при ВКЛ и ВЫКЛ. −контроль: поля нет — счёт из walls.csv; нет walls.csv — отказ при сомнении (ВКЛ, strogo); ВЫКЛ — ответ как до T-14."""
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / 'tools' / 'floorplan'))
sys.path.insert(0, str(HERE.parent.parent / 'tools' / 'floorplan' / 'etazhi'))
import podtyazhka_posle as PP  # noqa: E402
import try_vtoroj_prohod as VT  # noqa: E402

FX = HERE / 'fixtures' / 'mera_po_granyam'
RULES = PP.load_rules()
VKL = dict(RULES, mera_po_granyam=True)


def _zamer(name, vid):
    d = FX / name / vid
    return json.loads((d / 'overlay.json').read_text(encoding='utf-8')), d / 'walls.csv'


def _mesto(name, vid, po_granyam):
    ov, csv = _zamer(name, vid)
    return VT.mesto(ov, csv, strogo=True, po_granyam=po_granyam)


def _huzhe(name, rules, po_granyam):
    """`_mera_sajta_huzhe` на настоящих замерах ДО/ПОСЛЕ листа: → (причина отката | None, журнал)."""
    m0, m1 = _mesto(name, 'do', po_granyam), _mesto(name, 'posle', po_granyam)
    zh: dict = {}
    return PP._mera_sajta_huzhe({}, {'itog': 1}, lambda p: m1, m0, rules, zh), zh


def test_klyuch_vykl_v_pravilah():
    assert RULES['mera_po_granyam'] is False


def test_ramenskoe_syroe_vykl_hudshe_po_granyam_vkl_ne_hudshe():
    syroe, zh = _huzhe('ramenskoe-14604549', RULES, po_granyam=False)
    assert syroe and 'на линии ниже' in syroe and '0.646' in syroe and '0.169' in syroe           # ВЫКЛ: решает сырое — лживое «хуже» (ось в середине двойной линии)
    assert zh['mera_sajta_chisla']['reshaet'] == 'сырое' and zh['mera_sajta_chisla']['ten_po_granyam_huzhe'] is False     # тень: по граням не хуже
    assert zh['mera_sajta_chisla']['po_granyam'] == [0.77, 0.869] and zh['mera_sajta_chisla']['syroe'] == [0.646, 0.169] and zh['mera_sajta_chisla']['pokryto'] == [0.546, 0.907]
    po_gr, zh2 = _huzhe('ramenskoe-14604549', VKL, po_granyam=True)
    assert po_gr is None and zh2['mera_sajta_chisla']['reshaet'] == 'по граням'                    # ВКЛ: 0,770 → 0,869 — не хуже
    assert zh2['mera_sajta']['do']['na_linii'] == 0.77 and zh2['mera_sajta']['posle']['na_linii'] == 0.869 and zh2['mera_sajta']['posle']['na_linii_syroe'] == 0.169


def test_cheboksary_status_hudshe_otkat_ostaetsya_pri_vkl():
    r, zh = _huzhe('cheboksary-14195041', VKL, po_granyam=True)
    assert r and 'статус хуже' in r and 'легло' in r and 'не легло' in r
    assert zh['mera_sajta_chisla']['po_granyam'] == [0.736, 0.685] and zh['mera_sajta_chisla']['pokryto'] == [0.626, 0.902]


@pytest.mark.parametrize('name,do,posle', [('kazan-7723203', 0.676, 0.574), ('kazan-14704918', 0.868, 0.835), ('sterlitamak-13840752', 0.9, 0.868), ('sterlitamak-13882531', 0.958, 0.948)])
def test_po_granyam_padaet_otkat_ostaetsya(name, do, posle):
    r, zh = _huzhe(name, VKL, po_granyam=True)
    assert r and 'на линии ниже' in r and '%.3f → %.3f' % (do, posle) in r
    assert zh['mera_sajta_chisla']['ten_po_granyam_huzhe'] is True


def test_list_bez_mezhdu_granyam_chislo_to_zhe():
    a, b = _mesto('krasnodar-13745956', 'do', False), _mesto('krasnodar-13745956', 'do', True)
    assert a['na_linii'] == b['na_linii'] == 0.931 and a['na_linii_syroe'] == a['na_linii_po_granyam'] == 0.931
    assert _huzhe('krasnodar-13745956', VKL, True)[0] is None and _huzhe('krasnodar-13745956', RULES, False)[0] is None


def test_vykl_reshaet_syroe_po_granyam_svidetelem():
    m = _mesto('ramenskoe-14604549', 'posle', False)
    assert m['na_linii'] == 0.169 and m['na_linii_po_granyam'] == 0.869 and m['na_linii_syroe'] == 0.169 and m['pokryto'] == 0.907 and m['na_linii_istochnik'] == 'overlay.json'
    m = _mesto('ramenskoe-14604549', 'posle', True)
    assert m['na_linii'] == 0.869 and m['status'] == 'легло'


def test_polya_net_schet_iz_walls_csv():
    ov, csv = _zamer('ramenskoe-14604549', 'posle')
    chislo = ov.pop('на_линии_по_граням')
    m = VT.mesto(ov, csv, strogo=True, po_granyam=True)
    assert m['na_linii_istochnik'] == 'walls.csv' and m['na_linii'] == pytest.approx(chislo, abs=1e-3) and m['na_linii_syroe'] == 0.169


def test_net_walls_csv_otkaz_pri_somnenii():
    ov, _ = _zamer('ramenskoe-14604549', 'posle')
    ov.pop('на_линии_по_граням')
    with pytest.raises(ValueError, match='отказ при сомнении'):
        VT.mesto(ov, None, strogo=True, po_granyam=True)
    with pytest.raises(ValueError):
        VT.mesto(ov, FX / 'net' / 'walls.csv', strogo=True, po_granyam=True)
    m = VT.mesto(ov, None, strogo=False, po_granyam=True)                     # не защита (запись, текст) — число сырое, с пометкой
    assert m['na_linii'] == 0.169 and m['na_linii_po_granyam'] is None and m['na_linii_istochnik'].startswith('сырое')
    assert VT.mesto(ov, None, po_granyam=False) == {'status': 'легло', 'na_linii': 0.169}   # ВЫКЛ и нечего считать — ответ как до T-14


def test_mera_sajta_bez_polya_i_bez_walls_vkl_otkat_v_zashchite():
    """защита сама не знает про strogo: мера, бросившая ValueError, — отказ при сомнении (`podtyanut_posle` ловит сбой меры и откатывает лист)."""
    ov, _ = _zamer('ramenskoe-14604549', 'posle')
    ov.pop('на_линии_по_граням')

    def mera(plan):
        return VT.mesto(ov, None, strogo=True, po_granyam=True)
    zh: dict = {}
    with pytest.raises(ValueError):
        PP._mera_sajta_huzhe({}, {'itog': 1}, mera, None, VKL, zh)


def test_stena_huzhe_mezhdu_granyam():
    """правило 5 (б), совет 266: доля сравнивается, только если стена мерилась одним способом (между_гранями пусто в обоих или заполнено в обоих); ключ ВЫКЛ — как до T-14."""
    na = 'на линии'
    rr = dict(RULES, stena_dolya_po_sajtu=True)
    rv = dict(rr, mera_po_granyam=True)
    s0, s1 = [na, 1.0, None], [na, 0.0, 0.9]               # с грани в середину двойной линии: доля под осью 1,0 → 0, класс тот же
    assert PP.stena_huzhe(s0, s1, rv) is None              # ВКЛ: способ сменился — судится только класс
    assert PP.stena_huzhe(s0, s1, rr) and 'доля на чернилах' in PP.stena_huzhe(s0, s1, rr)          # ВЫКЛ: как до T-14 (ложное «хуже»)
    assert PP.stena_huzhe([na, 0.1, 0.9], [na, 0.0, 0.7], rv) == 'доля между гранями 0.90 → 0.70'     # заполнено в обоих — сравниваем «между гранями»
    assert PP.stena_huzhe([na, 0.1, 0.9], [na, 0.0, 0.88], rv) is None
    assert PP.stena_huzhe([na, 0.9, None], [na, 0.7, None], rv) == 'доля на чернилах 0.90 → 0.70'     # пусто в обоих — доли под осью
    assert PP.stena_huzhe([na, 0.9], [na, 0.7], rv) == 'доля на чернилах 0.90 → 0.70'                 # короткая запись (без третьего) — как раньше
    assert PP.stena_huzhe([na, 0.5, 0.9], ['сдвинута', 0.0, None], rv) and PP.stena_huzhe([na, 0.5, 0.9], ['сдвинута', 0.0, None], rv).startswith('класс')    # класс — главный признак


def test_steny_sajta_mezhdu_granyam_tretim_elementom():
    s = PP.steny_sajta(FX / 'ramenskoe-14604549' / 'do' / 'walls.csv')
    assert s['w_bot3'] == ['на линии', 0.607, 0.801] and s['w_top1'] == ['на линии', 0.863, None]
