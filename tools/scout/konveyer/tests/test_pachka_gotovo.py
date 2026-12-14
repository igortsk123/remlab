"""Счёт «готовых из 75» — по значкам страницы конвейеров, один на оба обхода."""
import os

from tools.scout.konveyer import pachka_gotovo as PG


def _stranica(tmp_path, vkladki: dict):
    telo = ''.join(f'<section data-k={k}><div class=sum>Из списка: к{k[1:]} 1/3 · годен 9</div>'
                   + ''.join(f'<div class=row data-n="{n}" data-v="{v}"><div class=h><b>{n}</b></div></div>' for n, v in stroki.items())
                   + '</section>' for k, stroki in vkladki.items())
    p = tmp_path / 'index.html'
    p.write_text(f'<!doctype html><body>{telo}</body>', encoding='utf-8')
    return p


def test_godnyj_hot_po_odnoj_doroge_i_odin_raz(tmp_path):
    p = _stranica(tmp_path, {'k1': {'1:1': 'ok', '1:2': 'brak', '1:3': 'net'},
                             'k2': {'1:1': 'ok', '1:2': 'ok', '1:3': 'zhdet_dir'}})
    r = PG.poschitat(str(p))
    assert (r['gotovo'], r['vsego'], r['po_konvejeram']) == (2, 3, {'k1': 1, 'k2': 2})


def test_zhdet_glaza_i_na_proverke_ne_gotovy(tmp_path):
    r = PG.poschitat(str(_stranica(tmp_path, {'k1': {'1:1': 'zhdet_dir', '1:2': 'proverka'}})))
    assert r['gotovo'] == 0 and r['vsego'] == 2


def test_stroka_i_pometka_staroj_stranicy(tmp_path):
    p = _stranica(tmp_path, {'k1': {'1:1': 'ok'}})
    r = PG.poschitat(str(p))
    assert 'годных товаров 1 из 1' in PG.stroka(r, r['kogda'] + 60) and '❗' not in PG.stroka(r, r['kogda'] + 60)
    assert '❗ страница устарела' in PG.stroka(r, r['kogda'] + 4 * 3600)


def test_net_stranicy_ili_strok(tmp_path, capsys):
    assert PG.poschitat(str(tmp_path / 'net.html')) is None
    assert PG.main([str(_stranica(tmp_path, {}))]) == 1
    assert 'не посчитана' in capsys.readouterr().out


def test_zapuskaetsya_bez_proekta(tmp_path):
    """Обходы зовут файл напрямую системным python3 — без пакета и зависимостей."""
    import subprocess
    import sys
    p = _stranica(tmp_path, {'k1': {'1:1': 'ok'}})
    o = subprocess.run([sys.executable, '-I', os.path.abspath(PG.__file__), str(p)], capture_output=True, text=True, cwd=tmp_path, timeout=60)
    assert o.returncode == 0 and 'годных товаров 1 из 1' in o.stdout
