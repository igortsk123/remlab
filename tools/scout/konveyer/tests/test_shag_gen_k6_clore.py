"""Конвейер 6 на Clore (Z99, директор 22.12): та же команда образа/графа к6 на втором драйвере; Salad не скачал образ (pull_slow, «машина застряла в creating») → та же пачка
сама уходит на Clore (P-072); кошелёк ниже порога — Clore не заказываем. Без сети, без машин, 0 долл.
    pytest tools/scout/konveyer/tests/test_shag_gen_k6_clore.py"""
import types

import pytest

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import pamyat as PM
from tools.scout.konveyer import run as R
from tools.scout.konveyer import shag_gen as G
from tools.scout.konveyer import shag_gen_k6 as G6
from tools.scout.konveyer import vzamen_clore as VZ

DIGEST = 'ghcr.io/igortsk123/mesh-pixal3d-trial@sha256:' + 'b' * 64
N1, N2 = '112923:100', '99272:200'


def _dop(ploshchadka='salad', **ostalnoe):
    k = types.SimpleNamespace(dop={'ploshchadka': ploshchadka, 'gen_image': DIGEST, **ostalnoe})
    G6._k6(k)
    return k.dop


def _komanda(dop):
    return G.komanda('odno', dop, '/stage', [N1], '/out', 'sfx', 1.0, 'fit', 42)[0]


def test_komanda_k6_na_clore_tot_zhe_obraz_graf_i_env():
    """Clore: драйвер `clore_driver.py trial`, образ и env к6 те же; ключи Salad (ждать машину, диск, предел минут) не берёт."""
    c, s = _komanda(_dop('clore', gen_storage_gib=80, gen_node_wait_min=180, gen_create_wait_min=60)), _komanda(_dop('salad'))
    assert c[3] == 'trial' and c[2].endswith('clore/clore_driver.py') and s[2].endswith('salad/trellis/trellis_trial.py')
    for cmd in (c, s):
        assert cmd[cmd.index('--image') + 1] == DIGEST and 'PIXTEX_SHAPE_FROM=k6' in cmd and 'PIXTEX_COMFY_QUANT=int8' in cmd
        assert cmd[cmd.index('--model') + 1] == 'pixal3d-tex'
    for klyuch in ('--max-min', '--node-wait-min', '--storage-gib', '--create-wait-min', '--reuse'):
        assert klyuch not in c, klyuch
    assert '--node-wait-min' in s and '--max-min' in s


def _pull_slow(nomer):
    return G._prichina([{'stopped_by': 'pull_slow', 'fail_classes': {'not_run': 1}, 'jobs': []}], [], 1, '/net/loga', nomer)


def _salad_ne_skachal(tovary, kontekst, **kw):
    return {t.nomer: K.ne_provereno(_pull_slow(t.nomer)) for t in tovary}


def _tovary():
    return [types.SimpleNamespace(nomer=n, papka='') for n in (N1, N2)]


def test_pull_slow_salad_stanovitsya_net_mashiny(monkeypatch, tmp_path):
    monkeypatch.setattr(G, 'run_paket', _salad_ne_skachal)
    rez = G6.run_paket(_tovary(), K.Kontekst(papka_progona=str(tmp_path), dop={'gen_image': DIGEST}))
    for n in (N1, N2):
        assert PM.NET_MASHINY.search(rez[n].prichina) and 'pull_slow' in rez[n].prichina and rez[n].status == 'ne_provereno', rez[n].prichina


def test_pull_slow_ne_tronuto_gde_ne_nado(monkeypatch, tmp_path):
    """Не трогаем: прошедший товар, иные остановки (потолок денег), сам Clore (повторно не уводим), не-Salad слова."""
    vse = {N1: K.Rezultat('proshla'), N2: K.ne_provereno(G._prichina([{'stopped_by': 'money', 'jobs': []}], [], 1, '/l', N2))}
    monkeypatch.setattr(G, 'run_paket', lambda t, k, **kw: vse)
    rez = G6.run_paket(_tovary(), K.Kontekst(papka_progona=str(tmp_path), dop={'gen_image': DIGEST}))
    assert rez[N1].prichina == '' and not PM.NET_MASHINY.search(rez[N2].prichina)
    monkeypatch.setattr(G, 'run_paket', _salad_ne_skachal)
    rez = G6.run_paket(_tovary(), K.Kontekst(papka_progona=str(tmp_path), dop={'gen_image': DIGEST, 'ploshchadka': 'clore'}))
    assert not PM.NET_MASHINY.search(rez[N1].prichina)


def _progon(tmp_path, monkeypatch, usd, stroki):
    vyzovy = []

    def fake(tovary, kontekst, **kw):
        pl = kontekst.dop.get('ploshchadka', 'salad')
        vyzovy.append((pl, sorted(t.nomer for t in tovary), kontekst.dop.get('gen_image'), kontekst.dop['gen_worker_env']['PIXTEX_SHAPE_FROM'], kontekst.clore_platno))
        if pl == 'salad':
            return _salad_ne_skachal(tovary, kontekst)
        return {t.nomer: K.Rezultat('proshla', dollary=0.3, dollary_clore=0.3) for t in tovary}

    monkeypatch.setattr(G, 'run_paket', fake)
    kontekst = K.Kontekst(papka_progona=str(tmp_path), potolok=2.0, dop={'gen_image': DIGEST, 'koshelek_clore': usd, 'vzamen_clore': True, 'stroka_direktoru': stroki.append})
    log = []
    sost = [types.SimpleNamespace(nomer=n, tovar=types.SimpleNamespace(nomer=n, papka='')) for n in (N1, N2)]       # как run.py: _vyzvat_paket + замена на Clore + «ждёт ресурса»
    out = R._vyzvat_paket(G6.run_paket, sost, kontekst, lambda *a: VZ.zamenit(*a, log=log.append))
    return vyzovy, out, '\n'.join(log)


def test_salad_ne_skachal_obraz_k6_pachka_na_clore(tmp_path, monkeypatch):
    stroki = []
    vyzovy, out, log = _progon(tmp_path, monkeypatch, 5.0, stroki)
    assert [v[0] for v in vyzovy] == ['salad', 'clore']
    pl, nomera, obraz, forma, platno = vyzovy[-1]
    assert (pl, nomera, obraz, forma, platno) == ('clore', [N1, N2], DIGEST, 'k6', True)       # тот же образ и граф, платный заказ (потолок > 0)
    assert all(out[n].status == 'proshla' and out[n].chisla['vzamen'] and out[n].dollary_clore == 0.3 for n in (N1, N2)) and not stroki
    assert 'уходит на Clore' in log


def test_koshelek_pust_clore_ne_zakazyvaem(tmp_path, monkeypatch):
    stroki = []
    vyzovy, out, log = _progon(tmp_path, monkeypatch, 0.2, stroki)
    assert 'clore' not in [v[0] for v in vyzovy]
    assert len(stroki) == 1 and stroki[0].startswith('❓ пополнить кошелёк Clore') and 'Clore не заказан' in out[N1].prichina
    assert PM.zhdet_li(out[N1].prichina) and out[N1].status == 'ne_provereno'
