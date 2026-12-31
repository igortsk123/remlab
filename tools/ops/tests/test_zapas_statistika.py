"""Z2371 (p13): норма запаса выдаваемых задач на 3 ч по статистике окон и активной длительности (tools/direktor/zapas_statistika.py + napolnit_ochered); ответ Астры T-20261231-zapas-zadach §1–§6.
Настоящая очередь (SQLite во временной папке): T без времени «жду», обрыв владения не считается, P10/P90, малая выборка → 7 суток → все направления → 30 мин «оценка», ноль окон,
R — общая функция s54 (17 пауз дают 0, адресные, приёмки), лестница 0/+5/+15/+30, директору — часовая сводка, перезапуск (состояние в файле), нет повторной отправки."""
import json
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import napolnit_ochered as N  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import zapas_statistika as ZS  # noqa: E402

H = 3600
M = 60
T = 2_000_000


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'o.sqlite'))
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setattr(N, 'STATE', str(tmp_path / 'sost' / 'napolnenie.json'))
    return tmp_path


@pytest.fixture
def c():
    return Q.otkryt()


def sdano(c, z, napr, vzyata_t, sdana_t, kto='a1'):
    Q.dobavit(c, z, napr, kto='c7', prioritet=5, tekst=f'{z} задача', teper=vzyata_t - 60)
    Q.vzyat_z(c, kto, z, teper=vzyata_t)
    Q.sdat(c, z, kto, 'готово', teper=sdana_t)


def snimok(c, napr, k, teper=T):
    Q.zapisat_snimki(c, [dict(mashina='router', okno=f'рабочие:a{n}', napravlenie=str(napr), vid='prostoj', minuty=7) for n in range(1, k + 1)], teper=teper)


_Z = [9000]


def vzyali(c, napr, ktos, teper):
    """Окна `ktos` брали задачи направления napr в момент teper (взяла и тут же сдала: короче отсечки, в T не попадает) — это и есть «окно, взявшее задачи направления»."""
    for k in ktos:
        _Z[0] += 1
        sdano(c, f'Z{_Z[0]}', napr, teper, teper + 30, kto=k)


def test_popytki_vzyata_sdana_za_24_ch_i_vne_okna(c):
    sdano(c, 'Z700', 3, T - 5 * H, T - 3 * H)                          # 120 мин
    sdano(c, 'Z701', 3, T - 9 * H, T - 8 * H, kto='a2')                # 60 мин
    sdano(c, 'Z702', 3, T - 30 * H, T - 29 * H, kto='a3')              # взята 30 ч назад — вне 24 ч
    sdano(c, 'Z703', 4, T - 5 * H, T - 1 * H)                          # другое направление
    assert sorted(round(x) for x in ZS.popytki(c, 3, T)) == [60, 120]
    assert sorted(round(x) for x in ZS.popytki(c, 3, T, 24 * 7)) == [60, 60, 120]
    assert len(ZS.popytki(c, None, T)) == 3                            # все направления


def test_ozhidanie_zhdet_vnutri_dlitelnosti_vychitaetsya(c):
    Q.dobavit(c, 'Z710', 3, kto='c7', prioritet=5, tekst='x', teper=T - 5 * H)
    Q.vzyat_z(c, 'a1', 'Z710', teper=T - 4 * H)
    Q.zhdet(c, 'Z710', 'a1', 'жду сборку', teper=T - 3 * H)            # ждала 2 ч: с T−3ч до T−1ч
    Q.zhdet(c, 'Z710', 'a1', '', teper=T - 1 * H)
    Q.sdat(c, 'Z710', 'a1', 'ok', teper=T - 30 * M)
    assert [round(x) for x in ZS.popytki(c, 3, T)] == [90]             # всего с T−4ч до T−30мин = 210 мин, минус ожидание 120 мин = 90 мин


def test_oborvannoe_vladenie_i_priemki_ne_schitayutsya(c):
    Q.dobavit(c, 'Z720', 3, kto='c7', prioritet=5, tekst='x', teper=T - 6 * H)
    Q.vzyat_z(c, 'a1', 'Z720', teper=T - 5 * H)
    Q.osvobodit(c, 'Z720', 'a1', 'не моё', teper=T - 4 * H)            # освободили без сдачи — обрыв
    Q.vzyat_z(c, 'a2', 'Z720', teper=T - 3 * H)
    Q.sdat(c, 'Z720', 'a2', 'ok', teper=T - 2 * H)                     # вторая попытка: 60 мин
    sdano(c, 'Z721-priemka', 3, T - 5 * H, T - 1 * H)
    assert [round(x) for x in ZS.popytki(c, 3, T)] == [60]


def test_chuzhaya_sdacha_obryvaet_popytku_M7(c):
    """Мутант M7 «чужая сдача заканчивает попытку»: a1 взяла, сдала ДРУГАЯ окно a2 (на живой базе таких 192 из 1408 за сутки) — попытка a1 не считается; её же собственная сдача — считается."""
    Q.dobavit(c, 'Z790', 3, kto='c7', prioritet=5, tekst='x', teper=T - 5 * H)
    Q.vzyat_z(c, 'a1', 'Z790', teper=T - 4 * H)
    c.execute("INSERT INTO sobytiya (t, z, napr, kto, dejstvie, tekst) VALUES (?,?,?,?,?,?)", (T - 3 * H, 'Z790', 3, 'a2', 'sdana', 'сдала не та'))      # чужая сдача без обрыва владения
    c.commit()
    assert ZS.popytki(c, 3, T) == []
    sdano(c, 'Z791', 3, T - 4 * H, T - 3 * H, kto='a3')            # своя сдача того же окна — попытка засчитана
    assert [round(x) for x in ZS.popytki(c, 3, T)] == [60]


def test_shag_i_razbudil_mezhdu_vzyata_i_sdana_ne_rvut_popytku(c):
    """Попытки, где пишут shag/razbudil (39 за сутки на живой базе), считаются: T не занижается."""
    Q.dobavit(c, 'Z792', 3, kto='c7', prioritet=5, tekst='x', teper=T - 5 * H)
    Q.vzyat_z(c, 'a1', 'Z792', teper=T - 4 * H)
    for dej, t in (('shag', T - 3 * H), ('razbudil', T - 2 * H), ('shag', T - H - 30 * M)):
        c.execute("INSERT INTO sobytiya (t, z, napr, kto, dejstvie, tekst) VALUES (?,?,?,?,?,?)", (t, 'Z792', 3, 'a1', dej, 'ход'))
    c.commit()
    Q.sdat(c, 'Z792', 'a1', 'ok', teper=T - H)
    assert [round(x) for x in ZS.popytki(c, 3, T)] == [180]            # 4 ч → 1 ч, шаги внутри попытку не оборвали


def test_otsechka_korotkih_popytok_N_2_min(c):
    sdano(c, 'Z793', 3, T - 5 * H, T - 5 * H + 119)                    # 1 мин 59 с — короче N
    sdano(c, 'Z794', 3, T - 4 * H, T - 4 * H + 120, kto='a2')          # ровно 2 мин — берётся
    sdano(c, 'Z795', 3, T - 3 * H, T - 3 * H + 40 * M, kto='a3')
    assert sorted(round(x) for x in ZS.popytki(c, 3, T)) == [2, 40]
    assert [round(x) for x in ZS.popytki(c, 3, T, otsechka=10)] == [40]      # N — параметр
    for i in range(30):                                                # короткие не раздувают число попыток и не тянут T к нулю
        sdano(c, f'Z79{6 + i}', 3, T - 10 * H + i * 10, T - 10 * H + i * 10 + 60, kto=f'b{i + 1}')
    t, k, ist = ZS.t_min(c, 3, T)
    assert (k, ist) == (2, 'vse7d') and 2 <= t <= 40                   # 30 минутных не засчитаны: выборка по-прежнему мала (2 попытки), T не тянется к нулю


def test_na_kopii_zhivoj_bazy_router_1231_rezhim_ro(mir):
    """Настоящая копия живой очереди router (31.12 15:32, sqlite backup; последние 26 ч событий, три последних снимка, тексты урезаны) — открывается только на чтение.
    До потолка формула давала №4 → 537 шагов (W=4, T=1,3 мин); теперь норма ≤ min(2×W, 12), T без попыток короче 2 мин, W — живые окна, взявшие задачи направления за 3 ч."""
    import gzip
    import shutil
    import sqlite3
    dst = mir / 'kopiya-zhivoj.sqlite'
    with gzip.open(os.path.join(os.path.dirname(__file__), 'fixtures', 'ochered-kopiya-1231.sqlite.gz')) as f, open(dst, 'wb') as o:
        shutil.copyfileobj(f, o)
    ro = sqlite3.connect(f'file:{dst}?mode=ro', uri=True)
    ro.row_factory = sqlite3.Row
    with pytest.raises(sqlite3.OperationalError):
        ro.execute("DELETE FROM sobytiya")                              # режим ro: записать нельзя
    teper = ro.execute('SELECT MAX(t) FROM sobytiya').fetchone()[0]
    st = ZS.po_napr(ro, teper)
    assert {n: (d['okna'], d['w']) for n, d in st.items()} == {1: (9, 12), 2: (6, 12), 3: (15, 12), 4: (5, 10), 5: (3, 6), 6: (5, 10), 7: (5, 10)}
    for n, d in st.items():
        assert d['w'] <= min(2 * d['okna'], ZS.POTOLOK_NORMY) and d['t_min'] >= ZS.OTSECHKA_MIN and d['popytok'] >= 20 and d['istochnik'] == 'napr24', (n, d)
    assert abs(st[4]['t_min'] - 4.1) < 0.1 and st[4]['popytok'] == 54      # №4: было T=1,3 мин / 334 попытки (в т. ч. 189 короче минуты) → W=537
    assert ZS.okna_mediana(ro, teper) == {n: d['okna'] for n, d in st.items()}


def test_srednee_obrezannoe_P10_P90():
    assert abs(ZS.srednee_obrezannoe([10] * 19 + [1000]) - 10) < 1e-9  # выброс подтянут к P90
    assert ZS.srednee_obrezannoe([]) is None and ZS.srednee_obrezannoe([7]) == 7


def test_malaya_vyborka_7_sutok_potom_vse_napravleniya_potom_30_min_ocenka(c):
    assert ZS.t_min(c, 3, T) == (30.0, 0, 'ocenka')                    # данных нет совсем
    sdano(c, 'Z730', 4, T - 3 * H, T - 2 * H)                          # 60 мин, но в другом направлении
    t, k, ist = ZS.t_min(c, 3, T)
    assert (round(t), k, ist) == (60, 1, 'vse7d')                      # у направления данных нет — общая статистика
    for i in range(20):
        sdano(c, f'Z74{i:02d}', 3, T - 100 * H + i * H, T - 100 * H + i * H + 30 * M, kto=f'a{i + 1}')      # 20 попыток, но 4 суток назад: сутки пусты, неделя полна
    t, k, ist = ZS.t_min(c, 3, T)
    assert (round(t), k, ist) == (30, 20, 'napr7d')
    for i in range(20):
        sdano(c, f'Z75{i:02d}', 3, T - 10 * H + i * 100, T - 10 * H + i * 100 + 90 * M, kto=f'b{i + 1}')   # 20 попыток за сутки — окно 24 ч
    t, k, ist = ZS.t_min(c, 3, T)
    assert (round(t), k, ist) == (90, 20, 'napr24')


def test_norma_formula_Astry_s_potolkom_2W_i_12():
    assert ZS.norma(4, 15) == 8 and ZS.norma(4, 30) == 8 and ZS.norma(4, 60) == 8 and ZS.norma(4, 90) == 8     # формула дала бы 48/24/12/8: потолок 2×W = 8
    assert ZS.norma(10, 15) == 12 and ZS.norma(10, 30) == 12 and ZS.norma(10, 90) == 12 and ZS.norma(10, 120) == 12       # общий потолок K=12 (формула 120/60/20/15; 2×W = 20)
    assert ZS.norma(4, 240) == 4 and ZS.norma(1, 1000) == 1            # не меньше числа окон, пока W ≤ 12
    assert ZS.norma(0, 30) == 0 and ZS.norma(None, 30) == 0            # ноль окон — нормы нет
    assert ZS.norma(2, 0) == 4 and ZS.norma(2, None) == 4              # T неизвестна — как 30 мин: формула 12, потолок 2×W = 4
    assert ZS.norma(1, 70) == 2                                        # 180/70 = 2,57 → 3, потолок 2×1
    assert ZS.norma(4, 60, potolok=6) == 6 and ZS.norma(4, 60, mnozh=1) == 4      # потолки — параметры
    assert ZS.norma(20, 30) == 12                                      # окон больше K: общий потолок режет и ниже W (слово директора: min(формула, 2×W, 12))


def test_okna_mediana_zhivye_okna_vzyavshie_zadachi_napravleniya_za_3_chasa(c):
    snimok(c, 3, 6)                                                    # в снимке живы a1…a6
    vzyali(c, 3, ['a1', 'a2'], T - 2 * H)                              # брали №3 за 3 ч — считаются
    vzyali(c, 3, ['a3'], T - 4 * H)                                    # давно (>3 ч) — нет
    vzyali(c, 4, ['a4', 'a5'], T - H)                                  # брали ДРУГОЕ направление — в №3 не считаются
    vzyali(c, 3, ['a9'], T - H)                                        # брала, но в снимке нет (окно закрыто/не живо) — нет
    sdano(c, 'Z8001-priemka', 3, T - H, T - H + 30, kto='a6')          # приёмка — нет
    vzyali(c, 3, ['a1'], T - 30 * M)                                   # то же окно ещё раз — не удваивается
    assert ZS.okna_mediana(c, T) == {3: 2, 4: 2}                       # не «окон всего» (6 в снимке) и не окна по okna.yaml


def test_okna_mediana_mediana_a_ne_maksimum_trehshnimkov_2_2_10(c):
    """Мутант «W = максимум снимков»: снимки 2, 2, 10 → W=2 (максимум 10, среднее 4,7)."""
    vzyali(c, 3, [f'a{i}' for i in range(1, 11)], T - 40 * M)          # все 10 брали №3 за последние 3 ч
    snimok(c, 3, 2, T - 20 * M)
    snimok(c, 3, 2, T - 10 * M)
    snimok(c, 3, 10, T)
    assert ZS.okna_mediana(c, T) == {3: 2}
    snimok(c, 3, 10, T + 10 * M)                                       # снимки 2, 10, 10 → 10
    assert ZS.okna_mediana(c, T + 10 * M) == {3: 10}


def test_okna_mediana_snimok_bez_vzyavshih_schitaetsya_nulem(c):
    vzyali(c, 3, ['a1', 'a2', 'a3'], T - 3 * H - 30 * M)               # брали давно: ни к одному из трёх снимков это уже не «за 3 ч»
    snimok(c, 3, 3, T - 20 * M)
    snimok(c, 3, 3, T - 10 * M)
    snimok(c, 3, 3, T)
    assert ZS.okna_mediana(c, T) == {}                                 # никто не брал — W нет
    vzyali(c, 3, ['a1', 'a2', 'a3'], T - 5 * M)                        # брали только перед последним снимком: в двух прежних их не было → 0, 0, 3
    assert ZS.okna_mediana(c, T) == {3: 0}
    vzyali(c, 3, ['a1', 'a2', 'a3'], T - 15 * M)                       # и перед средним: 0, 3, 3
    assert ZS.okna_mediana(c, T) == {3: 3}


def test_okna_mediana_zakrytoe_okno_ne_zhivoe(c):
    vzyali(c, 3, ['a1', 'a2'], T - H)
    Q.zapisat_snimki(c, [dict(mashina='router', okno='рабочие:a1', napravlenie='3', vid='prostoj', minuty=7), dict(mashina='router', okno='рабочие:a2', napravlenie='3', vid='zakryt', minuty=0)], teper=T)
    assert ZS.okna_mediana(c, T) == {3: 1}                             # a2 закрыта — не живая


def test_nol_okon_net_normy(c):
    assert ZS.po_napr(c, T) == {} and ZS.okna_mediana(c) == {}         # снимков нет — норма не считается, ведущего не тревожим


def test_po_napr_R_obshchaya_funkciya_17_pauz_dayut_0_adresnye_priemki(c):
    snimok(c, 3, 2)
    vzyali(c, 3, ['a1', 'a2'], T - 2 * H)                              # два живых окна брали №3 за 3 ч → W = 2
    sdano(c, 'Z760', 3, T - 4 * H, T - 3 * H)                          # данных мало → общая статистика: T = 60 мин → формула max(2, 6) = 6, потолок 2×W → норма 4
    for i in range(17):                                                # №3 сегодня: 17 остановленных задач
        z = f'Z77{i:02d}'
        Q.dobavit(c, z, 3, kto='c7', prioritet=5, tekst='x', teper=T - 3 * H)
        Q.vzyat_z(c, 'a1', z, teper=T - 3 * H + 60)
        Q.osvobodit(c, z, 'a1', 'жду: слово владельца', teper=T - 3 * H + 120)
    Q.dobavit(c, 'Z780-priemka', 3, kto='c7', prioritet=5, tekst='приёмка', teper=T - H)
    Q.dobavit(c, 'Z781', 3, kto='c7', prioritet=5, tekst='для a9: адресная', teper=T - H)
    st = ZS.po_napr(c, T, zhivye={'a1', 'a2'})
    assert st[3]['r'] == 0 and st[3]['w'] == 4 and st[3]['okna'] == 2 and st[3]['istochnik'] == 'vse7d'
    Q.dobavit(c, 'Z782', 3, kto='c7', prioritet=5, tekst='обычная', teper=T - H)
    st = ZS.po_napr(c, T, zhivye={'a1', 'a2'})
    assert st[3]['r'] == 1 == Q.dostupnye_po_napr(c, T, {'a1', 'a2'})[3]      # ТОТ ЖЕ счёт, что у пула и наполнителя (s54)
    assert ZS.po_napr(c, T, zhivye={'a1', 'a2', 'a9'})[3]['r'] == 2           # адресат жив — адресная считается
    assert ZS.stroka_svodki(st) == '№3: 1/4' and ZS.stroka_svodki({3: dict(r=6, w=6)}) == ''


def test_cli_zapas_stat_json(c, capsys):
    sejchas = int(time.time())
    snimok(c, 5, 1, sejchas - 300)
    vzyali(c, 5, ['a1'], sejchas - 600)
    assert Q.main(['zapas-stat', '--json']) == 0
    d = json.loads(capsys.readouterr().out)
    assert d['5']['okna'] == 1 and d['5']['w'] == 2 and d['5']['istochnik'] != 'napr24'      # 1 окно: формула 180/T ≥ 2, потолок 2×W = 2
    assert Q.main(['zapas-stat']) == 0
    assert 'напр 5: R=0 из норма=2' in capsys.readouterr().out


def test_defitsit_po_statistike_i_zapasnoj_put():
    gotovo = {3: 5}
    okna = {3: 4}
    assert N.defitsit(gotovo, okna) == {}                                                          # без статистики норма = окна (запасной путь s54): 5 ≥ 4
    assert N.defitsit(gotovo, okna, {3: 8}) == {3: dict(d=3, okna=4, gotovo=5, w=8)}              # по статистике норма 8 → дефицит 3
    assert N.limity_po_defitsitu(gotovo, okna, {3: 8}) == {3: 3}                                   # до нормы 8: 8 − 5
    assert N.limity_po_defitsitu(gotovo, okna) == {3: 0}
    assert N.norma_w(4, 3, {3: 0}) == 4 and N.norma_w(4, 3, {5: 9}) == 4


K0 = 1_000_000.0
DD = {3: dict(d=4, okna=4, gotovo=2, w=6)}
PR = {3: 'планы исчерпаны: все шаги уже в очереди или закрыты'}


def kont(s, dt_min, dd=None, prich=PR, ne_legli=None, svob=None):
    return N.kontrol(s, K0 + dt_min * 60, ne_legli or {}, {}, svob, defitsit_=DD if dd is None else dd, prichiny_=prich)


def dost(a):
    return [(d, 'доставлена (ввод принят окном) · router w' if d['kuda'] == 'vedushchij' else 'строка в ХОД') for d in a]


def ved(a):
    return [x for x in a if x['kuda'] == 'vedushchij']


def dire(a):
    return [x for x in a if x['kuda'] == 'direktor']


def test_lestnica_0_5_15_30_vedushchemu_potom_direktoru():
    s = {}
    a0 = kont(s, 0, ne_legli={3: ['Z901', 'Z902']})
    assert [x['kl'] for x in ved(a0)] == ['zs:3:0'] and 'R=2 из W=6' in ved(a0)[0]['tekst'] and 'Положи 4' in ved(a0)[0]['tekst']
    N.podtverdit(s, dost(a0), K0)
    assert kont(s, 4, ne_legli={3: ['Z901']}) == []
    a5 = kont(s, 5, ne_legli={3: ['Z901', 'Z902']})
    assert [x['kl'] for x in a5] == ['zs:3:5'] and 'Z901, Z902' in a5[0]['tekst']                       # повтор с конкретными Z
    N.podtverdit(s, dost(a5), K0 + 300)
    a15 = kont(s, 15)
    assert [x['kl'] for x in a15] == ['zs:3:15'] and 'napr-otvet 3' in a15[0]['tekst'] and 'Нужны задачи, план кончился' in a15[0]['tekst']      # план исчерпан → владельцу в тему
    N.podtverdit(s, dost(a15), K0 + 900)
    a30 = kont(s, 30)
    assert [(x['kuda'], x['kl']) for x in a30] == [('direktor', 'zs:3:30')] and 'замещающего' in a30[0]['tekst'] and 'причина: планы исчерпаны' in a30[0]['tekst']
    N.podtverdit(s, dost(a30), K0 + 1800)
    assert kont(s, 40) == [] and kont(s, 55) == []


def test_lestnica_plan_ne_ischerpan_eto_prosrochka_razmetki():
    s = {}
    p = {3: 'в плане нет пунктов с отметкой «готов»: Z152'}
    kont(s, 0, prich=p)
    a15 = ved(kont(s, 15, prich=p))
    assert len(a15) == 1 and 'просрочка разметки' in a15[0]['tekst'] and 'napr-otvet' not in a15[0]['tekst']      # «план исчерпан» ≠ бездействие ведущего


def test_nol_vydavaemyh_i_svobodnye_okna_direktoru_srazu_odin_raz():
    s = {}
    dd = {3: dict(d=6, okna=4, gotovo=0, w=6)}
    a = kont(s, 0, dd, svob={3: 2})
    nol = [x for x in dire(a) if x['kl'] == 'zs:3:nol']
    assert len(nol) == 1 and 'выдаваемых задач 0, свободных окон 2' in nol[0]['tekst']
    N.podtverdit(s, dost(a), K0)
    assert [x for x in dire(kont(s, 1, dd, svob={3: 2})) if x['kl'] == 'zs:3:nol'] == []
    assert [x for x in dire(kont({}, 0, dd, svob={3: 0})) if x['kl'] == 'zs:3:nol'] == []      # свободных окон нет — «сразу» не нужно


def test_M11_vydavaemye_est_svobodnye_okna_est_pryamogo_soobshcheniya_direktoru_net():
    """Мутант M11 «условие R=0 убрано»: R=2, свободные окна есть — отдельной тревоги «выдаваемых 0» нет (директору — только часовая сводка и +30)."""
    s = {}
    dd = {3: dict(d=4, okna=4, gotovo=2, w=6)}
    a = kont(s, 0, dd, svob={3: 2})
    assert [x for x in dire(a) if x['kl'] == 'zs:3:nol'] == [] and [x['kl'] for x in dire(a)] == ['zsvodka']
    assert [x for x in dire(kont(s, 10, dd, svob={3: 2})) if 'выдаваемых задач 0' in x['tekst']] == []
    dd0 = {3: dict(d=6, okna=4, gotovo=0, w=6)}
    assert len([x for x in dire(kont({}, 0, dd0, svob={3: 2})) if x['kl'] == 'zs:3:nol']) == 1      # а при R=0 — есть


def test_direktoru_tolko_chasovaya_svodka_a_ne_po_kazhdomu_napravleniyu():
    """Мутант «директору по каждому дефициту»: три направления с дефицитом → директору ОДНА строка с тремя «№N: R/W», раз в час; отдельных тревог нет до +30 мин."""
    s = {}
    dd = {3: dict(d=4, okna=4, gotovo=2, w=6), 5: dict(d=2, okna=2, gotovo=1, w=3), 6: dict(d=1, okna=1, gotovo=0, w=1)}
    a = kont(s, 0, dd)
    d = dire(a)
    assert len(d) == 1 and d[0]['napr'] == 0 and all(t in d[0]['tekst'] for t in ('№3: 2/6', '№5: 1/3', '№6: 0/1'))
    assert len(ved(a)) == 3                                                                          # ведущим — каждому своё
    N.podtverdit(s, dost(a), K0)
    for m in (1, 5, 10, 15, 29):
        assert dire(kont(s, m, dd)) == [], m
    h = dire(kont(s, 60, dd))
    assert [x['kl'] for x in h].count('zsvodka') == 1


def test_svodka_ne_zaschitana_bez_dostavki_i_sbrasyvaetsya():
    s = {}
    dd = {3: dict(d=2, okna=2, gotovo=1, w=3)}
    d0 = [x for x in dire(kont(s, 0, dd)) if x['kl'] == 'zsvodka']
    assert len(d0) == 1
    assert N.podtverdit(s, [(d0[0], 'НЕ доставлена: ХОД не записан')], K0) == [] and 'zsvodka' not in s
    assert len([x for x in dire(kont(s, 1, dd)) if x['kl'] == 'zsvodka']) == 1                       # не доставили — повторится
    N.podtverdit(s, [(d0[0], 'строка в ХОД')], K0 + 60)
    assert 'zsvodka' in s
    assert kont(s, 2, {}) == [] and 'zsvodka' not in s                                               # дефицита нет — сводки нет


def test_perezapusk_sostoyanie_v_fajle_net_povtora_ved_a_lestnica_idet_dalshe():
    """Состояние живёт в файле: после «перезапуска» доставленный уровень не уходит повторно, недоставленная сводка — уходит, время дефицита не потеряно."""
    s = N.chitat_sostoyanie()
    a = kont(s, 0)
    N.podtverdit(s, [(x, 'доставлена (ввод принят окном) · w' if x['kuda'] == 'vedushchij' else 'НЕ доставлена') for x in a], K0)
    N.pisat_sostoyanie(s)
    s2 = N.chitat_sostoyanie()                                                                      # перезапуск процесса
    b = kont(s2, 1)
    assert ved(b) == [] and [x['kl'] for x in dire(b)] == ['zsvodka']
    assert [x['kl'] for x in ved(kont(s2, 15))] == ['zs:3:15']                                      # лестница идёт с того же места
