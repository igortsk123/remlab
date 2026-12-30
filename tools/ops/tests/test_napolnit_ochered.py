"""Z180-n33ф2 ч.4(г): наполнитель очереди из планов (tools/direktor/napolnit_ochered.py).
Отбор, дубль, «взято окном», строка без брифа, длина и перенос строки, сухо не пишет, --zapisat пишет ровно N, приоритет и срок доходят до очереди."""
import datetime
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import napolnit_ochered as N  # noqa: E402
import ochered_rabochih as Q  # noqa: E402


@pytest.fixture(autouse=True)
def vremennoe(tmp_path, monkeypatch):
    """Только временные файлы: база очереди — tmp (OCHERED_DB), бриф/ХОД/план — tmp; живую очередь и ~/remlab-logs тесты не трогают."""
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'o.sqlite'))
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    logs, bank = tmp_path / 'logs', tmp_path / 'bank'
    logs.mkdir()
    bank.mkdir()
    monkeypatch.setattr(N, 'LOGS', str(logs))
    monkeypatch.setattr(N, 'BANK', str(bank))
    monkeypatch.setattr(N, 'PROEKT', str(tmp_path / 'proekt'))
    monkeypatch.setattr(N, 'HOD', str(tmp_path / 'hod.txt'))
    return tmp_path


def brief(tmp, imya='brief-z900.md'):
    p = tmp / 'logs' / imya
    p.write_text('бриф', encoding='utf-8')
    return str(p)


def kand(z='Z900', napr='3', sut='сделать X', brief_raw='', prior=5, srok='', **kw):
    d = {'z': z, 'napr': napr, 'sut': sut, 'brief_raw': brief_raw, 'prior': prior, 'srok': srok, 'istochnik': 'тест', 'zakryta': False, 'tekst_otbora': sut}
    d.update(kw)
    return d


def prichiny(ots):
    return {z: pr for z, _ist, pr in ots}


# ───────── отбор ─────────
def test_otbor_kladet_gotovoe_i_otsekaet_ostalnoe(vremennoe):
    b = brief(vremennoe)
    k = [kand('Z901', brief_raw=b), kand('Z902', brief_raw=b, zakryta=True), kand('Z903', brief_raw=''), kand('Z904', brief_raw=b, sut='ждёт слова владельца: ответ владельца нужен'),
         kand('Z905', brief_raw=b, napr=''), kand('Z906', brief_raw=b, sut='платное: 5 долл. на Salad'), kand('Z907', brief_raw=b, sut='выкладка на прод')]
    pol, ots = N.otobrat(k)
    assert [x['z'] for x in pol] == ['Z901']
    p = prichiny(ots)
    assert 'закрыта' in p['Z902'] and 'брифа' in p['Z903'] and 'владельца' in p['Z904'] and 'направление' in p['Z905'] and 'платного' in p['Z906'] and 'платного' in p['Z907']


def test_dubl_z_uzhe_v_ocheredi(vremennoe):
    b = brief(vremennoe)
    pol, ots = N.otobrat([kand('Z901', brief_raw=b), kand('Z902', brief_raw=b)], zhivye={'Z901'})
    assert [x['z'] for x in pol] == ['Z902'] and 'дубль' in prichiny(ots)['Z901']


def test_povtor_v_istochnikah_odin_raz(vremennoe):
    b = brief(vremennoe)
    pol, ots = N.otobrat([kand('Z901', brief_raw=b), kand('Z901', brief_raw=b, istochnik='другой')])
    assert len(pol) == 1 and 'повтор' in prichiny(ots)['Z901']


def test_vzyato_oknom_v_hod_za_6_chasov(vremennoe):
    teper = datetime.datetime(2026, 12, 30, 9, 0)
    hod = ('Wed 30.12 03:10 a1 → ВЗЯЛ Z900 · срок 04:00\n'                      # 5 ч 50 мин назад — в окне… нет: 05:50 → да, в окне
           '[02:00] a2 → ВЗЯЛ Z910 · давно\n'                                 # 7 ч назад — вне окна
           '07:55 a3 ВЗЯЛ Z920-n2 · срок 08:40\n'
           '08:10 a4 → СДАЛ Z930 · готово\n')
    vz, zk = N.hod_z(hod, teper)
    assert 'Z900' in vz and 'Z920-n2' in vz and 'Z910' not in vz and 'Z930' in zk and 'Z930' not in vz
    b = brief(vremennoe)
    k = [kand('Z900', brief_raw=b), kand('Z910', brief_raw=b), kand('Z920-n2', brief_raw=b), kand('Z930', brief_raw=b), kand('Z920-n2-s1', brief_raw=b)]
    pol, ots = N.otobrat(k, vzyatye=vz, zakrytye=zk)
    assert [x['z'] for x in pol] == ['Z910']
    p = prichiny(ots)
    assert 'ВЗЯТА' in p['Z900'] and 'ВЗЯТА' in p['Z920-n2'] and 'ВЗЯТА' in p['Z920-n2-s1'] and 'закрыта' in p['Z930']


def test_vzyata_roditelskaya_z_snimaet_shagi_plana():
    assert N.vo_mnozhestve('Z152-s3', {'Z152'}) and N.vo_mnozhestve('Z152', {'Z152'}) and not N.vo_mnozhestve('Z1520', {'Z152'}) and not N.vo_mnozhestve('Z153-s1', {'Z152'})


def test_stroka_bez_briefa_ne_kandidat(vremennoe):
    pustaya = vremennoe / 'logs' / 'T-pustaya'
    pustaya.mkdir()
    kod = vremennoe / 'logs' / 'skript.py'
    kod.write_text('x', encoding='utf-8')
    assert N.najti_brief('') is None
    assert N.najti_brief('T-net-takogo/brief.md') is None
    assert N.najti_brief('T-pustaya') is None                 # папка без брифа
    assert N.najti_brief(str(kod)) is None                    # код брифом не считается
    (pustaya / 'brief-z1.md').write_text('б', encoding='utf-8')
    assert N.najti_brief('T-pustaya').endswith('brief-z1.md')  # папка с брифом — файл брифа
    assert N.najti_brief('~/remlab-logs/T-pustaya').endswith('brief-z1.md')


def test_dlina_i_perenos_stroki(vremennoe):
    b = brief(vremennoe)
    dlinnaya = 'очень длинная суть\nс переводом строки\tи табом ' * 40
    t = N.stroka(kand('Z900', sut=dlinnaya), b)
    assert len(t) <= 300 and '\n' not in t and '\t' not in t and '\r' not in t
    assert t.startswith('Z900 · ') and ' · бриф: ' in t and t.endswith(N.kratko_put(b)) and '…' in t
    korotkaya = N.stroka(kand('Z900', sut='коротко'), b)
    assert korotkaya == f'Z900 · коротко · бриф: {N.kratko_put(b)}'
    # бриф с путём, не оставляющим места для сути, — строки нет
    assert N.stroka(kand('Z900', sut='x'), '/' + 'a' * 290 + '.md') is None


def test_ustarevshij_brief_reestra_otsekaetsya(vremennoe):
    b = brief(vremennoe)
    staryj = time.time() - 5 * 86400
    os.utime(b, (staryj, staryj))
    pol, ots = N.otobrat([kand('Z900', brief_raw=b, svezhest=True), kand('Z901', brief_raw=b)])        # без svezhest (план) — не проверяем возраст
    assert [x['z'] for x in pol] == ['Z901'] and 'устарела' in prichiny(ots)['Z900']


def test_napr_filtr_i_limit_na_napravlenie(vremennoe):
    b = brief(vremennoe)
    k = [kand(f'Z90{i}', napr='3', brief_raw=b) for i in range(1, 5)] + [kand('Z950', napr='7', brief_raw=b)]
    pol, ots = N.otobrat(k, po=2)
    assert [x['z'] for x in pol] == ['Z901', 'Z902', 'Z950'] and sum('сверх лимита' in pr for pr in prichiny(ots).values()) == 2
    pol7, _ = N.otobrat(k, napr_filtr=7)
    assert [x['z'] for x in pol7] == ['Z950']


def test_napravlenie_iz_reestra_po_roditelskoj_z(vremennoe):
    b = brief(vremennoe)
    pol, _ = N.otobrat([kand('Z152-s2', napr='', brief_raw=b)], napr_reestr={'Z152': '3'})
    assert pol[0]['napr'] == '3'


# ───────── читалки ─────────
def test_chitalka_plana_shagi_tablicy(vremennoe):
    papka = vremennoe / 'logs' / 'T-1-z777'
    papka.mkdir()
    (papka / 'plan.md').write_text('# план\n\n## 3. Шаги\n\n| № | Шаг | Проверка | Оценка |\n|---|---|---|---|\n| 0 | Разведка env | цифры | 0,5 ч |\n'
                                   '| 2а | **Воркер** на стенде к 15:30 | зелёное | 1 ч |\n| 7 | Приёмка | PASS | — |\n\n## 4. Дальше\n| 9 | не из таблицы шагов | — | — |\n', encoding='utf-8')
    ks = N.kand_plan('Z777', 'T-1-z777/plan.md', '3')
    assert [k['z'] for k in ks] == ['Z777-s0', 'Z777-s2а', 'Z777-s7']
    assert ks[0]['prior'] == 3 and ks[1]['prior'] == 3 and ks[2]['prior'] == 5 and ks[1]['srok'] == '15:30' and ks[1]['sut'] == 'Воркер на стенде к 15:30'
    assert all(k['brief_raw'].endswith('plan.md') and k['napr'] == '3' for k in ks)


def test_shag_s_maketom_vladeltsa_i_so_slovom_vladeltsa_ne_kandidat(vremennoe):
    papka = vremennoe / 'logs' / 'T-3-z778'
    papka.mkdir()
    (papka / 'plan.md').write_text('| № | Шаг | Проверка | Оценка |\n|---|---|---|---|\n| 1 | Ручка отчёта | тесты | 2 ч |\n| 2 | Экран ссылок | макет согласован; ширины 1600 | 5 ч |\n'
                                   '| 3 | События мебели (если владелец скажет «нужны») | тест | 1 ч |\n| 4 | Включение на проде — только по кнопке владельца | живая проверка | 1 ч |\n', encoding='utf-8')
    pol, ots = N.otobrat(N.kand_plan('Z778', 'T-3-z778/plan.md', '3'))
    assert [k['z'] for k in pol] == ['Z778-s1'] and set(prichiny(ots)) == {'Z778-s2', 'Z778-s3', 'Z778-s4'}


def test_chitalka_reestra_i_zakrytie(vremennoe):
    reestr = [['Z800', 'ЛК', 'сделать кнопку', '0', 'очередь', '', 'T-x', '', '3'], ['Z801', 'ЛК', 'сделано', '100', 'готово', '', 'T-x', '', '3'], ['Z802', 'ЛК', 'ещё', '60', 'принят 28.12', '', 'T-x', '', '3'],
              ['Z803', 'API', 'без направления', '5', 'в работе', '', 'T-x'], ['мусор']]
    ks = N.kand_reestr(reestr)
    assert [k['z'] for k in ks] == ['Z800', 'Z801', 'Z802', 'Z803']
    assert [k['zakryta'] for k in ks] == [False, True, True, False] and ks[0]['napr'] == '3' and ks[3]['napr'] == '' and ks[0]['sut'] == 'ЛК: сделать кнопку'
    assert N.napr_iz_reestra(reestr) == {'Z800': '3', 'Z801': '3', 'Z802': '3'}


def test_chitalka_dorog_bez_svoej_z_otsechena(vremennoe):
    papka = vremennoe / 'logs' / 'T-2-z290'
    papka.mkdir()
    (papka / 'dorogi.tsv').write_text('id\tdoroga\tchego_net\tstatus_05_30\tizmenilos_s_21_40\n'
                                      'D01\tбоевая\t\tзелёная\t\nD05\tручная\t\tне доказана\tZ402 (a9) ворота\nD07\tнесколько фото\t\tне подключена\t\nK17\tk51\t\tобъявлена, товаров 0 — НЕ удалять\tZ500\n', encoding='utf-8')
    (papka / 'itog.md').write_text('итог', encoding='utf-8')
    ks, bez = N.kand_dorogi(('Z290', 'T-2-z290/dorogi.tsv', 'T-2-z290/itog.md', '7'))
    assert [k['z'] for k in ks] == ['Z290-D05'] and ks[0]['napr'] == '7' and [z for z, _ in bez] == ['Z290-D07']


# ───────── запись ─────────
def podmena(monkeypatch, vremennoe, kands, hod=''):
    (vremennoe / 'hod.txt').write_text(hod, encoding='utf-8')
    monkeypatch.setattr(N, 'vse_kandidaty', lambda reestr=None: (kands, {}, []))


def test_suho_ne_pishet_v_ochered(vremennoe, monkeypatch, capsys):
    b = brief(vremennoe)
    podmena(monkeypatch, vremennoe, [kand('Z901', brief_raw=b), kand('Z902', brief_raw=b)])
    assert N.main([]) == 0
    out = capsys.readouterr().out
    assert 'ПОЛОЖИЛ БЫ: 2' in out and 'Z901' in out
    assert Q.spisok(Q.otkryt()) == []


def test_zapisat_pishet_rovno_N_s_prioritetom_i_srokom(vremennoe, monkeypatch, capsys):
    b = brief(vremennoe)
    podmena(monkeypatch, vremennoe, [kand('Z901', brief_raw=b, prior=3, srok='15:30'), kand('Z902', brief_raw=b), kand('Z903', brief_raw=b), kand('Z950', napr='7', brief_raw=b),
                                     kand('Z904', brief_raw='')])
    assert N.main(['--zapisat', '--napr', '3', '--po', '2', '--kto', 'C7']) == 0
    sp = Q.spisok(Q.otkryt())
    assert [r['z'] for r in sp] == ['Z901', 'Z902']                       # ровно 2: лимит --po, 7-е направление и Z904 без брифа не легли
    r1 = sp[0]
    assert r1['napr'] == 3 and r1['prioritet'] == 3 and r1['srok'] == '15:30' and r1['sost'] == 'gotova' and r1['tekst'].startswith('Z901 · ') and 'бриф: ' in r1['tekst'] and len(r1['tekst']) <= 300
    assert 'ЗАПИСАНО: 2' in capsys.readouterr().out
    ev = Q.otkryt().execute('SELECT kto, dejstvie FROM sobytiya').fetchall()
    assert [tuple(e) for e in ev] == [('c7', 'dobavlena')] * 2          # kto нормализован в c7


def test_povtornyj_zapusk_ne_dubliruet(vremennoe, monkeypatch):
    b = brief(vremennoe)
    podmena(monkeypatch, vremennoe, [kand('Z901', brief_raw=b)])
    assert N.main(['--zapisat']) == 0
    assert N.main(['--zapisat']) == 0
    assert len(Q.spisok(Q.otkryt())) == 1


def test_zapisat_ne_beret_vzyatoe_oknom(vremennoe, monkeypatch):
    b = brief(vremennoe)
    sejchas = datetime.datetime.now().strftime('%H:%M')
    podmena(monkeypatch, vremennoe, [kand('Z901', brief_raw=b), kand('Z902', brief_raw=b)], hod=f'[{sejchas}] a1 → ВЗЯЛ Z901 · срок 23:59\n')
    assert N.main(['--zapisat']) == 0
    assert [r['z'] for r in Q.spisok(Q.otkryt())] == ['Z902']


def test_ssh_put_kogda_ochered_ne_zdes(vremennoe, monkeypatch):
    """С других машин — только ssh-CLI: команда dobavit со всеми полями; без списка очереди дубли не проверить — запись отказывает."""
    vyzovy = []

    def ssh_ok(args):
        vyzovy.append(args)
        return (0, '[]') if args[0] == 'spisok' else (0, 'добавлена')

    monkeypatch.setattr(Q, 'dostupna', lambda: False)
    assert N.zhivye_z(ssh_run=ssh_ok) == set()
    ok, bad = N.zapisat([dict(kand('Z901'), napr='3', tekst='Z901 · x · бриф: /b.md', brief='/b.md', srok='15:30', prior=3)], kto='c7', ssh_run=ssh_ok)
    assert ok == ['Z901'] and not bad
    assert vyzovy[-1] == ['dobavit', 'Z901', '3', '--kto', 'c7', '--prior', '3', '--tekst', 'Z901 · x · бриф: /b.md', '--srok', '15:30']
    assert N.zhivye_z(ssh_run=lambda a: (255, '')) is None
    ok, bad = N.zapisat([dict(kand('Z902'), napr='3', tekst='t', brief='/b.md')], ssh_run=lambda a: (4, '❗ Z902: уже есть в очереди'))
    assert not ok and bad[0][0] == 'Z902'


def test_zapisat_otkaz_esli_ochered_nedostupna(vremennoe, monkeypatch, capsys):
    b = brief(vremennoe)
    podmena(monkeypatch, vremennoe, [kand('Z901', brief_raw=b)])
    monkeypatch.setattr(N, 'zhivye_z', lambda ssh_run=None: None)
    assert N.main(['--zapisat']) == 6
    assert 'дубли' in capsys.readouterr().out
    assert Q.spisok(Q.otkryt()) == []


def test_oshibka_ocheredi_daet_kod_4(vremennoe, monkeypatch, capsys):
    b = brief(vremennoe)
    podmena(monkeypatch, vremennoe, [kand('Z901', brief_raw=b)])

    def otkaz(*a, **kw):
        raise Q.OcheredError('гонка: уже есть')

    monkeypatch.setattr(Q, 'dobavit', otkaz)
    assert N.main(['--zapisat']) == 4
    assert 'ОШИБКИ' in capsys.readouterr().out


def test_parametry(vremennoe, capsys):
    assert N.main(['--napr', '9']) == 2 and N.main(['--po', 'x']) == 2
    assert N.main(['--help']) == 0
