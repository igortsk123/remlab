"""Целостность плана перед 3D (T-20261130-celostnost-plana, владелец TG 2857, совет 132 с 4 правками; `tools/floorplan/etazhi/celostnost.py`, правила `rules/celostnost.json`).
Без сети, моделей и данных DEV (CI, job planner). Пара «хороший молчит / плохой ловит» на каждую включённую проверку (те же случаи, что ± контроль мерки на 189 планах):
  = хорошие: рукотворный мини-план (коридор 1,2 м, двери 0,9 м) и реальные планы-фикстуры репозитория молчат; единицы м = см;
  + К1 наезд (комната сдвинута), К2 «бабочка», К3а проём за концом стены (с допуском 5 см: на 3 см молчим), К3б дверь в пустоту (комнаты за ней нет), К3в налезающие проёмы,
    К5 контур не замкнут (наружная стена названа внутренней — в `steny`);
  − НЕ ловим (совет 132): висячий конец стены (К4), узкий коридор 0,6 м (К6), дверь 1,5 м (К7) — план молчит;
  = лист «не легло» — К3б одной строкой, без перечня комнат; выключатель `enabled=false` → пусто, в итоге поля нет; сбой плана → [] (итог не роняем);
  = порядок и поля строки (контракт `etazhi.celostnost`): kod из закрытого списка, n ≥ 1, ≤ 8 комнат; готовые проверки не продублированы (plan_ruki), TOUCH_M = storozh.TOUCH_M."""
import copy
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import celostnost as CEL  # noqa: E402
import plan_ruki as PR  # noqa: E402
import try_etazhi as TE  # noqa: E402

REAL = [
    'tools/floorplan/etazhi/fixtures/steny/kazan-14726759/plan-clean.json',
    'tools/floorplan/etazhi/test_plan_to_result_fixtures/krasnodar-14607645-plan-clean.json',
    'tools/floorplan/etazhi/test_plan_to_result_fixtures/omsk-7435165-plan-clean.json',
]


def mini(cor_w=1.2, door_w=0.9):
    """Рукотворный мини-план 6×(cor_w+3): коридор внизу, две комнаты сверху; контуры по осям, наружные стены замкнуты."""
    H = cor_w + 3.0
    walls = [('w_s', (0, 0), (6, 0), 'exterior'), ('w_e', (6, 0), (6, H), 'exterior'), ('w_n', (6, H), (0, H), 'exterior'), ('w_w', (0, H), (0, 0), 'exterior'),
             ('w_c', (0, cor_w), (6, cor_w), 'interior'), ('w_m', (3, cor_w), (3, H), 'interior')]
    rooms = [('r_cor', 'Коридор', [(0, 0), (6, 0), (6, cor_w), (0, cor_w)]), ('r_a', 'Комната 1', [(0, cor_w), (3, cor_w), (3, H), (0, H)]),
             ('r_b', 'Комната 2', [(3, cor_w), (6, cor_w), (6, H), (3, H)])]
    ops = [{'id': 'd_a', 'wall': 'w_c', 'type': 'door', 'offset': 1.0, 'width': door_w}, {'id': 'd_b', 'wall': 'w_c', 'type': 'door', 'offset': 4.0, 'width': door_w},
           {'id': 'd_in', 'wall': 'w_s', 'type': 'door', 'offset': 2.5, 'width': door_w},
           {'id': 'win_a', 'wall': 'w_n', 'type': 'window', 'offset': 1.0, 'width': 1.2}, {'id': 'win_b', 'wall': 'w_n', 'type': 'window', 'offset': 4.0, 'width': 1.2}]
    return {'version': 1, 'name': 'mini', 'units': 'm', 'meta': {}, 'levels': [{'id': 'l0', 'walls': [{'id': a, 'from': list(b), 'to': list(c), 'kind': k} for a, b, c, k in walls],
            'openings': ops, 'rooms': [{'id': a, 'name': b, 'polygon': [list(p) for p in c]} for a, b, c in rooms]}]}


def kody(plan, **kw):
    return [s['kod'] for s in CEL.proverit(plan, **kw)]


def lv(p):
    return p['levels'][0]


def real(i):
    return json.loads((ROOT / REAL[i]).read_text(encoding='utf-8'))


# ── хорошие молчат ─────────────────────────────────────────────────────────────────────────────

def test_horoshij_molchit_realnyj_i_mini():
    assert CEL.proverit(mini()) == []
    for i in range(len(REAL)):
        assert CEL.proverit(real(i)) == [], REAL[i]


def test_horoshij_molchit_santimetry_ravny_metram():
    p = mini()
    k = 100.0
    s = copy.deepcopy(p)
    s['units'] = 'cm'
    L = lv(s)
    for w in L['walls']:
        w['from'], w['to'] = [c * k for c in w['from']], [c * k for c in w['to']]
    for o in L['openings']:
        o['offset'], o['width'] = o['offset'] * k, o['width'] * k
    for r in L['rooms']:
        r['polygon'] = [[c * k for c in pt] for pt in r['polygon']]
    assert CEL.proverit(s) == []
    # и плохой план в сантиметрах ловится так же, как в метрах
    for o in lv(s)['openings']:
        if o['id'] == 'd_a':
            o['offset'] += 50.0 * k
    assert kody(s) == ['proyom_za_stenoj']


# ── плохие ловятся ─────────────────────────────────────────────────────────────────────────────

def test_plohoj_lovitsya_nalozhenie_komnat():
    p = mini()
    for a in next(r for r in lv(p)['rooms'] if r['id'] == 'r_a')['polygon']:
        a[0] += 0.6
        a[1] += 0.6
    s = CEL.proverit(p)
    assert s[0]['kod'] == 'nalozhenie' and s[0]['n'] >= 1
    assert 'Комната 1' in s[0]['komnaty']


def test_plohoj_lovitsya_samoperesechenie_babochka():
    p = mini()
    r = next(r for r in lv(p)['rooms'] if r['id'] == 'r_a')
    r['polygon'][1], r['polygon'][2] = r['polygon'][2], r['polygon'][1]
    s = CEL.proverit(p)
    assert 'samoperesechenie' in [x['kod'] for x in s]       # вторично дверь теряет комнату — ожидаемо (К3б)
    assert [x for x in s if x['kod'] == 'samoperesechenie'][0]['komnaty'] == ['Комната 1']


def test_plohoj_lovitsya_proyom_za_stenoj_s_dopuskom():
    p = mini()
    for o in lv(p)['openings']:
        if o['id'] == 'd_a':
            o['offset'] = 6.0 - 0.9 + 0.03                    # вылез на 3 см — в пределах допуска 5 см
    assert CEL.proverit(p) == []
    for o in lv(p)['openings']:
        if o['id'] == 'd_a':
            o['offset'] = 6.0 - 0.9 + 0.20                    # вылез на 20 см
    s = CEL.proverit(p)
    assert [x['kod'] for x in s] == ['proyom_za_stenoj'] and s[0]['n'] == 1
    p2 = mini()
    lv(p2)['openings'].append({'id': 'd_net', 'wall': 'net_takoj_steny', 'type': 'door', 'offset': 1.0, 'width': 0.9})   # стены нет — тоже «не на своей стене»
    assert kody(p2) == ['proyom_za_stenoj']


def test_plohoj_lovitsya_dver_v_pustotu():
    p = mini()
    lv(p)['rooms'] = [r for r in lv(p)['rooms'] if r['id'] != 'r_b']          # комнаты за дверью d_b нет в плане
    s = CEL.proverit(p)
    assert [x['kod'] for x in s] == ['dver_v_pustotu']
    assert s[0]['n'] == 1 and s[0]['komnaty'] == ['Коридор']
    # дверь, у которой нет ни одной комнаты (наружная стена без комнаты рядом), — тоже в пустоту
    p2 = mini()
    lv(p2)['rooms'] = [r for r in lv(p2)['rooms'] if r['id'] == 'r_a']
    assert kody(p2) == ['dver_v_pustotu']


def test_plohoj_lovitsya_dver_v_pustotu_ne_legla_odnoj_strokoj():
    p = mini()
    lv(p)['rooms'] = [r for r in lv(p)['rooms'] if r['id'] != 'r_b']
    s = CEL.proverit(p, ne_legla=True)
    assert s == [{'kod': 'dver_v_pustotu', 'n': 1}]                              # число — без перечня комнат (совет 132, правка 4)
    assert CEL.proverit(p, ne_legla=False)[0]['komnaty'] == ['Коридор']


def test_plohoj_lovitsya_proyomy_nalezayut():
    p = mini()
    lv(p)['openings'].append({'id': 'd_dup', 'wall': 'w_c', 'type': 'door', 'offset': 1.3, 'width': 0.9})
    s = CEL.proverit(p)
    assert [x['kod'] for x in s] == ['proyomy_nalezayut'] and s[0]['n'] == 1
    p2 = mini()
    lv(p2)['openings'].append({'id': 'd_rya', 'wall': 'w_c', 'type': 'door', 'offset': 1.9, 'width': 0.9})        # встык (1,0–1,9 и 1,9–2,8) — не налезает
    assert CEL.proverit(p2) == []


def test_plohoj_lovitsya_kontur_ne_zamknut_so_stenami():
    p = mini()
    for w in lv(p)['walls']:
        if w['id'] == 'w_e':
            w['kind'] = 'interior'                                                # наружная стена названа внутренней
    s = CEL.proverit(p)
    assert [x['kod'] for x in s] == ['kontur_ne_zamknut']
    assert s[0]['n'] == 1 and s[0]['steny'] == ['w_e']                            # список id — только справка (совет 132, правка 3)
    p2 = mini()
    lv(p2)['walls'] = [w for w in lv(p2)['walls'] if w['kind'] != 'exterior']      # наружных стен нет совсем — проверять нечего
    assert 'kontur_ne_zamknut' not in kody(p2)
    p3 = mini()
    lv(p3)['rooms'] = [dict(r, use='balcony') for r in lv(p3)['rooms']]            # одни уличные комнаты — площади жилых нет, молчим
    assert 'kontur_ne_zamknut' not in kody(p3)


# ── то, что в конвейер НЕ несём (совет 132) ──────────────────────────────────────────────────────

def test_ne_lovim_visyachij_konec_uzkij_koridor_shirokuyu_dver():
    p = mini()
    for w in lv(p)['walls']:
        if w['id'] == 'w_m':
            w['to'] = [3, 2.5]                                                    # внутренняя стена не доходит до наружной (К4) — молчим
    assert CEL.proverit(p) == []
    assert CEL.proverit(mini(cor_w=0.6)) == []                                    # коридор 0,6 м (К6) — «так на листе»
    p3 = mini()
    for o in lv(p3)['openings']:
        if o['id'] == 'd_a':
            o['width'] = 1.5                                                      # дверь 1,5 м (К7)
    assert CEL.proverit(p3) == []


# ── выключатель, сбои, форма строки ─────────────────────────────────────────────────────────────

def test_vyklyuchatel_pusto_i_polya_net():
    bad = mini()
    lv(bad)['rooms'] = [r for r in lv(bad)['rooms'] if r['id'] != 'r_b']
    assert CEL.proverit(bad)
    assert CEL.proverit(bad, pravila=dict(CEL.PRAVILA, enabled=False)) == []


def test_sboj_ne_ronyaet_itog(tmp_path):
    assert CEL.dlya_itoga(tmp_path / 'net-takogo.json') == []
    f = tmp_path / 'plan.json'
    f.write_text('{не json', encoding='utf-8')
    assert CEL.dlya_itoga(f) == []
    assert TE.celostnost_plana({'plan': str(f)}) == []
    assert TE.celostnost_plana({}) == []


def test_itog_iz_fajla_plana_i_lista_ne_legla(tmp_path):
    bad = mini()
    lv(bad)['rooms'] = [r for r in lv(bad)['rooms'] if r['id'] != 'r_b']
    f = tmp_path / 'plan-clean.json'
    f.write_text(json.dumps(bad), encoding='utf-8')
    assert TE.celostnost_plana({'plan': str(f)}) == [{'kod': 'dver_v_pustotu', 'n': 1, 'komnaty': ['Коридор']}]
    assert TE.celostnost_plana({'plan': str(f), 'overlay': {'overlay_status': 'легло'}})[0]['komnaty'] == ['Коридор']
    assert TE.celostnost_plana({'plan': str(f), 'overlay': {'overlay_status': 'частично'}})[0]['komnaty'] == ['Коридор']
    assert TE.celostnost_plana({'plan': str(f), 'overlay': {'overlay_status': 'не легло'}}) == [{'kod': 'dver_v_pustotu', 'n': 1}]
    good = tmp_path / 'good.json'
    good.write_text(json.dumps(mini()), encoding='utf-8')
    assert TE.celostnost_plana({'plan': str(good)}) == []


def test_forma_stroki_kak_v_kontrakte():
    p = mini()
    lv(p)['rooms'] = [dict(r, name='К%d' % i) for i, r in enumerate(lv(p)['rooms'])]
    for r in lv(p)['rooms']:
        r['polygon'] = [[a + 0.5 * i, b] for i, (a, b) in enumerate(r['polygon'])]      # у всех комнат сломанные контуры
    for w in lv(p)['walls']:
        if w['id'] == 'w_e':
            w['kind'] = 'interior'
    s = CEL.proverit(p)
    assert s and len({x['kod'] for x in s}) == len(s)                                # по строке на вид
    for x in s:
        assert x['kod'] in CEL.KODY and isinstance(x['n'], int) and x['n'] >= 1
        assert len(x.get('komnaty', [])) <= 8 and all(len(k) <= 80 for k in x.get('komnaty', []))
        assert len(x.get('steny', [])) <= 16
        assert set(x) <= {'kod', 'n', 'komnaty', 'steny'}
    assert [CEL.KODY.index(x['kod']) for x in s] == sorted(CEL.KODY.index(x['kod']) for x in s)   # порядок К-номеров


def test_kontrakt_i_pravila_soglasovany():
    ts = (ROOT / 'contracts' / 'trial.ts').read_text(encoding='utf-8')
    blok = ts[ts.index('celostnost: z.array'):]
    enum = re.search(r'kod: z\.enum\(\[([^\]]*)\]\)', blok).group(1)
    assert [x.strip().strip('"') for x in enum.split(',')] == list(CEL.KODY)          # enum контракта = KODY модуля
    for k, v in CEL.PRAVILA.items():
        if not k.startswith('_'):
            assert ('_%s_why' % k) in CEL.PRAVILA and CEL.PRAVILA['_%s_why' % k], k    # у каждого порога — причина (_why)
    assert CEL.PRAVILA['enabled'] is True


def test_gotovye_proverki_ne_produblirovany_i_kasanie_kak_u_storozha():
    for name in ('_valid', '_nalozhenie', '_lv0', '_num', '_len', 'UNIT'):
        assert hasattr(PR, name), name                                                # переименуют — тест красный
    src = (ROOT / 'tools' / 'floorplan' / 'etazhi' / 'storozh.py').read_text(encoding='utf-8')
    assert float(re.search(r'^TOUCH_M\s*=\s*([0-9.]+)', src, re.M).group(1)) == CEL.PRAVILA['kasanie_m']


def test_try_etazhi_vstavka_otdelnoj_strokoj_ne_flag_ne_verdikt():
    src = (ROOT / 'tools' / 'floorplan' / 'try_etazhi.py').read_text(encoding='utf-8')
    assert "res['etazhi']['celostnost'] = cel" in src
    assert 'celostnost' not in src[src.index("res['flags'] = list(dict.fromkeys("):].split('\n', 1)[0]      # не в флагах итога
    assert 'celostnost' not in (ROOT / 'tools' / 'floorplan' / 'etazhi' / 'storozh.py').read_text(encoding='utf-8')   # не в сторожe


# ── журнал выбросов (п.2, советник за владельца 20.12, TG 3709, ADR-0569): что сборка 3D молча выбрасывает — строкой в итог ──
def _s_vybrosami():
    """mini + комната-«бабочка» (контур из двух кусков — не лечится), комната из двух точек, проём без стены и проём на стене нулевой длины."""
    p = mini()
    lv = p['levels'][0]
    lv['rooms'] += [{'id': 'r_z', 'name': 'Щель', 'polygon': [[0, 0], [1, 1], [1, 0], [0, 1]]}, {'id': 'r_t', 'name': 'Огрызок', 'polygon': [[0, 0], [1, 1]]}]
    lv['walls'].append({'id': 'w_0', 'kind': 'interior', 'from': [1, 1], 'to': [1, 1], 'thickness': 0.1})
    lv['openings'] += [{'id': 'd_x', 'wall': 'net_takoj', 'type': 'door', 'offset': 0.0, 'width': 0.9}, {'id': 'd_0', 'wall': 'w_0', 'type': 'door', 'offset': 0.0, 'width': 0.9}]
    return p


def _po_sborke(plan):
    """Что выбросила настоящая сборка: (комнат выброшено, проёмов выброшено) — сверка с `plan_to_result.convert_level`."""
    import plan_to_result as P2R
    k = P2R.UNIT.get(plan.get('units', 'cm'), 1.0)
    komnat = proemov = 0
    for i, lv in enumerate(plan['levels'][:6]):
        panel = P2R.convert_level(lv, k, i, [])
        komnat += len(lv.get('rooms', [])) - len(panel['rooms'])
        proemov += len(lv.get('openings', [])) - len(panel['openings'])
    return komnat, proemov


def test_zhurnal_vybrosov_schitaet_kak_sborka():
    """Журнал выбросов считает то же, что реально выбросила `convert_level` (на рукотворном плане и на реальных фикстурах), и называет комнаты; хороший план молчит."""
    p = _s_vybrosami()
    komnaty, proemy = CEL.vybrosy(p)
    assert (len(komnaty), proemy) == _po_sborke(p) == (1, 2) and komnaty == ['Огрызок']   # «бабочка» buffer(0) лечит одним куском — не выброс
    s = CEL.zhurnal_vybrosov(p)
    assert s == [{'kod': 'komnata_otbroshena', 'n': 1, 'komnaty': ['Огрызок']}, {'kod': 'proyom_otbroshen', 'n': 2}]
    assert CEL.zhurnal_vybrosov(mini()) == []
    for rel in REAL:
        plan = json.loads((ROOT / rel).read_text(encoding='utf-8'))
        assert (len(CEL.vybrosy(plan)[0]), CEL.vybrosy(plan)[1]) == _po_sborke(plan), rel


def test_zhurnal_vybrosov_idet_v_itog_a_proverit_ne_trogaet(tmp_path):
    """Строки выбросов — только в итоге (`dlya_itoga`): `proverit` (им сверяет подтяжка) их не знает."""
    f = tmp_path / 'plan-clean.json'
    f.write_text(json.dumps(_s_vybrosami()), encoding='utf-8')
    kody = [x['kod'] for x in CEL.dlya_itoga(f)]
    assert kody[-2:] == ['komnata_otbroshena', 'proyom_otbroshen']
    assert 'komnata_otbroshena' not in [x['kod'] for x in CEL.proverit(_s_vybrosami())]


def test_zhurnal_vybrosov_vyklyuchatel(tmp_path, monkeypatch):
    """−контроль: выключатель `zhurnal_vybrosov` = false — строк нет, итог как до правила."""
    import sovetnik_0569 as S
    r = tmp_path / 'sov.json'
    r.write_text('{"zhurnal_vybrosov": false}', encoding='utf-8')
    monkeypatch.setattr(S, 'RULES', r)
    assert CEL.zhurnal_vybrosov(_s_vybrosami()) == []
