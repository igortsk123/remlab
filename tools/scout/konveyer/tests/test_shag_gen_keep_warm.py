"""Ключ dop `gen_keep_warm` (тёплая машина к6, TG 4144/4145) → `--keep-warm N` в команде драйвера; только Salad; без ключа команда прежняя;
гашение по суффиксу не убивает тёплую группу, но если итога драйвера нет — гасим как раньше."""
from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import shag_gen as G


def _kom(dop, put='odno'):
    return G.komanda(put, dop, '/s', '1:2', '/o', 'sufx', 0.3, 'fit')[0]


def test_bez_klyucha_komanda_prezhnyaya():
    assert '--keep-warm' not in _kom({})
    assert _kom({}) == _kom({'gen_keep_warm': 0})


def test_klyuch_dayot_minuty_prostoya():
    k = _kom({'gen_keep_warm': 20})
    assert k[k.index('--keep-warm') + 1] == '20'


def test_na_clore_i_v_mv_ne_peredayotsya():
    assert '--keep-warm' not in _kom({'gen_keep_warm': 20, 'ploshchadka': 'clore', 'clore_cena_max_h': 0.5})
    assert '--keep-warm' not in _kom({'gen_keep_warm': 20}, put='mv')


def test_drajver_zakryl():
    assert G.drajver_zakryl([{'kept_warm': {'idle_min': 20}}, {'stop_verified': True}])
    assert not G.drajver_zakryl([])                                # драйвер упал без итога — гасим по суффиксу
    assert not G.drajver_zakryl([{'stop_verified': False}])


def _zapusk_s_itogom(tmp_path, monkeypatch, itog):
    import json
    import os
    vyzovy = []

    def zapusk(cmd, log, env, cwd):
        vyzovy.append(cmd)
        if '--stop-only' not in cmd and itog is not None:
            out = cmd[cmd.index('--out') + 1]
            os.makedirs(out, exist_ok=True)
            json.dump(itog, open(os.path.join(out, 'summary-trial-x.json'), 'w'))
        return 0
    monkeypatch.setattr(G, 'cube_glb', lambda p: open(p, 'wb').write(b'x'))
    monkeypatch.setattr(G.PM, 'ne_pogashena', lambda *a, **k: None)
    papka = tmp_path / 'p'
    papka.mkdir()
    (papka / 'rgba.png').write_bytes(b'x')
    tovar = K.Tovar(nomer='1:2', papka=str(papka), fayly={'rgba': str(papka / 'rgba.png')})
    x = {'k': '1_2', 'nomer': '1:2', 'rgba': str(papka / 'rgba.png'), 'row': {}, 'put': 'odno', 'variant': 'fit', 'seed': 42, 'popytka': 1, 'tovar': tovar}
    try:
        G._zapustit(0, [x], K.Kontekst(papka_progona=str(tmp_path), dop={'gen_keep_warm': 20, 'zapusk': zapusk, 'gen_stop_pauza_s': 0}), 1.0)
    except Exception:  # noqa: BLE001 — разбор итога после гашения тесту не нужен: важны только вызовы гашения
        pass
    assert vyzovy and '--keep-warm' in vyzovy[0]
    return [c for c in vyzovy if '--stop-only' in c]


def test_teplaya_ne_gasitsya_po_suffiksu(tmp_path, monkeypatch):
    assert _zapusk_s_itogom(tmp_path, monkeypatch, {'kept_warm': {'idle_min': 20}, 'stopped_by': 'done'}) == []


def test_bez_itoga_gasim_kak_ranshe(tmp_path, monkeypatch):
    assert len(_zapusk_s_itogom(tmp_path, monkeypatch, None)) == 1
