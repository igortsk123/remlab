"""Склейка строк и голые числа в именах итога /try (T-20261130-imena-skleyka; отметка владельца 9000005 на /try XXd6E3gvLlb9JohPJcoz7Q:
«Помещение 5 + Помещение 7 — откуда эти подписи взял, не вижу на плане их и почему решил что это 2 помещения»). Без сети, моделей и данных DEV (CI, job planner).
  + две подписи в одной комнате плана без доказанной зоны → имя ОДНОЙ строки (площадь ближе к `areaM2` комнаты), «Прихожая» остаётся словом правил имён; остаток склейки →
    комната без подписи с той же площадью; голое число в имени итога («1.5», «2.7») — «Помещение N» по строке таблицы, не «2» (хвост «.7» срезался как номер);
  − зона открытого пространства (`nsv['zony']`) — « + » как был; выключатель `etazhi/rules/imena.json → skleyka_po_ploshchadi` выкл — имена побайтно прежние;
  XXd6: прихожая 13,0 (подписи 5 и 7), санузлы 1,5 и 2,7 — было «Помещение 5 + Помещение 7», «1.5», «2»; стало «Прихожая», «Помещение 5», «Помещение 6»."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import komnaty_tablica as KT  # noqa: E402
import try_etazhi as TE  # noqa: E402

# XXd6: таблица листа (строка → имя, площадь) и комнаты плана Opus (id → имя итога, площадь по подписи)
STROKI = [('Общая комната', 19.4), ('Спальня', 11.7), ('Кухня', 13.4), ('Помещение 4', 4.1), ('Помещение 5', 1.5), ('Помещение 6', 2.7), ('Помещение 7', 13.0)]
KOMNATY = [('Общая комната', 19.4), ('Спальня', 11.7), ('Кухня', 13.4), ('Балкон', 4.1), ('1.5', 1.5), ('2.7', 2.7), ('Прихожая', 13.0)]


@pytest.fixture(autouse=True)
def imya_iz_tablicy_vkl(monkeypatch):
    """Эти проверки — про имя из строки таблицы (выключатель `imya_iz_tablicy`, сейчас выкл: test_imya_nejroseti.py)."""
    monkeypatch.setattr(KT, 'imya_iz_tablicy', lambda R=None: True)


def _kom(stroki=STROKI):
    st = [{'nomer': i, 'nazvanie': n, 'imya_na_liste': not n.startswith('Помещение'), 'ploshchad': {'znach': a}} for i, (n, a) in enumerate(stroki)]
    return {'stroki': st, 'nomera': {'nomera': [{'stroka': i, 'metka': str(i + 1), 'pt': [100.0 * (i + 1), 500.0]} for i in range(len(stroki))]}}


def _res(komnaty=KOMNATY):
    return {'panels': [{'id': 'p0', 'rooms': [{'id': f'p0-r{i}', 'name': n, 'areaM2': a} for i, (n, a) in enumerate(komnaty)]}]}


def _nsv_xxd6():
    return {'komnaty': {'0': {'metka': '1', 'stroka': 0}, '1': {'metka': '2', 'stroka': 1}, '2': {'metka': '3', 'stroka': 2}, '3': {'metka': '4', 'stroka': 3},
                        '5': {'metka': '6', 'stroka': 5}},
            'slitye': {'6': {'metki': ['5', '7'], 'stroki': [4, 6]}}, 'novye': {}, 'zony': {}}


def _im(res):
    return [r['name'] for r in res['panels'][0]['rooms']]


@pytest.fixture
def vkl(monkeypatch):
    monkeypatch.setattr(KT, 'imena_bez_nomera', lambda R=None: True)
    monkeypatch.setattr(KT, 'skleyka_po_ploshchadi', lambda R=None: True)


@pytest.fixture
def vykl(monkeypatch):
    monkeypatch.setattr(KT, 'imena_bez_nomera', lambda R=None: True)
    monkeypatch.setattr(KT, 'skleyka_po_ploshchadi', lambda R=None: False)


def test_vyklyuchatel_v_pravilah(tmp_path, monkeypatch):
    R = json.loads(KT.IMENA_PATH.read_text(encoding='utf-8'))
    assert R['skleyka_po_ploshchadi']['enabled'] is True and R['_why_skleyka'] and '9000005' in R['_why_skleyka']
    assert KT.skleyka_po_ploshchadi() is True and KT.skleyka_po_ploshchadi({'skleyka_po_ploshchadi': {'enabled': False}}) is False
    for txt in ('{}', '{"skleyka_po_ploshchadi": {"enabled": false}}', 'не json'):
        f = tmp_path / 'imena.json'
        f.write_text(txt, encoding='utf-8')
        monkeypatch.setattr(KT, 'IMENA_PATH', f)
        assert KT.skleyka_po_ploshchadi() is False                                       # нет ключа / выкл / не прочитать — имена как раньше
    monkeypatch.setattr(KT, 'IMENA_PATH', tmp_path / 'net.json')
    assert KT.skleyka_po_ploshchadi() is False


def test_xxd6_stalo(vkl):
    res = _res()
    got = TE.imena_po_nomeram(res, _kom(), _nsv_xxd6())
    assert _im(res) == ['Общая комната', 'Спальня', 'Кухня', 'Балкон', 'Помещение 5', 'Помещение 6', 'Прихожая']
    assert ('p0-r6', 'Прихожая', 'Прихожая') not in got                                   # слово правил имён не тронуто
    assert ('p0-r4', '1.5', 'Помещение 5') in got and ('p0-r5', '2.7', 'Помещение 6') in got


def test_xxd6_bylo_vyklyuchatel(vykl):
    res = _res()
    TE.imena_po_nomeram(res, _kom(), _nsv_xxd6())
    assert _im(res)[4:] == ['1.5', '2', 'Помещение 5 + Помещение 7']                     # как в журнале живого задания: склейка и «2» из «2.7»


def test_skleyka_odna_stroka_po_ploshchadi_ne_po_nomeru(vkl):
    """Площадь комнаты 1,5 → строка «Помещение 5» (не первая и не последняя по номеру); 13,0 → строка 7."""
    res = _res([('Комната', 1.5)])
    nsv = {'komnaty': {'1': {'metka': '3', 'stroka': 2}}, 'slitye': {'0': {'metki': ['5', '7'], 'stroki': [4, 6]}}, 'novye': {}, 'zony': {}}
    TE.imena_po_nomeram(res, _kom(), nsv)
    assert _im(res) == ['Комната 5']                                                    # слово — из итога (оба нейтральные, HoZDNqT5), номер — подписи листа выбранной строки
    res2 = _res([('Комната', 13.0)])
    TE.imena_po_nomeram(res2, _kom(), nsv)
    assert _im(res2) == ['Комната 7']


def test_zona_ostayotsya_cherez_plyus(vkl):
    res = _res([('Кухня-гостиная', 25.0)])
    kom = _kom([('Кухня', 12.0), ('Гостиная', 13.0)])
    nsv = {'komnaty': {}, 'slitye': {}, 'novye': {}, 'zony': {'0': {'metki': ['1', '2'], 'stroki': [0, 1]}}}
    TE.imena_po_nomeram(res, kom, nsv)
    assert _im(res) == ['Кухня + Гостиная']                                              # стены между точками нет, площадь сходится — две части одной комнаты


def test_bez_ploshchadi_menshij_nomer_stroki(vkl):
    res = {'panels': [{'id': 'p0', 'rooms': [{'id': 'p0-r0', 'name': 'Комната'}, {'id': 'p0-r1', 'name': 'Спальня'}]}]}      # у комнаты нет areaM2 — не падаем, берём меньший номер строки
    kom = _kom([('Кухня', 12.0), ('Гостиная', 13.0), ('Спальня', 11.0)])
    nsv = {'komnaty': {'1': {'metka': '3', 'stroka': 2}}, 'slitye': {'0': {'metki': ['1', '2'], 'stroki': [0, 1]}}, 'novye': {}, 'zony': {}}
    TE.imena_po_nomeram(res, kom, nsv)
    assert _im(res) == ['Кухня', 'Спальня']


def test_ostatok_dve_podhodyashchie_komnaty_ne_ugadyvaem(vkl):
    """Две комнаты без подписи с одной площадью 1,5 — остаток склейки не отдаём ни одной: нейтральное слово со свободным номером (не чужой номер листа)."""
    res = _res([('Прихожая', 13.0), ('1.5', 1.5), ('1.5', 1.5), ('Спальня', 11.0)])
    kom = _kom([('Помещение 1', 1.5), ('Помещение 2', 13.0), ('Спальня', 11.0)])
    nsv = {'komnaty': {'3': {'metka': '3', 'stroka': 2}}, 'slitye': {'0': {'metki': ['1', '2'], 'stroki': [0, 1]}}, 'novye': {}, 'zony': {}}
    TE.imena_po_nomeram(res, kom, nsv)
    assert _im(res) == ['Прихожая', 'Помещение 4', 'Помещение 5', 'Спальня']             # остаток (1,5 м²) не отдан ни одной из двух: свободные номера, не 1 и не 2 листа


def test_golaya_cifra_bez_stroki_stanovitsya_pomeshcheniem(vkl):
    res = _res([('Кухня', 12.0), ('3.2', 3.2), ('4.1/1.2', 4.1)])
    kom = _kom([('Кухня', 12.0)])
    nsv = {'komnaty': {'0': {'metka': '1', 'stroka': 0}}, 'slitye': {}, 'novye': {}, 'zony': {}}
    TE.imena_po_nomeram(res, kom, nsv)
    assert _im(res) == ['Кухня', 'Помещение 2', 'Помещение 3']                           # никаких «3.2» и «4.1/1.2»; номера свободные (1 занят подписью листа)


def test_golaya_cifra_s_tablicej_nomer_lista(vkl):
    res = _res([('Спальня', 11.7), ('2.7', 2.7)])
    kom = _kom([('Спальня', 11.7), ('Помещение 6', 2.7)])
    nsv = {'komnaty': {'0': {'metka': '1', 'stroka': 0}, '1': {'metka': '2', 'stroka': 1}}, 'slitye': {}, 'novye': {}, 'zony': {}}
    TE.imena_po_nomeram(res, kom, nsv)
    assert _im(res) == ['Спальня', 'Помещение 2']                                         # строка без названия — «Помещение <номер подписи листа>»


def test_obychnye_imena_ne_trogaem(vkl):
    res = _res([('Кухня', 12.0), ('Спальня', 11.0)])
    TE.imena_po_nomeram(res, _kom([('Кухня', 12.0), ('Спальня', 11.0)]), {'komnaty': {'0': {'metka': '1', 'stroka': 0}, '1': {'metka': '2', 'stroka': 1}},
                                                                          'slitye': {}, 'novye': {}, 'zony': {}})
    assert _im(res) == ['Кухня', 'Спальня']
