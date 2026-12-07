"""Сплошное остекление на скосе/дуге и «балкон за тонкой стеной» кодом после нейросети (T-20261207-15, замечания владельца TG 4024/4034/4037).
Планы нарисованы здесь же, без сети, моделей и данных DEV (CI, job floorplan). «Плохой ловится»: без правил дуга оставалась окнами с простенками, а балкон —
«Комнатой 2»; эркер без окон и с одним окном, окна за глухой стеной, прямая стена, толстая наружная стена и подписанная «Лоджия» не трогаются.
  `etazhi/ostekleni_balkony.primenit` → `try_etazhi.ostekleni_i_balkony` (копия входа, отметки выхода, повтор, выключатели)."""
import hashlib
import json
import math
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import ostekleni_balkony as OB  # noqa: E402
import try_etazhi as TE  # noqa: E402

PR = OB.pravila()
TOLKO_OSTEKLENIE = dict(PR, balkon={'enabled': False})
DUGA = [(0, 4), (2, 5), (4, 5.35), (6, 5), (8, 4)]


def stena(i, a, b, t, kind='exterior'):
    return {'id': i, 'from': list(a), 'to': list(b), 'thickness': t, 'height': 2.7, 'kind': kind}


def okno(i, wall, offset, width):
    return {'id': i, 'type': 'window', 'wall': wall, 'offset': offset, 'width': width}


def dlina(w):
    return math.dist(w['from'], w['to'])


def plan(walls, openings, rooms):
    return {'version': 'plan.v1', 'units': 'm', 'levels': [{'walls': walls, 'openings': openings, 'rooms': rooms}]}


def komnata(i, name, polygon):
    return {'id': i, 'name': name, 'polygon': [list(p) for p in polygon]}


def duga(okna=None, tolshchina=0.1):
    """Дом 8×4 м, над ним дуга из четырёх звеньев. okna: [(звено, offset, width)]; по умолчанию — по окну на звено с отступом 0,15."""
    walls = [stena('niz', (0, 0), (8, 0), 0.4), stena('levo', (0, 0), (0, 4), 0.4), stena('pravo', (8, 0), (8, 4), 0.4), stena('verh', (0, 4), (8, 4), 0.4)]
    walls += [stena('a%d' % i, DUGA[i], DUGA[i + 1], tolshchina) for i in range(4)]
    if okna is None:
        okna = [(i, 0.15, math.dist(DUGA[i], DUGA[i + 1]) - 0.3) for i in range(4)]
    ops = [okno('o%d' % n, 'a%d' % i, off, w) for n, (i, off, w) in enumerate(okna)]
    rooms = [komnata('r1', 'Гостиная', [(0, 0), (8, 0), (8, 4), (0, 4)]), komnata('r2', 'Лоджия', [(0, 4), (8, 4), (6, 5), (4, 5.35), (2, 5)])]
    return plan(walls, ops, rooms)


def okna_na(p, wall):
    return [(o['offset'], o['width']) for o in p['levels'][0]['openings'] if o['wall'] == wall and o['type'] == 'window']


def test_duga_sploshnoe():
    vhod, notes = duga(), []
    kopiya = json.dumps(vhod, sort_keys=True)
    p = OB.primenit(vhod, notes, TOLKO_OSTEKLENIE)
    assert json.dumps(vhod, sort_keys=True) == kopiya                      # вход не меняется
    walls = {w['id']: w for w in p['levels'][0]['walls']}
    for i in ('a1', 'a2'):                                                 # внутренние звенья — без простенков на стыках
        (off, w), = okna_na(p, i)
        assert off == pytest.approx(0, abs=1e-3) and w == pytest.approx(dlina(walls[i]), abs=1e-3)
    assert any('сплошное остекление' in n and 'окон рядом 4' in n for n in notes)
    assert OB.primenit(p, [], TOLKO_OSTEKLENIE) is p                       # повтор ничего не меняет


def test_dver_ostayotsya_dveryu():
    vhod = duga()
    vhod['levels'][0]['openings'] = [o for o in vhod['levels'][0]['openings'] if o['wall'] != 'a1']
    vhod['levels'][0]['openings'] += [{'id': 'd', 'type': 'door', 'wall': 'a1', 'offset': 0.2, 'width': 0.9}, okno('o9', 'a1', 1.2, 0.7)]
    p = OB.primenit(vhod, [], TOLKO_OSTEKLENIE)
    assert [o for o in p['levels'][0]['openings'] if o['type'] == 'door'] == [{'id': 'd', 'type': 'door', 'wall': 'a1', 'offset': 0.2, 'width': 0.9}]
    assert all(off >= 1.1 - 1e-3 or off + w <= 0.2 + 1e-3 for off, w in okna_na(p, 'a1'))


@pytest.mark.parametrize('okna', [[], [(1, 0.2, 1.2)]], ids=['bez_okon', 'odno_okno'])
def test_erker_bez_okon_i_s_odnim_ne_trogaem(okna):
    vhod = duga(okna)
    assert OB.primenit(vhod, [], TOLKO_OSTEKLENIE) is vhod


def test_gluhaya_stena_ne_skleivaet():
    daleko = duga([(0, 0.2, 0.6), (3, 1.4, 0.6)])
    assert OB.primenit(daleko, [], TOLKO_OSTEKLENIE) is daleko
    prostenok = duga([(0, 0.2, 1.7), (1, 0.4, 1.2)], tolshchina=0.35)     # эркер с глухим простенком ~0,7 м (как на листе)
    assert OB.primenit(prostenok, [], TOLKO_OSTEKLENIE) is prostenok


def test_pryamaya_stena_ne_uchastok():
    vhod = plan([stena('niz', (0, 0), (6, 0), 0.1), stena('levo', (0, 0), (0, 3), 0.1)], [okno('o1', 'niz', 0.5, 2.0), okno('o2', 'niz', 2.8, 2.0)],
                [komnata('r1', 'Кухня', [(0, 0), (6, 0), (6, 3), (0, 3)])])
    assert OB.primenit(vhod, [], TOLKO_OSTEKLENIE) is vhod


def za_oknom(imya='Комната 2', tonkaya=0.1, glubina=1.2, komnata_est=True, bok=0.1):
    """Комната 4×4, за стеной с окном (0,4 м) — пространство глубиной `glubina` и наружная стена толщиной `tonkaya`; боковые стены пространства — `bok`."""
    y = 4 + glubina
    walls = [stena('niz', (0, 0), (4, 0), 0.4), stena('levo', (0, 0), (0, 4), 0.4), stena('pravo', (4, 0), (4, 4), 0.4),
             stena('bok_l', (0, 4), (0, y), bok), stena('bok_p', (4, 4), (4, y), bok),
             stena('s_oknom', (0, 4), (4, 4), 0.4), stena('naruzhnaya', (0, y), (4, y), tonkaya)]
    rooms = [komnata('r1', 'Спальня', [(0, 0), (4, 0), (4, 4), (0, 4)])]
    if komnata_est:
        rooms.append(komnata('r2', imya, [(0, 4), (4, 4), (4, y), (0, y)]))
    return plan(walls, [okno('o1', 's_oknom', 1.0, 1.5)], rooms)


def ulica(p):
    return p['levels'][0]['rooms'][1]


def test_balkon_za_tonkoj():
    notes = []
    p = OB.primenit(za_oknom(), notes, PR)
    r = ulica(p)
    assert r['name'] == r['imya_ulicy'] == 'Балкон' and r['use'] == 'balcony'
    novye = [o for o in p['levels'][0]['openings'] if o['type'] == 'window' and o['id'] != 'o1']
    assert novye and 'naruzhnaya' in {o['wall'] for o in novye}
    assert any('балкон за тонкой стеной' in n for n in notes)


def test_utoplennaya_lodzhiya_a_ne_balkon():
    """TG 3962: толстые боковые стены — утоплена в дом: «Лоджию» не переименовываем, безымянную зовём «Лоджия», боковые стены дома не стеклим."""
    vhod = za_oknom(imya='Лоджия', bok=0.4)
    assert OB.primenit(vhod, [], PR) is vhod
    p = OB.primenit(za_oknom(bok=0.4), [], PR)
    assert (ulica(p)['name'], ulica(p)['use']) == ('Лоджия', 'balcony')
    assert {o['wall'] for o in p['levels'][0]['openings'] if o['id'] != 'o1' and o['type'] == 'window'} == {'naruzhnaya'}
    odna = za_oknom(imya='Лоджия')
    next(w for w in odna['levels'][0]['walls'] if w['id'] == 'bok_p')['thickness'] = 0.4            # толстая стена только с одной стороны — тоже не переименовываем
    assert OB.primenit(odna, [], PR) is odna


def test_komnaty_net_dobavlyaem():
    pytest.importorskip('shapely')
    p = OB.primenit(za_oknom(komnata_est=False), [], PR)
    assert [(r['id'], r['name']) for r in p['levels'][0]['rooms']][1] == ('r_balkon_kodom_1', 'Балкон')


@pytest.mark.parametrize('kw', [{'tonkaya': 0.4}, {'glubina': 3.4}, {'imya': 'Кладовая'}], ids=['tolstaya', 'daleko', 'imya_vida'])
def test_tolstaya_stena_ne_balkon(kw):
    vhod = za_oknom(**kw)
    assert OB.primenit(vhod, [], PR) is vhod


def test_lodzhiya_podpisana_ostayotsya():
    vhod = za_oknom(imya='Лоджия')
    assert ulica(OB.primenit(vhod, [], PR, lodzhiya_na_liste=True))['name'] == 'Лоджия'
    assert ulica(OB.primenit(vhod, [], PR, lodzhii={'r2'}))['name'] == 'Лоджия'
    assert ulica(OB.primenit(vhod, [], PR))['name'] == 'Балкон'            # имя дал код, на листе слова нет


def test_vyklyuchateli():
    assert PR['balkon']['enabled'] is True and PR['osteklenie']['enabled'] is True
    vyk = {'balkon': {'enabled': False}, 'osteklenie': {'enabled': False}}
    for vhod in (duga(), za_oknom()):
        assert OB.primenit(vhod, [], vyk) is vhod


def zadanie(tmp_path, vhod):
    op = tmp_path / 'opus'
    op.mkdir()
    txt = json.dumps(vhod, ensure_ascii=False)
    (op / 'plan-clean.json').write_text(txt, encoding='utf-8')
    sha = hashlib.sha256(txt.encode('utf-8')).hexdigest()
    for imya in ('podtyazhka.json', 'okna-tipovye.json'):
        (op / imya).write_text(json.dumps({'vyhod_sha': sha}), encoding='utf-8')
    return SimpleNamespace(wd=tmp_path, sid=None), {'plan': str(op / 'plan-clean.json')}, op, txt


def test_shag_kopiya_otmetki_povtor(tmp_path):
    ctx, col, op, vhod = zadanie(tmp_path, za_oknom())
    do_pravok = op / 'plan-clean.do-ruki.json'
    do_pravok.write_text(vhod, encoding='utf-8')
    notes = TE.ostekleni_i_balkony(ctx, col, {'do': do_pravok})
    vyhod = (op / 'plan-clean.json').read_text(encoding='utf-8')
    assert notes and ulica(json.loads(vyhod))['name'] == 'Балкон'
    assert ulica(json.loads(do_pravok.read_text(encoding='utf-8')))['name'] == 'Балкон'      # масштаб и переходник берут план до правок
    assert (op / 'plan-clean.do-ostekleniya.json').read_text(encoding='utf-8') == vhod
    sha = hashlib.sha256(vyhod.encode('utf-8')).hexdigest()
    for imya in ('podtyazhka.json', 'okna-tipovye.json'):
        assert json.loads((op / imya).read_text(encoding='utf-8'))['vyhod_sha'] == sha
    assert TE.ostekleni_i_balkony(ctx, col, None) == []
    assert (op / 'plan-clean.json').read_text(encoding='utf-8') == vyhod


@pytest.mark.parametrize('fajl,dannye', [('opus/plan.json', za_oknom(imya='Лоджия')),
                                          ('komnaty.json', {'stroki': [{'nazvanie': 'Лоджия', 'imya_na_liste': True}]})], ids=['agent', 'list'])
def test_shag_lodzhiyu_ne_pereimenovyvaet(tmp_path, fajl, dannye):
    ctx, col, op, _vhod = zadanie(tmp_path, za_oknom(imya='Лоджия'))
    (tmp_path / fajl).write_text(json.dumps(dannye, ensure_ascii=False), encoding='utf-8')
    TE.ostekleni_i_balkony(ctx, col, None)
    assert ulica(json.loads((op / 'plan-clean.json').read_text(encoding='utf-8')))['name'] == 'Лоджия'


def test_shag_vyklyuchen_i_sboj(tmp_path):
    ctx, col, op, vhod = zadanie(tmp_path, za_oknom())
    assert TE.ostekleni_i_balkony(ctx, col, None, pr={'balkon': {'enabled': False}, 'osteklenie': {'enabled': False}}) is None
    assert TE.ostekleni_i_balkony(ctx, {'plan': str(op / 'net.json')}, None) is None
    assert (op / 'plan-clean.json').read_text(encoding='utf-8') == vhod
