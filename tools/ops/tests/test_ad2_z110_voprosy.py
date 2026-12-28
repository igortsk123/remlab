"""Z110 п. 6 (аудит 17 раздел 2): вопрос владельцу — один постоянный номер, решение и «советую», без номера задачи (TG 4037); открытые держатся до ответа, снятые не идут,
повторная подача и повторная доставка нового вопроса не создают."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import aktivnaya, kvit  # noqa: E402  (remlab_tmp.use, AD2_BEZ_SETI, путь к ad2)
from test_ad2_z110_priemka import tekst, vyd  # noqa: E402
import dostavka as dv  # noqa: E402
import store as s  # noqa: E402
import voprosy as vp  # noqa: E402


def sobytiya(akt, kind='ad2.vopros'):
    with s.tx(akt, True) as c:
        return [(subj, json.loads(det)) for subj, det in c.execute('SELECT subject, details FROM history WHERE kind=? ORDER BY seq', (kind,))]


def voprosy_v(r):
    return [x for x in tekst(r).splitlines() if x.startswith('❓')]


def test_razbor_formy():
    assert vp.razobrat('❓ 12 · красить дальше? — советую да') == (12, 'красить дальше?', 'да')
    assert vp.razobrat('❓ 12 · Z32 · красить дальше? — советую да') == (12, 'красить дальше?', 'да')           # прежняя запись: номер задачи убран
    assert vp.razobrat('❓ красить дальше? — советую да') == (None, 'красить дальше?', 'да')
    assert vp.razobrat('❓ 12 · красить Z32 дальше? — советую да') is None and vp.razobrat('❓ 12 · красить? — советую Z32') is None
    assert vp.razobrat('❓ 12 · красить дальше?') is None and vp.razobrat('') is None and vp.razobrat('красить — советую да') is None
    assert vp.stroka(12, 'красить дальше?', 'да') == '❓ 12 · красить дальше? — советую да'


def test_net_nomera_zadachi_u_vladeltsa(tmp_path):
    akt, dom = aktivnaya(tmp_path)
    r = vyd(akt, dom, tmp_path, '09:02', voprosy=['❓ 12 · Z1 · красить дальше? — советую да'])
    assert voprosy_v(r) == ['❓ 12 · красить дальше? — советую да']
    r2 = vyd(akt, dom, tmp_path, '09:17', voprosy=['❓ 13 · красить Z1 дальше? — советую да'])        # номер задачи в тексте — не по формату
    assert r2['vypusk'] is None                                                                      # прошлый выпуск не подтверждён — нового нет
    kvit(akt, r['vypusk'], '9101')
    r2 = vyd(akt, dom, tmp_path, '09:32', voprosy=['❓ 13 · красить Z1 дальше? — советую да'])
    assert voprosy_v(r2) == ['❓ 12 · красить дальше? — советую да'] and any('не по формату' in x and 'без номера задачи' in x for x in r2['direktoru'])


def test_otkrytyj_derzhitsya_do_otveta(tmp_path):
    akt, dom = aktivnaya(tmp_path)
    r = vyd(akt, dom, tmp_path, '09:02', voprosy=['❓ 5 · первое — советую да', '❓ 6 · второе — советую нет'])
    kvit(akt, r['vypusk'], '9102')
    r2 = vyd(akt, dom, tmp_path, '09:17')                                                           # директор вопросов не передал — открытые всё равно идут
    assert voprosy_v(r2) == ['❓ 5 · первое — советую да', '❓ 6 · второе — советую нет']
    assert [x[0] for x in sobytiya(akt)] == ['vopros-5', 'vopros-6']


def test_povtornaya_podacha_i_dostavka_ne_sozdayut_novogo(tmp_path):
    akt, dom = aktivnaya(tmp_path)
    q = ['❓ 5 · первое — советую да']
    r = vyd(akt, dom, tmp_path, '09:02', voprosy=q)
    assert vyd(akt, dom, tmp_path, '09:17', voprosy=q)['vypusk'] is None
    dv.ne_doshlo(akt, r['vypusk'], 'сообщение не дошло')                                              # сбой транспорта → тот же вопрос в новом выпуске
    r2 = vyd(akt, dom, tmp_path, '09:32', voprosy=q)
    assert voprosy_v(r2) == q and len(sobytiya(akt)) == 1
    kvit(akt, r2['vypusk'], '9103')
    r3 = vyd(akt, dom, tmp_path, '09:47', voprosy=['❓ 5 · первое — советую да', '❓ 9 · первое — советую да'])      # тот же вопрос под другим номером — не новый
    assert voprosy_v(r3) == q and len(sobytiya(akt)) == 1 and any('уже открыт под номером 5' in x for x in r3['direktoru'])


def test_tot_zhe_nomer_drugoj_tekst_nomer_prezhnij(tmp_path):
    akt, dom = aktivnaya(tmp_path)
    r = vyd(akt, dom, tmp_path, '09:02', voprosy=['❓ 5 · первое — советую да'])
    kvit(akt, r['vypusk'], '9104')
    r2 = vyd(akt, dom, tmp_path, '09:17', voprosy=['❓ 5 · первое, уточнённое — советую да'])
    assert voprosy_v(r2) == ['❓ 5 · первое, уточнённое — советую да']
    ev = sobytiya(akt)
    assert [(x[0], x[1].get('izmenen')) for x in ev] == [('vopros-5', False), ('vopros-5', True)] and any('текст изменён, номер прежний' in x for x in r2['direktoru'])


def test_bez_nomera_sleduyushchij_i_tot_zhe_tekst_prezhnij(tmp_path):
    akt, dom = aktivnaya(tmp_path)
    r = vyd(akt, dom, tmp_path, '09:02', voprosy=['❓ 7 · семь — советую да', '❓ новое — советую да'])
    assert voprosy_v(r) == ['❓ 7 · семь — советую да', '❓ 8 · новое — советую да'] and any('присвоен номер 8' in x for x in r['direktoru'])
    kvit(akt, r['vypusk'], '9105')
    r2 = vyd(akt, dom, tmp_path, '09:17', voprosy=['❓ новое — советую да', '❓ ещё — советую нет'])
    assert voprosy_v(r2) == ['❓ 7 · семь — советую да', '❓ 8 · новое — советую да', '❓ 9 · ещё — советую нет'] and len(sobytiya(akt)) == 3


def test_snyatyj_ne_idet_i_nomer_ne_vozvrashchaetsya(tmp_path):
    akt, dom = aktivnaya(tmp_path)
    r = vyd(akt, dom, tmp_path, '09:02', voprosy=['❓ 5 · первое — советую да', '❓ 6 · второе — советую нет'])
    kvit(akt, r['vypusk'], '9106')
    with pytest.raises(s.Conflict, match='основание'):
        dv.vopros_snyat(akt, 'dir-A', 5, '  ')
    with pytest.raises(s.Conflict, match='не открыт'):
        dv.vopros_snyat(akt, 'dir-A', 77, 'нет такого')
    with pytest.raises(s.Conflict, match='сессия'):
        dv.vopros_snyat(akt, 'dir-B', 5, 'чужая сессия')
    dv.vopros_snyat(akt, 'dir-A', 5, 'решено без владельца')
    with pytest.raises(s.Conflict, match='не открыт'):
        dv.vopros_snyat(akt, 'dir-A', 5, 'второй раз')
    r2 = vyd(akt, dom, tmp_path, '09:17', voprosy=['❓ 5 · первое — советую да'])                     # директор подал снова — не вернулся
    assert voprosy_v(r2) == ['❓ 6 · второе — советую нет'] and any('вопрос 5 уже закрыт владельцем или снят' in x for x in r2['direktoru'])
    kvit(akt, r2['vypusk'], '9107')
    r3 = vyd(akt, dom, tmp_path, '09:32', voprosy=['❓ новое — советую да'])
    assert '❓ 7 · новое — советую да' in voprosy_v(r3)                                               # номер 5 не переиспользован, нумерация идёт дальше
    assert [x[0] for x in sobytiya(akt, 'ad2.vopros_snyat')] == ['vopros-5']


def test_zakrytyj_vladeltsem_ne_idet(tmp_path):
    from test_ad2_dorabotka2 import COM, T, slovo, v
    akt, dom = aktivnaya(tmp_path)
    r = vyd(akt, dom, tmp_path, '09:02', voprosy=['❓ 5 · первое — советую да', '❓ 6 · второе — советую нет'])
    kvit(akt, r['vypusk'], '9108')
    with s.tx(akt) as c:
        m = slovo(c, COM, 4019, T(1))
        v._zapisat(c, m, 'otmena', 'clore', cel='vopros-5', osnovanie='владелец ответил на 5', sessiya='dir-A')
    r2 = vyd(akt, dom, tmp_path, '09:17', voprosy=['❓ 5 · первое — советую да'])
    assert voprosy_v(r2) == ['❓ 6 · второе — советую нет']
    kvit(akt, r2['vypusk'], '9109')
    r3 = vyd(akt, dom, tmp_path, '09:32', voprosy=['❓ новое — советую да'])
    assert '❓ 7 · новое — советую да' in voprosy_v(r3)                                               # закрытый номер тоже не переиспользуется


def test_net_vypuska_reestr_ne_menyaetsya(tmp_path):
    akt, dom = aktivnaya(tmp_path)
    r = vyd(akt, dom, tmp_path, '20:17', voprosy=['❓ 5 · первое — советую да'])                      # тихие часы
    assert r['vypusk'] is None and sobytiya(akt) == []


def test_v_soobshchenii_tri_novyh_ostalnye_v_plan(tmp_path):
    akt, dom = aktivnaya(tmp_path)
    r = vyd(akt, dom, tmp_path, '09:02', voprosy=[f'❓ {n} · вопрос {n} — советую да' for n in (9, 3, 7, 5)])
    assert voprosy_v(r) == [f'❓ {n} · вопрос {n} — советую да' for n in (5, 7, 9)]                    # слово директора 28.12: новые (большие номера) первыми
    assert '❓ 3 · вопрос 3 — советую да' in open(r['fayl_plan'], encoding='utf-8').read().replace('\\', '')
