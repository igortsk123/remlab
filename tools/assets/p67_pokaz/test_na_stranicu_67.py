"""Z4458: тесты na_stranicu_67.py — проверки «Стало» одного товара на странице z167-n60-vse67 (копия, не прод). Всё на синтетической странице в tmp_path.
Запуск: pytest tools/assets/p67_pokaz/test_na_stranicu_67.py  (на cpu1 — через na-azure)."""
import hashlib
import html as HTML
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import na_stranicu_67 as N  # noqa: E402

T = 'n42'


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def _karta(num, bylo, stalo, proba):
    pe = {'was': ['m/o-n%d.glb?v=1' % num, 'Было'], 'new': ['m/n%d.glb?v=1' % num, 'Стало'], 'proba': ['m/p-n%d.glb?v=1' % num, 'Проба']}
    return ('<section class="pair" id="p%d"><h2>товар</h2><div class="row"><figure class="ref"><img src="f/n%d.jpg"></figure><figure>'
            '<model-viewer data-pe="%s" data-src="m/n%d.glb?v=1" camera-controls></model-viewer></figure></div></section>'
            % (num, num, HTML.escape(json.dumps(pe, ensure_ascii=False), quote=True), num))


@pytest.fixture
def mir(tmp_path):
    """страница с двумя карточками (42 — с переключателем, 7 — соседняя), файлы, новая модель и протокол"""
    tek = tmp_path / 'tek'
    (tek / 'm').mkdir(parents=True)
    (tek / 'f').mkdir()
    bylo, stalo_tek, proba = b'B' * 1000, b'S' * 1000, b'P' * 1000
    for num in (42, 7):
        (tek / 'f' / ('n%d.jpg' % num)).write_bytes(b'jpg')
        (tek / 'm' / ('o-n%d.glb' % num)).write_bytes(bylo)
        (tek / 'm' / ('n%d.glb' % num)).write_bytes(stalo_tek)
        (tek / 'm' / ('p-n%d.glb' % num)).write_bytes(proba)
    (tek / 'index.html').write_text('<html><body><main>' + _karta(7, 0, 0, 0) + _karta(42, 0, 0, 0) + '</main></body></html>', encoding='utf-8')
    novaya = b'N' * 1020
    stalo = tmp_path / 'novaya.glb'
    stalo.write_bytes(novaya)
    stage = tmp_path / 'stage.json'
    stage.write_text(json.dumps({'stage': 'tkan', 'product_id': T, 'status': 'OK', 'input_sha256': _sha(stalo_tek), 'output_sha256': _sha(novaya)}), encoding='utf-8')
    return {'tek': str(tek), 'stalo': str(stalo), 'stage': str(stage), 'out': str(tmp_path / 'out'), 'tmp': tmp_path, 'novaya': novaya, 'stalo_tek': stalo_tek}


def _stage_izmenit(mir, **kw):
    d = json.load(open(mir['stage'], encoding='utf-8'))
    d.update(kw)
    open(mir['stage'], 'w', encoding='utf-8').write(json.dumps(d))


def _sobrat(mir, **kw):
    return N.sobrat(mir['tek'], kw.pop('tovar', T), mir['stalo'], mir['stage'], mir['out'], **kw)


def test_polnaya_sborka_stalo_vstalo_a_bylo_i_sosed_cely(mir):
    p = _sobrat(mir)
    assert p['status'] == 'OK' and p['problemy'] == []
    out = mir['out']
    assert open(os.path.join(out, p['stalo_fajl']), 'rb').read() == mir['novaya']
    html = open(os.path.join(out, 'index.html'), encoding='utf-8').read()
    k = N.naiti_kartochku(html, T)
    pe, _ = N.chitat_pe(k[2])
    assert N.bez_zaprosa(pe['new'][0]) == p['stalo_fajl'] and p['stalo_fajl'].startswith('m/n42-')
    assert pe['was'][0].startswith('m/o-n42.glb') and pe['proba'][0].startswith('m/p-n42.glb')
    assert 'data-src="%s"' % pe['new'][0] in k[2]
    # сосед не тронут, текущая страница не изменилась
    k7_новая = N.naiti_kartochku(html, 'n7')[2]
    k7_старая = N.naiti_kartochku(open(os.path.join(mir['tek'], 'index.html'), encoding='utf-8').read(), 'n7')[2]
    assert k7_новая == k7_старая
    assert open(os.path.join(mir['tek'], 'm', 'n42.glb'), 'rb').read() == mir['stalo_tek']
    assert os.path.isfile(os.path.join(out, 'm', 'o-n42.glb')) and os.path.isfile(os.path.join(out, 'f', 'n7.jpg'))


def test_rezhim_odna_kladet_tolko_nuzhnoe(mir):
    p = _sobrat(mir, rezhim='odna')
    assert p['status'] == 'OK'
    out = mir['out']
    assert not os.path.exists(os.path.join(out, 'm', 'o-n7.glb')) and not os.path.exists(os.path.join(out, 'f', 'n7.jpg'))
    assert os.path.isfile(os.path.join(out, 'm', 'o-n42.glb')) and os.path.isfile(os.path.join(out, 'm', 'p-n42.glb')) and os.path.isfile(os.path.join(out, 'f', 'n42.jpg'))
    assert 'id="p7"' not in open(os.path.join(out, 'index.html'), encoding='utf-8').read()


def test_sha_ne_sovpadaet_s_protokolom_otkaz_i_nichego_ne_pishet(mir):
    _stage_izmenit(mir, output_sha256='0' * 64)
    with pytest.raises(ValueError, match='sha256'):
        _sobrat(mir)
    assert not os.path.exists(mir['out'])


def test_tovar_v_protokole_drugoj(mir):
    _stage_izmenit(mir, product_id='n7')
    with pytest.raises(ValueError, match='product_id'):
        _sobrat(mir)


def test_status_ne_ok(mir):
    _stage_izmenit(mir, status='BRAK', prichina='форма')
    with pytest.raises(ValueError, match='статус BRAK'):
        _sobrat(mir)


def test_ves_bolshe_5_mb_otkaz(mir):
    bol = b'X' * (N.V.MAKS_BAYT + 1)
    open(mir['stalo'], 'wb').write(bol)
    _stage_izmenit(mir, output_sha256=_sha(bol))
    with pytest.raises(ValueError, match='5'):
        _sobrat(mir)


def test_ves_rovno_5_mb_prohodit(mir):
    r = b'X' * N.V.MAKS_BAYT
    open(mir['stalo'], 'wb').write(r)
    _stage_izmenit(mir, output_sha256=_sha(r))
    p = _sobrat(mir)
    assert p['status'] == 'OK' and any('вес +' in s for s in p['preduprezhdeniya'])


def test_rost_bolshe_5_procentov_tolko_pometka(mir):
    r = b'X' * 1100
    open(mir['stalo'], 'wb').write(r)
    _stage_izmenit(mir, output_sha256=_sha(r))
    p = _sobrat(mir)
    assert p['status'] == 'OK'
    assert p['svedeniya']['ves_pometka'] == 'вес +10,0 % к «Было»'
    assert 'вес +10,0 %' in open(os.path.join(mir['out'], 'index.html'), encoding='utf-8').read()


def test_rost_rovno_5_procentov_bez_pometki(mir):
    r = b'X' * 1050
    open(mir['stalo'], 'wb').write(r)
    _stage_izmenit(mir, output_sha256=_sha(r))
    assert 'ves_pometka' not in _sobrat(mir)['svedeniya']


def test_vhod_etapa_ne_ravnyj_pokazannomu_preduprezhdenie(mir):
    _stage_izmenit(mir, input_sha256='a' * 64)
    p = _sobrat(mir)
    assert p['status'] == 'OK' and any('вход этапа' in s for s in p['preduprezhdeniya'])


def test_net_kartochki_tovara(mir):
    with pytest.raises(ValueError, match='нет карточки'):
        _sobrat(mir, tovar='n99')


def test_net_pereklyuchatelya(mir):
    h = open(os.path.join(mir['tek'], 'index.html'), encoding='utf-8').read().replace('data-pe=', 'data-x=')
    open(os.path.join(mir['tek'], 'index.html'), 'w', encoding='utf-8').write(h)
    with pytest.raises(ValueError, match='переключателя'):
        _sobrat(mir)


def test_net_fajla_bylo(mir):
    os.remove(os.path.join(mir['tek'], 'm', 'o-n42.glb'))
    with pytest.raises(ValueError, match='версии was'):
        _sobrat(mir)


def test_put_versii_s_vykhodom_za_papku_otkaz(mir):
    h = open(os.path.join(mir['tek'], 'index.html'), encoding='utf-8').read().replace('m/o-n42.glb', '../o-n42.glb')
    open(os.path.join(mir['tek'], 'index.html'), 'w', encoding='utf-8').write(h)
    with pytest.raises(ValueError, match='небезопасный'):
        _sobrat(mir)


def test_out_ne_vnutri_tekushchej_i_ne_zanyat(mir):
    with pytest.raises(ValueError, match='совпадает|вложена'):
        N.sobrat(mir['tek'], T, mir['stalo'], mir['stage'], os.path.join(mir['tek'], 'novaya'))
    os.makedirs(mir['out'])
    open(os.path.join(mir['out'], 'x'), 'w').write('1')
    with pytest.raises(ValueError, match='не пуста'):
        _sobrat(mir)


def test_stage_bitoj_json_i_bez_fajla_stalo(mir):
    open(mir['stage'], 'w').write('{не json')
    with pytest.raises(ValueError, match='stage.json'):
        _sobrat(mir)
    os.remove(mir['stalo'])
    with pytest.raises(ValueError):
        _sobrat(mir)


def test_proverka_stranicy_lovit_podmenu_posle_sborki(mir):
    p = _sobrat(mir)
    with open(os.path.join(mir['out'], p['stalo_fajl']), 'wb') as f:
        f.write(b'podmena')
    assert any('sha256' in s for s in N.proverit_stranicu(mir['out'], T, p['svedeniya']))
    with open(os.path.join(mir['out'], 'm', 'o-n42.glb'), 'wb') as f:
        f.write(b'drugoe')
    assert any('«Было»' in s for s in N.proverit_stranicu(mir['out'], T, p['svedeniya']))


def test_main_kody_vozvrata(mir, capsys):
    a = ['--tekushchaya', mir['tek'], '--tovar', T, '--stalo', mir['stalo'], '--stage', mir['stage'], '--out', mir['out'], '--rezhim', 'odna']
    assert N.main(a) == 0
    assert 'статус OK' in capsys.readouterr().out
    assert N.main(a) == 2      # папка уже занята
    assert 'ОТКАЗ' in capsys.readouterr().out


def test_paket_json_i_pometka_na_stranice(mir):
    p = _sobrat(mir)
    pj = json.load(open(os.path.join(mir['out'], 'paket-stalo.json'), encoding='utf-8'))
    assert pj['status'] == 'OK' and pj['svedeniya']['stalo_sha256'] == _sha(mir['novaya'])
    assert 'не прод' in open(os.path.join(mir['out'], 'index.html'), encoding='utf-8').read()
    assert p['rezhim'] == 'polnaya'


def test_porogi_iz_edinogo_istochnika():
    assert N.V.MAKS_BAYT == 5 * 1024 * 1024 and N.V.MAKS_PRIROST_PROC == 5
    assert 'n4' not in open(os.path.join(os.path.dirname(N.__file__), 'na_stranicu_67.py'), encoding='utf-8').read().split('"""')[2]
