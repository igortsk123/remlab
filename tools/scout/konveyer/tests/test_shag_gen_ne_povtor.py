"""Защита «посчитанный gen не оплачивается повторно» (❓20, пакет 12: драйвер остановили посреди пачки, новая папка прогона ничего не помнила — пачка ушла на Salad второй раз).
Ключ платного заказа пишется ДО запуска машины; следующий запуск в том же пакете находит целый файл с тем же ключом и берёт его за 0 долл. Без сети, Salad и денег."""
import json
import os

import numpy as np

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import shag_gen as G

NOMER, KOD = '112923:200', '112923_200'
DOP = {'gen_image': 'obraz-A@sha256:' + '1' * 64}


def _korobka(put):
    v = np.array([[x, y, z] for x in (-.5, .5) for y in (-.5, .5) for z in (-.5, .5)], np.float32)
    f = [0, 1, 3, 0, 3, 2, 4, 6, 7, 4, 7, 5, 0, 4, 5, 0, 5, 1, 2, 3, 7, 2, 7, 6, 0, 2, 6, 0, 6, 4, 1, 5, 7, 1, 7, 3]
    with open(put, 'wb') as fh:
        fh.write(G._glb_bytes(v, f))
    return str(put)


def _tovar(papka, rgba=b'foto-A'):
    papka.mkdir(parents=True, exist_ok=True)
    r = papka / 'rgba.png'
    r.write_bytes(rgba)
    return K.Tovar(nomer=NOMER, papka=str(papka), fayly={'rgba': str(r)})


def _zakaz(t, dop=DOP, variant='fit', seed=42):
    return {'tovar': t, 'nomer': NOMER, 'k': KOD, 'rgba': t.fayly['rgba'], 'put': 'odno', 'variant': variant, 'seed': seed, 'n_foto': 1, 'row': {}, 'obhod': '', 'popytka': {}}


def _paket_s_gotovym(tmp_path, dop=DOP, zapisat=True, variant='fit', seed=42):
    """Пакет: progon-a — первый запуск (остановили; файл лежит), progon-b — новый запуск того же пакета."""
    pervyj = _tovar(tmp_path / 'paket' / 'progon-a' / KOD)
    out = tmp_path / 'paket' / 'progon-a' / 'gen-paket' / 'out-x'
    out.mkdir(parents=True)
    _korobka(out / f'{KOD}-1024-{seed}-0-tex.glb')
    if zapisat:
        G._zapisat_zaprosy(str(out), [_zakaz(pervyj, dop, variant, seed)], dop)
    novyj = _tovar(tmp_path / 'paket' / 'progon-b' / KOD)
    return novyj, str(tmp_path / 'paket' / 'progon-b'), out


def _ne_zvat(*a, **k):
    raise AssertionError('машину не звать: посчитанное оплачивается один раз')


def test_ostanovlennyj_zapusk_ne_platitsya_vtoroj_raz(tmp_path):
    t, progon, out = _paket_s_gotovym(tmp_path)
    k = K.Kontekst(papka_progona=progon, suho=True, potolok=0.0, dop={**DOP, 'zapusk': _ne_zvat})
    assert G.gotovo_bez_mashiny(t, k)
    rez = G.run_paket([t], k)[NOMER]
    assert (rez.status, rez.dollary) == ('proshla', 0.0)
    assert rez.pasport['gen']['istochnik'] == str(out / f'{KOD}-1024-42-0-tex.glb')
    assert os.path.isfile(rez.vyhod['glb_syroy'])


def test_drugoj_zakaz_platitsya_zanovo(tmp_path):
    t, progon, _ = _paket_s_gotovym(tmp_path)
    for dop, rgba in (({**DOP, 'gen_image': 'obraz-B@sha256:' + '2' * 64}, None), ({**DOP, 'gen_worker_env': {'PIXTEX_SHAPE_FROM': 'k6'}}, None), (DOP, b'foto-B')):
        if rgba:
            t = _tovar(tmp_path / 'paket' / 'progon-c' / KOD, rgba)
        k = K.Kontekst(papka_progona=progon, dop=dop)
        assert not G.gotovo_bez_mashiny(t, k), (dop, rgba)


def test_drugoe_zerno_ne_beryot_chuzhoe(tmp_path):
    t, progon, _ = _paket_s_gotovym(tmp_path)
    t.popytka = {'seed_formy_plus': 1}
    assert not G.gotovo_bez_mashiny(t, K.Kontekst(papka_progona=progon, dop=DOP))


def test_peredelka_s_uzhe_oplachennym_zernom_beryot_gotovoe(tmp_path):
    t, progon, _ = _paket_s_gotovym(tmp_path, variant='fit+d1')
    t.popytka = {'seed_formy_plus': 1}
    k = K.Kontekst(papka_progona=progon, dop={**DOP, 'zapusk': _ne_zvat})
    rez = G.run_paket([t], k)[NOMER]
    assert rez.status == 'proshla' and rez.dollary == 0.0 and rez.pasport['gen']['seed'] == '42:fit+d1'


def test_bez_zapisi_zakaza_ne_beryom(tmp_path):
    t, progon, _ = _paket_s_gotovym(tmp_path, zapisat=False)          # старые папки без ключа: чей это заказ — неизвестно
    assert not G.gotovo_bez_mashiny(t, K.Kontekst(papka_progona=progon, dop=DOP))


def test_oborvannyj_fajl_ne_beryotsya(tmp_path):
    t, progon, out = _paket_s_gotovym(tmp_path)
    p = out / f'{KOD}-1024-42-0-tex.glb'
    p.write_bytes(p.read_bytes()[:-5])                                 # драйвер убит посреди записи
    assert not G.gotovo_bez_mashiny(t, K.Kontekst(papka_progona=progon, dop=DOP))


def test_narochnyj_povtor_klyuchom(tmp_path):
    t, progon, _ = _paket_s_gotovym(tmp_path)
    assert not G.gotovo_bez_mashiny(t, K.Kontekst(papka_progona=progon, dop={**DOP, 'gen_bez_zashchity': True}))


def test_chuzhoj_paket_ne_smotrim(tmp_path):
    t, _, _ = _paket_s_gotovym(tmp_path)
    drugoj = tmp_path / 'paket-drugoj' / 'progon-z'
    assert not G.gotovo_bez_mashiny(t, K.Kontekst(papka_progona=str(drugoj), dop=DOP))
    assert G.gotovo_bez_mashiny(t, K.Kontekst(papka_progona=str(drugoj), dop={**DOP, 'gen_poisk': [str(tmp_path / 'paket' / '*' / 'gen-paket' / 'out-*')]}))


def test_klyuch_zapisan_do_zapuska_mashiny(tmp_path):
    t = _tovar(tmp_path / 'progon' / KOD)
    videli = []

    def zapusk(cmd, log, env, cwd):
        out = os.path.join(str(tmp_path / 'progon'), 'gen-paket')
        for d in os.listdir(out):
            p = os.path.join(out, d, G.ZAPROSY)
            if d.startswith('out-') and os.path.isfile(p):
                with open(p, encoding='utf-8') as f:
                    videli.append(json.load(f))
        return 1
    k = K.Kontekst(papka_progona=str(tmp_path / 'progon'), dop={**DOP, 'zapusk': zapusk, 'gen_stop_pauza_s': 0})
    G._zapustit(0, [_zakaz(t)], k, 0.5)
    assert videli and videli[0][KOD] == G.klyuch_oplaty(DOP, 'odno', 'fit', t.fayly['rgba'], 42)


def test_zapisat_zaprosy_ne_ronyaet_progon(tmp_path):
    G._zapisat_zaprosy(str(tmp_path / 'net-takoj-papki'), [_zakaz(_tovar(tmp_path / 'x' / KOD))], DOP)      # нет папки — молча, прогон идёт


def test_gen_tex_align_zakaza_ne_beryot_oplachennyj_bazovyj(tmp_path):
    """Z102 (r9, 25.12): gen_tex_align='fit+d1' — другое зерно формы, ключ платного заказа другой: оплаченное базовое не берём (и наоборот — тот же ключ берётся)."""
    t, progon, out = _paket_s_gotovym(tmp_path)
    k = K.Kontekst(papka_progona=progon, suho=True, potolok=0.0, dop={**DOP, 'zapusk': _ne_zvat, 'gen_tex_align': 'fit+d1'})
    assert not G.gotovo_bez_mashiny(t, k)
    k2 = K.Kontekst(papka_progona=progon, suho=True, potolok=0.0, dop={**DOP, 'zapusk': _ne_zvat})
    assert G.gotovo_bez_mashiny(t, k2)

