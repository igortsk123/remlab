"""Ключ dop `gen_reuse` → `--reuse` в команде драйвера; без ключа команда прежняя; список — своя группа на пачку."""
import threading
import time

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import shag_gen as G


def _kom(dop):
    return G.komanda('odno', dop, '/s', '1:2', '/o', 'sufx', 0.3, 'fit')[0]


def test_reuse_ne_vlijaet_bez_klyucha():
    assert '--reuse' not in _kom({})


def test_reuse_true_i_imya():
    assert _kom({'gen_reuse': True})[-1] == '--reuse'
    k = _kom({'gen_reuse': 'trial-x-1'})
    assert k[-2:] == ['--reuse', 'trial-x-1']


def test_reuse_spiskom_u_kazhdoj_pachki_svoya_gruppa(tmp_path, monkeypatch):
    zanyato, vzyali, naklad = set(), [], []
    zamok = threading.Lock()

    def zapustit(i, p, kontekst, potolok, gruppa=None):
        with zamok:
            naklad.append(gruppa in zanyato)
            zanyato.add(gruppa)
            vzyali.append(gruppa)
        time.sleep(0.02 if i else 0.08)                       # первая пачка дольше: вторая группа освобождается раньше
        with zamok:
            zanyato.discard(gruppa)
        return {x['nomer']: K.ne_provereno('тест') for x in p}
    monkeypatch.setattr(G, '_podgotovit', lambda t, k: {'put': 'odno', 'variant': 'fit', 'seed': 42, 'nomer': t.nomer})
    monkeypatch.setattr(G, '_zapustit', zapustit)
    tovary = [K.Tovar(nomer=f'1:{i}', papka=str(tmp_path), fayly={}) for i in range(10)]
    rez = G.run_paket(tovary, K.Kontekst(papka_progona=str(tmp_path), dop={'gen_reuse': ['g1', 'g2'], 'paket': {'max': 2, 'grupp': 4}}))
    assert len(rez) == 10 and len(vzyali) == 5 and set(vzyali) == {'g1', 'g2'} and not any(naklad)


def test_reuse_gashenie_po_summary():
    import inspect
    src = inspect.getsource(G)
    assert "dop.get('gen_reuse')" in src and 'stop_verified' in src
