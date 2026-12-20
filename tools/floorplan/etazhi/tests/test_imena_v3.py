"""Имя комнаты из списка v3 сайт оставляет как написал Opus (T-20261208-04, владелец TG 4466).
Три фикстуры `fixtures/imena_v3/` — ответы Opus и входы шагов имён живых заданий 08.12 (T-20261208-03); сеть и модели не нужны.
Цепочка та же, что на сайте: чистка снимка `neutral_names.neutral` → правила плана `plan_pravila.primenit` → имена по номерам `try_etazhi.imena_po_nomeram`.
Запуск: python -m pytest tools/floorplan/etazhi/tests/test_imena_v3.py -q"""
import json
import shutil
import sys
from pathlib import Path

import pytest

ETAZHI = Path(__file__).resolve().parents[1]
FP = ETAZHI.parent
sys.path[:0] = [str(FP), str(ETAZHI)]
import komnaty_tablica as KT  # noqa: E402
import neutral_names as NN  # noqa: E402
import plan_pravila as PP  # noqa: E402
import try_etazhi as TE  # noqa: E402

sys.modules.pop('neutral_names', None)       # не оставлять модуль в процессе: сторож /try сверяет, что neutral_names взят из снимка
LISTY = ('e012', 'n047', 'krasnodar-11831559')
OPUS = {'e012': ['Прихожая', 'Ванная', 'Туалет', 'Коридор', 'Комната', 'Комната', 'Комната', 'Кухня', 'Терраса'],
        'n047': ['Комната', 'Кухня', 'Прихожая', 'Санузел'],
        'krasnodar-11831559': ['Лоджия', 'Комната', 'Кухня-гостиная', 'Ванная', 'Прихожая']}
MODULI = (NN, PP._neutral_names(), KT._nn())      # три загрузки одного файла: тест, правила плана, путь сайта


@pytest.fixture(autouse=True)
def imya_iz_tablicy_vkl(monkeypatch):
    """Эти проверки — про имя из строки таблицы (выключатель `imya_iz_tablicy`, сейчас выкл: test_imya_nejroseti.py)."""
    monkeypatch.setattr(KT, 'imya_iz_tablicy', lambda R=None: True)


def fikstura(list_):
    return json.loads((Path(__file__).parent / 'fixtures' / 'imena_v3' / (list_ + '.json')).read_text(encoding='utf-8'))


def vyklyuchit(monkeypatch):
    for m in MODULI:
        monkeypatch.setattr(m, 'V3_PRAVILA', ())


def imena(plan):
    return [r.get('name') for lv in plan['levels'] for r in lv.get('rooms') or []]


def put_sajta(f, tmp_path):
    """Имена на каждом шаге пути сайта → (после чистки снимка, после правил плана, в итоге)."""
    otvet, pr, nm = f['otvet'], f['pravila'], f['nomera']
    d = tmp_path / 'opus'
    d.mkdir(exist_ok=True)
    (d / 'plan.json').write_text(json.dumps(otvet, ensure_ascii=False), encoding='utf-8')
    opus = TE.imena_opus_zadaniya(d / 'plan-clean.json')       # тем же вызовом, что сайт: ответ агента рядом с plan-clean
    clean = NN.neutral(otvet, f['words'])[0]
    plan = PP.primenit(clean, '', None, pr['gemini'], podpisi=pr['podpisi'], ulichnye=set(pr['ulichnye']), stroki=pr['stroki'], imena_opus=opus)[0]
    rooms = plan['levels'][0]['rooms']
    res = {'panels': [{'rooms': [{'id': f'p0-r{j}', 'name': r['name'], 'areaM2': nm['ploshchadi'].get(f'p0-r{j}')} for j, r in enumerate(rooms)]}]}
    kak = {str(j) for j, r in enumerate(rooms) if r.get('id') in opus and r.get('name') == opus[r['id']]}
    TE.imena_po_nomeram(res, nm['kom'], nm['nsv'], set(nm['derzhat']), kak)
    return imena(clean), imena(plan), [r['name'] for r in res['panels'][0]['rooms']]


@pytest.mark.parametrize('list_', LISTY)
def test_imena_kak_u_opus(list_, tmp_path):
    f = fikstura(list_)
    assert imena(f['otvet']) == OPUS[list_]
    clean, plan, itog = put_sajta(f, tmp_path)
    assert clean == OPUS[list_] and plan == OPUS[list_] and itog == OPUS[list_]


@pytest.mark.parametrize('list_', LISTY)
def test_vyklyucheno_kak_pokazal_sajt(list_, tmp_path, monkeypatch):
    """Выключатель выключен — ровно те имена, что сайт показал 08.12 (значит тест выше ловит именно эти переименования)."""
    vyklyuchit(monkeypatch)
    f = fikstura(list_)
    assert put_sajta(f, tmp_path)[2] == f['bylo'] != OPUS[list_]


def test_starye_snimki_chistki(tmp_path):
    """Снимок ещё старый (чистка уже переименовала) — правила плана всё равно возвращают имя Opus."""
    f = fikstura('e012')
    staryj = NN.neutral(f['otvet'], f['words'], kak_u_opus=False)[0]
    assert imena(staryj) != OPUS['e012']
    pr = f['pravila']
    plan = PP.primenit(staryj, '', None, pr['gemini'], podpisi=pr['podpisi'], ulichnye=set(pr['ulichnye']), stroki=pr['stroki'], imena_opus=NN.imena_opus(f['otvet']))[0]
    assert imena(plan) == OPUS['e012']


def kvadrat(i, name):
    x = i * 4.0
    return {'id': f'r{i}', 'name': name, 'polygon': [[x, 0], [x + 4, 0], [x + 4, 4], [x, 4]]}


def plan_iz(*names):
    return {'version': 1, 'units': 'm', 'levels': [{'id': 'L0', 'walls': [], 'openings': [], 'furniture': [], 'rooms': [kvadrat(i, n) for i, n in enumerate(names)]}]}


def test_spisok():
    for ok in ('Комната', ' Ванная ', 'Кухня-гостиная', 'Помещение 1', 'Помещение 12', 'Терраса', 'Гараж'):
        assert NN.iz_spiska_v3(ok), ok
    for net in ('Комната 1', 'Помещение', 'Помещение N', 'Помещение III', 'Ванная комната', 'комната', 'Room', '5', '', None, 'Кухня 2'):
        assert not NN.iz_spiska_v3(net), net


def test_vne_spiska_kak_ranshe(monkeypatch):
    """Отрицательный контроль: имя вне списка чистится как раньше — и рядом с именем из списка тоже."""
    plan = plan_iz('Ванная комната', 'Room', '5', 'Комната 7')
    s_pravilom = imena(NN.neutral(plan, False)[0])
    vyklyuchit(monkeypatch)
    assert s_pravilom == imena(NN.neutral(plan, False)[0]) and not set(s_pravilom) & {'Ванная комната', 'Room', '5', 'Комната 7'}


def test_smes_i_nomera_pomeshchenij():
    """Имя из списка не тронуто (в том числе повторы без номеров), вне списка — по-прежнему; своё «Помещение 1» не выдаётся вторым."""
    plan = plan_iz('Комната', 'Комната', 'Помещение 1', 'кладовка у входа', 'III')
    got = imena(NN.neutral(plan, False)[0])
    assert got[:3] == ['Комната', 'Комната', 'Помещение 1']
    assert got[3].startswith('Комната ') and got[4] == 'Помещение III'
    assert got.count('Помещение 1') == 1


def test_storozh_meryaet_dogadku():
    """П6 сторожа зовёт чистку без правила: догадка модели «Спальня» на листе без слов остаётся видимой сторожу."""
    plan = plan_iz('Спальня')
    assert imena(NN.neutral(plan, False)[0]) == ['Спальня']
    assert imena(NN.neutral(plan, False, kak_u_opus=False)[0]) == ['Комната 1']
    assert 'NN.neutral(plan, False, kak_u_opus=False)' in (ETAZHI / 'storozh.py').read_text(encoding='utf-8')


def test_nomera_ne_trogayut_opus():
    """Строка таблицы и нумерация одноимённых не меняют комнату Opus; соседняя комната вне списка получает имя по номеру, как раньше."""
    res = {'panels': [{'rooms': [{'id': 'p0-r0', 'name': 'Комната'}, {'id': 'p0-r1', 'name': 'Комната'}, {'id': 'p0-r2', 'name': 'комнатушка'}]}]}
    kom = {'stroki': [{'nomer': 0, 'nazvanie': 'Спальня'}, {'nomer': 1, 'nazvanie': 'Кухня'}], 'nomera': {'nomera': [{'stroka': 0, 'metka': '1'}, {'stroka': 1, 'metka': '2'}]}}
    nsv = {'komnaty': {'0': {'stroka': 0, 'metka': '1'}, '2': {'stroka': 1, 'metka': '2'}}}
    got = TE.imena_po_nomeram(res, kom, nsv, (), {'0', '1'})
    assert [r['name'] for r in res['panels'][0]['rooms']] == ['Комната', 'Комната', 'Кухня']
    assert [g[0] for g in got] == ['p0-r2']


def test_net_otveta_agenta(tmp_path):
    assert TE.imena_opus_zadaniya(tmp_path / 'plan-clean.json') == {}


def test_ploskij_snimok(tmp_path):
    """Раскладка снимка: модуль в корне, список и выключатель — в tools/floorplan рядом."""
    for src, dst in ((ETAZHI / 'neutral_names.py', 'neutral_names.py'), (FP / 'rules/tipy_pomeshchenij.json', 'tools/floorplan/rules/tipy_pomeshchenij.json'),
                     (ETAZHI / 'rules/imena.json', 'tools/floorplan/etazhi/rules/imena.json')):
        (tmp_path / dst).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(src, tmp_path / dst)
    import importlib.util
    sp = importlib.util.spec_from_file_location('imena_v3_snimok', tmp_path / 'neutral_names.py')
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    assert m.imena_opus(plan_iz('Ванная', 'Ванная комната')) == {'r0': 'Ванная'}
