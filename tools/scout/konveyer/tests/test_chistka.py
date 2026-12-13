"""Чистка промежуточных сеток после листа (chistka.py): что убирается, что нет, повтор ничего не пересчитывает, убранный вход делается заново. Без денег."""
import os

from tools.scout.konveyer import chistka as CH
from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import pasport as P
from tools.scout.konveyer import run as R

NOMER = '112923:10588882839817258224'
PORYADOK = ['put', 'gen', 'forma', 'cvet', 'upak', 'list']
VHODY = {'put': [], 'gen': ['rgba'], 'forma': ['glb_syroy'], 'cvet': ['glb_forma'], 'upak': ['glb_cvet'], 'list': ['glb']}
VYHODY = {'put': 'rgba', 'gen': 'glb_syroy', 'forma': 'glb_forma', 'cvet': 'glb_cvet', 'upak': 'glb', 'list': 'list'}


def _cfg(mashina=('gen',), versii=None):
    return {'poryadok': PORYADOK, 'obyazatelnye': PORYADOK, 'ostanovka_posle_otkaza': False,
            'zamena_vhoda': {'glb_forma': 'glb_syroy', 'glb_cvet': 'glb_forma', 'glb': 'glb_cvet'},
            'shagi': {i: {'modul': 'x.' + i, 'vhod': VHODY[i], 'popytka': [], 'mashina': i in mashina, 'versiya': '1'} for i in PORYADOK}}


def _podmena(vyzovy, versii=None, bez_fajla=()):
    def shag(imya):
        def f(t, k):
            vyzovy.append(imya)
            chitano = ''
            for v in VHODY[imya]:
                with open(t.fayl(v), encoding='utf-8') as fh:
                    chitano += fh.read()
            if imya in bez_fajla:
                return K.Rezultat('ne_proshla', prichina='брак: цвет')
            put = t.novyj_put(VYHODY[imya])
            os.makedirs(os.path.dirname(put), exist_ok=True)
            with open(put, 'w', encoding='utf-8') as fh:
                fh.write(f'{chitano}+{imya}')
            return K.Rezultat('proshla', vyhod={VYHODY[imya]: put})
        return f, (versii or {}).get(imya, '1')
    return {i: shag(i) for i in PORYADOK}


def _progon(tmp_path, cfg=None, dop=None, **kw):
    vyzovy = []
    kontekst = K.Kontekst(papka_progona=str(tmp_path), versiya_koda='test', dop=dop or {})
    R.vypolnit_tovar(NOMER, kontekst, cfg or _cfg(), _podmena(vyzovy, **kw), log=lambda *a: None)
    papka = K.papka_tovara(str(tmp_path), NOMER)
    return vyzovy, {i for i, n in K.IMYA_FAYLA.items() if os.path.isfile(os.path.join(papka, n))}, papka


def test_posle_lista_ostayotsya_platnoe_itog_i_list_a_povtor_nichego_ne_schitaet(tmp_path):
    vyzovy, est, papka = _progon(tmp_path)
    assert vyzovy == PORYADOK and est == {'rgba', 'glb_syroy', 'glb', 'list'}
    vyzovy, est2, _ = _progon(tmp_path)
    assert vyzovy == [] and est2 == est
    pas = P.Pasport.otkryt(papka, NOMER, 'test')
    assert [z['imya'] for z in pas.d['shagi']] == PORYADOK and pas.d['itog']['status'] == 'gotovo'


def test_platnyj_shag_ne_ubiraetsya(tmp_path):
    _v, est, _p = _progon(tmp_path, cfg=_cfg(mashina=('gen', 'cvet')))
    assert 'glb_cvet' in est and 'glb_forma' not in est and 'glb_syroy' in est


def test_bez_lista_i_s_vyklyuchatelem_ne_ubiraem(tmp_path):
    _v, est, _p = _progon(tmp_path / 'a', dop={'chistka': False})
    assert {'glb_forma', 'glb_cvet'} <= est
    _v, est, _p = _progon(tmp_path / 'b', bez_fajla=('list',))
    assert {'glb_forma', 'glb_cvet'} <= est


def test_smenilsya_sleduyushchij_shag_vhod_delaetsya_zanovo(tmp_path):
    _progon(tmp_path)
    vyzovy, est, papka = _progon(tmp_path, versii={'cvet': '2'})
    assert vyzovy[:2] == ['forma', 'cvet'] and 'gen' not in vyzovy and 'put' not in vyzovy
    assert est == {'rgba', 'glb_syroy', 'glb', 'list'}
    assert P.Pasport.otkryt(papka, NOMER, 'test').d['itog']['status'] == 'gotovo'


def test_vozvrat_cepochkoj(tmp_path):
    _progon(tmp_path)
    vyzovy, _est, _p = _progon(tmp_path, versii={'upak': '2'})       # upak нужен glb_cvet, ему — glb_forma, ей — glb_syroy (не убран)
    assert vyzovy[:3] == ['forma', 'cvet', 'upak'] and 'gen' not in vyzovy


def test_brak_bez_fajla_idyot_s_predydushchim_i_povtor_pust(tmp_path):
    vyzovy, est, _p = _progon(tmp_path, bez_fajla=('cvet',), dop={'peredelka': False})
    assert vyzovy == PORYADOK and 'glb_forma' not in est and 'glb' in est
    vyzovy, _e, _p = _progon(tmp_path, bez_fajla=('cvet',), dop={'peredelka': False})
    assert vyzovy == []


def test_chuzhoj_i_izmenyonnyj_fajl_ne_trogaem(tmp_path):
    _v, _e, papka = _progon(tmp_path, dop={'chistka': False})
    pas = P.Pasport.otkryt(papka, NOMER, 'test')
    with open(os.path.join(papka, 'glb_forma.glb'), 'a', encoding='utf-8') as f:
        f.write('!')                                                      # sha разошлась с паспортом
    assert CH.ubrat(pas, str(tmp_path), _cfg()) > 0
    assert os.path.isfile(os.path.join(papka, 'glb_forma.glb')) and not os.path.isfile(os.path.join(papka, 'glb_cvet.glb'))
    assert CH.ubrat(pas, str(tmp_path / 'drugoj'), _cfg()) == 0           # папка товара не внутри этой папки прогона


def test_pravila_ne_dayut_ubrat_platnoe_i_itog():
    P_ = CH.pravila()
    assert not {'rgba', 'glb_syroy', 'glb', 'glb_tel', 'list'} & set(P_['ubirat']) and set(P_['ubirat']) <= set(K.FAYLY) | {'glb_shvy'}


def test_chto_ubiraetsya_po_konvejeram():
    """Правило по конвейерам: имя уходит, только если его делает бесплатный шаг. Файл шагов ещё не влит (к4) — строка проверится, когда появится."""
    zhdem = {f: {'glb_forma', 'glb_cvet'} for f in ('shagi', 'shagi-k2', 'shagi-k3', 'shagi-k4', 'shagi-k5')}                  # cvet бесплатный везде (совет 328) — его выход тоже пересчитываем
    zhdem['shagi-k4-bez-chastej'] = {'glb_forma'}                                                                                  # без шагов shvy/chasti/cvet: убирается только форма (советник, ответ 13)
    papka = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ubirat = set(CH.pravila()['ubirat'])
    fajly = [f[:-5] for f in os.listdir(papka) if f.startswith('shagi') and f.endswith('.json')]
    assert {'shagi', 'shagi-k2', 'shagi-k3'} <= set(fajly) and set(fajly) <= set(zhdem), 'новый файл шагов — впиши в правило, что у него убирается'
    for imya in fajly:
        cfg = R.zagruzit_konfig(os.path.join(papka, imya + '.json'))
        uhodit = {f'glb_{s}' for s, sh in cfg['shagi'].items() if not sh.get('mashina') and f'glb_{s}' in ubirat}
        assert uhodit - {'glb_shvy'} == zhdem[imya], imya
