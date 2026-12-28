"""Конвейер 6т (Z116, владелец TG 5155/5158): шаг gen — форма TRELLIS.2 в графе к6; образ по площадке (Salad — Dockerfile.k6t, Clore — k6-clore без весов),
образ к6 (Pixal3D, без TRELLIS.2) — отказ до машины; ключ готового отличается от к6; в паспорте сумма графа к6т. Без сети, Salad и денег."""
import os

import pytest

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import run as R
from tools.scout.konveyer import shag_gen as G
from tools.scout.konveyer import shag_gen_k6 as G6
from tools.scout.konveyer import shag_gen_k6t as G6T

KONV = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIGEST = 'ghcr.io/igortsk123/mesh-pixal3d-trial@sha256:' + 'c' * 64
NOMER, KOD = '112923:100', '112923_100'


def _tovar(tmp_path):
    papka = tmp_path / KOD
    papka.mkdir()
    (papka / 'rgba.png').write_bytes(b'x')
    return K.Tovar(nomer=NOMER, papka=str(papka), fayly={'rgba': str(papka / 'rgba.png')})


def _fake(videl):
    def fake(tovary, kontekst):
        videl['dop'] = dict(kontekst.dop)
        return {t.nomer: K.Rezultat(status='proshla', vyhod={}, pasport={'gen': {'graf_sha': 'k1'}}) for t in tovary}
    return fake


@pytest.mark.parametrize('obraz,chast', [('', 'нет digest'), ('ghcr.io/x/mesh-pixal3d-trial:k6t', 'нет digest'), (DIGEST + '\n', 'нет digest'),
                                         (G.IMAGE, 'образ конвейера 1'), (G.K6_IMAGE, 'нет весов TRELLIS.2')])
def test_bez_obraza_k6t_mashinu_ne_zapuskaem(tmp_path, monkeypatch, obraz, chast):
    monkeypatch.setattr(G6T, 'OBRAZ', '')
    monkeypatch.setattr(G, 'run_paket', lambda *a, **k: pytest.fail('машина запущена без образа к6т'))
    rez = G6T.run_paket([_tovar(tmp_path)], K.Kontekst(papka_progona=str(tmp_path), dop={'gen_image': obraz} if obraz else {}))
    assert rez[NOMER].status == 'ne_provereno' and chast in rez[NOMER].prichina


def test_salad_bez_sborki_obraza_ne_zapuskaem(tmp_path, monkeypatch):
    """Пока Dockerfile.k6t не собран (K6T_IMAGE пуст), Salad машину не берёт — «не подключено», денег 0."""
    monkeypatch.setattr(G6T, 'OBRAZ', '')
    monkeypatch.setattr(G, 'run_paket', lambda *a, **k: pytest.fail('машина Salad без образа к6т'))
    rez = G6T.run_paket([_tovar(tmp_path)], K.Kontekst(papka_progona=str(tmp_path), dop={}))
    assert rez[NOMER].status == 'ne_provereno' and 'не подключено' in rez[NOMER].prichina


def test_clore_obraz_k6_clore_klyuchi_k6t_summa_grafa_k6t(tmp_path, monkeypatch):
    videl = {}
    monkeypatch.setattr(G, 'run_paket', _fake(videl))
    rez = G6T.run_paket([_tovar(tmp_path)], K.Kontekst(papka_progona=str(tmp_path), dop={'ploshchadka': 'clore'}))
    env = videl['dop']['gen_worker_env']
    assert videl['dop']['gen_image'] == G.K6_CLORE_IMAGE and env == {'PIXTEX_SHAPE_FROM': 'k6t', 'PIXTEX_COMFY_QUANT': 'int8'}
    sha = rez[NOMER].pasport['gen']['graf_sha']
    assert sha == G6T.graf_sha() and sha not in ('neizvestno', G6.graf_sha()), 'в паспорте — сумма графа к6т, не к6'


def test_salad_obraz_k6t_i_yavnyj_glavnee(tmp_path, monkeypatch):
    videl = {}
    monkeypatch.setattr(G, 'run_paket', _fake(videl))
    monkeypatch.setattr(G6T, 'OBRAZ', DIGEST)
    t = _tovar(tmp_path)
    G6T.run_paket([t], K.Kontekst(papka_progona=str(tmp_path), dop={}))
    assert videl['dop']['gen_image'] == DIGEST
    yavnyj = DIGEST[:-1] + 'd'
    G6T.run_paket([t], K.Kontekst(papka_progona=str(tmp_path), dop={'gen_image': yavnyj, 'ploshchadka': 'clore'}))
    assert videl['dop']['gen_image'] == yavnyj


def test_komanda_drajvera_k6t():
    dop = G6._k6(K.Kontekst(papka_progona='/p', dop={'ploshchadka': 'clore'}), G6T.nastrojki(K.Kontekst(papka_progona='/p', dop={'ploshchadka': 'clore'}))).dop
    start, stop = G.komanda('odno', dop, '/s', NOMER, '/o', 'sufx', 0.3, 'fit')
    for kom in (start, stop):
        assert 'PIXTEX_SHAPE_FROM=k6t' in kom and 'PIXTEX_SHAPE_FROM=k6' not in kom and kom[kom.index('--image') + 1] == G.K6_CLORE_IMAGE


def test_klyuch_gotovogo_k6t_ne_k6(tmp_path):
    """Готовое к6 (Pixal3D) не выдаётся за к6т: вход шага (ключ gen) различается при том же образе."""
    t = _tovar(tmp_path)
    a = G6.vneshnij_vhod(t, K.Kontekst(papka_progona=str(tmp_path), dop={'gen_image': DIGEST}))
    b = G6T.vneshnij_vhod(t, K.Kontekst(papka_progona=str(tmp_path), dop={'gen_image': DIGEST}))
    assert a != b and b['gen_worker_env']['PIXTEX_SHAPE_FROM'] == 'k6t' and a['gen_worker_env']['PIXTEX_SHAPE_FROM'] == 'k6'


def test_k6_ne_tronut():
    assert G6.NASTROJKI['gen_worker_env'] == {'PIXTEX_SHAPE_FROM': 'k6', 'PIXTEX_COMFY_QUANT': 'int8'} and G6.OBRAZ == G.K6_IMAGE


def test_fajl_shagov_k6t_kak_k6_krome_gen():
    """к6т = к6, кроме gen (форма TRELLIS.2) и шага цвета: cvet сразу после forma, канон цвета в dop (как к3–к5), без рычага переделки (gen не пересчитывается)."""
    k6, k6t = R.zagruzit_konfig(os.path.join(KONV, 'shagi-k6.json')), R.zagruzit_konfig(os.path.join(KONV, 'shagi-k6t.json'))
    assert k6t['shagi']['gen']['modul'] == 'tools.scout.konveyer.shag_gen_k6t'
    assert k6t['pometka_vmesto_braka_s'] == 'cvet' and 'pometka_vmesto_braka_s' not in k6     # Z116 25.12: отказ проверки цвета — пометка глазу (у к6 шага цвета нет)
    assert k6t['poryadok'].index('chasti') == k6t['poryadok'].index('forma') + 1 and 'chasti' not in k6t['obyazatelnye']     # Z116 v2 шаг 5: части на форме до цвета, шаг не обязательный
    bez_cveta = {k: ([s for s in v if s not in ('cvet', 'chasti')] if k in ('poryadok', 'obyazatelnye') else v) for k, v in k6t.items()
                 if k not in ('_about', 'shagi', 'konvejer', 'dop', '_dop_about', 'pometka_vmesto_braka_s', '_pometka_vmesto_braka_s')}
    assert bez_cveta == {k: v for k, v in k6.items() if k not in ('_about', 'shagi', 'konvejer', 'dop', '_dop_about')}
    assert k6t['dop'] == {'cvet_tolko_po_chastyam': True, 'cvet_odin_cvet_bez_chastej': True, 'cvet_ochistka_posle': True, 'cvet_ochistka_setka': True, 'cvet_ochistka_vidimoe': False, 'forma_razmery_v_post': True, 'upak_normali_izlom': 35, 'upak_stupeni': [[4096, 92], [2048, 82], [1536, 80]]} and set(k6['dop']) == {'upak_kak_nesz', 'cvet_ne_menyat'}     # dop к6 — только настройки упаковки/цвета n13; у к6т они сверх (dop выше)
    assert k6t['poryadok'][k6t['poryadok'].index('chasti') + 1] == 'cvet' and k6t['obyazatelnye'][k6t['obyazatelnye'].index('forma') + 1] == 'cvet'
    cv = k6t['shagi']['cvet']
    assert cv['modul'] == 'tools.scout.konveyer.shag_cvet' and not cv['mashina'] and cv['ocenka_dollary'] == 0.0 and not cv.get('popytka')
    ch = k6t['shagi']['chasti']
    assert ch['modul'] == 'tools.scout.konveyer.shag_chasti' and ch['vhod'] == ['glb_forma'] and ch['mashina'] and ch['ocenka_dollary'] == 0.02
    assert 'chasti_gruppa' not in k6t['dop'], 'новую группу Salad без слова директора не заводим: берётся группа по умолчанию rules/chasti.json'
    up = {s: (v if s != 'upak' else {k: x for k, x in v.items() if k not in ('versiya', '_about')}) for s, v in k6t['shagi'].items()}
    assert k6t['shagi']['upak']['versiya'] == '2' and k6['shagi']['upak']['versiya'] == '1'     # Z167-n2: upak v2 (нормали, 4096/q92) — только к6т; к6 — прежний
    assert {s: v for s, v in up.items() if s not in ('gen', 'cvet', 'chasti')} == {s: (v if s != 'upak' else {k: x for k, x in v.items() if k not in ('versiya', '_about')}) for s, v in k6['shagi'].items() if s != 'gen'}
    assert {k: v for k, v in k6t['shagi']['gen'].items() if k != 'modul'} == {k: v for k, v in k6['shagi']['gen'].items() if k != 'modul'}
    assert not {'proekciya', 'dozalivka', 'shvy'} & set(k6t['shagi'])                            # краска — UltraTex графа; переноса пикселей фото нет (cvet лишь сдвигает цвет материала)
