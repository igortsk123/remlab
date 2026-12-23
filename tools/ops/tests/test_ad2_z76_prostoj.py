"""Z76 (23.12, владелец TG 4717–4722: «простой рабочих должен решать ИИ-директор»; круг 4 Astra): дыры ночи 22→23.12.
А — окно ждёт ввода без вопроса (отчёт сдан / остановлен директором «до утра») → строка директору 30/60/120/240 мин, «остановлен» — метка, не заглушка;
Б — «ждёт директора» 5/15/30/60/180 мин, дальше раз в 3 ч; В — «без вызова git commit» 3/6/12/24 ч; Г — фоновая команда — не простой, но не дольше 3 ч;
Д — строки порогов не глушатся текстом, «нет номера Z» — раз в сутки; доставка строк сторожа, которые таймер израсходовал раньше обхода."""
import json
import os
import sys
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_z76_rabochie import at, aktivnaya, ek, okno, otvet, rezh, zap  # noqa: E402,F401
import rabochie as R  # noqa: E402
import rabochie_uzel as U  # noqa: E402


def z2(now, brif_min=600, otvet_min=None, vopros=False, **metki):
    """Запись окна: бриф Z76 за brif_min минут, директор написал тогда же, рабочий ответил otvet_min минут назад."""
    iso = lambda mn: (now - timedelta(minutes=mn)).isoformat()  # noqa: E731
    z = zap(poruch=[(iso(brif_min), 'brif', 'Z76', [])], vvod_ts=iso(brif_min), otvet_ts=iso(otvet_min) if otvet_min is not None else None,
            otvet_vopros=vopros if otvet_min is not None else None)
    z.update(metki)
    return z


def idut(tmp_path, start, shag_min, kol, okna_fn, rabochie=None):
    """Снимки каждые shag_min минут; okna_fn(now) → окна. Возвращает [(now, stroki)]."""
    f = rabochie or str(tmp_path / 'r.sqlite')
    out = []
    for i in range(kol):
        now = start + timedelta(minutes=i * shag_min)
        r = R.obhod(str(tmp_path / 'a.sqlite'), now, otvety={'router': otvet(okna_fn(now))}, rabochie=f, povtor_min=60)
        out.append((now, r['stroki']))
    return out


def test_korotkij_hod_mezhdu_snimkami_nachinaet_novyj_prostoj(tmp_path, rezh):
    """Рабочий ответил (ход короче минуты, снимок «в ходе» не попал) — простой считается с ответа, а не с начала непрерывного «ждёт ввода» (повтор ночи: router рабочий 2, 422 мин)."""
    rezh('vkl')
    start = at('12:00')
    f = str(tmp_path / 'r.sqlite')

    def shag(mn, otvet_min):
        now = start + timedelta(minutes=mn)
        o = otvet([okno('%5', 'рабочий 2', status='idle', sessiya='s5', zapis=z2(now, otvet_min=otvet_min, vopros=False))])
        return R.obhod(str(tmp_path / 'a.sqlite'), now, otvety={'router': o}, rabochie=f, povtor_min=60)['stroki']

    assert [x for x in shag(0, 50) if 'простаивает 50 мин' in x]                                  # первый взгляд — с ответа
    assert not [x for x in shag(60, 10) if 'простаивает' in x]                                   # ответил 10 мин назад: новый простой, порогов ещё нет
    st = [x for x in shag(85, 35) if 'простаивает' in x]                                         # 35 мин с ответа, не 85
    assert len(st) == 1 and 'простаивает 35 мин' in st[0] and st[0].endswith('порог 30 мин')


def test_porogi_eskalaciya():
    assert R.porogi(4, (5, 15, 30, 60, 180), 180) == []
    assert R.porogi(16, (5, 15, 30, 60, 180), 180) == [5, 15]
    assert R.porogi(400, (5, 15, 30, 60, 180), 180) == [5, 15, 30, 60, 180, 360]


def test_prostoj_otchet_sdan_stroka_na_kazhdyj_porog(tmp_path, rezh):
    rezh('vkl')
    start = at('12:00')
    res = idut(tmp_path, start, 10, 52, lambda now: [okno('%5', 'рабочий 2', status='idle', sessiya='s5', zapis=z2(now, otvet_min=(now - start).total_seconds() / 60 + 10))])
    stroki = [(now.strftime('%H:%M'), x) for now, ss in res for x in ss if 'простаивает' in x]
    assert [(t, x.split(' — ')[-1]) for t, x in stroki] == [('12:20', 'порог 30 мин'), ('12:50', 'порог 60 мин'), ('13:50', 'порог 120 мин'), ('15:50', 'порог 240 мин'),
                                                           ('19:50', 'порог 480 мин')]
    assert 'Z76' in stroki[0][1] and 'вопроса нет' in stroki[0][1] and 'остановлен' not in stroki[0][1]


def test_prostoj_ostanovlen_direktorom_stroka_s_metkoj(tmp_path, rezh):
    rezh('vkl')
    start = at('12:00')
    iso = lambda mn: (start - timedelta(minutes=mn)).isoformat()  # noqa: E731
    res = idut(tmp_path, start, 10, 8, lambda now: [okno('%5', 'рабочий 2', status='idle', sessiya='s5',
                                                         zapis=z2(now, otvet_min=60 + (now - start).total_seconds() / 60, vvod_ts=iso(90), stop_ts=iso(70)))])
    st = [x for _, ss in res for x in ss if 'простаивает' in x]
    assert st and all('остановлен директором' in x and 'решить, пора ли' in x for x in st)       # стоп — метка; строка всё равно есть


def test_prostoj_net_zadachi_svoboden_i_ne_spam(tmp_path, rezh):
    rezh('vkl')
    start = at('12:00')
    res = idut(tmp_path, start, 10, 12, lambda now: [okno('%5', 'рабочий 2', status='idle', sessiya='s5', zapis=zap(otvet_ts=(start - timedelta(minutes=50)).isoformat(), otvet_vopros=False))])
    st = [x for _, ss in res for x in ss if 'простаивает' in x]
    assert all(x.startswith('router · рабочий 2 простаивает') for x in st)
    assert any('задачи нет — свободен' in x for x in st) and len(st) == 3                    # 30 (первый взгляд на 50-й минуте), 60 и 120 — не каждая минута


def test_prostoj_ne_pishet_pri_voprose_i_kogda_zanyat(tmp_path, rezh):
    rezh('vkl')
    start = at('12:00')
    res = idut(tmp_path, start, 10, 10, lambda now: [okno('%5', 'рабочий 2', status='idle', sessiya='s5', zapis=z2(now, otvet_min=40, vopros=True)),
                                                    okno('%6', 'рабочий 3', status='busy', sessiya='s6', ekran=ek(esc=True), zapis=z2(now, brif_min=10))])
    assert not [x for _, ss in res for x in ss if 'простаивает' in x]                           # с вопросом — это «ждёт директора»; занят — работает


def test_fon_ne_prostoj_no_ne_dolshe_treh_chasov(tmp_path, rezh):
    rezh('vkl')
    start = at('12:00')
    fon = (start - timedelta(minutes=20)).isoformat()
    res = idut(tmp_path, start, 30, 14, lambda now: [okno('%5', 'рабочий 2', status='idle', sessiya='s5', zapis=z2(now, otvet_min=(now - start).total_seconds() / 60 + 20, fon_ts=fon))])
    pervaya = next(now for now, ss in res if any('простаивает' in x for x in ss))
    assert pervaya >= start + timedelta(minutes=160)                                         # пока фон не дольше 3 ч — не простой; потом строка


def test_fon_konec_vozvrashchaet_prostoj(tmp_path, rezh):
    rezh('vkl')
    start = at('12:00')
    res = idut(tmp_path, start, 10, 8, lambda now: [okno('%5', 'рабочий 2', status='idle', sessiya='s5',
                                                         zapis=z2(now, otvet_min=(now - start).total_seconds() / 60 + 40, fon_ts=(start - timedelta(minutes=60)).isoformat(),
                                                                  fon_konec_ts=(start - timedelta(minutes=45)).isoformat()))])
    assert any('простаивает' in x for _, ss in res for x in ss)


def test_bez_kommita_spravka(tmp_path, rezh):
    rezh('vkl')
    start = at('12:00')
    res = idut(tmp_path, start, 60, 6, lambda now: [okno('%5', 'рабочий 2', status='busy', sessiya='s5', ekran=ek(esc=True), zapis=z2(now, brif_min=200 + (now - start).total_seconds() / 60))])
    st = [x for _, ss in res for x in ss if 'git commit' in x]
    assert len(st) == 2 and 'с выдачи задачи' in st[0] and st[0].startswith('router · рабочий 2 (Z76): 3 ч') and ': 6 ч' in st[1]
    res = idut(tmp_path, start + timedelta(days=2), 60, 3, lambda now: [okno('%5', 'рабочий 2', status='busy', sessiya='s5', ekran=ek(esc=True),
                                                                              zapis=z2(now, brif_min=600, kommit_ts=(now - timedelta(minutes=30)).isoformat()))],
                rabochie=str(tmp_path / 'r2.sqlite'))
    assert not [x for _, ss in res for x in ss if 'git commit' in x]                            # свежий коммит — справки нет


def test_rabochij_zhdyot_eskalaciya_posle_pereryva_odna_stroka(tmp_path, rezh):
    rezh('vkl')
    start = at('12:00')
    res = idut(tmp_path, start, 5, 5, lambda now: [okno('%5', 'рабочий 2', status='idle', sessiya='s5', zapis=z2(now, otvet_min=(now - start).total_seconds() / 60 + 3, vopros=True))])
    assert [x.split(' — ')[-1] for _, ss in res for x in ss if 'ждёт директора' in x] == ['порог 5 мин', 'порог 15 мин']
    later = idut(tmp_path, start + timedelta(minutes=200), 5, 1, lambda now: [okno('%5', 'рабочий 2', status='idle', sessiya='s5', zapis=z2(now, otvet_min=203, vopros=True))])
    assert [x.split(' — ')[-1] for _, ss in later for x in ss if 'ждёт директора' in x] == ['порог 180 мин']      # 30/60 пропущены — не сыплются разом


def test_pervyj_otkrytyj_vopros_ne_sdvigaetsya(tmp_path):
    c = R.otkryt(str(tmp_path / 'r.sqlite'))
    c.execute("INSERT INTO sessii(mashina, sessiya, vvod_ts, otvet_ts, otvet_vopros) VALUES('router','s5','2026-12-23T10:00:00','2026-12-23T11:30:00',1)")
    assert R.zhdyot_s(c, 'router', 's5', 'zhdyot', 'T', ('zhdyot', '2026-12-23T11:00:00')) == '2026-12-23T11:00:00'     # прежний открытый вопрос — время первого
    assert R.zhdyot_s(c, 'router', 's5', 'zhdyot', 'T', None) == '2026-12-23T11:30:00'
    assert R.zhdyot_s(c, 'router', 's5', 'zhdyot', 'T', ('zhdyot', '2026-12-23T09:00:00')) == '2026-12-23T11:30:00'     # до ввода директора — был другой вопрос


def test_dostavka_strok_storozha(tmp_path, rezh):
    rezh('vkl')
    f = tmp_path / 'r.sqlite'
    now = at('12:00')
    (tmp_path / 'storozh.jsonl').write_text(json.dumps(dict(ts=now.isoformat(timespec='seconds'), stroki=['router · r4 ждёт директора 5 мин — порог 5 мин'])) + '\n' +
                                           json.dumps(dict(ts=(now - timedelta(days=2)).isoformat(timespec='seconds'), stroki=['старая'])) + '\n', encoding='utf-8')
    o = otvet([okno('%5', 'рабочий 2', status='busy', sessiya='s5', ekran=ek(esc=True), zapis=z2(now, brif_min=10))])
    r1 = R.obhod(str(tmp_path / 'a.sqlite'), now, otvety={'router': o}, rabochie=str(f), dostavit=True)['stroki']
    assert r1 == ['router · r4 ждёт директора 5 мин — порог 5 мин · записано сторожем 12:00']       # старше суток — не отдаётся
    assert R.obhod(str(tmp_path / 'a.sqlite'), now + timedelta(minutes=1), otvety={'router': o}, rabochie=str(f), dostavit=True)['stroki'] == []   # курсор — второй раз нет


def test_uzel_stop_tolko_v_nachale_slova_direktora():
    assert U.STOP.search('до утра — стоп, не трать лимит') and U.STOP.search('Свободен: новой задачи нет')
    assert not U.STOP.search('вот отчёт: тесты зелёные, коммит сделан')
