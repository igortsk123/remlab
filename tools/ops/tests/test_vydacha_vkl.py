"""Z180-f2-vkl-pravki (r14): vydacha-vkl в репозитории — правки из отчёта по включению выдачи №7: разбор номеров, проверка 1–7/all, «эффективно», возраст включения,
запас с возвращёнными, «кто получит», предупреждения, признаки живого обхода, откат с «взято выдачей», автозапись в ХОД, атомарная запись."""
import datetime as _dt
import json
import os
import stat
import subprocess
import sys
from zoneinfo import ZoneInfo

import pytest

KOD = os.path.join(os.path.dirname(__file__), '..', '..', 'direktor')
sys.path.insert(0, KOD)
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import vydacha_vkl as V  # noqa: E402


def t(chas, minuta):
    return int(_dt.datetime(2026, 12, 30, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp())


TEPER = t(12, 20)


@pytest.fixture
def mir(tmp_path, monkeypatch):
    dom = tmp_path / 'dom'
    dom.mkdir()
    hod = tmp_path / 'hod-kom.sh'
    hod.write_text(f'#!/bin/sh\ncat >> {tmp_path}/hod.txt\necho >> {tmp_path}/hod.txt\n', encoding='utf-8')
    hod.chmod(0o755)
    for k, v in dict(HOME=str(dom), VYDACHA_FILE=str(tmp_path / 'vydacha-napr.txt'), VYDACHA_PINKI=str(tmp_path / 'pinki.json'), VYDACHA_LOG=str(tmp_path / 'obhod.log'),
                     VYDACHA_HOD_KOM=str(hod), OCHERED_DB=str(tmp_path / 'q.db')).items():
        monkeypatch.setenv(k, v)
    return dict(tmp=tmp_path, c=Q.otkryt(str(tmp_path / 'q.db')), F=tmp_path / 'vydacha-napr.txt')


def hod(mir):
    try:
        return (mir['tmp'] / 'hod.txt').read_text(encoding='utf-8')
    except OSError:
        return ''


def pinki(mir, **okna):
    """okna: 'algor a5w1'='7:sil' | 'algor a3'='7:hod'."""
    d = {}
    for k, v in okna.items():
        n, src = v.split(':')
        d['ved ' + k.replace('__', ' ')] = dict(n=n, t=1.0, src=src, **({'v': 2} if src == 'sil' else {}))
    (mir['tmp'] / 'pinki.json').write_text(json.dumps(d), encoding='utf-8')


def gotovy(mir, napr, *zs):
    for z in zs:
        Q.dobavit(mir['c'], z, napr, kto='r13')


def tekst(strok):
    return '\n'.join(strok)


@pytest.mark.parametrize('arg', [['7', '3'], ['7,3'], ['7;3'], ['7', ',', '3'], ['7,', '3']])
def test_neskolko_napravlenij_sklejayutsya_a_ne_beretsya_pervoe(mir, arg):
    rc, out = V.vkluchit(arg, TEPER)
    assert rc == 0 and mir['F'].read_text() == '7 3\n' and O.vydacha_vkl(str(mir['F'])) == {'7', '3'}
    assert 'эффективно: 3, 7' in out[0]


@pytest.mark.parametrize('arg', [['0'], ['8'], ['77'], ['9'], ['abc'], ['7', '8'], ['7', 'x'], ['7-3'], []])
def test_nepravilnye_nomera_ne_vklyuchayut_i_ne_pishut_hod(mir, arg):
    rc, out = V.vkluchit(arg, TEPER)
    assert rc == 2 and 'не включено' in out[0] and not mir['F'].exists() and hod(mir) == ''


def test_all_dopustimo_i_preduprezhdaet(mir):
    rc, out = V.vkluchit(['all'], TEPER)
    assert rc == 0 and mir['F'].read_text() == 'all\n'
    assert any('включено all' in s for s in out)


def test_status_syho_i_musor_i_effektivno(mir):
    assert V.status(TEPER)[0].startswith('СУХО (файла нет)')
    mir['F'].write_text('9\n', encoding='utf-8')
    s = tekst(V.status(TEPER))
    assert 'ВКЛЮЧЕНО: 9' in s and 'эффективно: ничего — выдача сухая' in s and 'мусор в файле: 9' in s
    mir['F'].write_text('7 abc\n', encoding='utf-8')
    s = tekst(V.status(TEPER))
    assert 'эффективно: 7\n' in s and 'мусор в файле: abc' in s
    mir['F'].write_text('', encoding='utf-8')
    assert '(пусто = сухо)' in tekst(V.status(TEPER)) and 'ничего' in tekst(V.status(TEPER))


def test_status_vozrast_vklyucheniya_v_londone(mir):
    mir['F'].write_text('7\n', encoding='utf-8')
    os.utime(mir['F'], (t(11, 18), t(11, 18)))
    assert 'включено с 11:18 (Лондон), 62 мин назад' in tekst(V.status(TEPER))


def test_zapas_s_vozvrashchennymi_i_napravlenie_bez_strok_pri_vklyuchenii(mir):
    gotovy(mir, 7, 'Z701', 'Z702')
    Q.vzyat(mir['c'], 'a5w1', napr=7, teper=TEPER)
    Q.sdat(mir['c'], 'Z701', 'a5w1', 'ok', teper=TEPER)
    Q.vernut(mir['c'], 'Z701', 'a8', 'правки', teper=TEPER)
    mir['F'].write_text('7 3\n', encoding='utf-8')
    s = tekst(V.status(TEPER))
    assert '№7 (выдача включена): готово 1 · взято 0 · на приёмке 0 · возвращено 1 · запас 2' in s      # возвращённая — тоже запас
    assert '№3 (выдача включена): готово 0 · взято 0 · на приёмке 0 · возвращено 0 · запас 0' in s      # пустое включённое не пропадает
    assert '№5' not in s and '№1 ' not in s      # пустое невключённое — не печатаем


def test_kto_poluchit_i_kto_net_i_a4_drugogo_napravleniya(mir):
    pinki(mir, algor__a5w1='7:sil', algor__a5w2='7:sil', algor__a3='7:hod', algor__a9='7:sl', algor__a4='5:sil')
    mir['F'].write_text('7\n', encoding='utf-8')
    s = tekst(V.status(TEPER))
    assert 'получат выдачу: algor a5w1 (№7), algor a5w2 (№7)' in s
    assert 'не получат (слабый адрес): algor a3 (№7, hod), algor a9 (№7, sl)' in s and 'a4' not in s
    mir['F'].write_text('5 7\n', encoding='utf-8')
    assert 'algor a4 (№5)' in tekst(V.status(TEPER)).split('получат выдачу:')[1].split('\n')[0]
    assert V.adresaty(None) == ([], [])      # не включено — адресатов нет


def test_preduprezhdeniya_malo_gotovyh_net_sil_net_vydachi_v_kode(mir, monkeypatch):
    pinki(mir, algor__a3='7:hod')
    gotovy(mir, 7, 'Z701', 'Z702')
    mir['F'].write_text('7\n', encoding='utf-8')
    s = tekst(V.status(TEPER))
    assert '❗ готовых мало (<3): №7' in s and '❗ нет ни одного окна с надёжным адресом (sil)' in s and 'получат выдачу: никто' in s
    assert 'код обхода без выдачи' not in s
    monkeypatch.delattr(O, 'vydacha_kruga')
    assert '❗ код обхода без выдачи' in tekst(V.status(TEPER))
    gotovy(mir, 7, 'Z703')
    pinki(mir, algor__a5w1='7:sil')
    s = tekst(V.status(TEPER))
    assert 'готовых мало' not in s and 'нет ни одного окна' not in s      # 3 готовых и есть sil — предупреждений нет


def test_vozvrashchennye_schitayutsya_v_zapase_predupreždenie_ne_dayut(mir):
    pinki(mir, algor__a5w1='7:sil')
    gotovy(mir, 7, 'Z702', 'Z703')
    Q.vzyat(mir['c'], 'a8', napr=7, teper=TEPER)
    Q.vzyat(mir['c'], 'a9', napr=7, teper=TEPER)
    for z, okno in (('Z702', 'a8'), ('Z703', 'a9')):
        Q.sdat(mir['c'], z, okno, 'ok', teper=TEPER)
        Q.vernut(mir['c'], z, 'r13', 'правки', teper=TEPER)
    gotovy(mir, 7, 'Z701')
    mir['F'].write_text('7\n', encoding='utf-8')
    s = tekst(V.status(TEPER))
    assert 'готово 1 · взято 0 · на приёмке 0 · возвращено 2 · запас 3' in s and 'готовых мало' not in s


def test_fajl_v_novoj_papke_sozdayotsya(mir, monkeypatch):
    novyj = mir['tmp'] / 'a' / 'b' / 'vydacha-napr.txt'
    monkeypatch.setenv('VYDACHA_FILE', str(novyj))
    assert V.vkluchit(['7'], TEPER)[0] == 0 and novyj.read_text() == '7\n'


def test_net_predupreždenij_pri_sukhoj_vydache(mir):
    s = tekst(V.status(TEPER))
    assert '❗' not in s and 'получат' not in s and 'обход:' not in s


def test_obhod_zhivoj_vremya_poslednego_kruga_i_oshibki_za_chas(mir):
    log = mir['tmp'] / 'obhod.log'
    log.write_text('[10:00] обход\nвыдача: x ОШИБКА старая\n[12:10] обход\nвыдача: algor a5w1 — выдана Z1\nвыдача: algor a3 — ОШИБКА zapusk\n[12:15] обход\nвыдача: c ОШИБКА\nвыдача: d — пуста\nвыдача: e — не выдана\n', encoding='utf-8')
    out, plokho = V.obhod_zhivoj(TEPER)
    assert out[0] == 'обход: 12:15, 5 мин назад · «выдача: ОШИБКА» за час: 2' and plokho      # 10:00 — старше часа, не считается; ошибки есть → плохо
    assert out[1:] == ['  выдача: c ОШИБКА', '  выдача: d — пуста', '  выдача: e — не выдана']      # последние три
    log.write_text('[12:05] обход\nвыдача: ok\n', encoding='utf-8')
    out, plokho = V.obhod_zhivoj(TEPER)
    assert '15 мин назад — ❗ старше 12 мин' in out[0] and plokho
    log.write_text('[12:15] обход\n', encoding='utf-8')
    assert V.obhod_zhivoj(TEPER)[1] is False
    log.write_text('мусор\n', encoding='utf-8')
    assert 'нет ни одного круга' in V.obhod_zhivoj(TEPER)[0][0]
    log.unlink()
    assert 'не читается' in V.obhod_zhivoj(TEPER)[0][0]
    log.write_text('[23:55] обход\n', encoding='utf-8')
    assert '25 мин назад' in V.obhod_zhivoj(t(0, 20))[0][0]      # через полночь


def test_status_vklyuchen_pokazyvaet_obhod(mir):
    mir['F'].write_text('7\n', encoding='utf-8')
    (mir['tmp'] / 'obhod.log').write_text('[12:18] обход\nвыдача: algor a5w1 — выдана Z1\n', encoding='utf-8')
    s = tekst(V.status(TEPER))
    assert 'обход: 12:18, 2 мин назад' in s and 'выдача: algor a5w1 — выдана Z1' in s


def test_vklyuchenie_pishet_hod_s_oknami_vremenem_i_slovom(mir):
    pinki(mir, algor__a5w1='7:sil', algor__a5w2='7:sil', algor__a3='7:hod')
    rc, out = V.vkluchit(['7', '--slovo', 'TG 8001'], TEPER)
    assert rc == 0 and 'в ХОД записано' in tekst(out)
    h = hod(mir)
    assert 'ПРОБА выдачи №7: с 12:20 до 13:20; окна получателей algor a5w1, algor a5w2;' in h and 'откат — vydacha-vkl off' in h and 'по слову: TG 8001' in h and 'a3' not in h
    V.vkluchit(['7'], TEPER)
    assert hod(mir).count('по слову: не указано') == 1 and hod(mir).count('ПРОБА выдачи') == 2


def test_oshibka_zapisi_v_hod_ne_otmenyaet_vklyuchenie_i_pechataet_tekst(mir, monkeypatch):
    monkeypatch.setenv('VYDACHA_HOD_KOM', '/net/takoj/komandy')
    rc, out = V.vkluchit(['7'], TEPER)
    assert rc == 0 and mir['F'].exists() and '❗ в ХОД не записано' in tekst(out) and 'ПРОБА выдачи №7' in tekst(out)
    bad = mir['tmp'] / 'bad.sh'
    bad.write_text('#!/bin/sh\nexit 5\n', encoding='utf-8')
    bad.chmod(0o755)
    monkeypatch.setenv('VYDACHA_HOD_KOM', str(bad))
    assert 'код 5' in tekst(V.vkluchit(['7'], TEPER)[1])


def test_zapis_atomarna_bez_vremennogo_fajla(mir):
    V.vkluchit(['7'], TEPER)
    assert sorted(p.name for p in mir['tmp'].iterdir() if p.name.startswith('vydacha-napr')) == ['vydacha-napr.txt']


def vkl_s(mir, chas, minuta, tekst_='7\n'):
    mir['F'].write_text(tekst_, encoding='utf-8')
    os.utime(mir['F'], (t(chas, minuta), t(chas, minuta)))


def test_otkat_pechataet_tolko_vzyatoe_vydachej_posle_vklyucheniya_i_pishet_hod(mir):
    gotovy(mir, 7, 'Z701', 'Z702', 'Z703', 'Z704', 'Z705')
    Q.vzyat(mir['c'], 'a5w0', napr=7, teper=t(10, 30), metka=Q.METKA_VYDACHA)      # выдача ДО включения (прошлая проба) — не в списке
    Q.vzyat(mir['c'], 'a5w1', napr=7, teper=t(11, 30), metka=Q.METKA_VYDACHA)      # выдача после включения — в списке
    Q.vzyat(mir['c'], 'a5w2', napr=7, teper=t(11, 35))                              # рабочий взял сам после включения — НЕ в списке
    Q.vzyat(mir['c'], 'a8', napr=7, teper=t(11, 50), metka=Q.METKA_VYDACHA)
    Q.sdat(mir['c'], 'Z704', 'a8', 'ok', teper=t(12, 0))      # выдана, но сдана — не в списке
    Q.vzyat(mir['c'], 'a9', napr=7, teper=t(9, 0))              # сам до включения — не в списке
    vkl_s(mir, 11, 0)
    rc, out = V.otkat(TEPER)
    s = tekst(out)
    assert rc == 0 and not mir['F'].exists() and 'ОТКАТ: файл удалён' in s
    assert s.count('osvobodit') == 1 and 'ochered-rabochih osvobodit Z702 --kto direktor "откат пробы"      # у a5w1' in s
    assert 'взято выдачей с 11:00 и ещё не сдано: 1 — освободить' in s
    assert 'ОТКАТ выдачи №7 в 12:20' in hod(mir)


def test_otkat_rabochij_vzyal_sam_posle_vydachi_togo_zhe_okna_ne_v_spiske(mir):
    gotovy(mir, 7, 'Z701')
    Q.vzyat(mir['c'], 'a5w1', napr=7, teper=t(11, 30), metka=Q.METKA_VYDACHA)
    Q.osvobodit(mir['c'], 'Z701', 'direktor', 'x', teper=t(11, 35))
    Q.vzyat(mir['c'], 'a5w2', napr=7, teper=t(11, 40))      # то же Z само у другого окна: последнее взятие — не выдача
    vkl_s(mir, 11, 0)
    s = tekst(V.otkat(TEPER)[1])
    assert 'osvobodit Z701' not in s and 'не сдано: 0' in s


def test_otkat_zadacha_vzyata_vydachej_dvazhdy_vystupaet_odin_raz(mir):
    gotovy(mir, 7, 'Z701')
    Q.vzyat(mir['c'], 'a5w1', napr=7, teper=t(11, 30), metka=Q.METKA_VYDACHA)
    Q.osvobodit(mir['c'], 'Z701', 'direktor', 'x', teper=t(11, 35))
    Q.vzyat(mir['c'], 'a5w2', napr=7, teper=t(11, 40), metka=Q.METKA_VYDACHA)
    vkl_s(mir, 11, 0)
    s = tekst(V.otkat(TEPER)[1])
    assert s.count('osvobodit Z701') == 1 and '# у a5w2' in s and 'не сдано: 1' in s


def test_otkat_bez_fajla_uzhe_syho_bez_hod_i_bez_komand(mir):
    gotovy(mir, 7, 'Z701')
    Q.vzyat(mir['c'], 'a5w1', napr=7, teper=t(11, 30), metka=Q.METKA_VYDACHA)
    rc, out = V.otkat(TEPER)
    assert rc == 0 and out[0] == 'уже сухо (файла нет)' and hod(mir) == ''
    assert 'osvobodit Z701 ' not in tekst(out) and 'не определить' in tekst(out)      # файла нет — момент включения неизвестен


def test_vydacha_kruga_stavit_metku_vydachi_a_rabochij_net(mir):
    gotovy(mir, 7, 'Z701', 'Z702')
    z = Q.vzyat(mir['c'], 'a5w1', napr=7, teper=TEPER, metka=Q.METKA_VYDACHA)
    z2 = Q.vzyat(mir['c'], 'a5w2', napr=7, teper=TEPER)
    tx = {r['z']: r['tekst'] for r in mir['c'].execute("SELECT z, tekst FROM sobytiya WHERE dejstvie='vzyata'")}
    assert tx[z['z']] == 'vydacha' and not tx[z2['z']]
    import inspect
    assert 'metka=Q.METKA_VYDACHA' in inspect.getsource(O.vydacha_kruga)      # обход берёт с меткой


def test_slovo_bez_znacheniya_otkaz_i_podskazka_pro_kavychki(mir):
    rc, out = V.vkluchit(['7', '--slovo'], TEPER)
    assert rc == 2 and 'в кавычках' in tekst(out) and not mir['F'].exists()
    rc, out = V.vkluchit(['7', '--slovo', '--bez'], TEPER)
    assert rc == 2 and not mir['F'].exists()
    rc, out = V.vkluchit(['7', '--slovo', 'TG', '782'], TEPER)      # без кавычек: «782» — мусор
    assert rc == 2 and 'не понял: 782' in tekst(out) and 'в кавычках' in tekst(out) and not mir['F'].exists()
    assert V.vkluchit(['7', '--slovo', 'TG 782'], TEPER)[0] == 0 and mir['F'].exists()


def test_hod_dlya_all_pomechaet_vse_napravleniya(mir):
    V.vkluchit(['all', '--slovo', 'TG 1'], TEPER)
    assert 'ПРОБА выдачи №' in hod(mir) and 'ВСЕ направления' in hod(mir)
    V.otkat(TEPER)
    V.vkluchit(['3'], TEPER)
    assert 'ВСЕ направления' not in hod(mir).split('ОТКАТ')[-1]


def test_main_kommandy_i_kody(mir, capsys):
    assert V.main(['7'], TEPER) == 0 and mir['F'].exists()
    assert V.main(['status'], TEPER) == 0 and 'ВКЛЮЧЕНО: 7' in capsys.readouterr().out
    assert V.main(['off'], TEPER) == 0 and not mir['F'].exists()
    assert V.main(['zzz'], TEPER) == 2 and V.main(['-h'], TEPER) == 0


def test_obertka_bin_zapuskaetsya_iz_repozitoriya(mir):
    p = os.path.join(KOD, 'bin', 'vydacha-vkl')
    assert os.stat(p).st_mode & stat.S_IXUSR
    r = subprocess.run([p, 'status'], capture_output=True, text=True, env=dict(os.environ), timeout=60)
    assert r.returncode == 0 and 'СУХО (файла нет)' in r.stdout, r.stderr
