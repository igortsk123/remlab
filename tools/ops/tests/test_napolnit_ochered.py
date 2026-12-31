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
    monkeypatch.setattr(N, 'STATE', str(tmp_path / 'sost' / 'napolnenie.json'))      # --zapisat ведёт и контроль — состояние только во временную папку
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
    hod = ('[02:00] a2 → ВЗЯЛ Z910 · давно\n'                                 # 7 ч назад — вне окна
           'Wed 30.12 03:10 a1 → ВЗЯЛ Z900 · срок 04:00\n'                      # 5 ч 50 мин назад — в окне (дата точная)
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
    (papka / 'plan.md').write_text('# план (принят директором 30.12)\n\n## 3. Шаги\n\n| № | Шаг | Проверка | Оценка |\n|---|---|---|---|\n| 0 | Разведка env | цифры | 0,5 ч |\n'
                                   '| 2а | **Воркер** на стенде к 15:30 | зелёное | 1 ч |\n| 7 | Приёмка | PASS | — |\n\n## 4. Дальше\n| 9 | не из таблицы шагов | — | — |\n', encoding='utf-8')
    ks = N.kand_plan('Z777', 'T-1-z777/plan.md', '3')
    assert [k['z'] for k in ks] == ['Z777-s0', 'Z777-s2а', 'Z777-s7']
    assert ks[0]['prior'] == 3 and ks[1]['prior'] == 3 and ks[2]['prior'] == 5 and ks[1]['srok'] == '15:30' and ks[1]['sut'] == 'Воркер на стенде к 15:30'
    assert all(k['brief_raw'].endswith('plan.md') and k['napr'] == '3' for k in ks)


def test_shag_s_maketom_vladeltsa_i_so_slovom_vladeltsa_ne_kandidat(vremennoe):
    papka = vremennoe / 'logs' / 'T-3-z778'
    papka.mkdir()
    (papka / 'plan.md').write_text('код разрешён директором\n\n| № | Шаг | Проверка | Оценка |\n|---|---|---|---|\n| 1 | Ручка отчёта | тесты | 2 ч |\n| 2 | Экран ссылок | макет согласован; ширины 1600 | 5 ч |\n'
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
    monkeypatch.setattr(N, 'vse_kandidaty', lambda reestr=None, stat=None: (kands, {}, []))
    monkeypatch.setattr(N, 'chitat_paneli', lambda teper=None, ssh_run=None: (set(), ''))     # тесты не ходят по ssh на router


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
    sejchas = N.london_seychas().strftime('%H:%M')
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


# ───────── чужой глаз r14 (30.12): ворота плана, ХОД с датами, триггеры, панели, обрезка ─────────
SEJCHAS = datetime.datetime(2026, 12, 30, 9, 0)            # наивное время в тестах = Лондон


def test_hod_mnogodnevnyj_vcherashnee_ne_beretsya():
    """ХОД на несколько дней с похожим временем суток: вчерашние строки (в т.ч. «вчера в то же время») не считаются «за 6 ч»."""
    # порядок файла: старое сверху; сегодняшние строки — в конце (возрастают по времени): 07:30, 08:10
    hod = ('[09:00] a1 → ВЗЯЛ Z910 · позавчера\n[12:00] a2 → ВЗЯЛ Z911 · вчера\n[23:50] a3 → СДАЛ Z912\n[08:50] a9 → ВЗЯЛ Z916 · вчера, то же время суток\n'
           '[00:20] a4 → ВЗЯЛ Z913\n[07:30] a5 → ВЗЯЛ Z914\n[08:10] a6 → ВЗЯЛ Z915\n')
    vz, zk = N.hod_z(hod, SEJCHAS)
    assert vz == {'Z914', 'Z915'} and zk == set()
    assert len(N.hod_zapisi(hod, SEJCHAS)) == 2


def test_hod_s_datoj_tochnyj_vozrast_i_perehod_cherez_polnoch():
    hod = 'Tue 29.12 08:30 a1 → ВЗЯЛ Z930 · сутки назад\nWed 30.12 05:00 a2 → ВЗЯЛ Z931 · 4 ч назад\n'
    vz, _ = N.hod_z(hod, SEJCHAS)
    assert vz == {'Z931'}
    polnoch = '[23:50] a1 → ВЗЯЛ Z920\n[00:10] a2 → ВЗЯЛ Z921\n'
    vz2, _ = N.hod_z(polnoch, datetime.datetime(2026, 12, 30, 0, 30))
    assert vz2 == {'Z920', 'Z921'}


def test_hod_zapis_ne_po_poryadku_v_predelah_20_minut():
    hod = '[08:30] a1 → ВЗЯЛ Z940\n[08:40] a2 → ВЗЯЛ Z941\n[08:35] a3 → ВЗЯЛ Z942\n'
    assert N.hod_z(hod, SEJCHAS)[0] == {'Z940', 'Z941', 'Z942'}


def test_hod_po_londonu_a_ne_po_chasam_mashiny(monkeypatch):
    assert N._nach(datetime.datetime(2026, 7, 1, 9, 0)).utcoffset() == datetime.timedelta(hours=1)        # лето: BST
    assert N._nach(datetime.datetime(2026, 12, 30, 9, 0)).utcoffset() == datetime.timedelta(0)
    monkeypatch.setattr(N, 'london_seychas', lambda: datetime.datetime(2026, 12, 30, 9, 0, tzinfo=N.LONDON))
    assert N.hod_z('[02:00] a2 → ВЗЯЛ Z951\n[08:30] a1 → ВЗЯЛ Z950\n')[0] == {'Z950'}


def test_trigger_tolko_posle_slova_v_toj_zhe_klauze_i_pervaya_z():
    hod = ('[08:32] c7 → СДАНО SHA 7757566be (c7/z180f2-napolnitel, 2 файла) · в очередь: №3 — Z149-s1/s2/s4\n'                  # СДАНО без Z → ничего
           '[08:33] a5 №7 → директору · приёмка: СДАНО Z501 · итоги: Z502, Z503, Z504\n'                                      # закрыта только Z501
           '[08:34] a7 → ВЗЯЛ Z601 · Z602 ждёт слова, Z603 тоже\n'
           '[08:35] ХОД a10 → c2 · ВЗЯЛ Z701\n[08:35] [a5w1] ВЗЯЛ Z702\n'
           '[08:36] №5 r12 → директору · ВЗЯЛ дежурство №5 до 08:00: a5w2 взяла Z703\n'
           '[08:37] a3 №7 для a5 ВЗЯЛ Z705 · срок 09:05\n')
    vz, zk = N.hod_z(hod, SEJCHAS)
    assert zk == {'Z501'}
    assert vz == {'Z601', 'Z701', 'Z702', 'Z703', 'Z705'}
    assert 'Z149-s1' not in zk and 'Z602' not in vz and 'Z503' not in zk


def test_trigger_trebuet_imya_okna_v_nachale_stroki():
    hod = '[08:30] отчёт без окна: ВЗЯЛ Z800\n[08:31] 12 из 29 — ВЗЯЛ Z801\n[08:32] a1 → ВЗЯЛ Z802\n'
    assert N.hod_z(hod, SEJCHAS)[0] == {'Z802'}


def test_hod_dorogi_vydacha_po_id_dorogi_a_ne_vsya_z290():
    hod = '[08:30] a5 №7 → директору · ВЫДАЧА по дорогам Z290 (до 08:05): ВЫДАЧА a4 D06 (кадр зеркала) · ВЫДАЧА a12 D08/K03 (мост)\n'
    vz, _ = N.hod_z(hod, SEJCHAS)
    assert {'Z290-D06', 'Z290-D08', 'Z290-K03'} <= vz and 'Z290-D05' not in vz
    assert N.vo_mnozhestve('Z290-D06', vz) and not N.vo_mnozhestve('Z290-D05', vz)         # «Z290» целиком не гасит все дороги


def test_roditel_i_rebenok_z():
    assert N.vo_mnozhestve('Z180', {'Z180-n36'}) and N.vo_mnozhestve('Z152-s2', {'Z152'}) and not N.vo_mnozhestve('Z152-n3', {'Z152'}) and not N.vo_mnozhestve('Z290-D05', {'Z290'})


def test_paneli_poslednij_blok_i_dyry():
    log = ('❗ common common:remlab-c9 — занят — ● Z111 старый блок\n[08:30] обход\nвыдача: …\n=== ЛЕСТНИЦА ===\n❗ common common:remlab-c5 (Z177) → 15 мин → окну\n'
           '=== ВСЕ окна remlab ===\n  algor work:remlab-a2 — занят — ● Z163-x\n  router рабочие:r12 — занят — ● Z183-zamer принят\n[08:35] обход\n')           # последний блок ещё не дописан
    zs, dyra = N.paneli_z(log, datetime.datetime(2026, 12, 30, 8, 36))
    assert zs == {'Z177', 'Z163-x', 'Z183-zamer'} and dyra == ''               # взят предыдущий блок со строками окон; чужой Z111 из старого блока не попал
    zs, dyra = N.paneli_z(log, datetime.datetime(2026, 12, 30, 9, 30))
    assert zs == set() and 'мин назад' in dyra                                  # блок старше 20 мин — пусто и дыра, не молчим
    assert N.paneli_z('просто текст\n', SEJCHAS) == (set(), 'в obhod-rabochie.log нет блока «[ЧЧ:ММ] обход»')


def test_zadacha_na_paneli_otsekaetsya(vremennoe):
    b = brief(vremennoe)
    pol, ots = N.otobrat([kand('Z163', brief_raw=b), kand('Z164', brief_raw=b), kand('Z183-s2', brief_raw=b)], paneli={'Z163', 'Z183'})
    assert [x['z'] for x in pol] == ['Z164'] and 'панели' in prichiny(ots)['Z163'] and 'панели' in prichiny(ots)['Z183-s2']


def test_main_pishet_dyru_paneli_i_ne_molchit(vremennoe, monkeypatch, capsys):
    b = brief(vremennoe)
    podmena(monkeypatch, vremennoe, [kand('Z901', brief_raw=b)])
    monkeypatch.setattr(N, 'chitat_paneli', lambda teper=None, ssh_run=None: (set(), 'не прочитался (ssh на router)'))
    assert N.main([]) == 0
    assert 'панели окон не учтены' in capsys.readouterr().out


def test_vorota_plana_bez_pometki_nikogo_ne_kladem(vremennoe):
    papka = vremennoe / 'logs' / 'T-4-z779'
    papka.mkdir()
    tab = '| № | Шаг | Проверка | Оценка |\n|---|---|---|---|\n| 1 | Ручка отчёта | тесты | 2 ч |\n'
    (papka / 'plan.md').write_text('# план v2, только чтение, кода нет\n\n' + tab, encoding='utf-8')
    ks = N.kand_plan('Z779', 'T-4-z779/plan.md', '3')
    pol, ots = N.otobrat(ks)
    assert pol == [] and 'не принят директором' in prichiny(ots)['Z779-s1']
    pol, _ = N.otobrat(N.kand_plan('Z779', 'T-4-z779/plan.md', '3', prinyat_reestr=True))        # пометка в реестре
    assert [x['z'] for x in pol] == ['Z779-s1']
    (papka / 'plan.md').write_text('# план v2\nСтатус: принят директором 30.12\n\n' + tab, encoding='utf-8')                  # пометка в плане
    assert [x['z'] for x in N.otobrat(N.kand_plan('Z779', 'T-4-z779/plan.md', '3'))[0]] == ['Z779-s1']
    (papka / 'plan.md').write_text('# план v2\nне принят; ждём слова директора\n\n' + tab, encoding='utf-8')
    assert N.otobrat(N.kand_plan('Z779', 'T-4-z779/plan.md', '3'))[0] == []


def test_vorota_dorog_bez_pometki(vremennoe):
    papka = vremennoe / 'logs' / 'T-5-z290'
    papka.mkdir()
    (papka / 'dorogi.tsv').write_text('id\tdoroga\tchego_net\tstatus_05_30\tizmenilos_s_21_40\nD05\tручная\t\tне доказана\tZ402 ворота\n', encoding='utf-8')
    (papka / 'itog.md').write_text('итог по дорогам', encoding='utf-8')
    ks, _ = N.kand_dorogi(('Z290', 'T-5-z290/dorogi.tsv', 'T-5-z290/itog.md', '7'))
    pol, ots = N.otobrat(ks)
    assert pol == [] and 'не принят директором' in prichiny(ots)['Z290-D05']
    (papka / 'itog.md').write_text('итог по дорогам; принят директором', encoding='utf-8')
    ks, _ = N.kand_dorogi(('Z290', 'T-5-z290/dorogi.tsv', 'T-5-z290/itog.md', '7'))
    assert [x['z'] for x in N.otobrat(ks)[0]] == ['Z290-D05']


def test_sut_odno_predlozhenie_i_po_granice_slova(vremennoe):
    b = brief(vremennoe)
    dva = 'Разметка тура: вызовы room и photo на ссылках магазина. Плюс событие «скопировал ссылку»: вызвать tour.link_copied из кнопок кабинета.'
    t = N.stroka(kand('Z900', sut=dva), b)
    assert 'Плюс' not in t and 'link_copied' not in t and t.startswith('Z900 · Разметка тура') and '…' not in t       # второй пункт не склеен
    slova = [f'слово{i:02d}' for i in range(80)]
    t2 = N.stroka(kand('Z900', sut=' '.join(slova)), b)
    sut = t2[len('Z900 · '):t2.index(' · бриф: ')]
    assert sut.endswith('…') and sut[:-1].split(' ')[-1] in slova and len(t2) <= 300          # обрезано по границе слова, не «слово3…»
    skobka = N.stroka(kand('Z900', sut='Встроить маяк в injectTour (lib/trial/tour-page.ts:110-142 и ещё очень длинное описание ' + 'слово ' * 60), b)
    s3 = skobka[len('Z900 · '):skobka.index(' · бриф: ')]
    assert s3.count('(') == s3.count(')') and len(skobka) <= 300                               # не оборвано посреди скобки


def test_spisok_z_posle_triggera_beretsya_tolko_pervaya():
    assert N.hod_z('[08:30] a5 → СДАНО Z510, Z511, Z512\n', SEJCHAS)[1] == {'Z510'}
    assert N.hod_z('[08:30] a5 → ВЗЯЛ Z520 Z521\n', SEJCHAS)[0] == {'Z520'}


def test_london_seychas_s_poyasom_london():
    assert N.london_seychas().tzinfo is N.LONDON


def test_hod_data_otsekaet_vcherashnyuyu_stroku_s_pohozhim_vremenem():
    assert N.hod_z('Tue 29.12 08:30 a1 → ВЗЯЛ Z960 · вчера\n[08:50] a2 → ВЗЯЛ Z961\n', SEJCHAS)[0] == {'Z961'}


# ───────── снятые задачи очереди (r14: команда snyat, sost=snyata) ─────────


def test_snyataya_z_ne_kladetsya_povtorno_lokalno(vremennoe, monkeypatch, capsys):
    b = brief(vremennoe)
    c = Q.otkryt()
    Q.dobavit(c, 'Z901', 3, kto='c7', tekst='старая')
    Q.snyat(c, 'Z901', 'r13', 'ложная')
    assert Q.spisok(c) == []                                                        # обычный spisok снятую не видит — ровно та дыра, что закрываем
    assert N.zhivye_z() == {'Z901'} and N.snyatye_z() == {'Z901'}
    podmena(monkeypatch, vremennoe, [kand('Z901', brief_raw=b), kand('Z902', brief_raw=b)])
    assert N.main(['--zapisat']) == 0
    out = capsys.readouterr().out
    assert 'дубль, снята' in out and 'ЗАПИСАНО: 1 (Z902)' in out
    assert [r['z'] for r in Q.spisok(Q.otkryt(), sost='snyata')] == ['Z901']          # строка не перезаписана новой
    assert [r['z'] for r in Q.spisok(Q.otkryt())] == ['Z902']


def test_snyatye_po_ssh_vtoroj_vyzov_i_otkaz(monkeypatch):
    monkeypatch.setattr(Q, 'dostupna', lambda: False)
    vyzovy = []

    def ssh_ok(args):
        vyzovy.append(args)
        return (0, '[{"z": "Z902"}]') if '--sost' in args else (0, '[{"z": "Z903"}]')

    assert N.zhivye_z(ssh_run=ssh_ok) == {'Z902', 'Z903'}
    assert vyzovy == [['spisok', '--json'], ['spisok', '--sost', 'snyata', '--json']]
    assert N.snyatye_z(ssh_run=ssh_ok) == {'Z902'}
    assert N.zhivye_z(ssh_run=lambda a: (255, '') if '--sost' in a else (0, '[]')) is None        # снятые не прочитались — дубли не проверены
    assert N.snyatye_z(ssh_run=lambda a: (255, '')) is None


def test_otobrat_snyatye_prichina(vremennoe):
    b = brief(vremennoe)
    pol, ots = N.otobrat([kand('Z901', brief_raw=b), kand('Z902', brief_raw=b)], zhivye=set(), snyatye={'Z901'})
    assert [x['z'] for x in pol] == ['Z902'] and 'снята' in prichiny(ots)['Z901']


def test_main_snyatye_ne_prochitalis_kak_ochered_nedostupna(vremennoe, monkeypatch, capsys):
    b = brief(vremennoe)
    podmena(monkeypatch, vremennoe, [kand('Z901', brief_raw=b)])
    monkeypatch.setattr(N, 'snyatye_z', lambda ssh_run=None: None)
    assert N.main(['--zapisat']) == 6 and Q.spisok(Q.otkryt(), snyatye=True) == []



# ───────────── Z180-ochered-s4: --proverit (проверка формата плана до сдачи) ─────────────
PLAN_POLNYJ = ('---\nstatus: active\n---\n# план\n\n| № | Шаг | Проверка | Оценка | Готов | Результат | Зависит | Файлы |\n|---|---|---|---|---|---|---|---|\n'
               '| 1 | Замер | числа за два дня | 1 ч | готов п2 | отчёт zamer.md | — | tools/a.py |\n'
               '| 2 | Журнал | таблица без дублей | 1 ч | готов п3 | отчёт pul.md | s1 | tools/b.py |\n')
PLAN_PUSTOJ = ('# план\n\n| № | Шаг | Проверка | Оценка | Готов | Результат | Зависит | Файлы |\n|---|---|---|---|---|---|---|---|\n'
               '| 1 | Замер | — | 1 ч | | | | |\n| 2 | Журнал | таблица | 1 ч | готов | отчёт | s9 | tools/b.py |\n| 3 | Третий | ок | 1 ч | не готов | отчёт | — | x |\n')


def plan_fajl(tmp, tekst, imya='plan-t.md'):
    p = tmp / 'logs' / imya
    p.write_text(tekst, encoding='utf-8')
    return str(p)


def test_proverit_polnyj_plan_godeh(vremennoe, capsys):
    assert N.main(['--proverit', plan_fajl(vremennoe, PLAN_POLNYJ)]) == 0
    vyvod = capsys.readouterr().out
    assert 'ИТОГО: годен' in vyvod and 'план: утверждён' in vyvod and vyvod.count('· годен') == 2


def test_proverit_pustye_polya_postrochno(vremennoe, capsys):
    assert N.main(['--proverit', plan_fajl(vremennoe, PLAN_PUSTOJ)]) == 1
    s = {x.split(' · ')[0]: x for x in capsys.readouterr().out.splitlines()}
    # шаг 1: пусто всё; шаг 2: помечен, но зависит от несуществующего s9; шаг 3: «не готов» — отметки нет; план без status/пометки — не утверждён
    assert any(x.startswith('план: ❗ НЕ утверждён') for x in s)
    for polye in ('отметка «Готов: да»', 'результат', 'критерий приёмки', 'зависимости', 'область правок (файлы)'):
        assert polye in s['шаг 1']
    assert 's9: такого шага в плане нет' in s['шаг 2'] and 'отметка' not in s['шаг 2']
    assert 'отметка «Готов: да»' in s['шаг 3'] and 'результат' not in s['шаг 3']
    assert 'НЕ ГОДЕН' in s['ИТОГО: НЕ ГОДЕН'] and 'план не утверждён' in s['ИТОГО: НЕ ГОДЕН'] and 'с недостающим 3' in s['ИТОГО: НЕ ГОДЕН']


def test_proverit_plan_ne_utverzhden_pri_status_draft(vremennoe, capsys):
    assert N.main(['--proverit', plan_fajl(vremennoe, PLAN_POLNYJ.replace('status: active', 'status: draft'))]) == 1
    vyvod = capsys.readouterr().out
    assert 'НЕ утверждён' in vyvod and vyvod.count('· годен') == 2 and 'ИТОГО: НЕ ГОДЕН' in vyvod


def test_proverit_bez_stolbca_gotov(vremennoe, capsys):
    assert N.main(['--proverit', plan_fajl(vremennoe, '# план\nстатус: active\n\n| № | Шаг | Проверка | Оценка |\n|---|---|---|---|\n| 1 | Что-то | тест | 1 ч |\n')]) == 1
    assert 'столбца «Готов» нет' in capsys.readouterr().out


def test_proverit_otnositelnyj_put_ot_logs_i_oshibki(vremennoe, capsys):
    plan_fajl(vremennoe, PLAN_POLNYJ, 'plan-otn.md')
    assert N.main(['--proverit', 'plan-otn.md']) == 0
    capsys.readouterr()
    assert N.main(['--proverit', 'net-takogo.md']) == 2 and 'не прочитан' in capsys.readouterr().out
    assert N.main(['--proverit', plan_fajl(vremennoe, '# просто текст без таблицы\n')]) == 2 and 'нет таблицы шагов' in capsys.readouterr().out
    assert N.main(['--proverit']) == 2


def test_proverit_ni_ocheredi_ni_hod_ni_ssh(vremennoe, monkeypatch, capsys):
    """Режим только читает план: очередь, ХОД, панели и ssh не вызываются, база очереди не создаётся."""
    def nelzya(*a, **k):
        raise AssertionError('--proverit не должен ходить за очередью/ХОД/ssh')
    for imya in ('vse_kandidaty', 'zhivye_z', 'stroki_ocheredi', 'chitat_paneli', 'ssh', 'zapisat', 'pisat_sostoyanie'):
        monkeypatch.setattr(N, imya, nelzya)
    assert N.main(['--proverit', plan_fajl(vremennoe, PLAN_POLNYJ), '--zapisat']) == 0
    assert not (vremennoe / 'o.sqlite').exists() and not (vremennoe / 'sost').exists()


def test_proverit_sovpadaet_s_plan_stroki(vremennoe, capsys):
    """Тот же разбор, что у наполнителя: шаг, который `--proverit` назвал годным, `plan_stroki` отдаёт без `netu`; негодный — с `netu`."""
    p = plan_fajl(vremennoe, PLAN_POLNYJ + '| 3 | Пустой | — | 1 ч | готов | | | |\n')
    kand, st = N.plan_stroki('Z0', p, '1')
    assert [bool(k.get('netu')) for k in kand] == [False, False, True]
    N.main(['--proverit', p])
    vyvod = capsys.readouterr().out.splitlines()
    assert [('не хватает' in x) for x in vyvod if x.startswith('шаг ')] == [False, False, True]


# ───────────── Z180-ochered-s6: запас готовых шагов у ведущего ─────────────
T0 = 1_000_000.0


def snimok(mashina, okno, napr, vid='prostoj'):
    return {'mashina': mashina, 'okno': okno, 'napravlenie': str(napr), 'vid': vid, 'minuty': 7}


def test_okna_po_napr_poslednij_snimok_tolko_rabochie_bez_zakrytyh(vremennoe):
    c = Q.otkryt()
    assert Q.okna_po_napr(c) == {}                                      # снимков нет — окон не знаем
    Q.zapisat_snimki(c, [snimok('common', 'work:remlab-a1', 3)], teper=T0 - 600)                      # старый снимок не считается
    Q.zapisat_snimki(c, [snimok('common', 'work:remlab-a1', 3), snimok('common', 'work:remlab-a2', 3, 'zanyat'), snimok('algor', 'work:remlab-a3', 3, 'zakryt'),
                         snimok('router', 'рабочие:r5', 5), snimok('common', 'work:remlab-c2', 3), snimok('common', 'work:remlab-a9', 0)],
                     teper=T0, veduschie={'common work:remlab-c2'})
    assert Q.okna_po_napr(c) == {3: 2, 5: 1}                           # 3: a1+a2 (a3 закрыто, c2 — ведущий); 5: r5; без направления — нет


def test_defitsit_i_limity_po_okna_minus_gotovye():
    gotovo = {1: 0, 2: 3, 3: 1, 4: 5}
    okna = {1: 0, 2: 3, 3: 4, 4: 2, 6: 2}
    assert N.defitsit(gotovo, okna) == {3: dict(d=3, okna=4, gotovo=1, w=4), 6: dict(d=2, okna=2, gotovo=0, w=2)}        # у 1 окон нет, у 2 запас = окнам, у 4 больше окон
    assert N.limity_po_defitsitu(gotovo, okna) == {2: 0, 3: 3, 4: 0, 6: 2}      # до нормы (Z2371: множитель 1; W = окна — запасной путь без статистики)
    assert N.defitsit(gotovo, None) == {} and N.limity_po_defitsitu(gotovo, {}) == {}


def test_priemka_v_zapas_ne_zachityvaetsya():
    """Д1 r13: «приёмка в запас НЕ засчитывается» — 10 готовых приёмок ≠ запас, дефицит остаётся."""
    for z in ('Z177-q11-priemka', 'Z177-q11-priemka2', 'Z180-ochered-s3-priemka12'):
        assert N.eto_priemka(z), z
    for z in ('Z180-ochered-s3', 'Z177-priemka-kabinet', 'Z177-priemkax', 'Z-priemka-q1', None, ''):
        assert not N.eto_priemka(z), z
    stroki = [dict(z=f'Z177-q{i}-priemka', napr=3, sost='gotova') for i in range(10)] + [dict(z='Z177-q99-priemka3', napr=3, sost='vozvrashchena'), dict(z='Z177-p3-s9', napr=3, sost='gotova')]
    gotovo = N.gotovye_po_napr(stroki)
    assert gotovo[3] == 1                                     # только настоящий шаг, 11 приёмок не считаются
    assert N.defitsit(gotovo, {3: 4}) == {3: dict(d=3, okna=4, gotovo=1, w=4)}
    assert N.limity_po_defitsitu(gotovo, {3: 4}) == {3: 3}


def test_otobrat_limit_po_defitsitu_vmesto_pyati(vremennoe):
    b = brief(vremennoe)
    ks = [kand(f'Z91{i}', napr='3', brief_raw=b) for i in range(4)] + [kand('Z920', napr='4', brief_raw=b), kand('Z921', napr='6', brief_raw=b), kand('Z922', napr='6', brief_raw=b)]
    pol, ots = N.otobrat(ks, po={3: 2, 4: 0})                           # 3 — дефицит 2; 4 — запас полон; 6 — окон не знаем: прежние 5
    assert [x['z'] for x in pol] == ['Z910', 'Z911', 'Z921', 'Z922']
    pr = prichiny(ots)
    assert 'сверх лимита 2' in pr['Z912'] and 'не меньше числа окон' in pr['Z920']
    assert [x['z'] for x in N.otobrat(ks, po=1)[0]] == ['Z910', 'Z920', 'Z921']        # число — как раньше


DD3 = {3: dict(d=2, okna=4, gotovo=2, w=4)}
PRICH3 = {3: 'планы исчерпаны: все шаги уже в очереди или закрыты'}


def kont(s, dt_min, dd=None, prich=None, svob=None):
    """Один прогон контроля через dt_min мин после T0; адресат + уровень → список."""
    return N.kontrol(s, T0 + dt_min * 60, {}, {3: 2}, svob, defitsit_=DD3 if dd is None else dd, prichiny_=prich)


def dostavleno_vse(dei):
    return [(d, 'доставлена (ввод принят окном) · common w' if d['kuda'] == 'vedushchij' else 'строка в ХОД') for d in dei]


def ved(a):
    return [x for x in a if x['kuda'] == 'vedushchij']


def dire(a):
    return [x for x in a if x['kuda'] == 'direktor']


def test_kontrol_s54_R_menshe_W_vedushchemu_srazu():
    s = {}
    a = kont(s, 0, prich=PRICH3)
    assert [(x['kuda'], x['napr']) for x in ved(a)] == [('vedushchij', 3)] and 'R<норма' in ved(a)[0]['tekst'] and 'R=2 из W=4' in ved(a)[0]['tekst'] and 'Положи 2 независимых' in ved(a)[0]['tekst']
    assert ved(a)[0]['podtv'] == ['zs:3:0']
    assert 'zs:3:0' not in s                                  # контроль сам «доставлено» не пишет — только podtverdit после доставки


def test_kontrol_s54_ne_dostavleno_povtor_dostavleno_tishina():
    s = {}
    a = kont(s, 0)
    assert N.podtverdit(s, [(ved(a)[0], 'НЕ доставлена: код 5 · common w')], T0) == [] and 'zs:3:0' not in s      # недоставка — состояния нет
    assert [x['kl'] for x in ved(kont(s, 1))] == ['zs:3:0']                                                      # повтор в следующий прогон
    assert 'zs:3:0' in N.podtverdit(s, dostavleno_vse(kont(s, 2)), T0 + 120)
    assert kont(s, 3) == [] and kont(s, 4) == []                                                                  # доставлено — не плодим до +5 мин


def test_kontrol_s54_vedushchemu_0_5_15_30_min_direktoru_tolko_svodka_i_30():
    """Z180-ochered-s54 + Z2371: ведущему — сразу / +5 «пополни, вот Z» / +15 «напиши владельцу»; директору — часовая сводка и срочно только на +30."""
    s = {}
    a0 = kont(s, 0, prich=PRICH3)
    N.podtverdit(s, dostavleno_vse(a0), T0)
    a5 = kont(s, 5, prich=PRICH3)
    assert [(x['kuda'], x['kl']) for x in ved(a5)] == [('vedushchij', 'zs:3:5')] and 'не пополнен 5 мин' in ved(a5)[0]['tekst']
    N.podtverdit(s, dostavleno_vse(a5), T0 + 300)
    a15 = kont(s, 15, prich=PRICH3)
    assert [(x['kuda'], x['kl']) for x in ved(a15)] == [('vedushchij', 'zs:3:15')] and 'причина: планы исчерпаны' in ved(a15)[0]['tekst'] and 'napr-otvet 3' in ved(a15)[0]['tekst']
    N.podtverdit(s, dostavleno_vse(a15), T0 + 900)
    a30 = kont(s, 30, prich=PRICH3)
    assert [x['kl'] for x in dire(a30) if x['kl'] != 'zsvodka'] == ['zs:3:30'] and 'замещающего' in [x for x in dire(a30) if x['kl'] == 'zs:3:30'][0]['tekst']
    N.podtverdit(s, dostavleno_vse(a30), T0 + 1800)
    assert kont(s, 35) == [] and kont(s, 59) == []            # каждый уровень — раз за эпизод; дальше директору только часовая сводка


def test_kontrol_s54_odna_trevoga_na_adresata_vysshij_uroven_a_ne_lavina():
    """Контроль простоял 21 мин: ведущему — один (самый высокий) сигнал, а не лавина 0/5/15; нижние уровни засчитываются вместе с ним."""
    s = {}
    kont(s, 0)
    a = kont(s, 21)
    assert [(x['kuda'], x['kl']) for x in ved(a)] == [('vedushchij', 'zs:3:15')]
    assert sorted(ved(a)[0]['podtv']) == ['zs:3:0', 'zs:3:15', 'zs:3:5']
    N.podtverdit(s, dostavleno_vse(a), T0 + 1300)
    assert kont(s, 22) == []


def test_kontrol_s54_direktoru_ne_zaschitano_esli_hod_ne_zapisan():
    s = {}
    a = dire(kont(s, 0))
    assert len(a) == 1
    itogi = [(a[0], 'строка в ХОД'), ({'kuda': 'hod', 'napr': '', 'tekst': ''}, '❗ ХОД не записан: диск')]
    assert N.podtverdit(s, itogi, T0) == [] and 'zsvodka' not in s
    assert N.podtverdit(s, [(a[0], 'строка в ХОД (сухо — не писал)')], T0) == []      # сухой прогон — тоже не доставка


def test_kontrol_defitsit_propal_schet_sbrasyvaetsya():
    s = {}
    a = kont(s, 0)
    N.podtverdit(s, dostavleno_vse(a), T0)
    assert 'defz:3' in s and 'zs:3:0' in s
    assert N.kontrol(s, T0 + 11 * 60, {}, {3: 4}, defitsit_={}) == [] and 'defz:3' not in s and 'zs:3:0' not in s
    assert [x['kl'] for x in ved(kont(s, 12))] == ['zs:3:0']      # новый эпизод — с нуля: снова «сразу»
    assert 'zs:3:5' not in [x['kl'] for x in kont(s, 13)]


def test_defitsit_R_vmesto_gotovyh_podschet_obshchij_s_pulom(vremennoe):
    """R = доступные к выдаче: без приёмок, пауз «жду», срока, адресата вне живых окон (общее правило Q.prichina_nedostupna — оно же у пула)."""
    c = Q.otkryt()
    for i in range(3):
        Q.dobavit(c, f'Z80{i}', 3, kto='c7', prioritet=5, tekst='обычная', teper=T0 - 7200)
    Q.dobavit(c, 'Z810-priemka', 3, kto='c7', prioritet=5, tekst='приёмка', teper=T0 - 7200)
    Q.dobavit(c, 'Z820', 3, kto='c7', prioritet=5, tekst='для a7: адресная', teper=T0 - 7200)
    Q.dobavit(c, 'Z830', 3, kto='c7', prioritet=5, tekst='ждёт паузы', teper=T0 - 7200)
    Q.vzyat_z(c, 'a9', 'Z830', teper=T0 - 3600)
    Q.osvobodit(c, 'Z830', 'a9', 'жду: слово владельца', teper=T0 - 1800)
    assert Q.dostupnye_po_napr(c, teper=T0, zhivye=None)[3] == 4                 # 3 обычных + адресная (живые неизвестны); приёмка и пауза — нет
    assert Q.dostupnye_po_napr(c, teper=T0, zhivye={'a1', 'a2'})[3] == 3         # адресат a7 не жив → адресная недоступна
    assert Q.dostupnye_po_napr(c, teper=T0, zhivye={'a7'})[3] == 4
    pr = {r['z']: Q.prichina_nedostupna(c, r, T0, {'a1'}) for r in Q.spisok(c)}
    assert pr['Z801'] is None and pr['Z810-priemka'] == 'приёмка' and 'адресат a7 недоступен' == pr['Z820'] and pr['Z830'].startswith('пауза: слово владельца')
    assert N.defitsit(Q.dostupnye_po_napr(c, teper=T0, zhivye={'a1'}), {3: 5})[3] == dict(d=2, okna=5, gotovo=3, w=5)      # запас 3 < 5 окон — дефицит по R, а не по 6 готовым строкам


def test_dostupnye_napr_chitaet_iz_ocheredi_i_ssh_i_zapasnoj_put(vremennoe, monkeypatch):
    c = Q.otkryt()
    Q.dobavit(c, 'Z801', 3, kto='c7', prioritet=5, tekst='обычная', teper=T0 - 7200)
    Q.dobavit(c, 'Z802-priemka', 3, kto='c7', prioritet=5, tekst='приёмка', teper=T0 - 7200)
    assert N.dostupnye_napr()[3] == 1
    monkeypatch.setattr(Q, 'dostupna', lambda: False)
    assert N.dostupnye_napr(ssh_run=lambda a: (0, '{"3": 7}'))[3] == 7
    stroki = [dict(z='Z1', napr=3, sost='gotova'), dict(z='Z2', napr=3, sost='gotova')]
    assert N.dostupnye_napr(stroki, ssh_run=lambda a: (2, 'неизвестная команда'))[3] == 2      # старый CLI без «dostupnye» → прежний счёт
    assert N.dostupnye_napr(None, ssh_run=lambda a: (2, '')) is None


def test_kontrol_suho_ne_menyaet_sostoyanie():
    s = {}
    N.kontrol(s, T0, {}, {3: 2}, defitsit_={3: dict(d=2, okna=4, gotovo=2)}, suho=True)
    assert s == {}


def test_kontrol_poruchenie_bez_shagov_30_min_prosrochka():
    s = {}
    pit = {'Z9': {'napr': '3', 'vsego': 0, 'pomecheno': 0, 'nepomecheno': 0, 'vozrast_min': 29}, 'Z8': {'napr': '3', 'vsego': 2, 'pomecheno': 2, 'nepomecheno': 0, 'vozrast_min': 500}}
    assert N.kontrol(s, T0, {}, {3: 5}, plany_itog=pit) == []
    pit['Z9']['vozrast_min'] = 30
    a = N.kontrol(s, T0 + 60, {}, {3: 5}, plany_itog=pit)
    assert sorted(x['kuda'] for x in a) == ['direktor', 'vedushchij'] and all('Z9 без шагов уже 30 мин' in x['tekst'] for x in a) and 'Z8' not in str(a)
    assert N.kontrol(s, T0 + 600, {}, {3: 5}, plany_itog=pit) == []                              # не плодим


def test_prichiny_defitsita():
    pit = {'Z1': {'napr': '3', 'vsego': 2, 'pomecheno': 0, 'nepomecheno': 2, 'ischerpan': False}, 'Z2': {'napr': '4', 'vsego': 3, 'pomecheno': 3, 'nepomecheno': 0, 'ischerpan': True},
           'Z3': {'napr': '5', 'vsego': 3, 'pomecheno': 3, 'nepomecheno': 0, 'ischerpan': False}}
    defz = {n: dict(d=1, okna=2, gotovo=1) for n in (1, 3, 4, 5, 6)}
    p = N.prichiny_defitsita(defz, {1: ['Z101', 'Z102']}, pit)
    assert 'не легли в очередь: Z101, Z102' in p[1] and 'нет пунктов с отметкой «готов»: Z1' in p[3] and 'планы исчерпаны' in p[4] and 'ждут зависимостей' in p[5] and 'нет плана с таблицей шагов' in p[6]


def test_plan_stroki_vozrast_min(vremennoe):
    papka = vremennoe / 'logs' / 'T-1-z777'
    papka.mkdir()
    pl = papka / 'plan.md'
    pl.write_text('статус: active\n\n| № | Шаг | Проверка |\n|---|---|---|\n', encoding='utf-8')
    os.utime(pl, (time.time() - 45 * 60, time.time() - 45 * 60))
    ks, st = N.plan_stroki('Z777', 'T-1-z777/plan.md', '3')
    assert ks == [] and st['vsego'] == 0 and 44 <= st['vozrast_min'] <= 46


def vedushchij(zapusk_rc=0):
    zvali = []

    def zapusk(m, k, v):
        zvali.append((m, k))
        return zapusk_rc
    return zvali, zapusk


def test_dostavit_vedushchemu_dohodit_i_ostavlyaet_sled_v_hod(vremennoe):
    zvali, zapusk = vedushchij(0)
    hod = vremennoe / 'hod-d.txt'
    dei = [{'kuda': 'vedushchij', 'napr': 3, 'kl': 'zapas:3', 'tekst': 'служебное: разметь 2 независимых шагов'}, {'kuda': 'info', 'napr': 3, 'kl': 'isch:Z1', 'tekst': 'план Z1 исчерпан'}]
    r = N.dostavit(dei, ved={'3': ('common', 'common:remlab-c2')}, zapusk=zapusk, komanda=lambda okno, t: f'{okno}|{t}', hod_put=str(hod))
    assert [x[1].split(' · ')[0] for x in r] == ['доставлена (ввод принят окном)', 'не требует доставки']
    assert zvali == [('common', 'common:remlab-c2|[napolnit-kron → ведущему №3] служебное: разметь 2 независимых шагов')]
    s = hod.read_text(encoding='utf-8')
    assert 'ХОД napolnit-kron → ведущему №3 (common common:remlab-c2): служебное: разметь 2' in s and s.endswith('доставлена (ввод принят окном)\n') and 'директору' not in s


def test_dostavit_ne_dohodit_strochka_direktoru(vremennoe):
    zvali, zapusk = vedushchij(5)
    hod = vremennoe / 'hod-d.txt'
    r = N.dostavit([{'kuda': 'vedushchij', 'napr': 3, 'kl': 'k', 'tekst': 'тревога'}], ved={'3': ('common', 'w')}, zapusk=zapusk, komanda=lambda o, t: t, hod_put=str(hod))
    assert r[0][1].startswith('НЕ доставлена: код 5') and 'тревога до ведущего не дошла' in hod.read_text(encoding='utf-8')


def test_dostavit_vedushchij_ne_opredelen_i_direktoru_v_hod(vremennoe):
    zvali, zapusk = vedushchij(0)
    hod = vremennoe / 'hod-d.txt'
    dei = [{'kuda': 'vedushchij', 'napr': 6, 'kl': 'k', 'tekst': 'А'}, {'kuda': 'direktor', 'napr': 3, 'kl': 'k2', 'tekst': '❗ Б'}]
    r = N.dostavit(dei, ved={'3': ('common', 'w')}, zapusk=zapusk, komanda=lambda o, t: t, hod_put=str(hod))
    assert zvali == [] and 'ведущий не определён' in r[0][1] and r[1][1].startswith('строка в ХОД')
    s = hod.read_text(encoding='utf-8')
    assert 'ведущий не определён (sessii.tsv): А' in s and 'ХОД napolnit-kron → директору, напр 3: ❗ Б' in s


def test_dostavit_suho_ne_zovet_i_ne_pishet(vremennoe):
    zvali, zapusk = vedushchij(0)
    hod = vremennoe / 'hod-d.txt'
    r = N.dostavit([{'kuda': 'vedushchij', 'napr': 3, 'kl': 'k', 'tekst': 'А'}, {'kuda': 'direktor', 'napr': 3, 'kl': 'k2', 'tekst': 'Б'}], ved={'3': ('common', 'w')}, zapusk=zapusk, komanda=lambda o, t: t, hod_put=str(hod), suho=True)
    assert zvali == [] and not hod.exists() and r[0][1].startswith('доставил бы')


def test_main_dostavit_defitsit_do_okna_vedushchego(vremennoe, monkeypatch, capsys):
    """Сквозной: окон 8, R=1 → лимит до 15 (2×W−R), легло 5 → R=6<W=8; дефицит уже 12 мин → ведущему №3 «подтверди» уходит в окно и ложится в ХОД; состояние «доставлено» пишется после; повтор не плодит."""
    b = brief(vremennoe)
    podmena(monkeypatch, vremennoe, [kand(f'Z93{i}', napr='3', brief_raw=b) for i in range(5)])
    Q.dobavit(Q.otkryt(), 'Z990', 3, kto='x', prioritet=3, srok='', tekst='Z990 · готовая · бриф: x')
    monkeypatch.setattr(N, 'okna_napr', lambda ssh_run=None: {3: 8})
    zvali, zapusk = vedushchij(0)
    import types
    monkeypatch.setitem(sys.modules, 'obhod_rabochie', types.SimpleNamespace(vedushchie=lambda: {'3': ('common', 'common:remlab-c2')}, komanda_pinka=lambda o, t, zanyato_ok=False: f'{o}|{t}', ITOG_KOD={}))
    monkeypatch.setitem(sys.modules, 'napr', types.SimpleNamespace(zapusk=lambda m, k, v, taimaut=60: (zapusk(m, k, v), '', '')))
    os.makedirs(os.path.dirname(N.STATE), exist_ok=True)
    import json as _j
    open(N.STATE, 'w', encoding='utf-8').write(_j.dumps({'defz:3': time.time() - 12 * 60}))
    assert N.main(['--zapisat', '--kontrol', '--dostavit']) == 0
    out = capsys.readouterr().out
    assert 'ЛИМИТ по дефициту запаса (до нормы − доступные R): напр 3: до 7' in out and 'ЗАПИСАНО: 5' in out                  # норма 8 − 1 доступная = до 7; кандидатов 5 — все легли, R=6 < W=8
    assert 'ДОСТАВКА → vedushchij · напр 3 · доставлена' in out and len(zvali) == 1
    assert 'не пополнен 12 мин' in zvali[0][1] and 'R=6 из W=8' in zvali[0][1]      # 12 мин дефицита: ведущему один (высший достигнутый) сигнал — подтверждение
    assert N.chitat_sostoyanie().get('zs:3:0') and N.chitat_sostoyanie().get('zs:3:5')      # «доставлено» записано после доставки
    assert 'ХОД napolnit-kron → ведущему №3' in (vremennoe / 'hod.txt').read_text(encoding='utf-8')
    capsys.readouterr()
    assert N.main(['--kontrol', '--dostavit']) == 0
    assert 'ДОСТАВКА → vedushchij' not in capsys.readouterr().out and len(zvali) == 1                # повтор не плодит


def test_main_zapas_posle_zapisi_perechityvaetsya_iz_ocheredi_M9(vremennoe, monkeypatch, capsys):
    """Мутант M9 «stroki_posle = stroki»: R считается по ВТОРОМУ чтению очереди после записи, а не по первому. Первое чтение — R=1, после записи очередь другая — R=6."""
    b = brief(vremennoe)
    podmena(monkeypatch, vremennoe, [kand(f'Z96{i}', napr='3', brief_raw=b) for i in range(5)])
    monkeypatch.setattr(N, 'okna_napr', lambda ssh_run=None: {3: 8})
    monkeypatch.setattr(N, 'zapas_napr', lambda ssh_run=None: None)
    monkeypatch.setattr(N, 'dostupnye_napr', lambda stroki=None, ssh_run=None: N.gotovye_po_napr(stroki))      # счёт — по прочитанным строкам, а не по базе напрямую

    def stroki(n):
        return [{'z': f'Z{i}', 'sost': 'gotova', 'napr': 3} for i in range(n)]
    chtenia = []

    def stroki_ocheredi():
        chtenia.append(1)
        return stroki(1) if len(chtenia) == 1 else stroki(6)
    monkeypatch.setattr(N, 'stroki_ocheredi', stroki_ocheredi)
    zvali, zapusk = vedushchij(0)
    import types
    monkeypatch.setitem(sys.modules, 'obhod_rabochie', types.SimpleNamespace(vedushchie=lambda: {'3': ('common', 'common:remlab-c2')}, komanda_pinka=lambda o, t, zanyato_ok=False: f'{o}|{t}', ITOG_KOD={}))
    monkeypatch.setitem(sys.modules, 'napr', types.SimpleNamespace(zapusk=lambda m, k, v, taimaut=60: (zapusk(m, k, v), '', '')))
    assert N.main(['--zapisat', '--kontrol', '--dostavit']) == 0
    out = capsys.readouterr().out
    assert len(chtenia) >= 2 and 'ЗАПИСАНО: 5' in out
    assert 'R=6 из W=8' in out + ' '.join(t for _m, t in zvali) and 'R=1 из W=8' not in out + ' '.join(t for _m, t in zvali)


def test_main_okna_neizvestny_ostaetsya_po_pyat(vremennoe, monkeypatch, capsys):
    b = brief(vremennoe)
    podmena(monkeypatch, vremennoe, [kand(f'Z94{i}', napr='3', brief_raw=b) for i in range(7)])
    monkeypatch.setattr(N, 'okna_napr', lambda ssh_run=None: None)
    assert N.main([]) == 0
    out = capsys.readouterr().out
    assert 'ПОЛОЖИЛ БЫ: 5' in out and 'ЛИМИТ по дефициту' not in out
