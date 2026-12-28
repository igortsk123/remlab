"""run.py (P0-1 этап 2): порядок из shagi.json, 4 статуса на вымышленных шагах, повтор = 0 пересчётов, смена входа снимает следующие шаги,
--suho не даёт «прошла» шагам с машиной, потолок денег, сбой шага не валит прогон, замок, разбор команды. Без сети, без Salad, 0 долл.
    python3 tools/scout/konveyer/tests/test_run.py          (или pytest tools/scout/konveyer/tests/test_run.py)"""
import copy
import fcntl
import json
import os
import signal
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
import pytest  # noqa: E402
import remlab_tmp  # noqa: E402
from tools.scout.konveyer import zamok as ZM
remlab_tmp.use('test_run')

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import pamyat as PM  # noqa: E402
from tools.scout.konveyer import povtor as PV  # noqa: E402
from tools.scout.konveyer import pasport as P  # noqa: E402
from tools.scout.konveyer import run as R  # noqa: E402

N1 = '112923:10588882839817258224'
N2 = '99272:10883900372479286161'
N3 = '114667:15720171431240619440'
CFG = {'poryadok': ['put', 'gen', 'forma'], 'obyazatelnye': ['put', 'gen', 'forma'], 'ostanovka_posle_otkaza': True,
       'shagi': {'put': {'modul': 'x.put', 'vhod': [], 'popytka': ['put', 'foto_glavnoe'], 'mashina': False, 'versiya': '1'},
                 'gen': {'modul': 'x.gen', 'vhod': ['rgba'], 'popytka': ['put', 'foto_glavnoe', 'seed_formy_plus', 'seed_tekstury_plus'], 'mashina': True, 'ocenka_dollary': 0.1, 'versiya': '1'},
                 'forma': {'modul': 'x.forma', 'vhod': ['glb_syroy'], 'popytka': ['povorot_kodom'], 'mashina': False, 'versiya': '1'}}}
CHISLO = {'put': 0, 'gen': 0, 'forma': 0}


def mk_shagi(otkaz_forma=False, upadi_gen=False, ver='1', tekst='x'):
    def put(t, k):
        CHISLO['put'] += 1
        return K.Rezultat('proshla', vyhod={'rgba': _zap(t.novyj_put('rgba'), tekst)}, pasport={'put': {'put': 'odno', 'prichina': 'одно фото'}})

    def gen(t, k):
        CHISLO['gen'] += 1
        if upadi_gen:
            raise RuntimeError('Salad не ответил')
        t.fayl('rgba')
        return K.Rezultat('proshla', vyhod={'glb_syroy': _zap(t.novyj_put('glb_syroy'), 'glb:' + tekst)}, dollary=0.05,
                          pasport={'gen': {'seed': 1}})

    def forma(t, k):
        CHISLO['forma'] += 1
        if otkaz_forma:
            return K.Rezultat('ne_proshla', prichina='наклон 13°')
        return K.Rezultat('proshla', vyhod={'glb': _zap(t.novyj_put('glb'), 'итог:' + tekst)})   # итоговый файл — по нему считается «готово»
    return {'put': (put, ver), 'gen': (gen, ver), 'forma': (forma, ver)}


def _zap(put, tekst):
    os.makedirs(os.path.dirname(put), exist_ok=True)
    with open(put, 'w', encoding='utf-8') as f:
        f.write(tekst)
    return put


def raises(exc, f, *a, **kw):
    try:
        f(*a, **kw)
    except exc:
        return True
    return False


def kont(d, **kw):
    return K.Kontekst(papka_progona=d, versiya_koda='test', **kw)


def tihij(*a, **k):
    pass


def test_konfig_boevoj():
    c = R.zagruzit_konfig()
    assert c['poryadok'] == ['put', 'gen', 'forma', 'cvet', 'upak', 'list'], 'порядок из shagi.json (к1 — без chasti: директор 13.12, приёмка 317 п.5)'
    assert c['poryadok'].index('cvet') < c['poryadok'].index('upak'), 'цвет — до упаковки'
    for im in c['poryadok']:
        assert c['shagi'][im]['modul'] and all(f in K.IMYA_FAYLA for f in c['shagi'][im]['vhod'])
    with remlab_tmp.tmpdir('konv-') as d:
        plohoj = os.path.join(d, 's.json')
        _zap(plohoj, json.dumps({'poryadok': ['a', 'a'], 'shagi': {}}))
        assert raises(K.KontraktError, R.zagruzit_konfig, plohoj)
        _zap(plohoj, json.dumps({'poryadok': ['a'], 'shagi': {'a': {'modul': 'm', 'vhod': ['chuzhoj']}}}))
        assert raises(K.KontraktError, R.zagruzit_konfig, plohoj)


def test_shagi_chitayut_tolko_obyavlennye_v_shagi_json():
    """Боевой shagi.json: всё, что модуль шага берёт через `tovar.fayl('имя')`, объявлено в его `vhod` (иначе Tovar.fayl → KontraktError → ne_provereno в бою).
    Проверяется для модулей, которые есть в сборке (р.2/4/6/… приходят по мере слияния веток)."""
    import re
    c = R.zagruzit_konfig()
    for im in c['poryadok']:
        modul = c['shagi'][im]['modul']
        put = os.path.join(ROOT, *modul.split('.')) + '.py'
        if not os.path.isfile(put):
            continue
        with open(put, encoding='utf-8') as f:
            kod = f.read()
        chitaet = set(re.findall(r"\btovar\.fayl\(\s*['\"]([a-z_]+)['\"]\s*\)", kod))
        lishnee = chitaet - set(c['shagi'][im]['vhod'])
        assert not lishnee, f'шаг {im} ({modul}) читает {sorted(lishnee)}, а в shagi.json vhod = {c["shagi"][im]["vhod"]}'


def test_shagi_ne_podklyucheny_ne_proshli():
    """Боевые шаги ещё не написаны: модуля нет → ne_provereno «не подключён», итог не «готово»."""
    with remlab_tmp.tmpdir('konv-') as d:
        cfg = R.zagruzit_konfig()
        for im in cfg['poryadok']:                                               # модули боевых шагов уже есть — подставляем несуществующие
            cfg['shagi'][im]['modul'] = f'tools.scout.konveyer.shag_netu_{im}'
        s = R.vypolnit([N1], kont(d), cfg, log=tihij)
        z = s['tovary'][N1]
        assert z['itog'] == 'ne_provereno'
        p = P.Pasport.otkryt(K.papka_tovara(d, N1), N1)
        assert all(x['status'] == 'ne_provereno' for x in p.d['shagi']) and len(p.d['shagi']) == len(cfg['poryadok'])
        assert 'не подключён' in p.zapis('put')['prichina']


def test_dop_iz_komandy_i_sboj_vneshnego_vhoda():
    """`--dop файл.json` кладёт настройки в kontekst.dop (шагам put/gen нужны папки вырезок и т.п.); сбой `vneshnij_vhod` не валит прогон."""
    with remlab_tmp.tmpdir('konv-') as d:
        papka = os.path.join(d, 'progon')
        _zap(os.path.join(papka, 'listy.json'), json.dumps({N1: 1.0}))
        sp = _zap(os.path.join(d, 'spisok.txt'), '258224\n')
        dopf = _zap(os.path.join(d, 'dop.json'), json.dumps({'vyrezki': '/net/takoj', 'obhod': {'112923:1': 'тест'}}))
        assert R.main(['--spisok', sp, '--papka', papka, '--suho', '--dop', dopf]) == 0
        assert R.chitat_dop(dopf) == {'vyrezki': '/net/takoj', 'obhod': {'112923:1': 'тест'}}
        assert raises(K.KontraktError, R.chitat_dop, _zap(os.path.join(d, 'bad.json'), '[1]'))
        assert R.main(['--spisok', sp, '--papka', papka, '--dop', os.path.join(d, 'net.json')]) == 2

        def lomaet(t, k):
            raise ValueError('нет правил')
        podmena = {**mk_shagi(), 'put': (mk_shagi()['put'][0], '1', lomaet)}
        s = R.vypolnit([N2], kont(d), CFG, podmena, log=tihij)                      # не падает
        assert s['tovarov'] == 1


def test_sukhoj_i_povtor():
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0
        s = R.vypolnit([N1, N2], kont(d, suho=True), CFG, mk_shagi(), log=tihij)
        p = P.Pasport.otkryt(K.papka_tovara(d, N1), N1)
        assert p.zapis('put')['status'] == 'proshla'
        assert p.zapis('gen')['status'] == 'ne_provereno' and 'машин' in p.zapis('gen')['prichina'], 'шаг с машиной в --suho не «прошла»'
        assert CHISLO['gen'] == 0, 'шаг с машиной не вызывался'
        assert p.zapis('forma')['status'] == 'ne_provereno', 'нет входа — не проверен'
        assert s['itogi'] == {'ne_provereno': 2} and s['potracheno'] == 0
        n = dict(CHISLO)
        R.vypolnit([N1, N2], kont(d, suho=True), CFG, mk_shagi(), log=tihij)
        assert CHISLO == n, 'повтор --suho стоит 0'
        # настоящий прогон досчитывает машинные шаги, put не трогает
        s = R.vypolnit([N1], kont(d), CFG, mk_shagi(), log=tihij)
        assert s['tovary'][N1]['itog'] == 'gotovo' and 'put' not in s['tovary'][N1]['schitano']
        assert abs(s['potracheno'] - 0.05) < 1e-9
        n = dict(CHISLO)
        s = R.vypolnit([N1], kont(d), CFG, mk_shagi(), log=tihij)
        assert CHISLO == n and s['tovary'][N1]['schitano'] == [] and s['potracheno_zapusk'] == 0, 'повтор готового стоит 0'


def test_smena_vhoda_i_otkaz():
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0
        R.vypolnit([N1], kont(d), CFG, mk_shagi(), log=tihij)
        assert CHISLO == {'put': 1, 'gen': 1, 'forma': 1}
        # сменилась только версия кода ПЛАТНОГО шага gen, вход тот же: gen не пересчитывается (деньги и готовое не жжём), прогон остаётся готовым
        s = R.vypolnit([N1], kont(d), CFG, {**mk_shagi(), 'gen': (mk_shagi()['gen'][0], '2')}, log=tihij)
        assert s['tovary'][N1]['schitano'] == [] and CHISLO == {'put': 1, 'gen': 1, 'forma': 1}, (s['tovary'][N1], CHISLO)
        assert s['tovary'][N1]['itog'] == 'gotovo'
        # то же, но с dop['pereschet']: gen заново; выход тот же по sha → вход forma не изменился, forma НЕ пересчитывается
        s = R.vypolnit([N1], kont(d, dop={'pereschet': True}), CFG, {**mk_shagi(), 'gen': (mk_shagi()['gen'][0], '2')}, log=tihij)
        assert s['tovary'][N1]['schitano'] == ['gen'] and CHISLO == {'put': 1, 'gen': 2, 'forma': 1}, (s['tovary'][N1], CHISLO)
        assert s['tovary'][N1]['itog'] == 'gotovo'
        # другое фото на входе (put дал другой rgba): все три заново
        s = R.vypolnit([N1], kont(d), CFG, mk_shagi(tekst='другое фото', ver='9'), log=tihij)
        assert s['tovary'][N1]['schitano'] == ['put', 'gen', 'forma']
        # отказ формы: итог ne_gotovo с причиной
        s = R.vypolnit([N2], kont(d), CFG, mk_shagi(otkaz_forma=True), log=tihij)
        assert s['tovary'][N2]['itog'] == 'ne_gotovo' and 'наклон' in s['tovary'][N2]['prichina']


def test_neobyazatelnyj_shag_ne_proveren_pachka_ne_padaet():
    """Части (необязательный платный шаг) «не проверено», обязательные прошли: паспорт пишется «не проверено», остальные товары считаются (13.12, товар 979270)."""
    cfg = {**CFG, 'poryadok': ['put', 'gen', 'forma', 'chasti'],
           'shagi': {**CFG['shagi'], 'chasti': {'modul': 'x.chasti', 'vhod': ['glb'], 'popytka': [], 'mashina': False, 'versiya': '1'}}}

    def chasti(t, k):
        return K.ne_provereno('части не посчитаны: нужна машина')

    with remlab_tmp.tmpdir('konv-') as d:
        s = R.vypolnit([N1, N2], kont(d), cfg, {**mk_shagi(), 'chasti': (chasti, '1')}, log=tihij)
        assert s['itogi'] == {'ne_provereno': 2}, s['itogi']
        for n in (N1, N2):
            p = P.Pasport.otkryt(K.papka_tovara(d, n), n)
            assert p.d['itog']['status'] == 'ne_provereno' and 'chasti' in p.d['itog']['prichina']


def test_smena_koda_platnogo_shaga_ne_zhzhet_i_ne_teryaet():
    '''Потеря 258224 (12.12): после правки кода платный gen пересчитался, дал отказ — и затёр готовый результат. Код-только-смена платного шага — 0 пересчётов; файлы целы.'''
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0
        R.vypolnit([N1], kont(d), CFG, mk_shagi(), log=tihij)
        p0 = P.Pasport.otkryt(K.papka_tovara(d, N1), N1)
        glb0 = p0.zapis('gen')['vyhod']['glb_syroy']
        assert p0.zapis('gen')['dannye_sha'] and p0.gotov()
        # новая версия кода gen, и он бы упал: вызова нет вообще
        s = R.vypolnit([N1], kont(d), CFG, {**mk_shagi(upadi_gen=True), 'gen': (mk_shagi(upadi_gen=True)['gen'][0], '3')}, log=tihij)
        assert CHISLO['gen'] == 1 and s['tovary'][N1]['itog'] == 'gotovo' and s['potracheno_zapusk'] == 0
        p1 = P.Pasport.otkryt(K.papka_tovara(d, N1), N1)
        assert p1.zapis('gen')['status'] == 'proshla' and p1.zapis('gen')['vyhod']['glb_syroy'] == glb0
        # другой вход (put дал другое фото): gen по смыслу новый — считается
        s = R.vypolnit([N1], kont(d), CFG, mk_shagi(tekst='другое фото', ver='9'), log=tihij)
        assert 'gen' in s['tovary'][N1]['schitano']


def test_neudachnaya_novaya_popytka_ne_zatiraet_proshedshij_rezultat():
    '''Ни при каком повторе платный шаг с прошедшим результатом не заменяется отказом/«не проверено»: запись и файл остаются, в паспорте — ne_zatert.'''
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0
        R.vypolnit([N1], kont(d), CFG, mk_shagi(), log=tihij)
        pas = P.Pasport.otkryt(K.papka_tovara(d, N1), N1)
        glb0 = pas.zapis('gen')['vyhod']['glb_syroy']
        # прямо: шаг упал при новой попытке (результат не «прошла»)
        st = R.Sostoyanie(N1, kont(d), CFG, tihij)
        k = kont(d)
        st.dannye['gen'] = pas.zapis('gen')['dannye_sha']                                                    # как после _plan_shaga: вход тот же
        R._zapisat_rez(st, 'gen', K.ne_provereno('форма не получена: no_health'), 'новый-хеш', 0.0, CFG, k)
        pas = P.Pasport.otkryt(K.papka_tovara(d, N1), N1)
        z = pas.zapis('gen')
        assert z['status'] == 'proshla' and z['vyhod']['glb_syroy'] == glb0 and pas.vyhod_na_meste('gen')
        assert pas.zapis('forma') is not None and pas.gotov(), 'следующие шаги и итог не сняты'
        assert pas.d['ne_zatert'][0]['shag'] == 'gen' and 'no_health' in pas.d['ne_zatert'][0]['prichina'] and st.sokhraneno == ['gen']
        # а если прежний результат НЕ прошёл — новая попытка записывается как обычно
        st2 = R.Sostoyanie(N2, kont(d), CFG, tihij)
        R._zapisat_rez(st2, 'gen', K.ne_provereno('нет'), 'h1', 0.0, CFG, k)
        R._zapisat_rez(st2, 'gen', K.ne_provereno('опять нет'), 'h2', 0.0, CFG, k)
        assert P.Pasport.otkryt(K.papka_tovara(d, N2), N2).zapis('gen')['prichina'] == 'опять нет' and st2.sokhraneno == []


def test_versiya_iz_shagi_json_ostaetsya_v_dannyh_a_modul_net():
    """P2-1 (приёмка 99): правка одного модуля платного шага — пропуск; поднята `versiya` в shagi.json (результат шага изменился) — пересчёт.
    (В тестовой подмене версия шага — «ver» целиком; в бою она «versiya-из-shagi.json + sha модуля», поэтому подъём versiya меняет и хеш входа, и хеш данных.)"""
    import copy
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0
        R.vypolnit([N1], kont(d), CFG, mk_shagi(), log=tihij)
        assert CHISLO['gen'] == 1
        s = R.vypolnit([N1], kont(d), CFG, {**mk_shagi(), 'gen': (mk_shagi()['gen'][0], '2')}, log=tihij)           # изменился только модуль (его sha)
        assert CHISLO['gen'] == 1 and s['tovary'][N1]['schitano'] == []
        cfg2 = copy.deepcopy(CFG)
        cfg2['shagi']['gen']['versiya'] = '2'                                                                    # рычаг владельца кода: результат шага изменился
        s = R.vypolnit([N1], kont(d), cfg2, {**mk_shagi(), 'gen': (mk_shagi()['gen'][0], '2')}, log=tihij)
        assert CHISLO['gen'] == 2 and 'gen' in s['tovary'][N1]['schitano'], (s['tovary'][N1], CHISLO)
        assert s['tovary'][N1]['itog'] == 'gotovo'
    # в самой функции хеша: versiya из shagi.json входит в «данные», sha модуля — нет
    t = K.Tovar(N1, '/nonexistent', {})
    sh = {'vhod': [], 'popytka': [], 'versiya': '1'}
    assert R.vhod_shaga('gen', sh, '1-aaa', t, None, None, bez_koda=True) == R.vhod_shaga('gen', sh, '1-bbb', t, None, None, bez_koda=True)
    assert R.vhod_shaga('gen', sh, '1-aaa', t, None, None, bez_koda=True) != R.vhod_shaga('gen', {**sh, 'versiya': '2'}, '2-aaa', t, None, None, bez_koda=True)


def test_peredelka_gen_otkaz_ne_derzhit_staroe():
    """P2-2: переделка снимает запись gen; если новая gen не удалась — в паспорте gen НЕ «прошла» со старым файлом, итог не gotovo."""
    with remlab_tmp.tmpdir('konv-') as d:
        R.vypolnit([N1], kont(d), CFG, mk_shagi(), log=tihij)
        k = kont(d)
        st = R.Sostoyanie(N1, k, CFG, tihij)
        assert st.pas.gotov()
        st.dannye['gen'] = st.pas.zapis('gen')['dannye_sha']                                                        # как после _plan_shaga: вход тот же
        st.pas.snyat_posle('gen', CFG['poryadok'], vklyuchaya=True, prichina='переделка: zerno_plus1')               # как в петле переделки (vernut_na = gen)
        R._zapisat_rez(st, 'gen', K.ne_provereno('форма не получена: no_health'), 'новый-хеш', 0.0, CFG, k)
        pas = P.Pasport.otkryt(K.papka_tovara(d, N1), N1)
        assert pas.zapis('gen')['status'] == 'ne_provereno' and not pas.gotov() and st.sokhraneno == [] and not pas.d.get('ne_zatert')


def test_smena_vhoda_i_neudacha_ne_derzhit_staroe():
    """P2-3: вход сменился (другое фото), новая платная gen не удалась — прежний GLB от старого входа не остаётся «прошла»; итог не gotovo."""
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0
        R.vypolnit([N1], kont(d), CFG, mk_shagi(), log=tihij)
        s = R.vypolnit([N1], kont(d), CFG, mk_shagi(tekst='другое фото', ver='9', upadi_gen=True), log=tihij)
        pas = P.Pasport.otkryt(K.papka_tovara(d, N1), N1)
        assert pas.zapis('gen')['status'] == 'ne_provereno' and s['tovary'][N1]['itog'] != 'gotovo' and not pas.d.get('ne_zatert'), (pas.zapis('gen'), s['tovary'][N1])
        # а при том же входе (принудительный пересчёт, сменился модуль) неудача старое держит
        R.vypolnit([N2], kont(d), CFG, mk_shagi(), log=tihij)
        s = R.vypolnit([N2], kont(d, dop={'pereschet': True}), CFG, mk_shagi(upadi_gen=True, ver='2'), log=tihij)
        pas2 = P.Pasport.otkryt(K.papka_tovara(d, N2), N2)
        assert pas2.zapis('gen')['status'] == 'proshla' and pas2.d['ne_zatert'][0]['shag'] == 'gen' and 'gen' in s['tovary'][N2]['schitano']
        # вход gen сменился БЕЗ пересчёта прежних шагов (другой образ/обход/зерно): неудача записывается как есть, старый GLB не держим
        R.vypolnit([N3], kont(d), CFG, mk_shagi(), log=tihij)
        k = kont(d)
        st = R.Sostoyanie(N3, k, CFG, tihij)
        st.dannye['gen'] = 'другой-хеш-данных'
        R._zapisat_rez(st, 'gen', K.ne_provereno('форма не получена: no_health'), 'h', 0.0, CFG, k)
        pas3 = P.Pasport.otkryt(K.papka_tovara(d, N3), N3)
        assert pas3.zapis('gen')['status'] == 'ne_provereno' and st.sokhraneno == [] and not pas3.gotov()


def test_otkaz_ostanavlivaet_sleduyushchie():
    with remlab_tmp.tmpdir('konv-') as d:
        cfg = json.loads(json.dumps(CFG))
        cfg['poryadok'] = ['put', 'forma', 'gen']                                # отказ — до машинного шага
        cfg['shagi']['forma']['vhod'] = ['rgba']
        for k in CHISLO:
            CHISLO[k] = 0
        s = R.vypolnit([N1], kont(d), cfg, mk_shagi(otkaz_forma=True), log=tihij)
        p = P.Pasport.otkryt(K.papka_tovara(d, N1), N1)
        assert p.zapis('forma')['status'] == 'ne_proshla'
        assert p.zapis('gen')['status'] == 'ne_provereno' and 'не запускался' in p.zapis('gen')['prichina']
        assert CHISLO['gen'] == 0 and s['potracheno'] == 0, 'на отклонённую форму деньги не тратим'
        # ВТОРОЙ запуск той же командой (настоящий): отказ из паспорта держит следующие шаги — ни вызова, ни денег, ни записей (приёмка 90, P1-1)
        n = dict(CHISLO)
        s2 = R.vypolnit([N1], kont(d), cfg, mk_shagi(otkaz_forma=True), log=tihij)
        assert CHISLO == n and CHISLO['gen'] == 0, 'второй запуск не зовёт gen'
        assert s2['tovary'][N1]['schitano'] == [] and s2['potracheno_zapusk'] == 0, s2['tovary'][N1]
        assert P.Pasport.otkryt(K.papka_tovara(d, N1), N1).zapis('forma')['status'] == 'ne_proshla'
        # и третий, когда форму починили (другая версия шага): считается forma, затем gen
        s3 = R.vypolnit([N1], kont(d), cfg, {**mk_shagi(), 'forma': (mk_shagi()['forma'][0], '2')}, log=tihij)
        assert s3['tovary'][N1]['schitano'] == ['forma', 'gen'] and CHISLO['gen'] == 1, s3['tovary'][N1]


def test_brakuet_tolko_chelovek_otkaz_formy_pometka_tovar_idyot_dalshe():
    """Владелец TG 3780–3788: с шага `pometka_vmesto_braka_s` отказ проверки — пометка, товар не останавливается, итог не «не готово»."""
    with remlab_tmp.tmpdir('konv-') as d:
        cfg = json.loads(json.dumps(CFG))
        cfg['poryadok'] = ['put', 'forma', 'gen']
        cfg['shagi']['forma']['vhod'] = ['rgba']
        cfg['pometka_vmesto_braka_s'] = 'forma'
        for k in CHISLO:
            CHISLO[k] = 0
        R.vypolnit([N1], kont(d), cfg, mk_shagi(otkaz_forma=True), log=tihij)
        p = P.Pasport.otkryt(K.papka_tovara(d, N1), N1)
        z = p.zapis('forma')
        assert z['status'] == 'ne_proshla' and z['prichina'] == 'наклон 13°' and K.na_proverke(z), z
        assert z['chisla']['pometka_koda'] is True and z['chisla']['polosa'] == 'glazom' and z['chisla']['polosa_koda'] is None
        assert CHISLO['gen'] == 1 and p.zapis('gen')['status'] == 'proshla', 'пометка не останавливает товар'
        assert p.d['itog']['status'] != 'ne_gotovo', p.d['itog']
        n = dict(CHISLO)                                                         # второй запуск: запись из паспорта тоже не держит следующие
        s2 = R.vypolnit([N1], kont(d), cfg, mk_shagi(otkaz_forma=True), log=tihij)
        assert CHISLO == n and s2['potracheno_zapusk'] == 0


def test_brakuet_tolko_chelovek_novoj_platnoj_popytki_net():
    """Дефект по проверке программы — пометка; новую генерацию программа сама не заказывает (директор 21.12 11:08, ❓9 — нет)."""
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0
        vyzvan = []
        s = R.vypolnit([N1], kont(d), {**CFG, 'pometka_vmesto_braka_s': 'forma'},
                       {**shagi_peredelki(), '_povtor': lambda pas, k: vyzvan.append(1) or reshit_zerno(pas, k)}, log=tihij)
        p = P.Pasport.otkryt(K.papka_tovara(d, N1), N1)
        assert vyzvan == [] and p.d['popytki'] == [] and CHISLO == {'put': 1, 'gen': 1, 'forma': 1}, (CHISLO, p.d['popytki'])
        assert K.na_proverke(p.zapis('forma')) and s['tovary'][N1]['itog'] != 'ne_gotovo'
        # без ключа — как было: брак, переделка за деньги
        with remlab_tmp.tmpdir('konv-') as d2:
            for k in CHISLO:
                CHISLO[k] = 0
            R.vypolnit([N1], kont(d2), CFG, {**shagi_peredelki(), '_povtor': reshit_zerno}, log=tihij)
            assert CHISLO['gen'] == 2


def test_otkaz_put_ne_puskaet_gen_na_povtore():
    """put → ne_proshla, но rgba отдан: повтор не должен вызвать генерацию на Salad."""
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0

        def put_otkaz(t, k):
            CHISLO['put'] += 1
            return K.Rezultat('ne_proshla', prichina='нет ракурса', vyhod={'rgba': _zap(t.novyj_put('rgba'), 'x')})
        podmena = {**mk_shagi(), 'put': (put_otkaz, '1')}
        R.vypolnit([N1], kont(d), CFG, podmena, log=tihij)
        R.vypolnit([N1], kont(d), CFG, podmena, log=tihij)
        s = R.vypolnit([N1], kont(d), CFG, podmena, log=tihij)
        assert CHISLO == {'put': 1, 'gen': 0, 'forma': 0}, CHISLO
        assert s['tovary'][N1]['schitano'] == [] and s['tovary'][N1]['itog'] == 'ne_gotovo'


def test_shag_chitaet_tolko_obyavlennoe():
    with remlab_tmp.tmpdir('konv-') as d:
        def forma_lezet(t, k):
            t.fayl('rgba')                                                       # forma объявила только glb_syroy
            return K.Rezultat('proshla')
        R.vypolnit([N1], kont(d), CFG, {**mk_shagi(), 'forma': (forma_lezet, '1')}, log=tihij)
        z = P.Pasport.otkryt(K.papka_tovara(d, N1), N1).zapis('forma')
        assert z['status'] == 'ne_provereno' and 'vhod' in z['prichina'], z
    t = K.Tovar(N1, '/x', {'rgba': '/x/rgba.png'}, razresheno=frozenset({'glb_syroy'}))
    assert raises(K.KontraktError, t.fayl, 'rgba')
    assert raises(K.NetFayla, t.fayl, 'glb_syroy')


def shagi_peredelki(zerno_nuzhno=1, raznye=False):
    """forma отказывает, пока в параметрах попытки нет gen.zerno ≥ нужного; gen пишет зерно в свой выход (форма от него зависит)."""
    p = mk_shagi()

    def gen(t, k):
        CHISLO['gen'] += 1
        z = (t.popytka or {}).get('seed_formy_plus', 0)
        return K.Rezultat('proshla', vyhod={'glb_syroy': _zap(t.novyj_put('glb_syroy'), f'glb:zerno{z}')}, dollary=0.05, pasport={'gen': {'seed': 42 + z}})

    def forma(t, k):
        CHISLO['forma'] += 1
        z = (t.popytka or {}).get('seed_formy_plus', 0)
        if z < zerno_nuzhno:
            return K.Rezultat('ne_proshla', prichina=('дыра', 'наклон', 'перекос')[z % 3] if raznye else 'дыра')
        return K.Rezultat('proshla', vyhod={'glb': _zap(t.novyj_put('glb'), f'итог:zerno{z}')})
    return {**p, 'gen': (gen, '1'), 'forma': (forma, '1')}


def zerno_sled(pas):
    return max([p.get('parametry', {}).get('seed_formy_plus', 0) for p in pas['popytki']] + [0]) + 1


def reshenie(pas, vernut_na, parametry, prichina='x', rychag='zerno_formy', generaciya=True, tip='popytka'):
    """Подставной ответ `povtor.reshit` (поля `Reshenie.to_dict()`): код отказа — текст отказа шага, `popytka_tekst` — как пишет povtor."""
    z = next((z for z in pas['shagi'] if z['status'] == 'ne_proshla'), {'imya': 'forma', 'prichina': '?'})
    return {'reshenie': tip, 'kod': z['prichina'], 'shag_otkaza': z['imya'], 'prichina': prichina, 'rychag': rychag, 'shag_vozvrata': vernut_na, 'parametry': parametry,
            'popytka_tekst': f'shag={z["imya"]}; kod={z["prichina"]}; rychag={rychag}; gen={int(generaciya)}; usd=0.00 — {prichina}', 'schitaetsya_generaciej': generaciya, 'stoimost_ocenka': 0.0}


def reshit_zerno(pas, kontekst):
    """Подставной povtor: дыра → зерно +1 (возврат на gen, это генерация). Параметры — плоский накопительный словарь, как у настоящего."""
    zerno = zerno_sled(pas)
    return reshenie(pas, 'gen', {'rychag': 'zerno_formy', 'seed_formy_plus': zerno}, f'дыра → зерно +{zerno}')


def test_peredelka_forma_potom_gotovo():
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0
        podmena = {**shagi_peredelki(), '_povtor': reshit_zerno}
        s = R.vypolnit([N1], kont(d), CFG, podmena, log=tihij)
        z = s['tovary'][N1]
        assert z['itog'] == 'gotovo' and z['popytok'] == 1, z
        p = P.Pasport.otkryt(K.papka_tovara(d, N1), N1)
        assert p.d['popytki'][0]['parametry'] == {'rychag': 'zerno_formy', 'seed_formy_plus': 1} and p.d['popytki'][0]['generaciya'] is True and p.d['popytki'][0]['prichina'].startswith('shag=forma; kod=дыра; rychag=zerno_formy'), p.d['popytki'][0]
        assert CHISLO == {'put': 1, 'gen': 2, 'forma': 2}, 'put не повторяли, gen и forma — дважды'
        assert abs(p.d['dollary_vsego'] - 0.1) < 1e-9 and p.d['gen']['seed'] == 43
        # повтор той же команды — 0: параметры попытки взяты из паспорта, хеши сходятся
        n = dict(CHISLO)
        s2 = R.vypolnit([N1], kont(d), CFG, podmena, log=tihij)
        assert CHISLO == n and s2['tovary'][N1]['schitano'] == [] and s2['tovary'][N1]['itog'] == 'gotovo', (s2['tovary'][N1], CHISLO)


def test_peredelka_kotoroj_net_v_pachke_ne_zatiraet_brak():
    """TG 2671 (13.12): пачка готовых файлов нового seed не имеет — переделка снимала шаги, `gen` отвечал «нет файла», брак формы превращался в «не проверено»."""
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0
        sprosili = []

        def net(nomer, parametry, rychag):
            sprosili.append((nomer, parametry['seed_formy_plus'], rychag))
            return 'нет seed 43 в пачке'
        kt = kont(d)
        kt.dop = {**(kt.dop or {}), 'peredelka_dostupna': net}
        z = R.vypolnit([N1], kt, CFG, {**shagi_peredelki(), '_povtor': reshit_zerno}, log=tihij)['tovary'][N1]
        p = P.Pasport.otkryt(K.papka_tovara(d, N1), N1)
        st = {s['imya']: s['status'] for s in p.d['shagi']}
        assert st['gen'] == 'proshla' and st['forma'] == 'ne_proshla', st
        assert CHISLO['gen'] == 1 and p.d['popytki'] == [] and sprosili == [(N1, 1, 'zerno_formy')], (CHISLO, sprosili)
        assert z['itog'] == 'ne_gotovo' and 'нет seed 43 в пачке' in p.d['itog']['prichina'] and p.d['itog']['ne_godem'] is False, p.d['itog']


def shagi_bez_mashiny(dollary=0.0, zerno_nuzhno=1):
    """Как shagi_peredelki, но gen переделки не считается: машину/диск не дали («ждёт ресурса»)."""
    p = shagi_peredelki(zerno_nuzhno)
    gen = p['gen'][0]

    def gen_bez(t, k):
        if t.popytka:
            return K.ne_provereno('ждёт ресурса: диск 14.9 ГБ', dollary=dollary)
        return gen(t, k)
    return {**p, 'gen': (gen_bez, '1')}


@pytest.mark.parametrize('srazu', [False, True], ids=['брак с прошлого запуска', 'брак и переделка в одном запуске'])
@pytest.mark.parametrize('dollary', [0.0, 0.05], ids=['бесплатно', 'платно'])
def test_nesostoyavshayasya_peredelka_ne_stiraet_model(srazu, dollary):
    """Директор 15.12 (пуф 138496): переделка без машины оставляла товар без модели. Прежняя модель и её брак остаются; следующий запуск переделывает."""
    with remlab_tmp.tmpdir('konv-') as d:
        podmena = {**shagi_bez_mashiny(dollary), '_povtor': reshit_zerno}
        if not srazu:
            kt = kont(d)
            kt.dop = {**(kt.dop or {}), 'peredelka': False}
            R.vypolnit([N1], kt, CFG, podmena, log=tihij)
        z = R.vypolnit([N1], kont(d), CFG, podmena, log=tihij)['tovary'][N1]
        papka = K.papka_tovara(d, N1)
        p = P.Pasport.otkryt(papka, N1)
        st = {s['imya']: s['status'] for s in p.d['shagi']}
        assert st['gen'] == 'proshla' and st['forma'] == 'ne_proshla' and p.vyhod_na_meste('gen'), (st, z)
        assert z['itog'] == 'ne_gotovo' and 'переделка не состоялась' in z['prichina'] and 'ждёт ресурса' in z['prichina'], z
        assert p.d['popytki'] == [] and abs(p.d['dollary_vsego'] - 0.05 - dollary) < 1e-9 and not os.path.exists(os.path.join(papka, 'prezhnyaya')), p.d
        assert len(p.d.get('istoriya') or []) == (1 if dollary else 0), 'платная попытка остаётся в истории, бесплатной — не было'
        assert PV.peredelok(p.d) == 0, 'сбой машины — не переделка: в счёт трёх не идёт'
        z = R.vypolnit([N1], kont(d), CFG, {**shagi_peredelki(), '_povtor': reshit_zerno}, log=tihij)['tovary'][N1]
        assert z['itog'] == 'gotovo', z


def test_peredelka_bez_verdikta_ne_derzhit_staroe_pri_novom_foto_i_novoj_modeli():
    with remlab_tmp.tmpdir('konv-') as d:
        kt = kont(d)
        kt.dop = {**(kt.dop or {}), 'peredelka': False}
        R.vypolnit([N1], kt, CFG, shagi_peredelki(), log=tihij)
        p = P.Pasport.otkryt(K.papka_tovara(d, N1), N1)
        staryj = copy.deepcopy(p.d)
        p.d['popytki'] = [{'nomer': 1, 'prichina': 'x', 'parametry': {'seed_formy_plus': 1}}]
        p.d['shagi'] = [z for z in p.d['shagi'] if z['imya'] == 'put']
        assert p.peredelka_bez_verdikta(staryj).startswith('переделка не состоялась')
        p.d['vhod'] = {**p.d['vhod'], 'foto': ['другое']}
        assert p.peredelka_bez_verdikta(staryj) == ''
        p.d = copy.deepcopy(staryj)
        p.d['popytki'] = [{'nomer': 1, 'prichina': 'x', 'parametry': {'seed_formy_plus': 1}}]
        next(z for z in p.d['shagi'] if z['imya'] == 'gen')['vyhod']['glb_syroy'][1] = 'novaya'
        assert p.peredelka_bez_verdikta(staryj) == ''


def test_istoriya_schitaet_peredelku_a_nesostoyavshuyusya_net():
    z = {'popytki': [{'nomer': 1, 'prichina': 'shag=forma; kod=x; rychag=zerno_plus1; gen=1; otkaz=1; usd=0.05 — x'}]}
    assert PV.peredelok({'istoriya': [z]}) == 1 and PV.peredelok({'istoriya': [{**z, 'poterya': P.NE_SOSTOYALAS + ' — gen: ждёт ресурса'}]}) == 0
    assert PV.peredelok({'istoriya': [{**z, 'poterya': 'сбой шага cvet'}]}) == 1


def _slepok_papki(papka):
    return {os.path.relpath(os.path.join(koren, f), papka): K.sha_fayla(os.path.join(koren, f)) for koren, _, fayly in os.walk(papka) for f in fayly}


@pytest.mark.parametrize('huzhe', [{'tekst': 'другое фото', 'ver': '9'}, {'ver': '9'}], ids=['сменился вход', 'сменился код'])
def test_suho_ne_trogaet_pasport_i_fayly(huzhe):
    """Директор 15.12: сухой прогон к2 записал паспорт и снял glb. С паспортом на месте --suho не меняет в папке товара ни байта."""
    with remlab_tmp.tmpdir('konv-') as d:
        R.vypolnit([N1], kont(d), CFG, mk_shagi(), log=tihij)
        papka = K.papka_tovara(d, N1)
        bylo = _slepok_papki(papka)
        for k in CHISLO:
            CHISLO[k] = 0
        for dop in ({}, {'pereschet': True}):
            s = R.vypolnit([N1], kont(d, suho=True, dop=dict(dop)), CFG, mk_shagi(**huzhe), log=tihij)
            assert _slepok_papki(papka) == bylo, sorted(set(_slepok_papki(papka).items()) ^ set(bylo.items()))
        assert not any(CHISLO.values()), 'в --suho по существующему паспорту шаги не вызываются'
        assert s['tovary'][N1]['schitano'], 'что пересчиталось бы — в сводке видно'


def test_pasport_izmenivshijsya_na_diske_ne_perezapisyvaetsya():
    """15.12: старая копия, загруженная до ожидания, легла поверх свежих паспортов трёх товаров."""
    with remlab_tmp.tmpdir('konv-') as d:
        R.vypolnit([N1], kont(d), CFG, mk_shagi(), log=tihij)
        papka = K.papka_tovara(d, N1)
        staryj, svezhij = P.Pasport.otkryt(papka, N1), P.Pasport.otkryt(papka, N1)
        svezhij.d['popytki'].append({'prichina': 'чужая свежая запись'})
        svezhij.zapisat()
        svezhij.zapisat()                                                         # своя же запись — не «чужая»
        bylo = K.sha_fayla(svezhij.put)
        with pytest.raises(P.PasportIzmenyon, match='изменился на диске'):
            staryj.zapisat()
        assert K.sha_fayla(svezhij.put) == bylo and os.path.isfile(f'{staryj.put}.ne-zapisan-{os.getpid()}')
        assert staryj.vernut_godnuyu(staryj.d) is None and K.sha_fayla(svezhij.put) == bylo


def test_zanyatyj_tovar_ne_schitaetsya_i_ne_pishetsya():
    with remlab_tmp.tmpdir('konv-') as d:
        R.vypolnit([N1], kont(d), CFG, mk_shagi(), log=tihij)
        papka = K.papka_tovara(d, N1)
        bylo = _slepok_papki(papka)
        os.makedirs(os.path.dirname(ZM.put_zamka_tovara(papka)), exist_ok=True)
        fd = os.open(ZM.put_zamka_tovara(papka), os.O_RDWR | os.O_CREAT, 0o644)      # отдельное открытие = «другой процесс»
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            for k in CHISLO:
                CHISLO[k] = 0
            s = R.vypolnit([N1, N2], kont(d), CFG, mk_shagi(tekst='новое', ver='9'), log=tihij)
            assert 'другой прогон' in s['tovary'][N1]['prichina'] and s['tovary'][N1]['itog'] == 'ne_provereno' and not s['tovary'][N1]['schitano']
            assert _slepok_papki(papka) == bylo and s['tovary'][N2]['itog'] == 'gotovo', s['tovary']
        finally:
            os.close(fd)
        assert not [p for p in ZM._tovary if p.startswith(os.path.realpath(d))], 'замки пачки отпущены'
        assert R.vypolnit([N1], kont(d), CFG, mk_shagi(tekst='новое', ver='9'), log=tihij)['tovary'][N1]['schitano'], 'замок снят — считаем'


def test_pasport_perepisali_vo_vremya_pachki():
    """Чужой процесс переписал паспорт, пока шёл прогон: его версия остаётся, наша — рядом, остальные товары досчитываются."""
    with remlab_tmp.tmpdir('konv-') as d:
        R.vypolnit([N1, N2], kont(d), CFG, mk_shagi(), log=tihij)
        put = os.path.join(K.papka_tovara(d, N1), P.IMYA_FAYLA_PASPORTA)
        chuzhoj = {}

        def put_s_podmenoj(t, k):
            if t.nomer == N1 and not chuzhoj:
                with open(put, 'a', encoding='utf-8') as f:
                    f.write('\n')
                chuzhoj['sha'] = K.sha_fayla(put)
            return mk_shagi(tekst='новое')['put'][0](t, k)
        s = R.vypolnit([N1, N2], kont(d), CFG, {**mk_shagi(tekst='новое'), 'put': (put_s_podmenoj, '9')}, log=tihij)
        assert chuzhoj and K.sha_fayla(put) == chuzhoj['sha'], 'чужая версия не затёрта'
        assert 'изменился на диске' in s['tovary'][N1]['prichina'] and os.path.isfile(f'{put}.ne-zapisan-{os.getpid()}')
        assert s['tovary'][N2]['itog'] == 'gotovo' and not [p for p in ZM._tovary if p.startswith(os.path.realpath(d))], s['tovary'][N2]


def test_dorogi_obyavlennye_i_probnyj_pasport():
    from tools.scout.konveyer import dorogi as DG
    probnyj = {'put': {'put': 'odno'}, 'shagi': [{'imya': 'put', 'status': 'proshla'},
                                                 {'imya': 'gen', 'status': 'ne_provereno', 'prichina': 'нужна машина (--suho): шаг не вызывался'}]}
    s = DG.stroka(DG.dorogi([probnyj], obyavleny=['odno', 'kod']))
    assert 'ОБОРВАНА' not in s and 'несколько фото — N/A: конвейер берёт одно фото' in s and 'одно фото — товаров не было' in s, s
    assert 'несколько фото — товаров не было' in DG.stroka(DG.dorogi([probnyj])), 'дороги не объявлены — как было'


def _na_proverke(status):
    """Паспорт товара, где модель есть, а брака нет: форма «решить глазом» (15.12: 8 товаров к1) — `status` записи формы."""
    z = {'imya': 'forma', 'status': status, 'prichina': 'решить глазом', 'chisla': {'polosa': 'glazom'}}
    return [{'imya': 'put', 'status': 'proshla'}, {'imya': 'gen', 'status': 'proshla', 'vyhod': {'glb_syroy': ['m.glb', 'a' * 64]}}, z]


def _peredelka_na(novye, popytki=1, bylo='ne_provereno'):
    p = P.Pasport.__new__(P.Pasport)
    staryj = {'shagi': _na_proverke(bylo), 'popytki': [], 'vhod': {'foto': 'f'}, 'itog': {'status': 'ne_provereno'}}
    p.d = {'shagi': novye, 'popytki': [{'parametry': {'put': 'mv'}}] * popytki, 'vhod': {'foto': 'f'}}
    return p.peredelka_bez_verdikta(staryj)


@pytest.mark.parametrize('bylo', ['ne_provereno', 'ne_proshla'])
def test_bez_braka_prezhnyaya_model_derzhitsya_poka_net_novoj(bylo):
    np = lambda i, pr: {'imya': i, 'status': 'ne_provereno', 'prichina': pr}  # noqa: E731
    pusto = [np('put', 'позы не посчитаны, mv невозможен'), np('gen', 'не запускался'), np('forma', 'не запускался')]
    assert 'переделка не состоялась — put: позы' in _peredelka_na(pusto, bylo=bylo)
    assert 'переделка не состоялась' in _peredelka_na(pusto, popytki=0, bylo=bylo), 'перепроход без переделки модель тоже не стирает'
    brak = [{'imya': 'put', 'status': 'ne_proshla', 'prichina': 'это комплект'}]
    assert _peredelka_na(brak, popytki=0, bylo=bylo) == '', 'свежий брак без переделки главнее'
    assert _peredelka_na([{'imya': 'gen', 'status': 'ne_primenyaetsya', 'prichina': 'ковёр'}], bylo=bylo) == ''
    ta_zhe = _na_proverke(bylo)[:2]
    assert 'переделка не состоялась' in _peredelka_na(ta_zhe + [np('forma', 'ждёт ресурса: диск')], bylo=bylo), 'оспоренный шаг не отработал'
    assert _peredelka_na(ta_zhe + [{'imya': 'forma', 'status': 'proshla'}], bylo=bylo) == '', 'отработал заново — свежий вердикт'
    assert _peredelka_na(_na_proverke('ne_provereno'), bylo=bylo) == '', 'снова «решить глазом» — тоже вердикт'


@pytest.mark.parametrize('dollary', [0.0, 0.05], ids=['бесплатно', 'платно'])
def test_na_proverke_neudachnaya_peredelka_vozvrashchaet_model(dollary):
    """Живой ход: форма «решить глазом», следующий перепроход пересчитывает put/gen и машину не получает — модель и вердикт остаются на месте."""
    def put_nov(t, k):
        return K.ne_provereno('позы не посчитаны, mv невозможен', dollary=dollary)
    with remlab_tmp.tmpdir('konv-') as d:
        R.vypolnit([N1], kont(d), CFG, mk_shagi(), log=tihij)
        papka = K.papka_tovara(d, N1)
        p = P.Pasport.otkryt(papka, N1)
        next(z for z in p.d['shagi'] if z['imya'] == 'forma').update(status='ne_provereno', prichina='решить глазом', chisla={'polosa': 'glazom'}, vyhod={})
        p.zapisat_itog(CFG['obyazatelnye'])
        bylo = {z['imya']: z['status'] for z in p.d['shagi']}
        z = R.vypolnit([N1], kont(d), CFG, {**mk_shagi(), 'put': (put_nov, '9')}, log=tihij)['tovary'][N1]
        p = P.Pasport.otkryt(papka, N1)
        assert {z['imya']: z['status'] for z in p.d['shagi']} == bylo and p.vyhod_na_meste('gen'), (z, p.d['shagi'])
        assert 'переделка не состоялась' in z['prichina'], z


def test_peredelka_hesh_vhoda_s_parametrami():
    t1, t2, t3 = K.Tovar(N1, '/x', {}), K.Tovar(N1, '/x', {}, popytka={'seed_formy_plus': 1}), K.Tovar(N1, '/x', {}, popytka={'foto_glavnoe': 2})
    t0 = K.Tovar(N1, '/x', {}, popytka={'seed_formy_plus': 0, 'povorot_kodom': None, 'luchshee_iz_dvuh_po_merke': True})
    k = K.Kontekst('/p')
    sh = CFG['shagi']['gen']
    assert R.vhod_shaga('gen', sh, '1', t1, None, k) != R.vhod_shaga('gen', sh, '1', t2, None, k), 'параметры gen меняют хеш gen'
    assert R.vhod_shaga('gen', sh, '1', t1, None, k) == R.vhod_shaga('gen', sh, '1', t0, None, k), 'пустые значения и чужие ключи хеш не меняют'
    assert R.vhod_shaga('forma', CFG['shagi']['forma'], '1', t1, None, k) == R.vhod_shaga('forma', CFG['shagi']['forma'], '1', t2, None, k), 'зерно не входит в хеш формы'
    assert R.vhod_shaga('put', CFG['shagi']['put'], '1', t1, None, k) == R.vhod_shaga('put', CFG['shagi']['put'], '1', t2, None, k), 'а хеш put — нет (зерна у него нет)'
    assert R.vhod_shaga('put', CFG['shagi']['put'], '1', t1, None, k) != R.vhod_shaga('put', CFG['shagi']['put'], '1', t3, None, k)


def test_peredelka_ne_godem_i_limity():
    with remlab_tmp.tmpdir('konv-') as d:
        # povtor молчит → «не годен» с причиной, не зацикливается
        for k in CHISLO:
            CHISLO[k] = 0
        s = R.vypolnit([N1], kont(d), CFG, {**shagi_peredelki(zerno_nuzhno=9), '_povtor': lambda pas, k: None}, log=tihij)
        z = s['tovary'][N1]
        assert z['itog'] == 'ne_gotovo' and z['prichina'].startswith('не годен') and 'дыра' in z['prichina'], z
        assert P.Pasport.otkryt(K.papka_tovara(d, N1), N1).d['itog']['ne_godem'] is True
    with remlab_tmp.tmpdir('konv-') as d:
        # лимит генераций 3 (первая + 2 переделки): povtor всегда предлагает новое зерно, run.py останавливает сам
        for k in CHISLO:
            CHISLO[k] = 0
        s = R.vypolnit([N1], kont(d), CFG, {**shagi_peredelki(zerno_nuzhno=9, raznye=True), '_povtor': reshit_zerno}, log=tihij)
        assert CHISLO['gen'] == 3 and s['tovary'][N1]['popytok'] == 2 and 'генераций' in s['tovary'][N1]['prichina'], (CHISLO, s['tovary'][N1])
        n = dict(CHISLO)
        R.vypolnit([N1], kont(d), CFG, {**shagi_peredelki(zerno_nuzhno=9, raznye=True), '_povtor': reshit_zerno}, log=tihij)
        assert CHISLO == n, 'повтор команды после «не годен» стоит 0'
    with remlab_tmp.tmpdir('konv-') as d:
        # денежных пределов на товар нет (TG 6234): старые ключи dop не действуют, переделки останавливает счётчик генераций
        for k in CHISLO:
            CHISLO[k] = 0
        s = R.vypolnit([N1], K.Kontekst(d, versiya_koda='t', dop={'limit_tovar_dollary': 0.01, 'peredelka_potolok': 0.01}), CFG,
                       {**shagi_peredelki(zerno_nuzhno=9, raznye=True), '_povtor': reshit_zerno}, log=tihij)
        assert CHISLO['gen'] == 3 and 'генераций' in s['tovary'][N1]['prichina'], (CHISLO, s['tovary'][N1])
    with remlab_tmp.tmpdir('konv-') as d:
        # povtor предлагает то же самое дважды / сбой povtor / неизвестный шаг
        for k in CHISLO:
            CHISLO[k] = 0
        odno = lambda pas, k: reshenie(pas, 'gen', {'seed_formy_plus': 1}, 'то же', generaciya=False)  # noqa: E731
        s = R.vypolnit([N1], K.Kontekst(d, versiya_koda='t', dop={'limit_generacij': 9}), CFG, {**shagi_peredelki(zerno_nuzhno=9, raznye=True), '_povtor': odno}, log=tihij)
        assert CHISLO['gen'] == 2 and 'то же самое' in s['tovary'][N1]['prichina'], (CHISLO, s['tovary'][N1])
        def lomaetsya(pas, k):
            raise RuntimeError('словарь причин')
        s = R.vypolnit([N2], kont(d), CFG, {**shagi_peredelki(zerno_nuzhno=9), '_povtor': lomaetsya}, log=tihij)
        assert 'RuntimeError' in s['tovary'][N2]['prichina'] and s['tovarov'] == 1
        plohoj = lambda pas, k: reshenie(pas, 'net-takogo', {'seed_formy_plus': 1})  # noqa: E731
        s = R.vypolnit([N3], kont(d), CFG, {**shagi_peredelki(zerno_nuzhno=9), '_povtor': plohoj}, log=tihij)
        assert 'неизвестный шаг' in s['tovary'][N3]['prichina']


def test_peredelka_na_shag_kotorogo_net_v_poryadke_ne_ne_goden():
    """13.12 (к1-gen, порядок без put): povtor вернул put (рычаг «другое фото») — это не «неизвестный шаг» и не «не годен»: переделку не пробовали → ne_godem = false, причина словами.
    Шаг, которого не знает и сам povtor, остаётся ошибкой с прежним текстом."""
    import types
    pas = types.SimpleNamespace(d={'popytki': [], 'shagi': [{'imya': 'forma', 'status': 'ne_proshla', 'prichina': 'dyra: провал'}]})
    kt = K.Kontekst('x', versiya_koda='t', dop={})
    cfg = {**CFG, 'poryadok': ['gen', 'forma']}
    otkaz = {'imya': 'forma', 'status': 'ne_proshla'}
    r, pochemu, okonchatelno = R.reshenie_o_peredelke(pas, kt, lambda p, k: reshenie(p, 'put', {'rychag': 'drugoe_foto'}, 'дыра → другое фото', rychag='drugoe_foto'), otkaz, cfg)
    assert r is None and okonchatelno is False and 'нет' in pochemu and "'put'" in pochemu and 'gen, forma' in pochemu and 'неизвестный' not in pochemu, pochemu
    r, pochemu, okonchatelno = R.reshenie_o_peredelke(pas, kt, lambda p, k: reshenie(p, 'net-takogo', {'rychag': 'x'}), otkaz, cfg)
    assert r is None and okonchatelno is True and 'неизвестный шаг' in pochemu, pochemu
    r, pochemu, okonchatelno = R.reshenie_o_peredelke(pas, kt, lambda p, k: reshenie(p, 'put', {'rychag': 'drugoe_foto'}), otkaz, CFG)
    assert r is not None and r['vernut_na'] == 'put', 'в порядке с put переделка идёт как раньше'


def test_tot_zhe_otkaz_dvazhdy_stop():
    """Приёмка 93 P1: зерно меняется, отказ тот же («дыра») → генераций 2, а не 3; причина и отказ {shag, kod} записаны в паспорт."""
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0
        s = R.vypolnit([N1], kont(d), CFG, {**shagi_peredelki(zerno_nuzhno=9), '_povtor': reshit_zerno}, log=tihij)
        z = s['tovary'][N1]
        assert CHISLO['gen'] == 2 and z['popytok'] == 1 and 'тот же отказ дважды' in z['prichina'] and z['prichina'].startswith('не годен'), (CHISLO, z)
        p = P.Pasport.otkryt(K.papka_tovara(d, N1), N1)
        assert p.d['popytki'][0]['otkaz'] == {'shag': 'forma', 'kod': 'дыра', 'rychag': 'zerno_formy'}, p.d['popytki']


def reshit_cheredovanie_rychagov(pas, kontekst):
    """Тот же отказ («дыра»), но рычаги чередуются: зерно формы → другое фото → зерно формы …"""
    zerno = zerno_sled(pas)
    rychag = ('zerno_formy', 'drugoe_foto')[len(pas['popytki']) % 2]
    return reshenie(pas, 'gen', {'rychag': rychag, 'seed_formy_plus': zerno}, f'дыра → {rychag}', rychag=rychag)


def test_stop_otkaza_po_rychagu_umolchanie_otpechatok():
    """Приёмка 95: умолчание dop.otkaz_dvazhdy = 'otpechatok' — стоп при том же шаге + коде + РЫЧАГЕ; другой рычаг на тот же код — цепочка идёт;
    'kod' — грубее (любой рычаг, одна переделка на код); 'net' — run.py по отказу не останавливает (остаётся отпечаток повтора и лимит 3 генераций)."""
    for rezhim, gen_ozhid, tekst in ((None, 3, 'генераций'), ('otpechatok', 3, 'генераций'), ('kod', 2, 'тот же отказ дважды'), ('net', 3, 'генераций')):
        with remlab_tmp.tmpdir('konv-') as d:
            for k in CHISLO:
                CHISLO[k] = 0
            dop = {} if rezhim is None else {'otkaz_dvazhdy': rezhim}
            s = R.vypolnit([N1], K.Kontekst(d, versiya_koda='t', dop=dop), CFG, {**shagi_peredelki(zerno_nuzhno=9), '_povtor': reshit_cheredovanie_rychagov}, log=tihij)
            assert CHISLO['gen'] == gen_ozhid and tekst in s['tovary'][N1]['prichina'], (rezhim, CHISLO, s['tovary'][N1])
    with remlab_tmp.tmpdir('konv-') as d:
        # тот же рычаг при том же коде — стоп по умолчанию, при 'net' — нет
        for k in CHISLO:
            CHISLO[k] = 0
        s = R.vypolnit([N1], K.Kontekst(d, versiya_koda='t', dop={'otkaz_dvazhdy': 'net'}), CFG, {**shagi_peredelki(zerno_nuzhno=9), '_povtor': reshit_zerno}, log=tihij)
        assert CHISLO['gen'] == 3 and 'тот же отказ' not in s['tovary'][N1]['prichina'], (CHISLO, s['tovary'][N1])


def test_generaciya_i_dengi_reshaet_run():
    """Приёмка 93 P2: «generaciya» — по порядку шагов, а не со слов reshit; деньги — с ценой следующего прохода; возврат позже отказа — отказ."""
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0
        vret_na_gen = lambda pas, k: reshenie(pas, 'gen', {'seed_formy_plus': zerno_sled(pas)}, 'зерно', generaciya=False)  # noqa: E731
        R.vypolnit([N1], kont(d), CFG, {**shagi_peredelki(zerno_nuzhno=9, raznye=True), '_povtor': vret_na_gen}, log=tihij)
        p = P.Pasport.otkryt(K.papka_tovara(d, N1), N1)
        assert p.d['popytki'][0]['generaciya'] is True, 'возврат на gen — генерация, хотя reshit сказал False'
        assert CHISLO['gen'] == 3, 'и лимит 3 генерации теперь держится'
    with remlab_tmp.tmpdir('konv-') as d:
        # возврат на forma (после gen) — не генерация, gen не платим
        for k in CHISLO:
            CHISLO[k] = 0
        na_formu = lambda pas, k: reshenie(pas, 'forma', {'povorot_kodom': len(pas['popytki']) + 1}, 'другая проверка', rychag='povorot', generaciya=True)  # noqa: E731
        R.vypolnit([N1], kont(d), CFG, {**shagi_peredelki(zerno_nuzhno=9, raznye=True), '_povtor': na_formu}, log=tihij)
        p = P.Pasport.otkryt(K.papka_tovara(d, N1), N1)
        assert all(x['generaciya'] is False for x in p.d['popytki'] if 'parametry' in x) and CHISLO['gen'] == 1, (CHISLO, p.d['popytki'])
    with remlab_tmp.tmpdir('konv-') as d:
        # возврат позже шага-отказа
        podmena = shagi_peredelki()
        podmena['gen'] = (lambda t, k: K.Rezultat('ne_proshla', prichina='нет машины в группе'), '1')
        pozzhe = lambda pas, k: reshenie(pas, 'forma', {'povorot_kodom': 1})  # noqa: E731
        s = R.vypolnit([N1], kont(d), CFG, {**podmena, '_povtor': pozzhe}, log=tihij)
        assert 'позже отказа' in s['tovary'][N1]['prichina'], s['tovary'][N1]


def test_peredelka_bez_denezhnogo_stopa_i_v_suho():
    with remlab_tmp.tmpdir('konv-') as d:
        # в папке уже потрачено 100 долл. (паспорт другого товара) — переделка всё равно идёт (TG 6234)
        for k in CHISLO:
            CHISLO[k] = 0
        vyzovy = []
        reshit = lambda pas, k: (vyzovy.append(1), reshit_zerno(pas, k))[1]  # noqa: E731
        chuzhoj = P.Pasport.otkryt(K.papka_tovara(d, N3), N3)
        chuzhoj.d['dollary_vsego'] = 100.0
        chuzhoj.zapisat()
        R.vypolnit([N1], kont(d, potolok=K.BEZ_POTOLKA), CFG, {**shagi_peredelki(zerno_nuzhno=9), '_povtor': reshit}, log=tihij)
        assert vyzovy, 'сумма трат переделки не выключает'
    with remlab_tmp.tmpdir('konv-') as d:
        vyzovy.clear()
        R.vypolnit([N1], kont(d, suho=True), CFG, {**shagi_peredelki(zerno_nuzhno=9), '_povtor': reshit}, log=tihij)
        assert vyzovy == [], '--suho переделку не запускает'
    with remlab_tmp.tmpdir('konv-') as d:
        R.vypolnit([N1], K.Kontekst(d, versiya_koda='t', dop={'peredelka': False}), CFG, {**shagi_peredelki(zerno_nuzhno=9), '_povtor': reshit}, log=tihij)
        assert vyzovy == [], 'dop.peredelka=false выключает'
        s = R.vypolnit([N2], kont(d), CFG, shagi_peredelki(zerno_nuzhno=9), log=tihij)      # povtor.py ещё нет в сборке — «не годен: переделка не подключена»
        assert 'не подключена' in s['tovary'][N2]['prichina'] or 'не годен' in s['tovary'][N2]['prichina']


def nomera_n(n):
    return [f'112923:{10588882839817258200 + i}' for i in range(n)]


def shagi_paket(zerno_nuzhno=0, vyzovy=None, propusti=(), upadi=False, dollary=0.05):
    """gen с run_paket: пишет, сколько товаров в каждом вызове пакета; forma отказывает, пока зерно товара < нужного."""
    vyzovy = [] if vyzovy is None else vyzovy
    p = shagi_peredelki(zerno_nuzhno)

    def zerno(t):
        return (t.popytka or {}).get('seed_formy_plus', 0)

    def gen_paket(tovary, k):
        vyzovy.append([t.nomer for t in tovary])
        if upadi:
            raise RuntimeError('группа не поднялась')
        out = {}
        for t in tovary:
            if t.nomer in propusti:
                continue
            CHISLO['gen'] += 1
            out[t.nomer] = K.Rezultat('proshla', vyhod={'glb_syroy': _zap(t.novyj_put('glb_syroy'), f'glb:zerno{zerno(t)}')}, dollary=dollary, pasport={'gen': {'seed': 42 + zerno(t)}})
        return out
    return {**p, 'gen': (p['gen'][0], '1', None, gen_paket)}, vyzovy


def test_paket_8_tovarov_odin_vyzov():
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0
        podmena, vyzovy = shagi_paket()
        nom = nomera_n(8)
        s = R.vypolnit(nom, kont(d), CFG, podmena, log=tihij)
        assert vyzovy == [nom], 'один запуск gen на все 8 (а не 8 холодных стартов)'
        assert CHISLO['put'] == 8 and CHISLO['forma'] == 8 and s['itogi'] == {'gotovo': 8}, (CHISLO, s['itogi'])
        for n in nom:
            p = P.Pasport.otkryt(K.papka_tovara(d, n), n)
            z = p.zapis('gen')
            assert z['status'] == 'proshla' and abs(p.d['dollary_vsego'] - 0.05) < 1e-9, z
        assert abs(s['potracheno'] - 0.4) < 1e-9
        R.vypolnit(nom, kont(d), CFG, podmena, log=tihij)
        assert len(vyzovy) == 1, 'повтор команды — пачки нет, 0 долл.'


def test_paket_porjadok_shagov_a_ne_tovarov():
    """Шаги идут «все товары → шаг» : put у всех до первого gen."""
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0
        sled = []
        podmena, _ = shagi_paket()
        put0, gen0, forma0 = podmena['put'][0], podmena['gen'][3], podmena['forma'][0]
        podmena['put'] = (lambda t, k: (sled.append('put'), put0(t, k))[1], '1')
        podmena['forma'] = (lambda t, k: (sled.append('forma'), forma0(t, k))[1], '1')
        podmena['gen'] = (podmena['gen'][0], '1', None, lambda ts, k: (sled.append('PAKET'), gen0(ts, k))[1])
        R.vypolnit(nomera_n(3), kont(d), CFG, podmena, log=tihij)
        assert sled == ['put'] * 3 + ['PAKET'] + ['forma'] * 3, sled


def test_paket_sboi_i_potolok():
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0
        nom = nomera_n(4)
        podmena, vyzovy = shagi_paket(propusti=(nom[1],))
        s = R.vypolnit(nom, kont(d), CFG, podmena, log=tihij)
        assert 'не вернул результата' in P.Pasport.otkryt(K.papka_tovara(d, nom[1]), nom[1]).zapis('gen')['prichina'] and s['itogi'] == {'gotovo': 3, 'ne_provereno': 1}, s['itogi']
    with remlab_tmp.tmpdir('konv-') as d:
        podmena, vyzovy = shagi_paket(upadi=True)
        s = R.vypolnit(nomera_n(3), kont(d), CFG, podmena, log=tihij)
        assert s['po_shagam']['gen'] == {'ne_provereno': 3} and 'proshla' not in s['po_shagam']['gen'] and s['potracheno'] == 0 and len(vyzovy) == 1, s['po_shagam']
        assert 'сбой пакета' in P.Pasport.otkryt(K.papka_tovara(d, nomera_n(3)[0]), nomera_n(3)[0]).zapis('gen')['prichina']
    with remlab_tmp.tmpdir('konv-') as d:
        # потолок 0.25 при оценке 0.1 на товар: в пачку берутся только те, на кого денег хватает; остальным — ne_provereno «потолок»
        podmena, vyzovy = shagi_paket()
        nom = nomera_n(4)
        s = R.vypolnit(nom, K.Kontekst(d, versiya_koda='t', potolok=0.25), CFG, podmena, log=tihij)
        assert vyzovy == [nom[:2]], vyzovy
        assert 'потолок' in P.Pasport.otkryt(K.papka_tovara(d, nom[2]), nom[2]).zapis('gen')['prichina']
    with remlab_tmp.tmpdir('konv-') as d:
        podmena, vyzovy = shagi_paket()
        R.vypolnit(nomera_n(3), kont(d, suho=True), CFG, podmena, log=tihij)
        assert vyzovy == [], '--suho пачку не зовёт'


def test_paket_peredelka_krugami():
    """3 товара: у двух форма отказывает (дыра) → вторая попытка у них ВМЕСТЕ — один вызов пакета на двоих, с их собственными параметрами."""
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0
        nom = nomera_n(3)
        podmena, vyzovy = shagi_paket(zerno_nuzhno=1)
        forma0 = podmena['forma'][0]
        plohie = set(nom[:2])
        podmena['forma'] = (lambda t, k: forma0(t, k) if t.nomer in plohie else K.Rezultat('proshla', vyhod={'glb': _zap(t.novyj_put('glb'), 'итог')}), '1')
        s = R.vypolnit(nom, kont(d), CFG, {**podmena, '_povtor': reshit_zerno}, log=tihij)
        assert vyzovy == [nom, nom[:2]], vyzovy
        assert s['itogi'] == {'gotovo': 3} and s['tovary'][nom[0]]['popytok'] == 1 and s['tovary'][nom[2]]['popytok'] == 0, s['tovary']
        assert P.Pasport.otkryt(K.papka_tovara(d, nom[0]), nom[0]).d['gen']['seed'] == 43


def test_potolok_na_papku_a_ne_na_zapusk():
    with remlab_tmp.tmpdir('konv-') as d:
        R.vypolnit([N1], kont(d, potolok=0.12), CFG, mk_shagi(), log=tihij)          # потрачено 0,05
        assert R.potracheno_v_papke(d) == 0.05
        s = R.vypolnit([N2], kont(d, potolok=0.12), CFG, mk_shagi(), log=tihij)      # 0,12 − 0,05 = 0,07 < 0,1: gen не берётся
        assert s['potracheno_ranshe'] == 0.05 and s['potracheno_zapusk'] == 0
        assert 'потолок' in P.Pasport.otkryt(K.papka_tovara(d, N2), N2).zapis('gen')['prichina']
        s = R.vypolnit([N2], kont(d, potolok=0.2), CFG, mk_shagi(), log=tihij)       # потолок подняли — считается
        assert s['tovary'][N2]['itog'] == 'gotovo' and abs(s['potracheno'] - 0.1) < 1e-9
        assert R.potracheno_v_papke(os.path.join(d, 'net-takoj')) == 0.0


def test_sboj_shaga_ne_valit_progon_i_potolok():
    with remlab_tmp.tmpdir('konv-') as d:
        s = R.vypolnit([N1, N2], kont(d), CFG, mk_shagi(upadi_gen=True), log=tihij)
        p = P.Pasport.otkryt(K.papka_tovara(d, N1), N1)
        assert p.zapis('gen')['status'] == 'ne_provereno' and 'RuntimeError' in p.zapis('gen')['prichina']
        assert s['tovarov'] == 2 and s['itogi'] == {'ne_provereno': 2}, 'второй товар обработан'
    with remlab_tmp.tmpdir('konv-') as d:
        s = R.vypolnit([N1, N2, N3], kont(d, potolok=0.12), CFG, mk_shagi(), log=tihij)
        assert s['itogi'] == {'gotovo': 1, 'ne_provereno': 2}, s['itogi']
        assert 'потолок' in P.Pasport.otkryt(K.papka_tovara(d, N2), N2).zapis('gen')['prichina']
        assert abs(s['potracheno'] - 0.05) < 1e-9, 'потолок не превышен: 0,05 из 0,12, второму шагу нужно 0,1'


def test_shag_vernul_ne_to_i_netu_vhoda():
    with remlab_tmp.tmpdir('konv-') as d:
        podmena = mk_shagi()
        podmena['put'] = (lambda t, k: 'готово', '1')
        R.vypolnit([N1], kont(d), CFG, podmena, log=tihij)
        p = P.Pasport.otkryt(K.papka_tovara(d, N1), N1)
        assert p.zapis('put')['status'] == 'ne_provereno' and 'договор' in p.zapis('put')['prichina']
        assert 'нет входа' in p.zapis('gen')['prichina']


def test_perezapis_glb_snimaet_gotovo():
    with remlab_tmp.tmpdir('konv-') as d:
        R.vypolnit([N1], kont(d), CFG, mk_shagi(), log=tihij)
        papka = K.papka_tovara(d, N1)
        _zap(os.path.join(papka, 'glb_syroy.glb'), 'кто-то перезаписал')
        s = R.vypolnit([N1], kont(d), CFG, mk_shagi(), log=tihij)
        assert s['tovary'][N1]['schitano'] == ['gen', 'forma'], 'перезаписанный выход пересчитан вместе со следующим'


def test_zamok():
    with remlab_tmp.tmpdir('konv-') as d:
        with R.Zamok(d):
            assert raises(R.ZamokError, R.Zamok(d).__enter__), 'второй запуск на ту же папку'
        with R.Zamok(d):                                                         # после выхода замок снят
            pass
        _zap(os.path.join(d, R.LOCK), '999999999')                                # брошенный замок (процесса нет)
        with R.Zamok(d):
            pass
        assert not os.path.exists(os.path.join(d, R.LOCK))


def test_komanda():
    with remlab_tmp.tmpdir('konv-') as d:
        papka = os.path.join(d, 'progon')
        _zap(os.path.join(papka, 'listy.json'), json.dumps({N1: 1.0, N2: 2.0}))
        sp = _zap(os.path.join(d, 'spisok.txt'), '# тест\n258224\n286161  # второй\n')
        rc = R.main(['--spisok', sp, '--papka', papka, '--suho'])
        assert rc == 0
        sv = json.load(open(os.path.join(papka, 'svodka.json'), encoding='utf-8'))
        assert sv['tovarov'] == 2 and sv['suho'] is True and sv['itogi'] == {'ne_provereno': 2}
        assert os.path.isfile(os.path.join(papka, '112923_10588882839817258224', 'pasport.json'))
        assert R.main(['--spisok', _zap(os.path.join(d, 'pusto.txt'), '# ничего\n'), '--papka', papka]) == 2
        assert R.main(['--spisok', _zap(os.path.join(d, 'bad.txt'), '000000\n'), '--papka', papka]) == 2, 'номера нет в листах'


def main():
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_') and callable(f)]
    bad = 0
    for n, f in tests:
        try:
            f()
            print('  ok  ', n)
        except Exception as e:  # noqa: BLE001
            bad += 1
            print('  FAIL', n, type(e).__name__, e)
    print(f'{len(tests) - bad} passed, {bad} failed')
    return 1 if bad else 0



def test_bez_platnyh_platnyj_shag_ne_zovetsya_tovar_ne_trogaetsya():
    """Z116 25.12: пересчёт местного шага cvet у …947901 сам ушёл в платный gen — висящая попытка переделки в `popytki` меняет хеш входа gen,
    а `--skolko-peresschet` её не видит. С --bez-platnyh (dop.bez_platnyh) шаг с машиной не зовётся никогда: товар, которому он нужен, пропущен без записи;
    остальные досчитываются, бесплатный шаг пересчитывается; переделок нет."""
    with remlab_tmp.tmpdir('konv-') as d:
        R.vypolnit([N1, N2], kont(d), CFG, mk_shagi(), log=tihij)
        p1 = K.papka_tovara(d, N1)
        pas = P.Pasport.otkryt(p1, N1)
        pas.d['popytki'].append({'prichina': 'висящая попытка', 'parametry': {'seed_formy_plus': 1}})   # как у …947901: ключ попытки шага gen
        pas.zapisat()
        bylo = _slepok_papki(p1)
        cfg = copy.deepcopy(CFG)
        cfg['shagi']['forma']['versiya'] = '2'                                         # сменилась бесплатная форма — её местный пересчёт и нужен
        shagi = {**mk_shagi(), 'forma': (mk_shagi()['forma'][0], '2')}
        for k in CHISLO:
            CHISLO[k] = 0
        s = R.vypolnit([N1, N2], kont(d, dop={'bez_platnyh': True}), cfg, shagi, log=tihij)
        assert CHISLO['gen'] == 0, 'шаг с машиной не вызывался'
        assert '--bez-platnyh' in s['tovary'][N1]['prichina'] and s['tovary'][N1]['itog'] == 'ne_provereno', s['tovary'][N1]
        assert _slepok_papki(p1) == bylo, sorted(set(_slepok_papki(p1).items()) ^ set(bylo.items()))
        assert s['tovary'][N2]['itog'] == 'gotovo' and CHISLO['forma'] == 1, (s['tovary'][N2], CHISLO)   # без висящей попытки: форма пересчитана местно
        assert not [p for p in ZM._tovary if p.startswith(os.path.realpath(d))], 'замки пачки отпущены'
        assert R.reshenie_o_peredelke(pas, kont(d, dop={'bez_platnyh': True}), None)[:3:2] == (None, False), 'переделок нет'
        for k in CHISLO:
            CHISLO[k] = 0
        R.vypolnit([N1], kont(d), cfg, shagi, log=tihij)
        assert CHISLO['gen'] == 1, 'контроль: без флага та же папка зовёт платный gen — тест ловит настоящий случай'


if __name__ == '__main__':
    sys.exit(main())


class _Resh:
    """Как dataclass `povtor.Reshenie`: ответ через `to_dict()`."""
    def __init__(self, d):
        self.d = d

    def to_dict(self):
        return self.d


def test_reshenie_povtora_stop_ne_provereno_popytka():
    """Приёмка 94 P1-2: run.py принимает `Reshenie` из povtor.reshit: 'stop' → «не годен», 'ne_provereno' → «отказ без переделки», 'popytka' → шаг возврата и parametry;
    `popytka_tekst` пишется в паспорт БЕЗ изменений (povtor читает его обратно)."""
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0
        stop = lambda pas, k: _Resh(reshenie(pas, 'gen', {}, 'не годен: рычагов не осталось', tip='stop'))  # noqa: E731
        s = R.vypolnit([N1], kont(d), CFG, {**shagi_peredelki(zerno_nuzhno=9), '_povtor': stop}, log=tihij)
        assert 'не годен: рычагов не осталось' in s['tovary'][N1]['prichina'] and CHISLO['gen'] == 1, s['tovary'][N1]
        assert P.Pasport.otkryt(K.papka_tovara(d, N1), N1).d['itog']['ne_godem'] is True
        netu = lambda pas, k: _Resh(reshenie(pas, 'gen', {}, 'нет данных для решения', tip='ne_provereno'))  # noqa: E731
        s = R.vypolnit([N2], kont(d), CFG, {**shagi_peredelki(zerno_nuzhno=9), '_povtor': netu}, log=tihij)
        assert s['tovary'][N2]['prichina'].startswith('отказ без переделки') and CHISLO['gen'] == 2, s['tovary'][N2]
        assert P.Pasport.otkryt(K.papka_tovara(d, N2), N2).d['itog']['ne_godem'] is False
        s = R.vypolnit([N3], kont(d), CFG, {**shagi_peredelki(zerno_nuzhno=1), '_povtor': lambda pas, k: _Resh(reshit_zerno(pas, k))}, log=tihij)
        assert s['tovary'][N3]['itog'] == 'gotovo', s['tovary'][N3]
        p = P.Pasport.otkryt(K.papka_tovara(d, N3), N3)
        assert p.d['popytki'][0]['prichina'] == 'shag=forma; kod=дыра; rychag=zerno_formy; gen=1; usd=0.00 — дыра → зерно +1', p.d['popytki'][0]
        mus = lambda pas, k: 'не решение'  # noqa: E731
        s = R.vypolnit([nomera_n(1)[0]], kont(d), CFG, {**shagi_peredelki(zerno_nuzhno=9), '_povtor': mus}, log=tihij)
        assert 'непонятное' in s['tovary'][nomera_n(1)[0]]['prichina'], s['tovary']


def test_plavayushchij_popytka_kladetsya_v_tovar_a_ne_v_dop():
    """Один договор попытки: `tovar.popytka` = parametry последней записи паспорта; `dop['popytka']` и `dop['popytka_po_nomeram']` не существуют."""
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0
        vidno = []
        p = shagi_peredelki(zerno_nuzhno=1)
        gen0 = p['gen'][0]

        def gen(t, k):
            vidno.append((dict(t.popytka), 'popytka' in (k.dop or {}), 'popytka_po_nomeram' in (k.dop or {})))
            return gen0(t, k)
        R.vypolnit([N1], kont(d), CFG, {**p, 'gen': (gen, '1'), '_povtor': reshit_zerno}, log=tihij)
        assert vidno == [({}, False, False), ({'rychag': 'zerno_formy', 'seed_formy_plus': 1}, False, False)], vidno


def test_shagi_json_popytka_po_resheniyu_94():
    """Приёмка 94 P1-1: у шагов в боевом shagi.json — поле `popytka` (ключи плоского договора, входящие в хеш шага)."""
    cfg = R.zagruzit_konfig()
    ozhid = {"put": ["put", "foto_glavnoe"], "gen": ["put", "foto_glavnoe", "seed_formy_plus", "seed_tekstury_plus"], "forma": ["povorot_kodom"],
             "cvet": ["chasti_po_materialam", "seed_tekstury_plus"], "upak": ["stupen_upak"]}
    assert {k: v.get("popytka") for k, v in cfg["shagi"].items() if k in ozhid} == ozhid


def test_peredelka_ne_zaslonyaet_godnuyu():
    '''Директор 13.12, шкаф 93965:3620374419694125847: переделка вышла хуже — в паспорте остаётся прежняя «готово», новая — в истории с причиной;
    повтор той же команды за отвергнутое не платит.'''
    n = '93965:3620374419694125847'
    bez_peredelki = {'peredelka': False}
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0
        R.vypolnit([n], kont(d, dop=dict(bez_peredelki)), CFG, mk_shagi(), log=tihij)
        papka = K.papka_tovara(d, n)
        p0 = P.Pasport.otkryt(papka, n)
        assert p0.gotov()
        sha0, itog0 = P.sha_modeli(p0.d), open(p0.abs_put(p0.zapis('forma')['vyhod']['glb'][0]), encoding='utf-8').read()
        def forma_strogaya(t, k):                                                  # не проходит только новая модель
            with open(t.fayl('glb_syroy'), encoding='utf-8') as f:
                model = f.read()
            if 'другое фото' in model:
                return K.Rezultat('ne_proshla', prichina='наклон 13°')
            return K.Rezultat('proshla', vyhod={'glb': _zap(t.novyj_put('glb'), 'итог:x')})

        huzhe = {**mk_shagi(tekst='другое фото', ver='9'), 'forma': (forma_strogaya, '9')}
        s = R.vypolnit([n], kont(d, dop=dict(bez_peredelki)), CFG, huzhe, log=tihij)
        z, p = s['tovary'][n], P.Pasport.otkryt(papka, n)
        assert CHISLO['gen'] == 2 and z['itog'] == 'gotovo' and 'прежняя годная' in z['prichina'] and 'наклон' in z['prichina'], z
        assert p.gotov() and P.sha_modeli(p.d) == sha0 and p.vyhod_na_meste('gen') and p.vyhod_na_meste('forma')
        assert open(p.abs_put(p.zapis('forma')['vyhod']['glb'][0]), encoding='utf-8').read() == itog0
        [zapis] = p.d['istoriya']
        assert zapis['itog'] == 'ne_gotovo' and 'наклон' in zapis['prichina'] and abs(p.d['dollary_vsego'] - 0.1) < 1e-9, (zapis, p.d['dollary_vsego'])
        with open(os.path.join(papka, zapis['papka'], 'glb_syroy.glb'), encoding='utf-8') as f:     # новая модель не потеряна
            assert f.read() == 'glb:другое фото'
        assert not os.path.exists(os.path.join(papka, 'prezhnyaya'))
        s = R.vypolnit([n], kont(d, dop=dict(bez_peredelki)), CFG, huzhe, log=tihij)
        p = P.Pasport.otkryt(papka, n)
        assert CHISLO['gen'] == 2 and s['potracheno_zapusk'] == 0 and p.gotov() and P.sha_modeli(p.d) == sha0 and len(p.d['istoriya']) == 1, (CHISLO, p.d)


def test_pereproverka_toj_zhe_modeli_novym_pravilom_glavnee():
    '''Не переделка: та же генерация, шаг стал строже — свежий вердикт остаётся.'''
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0
        R.vypolnit([N1], kont(d, dop={'peredelka': False}), CFG, mk_shagi(), log=tihij)
        s = R.vypolnit([N1], kont(d, dop={'peredelka': False}), CFG, mk_shagi(otkaz_forma=True, ver='10'), log=tihij)
        p = P.Pasport.otkryt(K.papka_tovara(d, N1), N1)
        assert CHISLO['gen'] == 1 and s['tovary'][N1]['itog'] == 'ne_gotovo' and not p.gotov() and 'istoriya' not in p.d, (CHISLO, p.d)
        assert not os.path.exists(os.path.join(K.papka_tovara(d, N1), 'prezhnyaya'))


def test_prezhnyaya_model_ne_propadaet_pri_perezapisi_na_meste():
    '''Директор 15.12, тумба 072640: новый шаг переписал glb той же генерации и получил брак — прежняя модель остаётся в prezhnyaya-model/ и в паспорте.'''
    def temnit(tekst):
        def forma(t, k):
            return K.Rezultat('ne_proshla', prichina='почти чёрное', vyhod={'glb': _zap(t.novyj_put('glb'), tekst)})
        return forma

    with remlab_tmp.tmpdir('konv-') as d:
        bez = {'peredelka': False}
        R.vypolnit([N1], kont(d, dop=dict(bez)), CFG, mk_shagi(), log=tihij)
        papka = K.papka_tovara(d, N1)
        p = P.Pasport.otkryt(papka, N1)
        rel = p.zapis('forma')['vyhod']['glb'][0]
        with open(p.abs_put(rel), encoding='utf-8') as f:
            bylo = f.read()

        def chitat(n):
            with open(os.path.join(papka, 'prezhnyaya-model', str(n), rel), encoding='utf-8') as f:
                return f.read()

        for _ in range(2):                                                       # повтор той же команды копий не плодит
            R.vypolnit([N1], kont(d, dop=dict(bez)), CFG, {**mk_shagi(), 'forma': (temnit('тёмная'), '10')}, log=tihij)
        p = P.Pasport.otkryt(papka, N1)
        [zapis] = p.d['prezhnie_modeli']
        assert zapis['itog'] == 'gotovo' and zapis['fayly']['glb'][0] == rel and chitat(1) == bylo, zapis
        assert not p.gotov() and not os.path.exists(os.path.join(papka, 'prezhnyaya'))
        R.vypolnit([N1], kont(d, dop=dict(bez)), CFG, {**mk_shagi(), 'forma': (temnit('ещё темнее'), '11')}, log=tihij)
        p = P.Pasport.otkryt(papka, N1)
        assert len(p.d['prezhnie_modeli']) == 2 and chitat(1) == bylo and chitat(2) == 'тёмная', p.d['prezhnie_modeli']   # первая не затёрта


def test_kopiya_godnoj_lenivaya():
    '''Совет 325: копии всех «готовых» разом — ENOSPC. Перепроверка той же модели файлы не копирует; перед новой генерацией — все, и только тогда.'''
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0
        R.vypolnit([N1], kont(d, dop={'peredelka': False}), CFG, mk_shagi(), log=tihij)
        kopiya = os.path.join(K.papka_tovara(d, N1), 'prezhnyaya')
        vidno = []

        def smotrim(t, k):
            vidno.append(sorted(f for _, _, fs in os.walk(kopiya) for f in fs))
            return mk_shagi()['forma'][0](t, k)
        R.vypolnit([N1], kont(d, dop={'peredelka': False}), CFG, {**mk_shagi(), 'forma': (smotrim, '11')}, log=tihij)
        assert CHISLO['gen'] == 1 and vidno == [['glb.glb', 'pasport.json']] and not os.path.exists(kopiya), vidno   # только то, что шаг может переписать

        def gen_smotrim(t, k):
            vidno.append(sorted(f for _, _, fs in os.walk(kopiya) for f in fs))
            return mk_shagi(tekst='другое фото', ver='12')['gen'][0](t, k)
        R.vypolnit([N1], kont(d, dop={'peredelka': False}), CFG, {**mk_shagi(tekst='другое фото', ver='12'), 'gen': (gen_smotrim, '12')}, log=tihij)
        assert 'glb_syroy.glb' in vidno[-1], vidno


def test_vozvrat_godnoj_ne_ostavlyaet_peresozdannyj_ubrannyj_fajl():
    with remlab_tmp.tmpdir('konv-') as d:
        R.vypolnit([N1], kont(d), CFG, mk_shagi(), log=tihij)
        papka = K.papka_tovara(d, N1)
        p = P.Pasport.otkryt(papka, N1)
        rgba = p.abs_put(p.zapis('put')['vyhod']['rgba'][0])
        os.remove(rgba)                                                          # чистка убрала промежуточный
        p.zapis('put')['ubrano'] = ['rgba']
        p.zapisat()
        godnaya = p.zapomnit_godnuyu()
        _zap(rgba, 'пересоздан иначе')
        p._sbrosit_itog("прогон не досчитал")
        assert p.vernut_godnuyu(godnaya, i_bez_novoj=True) == {}
        p = P.Pasport.otkryt(papka, N1)
        assert not os.path.exists(rgba) and p.proverit_fayly(CFG['poryadok']) == [] and p.gotov()


def test_cvet_besplatnyj():
    """Цвет считается на наших ядрах — потолок денег 0 его не останавливает (пометка «машина» осталась с тех пор, когда части PartLLM считал сам cvet)."""
    for fajl in ("shagi.json", "shagi-k3.json", "shagi-k4.json"):
        with open(os.path.join(os.path.dirname(HERE), fajl), encoding="utf-8") as f:
            sh = json.load(f)["shagi"]["cvet"]
        assert sh["mashina"] is False and sh["ocenka_dollary"] == 0.0, fajl
        assert not R.nuzhna_mashina({"sh": sh, "bez": None}, None), fajl


# ----- смена размеров не оплачивает генерацию заново (совет 22, 13.12) -----

@pytest.mark.parametrize('fajl', ['shagi.json', 'shagi-k2.json', 'shagi-k3.json', 'shagi-k4.json', 'shagi-k4-bez-chastej.json', 'shagi-k5.json', 'shagi-k6.json', 'shagi-k6t.json'])
def test_smena_razmerov_menyaet_vhod_put_i_forma_no_ne_gen(tmp_path, fajl):
    import importlib
    cfg = json.load(open(os.path.join(os.path.dirname(R.__file__), fajl), encoding='utf-8'))
    hesh = {}
    for metka, rz in (('bylo', {'sh': 212, 'g': 105, 'v': 82}), ('stalo', {'sh': 105, 'g': 212, 'v': 82})):
        papka = tmp_path / metka
        papka.mkdir()
        (papka / 'pasport.json').write_text(json.dumps({'nomer': N1, 'vhod': {'razmery': rz}}), encoding='utf-8')
        for imya in ('rgba', 'glb_syroy'):
            (papka / imya).write_bytes(b'odno i to zhe')
        tovar = K.Tovar(N1, str(papka), {imya: str(papka / imya) for imya in ('rgba', 'glb_syroy')})
        kt = K.Kontekst(str(tmp_path), dop={'razmery': {N1: rz}, 'roli': {N1: 'кровать'}})
        for shag in ('put', 'gen', 'forma'):
            sh = cfg['shagi'][shag]
            f_vnesh = getattr(importlib.import_module(sh['modul']), 'vneshnij_vhod', None)
            hesh[metka, shag] = R.vhod_shaga(shag, sh, '1', tovar, f_vnesh, kt)
    assert hesh['bylo', 'put'] != hesh['stalo', 'put']
    assert hesh['bylo', 'forma'] != hesh['stalo', 'forma']
    assert hesh['bylo', 'gen'] == hesh['stalo', 'gen'], 'смена размеров заставит платить за генерацию заново'


def test_forma_u_krovati_berjot_dlinu_vglub_iz_polej_kartochki(tmp_path):
    from tools.scout.konveyer import shag_forma as F
    params = {'Размеры: Длина габаритная': '212см', 'Размеры: Ширина габаритная': '105см', 'Размеры: Высота габаритная': '82см'}
    for nazvanie, ozhidaem in (('Детская кровать divan.ru Имми 90', [105.0, 82.0, 212.0]), ('Кровать выдвижная детская divan.ru Велди 90', [212.0, 82.0, 105.0]),
                               ('Диван divan.ru Мини', [212.0, 82.0, 105.0])):
        rol = 'диван' if nazvanie.startswith('Диван') else 'кровать'
        kt = K.Kontekst(str(tmp_path), dop={'kartochki': {N1: {'role': rol, 'name': nazvanie, 'params': params}}})
        assert F.kartochka(K.Tovar(N1, str(tmp_path), {}), kt)['card_cm'] == ozhidaem, nazvanie


_IMMI = {'Размеры: Длина габаритная': '212см', 'Размеры: Ширина габаритная': '105см', 'Размеры: Высота габаритная': '82см'}


@pytest.mark.parametrize('rol, karta, v_dop, v_pasporte, stalo', [
    ('кровать детская', None, (118, 230), (230, 118), (118, 230)),                                  # «Табия»: put кадр не берёт, верное — в dop
    ('кровать', {'name': 'Детская кровать Имми 90', 'params': _IMMI}, (212, 105), (212, 105), (105, 212)),    # старый dop, верное — в полях карточки
    ('кровать', None, (230, 118), (118, 230), (118, 230)),                                          # старый dop исправленное не переворачивает
    ('диван', None, (118, 230), (230, 118), (230, 118)),
    ('кровать', {'name': 'Тахта Мини'}, (118, 230), (230, 118), (230, 118)),
    ('кровать', None, (120, 230), (230, 118), (230, 118)),                                          # другие числа — не перестановка
])
def test_storony_krovati_v_pasporte_ispravlyayutsya_bez_put(tmp_path, rol, karta, v_dop, v_pasporte, stalo):
    from tools.scout.konveyer import shag_forma as F
    d = str(tmp_path)
    papka = K.papka_tovara(d, N1)
    pas = P.Pasport.otkryt(papka, N1)
    pas.d['vhod'] = {'razmery': {'sh': v_pasporte[0], 'g': v_pasporte[1], 'v': 82, 'istochnik': {'sh': 'mcp', 'g': 'mcp', 'v': 'mcp'}}}
    pas.zapisat()
    dop = {'roli': {N1: rol}, 'razmery': {N1: {'sh': v_dop[0], 'g': v_dop[1], 'v': 82}}, 'kartochki': {N1: karta} if karta else {}}
    R.Sostoyanie(N1, K.Kontekst(d, dop=dop), CFG, tihij)
    rz = P.Pasport.otkryt(papka, N1).d['vhod']['razmery']
    assert (rz['sh'], rz['g']) == stalo
    R.Sostoyanie(N1, K.Kontekst(d), CFG, tihij)                                                     # следующий прогон без dop
    assert F.kartochka(K.Tovar(N1, papka, {}), K.Kontekst(d, dop={}))['card_cm'] == [float(stalo[0]), 82.0, float(stalo[1])]


def test_storony_krovati_v_sukhom_progone_pasport_ne_menyayut(tmp_path):
    d, zhurnal = str(tmp_path), []
    papka = K.papka_tovara(d, N1)
    pas = P.Pasport.otkryt(papka, N1)
    pas.d['vhod'] = {'razmery': {'sh': 230, 'g': 118, 'v': 82}}
    pas.zapisat()
    dop = {'roli': {N1: 'кровать'}, 'razmery': {N1: {'sh': 118, 'g': 230, 'v': 82}}}
    st = R.Sostoyanie(N1, K.Kontekst(d, dop=dop, suho=True), CFG, zhurnal.append)
    st.pas.zapisat()                                                                                # шаги сухого прогона паспорт сохраняют — вход и тогда прежний
    assert P.Pasport.otkryt(papka, N1).d['vhod']['razmery'] == {'sh': 230, 'g': 118, 'v': 82}
    assert any('исправил бы: Ш 230 → 118.0, Г 118 → 230.0' in s for s in zhurnal), zhurnal



CFG_CEP = {'poryadok': ['put', 'gen', 'forma', 'upak'], 'obyazatelnye': ['put', 'gen', 'forma', 'upak'], 'ostanovka_posle_otkaza': True,
           'shagi': {**CFG['shagi'], 'upak': {'modul': 'x.upak', 'vhod': ['glb_forma'], 'popytka': [], 'mashina': False, 'versiya': '1'}}}


def mk_cep(tekst='x', forma=None, upak=None, ver='1'):
    """put → gen (платный) → forma (пишет glb_forma) → upak (пишет glb). `forma`/`upak` — подмена поведения шага при пересчёте."""
    def f_forma(t, k):
        return K.Rezultat('proshla', vyhod={'glb_forma': _zap(t.novyj_put('glb_forma'), 'форма:' + tekst)})

    def f_upak(t, k):
        return K.Rezultat('proshla', vyhod={'glb': _zap(t.novyj_put('glb'), 'итог:' + tekst)})
    baza = mk_shagi()
    return {'put': baza['put'], 'gen': baza['gen'], 'forma': (forma or f_forma, ver), 'upak': (upak or f_upak, ver)}


def _snimok(papka):
    out = {}
    for koren, _, fajly in os.walk(papka):
        for f in fajly:
            if f == 'pasport.json' or f.startswith('glb'):
                with open(os.path.join(koren, f), 'rb') as h:
                    out[os.path.relpath(os.path.join(koren, f), papka)] = h.read()
    return out


class Obryv(BaseException):
    """Процесс остановлен посреди пачки (SIGTERM, Ctrl-C): мимо `except Exception` шагов."""


def _perepisat_i_upast(t, k):
    _zap(t.novyj_put('glb'), 'недописанный файл')
    raise Obryv()


def _sigterm(t, k):
    _zap(t.novyj_put('glb'), 'недописанный файл')
    os.kill(os.getpid(), signal.SIGTERM)
    time.sleep(5)
    raise AssertionError('SIGTERM не прервал прогон')


@pytest.mark.parametrize('sluchaj', ['obryv_na_upak', 'sigterm', 'sboj_upak', 'sboj_formy', 'zhdet_resursa', 'snyat_po_sroku'])
@pytest.mark.parametrize('gotov', [True, False])
def test_peresčet_toj_zhe_modeli_ne_stiraet_prezhnij_rezultat(sluchaj, gotov):
    """14.12: оборванная пачка стёрла записи upak и list у 7 товаров; Astra 2: сбой пересчёта лишал товар прежнего готового."""
    import pytest as pt
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0
        cfg = CFG_CEP
        na_glaz = lambda t, k: K.Rezultat('ne_proshla', prichina='решает глаз', chisla={'polosa': sorted(K.NA_PROVERKE_POLOSY)[0]},  # noqa: E731
                                          vyhod={'glb_forma': _zap(t.novyj_put('glb_forma'), 'форма:x')})
        baza = mk_cep(forma=None if gotov else na_glaz)
        R.vypolnit([N1, N2], kont(d, dop={'peredelka': False}), dict(cfg, ostanovka_posle_otkaza=False), baza, log=tihij)
        papki = [K.papka_tovara(d, n) for n in (N1, N2)]
        bylo = [_snimok(p) for p in papki]
        assert all(P.Pasport.otkryt(p, n).gotov() is gotov and 'glb.glb' in s for p, n, s in zip(papki, (N1, N2), bylo))

        def padaet(t, k):
            raise RuntimeError('диск кончился')
        novaya_forma = lambda t, k: K.Rezultat('proshla', vyhod={'glb_forma': _zap(t.novyj_put('glb_forma'), 'форма:новая')})  # noqa: E731
        huzhe = {'obryv_na_upak': mk_cep(forma=novaya_forma, upak=_perepisat_i_upast, ver='2'),
                 'sigterm': mk_cep(forma=novaya_forma, upak=_sigterm, ver='2'),
                 'sboj_upak': mk_cep(forma=novaya_forma, upak=padaet, ver='2'),
                 'sboj_formy': mk_cep(forma=padaet, ver='2'),
                 'zhdet_resursa': mk_cep(forma=lambda t, k: K.ne_provereno('ждёт ресурса: нет памяти'), ver='2'),
                 'snyat_po_sroku': mk_cep(forma=lambda t, k: K.ne_provereno(PM.prichina_sroka(7200)), ver='2')}[sluchaj]
        zapusk = lambda: R.vypolnit([N1, N2], kont(d, dop={'peredelka': False}), dict(cfg, ostanovka_posle_otkaza=False), huzhe, log=tihij)  # noqa: E731
        if sluchaj == 'sigterm' and threading.current_thread() is not threading.main_thread():
            pt.skip('обработчик сигнала ставится только из главного потока')
        if sluchaj in ('obryv_na_upak', 'sigterm'):
            with pt.raises(Obryv if sluchaj == 'obryv_na_upak' else SystemExit):
                zapusk()
        else:
            zapusk()
        for p, s in zip(papki, bylo):
            stalo = _snimok(p)
            assert {k: stalo.get(k) for k in s} == s, (sluchaj, [k for k in s if stalo.get(k) != s[k]])
            assert not os.path.exists(os.path.join(p, 'prezhnyaya'))
        assert CHISLO['gen'] == 2                                                # по разу на товар: платное не пересчитывали


def test_ubityj_progon_chitatel_vidit_prezhnee_a_sleduyushchij_zapusk_vozvrashchaet():
    """kill -9: `except` не отработал. Пока копия лежит, страница читает прежний паспорт и прежние файлы; следующий запуск возвращает их на место."""
    from tools.scout.konveyer import stranica as S
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0
        R.vypolnit([N1], kont(d), CFG_CEP, mk_cep(), log=tihij)
        papka = K.papka_tovara(d, N1)
        bylo = _snimok(papka)
        p = P.Pasport.otkryt(papka, N1, 'test')
        staryj = p.zapomnit_godnuyu()
        assert p.sberech_godnuyu(staryj, {'forma', 'upak'})
        p.snyat_posle('forma', CFG_CEP['poryadok'])                              # состояние на диске в момент kill -9: записи сняты, файл переписан
        _zap(os.path.join(papka, 'glb.glb'), 'недописанный файл')
        p.zapisat()
        vse, bitye = S.chitat_progony([d])
        (put_papki, viden), = vse[N1]
        assert not bitye and viden['itog']['status'] == 'gotovo' and [z['imya'] for z in viden['shagi']] == CFG_CEP['poryadok'], viden
        with open(os.path.join(put_papki, viden['shagi'][-1]['vyhod']['glb'][0]), 'rb') as f:
            assert f.read() == bylo['glb.glb']
        CHISLO['gen'] = 0
        zvali = []
        schet = lambda t, k: zvali.append(t.nomer) or K.ne_provereno('сбой шага: не должны звать')
        R.vypolnit([N1], kont(d), CFG_CEP, mk_cep(forma=schet, upak=schet), log=tihij)
        assert _snimok(papka) == bylo and CHISLO['gen'] == 0 and not zvali, zvali     # вернули ДО работы: пересчитывать нечего


@pytest.mark.parametrize('status,prichina', [('ne_proshla', 'наклон 13°'), ('ne_provereno', 'перёд не решён')])
def test_brak_pri_pereschete_i_novaya_model_ne_otkatyvayutsya(status, prichina):
    """Свежий вердикт той же модели (брак или «не решить») главнее прежнего «прошла» — это не пропажа."""
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0
        neprinyat = dict(CFG_CEP, ostanovka_posle_otkaza=False)
        R.vypolnit([N1], kont(d, dop={'peredelka': False}), neprinyat, mk_cep(), log=tihij)
        brak = lambda t, k: K.Rezultat(status, prichina=prichina)                # noqa: E731
        R.vypolnit([N1], kont(d, dop={'peredelka': False}), dict(neprinyat, ostanovka_posle_otkaza=True), mk_cep(forma=brak, ver='2'), log=tihij)
        p = P.Pasport.otkryt(K.papka_tovara(d, N1), N1)
        assert p.zapis('forma')['status'] == status and p.zapis('upak')['status'] == 'ne_provereno'
        assert not os.path.exists(os.path.join(K.papka_tovara(d, N1), 'prezhnyaya'))

