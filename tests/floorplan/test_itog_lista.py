"""Итог листа из нескольких чисел (komnaty_tablica.itog; директор router 30.11): «общая» — наименьшее число ≥ суммы комнат (без балконов, допуск
dopusk_dolya) и ≤ наибольшего; «жилая» — наибольшее из прочих, < общей и ≤ суммы комнат без кухонь и санузлов. Одно число — как было (первое число).
Лист kazan-10643283 (тот же ответ читателя, что в test_labels8b): итоги «46.62/83.35/87.30» и «19.52/40.38/41.73» — до правки общая 46,62
(первое число) у обеих квартир, жилой нет."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / 'tools' / 'floorplan', Path(__file__).resolve().parent):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import komnaty_tablica as KT  # noqa: E402
import test_labels8b as TL  # noqa: E402
import try_etazhi as te  # noqa: E402

DOL = float(KT.rules()['dopusk_dolya'])


def _v(c):
    return c['znach'] if c else None


def test_itog_neskolko_chisel():
    it = KT.itog('46.62/83.35/87.30', 83.35, 50.0, DOL)
    assert (_v(it['obshchaya']), _v(it['zhilaya'])) == (83.35, 46.62)
    it = KT.itog('19.52/40.38/41.73', 40.38, 25.0, DOL)
    assert (_v(it['obshchaya']), _v(it['zhilaya'])) == (40.38, 19.52)
    it = KT.itog('Общая 64,1 м², жилая 38,0 м2', 63.0, 40.0, DOL)                  # «м²/м2» — не число 2
    assert (_v(it['obshchaya']), _v(it['zhilaya'])) == (64.1, 38.0)
    it = KT.itog('46.62/83.35/87.30', 82.0, 40.0, DOL)                               # жилая больше суммы без кухонь/санузлов — не жилая
    assert _v(it['obshchaya']) == 83.35 and it['zhilaya'] is None


def test_minus_kontrol_odno_chislo_i_bez_summy():
    for text in ('56,5', 'Общая площадь 56,5 м²', '56.5 m2', '56,?'):
        it = KT.itog(text, 40.0, 30.0, DOL)                                           # одно число — первое, как chislo; жилой нет
        assert it['obshchaya'] == KT.chislo(text) and it['zhilaya'] is None
    assert KT.itog('46.62/83.35/87.30', None, None, DOL)['obshchaya'] == KT.chislo('46.62/83.35/87.30')   # суммы нет — как было
    assert KT.itog('10/12', 90.0, 60.0, DOL)['obshchaya'] == KT.chislo('10/12')                         # ни одно ≥ суммы — как было
    assert KT.itog('', 40.0, 30.0, DOL) == {'obshchaya': None, 'zhilaya': None}


def _tab(src, obyav=''):
    return KT.build(src, [], person_text='', listing_text=obyav, chitatel=None, person_parsed=None, edits=None)


def test_kazan_po_kvartiram():
    for a, (ob, zh) in ((1, (83.35, 46.62)), (2, (40.38, 19.52))):
        s, _ = te.odna_kvartira(TL.KAZAN_10643283, TL.KAZAN_OBYAVLENIE, vzyat=a)
        t = _tab(s, TL.KAZAN_OBYAVLENIE)
        assert (t['obshchaya']['ploshchad']['znach'], t['obshchaya']['zhilaya']['znach']) == (ob, zh)
        assert 'kvartira' not in t['obshchaya']['ploshchad']                          # итог листа сошёлся — сумма комнат не понадобилась


def test_minus_kontrol_list_s_odnim_chislom():
    src = {'plan': 'yes', 'dims': [], 'totals': [{'text': '41,2', 'label': 'Общая площадь'}], 'rooms': [
        {'name': 'Кухня', 'area_text': '9,9', 'area_m2': 9.9, 'pt': [1, 1], 'type': 'kitchen'},
        {'name': 'Комната', 'area_text': '17,3', 'area_m2': 17.3, 'pt': [5, 5], 'type': 'living'}]}
    t = _tab(src)
    assert t['obshchaya']['ploshchad']['znach'] == 41.2 and t['obshchaya']['zhilaya'] is None
    assert t['obshchaya']['ploshchad']['plan']['tekst'] == '41,2'                      # текст клетки «на плане» — как прочитан
    t2 = _tab({**src, 'totals': [{'text': 'Общая площадь 41,2 м²', 'label': 'Общая площадь'}]})   # одно число с единицей — тот же текст, что раньше
    assert t2['obshchaya']['ploshchad']['znach'] == 41.2 and t2['obshchaya']['ploshchad']['plan']['tekst'] == 'Общая площадь 41,2 м²'
