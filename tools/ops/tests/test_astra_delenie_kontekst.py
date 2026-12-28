"""Z180-n1: деление направлений (delenie.py) и раскладка слов владельца (razlozhit_kontekst.py). Сети нет, всё во временных папках."""
import os
import subprocess
import sys

import pytest

ASTRA = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'direktor', 'astra')
sys.path.insert(0, ASTRA)
sys.path.insert(0, os.path.join(ASTRA, '..', 'ad2'))
import delenie as DL  # noqa: E402
import razlozhit_kontekst as RZ  # noqa: E402
import kontekst_napravleniya as K  # noqa: E402

TSV = '# шапка\n1\tАльфа\tZ1, Z3–Z5\ttools/a/\n2\tБета\tZ2, Z9\ttools/b/\n7x\tплохое\tZ77\t-\n'.replace('7x\tплохое\tZ77\t-\n', '')
ZAD = ('# реестр\n' + '\n'.join(f'Z{i}\tраздел\tсуть {i}\t{p}\tкто{i}\t\tгде\t\t' for i, p in
                              ((1, 10), (2, 20), (3, 30), (4, 100), (5, 50), (9, 0))) + '\n')
SLOVA = ('# учёт слов\n'
         '26.12 10:00\tTG 1111 владелец\tпро Z1 и ещё\n'
         '26.12 10:01\tTG 1112 мой\tответ директора по Z1\n'
         '26.12 10:02\tTG 1113\tокей\n'
         '27.12 11:00\tTG 1114 (голос)\tсчёт и Z9 и кабинет\n'
         '27.12 11:00\tTG 1114 (голос)\tсчёт и Z9 и кабинет\n'
         '25.12 09:00\tTG 1000 владелец\tстарое, до 26.12\n')


def test_razvernut_diapazony_i_chitat():
    d = DL.chitat(TSV)
    assert [x['n'] for x in d] == [1, 2]
    assert d[0]['z'] == ['Z1', 'Z3', 'Z4', 'Z5']
    assert DL.po_zadache(d)['Z4'] == 1


def test_delenie_dubl_z_oshibka():
    with pytest.raises(DL.Oshibka):
        DL.chitat('1\tА\tZ1, Z2\t-\n2\tБ\tZ2\t-\n')


def test_delenie_ne_podryad_oshibka():
    with pytest.raises(DL.Oshibka):
        DL.chitat('1\tА\tZ1\t-\n3\tБ\tZ2\t-\n')


def test_baza_zamenyaet_deveroe_pole(tmp_path):
    iz, v = tmp_path / 'iz', tmp_path / 'v'
    iz.mkdir()
    (iz / 'zadachi.tsv').write_text(ZAD, encoding='utf-8')
    DL.baza(DL.chitat(TSV), str(iz), str(v))
    stroki = [s.split('\t') for s in (v / 'zadachi.tsv').read_text(encoding='utf-8').splitlines() if s.startswith('Z')]
    assert {s[0]: s[8] for s in stroki} == {'Z1': '1', 'Z2': '2', 'Z3': '1', 'Z4': '1', 'Z5': '1', 'Z9': '2'}


def test_slova_s_26_12_bez_dublej_i_direktor_otdelno():
    zap, dubli = RZ.razobrat_slova(SLOVA)
    assert dubli == 1 and len(zap) == 4          # 25.12 отсечено, дубль убран
    assert [r['direktor'] for r in zap] == [False, True, False, False]
    assert zap[0]['tg'] == '1111'


def test_raskladka_summa_skhoditsya_i_nichego_ne_teryaetsya(tmp_path):
    p = tmp_path
    (p / 'z.tsv').write_text(ZAD, encoding='utf-8')
    (p / 's.txt').write_text(SLOVA, encoding='utf-8')
    (p / 'd.tsv').write_text(TSV, encoding='utf-8')
    (p / 'k').mkdir()
    class A:
        slova, zadachi, delenie = str(p / 's.txt'), str(p / 'z.tsv'), str(p / 'd.tsv')
        kartochki, vyhod, resheniya, pamyat = str(p / 'k'), str(p / 'out'), None, None
    itog, vsego, n_bez, dvoe, dubli, suma = RZ.sobrat_vse(A)
    assert vsego == 3 and suma == vsego + dvoe     # три слова владельца: «про Z1», «окей» (по соседней записи), «счёт Z9»
    t1 = (p / 'out' / 'kontekst-napr1.md').read_text(encoding='utf-8')
    assert 'про Z1 и ещё' in t1 and 'окей' in t1 and '**слов владельца:' in t1
    assert 'ответ директора по Z1' not in t1.split('## Слова владельца')[1]          # слова директора в раздел слов не идут
    t0 = (p / 'out' / 'kontekst-obshchij.md').read_text(encoding='utf-8')
    assert 'сходится' in t0 and 'старое, до 26.12' not in t0


def test_kontekst_po_delenyu_beret_zadachi_iz_tablicy():
    d = DL.chitat(TSV)
    t = K.sobrat(2, ZAD, '', '', '', d, 'СКВОЗНЫЕ', bez_slov=True)
    assert 'Z9' in t and 'Z2' in t and 'Z1 ·' not in t and 'tools/b/' in t and 'СКВОЗНЫЕ' in t
    assert 'Слова владельца' not in t
    with pytest.raises(ValueError):
        K.sobrat(5, ZAD, '', '', '', d)


def test_obshchaya_sessiya_direktora_znaet_vse_napravleniya():
    d = DL.chitat(TSV)
    t = K.sobrat(0, ZAD, '', '', '', d, 'СКВОЗНЫЕ', 'КАРТОЧКА-ОБЩАЯ', bez_slov=True)
    assert '№1 Альфа' in t and '№2 Бета' in t and 'СКВОЗНЫЕ' in t and 'КАРТОЧКА-ОБЩАЯ' in t
    with pytest.raises(ValueError):
        K.sobrat(0, ZAD, '', '', '')                      # без деления общей сессии не собрать


def test_nazvaniya_i_nomera_tem_gruppy_sovpadayut_s_delenijem():
    """Названия направлений в делении = названия тем группы (gruppa-temy.tsv, 28.12); файл темы — рядом, если есть."""
    d = DL.chitat(open(os.path.join(ASTRA, 'delenie-astra-1228.tsv'), encoding='utf-8').read())
    assert [x['n'] for x in d] == [1, 2, 3, 4, 5, 6, 7]
    assert {x['n']: x['nazv'] for x in d}[7] == 'Конвейер товаров' and {x['n']: x['nazv'] for x in d}[5] == 'Новый try'
    assert {'Z136', 'Z142'} == set(next(x for x in d if x['n'] == 7)['z'])
