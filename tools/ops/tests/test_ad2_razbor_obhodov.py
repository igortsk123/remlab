"""AD2 · разбор 4 прошлых выпусков и простоев рабочих (план советника 23.12, шаг 4): каждая находка — своя функция и свой тест; «4 одинаковых чистых выпуска — ошибок нет».
Режим `svodka_razbor` (resheniya.py): по умолчанию тень (владельцу текст прежний, строка идёт директору); `vkl` — строка в конце сводки. Запуск:
`python -m pytest tools/ops/tests/test_ad2_razbor_obhodov.py -q -p no:cacheprovider`."""
import json
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_napravleniya import NOW, sostav_dict  # noqa: E402
from test_ad2_napravleniya_vid import baza  # noqa: E402
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import rabochie as R  # noqa: E402
import razbor_obhodov as rz  # noqa: E402
import store as s  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402

REE = {'Z1': 10, 'Z2': 100, 'Z4': 0, 'Z5': 100}


def mn(m):
    return NOW + timedelta(minutes=m)


def V(m, reestr=None, tekst='', gotovye=(), pokazano=(), vid=None):
    return dict(id=vid or f'v{m}', at=mn(m), tekst=tekst, gotovye=set(gotovye), pokazano=list(pokazano), reestr=None if reestr is None else dict(reestr))


def chetyre(**kw):
    return [V(-90 + 30 * i, REE, **kw) for i in range(4)]


@pytest.fixture
def rab():
    c = sqlite3.connect(':memory:')
    c.executescript(R.SHEMA)
    c.execute('INSERT INTO shema VALUES(?)', (R.SHEMA_VERSIYA,))
    return c


def snim(rab, m0, m1, sost='zanyat', okno='r4', mashina='router', panel='%1', zad=None, zs=None, shag=1, sess='s1'):
    for m in range(m0, m1 + 1, shag):
        rab.execute('INSERT OR REPLACE INTO snimki VALUES(?,?,?,?,?,?,?,?,?)', (mn(m).isoformat(timespec='seconds'), mashina, panel, okno, sess, sost, zad, None, zs))


def sob(rab, m, z, vid='sha'):
    rab.execute('INSERT INTO sobytiya VALUES(?,?,?,?,?,?,?,?)', (f'k{m}{z}{vid}', mn(m).isoformat(timespec='seconds'), 'router', 's1', 'r4', z, vid, '1'))


# ── % упал ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_upal_nahodit_padenie_i_ne_trogaet_rost_i_propavshuyu():
    vyp = [V(-60, {'Z1': 92, 'Z2': 50, 'Z3': 10}), V(-30, {'Z1': 88, 'Z2': 60})]
    r = rz.nayti_upal(vyp)
    assert [x['kratko'] for x in r] == ['% Z1 упал 92→88 в 11:35'] and r[0]['vid'] == 'upal'                  # Z2 вырос, Z3 пропала из реестра — не падение


def test_upal_bez_reestra_v_vypuske_molchit_i_porjadok_tochnyj():
    assert rz.nayti_upal([V(-60, None), V(-30, {'Z1': 1})]) == [] and rz.nayti_upal([V(-30, {'Z1': 1})]) == []
    vyp = [V(-90, {'Z10': 50, 'Z9': 50}), V(-60, {'Z10': 40, 'Z9': 40}), V(-30, {'Z10': 30, 'Z9': 40})]
    assert [x['klyuch'].split('/')[0] for x in rz.nayti_upal(vyp)] == ['Z9', 'Z10', 'Z10']                      # Z9 упала один раз; Z10 — два; порядок по номеру, а не по строке


# ── направление не двигается ──────────────────────────────────────────────────────────────────────────────────────────────────────
def test_dvizhenie_idet_no_ne_dvigaetsya(rab):
    snim(rab, -80, -40, zad='Z1')                                                                              # 41 минута «в ходе» по задаче направления «Покраска»
    r = rz.nayti_dvizhenie(chetyre(), sostav_dict(), rab, NOW)
    assert [(x['vid'], x['klyuch']) for x in r] == [('ne_dvizhetsya', 'a'), ('nikto_ne_delaet', 'b')]
    assert r[0]['kratko'] == '«Покраска» 46% с 10:35: идёт, но не двигается' and r[1]['kratko'] == '«Диапазоны» 0% с 10:35: никто не делает'


def test_dvizhenie_poroga_okna_v_hodu(rab):
    snim(rab, -80, -67, zad='Z1')                                                                              # 14 минут — мало
    assert rz.nayti_dvizhenie(chetyre(), sostav_dict(), rab, NOW)[0]['vid'] == 'nikto_ne_delaet'
    snim(rab, -66, -66, zad='Z1')                                                                              # 15 — хватает
    assert rz.nayti_dvizhenie(chetyre(), sostav_dict(), rab, NOW)[0]['vid'] == 'ne_dvizhetsya'


def test_dvizhenie_ne_schitaet_chuzhie_okna_i_okna_ne_v_hodu(rab):
    snim(rab, -80, -40, zad='Z9')                                                                              # задача другого направления
    snim(rab, -80, -40, zad='Z1', sost='zhdyot', panel='%2')                                                   # окно задачи не в ходе
    assert rz.nayti_dvizhenie(chetyre(), sostav_dict(), rab, NOW)[0]['vid'] == 'nikto_ne_delaet'


def test_dvizhenie_molchit_kogda_procent_menyalsya_ili_100_ili_malo_vypuskov(rab):
    snim(rab, -80, -40, zad='Z1')
    vyp = chetyre()
    vyp[3]['reestr'] = {**REE, 'Z1': 11}
    assert [x['klyuch'] for x in rz.nayti_dvizhenie(vyp, sostav_dict(), rab, NOW)] == ['b']                  # «Покраска» сдвинулась, «Диапазоны» — нет
    vse = [V(-90 + 30 * i, {'Z1': 100, 'Z2': 100, 'Z4': 100, 'Z5': 100}) for i in range(4)]
    assert rz.nayti_dvizhenie(vse, sostav_dict(), rab, NOW) == []                                              # всё 100 — нечего двигать
    assert rz.nayti_dvizhenie(chetyre()[1:], sostav_dict(), rab, NOW) == []                                    # 3 выпуска — рано
    assert rz.nayti_dvizhenie(chetyre(), None, rab, NOW) == [] and rz.nayti_dvizhenie(chetyre(), sostav_dict(), None, NOW) == []
    sin = chetyre()
    sin[0]['reestr'] = None
    assert rz.nayti_dvizhenie(sin, sostav_dict(), rab, NOW) == []                                              # в одном выпуске нет реестра


def test_dvizhenie_ne_beret_prochee_i_pustye(rab):
    r = rz.nayti_dvizhenie(chetyre(), sostav_dict(), rab, NOW)
    assert [x['klyuch'] for x in r] == ['a', 'b']                                                              # «Админ» без этапов и скрытое «Готовое» (Z5 = 100) — мимо
    s40 = [V(-90 + 30 * i, {**REE, 'Z5': 40}) for i in range(4)]                                               # «Готовое» не дошло до 100 и стоит — всё равно мимо: это не направление работы
    assert [x['klyuch'] for x in rz.nayti_dvizhenie(s40, sostav_dict(), rab, NOW)] == ['a', 'b']


def test_dvizhenie_znachenie_zapomneno_s_nachala_vypuskov(rab):
    snim(rab, -130, -92, zad='Z1')                                                                             # 39 минут хода ДО первого из 4 выпусков не считаются
    assert rz.nayti_dvizhenie(chetyre(), sostav_dict(), rab, NOW)[0]['vid'] == 'nikto_ne_delaet'


# ── обещанный срок ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize('stroka,ozhid', [
    ('Z1 · сделаем сегодня 17:00', ('17:00', 'сегодня 17:00')),
    ('Z1 · готово завтра 09:30', ('09:30', 'завтра 09:30')),
    ('Z1 · через 30 мин будет', ('12:05', 'через 30 мин')),
    ('Z1 · через 2 ч будет', ('13:35', 'через 2 ч')),
    ('Z1 · к вечеру будет', ('18:00', 'к вечеру')),
    ('1. Покраска — 46% · ориентир 24.12 18:00', ('18:00', '24.12 18:00')),
    ('Z1 · готово 5 минут назад', None),
    ('Z1 · 88% · идёт', None)])
def test_srok_v_stroke(stroka, ozhid):
    r = rz.srok_v_stroke(stroka, mn(-30))
    assert (r and (rz.hhmm(r[0]), r[1])) == ozhid


def test_srok_zavtra_eto_sleduyushchij_den_a_segodnya_tot_zhe():
    assert rz.srok_v_stroke('готово завтра 09:30', mn(-30))[0].date() == (NOW + timedelta(days=1)).date()
    assert rz.srok_v_stroke('готово сегодня 09:30', mn(-30))[0].date() == NOW.date()


def test_srok_den_po_londonu_i_dolgota_cherez():
    r = rz.srok_v_stroke('сегодня 17:00', datetime(2026, 7, 1, 20, 0, tzinfo=timezone.utc))                   # летом Лондон = UTC+1: 20:00 UTC = 21:00, «сегодня 17:00» — 16:00 UTC
    assert r[0] == datetime(2026, 7, 1, 16, 0, tzinfo=timezone.utc)
    assert rz.srok_v_stroke('через 30 мин', mn(0))[0] == mn(30) and rz.srok_v_stroke('через 3 ч', mn(0))[0] == mn(180)


def test_obeshchanie_proshlo_a_zadacha_ne_gotova():
    vyp = [V(-60, REE, 'Z1 · покрасить · 10% · сегодня 11:00'), V(-30, REE, 'Z1 · покрасить · 10% · сегодня 11:00')]
    r = rz.nayti_obeshchaniya(vyp, sostav_dict(), {'Z1': 88}, NOW)
    assert [x['kratko'] for x in r] == ['срок «сегодня 11:00» из выпуска 11:05 прошёл: Z1 88%']                  # один раз, по самому раннему выпуску


def test_obeshchanie_ne_proshlo_ili_gotovo_ili_net_zadachi():
    t = 'Z1 · покрасить · сегодня 17:00'
    assert rz.nayti_obeshchaniya([V(-30, REE, t)], sostav_dict(), {'Z1': 50}, NOW) == []                      # срок впереди
    assert rz.nayti_obeshchaniya([V(-30, REE, 'Z1 · покрасить · сегодня 11:00')], sostav_dict(), {'Z1': 100}, NOW) == []     # готова
    assert rz.nayti_obeshchaniya([V(-30, REE, 'Z99 · чужое · сегодня 11:00')], sostav_dict(), {'Z1': 50}, NOW) == []         # задача не в реестре
    assert rz.nayti_obeshchaniya([V(-30, REE, 'просто сегодня 11:00')], sostav_dict(), {'Z1': 50}, NOW) == []                # к чему срок — не понять


def test_obeshchanie_orientir_napravleniya_iz_shaga_3():
    t = '2. Диапазоны — 0% · ориентир сегодня 11:00 · принято 0 из 1'
    r = rz.nayti_obeshchaniya([V(-30, REE, t)], sostav_dict(), {'Z4': 30}, NOW)
    assert [x['kratko'] for x in r] == ['срок «сегодня 11:00» из выпуска 11:35 прошёл: «Диапазоны» 30%']
    assert rz.nayti_obeshchaniya([V(-30, REE, t)], sostav_dict(), {'Z4': 100}, NOW) == []                      # направление закончено
    assert rz.nayti_obeshchaniya([V(-30, REE, t.replace('Диапазоны', 'Чужое'))], sostav_dict(), {'Z4': 30}, NOW) == []     # название не из состава
    assert rz.nayti_obeshchaniya([V(-30, REE, '3. Готовое — 0% · ориентир сегодня 11:00')], sostav_dict(), {'Z5': 0}, NOW) == []   # скрытое «прочее» не ищем


# ── ложное «стоит» ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
TEKST = '• Z1 · покрасить — стоит 21 ч'


def test_lozhnoe_stoit_sobytie_okno_i_reestr(rab):
    sob(rab, -50, 'Z1')                                                                                       # событие рабочего за час до выпуска (−30)
    r = rz.nayti_lozhnoe_stoit([V(-30, REE, TEKST)], rab)
    assert [x['kratko'] for x in r] == ['ложное «стоит» по Z1 в 11:35: в тот час был ход'] and 'событие рабочего' in r[0]['podrobno']
    rab.execute('DELETE FROM sobytiya')
    snim(rab, -40, -40, zad='Z1')
    assert 'окно в ходе' in rz.nayti_lozhnoe_stoit([V(-30, REE, TEKST)], rab)[0]['podrobno']
    rab.execute('DELETE FROM snimki')
    vyp = [V(-60, {'Z1': 10}), V(-30, {'Z1': 15}, TEKST)]
    assert 'изменился % в реестре' in rz.nayti_lozhnoe_stoit(vyp, rab)[0]['podrobno']


def test_lozhnoe_stoit_nastojaschee_i_granicy_chasa(rab):
    assert rz.nayti_lozhnoe_stoit([V(-30, REE, TEKST)], rab) == []                                            # хода не было — «стоит» честное
    sob(rab, -95, 'Z1')                                                                                       # больше часа до выпуска
    sob(rab, -20, 'Z1')                                                                                       # после выпуска
    sob(rab, -50, 'Z2')                                                                                       # чужая задача
    snim(rab, -50, -35, zad='Z1', sost='zhdyot')                                                              # окно задачи не в ходе
    assert rz.nayti_lozhnoe_stoit([V(-30, REE, TEKST)], rab) == []
    assert rz.nayti_lozhnoe_stoit([V(-60, {'Z1': 10}), V(-30, {'Z1': 10}, TEKST)], rab) == []                 # % не менялся
    assert rz.nayti_lozhnoe_stoit([V(-30, REE, TEKST)], None) == []                                           # нет данных рабочих — не гадаем


def test_lozhnoe_stoit_odno_na_zadachu_po_pozdnemu_vypusku(rab):
    sob(rab, -80, 'Z1')
    sob(rab, -40, 'Z1')
    r = rz.nayti_lozhnoe_stoit([V(-70, REE, TEKST), V(-30, REE, TEKST)], rab)
    assert [x['kratko'] for x in r] == ['ложное «стоит» по Z1 в 11:35: в тот час был ход']


# ── повтор «готового» ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_povtor_gotovogo_tolko_pri_vkl_i_posle_pokaza():
    a, b = V(-60, gotovye={'Z2', 'Z7'}, pokazano=['Z2', 'Z7']), V(-30, gotovye={'Z2', 'Z9'}, pokazano=[])
    r = rz.nayti_povtor([a, b], True)
    assert [x['kratko'] for x in r] == ['готовое повторено в двух выпусках подряд (11:35): Z2']
    assert rz.nayti_povtor([a, b], False) == []                                                               # режим не включён — повтор ожидаем
    assert rz.nayti_povtor([V(-60, gotovye={'Z2'}), b], True) == []                                           # прошлый выпуск ничего не «показывал» — режима тогда не было
    assert rz.nayti_povtor([a, V(-30, gotovye={'Z9'})], True) == []


# ── слово владельца без закрытия ──────────────────────────────────────────────────────────────────────────────────────────────────
def test_slovo_bez_zakrytiya_starshe_10_minut_k_vypusku(rab):
    ins = lambda sid, m, z=None: rab.execute('INSERT INTO slova VALUES(?,?,?,?,?,?)', ('common', 'bot', sid, mn(m).isoformat(timespec='seconds'), 1, z))  # noqa: E731
    ins('a', -50)                       # к выпуску −30 было 20 мин — находка
    ins('b', -35)                       # 5 мин — рано
    ins('c', -50, 7)                    # закрыто
    ins('d', -800)                      # старше 12 ч
    r = rz.nayti_slova([V(-30)], rab)
    assert [x['kratko'] for x in r] == ['слово владельца 11:15 без ответа к выпуску 11:35 (20 мин)'] and r[0]['klyuch'] == 'bot/a'
    r = rz.nayti_slova([V(-30), V(0)], rab)
    assert [x['kratko'] for x in r] == ['слово владельца 11:15 без ответа к выпуску 11:35 (20 мин)',
                                        'слово владельца 11:30 без ответа к выпуску 12:05 (35 мин)']              # «b» — к выпуску 0 уже 35 мин; «a» не дважды
    assert rz.nayti_slova([V(-30)], None) == []


# ── простои ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_prostoi_15_minut_i_prichiny(rab):
    snim(rab, -40, -20, sost='dialog', okno='r4', panel='%4')                                                  # 20 мин диалог, закончился 20 мин назад
    snim(rab, -30, -16, sost='zhdyot', zs=mn(-30).isoformat(), okno='r5', panel='%5')                          # 14 мин с вопросом — мало
    snim(rab, -29, -10, sost='zhdyot', zs=mn(-29).isoformat(), okno='r6', panel='%6')                          # ждёт ❓, закончился 10 мин назад
    snim(rab, -25, 0, sost='pusto', okno='r7', panel='%7')                                                     # без задачи, идёт
    snim(rab, -20, -4, sost='limit', okno='r8', panel='%8', mashina='common')
    r = rz.prostoi(rab, NOW)
    assert [(x['okno'], x['prichina'], x['minut'], x['idet']) for x in r] == [
        ('r7', 'bez_zadachi', 25, True), ('r4', 'dialog', 20, False), ('r6', 'vopros', 19, False), ('r8', 'limit', 16, False)]
    assert r[3]['mashina'] == 'common' and rz.hhmm(r[1]['s_']) == '11:25'


def test_prostoi_zhdyot_bez_voprosa_eto_bez_zadachi_a_s_voprosom_vopros(rab):
    snim(rab, -30, -10, sost='zhdyot', okno='r4', panel='%4')
    snim(rab, -30, -10, sost='zhdyot', zs=mn(-30).isoformat(), okno='r5', panel='%5')
    assert {x['okno']: x['prichina'] for x in rz.prostoi(rab, NOW)} == {'r4': 'bez_zadachi', 'r5': 'vopros'}


def test_prostoi_hod_i_razryvy_rvut_epizod(rab):
    snim(rab, -40, -28, sost='zhdyot', okno='r4')                                                              # 13 мин
    snim(rab, -27, -27, sost='zanyat', okno='r4')                                                              # ход рвёт
    snim(rab, -26, -14, sost='zhdyot', okno='r4')                                                              # ещё 13 — вместе не считаются
    snim(rab, -40, -28, sost='zhdyot', okno='r5', panel='%5')
    snim(rab, -16, -4, sost='zhdyot', okno='r5', panel='%5')                                                   # разрыв снимков 12 мин > 10 — машина не видна
    snim(rab, -40, -20, sost='zhdyot', okno='r6', panel='%6')
    snim(rab, -19, -19, sost='ne_vidno', okno='r6', panel='%6')                                                # «не видно» — не знаем, не простой
    snim(rab, -18, -2, sost='zhdyot', okno='r6', panel='%6')
    assert [(x['okno'], x['minut']) for x in rz.prostoi(rab, NOW)] == [('r6', 20), ('r6', 16)]                 # r6: два эпизода по обе стороны «не видно»


def test_prostoi_davnie_i_dlinnye_poluchayut_polnuyu_dlitelnost(rab):
    snim(rab, -300, -120, sost='dialog', okno='r4')                                                            # закончился два часа назад — не в списке
    snim(rab, -170, 0, sost='dialog', okno='r5', panel='%5')                                                   # 170 мин, началось раньше окна часа — длительность целиком
    r = rz.prostoi(rab, NOW)
    assert [(x['okno'], x['minut']) for x in r] == [('r5', 170)]
    snim(rab, -400, 0, sost='dialog', okno='r6', panel='%6')                                                   # глубже 6 ч не смотрим: 400 минут видны как 360
    assert [(x['okno'], x['minut']) for x in rz.prostoi(rab, NOW)] == [('r6', 360), ('r5', 170)]


def test_prostoi_odno_okno_dva_raznyh_okna_na_raznyh_mashinah_ne_slivayutsya(rab):
    snim(rab, -30, -10, sost='dialog', okno='рабочий 2', panel='%1', mashina='router')
    snim(rab, -30, -10, sost='dialog', okno='рабочий 2', panel='%1', mashina='common')
    assert sorted(x['mashina'] for x in rz.prostoi(rab, NOW)) == ['common', 'router']


# ── записанные директором ошибки ───────────────────────────────────────────────────────────────────────────────────────────────────
def test_oshibki_direktora_za_vremya_vypuskov(tmp_path):
    f = tmp_path / 'o.tsv'
    f.write_text('\n'.join([mn(-100).isoformat() + '\tпростой\tдавно', mn(-60).isoformat() + '\tпростой\tрабочий 4 стоял 30 мин', 'мусор', 'плохое время\tx\ty',
                            mn(-10).strftime('%Y-%m-%dT%H:%MZ') + '\tнеточно владельцу\tформулировка', mn(10).isoformat() + '\tпростой\tбудущее', mn(-5).isoformat() + '\tодин']) + '\n', encoding='utf-8')
    r = rz.oshibki_direktora(str(f), mn(-90), NOW)
    assert [(rz.hhmm(x['ts']), x['vid'], x['tekst']) for x in r] == [('11:05', 'простой', 'рабочий 4 стоял 30 мин'), ('11:55', 'неточно владельцу', 'формулировка'), ('12:00', 'один', '')]
    assert rz.oshibki_direktora(str(tmp_path / 'net.tsv'), mn(-90), NOW) == []


# ── выпуски из базы ───────────────────────────────────────────────────────────────────────────────────────────────────────────────
def vypusk(db, m, tekst='*Статус*\nZ1 · покрасить \\- ждёт', reestr=None, sostoyanie='confirmed', poluchatel='tg-test/1', gotovye=(), pokazano=(), snapshot=None):
    slot = mn(m).strftime('%Y-%m-%dT%H:%M:00+00:00')
    rid = f'remlab-p070/{slot}/h{m}'
    with s.tx(db) as c:
        c.execute('DROP TRIGGER IF EXISTS delivery_create')                                                    # тестовая копия базы: «подтверждён» без прохода через отправку
        if reestr is not None:
            c.execute("INSERT OR REPLACE INTO cycles(id, profile, slot_utc, state, snapshot) VALUES(?, 'remlab-p070', ?, 'done', ?)", (f'remlab-p070/{slot}', slot, json.dumps({'reestr': reestr})))
        c.execute("INSERT INTO reports(id, snapshot, recipient, text, digest, created) VALUES(?,?,?,?,?,?)",
                  (rid, snapshot or json.dumps([['a', 4, 'x', 1], 100, {'at': mn(m).isoformat(), 'gotovye': list(gotovye), 'pokazano': list(pokazano)}]), poluchatel, tekst, f'd{m}',
                   mn(m).strftime('%Y-%m-%d %H:%M:%S')))
        c.execute('INSERT INTO deliveries(id, report, state, receipt) VALUES(?,?,?,?)', (f'dl{m}', rid, sostoyanie, f'r{m}' if sostoyanie == 'confirmed' else None))
    return rid


def test_vypuski_iz_bazy_posledniye_chetyre_hronologicheski(tmp_path, monkeypatch):
    db = baza(tmp_path, monkeypatch, sostav_dict())
    for m in (-300, -240, -210, -180, -150, -120):
        vypusk(db, m, reestr={'Z1': 50 + m // -30})
    vypusk(db, -100, sostoyanie='queued')                                                                      # не подтверждён — владелец не получил
    vypusk(db, -90, poluchatel='другой/1')
    vypusk(db, -80, reestr=None, gotovye=['Z2', 'Z3'], pokazano=['Z2'])
    with s.tx(db, True) as c:
        v = rz.vypuski_iz_bazy(c, 4, 'tg-test/1')
        vse = rz.vypuski_iz_bazy(c, 20)
    assert [x['id'].split('/')[-1] for x in v] == ['h-180', 'h-150', 'h-120', 'h-80'] and [rz.hhmm(x['at']) for x in v] == ['09:05', '09:35', '10:05', '10:45']
    assert [x['reestr'] for x in v] == [{'Z1': 56}, {'Z1': 55}, {'Z1': 54}, None]                              # % — из цикла того же слота; нет цикла — None
    assert v[3]['gotovye'] == {'Z2', 'Z3'} and v[3]['pokazano'] == ['Z2'] and v[0]['tekst'] == '*Статус*\nZ1 · покрасить - ждёт'      # экранирование MarkdownV2 снято
    assert 'h-100' not in [x['id'].split('/')[-1] for x in vse] and 'h-90' in [x['id'].split('/')[-1] for x in vse]


def test_vypuski_iz_bazy_isporchennyj_snimok_ne_roniaet(tmp_path, monkeypatch):
    db = baza(tmp_path, monkeypatch, sostav_dict())
    vypusk(db, -30, snapshot='не json')
    vypusk(db, -20, snapshot='[1, 2]')                                                                         # json, но не наш вид
    with s.tx(db, True) as c:
        v = rz.vypuski_iz_bazy(c, 4)
    assert [rz.hhmm(x['at']) for x in v] == ['11:35', '11:45'] and all(x['gotovye'] == set() for x in v)       # время — из created, когда в снимке его нет


# ── собрано вместе и строка ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def bez_nahodok(rab):
    return dict(vypuskov=4, oshibki=[], prostoi=[], direktor=[], rabochie_est=True, ne_vidno=[])


def test_chetyre_odinakovyh_chistyh_vypuska_oshibok_net(tmp_path, monkeypatch, rab):
    db = baza(tmp_path, monkeypatch, sostav_dict())
    for m in (-90, -60, -30, 0):
        vypusk(db, m, reestr={'Z1': 10, 'Z2': 100, 'Z4': 0, 'Z5': 100}, tekst='Статус\nZ1 · покрасить · 10% · идёт')
    snim(rab, -90, 0, zad='Z1')                                                                                # окно работает всё время; «Диапазоны» стоят на 0 % — но это «никто не делает»
    with s.tx(db, True) as c:
        r = rz.razbor(c, rab, mn(1), sost=None, put_oshibok=str(tmp_path / 'net.tsv'), poluchatel='tg-test/1')
    assert (r['vypuskov'], r['oshibki'], r['prostoi'], r['direktor'], r['ne_vidno']) == (4, [], [], [], [])
    assert rz.stroki(r) == ['Разбор 4 обходов: ошибок и простоев нет']


def test_razbor_sobiraet_vse_i_stroka_po_obrazcu(tmp_path, monkeypatch, rab):
    db = baza(tmp_path, monkeypatch, sostav_dict())
    for m, p in ((-90, 92), (-60, 92), (-30, 88), (0, 88)):
        vypusk(db, m, reestr={'Z1': p, 'Z2': 100, 'Z4': 0, 'Z5': 100})
    snim(rab, -20, 0, sost='dialog', okno='р4', panel='%4')
    snim(rab, -14, 0, sost='limit', okno='р6', panel='%6')
    with s.tx(db, True) as c:
        r = rz.razbor(c, rab, mn(1), sost=None, put_oshibok=str(tmp_path / 'net.tsv'), poluchatel='tg-test/1')
    assert rz.stroki(r) == ['Разбор 4 обходов: ошибок 1 (% Z1 упал 92→88 в 11:35), простои: р4 20 мин — ждёт диалог']                 # р6 — 14 мин, порога 15 не достиг


def test_stroka_kratko_ostalnoe_v_esho_i_podrobno():
    o = [rz.nahodka('upal', str(i), f'находка {i}') for i in range(4)]
    p = [dict(okno=f'р{i}', mashina='router', prichina='dialog', minut=20 + i, idet=bool(i % 2), s_=mn(-30)) for i in range(5)]
    d = [dict(ts=mn(-10), vid='простой', tekst='рабочий 4 стоял')]
    r = dict(vypuskov=4, oshibki=o, prostoi=p, direktor=d, rabochie_est=True, ne_vidno=[])
    assert rz.stroki(r) == ['Разбор 4 обходов: ошибок 4 (находка 0; находка 1 … ещё 2), простои: р0 20 мин — ждал диалог, р1 21 мин — ждёт диалог, '
                            'р2 22 мин — ждал диалог … ещё 2, директор записал ошибок: 1']
    L = rz.stroki(r, True)
    assert L[0] == 'Разбор 4 обходов:' and L[1:5] == [f'• находка {i}' for i in range(4)] and L[5] == '• простой: р0 (router) 20 мин с 11:35 — ждал диалог'
    assert L[-1] == '• директор записал в 11:55 (простой): рабочий 4 стоял' and len(L) == 1 + 4 + 5 + 1


def test_stroka_chestno_o_netu_dannyh_i_malo_vypuskov():
    r = dict(bez_nahodok(None), rabochie_est=False, ne_vidno=['upal: KeyError'])
    assert rz.stroki(r) == ['Разбор 4 обходов: ошибок и простоев нет (рабочих не видно — простои не проверены)']
    L = rz.stroki(r, True)
    assert L[0] == 'Разбор 4 обходов: ошибок и простоев нет' and '• не прочиталось: upal: KeyError' in L and '• рабочих не видно — простои и «стоит» не проверены' in L
    assert rz.stroki(dict(r, vypuskov=1)) == [] and rz.stroki(dict(r, vypuskov=0), True) == []
    assert rz.stroki(dict(bez_nahodok(None), vypuskov=2))[0].startswith('Разбор 2 обходов:')


def test_odna_proverka_ne_srivaet_ostalnye(tmp_path, monkeypatch, rab):
    db = baza(tmp_path, monkeypatch, sostav_dict())
    for m, p in ((-60, 92), (-30, 88)):
        vypusk(db, m, reestr={'Z1': p})

    def lomaetsya(*a, **k):
        raise KeyError('x')
    monkeypatch.setattr(rz, 'nayti_dvizhenie', lomaetsya)
    snim(rab, -30, 0, sost='dialog')
    with s.tx(db, True) as c:
        r = rz.razbor(c, rab, mn(1), put_oshibok=str(tmp_path / 'net.tsv'))
    assert r['ne_vidno'] == ['dvizhenie: KeyError'] and [x['vid'] for x in r['oshibki']] == ['upal'] and len(r['prostoi']) == 1


# ── в сводке ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def svodka(db, tmp_path, rezhim, shablon=True, napr='ten', gotovoe='off', proch=None):
    (tmp_path / 'rezhimy.json').write_text(json.dumps({'svodka_razbor': rezhim, 'svodka_napravleniya': napr}) if rezhim else json.dumps({'svodka_napravleniya': napr}), encoding='utf-8')
    with s.tx(db, True) as c:
        return sv.kratkaya_iz_bazy(c, mn(1), md=False, shablon=shablon, poluchatel='tg-test/1', gotovoe=gotovoe, proch=proch)


def podgotovit(tmp_path, monkeypatch, rab_est=True, versiya=None):
    db = baza(tmp_path, monkeypatch, sostav_dict())
    monkeypatch.setenv('AD2_OSHIBKI_DIREKTORA', str(tmp_path / 'net.tsv'))
    for i, (m, p) in enumerate(((-90, 92), (-60, 92), (-30, 88), (0, 88))):
        vypusk(db, m, reestr={'Z1': p, 'Z2': 100, 'Z4': 5 * i, 'Z5': 100})                                      # Z4 растёт — «Диапазоны» не «стоят»; Z1 падает один раз
    if rab_est:
        c = sqlite3.connect(str(tmp_path / 'rabochie.sqlite'))
        c.executescript(R.SHEMA)
        c.execute('INSERT INTO shema VALUES(?)', (versiya or R.SHEMA_VERSIYA,))
        snim(c, -20, 0, sost='dialog', okno='р4', panel='%4')
        c.commit()
        c.close()
    return db


STROKA = 'Разбор 4 обходов: ошибок 1 (% Z1 упал 92→88 в 11:35), простои: р4 20 мин — ждёт диалог'


@pytest.mark.parametrize('napr', ['ten', 'vkl'])
def test_v_svodke_vkl_stroka_v_konce_a_ten_i_off_vladeltsu_nichego(tmp_path, monkeypatch, napr):
    db = podgotovit(tmp_path, monkeypatch)
    t_ten = svodka(db, tmp_path, 'ten', napr=napr)
    assert not any('Разбор' in x for x in t_ten)
    assert svodka(db, tmp_path, None, napr=napr) == t_ten                                                     # по умолчанию — тень
    assert svodka(db, tmp_path, 'off', napr=napr) == t_ten
    t = svodka(db, tmp_path, 'vkl', napr=napr)
    assert t[-1] == STROKA and t[-2] == '' and t[:-2] == t_ten                                               # прежний текст не тронут, строка — в самом конце
    assert len(t) <= sv.MAKS_STROK_SHABLON and sum(len(x) + 1 for x in t) <= sv.MAKS_ZNAKOV_SHABLON


def test_v_svodke_ten_stroka_idet_direktoru(tmp_path, monkeypatch):
    db = podgotovit(tmp_path, monkeypatch)
    proch = {}
    svodka(db, tmp_path, 'ten', proch=proch)
    assert [x for x in proch['direktoru'] if 'svodka_razbor' in x] == ['тень svodka_razbor: ' + STROKA]
    proch = {}
    svodka(db, tmp_path, 'vkl', proch=proch)
    assert not [x for x in proch['direktoru'] if 'svodka_razbor' in x]                                       # включено — владелец увидит сам
    proch = {}
    svodka(db, tmp_path, 'off', proch=proch)
    assert not [x for x in proch['direktoru'] if 'svodka_razbor' in x]
    proch = {}
    svodka(db, tmp_path, 'ten', shablon='plan', proch=proch)
    assert not [x for x in proch['direktoru'] if 'svodka_razbor' in x]                                       # для /plan тень не дублируется (dostavka.vydat зовёт его с proch={})


def test_v_plan_stroki_po_nahodkam(tmp_path, monkeypatch):
    db = podgotovit(tmp_path, monkeypatch)
    t = svodka(db, tmp_path, 'vkl', shablon='plan')
    i = t.index('Разбор 4 обходов:')
    assert t[i + 1] == '• % Z1 упал 92→88 между выпусками 11:05 и 11:35: проверить, переоценка это или ошибка' and t[i + 2].startswith('• простой: р4 (router) 20 мин с 11:45 — ждёт диалог')
    assert 'Разбор 4 обходов:' not in '\n'.join(svodka(db, tmp_path, 'off', shablon='plan'))


def test_v_svodke_bez_faila_rabochih_chestnaya_pometka(tmp_path, monkeypatch):
    db = podgotovit(tmp_path, monkeypatch, rab_est=False)
    assert svodka(db, tmp_path, 'vkl', napr='vkl')[-1] == 'Разбор 4 обходов: ошибок 1 (% Z1 упал 92→88 в 11:35) (рабочих не видно — простои не проверены)'


def test_v_svodke_razbor_ne_srivaet_vypusk(tmp_path, monkeypatch):
    db = podgotovit(tmp_path, monkeypatch)
    bez = svodka(db, tmp_path, 'off')
    assert svodka(db, tmp_path, 'vkl')[-1] == STROKA
    monkeypatch.setattr(rz, 'razbor', lambda *a, **k: 1 / 0)
    assert svodka(db, tmp_path, 'vkl') == bez                                                                  # сломался разбор — сводка прежняя, без строки


def test_v_svodke_chuzhaya_versiya_shemy_rabochih_ne_chitaetsya(tmp_path, monkeypatch):
    db = podgotovit(tmp_path, monkeypatch, versiya=R.SHEMA_VERSIYA + 1)
    assert svodka(db, tmp_path, 'vkl', napr='vkl')[-1] == 'Разбор 4 обходов: ошибок 1 (% Z1 упал 92→88 в 11:35) (рабочих не видно — простои не проверены)'


def test_v_svodke_fajl_rabochih_otkryvaetsya_tolko_na_chtenie(tmp_path, monkeypatch):
    db = podgotovit(tmp_path, monkeypatch)
    otkryto = []
    nast = sqlite3.connect

    def shpion(*a, **k):
        otkryto.append(a[0])
        return nast(*a, **k)
    monkeypatch.setattr(rz.sqlite3, 'connect', shpion)
    assert svodka(db, tmp_path, 'vkl')[-1] == STROKA
    f = [x for x in otkryto if 'rabochie' in str(x)]
    assert f and all('mode=ro' in x for x in f)


def test_v_svodke_razbor_poluchaet_reestr_sostava_i_rezhim_gotovogo(tmp_path, monkeypatch):
    db = podgotovit(tmp_path, monkeypatch)
    pered = []
    nast = rz.dlya_svodki

    def shpion(*a, **k):
        pered.append(k)
        return nast(*a, **k)
    monkeypatch.setattr(rz, 'dlya_svodki', shpion)
    svodka(db, tmp_path, 'vkl', gotovoe='vkl')
    svodka(db, tmp_path, 'vkl', gotovoe='off')
    assert [k['gotovoe_vkl'] for k in pered] == [True, False] and pered[0]['poluchatel'] == 'tg-test/1'
    assert pered[0]['reestr'] and all(isinstance(p, int) for p in pered[0]['reestr'].values()) and 'Z1' in pered[0]['reestr']


def test_razbor_s_odnim_vypuskom_nichego_ne_nahodit(tmp_path, monkeypatch, rab):
    db = baza(tmp_path, monkeypatch, sostav_dict())
    vypusk(db, -30, reestr=REE)
    rab.execute('INSERT INTO slova(mashina, bot, id, msg_ts, msg_off, zakryt_off) VALUES(?,?,?,?,?,NULL)', ('router', 'bot', 'a', mn(-100).isoformat(), 1))
    tsv = tmp_path / 'o.tsv'
    tsv.write_text(mn(-20).strftime('%Y-%m-%dT%H:%M:%SZ') + '\tправило\tтекст\n', encoding='utf-8')
    with s.tx(db, True) as c:
        r = rz.razbor(c, rab, mn(1), put_oshibok=str(tsv), poluchatel='tg-test/1')
    assert r['vypuskov'] == 1 and r['oshibki'] == [] and r['direktor'] == [] and rz.stroki(r) == []             # одного выпуска мало: ни слов, ни файла ошибок


def test_hvost_razbora_schitaetsya_v_predel_i_szhimaet_vid(tmp_path, monkeypatch):
    monkeypatch.setenv('AD2_REZHIMY', str(tmp_path / 'net.json'))
    import resheniya
    import svodka_shablon as shb
    from test_ad2_napravleniya_vid import gotov
    d = sostav_dict()
    g, rows = gotov(d)
    n0 = len(shb.po_napravleniyam([], g, d, rows, None, NOW, None, False))
    out = ['x'] * (sv.MAKS_STROK_SHABLON - n0)                                                                # полный вид направлений — ровно до предела
    bez = shb.po_napravleniyam(out, g, d, rows, None, NOW, None, False)
    assert len(bez) == n0 and len(out + bez) == sv.MAKS_STROK_SHABLON
    hv = ['Разбор 4 обходов: ошибок и простоев нет']
    s_ = shb.po_napravleniyam(out, g, d, rows, None, NOW, None, False, hvost=hv)
    assert s_[-2:] == [''] + hv and len(out + s_) <= sv.MAKS_STROK_SHABLON and len(s_) < n0 + 2        # строка разбора считается в предел: направления сжались
    assert resheniya.PUNKTY['svodka_razbor'] and resheniya.rezhimy()['svodka_razbor'] == 'ten'                # режим зарегистрирован, по умолчанию тень


def test_dlya_svodki_none_pri_oshibke():
    assert rz.dlya_svodki(None, mn(0), None) is None


def test_rezhim_razbora_po_umolchaniyu_ten_i_nevernoe_znachenie(tmp_path, monkeypatch):
    monkeypatch.setenv('AD2_REZHIMY', str(tmp_path / 'r.json'))
    assert sv.rezhim_razbora() == 'ten'
    (tmp_path / 'r.json').write_text(json.dumps({'svodka_razbor': 'vkl'}), encoding='utf-8')
    assert sv.rezhim_razbora() == 'vkl'
    (tmp_path / 'r.json').write_text(json.dumps({'svodka_razbor': 'ерунда'}), encoding='utf-8')
    assert sv.rezhim_razbora() == 'ten'
    import resheniya
    monkeypatch.setattr(resheniya, 'rezhimy', lambda: 1 / 0)
    assert sv.rezhim_razbora() == 'off'                                                                       # режим не прочитался — владельцу ничего


def test_komanda_razbor_pechataet_stroku(tmp_path, monkeypatch, capsys):
    db = podgotovit(tmp_path, monkeypatch)
    assert rz.main([str(db), '--seychas', mn(1).isoformat(), '--oshibki', str(tmp_path / 'net.tsv')]) == 0
    assert capsys.readouterr().out.strip() == STROKA
    assert rz.main([str(db), '--seychas', mn(1).isoformat(), '--oshibki', str(tmp_path / 'net.tsv'), '--podrobno']) == 0
    assert capsys.readouterr().out.startswith('Разбор 4 обходов:\n• % Z1 упал')
    assert rz.main([str(db), '--seychas', mn(1).isoformat(), '--oshibki', str(tmp_path / 'net.tsv'), '--json']) == 0
    assert json.loads(capsys.readouterr().out)['vypuskov'] == 4
