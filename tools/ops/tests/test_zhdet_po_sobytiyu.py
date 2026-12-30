"""Z180-ochered-s22 (c7): автоматический zhdet по подтверждённому событию, снятие по исходу, освобождение подтверждённых отказов, снятие дублей, отчёт «взято N».
Настоящая очередь (SQLite во временной папке), настоящий zhdet_po_sobytiyu; ХОД, файл c1, панели окон и отправка — подставные. Живая очередь не трогается."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import zhdet_po_sobytiyu as ZH  # noqa: E402


def _t(chas, minuta):
    import datetime as _dt
    from zoneinfo import ZoneInfo
    return int(_dt.datetime(2026, 12, 30, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp())


T0 = _t(10, 0)      # окно взяло задачу
SEJCHAS = _t(12, 0)
HOD = '[09:00] c2 → директору: готово\n'


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    return tmp_path


def okno_s(imya='a1', mashina='algor'):
    return dict(mashina=mashina, okno=f'work:remlab-{imya}', vid='prostoj', minuty=30, last='', z='Z177', napravlenie='1', vedN='1')


def vzyata(c, z='Z500', okno='a1', napr=1, t=T0, tekst=None):
    Q.dobavit(c, z, napr, kto='c2', prioritet=5, tekst=tekst or f'задача {z}')
    return Q.vzyat_z(c, okno, z, teper=t)


def c1(*stroki):
    return '@@@MTIME 1\n@@@PUT x\nsha\tkto\tzadacha\tprinyato_HHMM\tstatus\n' + ''.join('\t'.join(s) + '\n' for s in stroki)


class Otpravka:
    def __init__(self, rc=0):
        self.rc, self.vyzovy = rc, []

    def __call__(self, mashina, cmd, vhod):
        self.vyzovy.append((mashina, cmd))
        return self.rc


def sost(c):
    return {r['z']: (r['sost'], r['zhdet_prichina']) for r in c.execute('SELECT z, sost, zhdet_prichina FROM zadachi')}


def idi(c, hod=HOD, tsv='', teper=SEJCHAS, stroki=None, zapusk=None, pishem=True, vkl=False, v_main=None):
    return ZH.zhdet_po_sobytiyu(stroki if stroki is not None else [okno_s()], hod, tsv, teper, Q, c, zapusk=zapusk, pishem=pishem, vkl=vkl, v_main=v_main)


# ---------- ставит по файлу c1 ----------
@pytest.mark.parametrize('status', ['zhdet', 'zhdet-priemki', 'v-sborke 3'])
def test_c1_ozhidanie_stavit_zhdet_s_prichinoj(mir, status):
    c = Q.otkryt()
    vzyata(c)
    rows = idi(c, tsv=c1(('abc123456789', 'a1', 'Z500 пачка', '11:00', status)))
    assert [(r['deistvie'], r['okno'], r['z']) for r in rows] == [('zhdet', 'a1', 'Z500')]
    pr = sost(c)['Z500'][1]
    assert pr.startswith('авто: ждёт сборную c1 (') and 'abc123456' in pr


@pytest.mark.parametrize('status', ['v-main', 'zhdet-ispravleniya', 'konflikt', 'ci-krasnyj'])
def test_c1_ne_ozhidanie_ne_stavit(mir, status):
    c = Q.otkryt()
    vzyata(c)
    assert idi(c, tsv=c1(('abc123456', 'a1', 'Z500', '11:00', status))) == [] and sost(c)['Z500'][1] is None


def test_c1_chuzhoe_okno_ili_chuzhaya_z_ne_stavit(mir):
    c = Q.otkryt()
    vzyata(c)
    assert idi(c, tsv=c1(('a', 'a10', 'Z500', '11:00', 'zhdet'), ('b', 'a1', 'Z5000', '11:00', 'zhdet'), ('c', 'a1/a10', 'Z501', '11:00', 'zhdet'))) == []
    assert sost(c)['Z500'][1] is None


def test_c1_avtor_i_vedushchij_cherez_kosuyu_i_v_main_pobezhdaet(mir):
    c = Q.otkryt()
    vzyata(c)
    assert [r['deistvie'] for r in idi(c, tsv=c1(('a', 'a1/r13', 'Z500', '11:00', 'zhdet')))] == ['zhdet']
    # v-main по той же паре отменяет ожидание, даже если есть и ждущая строка
    c = Q.otkryt(os.path.join(os.path.dirname(os.environ['OCHERED_DB']), 'q2.sqlite'))
    vzyata(c)
    assert idi(c, tsv=c1(('a', 'a1', 'Z500', '11:00', 'zhdet'), ('b', 'a1', 'Z500', '11:30', 'v-main'))) == []


def test_c1_sha_uzhe_v_main_po_proverke_ne_stavit(mir):
    c = Q.otkryt()
    vzyata(c)
    assert idi(c, tsv=c1(('abc123456', 'a1', 'Z500', '11:00', 'zhdet')), v_main=lambda sha: sha.startswith('abc')) == []


# ---------- ставит по ХОД ----------
def test_hod_zhdu_so_srokom_stavit(mir):
    c = Q.otkryt()
    vzyata(c)
    rows = idi(c, hod='[11:30] a1 → c2 · Z500: ЖДУ до 13:30 — сборка c1\n')
    assert [r['deistvie'] for r in rows] == ['zhdet']
    assert sost(c)['Z500'][1] == 'авто: ЖДУ до 13:30 — сборка c1'


@pytest.mark.parametrize('stroka', [
    '[11:30] a1 → c2 · Z500: ЖДУ сборку c1\n',      # нет срока
    '[11:30] a1 → c2 · Z500: ЖДУ до 11:45\n',      # срок прошёл
    '[11:30] a2 → c2 · Z500: ЖДУ до 13:30\n',      # чужая строка
    '[11:30] c2 → a1 · Z500: ЖДУ до 13:30\n',      # автор другой
    '[11:30] a1 → c2 · Z501: ЖДУ до 13:30\n',      # другая Z, у окна две
    '[08:30] a1 → c2 · Z500: ЖДУ до 13:30\n',      # старше 3 часов
    '[11:30] a1 → c2 · Z500: ждали до 13:30\n',      # не ЖДУ
])
def test_hod_ne_podtverzhdaet(mir, stroka):
    c = Q.otkryt()
    vzyata(c)
    assert idi(c, hod=stroka) == [] and sost(c)['Z500'][1] is None


def test_hod_bez_z_stavit_tolko_esli_zadacha_odna(mir):
    c = Q.otkryt()
    vzyata(c)
    assert [r['z'] for r in idi(c, hod='[11:30] a1 → ЖДУ до 13:30 — слово директора\n')] == ['Z500']


def test_hod_bez_z_trogaet_tolko_zadachu_bez_pometki(mir):
    c = Q.otkryt()
    vzyata(c, 'Z500', okno='a1')
    Q.zhdet(c, 'Z500', 'a1', 'жду фон', teper=T0 + 60)      # слот освободили своей пометкой
    vzyata(c, 'Z501', okno='a1', t=T0 + 120)
    rows = idi(c, hod='[11:30] a1 → ЖДУ до 13:30 — слово директора\n')
    assert [r['z'] for r in rows] == ['Z501'] and sost(c)['Z500'][1] == 'жду фон'


def test_hod_srok_nastupil_rovno_sejchas_ne_stavit(mir):
    c = Q.otkryt()
    vzyata(c)
    assert idi(c, hod='[11:30] a1 → Z500: ЖДУ до 12:00\n', teper=_t(12, 0)) == []
    assert [r['deistvie'] for r in idi(c, hod='[11:30] a1 → Z500: ЖДУ до 12:01\n', teper=_t(12, 0))] == ['zhdet']


def test_c1_v_main_otmenyaet_i_zhdu_iz_hod(mir):
    c = Q.otkryt()
    vzyata(c)
    assert idi(c, hod='[11:30] a1 → Z500: ЖДУ до 13:30\n', tsv=c1(('abc', 'a1', 'Z500', '11:00', 'v-main'))) == [] and sost(c)['Z500'][1] is None


def test_hod_srok_ne_dalshe_12_chasov(mir):
    c = Q.otkryt()
    vzyata(c)
    assert idi(c, hod='[11:30] a1 → Z500: ЖДУ до 00:10\n', teper=_t(12, 0)) == []      # 12 ч 10 мин вперёд — за границей
    assert [r['deistvie'] for r in idi(c, hod='[11:30] a1 → Z500: ЖДУ до 23:59\n', teper=_t(12, 0))] == ['zhdet']      # 11 ч 59 мин — в границе


# ---------- снимает свою пометку ----------
def test_snyat_svoyu_posle_v_main_i_napisat_oknu(mir):
    c = Q.otkryt()
    vzyata(c)
    idi(c, tsv=c1(('abc123456', 'a1', 'Z500', '11:00', 'zhdet')))
    assert sost(c)['Z500'][1].startswith('авто:')
    zap = Otpravka()
    rows = idi(c, tsv=c1(('abc123456', 'a1', 'Z500', '11:00', 'v-main')), zapusk=zap)
    assert [(r['deistvie'], r['itog']) for r in rows] == [('snyat_zhdet', 'zhdet снят, окну написано')]
    assert sost(c)['Z500'][1] is None and len(zap.vyzovy) == 1 and 'ждёте больше нечего'.lower() in zap.vyzovy[0][1].lower() and zap.vyzovy[0][0] == 'algor'


def test_ne_snimaet_poka_v_main_net(mir):
    c = Q.otkryt()
    vzyata(c)
    idi(c, tsv=c1(('abc123456', 'a1', 'Z500', '11:00', 'zhdet')))
    assert idi(c, tsv=c1(('abc123456', 'a1', 'Z500', '11:00', 'v-sborke'))) == [] and sost(c)['Z500'][1].startswith('авто:')
    assert idi(c, tsv='') == [] and sost(c)['Z500'][1].startswith('авто:')      # файл недоступен — не снимаем


def test_srok_proshel_snimaem_a_do_sroka_derzhim(mir):
    c = Q.otkryt()
    vzyata(c)
    Q.zhdet(c, 'Z500', 'a1', 'авто: ЖДУ до 12:10 — сборка', teper=SEJCHAS - 600)
    assert idi(c, teper=_t(12, 9)) == [] and sost(c)['Z500'][1].startswith('авто:')
    rows = idi(c, teper=_t(12, 10), zapusk=Otpravka())
    assert [r['deistvie'] for r in rows] == ['snyat_zhdet'] and sost(c)['Z500'][1] is None


def test_chuzhuyu_pometku_okna_ne_trogaem(mir):
    c = Q.otkryt()
    vzyata(c)
    Q.zhdet(c, 'Z500', 'a1', 'жду фон-прогон', teper=T0 + 60)
    assert idi(c, tsv=c1(('a', 'a1', 'Z500', '11:00', 'v-main'))) == [] and sost(c)['Z500'][1] == 'жду фон-прогон'


def test_snyatie_ne_proshlo_esli_u_okna_drugaya_aktivnaya(mir):
    c = Q.otkryt()
    vzyata(c)
    Q.zhdet(c, 'Z500', 'a1', 'авто: ждёт сборную c1 (zhdet, abc)', teper=T0 + 60)
    vzyata(c, 'Z501', okno='a1', t=T0 + 120)
    rows = idi(c, tsv=c1(('abc', 'a1', 'Z500', '11:00', 'v-main')))
    assert [r['deistvie'] for r in rows] == ['snyat_zhdet'] and rows[0]['itog'].startswith('не снято:') and sost(c)['Z500'][1].startswith('авто:')


# ---------- отказы ----------
OSVOBODIT_PRICHINY = ['не моя — для a14', 'не моё: это приёмка', 'не беру: чужое', 'не делать: уже делает c7', 'не делаю: чужая задача', 'не c7: это a7',
                      'автор плана — я (a3): приёмку своего плана не веду', 'автор кода — c4; приёмку ведёт c6', 'ошибка очереди: приёмка своего же этапа 7 нельзя']
SNYAT_PRICHINY = ['снята решением владельца', 'остановлена директором', 'отпала', 'разделена: Z163-fix-zerno-a13',
                  'передана c7', 'передана a3', 'выдала автору Z1649', 'выдала автору этапа 4; передано c7', 'очередь выдала автору этапа 4; передано c7']


@pytest.mark.parametrize('prichina', OSVOBODIT_PRICHINY)
def test_otkaz_kogda_delaet_drugoj_osvobozhdaetsya_kogda_vklyucheno(mir, prichina):
    c = Q.otkryt()
    vzyata(c)
    Q.zhdet(c, 'Z500', 'a1', prichina, teper=SEJCHAS - 11 * 60)
    rows = idi(c, vkl=True)
    assert [(r['deistvie'], r['itog']) for r in rows] == [('osvobodit', 'освобождена')] and sost(c)['Z500'] == ('gotova', None)
    assert rows[0]['hod'].startswith('АВТО-ОСВОБОЖДЕНА Z500') and prichina[:10] in rows[0]['hod']
    ev = c.execute("SELECT kto, dejstvie FROM sobytiya WHERE z='Z500' ORDER BY id DESC LIMIT 1").fetchone()
    assert (ev['kto'], ev['dejstvie']) == ('obhod', 'osvobozhdena')


@pytest.mark.parametrize('prichina', SNYAT_PRICHINY)
def test_zadacha_bolshe_ne_nuzhna_snimaetsya_a_ne_vozvrashchaetsya_v_vydachu(mir, prichina):
    c = Q.otkryt()
    vzyata(c)
    Q.zhdet(c, 'Z500', 'a1', prichina, teper=SEJCHAS - 11 * 60)
    rows = idi(c, vkl=True)
    assert [(r['deistvie'], r['itog']) for r in rows] == [('snyat_otkaz', 'снята')] and sost(c)['Z500'][0] == 'snyata'
    assert rows[0]['hod'].startswith('АВТО-СНЯТА Z500') and prichina[:10] in rows[0]['hod'] and 'в выдачу не вернулась' in rows[0]['hod']
    assert Q.vzyat(c, 'a9', napr=1) is None      # выдача её не видит
    ev = [(e['kto'], e['dejstvie']) for e in c.execute("SELECT kto, dejstvie FROM sobytiya WHERE z='Z500' ORDER BY id DESC LIMIT 2")]
    assert ev == [('obhod', 'snyata'), ('obhod', 'osvobozhdena')]


@pytest.mark.parametrize('prichina', SNYAT_PRICHINY)
def test_snyatie_otkaza_bez_vklyucheniya_tolko_suho(mir, prichina):
    c = Q.otkryt()
    vzyata(c)
    Q.zhdet(c, 'Z500', 'a1', prichina, teper=SEJCHAS - 11 * 60)
    rows = idi(c, vkl=False)
    assert [r['deistvie'] for r in rows] == ['snyat_otkaz'] and rows[0]['itog'].startswith('сухо: снял бы') and rows[0]['hod'] is None and sost(c)['Z500'][0] == 'vzyata'


def test_snyatie_otkaza_ne_vyshlo_ostayotsya_gotovoj_i_zhyolto_pishetsya_v_hod(mir, monkeypatch):
    c = Q.otkryt()
    vzyata(c)
    Q.zhdet(c, 'Z500', 'a1', 'остановлена директором', teper=SEJCHAS - 11 * 60)

    def plokho(*a, **k):
        raise Q.OcheredError('нельзя снять')
    monkeypatch.setattr(Q, 'snyat', plokho)
    rows = idi(c, vkl=True)
    assert [r['deistvie'] for r in rows] == ['snyat_otkaz'] and rows[0]['itog'].startswith('❗ освобождена, но не снята') and rows[0]['hod'].startswith('❗ АВТО-СНЯТИЕ Z500 НЕ ДОВЕДЕНО')
    assert sost(c)['Z500'][0] == 'gotova' and 'ochered-rabochih snyat Z500' in rows[0]['hod']


def test_snyatie_otkaza_svezhee_menshe_10_minut_i_chislo_za_obhod_obshchee_s_osvobozhdeniem(mir):
    c = Q.otkryt()
    vzyata(c, 'Z500')
    Q.zhdet(c, 'Z500', 'a1', 'остановлена директором', teper=SEJCHAS - 9 * 60)
    assert idi(c, vkl=True) == [] and sost(c)['Z500'][0] == 'vzyata'
    c2 = Q.otkryt(os.path.join(os.path.dirname(os.environ['OCHERED_DB']), 'q2.sqlite'))
    for i in range(7):
        vzyata(c2, f'Z60{i}', okno=f'a{i + 1}')
        Q.zhdet(c2, f'Z60{i}', f'a{i + 1}', 'не моя' if i % 2 else 'остановлена', teper=SEJCHAS - 20 * 60)
    rows = idi(c2, vkl=True)
    assert len(rows) == 5 and sorted({r['deistvie'] for r in rows}) == ['osvobodit', 'snyat_otkaz']


def test_otkaz_vtoroe_slovo_ne_v_nachale_ne_snimaet(mir):
    c = Q.otkryt()
    vzyata(c)
    Q.zhdet(c, 'Z500', 'a1', 'ждёт: пачка остановлена c1 до ночи, потом отпала бы', teper=SEJCHAS - 60 * 60)
    assert idi(c, vkl=True) == [] and sost(c)['Z500'][0] == 'vzyata'


def test_otkaz_bez_vklyucheniya_tolko_suho(mir):
    c = Q.otkryt()
    vzyata(c)
    Q.zhdet(c, 'Z500', 'a1', 'не моя', teper=SEJCHAS - 11 * 60)
    rows = idi(c, vkl=False)
    assert rows[0]['itog'].startswith('сухо: освободил бы') and sost(c)['Z500'][0] == 'vzyata'


def test_otkaz_svezhij_menshe_10_minut_ne_trogaem_a_obychnoe_zhdu_ne_otkaz(mir):
    c = Q.otkryt()
    vzyata(c, 'Z500')
    vzyata(c, 'Z501', okno='a2')
    Q.zhdet(c, 'Z500', 'a1', 'не моя', teper=SEJCHAS - 9 * 60)
    Q.zhdet(c, 'Z501', 'a2', 'жду, не моя вина — фон идёт', teper=SEJCHAS - 60 * 60)
    vzyata(c, 'Z502', okno='a3')
    Q.zhdet(c, 'Z502', 'a3', 'ждёт автора кода: автор — c4 пока в отпуске, не c7 решать', teper=SEJCHAS - 60 * 60)      # «автор» и «не c7» не в начале причины — это не отказ
    assert idi(c, vkl=True) == [] and sost(c)['Z500'][0] == 'vzyata' and sost(c)['Z501'][0] == 'vzyata'


def test_otkazov_ne_bolshe_pyati_za_obhod(mir):
    c = Q.otkryt()
    for i in range(7):
        vzyata(c, f'Z60{i}', okno=f'a{i + 1}')
        Q.zhdet(c, f'Z60{i}', f'a{i + 1}', 'не моя', teper=SEJCHAS - 20 * 60)
    rows = idi(c, vkl=True)
    assert len([r for r in rows if r['deistvie'] == 'osvobodit']) == 5


# ---------- дубли ----------
TX = 'Одинаковый длинный текст задачи для проверки снятия дублей по тексту'


def test_dubl_gotovoj_snimaetsya_ostayotsya_mladshaya(mir):
    c = Q.otkryt()
    Q.dobavit(c, 'Z700', 1, tekst=TX)
    Q.dobavit(c, 'Z701', 1, tekst=TX)
    Q.dobavit(c, 'Z702', 2, tekst=TX)      # другое направление — не дубль
    Q.dobavit(c, 'Z703', 1, tekst='коротко')
    Q.dobavit(c, 'Z704', 1, tekst='коротко')
    rows = idi(c, vkl=True)
    assert [(r['deistvie'], r['z']) for r in rows] == [('snyat_dubl', 'Z701')] and rows[0]['hod'].startswith('АВТО-СНЯТА Z701')
    assert {z: v[0] for z, v in sost(c).items()} == {'Z700': 'gotova', 'Z701': 'snyata', 'Z702': 'gotova', 'Z703': 'gotova', 'Z704': 'gotova'}


def test_dubl_bez_vklyucheniya_i_v_suho_nichego_ne_menyaet(mir):
    c = Q.otkryt()
    Q.dobavit(c, 'Z700', 1, tekst=TX)
    Q.dobavit(c, 'Z701', 1, tekst=TX)
    for kw in (dict(vkl=False), dict(vkl=True, pishem=False)):
        rows = idi(c, **kw)
        assert rows[0]['itog'].startswith('сухо: снял бы дубль') and sost(c)['Z701'][0] == 'gotova'


def test_zadachi_priemki_s_odinakovym_tekstom_ne_dubli(mir):
    c = Q.otkryt()
    for i in (1, 2):
        Q.dobavit(c, f'Z90{i}-priemka', 1, kto='obhod', tekst=TX)      # приёмки создаёт обход (событие dobavlena от obhod)
    assert idi(c, vkl=True) == [] and {v[0] for v in sost(c).values()} == {'gotova'}


def test_dublej_ne_bolshe_treh(mir):
    c = Q.otkryt()
    for i in range(6):
        Q.dobavit(c, f'Z80{i}', 1, tekst=TX)
    assert len([r for r in idi(c, vkl=True) if r['deistvie'] == 'snyat_dubl']) == 3


# ---------- общие запреты ----------
def test_prostoj_sam_nichego_ne_osvobozhdaet_i_zhdet_ne_stavit(mir):
    c = Q.otkryt()
    vzyata(c)
    assert idi(c, teper=T0 + 600 * 60, vkl=True) == [] and sost(c)['Z500'] == ('vzyata', None)


def test_suho_nichego_ne_pishet(mir):
    c = Q.otkryt()
    vzyata(c, 'Z500', okno='a1')
    vzyata(c, 'Z501', okno='a2')
    Q.zhdet(c, 'Z501', 'a2', 'не моя', teper=SEJCHAS - 20 * 60)
    zap = Otpravka()
    rows = idi(c, tsv=c1(('abc', 'a1', 'Z500', '11:00', 'zhdet')), pishem=False, vkl=True, zapusk=zap)
    assert sorted(r['deistvie'] for r in rows) == ['osvobodit', 'zhdet'] and all(r['itog'].startswith('сухо:') for r in rows)
    assert sost(c) == {'Z500': ('vzyata', None), 'Z501': ('vzyata', 'не моя')} and zap.vyzovy == [] and all(r['hod'] is None for r in rows)


def test_pustoj_hod_tishina(mir):
    c = Q.otkryt()
    vzyata(c)
    assert idi(c, hod='', tsv=c1(('a', 'a1', 'Z500', '11:00', 'zhdet'))) == []


# ---------- отчёт ----------
def test_otchet_vzyato_n_v_rabote_zhdet_bez_prichiny(mir):
    c = Q.otkryt()
    vzyata(c, 'Z500', okno='a1', t=SEJCHAS - 10 * 60)      # свежее событие → в работе
    vzyata(c, 'Z501', okno='a2', t=T0)      # 2 часа тишины → без причины
    vzyata(c, 'Z502', okno='a3', t=T0)
    Q.zhdet(c, 'Z502', 'a3', 'жду фон', teper=T0 + 60)
    vzyata(c, 'Z503', okno='a4', t=T0)      # своя строка с Z в ХОД за час → в работе
    res = ZH.otchet_vzyatyh(c, Q, '[11:40] a4 → c2 · шаг Z503: делаю\n', SEJCHAS)
    assert res['stroka'] == 'взято 4: в работе 2, ждёт 1 с причиной, без причины 1'
    assert {(o, z): k for o, z, k, _ in res['spisok']} == {('a1', 'Z500'): 'rabota', ('a2', 'Z501'): 'bez', ('a3', 'Z502'): 'zhdet', ('a4', 'Z503'): 'rabota'}


# ---------- разбор и оболочка ----------
def test_razbor_c1_vse_statusy_i_kosaya_cherta():
    rows = ZH.razbor_c1(c1(('abc123456789', 'a16/r13', 'Z500 и Z501 пачка', '11:00', 'v-sborke 4'), ('d', 'a1', 'Z9', '11:00', 'zhdet-priemki')) + 'мусор\n')
    assert [(r['sha'], r['status'], sorted(r['zs'])) for r in rows] == [('abc123456', 'v_sborke', ['Z500', 'Z501']), ('d', 'zhdet_priemki', ['Z9'])]


def test_obertka_ochered_nedostupna_i_sboj(mir, monkeypatch):
    monkeypatch.setattr(Q, 'dostupna', lambda: False)
    assert ZH.zhdet_obhoda([okno_s()], HOD, None, None, SEJCHAS) == ([], None, None)
    monkeypatch.setattr(Q, 'dostupna', lambda: True)
    monkeypatch.setattr(Q, 'otkryt', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('база сломана')))
    rows, stroka, osh = ZH.zhdet_obhoda([okno_s()], HOD, None, lambda *a: (0, ''), SEJCHAS)
    assert rows == [] and stroka is None and osh.startswith('RuntimeError: база сломана')


def test_obertka_suho_chitaet_bez_zapisi_i_pishet_stroku_otcheta(mir, monkeypatch):
    c = Q.otkryt()
    vzyata(c)
    c.close()
    monkeypatch.setattr(Q, 'dostupna', lambda: True)
    monkeypatch.setattr(Q, 'otkryt', lambda *a, **k: (_ for _ in ()).throw(AssertionError('запись')))
    rows, stroka, osh = ZH.zhdet_obhoda([okno_s()], HOD, None, lambda m, k, v: (0, c1(('abc', 'a1', 'Z500', '11:00', 'zhdet'))), SEJCHAS, suho=True)
    assert osh is None and [r['itog'].startswith('сухо: поставил бы zhdet') for r in rows] == [True] and stroka.startswith('взято 1:')


def test_snyat_kogda_c1_perevela_v_ispravleniya_ili_ubrala_stroku(mir):
    c = Q.otkryt()
    vzyata(c)
    idi(c, tsv=c1(('abc123456', 'a1', 'Z500', '11:00', 'zhdet')))
    rows = idi(c, tsv=c1(('abc123456', 'a1', 'Z500', '11:00', 'zhdet-ispravleniya')), zapusk=Otpravka())      # c1 теперь ждёт исправлений окна
    assert [r['deistvie'] for r in rows] == ['snyat_zhdet'] and sost(c)['Z500'][1] is None
    c = Q.otkryt(os.path.join(os.path.dirname(os.environ['OCHERED_DB']), 'q3.sqlite'))
    vzyata(c)
    idi(c, tsv=c1(('abc123456', 'a1', 'Z500', '11:00', 'zhdet')))
    rows = idi(c, tsv=c1(('fff', 'a9', 'Z9', '11:00', 'zhdet')), zapusk=Otpravka())      # строки пары в файле больше нет, файл есть
    assert [r['deistvie'] for r in rows] == ['snyat_zhdet']


# ---------- возврат на правку: строка c1 про прежнюю сдачу не событие окна (замечание r13 21:5x) ----------
SHA1 = 'abc1234567890'
SHA2 = 'def4567890123'


def sdat_i_vernut(c, tekst_sdachi=f'SHA {SHA1} ветка x, тесты зелёные', vernut_t=None, vzyat_t=None):
    """Окно a1 взяло Z500 (10:00), сдало (10:30), её вернули (11:30 по умолчанию) и окно взяло снова (11:40)."""
    vzyata(c)
    Q.sdat(c, 'Z500', 'a1', tekst_sdachi, teper=_t(10, 30))
    Q.vernut(c, 'Z500', 'r13', 'CHANGES: правка', teper=vernut_t or _t(11, 30))
    Q.vzyat_z(c, 'a1', 'Z500', teper=vzyat_t or _t(11, 40))


def test_posle_vozvrata_stroka_c1_pro_staruyu_sdachu_zhdet_ne_stavit(mir):
    c = Q.otkryt()
    sdat_i_vernut(c)
    assert idi(c, tsv=c1((SHA1, 'a1', 'Z500', '10:45', 'zhdet-priemki'))) == [] and sost(c)['Z500'][1] is None


def test_stroka_c1_novee_vozvrata_i_s_tem_zhe_sha_schitaetsya(mir):
    c = Q.otkryt()
    sdat_i_vernut(c)
    rows = idi(c, tsv=c1((SHA1, 'a1', 'Z500', '11:45', 'zhdet')))
    assert [r['deistvie'] for r in rows] == ['zhdet'] and 'авто: ждёт сборную c1' in sost(c)['Z500'][1]


def test_stroka_c1_rovno_v_minutu_vozvrata_schitaetsya_a_minutoj_ranshe_net(mir):
    c = Q.otkryt()
    sdat_i_vernut(c)
    assert [r['deistvie'] for r in idi(c, tsv=c1((SHA1, 'a1', 'Z500', '11:30', 'zhdet')))] == ['zhdet']
    c2 = Q.otkryt(os.path.join(os.path.dirname(os.environ['OCHERED_DB']), 'q2.sqlite'))
    sdat_i_vernut(c2)
    assert idi(c2, tsv=c1((SHA1, 'a1', 'Z500', '11:29', 'zhdet'))) == []


def test_sha_ne_iz_poslednej_sdachi_ne_stavit_hot_vozvrata_net(mir):
    c = Q.otkryt()
    vzyata(c)      # сдачи и возвратов нет — строка работает как раньше (SHA не сверяется)
    assert [r['deistvie'] for r in idi(c, tsv=c1(('fff9999999', 'a1', 'Z500', '11:00', 'zhdet')))] == ['zhdet']
    c2 = Q.otkryt(os.path.join(os.path.dirname(os.environ['OCHERED_DB']), 'q2.sqlite'))
    vzyata(c2)
    Q.sdat(c2, 'Z500', 'a1', f'SHA {SHA1}', teper=_t(10, 30))      # сдача есть, возврата нет, SHA строки другой; снова «взята» — как делает правка вручную
    c2.execute("UPDATE zadachi SET sost='vzyata', ispolnitel='a1', zhdet_prichina=NULL WHERE z='Z500'")
    assert idi(c2, tsv=c1(('fff9999999', 'a1', 'Z500', '11:00', 'zhdet'))) == []
    assert [r['deistvie'] for r in idi(c2, tsv=c1((SHA1[:9], 'a1', 'Z500', '11:00', 'zhdet')))] == ['zhdet']


def test_sdacha_bez_sha_v_tekste_sha_ne_sveryaem(mir):
    c = Q.otkryt()
    vzyata(c)
    Q.sdat(c, 'Z500', 'a1', 'готово, тесты зелёные, fade cafe add', teper=_t(10, 30))      # короткие «hex-слова» — не SHA
    c.execute("UPDATE zadachi SET sost='vzyata', ispolnitel='a1', zhdet_prichina=NULL WHERE z='Z500'")
    assert [r['deistvie'] for r in idi(c, tsv=c1(('fff9999999', 'a1', 'Z500', '11:00', 'zhdet')))] == ['zhdet']


def test_sha_v_sdache_korotkij_a_v_c1_polnyj_sovpadaet_i_vremya_ne_chitaetsya_stroka_ne_novee(mir):
    c = Q.otkryt()
    sdat_i_vernut(c, tekst_sdachi='SHA abc1234 ветка x')      # в сдаче 7 знаков, в файле c1 — длинный
    assert [r['deistvie'] for r in idi(c, tsv=c1((SHA1, 'a1', 'Z500', '11:45', 'zhdet')))] == ['zhdet']
    c2 = Q.otkryt(os.path.join(os.path.dirname(os.environ['OCHERED_DB']), 'q2.sqlite'))
    sdat_i_vernut(c2)
    assert idi(c2, tsv=c1((SHA1, 'a1', 'Z500', 'утром', 'zhdet'))) == []      # время строки не читается — после возврата не считаем


def test_vozvrat_ne_segodnya_stroka_ne_novee(mir):
    c = Q.otkryt()
    sdat_i_vernut(c, vernut_t=_t(11, 30) - 86400, vzyat_t=_t(11, 40) - 86400)
    assert idi(c, tsv=c1((SHA1, 'a1', 'Z500', '23:50', 'zhdet'))) == []


def test_posle_novoj_sdachi_schitaetsya_tolko_novyj_sha_nezavisimo_ot_vremeni(mir):
    c = Q.otkryt()
    sdat_i_vernut(c)
    Q.sdat(c, 'Z500', 'a1', f'SHA {SHA2} правка', teper=_t(11, 50))
    c1_ = ZH.razbor_c1(c1((SHA1, 'a1', 'Z500', '11:55', 'zhdet'), (SHA2, 'a1', 'Z500', '11:00', 'zhdet'), ('ggg', 'a9', 'Z9', '09:00', 'zhdet')))
    assert [r['polnyj'] for r in ZH._c1_aktualnye(c1_, c, 'Z500', SEJCHAS)] == [SHA2, 'ggg']      # чужая Z — без изменений


def test_svoya_pometka_ozhidaniya_snimaetsya_posle_vozvrata(mir):
    c = Q.otkryt()
    sdat_i_vernut(c)
    Q.zhdet(c, 'Z500', 'a1', f'авто: ждёт сборную c1 (zhdet-priemki, {SHA1[:9]})', teper=_t(11, 41))
    rows = idi(c, tsv=c1((SHA1, 'a1', 'Z500', '10:45', 'zhdet-priemki')), zapusk=Otpravka())
    assert [r['deistvie'] for r in rows] == ['snyat_zhdet'] and sost(c)['Z500'][1] is None


def test_main_podklyuchen_v_zhivom_kruge_i_v_suho():
    import inspect
    src = inspect.getsource(O.main)
    assert src.count('modul_zhdet().zhdet_obhoda(') == 2
    assert src.count("modul_zhdet().zhdet_obhoda([s for s in stroki if s['mashina'] not in propusk], hod_tekst, zapusk, zapusk_vyvod, teper)") == 1      # пинки не идут на машины из propusk
    assert src.count("modul_zhdet().zhdet_obhoda([s for s in stroki if s['mashina'] not in propuskaemye_mashiny()], hod_tekst, None, zapusk_vyvod, teper, suho=True)") == 1
    assert 'zhdet-hod' in src and 'pisat_direktoru([(f' in src
