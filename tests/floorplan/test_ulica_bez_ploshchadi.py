"""Лоджия/балкон, у строки таблицы которой НЕТ площади (T-20261203-14m, владелец TG 4514): связь с комнатой по номеру подписи и/или точке подписи.
Без сети, моделей и данных DEV (CI, job floorplan). «Плохой ловится»: без правила такая лоджия оставалась «Комнатой N» без `use: balcony`. Спорное — не связываем.
  `plan_pravila.svyazat_ulicu_bez_ploshchadi` / `slovo_ulicy` → `try_etazhi.stroki_ulicy_bez_ploshchadi` → `plan_pravila.pometit_ulicu` → `try_etazhi.imena_po_nomeram` (номер держим)."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import komnaty_tablica as KT  # noqa: E402
import nomera as NM  # noqa: E402
import plan_pravila as PP  # noqa: E402
import try_etazhi as TE  # noqa: E402


def sq(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def plan(imena=('2', '2а'), notes='Loggia 2а is included, 1.0 m parapet assumed. Room 2 has a balcony door.', **loj):
    """Комната и под ней лоджия, у лоджии стены по всему контуру (ограждение есть)."""
    k = [[0, 0], [3, 0], [3, 4], [0, 4], [3, 5.7], [0, 5.7]]
    walls = [{'id': 'w%d' % i, 'from': k[a], 'to': k[b], 'thickness': 0.12} for i, (a, b) in enumerate(((0, 1), (1, 2), (2, 3), (3, 0), (2, 4), (4, 5), (5, 3)))]
    return {'version': 1, 'name': 'Квартира: комната, лоджия', 'units': 'm', 'meta': {'notes': notes}, 'levels': [{'id': 'L0', 'walls': walls, 'openings': [], 'rooms': [
        {'id': 'r2', 'name': imena[0], 'polygon': sq(0, 0, 3, 4), 'area': 12.0},
        dict({'id': 'r2a', 'name': imena[1], 'polygon': sq(0, 4, 3, 5.7)}, **loj)]}]}


def stroka(nomer=1, nazvanie='Помещение 2a', tip='balcony', ploshchad=None, ulica=True):
    return {'nomer': nomer, 'nazvanie': nazvanie, 'tip': tip, 'ulica': ulica, 'ploshchad': {'znach': ploshchad}}


def nom(metka='2a', otkuda='list', stroka_=1):
    return [{'stroka': 0, 'metka': '2', 'otkuda': 'list', 'pt': [500, 300]}, {'stroka': stroka_, 'metka': metka, 'otkuda': otkuda, 'pt': [500, 800]}]


def svyazat(otvet=None, stroki=None, nomera=None, po_tochke=None, zanyaty=()):
    return PP.svyazat_ulicu_bez_ploshchadi(otvet or plan(), stroki or [stroka()], nomera or nom(), po_tochke or {}, NM.metka_lista, zanyaty)


@pytest.fixture(autouse=True)
def _imena_vklyucheny(tmp_path_factory, monkeypatch):
    """На /try имена кодом выключены (владелец TG 4528, 4562–4570) — тесты поведения включают их сами в копии imena.json."""
    d = json.loads(KT.IMENA_PATH.read_text(encoding='utf-8'))
    for k in ('ulica_po_privedennoj', 'bez_podpisi_po_pravilam', 'ulica_bez_ploshchadi'):
        d[k] = dict(d[k], enabled=True)
    f = tmp_path_factory.mktemp('imena') / 'imena.json'
    f.write_text(json.dumps(d), encoding='utf-8')
    monkeypatch.setattr(KT, 'IMENA_PATH', f)


def test_vyklyuchatel_vykl_i_s_poyasneniem():
    d = json.loads((ROOT / 'tools' / 'floorplan' / 'etazhi' / 'rules' / 'imena.json').read_text(encoding='utf-8'))      # живой файл, не копия фикстуры
    assert d['ulica_bez_ploshchadi']['enabled'] is False and d['_why_ulica_bez_ploshchadi'] and 'TG 4562' in d['_why_vykl_0812']
    assert KT.ulica_bez_ploshchadi(d) is False


@pytest.mark.parametrize('po_tochke, kak', [({}, 'по номеру'), ({1: ('r2a', True)}, 'по номеру и точке')])
def test_plohoj_lovitsya_po_nomeru_s_kirillicej_i_latinicej(po_tochke, kak):
    got = svyazat(po_tochke=po_tochke)
    assert list(got) == ['r2a']
    v = got['r2a']
    assert v['imya'] == 'Лоджия' and v['ulica'] is True and v['kak'] == kak                          # одно слово, без номера листа (TG 2334)


def test_po_tochke_kogda_nomera_v_otvete_net():
    got = svyazat(otvet=plan(imena=('2', 'Помещение'), notes=''), po_tochke={1: ('r2a', True)})
    assert got['r2a']['kak'] == 'по точке' and got['r2a']['imya'] == 'Балкон'                         # слова у этого номера в ответе нет → по виду читателя


def test_nash_nomer_ne_s_lista_ne_ishchetsya_v_otvete():
    got = svyazat(otvet=plan(imena=('2', '')), nomera=nom(metka='3', otkuda='nash'), po_tochke={1: ('r2a', True)})
    assert got['r2a']['imya'] == 'Балкон' and got['r2a']['kak'] == 'по точке'


@pytest.mark.parametrize('kw', [
    dict(po_tochke={1: ('r2', True)}),                                                              # номер и точка — разные комнаты
    dict(otvet=plan(imena=('2а', '2а'))),                                                          # номер у двух комнат
    dict(nomera=nom() + [{'stroka': 7, 'metka': '2а', 'otkuda': 'list'}], po_tochke={}),             # номер у двух строк, точки нет
    dict(otvet=plan(area=2.1)),                                                                     # у комнаты напечатана площадь, у строки нет
    dict(stroki=[stroka(ploshchad=4.1)]),                                                           # площадь есть — прежний путь (по площади)
    dict(stroki=[stroka(ulica=False)]),
    dict(zanyaty={'r2a'}),                                                                          # уже связана по площади
    dict(otvet=plan(imena=('2', 'Помещение')), po_tochke={1: ('r2a', False)}),                       # только точка, и она в комнате не одна
    dict(otvet=plan(imena=('2', '3')), po_tochke={1: ('r2a', True)}),                                # только точка, а у комнаты свой другой номер
    dict(otvet=plan(imena=('2', 'Кухня')), po_tochke={1: ('r2a', True)}),                            # только точка, а комната названа жилой
    dict(stroki=[stroka(), stroka(nomer=5)], po_tochke={1: ('r2a', True), 5: ('r2a', True)},
         nomera=nom() + [{'stroka': 5, 'metka': '9', 'otkuda': 'list'}], otvet=plan(imena=('2', ''))),  # две строки на одну комнату
])
def test_spornoe_ne_svyazyvaem(kw):
    assert svyazat(**kw) == {}


@pytest.mark.parametrize('nazvanie, notes, tip, slovo', [
    ('Лоджия 2a', '', 'balcony', 'Лоджия'),
    ('Балкон', 'Loggia 2а', 'loggia', 'Балкон'),                                  # слово строки таблицы главнее
    ('Помещение 2a', 'The room: лоджия «2а».', 'balcony', 'Лоджия'),
    ('Помещение 2a', 'Loggia 2а. Also balcony 2а.', 'balcony', 'Балкон'),          # названы оба — по виду читателя
    ('Помещение 2a', 'Loggia 2аb, loggia 12а', 'terrace', 'Терраса'),             # чужие номера не считаются
    ('Помещение 2a', '', 'loggia', 'Лоджия'),
])
def test_slovo_ulicy(nazvanie, notes, tip, slovo):
    assert PP.slovo_ulicy(nazvanie, '2a', {'meta': {'notes': notes}}, tip) == slovo


def zadanie(tmp_path, otvet, stroki):
    (tmp_path / 'komnaty.json').write_text(json.dumps({'stroki': stroki, 'nomera': {'v': 1, 'nomera': nom()}}), encoding='utf-8')
    (tmp_path / 'plan.json').write_text(json.dumps(otvet), encoding='utf-8')
    clean = json.loads(json.dumps(otvet))
    for i, r in enumerate(clean['levels'][0]['rooms']):
        r['name'] = 'Комната %d' % (i + 1)                                          # как в plan-clean: номера листа уже заменены
    return clean, {'plan': str(tmp_path / 'plan-clean.json'), 'fit': None}, SimpleNamespace(wd=str(tmp_path), sheet=None)


def test_put_celikom_imya_pometka_i_itog(tmp_path):
    kom = [stroka(nomer=0, nazvanie='Комната 2', tip='living', ploshchad=12.0, ulica=False), stroka()]
    clean, col, ctx = zadanie(tmp_path, plan(), kom)
    st = TE.stroki_ulicy_bez_ploshchadi(clean, col, ctx)
    assert list(st) == ['r2a']
    p = PP.pometit_ulicu(clean, st, [])
    r = p['levels'][0]['rooms'][1]
    assert r['name'] == 'Лоджия' and r['use'] == 'balcony' and r['imya_ulicy'] == 'Лоджия'
    assert 'use' not in p['levels'][0]['rooms'][0] and clean['levels'][0]['rooms'][1]['name'] == 'Комната 2'          # вход не меняли

    res = {'panels': [{'rooms': [{'id': 'p0-r0', 'name': 'Комната 1'}, {'id': 'p0-r1', 'name': 'Лоджия'}]}]}
    nsv = {'komnaty': {'0': {'metka': '2', 'stroka': 0}, '1': {'metka': '2a', 'stroka': 1}}}
    TE.imena_po_nomeram(res, {'stroki': kom, 'nomera': {'nomera': nom()}}, nsv, derzhat={'1'})
    assert res['panels'][0]['rooms'][1]['name'] == 'Лоджия'                                    # именем строки «Помещение 2a» не переименовываем


def test_dve_lodzhii_bez_ploshchadi_nomeruyutsya_po_poryadku(tmp_path, monkeypatch):
    """Две лоджии без площади в одной квартире → «Лоджия 1», «Лоджия 2» (TG 2334) — через `nomera_v_result`, как в итоге."""
    import podgonka as PODG
    otvet = plan(imena=('2', '2а'), notes='Loggia 2а, loggia 1а.')
    lv = otvet['levels'][0]
    lv['walls'] += [{'id': 'w%d' % i, 'from': a, 'to': b, 'thickness': 0.12} for i, (a, b) in enumerate((([0, 0], [0, -1.7]), ([0, -1.7], [3, -1.7]), ([3, -1.7], [3, 0])), 7)]
    lv['rooms'].append({'id': 'r1a', 'name': '1а', 'polygon': sq(0, -1.7, 3, 0)})
    kom = [stroka(nomer=0, nazvanie='Комната 2', tip='living', ploshchad=12.0, ulica=False), stroka(), stroka(nomer=2, nazvanie='Помещение 1a')]
    nomera = nom() + [{'stroka': 2, 'metka': '1a', 'otkuda': 'list', 'pt': [500, 100]}]
    clean, col, ctx = zadanie(tmp_path, otvet, kom)
    (tmp_path / 'komnaty.json').write_text(json.dumps({'stroki': kom, 'nomera': {'v': 1, 'nomera': nomera}}), encoding='utf-8')
    p = PP.pometit_ulicu(clean, TE.stroki_ulicy_bez_ploshchadi(clean, col, ctx), [])
    assert [r['name'] for r in p['levels'][0]['rooms'][1:]] == ['Лоджия', 'Лоджия']
    (tmp_path / 'plan-clean.json').write_text(json.dumps(p), encoding='utf-8')
    monkeypatch.setattr(PODG, 'proverit', lambda *a, **k: None)
    monkeypatch.setattr(NM, 'sverit', lambda *a, **k: {'komnaty': {'0': {'metka': '2', 'stroka': 0}, '1': {'metka': '2a', 'stroka': 1}, '2': {'metka': '1a', 'stroka': 2}}})
    res = {'panels': [{'rooms': [{'id': 'p0-r%d' % i, 'name': r['name']} for i, r in enumerate(p['levels'][0]['rooms'])]}]}
    TE.nomera_v_result(ctx, res, tmp_path / 'plan-clean.json', None)
    assert [r['name'] for r in res['panels'][0]['rooms'][1:]] == ['Лоджия 1', 'Лоджия 2']


def test_vyklyucheno_kak_bylo(tmp_path, monkeypatch):
    d = json.loads(KT.IMENA_PATH.read_text(encoding='utf-8'))
    d['ulica_bez_ploshchadi'] = {'enabled': False}
    f = tmp_path / 'imena.json'
    f.write_text(json.dumps(d), encoding='utf-8')
    monkeypatch.setattr(KT, 'IMENA_PATH', f)
    clean, col, ctx = zadanie(tmp_path, plan(), [stroka()])
    assert TE.stroki_ulicy_bez_ploshchadi(clean, col, ctx) == {}
