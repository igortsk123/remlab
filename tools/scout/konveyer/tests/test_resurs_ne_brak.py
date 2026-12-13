"""Отказ по ресурсу (диск, слот, очередь) — «ждёт ресурса», не брак (T-20261213-disklow, владелец TG 2671). Общее место: `pamyat.zapustit` + `pamyat.po_resursu`."""
import errno
import types

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import pamyat as PM
from tools.scout.konveyer import pasport as P
from tools.scout.konveyer import run as R
from tools.scout.konveyer import zapas as ZP


def _pod_slotom(*komanda):
    return PM.zapustit([PM.HEAVY, 'test-resurs', '--min-gb', '0', '--cores', '1', '--short', '--', *komanda], capture_output=True, text=True, timeout=120)


def test_otkaz_slota_otlichim_ot_koda_komandy(disk_polon, monkeypatch):
    bylo = len(PM.OTKAZY)
    p = _pod_slotom('/bin/true')
    assert p.returncode == PM.RC_ZHDET and len(PM.OTKAZY) == bylo + 1 and 'диск' in PM.OTKAZY[-1][1], (p.returncode, p.stderr)
    monkeypatch.setenv('DISK_GUARD', '0')
    p = _pod_slotom('/bin/sh', '-c', 'exit 3')                      # свой код 3 команды (у shape_align — «позы нет») отказом не считается
    assert p.returncode == 3 and len(PM.OTKAZY) == bylo + 1, (p.returncode, p.stderr)


def _t(nomer, papka):
    return types.SimpleNamespace(nomer=nomer, papka=str(papka))


def test_otkaz_kasaetsya_tolko_nazvannyh_tovarov(tmp_path):
    a, b, c = _t('1:1', tmp_path / 'a'), _t('1:2', tmp_path / 'b'), _t('1:3', tmp_path / 'c')
    brak = K.Rezultat(status='ne_proshla', prichina='настоящий брак', dollary=0.1)
    n = len(PM.OTKAZY)
    PM.OTKAZY.append((['py', 'driver.py', '--skus', '1:1'], 'диск'))
    PM.OTKAZY.append((['py', 'shape_align.py', '--out', str(tmp_path / 'b' / 'x.glb')], 'слот'))
    out = PM.po_resursu({'1:1': brak, '1:2': brak, '1:3': brak}, [a, b, c], n)
    assert out['1:1'].prichina.startswith('ждёт ресурса: диск') and out['1:2'].prichina.startswith('ждёт ресурса: слот')
    assert out['1:3'] is brak and out['1:1'].dollary == 0.1 and 'было: настоящий брак' in out['1:1'].prichina
    proshla = K.Rezultat(status='proshla')
    assert PM.po_resursu({'1:1': proshla}, [a], n)['1:1'] is proshla


def test_konchilos_mesto_vnutri_shaga_tozhe_ne_brak(tmp_path):
    t = _t('1:1', tmp_path)

    def padaet(tovar, kontekst):
        raise OSError(errno.ENOSPC, 'No space left on device')

    assert R._vyzvat(padaet, t, None).prichina.startswith('ждёт ресурса: ')
    brak = R._vyzvat(lambda tovar, kontekst: K.Rezultat(status='ne_proshla', prichina='форма не та'), t, None)
    assert brak.status == 'ne_proshla' and brak.prichina == 'форма не та'


def test_slot_shaga_ne_dali_ne_sboj_i_ne_korobka(tmp_path, disk_polon):
    slot = PM.Slot('forma', 2.0, log=lambda s: None)
    st = types.SimpleNamespace(tovar=_t('1:1', tmp_path))
    r = R._vyzvat_odin({'pamyat': 2.0, 'sh': {}, 'f': None}, slot, st, None)
    assert r.status == 'ne_provereno' and r.prichina.startswith('ждёт ресурса: '), r
    pas = P.Pasport.otkryt(str(tmp_path), '1:1')
    for _ in range(ZP.SBOEV_DO_ZAPASA + 1):
        ZP.schitat_sboj(pas, 'gen', r.status, r.prichina)
    assert not pas.d.get('sboi')
    assert ZP.pochemu_nuzhna(types.SimpleNamespace(d={'sboi': {'put': 5}}, zapis=lambda imya: {'status': r.status, 'prichina': r.prichina}), {}, 15.0) == ''
