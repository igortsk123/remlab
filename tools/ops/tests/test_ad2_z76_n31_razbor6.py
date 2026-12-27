"""Z76-n31 · разбор обходов (svodka_razbor) — по 6 направлениям владельца, а не по старым d1–d6 состава проекта.
Было: «Модели и конвейер к6 99 % … никто не делает», «Этажи и фото комнат» — названия и состав из sostav-proekta.json; блок «по 6» в выпуске говорил другое.
Стало: при napravleniya6=vkl разбор берёт те же названия (шапка glavnye-zadachi.txt) и те же задачи (9-е поле реестра `napr`), % — той же функцией n6.pct, что строка «N. Название — X%».
Запуск: `python -m pytest tools/ops/tests/test_ad2_z76_n31_razbor6.py -q -p no:cacheprovider`."""
import json
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_napravleniya import NOW  # noqa: E402
from test_ad2_napravleniya6 import ШЕСТЬ, baza6  # noqa: E402
from test_ad2_razbor_obhodov import V, mn, rab, snim, vypusk  # noqa: E402,F401  — rab: фикстура файла рабочих в памяти
import nablyudeniya as nab  # noqa: E402
import napravleniya6 as n6  # noqa: E402
import razbor_obhodov as rz  # noqa: E402
import rabochie as R  # noqa: E402
import store as s  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402

STARYE = ('Покраска к6', 'Фото комнат в 3D', 'AI-директор', 'API партнёров', 'Азуре', 'Кнопка выкладки', '/try надёжность')


def zad(i, pr, napr=''):
    return dict(id=f'Z{i}', pr=pr, napr=napr, sut=f'суть {i}', chto=f'что {i}')


# 2 «покраска моделей»: Z1 (10 %), Z2 (30 %); 5 «новый try»: Z3 (0 %); Z4 — без направления; Z5 — закрытая без направления
ZZ = [zad(1, 10, '2'), zad(2, 30, '2'), zad(3, 0, '5'), zad(4, 20, ''), zad(5, 100, '')]
REE = {z['id']: z['pr'] for z in ZZ}


def chetyre(reestr=None):
    return [V(-90 + 30 * i, reestr or REE) for i in range(4)]


# ── 1. состав разбора = «по 6» выпуска ──────────────────────────────────────────────────────────────────────────────────────────
def test_sost_po_6_nazvaniya_iz_shapki_zadachi_po_polyu_napr_pct_toj_zhe_funkciej():
    sost = rz.sost_po_6(ШЕСТЬ, ZZ)
    assert [(x['id'], x['nazvanie']) for x in sost['napravleniya']] == [(f'n{n}', nazv) for n, nazv in ШЕСТЬ]            # шесть, в порядке шапки, названия — оттуда
    po = {x['id']: x for x in sost['napravleniya']}
    assert [e['z'] for e in po['n2']['etapy']] == ['Z1', 'Z2'] and [e['z'] for e in po['n5']['etapy']] == ['Z3']
    assert po['n1']['etapy'] == [] and not any('Z4' in str(x['etapy']) or 'Z5' in str(x['etapy']) for x in sost['napravleniya'])   # без направления — ни в одном из шести
    assert po['n2']['pct'](REE) == n6.pct([z for z in ZZ if z['id'] in ('Z1', 'Z2')]) == 20                             # (10 + 30) / 2 — формула блока «по 6»
    assert po['n2']['pct']({'Z1': 100}) == 50 and po['n2']['pct']({}) == 0                                              # нет задачи в реестре того выпуска — 0, выше 100 не бывает
    assert po['n2']['pct']({'Z1': 250, 'Z2': 100}) == 100


# ── 2. находки: название из шапки, задачи по полю napr ─────────────────────────────────────────────────────────────────────────
def test_nikto_ne_delaet_nazyvaet_napravlenie_iz_shapki_a_ne_staroe(rab):
    r = rz.nayti_dvizhenie(chetyre(), rz.sost_po_6(ШЕСТЬ, ZZ), rab, NOW)
    assert [(x['vid'], x['klyuch']) for x in r] == [('nikto_ne_delaet', 'n2'), ('nikto_ne_delaet', 'n5')]
    assert r[0]['kratko'] == '«покраска моделей» 20% с 10:35: никто не делает' and r[1]['kratko'] == '«новый try» 0% с 10:35: никто не делает'
    assert not any(st in x['kratko'] + x['podrobno'] for x in r for st in STARYE)


def test_idet_no_ne_dvigaetsya_tolko_po_zadacham_napravleniya_iz_pola_napr(rab):
    snim(rab, -80, -40, zad='Z1')                                                                                       # 41 мин хода по задаче направления 2
    snim(rab, -80, -40, zad='Z4', okno='r5', panel='%5')                                                                # Z4 без направления — никого не «оживляет»
    r = rz.nayti_dvizhenie(chetyre(), rz.sost_po_6(ШЕСТЬ, ZZ), rab, NOW)
    assert [(x['vid'], x['klyuch']) for x in r] == [('ne_dvizhetsya', 'n2'), ('nikto_ne_delaet', 'n5')]
    assert r[0]['kratko'] == '«покраска моделей» 20% с 10:35: идёт, но не двигается'
    zz2 = [dict(z, napr='5' if z['id'] == 'Z1' else z['napr']) for z in ZZ]                                             # Z1 переложили в направление 5 — ход ушёл вместе с ней
    r2 = {x['klyuch']: x['vid'] for x in rz.nayti_dvizhenie(chetyre(), rz.sost_po_6(ШЕСТЬ, zz2), rab, NOW)}
    assert r2 == {'n2': 'nikto_ne_delaet', 'n5': 'ne_dvizhetsya'}


def test_naznachen_seychas_znachit_idet_a_ne_nikto_ne_delaet(rab):
    """Окно algor, которое снимки не опознали по Z, но которое журнал/ведомость назначили на задачу направления (rabochie.dlya_svodki()['naznach']): не «никто не делает».
    Порча: naznach не учитывается — красный."""
    sost = rz.sost_po_6(ШЕСТЬ, ZZ)
    r = rz.nayti_dvizhenie(chetyre(), sost, rab, NOW, naznach={'Z2': {'algor': 1}, 'Z9': {'router': 1}})
    assert [(x['vid'], x['klyuch']) for x in r] == [('ne_dvizhetsya', 'n2'), ('nikto_ne_delaet', 'n5')]                  # Z9 — чужая, направление 5 по-прежнему никто
    assert 'сейчас назначены: algor' in r[0]['podrobno'] and 'router' not in r[0]['podrobno']
    assert rz.nayti_dvizhenie(chetyre(), sost, rab, NOW, naznach={})[0]['vid'] == 'nikto_ne_delaet'


def test_obeshchanie_po_strokam_vypuska_po_6(rab):
    tekst = '1. ИИ директор\nДелаем: что 9.\n2. покраска моделей — 20% · принято 0 из 2, ориентир сегодня 11:00\n'
    vyp = [V(-90, REE, tekst=tekst)] + chetyre()[1:]
    r = rz.nayti_obeshchaniya(vyp, rz.sost_po_6(ШЕСТЬ, ZZ), REE, NOW)
    assert [(x['vid'], x['klyuch']) for x in r] == [('obeshchanie', 'n2')] and '«покраска моделей» 20%' in r[0]['kratko']


# ── 3. razbor() целиком: 6 направлений, а без napr6 — как раньше ─────────────────────────────────────────────────────────────────
def test_razbor_s_napr6_i_bez(tmp_path, monkeypatch, rab):
    from test_ad2_napravleniya import sostav_dict
    from test_ad2_napravleniya_vid import baza
    db = baza(tmp_path, monkeypatch, sostav_dict())
    ree = {'Z1': 10, 'Z2': 100, 'Z4': 0, 'Z5': 100}
    for m in (-90, -60, -30, 0):
        vypusk(db, m, reestr=ree)
    monkeypatch.setenv('AD2_OSHIBKI_DIREKTORA', str(tmp_path / 'net.tsv'))
    zz = [zad(1, 10, '2'), zad(2, 100, '2'), zad(4, 0, '5')]
    with s.tx(db, True) as c:
        novoe = rz.razbor(c, rab, mn(1), sost=sostav_dict(), reestr=ree, napr6=ШЕСТЬ, zz=zz)
        staroe = rz.razbor(c, rab, mn(1), sost=sostav_dict(), reestr=ree)
        pustoe = rz.razbor(c, rab, mn(1), sost=sostav_dict(), reestr=ree, napr6=ШЕСТЬ, zz=None)                         # napr6 без zz — не 6 направлений, а прежние
    assert sorted(x['kratko'].split('»')[0] for x in novoe['oshibki']) == ['«новый try', '«покраска моделей'] and not novoe['ne_vidno']
    assert sorted(x['klyuch'] for x in staroe['oshibki']) == ['a', 'b'] and any('«Покраска»' in x['kratko'] for x in staroe['oshibki'])     # прежнее поведение — названия состава
    assert [x['klyuch'] for x in pustoe['oshibki']] == ['a', 'b']


def test_razbor_slomannaya_raskladka_ne_srivaet_ostalnoe(tmp_path, monkeypatch, rab):
    from test_ad2_napravleniya import sostav_dict
    from test_ad2_napravleniya_vid import baza
    db = baza(tmp_path, monkeypatch, sostav_dict())
    for m in (-90, 0):
        vypusk(db, m, reestr={'Z1': 50 + m // -30})
    monkeypatch.setenv('AD2_OSHIBKI_DIREKTORA', str(tmp_path / 'net.tsv'))
    with s.tx(db, True) as c:
        r = rz.razbor(c, rab, mn(1), sost=sostav_dict(), napr6=ШЕСТЬ, zz=[{}])                                              # в задаче нет pr — раскладка падает
    assert r['ne_vidno'] == ['napravleniya6: KeyError'] and r['vypuskov'] == 2                                            # причина названа, остальные проверки работают


# ── 4. сквозь выпуск: тот же % и те же названия, что в блоке «по 6» ──────────────────────────────────────────────────────────────
def stend(tmp_path, monkeypatch, napr6='vkl', rab_zadacha='Z54'):
    """baza6 (шапка из 6 направлений, 9-е поле), четыре подтверждённых выпуска с % реестра = нынешним, файл рабочих рядом (окно в ходе по rab_zadacha)."""
    db = baza6(tmp_path, monkeypatch, rezhim=napr6, dop_rezhimy={'svodka_razbor': 'vkl', 'workers_v2': 'ten'})
    monkeypatch.setenv('AD2_OSHIBKI_DIREKTORA', str(tmp_path / 'net.tsv'))
    with s.tx(db, True) as c:
        ree = {z: int(f[3]) for z, f, _ in nab.zadachi(c)[1]}
    for m in (-90, -60, -30, 0):
        vypusk(db, m, reestr=ree)
    f = sqlite3.connect(str(tmp_path / 'rabochie.sqlite'))
    f.executescript(R.SHEMA)
    f.execute('INSERT INTO shema VALUES(?)', (R.SHEMA_VERSIYA,))
    if rab_zadacha:
        snim(f, -80, -40, zad=rab_zadacha)
    f.commit()
    f.close()
    return db


def vypusk_tekst(db, shablon):
    with s.tx(db, True) as c:
        return sv.kratkaya_iz_bazy(c, mn(1), md=False, shablon=shablon, poluchatel='tg-test/1')


def test_v_vypuske_razbor_po_6_te_zhe_nazvaniya_i_tot_zhe_procent(tmp_path, monkeypatch):
    """Блок «по 6» (/plan): «2. покраска моделей — X% · принято …»; строка разбора по тому же направлению — ««покраска моделей» X% …» с тем же X. Старых названий состава нет.
    Порча: razbor_obhodov берёт sost из sostav-проекта (napr6 не передаётся из svodka_iz_bazy) — красный."""
    db = stend(tmp_path, monkeypatch)
    plan = vypusk_tekst(db, 'plan')
    blok = next(x for x in plan if x.startswith('2. покраска моделей — '))
    x = blok.split(' — ')[1].split('%')[0]
    nahodki = [t for t in plan if t.startswith('• «')]
    assert f'• «покраска моделей» {x}% во всех 4 выпусках с 10:35; окна по её задачам в ходе 41 мин' in nahodki, (blok, nahodki)    # окно Z54 (направление 2) → «идёт, но не двигается»
    assert {t.split('»')[0] for t in nahodki} <= {'• «' + nazv for _, nazv in ШЕСТЬ}
    assert not any(st in t for t in nahodki for st in STARYE)
    korotko = vypusk_tekst(db, True)
    stroka = korotko[-1]
    assert stroka.startswith('Разбор 4 обходов: ошибок ') and 'Модели и конвейер' not in stroka and 'Этажи' not in stroka and not any(st in stroka for st in STARYE)
    assert '«покраска моделей»' in stroka or '«ИИ директор»' in stroka                                                      # названия — из шапки


def test_v_vypuske_bez_napravleniya6_razbor_po_staromu(tmp_path, monkeypatch):
    """napravleniya6 не vkl (ten) — прежнее поведение: направления состава проекта, никаких «покраска моделей»."""
    db = stend(tmp_path, monkeypatch, napr6='ten')
    plan = vypusk_tekst(db, 'plan')
    nahodki = [t for t in plan if t.startswith('• «')]
    assert nahodki and not any('покраска моделей' in t or '«ИИ директор»' in t for t in nahodki)                           # названия d1–d6 (sostav9) — прежние
    assert any('«Покраска к6»' in t for t in nahodki)


def test_dlya_svodki_peredayot_napr6_i_naznach(tmp_path, monkeypatch):
    """Проводка svodka_iz_bazy → razbor.dlya_svodki: napr6, zz и naznach доходят (порча — зовётся без них)."""
    db = stend(tmp_path, monkeypatch, rab_zadacha=None)
    vidno = {}
    nast = rz.dlya_svodki

    def podmena(c, now, sost, **kw):
        vidno.update(kw)
        return nast(c, now, sost, **kw)
    monkeypatch.setattr(rz, 'dlya_svodki', podmena)
    vypusk_tekst(db, 'plan')
    assert [n for n, _ in vidno['napr6']] == [n for n, _ in ШЕСТЬ] and {z['id'] for z in vidno['zz']} >= {'Z54', 'Z60'} and 'naznach' in vidno
    assert all(z['napr'] == '2' for z in vidno['zz'] if z['id'] in ('Z54', 'Z60'))


def test_cli_razbor_po_6_pri_vkl(tmp_path, monkeypatch, capsys):
    db = stend(tmp_path, monkeypatch, rab_zadacha='Z54')
    monkeypatch.setattr(sys, 'argv', ['razbor_obhodov'])
    rz.main([str(db), '--seychas', mn(1).isoformat(), '--rabochie', str(tmp_path / 'rabochie.sqlite'), '--oshibki', str(tmp_path / 'net.tsv'), '--podrobno'])
    vyvod = capsys.readouterr().out
    assert '«покраска моделей»' in vyvod and not any(st in vyvod for st in STARYE), vyvod
    monkeypatch.setenv('AD2_REZHIMY', str(tmp_path / 'rezhimy.json'))
    (tmp_path / 'rezhimy.json').write_text(json.dumps({'napravleniya6': 'ten'}), encoding='utf-8')
    rz.main([str(db), '--seychas', mn(1).isoformat(), '--rabochie', str(tmp_path / 'rabochie.sqlite'), '--oshibki', str(tmp_path / 'net.tsv'), '--podrobno'])
    assert 'покраска моделей' not in capsys.readouterr().out                                                              # не vkl — по-старому
    assert rz.napr6_iz_bazy(sqlite3.connect(':memory:')) == (None, None)                                                   # база без данных — не падает


# ── 5. по совету a4 (Z76-n31): % направления — round от дробного среднего; naznach доходит до результата razbor() ─────────────────────────────────────────────────
ZZ_DROB = [zad(1, 80, '2'), zad(2, 80, '2'), zad(3, 79, '2')]                                                           # среднее (80 + 80 + 79) / 3 = 79,67
REE_DROB = {z['id']: z['pr'] for z in ZZ_DROB}


def test_pct_napravleniya_okruglyaetsya_a_ne_otbrasyvaetsya_srednee_79_67_to_80():
    """Среднее % задач направления — round, не int: 79,67 → 80 (int дал бы 79 и строка выпуска разошлась бы с разбором на единицу).
    Порча: n6.pct считает int(...) — красный."""
    assert n6.pct(ZZ_DROB) == 80 and n6.pct([zad(1, 1), zad(2, 0), zad(3, 0)]) == 0                                    # 0,33 → 0 (вниз тоже честно)
    assert n6.blok(2, 'покраска моделей', ZZ_DROB, podrobno=True)[0][0].startswith('2. покраска моделей — 80% ')       # строка блока «по 6»
    assert rz.sost_po_6(ШЕСТЬ, ZZ_DROB)['napravleniya'][1]['pct'](REE_DROB) == 80                                      # тот же % в разборе обходов


def test_razbor_pokazyvaet_tot_zhe_okruglyonnyj_procent_v_nahodke(tmp_path, monkeypatch, rab):
    from test_ad2_napravleniya import sostav_dict
    from test_ad2_napravleniya_vid import baza
    db = baza(tmp_path, monkeypatch, sostav_dict())
    for m in (-90, -60, -30, 0):
        vypusk(db, m, reestr=REE_DROB)
    monkeypatch.setenv('AD2_OSHIBKI_DIREKTORA', str(tmp_path / 'net.tsv'))
    with s.tx(db, True) as c:
        r = rz.razbor(c, rab, mn(1), sost=sostav_dict(), reestr=REE_DROB, napr6=ШЕСТЬ, zz=ZZ_DROB)
    assert [x['kratko'].split(' с ')[0] for x in r['oshibki']] == ['«покраска моделей» 80%'], r['oshibki']              # не 79%


def test_razbor_naznach_dohodit_do_rezultata_seychas_naznacheny_idet(tmp_path, monkeypatch, rab):
    """razbor(…, naznach=…) → находка по направлению: «идёт, но не двигается» и «сейчас назначены: algor», а без naznach — «никто не делает».
    Порча: razbor не передаёт naznach в nayti_dvizhenie (или передаёт None) — красный."""
    from test_ad2_napravleniya import sostav_dict
    from test_ad2_napravleniya_vid import baza
    db = baza(tmp_path, monkeypatch, sostav_dict())
    for m in (-90, -60, -30, 0):
        vypusk(db, m, reestr=REE)
    monkeypatch.setenv('AD2_OSHIBKI_DIREKTORA', str(tmp_path / 'net.tsv'))
    with s.tx(db, True) as c:
        bez = rz.razbor(c, rab, mn(1), sost=sostav_dict(), reestr=REE, napr6=ШЕСТЬ, zz=ZZ)
        so = rz.razbor(c, rab, mn(1), sost=sostav_dict(), reestr=REE, napr6=ШЕСТЬ, zz=ZZ, naznach={'Z2': {'algor': 1}, 'Z9': {'router': 1}})
    assert {x['klyuch']: x['vid'] for x in bez['oshibki']} == {'n2': 'nikto_ne_delaet', 'n5': 'nikto_ne_delaet'}
    assert {x['klyuch']: x['vid'] for x in so['oshibki']} == {'n2': 'ne_dvizhetsya', 'n5': 'nikto_ne_delaet'}               # Z9 — чужая: n5 по-прежнему никто
    n2 = next(x for x in so['oshibki'] if x['klyuch'] == 'n2')
    assert 'идёт, но не двигается' in n2['kratko'] and 'сейчас назначены: algor' in n2['podrobno'] and 'router' not in n2['podrobno']
    assert any('сейчас назначены: algor' in l for l in rz.stroki(so, podrobno=True))                                    # и в строках для директора / /plan
