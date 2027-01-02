"""Z4494 (замечание приёмки Z4485): RI.dobrat ДОПОЛНЯЕТ недостающие оси, заданную ось карточки не заменяет даже при расхождении с источником; расхождение — в `rashozhdeniya` (для глаза).
Исключение — спутанные оси (ширина записана в поле глубины): тройка из источника целиком, тоже записано. Диаметр круглого (Z4422/Z167-n30) — `krug_karta`, dobrat его не трогает."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..')))
from tools.scout.konveyer import razmery_istochniki as RI  # noqa: E402

N = '1:1'


def _dop(z, klyuch='razmery_stranicy'):
    return {klyuch: {N: z}}


def test_dve_iz_treh_i_raskhozhdenie_zadannye_ostayutsya_dobiraetsya_tretya():
    rz = RI.dobrat({'sh': 100.0, 'v': 50.0, 'istochnik': 'карточка'}, N, _dop({'sh': 120, 'g': 40, 'v': 55, 'istochnik': 'чертёж'}))
    assert (rz['sh'], rz['g'], rz['v']) == (100.0, 40.0, 50.0), rz                      # заданные Ш и В — как в карточке, добрана только Г
    assert rz['istochnik'] == {'sh': 'карточка', 'v': 'карточка', 'g': 'чертёж'}, rz
    r = rz['rashozhdeniya']
    assert set(r) == {'sh', 'v'} and (r['sh']['karta'], r['sh']['istochnik']) == (100.0, 120.0) and (r['v']['karta'], r['v']['istochnik']) == (50.0, 55.0), r
    assert 'оставлена карточка' in r['sh']['reshenie'] and 'страница товара магазина' in r['sh']['kto'], r


def test_dve_iz_treh_nepolnyj_istochnik_tozhe_ne_perebivaet_i_pishet_raskhozhdenie():
    rz = RI.dobrat({'sh': 100.0, 'g': 40.0}, N, _dop({'sh': 90, 'g': 40, 'v': 70, 'istochnik': 'x'}, 'razmery_mcp'))
    assert (rz['sh'], rz['g'], rz['v']) == (100.0, 40.0, 70.0) and set(rz['rashozhdeniya']) == {'sh'}, rz


def test_bez_raskhozhdeniya_pole_ne_poyavlyaetsya():
    rz = RI.dobrat({'sh': 100.0, 'v': 50.0}, N, _dop({'sh': 100, 'g': 40, 'v': 50, 'istochnik': 'x'}))
    assert (rz['sh'], rz['g'], rz['v']) == (100.0, 40.0, 50.0) and 'rashozhdeniya' not in rz, rz


def test_nol_iz_treh_kak_ranshe_vse_iz_istochnika_bez_raskhozhdenij():
    rz = RI.dobrat({}, N, _dop({'sh': 120, 'g': 40, 'v': 55, 'istochnik': 'чертёж'}))
    assert (rz['sh'], rz['g'], rz['v']) == (120.0, 40.0, 55.0) and 'rashozhdeniya' not in rz, rz


def test_polnaya_kartochka_ne_menyaetsya_i_bez_polya():
    karta = {'sh': 100.0, 'g': 40.0, 'v': 50.0, 'istochnik': 'карточка'}
    assert RI.dobrat(karta, N, _dop({'sh': 120, 'g': 41, 'v': 55})) == karta


def test_peretsya_pervyj_istochnik_zadannaya_os_ne_zamenyaetsya_pozdnim():
    """Порядок: вторая таблица → MCP → страница; карточка 2 из 3, ось уже добрана первым источником — второй её не перебивает."""
    dop = {'razmery_vtoraya': {N: {'g': 40}}, 'razmery_mcp': {N: {'sh': 90, 'g': 45, 'v': 70}}}
    rz = RI.dobrat({'sh': 100.0, 'v': 50.0}, N, dop)
    assert (rz['sh'], rz['g'], rz['v']) == (100.0, 40.0, 50.0), rz


def test_spytannye_osi_tri_iz_istochnika_i_zapis():
    """Живой случай (стенка, ТВ-тумба): ширина записана в поле глубины — карточка 0/143/45, источник 143/40/45 → 143/40/45, а не 143/143/45."""
    rz = RI.dobrat({'sh': 0.0, 'g': 143.0, 'v': 45.0, 'istochnik': 'карточка'}, N, _dop({'sh': 143, 'g': 40, 'v': 45, 'istochnik': 'чертёж'}))
    assert (rz['sh'], rz['g'], rz['v']) == (143.0, 40.0, 45.0), rz
    assert 'спутаны' in rz['rashozhdeniya']['g']['reshenie'] and (rz['rashozhdeniya']['g']['karta'], rz['rashozhdeniya']['g']['istochnik']) == (143.0, 40.0), rz


def test_krug_diametr_po_z4422_ne_zatronut():
    assert RI.krug_karta({'Форма': 'Круглая', 'Диаметр': '60 см', 'Высота': '45 см'}) == [60.0, 45.0, 60.0]
    rz = RI.dobrat({'v': 45.0}, N, _dop({'sh': 60, 'g': 60, 'v': 45, 'istochnik': 'x'}))              # Ш и Г не заданы — берутся целиком, Ш = Г
    assert (rz['sh'], rz['g'], rz['v']) == (60.0, 60.0, 45.0) and 'rashozhdeniya' not in rz, rz
