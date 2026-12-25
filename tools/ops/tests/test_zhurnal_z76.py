"""Z76 п.3 (владелец, TG 5667, 25.12): журнал задач — отказ по `--tg` показывает пример формата; ПАУЗА после СДАЛ/СТОП и ВОЗВРАТ не запирают рабочего
(раньше статус возвращался СДАЛ/СТОП, и ни СДАЛ, ни ХОД рабочий записать не мог). Без боевых файлов: каталог — временный."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_zhurnal_zadach import D, SHA1, SHA2, TG, W_, d, put_v_hod, sostoyanie  # noqa: E402,F401
import zhurnal_zadach as ZZ  # noqa: E402

from test_zhurnal_epizody import SHA, T0, h, m  # noqa: E402,F401

PRIMER = 'common/tg-remlab/5667/0'


def test_p3a_otmenena_bez_tg_pokazyvaet_primer(d):
    D('novaya', d, 'Z1', 'e1', 0, tekst='проба', tg=TG)
    with pytest.raises(ZZ.Otkaz) as ex:
        D('otmenena', d, 'Z1', 'c0', 1, tekst='надоело')
    assert PRIMER in str(ex.value) and 'не задача: причина' in str(ex.value)


@pytest.mark.parametrize('cmd', ['otmenena', 'pauza', 'privyazat'])
def test_p3a_plohoj_tg_pokazyvaet_primer(d, cmd):
    D('novaya', d, 'Z1', 'e1', 0, tekst='проба', tg=TG)
    kw = dict(tg='5667', tekst='не задача: проба причины') if cmd == 'otmenena' else dict(tg='5667')
    with pytest.raises(ZZ.Otkaz) as ex:
        D(cmd, d, 'Z1', 'c1', 1, **kw)
    assert PRIMER in str(ex.value)


def test_p3a_novaya_s_plohim_tg_pokazyvaet_primer(d):
    with pytest.raises(ZZ.Otkaz) as ex:
        D('novaya', d, 'Z2', 'e3', 0, tekst='проба', tg='5086')
    assert PRIMER in str(ex.value)


def test_p3a_pauza_bez_tg_pokazyvaet_primer(d, tmp_path):
    put_v_hod(d, tmp_path)
    with pytest.raises(ZZ.Otkaz) as ex:
        D('pauza', d, 'Z1', 'pa0', sostoyanie(d)['ver'])
    assert 'нужно: tg' in str(ex.value) and PRIMER in str(ex.value)


@pytest.mark.parametrize('put', ['sdal', 'stop'])
def test_p3b_pauza_vozvrat_ne_zapiraet_rabochego(d, tmp_path, put):
    o, W = put_v_hod(d, tmp_path)
    if put == 'sdal':
        W_(d, 'sdal', W, 's1', sha=SHA1)
    else:
        W_(d, 'stop', W, 'st1', tekst='стоп по причине проба')
    D('pauza', d, 'Z1', 'pa1', sostoyanie(d)['ver'], tg='common/tg-remlab/5100/1')
    assert sostoyanie(d)['status'] == 'PAUZA'
    D('vozvrat', d, 'Z1', 'v1', sostoyanie(d)['ver'], tekst='правки после паузы')
    assert sostoyanie(d)['status'] == 'HOD'
    W_(d, 'hod', W, 'h2', tekst='делаю правки')
    W_(d, 'sdal', W, 's2', sha=SHA2)
    assert sostoyanie(d)['status'] == 'SDAL' and sostoyanie(d)['sha'] == SHA2


@pytest.mark.parametrize('kak', ['zakryt', 'otmenena', 'ne_zakryta'])
def test_p3v_zakrytaya_zadacha_ne_budit_zhurnal_otstal(h, kak):
    """E712ee 25.12 21:20: бриф свободного окна — про уже ЗАКРЫТУЮ/СНЯТУЮ Z; «окно работает над Z, журнал не знает» — ложь.
    Окно свободно → вместо этого обычное «раздай»; а у незакрытой Z (контроль) тревога как была."""
    h.D('novaya', 'Z7', T0, tekst='очередь')
    h.D('ochered', 'Z7', T0)
    if kak == 'zakryt':
        W = h.v_hod('Z101', T0, 'common/рабочий 1')
        h.rab('sdal', W, m(5), sha=SHA)
        h.D('zakryt', 'Z101', m(6), sha=SHA, proverka='CI: зелёный · живое: проверено')
    elif kak == 'otmenena':
        h.D('novaya', 'Z101', T0, tekst='ошибочная')
        h.D('otmenena', 'Z101', m(5), tekst='не задача: заведена ошибочно')
    else:
        h.D('novaya', 'Z101', T0, tekst='живая')
    h.snim(m(10), [('рабочий 2', '%6', 'zhdyot', 's2')])
    h.snim(m(30), [('рабочий 2', '%6', 'zhdyot', 's2')])
    with h.c:
        h.c.execute("UPDATE snimki SET zadacha='Z101' WHERE okno='рабочий 2'")
    h.shag(m(30))
    if kak == 'ne_zakryta':
        assert len(h.eps('zhurnal_otstal')) == 1
    else:
        assert not h.eps('zhurnal_otstal') and len(h.eps('razdaj')) == 1
        assert all('журнал о назначении не знает' not in s for s in h.sent)


def test_p3b_pauza_posle_hoda_vozvrat_vozvrashchaet_hod(d, tmp_path):
    """Прежнее поведение не сломано: ПАУЗА из ХОД возвращается в ХОД."""
    o, W = put_v_hod(d, tmp_path)
    W_(d, 'hod', W, 'h1', tekst='шаг')
    D('pauza', d, 'Z1', 'pa1', sostoyanie(d)['ver'], tg='common/tg-remlab/5100/1')
    D('vozvrat', d, 'Z1', 'v1', sostoyanie(d)['ver'])
    assert sostoyanie(d)['status'] == 'HOD'
    W_(d, 'sdal', W, 's1', sha=SHA1)


def test_p3b_pauza_posle_zhdu_vozvrat_vozvrashchaet_zhdu_so_srokom(d, tmp_path):
    """ЖДУ → ПАУЗА → ВОЗВРАТ остаётся ЖДУ с прежним сроком и адресатом (24.12, советник A8) — правка 3б это не трогает."""
    o, W = put_v_hod(d, tmp_path)
    W_(d, 'zhdu', W, 'zh1', kogo='CI', do='2026-12-24T03:30Z')
    D('pauza', d, 'Z1', 'pa1', sostoyanie(d)['ver'], tg='common/tg-remlab/5100/1')
    D('vozvrat', d, 'Z1', 'v1', sostoyanie(d)['ver'])
    s = sostoyanie(d)
    assert s['status'] == 'ZHDU' and s['do_utc'] == '2026-12-24T03:30Z' and s['kogo'] == 'CI'


def test_p3b_pauza_posle_naznacheno_vozvrat_vozvrashchaet_naznacheno(d, tmp_path):
    from test_zhurnal_zadach import do_naznacheno
    D('novaya', d, 'Z1', 'e-nov', 0, tekst='проба', tg=TG)
    do_naznacheno(d, tmp_path)
    D('pauza', d, 'Z1', 'pa1', sostoyanie(d)['ver'], tg='common/tg-remlab/5100/1')
    D('vozvrat', d, 'Z1', 'v1', sostoyanie(d)['ver'])
    assert sostoyanie(d)['status'] == 'NAZNACHENA'
