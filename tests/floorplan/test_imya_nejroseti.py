"""Имя комнаты итога = имя нейросети (T-20261220-kod-vs-nejroset; владелец TG 4528 «имена решает нейросеть», TG 8108 «своё самовольное откатываем»).
Строка таблицы листа имя не заменяет: ни своим названием, ни склейкой «A + B», ни «Помещение N». Номера по-прежнему убираются (TG 2334).
Без сети, моделей и данных DEV."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import komnaty_tablica as KT  # noqa: E402
import try_etazhi as TE  # noqa: E402

# строки таблицы расходятся с именами нейросети: другое название, две строки в одной комнате, строка без названия
STROKI = ['Гостиная', 'Кабинет', 'Помещение 5', 'Помещение 7', 'Помещение 4', 'Кухня-ниша']
NEJRO = ['Комната', 'Спальня 2', 'Прихожая', '1.5', 'Санузел', 'Кухня']
NSV = {'komnaty': {'0': {'metka': '1', 'stroka': 0}, '1': {'metka': '2', 'stroka': 1}, '3': {'metka': '5', 'stroka': 4}, '4': {'metka': '6', 'stroka': 4},
                   '5': {'metka': '6', 'stroka': 5}},
       'slitye': {'2': {'metki': ['3', '4'], 'stroki': [2, 3]}}, 'novye': {}, 'zony': {}}


def _kom():
    st = [{'nomer': i, 'nazvanie': n, 'imya_na_liste': not n.startswith('Помещение'), 'ploshchad': {'znach': 10.0 + i}} for i, n in enumerate(STROKI)]
    return {'stroki': st, 'nomera': {'nomera': [{'stroka': i, 'metka': str(i + 1), 'pt': [100.0 * (i + 1), 500.0]} for i in range(len(STROKI))]}}


def _res(imena):
    return {'panels': [{'id': 'p0', 'rooms': [{'id': f'p0-r{i}', 'name': n, 'areaM2': 10.0 + i} for i, n in enumerate(imena)]}]}


def _im(res):
    return [r['name'] for r in res['panels'][0]['rooms']]


def test_vyklyuchatel_v_pravilah_vykl(tmp_path, monkeypatch):
    R = json.loads(KT.IMENA_PATH.read_text(encoding='utf-8'))
    assert R['imya_iz_tablicy']['enabled'] is False and 'TG 4528' in R['_why_imya_iz_tablicy']
    assert KT.imya_iz_tablicy() is False and KT.imya_iz_tablicy({'imya_iz_tablicy': {'enabled': True}}) is True
    for txt in ('{}', '{"imya_iz_tablicy": {"enabled": false}}', 'не json'):
        f = tmp_path / 'imena.json'
        f.write_text(txt, encoding='utf-8')
        monkeypatch.setattr(KT, 'IMENA_PATH', f)
        assert KT.imya_iz_tablicy() is False


def test_imya_nejroseti_ne_menyaetsya_krome_nomera():
    res = _res(NEJRO)
    got = TE.imena_po_nomeram(res, _kom(), NSV)
    assert _im(res) == ['Комната', 'Спальня', 'Прихожая', '1.5', 'Санузел', 'Кухня']
    assert got == [('p0-r1', 'Спальня 2', 'Спальня')]                       # одно изменение — снят номер (TG 2334)


def test_dve_odinakovye_poryadkovye_nomera_ostayutsya():
    res = _res(['Спальня 4', 'Спальня 7', 'Комната 3'])
    TE.imena_po_nomeram(res, _kom(), NSV)
    assert _im(res) == ['Спальня 1', 'Спальня 2', 'Комната 3']


def test_povtory_nejroseti_ne_otmenyayut_snyatie_nomera():
    res = _res(['Комната 1', 'Комната 1', 'Кухня 5'])
    TE.imena_po_nomeram(res, _kom(), NSV)
    assert _im(res) == ['Комната 1', 'Комната 1', 'Кухня']


def test_kontrol_vklyucheno_podmena_iz_tablicy(monkeypatch):
    """Отрицательный контроль: тот же вход с включённым выключателем даёт строку таблицы и «A + B» — тест выше ловит именно подмену."""
    monkeypatch.setattr(KT, 'imya_iz_tablicy', lambda R=None: True)
    monkeypatch.setattr(KT, 'skleyka_po_ploshchadi', lambda R=None: False)
    res = _res(NEJRO)
    TE.imena_po_nomeram(res, _kom(), NSV)
    assert _im(res)[0] == 'Гостиная' and _im(res)[1] == 'Кабинет' and ' + ' in _im(res)[2]
