"""Z167-n30: две меры из названия (только divan.ru, только по типу) и круглые («Форма: Круглая» → Ш = Г = диаметр). Названия и меры — настоящие товары из 67 (разбор a3 n28)."""
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..')))
from tools.scout.konveyer import razmery_istochniki as RI  # noqa: E402

DIVAN = '112923:1'


def test_divan_shkaf_komod_tv_stellazh_shirina_na_vysotu():
    for rol, name, sh, v in (('комод', 'Комод divan.ru Энзо 80x79 Светло-бежевый/Оливковый · артикул 1', 80, 79),
                             ('тв-тумба', 'ТВ-тумба divan.ru Дигарс 143x60 Терракотовый', 143, 60),
                             ('стеллаж', 'Стеллаж divan.ru Руффи 88x178 Латте', 88, 178),
                             ('стеллаж', 'Стеллаж divan.ru Кейн 6-75x75 Латте', 75, 75),                  # «6-» — номер модели, не размер
                             ('шкаф', 'Распашной шкаф divan.ru Флавир 3-120x250 Букле Кремовый', 120, 250),
                             ('витрина', 'Витрина X 90x190', 90, 190), ('зеркало', 'Зеркало Y 60x160', 60, 160)):
        z = RI.dve_mery_iz_nazvaniya(DIVAN, rol, name)
        assert (z['sh'], z['v']) == (sh, v) and 'g' not in z, (name, z)


def test_divan_stol_i_stul_shirina_na_glubinu():
    z = RI.dve_mery_iz_nazvaniya(DIVAN, 'стол обеденный', 'Кухонный стол divan.ru Лоис 200x90 Древесный черный')
    assert (z['sh'], z['g']) == (200, 90) and 'v' not in z
    z = RI.dve_mery_iz_nazvaniya(DIVAN, 'Стол обеденный ', 'Кухонный стол divan.ru Маунт 140x80 Ясень')
    assert (z['sh'], z['g']) == (140, 80)
    assert RI.dve_mery_iz_nazvaniya(DIVAN, 'стул', 'Стул X 45x50')['g'] == 50


def test_ne_divan_iz_nazvaniya_ne_beryom():
    for mid in ('93965', '900001', '114082', '40', ''):                    # hoff / tvoydom / ormatek / прочие: доли подтверждения нет
        assert RI.dve_mery_iz_nazvaniya(f'{mid}:1', 'комод', 'Комод 80x79') is None, mid
    assert RI.dve_mery_iz_nazvaniya('', 'комод', 'Комод 80x79') is None and RI.dve_mery_iz_nazvaniya(None, 'комод', 'Комод 80x79') is None


def test_tipy_bez_podtverzhdeniya_ne_beryom():
    for rol in ('консоль', 'обувница', 'вешалка', 'тумба', 'полка', 'диван', 'кресло', 'пуф', 'подушка', ''):         # полка 84 %, остальных нет в таблице
        assert RI.dve_mery_iz_nazvaniya(DIVAN, rol, 'Товар 60x107 Латте') is None, rol


def test_troyka_odno_chislo_i_chuzhie_chisla_ne_para():
    assert RI.dve_mery_iz_nazvaniya(DIVAN, 'шкаф', 'Шкаф 120x60x200') is None                         # тройка — не пара
    assert RI.dve_mery_iz_nazvaniya(DIVAN, 'шкаф', 'Шкаф Мелоу 90') is None
    assert RI.dve_mery_iz_nazvaniya(DIVAN, 'шкаф', 'Шкаф 09x60') is None                                # меньше 10 см — не размер
    assert RI.dve_mery_iz_nazvaniya(DIVAN, 'шкаф', 'Шкаф 900x60') is None                              # больше 400 см
    assert RI.dve_mery_iz_nazvaniya(DIVAN, 'шкаф', None) is None


def test_dobrat_dopolnyaet_tolko_nedostayushchee_i_pishet_istochnik():
    dop = {'kartochki': {DIVAN: {'role': 'комод', 'name': 'Комод divan.ru Энзо 80x79'}}}
    rz = RI.dobrat({'g': 41.0}, DIVAN, dop)
    assert (rz['sh'], rz['g'], rz['v']) == (80.0, 41.0, 79.0)
    assert 'название «80x79»' in rz['istochnik']['sh'] and rz['istochnik']['v'] == rz['istochnik']['sh'] and 'g' not in rz['istochnik']
    rz = RI.dobrat({'sh': 100.0, 'g': 40.0}, DIVAN, dop)                                              # известную меру не перебиваем
    assert (rz['sh'], rz['g'], rz['v']) == (100.0, 40.0, 79.0)
    assert RI.dobrat({'g': 41.0}, '93965:1', {'kartochki': {'93965:1': {'role': 'комод', 'name': 'Комод 80x79'}}}) == {'g': 41.0}
    assert RI.dobrat({'g': 41.0}, DIVAN, {}) == {'g': 41.0}                                           # нет названия/роли — ничего не придумываем


def test_dobrat_nazvanie_posle_mcp_i_stranicy():
    dop = {'kartochki': {DIVAN: {'role': 'комод', 'name': 'Комод Энзо 80x79'}}, 'razmery_mcp': {DIVAN: {'sh': 82.0, 'g': 40.0, 'v': 78.0, 'istochnik': 'mcp'}}}
    rz = RI.dobrat({}, DIVAN, dop)
    assert (rz['sh'], rz['g'], rz['v']) == (82.0, 40.0, 78.0), 'MCP впереди названия'
    assert RI.PORYADOK[-1][0] == 'razmery_nazvanie'


def test_dobrat_nazvanie_posle_stranicy_dvuh_mer():
    dop = {'kartochki': {DIVAN: {'role': 'комод', 'name': 'Комод Энзо 80x79'}}, 'razmery_stranicy': {DIVAN: {'sh': 82.0, 'v': 78.0, 'istochnik': 'страница'}}}
    rz = RI.dobrat({'g': 40.0}, DIVAN, dop)
    assert (rz['sh'], rz['g'], rz['v']) == (82.0, 40.0, 78.0), 'страница магазина впереди названия'


def test_rol_iz_dop_roli():
    z = RI.dobrat({}, DIVAN, {'roli': {DIVAN: 'комод'}, 'kartochki': {DIVAN: {'name': 'Комод Энзо 80x79'}}})
    assert (z['sh'], z['v']) == (80.0, 79.0)


# ---- круглые ----
def test_krug_diametr_i_vysota():
    assert RI.krug_karta({'Форма': 'Круглая', 'Диаметр': '60 см', 'Высота': '45см'}) == [60.0, 45.0, 60.0]
    assert RI.krug_karta({'Форма': 'круглая', 'Диаметр': '600 мм', 'Высота': '450 мм'}) == [60.0, 45.0, 60.0]
    assert RI.krug_karta({'Размеры: Диаметр габаритный': '55', 'Размеры: Высота габаритная': '46', 'Форма': 'Круглая'}) == [55.0, 46.0, 55.0]


def test_krug_dlina_ravna_shirine_kak_u_divana():
    # Имба 40×40×46, Алонсо 45×45×47, Поул 55×55×46, Харпер-1 70×70×40 — «Форма: Круглая», диаметра нет
    for d, v in ((40, 46), (45, 47), (55, 46), (70, 40)):
        assert RI.krug_karta({'Форма': 'Круглая', 'Размеры: Длина габаритная': f'{d}см', 'Размеры: Ширина габаритная': f'{d}см', 'Размеры: Высота габаритная': f'{v}см'}) == [d, v, d]


def test_krug_ne_krug_ne_trogaem():
    assert RI.krug_karta({'Форма': 'Прямоугольная', 'Диаметр': '60', 'Высота': '45'}) is None
    assert RI.krug_karta({'Форма': 'Круглая', 'Длина': '70', 'Ширина': '40', 'Высота': '45'}) is None   # разошлись — не круг
    assert RI.krug_karta({'Форма': 'Круглая', 'Диаметр': '60'}) is None                                   # без высоты — не придумываем
    assert RI.krug_karta(None) is None and RI.krug_karta({}) is None


def test_pravilo_sh_bolshe_g_ne_dlya_kruglyh():
    assert RI.sh_bolshe_g_primenimo('диван') and RI.sh_bolshe_g_primenimo('комод', {'Форма': 'Прямоугольная'})
    assert not RI.sh_bolshe_g_primenimo('диван', {'Форма': 'Круглая'})
    for rol in ('ваза', 'кашпо', 'лампа', 'торшер', 'стол журнальный'):
        assert not RI.sh_bolshe_g_primenimo(rol), rol


def test_kartochka_shaga_formy_krug_i_obychnoe_ne_slomano():
    pytest.importorskip('numpy')
    from tools.scout.konveyer import shag_forma as F
    tovar = SimpleNamespace(nomer=DIVAN, papka=os.path.join(os.sep, 'nonexistent-n30'))

    def k(par):
        return F.kartochka(tovar, SimpleNamespace(dop={'kartochki': {DIVAN: {'role': 'стол журнальный', 'name': '', 'params': par}}}))
    r = k({'Форма': 'Круглая', 'Диаметр': '60 см', 'Высота': '45 см'})
    assert r['card_cm'] == [60.0, 45.0, 60.0] and 'круглая' in r['istochnik']
    r = k({'Размеры: Длина габаритная': '110см', 'Размеры: Ширина габаритная': '60см', 'Размеры: Высота габаритная': '40см'})
    assert r['card_cm'] == [110.0, 40.0, 60.0] and r['istochnik'] == 'kontekst.params'                  # прямоугольный — как раньше
