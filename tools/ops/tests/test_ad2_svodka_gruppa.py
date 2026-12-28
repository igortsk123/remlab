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
    """{Zn: dict(status, kto=[окна], hod)} как отдаёт zhurnal_zadach_chitat; значение — (status, окно 'машина/имя' | None[, последняя строка ХОД])."""
    return {k: dict(status=v[0], kto=([sg.okno_korotko(v[1])] if sg.okno_korotko(v[1]) else []), hod=(v[2] if len(v) > 2 else None)) for k, v in kw.items()}


@pytest.fixture(autouse=True)
def bez_faila_direktora(monkeypatch, tmp_path):
    monkeypatch.setenv('AD2_KTO_NAPR', str(tmp_path / 'net-kto.tsv'))                  # настоящий файл директора на машине тесты не читают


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


# ── Z180-n10: «кто» — выдачи и ходы за 6 ч, «что» — последняя строка ХОД ─────────────────────────────────────────────────────────────────────

def test_avtor_hoda_strogo_okno_i_nomer_etoj_zadachi():
    assert sg.avtor_hoda('[19:30] c1 Z172-n7 ХОД: typecheck', 'Z172') == 'c1'
    assert sg.avtor_hoda('Mon 28.12 19:20 a2: Z167-n56 КРУГ ПО РОЛЯМ ГОТОВ', 'Z167') == 'a2'
    assert sg.avtor_hoda('14:31 a5: Z149-n1 ШАГ 5', 'Z149') == 'a5'
    assert sg.avtor_hoda('[19:22] a5 №7 ПОПРАВКА 19:22 УЧТЕНА', 'Z167') is None            # ведущий пишет о задаче, но не «окно + номер задачи»
    assert sg.avtor_hoda('[19:30] c1 Z172-n7 ХОД', 'Z17') is None                          # Z17 ≠ Z172
    assert sg.avtor_hoda('[19:30] c1 Z172-n7 ХОД', 'Z150') is None                         # строка о другой задаче
    assert sg.avtor_hoda('[19:30] c1 Z172-n7 ХОД') == 'c1'                                 # без номера — первое окно в начале


def test_hod_koroko_bez_vremeni_nomera_heshej_i_putej():
    t = '[19:30] c1 Z172-n7 ХОД: typecheck (tsc --noEmit) на пересборке c1-z172-r f21cb88b5bc8b588dfb8e8bac7cae1e09a85edd1 — rc=0. Полный tools/ops/tests ещё идёт (≈40%%).'
    k = sg.hod_koroko(t, 80)
    assert k.startswith('typecheck (tsc --noEmit) на пересборке') and 'f21cb' not in k and '19:30' not in k and 'Z172' not in k and 'Полный' not in k
    assert sg.hod_koroko('[19:09] ХОД Z130 a6 Z130-n7 ИТОГ (ЧАСТИЧНО): таблица itog.md', 80) == 'ИТОГ (ЧАСТИЧНО): таблица itog.md'
    assert sg.hod_koroko('d1: ❗ pakardev без памяти (своп 13,9/14 ГБ)', 80) == '❗ pakardev без памяти (своп 13,9/14 ГБ)'
    assert sg.hod_koroko('Mon 28.12 19:20 a2: Z167-n56 КРУГ ГОТОВ ~/remlab-logs/x/y.md (платного 0)', 80) == 'КРУГ ГОТОВ (платного 0)'
    assert sg.hod_koroko(None) == '' and sg.hod_koroko('') == ''


def test_chto_beretsya_iz_posledney_stroki_hod_a_ne_iz_opisaniya_z():
    zz = zz_iz(reestr(strokareestra(1, 10, 1, sut='Старое описание задачи', dop='старое «что делаем»')))
    t = sg.tekst(zz, SPISOK, zh(Z1=('HOD', 'pakardev/r13', '[19:40] r13 Z1-n3 ХОД: шаг три готов')))
    assert 'шаг три готов (r13)' in stroka(t, 1) and 'Старое' not in t and 'старое' not in t
    t2 = sg.tekst(zz, SPISOK, zh(Z1=('HOD', 'pakardev/r13', None)))                       # ХОДа нет — «что делаем» из реестра
    assert 'старое «что делаем» (r13)' in stroka(t2, 1)


def test_zhurnal_kto_za_6_chasov_vydachi_i_hody(monkeypatch):
    from datetime import datetime, timedelta, timezone
    import zhurnal_zadach as j
    now = datetime(2026, 12, 28, 20, 0, tzinfo=timezone.utc)
    ts = lambda ch: (now - timedelta(hours=ch)).strftime('%Y-%m-%dT%H:%M:%SZ')               # noqa: E731
    ev = [
        dict(Z='Z1', cmd='naznacheno', okno='algor/remlab-a2', ts=ts(1)),                                       # выдача 1 ч назад → a2
        dict(Z='Z1', cmd='naznacheno', okno='common/remlab-c9', ts=ts(8)),                                      # 8 ч назад — не в счёт
        dict(Z='Z1', cmd='prinyal', kto='most-hod', ts=ts(1)),                                                  # мост, не рабочий
        dict(Z='Z1', cmd='hod', tekst='[19:50] c4 Z1-n2 ХОД: делаю', ts=ts(0.5)),                               # автор c4
        dict(Z='Z1', cmd='hod', tekst='[19:55] a5 №7 ПОПРАВКА', ts=ts(0.2)),                                    # не «окно + Z1»
        dict(Z='Z2', cmd='hod', tekst='[05:00] r9 Z2-n1 ХОД: давно', ts=ts(15)),                               # старый ход: «что» есть, «кто» нет
    ]
    monkeypatch.setattr(j, 'chitat', lambda d=None: (ev, None))
    monkeypatch.setattr(j, 'sostoyanie', lambda d=None: ({'z': {'Z1': dict(status='HOD'), 'Z2': dict(status='OCHERED')}}, None))
    r = sg.zhurnal_zadach_chitat(now)
    assert r['Z1']['kto'] == ['a2', 'c4'] and r['Z1']['hod'] == '[19:55] a5 №7 ПОПРАВКА' and r['Z1']['status'] == 'HOD'
    assert r['Z2']['kto'] == [] and r['Z2']['hod'].startswith('[05:00] r9')
    monkeypatch.setattr(j, 'chitat', lambda d=None: (_ for _ in ()).throw(OSError('нет')))
    assert sg.zhurnal_zadach_chitat(now) is None                                           # журнал не читается — None, а не «никого нет»


def test_kto_iz_reestra_kogda_v_zhurnale_pusto():
    z = zz_iz(reestr(strokareestra(1, 5, 5, kto='волна 1 контракты к 16:30: c2 В (common), r12 Г (router), a5 З')))[0]
    assert sg.kto_zadachi(z, {}) == ['c2', 'r12', 'a5']
    z2 = zz_iz(reestr(strokareestra(2, 5, 5, kto='очередь')))[0]
    assert sg.kto_zadachi(z2, {}) == []
    assert sg.kto_zadachi(z, {'Z1': dict(status='HOD', kto=['a9'], hod=None)}) == ['a9']   # журнал сильнее реестра


def test_slovo_direktora_silnee_rascheta(tmp_path):
    f = tmp_path / 'kto.tsv'
    f.write_text('# кто сейчас\n1\tr13\n2\ta2 a7 c4 плохое\n3\n', encoding='utf-8')
    assert sg.kto_slovo(str(f)) == {1: ['r13'], 2: ['a2', 'a7', 'c4']}
    assert sg.kto_slovo(str(tmp_path / 'net')) == {}
    zz = zz_iz(reestr(strokareestra(1, 10, 2, dop='идёт')))
    t = sg.tekst(zz, SPISOK, zh(Z1=('OCHERED', None)), slovo={2: ['a2', 'a7', 'c4']})
    assert '(a2 a7 c4)' in stroka(t, 2) and '❗' not in stroka(t, 2)                       # слово директора снимает «стоит без рабочего»
    assert '(в очереди) ❗ стоит без рабочего' in sg.tekst(zz, SPISOK, zh(Z1=('OCHERED', None)))
