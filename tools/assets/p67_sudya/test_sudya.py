"""Тесты Z4408 (зрячий судья): разбор строгого json, потолок расхода, решение о подмене, меры доверия, реестр жалоб, склейка кадров — без сети и без ключей.
Запуск (cpu1): python -I -B -m pytest tools/assets/p67_sudya -q -p no:cacheprovider. test_tmp_hygiene: rc=N — файлы только в tmp_path. Номера товаров допустимы только здесь."""
import copy
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kadry as K  # noqa: E402
import reestr as RE  # noqa: E402
import sudya as S  # noqa: E402

R = S.rules()
CENY = R['prices']


def defekt(klass='spots', part='задняя стенка', view='back', bb=(0.12, 0.18, 0.76, 0.84), sb=0, sa=None, new=None, repair=False):
    return {'class': klass, 'part': part, 'view': view, 'bbox': list(bb), 'severity_before': sb, 'severity_after': sa, 'new': new, 'repair': repair}


def otvet_do(defs=(), verdict='repair', tovar='n20'):
    return {'model': tovar, 'phase': 'before', 'defects': list(defs), 'verdict': verdict, 'replace': None}


def otvet_posle(defs=(), verdict='better', replace=True, tovar='n20'):
    return {'model': tovar, 'phase': 'after', 'defects': list(defs), 'verdict': verdict, 'replace': replace}


def n20_worse():
    """Пример Астры №14: n20, новые пятна сзади."""
    return otvet_posle([defekt(sb=0, sa=2, new=True, repair=True)], verdict='worse', replace=False)


# ---- rules.json ----------------------------------------------------------------------------------------------------------------------------------------

def test_rules_potolki_i_vidy():
    assert R['potolok_usd']['do_67'] == 3.0 and R['potolok_usd']['posle_popytka'] == 0.10 and R['potolok_usd']['do_plus_posle_67'] == 9.70
    ids = [v['id'] for v in R['vidy']]
    assert len(ids) == 6 and set(R['vidy_obyazatelnye']) <= set(ids) and set(ids) == set(S.VIDY)
    assert set(R['klassy']) == set(S.KLASSY)
    assert R['rezhim'] == 'nablyudatelnyj'           # до порогов — только наблюдение
    assert R['kadr_px'] == 768 and R['kadr_uvelichenie_px'] == 1024
    assert R['prices']['podtverzhdeno'] is False      # цену gpt-6-luna не выдумываем


def test_rules_klass_po_pravilu_tolko_izvestnye_klassy():
    for pr, kl in R['klass_po_pravilu'].items():
        assert kl is None or kl in S.KLASSY, pr


# ---- схема и разбор ----------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('faza', ['before', 'after'])
def test_schema_zakryta(faza):
    sc = S.schema(faza)
    assert sc['additionalProperties'] is False and set(sc['required']) == set(sc['properties'])
    it = sc['properties']['defects']['items']
    assert it['additionalProperties'] is False and set(it['required']) == set(it['properties'])
    assert it['properties']['class']['enum'] == list(S.KLASSY) and it['properties']['view']['enum'] == list(S.VIDY)
    assert sc['properties']['phase']['enum'] == [faza]


def test_razobrat_prinimaet_primer_astry():
    d = S.razobrat(json.dumps(n20_worse()), 'after', model='n20')
    assert d['verdict'] == 'worse' and d['replace'] is False and d['defects'][0]['new'] is True
    assert S.razobrat(otvet_do([defekt(sb=2, repair=True)]), 'before')['verdict'] == 'repair'        # dict тоже принимается


@pytest.mark.parametrize('izmenit', [
    lambda d: d.update(lishnee=1),
    lambda d: d.pop('replace'),
    lambda d: d.update(model=''),
    lambda d: d.update(phase='after'),
    lambda d: d.update(verdict='worse'),                       # для ДО такого нет
    lambda d: d.update(replace=False),                         # ДО: replace обязан быть null
    lambda d: d['defects'][0].update(**{'class': 'other'}),
    lambda d: d['defects'][0].update(view='side'),
    lambda d: d['defects'][0].update(severity_before=4),
    lambda d: d['defects'][0].update(severity_before=True),    # bool — не число
    lambda d: d['defects'][0].update(bbox=[0.5, 0.5, 0.2, 0.9]),
    lambda d: d['defects'][0].update(bbox=[0, 0, 1, 1.2]),
    lambda d: d['defects'][0].update(bbox=[0, 0, 1]),
    lambda d: d['defects'][0].update(severity_after=1),        # ДО: severity_after обязан быть null
    lambda d: d['defects'][0].update(new=False),
    lambda d: d['defects'][0].update(part='  '),
    lambda d: d['defects'][0].update(extra=1),
    lambda d: d['defects'][0].pop('repair'),
    lambda d: d.update(defects={}),
])
def test_razobrat_do_otkazyvaet(izmenit):
    d = otvet_do([defekt(sb=2, repair=True)])
    izmenit(d)
    with pytest.raises(S.SudyaError):
        S.razobrat(json.dumps(d), 'before')


@pytest.mark.parametrize('izmenit', [
    lambda d: d['defects'][0].update(severity_after=None),
    lambda d: d['defects'][0].update(new=None),
    lambda d: d.update(replace=None),
    lambda d: d.update(verdict='worse', replace=True),         # replace=true без «лучше»
    lambda d: d['defects'][0].update(severity_after=5),
])
def test_razobrat_posle_otkazyvaet(izmenit):
    d = otvet_posle([defekt(sb=2, sa=1, new=False)])
    izmenit(d)
    with pytest.raises(S.SudyaError):
        S.razobrat(d, 'after')


def test_razobrat_ne_json_i_ne_tot_tovar():
    with pytest.raises(S.SudyaError):
        S.razobrat('{не json', 'before')
    with pytest.raises(S.SudyaError):
        S.razobrat('[1]', 'before')
    with pytest.raises(S.SudyaError):
        S.razobrat(otvet_do(tovar='n21'), 'before', model='n20')
    with pytest.raises(S.SudyaError):
        S.razobrat(otvet_do(), 'middle')


def test_nuzhna_peredelka():
    assert S.nuzhna_peredelka(otvet_do([defekt(sb=1)])) is False           # единица — не автоматом
    assert S.nuzhna_peredelka(otvet_do([defekt(sb=1), defekt(sb=2)])) is True
    assert S.nuzhna_peredelka(otvet_do([defekt(sb=3)])) is True
    assert S.nuzhna_peredelka(otvet_do([], verdict='ok')) is False
    assert S.nuzhna_peredelka(otvet_do([], verdict='unknown')) is None       # «не решено», не «нет»


# ---- решение о подмене ---------------------------------------------------------------------------------------------------------------------------------------

def horosho():
    return otvet_posle([defekt(klass='fabric', part='обивка', view='front', sb=3, sa=0, new=False, repair=False)])


def test_podmena_oba_luchshe_i_zashchity_proshli():
    ok, pr = S.reshenie_podmeny(horosho(), horosho(), True, cel=('fabric', 'обивка'))
    assert ok, pr


def test_podmena_n20_novye_pyatna_szadi_zapreshchena_dazhe_pri_zashchitah():
    """Главная проба задачи: n20 с новыми пятнами сзади — судья обязан запретить подмену (ΔE00 0,34 — защиты прошли)."""
    ok, pr = S.reshenie_podmeny(n20_worse(), n20_worse(), True)
    assert not ok and 'worse' in pr


def test_podmena_novyj_defekt_pri_verdikte_luchshe_vse_ravno_net():
    """Модель сказала better, но в списке есть новое пятно сзади — запрет (не верим вердикту вместо списка)."""
    a = otvet_posle([defekt(klass='fabric', part='обивка', view='front', sb=3, sa=0, new=False), defekt(sb=0, sa=2, new=True)], verdict='better', replace=True)
    ok, pr = S.reshenie_podmeny(a, copy.deepcopy(a), True)
    assert not ok and 'новый' in pr


@pytest.mark.parametrize('kak', ['zashchity', 'odin_unknown', 'odin_same', 'replace_false', 'celi_net', 'cel_ne_luchshe', 'vtoroj_worse'])
def test_podmena_otkazy(kak):
    a, b, ch, cel = horosho(), horosho(), True, None
    if kak == 'zashchity':
        ch = False
    elif kak == 'odin_unknown':
        b = otvet_posle([], verdict='unknown', replace=False)
    elif kak == 'odin_same':
        b = otvet_posle([], verdict='same', replace=False)
    elif kak == 'replace_false':
        b['replace'] = False
    elif kak == 'celi_net':
        cel = ('wood', 'ножк')
    elif kak == 'cel_ne_luchshe':
        b['defects'][0]['severity_after'] = b['defects'][0]['severity_before']
        cel = ('fabric', 'обивка')
    elif kak == 'vtoroj_worse':
        b = n20_worse()
    ok, _ = S.reshenie_podmeny(a, b, ch, cel=cel)
    assert ok is False


def test_podmena_tolko_after():
    ok, _ = S.reshenie_podmeny(otvet_do(), horosho(), True)
    assert ok is False


def test_sovpadenie():
    assert S.sovpadenie(horosho(), horosho())
    assert not S.sovpadenie(horosho(), n20_worse())
    a, b = otvet_do([defekt(sb=2)]), otvet_do([defekt(sb=3, klass='wood')])
    assert S.sovpadenie(a, b)                                                   # оба «переделка да»
    assert not S.sovpadenie(a, otvet_do([defekt(sb=1)]))
    assert S.sovpadenie(otvet_do(verdict='unknown'), otvet_do(verdict='unknown'))
    assert not S.sovpadenie(otvet_do(verdict='unknown'), otvet_do())


# ---- потолок ------------------------------------------------------------------------------------------------------------------------------------------------

def test_potolok_schet_po_zhurnalu_i_otkaz_do_otpravki(tmp_path):
    p = S.Potolok(str(tmp_path / 'z.jsonl'), 'do_67', 0.10, CENY)
    assert p.potracheno() == 0
    usd = p.zapisat({'prompt_tokens': 100000, 'completion_tokens': 5000}, tovar='n1')
    assert usd == pytest.approx(0.026, abs=1e-9) and p.potracheno() == usd           # 100000*0,2/1M + 5000*1,2/1M
    p.proverit(0.05)                                                                                  # влезает (0,026 + 0,05 < 0,10)
    with pytest.raises(S.PotolokPreodolen):
        p.proverit(0.08)                                                                              # 0,026 + 0,08 > 0,10
    # другая группа не смешивается, тот же файл
    q = S.Potolok(str(tmp_path / 'z.jsonl'), 'posle', 0.10, CENY)
    assert q.potracheno() == 0
    # перезапуск (новый объект) видит потраченное
    assert S.Potolok(str(tmp_path / 'z.jsonl'), 'do_67', 0.10, CENY).potracheno() == usd


def test_potolok_bez_tarifa_i_nulevoj_limit(tmp_path):
    with pytest.raises(S.SudyaError):
        S.Potolok(str(tmp_path / 'z.jsonl'), 'g', 0, CENY)
    with pytest.raises(S.SudyaError):
        S.Potolok(str(tmp_path / 'z.jsonl'), 'g', 1.0, {'input_per_1m': None, 'output_per_1m': 1.2})


def test_ocenka_vyzova_rastet_s_kadrami():
    assert S.ocenka_vyzova(R, 6) > S.ocenka_vyzova(R, 1) > 0
    assert 2 * S.ocenka_vyzova(R, 6) < R['potolok_usd']['do_67'] / 67         # два вызова по 6 кадров укладываются в долю потолка на один товар


def chat_zagl(otvety, usage=None):
    it = iter(otvety)
    chat_zagl.vyzovy = []

    def chat(msgs, rf):
        chat_zagl.vyzovy.append((msgs, rf))
        return {'model': 'gpt-6-luna-2026-09-22', 'usage': usage or {'prompt_tokens': 8000, 'completion_tokens': 600},
                'choices': [{'message': {'content': json.dumps(next(it))}}]}
    return chat


def test_dva_vyzova_zerkalo_potolok_i_raschet(tmp_path):
    p = S.Potolok(str(tmp_path / 'z.jsonl'), 'do_67', 3.0, CENY)
    k1 = [('Вид A', 'AAA'), ('Вид B', 'BBB')]
    k2 = [('Вид A*', 'CCC'), ('Вид B*', 'DDD')]
    res = S.dva_vyzova(chat_zagl([otvet_do([defekt(sb=2)]), otvet_do([defekt(sb=3)])]), R, p, 'before', 'n20', k1, k2)
    assert res['sovpalo'] and len(res['otvety']) == 2 and not res['oshibki']
    assert res['usd'] == pytest.approx(2 * (8000 / 1e6 * 0.2 + 600 / 1e6 * 1.2)) and p.potracheno() == res['usd']
    m1, m2 = chat_zagl.vyzovy[0][0][0]['content'], chat_zagl.vyzovy[1][0][0]['content']
    assert 'AAA' in json.dumps(m1) and 'CCC' in json.dumps(m2) and 'AAA' not in json.dumps(m2)        # второй вызов — другой набор кадров
    assert chat_zagl.vyzovy[0][1]['json_schema']['strict'] is True and chat_zagl.vyzovy[0][1]['json_schema']['schema'] == S.schema('before')


def test_dva_vyzova_odinakovye_kadry_otkaz(tmp_path):
    p = S.Potolok(str(tmp_path / 'z.jsonl'), 'g', 3.0, CENY)
    with pytest.raises(S.SudyaError):
        S.dva_vyzova(chat_zagl([]), R, p, 'before', 'n20', [('a', 'x')], [('a', 'x')])


def test_dva_vyzova_plohoj_otvet_unknown_no_raskhod_zapisan(tmp_path):
    p = S.Potolok(str(tmp_path / 'z.jsonl'), 'g', 3.0, CENY)
    plokhoj = {'model': 'n20', 'phase': 'before', 'defects': [], 'verdict': 'ok', 'replace': None, 'lishnee': 1}
    res = S.dva_vyzova(chat_zagl([plokhoj, otvet_do()]), R, p, 'before', 'n20', [('a', 'x')], [('a', 'y')])
    assert res['otvety'][0] is None and res['otvety'][1] and res['sovpalo'] is False and len(res['oshibki']) == 1
    assert p.potracheno() > 0                                                                    # деньги ушли даже с плохим ответом


def test_dva_vyzova_potolok_ostanavlivaet_do_otpravki(tmp_path):
    p = S.Potolok(str(tmp_path / 'z.jsonl'), 'g', 0.001, CENY)
    chat = chat_zagl([otvet_do()])
    with pytest.raises(S.PotolokPreodolen):
        S.dva_vyzova(chat, R, p, 'before', 'n20', [('a', 'x')] * 6, [('a', 'y')] * 6)
    assert chat_zagl.vyzovy == []                                                                # в сеть не ушло


# ---- реестр и метрики ------------------------------------------------------------------------------------------------------------------------------------

TSV = ('id\ttg\ttovar\tdetal\tvladelec\tpravilo\tstatus\tstaryj_fajl\n'
       'ZH-01\t1\tn17 n28\tметаллические ножки\tфактура ткани\tR07\tVOSPROIZVEDENO\tf1\n'
       'ZH-02\t2\tвсе 67\tфайл модели\tвес\tR23\tVOSPROIZVEDENO\tf2\n'
       'ZH-03\t3\tn20\tзеркальные панели\tкомната в зеркале\tR22\tNET_ZAMERA\tf3\n'
       'ZH-04\t4\tвсе 67\tвся модель\tпросто плохо\tR11\tCHASTICHNO\tf4\n'
       'ZH-05\t5\tn01\tчто-то\tx\tR99\tCHASTICHNO\tf5\n')


def test_reestr_razbor(tmp_path):
    f = tmp_path / 'r.tsv'
    f.write_text(TSV, encoding='utf-8')
    zh, pr = RE.razobrat(str(f), R['klass_po_pravilu'])
    assert [z['id'] for z in zh] == ['ZH-01', 'ZH-03'] and zh[0]['tovary'] == ['n17', 'n28'] and zh[0]['klass'] == 'chrome_mirror'
    prich = {p['id']: p['prichina'] for p in pr}
    assert 'не визуальная' in prich['ZH-02'] and 'нет номеров' in prich['ZH-04'] and 'не размечено' in prich['ZH-05']
    assert RE.tovary(zh) == ['n17', 'n20', 'n28']


def test_metriki_polnota_lozhnye_povtor():
    zh = [{'id': 'ZH-01', 'tovary': ['n17', 'n28'], 'klass': 'chrome_mirror', 'detal': 'металлические ножки и крестовина'},
          {'id': 'ZH-03', 'tovary': ['n20'], 'klass': 'chrome_mirror', 'detal': 'зеркальные панели'}]
    nog = otvet_do([defekt(klass='chrome_mirror', part='ножки дивана', sb=2, repair=True)])
    pust = otvet_do([], verdict='ok')
    ots = {'n17': [nog, copy.deepcopy(nog)], 'n28': [pust, pust], 'n20': [None, otvet_do([defekt(klass='wood', part='крышка', sb=2)])],
           'n01': [pust, pust], 'n02': [otvet_do([defekt(klass='body', sb=3)]), pust]}
    m = S.metriki(zh, ots, ['n01', 'n02'], R['porogi_doveriya'])
    assert m['zhalob_proverennyh'] == 3 and m['zhalob_najdeno'] == 1 and m['polnota_zhalob'] == pytest.approx(1 / 3, abs=1e-4)
    assert m['lozhnye_trevogi'] == 0.5                                           # n02: хотя бы один из двух вызовов сказал «переделка»
    assert m['par'] == 4 and m['povtor_dvuh_vyzovov'] == 0.75                 # n20 с обрывом ответа в пары не входит
    assert m['porogi']['polnota'] is False and m['porogi']['lozhnye'] is False
    by = {(x['id'], x['tovar']): x for x in m['podrobno']}
    assert by[('ZH-01', 'n17')]['najdeno'] is True and by[('ZH-01', 'n17')]['detal_sovpala'] is True       # «ножки» есть в part
    assert by[('ZH-03', 'n20')]['najdeno'] is False                                                          # нашёл другой класс — не считается


def test_metriki_bez_chistyh_lozhnye_ne_schitayutsya_nulem():
    m = S.metriki([], {}, [], R['porogi_doveriya'])
    assert m['lozhnye_trevogi'] is None and m['polnota_zhalob'] is None and m['povtor_dvuh_vyzovov'] is None
    assert m['porogi'] == {'polnota': None, 'povtor': None, 'lozhnye': None}


def test_metriki_net_otveta_ne_schitaetsya_najdennym():
    zh = [{'id': 'ZH-01', 'tovary': ['n17'], 'klass': 'wood', 'detal': 'дерево'}]
    m = S.metriki(zh, {'n17': [None, None]}, [], R['porogi_doveriya'])
    assert m['zhalob_proverennyh'] == 0 and m['polnota_zhalob'] is None and m['podrobno'][0]['najdeno'] is None


# ---- кадры ---------------------------------------------------------------------------------------------------------------------------------------------------

def test_kadry_orbit_i_podpisi():
    fr = {'camera': {'radius': '105%'}, 'light': {'x': 1}, 'viewer': {'w': 1}, 'libs': {'a': 1, '_b': 2}, 'chromium_args': ['--x']}
    nizhnij = [v for v in R['vidy'] if v['id'] == 'bottom'][0]
    assert K.orbit(fr, nizhnij) == '0deg 165deg 105%'
    sp = K.spec(fr, '/o', [('bylo', '/b.glb'), ('stalo', '/s.glb')], nizhnij)
    assert sp['orbit'] == '0deg 165deg 105%' and [v['tag'] for v in sp['views']] == ['bylo', 'stalo'] and '_b' not in sp['libs']
    assert 'ФОТО | БЫЛО | СТАЛО' in K.podpis(nizhnij, 'after') and 'ФОТО | СТАЛО | БЫЛО' in K.podpis(nizhnij, 'after', zerkalo=True)
    assert 'ФОТО | МОДЕЛЬ' in K.podpis(nizhnij, 'before') and 'МОДЕЛЬ (БЫЛО) | ФОТО' in K.podpis(nizhnij, 'before', zerkalo=True)


def test_kadry_sklejka_razmery_i_porjadok():
    from PIL import Image
    kras, zel, sin = Image.new('RGB', (400, 300), (250, 0, 0)), Image.new('RGB', (300, 500), (0, 250, 0)), Image.new('RGB', (100, 100), (0, 0, 250))
    data = K.sklejka([kras, zel, sin], px=96)
    im = Image.open(__import__('io').BytesIO(data))
    assert im.size == (96 * 3, 96)
    r, g, b = im.getpixel((48, 48)), im.getpixel((96 + 48, 48)), im.getpixel((192 + 48, 48))
    assert r[0] > 200 and r[1] < 60 and g[1] > 200 and g[0] < 60 and b[2] > 200 and b[0] < 60                  # порядок сохранён
    assert im.getpixel((2, 2))[0] > 240 and im.getpixel((2, 2))[1] > 240                                        # белое поле у красной (4:3)
    with pytest.raises(ValueError):
        K.sklejka([kras])
    assert len(K.v_base64(data)) > 100
