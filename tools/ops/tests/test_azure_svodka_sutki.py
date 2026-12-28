"""Z141: расчётная сводка расхода Azure за сутки по нашим записям (tools/azure/svodka/svodka_sutki.py).
Проверяем честность: нет учёта — «нет учёта», а не ноль; нет цены/токенов — не ноль; сутки по Лондону (23/25 часов в дни перехода); очистка 60 суток."""
import json
import os
import sys
from datetime import date, datetime, timezone

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(KORNI, 'tools', 'azure', 'svodka'))
import svodka_sutki as S  # noqa: E402

POROGI = {'gpt_sutki': 30, 'potolki': {'gpt': 1000, 'cpu': 80, 'blob': 120, 'gpu': 750}}


def stroka(vremya, servis, vhod, vyhod, usd, kesh='0', model='m'):
    return '\t'.join([vremya, servis, model, str(vhod), kesh, str(vyhod), usd, 'вопрос', 'ответ'])


def zhurnal(tmp_path, stroki):
    p = tmp_path / 'rashod.tsv'
    p.write_text('\n'.join(stroki) + '\n', encoding='utf-8')
    return str(p)


def schet(tmp_path, stroki, den='2026-12-25'):
    rows, bitye, est = S.prochitat_zhurnal(zhurnal(tmp_path, stroki))
    return S.raschet(date.fromisoformat(den), rows, POROGI, est)


def servis(sv, nazvanie):
    return next(s for s in sv['servisy'] if s['nazvanie'] == nazvanie)


def test_summa_gpt_za_sutki_i_procent_ot_suto4nogo_predela(tmp_path):
    sv = schet(tmp_path, [stroka('2026-12-25 10:00', 'gpt', 1000, 100, '3.0000'), stroka('2026-12-25 12:00', 'gpt', 500, 50, '1.5000'),
                          stroka('2026-12-24 12:00', 'gpt', 500, 50, '9.0000')])
    g = servis(sv, 'GPT')
    assert g['sostoyanie'] == 'est' and g['vchera'] == 4.5 and g['vyzovov'] == 2
    assert g['pct_sutki'] == 15.0 and g['mesyac'] == 13.5 and g['pct_mesyac'] == 1.4


def test_servis_bez_zapisej_v_zhurnale_net_ucheta_a_ne_nol(tmp_path):
    sv = schet(tmp_path, [stroka('2026-12-25 10:00', 'gpt', 1000, 100, '1.0000')])
    gpu = servis(sv, 'Видеокарты')
    assert gpu['sostoyanie'] == 'net_ucheta' and gpu['vchera'] is None and gpu['mesyac'] is None and 'нет учёта' in gpu['prichina']
    assert sv['itogo']['polnyj'] is False
    tx = S.tekst(sv)
    assert 'Нет учёта вызовов' in tx and 'Видеокарты' in tx and 'Видеокарты: 0' not in tx


def test_gpt_bez_tokenov_ne_dayot_nol_v_summu(tmp_path):
    sv = schet(tmp_path, [stroka('2026-12-25 17:08', 'gpt', 0, 0, '0.0000')])
    g = servis(sv, 'GPT')
    assert g['sostoyanie'] == 'net_ceny' and g['vchera'] is None and g['bez_cifr'] == 1
    assert 'сумму назвать нельзя' in S.tekst(sv)


def test_chast_vyzovov_bez_cifr_summa_est_no_pomechena(tmp_path):
    sv = schet(tmp_path, [stroka('2026-12-25 17:08', 'gpt', 0, 0, '0.0000'), stroka('2026-12-25 19:00', 'gpt', 100, 10, '0.5000')])
    g = servis(sv, 'GPT')
    assert g['sostoyanie'] == 'est' and g['vchera'] == 0.5 and g['bez_cifr'] == 1
    assert 'без цифр' in S.tekst(sv)


def test_cena_ne_naydena_nechitaemye_dollary_ne_nol(tmp_path):
    sv = schet(tmp_path, [stroka('2026-12-25 10:00', 'gpt', 1000, 100, '—'), stroka('2026-12-25 11:00', 'gpt', 1000, 100, '')])
    g = servis(sv, 'GPT')
    assert g['sostoyanie'] == 'net_ceny' and g['vchera'] is None and g['bez_ceny'] == 2


def test_uchet_est_a_vyzovov_za_sutki_ne_bylo_eto_nastoyashchiy_nol(tmp_path):
    sv = schet(tmp_path, [stroka('2026-12-20 10:00', 'gpt', 1000, 100, '2.0000')])
    g = servis(sv, 'GPT')
    assert g['sostoyanie'] == 'zapisej_net' and g['vchera'] == 0.0 and g['mesyac'] == 2.0


def test_nechitaemyj_potolok_ne_dayot_procent(tmp_path):
    rows, _, est = S.prochitat_zhurnal(zhurnal(tmp_path, [stroka('2026-12-25 10:00', 'gpt', 1000, 100, '1.0000')]))
    sv = S.raschet(date(2026, 12, 25), rows, {}, est)
    g = servis(sv, 'GPT')
    assert g['pct_mesyac'] is None and g['pct_sutki'] is None and g['vchera'] == 1.0


def test_bitye_stroki_propuskayutsya_i_schitayutsya(tmp_path):
    p = zhurnal(tmp_path, ['мусор', stroka('2026-12-25 10:00', 'gpt', 1000, 100, '1.0000'), 'x\ty', stroka('2026-13-45 10:00', 'gpt', 1, 1, '9.0000')])
    rows, bitye, est = S.prochitat_zhurnal(p)
    assert len(rows) == 1 and bitye == 3 and est


def test_zhurnala_net_vsyo_net_ucheta_i_pometka(tmp_path):
    rows, bitye, est = S.prochitat_zhurnal(str(tmp_path / 'net.tsv'))
    sv = S.raschet(date(2026, 12, 25), rows, POROGI, est)
    assert est is False and all(s['sostoyanie'] == 'net_ucheta' for s in sv['servisy'])
    assert 'Журнал расхода не найден' in S.tekst(sv)


def test_vm_cpu_i_storage_idut_v_svoi_servisy(tmp_path):
    sv = schet(tmp_path, [stroka('2026-12-25 10:00', 'vm-cpu', 0, 0, '0.0499'), stroka('2026-12-25 11:00', 'storage', 0, 0, '0.0000')])
    assert servis(sv, 'Процессор')['vchera'] == 0.0499 and servis(sv, 'Файлы')['vchera'] == 0.0
    assert servis(sv, 'Процессор')['sostoyanie'] == 'est'    # у не-GPT нулевые токены — нормально


# --- сутки по Лондону

def test_sutki_zimoj_24_chasa():
    su, eu, h = S.okno_sutok(date(2026, 12, 25))
    assert h == 24 and su == datetime(2026, 12, 25, tzinfo=timezone.utc)


def test_pereschod_na_letnee_vremya_23_chasa():
    su, eu, h = S.okno_sutok(date(2027, 3, 28))     # последнее воскресенье марта 2027
    assert h == 23


def test_pereschod_na_zimnee_vremya_25_chasov():
    su, eu, h = S.okno_sutok(date(2026, 10, 25))    # последнее воскресенье октября 2026
    assert h == 25


def test_letom_okno_nachinaetsya_v_23_utc_predydushchego_dnya():
    su, eu, h = S.okno_sutok(date(2026, 7, 1))
    assert su == datetime(2026, 6, 30, 23, 0, tzinfo=timezone.utc) and h == 24


def test_vchera_po_londonu_a_ne_po_utc():
    # 30 июня 23:30 UTC = 1 июля 00:30 по Лондону (BST) → «вчера» = 30 июня, а не 29-е
    assert S.vchera(datetime(2026, 6, 30, 23, 30, tzinfo=timezone.utc)) == date(2026, 6, 30)
    # зимой Лондон = UTC
    assert S.vchera(datetime(2026, 12, 26, 8, 0, tzinfo=timezone.utc)) == date(2026, 12, 25)


def test_v_tekste_dnya_perekhoda_est_pometka_o_chasah(tmp_path):
    rows, _, est = S.prochitat_zhurnal(zhurnal(tmp_path, [stroka('2027-03-28 10:00', 'gpt', 1000, 100, '1.0000')]))
    sv = S.raschet(date(2027, 3, 28), rows, POROGI, est)
    assert '23 ч' in S.tekst(sv)


# --- текст

def test_azure_sam_pokazyvaet_so_slovom_zapazdyvaet(tmp_path):
    sv = schet(tmp_path, [stroka('2026-12-25 10:00', 'gpt', 1000, 100, '1.0000')])
    assert 'Azure сам показывает: 12.50 долл. (запаздывает)' in S.tekst(sv, dict(summa=12.5))
    t = S.tekst(sv, dict(summa=None, prichina='ответ 429'))
    assert 'не прочитано — ответ 429' in t and 'запаздывает' in t


def test_markdownv2_ekraniruet_i_ne_lomaetsya(tmp_path):
    sv = schet(tmp_path, [stroka('2026-12-25 10:00', 'gpt', 1000, 100, '1.5000')])
    t = S.tekst(sv, dict(summa=2.5), md2=True)
    assert t.startswith('*Расход Azure за 25\\.12')
    assert '1\\.50 долл\\.' in t and '\\(' in t
    import re
    assert not re.search(r'(?<!\\)[.!()]', t.replace('*', ''))


def test_bez_znaka_dollara_v_tekste(tmp_path):
    sv = schet(tmp_path, [stroka('2026-12-25 10:00', 'gpt', 1000, 100, '1.5000')])
    assert '$' not in S.tekst(sv, dict(summa=2.0))


# --- очистка и запись

def test_ochistka_60_sutok_ne_trogaet_svezhee_i_chuzhoe(tmp_path):
    for im in ('2026-10-01.md', '2026-10-01.json', '2026-12-20.md', 'zametki.md', '2026-02-30.md'):
        (tmp_path / im).write_text('x')
    n = S.ochistit_starye(str(tmp_path), date(2026, 12, 26))
    ostalos = sorted(os.listdir(tmp_path))
    assert n == 2 and ostalos == ['2026-02-30.md', '2026-12-20.md', 'zametki.md']


def test_ochistka_granica_rovno_60_ostayotsya(tmp_path):
    (tmp_path / '2026-10-27.md').write_text('x')   # ровно 60 суток до 26.12
    (tmp_path / '2026-10-26.md').write_text('x')   # 61
    S.ochistit_starye(str(tmp_path), date(2026, 12, 26))
    assert sorted(os.listdir(tmp_path)) == ['2026-10-27.md']


def test_cli_pishet_md_i_json(tmp_path, capsys):
    z = zhurnal(tmp_path, [stroka('2026-12-25 10:00', 'gpt', 1000, 100, '1.0000')])
    p = tmp_path / 'porogi.json'
    p.write_text(json.dumps(POROGI))
    out = tmp_path / 'out'
    assert S.main(['--den', '2026-12-25', '--zhurnal', z, '--porogi', str(p), '--out', str(out), '--azure-summa', '3']) == 0
    assert (out / '2026-12-25.md').exists()
    d = json.loads((out / '2026-12-25.json').read_text())
    assert d['den'] == '2026-12-25' and d['azure']['summa'] == 3.0 and d['servisy'][1]['vchera'] == 1.0


def test_mesyac_do_dnya_ne_beryot_zapisi_posle_etogo_dnya(tmp_path):
    """r10: «месяц» — с 1-го числа ДО отчётного дня включительно; записи 26–27.12 в сводку за 25.12 не входят, прошлый месяц тоже."""
    sv = schet(tmp_path, [stroka('2026-11-30 10:00', 'gpt', 1000, 100, '100.0000'), stroka('2026-12-01 10:00', 'gpt', 1000, 100, '1.0000'),
                          stroka('2026-12-25 23:59', 'gpt', 1000, 100, '2.0000'), stroka('2026-12-26 00:00', 'gpt', 1000, 100, '40.0000'),
                          stroka('2026-12-27 10:00', 'gpt', 1000, 100, '50.0000')])
    g = servis(sv, 'GPT')
    assert g['mesyac'] == 3.0 and g['vchera'] == 2.0 and g['pct_mesyac'] == 0.3
