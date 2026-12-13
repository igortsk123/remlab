"""T-20261213-salad-prov: бесплатный шаг на Salad. Без Salad, без сети наружу, без numpy, 0 долл.: задание → «узел» (отдельный процесс, код из задания) →
ответ; воркер и драйвер по HTTP на 127.0.0.1; запасной путь run.py, когда слот не дали.
    python3 tools/scout/konveyer/tests/test_na_salad.py          (или pytest)"""
import base64
import io
import json
import os
import subprocess
import sys
import threading
import time
import types
import zipfile

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
SALAD = os.path.join(ROOT, 'tools', 'scout', 'salad')
sys.path.insert(0, ROOT)
for p in (os.path.join(ROOT, 'tools', 'scout'), SALAD, os.path.join(SALAD, 'konv')):
    sys.path.append(p)
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_na_salad')

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import na_uzle as U  # noqa: E402
from tools.scout.konveyer import pamyat as PM  # noqa: E402
from tools.scout.konveyer import run as R  # noqa: E402
from tools.scout.konveyer import shag_salad as SL  # noqa: E402

N1 = '112923:10588882839817258224'
N2 = '99272:10883900372479286161'
MODUL = 'tools.scout.konveyer._proba_shaga'
# вымышленный шаг: читает вход, метки частей и настройку-файл вне папки, пишет модель и отчёт с путём внутри
SHAG = '''
import json, os
from tools.scout.konveyer import kontrakt as K


def run(tovar, kontekst):
    glb = open(tovar.fayl('glb_forma'), encoding='utf-8').read()
    chasti = open(os.path.join(tovar.papka, 'chasti', 'names.json'), encoding='utf-8').read()
    nastrojka = open(kontekst.dop['fajl'], encoding='utf-8').read()
    out = tovar.novyj_put('glb_cvet')
    open(out, 'w', encoding='utf-8').write('cvet:' + glb + chasti + nastrojka)
    with open(os.path.join(tovar.papka, 'cvet-otchet.json'), 'w', encoding='utf-8') as f:
        json.dump({'vyhod': out}, f)
    return K.Rezultat('proshla', vyhod={'glb_cvet': out}, chisla={'gde': out, 'roli': sorted(kontekst.dop['roli'])})
'''


def _kod() -> bytes:
    """Настоящий код конвейера + вымышленный шаг (на узле он берётся только из задания)."""
    b = io.BytesIO(U.zip_koda(ROOT))
    with zipfile.ZipFile(b, 'a', zipfile.ZIP_DEFLATED) as z:
        z.writestr('tools/scout/konveyer/_proba_shaga.py', SHAG)
    return b.getvalue()


@pytest.fixture(scope='module')
def kod():
    return _kod()


def _zap(put: str, text: str) -> str:
    os.makedirs(os.path.dirname(put), exist_ok=True)
    with open(put, 'w', encoding='utf-8') as f:
        f.write(text)
    return put


def _tovar(tmp_path, nomer=N1):
    pr = str(tmp_path / 'progon')
    papka = K.papka_tovara(pr, nomer)
    glb = _zap(os.path.join(papka, 'glb_forma.glb'), 'форма')
    _zap(os.path.join(papka, 'glb_syroy.glb'), 'сырой — не везём')
    _zap(os.path.join(papka, 'chasti', 'names.json'), '{"0":"a"}')
    _zap(os.path.join(papka, 'gen', 'bolshoj.bin'), 'черновик — не везём')
    _zap(os.path.join(papka, 'pasport.json'), '{"nomer": "svoj"}')
    fajl = _zap(str(tmp_path / 'vne' / 'nastrojka.txt'), '+настройка')
    tovar = K.Tovar(nomer=nomer, papka=papka, fayly={'glb_forma': glb}, razresheno=frozenset(['glb_forma']))
    kontekst = K.Kontekst(papka_progona=pr, dop={'fajl': fajl, 'roli': {nomer: 'стол', N2: 'чужой'}})
    return tovar, kontekst


def test_zadanie_vezet_tolko_nuzhnoe(tmp_path, kod):
    tovar, kontekst = _tovar(tmp_path)
    data = U.upakovat(MODUL, tovar, kontekst, ['glb_forma'], nomera=[N1, N2], kod=kod)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        imena = set(z.namelist())
        zad = json.loads(z.read('zadanie.json'))
    assert {'zadanie.json', 'kod.zip', 'tovar/glb_forma.glb', 'tovar/chasti/names.json', 'tovar/pasport.json', 'tovar/_vne/0/nastrojka.txt'} == imena
    assert zad['kontekst']['dop']['roli'] == {N1: 'стол'} and zad['kontekst']['dop']['fajl'] == '@T/_vne/0/nastrojka.txt'
    assert str(tmp_path) not in json.dumps(zad, ensure_ascii=False)


def test_kod_bez_tyazhelogo():
    fajly = U.fajly_koda(ROOT)
    assert 'tools/scout/konveyer/run.py' in fajly and 'tools/scout/konveyer/shag_cvet.py' in fajly and 'data/flat3d/sides-sheet.json' in fajly
    assert not [p for p in fajly if p.startswith(U.KOD_BEZ)]


def test_uzel_i_otvet_dayut_to_zhe_chto_doma(tmp_path, kod):
    tovar, kontekst = _tovar(tmp_path)
    zad = str(tmp_path / 'z.zip')
    open(zad, 'wb').write(U.upakovat(MODUL, tovar, kontekst, ['glb_forma'], nomera=[N1, N2], kod=kod))
    job = str(tmp_path / 'job')
    with zipfile.ZipFile(zad) as z, zipfile.ZipFile(io.BytesIO(z.read('kod.zip'))) as k:
        k.extractall(os.path.join(job, 'kod'))
    env = {k: v for k, v in os.environ.items() if k != 'PYTHONPATH'}
    p = subprocess.run([sys.executable, os.path.join(job, 'kod', 'tools/scout/konveyer/na_uzle.py'), job, zad], capture_output=True, text=True, env=env, cwd=job)
    assert p.returncode == 0, p.stderr[-800:]
    rez = U.primenit(open(os.path.join(job, 'otvet.zip'), 'rb').read(), tovar, kontekst)
    assert rez.status == 'proshla', rez.prichina
    out = os.path.join(tovar.papka, 'glb_cvet.glb')
    assert rez.vyhod == {'glb_cvet': out} and open(out, encoding='utf-8').read() == 'cvet:форма{"0":"a"}+настройка'
    assert rez.chisla == {'gde': out, 'roli': [N1]}                                   # пути узла заменены на домашние
    assert json.load(open(os.path.join(tovar.papka, 'cvet-otchet.json'), encoding='utf-8')) == {'vyhod': out}
    assert open(os.path.join(tovar.papka, 'pasport.json'), encoding='utf-8').read() == '{"nomer": "svoj"}'
    assert not os.path.exists(os.path.join(tovar.papka, '_vne'))


def _otvet(rezultat: dict, fajly: dict) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w') as z:
        z.writestr('rezultat.json', json.dumps({'rezultat': rezultat, 'papka': '/uzel/p', 'progon': '/uzel'}))
        for k, v in fajly.items():
            z.writestr('fajly/' + k, v)
    return b.getvalue()


def test_chuzhoj_otvet_ne_pishet_mimo(tmp_path):
    tovar, kontekst = _tovar(tmp_path)
    pustoj = {'status': 'proshla', 'prichina': '', 'chisla': {}, 'vyhod': {}, 'vremya_s': 1, 'dollary': 0, 'pasport': {}, 'popytki': []}
    U.primenit(_otvet(pustoj, {'../../zlo.txt': 'x', '/abs.txt': 'x', 'pasport.json': 'подмена'}), tovar, kontekst)
    assert not os.path.exists(tmp_path / 'zlo.txt')
    assert open(os.path.join(tovar.papka, 'pasport.json'), encoding='utf-8').read() == '{"nomer": "svoj"}'
    r = U.primenit(_otvet({**pustoj, 'vyhod': {'glb_cvet': '@T/net.glb'}}, {}), tovar, kontekst)
    assert r.status == 'ne_provereno' and 'не прислал' in r.prichina
    assert U.primenit(b'not zip', tovar, kontekst).status == 'ne_provereno'


def test_nastrojka_po_umolchaniyu_vyklyuchena(tmp_path):
    kontekst = K.Kontekst(papka_progona=str(tmp_path))
    rs = {'pamyat': 2.0, 'sh': {'modul': 'tools.scout.konveyer.shag_cvet'}}
    assert SL.pravila()['vklyucheno'] is False and SL.nastrojka(rs, kontekst) is None
    p = {**SL.pravila(), 'obraz': 'ghcr.io/x/y@sha256:' + 'a' * 64}
    kontekst.dop = {'na_salad': True, 'salad_zhdat_s': 5}
    assert SL.nastrojka(rs, kontekst, p)['zhdat_slota_s'] == 5
    for plohoj in ({'pamyat': 0.0, 'sh': rs['sh']}, {'pamyat': 2.0, 'sh': {**rs['sh'], 'mashina': True}}, {'pamyat': 2.0, 'sh': {'modul': 'x.y'}}):
        assert SL.nastrojka(plohoj, kontekst, p) is None
    kontekst.suho = True
    assert SL.nastrojka(rs, kontekst, p) is None


def test_slot_ne_dali_pachka_na_salad_i_dosчet_doma(tmp_path, monkeypatch):
    monkeypatch.delenv('KONVEYER_PAMYAT', raising=False)                              # conftest выключает слоты в тестах — тут они нужны
    doma = []
    mod = types.ModuleType('x_cvet_proba')

    def run(tovar, kontekst):
        doma.append(tovar.nomer)
        return K.Rezultat('proshla', vyhod={'glb': _zap(tovar.novyj_put('glb'), 'дома')})
    mod.run = run
    monkeypatch.setitem(sys.modules, 'x_cvet_proba', mod)
    zhdali = []
    monkeypatch.setattr(PM.Slot, 'vzyat', lambda self: zhdali.append(self.zhdat_s) or ('занято' if self.zhdat_s == 7 else ''))
    monkeypatch.setattr(PM, 'v_processe', lambda *a: None)
    monkeypatch.setattr(SL, 'nastrojka', lambda rs, k: {'zhdat_slota_s': 7})
    pachki = []

    def paket(imya, rs, tovary, kontekst, n, nomera=(), log=print):
        pachki.append([t.nomer for t in tovary])
        return {N1: K.Rezultat('proshla', vyhod={'glb': _zap(tovary[0].novyj_put('glb'), 'salad')}, dollary=0.02), N2: None}
    monkeypatch.setattr(SL, 'paket', paket)
    cfg = {'poryadok': ['cvet'], 'obyazatelnye': ['cvet'], 'shagi': {'cvet': {'modul': 'x_cvet_proba', 'vhod': [], 'pamyat_gb': 2.0, 'versiya': '1'}}}
    kontekst = K.Kontekst(papka_progona=str(tmp_path), dop={'chistka': False, 'peredelka': False})
    R.vypolnit_tovary([N1, N2], kontekst, cfg, log=lambda *a: None)
    assert pachki == [[N1, N2]] and doma == [N2]                                      # первый посчитан на Salad, второй — дома
    assert zhdali == [7, None], zhdali                                      # сперва короткое ожидание, для досчёта — обычное
    assert kontekst.potracheno == pytest.approx(0.02)
    assert open(os.path.join(K.papka_tovara(str(tmp_path), N1), 'glb.glb'), encoding='utf-8').read() == 'salad'


def test_vorker_i_drajver_po_http(tmp_path, kod, monkeypatch):
    import kit_driver as KD
    import kit_worker as KW
    import konv_trial as T
    import worker_konv as W
    tovar, kontekst = _tovar(tmp_path)
    zad, out = str(tmp_path / 'zad'), str(tmp_path / 'out')
    os.makedirs(zad)
    os.makedirs(out)
    open(os.path.join(zad, '112923_1.zip'), 'wb').write(U.upakovat(MODUL, tovar, kontekst, ['glb_forma'], nomera=[N1], kod=kod))
    state, wd, stop = KW.State(), KW.Watchdog(600, 600), threading.Event()
    pool = W.Pool(state, {'procs': 2, 'timeout_s': 120, 'work': str(tmp_path / 'uzel')})
    state.phase = 'ready'
    srv = KW.make_server(0, W.KonvHandler.bind(state, wd, stop, W.VERSION, pool=pool), host='127.0.0.1')
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        gw = KD.Gateway(f'http://127.0.0.1:{srv.server_address[1]}', 'k')
        cur, info = T.submit_paket(gw, T.zadaniya(zad), time.time())
        assert cur, info
        deadline = time.time() + 90
        status = 'running'
        while status == 'running' and time.time() < deadline:
            status, info = T.poll_paket(gw, out, cur, time.time())
            time.sleep(0.2)
        assert status == 'done', info
        rez = U.primenit(open(os.path.join(out, '112923_1.otvet.zip'), 'rb').read(), tovar, kontekst)
        assert rez.status == 'proshla', rez.prichina
        c, v = gw.call('POST', '/jobs', {'job_id': 'x', 'zadanie': base64.b64encode(b'zz').decode(), 'sha256': '0' * 64})
        assert c == 400, v
    finally:
        srv.shutdown()


def test_gruppa_low_po_profilyu():
    import kit_driver as KD
    import konv_trial as T
    body = T.build_body('trial-konv-x', 'ghcr.io/x/y@sha256:' + 'a' * 64, 'low', 'cls', {'basic': {}}, 3600, 600, 2, 900)
    assert body['priority'] == 'low' and body['container']['resources']['cpu'] == 4 and body['container']['resources']['memory'] == 8192
    assert KD.worker_progress_refusal(T.WORKER) == ''
    assert T.parser().parse_args([]).tier == 'low'
    with pytest.raises(SystemExit):
        T.parser().parse_args(['--tier', 'medium'])


if __name__ == '__main__':
    sys.exit(pytest.main([__file__, '-q', '-p', 'no:cacheprovider']))
