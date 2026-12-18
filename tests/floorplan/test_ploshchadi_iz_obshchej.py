"""Примерные площади из общей площади человека (T-20261218-primernye-iz-obshchej, владелец TG 7660/7662, директор 18.12): правило `utochnit_iz_obshchej`
(etazhi/ploshchadi_primernye.py), признак «общая от человека» `try_etazhi.obshchaya_cheloveka`, обёртка `try_etazhi.ploshchadi_iz_obshchej`. Модель и сеть не нужны."""
import copy
import inspect
import json
import sys
from pathlib import Path

import pytest

KORNI = Path(__file__).resolve().parents[2]
for p in (KORNI / 'tools' / 'floorplan', KORNI / 'tools' / 'floorplan' / 'etazhi'):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import ploshchadi_primernye as P  # noqa: E402
import try_etazhi as te  # noqa: E402

VKL = {'iz_obshchej': True}


def _kv(x0, y0, w, h):
    """Прямоугольник в см."""
    return [[x0, y0], [x0 + w, y0], [x0 + w, y0 + h], [x0, y0 + h]]


def komn(i, w, h, area, approx=False, flags=None, label=True):
    """Комната итога: контур w×h см; area — areaM2; approx — метка «~»."""
    fl = (['area_from_label'] if label else []) + list(flags or []) + (['area_approx'] if approx else [])
    r = {'id': 'p0-r%d' % i, 'name': 'К%d' % i, 'contour': _kv(i * 1000, 0, w, h), 'areaM2': area, 'areaContourM2': round(w * h / 1e4, 2), 'flags': fl}
    if approx:
        r['area_approx'] = True
        r['area_by'] = 'нейросеть'
    return r


def itog(rooms, flags=None):
    return {'panels': [{'id': 'p0', 'rooms': rooms}], 'flags': list(flags or []), 'scale': {'status': 'area'}}


def etalon():
    """3 точные (50 м² с листа) + 2 примерные (контуры 12 и 8 м²): общая 70 → остаток 20 → 12 и 8."""
    return itog([komn(0, 500, 400, 20.0), komn(1, 500, 300, 15.0), komn(2, 500, 300, 15.0),
                 komn(3, 400, 300, 9.0, approx=True), komn(4, 400, 200, 7.0, approx=True)])


def areas(res):
    return {r['id']: r['areaM2'] for r in res['panels'][0]['rooms']}


def test_etalon_summa_ravna_obshchej_i_doli_po_konturu():
    res = etalon()
    rez = P.utochnit_iz_obshchej(res, 70.0, pravila=VKL)
    assert rez['primeneno'] and rez['prichina'] is None
    a = areas(res)
    assert a['p0-r3'] == pytest.approx(12.0) and a['p0-r4'] == pytest.approx(8.0)
    assert sum(a.values()) == pytest.approx(70.0)
    assert [r['area_by'] for r in res['panels'][0]['rooms'][3:]] == ['из общей', 'из общей']
    assert all(r.get('area_approx') is True and 'area_approx' in r['flags'] for r in res['panels'][0]['rooms'][3:])   # «≈» остаётся
    assert areas(res)['p0-r0'] == 20.0                                                                                  # точные и контуры не тронуты
    assert res['panels'][0]['rooms'][3]['contour'] == _kv(3000, 0, 400, 300)
    assert [x['id'] for x in rez['bylo_stalo']] == ['p0-r3', 'p0-r4'] and rez['bylo_stalo'][0]['bylo'] == 9.0


def test_nevyazka_okrugleniya_ukhodit_samoj_bolshoj_primernoj():
    res = itog([komn(0, 500, 400, 20.0), komn(1, 300, 300, 5.0, approx=True), komn(2, 300, 300, 5.0, approx=True), komn(3, 300, 300, 5.0, approx=True)])
    P.utochnit_iz_obshchej(res, 50.0, pravila=VKL)                       # остаток 30 / 3 = 10 ровно; проверим 20.01 — невязка
    res = itog([komn(0, 500, 400, 20.0), komn(1, 300, 300, 5.0, approx=True), komn(2, 300, 300, 5.0, approx=True), komn(3, 300, 300, 5.0, approx=True)])
    P.utochnit_iz_obshchej(res, 50.01, pravila=VKL)
    assert sum(areas(res).values()) == pytest.approx(50.01, abs=1e-9)


def test_vyklyuchatel_vyklyuchen_bayt_v_bayt():
    res = etalon()
    res['panels'][0]['rooms'][3]['area_approx'] = True
    do = copy.deepcopy(res)
    rez = P.utochnit_iz_obshchej(res, 70.0, ['p0-r3'], pravila={'iz_obshchej': False})   # выключатель выключен явно (в json он включён с 18.12)
    assert rez['prichina'] == 'vyklyuchen' and res == do


def test_vklyuchatel_vklyuchen_po_umolchaniyu_bez_podmeny():
    res = etalon()
    rez = P.utochnit_iz_obshchej(res, 70.0)                             # без pravila и без подмены — как в json
    assert rez['primeneno'] and areas(res)['p0-r3'] == pytest.approx(12.0) and areas(res)['p0-r4'] == pytest.approx(8.0)


def test_a_tochnaya_tolko_s_metkoj_lista_komnata_bez_metki_otkaz_celikom():
    res = etalon()
    res['panels'][0]['rooms'][1]['flags'] = []                          # площадь по контуру, метки листа нет и «~» нет — метка «~» не отработала
    do = copy.deepcopy(res)
    rez = P.utochnit_iz_obshchej(res, 70.0, pravila=VKL)
    assert rez['prichina'] == 'ne_razmecheno' and rez['proverit'] and res == do


def test_a_sboj_metki_ili_vyklyuchennaya_metka_pravilo_ne_zapuskaetsya():
    res = etalon()
    res['flags'].append('area_metka_ne_postavlena')
    do = copy.deepcopy(res)
    assert P.utochnit_iz_obshchej(res, 70.0, pravila=VKL)['prichina'] == 'net_metki' and res == do
    res = etalon()
    assert P.utochnit_iz_obshchej(res, 70.0, pravila={**VKL, 'metka_v_itoge': False})['prichina'] == 'net_metki'


def test_a_approx_bez_metki_lista_ne_stanovitsya_tochnoj():
    res = etalon()
    for r in res['panels'][0]['rooms'][3:]:
        r['flags'] = [f for f in r['flags'] if f != 'area_from_label']  # примерные тоже без метки листа (нейросеть дала area=null)
    P.utochnit_iz_obshchej(res, 70.0, pravila=VKL)
    assert areas(res)['p0-r3'] == pytest.approx(12.0)                   # они примерные (area_approx), а не «неразмеченные»


@pytest.mark.parametrize('total', [None, 0, -5, 'x'])
def test_net_obshchej_nichego_ne_menyaem(total):
    res = etalon()
    do = copy.deepcopy(res)
    assert P.utochnit_iz_obshchej(res, total, pravila=VKL)['prichina'] == 'net_obshchej' and res == do


def test_net_tochnyh_vse_primernye_i_vse_tochnye():
    res = itog([komn(0, 400, 300, 9.0, approx=True), komn(1, 400, 200, 7.0, approx=True)])
    do = copy.deepcopy(res)
    assert P.utochnit_iz_obshchej(res, 20.0, pravila=VKL)['prichina'] == 'net_tochnyh' and res == do
    res = itog([komn(0, 500, 400, 20.0), komn(1, 500, 300, 15.0)])
    rez = P.utochnit_iz_obshchej(res, 40.0, pravila=VKL)
    assert rez['prichina'] == 'net_primernyh' and not rez['primeneno'] and not rez['proverit']


def test_odna_primernaya_poluchaet_ves_ostatok():
    res = itog([komn(0, 500, 400, 20.0), komn(1, 500, 300, 15.0), komn(2, 500, 400, 12.0, approx=True)])
    P.utochnit_iz_obshchej(res, 47.0, pravila=VKL)
    assert areas(res)['p0-r2'] == pytest.approx(12.0)


def test_ostatok_nepolozhitelnyj():
    for total in (35.0, 20.0):                                           # = Σточных и меньше
        res = etalon()
        res['panels'][0]['rooms'][0]['areaM2'] = 20.0
        do = copy.deepcopy(res)
        rez = P.utochnit_iz_obshchej(res, total, pravila=VKL)
        assert rez['prichina'] == 'ostatok' and rez['proverit'] and res == do
    res = etalon()
    rez = P.utochnit_iz_obshchej(res, 50.0, pravila=VKL)
    assert rez['prichina'] == 'ostatok'


def test_primernaya_men_minimuma_otkaz_celikom():
    res = itog([komn(0, 500, 400, 20.0), komn(1, 300, 300, 5.0, approx=True), komn(2, 100, 100, 1.0, approx=True)])
    do = copy.deepcopy(res)
    rez = P.utochnit_iz_obshchej(res, 20.8, pravila=VKL)                # остаток 0,8 → доли 0,72 и 0,08 (< 0,5)
    assert rez['prichina'] == 'malo' and rez['proverit'] and res == do


def test_bolshe_kontura_k3_otkaz():
    res = itog([komn(0, 500, 400, 20.0), komn(1, 200, 100, 2.0, approx=True)])   # контур 2 м²
    do = copy.deepcopy(res)
    rez = P.utochnit_iz_obshchej(res, 30.0, pravila={**VKL, 'max_rashozhdenie_doli_pct': 10000})   # остаток 10 > 3×2
    assert rez['prichina'] == 'bolshe_kontura' and res == do


def test_bez_kontura_u_primernoj():
    res = etalon()
    res['panels'][0]['rooms'][3]['contour'] = []
    res['panels'][0]['rooms'][3].pop('areaContourM2')
    rez = P.utochnit_iz_obshchej(res, 70.0, pravila=VKL)
    assert rez['prichina'] == 'bez_kontura' and rez['proverit']


def test_d_proverka_razumnosti_doli_po_konturu_i_v_itoge():
    res = itog([komn(0, 500, 400, 20.0), komn(1, 500, 300, 15.0), komn(2, 500, 300, 15.0), komn(3, 400, 300, 9.0, approx=True), komn(4, 400, 200, 7.0, approx=True)])
    do = copy.deepcopy(res)
    r = P.utochnit_iz_obshchej(res, 74.0, pravila={**VKL, 'max_rashozhdenie_doli_pct': 5})
    assert r['prichina'] == 'rashozhdenie' and r['proverit'] and res == do
    assert P.utochnit_iz_obshchej(res, 74.0, pravila={**VKL, 'max_rashozhdenie_doli_pct': 50})['primeneno']


def test_outdoor_ne_v_tochnyh_i_ne_v_dole():
    res = etalon()
    res['panels'][0]['rooms'].append(komn(5, 300, 150, 4.5, flags=['outdoor']))
    res['panels'][0]['rooms'].append(komn(6, 300, 150, 4.5, approx=True, flags=['outdoor']))
    P.utochnit_iz_obshchej(res, 70.0, pravila=VKL)
    a = areas(res)
    assert a['p0-r3'] == pytest.approx(12.0) and a['p0-r4'] == pytest.approx(8.0)
    assert a['p0-r5'] == 4.5 and a['p0-r6'] == 4.5                       # лоджия — ни в точные, ни в примерные
    res = itog([komn(0, 500, 400, 20.0), komn(1, 300, 150, 4.5, approx=True, flags=['outdoor'])])
    assert P.utochnit_iz_obshchej(res, 30.0, pravila=VKL)['prichina'] == 'net_primernyh'


def test_komnata_cheloveka_s_e2_tochnaya_i_ne_perezapisana():
    res = etalon()
    res['panels'][0]['rooms'][3]['areaM2'] = 10.0                        # человек назвал 10 на Э2 (plan_ruki положил в area)
    P.utochnit_iz_obshchej(res, 70.0, ['p0-r3'], pravila=VKL)
    r3 = res['panels'][0]['rooms'][3]
    assert r3['areaM2'] == 10.0 and r3['area_approx'] is False and r3['area_by'] == 'человек' and 'area_approx' not in r3['flags']
    assert areas(res)['p0-r4'] == pytest.approx(70.0 - 50.0 - 10.0)      # остаток — единственной оставшейся примерной


def test_masshtab_off_i_neskolko_kvartir_i_neskolko_panelej():
    for kw in ({'tier': 'off'}, {'kvartir': 2}):
        res = etalon()
        do = copy.deepcopy(res)
        rez = P.utochnit_iz_obshchej(res, 70.0, pravila=VKL, **kw)
        assert rez['prichina'] in ('masshtab_off', 'neskolko_kvartir') and res == do
    res = etalon()
    res['panels'].append({'id': 'p1', 'rooms': copy.deepcopy(res['panels'][0]['rooms'])})   # (в) этажи — как две квартиры
    do = copy.deepcopy(res)
    assert P.utochnit_iz_obshchej(res, 70.0, ['p0-r3'], pravila=VKL)['prichina'] == 'neskolko_panelej' and res == do


def test_idempotentnost_povtor_dayot_to_zhe():
    res = etalon()
    P.utochnit_iz_obshchej(res, 70.0, pravila=VKL)
    posle = copy.deepcopy(res)
    rez = P.utochnit_iz_obshchej(res, 70.0, pravila=VKL)
    assert rez['primeneno'] and res == posle


def test_flagi_itoga():
    res = etalon()
    P.flagi_iz_obshchej(res, P.utochnit_iz_obshchej(res, 70.0, pravila=VKL))
    assert 'area_iz_obshchej' in res['flags'] and 'area_iz_obshchej_ne_soshlas' not in res['flags']
    res = etalon()
    P.flagi_iz_obshchej(res, P.utochnit_iz_obshchej(res, 50.0, pravila=VKL))
    assert 'area_iz_obshchej_ne_soshlas' in res['flags'] and 'area_iz_obshchej' not in res['flags']


# ── общая человека (б) ──────────────────────────────────────────────────────────────────────────────────

def kletka(**kw):
    return {'obshchaya': {'ploshchad': {'znach': 70.0, 'src': 'plan', 'person': None, 'citata': None, 'perespros': None, **kw}}}


def test_b_obshchaya_cheloveka_polya_formy_i_ruki():
    assert te.obshchaya_cheloveka(kletka(person=70.0, citata='Общая площадь: 70 м²')) == 70.0            # лист напечатал своё (src plan) — число человека всё равно его
    assert te.obshchaya_cheloveka(kletka(person=70.0, src='person', citata='Общая площадь: 70 м²')) == 70.0
    assert te.obshchaya_cheloveka(kletka(src='ruki', znach=64.5)) == 64.5


@pytest.mark.parametrize('kw', [
    {'person': 70.0, 'citata': 'Total area: 70 m²'},                     # Total/GIA включает стены — не берём
    {'person': 70.0, 'citata': 'Общая площадь около 70 м²'},
    {'person': 70.0, 'citata': 'Общая площадь: 70 м²', 'perespros': 700.0},
    {'person': 70.0, 'citata': 'Общая площадь: 65 м²'},                  # число и цитата не сошлись
    {'person': None, 'src': 'opisanie'},                                  # объявление по ссылке — не человек
    {'person': 70.0, 'citata': None},
])
def test_b_obshchaya_ne_ot_cheloveka(kw):
    assert te.obshchaya_cheloveka(kletka(**kw)) is None


def test_b_net_tablicy():
    assert te.obshchaya_cheloveka(None) is None and te.obshchaya_cheloveka({}) is None


# ── обёртка и порядок (г) ───────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def vkl(monkeypatch):
    monkeypatch.setitem(P.PRAVILA, 'iz_obshchej', True)


def zadanie(tmp_path, ruki=None, apartments=1, **kl):
    tab = {'apartments': apartments, **kletka(person=70.0, citata='Общая площадь: 70 м²', **kl)}
    (tmp_path / 'komnaty.json').write_text(json.dumps(tab, ensure_ascii=False), encoding='utf-8')
    if ruki is not None:
        (tmp_path / 'ruki.json').write_text(json.dumps({'pravki': ruki}, ensure_ascii=False), encoding='utf-8')
    return tmp_path


def test_obertka_vyklyuchena_yavno_ne_chitaet_i_ne_pishet(tmp_path, monkeypatch):
    monkeypatch.setitem(P.PRAVILA, 'iz_obshchej', False)                # выключено явной подменой (в json включено с 18.12)
    res = etalon()
    do = copy.deepcopy(res)
    assert te.ploshchadi_iz_obshchej(res, zadanie(tmp_path)) == {} and res == do and not (tmp_path / 'ploshchadi-iz-obshchej.json').exists()


def test_obertka_vklyuchena_po_umolchaniyu_bez_podmeny(tmp_path):
    res = etalon()
    rez = te.ploshchadi_iz_obshchej(res, zadanie(tmp_path))
    assert rez['primeneno'] and (tmp_path / 'ploshchadi-iz-obshchej.json').exists()


def test_obertka_primenyaet_pishet_zhurnal_i_povtor_posle_peresborki(tmp_path, vkl):
    wd = zadanie(tmp_path)
    res = etalon()
    syroj = copy.deepcopy(res)
    rez = te.ploshchadi_iz_obshchej(res, wd)
    assert rez['primeneno'] and 'area_iz_obshchej' in res['flags']
    zh = json.loads((wd / 'ploshchadi-iz-obshchej.json').read_text(encoding='utf-8'))
    assert [x['id'] for x in zh['bylo_stalo']] == ['p0-r3', 'p0-r4']
    # (г) второй проход / перепривязка пересобрали итог заново (площади снова от нейросети) — повтор в конце run_job уточняет их снова
    peresobran = copy.deepcopy(syroj)
    assert areas(peresobran)['p0-r3'] == 9.0
    te.ploshchadi_iz_obshchej(peresobran, wd)
    assert areas(peresobran) == areas(res)
    te.ploshchadi_iz_obshchej(res, wd)                                  # а повтор по уже уточнённому не меняет
    assert areas(res)['p0-r3'] == pytest.approx(12.0)


def test_obertka_ruki_e2_i_neskolko_kvartir(tmp_path, vkl):
    wd = zadanie(tmp_path, ruki=[{'pole': 'ploshchad', 'stroka': 3, 'komnata': 3, 'status': 'primeneno'}, {'pole': 'ploshchad', 'stroka': 'obshchaya', 'komnata': None, 'status': 'primeneno'}])
    res = etalon()
    res['panels'][0]['rooms'][3]['areaM2'] = 10.0
    te.ploshchadi_iz_obshchej(res, wd)
    assert res['panels'][0]['rooms'][3]['area_by'] == 'человек' and areas(res)['p0-r4'] == pytest.approx(10.0)
    res = etalon()
    do = copy.deepcopy(res)
    te.ploshchadi_iz_obshchej(res, zadanie(tmp_path / 'b' if (tmp_path / 'b').mkdir() is None else tmp_path, apartments=2))
    assert res == do


def test_obertka_masshtab_off_iz_itoga(tmp_path, vkl):
    res = etalon()
    res['scale']['tier'] = 'off'
    do = copy.deepcopy(res)
    te.ploshchadi_iz_obshchej(res, zadanie(tmp_path))
    assert areas(res) == areas(do)


def test_obertka_sboj_ne_roняет_itog(tmp_path, vkl, monkeypatch):
    monkeypatch.setattr(P, 'utochnit_iz_obshchej', lambda *a, **k: 1 / 0)
    res = etalon()
    do = copy.deepcopy(res)
    assert te.ploshchadi_iz_obshchej(res, zadanie(tmp_path)) == {} and res == do


def test_sboj_metki_stavit_flag_i_pravilo_ne_zapuskaetsya(tmp_path, vkl):
    res = etalon()
    te.ploshchadi_v_result(res, {'plan': str(tmp_path / 'net-takogo-plana.json')})
    assert 'area_metka_ne_postavlena' in res['flags']
    do = copy.deepcopy(res)
    te.ploshchadi_iz_obshchej(res, zadanie(tmp_path))
    assert areas(res) == areas(do)


def test_g_poryadok_v_kode_posle_masshtaba_i_metki_i_povtor_v_konce_run_job():
    src = inspect.getsource(te.build_result)
    assert src.index('ploshchadi_v_result(res, col)') < src.index('ploshchadi_iz_obshchej(res, ctx.wd') < src.index("res['scale'] = {")
    assert src.index('privyazka_ne_tochka(') < src.index('ploshchadi_iz_obshchej(')
    run = inspect.getsource(te.run_job)
    assert run.index('res = build_result(') < run.index('VT.step') < run.index('ploshchadi_iz_obshchej(res, ctx.wd)') < run.index('otkaz_pri_tochke(ctx, res)')


def test_cli_iz_obshchej(tmp_path, capsys):
    f = tmp_path / 'result.json'
    f.write_text(json.dumps(etalon(), ensure_ascii=False), encoding='utf-8')
    assert P._cli(['iz-obshchej', str(f), '--total', '70']) == 0
    d = json.loads(f.read_text(encoding='utf-8'))
    assert areas(d)['p0-r3'] == pytest.approx(12.0) and 'area_iz_obshchej' in d['flags']
    assert json.loads(capsys.readouterr().out)['primeneno'] is True


def test_klyuchi_json_i_dlina_area_by():
    assert P.PRAVILA['iz_obshchej'] is True                               # включён по умолчанию (директор 18.12, T-20261218-z88-vkl)
    assert len(P.PRAVILA['area_by_obshchaya']) <= 20 and P.PRAVILA['max_kontur_dolya'] == 3.0
