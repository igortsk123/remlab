"""Журнал задач (план советника v2.2, § 1, § 8, § 9): полномочия, переходы, ID/--ver, обрыв, битый хвост, запись мимо команды, импорт. Без боевых файлов: каталог — временный."""
import io
import json
import os
import sys
import threading
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'direktor'))
import zhurnal_zadach as ZZ  # noqa: E402

DT = 'KLYUCH-DIREKTORA'
NOW = datetime(2026, 12, 24, 1, 0, tzinfo=timezone.utc)
TG = 'common/tg-remlab/5086/1'
SHA1 = 'a' * 40
SHA2 = 'b' * 40


@pytest.fixture
def d(tmp_path):
    dd = str(tmp_path / 'zz')
    ZZ.vypolnit('nachat', dict(dt=DT, novyj=DT, id='nachalo'), dd, NOW)
    return dd


def D(cmd, d, z, id_, ver=None, now=NOW, **kw):
    a = dict(Z=z, id=id_, dt=DT, **kw)
    if ver is not None:
        a['ver'] = ver
    return ZZ.vypolnit(cmd, a, d, now)


def brief(tmp_path, text='[рабочий 1 common] Z1 · бриф', name='b.md'):
    p = tmp_path / name
    p.write_text(text, encoding='utf-8')
    return str(p)


def do_naznacheno(d, tmp_path, z='Z1', ver=1, id_='n1'):
    return D('naznacheno', d, z, id_, ver, okno='common/rabochiy-1', brief=brief(tmp_path))


def put_v_hod(d, tmp_path, z='Z1'):
    D('novaya', d, z, 'e-nov', 0, tekst='проба', tg=TG)
    o = do_naznacheno(d, tmp_path, z)
    W = dict(Z=z, nz=o['nz'], poruchenie=o['poruchenie'], kto='р1')
    ZZ.vypolnit('prinyal', dict(W, id='p1', otpechatok=o['otpechatok'][:12]), d, NOW)
    return o, W


def W_(d, cmd, W, id_, now=NOW, **kw):
    return ZZ.vypolnit(cmd, dict(W, id=id_, **kw), d, now)


def sostoyanie(d, z='Z1'):
    return ZZ.sostoyanie(d)[0]['z'][z]


def test_polnyj_put_do_zakryt(d, tmp_path):
    o, W = put_v_hod(d, tmp_path)
    assert o['poruchenie'] == 'Z1-n1' and len(o['nz']) == 16
    assert sostoyanie(d)['status'] == 'PRINYAL'
    W_(d, 'hod', W, 'h1', tekst='сделал 1 → дальше 2')
    W_(d, 'zhdu', W, 'zh1', kogo='CI', do='2026-12-24T03:30Z')
    assert sostoyanie(d)['status'] == 'ZHDU' and sostoyanie(d)['do_utc'] == '2026-12-24T03:30Z'
    W_(d, 'sdal', W, 's1', sha=SHA1)
    assert sostoyanie(d)['status'] == 'SDAL'
    r = D('zakryt', d, 'Z1', 'z1', sostoyanie(d)['ver'], sha=SHA1, proverka='CI: зелёный · живое: SHA сверен')
    assert r['status'] == 'ZAKRYT'
    assert ZZ.proverit(d) == []
    assert ZZ.spisok(ZZ.sostoyanie(d)[0]) == {}


def test_rabotnik_ne_pishet_zakryt_i_chuzhoe_poruchenie(d, tmp_path):
    o, W = put_v_hod(d, tmp_path)
    W_(d, 'sdal', W, 's1', sha=SHA1)
    with pytest.raises(ZZ.Otkaz):                                         # у работника нет --dt
        ZZ.vypolnit('zakryt', dict(Z='Z1', id='x', sha=SHA1, proverka='CI: зелёный · живое: сам себя принял', nz=o['nz'], ver=3), d, NOW)
    with pytest.raises(ZZ.Otkaz):                                         # неверный ключ директора
        ZZ.vypolnit('zakryt', dict(Z='Z1', id='x2', dt='чужой', sha=SHA1, proverka='CI: зелёный · живое: сам себя принял', ver=3), d, NOW)
    with pytest.raises(ZZ.Otkaz, match='nz'):                             # чужой ключ поручения
        ZZ.vypolnit('hod', dict(Z='Z1', id='x3', nz='0' * 16, tekst='я'), d, NOW)
    with pytest.raises(ZZ.Otkaz, match='не действует'):                   # другое поручение при верном ключе
        ZZ.vypolnit('hod', dict(Z='Z1', id='x4', nz=o['nz'], poruchenie='Z1-n9', tekst='я'), d, NOW)
    with pytest.raises(ZZ.Otkaz):                                         # команда директора от имени работника: ключ работника не годится
        ZZ.vypolnit('vozvrat', dict(Z='Z1', id='x5', dt=o['nz'], ver=3), d, NOW)


def test_zakryt_tolko_iz_sdal_i_tot_zhe_rezultat(d, tmp_path):
    o, W = put_v_hod(d, tmp_path)
    v = sostoyanie(d)['ver']
    with pytest.raises(ZZ.Otkaz, match='только из СДАЛ'):
        D('zakryt', d, 'Z1', 'z0', v, sha=SHA1, proverka='CI: зелёный · живое: проверка без сдачи')
    W_(d, 'sdal', W, 's1', sha=SHA1)
    v = sostoyanie(d)['ver']
    with pytest.raises(ZZ.Otkaz, match='сдан'):
        D('zakryt', d, 'Z1', 'z1', v, sha=SHA2, proverka='CI: зелёный · живое: другой результат')
    with pytest.raises(ZZ.Otkaz, match='proverka'):
        D('zakryt', d, 'Z1', 'z2', v, sha=SHA1)
    with pytest.raises(ZZ.Otkaz, match='не короче'):
        D('zakryt', d, 'Z1', 'z3', v, sha=SHA1, proverka='ок')
    assert sostoyanie(d)['status'] == 'SDAL'


def test_sdal_trebuet_neizmenyaemyj_rezultat(d, tmp_path):
    o, W = put_v_hod(d, tmp_path)
    for plohoj in ('HEAD', 'main', 'abc123', 'a' * 39):
        with pytest.raises(ZZ.Otkaz, match='SHA'):
            W_(d, 'sdal', W, 's-' + plohoj, sha=plohoj)
    W_(d, 'sdal', W, 's256', sha='c' * 64)                                # sha256 файла — годится
    assert sostoyanie(d)['sha'] == 'c' * 64


def test_povtor_id_bez_dublya_i_kollizia(d, tmp_path):
    D('novaya', d, 'Z1', 'e1', 0, tekst='проба')
    n = len(ZZ.chitat(d)[0])
    r = D('novaya', d, 'Z1', 'e1', 0, tekst='проба')
    assert r['povtor'] is True and r['n'] == n and len(ZZ.chitat(d)[0]) == n
    with pytest.raises(ZZ.Otkaz) as ex:
        D('novaya', d, 'Z1', 'e1', 0, tekst='другая формулировка')
    assert ex.value.kod == 5
    with pytest.raises(ZZ.Otkaz) as ex:                                   # тот же ID, другая команда
        D('ochered', d, 'Z1', 'e1', 1)
    assert ex.value.kod == 5


def test_povtor_naznacheno_vozvrashchaet_tot_zhe_nz(d, tmp_path):
    D('novaya', d, 'Z1', 'e1', 0, tekst='проба')
    a = do_naznacheno(d, tmp_path, ver=1)
    b = do_naznacheno(d, tmp_path, ver=1)
    assert b['povtor'] and b['nz'] == a['nz'] and b['poruchenie'] == a['poruchenie']
    assert sostoyanie(d)['nazn'] == 1


def test_ver_nesovpadenie_perechitaj(d, tmp_path):
    D('novaya', d, 'Z1', 'e1', 0, tekst='проба')
    with pytest.raises(ZZ.Otkaz) as ex:
        D('ochered', d, 'Z1', 'o1', 0)
    assert ex.value.kod == 3 and 'перечитай' in str(ex.value)
    with pytest.raises(ZZ.Otkaz, match='--ver'):                          # команда директора без --ver — отказ
        D('ochered', d, 'Z1', 'o2')
    D('ochered', d, 'Z1', 'o3', 1)


def test_oborvannyj_hvost_zapreshchaet_zapis_i_pochinit(d):
    D('novaya', d, 'Z1', 'e1', 0, tekst='проба')
    p = ZZ.puti(d)['zhurnal']
    with open(p, 'ab') as f:
        f.write(b'{"n": 3, "id": "oborv')
    assert ZZ.chitat(d)[1]
    with pytest.raises(ZZ.Otkaz) as ex:
        D('novaya', d, 'Z2', 'e2', 0, tekst='ещё')
    assert ex.value.kod == 6 and 'pochinit' in str(ex.value)
    r = ZZ.pochinit(d, NOW)
    assert r['chto'] == 'хвост убран' and os.path.isfile(r['hvost']) and open(r['hvost'], 'rb').read().startswith(b'{"n": 3')
    assert ZZ.chitat(d)[1] is None
    D('novaya', d, 'Z2', 'e2', 0, tekst='ещё')
    assert ZZ.proverit(d) == []


def test_tri_odnovremennye_zapisi_odin_nomer_kazhdomu(d):
    errs, res = [], []

    def go(i):
        try:
            res.append(D('novaya', d, f'Z{i}', f'par{i}', 0, tekst=f'задача {i}')['n'])
        except Exception as ex:  # noqa: BLE001
            errs.append(ex)
    ts = [threading.Thread(target=go, args=(i,)) for i in range(10, 16)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs and sorted(res) == list(range(2, 8))
    assert [e['n'] for e in ZZ.chitat(d)[0]] == list(range(1, 8)) and ZZ.proverit(d) == []


def test_oborvav_posle_zapisi_povtor_ne_dubliruet(d):
    """ssh оборвался после записи и fsync: вызывающий не видел ответа; повтор с тем же ID возвращает прежний ответ."""
    a = D('novaya', d, 'Z1', 'e1', 0, tekst='проба')
    b = D('novaya', d, 'Z1', 'e1', 0, tekst='проба')
    assert b['n'] == a['n'] and len(ZZ.chitat(d)[0]) == 2


def test_zhdu_srok_polnoe_utc_i_ne_dalshe_4_chasov(d, tmp_path):
    o, W = put_v_hod(d, tmp_path)
    for plohoj, mes in (('03:30', 'полное время UTC'), ('2026-12-24 03:30', 'полное время UTC'), ('2026-12-24T01:00Z', 'позже сейчас'),
                        ('2026-12-24T05:01Z', 'не дальше 4'), ('2026-12-23T03:30Z', 'позже сейчас')):
        with pytest.raises(ZZ.Otkaz, match=mes):
            W_(d, 'zhdu', W, 'zh-' + plohoj, kogo='CI', do=plohoj)
    with pytest.raises(ZZ.Otkaz, match='kogo'):
        W_(d, 'zhdu', W, 'zh-k', do='2026-12-24T03:30Z')
    W_(d, 'zhdu', W, 'zh-ok', kogo='Salad', do='2026-12-24T05:00Z')


def test_osvobodil_zakryvaet_staroe_poruchenie(d, tmp_path):
    o, W = put_v_hod(d, tmp_path)
    v = sostoyanie(d)['ver']
    with pytest.raises(ZZ.Otkaz, match='срок'):
        D('osvobodil', d, 'Z1', 'ov0', v, prover_do='2027-01-30T00:00Z')
    D('osvobodil', d, 'Z1', 'ov1', v, prover_do='2026-12-24T07:00Z')
    s = sostoyanie(d)
    assert s['status'] == 'OCHERED' and s['por'] is None and s['prover_do'] == '2026-12-24T07:00Z' and s['proshlye'] == ['Z1-n1']
    for cmd in ('hod', 'prinyal', 'sdal'):                                # старое поручение закрыто: со своим ключом — отказ
        with pytest.raises(ZZ.Otkaz):
            ZZ.vypolnit(cmd, dict(W, id='p-' + cmd, tekst='я', sha=SHA1, otpechatok=o['otpechatok'][:12]), d, NOW)
    o2 = D('naznacheno', d, 'Z1', 'n2', s['ver'], okno='common/rabochiy-2', brief=brief(tmp_path, '[рабочий 2 common] Z1 · бриф', 'b2.md'))
    assert o2['poruchenie'] == 'Z1-n2' and o2['nz'] != o['nz']
    with pytest.raises(ZZ.Otkaz):
        ZZ.vypolnit('hod', dict(W, id='old2', tekst='я'), d, NOW)         # ключ первого поручения новому не подходит


def test_brif_hranitsya_tochno_i_povtor_ego_dayot(d, tmp_path, capsys):
    D('novaya', d, 'Z1', 'e1', 0, tekst='проба')
    text = '[рабочий 1 common] Z1 · бриф\nстрока 2 — «кавычки» и пробелы  \n'
    do_naznacheno(d, tmp_path, ver=1) if False else D('naznacheno', d, 'Z1', 'n1', 1, okno='common/rabochiy-1', brief=brief(tmp_path, text))
    assert open(os.path.join(ZZ.puti(d)['brify'], 'Z1-n1.md'), encoding='utf-8').read() == text
    o = io.StringIO()
    assert ZZ.main(['povtor-brifa', 'Z1', '--dt', DT], d=d, out=o) == 0 and o.getvalue() == text
    assert ZZ.main(['povtor-brifa', 'Z1', '--dt', 'нет'], d=d, out=io.StringIO()) == 2


def test_prinyal_tolko_s_tem_otpechatkom(d, tmp_path):
    D('novaya', d, 'Z1', 'e1', 0, tekst='проба')
    o = do_naznacheno(d, tmp_path)
    W = dict(Z='Z1', nz=o['nz'], poruchenie=o['poruchenie'])
    with pytest.raises(ZZ.Otkaz, match='отпечаток'):
        ZZ.vypolnit('prinyal', dict(W, id='p0', otpechatok='0' * 12), d, NOW)
    with pytest.raises(ZZ.Otkaz, match='отпечаток'):
        ZZ.vypolnit('prinyal', dict(W, id='p00', otpechatok=o['otpechatok'][:6]), d, NOW)
    with pytest.raises(ZZ.Otkaz, match='только по принятому'):            # ХОД до ПРИНЯЛ — отказ
        ZZ.vypolnit('hod', dict(W, id='h0', tekst='сразу в ход'), d, NOW)
    ZZ.vypolnit('prinyal', dict(W, id='p1', otpechatok=o['otpechatok'][:12]), d, NOW)
    with pytest.raises(ZZ.Otkaz, match='только по принятому|только из НАЗНАЧЕНА'):   # второй ПРИНЯЛ — отказ
        ZZ.vypolnit('prinyal', dict(W, id='p2', otpechatok=o['otpechatok'][:12]), d, NOW)


def test_otmenena_trebuet_tg_ili_ne_zadacha(d):
    D('novaya', d, 'Z1', 'e1', 0, tekst='проба')
    with pytest.raises(ZZ.Otkaz, match='ОТМЕНЕНА'):
        D('otmenena', d, 'Z1', 'c0', 1, tekst='надоело')
    D('otmenena', d, 'Z1', 'c1', 1, tg='common/tg-remlab/5090/1')
    assert sostoyanie(d)['status'] == 'OTMENENA'
    D('novaya', d, 'Z2', 'e2', 0, tekst='проба')
    D('otmenena', d, 'Z2', 'c2', 1, tekst='не задача: это вопрос, не поручение')
    with pytest.raises(ZZ.Otkaz, match='уже'):
        D('otmenena', d, 'Z2', 'c3', 2, tekst='не задача: ещё раз')


def test_vozvrat_novyj_epizod_i_pauza(d, tmp_path):
    o, W = put_v_hod(d, tmp_path)
    W_(d, 'sdal', W, 's1', sha=SHA1)
    D('vozvrat', d, 'Z1', 'v1', sostoyanie(d)['ver'], tekst='правки по приёмке')
    s = sostoyanie(d)
    assert s['status'] == 'HOD' and s['vozvrat'] == 1
    D('pauza', d, 'Z1', 'pa1', s['ver'], tg='common/tg-remlab/5100/1')
    assert sostoyanie(d)['status'] == 'PAUZA'
    D('vozvrat', d, 'Z1', 'v2', sostoyanie(d)['ver'])
    assert sostoyanie(d)['status'] == 'HOD' and sostoyanie(d)['vozvrat'] == 2
    with pytest.raises(ZZ.Otkaz, match='ВОЗВРАТ'):
        D('vozvrat', d, 'Z1', 'v3', sostoyanie(d)['ver'])


def test_tg_odin_na_odnu_z_i_ne_zadacha(d):
    D('novaya', d, 'Z1', 'e1', 0, tekst='проба', tg=TG)
    with pytest.raises(ZZ.Otkaz, match='уже привязано'):
        D('novaya', d, 'Z2', 'e2', 0, tekst='проба', tg=TG)
    with pytest.raises(ZZ.Otkaz, match='машина/бот'):
        D('novaya', d, 'Z2', 'e3', 0, tekst='проба', tg='5086')
    D('novaya', d, 'Z3', 'e33', 0, tekst='третья')
    with pytest.raises(ZZ.Otkaz, match='уже привязано к Z1'):
        D('privyazat', d, 'Z3', 'pr0', 1, tg=TG)
    with pytest.raises(ZZ.Otkaz, match='нет в журнале'):
        D('privyazat', d, 'Z8', 'pr00', 0, tg='common/tg-remlab/5099/1')
    D('privyazat', d, 'Z1', 'pr1', 1, tg='common/tg-remlab/5087/1')
    st = ZZ.sostoyanie(d)[0]
    assert st['z']['Z1']['tg'] == [TG, 'common/tg-remlab/5087/1'] and st['tg'][TG] == 'Z1'
    with pytest.raises(ZZ.Otkaz, match='причина'):
        ZZ.vypolnit('ne_zadacha', dict(id='nz0', dt=DT, tg='common/tg-remlab/5088/1', tekst='коротко'), d, NOW)
    ZZ.vypolnit('ne_zadacha', dict(id='nz1', dt=DT, tg='common/tg-remlab/5088/1', tekst='вопрос про время, задачи нет'), d, NOW)
    assert 'common/tg-remlab/5088/1' in ZZ.sostoyanie(d)[0]['ne_zadacha']


def test_tekst_ne_dlinnee_300(d):
    with pytest.raises(ZZ.Otkaz, match='300'):
        D('novaya', d, 'Z1', 'e1', 0, tekst='я' * 301)
    D('novaya', d, 'Z1', 'e2', 0, tekst='я' * 300)


def test_novaya_poverh_otkrytoj_otkaz_a_poverh_zakrytoj_mozhno(d, tmp_path):
    D('novaya', d, 'Z1', 'e1', 0, tekst='проба')
    with pytest.raises(ZZ.Otkaz, match='уже открыта'):
        D('novaya', d, 'Z1', 'e2', 1, tekst='проба снова')
    D('otmenena', d, 'Z1', 'c1', 1, tekst='не задача: ошибочно заведена')
    D('novaya', d, 'Z1', 'e3', 2, tekst='заведена заново')
    assert sostoyanie(d)['status'] == 'NOVAYA'


def test_zapis_mimo_komandy_obnaruzhivaetsya(d):
    D('novaya', d, 'Z1', 'e1', 0, tekst='проба')
    D('novaya', d, 'Z2', 'e2', 0, tekst='вторая')
    assert ZZ.proverit(d) == []
    p = ZZ.puti(d)['zhurnal']
    s = open(p, encoding='utf-8').read()
    open(p, 'w', encoding='utf-8').write(s.replace('"проба"', '"подделка"'))        # правка руками
    bad = ZZ.proverit(d)
    assert bad and 'мимо команды' in bad[0]['chto']
    open(p, 'w', encoding='utf-8').write(s)
    assert ZZ.proverit(d) == []
    open(p, 'w', encoding='utf-8').write(''.join(s.splitlines(True)[:-1]))         # удалили последнюю строку: индекс помнит
    assert any('удалена строка' in b['chto'] for b in ZZ.proverit(d))


def test_zapis_vstavlennaya_s_neverhim_hashem_vidna(d):
    D('novaya', d, 'Z1', 'e1', 0, tekst='проба')
    p = ZZ.puti(d)['zhurnal']
    e = json.loads(open(p, encoding='utf-8').readlines()[-1])
    e.update(n=3, id='podlog', cmd='novaya', Z='Z9', ver=1, tekst='мимо команды')
    e['h'] = 'f' * 64
    with open(p, 'a', encoding='utf-8') as f:
        f.write(json.dumps(e, ensure_ascii=False) + '\n')
    assert any('мимо команды' in b['chto'] for b in ZZ.proverit(d))


def test_smena_direktora_novyj_klyuch_staryj_ne_rabotaet(d):
    D('novaya', d, 'Z1', 'e1', 0, tekst='проба')
    with pytest.raises(ZZ.Otkaz, match='уже назначен'):
        ZZ.vypolnit('nachat', dict(dt='x', novyj='x', id='n2'), d, NOW)
    ZZ.vypolnit('smena_dt', dict(dt=DT, novyj='NOVYJ', id='sm1'), d, NOW)
    with pytest.raises(ZZ.Otkaz):
        D('ochered', d, 'Z1', 'o1', 1)
    ZZ.vypolnit('ochered', dict(Z='Z1', id='o2', dt='NOVYJ', ver=1), d, NOW)
    assert 'KLYUCH' not in open(ZZ.puti(d)['zhurnal'], encoding='utf-8').read()     # в журнале только хеш ключа


def test_import_sverka_obe_storony(d, tmp_path):
    tsv = tmp_path / 'zadachi.tsv'
    tsv.write_text('Z1\tоткрытая\tр1\t40 %\nZ2\tсделана\tр1\t100 %\nZ3\tсвежая\tр2\t0 %\nZ4\tзакрыта в журнале\tр1\t70 %\nZ6\tстарая готовая\tр1\t100 %\n', encoding='utf-8')
    D('novaya', d, 'Z4', 'e4', 0, tekst='есть в журнале')
    D('novaya', d, 'Z5', 'e5', 0, tekst='есть в журнале, строки в tsv нет')
    D('novaya', d, 'Z2', 'e2', 0, tekst='в tsv 100 %, закрытия нет')
    r = ZZ.import_tsv(str(tsv), dict(dt=DT, kto='import'), d, NOW)
    # Z166 п. 2: Z2 — 100 % в реестре, в журнале без поручения (НОВАЯ) → ЗАКРЫТ импортом (раньше — спорная и висела «новой»)
    assert r['otkrytyh_do'] == 3 and r['otkrytyh_posle'] == 4 and r['sozdano'] == ['Z1', 'Z3'] and r['zakryto'] == ['Z2'] and r['v_ochered'] == ['Z1', 'Z3']
    assert sorted((x['Z'], x['chto']) for x in r['spornye']) == [('Z5', 'в журнале есть, в zadachi.tsv строки нет')]
    r2 = ZZ.import_tsv(str(tsv), dict(dt=DT, kto='import'), d, NOW)                     # повтор — ничего нового, спорные не закрыты сами
    assert r2['sozdano'] == r2['zakryto'] == [] and r2['otkrytyh_posle'] == 4 and len(r2['spornye']) == 1
    assert ZZ.sostoyanie(d)[0]['z']['Z2']['status'] == 'ZAKRYT' and ZZ.proverit(d) == []          # закрытая импортом без СДАЛ — не «повреждение журнала»
    assert 'Z6' not in ZZ.sostoyanie(d)[0]['z']                            # готовая (100 %) без записи в журнале — не заводится открытой


def test_fsync_pered_otvetom(d, monkeypatch):
    chisla = []
    monkeypatch.setattr(os, 'fsync', lambda fd: chisla.append(fd))
    D('novaya', d, 'Z1', 'e1', 0, tekst='проба')
    assert len(chisla) >= 1


def test_otpechatok_ot_soderzhimogo_briefa(d, tmp_path):
    D('novaya', d, 'Z1', 'e1', 0, tekst='проба')
    p = brief(tmp_path, 'точный текст брифа')
    o = D('naznacheno', d, 'Z1', 'n1', 1, okno='common/rabochiy-1', brief=p)
    assert o['otpechatok'] == ZZ.sha('точный текст брифа'.encode('utf-8'))


def test_naznacheno_tolko_iz_novaya_ochered(d, tmp_path):
    o, W = put_v_hod(d, tmp_path)
    with pytest.raises(ZZ.Otkaz, match='НАЗНАЧЕНА только'):
        D('naznacheno', d, 'Z1', 'n2', sostoyanie(d)['ver'], okno='common/rabochiy-2', brief=brief(tmp_path, 'другой', 'b3.md'))
    D('novaya', d, 'Z7', 'e7', 0, tekst='ещё одна')
    with pytest.raises(ZZ.Otkaz, match='нужно: okno'):
        D('naznacheno', d, 'Z7', 'n7', 1, brief=brief(tmp_path, 'x', 'b7.md'))


def test_povtor_brifa_tolko_poka_naznachena(d, tmp_path):
    o, W = put_v_hod(d, tmp_path)                                         # уже ПРИНЯЛ
    assert ZZ.main(['povtor-brifa', 'Z1', '--dt', DT], d=d, out=io.StringIO()) == 2


def test_proverka_hasha_s_indeksom_pri_peresobrannoj_cepochke(d):
    D('novaya', d, 'Z1', 'e1', 0, tekst='проба')
    D('novaya', d, 'Z2', 'e2', 0, tekst='вторая')
    p = ZZ.puti(d)['zhurnal']
    ev = [json.loads(x) for x in open(p, encoding='utf-8')]
    ev[1]['tekst'] = 'переписано'
    prev = '0' * 64
    for e in ev:                                                           # цепочка пересчитана — внутри журнала она сходится
        e['h'] = ZZ.hash_sobytiya(prev, e)
        prev = e['h']
    open(p, 'w', encoding='utf-8').write(''.join(json.dumps(e, ensure_ascii=False, sort_keys=True) + '\n' for e in ev))
    bad = ZZ.proverit(d)
    assert any('индексом' in b['chto'] for b in bad)


def _podlog(d, z, cmd, **kw):
    p = ZZ.puti(d)['zhurnal']
    ev = [json.loads(x) for x in open(p, encoding='utf-8')]
    e = dict(n=len(ev) + 1, id='podlog' + str(len(ev)), ch='x', ts='2026-12-24T01:00:00Z', cmd=cmd, sobytie=ZZ.IMENA[cmd], kto='?', otkuda='', Z=z, ver=1, otvet={}, **kw)
    e['h'] = ZZ.hash_sobytiya(ev[-1]['h'], e)
    with open(p, 'a', encoding='utf-8') as f:
        f.write(json.dumps(e, ensure_ascii=False, sort_keys=True) + '\n')


def test_zakryto_bez_priyomki_i_sobytie_bez_indeksa(d):
    D('novaya', d, 'Z1', 'e1', 0, tekst='проба')
    _podlog(d, 'Z1', 'zakryt')                                             # ЗАКРЫТ без СДАЛ, цепочка хешей честная
    assert any('закрыто без приёмки' in b['chto'] for b in ZZ.proverit(d))
    _podlog(d, 'Z1', 'hod', tekst='ещё')
    assert any('нет в индексе' in b['chto'] for b in ZZ.proverit(d))      # не последнее событие без индекса — мимо команды


def test_proverit_ловит_перестановку_строк_журнала_хеш_связан_с_предыдущим(d):
    for i in (1, 2, 3):
        D('novaya', d, f'Z{i}', f'e{i}', 0, tekst='проба')
    assert ZZ.proverit(d) == []
    p = ZZ.puti(d)['zhurnal']
    s = open(p, encoding='utf-8').read().splitlines(keepends=True)
    s[2], s[3] = s[3], s[2]                                                # строки с хешами целы, но стоят не в том порядке
    open(p, 'w', encoding='utf-8').write(''.join(s))
    assert any('хеш цепочки не сходится' in b['chto'] for b in ZZ.proverit(d))


def test_okno_zanyato_drugoj_zadachej_nelzya_naznachit(d, tmp_path):
    put_v_hod(d, tmp_path, 'Z1')                                           # Z1 в ходе в окне common/rabochiy-1
    D('novaya', d, 'Z2', 'e-z2', 0, tekst='вторая')
    with pytest.raises(ZZ.Otkaz, match='занято Z1'):
        D('naznacheno', d, 'Z2', 'n-z2', 1, okno='common/rabochiy-1', brief=brief(tmp_path, name='b2.md'))
    D('naznacheno', d, 'Z2', 'n-z2b', 1, okno='common/rabochiy-2', brief=brief(tmp_path, name='b3.md'))     # другое окно — можно


def test_okno_osvobozhdeno_i_zakryto_mozhno_zanovo(d, tmp_path):
    o, W = put_v_hod(d, tmp_path, 'Z1')
    D('osvobodil', d, 'Z1', 'osv', sostoyanie(d)['ver'], prover_do='2026-12-24T05:00Z')
    D('novaya', d, 'Z2', 'e-z2', 0, tekst='вторая')
    D('naznacheno', d, 'Z2', 'n-z2', 1, okno='common/rabochiy-1', brief=brief(tmp_path, name='b2.md'))     # ОСВОБОДИЛ освободил окно


def test_okno_ta_zhe_zadacha_mozhet_perenaznachitsya_v_to_zhe_okno(d, tmp_path):
    D('novaya', d, 'Z1', 'e-nov', 0, tekst='проба')
    D('naznacheno', d, 'Z1', 'n1', 1, okno='common/rabochiy-1', brief=brief(tmp_path))
    D('osvobodil', d, 'Z1', 'osv', 2, prover_do='2026-12-24T05:00Z')
    D('naznacheno', d, 'Z1', 'n2', 3, okno='common/rabochiy-1', brief=brief(tmp_path))                     # своё же окно не «занято»


def test_tg_ne_zadacha_na_privyazannyj_tg_otkaz(d):
    D('novaya', d, 'Z1', 'e1', 0, tekst='проба', tg=TG)
    with pytest.raises(ZZ.Otkaz, match='уже привязано к Z1'):
        ZZ.vypolnit('ne_zadacha', dict(id='nz1', dt=DT, tg=TG, tekst='это не задача, просто вопрос'), d, NOW)


def test_tg_novaya_i_privyazat_na_ne_zadachu_otkaz(d):
    ZZ.vypolnit('ne_zadacha', dict(id='nz1', dt=DT, tg=TG, tekst='это не задача, просто вопрос'), d, NOW)
    with pytest.raises(ZZ.Otkaz, match='не-задачей'):
        D('novaya', d, 'Z1', 'e1', 0, tekst='проба', tg=TG)
    D('novaya', d, 'Z1', 'e2', 0, tekst='проба без TG')
    with pytest.raises(ZZ.Otkaz, match='не-задачей'):
        D('privyazat', d, 'Z1', 'p1', 1, tg=TG)


def test_klyuch_iz_fajla(d, tmp_path, capsys):
    kf = tmp_path / 'direktor.klyuch'
    kf.write_text(DT + '\n', encoding='utf-8')
    kf.chmod(0o600)                                                                 # права ключа директора: чужим читать нельзя (Astra, п.5)
    assert ZZ.main(['novaya', 'Z1', 'проба', '--dt', '@' + str(kf), '--id', 'k1', '--ver', '0'], d=d, now=NOW) == 0
    assert ZZ.main(['novaya', 'Z2', 'проба', '--dt', '@' + str(tmp_path / 'нет'), '--id', 'k2', '--ver', '0'], d=d, now=NOW) == 2
    assert 'не прочитан' in capsys.readouterr().err


def test_main_kody_vozvrata_i_vyvod(d, tmp_path, capsys):
    assert ZZ.main(['novaya', 'Z1', 'проба', '--dt', DT, '--id', 'm1', '--ver', '0'], d=d, now=NOW) == 0
    assert json.loads(capsys.readouterr().out)['status'] == 'NOVAYA'
    assert ZZ.main(['novaya', 'Z1', 'проба', '--dt', 'нет', '--id', 'm2', '--ver', '1'], d=d, now=NOW) == 2
    assert 'ОТКАЗ' in capsys.readouterr().err
    assert ZZ.main(['ochered', 'Z1', '--dt', DT, '--id', 'm3', '--ver', '0'], d=d, now=NOW) == 3
    capsys.readouterr()
    assert ZZ.main(['spisok'], d=d, out=sys.stdout) == 0
    assert json.loads(capsys.readouterr().out) == {'NOVAYA': ['Z1']}
    assert ZZ.main(['proverit'], d=d, out=sys.stdout) == 0


# ── ПРИЁМКА: окно приёмщика записано в журнал (r6 принимает SHA исполнителя; naznacheno ему отказывает — Z уже у исполнителя) ──

def test_priemka_записывает_окно_и_sha_статус_не_трогает(d, tmp_path):
    put_v_hod(d, tmp_path)
    s0 = sostoyanie(d)
    D('priemka', d, 'Z1', 'pm1', s0['ver'], okno='common/рабочий 9', sha='abc1234')
    s = sostoyanie(d)
    assert s['status'] == s0['status'] and s['priemki'] == {'common/рабочий 9': 'abc1234'} and s['ver'] == s0['ver'] + 1 and s['okno'] == s0['okno']


def test_priemka_отказы_окно_исполнителя_плохой_sha_чужая_Z_и_только_директор(d, tmp_path):
    put_v_hod(d, tmp_path)
    ver = sostoyanie(d)['ver']
    with pytest.raises(ZZ.Otkaz, match='исполнитель'):
        D('priemka', d, 'Z1', 'pm1', ver, okno='common/rabochiy-1', sha='abc1234')
    with pytest.raises(ZZ.Otkaz, match='7–64 hex'):
        D('priemka', d, 'Z1', 'pm2', ver, okno='common/рабочий 9', sha='xyz')
    with pytest.raises(ZZ.Otkaz, match='нужно: sha'):
        D('priemka', d, 'Z1', 'pm3', ver, okno='common/рабочий 9')
    D('novaya', d, 'Z2', 'e2', 0, tekst='ещё в очереди')
    with pytest.raises(ZZ.Otkaz, match='ПРИЁМКА только'):
        D('priemka', d, 'Z2', 'pm4', 1, okno='common/рабочий 9', sha='abc1234')
    with pytest.raises(ZZ.Otkaz, match='ключ'):
        ZZ.vypolnit('priemka', dict(Z='Z1', id='pm5', ver=ver, dt='чужой', okno='common/рабочий 9', sha='abc1234'), d, NOW)


def test_priemka_забывается_при_возврате_и_закрытии(d, tmp_path):
    o, W = put_v_hod(d, tmp_path)
    D('priemka', d, 'Z1', 'pm1', sostoyanie(d)['ver'], okno='common/рабочий 9', sha='abc1234')
    W_(d, 'sdal', W, 'sd1', sha=SHA1, tekst='сдал')
    D('vozvrat', d, 'Z1', 'vz1', sostoyanie(d)['ver'], tekst='на доработку')
    assert sostoyanie(d)['priemki'] == {}


# ── ПЕРЕНОС: окно задачи сменилось (переезд окон на другую машину) ──────────────────────────────────────────────────────────

def test_perenos_меняет_окно_статус_и_ключ_те_же(d, tmp_path):
    o, W = put_v_hod(d, tmp_path)
    s0 = sostoyanie(d)
    D('perenos', d, 'Z1', 'pn1', s0['ver'], okno='router/r7')
    s = sostoyanie(d)
    assert s['okno'] == 'router/r7' and s['okno_bylo'] == s0['okno'] and s['status'] == s0['status'] and s['nz_h'] == s0['nz_h'] and s['ver'] == s0['ver'] + 1
    W_(d, 'hod', W, 'h-pn', tekst='ход после переезда')                                    # тот же ключ поручения работает


def test_perenos_отказы(d, tmp_path):
    put_v_hod(d, tmp_path)
    ver = sostoyanie(d)['ver']
    with pytest.raises(ZZ.Otkaz, match='уже в окне'):
        D('perenos', d, 'Z1', 'pn1', ver, okno=sostoyanie(d)['okno'])
    with pytest.raises(ZZ.Otkaz, match='машина/окно'):
        D('perenos', d, 'Z1', 'pn2', ver, okno='r7')
    with pytest.raises(ZZ.Otkaz, match='нужно: okno'):
        D('perenos', d, 'Z1', 'pn3', ver)
    D('novaya', d, 'Z2', 'e2', 0, tekst='в очереди')
    with pytest.raises(ZZ.Otkaz, match='ПЕРЕНОС только'):
        D('perenos', d, 'Z2', 'pn4', 1, okno='router/r8')
    with pytest.raises(ZZ.Otkaz, match='ключ'):
        ZZ.vypolnit('perenos', dict(Z='Z1', id='pn5', ver=ver, dt='чужой', okno='router/r7'), d, NOW)


def test_perenos_в_занятое_другой_задачей_окно_отказ(d, tmp_path):
    put_v_hod(d, tmp_path)
    D('novaya', d, 'Z2', 'e2', 0, tekst='вторая')
    (tmp_path / 'brief2.md').write_text('[р] Z2 · бриф', encoding='utf-8')
    D('naznacheno', d, 'Z2', 'n2', 1, okno='router/r7', brief=str(tmp_path / 'brief2.md'))
    with pytest.raises(ZZ.Otkaz, match='занято Z2'):
        D('perenos', d, 'Z1', 'pn1', sostoyanie(d)['ver'], okno='router/r7')


# ── ПОМОЩЬ: второе окно по Z (помощь, правка по приёмке) — как приёмка, но без SHA ──────────────────────────────────────────

def test_pomoshch_записывает_окно_без_sha_статус_не_трогает(d, tmp_path):
    put_v_hod(d, tmp_path)
    s0 = sostoyanie(d)
    D('pomoshch', d, 'Z1', 'pm1', s0['ver'], okno='common/рабочий 9')
    s = sostoyanie(d)
    assert s['status'] == s0['status'] and s['priemki'] == {'common/рабочий 9': None} and s['ver'] == s0['ver'] + 1 and s['okno'] == s0['okno']


def test_pomoshch_отказы_окно_исполнителя_плохое_окно_Z_не_в_работе_и_только_директор(d, tmp_path):
    put_v_hod(d, tmp_path)
    ver = sostoyanie(d)['ver']
    with pytest.raises(ZZ.Otkaz, match='исполнитель'):
        D('pomoshch', d, 'Z1', 'pm1', ver, okno='common/rabochiy-1')
    with pytest.raises(ZZ.Otkaz, match='машина/окно'):
        D('pomoshch', d, 'Z1', 'pm2', ver, okno='рабочий 9')
    D('novaya', d, 'Z2', 'e2', 0, tekst='ещё в очереди')
    with pytest.raises(ZZ.Otkaz, match='ПОМОЩЬ только'):
        D('pomoshch', d, 'Z2', 'pm4', 1, okno='common/рабочий 9')
    with pytest.raises(ZZ.Otkaz, match='ключ'):
        ZZ.vypolnit('pomoshch', dict(Z='Z1', id='pm5', ver=ver, dt='чужой', okno='common/рабочий 9'), d, NOW)


def test_pomoshch_забывается_при_возврате(d, tmp_path):
    o, W = put_v_hod(d, tmp_path)
    D('pomoshch', d, 'Z1', 'pm1', sostoyanie(d)['ver'], okno='common/рабочий 9')
    W_(d, 'sdal', W, 'sd1', sha=SHA1, tekst='сдал')
    D('vozvrat', d, 'Z1', 'vz1', sostoyanie(d)['ver'], tekst='на доработку')
    assert sostoyanie(d)['priemki'] == {}
