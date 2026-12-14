"""Шаг gen: у отказа «форма от машины не получена» ВСЕГДА есть код причины (c6, 12.12: у 24 из 75 паспорт писал «причина не указана (код выхода 1)»).
Код — первым словом причины («set: …»), из словаря povtor.PRICHINY шага gen (net_mashiny, set, taimaut, net_fajla) или класс отказа задания
(uvatlas, oom_ram, oom_gpu, shape_changed, cuda, other); запасные: drajver_upal, drajver_bez_svodki, gruppa_upala, neizvestno. Без сети, 0 долл.
    pytest tools/scout/konveyer/tests/test_gen_kod_prichiny.py"""
import atexit
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_gen_kod')

from tools.scout.konveyer import shag_gen as G  # noqa: E402
from tools.scout.konveyer import povtor as PV  # noqa: E402

N = '112923:10588882839817258224'
DNS_LOG = ('Traceback (most recent call last):\n  File "x.py", line 1, in do_open\n    raise URLError(err)\n'
           'urllib.error.URLError: <urlopen error [Errno -3] Temporary failure in name resolution>\n')
FC0 = {'uvatlas': 0, 'oom_gpu': 0, 'oom_ram': 0, 'shape_changed': 0, 'cuda': 0, 'other': 0, 'not_run': 0}


_D = tempfile.mkdtemp(prefix='gen-kod-')
atexit.register(shutil.rmtree, _D, ignore_errors=True)


def log(tekst):
    p = os.path.join(_D, f'salad-{len(os.listdir(_D))}.log')
    with open(p, 'w', encoding='utf-8') as f:
        f.write(tekst)
    return p


def kod_i_tekst(svodki, jobs=(), rc=1, tekst_loga='', nomer=N):
    return G._prichina_kod(svodki, list(jobs), rc, log(tekst_loga), nomer)


def test_net_svodki_set_i_drajver_bez_svodki():
    k, t = kod_i_tekst([], tekst_loga=DNS_LOG)
    assert k == 'set' and t.startswith('set:') and 'name resolution' in t, t
    k, t = kod_i_tekst([], tekst_loga='просто строки без исключения\n')
    assert k == 'drajver_bez_svodki' and t.startswith('drajver_bez_svodki:'), t


def test_gruppa_ostanovlena_storozhem_net_mashiny():
    k, t = kod_i_tekst([{'stopped_by': 'pull_slow', 'fail_classes': {**FC0, 'not_run': 10}, 'jobs': []}])
    assert k == 'net_mashiny' and 'pull_slow' in t and 'до запуска не дошла' in t, t


def test_sluchaj_c6_bez_stopped_by_not_run_i_dns_v_loge():
    """Группа остановилась без stopped_by (упал опрос группы из-за DNS), задания не запускались: раньше «причина не указана»."""
    k, t = kod_i_tekst([{'stopped_by': None, 'fail_classes': {**FC0, 'not_run': 7}, 'jobs': []}], tekst_loga=DNS_LOG)
    assert k == 'set' and 'не запускалось' in t and 'причина не указана' not in t, t
    k, t = kod_i_tekst([{'stopped_by': None, 'fail_classes': {**FC0, 'not_run': 7}, 'jobs': []}], tekst_loga='ValueError: странно\n')
    assert k == 'gruppa_upala' and 'ValueError' in t, t


def test_otkaz_zadaniya_klass_otkaza_iz_by_sku_i_iz_oshibki():
    sv = [{'stopped_by': 'done', 'fail_classes': {**FC0, 'oom_gpu': 1}, 'jobs': [],
           'by_sku': {N: {'job_id': 'j1', 'status': 'failed', 'error': 'CUDA out of memory', 'fail_class': 'oom_gpu'}}}]
    k, t = kod_i_tekst(sv)
    assert k == 'oom_gpu' and 'j1' in t and 'CUDA out of memory' in t, t
    k, t = kod_i_tekst([{'stopped_by': 'done', 'jobs': []}], jobs=[{'job_id': 'j2', 'status': 'failed', 'error': 'не дождались ответа 30 мин'}])
    assert k == 'taimaut', t
    k, t = kod_i_tekst([{'stopped_by': 'done', 'jobs': []}], jobs=[{'job_id': 'j3', 'error': 'UVAtlas failed'}])
    assert k == 'uvatlas', t
    k, t = kod_i_tekst([{'stopped_by': 'done', 'jobs': []}], jobs=[{'job_id': 'j4', 'error': 'что-то иное'}])
    assert k == 'other', t


def test_gruppa_zakonchila_bez_glb_i_nichego_ne_izvestno():
    k, t = kod_i_tekst([{'stopped_by': 'done', 'fail_classes': FC0, 'jobs': []}])
    assert k == 'net_fajla' and 'GLB товара в выходе нет' in t, t
    k, t = kod_i_tekst([{'stopped_by': None, 'fail_classes': FC0, 'jobs': []}], tekst_loga='SystemExit: 1\n')
    assert k == 'neizvestno' and 'SystemExit' in t and 'причина не указана' not in t, t


def test_kod_pervym_slovom_i_ponyaten_povtoru():
    """Код — из KODY_GEN, стоит первым словом; повтор (povtor.klassificirovat) читает его же, не теряя прежних кодов gen."""
    obrazcy = [kod_i_tekst([], tekst_loga=DNS_LOG), kod_i_tekst([{'stopped_by': 'pull_slow', 'jobs': []}]),
               kod_i_tekst([{'stopped_by': 'done', 'jobs': []}]), kod_i_tekst([{'stopped_by': None, 'jobs': []}])]
    for k, t in obrazcy:
        assert k in G.KODY_GEN and t.split(':')[0] == k, (k, t)
        assert PV.klassificirovat('gen', t) in (k, 'net_fajla'), (k, t)
    assert PV.klassificirovat('gen', obrazcy[0][1]) == 'set' and PV.klassificirovat('gen', obrazcy[1][1]) == 'net_mashiny'


def test_prichina_staraya_obertka_i_kod_v_chislah_rezultata():
    assert G._prichina([{'stopped_by': 'pull_slow', 'jobs': []}], [], 1, log(''), N).startswith('net_mashiny:')


def test_gruppu_pogasili_snaruzhi_ne_doshyol():
    """Группу остановили снаружи (`stopped_outside`): товар без формы помечен «не дошёл: машины погашены», код — net_mashiny (повтор заданием)."""
    kod, pr = kod_i_tekst([{'stopped_by': 'stopped_outside', 'jobs': {}}])
    assert kod == 'net_mashiny' and pr.startswith('net_mashiny: не дошёл: машины погашены')
