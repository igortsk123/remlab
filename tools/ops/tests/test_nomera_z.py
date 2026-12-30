"""Z180-f2-nomera (r14): «Z419 дважды» — (1) ochered_rabochih.novyj_nomer / команда novyj-nomer: следующий свободный Z по очереди, реестру и ХОД (подномера Z419-s1 = 419; номер не резервируется);
(2) obhod_rabochie.z_dvazhdy: строка ХОД за час «ВЫДАЧА окно Z…» / «окно … ВЗЯЛ Z…», а Z в очереди у другого окна или направления → ❗ ведущим, один раз; строка не принимается за выдачу (hod_pro_okno/bez_vydachi).
Только tmp-база (OCHERED_DB), без ssh."""
import datetime as _dt
import os
import sys
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402


@pytest.fixture(autouse=True)
def okruzhenie(tmp_path, monkeypatch):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'o.sqlite'))
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))


VED = {1: ('router', 'рабочие:r13'), 2: ('algor', 'work:remlab-a2'), 3: ('common', 'common:remlab-c2'), 4: ('common', 'common:remlab-c1'), 5: ('router', 'рабочие:r12'),
       6: ('common', 'common:remlab-c3'), 7: ('algor', 'work:remlab-a5')}


def t(chas, minuta):
    return _dt.datetime(2026, 12, 30, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


def _c(*zadachi):
    c = Q.otkryt()
    for z, napr in zadachi:
        Q.dobavit(c, z, napr, kto='x', teper=1000)
    return c


# ---------- novyj-nomer ----------

def test_nomer_posle_samogo_bolshogo_iz_trekh_istochnikov():
    c = _c(('Z415', 7), ('Z416-s1', 3))
    assert Q.novyj_nomer(c)['z'] == 'Z417'                                                          # только очередь, подномер = 416
    assert Q.novyj_nomer(c, reestr='Z419\tпоказ\tсуть\n')['z'] == 'Z420'                            # реестр больше
    r = Q.novyj_nomer(c, reestr='Z419\tx\n', hod='[10:00] a5 ВЫДАЧА a3 Z421 (…)\n')
    assert r['z'] == 'Z422' and r['posledniy'] == 'Z421' and r['po_istochnikam'] == {'ХОД': 'Z421', 'очередь': 'Z416', 'реестр': 'Z419'}


def test_nomer_snyatye_i_prinyatye_tozhe_zanyaty():
    c = _c(('Z430', 3))
    c.execute("UPDATE zadachi SET sost='snyata' WHERE z='Z430'")      # «снять» (Z180f2-snyat) ещё не в main: то же состояние напрямую
    c.commit()
    assert Q.novyj_nomer(c)['z'] == 'Z431'                                                          # снятая не освобождает номер
    c2 = _c(('Z440', 3))
    Q.vzyat(c2, 'a14', napr=3, teper=2000)
    Q.sdat(c2, 'Z440', 'a14', 'готово', teper=2100)
    Q.prinyat(c2, 'Z440', 'c2', teper=2200)
    assert Q.novyj_nomer(c2)['z'] == 'Z441'


@pytest.mark.parametrize('tekst, ozhid', [('Z180-f2 Z180-n33 Z163-p2zapusk3', 181), ('xZ999 aZ998 Z-5', None), ('Z99999 Z12345', None), ('Z7 Z1', None), ('(Z419) «Z420»', 421), ('Z419-s4', 420)])
def test_razbor_nomerov(tekst, ozhid):
    ns = Q.nomera_v_tekste(tekst)
    assert (max(ns) + 1 if ns else None) == ozhid       # Z180-f2 → 180; слитное xZ999 и однозначные/пятизначные — не номера


def test_opechatka_v_hod_ne_utaskivaet_schet():
    c = _c(('Z415', 7))
    assert Q.novyj_nomer(c, hod='Z99999 тест\n')['z'] == 'Z416'
    assert Q.novyj_nomer(c, hod='Z9999 опечатка Z5001\n')['z'] == 'Z416' and Q.novyj_nomer(c, hod='Z5000\n')['z'] == 'Z5001'


def test_pustaya_ochered_i_net_nomerov():
    with pytest.raises(Q.OcheredError):
        Q.novyj_nomer(Q.otkryt())
    assert Q.novyj_nomer(Q.otkryt(), reestr='Z12\n')['z'] == 'Z13'


def test_komanda_novyj_nomer(tmp_path, capsys):
    _c(('Z415', 7))
    f = tmp_path / 'hod.txt'
    f.write_text('[10:00] a5 ВЫДАЧА a3 Z418 (…)\n', encoding='utf-8')
    assert Q.main(['novyj-nomer', '--hod-fajl', str(f)]) == 0
    out = capsys.readouterr().out
    assert out.startswith('Z419\t') and 'не резервируется' in out and 'ХОД не прочитан' not in out
    assert Q.main(['novyj-nomer', '--bez-hod']) == 0
    out = capsys.readouterr().out
    assert out.startswith('Z416\t') and 'ХОД не прочитан' in out                                 # без ХОД — номер по очереди и громкое предупреждение
    assert Q.main(['novyj-nomer', '--hod-fajl', str(tmp_path / 'net.txt')]) == 0
    assert 'ХОД не прочитан' in capsys.readouterr().out


def test_komanda_ne_rezerviruet():
    c = _c(('Z415', 7))
    n = c.execute('SELECT COUNT(*) FROM zadachi').fetchone()[0]
    Q.main(['novyj-nomer', '--bez-hod'])
    Q.main(['novyj-nomer', '--bez-hod'])
    assert c.execute('SELECT COUNT(*) FROM zadachi').fetchone()[0] == n and Q.novyj_nomer(c)['z'] == 'Z416'


# ---------- z_dvazhdy ----------

HOD_A5 = {'a5w1': '7', 'a4': '5', 'a3': '7', 'a8': '7'}


def _zd(hod_tekst, c, chas=10, minuta=30, hod=None):
    return O.z_dvazhdy(hod_tekst, VED, HOD_A5 if hod is None else hod, t(chas, minuta), Q, c)


def _vzyata(c, z, napr, kto):
    Q.dobavit(c, z, napr, kto='x', teper=1000)
    Q.vzyat(c, kto, napr=napr, teper=1100)


def test_vydacha_okna_na_z_chuzhogo_okna_zovet_vedushchikh():
    c = Q.otkryt()
    _vzyata(c, 'Z419', 5, 'a4')
    r = _zd('[10:20] a5 №7 → директору · ВЫДАЧА a5w1 Z419 (карточки)\n', c)
    assert len(r) == 1 and r[0][0] == 'z-dvazhdy a5w1 Z419'
    tx = r[0][1]
    assert 'ДУБЛЬ НОМЕРА Z419' in tx and 'a5w1' in tx and 'окном a4' in tx and '№5 (r12)' in tx and '№7 (a5)' in tx and 'novyj-nomer' in tx


def test_vzyal_okno_svoyu_z_i_chuzhuyu_gotovuyu():
    c = Q.otkryt()
    _vzyata(c, 'Z500', 5, 'a4')
    Q.dobavit(c, 'Z501', 3, kto='x', teper=1000)
    r = _zd('[10:21] a3 ВЗЯЛ Z500 (чужая) · срок 11:00\n[10:22] a8 → c1 №4 · ВЗЯЛ Z501 (из плана)\n', c)
    assert [k for k, _ in r] == ['z-dvazhdy a3 Z500', 'z-dvazhdy a8 Z501']
    assert 'готовой у направления 3, а окно a8 — направления 7' in r[1][1]


def test_svoya_z_i_toje_napravlenie_ne_dubl():
    c = Q.otkryt()
    _vzyata(c, 'Z419', 5, 'a4')
    Q.dobavit(c, 'Z502', 7, kto='x', teper=1000)
    assert _zd('[10:20] a4 ВЗЯЛ Z419 · срок 11:00\n', c) == []                                       # то же окно
    assert _zd('[10:20] a3 ВЗЯЛ Z502 (своё направление)\n', c) == []                                 # готовая того же направления
    assert _zd('[10:20] a3 ВЗЯЛ Z777 (нет в очереди)\n', c) == []                                     # Z нет в очереди — не наш случай
    assert _zd('[10:20] a3 ВЗЯЛ Z502\n', c, hod={}) == []                                            # направление окна неизвестно — не гадаем


def test_podnomer_tochno_i_prefiks_ne_putaetsya():
    c = Q.otkryt()
    _vzyata(c, 'Z419-s1', 5, 'a4')
    assert _zd('[10:20] a3 ВЗЯЛ Z419 (другая)\n', c) == []                                           # Z419 ≠ Z419-s1
    assert len(_zd('[10:20] a3 ВЗЯЛ Z419-s1\n', c)) == 1


def test_stroka_ne_starshe_chasa_i_polnoch():
    c = Q.otkryt()
    _vzyata(c, 'Z419', 5, 'a4')
    s = '[09:29] a5 ВЫДАЧА a5w1 Z419\n'
    assert _zd(s, c, 10, 30) == []
    assert len(_zd(s, c, 10, 29)) == 1                                                              # ровно 60 мин — ещё в окне
    assert len(_zd('[23:50] a5 ВЫДАЧА a5w1 Z419\n', c, 0, 20)) == 1                                  # через полночь


def test_vedushchii_avtor_vzyal_ne_dubl_i_vzyal_daleko_ot_avtora():
    c = Q.otkryt()
    _vzyata(c, 'Z419', 5, 'a4')
    assert _zd('[10:20] a5 №7 → директору · ВЗЯЛ Z419 в обзор\n', c, hod={'a5': '7'}) == []             # a5 — окно ведущего: ВЗЯЛ ведущего не считаем
    assert _zd('[10:20] a3 → c1 №4, c5, директору, r13, a2, a5 · сегодня утром по плану получила несколько задач; ВЗЯЛ Z419\n', c) == []     # ВЗЯЛ далеко от автора — пересказ


def test_stroka_dubl_ne_maskiruet_okno_ot_vydachi_i_bez_vydachi():
    c = Q.otkryt()
    _vzyata(c, 'Z419', 5, 'a4')
    tx = _zd('[10:20] a5 ВЫДАЧА a5w1 Z419\n', c)[0][1]
    stroka = f'[10:28] ИИ-директор {tx}\n'
    assert not O.hod_pro_okno(stroka, 'a5w1', t(10, 30)) and not O.hod_pro_okno(stroka, 'a4', t(10, 30)) and not O.hod_pro_okno(stroka, 'a5', t(10, 30))
    assert not O.zhdu_do(stroka, 'a5w1', t(10, 30))


def test_odin_raz_cherez_pisat_direktoru():
    sost, zapisano = {}, []

    def zapusk(m, kom, vh):
        zapisano.append(kom)
        return 0
    kl, tx = 'z-dvazhdy a5w1 Z419', '❗ ДУБЛЬ НОМЕРА Z419: …'
    a = O.pisat_direktoru([(kl, tx)], zapusk, sost, t(10, 30), raz_min=O.Z_DVAZHDY_RAZ_MIN)
    b = O.pisat_direktoru([(kl, tx)], zapusk, sost, t(10, 35) + 3600, raz_min=O.Z_DVAZHDY_RAZ_MIN)      # через час — молчим
    assert a[0][1] == 'записано в ХОД' and b[0][1] == 'недавно писали' and len(zapisano) == 1
    c2 = O.pisat_direktoru([(kl, tx)], zapusk, sost, t(10, 30) + 25 * 3600, raz_min=O.Z_DVAZHDY_RAZ_MIN)
    assert c2[0][1] == 'записано в ХОД'                                                              # через сутки можно


def test_obertka_ne_router_i_oshibka(monkeypatch):
    monkeypatch.delenv('OCHERED_DB')
    monkeypatch.setattr(Q, 'dostupna', lambda: False)
    assert O.z_dvazhdy_obhoda('[10:20] a5 ВЫДАЧА a5w1 Z419\n', VED, {}, t(10, 30)) == ([], None)
    monkeypatch.setattr(Q, 'dostupna', lambda: True)
    monkeypatch.setattr(Q, 'otkryt', lambda: (_ for _ in ()).throw(OSError('нет базы')))
    rows, osh = O.z_dvazhdy_obhoda('[10:20] a5 ВЫДАЧА a5w1 Z419\n', VED, {}, t(10, 30))
    assert rows == [] and 'OSError' in osh


def test_na_priemke_u_drugogo_okna_tozhe_dubl_i_povtor_stroki_odin_raz():
    c = Q.otkryt()
    _vzyata(c, 'Z419', 5, 'a4')
    Q.sdat(c, 'Z419', 'a4', 'готово', teper=1200)
    s = '[10:20] a5 ВЫДАЧА a5w1 Z419\n[10:25] a5 ВЫДАЧА a5w1 Z419 (ещё раз)\n'
    r = _zd(s, c)
    assert len(r) == 1 and 'на приёмке окном a4' in r[0][1]


@pytest.mark.parametrize('dop', ['чужой глаз', 'приёмка', 'ПРИЕМКА', 'помогаю', 'помощь a4', 'второй взгляд', 'ревью'])
def test_pomoshch_i_priemka_ne_dubl(dop):
    c = Q.otkryt()
    _vzyata(c, 'Z419', 5, 'a4')
    assert _zd(f'[10:20] a3 ВЗЯЛ Z419 · {dop} · срок 11:00\n', c) == [] and _zd(f'[10:20] a5 ВЫДАЧА a3 Z419 ({dop})\n', c) == []
    assert len(_zd('[10:20] a3 ВЗЯЛ Z419 · срок 11:00 (только чтение)\n', c)) == 1      # «только чтение» помощью не считается


def test_odin_vedushchij_v_stroke_i_neizvestnoe_napravlenie_okna():
    c = Q.otkryt()
    _vzyata(c, 'Z416', 7, 'a9')
    tx = _zd('[10:20] a3 ВЗЯЛ Z416\n', c)[0][1]
    assert 'ведущему №7 (a5)' in tx and ' и №' not in tx                                         # один ведущий — без «№7 (a5) и №7 (a5)»
    tx2 = _zd('[10:20] a3 ВЗЯЛ Z416\n', c, hod={})[0][1]
    assert 'ведущему №7 (a5)' in tx2 and '№?' not in tx2


# ---------- dobavit без номера ----------

def test_dobavit_bez_nomera_beryot_sleduyushchij(tmp_path, capsys):
    f = tmp_path / 'hod.txt'
    f.write_text('[10:15] a5 №7 → директору · ВЫДАЧА a9 Z420 (вручную)\n', encoding='utf-8')
    c = _c(('Z419', 5))
    assert Q.main(['dobavit', '4', '--kto', 'c1', '--tekst', 'CI postgres', '--hod-fajl', str(f)]) == 0
    out = capsys.readouterr().out
    assert out.startswith('Z421 добавлена (номер выдан автоматически): направление 4')              # Z420 занят выдачей в ХОД, Z419 — в очереди
    r = Q.spisok(c, napr=4)
    assert [x['z'] for x in r] == ['Z421'] and r[0]['tekst'] == 'CI postgres'


def test_dobavit_bez_nomera_hod_ne_prochitan_otkaz_ili_bez_hod(tmp_path, capsys):
    c = _c(('Z419', 5))
    assert Q.main(['dobavit', '4', '--hod-fajl', str(tmp_path / 'net.txt')]) == 4
    assert 'ХОД не прочитан' in capsys.readouterr().out and len(Q.spisok(c)) == 1                    # без ХОД не выдаём (номер мог уйти вручную)
    assert Q.main(['dobavit', '4', '--bez-hod']) == 0
    assert [x['z'] for x in Q.spisok(c, napr=4)] == ['Z420']


def test_dobavit_s_nomerom_kak_ranshe(tmp_path, capsys):
    c = _c(('Z419', 5))
    assert Q.main(['dobavit', 'Z419', '5']) == 4 and 'уже есть в очереди' in capsys.readouterr().out      # занятый — отказ
    assert Q.main(['dobavit', 'Z600', '3']) == 0 and capsys.readouterr().out.startswith('Z600 добавлена: направление 3')
    assert len(Q.spisok(c)) == 2


def test_dva_dobavit_podryad_raznye_nomera():
    c = Q.otkryt()
    _c(('Z419', 5))
    assert Q.main(['dobavit', '3', '--bez-hod']) == 0 and Q.main(['dobavit', '3', '--bez-hod']) == 0
    assert [x['z'] for x in Q.spisok(c, napr=3)] == ['Z420', 'Z421']


# ---------- Z не из очереди ----------

def _novaya(c, z, napr):
    Q.dobavit(c, z, napr, kto='x', teper=int(t(10, 0)))      # выдана сегодня: определяет границу «сегодняшних» номеров


def test_z_ne_iz_ocheredi_novyj_nomer_odin_raz_v_stroke():
    c = Q.otkryt()
    _novaya(c, 'Z414', 7)
    _novaya(c, 'Z419', 5)
    r = _zd('[10:15] a5 №7 → директору · ВЫДАЧА a9 Z423 (вручную)\n', c, hod={'a9': '7'})
    assert [k for k, _ in r] == ['z-ne-iz-ocheredi Z423']
    tx = r[0][1]
    assert 'Z423 не из очереди' in tx and 'ведущему №7 (a5)' in tx and 'dobavit' in tx and 'с Z414' in tx
    assert not O.hod_pro_okno(f'[10:28] ИИ-директор {tx}\n', 'a9', t(10, 30)) and 'ВЗЯЛ' not in tx.upper() and 'ВЫДАЧА' not in tx.upper()      # урок Z421 п.3
    assert len(_zd('[10:15] a9 ВЗЯЛ Z423\n[10:16] a9 ВЗЯЛ Z423 снова\n[10:17] a5 ВЫДАЧА a9 Z423\n', c)) == 1


def test_z_ne_iz_ocheredi_ne_srabatyvaet_na_staroe_podnomera_i_pomoshch():
    c = Q.otkryt()
    _novaya(c, 'Z414', 7)
    assert _zd('[10:15] a9 ВЗЯЛ Z306\n', c) == []                                                  # старый номер (ниже сегодняшних)
    assert _zd('[10:15] a9 ВЗЯЛ Z423-s1\n', c) == [] and _zd('[10:15] a9 ВЗЯЛ Z177-n99в\n', c) == []     # подномера и чужие схемы не трогаем
    assert _zd('[10:15] a9 ВЗЯЛ Z423 чужой глаз\n', c) == []                                       # помощь
    assert _zd('[10:15] a9 ВЗЯЛ Z414\n', c) == []                                                  # есть в очереди (и не чужая)
    assert _zd('[10:15] a9 ВЗЯЛ Z99999\n', c) == [] and _zd('[10:15] a9 ВЗЯЛ Z6000\n', c) == []
    assert _zd('[08:00] a9 ВЗЯЛ Z423\n', c) == []                                                  # старше часа


def test_z_ne_iz_ocheredi_net_chisel_za_sutki_ne_gadaem():
    c = Q.otkryt()
    Q.dobavit(c, 'Z414', 7, kto='x', teper=1000)             # очередь старше суток — границы «сегодня» нет
    assert _zd('[10:15] a9 ВЗЯЛ Z423\n', c) == []


def test_z_ne_iz_ocheredi_neizvestnoe_napravlenie():
    c = Q.otkryt()
    _novaya(c, 'Z414', 7)
    tx = _zd('[10:15] a9 ВЗЯЛ Z423\n', c, hod={})[0][1]
    assert 'ведущему окна' in tx and '№?' not in tx
