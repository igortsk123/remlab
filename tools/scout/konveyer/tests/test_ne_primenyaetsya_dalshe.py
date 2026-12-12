"""ne_primenyaetsya ведёт дальше (совет 297 § 1.2, 12.12): ковёр/картина — put (или forma) сказал «не меш, плоскость рисует код» → ВСЕ следующие шаги тоже
ne_primenyaetsya с той же причиной, а не ne_provereno «нет входа»; машина не вызывается, деньги 0; повтор стоит 0 и статусы те же; ne_primenyaetsya
шага вне списка (upak без текстур) дальше не ведёт. Без сети, без Salad.
    pytest tools/scout/konveyer/tests/test_ne_primenyaetsya_dalshe.py"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_ne_prim')

from tools.scout.konveyer import kodom as KD  # noqa: E402
from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import pasport as P  # noqa: E402
from tools.scout.konveyer import run as R  # noqa: E402

N = '112923:10588882839817258224'
CFG = {'poryadok': ['put', 'gen', 'forma', 'cvet'], 'obyazatelnye': ['put', 'gen', 'forma', 'cvet'], 'ostanovka_posle_otkaza': True,
       'shagi': {'put': {'modul': 'x.put', 'vhod': [], 'popytka': ['put'], 'mashina': False, 'versiya': '1'},
                 'gen': {'modul': 'x.gen', 'vhod': [], 'popytka': ['put'], 'mashina': True, 'ocenka_dollary': 0.1, 'versiya': '1'},
                 'forma': {'modul': 'x.forma', 'vhod': [], 'popytka': ['povorot_kodom'], 'mashina': False, 'versiya': '1'},
                 'cvet': {'modul': 'x.cvet', 'vhod': [], 'popytka': ['chasti_po_materialam'], 'mashina': False, 'versiya': '1'}}}
CH = {}


def shagi(put='proshla', forma='proshla', cvet='proshla'):
    def mk(imya, status):
        def f(t, k):
            CH[imya] = CH.get(imya, 0) + 1
            if status == 'ne_primenyaetsya':
                return K.ne_primenyaetsya(f'ковёр: плоскость с фото, не меш — {imya}')
            return K.Rezultat('proshla', dollary=0.05 if imya == 'gen' else 0.0)
        return f
    return {'put': (mk('put', put), '1'), 'gen': (mk('gen', 'proshla'), '1'), 'forma': (mk('forma', forma), '1'), 'cvet': (mk('cvet', cvet), '1')}


def _statusy(d):
    p = P.Pasport.otkryt(K.papka_tovara(d, N), N)
    return {im: p.zapis(im)['status'] for im in CFG['poryadok']}, p


def _log(*a, **k):
    pass


def test_put_ne_primenyaetsya_vse_shagi_ne_primenyaetsya_i_bez_deneg():
    CH.clear()
    with remlab_tmp.tmpdir('neprim-') as d:
        s = R.vypolnit([N], K.Kontekst(papka_progona=d, versiya_koda='t'), CFG, shagi(put='ne_primenyaetsya'), log=_log)
        st, p = _statusy(d)
        assert st == {im: 'ne_primenyaetsya' for im in CFG['poryadok']}, st
        assert CH == {'put': 1}, 'машина и другие шаги не вызывались: ' + str(CH)
        assert s['potracheno'] == 0
        assert 'ковёр' in p.zapis('forma')['prichina'] and 'put' in p.zapis('cvet')['prichina'], 'причина — исходная, с именем шага'
        # повтор — 0 вызовов, статусы те же
        R.vypolnit([N], K.Kontekst(papka_progona=d, versiya_koda='t'), CFG, shagi(put='ne_primenyaetsya'), log=_log)
        assert CH == {'put': 1} and _statusy(d)[0] == st


def test_forma_ne_primenyaetsya_vedet_na_cvet_no_put_i_gen_proshli():
    CH.clear()
    with remlab_tmp.tmpdir('neprim-') as d:
        R.vypolnit([N], K.Kontekst(papka_progona=d, versiya_koda='t'), CFG, shagi(forma='ne_primenyaetsya'), log=_log)
        st, _ = _statusy(d)
        assert st == {'put': 'proshla', 'gen': 'proshla', 'forma': 'ne_primenyaetsya', 'cvet': 'ne_primenyaetsya'}, st
        assert CH.get('cvet') is None


def test_model_iz_koda_put_i_forma_ne_vedut_dalshe():
    """kodom.py (TG 4348/4349): у зеркала/картины put и forma — ne_primenyaetsya, но модель строит код на gen — дальше отметка не переносится."""
    CH.clear()

    def put(t, k):
        os.makedirs(t.papka, exist_ok=True)
        with open(os.path.join(t.papka, KD.ZAPIS), 'w', encoding='utf-8') as f:
            json.dump({'role': 'зеркало'}, f)
        return K.ne_primenyaetsya('зеркало: форму строит код')
    with remlab_tmp.tmpdir('neprim-') as d:
        mods = dict(shagi(forma='ne_primenyaetsya'), put=(put, '1'))
        for _ in range(2):                                                      # повтор по паспорту — то же самое
            R.vypolnit([N], K.Kontekst(papka_progona=d, versiya_koda='t'), CFG, mods, log=_log)
            st, _p = _statusy(d)
            assert st == {'put': 'ne_primenyaetsya', 'gen': 'proshla', 'forma': 'ne_primenyaetsya', 'cvet': 'proshla'}, st


def test_ne_primenyaetsya_pozdnego_shaga_nichego_ne_menyaet():
    CH.clear()
    with remlab_tmp.tmpdir('neprim-') as d:
        R.vypolnit([N], K.Kontekst(papka_progona=d, versiya_koda='t'), CFG, shagi(cvet='ne_primenyaetsya'), log=_log)
        st, _ = _statusy(d)
        assert st == {'put': 'proshla', 'gen': 'proshla', 'forma': 'proshla', 'cvet': 'ne_primenyaetsya'}, st
