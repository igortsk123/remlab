"""Z480 · замер воронки по замороженной выборке (`tools/scout/voronka_zamer.py`): правила этапов 1–6, счёт, сравнение с прошлым прогоном, только чтение.
Базы и боевых файлов нет: `vzyat` и `est` подменены, всё пишется в tmp_path."""
from __future__ import annotations

import datetime
import json
import os
import re

import pytest

from tools.scout import voronka_zamer as V

KESH = '/k'
SHA_A, SHA_B = 'aa' * 32, 'bb' * 32


def baza(**kw) -> dict:
    d = {p: '' for p in V.POLYA}
    d.update(id='1:1', mesh_required='true', image_url='http://x/y.jpg', source_sha=SHA_A, est_ocenka='true', verdict='ok',
           w_cm='80', d_cm='40', h_cm='80', dims_source='card')
    d.update(kw)
    return d


def strok(d: dict, faily=(), kesh=KESH, magazin='m.ru', tip='диван') -> list:
    return V.razobrat_tovar({'id': d['id'], 'magazin': magazin, 'tip': tip}, d, kesh, est=lambda p: p in set(faily))


def kol(o: list, imya: str):
    return o[V.SHAPKA.index(imya)]


def test_vse_shest_etapov_prohodit():
    d = baza(generation_key='g1', mesh_uri='file:///m/1/model.glb')
    o = strok(d, faily=[KESH + '/' + SHA_A + '.png', '/m/1/model.glb'])
    assert [kol(o, k) for k in V.ETAPY] == [1, 1, 1, 1, 1, 1]
    assert kol(o, 'pervyj_obryv') == 'прошёл 1–6'


@pytest.mark.parametrize('izm, faily, etap, prichina', [
    ({'image_url': ''}, [], 'E1', 'нет URL фото'),
    ({'source_sha': ''}, [], 'E2', 'нет хеша фото'),
    ({}, [], 'E3', 'нет вырезки в кэше'),
    ({'est_ocenka': 'false'}, [KESH + '/' + SHA_A + '.png'], 'E3', 'нет оценки вырезки'),
    ({'verdict': 'collage'}, [KESH + '/' + SHA_A + '.png'], 'E3', 'оценка: collage'),
    ({'w_cm': ''}, [KESH + '/' + SHA_A + '.png'], 'E4', 'часть мер'),
    ({'w_cm': '', 'd_cm': '', 'h_cm': ''}, [KESH + '/' + SHA_A + '.png'], 'E4', 'размеров нет'),
    ({'dims_source': 'card unresolved:2'}, [KESH + '/' + SHA_A + '.png'], 'E4', 'единица не определена'),
    ({}, [KESH + '/' + SHA_A + '.png'], 'E5', 'не запускался'),
    ({'job': 'queued'}, [KESH + '/' + SHA_A + '.png'], 'E5', 'не запускался (спрос есть)'),
    ({'demand_status': 'wanted'}, [KESH + '/' + SHA_A + '.png'], 'E5', 'не запускался (спрос есть)'),
    ({'generation_key': 'g1'}, [KESH + '/' + SHA_A + '.png'], 'E6', 'нет файла модели'),
])
def test_pervyj_obryv_po_pravilam(izm, faily, etap, prichina):
    ob = kol(strok(baza(**izm), faily=faily), 'pervyj_obryv')
    assert ob.startswith(etap + ':') and prichina in ob, ob


def test_vyrezka_v_papke_modeli_zachityvaetsya_dazhe_bez_hesha():
    d = baza(source_sha='', mesh_uri='file:///m/2/model.glb')
    o = strok(d, faily=['/m/2/cutout.png'])
    assert kol(o, 'E2_foto_opoznano') == 0 and kol(o, 'E3_vyrezka') == 1
    assert kol(o, 'E3_prichina').startswith('вырезка в папке модели')


def test_papka_modeli_po_puti_pokoleniya_bez_mesh_uri():
    d = baza(path='/g/3/model.glb')
    assert kol(strok(d, faily=['/g/3/input.png']), 'E3_vyrezka') == 1


def test_edinica_ugadana_ne_otkaz_no_schitaetsya_otdelno():
    o = strok(baza(dims_source='plaus:3'), faily=[KESH + '/' + SHA_A + '.png'])
    assert kol(o, 'E4_razmery') == 1 and kol(o, 'ed_ugadana') == 1
    o2 = strok(baza(dims_source='prior:2 unresolved:2'), faily=[KESH + '/' + SHA_A + '.png'])
    assert kol(o2, 'E4_razmery') == 0 and kol(o2, 'ed_ugadana') == 1


def test_diametr_i_vysota_tozhe_polnye_razmery():
    o = strok(baza(w_cm='', d_cm='', dia_cm='30', h_cm='50'), faily=[KESH + '/' + SHA_A + '.png'])
    assert kol(o, 'E4_razmery') == 1
    o2 = strok(baza(w_cm='', d_cm='', dia_cm='30', h_cm=''), faily=[KESH + '/' + SHA_A + '.png'])      # диаметр без высоты — не полные меры
    assert kol(o2, 'E4_razmery') == 0 and kol(o2, 'E4_prichina') == 'часть мер'


def test_gotovo_po_pasportu_bez_fajla():
    o = strok(baza(mesh_status='ready', mesh_uri='file:///m/4/model.glb'))
    assert kol(o, 'gotovo_po_pasportu_bez_fajla') == 1 and kol(o, 'E5_ocheredi_ili_obrabotan') == 1 and kol(o, 'E6_fajl_modeli') == 0
    o2 = strok(baza(mesh_status='ready', mesh_uri='file:///m/4/model.glb'), faily=['/m/4/model.glb'])
    assert kol(o2, 'gotovo_po_pasportu_bez_fajla') == 0 and kol(o2, 'E6_fajl_modeli') == 1


def test_e5_tolko_sled_generacii():
    """Z4421: E5 — поколение или статус модели; задание mesh_jobs и wanted без поколения — не запуск"""
    e5 = lambda **izm: kol(strok(baza(**izm)), 'E5_ocheredi_ili_obrabotan')  # noqa: E731
    assert e5(job='queued') == 0 and e5(job='done') == 0 and e5(job='running') == 0       # задание без поколения
    assert e5(demand_status='wanted') == 0 and e5(job='queued', demand_status='wanted') == 0   # спрос без поколения
    assert e5(demand_status='not_required') == 0 and e5() == 0
    assert e5(generation_key='g1') == 1                                                   # поколение
    for st in V.STATUSY_MESHA:                                                            # статус модели: ready, stale, rejected, quarantine
        assert e5(mesh_status=st) == 1, st
    assert e5(mesh_status='pending') == 0
    assert e5(job='superseded', mesh_status='ready') == 1                                 # готовая модель — обработан


def test_pometka_sprosa_otdelnoj_kolonkoj():
    pm = lambda **izm: kol(strok(baza(**izm)), 'E5_pometka_sprosa')  # noqa: E731
    assert pm() == '—' and pm(job='superseded') == '—' and pm(demand_status='not_required') == '—'
    assert pm(job='queued') == 'старая очередь' and pm(demand_status='wanted') == 'спрос'
    assert pm(job='queued', demand_status='wanted') == 'старая очередь+спрос'
    assert pm(generation_key='g1', demand_status='wanted') == 'спрос'                     # пометка не зависит от E5
    assert V.SHAPKA[-1] == 'E5_pometka_sprosa'                                            # в конце: прежние колонки на своих местах


def test_schet_ne_zapuskalis_so_sprosom_i_pravilo_v_zamere():
    png = KESH + '/' + SHA_A + '.png'
    rows = [strok(baza(id='1:1', job='queued'), faily=[png]), strok(baza(id='1:2', demand_status='wanted'), faily=[png]),
            strok(baza(id='1:3'), faily=[png]), strok(baza(id='1:4', generation_key='g', demand_status='wanted'), faily=[png])]
    v = V.voronka(rows)
    assert v['otdelno'][4] == 1 and v['e5_ne_zapuskalsya_so_sprosom'] == 2 and v['pervyj_obryv']['E5: не запускался'] == 1
    assert V.PRAVILO_E5 == 'sled-generacii'


def test_plohie_verdikty_tochno_kak_u_vorot_pula():
    from tools.scout import pool_gate as PG
    assert V.PLOHIE == frozenset(PG.PHOTO_BAD_VERDICTS)


# ---------- счёт воронки ----------

def malenkaya_vyborka():
    """4 товара: прошёл всё; оборвался на 2; оборвался на 3; оборвался на 4 (единица угадана у первого и четвёртого)."""
    png = KESH + '/' + SHA_A + '.png'
    return [
        ({'id': '1:1', 'magazin': 'a.ru', 'tip': 'диван'}, baza(id='1:1', generation_key='x', mesh_uri='file:///m/1/model.glb', dims_source='plaus:3'), [png, '/m/1/model.glb']),
        ({'id': '1:2', 'magazin': 'a.ru', 'tip': 'стул'}, baza(id='1:2', source_sha=''), []),
        ({'id': '1:3', 'magazin': 'b.ru', 'tip': 'диван'}, baza(id='1:3', source_sha=SHA_B), []),
        ({'id': '1:4', 'magazin': 'b.ru', 'tip': 'лампа'}, baza(id='1:4', w_cm='', dims_source='prior:2'), [png]),
    ]


def test_voronka_schet():
    rows = []
    for v, d, f in malenkaya_vyborka():
        rows.append(V.razobrat_tovar(v, d, KESH, est=lambda p, f=f: p in f))
    r = V.voronka(rows)
    assert r['n'] == 4 and r['proshli_1_6'] == 1
    assert r['otdelno'] == [4, 3, 2, 3, 1, 1]
    assert r['nakopitelno'] == [4, 3, 2, 1, 1, 1]
    assert r['pervyj_obryv']['прошёл 1–6'] == 1 and sum(r['pervyj_obryv'].values()) == 4
    assert r['ed_ugadana'] == 2 and r['ed_ugadana_sredi_E4'] == 1
    assert r['po_magazinam']['a.ru']['n'] == 2 and r['po_magazinam']['a.ru']['proshli_1_6'] == 1
    assert r['po_tipam']['диван']['n'] == 2
    assert r['ozhidayut_zapuska'] == 0


def test_sravnenie_bylo_stalo():
    a = {'n': 10, 'otdelno': [10, 8, 4, 7, 3, 2], 'nakopitelno': [10, 8, 4, 3, 3, 2], 'proshli_1_6': 2, 'pervyj_obryv': {'E2: x': 2, 'прошёл 1–6': 2},
         'ed_ugadana_sredi_E4': 1, 'ozhidayut_zapuska': 1}
    b = {'n': 10, 'otdelno': [10, 9, 6, 7, 3, 3], 'nakopitelno': [10, 9, 6, 4, 4, 3], 'proshli_1_6': 3, 'pervyj_obryv': {'E3: y': 1, 'прошёл 1–6': 3},
         'ed_ugadana_sredi_E4': 2, 'ozhidayut_zapuska': 0}
    s = V.sravnit(a, b)
    assert s['proshli_1_6'] == (2, 3) and s['otdelno'][2] == (4, 6) and s['nakopitelno'][5] == (2, 3)
    assert s['pervyj_obryv']['E2: x'] == (2, 0) and s['pervyj_obryv']['E3: y'] == (0, 1)
    assert V.sravnit(None, b) is None
    assert V._bs((2, 3)) == '2→3 (+1)' and V._bs((5, 5)) == '5→5'


# ---------- прогон целиком ----------

def zapisat_vyborku(put, vyb):
    put.write_text('id\tmagazin\ttip\n' + ''.join(f"{v['id']}\t{v['magazin']}\t{v['tip']}\n" for v, _, _ in vyb), encoding='utf-8')


def prognat(tmp_path, vyb, vremya, **dop):
    faily = set()
    for _, _, f in vyb:
        faily |= set(f)
    baza_ = {v['id']: d for v, d, _ in vyb}
    argv = ['--vyborka', str(tmp_path / 'v.tsv'), '--out', str(tmp_path / 'out'), '--kesh', KESH]
    for k, x in dop.items():
        argv += [f'--{k}', str(x)]
    return V.main(argv, vzyat=lambda ids: {i: baza_[i] for i in ids if i in baza_}, seychas=vremya, est=lambda p: p in faily)


def test_progon_pishet_fajly_i_sravnivaet_s_proshlym(tmp_path, capsys):
    vyb = malenkaya_vyborka()
    zapisat_vyborku(tmp_path / 'v.tsv', vyb)
    t1 = datetime.datetime(2026, 12, 30, 3, 0, 0, tzinfo=datetime.timezone.utc)
    assert prognat(tmp_path, vyb, t1, ozhidaemo=4) == 0
    out = tmp_path / 'out'
    assert sorted(os.listdir(out)) == ['itog.txt', 'zamer-20261230-030000.json', 'zamer.json', 'zamer.tsv']
    pervyj = capsys.readouterr().out.strip().split('\n')
    assert len(pervyj) == 5 and 'прошлого прогона нет' in pervyj[0] and pervyj[0].startswith('1. Прошли ВСЕ этапы 1–6: 1 из 4')
    assert len((out / 'zamer.tsv').read_text(encoding='utf-8').strip().split('\n')) == 5
    assert json.loads((out / 'zamer.json').read_text(encoding='utf-8'))['versiya'] == V.VERSIYA
    # второй прогон: у товара 1:3 появилась вырезка в кэше и очередь, остальное то же → было→стало
    png_b = KESH + '/' + SHA_B + '.png'
    vyb[2] = (vyb[2][0], baza(id='1:3', source_sha=SHA_B, generation_key='q', mesh_uri='file:///m/3/model.glb'), [png_b, '/m/3/model.glb'])
    t2 = t1 + datetime.timedelta(days=1)
    assert prognat(tmp_path, vyb, t2) == 0
    vtoroj = capsys.readouterr().out.strip().split('\n')
    assert vtoroj[0].startswith('1. Прошли ВСЕ этапы 1–6: 2 из 4') and '1→2 (+1)' in vtoroj[0]
    assert 'ВЫБОРКА ДРУГАЯ' not in vtoroj[0]
    assert sorted(os.listdir(out)) == ['itog.txt', 'zamer-20261230-030000.json', 'zamer-20261231-030000.json', 'zamer.json', 'zamer.tsv']
    assert 'Было → стало по этапам' in (out / 'itog.txt').read_text(encoding='utf-8')


def test_drugaya_vyborka_pomechena(tmp_path, capsys):
    vyb = malenkaya_vyborka()
    zapisat_vyborku(tmp_path / 'v.tsv', vyb)
    t1 = datetime.datetime(2026, 12, 30, tzinfo=datetime.timezone.utc)
    assert prognat(tmp_path, vyb, t1) == 0
    capsys.readouterr()
    zapisat_vyborku(tmp_path / 'v.tsv', vyb[:3])
    assert prognat(tmp_path, vyb[:3], t1 + datetime.timedelta(days=1)) == 0
    assert 'ВЫБОРКА ДРУГАЯ' in capsys.readouterr().out.split('\n')[0]


def test_oshibki_ne_pishut_nichego(tmp_path, capsys):
    vyb = malenkaya_vyborka()
    zapisat_vyborku(tmp_path / 'v.tsv', vyb)
    t = datetime.datetime(2026, 12, 30, tzinfo=datetime.timezone.utc)
    assert prognat(tmp_path, vyb, t, ozhidaemo=1000) == 2          # размер выборки не тот
    assert prognat(tmp_path, vyb[:2], t) == 2                      # база вернула не всех
    assert not (tmp_path / 'out').exists()
    assert 'ожидалось 1000' in capsys.readouterr().err


def test_vyborka_s_povtorom_i_strannym_id_otkazyvayut(tmp_path):
    (tmp_path / 'p.tsv').write_text('id\tm\tt\n1:1\ta\tb\n1:1\ta\tb\n', encoding='utf-8')
    with pytest.raises(ValueError):
        V.chitat_vyborku(str(tmp_path / 'p.tsv'))
    (tmp_path / 'q.tsv').write_text("id\tm\tt\n1:1';drop table products;--\ta\tb\n", encoding='utf-8')
    with pytest.raises(ValueError):
        V.chitat_vyborku(str(tmp_path / 'q.tsv'))


def test_tolko_chtenie_baza_readonly_i_zapros_bez_zapisi():
    kom = ' '.join(V.komanda_psql())
    assert 'default_transaction_read_only=on' in kom
    sql = V.zapros_sql(['1:1', '2:2']).lower()
    assert sql.lstrip().startswith('select')
    assert not re.search(r'\b(insert|update|delete|drop|alter|create|truncate|grant|copy)\b', sql)
    assert "in ('1:1','2:2')" in sql


def test_razbor_vyvoda_psql_propuskaet_chuzhie_stroki():
    ok = V.SEP.join(['1:1'] + [''] * (len(V.POLYA) - 1))
    db = V.razobrat_vyvod(ok + '\nWARNING: что-то\n' + V.SEP.join(['x', 'y']) + '\n')
    assert list(db) == ['1:1']


def test_pravilo_e5_drugoe_pomechaetsya_v_sravnenii(tmp_path, capsys):
    """Z4421: прошлый замер без pravilo_e5 (очередь и спрос считались запуском) — сравнение с пометкой; замер с тем же правилом — без неё"""
    vyb = malenkaya_vyborka()
    zapisat_vyborku(tmp_path / 'v.tsv', vyb)
    t1 = datetime.datetime(2026, 12, 30, tzinfo=datetime.timezone.utc)
    assert prognat(tmp_path, vyb, t1) == 0
    assert 'ПРАВИЛО ЭТАПА 5 ДРУГОЕ' not in capsys.readouterr().out                                  # прошлого нет
    zam = json.loads((tmp_path / 'out' / 'zamer.json').read_text(encoding='utf-8'))
    assert zam['pravilo_e5'] == V.PRAVILO_E5
    assert prognat(tmp_path, vyb, t1 + datetime.timedelta(days=1)) == 0
    assert 'ПРАВИЛО ЭТАПА 5 ДРУГОЕ' not in capsys.readouterr().out                                  # то же правило
    del zam['pravilo_e5']
    (tmp_path / 'out' / 'zamer.json').write_text(json.dumps(zam, ensure_ascii=False), encoding='utf-8')
    assert prognat(tmp_path, vyb, t1 + datetime.timedelta(days=2)) == 0
    assert 'ПРАВИЛО ЭТАПА 5 ДРУГОЕ' in capsys.readouterr().out.strip().split('\n')[0]
