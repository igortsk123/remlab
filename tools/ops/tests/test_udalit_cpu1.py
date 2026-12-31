"""Z2455 · udalit_cpu1.py: удаление проверенного дубля на cpu1 — только по списку корней, сверке Blob, имени и свежести. Подставные каталоги."""
import importlib.util
import os
import sys
import time
from datetime import datetime, timezone

import pytest

_P = os.path.join(os.path.dirname(__file__), '..', 'udalit_cpu1.py')
_spec = importlib.util.spec_from_file_location('udalit_cpu1', _P)
U = importlib.util.module_from_spec(_spec)
sys.modules['udalit_cpu1'] = U
_spec.loader.exec_module(U)
VREMYA_IZMENENIYA = U.vremya_izmeneniya     # настоящая функция (фикстура mir подменяет её на «только mtime»)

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
    # файлы тестов создаются «сейчас», их ctime всегда новее заливки (27.12): для прежних тестов считаем только mtime; тесты про ctime возвращают настоящую функцию
    monkeypatch.setattr(U, 'vremya_izmeneniya', lambda st, ctime_do=None: st.st_mtime)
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


# ───────────────── замечания приёмки Z2505 (p18): симлинк в СЕРЕДИНЕ пути, `..` через симлинк, ctime ─────────────────
def test_simlink_v_seredine_puti_otkaz(mir, capsys):
    """Мутант `realpath → normpath` раньше не ловился: сама папка не ссылка, а ссылка стоит выше, и путь «под корнем» только по написанию."""
    chuzhoj = mir / 'chuzhoj'
    f = fail(str(chuzhoj / 'p1' / 'a.txt'))
    os.symlink(chuzhoj, mir / 'k1' / 'lnk')
    put = str(mir / 'k1' / 'lnk' / 'p1')
    assert os.path.isdir(put) and not os.path.islink(put)
    zapusk(mir, [put], None, '--apply')
    assert os.path.exists(f)
    assert 'ссылка в пути' in capsys.readouterr().out


def test_tochki_tochki_cherez_simlink_otkaz(mir, capsys):
    """`k1/lnk/../p2` по написанию — `k1/p2` (под корнем), а ОС идёт через ссылку: `chuzhoj/p2`. Ни тот, ни другой файл не должен пострадать."""
    chuzhoj = mir / 'chuzhoj'
    (chuzhoj / 'sub').mkdir(parents=True)
    ch = fail(str(chuzhoj / 'p2' / 'a.txt'))
    svoj = fail(str(mir / 'k1' / 'p2' / 'a.txt'))
    os.symlink(chuzhoj / 'sub', mir / 'k1' / 'lnk')
    put = str(mir / 'k1' / 'lnk' / '..' / 'p2')
    zapusk(mir, [put], [(str(mir / 'k1' / 'p2'), 'да', 'Cold', 10, '19:12')], '--apply')
    assert os.path.exists(ch) and os.path.exists(svoj)
    assert 'ссылка в пути' in capsys.readouterr().out


def test_simlink_vnutri_kornya_na_druguyu_papku_korna_tozhe_otkaz(mir, capsys):
    """Ссылка ведёт и внутрь того же корня — путь всё равно не равен настоящему: не разбираем, что «безопасно», а отказываем."""
    f = fail(str(mir / 'k1' / 'p9' / 'a.txt'))
    os.symlink(mir / 'k1' / 'p9', mir / 'k1' / 'lnk')
    zapusk(mir, [str(mir / 'k1' / 'lnk')], None, '--apply')
    assert os.path.exists(f)
    assert 'папка — симлинк' in capsys.readouterr().out


def test_ctime_novee_zalivki_fail_ostayotsya(mir, monkeypatch, capsys):
    """mtime возвращена назад (так делают cp -p / tar), ctime — нет: файл появился на диске после заливки и в Blob его нет. Мутант «только mtime» удалил бы его."""
    monkeypatch.setattr(U, 'vremya_izmeneniya', VREMYA_IZMENENIYA)
    konec = int(time.time()) // 60 * 60 - 1800               # заливка закончилась полчаса назад (в начале минуты, как в TSV «ЧЧ:ММ»)
    dt = datetime.fromtimestamp(konec, timezone.utc)
    p = mir / 'k1' / 'p1'
    kopiya = fail(str(p / 'kopiya.txt'), vozrast=konec - 7 * 86400)   # mtime неделю назад, ctime — сейчас (после заливки)
    assert os.lstat(kopiya).st_ctime > konec - 600
    spisok = mir / 'spisok.txt'
    spisok.write_text(str(p) + '\n', encoding='utf-8')
    sv = tsv(mir, [(str(p), 'да', 'Cold', 0, dt.strftime('%H:%M'))])
    assert U.main([str(spisok), '--sverka', sv, '--zhurnal', str(mir / 'zh.log'), '--data-zalivki', dt.strftime('%Y-%m-%d'), '--apply']) == 0
    assert os.path.exists(kopiya)
    assert 'новее заливки по ctime' in capsys.readouterr().out


def _zapusk_ctime(mir, monkeypatch, ctime_do_smeshenie):
    """Файл: mtime — неделя до заливки, ctime — «сейчас». `--ctime-do` = сейчас + смещение (сек): плюс — перенос закончился ПОСЛЕ ctime, минус — файл правили после переноса."""
    monkeypatch.setattr(U, 'vremya_izmeneniya', VREMYA_IZMENENIYA)
    konec = int(time.time()) // 60 * 60 - 1800
    dt = datetime.fromtimestamp(konec, timezone.utc)
    p = mir / 'k1' / 'p1'
    a = fail(str(p / 'a.txt'), vozrast=konec - 7 * 86400)
    spisok = mir / 'spisok.txt'
    spisok.write_text(str(p) + '\n', encoding='utf-8')
    sv = tsv(mir, [(str(p), 'да', 'Cold', 0, dt.strftime('%H:%M'))])
    perenos = datetime.fromtimestamp(time.time() + ctime_do_smeshenie, timezone.utc).strftime('%Y-%m-%d %H:%M')
    rc = U.main([str(spisok), '--sverka', sv, '--zhurnal', str(mir / 'zh.log'), '--data-zalivki', dt.strftime('%Y-%m-%d'), '--ctime-do', perenos, '--apply'])
    return rc, a


def test_ctime_do_perenos_posle_ctime_fail_udalyaetsya_po_mtime(mir, monkeypatch):
    rc, a = _zapusk_ctime(mir, monkeypatch, +3600)       # перенос закончился через час после ctime файла: ctime — перенос, mtime старая → удаляем
    assert rc == 0 and not os.path.exists(a)


def test_ctime_do_pravka_posle_perenosa_fail_ostayotsya(mir, monkeypatch, capsys):
    rc, a = _zapusk_ctime(mir, monkeypatch, -3600)       # ctime позже момента переноса на час: правка после переноса → остаётся
    assert rc == 0 and os.path.exists(a)
    assert 'новее заливки по ctime' in capsys.readouterr().out


def test_ctime_do_plohoj_format_otkaz(mir):
    spisok = mir / 's.txt'
    spisok.write_text(str(mir / 'k1') + '\n', encoding='utf-8')
    assert U.main([str(spisok), '--ctime-do', '28.12.2026', '--zhurnal', str(mir / 'z.log')]) == 2


# ---------------- Z2762: раздел В таблицы Z2567 (--spisok полных имён, ЗАПРЕТ d1-3x/d1-3y6, --uslovnye) ----------------

@pytest.fixture
def mirv(mir, monkeypatch):
    """Раздел В на подставных папках: родитель — tmp, условная — v2; RAZDEL_V сбрасывается после теста."""
    monkeypatch.setattr(U, 'RODITELI_V', (str(mir),))
    monkeypatch.setattr(U, 'RAZDEL_V', [])
    monkeypatch.setattr(U, 'USLOVNYE', [str(mir / 'v2')])
    return mir


def spisok_v(mir, *imena, imya='razdel-v.txt'):
    p = mir / imya
    p.write_text('\n'.join(imena) + '\n', encoding='utf-8')
    return str(p)


def test_razdel_v_polnoe_imya_iz_spisok_udalyaetsya_s_vremennoe_ostalnoe_otkaz(mirv, capsys):
    a = fail(str(mirv / 'v1' / 'a.txt'))
    b = fail(str(mirv / 'v3' / 'b.txt'))                   # v3 нет в списке — отказ «вне списка корней»
    sp = spisok_v(mirv, str(mirv / 'v1'))
    assert zapusk(mirv, [str(mirv / 'v1'), str(mirv / 'v3')], None, '--spisok', sp, '--vremennoe', '--apply') == 1
    out = capsys.readouterr().out
    assert not os.path.exists(a) and os.path.exists(b)
    assert 'v3: ОТКАЗ: вне списка корней' in out


def test_razdel_v_bez_vremennoe_otkaz_i_bez_spisok_otkaz(mirv, capsys):
    a = fail(str(mirv / 'v1' / 'a.txt'))
    sp = spisok_v(mirv, str(mirv / 'v1'))
    zapusk(mirv, [str(mirv / 'v1')], None, '--spisok', sp)                    # раздел В без --vremennoe (сверки нет) — отказ
    assert 'нужен флаг --vremennoe' in capsys.readouterr().out
    zapusk(mirv, [str(mirv / 'v1')], None, '--vremennoe')                      # без --spisok папка вне корней — отказ
    assert 'вне списка корней' in capsys.readouterr().out
    assert os.path.exists(a)


def test_razdel_v_suhoj_po_umolchaniyu_nichego_ne_udalyaet(mirv, capsys):
    a = fail(str(mirv / 'v1' / 'a.txt'), 5000)
    sp = spisok_v(mirv, str(mirv / 'v1'))
    assert zapusk(mirv, [str(mirv / 'v1')], None, '--spisok', sp, '--vremennoe') == 0
    assert os.path.exists(a)
    assert 'удалил бы 1 файлов' in capsys.readouterr().out


def test_razdel_v_stop_slova_i_simlinki_ostayutsya(mirv):
    a = fail(str(mirv / 'v1' / 'a.txt'))
    h = fail(str(mirv / 'v1' / 'hunyuan' / 'x.glb'))
    cel = fail(str(mirv / 'tcel' / 'c.txt'))
    os.symlink(str(mirv / 'tcel'), str(mirv / 'v1' / 'node_modules'))
    sp = spisok_v(mirv, str(mirv / 'v1'))
    zapusk(mirv, [str(mirv / 'v1')], None, '--spisok', sp, '--vremennoe', '--apply')
    assert not os.path.exists(a)
    assert os.path.exists(h) and os.path.exists(cel) and os.path.islink(mirv / 'v1' / 'node_modules')


@pytest.mark.parametrize('stroka', [
    '%T/v*',                   # маска в абсолютном пути (других изъянов нет — ловит только проверка масок)
    '%T/v{1,2}',               # скобки в абсолютном пути
    '%T/v?',                   # ? в абсолютном пути
    'v*',                      # маска
    '{v1,v2}',                 # скобки
    '~/v1',                    # тильда
    '$HOME/v1',                # переменная
    'v1',                      # не абсолютный
    '%T/v1/sub',               # вложенная папка, не прямо под родителем
    '%T/v1/',                  # хвостовой /
    '%T/../etc',               # ..
    '/etc',                    # не под разрешённым родителем
])
def test_razdel_v_spisok_tolko_polnye_imena_bez_masok(mirv, capsys, stroka):
    sp = spisok_v(mirv, stroka.replace('%T', str(mirv)))
    spisok = mirv / 'spisok.txt'
    spisok.write_text(str(mirv / 'v1') + '\n', encoding='utf-8')
    assert U.main([str(spisok), '--spisok', sp, '--vremennoe', '--zhurnal', str(mirv / 'zh.log')]) == 2
    assert '--spisok' in capsys.readouterr().err


@pytest.mark.parametrize('papka', ['/mnt/d1-3x', '/mnt/d1-3y6'])
def test_zapret_d1_3x_i_3y6_v_spiske_otkaz_pri_lyubom_flage(tmp_path, capsys, papka):
    sp = tmp_path / 'sp.txt'
    sp.write_text(papka + '\n', encoding='utf-8')
    spisok = tmp_path / 'spisok.txt'
    spisok.write_text(papka + '\n', encoding='utf-8')
    for dop in ([], ['--uslovnye'], ['--vremennoe', '--uslovnye'], ['--vremennoe', '--uslovnye', '--apply']):
        assert U.main([str(spisok), '--spisok', str(sp), '--zhurnal', str(tmp_path / 'zh.log'), *dop]) == 2
        assert 'запрещённая папка' in capsys.readouterr().err


@pytest.mark.parametrize('papka', ['/mnt/d1-3x', '/mnt/d1-3y6', '/mnt/d1-3x/sub'])
def test_zapret_d1_3x_otkaz_i_esli_papka_uzhe_v_razdele_v(monkeypatch, papka):
    monkeypatch.setattr(U, 'RAZDEL_V', [papka])           # даже если попала в список в обход main
    real, otkaz = U.razreshenie(papka)
    assert real is None and 'запрещённый путь' in otkaz


@pytest.mark.parametrize('papka', ['/mnt/d1-3x', '/mnt/d1-3y6'])
def test_zapret_d1_3x_v_obrabotat_napryamuyu_s_flagami(tmp_path, monkeypatch, papka):
    # настоящий список ZAPRESHCHENO (без фикстуры mir, которая его подменяет): отказ до любого обхода папки, даже если она есть на диске
    monkeypatch.setattr(U, 'RAZDEL_V', [papka])
    it = U.obrabotat(papka, primenit=False, vremennoe=True, sverka={}, zh=str(tmp_path / 'zh.log'), ostalos_b=1e12, uslovnye=True)
    assert it['itog'].startswith('ОТКАЗ') and 'запрещённый путь' in it['itog']


def test_uslovnye_po_umolchaniyu_otkaz_dazhe_s_apply(mirv, capsys):
    a = fail(str(mirv / 'v2' / 'a.txt'))
    sp = spisok_v(mirv, str(mirv / 'v2'))
    assert zapusk(mirv, [str(mirv / 'v2')], None, '--spisok', sp, '--vremennoe', '--apply') == 1
    assert 'условная папка раздела В' in capsys.readouterr().out
    assert os.path.exists(a)


def test_uslovnye_s_flagom_udalyayutsya_a_bezopasnye_i_tak(mirv):
    a = fail(str(mirv / 'v2' / 'a.txt'))
    b = fail(str(mirv / 'v1' / 'b.txt'))
    sp = spisok_v(mirv, str(mirv / 'v1'), str(mirv / 'v2'))
    assert zapusk(mirv, [str(mirv / 'v1'), str(mirv / 'v2')], None, '--spisok', sp, '--vremennoe', '--uslovnye', '--apply') == 0
    assert not os.path.exists(a) and not os.path.exists(b)


def test_dva_fajla_spisok_i_sbros_mezhdu_zapuskami(mirv, capsys):
    a = fail(str(mirv / 'v1' / 'a.txt'))
    b = fail(str(mirv / 'v2' / 'b.txt'))
    s1, s2 = spisok_v(mirv, str(mirv / 'v1'), imya='s1.txt'), spisok_v(mirv, str(mirv / 'v2'), imya='s2.txt')
    assert zapusk(mirv, [str(mirv / 'v1'), str(mirv / 'v2')], None, '--spisok', s1, '--spisok', s2, '--vremennoe', '--uslovnye') == 0
    assert 'удалил бы 1 файлов' in capsys.readouterr().out
    assert zapusk(mirv, [str(mirv / 'v1')], None, '--vremennoe') == 0                 # список прошлого запуска не помнится
    assert 'вне списка корней' in capsys.readouterr().out
    assert os.path.exists(a) and os.path.exists(b)


def test_raznye_papki_vne_razdela_v_kak_ran_she_korni_i_vremennye_ne_izmenilis(mirv):
    a = fail(str(mirv / 'k1' / 'p1' / 'a.txt'))
    assert zapusk(mirv, [str(mirv / 'k1' / 'p1')], None, '--apply') == 0               # обычный корень — по-прежнему по сверке Blob
    assert not os.path.exists(a)


def test_faily_spiskov_v_repo_28_bezopasnyh_4_uslovnyh_bez_zapreta_i_peresecheniy():
    d = os.path.dirname(_P)
    bez = U.zagruzit_spisok_v(os.path.join(d, 'udalit_cpu1_razdel_v_bezopasnye.txt'))
    usl = U.zagruzit_spisok_v(os.path.join(d, 'udalit_cpu1_razdel_v_uslovnye.txt'))
    assert len(bez) == 28 and len(set(bez)) == 28
    assert sorted(usl) == sorted(U.USLOVNYE) and len(usl) == 4
    assert not set(bez) & set(usl)
    for z in ('/mnt/d1-3x', '/mnt/d1-3y6'):
        assert z in U.ZAPRESHCHENO and z not in bez and z not in usl
    assert all(os.path.dirname(p) in U.RODITELI_V for p in bez + usl)


# ---------------- Z2805: охрана живых папок на настоящих путях (/mnt/a2…), по realpath ----------------

ZHIVYE = ['/mnt/a2', '/mnt/a2/n41k', '/mnt/a2/blender', '/mnt/a2/n60', '/mnt/a2/n41k/podpapka', '/mnt/a2/blender/x', '/mnt/a2/n41k-c4',
          '/home/remlab/a2', '/home/remlab/a2/n41k', '/home/remlab/z116n8', '/home/remlab/repo', '/home/remlab/venvs', '/home/remlab/jobs', '/home/remlab/jobs/p20-x']


@pytest.mark.parametrize('papka', ZHIVYE)
def test_zhivye_papki_zapret_na_nastoyashchih_putyah_dazhe_v_razdele_v(monkeypatch, papka):
    monkeypatch.setattr(U, 'RAZDEL_V', [papka])           # даже если папка попала в список в обход main
    real, otkaz = U.razreshenie(papka)
    assert real is None and 'запрещённый путь' in otkaz


@pytest.mark.parametrize('papka', ['/mnt/a2', '/home/remlab/a2', '/home/remlab/z116n8', '/home/remlab/repo', '/home/remlab/venvs', '/home/remlab/jobs'])
def test_zhivye_papki_v_spiske_otkaz_pri_lyubom_flage(tmp_path, capsys, papka):
    sp = tmp_path / 'sp.txt'
    sp.write_text(papka + '\n', encoding='utf-8')
    for dop in ([], ['--vremennoe', '--uslovnye'], ['--vremennoe', '--uslovnye', '--apply']):
        assert U.main([str(sp), '--spisok', str(sp), '--zhurnal', str(tmp_path / 'zh.log'), *dop]) == 2
        assert 'запрещённая папка' in capsys.readouterr().err


def test_suhoj_progon_mnt_a2_n41k_podpapka_otkaz_bez_apply_i_s_apply(tmp_path, capsys):
    sp = tmp_path / 'sp.txt'
    sp.write_text('/mnt/a2/n41k/lyubaya-podpapka\n/mnt/a2/blender\n/mnt/a2/n60\n', encoding='utf-8')
    assert U.main([str(sp), '--zhurnal', str(tmp_path / 'zh.log'), '--vremennoe']) == 0                 # сухо
    out = capsys.readouterr().out
    assert out.count('ОТКАЗ: запрещённый путь') == 3 and 'удалил бы 0.0 МБ' in out and 'отказов по папкам 3' in out
    assert U.main([str(sp), '--zhurnal', str(tmp_path / 'zh2.log'), '--vremennoe', '--apply']) == 1     # отказ и при --apply
    out2 = capsys.readouterr().out
    assert out2.count('ОТКАЗ: запрещённый путь') == 3


def test_simlink_vnutr_zapreshchennoj_papki_otkaz_imenno_zapretom(tmp_path, monkeypatch):
    t = tmp_path.resolve()
    zap = t / 'zhivaya'
    (zap / 'sub').mkdir(parents=True)
    (t / 'korn').mkdir()
    monkeypatch.setattr(U, 'ZAPRESHCHENO', [str(zap)])
    monkeypatch.setattr(U, 'KORNI', [str(t / 'korn')])
    os.symlink(str(zap / 'sub'), str(t / 'korn' / 'lnk'))            # ссылка внутри разрешённого корня на папку внутри запрещённой
    os.symlink(str(zap), str(t / 'korn' / 'lnkdir'))
    for p in (str(t / 'korn' / 'lnk'), str(t / 'korn' / 'lnkdir'), str(t / 'korn' / 'lnkdir' / 'sub')):
        real, otkaz = U.razreshenie(p)
        assert real is None and 'запрещённый путь' in otkaz, (p, otkaz)
    assert os.path.isdir(zap / 'sub')


def test_zapret_po_realpath_a_ne_po_zapisannomu_puti(tmp_path, monkeypatch):
    t = tmp_path.resolve()
    (t / 'zhivaya' / 'a').mkdir(parents=True)
    (t / 'korn').mkdir()
    os.symlink(str(t / 'zhivaya'), str(t / 'korn' / 'v'))
    monkeypatch.setattr(U, 'ZAPRESHCHENO', [str(t / 'zhivaya')])
    monkeypatch.setattr(U, 'KORNI', [str(t / 'korn')])
    real, otkaz = U.razreshenie(str(t / 'korn' / 'v' / 'a'))          # записанный путь под korn, настоящий — под zhivaya
    assert real is None and 'запрещённый путь' in otkaz


def test_zhivye_papki_v_spiske_zapreshchennogo_est_v_konstante_i_a2_pod_zapretom():
    for z in ('/mnt/a2', '/mnt/a2/n41k', '/mnt/a2/blender', '/home/remlab/a2', '/home/remlab/z116n8', '/home/remlab/repo', '/home/remlab/venvs', '/home/remlab/jobs'):
        assert z in U.ZAPRESHCHENO
