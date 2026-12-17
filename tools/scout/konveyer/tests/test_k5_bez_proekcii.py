"""К5.2 P3: пачка к5 при ВЫКЛЮЧЕННОЙ проекции — шаги dozalivka и cvet не должны вставать на «нет входа glb_proekciya» (баг р6, 17.12): `zamena_vhoda` даёт запасной вход,
а «только мерка» в cvet включается лишь от настоящего файла проекции. Оба положения выключателя `rules/k5-2.json: proekciya_foto`."""
from __future__ import annotations

import json
import os

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import run as R
from tools.scout.konveyer import shag_cvet as SC

KOREN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _cfg():
    with open(os.path.join(KOREN, 'shagi-k5.json'), encoding='utf-8') as f:
        return json.load(f)


def _papka(tmp_path, s_proekciej: bool):
    fayly = {}
    imena = ['glb_forma', 'rgba'] + (['glb_proekciya'] if s_proekciej else [])
    for imya in imena:
        p = tmp_path / K.IMYA_FAYLA[imya]
        p.write_bytes(b'x')
        fayly[imya] = str(p)
    return K.Tovar('112923:99', str(tmp_path), fayly)


def test_k5_zapasnoj_vhod_dlya_proekcii_stoit_v_konfige():
    cfg = _cfg()
    assert cfg['zamena_vhoda']['glb_proekciya'] == 'glb_forma'
    for imya in ('dozalivka', 'cvet'):
        assert 'glb_proekciya' in cfg['shagi'][imya]['vhod'], imya                      # вход объявлен — значит без запасного шаг встанет, как в баге


def test_vyklyuchatel_vykl_vhody_dozalivki_i_cveta_nahodyatsya_cvet_ne_tolko_merka(tmp_path):
    cfg, t = _cfg(), _papka(tmp_path, s_proekciej=False)
    for imya in ('dozalivka', 'cvet'):
        sh = cfg['shagi'][imya]
        R._podstavit_vhody(t, sh, cfg)
        net = [f for f in sh['vhod'] if f in ('glb_proekciya', 'glb_forma', 'rgba') and (f not in t.fayly or not os.path.isfile(t.fayly[f]))]
        assert net == [], (imya, net)                                                   # run.py: «нет входа от предыдущих шагов» не возникает
    assert t.fayly['glb_proekciya'] == t.fayly['glb_forma']                             # запасной — прежняя форма
    t.razresheno = frozenset(cfg['shagi']['cvet']['vhod'])
    assert SC._forma_vhod(t, K) == t.fayly['glb_forma']                                 # цвет берёт прежний вход
    assert SC._proekciya_zapisana(t, {'cvet_tolko_merka_posle_proekcii': True}) is False   # подставленный файл — не проекция: цвет правится как раньше


def test_vyklyuchatel_vkl_cvet_beret_fajl_proekcii_i_tolko_merit(tmp_path):
    cfg, t = _cfg(), _papka(tmp_path, s_proekciej=True)
    R._podstavit_vhody(t, cfg['shagi']['cvet'], cfg)
    t.razresheno = frozenset(cfg['shagi']['cvet']['vhod'])
    assert SC._forma_vhod(t, K) == t.fayly['glb_proekciya'] and os.path.basename(t.fayly['glb_proekciya']) == 'glb_proekciya.glb'
    assert SC._proekciya_zapisana(t, {'cvet_tolko_merka_posle_proekcii': True}) is True
    assert SC._proekciya_zapisana(t, {}) is False                                       # без ключа shagi-k5.json — как раньше, сдвиг


def test_vyklyuchatel_vkl_zalitoe_dozalivkoj_idyot_pervym(tmp_path):
    """Дозаливка поверх проекции записала настоящий glb_shvy — цвет берёт его (залитое), а не проекцию и не форму."""
    cfg, t = _cfg(), _papka(tmp_path, s_proekciej=True)
    p = tmp_path / K.IMYA_FAYLA['glb_shvy']
    p.write_bytes(b'y')
    t.fayly['glb_shvy'] = str(p)
    R._podstavit_vhody(t, cfg['shagi']['cvet'], cfg)
    t.razresheno = frozenset(cfg['shagi']['cvet']['vhod'])
    assert SC._forma_vhod(t, K) == str(p)
