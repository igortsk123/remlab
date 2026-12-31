"""Z2455 · udalit_cpu1.py: удаление проверенного дубля на cpu1 — только по списку корней, сверке Blob, имени и свежести. Подставные каталоги."""
import importlib.util
import os
import sys
from datetime import datetime, timezone

import pytest

_P = os.path.join(os.path.dirname(__file__), '..', 'udalit_cpu1.py')
_spec = importlib.util.spec_from_file_location('udalit_cpu1', _P)
U = importlib.util.module_from_spec(_spec)
sys.modules['udalit_cpu1'] = U
_spec.loader.exec_module(U)

DATA = '2026-12-27'
KONEC = datetime(2026, 12, 27, 19, 12, tzinfo=timezone.utc).timestamp()     # строка TSV «19:12»
STARO = KONEC - 7 * 86400
NOVOE = KONEC + 3600


@pytest.fixture
def mir(tmp_path, monkeypatch):
    t = tmp_path.resolve()
    (t / 'k1').mkdir()
    (t / 'tp').mkdir()
    monkeypatch.setattr(U, 'KORNI', [str(t / 'k1')])
    monkeypatch.setattr(U, 'VREMENNYE', [str(t / 'tp')])
    monkeypatch.setattr(U, 'ZAPRESHCHENO', [str(t / 'k1' / 'zapret')])
    monkeypatch.setattr(U, 'ZAMENY_PO_UMOLCHANIYU', [])
    return t


def fail(put, razmer=1000, vozrast=STARO):
    os.makedirs(os.path.dirname(put), exist_ok=True)
    with open(put, 'wb') as f:
        f.write(b'x' * razmer)
    os.utime(put, (vozrast, vozrast))
    return put


def tsv(tmp, stroki, imya='sverka-blob.tsv'):
    p = tmp / imya
    sh = '\t'.join(['источник', 'blob', 'файлов', 'ГиБ', 'md5', 'md5blob', 'совпало', 'уровень', 'назад', 'блоков', 'сек', 'МБ/с', 'время UTC'])
    with open(p, 'w', encoding='utf-8') as f:
        f.write(sh + '\n')
        for put, sov, ur, sek, vr in stroki:
            f.write('\t'.join([put, 'arhiv/x', '3', '0.1', 'aa', 'aa', sov, ur, '-', '1', str(sek), '5', vr]) + '\n')
    return str(p)


def zapusk(mir, papki, strokisv=None, *dop):
    spisok = mir / 'spisok.txt'
    spisok.write_text('\n'.join(papki) + '\n', encoding='utf-8')
    sv = tsv(mir, strokisv if strokisv is not None else [(p, 'да', 'Cold', 10, '19:12') for p in papki])
    return U.main([str(spisok), '--sverka', sv, '--zhurnal', str(mir / 'zh.log'), '--data-zalivki', DATA, *dop])


def test_dry_run_nichego_ne_udalyaet_i_pishet_zhurnal(mir, capsys):
    a = fail(str(mir / 'k1' / 'p1' / 'a.txt'))
    assert zapusk(mir, [str(mir / 'k1' / 'p1')]) == 0
    assert os.path.exists(a)
    zh = (mir / 'zh.log').read_text(encoding='utf-8')
    assert 'сухо' in zh and 'p1' in zh and 'УДАЛЕНИЕ' not in zh
    assert 'удалил бы 1 файлов' in capsys.readouterr().out


def test_apply_udalyaet_pokrytyj_staryj_fail_i_pustye_papki(mir):
    a = fail(str(mir / 'k1' / 'p1' / 'sub' / 'a.txt'))
    b = fail(str(mir / 'k1' / 'p1' / 'b.txt'))
    assert zapusk(mir, [str(mir / 'k1' / 'p1')], None, '--apply') == 0
    assert not os.path.exists(a) and not os.path.exists(b)
    assert not os.path.exists(mir / 'k1' / 'p1')                       # пустая папка убрана, корень k1 цел
    assert os.path.isdir(mir / 'k1')
    assert 'удаление' in (mir / 'zh.log').read_text(encoding='utf-8')


@pytest.mark.parametrize('imya', ['Hunyuan_model.glb', 'x-SALAD-1.bin', 'vladelec.txt', 'a/VladElec/z.txt'])
def test_imena_stop_slov_ostayutsya(mir, imya):
    f = fail(str(mir / 'k1' / 'p1' / imya))
    obychnyj = fail(str(mir / 'k1' / 'p1' / 'ok.txt'))
    zapusk(mir, [str(mir / 'k1' / 'p1')], None, '--apply')
    assert os.path.exists(f) and not os.path.exists(obychnyj)


def test_fail_novee_zalivki_ostayotsya(mir):
    novyj = fail(str(mir / 'k1' / 'p1' / 'novyj.txt'), vozrast=NOVOE)
    staryj = fail(str(mir / 'k1' / 'p1' / 'staryj.txt'))
    zapusk(mir, [str(mir / 'k1' / 'p1')], None, '--apply')
    assert os.path.exists(novyj) and not os.path.exists(staryj)


def test_zapas_pered_nachalom_zalivki(mir):
    # заливка шла 10 с и закончилась в 19:12 → начало 19:11:50, запас 120 с: файл, изменённый за 60 с до конца, ОСТАЁТСЯ
    spor = fail(str(mir / 'k1' / 'p1' / 'spor.txt'), vozrast=KONEC - 60)
    zapusk(mir, [str(mir / 'k1' / 'p1')], None, '--apply')
    assert os.path.exists(spor)


def test_net_stroki_sverki_ili_ne_da_ili_ne_cold_ostayotsya(mir):
    p1, p2, p3 = (str(mir / 'k1' / n) for n in ('p1', 'p2', 'p3'))
    a, b, c = fail(p1 + '/a.txt'), fail(p2 + '/a.txt'), fail(p3 + '/a.txt')
    sv = [(p2, 'НЕТ', 'Cold', 10, '19:12'), (p3, 'да', 'Hot', 10, '19:12')]
    zapusk(mir, [p1, p2, p3], sv, '--apply')
    assert all(os.path.exists(x) for x in (a, b, c))


def test_stroka_na_podpapku_pokryvaet_tolko_ee_fajly(mir):
    p = str(mir / 'k1' / 'p1')
    pokryt = fail(p + '/mcp/a.txt')
    ne_pokryt = fail(p + '/drugoe/b.txt')
    korn = fail(p + '/c.txt')
    zapusk(mir, [p], [(p + '/mcp', 'да', 'Cold', 10, '19:12')], '--apply')
    assert not os.path.exists(pokryt) and os.path.exists(ne_pokryt) and os.path.exists(korn)


def test_stroka_na_odin_fail(mir):
    p = str(mir / 'k1' / 'p1')
    a, b = fail(p + '/a.txt'), fail(p + '/b.txt')
    zapusk(mir, [p], [(a, 'да', 'Cold', 10, '19:12')], '--apply')
    assert not os.path.exists(a) and os.path.exists(b)


def test_zamena_prefiksa_istochnika(mir):
    a = fail(str(mir / 'k1' / 'p1' / 'a.txt'))
    sv = [('/home/remlab/arhiv-pakardev/p1', 'да', 'Cold', 10, '19:12')]
    zapusk(mir, [str(mir / 'k1' / 'p1')], sv, '--zamena', f'/home/remlab/arhiv-pakardev={mir / "k1"}', '--apply')
    assert not os.path.exists(a)


@pytest.mark.parametrize('tip', ['vne', 'koren', 'zapret', 'otnositelnyj', 'net'])
def test_put_vne_spiska_korney_otkaz(mir, tip, capsys):
    chuzhoj = mir / 'chuzhoj'
    f = fail(str(chuzhoj / 'a.txt'))
    (mir / 'k1' / 'zapret').mkdir()
    z = fail(str(mir / 'k1' / 'zapret' / 'a.txt'))
    put = {'vne': str(chuzhoj), 'koren': str(mir / 'k1'), 'zapret': str(mir / 'k1' / 'zapret'),
           'otnositelnyj': 'k1/p1', 'net': str(mir / 'k1' / 'net-takoj')}[tip]
    zapusk(mir, [put], [(put, 'да', 'Cold', 10, '19:12'), (str(mir / 'k1'), 'да', 'Cold', 10, '19:12')], '--apply')
    assert os.path.exists(f) and os.path.exists(z)
    assert 'ОТКАЗ' in capsys.readouterr().out


def test_simlink_vmesto_papki_otkaz(mir, capsys):
    real = mir / 'chuzhoj'
    f = fail(str(real / 'a.txt'))
    os.symlink(real, mir / 'k1' / 'lnk')
    zapusk(mir, [str(mir / 'k1' / 'lnk')], None, '--apply')
    assert os.path.exists(f)
    assert 'папка — симлинк' in capsys.readouterr().out


def test_simlink_vnutri_ostayotsya_i_cel_ne_trogaetsya(mir):
    p = mir / 'k1' / 'p1'
    cel = fail(str(mir / 'cel.txt'))
    (p).mkdir()
    os.symlink(cel, p / 'lnk')
    os.utime(p / 'lnk', (STARO, STARO), follow_symlinks=False)   # старая ссылка: иначе её оставит «новее заливки», а не правило про симлинки
    zapusk(mir, [str(p)], None, '--apply')
    assert os.path.islink(p / 'lnk') and os.path.exists(cel)


def test_papku_derzhit_cwd_otkaz(mir, capsys):
    p = mir / 'k1' / 'p1'
    a = fail(str(p / 'a.txt'))
    staryj = os.getcwd()
    os.chdir(p)
    try:
        zapusk(mir, [str(p)], None, '--apply')
    finally:
        os.chdir(staryj)
    assert os.path.exists(a)
    assert 'держит процесс' in capsys.readouterr().out


def test_papku_derzhit_otkrytyj_fail_otkaz(mir, capsys):
    a = fail(str(mir / 'k1' / 'p1' / 'a.txt'))
    with open(a, 'rb'):
        zapusk(mir, [str(mir / 'k1' / 'p1')], None, '--apply')
    assert os.path.exists(a)
    assert 'держит процесс' in capsys.readouterr().out


def test_limit_za_zapusk(mir):
    p = mir / 'k1' / 'p1'
    fs = [fail(str(p / f'{i}.bin'), razmer=6000) for i in range(5)]
    zapusk(mir, [str(p)], None, '--apply', '--limit-gb', '0.00002')   # ≈21 КБ → три файла по 6000 Б
    ostalis = [x for x in fs if os.path.exists(x)]
    assert len(ostalis) == 2
    assert 'лимит за запуск' in (mir / 'zh.log').read_text(encoding='utf-8')


def test_limit_vyshe_20_gb_i_apply_bez_daty_otkaz(mir):
    spisok = mir / 's.txt'
    spisok.write_text(str(mir / 'k1') + '\n', encoding='utf-8')
    assert U.main([str(spisok), '--limit-gb', '21', '--zhurnal', str(mir / 'z.log')]) == 2
    assert U.main([str(spisok), '--apply', '--zhurnal', str(mir / 'z.log')]) == 2
    assert U.main([str(spisok), '--zhurnal', str(mir / 'z.log')]) == 0           # сухой без даты — можно


def test_vremennoe_bez_flaga_otkaz_s_flagom_bez_sverki_no_s_imenami(mir, capsys):
    a = fail(str(mir / 'tp' / 'p1' / 'a.txt'), vozrast=NOVOE)
    s = fail(str(mir / 'tp' / 'p1' / 'salad.txt'))
    sp = mir / 'sp.txt'
    sp.write_text(str(mir / 'tp' / 'p1') + '\n', encoding='utf-8')
    assert U.main([str(sp), '--apply', '--zhurnal', str(mir / 'z.log'), '--data-zalivki', DATA]) == 1   # нет флага → отказ, apply → код 1
    assert os.path.exists(a)
    assert U.main([str(sp), '--apply', '--vremennoe', '--zhurnal', str(mir / 'z.log')]) == 0
    assert not os.path.exists(a) and os.path.exists(s)


def test_flag_vremennoe_ne_rasprostranyaetsya_na_postoyannye_korni(mir):
    a = fail(str(mir / 'k1' / 'p1' / 'a.txt'))
    sp = mir / 'sp.txt'
    sp.write_text(str(mir / 'k1' / 'p1') + '\n', encoding='utf-8')
    U.main([str(sp), '--apply', '--vremennoe', '--zhurnal', str(mir / 'z.log')])   # без сверки и без даты
    assert os.path.exists(a)


def test_razobrat_sverku_shapka_min_nachalo_i_arifmetika(mir):
    p = tsv(mir, [('/a/p', 'да', 'Cold', 60, '19:12'), ('/a/p', 'да', 'Cold', 5, '19:12'), ('/a/q', 'НЕТ', 'Cold', 5, '19:12')])
    r = U.razobrat_sverku(p, DATA, [])
    assert set(r) == {'/a/p'}
    assert r['/a/p'] == KONEC - 60 - U.ZAPAS_S
    assert U.razobrat_sverku(p, None, []) == {}


def test_papka_s_nezakrytymi_ostatkami_ne_udalyaetsya_celikom(mir):
    p = mir / 'k1' / 'p1'
    fail(str(p / 'a.txt'))
    ostal = fail(str(p / 'hunyuan' / 'm.glb'))
    zapusk(mir, [str(p)], None, '--apply')
    assert os.path.exists(ostal) and os.path.isdir(p)
