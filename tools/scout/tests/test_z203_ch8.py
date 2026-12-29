"""Z203 ч.8 (по Z205 G1–G3): файл конвейера к1 не перебивает боевую модель и доезжает до выкладки. Без базы, сети и платного.

  G1 `mesh_bind.pick_generation` / `current_generations` — выключатель MESH_BIND_BY_PICK (по умолчанию выкл.);
  G2 `mesh_publish.extra_skus` / `ready_skus(extra=)` — `--extra-skus` (по умолчанию пусто);
  G3 `gallery_build.select(battle_first=)` — боевая раньше конвейерной без файла привязки (по умолчанию выкл.)."""
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SC = os.path.join(HERE, '..')
sys.path[:0] = [os.path.join(SC, 'salad'), SC]
import mesh_bind as MB  # noqa: E402
import mesh_publish as MPUB  # noqa: E402
import gallery_build as GB  # noqa: E402

SKU = '93965:3620374419694125847'


def gen(key, at='2026-12-29 10:00:00+00'):
    return (SKU, key, 'job', at, '', '/p/' + key)


def cand(key, rk, status, origin, pipeline, photo_ok=True, at='2026-12-29 10:00:00+00'):
    return {'gen': gen(key, at), 'revision_key': rk, 'status': status, 'origin': origin, 'pipeline': pipeline,
            'photo_ok': photo_ok, 'at': at}


H = dict(rk=SKU + '|aaaa|v1', status='generated', origin='hunyuan-salad', pipeline='v1')
K = dict(rk=SKU + '|aaaa|k1v1', status='accepted', origin='konveyer-k1', pipeline='k1v1')


# ---- G1 ----
def test_g1_vyklyuchatel_strogo_1():
    assert MB.by_pick_enabled({}) is False
    assert MB.by_pick_enabled({'MESH_BIND_BY_PICK': 'true'}) is False
    assert MB.by_pick_enabled({'MESH_BIND_BY_PICK': '0'}) is False
    assert MB.by_pick_enabled({'MESH_BIND_BY_PICK': '1'}) is True


def test_g1_novyj_fajl_k1_ne_pereb_boevuyu():
    h = cand('H1', H['rk'], H['status'], H['origin'], H['pipeline'], at='2026-12-01 10:00:00+00')
    k = cand('K1', K['rk'], K['status'], K['origin'], K['pipeline'], at='2026-12-29 10:00:00+00')   # k1 НОВЕЕ
    assert MB.pick_generation([k, h])[1] == 'H1'


def test_g1_tolko_k1_ili_boevoe_staroe_foto():
    k = cand('K1', K['rk'], K['status'], K['origin'], K['pipeline'])
    assert MB.pick_generation([k])[1] == 'K1'
    h_old = cand('H1', H['rk'], H['status'], H['origin'], H['pipeline'], photo_ok=False)
    assert MB.pick_generation([h_old, k])[1] == 'K1'            # боевая сделана по старому фото — к1 по текущему
    k_old = cand('K1', K['rk'], K['status'], K['origin'], K['pipeline'], photo_ok=False)
    assert MB.pick_generation([h_old, k_old])[1] == 'H1'        # ни у кого текущего фото — прежний порядок (stale решит инвариант)


def test_g1_vnutri_revizii_samoe_novoe_pokolenie():
    a = cand('K_old', K['rk'], K['status'], K['origin'], K['pipeline'], at='2026-12-28 10:00:00+00')
    b = cand('K_new', K['rk'], K['status'], K['origin'], K['pipeline'], at='2026-12-29 10:00:00+00')
    assert MB.pick_generation([a, b])[1] == 'K_new'
    assert MB.pick_generation([]) is None


class _R:
    def __init__(self, out):
        self.returncode, self.stdout, self.stderr = 0, out, ''


def test_g1_po_umolchaniyu_k1_zaprosa_net(monkeypatch):
    monkeypatch.delenv('MESH_BIND_BY_PICK', raising=False)
    rows = ['\x1f'.join(gen('H1')) ]
    monkeypatch.setattr(subprocess, 'run', lambda *a, **k: _R('\n'.join(rows)))
    monkeypatch.setattr(MB, 'konveyer_generations', lambda: pytest.fail('без выключателя к1-запрос не нужен'))
    assert [r[1] for r in MB.current_generations()] == ['H1']


def test_g1_s_vyklyuchatelem_podmenyaet_tolko_tovary_k1(monkeypatch):
    monkeypatch.setenv('MESH_BIND_BY_PICK', '1')
    other = ('1:2', 'X1', 'job', '2026-12-01 10:00:00+00', '', '/p/X1')
    rows = ['\x1f'.join(gen('K_new')), '\x1f'.join(other)]
    monkeypatch.setattr(subprocess, 'run', lambda *a, **k: _R('\n'.join(rows)))
    monkeypatch.setattr(MB, 'konveyer_generations', lambda: {SKU: gen('H1')})
    got = {r[0]: r[1] for r in MB.current_generations()}
    assert got == {SKU: 'H1', '1:2': 'X1'}


# ---- G2 ----
def test_g2_bez_klyucha_pusto():
    assert MPUB.extra_skus([], {}) == set()


def test_g2_spisok_fajl_i_env(tmp_path):
    assert MPUB.extra_skus(['--extra-skus', SKU + ',1:2'], {}) == {SKU, '1:2'}
    f = tmp_path / 'x.txt'
    f.write_text(SKU.replace(':', '_') + '\n1:2\n')
    assert MPUB.extra_skus(['--extra-skus', str(f)], {}) == {SKU, '1:2'}
    assert MPUB.extra_skus([], {'MESH_PUBLISH_EXTRA_SKUS': SKU}) == {SKU}


def test_g2_plokhoe_znachenie_otkaz():
    with pytest.raises(ValueError):
        MPUB.extra_skus(['--extra-skus', 'abc'], {})
    with pytest.raises(ValueError):
        MPUB.extra_skus(['--extra-skus'], {})


def test_g2_extra_beretsya_tolko_ready_i_vne_komplektov(monkeypatch):
    out = f'{SKU}~\n9:9~\n7:7~\n'          # ready: шкаф, 9:9 (комплект), 7:7 (чужой, ни в комплекте, ни в extra)
    monkeypatch.setattr(subprocess, 'run', lambda *a, **k: _R(out))
    monkeypatch.setattr(MPUB, 'want_skus', lambda files: {'9:9'})
    assert MPUB.ready_skus(['f'], None) == {'9:9'}                         # прежний отбор: шкафа нет
    assert MPUB.ready_skus(['f'], None, {SKU}) == {'9:9', SKU}             # с extra — шкаф есть, 7:7 по-прежнему нет
    assert MPUB.ready_skus(['f'], None, {'5:5'}) == {'9:9'}                # extra без ready (нет в выдаче) не появляется


# ---- G3 ----
def ent(d, konveyer):
    return {'dir': d, 'sku': SKU, 'owner_reject': False, 'role_mesh': True, 'has_glb': True, 'konveyer': konveyer}


def test_g3_po_umolchaniyu_svezhest_kak_ranshe():
    entries = [ent('/k1/', True), ent('/h/', False)]                       # к1 свежее (идёт первым)
    chosen, how = GB.select(entries, None, {}, False)
    assert chosen[SKU] == '/k1/' and how[SKU] == 'mtime'


def test_g3_battle_first_boevaya_ranshe_konvejernoj():
    entries = [ent('/k1/', True), ent('/h/', False)]
    chosen, how = GB.select(entries, None, {}, False, battle_first=True)
    assert chosen[SKU] == '/h/'
    only_k1, _ = GB.select([ent('/k1/', True)], None, {}, False, battle_first=True)
    assert only_k1[SKU] == '/k1/'                                          # боевой нет — конвейерная показывается


def test_g3_privyazka_glavnee():
    entries = [ent('/k1/', True), ent('/h/', False)]
    chosen, how = GB.select(entries, None, {SKU: '/k1/'}, True, battle_first=True)
    assert chosen[SKU] == '/k1/' and how[SKU] == 'binding'
