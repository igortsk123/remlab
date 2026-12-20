"""Z44 К2 (доработка рамкой, план v3 § 4в): мебель и 3D ВНЕ ЗОНЫ — перенос из прежней версии как есть (`opus_mebel_tur.build(old=…, vne=…)`) и сторож
байтов (`dorabotka_storozh.proverit`). Настоящий лист с гостиной, двумя спальнями, кухней и прихожей (`tests/fixtures/opus-pustye-komnaty-*.json`), каталог подставлен —
без сети, базы и модели; платного нет.
    ~/venvs/scout/bin/python -m pytest tests/floorplan/test_dorabotka_mebel.py -q"""
import copy
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'scout'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))

import dorabotka_storozh as DS  # noqa: E402
import opus_mebel_tur as T  # noqa: E402
import trial_bundle as TB  # noqa: E402

FX = ROOT / 'tests' / 'fixtures'
JOB = 'PustyeKomnaty0000000000'
RES = json.loads((FX / 'opus-pustye-komnaty-result.json').read_text(encoding='utf-8'))
PLAN = json.loads((FX / 'opus-pustye-komnaty-plan.json').read_text(encoding='utf-8'))


def tov(sid, w, d, h=50.0, msid='m'):
    return {'sid': sid, 'msid': sid if msid == 'm' else msid, 'w': float(w), 'd': float(d), 'h': h, 'name': sid, 'img': None, 'origin': 'products',
            'role': 'x', 'foto': None}


# каталог «до» и «после»: наличие и размеры сменились — прежних кроватей и шкафа нет, стоят другие
CAT_A = {'кровать': [tov('bed1', 200, 160), tov('bed2', 195, 155)], 'шкаф': [tov('wardrobe', 120, 55)]}
CAT_B = {'кровать': [tov('bed3', 190, 150), tov('bed4', 185, 145)], 'шкаф': [tov('wardrobe2', 110, 60)]}
VNE = ['living', 'bedroom-1', 'kitchen-1']          # вне зоны; в зоне — bedroom-2 (и комнаты без мебели)


@pytest.fixture(autouse=True)
def _pravila(monkeypatch):
    orig = T.rules
    monkeypatch.setattr(T, 'rules', lambda: {**orig(), 'bez_povtorov': {'enabled': 1, 'dobavka_max': 0.25}})


def sobrat(cat, **kw):
    return T.build(JOB, copy.deepcopy(RES), copy.deepcopy(PLAN), catalog=cat, **kw)


def komnata(data, rid):
    return DS.chasti_komnaty(data, rid)


def test_perenos_vne_zony_bajty_ravny_a_zona_peresobrana():
    staraya, _ = sobrat(CAT_A)
    novaya, st = sobrat(CAT_B, old=staraya, vne=VNE)
    assert DS.proverit(staraya, novaya, VNE) == []
    for rid in VNE:                                            # все четыре части — байт в байт
        assert DS.kanon(komnata(staraya, rid)) == DS.kanon(komnata(novaya, rid)), rid
    assert st['pereneseno'] == {'komnat': 3, 'predmetov': sum(len(komnata(staraya, r)['plan2d']) for r in VNE), 'komnaty': sorted(VNE)}
    # комната в зоне подобрана заново по ТЕКУЩЕМУ каталогу
    krovat = {i['sku']['msid'] for v in novaya['variants'] if v['room_id'] == 'bedroom-2' for i in v['items'] if i['role'] == 'кровать'}
    assert krovat and krovat <= {'bed3', 'bed4'}
    assert {i['sku']['msid'] for v in staraya['variants'] if v['room_id'] == 'bedroom-2' for i in v['items'] if i['role'] == 'кровать'} <= {'bed1', 'bed2'}
    # итоги версии — по итоговым комнатам, публичность цела
    assert [v['room_id'] for v in novaya['variants']] == [e['id'] for e in novaya['apartment_rooms'] if e['id'] in {v['room_id'] for v in novaya['variants']}]
    assert novaya['rooms_enabled'] == ['bedroom-1', 'bedroom-2', 'hall-1', 'kitchen-1', 'living', 'other-1']      # комнаты с предметами ответа обставлены и без модели (бруски, TG 8026)
    assert sorted(novaya['rooms_geo']) == sorted(novaya['rooms_enabled'] + ['bathroom-1', 'bathroom-2'])      # пустые комнаты — с коробкой, но не «готовые»
    assert novaya['trial']['furniture_outcome']['state'] == 'ready'
    TB.assert_public(novaya, [], goods=True)


def test_smena_kataloga_bez_perenosa_menyaet_komnaty_i_storozh_eto_lovit():
    """Контроль к тесту выше: без переноса та же смена каталога МЕНЯЕТ комнаты вне зоны — значит, тест способен найти нарушение."""
    staraya, _ = sobrat(CAT_A)
    novaya, _ = sobrat(CAT_B)
    bad = DS.proverit(staraya, novaya, VNE)
    assert {b['komnata'] for b in bad} >= {'bedroom-1'}
    assert any(b['chast'] == 'variant' and b['put'] and b['hesh_staryj'] != b['hesh_novyj'] for b in bad)


def test_smena_ceny_i_nalichiya_ne_menyaet_vne_zony():
    staraya, _ = sobrat(CAT_A)
    dorogo = {k: [{**p, 'price': 99999} for p in v] for k, v in CAT_A.items()}               # цена сменилась
    novaya, _ = sobrat(dorogo, old=staraya, vne=VNE)
    assert DS.proverit(staraya, novaya, VNE) == []
    novaya2, _ = sobrat({'кровать': [], 'шкаф': []}, old=staraya, vne=VNE)                   # товаров в каталоге не осталось вовсе
    assert DS.proverit(staraya, novaya2, VNE) == []
    assert not [v for v in novaya2['variants'] if v['room_id'] == 'bedroom-2' and any(i['role'] == 'кровать' and i.get('strategy') != 'opus_box' for i in v['items'])]   # в зоне — без товара-кровати (место — брусок с пометкой)


def test_storozh_lovit_podmenu_odnogo_bajta():
    staraya, _ = sobrat(CAT_A)
    novaya, _ = sobrat(CAT_A, old=staraya, vne=VNE)
    assert DS.proverit(staraya, novaya, VNE) == []
    plohaya = copy.deepcopy(novaya)
    v = next(v for v in plohaya['variants'] if v['room_id'] == 'bedroom-1')
    v['items'][0]['x'] += 0.1                                  # один предмет сдвинут на миллиметр
    bad = DS.proverit(staraya, plohaya, VNE)
    assert len(bad) == 1 and bad[0]['komnata'] == 'bedroom-1' and bad[0]['chast'] == 'variant'
    assert bad[0]['put'].startswith('$[0].items[0].x'), bad[0]
    for ch, kuda in (('rooms_geo', lambda d: d['rooms_geo']['living'].update(w=d['rooms_geo']['living']['w'] + 1)),
                     ('zapis', lambda d: next(e for e in d['apartment_rooms'] if e['id'] == 'kitchen-1').update(contentState='soon')),
                     ('plan2d', lambda d: d['trial']['panels'][0]['furniture'][0].update(c=[1, 1]))):
        d = copy.deepcopy(novaya)
        kuda(d)
        got = DS.proverit(staraya, d, VNE)
        assert ch in {b['chast'] for b in got}, (ch, got)
    d = copy.deepcopy(novaya)                                  # порядок комнат (ordinal) вне зоны — не нарушение: зависит от соседей
    next(e for e in d['apartment_rooms'] if e['id'] == 'living')['ordinal'] = 9
    assert DS.proverit(staraya, d, VNE) == []
    assert DS.proverit(staraya, {**novaya, 'apartment_rooms': [e for e in novaya['apartment_rooms'] if e['id'] != 'living']}, VNE)[0]['komnata'] in ('living', '*')


def test_bez_flaga_rezultat_prezhnij():
    """Регресс: без `vne` (с `old` и без) собранная версия и счётчики — те же байты, что у сборки без новых параметров."""
    bazovaya, st0 = sobrat(CAT_A)
    for kw in ({}, {'old': bazovaya}, {'vne': VNE}, {'old': bazovaya, 'vne': []}, {'old': bazovaya, 'vne': None}):
        d, st = sobrat(CAT_A, **kw)
        assert DS.kanon(d) == DS.kanon(bazovaya) and DS.kanon(st) == DS.kanon(st0), kw
    assert 'vne_zony' not in st0 and 'pereneseno' not in st0


def test_pamyat_komnat_tovary_vne_zony_zanyaty():
    """Товары комнат вне зоны лежат в «памяти комнат»: пересобираемая спальня не берёт ту же кровать, пока есть другая."""
    staraya, _ = sobrat(CAT_A)
    assert T.zanyato_iz_staroj(staraya, ['bedroom-1'], CAT_A) == {'bed1', 'wardrobe'}
    novaya, st = sobrat(CAT_A, old=staraya, vne=['bedroom-1'])
    beds = {v['room_id']: [i['sku']['msid'] for i in v['items'] if i['role'] == 'кровать'] for v in novaya['variants']}
    assert beds['bedroom-1'] == ['bed1'] and beds['bedroom-2'] == ['bed2']
    assert not [p for p in st['povtory'] if p['type'] == 'кровать']
    # плоский товар без модели — по публичному ключу pid
    rug = tov('rug1', 200, 300, msid=None)
    old = {'variants': [{'room_id': 'r', 'items': [{'sku': {'pid': TB.pid_of('rug1'), 'msid': None}}, {'sku': {'msid': 'm7'}}]}, {'room_id': 'z', 'items': [{'sku': {'msid': 'm9'}}]}]}
    assert T.zanyato_iz_staroj(old, ['r'], {'ковёр': [rug, tov('rug2', 100, 100, msid=None)]}) == {'rug1', 'm7'}


def test_perenesti_sam_po_sebe_idempotentno_i_s_pereimenovaniem():
    staraya, _ = sobrat(CAT_A)
    novaya, _ = sobrat(CAT_B)                                  # обычная полная пересборка по другому каталогу
    otchet = DS.perenesti(staraya, novaya, VNE)
    assert otchet['komnat'] == 3 and DS.proverit(staraya, novaya, VNE) == []
    kopiya = copy.deepcopy(novaya)
    DS.perenesti(staraya, novaya, VNE)                         # повтор ничего не меняет
    assert DS.kanon(kopiya) == DS.kanon(novaya)
    TB.assert_public(novaya, [], goods=True)
    # комната сменила номер: id новой ← прежняя; меняются только id
    n2, _ = sobrat(CAT_B)
    DS.perenesti(staraya, n2, {'bedroom-2': 'bedroom-1'})
    v = next(v for v in n2['variants'] if v['room_id'] == 'bedroom-2')
    assert v['id'] == 'opus-bedroom-2' and DS.proverit(staraya, n2, {'bedroom-2': 'bedroom-1'}) == []
    assert [i['sku']['msid'] for i in v['items'] if i['role'] == 'кровать'] == ['bed1']
    assert DS.proverit(staraya, n2, ['bedroom-2'])             # без карты — это другая комната, нарушение


def test_nelzya_perenesti_chestnyj_otkaz_novaya_ne_tronuta():
    staraya, _ = sobrat(CAT_A)
    novaya, _ = sobrat(CAT_B)
    do = DS.kanon(novaya)
    with pytest.raises(DS.OtkazPerenosa, match='нет в прежней'):
        DS.perenesti(staraya, novaya, ['bedroom-7'])
    with pytest.raises(DS.OtkazPerenosa, match='нет в новой'):
        DS.perenesti(staraya, novaya, {'bedroom-7': 'bedroom-1'})
    plohaya = copy.deepcopy(staraya)
    plohaya['trial']['panels'][0]['furniture'].pop()           # значков меньше, чем предметов — какой чей, не гадаем
    with pytest.raises(DS.OtkazPerenosa, match='значки плана'):
        DS.perenesti(plohaya, novaya, VNE)
    assert DS.kanon(novaya) == do
    assert DS.proverit(plohaya, novaya, VNE)[0]['chast'] == 'plan2d'


def test_komandnaya_stroka_vne_ne_menyaet_vne_zony(tmp_path, monkeypatch, capsys):
    staraya, _ = sobrat(CAT_A)
    star = tmp_path / 'old.json'
    star.write_text(json.dumps(staraya, ensure_ascii=False), encoding='utf-8')
    res, pl = tmp_path / 'result.json', tmp_path / 'plan.json'
    res.write_text(json.dumps(RES), encoding='utf-8')
    pl.write_text(json.dumps(PLAN), encoding='utf-8')
    monkeypatch.setattr(T, 'load_catalog', lambda cfg, **kw: CAT_B)
    out = tmp_path / 'demo-data.json'
    base = [JOB, str(res), str(pl), '--out', str(out), '--no-cams']
    assert T.main(base + ['--old', str(star), '--vne', ','.join(VNE)]) == 0
    got = json.loads(out.read_text(encoding='utf-8'))
    assert DS.proverit(staraya, got, VNE) == []
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])['pereneseno']['komnat'] == 3
    # --vne без прежней версии — отказ, а не молчаливая пересборка всего
    assert T.main(base + ['--vne', ','.join(VNE)]) == 2
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])['refusal'] == 'vne_bez_staroj'
    assert T.main(base + ['--old', str(tmp_path / 'net.json'), '--vne', 'living']) == 2
    # без --vne — как раньше (все комнаты по текущему каталогу)
    out2 = tmp_path / 'demo2.json'
    assert T.main([JOB, str(res), str(pl), '--out', str(out2), '--no-cams', '--old', str(star)]) == 0
    assert DS.proverit(staraya, json.loads(out2.read_text(encoding='utf-8')), VNE)
