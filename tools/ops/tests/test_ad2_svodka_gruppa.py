"""Z180-n9: короткая сводка в группу «Общее» (владелец TG 7701/7703, 28.12): семь строк «N. Направление — что идёт (кто)», ❗ в строке при проблеме,
≤ 1200 знаков, простой текст; без процентов, номеров задач и списков «✅». Вход — реестр zadachi.tsv (9-е поле — направление), napravleniya.tsv, журнал задач."""
import json
import os
import re
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor'))
import napravleniya6 as n6  # noqa: E402
import svodka_gruppa as sg  # noqa: E402

TSV = os.path.join(ROOT, 'tools', 'direktor', 'napravleniya', 'napravleniya.tsv')
SPISOK = [(1, 'ИИ директор'), (2, '3D-модели'), (3, 'ЛК и API партнёра'), (4, 'Инфраструктура и выкладка'), (5, 'Новый try'), (6, 'Azure расходы'), (7, 'Конвейер товаров')]


def strokareestra(z, pct, napr, sut='Что-то делаем — подробности', dop='', kto='27.12 10:00 окно'):
    return '\t'.join([f'Z{z}', 'раздел', sut, str(pct), kto, '-', '~/где', dop] + ([str(napr)] if napr else []))


def reestr(*stroki):
    return '# шапка\n' + '\n'.join(stroki) + '\n'


def zz_iz(tekst):
    return sg.zadachi_iz_reestra(tekst)


def zh(**kw):
    """{Zn: {status, okno}}"""
    return {k: dict(status=v[0], okno=v[1]) for k, v in kw.items()}


def stroka(t, n):
    return next(x for x in t.splitlines() if x.startswith(f'{n}. '))


def test_semy_strok_po_spisku_i_shapka():
    t = sg.tekst(zz_iz(reestr(strokareestra(1, 10, 1, dop='делаем первое'))), SPISOK, zh(Z1=('HOD', 'pakardev/r13')))
    ls = t.splitlines()
    assert ls[0].startswith('Коротко по направлениям · ') and ls[1] == ''
    assert [x[:3] for x in ls[2:9]] == [f'{n}. ' for n in range(1, 8)] and len(ls) == 9
    assert 'делаем первое (r13)' in stroka(t, 1)


def test_napravlenie_bez_zadach_i_vse_prinyato():
    zz = zz_iz(reestr(strokareestra(1, 100, 2), strokareestra(2, 100, 2)))
    t = sg.tekst(zz, SPISOK, zh())
    assert stroka(t, 1).endswith('задач пока нет') and stroka(t, 2).endswith('всё принято')


def test_zhurnal_zakryl_zadachu_s_procentom_menshe_100():
    zz = zz_iz(reestr(strokareestra(1, 98, 4, dop='почти готово')))
    t = sg.tekst(zz, SPISOK, zh(Z1=('ZAKRYT', 'pakardev/c6')))
    assert stroka(t, 4).endswith('всё принято')
    t2 = sg.tekst(zz, SPISOK, zh(Z1=('HOD', 'pakardev/c6')))
    assert 'почти готово (c6)' in stroka(t2, 4)


def test_ne_pokazyvaet_procenty_nomera_zadach_i_galochki():
    zz = zz_iz(reestr(*[strokareestra(n, 40 + n, n % 7 + 1, dop=f'делаем {n}') for n in range(1, 30)]))
    t = sg.tekst(zz, SPISOK, zh(**{f'Z{n}': ('HOD', 'pakardev/r%d' % n) for n in range(1, 30)}))
    assert not re.search(r'\d\s*%', t) and not re.search(r'\bZ\d+', t) and '✅' not in t and '#' not in t


def test_problema_stoit_bez_rabochego_i_ostanovleno():
    zz = zz_iz(reestr(strokareestra(1, 0, 5, dop='ждёт'), strokareestra(2, 10, 6, dop='идёт'), strokareestra(3, 10, 7, dop='встало')))
    t = sg.tekst(zz, SPISOK, zh(Z1=('OCHERED', None), Z2=('HOD', 'pakardev/r5'), Z3=('STOP', 'pakardev/r6')))
    assert '(в очереди) ❗ стоит без рабочего' in stroka(t, 5)
    assert '❗' not in stroka(t, 6)
    assert '❗ остановлено' in stroka(t, 7) and 'стоит без рабочего' not in stroka(t, 7)


def test_rabochij_hotya_by_u_odnoj_zadachi_snimaet_problemu():
    zz = zz_iz(reestr(strokareestra(1, 10, 3, dop='первое'), strokareestra(2, 20, 3, dop='второе')))
    t = sg.tekst(zz, SPISOK, zh(Z1=('OCHERED', None), Z2=('HOD', 'pakardev/a2')))
    assert '❗' not in stroka(t, 3) and '(a2)' in stroka(t, 3)


def test_srochnaya_pervoj_potom_s_rabochim():
    zz = zz_iz(reestr(strokareestra(1, 90, 1, dop='почти готово'), strokareestra(2, 5, 1, dop='с рабочим'), strokareestra(3, 0, 1, sut='🔥 срочно сломалось', dop='')))
    t = sg.tekst(zz, SPISOK, zh(Z1=('OCHERED', None), Z2=('HOD', 'pakardev/r1'), Z3=('OCHERED', None)))
    s = stroka(t, 1)
    assert s.index('срочно сломалось') < s.index('с рабочим') and 'почти готово' not in s and '… ещё 1' in s


def test_bez_zhurnala_net_problemy_o_prostoe_i_chestnaya_pometka():
    zz = zz_iz(reestr(strokareestra(1, 10, 2, dop='идёт')))
    t = sg.tekst(zz, SPISOK, None)
    assert '(нет данных о рабочих)' in stroka(t, 2) and '❗' not in t


def test_bez_napravleniya_odna_stroka():
    zz = zz_iz(reestr(strokareestra(1, 10, 0, dop='без номера'), strokareestra(2, 20, 9, dop='номера нет в списке'), strokareestra(3, 100, 0)))
    t = sg.tekst(zz, SPISOK, zh())
    assert t.splitlines()[-1].startswith('❗ без направления: 2')


@pytest.mark.parametrize('chislo', [10, 80, 400])
def test_ne_bolshe_1200_znakov_dazhe_pri_mnogih_dlinnyh_zadachah(chislo):
    dlin = 'очень длинное описание задачи простыми словами ' * 6
    zz = zz_iz(reestr(*[strokareestra(n, n % 99, n % 7 + 1, dop=dlin + str(n)) for n in range(1, chislo + 1)]))
    ws = {f'Z{n}': ('HOD', f'pakardev/remlab-r{n}') for n in range(1, chislo + 1)}
    t = sg.tekst(zz, SPISOK, zh(**ws))
    assert len(t) <= 1200 and len(t.splitlines()) >= 9


def test_szhimaetsya_pod_predel_i_hvost_ostayotsya():
    dlin = 'очень длинное описание задачи простыми словами ' * 6
    zz = zz_iz(reestr(*[strokareestra(n, 5, n % 7 + 1, dop=dlin + str(n)) for n in range(1, 40)], strokareestra(90, 10, 0, dop='без направления')))
    ws = {f'Z{n}': ('HOD', f'pakardev/r{n}') for n in range(1, 40)}
    pol = sg.tekst(zz, SPISOK, zh(**ws), maks=5000)
    for predel in (900, 700):
        t = sg.tekst(zz, SPISOK, zh(**ws), maks=predel)
        assert len(t) <= predel < len(pol)
        assert [x[:3] for x in t.splitlines()[2:9]] == [f'{n}. ' for n in range(1, 8)]      # все семь направлений на месте
        assert t.splitlines()[-1].startswith('❗ без направления: 1')


def test_obrezka_po_slovam_a_ne_posredi():
    s = sg._obr('Защита денег Salad после ночи двадцать шестого декабря', 30)
    assert s.endswith('…') and ' ' not in s[-3:] and 'Salad после' in s
    assert sg._obr('коротко', 30) == 'коротко'


def test_okno_remlab_prefiks_snimaetsya():
    assert sg.ispolnitel(dict(okno='pakardev/c6')) == 'c6' and sg.ispolnitel(dict(okno='algor/remlab-a2')) == 'a2' and sg.ispolnitel(dict(okno=None)) is None


def test_chto_iz_sut_do_pervogo_tire_esli_8_polya_net():
    z = dict(sut='Защита денег Salad — подробности через тире; ещё', dop='')
    assert sg.chto(z) == 'Защита денег Salad'
    assert sg.chto(dict(sut='длинное', dop='коротко своими словами')) == 'коротко своими словами'


def test_izmenilos_i_kvitanciya(monkeypatch, tmp_path):
    monkeypatch.setenv('AD2_SVODKA_GRUPPA', str(tmp_path / 'sost.json'))
    t1 = 'Коротко по направлениям · 28.12 20:02\n\n1. ИИ директор — делаем (r13)'
    assert sg.izmenilos(t1)                                                   # ни одной подтверждённой отправки
    sg.zapisat_kvitanciyu(t1, 777)
    assert json.load(open(tmp_path / 'sost.json'))['nomer'] == '777'
    t_drugaya_minuta = t1.replace('20:02', '21:02')
    assert not sg.izmenilos(t_drugaya_minuta)                                 # время в шапке — не изменение
    assert sg.izmenilos(t1.replace('делаем', 'сделали'))


def test_komanda_tekst_fayl_i_kod_3_posle_kvitancii(monkeypatch, tmp_path, capsys):
    rp = tmp_path / 'zadachi.tsv'
    rp.write_text(reestr(strokareestra(1, 10, 1, dop='идёт')), encoding='utf-8')
    monkeypatch.setenv('AD2_SVODKA_GRUPPA', str(tmp_path / 'sost.json'))
    monkeypatch.setenv('AD2_NAPRAVLENIYA', TSV)
    monkeypatch.setattr(sg, 'zhurnal_zadach_chitat', lambda: zh(Z1=('HOD', 'pakardev/r13')))
    out = tmp_path / 'tekst.txt'
    assert sg.main(['tekst', '--reestr', str(rp), '--vyvod', str(out), '--esli-izmenilos']) == 0
    t = out.read_text(encoding='utf-8')
    assert t.count('\n') == 9 and 'идёт (r13)' in t
    assert sg.main(['kvitanciya', '4242', '--fayl', str(out)]) == 0
    capsys.readouterr()
    assert sg.main(['tekst', '--reestr', str(rp), '--esli-izmenilos']) == 3     # то же самое — не слать
    assert capsys.readouterr().out == ''
    rp.write_text(reestr(strokareestra(1, 10, 1, dop='идёт иначе')), encoding='utf-8')
    assert sg.main(['tekst', '--reestr', str(rp), '--esli-izmenilos']) == 0


def test_oshibki_komand(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv('AD2_NAPRAVLENIYA', TSV)
    assert sg.main(['tekst', '--reestr', str(tmp_path / 'net.tsv')]) == 2
    assert 'не собрана' in capsys.readouterr().err
    monkeypatch.setenv('AD2_NAPRAVLENIYA', str(tmp_path / 'net-spiska.tsv'))
    rp = tmp_path / 'z.tsv'
    rp.write_text(reestr(strokareestra(1, 10, 1)), encoding='utf-8')
    assert sg.main(['tekst', '--reestr', str(rp)]) == 2                        # списка направлений нет — не угадываем
    monkeypatch.setenv('AD2_NAPRAVLENIYA', TSV)
    assert sg.main(['kvitanciya', 'abc', '--reestr', str(rp)]) == 2


def test_nastoyashij_fajl_napravlenij_dayot_semy():
    os.environ['AD2_NAPRAVLENIYA'] = TSV
    try:
        assert n6.kanon_spisok() == SPISOK
    finally:
        os.environ.pop('AD2_NAPRAVLENIYA')
