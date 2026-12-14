"""T-20261213-salad-prov: бесплатный шаг на Salad через готовые «пересчёты» (tools/ops/salad_recount.py). Без Salad, без сети наружу, 0 долл.: задание → «узел»
(отдельный процесс из отдельной копии кода) → ответ; вся дорога `shag_salad.paket` → `salad_recount --local` → воркер пересчётов на 127.0.0.1.
    python3 tools/scout/konveyer/tests/test_na_salad.py          (или pytest)"""
import io
import json
import os
import shutil
import subprocess
import sys
import threading
import zipfile

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
for p in (os.path.join(ROOT, 'tools', 'scout'), os.path.join(ROOT, 'tools', 'scout', 'salad'), os.path.join(ROOT, 'tools', 'ops')):
    sys.path.append(p)
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_na_salad')

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import na_uzle as U  # noqa: E402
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


def _zap(put: str, text: str) -> str:
    os.makedirs(os.path.dirname(put), exist_ok=True)
    with open(put, 'w', encoding='utf-8') as f:
        f.write(text)
    return put


def _kopiya_koda(kuda: str) -> str:
    """Код «узла»: те же файлы конвейера из рабочей копии + вымышленный шаг (на узле он берётся только оттуда)."""
    r = subprocess.run(['git', '-C', ROOT, 'ls-files', '-z', '--', 'tools/scout/konveyer', 'tools/scout/remlab_tmp.py', 'tools/scout/rules'], capture_output=True, check=True)
    for rel in r.stdout.decode().split('\0'):
        if rel and os.path.isfile(os.path.join(ROOT, rel)):
            os.makedirs(os.path.dirname(os.path.join(kuda, rel)), exist_ok=True)
            shutil.copyfile(os.path.join(ROOT, rel), os.path.join(kuda, rel))
    _zap(os.path.join(kuda, 'tools', 'scout', 'konveyer', '_proba_shaga.py'), SHAG)
    return kuda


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


def _proverit_itog(rez, tovar):
    out = os.path.join(tovar.papka, 'glb_cvet.glb')
    assert rez.status == 'proshla', rez.prichina
    assert rez.vyhod == {'glb_cvet': out} and open(out, encoding='utf-8').read() == 'cvet:форма{"0":"a"}+настройка'
    assert rez.chisla == {'gde': out, 'roli': [N1]}                                   # пути узла заменены на домашние
    assert json.load(open(os.path.join(tovar.papka, 'cvet-otchet.json'), encoding='utf-8')) == {'vyhod': out}
    assert open(os.path.join(tovar.papka, 'pasport.json'), encoding='utf-8').read() == '{"nomer": "svoj"}'
    assert not os.path.exists(os.path.join(tovar.papka, '_vne'))


def test_zadanie_vezet_tolko_nuzhnoe(tmp_path):
    tovar, kontekst = _tovar(tmp_path)
    data = U.upakovat(MODUL, tovar, kontekst, ['glb_forma'], nomera=[N1, N2])
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        imena = set(z.namelist())
        zad = json.loads(z.read('zadanie.json'))
    assert {'zadanie.json', 'tovar/glb_forma.glb', 'tovar/chasti/names.json', 'tovar/pasport.json', 'tovar/_vne/0/nastrojka.txt'} == imena
    assert zad['kontekst']['dop']['roli'] == {N1: 'стол'} and zad['kontekst']['dop']['fajl'] == '@T/_vne/0/nastrojka.txt'
    assert str(tmp_path) not in json.dumps(zad, ensure_ascii=False)


def test_kod_bez_tyazhelogo():
    fajly = U.fajly_koda_sha('HEAD', ROOT)
    assert 'tools/scout/konveyer/run.py' in fajly and 'tools/scout/konveyer/shag_cvet.py' in fajly and 'data/flat3d/sides-sheet.json' in fajly
    assert not [p for p in fajly if p.startswith(U.KOD_BEZ)]


def test_uzel_i_otvet_dayut_to_zhe_chto_doma(tmp_path):
    tovar, kontekst = _tovar(tmp_path)
    zad = str(tmp_path / 'z.zip')
    with open(zad, 'wb') as f:
        f.write(U.upakovat(MODUL, tovar, kontekst, ['glb_forma'], nomera=[N1, N2]))
    kod, out = _kopiya_koda(str(tmp_path / 'kod')), str(tmp_path / 'out')
    env = {k: v for k, v in os.environ.items() if k != 'PYTHONPATH'}
    p = subprocess.run([sys.executable, os.path.join(kod, 'tools/scout/konveyer/na_uzle.py'), zad, out], capture_output=True, text=True, env=env, cwd=str(tmp_path))
    assert p.returncode == 0, p.stderr[-800:]
    with open(os.path.join(out, 'otvet.zip'), 'rb') as f:
        _proverit_itog(U.primenit(f.read(), tovar, kontekst), tovar)


def test_kontrol_povtoryaetsya(tmp_path):
    a = U.kontrol(str(tmp_path / 'a'))
    p = subprocess.run([sys.executable, os.path.join(ROOT, 'tools/scout/konveyer/na_uzle.py'), '/-', str(tmp_path / 'b')], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr[-500:]
    with open(a, 'rb') as x, open(tmp_path / 'b' / 'kontrol.json', 'rb') as y:
        assert x.read() == y.read()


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
    with open(os.path.join(tovar.papka, 'pasport.json'), encoding='utf-8') as f:
        assert f.read() == '{"nomer": "svoj"}'
    r = U.primenit(_otvet({**pustoj, 'vyhod': {'glb_cvet': '@T/net.glb'}}, {}), tovar, kontekst)
    assert r.status == 'ne_provereno' and 'не прислал' in r.prichina
    assert U.primenit(b'not zip', tovar, kontekst).status == 'ne_provereno'


def test_nastrojka_po_umolchaniyu_vklyuchena(tmp_path):
    kontekst = K.Kontekst(papka_progona=str(tmp_path))
    rs = {'pamyat': 2.0, 'sh': {'modul': 'tools.scout.konveyer.shag_cvet_k2'}}
    assert SL.pravila()['vklyucheno'] is True                                    # владелец TG 3096: не дождались своих ядер — пачка на Salad
    assert SL.nastrojka(rs, kontekst)['zhdat_slota_s'] == SL.pravila()['zhdat_slota_s'] >= 600
    assert SL.nastrojka(rs, kontekst, {**SL.pravila(), 'vklyucheno': False}) is None
    kontekst.dop = {'na_salad': False}                                           # разовый запрет главнее правил
    assert SL.nastrojka(rs, kontekst) is None
    p = {**SL.pravila(), 'obraz': 'ghcr.io/x/y@sha256:' + 'a' * 64}
    kontekst.dop = {'na_salad': True, 'salad_zhdat_s': 5}
    assert SL.nastrojka(rs, kontekst, p)['zhdat_slota_s'] == 5
    for plohoj in ({'pamyat': 0.0, 'sh': rs['sh']}, {'pamyat': 2.0, 'sh': {**rs['sh'], 'mashina': True}}, {'pamyat': 2.0, 'sh': {'modul': 'x.y'}}):
        assert SL.nastrojka(plohoj, kontekst, p) is None
    kontekst.suho = True
    assert SL.nastrojka(rs, kontekst, p) is None


def test_komanda_platnaya_i_gashenie():
    start, stop = SL.komanda({'obraz': 'img@sha256:x', 'max_min': 25}, '/s.json', '/got', 2, 0.5, 'cvet-1')
    s = ' '.join(start)
    assert 'heavy-slot.sh' in s and '--prio 2' in s and 'salad_recount.py run --spec /s.json --out /got' in s
    assert '--image img@sha256:x --groups 2 --cap 0.500 --max-min 25 --apply' in s
    assert stop[-1] == '--stop' and '--apply' not in stop and 'heavy-slot.sh' not in ' '.join(stop)


def test_mashine_ne_bolshe_zadanij_chem_prosit_zadanie():
    import salad_recount as SR
    assert SR.procs_mashiny({'procs': 3}, 8) == 3 and SR.procs_mashiny({}, 8) == 8 and SR.procs_mashiny({'procs': 99}, 8) == 8


def test_vsya_doroga_cherez_salad_recount(tmp_path, monkeypatch):
    """`paket` → настоящий `salad_recount.py run --local` → настоящий воркер пересчётов (свой корень путей) → файлы в папке товара."""
    import kit_worker as KW
    import salad_recount_worker as W
    tovar, kontekst = _tovar(tmp_path)
    state, wd, stop = KW.State(), KW.Watchdog(600, 600), threading.Event()
    engine = W.Engine(str(tmp_path / 'node'), 2, state, work=str(tmp_path))
    state.phase = 'ready'
    srv = KW.make_server(0, W.bound_handler(engine, state, wd, stop), host='127.0.0.1')
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    sha = subprocess.run(['git', '-C', ROOT, 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()
    monkeypatch.setattr(SL, 'sha_koda', lambda repo=ROOT: sha)
    nastoyashchee = SL.zadanie

    def zadanie(tmp, *a, **kw):
        sp = nastoyashchee(tmp, *a, **kw)
        kopiya = _kopiya_koda(sp['code_dir'])                  # вымышленного шага в git нет — везём кодом рабочей копии по тем же путям
        sp['common_files'] = sorted(os.path.join(d, f) for d, _s, ff in os.walk(kopiya) for f in ff)
        sp['code_paths'] = ['tools/scout/konveyer/__init__.py']
        sp['code_dir'] = os.path.join(tmp, 'kod-iz-git')
        return sp
    monkeypatch.setattr(SL, 'zadanie', zadanie)
    komandy = []

    def zapusk(cmd, log):
        komandy.append(cmd)
        lokalno = [sys.executable, *cmd[cmd.index(SL.INSTRUMENT):]]
        lokalno = [*lokalno[:lokalno.index('--image')], '--local', f'http://127.0.0.1:{srv.server_address[1]}']
        with open(log, 'ab') as f:
            return subprocess.run(lokalno, stdout=f, stderr=subprocess.STDOUT, cwd=ROOT, timeout=300).returncode
    try:
        n = {'obraz': 'img@sha256:x', 'procs': 2, 'potolok_pachki': 1.0}
        R = {'sh': {'modul': MODUL, 'vhod': ['glb_forma']}, 'pamyat': 2.0}
        zhurnal = []
        got = SL.paket('cvet', R, [tovar], kontekst, n, nomera=[N1, N2], log=zhurnal.append, zapusk=zapusk)
    finally:
        srv.shutdown()
    logi = []
    for d, _s, ff in os.walk(kontekst.papka_progona):
        for f in ff:
            if f == 'drajver.log':
                with open(os.path.join(d, f), encoding='utf-8') as fh:
                    logi.append(fh.read())
    assert got[N1] is not None, (zhurnal, logi)
    _proverit_itog(got[N1], tovar)
    assert len(komandy) == 1 and 'контроль совпал' in logi[0]


def test_gryaznye_dannye_ne_meshayut_a_kod_meshaet(tmp_path):
    repo = str(tmp_path / 'repo')

    def git(*a):
        subprocess.run(['git', '-C', repo, '-c', 'user.name=t', '-c', 'user.email=t@t', *a], capture_output=True, check=True)
    fajly = [*SL.NE_VLIYAYUT, 'tools/scout/rules/cvet.json']
    for rel in fajly:
        _zap(os.path.join(repo, rel), '{}')
    git('init', '-q')
    git('add', '-f', *fajly)
    git('commit', '-qm', 'x')
    for rel in SL.NE_VLIYAYUT:
        _zap(os.path.join(repo, rel), '{"novoe": 1}')
    assert len(SL.sha_koda(repo)) == 40
    _zap(os.path.join(repo, 'tools/scout/rules/cvet.json'), '{"porog": 1}')
    with pytest.raises(U.NeOtpravit, match='cvet.json'):
        SL.sha_koda(repo)


def test_nechego_slat_ili_gryaznyj_kod_instrument_ne_zovem(tmp_path, monkeypatch):
    tovar, kontekst = _tovar(tmp_path)
    R = {'sh': {'modul': MODUL, 'vhod': ['glb_forma']}, 'pamyat': 2.0}

    def nelzya(*a):
        raise AssertionError('инструмент не должен зваться')

    def gryazno(repo=ROOT):
        raise U.NeOtpravit('в коде непроведённые правки')
    monkeypatch.setattr(SL, 'sha_koda', gryazno)
    assert SL.paket('cvet', R, [tovar], kontekst, {'obraz': 'i'}, log=lambda *a: None, zapusk=nelzya) == {N1: None}
    kontekst.potracheno = kontekst.potolok
    assert SL.paket('cvet', R, [tovar], kontekst, {'obraz': 'i'}, log=lambda *a: None, zapusk=nelzya) == {N1: None}


if __name__ == '__main__':
    sys.exit(pytest.main([__file__, '-q', '-p', 'no:cacheprovider']))
