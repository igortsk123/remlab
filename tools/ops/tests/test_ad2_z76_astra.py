"""Z76 · круг 1 Astra по AD2 (25.12): правки по одной — тест + мутант. Файл растёт по пунктам (п.1 zavisshie, п.2 окно, п.3 «в ходе», …)."""
import os
import sys
from datetime import datetime, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'direktor'))     # в конец: каталог direktor не должен затенять модули ad2 (store, resheniya…)
import zhurnal_zadach as ZZ  # noqa: E402
DT = 'KLYUCH-DIREKTORA'
T = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)
from test_ad2_zavisshie import mir, obhod, aktivnaya, zhurnal, SVOBODEN  # noqa: E402,F401
import resheniya as rs  # noqa: E402
import store as s  # noqa: E402
import zavisshie as zv  # noqa: E402
import rabochie as R  # noqa: E402
from test_zhurnal_zadach import d  # noqa: E402,F401  (фикстура журнала для п.8)
from test_zhurnal_epizody import h, m  # noqa: E402,F401  (фикстура и время для п.9)
import epizody as E  # noqa: E402
from test_ad2_z76_rabochie import aktivnaya as aktivnaya_r, at, ek, okno, otvet, rezh, zap  # noqa: E402,F401


def test_k1_p1_otkaz_ne_ukazanie_eskalacii_net(mir):
    """Круг 1, п.1: отказ комплекта («нет разрешения») ничего не отправил — не считается указанием; после трёх обходов нет «после N указаний»."""
    aktivnaya(mir)
    rs.vklyuchit(mir['db'], 'p2', 'vkl', 'проба', hod=None)
    r1 = obhod(mir)
    assert r1['resheniya'][0][2] == 'otkaz' and any('нет разрешения' in x for x in r1['stroki'])
    for mn in (5, 20, 40):
        r = obhod(mir, mn)
        assert not any('после' in x and 'указаний' in x for x in r['stroki'])      # раньше после двух отказов — «хода нет после 2 указаний — нужен директор»
        assert [x for x in r['resheniya'] if x[0] == 'p6'] == []                   # тот же отказ не плодит новых решений каждый обход
    with s.tx(mir['db'], read=True) as c:
        assert zv.chislo_ukazanij(c, next(iter(_poruchenija(c))), False) == 0
    assert mir['tm'].vyzovy == []


@pytest.mark.parametrize('kuda', ['naznacheno', 'perenos'])
@pytest.mark.parametrize('kak', ['zhdu', 'sdal'])
def test_k1_p2_zhdu_i_sdal_okno_ne_derzhat(tmp_path, kak, kuda):
    """Круг 1, п.2 (слово владельца «ожидание не блокирует рабочего»): окно с ЖДУ/СДАЛ принимает новую НАЗНАЧЕНА и ПЕРЕНОС; старая Z остаётся за рабочим."""
    d = str(tmp_path / 'zz')
    ZZ.vypolnit('nachat', dict(dt=DT, novyj=DT, id='nachalo'), d, T)
    br = tmp_path / 'b.md'
    br.write_text('[рабочий 1 common] бриф', encoding='utf-8')

    def D(cmd, z, id_, **kw):
        zs = ZZ.sostoyanie(d)[0]['z'].get(z)
        return ZZ.vypolnit(cmd, dict(Z=z, id=id_, dt=DT, ver=zs['ver'] if zs else 0, **kw), d, T)
    D('novaya', 'Z1', 'n1', tekst='первая')
    o = D('naznacheno', 'Z1', 'a1', okno='common/рабочий 1', brief=str(br))
    W = dict(Z='Z1', nz=o['nz'], poruchenie=o['poruchenie'], kto='р1')
    ZZ.vypolnit('prinyal', dict(W, id='p1', otpechatok=o['otpechatok'][:12]), d, T)
    if kak == 'zhdu':
        ZZ.vypolnit('zhdu', dict(W, id='z1', kogo='Salad', do='2026-12-25T13:30Z'), d, T)
    else:
        ZZ.vypolnit('sdal', dict(W, id='s1', sha='a' * 40), d, T)
    D('novaya', 'Z2', 'n2', tekst='вторая')
    if kuda == 'naznacheno':
        D('naznacheno', 'Z2', 'a2', okno='common/рабочий 1', brief=str(br))              # раньше: «окно занято Z1 (ЖДУ/СДАЛ)»
    else:
        D('naznacheno', 'Z2', 'a2', okno='common/рабочий 3', brief=str(br))
        D('perenos', 'Z2', 'pe2', okno='common/рабочий 1')
    st = ZZ.sostoyanie(d)[0]['z']
    assert st['Z2']['status'] == 'NAZNACHENA' and st['Z2']['okno'] == 'common/рабочий 1'
    assert st['Z1']['okno'] == 'common/рабочий 1' and st['Z1']['status'] == ('ZHDU' if kak == 'zhdu' else 'SDAL')   # старую Z рабочий не потерял
    if kak == 'zhdu':
        ZZ.vypolnit('hod', dict(W, id='h1', tekst='дождался, работаю'), d, T)              # ЖДУ → ХОД тем же окном
        assert ZZ.sostoyanie(d)[0]['z']['Z1']['status'] == 'HOD'


@pytest.mark.parametrize('kak', ['prinyal', 'hod', 'stop'])
def test_k1_p2_hod_i_stop_okno_po_prezhnemu_derzhat(tmp_path, kak):
    d = str(tmp_path / 'zz')
    ZZ.vypolnit('nachat', dict(dt=DT, novyj=DT, id='nachalo'), d, T)
    br = tmp_path / 'b.md'
    br.write_text('[рабочий 1 common] бриф', encoding='utf-8')

    def D(cmd, z, id_, **kw):
        zs = ZZ.sostoyanie(d)[0]['z'].get(z)
        return ZZ.vypolnit(cmd, dict(Z=z, id=id_, dt=DT, ver=zs['ver'] if zs else 0, **kw), d, T)
    D('novaya', 'Z1', 'n1', tekst='первая')
    o = D('naznacheno', 'Z1', 'a1', okno='common/рабочий 1', brief=str(br))
    W = dict(Z='Z1', nz=o['nz'], poruchenie=o['poruchenie'], kto='р1')
    ZZ.vypolnit('prinyal', dict(W, id='p1', otpechatok=o['otpechatok'][:12]), d, T)
    if kak == 'hod':
        ZZ.vypolnit('hod', dict(W, id='h1', tekst='шаг'), d, T)
    elif kak == 'stop':
        ZZ.vypolnit('stop', dict(W, id='st1', tekst='стоп по причине проба'), d, T)
    D('novaya', 'Z2', 'n2', tekst='вторая')
    with pytest.raises(ZZ.Otkaz, match='занято Z1'):
        D('naznacheno', 'Z2', 'a2', okno='common/рабочий 1', brief=str(br))


def test_k1_p3_v_hode_okna_a_ne_nomera_z(tmp_path, rezh):
    """Круг 1, п.3: пять окон на одной Z101 — «в ходе 5», а не 1; окно в ходе без распознанной Z тоже считается; свободное и чужое имя — нет."""
    akt, _ = aktivnaya_r(tmp_path, pokazano='')
    now = at('12:00')
    z101 = zap(poruch=[('t', 'brif', 'Z101', [])])
    okna = [okno(f'%{i}', f'рабочий {i}', sessiya=f's{i}', zapis=z101) for i in range(1, 6)]
    okna.append(okno('%6', 'c7', sessiya='s6', zapis=None))                                                         # в ходе, а Z не распознана
    okna.append(okno('%7', 'рабочий 8', status='idle', sessiya='s7', ekran=ek(pusto=True), zapis=z101))              # свободное — не в ходе
    okna.append(okno('%8', 'sovetnik-remlab', sessiya='s8', zapis=None))                                             # не рабочий — не считаем
    R.obhod(str(akt), now, otvety={'router': otvet(okna)})
    rezh('vkl')
    d = R.dlya_svodki(str(akt), now)
    assert d['zanyaty'] == {'Z101'} and d['okna_zanyato'] == 6


def test_k1_p3_svodka_pokazyvaet_okna_v_hode(tmp_path, monkeypatch):
    """Боевая проводка: kratkaya_iz_bazy берёт «в ходе» из okna_zanyato (окна), а не из числа номеров Z: одна Z101 в пяти окнах — «в ходе 5»."""
    import hod_zadachi as hz
    import nablyudeniya as nab
    import dostavka as dv
    import svodka_iz_bazy as sv
    from test_ad2_dostavka import OKNA, aktivnaya, at
    akt, dom = aktivnaya(tmp_path, pokazano='')
    with s.tx(akt, True) as c:
        tok = dv.token(c, 'dir-A')
    nab.sobrat(akt, at('09:02'), okna=OKNA, koren=dom, token=tok)
    monkeypatch.setenv('AD2_BEZ_SETI', '1')
    monkeypatch.setattr(hz, 'kommity', lambda now, **kw: {})
    monkeypatch.setattr(sv, 'stroka_vykladki', lambda now: None)
    monkeypatch.setattr(sv, 'shablon_okna', lambda c, now: dict(hod={}, zanyaty={'Z101'}, okna_zanyato=5))
    with s.tx(akt, True) as c:
        shab = [x.replace('\\', '') for x in sv.kratkaya_iz_bazy(c, at('09:02'), md=False, shablon=True)]
    assert any(x.startswith('Работников: ') and x.endswith('(в ходе 5)') for x in shab), shab


def test_k1_p4_zanyatoe_okno_drugoj_zadachej_ne_podtverzhdenie(mir, monkeypatch):
    """Круг 1, п.4: указание по Z1 не «подтверждено» тем, что окно занято ДРУГОЙ задачей (по поручению окна сейчас Z9); за K минут — «нет ответа»."""
    r = obhod(mir)
    assert [(x[0], x[2]) for x in r['resheniya']] == [('p6', 'ten')]
    mir['tm'].ekrany['рабочие:рабочий p6'] = '● Работаю (12s)\n  esc to interrupt\n❯ '                  # окно занято
    nast = zv.porucheniya

    def drugaya(rows, koren):
        out = nast(rows, koren)
        if 'p6' in out:
            out['p6'] = dict(out['p6'], z='Z9')
        return out
    monkeypatch.setattr(zv, 'porucheniya', drugaya)
    assert obhod(mir, 6)['kontrol'] == []                                                  # раньше: «подтверждено», хотя ответа на указание нет
    r = obhod(mir, 16)
    assert [(x[1], x[2]) for x in r['kontrol']] == [('p6', 'net_otveta')]


def test_k1_p4_zanyatoe_okno_toj_zhe_zadachi_podtverzhdaet(mir):
    """Контроль: окно занято той же Z1 — подтверждено, как раньше."""
    obhod(mir)
    mir['tm'].ekrany['рабочие:рабочий p6'] = '● Работаю (12s)\n  esc to interrupt\n❯ '
    assert [(x[1], x[2]) for x in obhod(mir, 6)['kontrol']] == [('p6', 'podtverzhdeno')]


def test_k1_p5_prinyato_tolko_po_priyomke_ili_zakryt_obshchij_procent_tot_zhe():
    """Круг 1, п.5 (решение советника, TG 5686): в режиме «по реестру» этап со 100 % без приёмки — «готово, ждёт приёмки»; «принято» — приёмка или ЗАКРЫТ в журнале;
    вес в общем % остаётся (общий % тот же)."""
    import json
    import sostav as sg
    from test_ad2_napravleniya import md_dlya, sostav_dict, stroki_md, zz as zz_n
    d = sostav_dict()
    d['prinyato_po'] = 'reestr'
    pri = {'Z1': {}, 'Z2': {'po': 'reestr'}}                                     # Z1 — настоящая приёмка; Z2 — 100 % только по реестру
    rows = zz_n(Z1=100, Z2=100)
    g0 = sg.gotovnost(d, pri, {'Z1', 'Z2', 'Z4', 'Z5'}, rows)
    a = g0['napravleniya'][0]
    assert (a['prinyato_n'], a['gotovo_n'], a['vsego_n']) == (1, 1, 2)
    assert g0['obshchaya'] == 50 and [e['prinyat'] for e in a['etapy']] == [True, True] and [e['tverdo'] for e in a['etapy']] == [True, False]   # вес Z2 в общем % остаётся: (30+20)/100
    rows_z = [dict(r, zakryta_zhurnal=r['id'] == 'Z2') for r in rows]               # Z2 закрыта в журнале — принята и по строгому счёту
    a = sg.gotovnost(d, pri, {'Z1', 'Z2', 'Z4', 'Z5'}, rows_z)['napravleniya'][0]
    assert (a['prinyato_n'], a['gotovo_n']) == (2, 0)
    st = stroki_md(md_dlya(d, pri, rows))[0]
    assert 'принято 1 из 2' in st and 'готово — ждёт приёмки 1' in st
    st = stroki_md(md_dlya(d, pri, rows_z))[0]
    assert 'принято 2 из 2' in st and 'ждёт приёмки' not in st
    json.dumps(g0)                                                                  # результат остаётся сериализуемым


def test_k1_p6_zadacha_vne_sostava_pokazyvaet_svoyu_stroku(tmp_path, monkeypatch):
    """Круг 1, п.6: «состав неполон: Z1, Z4» — и под направлением строки самих задач (что, %, ход/стоит), а не только номера. Общая готовность та же (99 %)."""
    import re
    from test_ad2_z110_svodka import UTV, aktivnaya as akt_s, polozhit, tekst, vyd
    d = dict(utverzhdeno=dict(UTV), prinyato_po='reestr',
             napravleniya=[dict(id='d1', nazvanie='Покраска', etapy=[dict(z='Z2', chto='вторая сотня', ves=100)], bez_vesa=['Z1'])])
    polozhit(tmp_path, monkeypatch, d)
    akt, dom = akt_s(tmp_path, pokazano='')
    r = vyd(akt, dom, tmp_path, '09:02')
    t = tekst(r)
    assert 'Готовность направлений: 99%' in t
    blok = t.split('1. Покраска | 99% · состав неполон: Z1, Z4', 1)[1]
    assert re.search(r'(?m)^.{0,3}Z1 · покрасить сотню · 5 % · стоит', blok), blok          # раньше под направлением этих строк не было вовсе
    assert re.search(r'(?m)^.{0,3}Z4 · диапазон без журнала · 0 %', blok), blok


def test_k1_p6_etapy_sostava_po_prezhnemu_bez_zakrytyh(tmp_path, monkeypatch):
    """Контроль к п.6: открытый этап состава — по-прежнему строкой под направлением; этап «✅ 100 % без проверки» — не дублируется под направлением."""
    from test_ad2_z110_svodka import UTV, aktivnaya as akt_s, polozhit, tekst, vyd
    d = dict(utverzhdeno=dict(UTV), prinyato_po='priyomka',
             napravleniya=[dict(id='d1', nazvanie='Покраска', etapy=[dict(z='Z1', chto='первая', ves=50), dict(z='Z2', chto='вторая сотня', ves=50)])])
    polozhit(tmp_path, monkeypatch, d)
    akt, dom = akt_s(tmp_path, pokazano='')
    t = tekst(vyd(akt, dom, tmp_path, '09:02'))
    blok = t.split('Детально:', 1)[1]
    assert 'Z1 · покрасить сотню' in blok and '1. Покраска' in blok
    assert '✅ Z2' not in blok.split('1. Покраска', 1)[1], blok


@pytest.mark.parametrize('rezh_, ten_stroka, nulevaya', [('off', False, False), ('ten', True, False), ('vkl', False, True)])
def test_k1_p7_off_ne_ten(tmp_path, monkeypatch, rezh_, ten_stroka, nulevaya):
    """Круг 1, п.7 (A23): режим пункта svodka_gotovoe — три значения: off — выпуск без тени (строка тени не пишется, директору «тень…» нет); ten — тень пишется;
    vkl — готовое показывается один раз (нулевая точка записана)."""
    from test_ad2_svodka_gotovoe import nachalo, nulevykh
    from test_ad2_z110_priemka import prinyat, tekst, vyd
    akt, dom = nachalo(tmp_path, monkeypatch, rezh_)
    prinyat(akt, 'Z4')
    r = vyd(akt, dom, tmp_path, '09:02')
    teni = tmp_path / 'teni.jsonl'
    assert (teni.exists() and bool(teni.read_text(encoding='utf-8').strip())) is ten_stroka
    assert any('тень «готовое один раз»' in x for x in r['direktoru']) is ten_stroka
    assert (nulevykh(akt) > 0) is nulevaya
    if rezh_ != 'vkl':
        assert 'Все этапы направления приняты' in tekst(r)                            # владельцу — прежний текст и в off, и в ten


def test_k1_p7_nepravilnoe_znachenie_kak_ten(tmp_path, monkeypatch):
    from test_ad2_svodka_gotovoe import nachalo
    from test_ad2_z110_priemka import prinyat, vyd
    akt, dom = nachalo(tmp_path, monkeypatch, 'predlozhenie')
    prinyat(akt, 'Z4')
    r = vyd(akt, dom, tmp_path, '09:02')
    assert any('тень «готовое один раз»' in x for x in r['direktoru'])


@pytest.mark.parametrize('pr, ok', [
    ('CI: зелёный на SHA · живое: открыл страницу, увидел кнопку', True),
    ('CI: N/A: служебный код директора · живое: N/A: страницы нет', True),
    ('ci: зелёный; Живое: проверил руками', True),
    ('1234567890 любые знаки', False),                                            # 10 произвольных знаков (раньше проходило)
    ('тесты зелёные, живое проверено', False),                                    # свободный текст без меток
    ('CI: зелёный · живое:', False),                                              # метка без содержания
    ('CI: зелёный · живое: N/A', False),                                          # N/A без причины
    ('CI: · живое: открыл страницу', False),
    ('только CI: зелёный на этом SHA', False),                                    # нет метки «живое:»
])
def test_k1_p8_zakryt_proverka_po_metkam(d, tmp_path, pr, ok):
    """Круг 1, п.8: --proverka обязана нести метки «CI:» и «живое:» (у каждой — содержание или «N/A: причина»); десять произвольных знаков — отказ."""
    from test_zhurnal_zadach import D, W_, put_v_hod, sostoyanie
    import zhurnal_zadach as ZZ
    o, W = put_v_hod(d, tmp_path)
    W_(d, 'sdal', W, 's1', sha='a' * 40)
    v = sostoyanie(d)['ver']
    if ok:
        assert D('zakryt', d, 'Z1', 'z1', v, sha='a' * 40, proverka=pr)['status'] == 'ZAKRYT'
    else:
        with pytest.raises(ZZ.Otkaz, match='CI:|не короче'):
            D('zakryt', d, 'Z1', 'z1', v, sha='a' * 40, proverka=pr)
        assert sostoyanie(d)['status'] == 'SDAL'


def _poruchenija(c):
    import json
    return {json.loads(d)['poruchenie'] for (d,) in c.execute("SELECT details FROM history WHERE kind='ukazanie.ad2'")}


def test_k1_p1_nastoyashchie_ukazaniya_schitayutsya_po_prezhnemu(mir):
    """Контроль: настоящее указание (ушло) по-прежнему считается — лимит и эскалация работают."""
    aktivnaya(mir)
    rs.vklyuchit(mir['db'], 'p2', 'vkl', 'проба', hod=None)
    zv.razreshit(mir['db'], 24, 10, 'TG 8045')
    r = obhod(mir)
    assert r['resheniya'][0][2] == 'ushlo'
    with s.tx(mir['db'], read=True) as c:
        assert zv.chislo_ukazanij(c, next(iter(_poruchenija(c))), False) == 1


# ── п.9: проверка пп. 10 и 13 (A13, A17) тестами — подтвердить или снять ────────────────────────────────────────────────────────────

def test_k1_p9_a13_posle_osvobodil_net_hoda_ne_povtoryaetsya(h):
    """A13: Z освобождена (osvobodil) — «нет хода N мин» по ней больше не идёт ни директору, ни в тень; эпизод закрыт."""
    W = h.v_hod()
    h.rab('hod', W, m(1), tekst='шаг')
    h.shag(m(40), v_teni=())
    assert len(h.sent) == 1 and 'нет хода' in h.sent[0]                                              # пока поручение живо — строка идёт
    h.D('osvobodil', 'Z1', m(45), prover_do='2026-12-24T05:00Z')
    n_do = len(h.sent)
    for mn in (60, 120, 200):
        h.shag(m(mn), v_teni=())
        h.shag(m(mn + 1), v_teni=('bez_hoda',))
    assert len(h.sent) == n_do                                                                         # после освобождения — тишина
    assert not [e for e in h.eps('bez_hoda') if e['sostoyanie'] == 'otkryt']


@pytest.mark.parametrize('soderzhimoe', ['{не json', '[]', '"vkl"', '{"svodka_gotovoe": 5}', '{"svodka_gotovoe": null}', ''])
def test_k1_p9_a17_povrezhdennye_rezhimy_kak_ten(tmp_path, monkeypatch, soderzhimoe):
    """A17: файл режимов повреждён (мусор, не словарь, чужие значения) — все пункты по умолчанию «ten» (тень), без падения; «off»/«vkl» — только явные."""
    f = tmp_path / 'rezhimy.json'
    f.write_text(soderzhimoe, encoding='utf-8')
    monkeypatch.setenv('AD2_REZHIMY', str(f))
    r = rs.rezhimy()
    assert set(r) == set(rs.PUNKTY)
    ozhid = {p: ('vkl' if p in rs.PO_UMOLCHANIYU and soderzhimoe.startswith('{"svodka') else 'ten') for p in rs.PUNKTY}      # битый файл — всё ten; словарь без этих ключей — умолчание (vkl, 26.12)
    assert r == ozhid


def test_k1_p9_a17_chistye_znacheniya_ostayutsya(tmp_path, monkeypatch):
    f = tmp_path / 'rezhimy.json'
    f.write_text('{"p1": "vkl", "p2": "off", "p3": "predlozhenie", "p4": "ten", "p5": "VKL"}', encoding='utf-8')
    monkeypatch.setenv('AD2_REZHIMY', str(f))
    r = rs.rezhimy()
    assert (r['p1'], r['p2'], r['p3'], r['p4'], r['p5']) == ('vkl', 'off', 'predlozhenie', 'ten', 'ten')       # верное — как записано; регистр не прощаем; незаписанные пункты — ten


def test_k1_p9_p10_ten_bez_hoda_obshchaya_a_ne_po_zadache(h):
    """п.10: «тень молчит по задачам, которые сами ведут журнал» — НЕ подтверждается: зрелость вида «нет хода» общая на весь журнал (самый ранний ХОД любой задачи + мост сутки подряд);
    когда она есть, свежая задача со своими ХОД-записями получает строку как все."""
    import most_hod as MH
    W1 = h.v_hod('Z1', m(0))
    h.rab('hod', W1, m(5), tekst='шаг 1')
    teper = m(5 + 60 * 25)
    for k in range(0, 25 * 60 + 1, 30):
        MH.progon_zapisat(h.d, m(5 + k))
    W2 = h.v_hod('Z2', m(5 + 60 * 24 + 30), okno='common/рабочий 2')                                                           # свежая задача (30 мин), сама пишет ХОД
    h.rab('hod', W2, m(5 + 60 * 24 + 31), tekst='мой ход')
    assert E.hod_zrelyj(ZZ.chitat(h.d)[0], teper, h.d)                                                 # вид созрел для всего журнала, а не только для старой Z1
