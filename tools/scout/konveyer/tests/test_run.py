"""run.py (P0-1 этап 2): порядок из shagi.json, 4 статуса на вымышленных шагах, повтор = 0 пересчётов, смена входа снимает следующие шаги,
--suho не даёт «прошла» шагам с машиной, потолок денег, сбой шага не валит прогон, замок, разбор команды. Без сети, без Salad, 0 долл.
    python3 tools/scout/konveyer/tests/test_run.py          (или pytest tools/scout/konveyer/tests/test_run.py)"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_run')

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import pasport as P  # noqa: E402
from tools.scout.konveyer import run as R  # noqa: E402

N1 = '112923:10588882839817258224'
N2 = '99272:10883900372479286161'
N3 = '114667:15720171431240619440'
CFG = {'poryadok': ['put', 'gen', 'forma'], 'obyazatelnye': ['put', 'gen', 'forma'], 'ostanovka_posle_otkaza': True,
       'shagi': {'put': {'modul': 'x.put', 'vhod': [], 'mashina': False, 'versiya': '1'},
                 'gen': {'modul': 'x.gen', 'vhod': ['rgba'], 'mashina': True, 'ocenka_dollary': 0.1, 'versiya': '1'},
                 'forma': {'modul': 'x.forma', 'vhod': ['glb_syroy'], 'mashina': False, 'versiya': '1'}}}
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
    assert c['poryadok'] == ['put', 'gen', 'forma', 'cvet', 'upak', 'list'], 'порядок из shagi.json'
    assert c['poryadok'].index('cvet') < c['poryadok'].index('upak'), 'цвет — до упаковки'
    for im in c['poryadok']:
        assert c['shagi'][im]['modul'] and all(f in K.IMYA_FAYLA for f in c['shagi'][im]['vhod'])
    with remlab_tmp.tmpdir('konv-') as d:
        plohoj = os.path.join(d, 's.json')
        _zap(plohoj, json.dumps({'poryadok': ['a', 'a'], 'shagi': {}}))
        assert raises(K.KontraktError, R.zagruzit_konfig, plohoj)
        _zap(plohoj, json.dumps({'poryadok': ['a'], 'shagi': {'a': {'modul': 'm', 'vhod': ['chuzhoj']}}}))
        assert raises(K.KontraktError, R.zagruzit_konfig, plohoj)


def test_shagi_ne_podklyucheny_ne_proshli():
    """Боевые шаги ещё не написаны: модуля нет → ne_provereno «не подключён», итог не «готово»."""
    with remlab_tmp.tmpdir('konv-') as d:
        s = R.vypolnit([N1], kont(d), R.zagruzit_konfig(), log=tihij)
        z = s['tovary'][N1]
        assert z['itog'] == 'ne_provereno'
        p = P.Pasport.otkryt(K.papka_tovara(d, N1), N1)
        assert all(x['status'] == 'ne_provereno' for x in p.d['shagi']) and len(p.d['shagi']) == 6
        assert 'не подключён' in p.zapis('put')['prichina']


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
        assert CHISLO == n and s['tovary'][N1]['schitano'] == [] and s['potracheno'] == 0, 'повтор готового стоит 0'


def test_smena_vhoda_i_otkaz():
    with remlab_tmp.tmpdir('konv-') as d:
        for k in CHISLO:
            CHISLO[k] = 0
        R.vypolnit([N1], kont(d), CFG, mk_shagi(), log=tihij)
        assert CHISLO == {'put': 1, 'gen': 1, 'forma': 1}
        # сменилась версия кода шага gen: gen заново; выход тот же по sha → вход forma не изменился, forma НЕ пересчитывается
        s = R.vypolnit([N1], kont(d), CFG, {**mk_shagi(), 'gen': (mk_shagi()['gen'][0], '2')}, log=tihij)
        assert s['tovary'][N1]['schitano'] == ['gen'] and CHISLO == {'put': 1, 'gen': 2, 'forma': 1}, (s['tovary'][N1], CHISLO)
        assert s['tovary'][N1]['itog'] == 'gotovo'
        # другое фото на входе (put дал другой rgba): все три заново
        s = R.vypolnit([N1], kont(d), CFG, mk_shagi(tekst='другое фото', ver='9'), log=tihij)
        assert s['tovary'][N1]['schitano'] == ['put', 'gen', 'forma']
        # отказ формы: итог ne_gotovo с причиной
        s = R.vypolnit([N2], kont(d), CFG, mk_shagi(otkaz_forma=True), log=tihij)
        assert s['tovary'][N2]['itog'] == 'ne_gotovo' and 'наклон' in s['tovary'][N2]['prichina']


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


if __name__ == '__main__':
    sys.exit(main())
