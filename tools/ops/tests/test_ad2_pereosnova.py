"""AD2 · переоснова позиции журнала (Z76, 25.12): в принятой строке журнала скрыли токен — дозапись отказывает, инструмент подтверждает
только такую правку и сдвигает позицию; диагностика отказа говорит, какие строки разошлись (без их текста)."""
import json
import os
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dva_zhurnala import MSG, baza, pisat  # noqa: E402,F401
import dozapis as dz  # noqa: E402
import pereosnova as po  # noqa: E402
import proverka as pv  # noqa: E402
import store as s  # noqa: E402

TOKEN = '123456789:AAFAKEFAKEFAKEFAKEFAKEFAKEFAKE_0123'


def _prinyat(tmp_path, nomera=(910, 911, 912)):
    """База с принятыми тремя словами в журнале common; вернуть (db, папка среза, путь журнала)."""
    db, b = baza(tmp_path)
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    p = tmp_path / 'c1'
    shutil.copytree(b, p)
    for i, m in enumerate(nomera):
        pisat(p / 'journal-common.jsonl', dict(MSG, id=m, nachalo=(TOKEN + '   x') if m == 911 else 'слово %d' % m, ts='2026-12-20T11:0%d:00Z' % (i + 1)))
    pv.zavershit_srez(str(p))
    dz.dozapis(db, p)
    return db, p, p / 'journal-common.jsonl'


def _pravka(tmp_path, p, mut, dop=(913,)):
    """Копия среза: строки журнала common правятся функцией mut(список строк) → список; дописаны новые слова."""
    q = tmp_path / 'c2'
    shutil.copytree(p, q)
    f = q / 'journal-common.jsonl'
    stroki = f.read_text(encoding='utf-8').splitlines()
    f.write_text(''.join(x + '\n' for x in mut(stroki)), encoding='utf-8')
    for m in dop:
        pisat(f, dict(MSG, id=m, ts='2026-12-20T12:00:00Z'))
    pv.zavershit_srez(str(q))
    return q, f


def _skryt(stroki):
    """Скрыть токен в слове 911 — как 25.12: то же число строк, поле nachalo другое."""
    return [x.replace(TOKEN, '<токен скрыт>' + ' ' * (len(TOKEN) - 13)) if '"id": 911' in x else x for x in stroki]


def _poziciya(db, zs='D05c'):
    with s.tx(db, True) as c:
        return dz.poziciya(c, zs)


def test_skryt_token_dozapis_otkazyvaet_i_podskazyvaet_stroki_bez_teksta(tmp_path):
    db, p, f = _prinyat(tmp_path)
    q, _ = _pravka(tmp_path, p, _skryt)
    with pytest.raises(s.Conflict) as e:
        dz.dozapis(db, q)
    t = str(e.value)
    assert 'переписан или откачен' in t and 'изменены уже принятые строки' in t and 'pereosnova.py' in t, t
    assert 'токен скрыт' not in t and TOKEN not in t, 'в отказе нет текста строк (в них бывают секреты)'
    ln = [i for i, x in enumerate(f.read_text(encoding='utf-8').splitlines(), 1) if '"id": 911' in x][0]
    assert f'строки {ln}' in t or f'строки {ln},' in t, (ln, t)


def test_pereosnova_proba_ne_pishet_a_da_pozvolyaet_dozapisi(tmp_path):
    db, p, f = _prinyat(tmp_path)
    q, fq = _pravka(tmp_path, p, _skryt)
    do = _poziciya(db)
    pl, st = po.pereosnova(db, 'D05c', fq)
    assert st == 'proba' and _poziciya(db) == do, 'без --da позиция не меняется'
    assert len(pl["izmeneny"]) == 1, pl
    assert pl['strok'] == do[2] and pl['bajty'] > 0, 'число принятых строк то же'
    assert pl['sha'] != do[1], 'а SHA начала другой'
    pl, st = po.pereosnova(db, 'D05c', fq, da=True)
    assert st == 'zapisano' and _poziciya(db) == (pl['bajty'], pl['sha'], pl['strok'])
    import sqlite3
    kc = sqlite3.connect(pl['kopiya_do'])
    with s.tx(pl['kopiya_do'], True) as c1:
        assert dz.poziciya(c1, 'D05c') == do, 'копия сделана ДО записи: в ней прежняя позиция'
    kc.close()
    pl, st = po.pereosnova(db, 'D05c', fq, da=True)
    assert st == 'uzhe_verno', 'повтор ничего не пишет'
    with s.tx(db, True) as c:
        n = c.execute("SELECT count(*) FROM history WHERE kind='ad2.poziciya' AND json_extract(details,'$.pereosnova') IS NOT NULL").fetchone()[0]
    assert n == 1
    res, status = dz.dozapis(db, q)                                    # дальше дозапись идёт как обычно — слово 913 принято
    assert status == 'imported'
    with s.tx(db, True) as c:
        assert c.execute("SELECT count(*) FROM inbox WHERE mid='913'").fetchone()[0] >= 1
    assert _poziciya(db)[2] == do[2] + 1


def test_pereosnova_ne_prinimaet_chuzhuyu_pravku(tmp_path):
    db, p, f = _prinyat(tmp_path)
    do = _poziciya(db)

    def drugoj_id(st):
        return [x.replace('"id": 911', '"id": 9110') for x in st]

    def drugoe_pole(st):
        return [x.replace('"user": "u"', '"user": "kto-to"', 1) if '"id": 910' in x else x for x in st]

    def udalena(st):
        return [x for x in st if '"id": 912' not in x]

    for mut in (drugoj_id, drugoe_pole, udalena):
        q, fq = _pravka(tmp_path, p, mut)
        with pytest.raises(s.Conflict):
            po.pereosnova(db, 'D05c', fq, da=True)
        assert _poziciya(db) == do, mut.__name__
        shutil.move(str(q), str(tmp_path / ("x_" + mut.__name__)))


def test_pereosnova_polya_razreshayutsya_yavno_i_net_otkata(tmp_path):
    db, p, f = _prinyat(tmp_path)
    q, fq = _pravka(tmp_path, p, lambda st: [x.replace('"user": "u"', '"user": "w"', 1) if '"id": 910' in x else x for x in st])
    with pytest.raises(s.Conflict, match='разрешено только'):
        po.pereosnova(db, 'D05c', fq)
    pl, st = po.pereosnova(db, 'D05c', fq, polya=('nachalo', 'user'))
    assert st == 'proba' and len(pl['izmeneny']) == 1
    koroche = tmp_path / 'koroche.jsonl'
    koroche.write_bytes(f.read_bytes().split(b'\n', 2)[2])              # откат: начало журнала срезано
    with pytest.raises(s.Conflict, match='короче принятого|откат'):
        po.pereosnova(db, 'D05c', koroche)
    with pytest.raises(s.Conflict, match='не журнал'):
        po.pereosnova(db, 'D04', f)


def test_dozapis_otkat_zhurnala_govorit_pro_koroche(tmp_path):
    db, p, f = _prinyat(tmp_path)
    q = tmp_path / 'c3'
    shutil.copytree(p, q)
    (q / 'journal-common.jsonl').write_bytes(f.read_bytes()[:-60].rsplit(b'\n', 1)[0] + b'\n')
    pv.zavershit_srez(str(q))
    with pytest.raises(s.Conflict, match='файл короче принятого'):
        dz.dozapis(db, q)


def test_cli_otkaz_kodom_2_bez_traceback(tmp_path):
    import subprocess
    db, p, f = _prinyat(tmp_path)
    q, fq = _pravka(tmp_path, p, lambda st: st[:-1])
    r = subprocess.run([sys.executable, '-B', os.path.join(os.path.dirname(po.__file__), 'pereosnova.py'), str(db), '--istochnik', 'D05c', '--fayl', str(fq)],
                       capture_output=True, text=True)
    assert r.returncode == 2 and r.stderr.startswith('ОТКАЗ') and 'Traceback' not in r.stderr, (r.returncode, r.stderr[-300:])

def test_pereosnova_lishnee_pole_i_net_prinyatogo_teksta(tmp_path, monkeypatch):
    db, p, f = _prinyat(tmp_path)
    do = _poziciya(db)
    q, fq = _pravka(tmp_path, p, lambda st: [x[:-1] + ", \"lishnee\": 1}" if "\"id\": 911" in x else x for x in _skryt(st)])
    with pytest.raises(s.Conflict, match="набор полей"):
        po.pereosnova(db, "D05c", fq, da=True)
    assert _poziciya(db) == do
    shutil.rmtree(q)
    monkeypatch.setattr(po.dz, "raskhozhdeniya", lambda c, zs, zh, k0, predel=0: [(2, None, "{}")])
    q, fq = _pravka(tmp_path, p, _skryt)
    with pytest.raises(s.Conflict, match="нет принятого текста"):
        po.pereosnova(db, "D05c", fq, da=True)

def test_pereosnova_bez_kopii_ne_pishet(tmp_path, monkeypatch):
    db, p, f = _prinyat(tmp_path)
    do = _poziciya(db)
    q, fq = _pravka(tmp_path, p, _skryt)
    monkeypatch.setattr(po.shutil, "disk_usage", lambda x: type("U", (), {"free": 10})())
    with pytest.raises(s.Conflict, match="мало места"):
        po.pereosnova(db, "D05c", fq, da=True)
    assert _poziciya(db) == do and not [x for x in os.listdir(tmp_path) if "do-pereosnovy" in x]
    monkeypatch.undo()
    pl, _ = po.pereosnova(db, "D05c", fq, da=True)
    open(pl["kopiya_do"], "ab").close()
    assert os.path.exists(pl["kopiya_do"])
    po.pereosnova(db, "D05c", fq, da=True)                          # повтор: «уже верно», копия не требуется


def _kontrol_common(db, papka):
    with s.tx(db, True) as c:
        return [r for r in dz.kontrol(c, papka) if r['istochnik'] == 'D05c'][0]


def _prichiny_na_srez(db, papka):
    """Причины стопа контроля на момент сразу после снятия среза (как обход сразу после дозаписи)."""
    from datetime import timedelta
    with s.tx(db, True) as c:
        t = dz.vremya_snyatiya(papka)
        return pv.kontrol_prichiny(c, na=(t + timedelta(minutes=1)).isoformat())


def test_posle_pereosnovy_kontrol_ne_schitaet_podtverzhdennuyu_pravku_poteryannoj(tmp_path):
    """25.12: после pereosnova --da и дозаписи контроль писал «журнал tg-remlab@common: потеряно правок — 1» — принятый текст в legacy остался прежним."""
    db, p, f = _prinyat(tmp_path)
    q, fq = _pravka(tmp_path, p, _skryt)
    assert _kontrol_common(db, q)['propuski_redakcij'] == 1, 'до подтверждения правка видна как потерянная — контроль её не прячет'
    po.pereosnova(db, 'D05c', fq, da=True)
    assert _kontrol_common(db, q)['propuski_redakcij'] == 0
    res, status = dz.dozapis(db, q)
    assert status == 'imported'
    k = _kontrol_common(db, q)
    assert k['propuski_redakcij'] == 0 and k['propuski'] == 0 and k['prefiks_ok'] and k['dubli_v_baze'] == 0 and k['lishnie_v_baze'] == 0
    assert not [x for x in _prichiny_na_srez(db, q) if 'потеряно правок' in x], _prichiny_na_srez(db, q)
    assert _prichiny_na_srez(db, q) == [], _prichiny_na_srez(db, q)


def test_podtverzhdenie_ne_pokryvaet_vtoruyu_pravku_toj_zhe_stroki(tmp_path):
    db, p, f = _prinyat(tmp_path)
    q, fq = _pravka(tmp_path, p, _skryt)
    po.pereosnova(db, 'D05c', fq, da=True)
    dz.dozapis(db, q)
    t = fq.read_text(encoding='utf-8')
    fq.write_text(t.replace('<токен скрыт>', '<ещё раз правили>'), encoding='utf-8')            # та же строка правлена ПОСЛЕ подтверждения
    k = _kontrol_common(db, q)
    assert k['propuski_redakcij'] == 1 and not k['prefiks_ok'], k


def test_podtverzhdenie_ne_pokryvaet_drugie_stroki(tmp_path):
    db, p, f = _prinyat(tmp_path)
    q, fq = _pravka(tmp_path, p, _skryt)
    po.pereosnova(db, 'D05c', fq, da=True)
    dz.dozapis(db, q)
    assert _kontrol_common(db, q)['propuski_redakcij'] == 0
    stroki = fq.read_text(encoding='utf-8').splitlines()
    stroki[0] = stroki[0].replace('слово 910', 'слово 910 иначе')                              # ДРУГАЯ принятая строка — не подтверждена
    fq.write_text(''.join(x + '\n' for x in stroki), encoding='utf-8')
    k = _kontrol_common(db, q)
    assert k['propuski_redakcij'] == 2 and not k['prefiks_ok'], k                   # правка и новой строки, и (раз начало файла не то, что подтверждено) старой подтверждённой — обе видны


def _tekst_911(novoe):
    """Правка строки слова 911: поле nachalo заменено на novoe (любое значение JSON), остальное то же."""
    def mut(stroki):
        out = []
        for x in stroki:
            if '"id": 911' in x:
                e = json.loads(x)
                e['nachalo'] = novoe
                x = json.dumps(e, ensure_ascii=False)
            out.append(x)
        return out
    return mut


@pytest.mark.parametrize('novoe', ['<то', '', 'совсем другой текст', None, 5, '<токен скрыт>', '<токен скрыт>   '],
                         ids=['obrezka3', 'pustoe', 'drugoj_tekst', 'null', 'chislo', 'bez_hvosta', 'inye_probely'])
def test_pereosnova_nachalo_tolko_zamena_tokena_ostalnoe_otkaz(tmp_path, novoe):
    db, p, f = _prinyat(tmp_path)
    do = _poziciya(db)
    q, fq = _pravka(tmp_path, p, _tekst_911(novoe))
    with pytest.raises(s.Conflict, match='не только заменой токена') as e:
        po.pereosnova(db, 'D05c', fq, da=True)
    assert 'строка 2' in str(e.value) and TOKEN not in str(e.value)
    assert _poziciya(db) == do and not [x for x in os.listdir(tmp_path) if 'do-pereosnovy' in x], 'отказ — ничего не записано, копия не сделана'
    r = subprocess.run([sys.executable, '-B', os.path.join(os.path.dirname(po.__file__), 'pereosnova.py'), str(db), '--istochnik', 'D05c', '--fayl', str(fq), '--da'],
                       capture_output=True, text=True)
    assert r.returncode == 2 and r.stderr.startswith('ОТКАЗ'), (r.returncode, r.stderr[-200:])


def test_pereosnova_drugoj_token_vmesto_prezhnego_otkaz(tmp_path):
    db, p, f = _prinyat(tmp_path)
    q, fq = _pravka(tmp_path, p, _tekst_911('987654321:BBFAKEFAKEFAKEFAKEFAKEFAKEFAKE_9999   x'))
    with pytest.raises(s.Conflict, match='не только заменой токена'):
        po.pereosnova(db, 'D05c', fq)


def test_pereosnova_zamena_tokena_s_ostalnym_tekstom_prohodit(tmp_path):
    db, p, f = _prinyat(tmp_path)
    q, fq = _pravka(tmp_path, p, _tekst_911('<токен скрыт>   x'))
    pl, st = po.pereosnova(db, 'D05c', fq)
    assert st == 'proba' and [x['strok'] for x in pl['izmeneny']] == [2]


def test_tolko_zamena_tokena_pravila():
    t = po.tolko_zamena_tokena
    assert t(TOKEN + ' @RemLab', '<токен скрыт>' + ' ' * 23 + ' @RemLab') and t(TOKEN + ' @RemLab', '<токен скрыт> @RemLab')      # как 25.12: метка добита пробелами
    assert not t(TOKEN + ' @RemLab', '<токен скрыт>' + ' ' * 23 + ' @Other') and not t('<токен скрыт> a', '<токен скрыт>   a')       # другой хвост; в старом токена не было
    assert not t(TOKEN + ' a b', '<токен скрыт> ' + ' ' * 5 + 'a')                                                                  # пробелы ВНУТРИ текста не добивка
    assert not t(TOKEN + ' a  b', '<токен скрыт> a b')                                                                       # пробелы в остальном тексте менять нельзя
    assert t(TOKEN + ' и дальше ' + TOKEN, '<токен скрыт> и дальше <токен скрыт>')
    assert not t(TOKEN, TOKEN) and not t(TOKEN + ' x', '<токен скрыт>') and not t('abc', 'abc')
    assert not t(TOKEN, None) and not t(None, '<токен скрыт>') and not t('', '')


def test_vremya_ne_token():
    """«10:30» и подобное — не токен: заменить его на «<токен скрыт>» нельзя (иначе любой текст с двоеточием можно стереть)."""
    assert not po.tolko_zamena_tokena('встреча 10:30 завтра', 'встреча <токен скрыт> завтра')
    assert not po.tolko_zamena_tokena('счёт 12345:abc', 'счёт <токен скрыт>')
