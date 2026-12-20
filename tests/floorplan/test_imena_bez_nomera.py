"""Имена комнат без номера листа (T-20261130-imena-bez-nomera; владелец 30.11, TG 2334: «когда подписаны помещения, не надо их нумеровать, Спальня 2,
Гостиная 3 — человек думает, что это вторая спальня, а это единственная»). Без сети, моделей и данных DEV (идёт в CI, job planner).
  + одна спальня → «Спальня»; две → «Спальня 1», «Спальня 2» (порядковый номер, не номер листа); «Комната N» остаётся; слитые через « + »; EN так же;
    таблица Э2 и итог плана — одна функция; оба нейтральные (итог «Комната 1», строка листа «Помещение 2») → слово из итога (тюмень HoZDNqT5);
  − выключатель `komnaty_rules.json → imena_bez_nomera.enabled` = false: прежние имена побайтно; без ключа в правилах — тоже выкл."""
import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import komnaty_tablica as KT  # noqa: E402
import try_etazhi as TE  # noqa: E402

OFF = {'imena_bez_nomera': {'enabled': False}}
ON = {'imena_bez_nomera': {'enabled': True}}


def test_vyklyuchatel_v_pravilah_vkl_po_slovu_vladelca(tmp_path, monkeypatch):
    R = json.loads(KT.IMENA_PATH.read_text(encoding='utf-8'))
    assert R['imena_bez_nomera']['enabled'] is True and R['_why'] and R['_why_enabled']
    assert KT.imena_bez_nomera() is True and KT.imena_bez_nomera(ON) is True and KT.imena_bez_nomera(KT.rules()) is True   # правила таблицы ключа не несут — читаем файл
    assert KT.imena_bez_nomera(OFF) is False
    for txt in ('{}', '{"imena_bez_nomera": {"enabled": false}}', 'не json'):
        f = tmp_path / 'imena.json'
        f.write_text(txt, encoding='utf-8')
        monkeypatch.setattr(KT, 'IMENA_PATH', f)
        assert KT.imena_bez_nomera() is False                                          # нет ключа / выкл / не прочитать — имена как раньше
    monkeypatch.setattr(KT, 'IMENA_PATH', tmp_path / 'net.json')
    assert KT.imena_bez_nomera() is False


@pytest.mark.parametrize('imena, ozhidaemo', [
    (['Спальня 2'], ['Спальня']),                                                            # одна — не «вторая спальня»
    (['Спальня 2', 'Гостиная 3', 'Кухня 1'], ['Спальня', 'Гостиная', 'Кухня']),
    (['Спальня 2', 'Спальня 5'], ['Спальня 1', 'Спальня 2']),                                # две — порядковые, не номера листа
    (['Спальня', 'Кухня', 'Спальня'], ['Спальня 1', 'Кухня', 'Спальня 2']),
    (['Комната 3', 'Помещение 2', 'Спальня 4'], ['Комната 3', 'Помещение 2', 'Спальня']),    # нейтральные — с номером
    (['Комната 3', 'Комната 4'], ['Комната 3', 'Комната 4']),
    (['Кухня 1 + Комната 2'], ['Кухня + Комната 2']),                                        # слитые — каждая часть по правилу
    (['Спальня 1 + Спальня 2', 'Кухня 3'], ['Спальня 1 + Спальня 2', 'Кухня']),
    (['Bedroom 2'], ['Bedroom']), (['Bedroom 2', 'Bedroom 3'], ['Bedroom 1', 'Bedroom 2']),   # EN так же
    (['Bathroom 1', 'Room 4'], ['Bathroom', 'Room 4']),
    (['1 · Спальня 12'], ['Спальня']),                                                       # «номер листа · имя с другим числом»
    (['Санузел №4', 'Санузел 7'], ['Санузел 1', 'Санузел 2']),
    (['', '2', 'Спальня 9'], ['', '2', 'Спальня']),                                          # пустое и без букв — как есть
    (['Кухня-ниша 5', 'Прихожая 6'], ['Кухня-ниша', 'Прихожая']),
])
def test_bez_nomera_plus(imena, ozhidaemo):
    assert KT.bez_nomera(imena, ON) == ozhidaemo
    assert KT.bez_nomera(KT.bez_nomera(imena, ON), ON) == ozhidaemo                           # повтор ничего не меняет
    assert KT.bez_nomera(imena, OFF) == imena                                                 # − выкл: список как есть


def test_tablica_e2_imya_i_ekran():
    nom = {'metka': '2'}
    assert KT.imya_s_nomerom({'nazvanie': 'Спальня', 'imya_na_liste': True}, nom, ON) == 'Спальня'
    assert KT.imya_s_nomerom({'nazvanie': 'Спальня', 'imya_na_liste': True}, nom, OFF) == 'Спальня 2'                 # − как раньше
    assert KT.imya_s_nomerom({'nazvanie': 'Помещение 3', 'imya_na_liste': False}, {'metka': '5'}, ON) == 'Помещение 5'  # нейтральное — номер
    assert KT.imya_s_nomerom({'nazvanie': 'Комната 2а', 'imya_na_liste': True}, {'metka': '2а'}, ON) == 'Комната 2а'
    cell = {'v': 3.0, 'zhyoltoe': None, 'src': 'plan'}
    st = [{'nomer': i, 'nazvanie': n, 'imya_na_liste': True, 'dlina': cell, 'shirina': cell, 'ploshchad': cell} for i, n in enumerate(['Спальня', 'Кухня', 'Спальня', 'Помещение'])]
    tab = {'stroki': st, 'nomera': {'nomera': [{'stroka': i, 'metka': str(i + 1), 'pt': [100.0 * (i + 1), 500.0]} for i in range(4)]}}
    on = KT.ekran(tab, {**KT.rules(), **ON})
    off = KT.ekran(tab, {**KT.rules(), **OFF})
    assert [r['name'] for r in on['rows']] == ['Спальня 1', 'Кухня', 'Спальня 2', 'Помещение 4']
    assert [r['name'] for r in off['rows']] == ['Спальня 1', 'Кухня 2', 'Спальня 3', 'Помещение 4']                    # − как раньше
    assert [r['metka'] for r in on['rows']] == ['1', '2', '3', '4']                                                     # кружки на листе — номера листа, как были


@pytest.fixture(autouse=True)
def imya_iz_tablicy_vkl(monkeypatch):
    """Эти проверки — про имя из строки таблицы (выключатель `imya_iz_tablicy`, сейчас выкл: test_imya_nejroseti.py)."""
    monkeypatch.setattr(KT, 'imya_iz_tablicy', lambda R=None: True)


def _kom(imena):
    st = [{'nomer': i, 'nazvanie': n, 'imya_na_liste': n not in ('', 'Помещение') and not n.startswith('Помещение')} for i, n in enumerate(imena)]
    return {'stroki': st, 'nomera': {'nomera': [{'stroka': i, 'metka': str(i + 1), 'pt': [100.0 * (i + 1), 500.0]} for i in range(len(imena))]}}


def _res(imena):
    return {'panels': [{'id': 'p0', 'rooms': [{'id': f'p0-r{i}', 'name': n} for i, n in enumerate(imena)]}]}


def _nsv(n):
    return {'komnaty': {str(i): {'metka': str(i + 1), 'stroka': i} for i in range(n)}, 'slitye': {}, 'novye': {}}


def _im(res):
    return [r['name'] for r in res['panels'][0]['rooms']]


@pytest.fixture
def vkl(monkeypatch):
    monkeypatch.setattr(KT, 'imena_bez_nomera', lambda R=None: True)


@pytest.fixture
def vykl(monkeypatch):
    monkeypatch.setattr(KT, 'imena_bez_nomera', lambda R=None: False)


KOM = ['Спальня', 'Кухня', 'Спальня', 'Санузел', 'Гостиная']


def test_itog_plana_plus_odna_spalnya_i_dve(vkl):
    res = _res(['Кухня', 'Спальня', 'Санузел', 'Гостиная'])
    TE.imena_po_nomeram(res, _kom(['Кухня', 'Спальня', 'Санузел', 'Гостиная']), _nsv(4))
    assert _im(res) == ['Кухня', 'Спальня', 'Санузел', 'Гостиная']                      # одна спальня — «Спальня», не «Спальня 2»
    res2 = _res(['Спальня', 'Кухня', 'Спальня', 'Санузел'])
    got = TE.imena_po_nomeram(res2, _kom(KOM[:4]), _nsv(4))
    assert _im(res2) == ['Спальня 1', 'Кухня', 'Спальня 2', 'Санузел']                  # две — порядковые, не номера листа (1 и 3)
    assert ('p0-r0', 'Спальня', 'Спальня 1') in got and ('p0-r2', 'Спальня', 'Спальня 2') in got and all(a != b for _i, a, b in got)


def test_itog_plana_minus_vyklyuchatel_kak_ranshe(vykl):
    res = _res(['Кухня', 'Спальня', 'Санузел', 'Гостиная'])
    TE.imena_po_nomeram(res, _kom(['Кухня', 'Спальня', 'Санузел', 'Гостиная']), _nsv(4))
    assert _im(res) == ['Кухня 1', 'Спальня 2', 'Санузел 3', 'Гостиная 4']
    res2 = _res(['Спальня', 'Кухня', 'Спальня', 'Санузел'])
    TE.imena_po_nomeram(res2, _kom(KOM[:4]), _nsv(4))
    assert _im(res2) == ['Спальня 1', 'Кухня 2', 'Спальня 3', 'Санузел 4']


def test_oba_nejtralnye_slovo_iz_itoga_tyumen_HoZDNqT5(vkl):
    """Тюмень HoZDNqT5: итог «Комната 1» (правило имён по окну), у строки нет названия на листе — таблица зовёт её «Помещение 2» →
    слово из итога, номер листа: «Комната 2» (прежде — «Помещение 2» и ложный отказ по окну)."""
    res = _res(['Теплая лоджия', 'Комната 1', 'Прихожая', 'Санузел'])
    TE.imena_po_nomeram(res, _kom(['Теплая лоджия', 'Помещение 2', 'Прихожая', 'Санузел']), _nsv(4))
    assert _im(res) == ['Теплая лоджия', 'Комната 2', 'Прихожая', 'Санузел']
    res2 = _res(['Помещение', 'Комната 2'])                                              # слово итога «Помещение» (окна нет) таблица не отнимает
    TE.imena_po_nomeram(res2, _kom(['Комната 1', 'Помещение 2']), _nsv(2))
    assert _im(res2) == ['Помещение 1', 'Комната 2']


def test_oba_nejtralnye_minus_vyklyuchatel_kak_ranshe(vykl):
    res = _res(['Теплая лоджия', 'Комната 1', 'Прихожая', 'Санузел'])
    TE.imena_po_nomeram(res, _kom(['Теплая лоджия', 'Помещение 2', 'Прихожая', 'Санузел']), _nsv(4))
    assert _im(res) == ['Теплая лоджия 1', 'Помещение 2', 'Прихожая 3', 'Санузел 4']    # как в журнале задания (pipeline.log стр. 8)


def test_slitye_i_nejtralnye_v_itoge(vkl):
    res = _res(['Комната 1', 'Кухня', 'Гостиная'])
    nsv = {'komnaty': {'1': {'metka': '3', 'stroka': 2}}, 'slitye': {}, 'zony': {'0': {'metki': ['1', '2'], 'stroki': [0, 1]}}, 'novye': {}}   # зона: « + » доказан (отметка 9000005)
    TE.imena_po_nomeram(res, _kom(['Кухня', 'Комната', 'Гостиная']), nsv)
    assert _im(res)[0] == 'Кухня + Комната 2'                                            # слитые — каждая часть по правилу: слово без номера, нейтральная с номером


def test_pravilo_ne_lomaet_otkat_odinakovyh_nejtralnyh(vkl):
    res = {'panels': [{'id': 'p0', 'rooms': [{'id': 'p0-r0', 'name': 'Комната 1'}, {'id': 'p0-r1', 'name': 'Комната 2'}]}]}
    got = TE.imena_po_nomeram(res, _kom(['Комната', 'Комната']), {'komnaty': {'0': {'metka': '2', 'stroka': 0}, '1': {'metka': '2', 'stroka': 1}}, 'slitye': {}, 'novye': {}})
    assert got and got[0][0] == 'откат' and _im(res) == ['Комната 1', 'Комната 2']       # предохранитель прежний: два одинаковых имени — имена как были
