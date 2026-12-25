"""Z76 п. 5 плана «простой и проблемы суток» (23.12, владелец TG 4793 ❓302 «да», Astra: правка): задание без Z не выдаётся.
Проверка — на входе выдачи НОВОГО поручения (`poruchenie.vydat`), двумя путями: файл брифа и строка, которую директор отправляет рабочему; ответ на ❓, слово
директора и продолжение задачи проходят (общего хука на tmux нет). «ПРИНЯЛ Zn-rN-k» рабочего возвращает событие к той же задаче. Боевую базу не трогают (копия AD2)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_poruchenie import mir1, shapka  # noqa: E402,F401  (фикстура)
import poruchenie as p  # noqa: E402
import rabochie as R  # noqa: E402
import rabochie_uzel as U  # noqa: E402
import store as s  # noqa: E402
from test_ad2_z76_rabochie import okno, otvet, zap  # noqa: E402


def zhdu_otkaz(mir1, tekst, pochemu):
    """Выдача с брифом `tekst` отклонена с причиной; в базе ни поручения, ни операции."""
    akt, dom, repo, z, mid, kw = mir1
    p.otkryt(akt, z, 'dir-A', [mid], 'к')
    kw['brief'].write_text(tekst, encoding='utf-8')
    with s.tx(akt, True) as c:
        do = (c.execute('SELECT count(*) FROM assignments').fetchone()[0], c.execute('SELECT count(*) FROM operations').fetchone()[0])
    with pytest.raises(s.Conflict, match=pochemu):
        p.vydat(akt, z, 'dir-A', **kw)
    with s.tx(akt, True) as c:
        assert (c.execute('SELECT count(*) FROM assignments').fetchone()[0], c.execute('SELECT count(*) FROM operations').fetchone()[0]) == do


def test_novyj_brif_bez_z_otklonen_na_vhode_vydachi(mir1):
    akt, dom, repo, z, mid, kw = mir1
    zhdu_otkaz(mir1, 'ПЛАТНОЕ: нет\nсделать X = 2\n', 'без шапки')                                  # шапки нет совсем
    zhdu_otkaz(mir1, '[рабочий p1 pakardev] проба без номера\nПЛАТНОЕ: нет\nсделать X = 2\n', 'без номера Z')   # шапка есть, Z нет
    zhdu_otkaz(mir1, '[директор] ' + z + ' · это слово, не бриф\nПЛАТНОЕ: нет\nx\n', 'без шапки')       # слово директора — не бриф нового поручения
    zhdu_otkaz(mir1, '\n\n[рабочий p1 pakardev] Z999999 · чужой номер\nПЛАТНОЕ: нет\nx\n', 'а поручение выдаётся по')   # номер другой задачи


def test_verny_brif_prohodit_i_stroka_rabochemu_nesyot_shapku_s_z(mir1):
    akt, dom, repo, z, mid, kw = mir1
    p.otkryt(akt, z, 'dir-A', [mid], 'к')
    assert kw['brief'].read_text(encoding='utf-8').startswith(f'[рабочий p1 pakardev] {z} · ')           # фикстура пишет шапку настоящего брифа
    r = p.vydat(akt, z, 'dir-A', **kw)
    line = r['rabochemu']
    assert line.startswith(f'[рабочий p1 pakardev] {z} · выдача {r["poruchenie"]}: бриф ')
    assert U.poruchenie(line)[:2] == ['brif', z] and f'ПРИНЯЛ {r["poruchenie"]} ' in line               # сторож и читатель записей видят в этой строке задачу


def test_stroka_rabochemu_bez_z_ili_s_chuzhim_z_otklonyaetsya():
    ok = p.stroka_rabochemu('Z96', 'Z96-r1-1', 'pakardev/рабочий p1', '/b.md', '/hod.txt', 'ab' * 20)
    assert ok.startswith('[рабочий p1 pakardev] Z96 · выдача Z96-r1-1: ')
    with pytest.raises(s.Conflict):                                    # номера Z у задачи нет — строка не уйдёт
        p.stroka_rabochemu('', 'Z96-r1-1', 'pakardev/рабочий p1', '/b.md', '/hod.txt', 'ab' * 20)
    with pytest.raises(s.Conflict):
        p.stroka_rabochemu('96', 'Z96-r1-1', 'pakardev/рабочий p1', '/b.md', '/hod.txt', 'ab' * 20)


@pytest.mark.parametrize('tekst', [
    '[директор] рабочий 2, продолжай — этап 1 принят',                    # слово директора без Z: продолжение прежней задачи
    '[директор] Z76 · ответ на твой ❓1: да',
    'да, делай',                                                         # обычный ответ
    '❓1 да, ❓2 нет',
    '',
    '   \n\nспасибо',
])
def test_obychnyj_otvet_i_prodolzhenie_prohodyat(tekst):
    p.proverit_poruchenie(tekst, 'Z76', novoe=False)


@pytest.mark.parametrize('tekst, pochemu', [
    ('[рабочий 4 common] 3D-тур без номера', 'без номера Z'),            # а шапка НОВОГО брифа без Z не проходит и «обычным ответом»
    ('[р3 router] бриф по задаче', 'без номера Z'),
])
def test_shapka_brifa_bez_z_ne_obychnyj_otvet(tekst, pochemu):
    with pytest.raises(s.Conflict, match=pochemu):
        p.proverit_poruchenie(tekst, 'Z76', novoe=False)


def test_kvitanciya_prinyal_vozvrashchaet_sobytie_k_toj_zhe_zadache(tmp_path):
    """Бриф без Z (или после /clear шапки нет), но рабочий ответил строкой «ПРИНЯЛ Z76-r2-3 …» — событие записано на Z76, а не «без задачи»."""
    c = R.otkryt(str(tmp_path / 'rab.sqlite'))
    brif_bez_z = [('2026-12-23T01:00:00+00:00', 'brif', None, [])]
    sob = [('2026-12-23T01:02:00+00:00', 'prinyal', 'Z76-r2-3 1a2b3c4d5e6f', 'h1'), ('2026-12-23T01:30:00+00:00', 'passed', '12', 'h2')]
    R.zapisat(c, '2026-12-23T01:35:00+00:00', {'router': otvet([okno('%1', 'r1', sessiya='s1', zapis=zap(poruch=brif_bez_z, sob=sob))])})
    z = dict(c.execute('SELECT vid, zadacha FROM sobytiya'))
    assert z == {'prinyal': 'Z76', 'passed': 'Z76'}          # и следующие события окна — на ту же Z: квитанция ПРИНЯЛ задаёт задачу окна (24.12 вечер, пункт 4), а не «без задачи»
