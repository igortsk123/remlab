"""AD2 · направления владельца (план советника 23.12 «AD2 по направлениям», шаг 2; napravleniya.py + поля состава в sostav.py).
Проверяем: веса и сумма 100 как были, новые необязательные поля (цель, ориентир, главная, «прочее», «задач нет»); % по ходу — средняя % задач с весами, «принято N из M» отдельно,
общая готовность — по принятым как раньше; ориентир: «прошёл», «по темпу не успеваем», «по темпу — к ЧЧ:ММ»; команда `orientir` пишет файл и не портит его; вывод `napravleniya.md` из файла.
Запуск: `python -m pytest tools/ops/tests/test_ad2_napravleniya.py -q -p no:cacheprovider`."""
import json
import os
import stat
import sys
from datetime import datetime, timedelta, timezone

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_import import srez  # noqa: E402  (remlab_tmp.use и путь к ad2 — там)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import import_tekushchee as imp  # noqa: E402
import napravleniya as ng  # noqa: E402
import sostav as sg  # noqa: E402
import store as s  # noqa: E402

NOW = datetime(2026, 12, 23, 12, 5, tzinfo=timezone.utc)        # зимой Лондон = UTC
KEM = {'kem': 'директор', 'kogda': '2026-12-22', 'tg': '5846'}


def sostav_dict():
    return {'utverzhdeno': KEM, 'prinyato_po': 'priyomka', 'napravleniya': [
        {'id': 'a', 'nazvanie': 'Покраска', 'cel': 'модели как фото товара', 'etapy': [
            {'z': 'Z1', 'chto': 'покрасить сотню', 'ves': 30}, {'z': 'Z2', 'chto': 'вторая сотня', 'ves': 20}]},
        {'id': 'b', 'nazvanie': 'Диапазоны', 'cel': 'без журнала нельзя', 'etapy': [{'z': 'Z4', 'chto': 'диапазон без журнала', 'ves': 20}]},
        {'id': 'c', 'nazvanie': 'Админ', 'cel': 'вы видите IP', 'etapy': [], 'net_zadach': 'план ещё пишется'},
        {'id': 'p', 'nazvanie': 'Готовое', 'prochee': True, 'etapy': [{'z': 'Z5', 'chto': 'старое', 'ves': 30}]}]}


def zz(**pr):
    return [dict(id=z, pr=p, razdel='', kto='', chto=f'что делаем {z}') for z, p in {'Z1': 10, 'Z2': 100, 'Z4': 0, 'Z5': 100, **pr}.items()]


def razobrat(d):
    return sg.razobrat(json.dumps(d, ensure_ascii=False))


# ── состав: правила остались, новые поля проверяются ──────────────────────────────────────────────────────────────────────────────
def test_pravila_vesov_ne_izmenilis_i_novye_polya_prinyaty():
    razobrat(sostav_dict())
    d = sostav_dict()
    d['napravleniya'][0]['etapy'][0]['ves'] = 31
    with pytest.raises(sg.Oshibka, match='сумма весов 101'):
        razobrat(d)
    d = sostav_dict()
    d['napravleniya'][2].pop('net_zadach')
    with pytest.raises(sg.Oshibka, match='нет этапов'):
        razobrat(d)                                                # пустое направление — только с причиной


@pytest.mark.parametrize('izmenit,zhdyom', [
    (lambda n: n.update(cel=''), 'цель'),
    (lambda n: n.update(prochee='да'), 'prochee'),
    (lambda n: n.update(net_zadach=' '), 'net_zadach'),
    (lambda n: n.update(glavnaya='Z4'), 'glavnaya'),
    (lambda n: n.update(orientir={'kogda': '24.12 18:00', 'kem': 'д', 'postavil': '2026-12-23 12:05'}), 'kogda'),
    (lambda n: n.update(orientir={'kogda': '2026-12-24 18:00', 'kem': '', 'postavil': '2026-12-23 12:05'}), 'orientir'),
    (lambda n: n.update(orientir='завтра'), 'orientir'),
])
def test_plohie_novye_polya_otkaz(izmenit, zhdyom):
    d = sostav_dict()
    izmenit(d['napravleniya'][0])
    with pytest.raises(sg.Oshibka, match=zhdyom):
        razobrat(d)


def test_horoshij_orientir_i_glavnaya_prinyaty():
    d = sostav_dict()
    d['napravleniya'][0].update(glavnaya='Z2', orientir={'kogda': '2026-12-24 18:00', 'kem': 'директор', 'postavil': '2026-12-23 12:05'})
    razobrat(d)


# ── % по ходу и «принято N из M» ─────────────────────────────────────────────────────────────────────────────────────────────────
def test_pct_po_hodu_srednyaya_s_vesami_prinyataya_sto_net_v_reestre_nol():
    et = sostav_dict()['napravleniya'][0]['etapy']                 # Z1 вес 30, Z2 вес 20
    assert ng.pct_po_hodu(et, {'Z1': 10, 'Z2': 100}, {}) == 46
    assert ng.pct_po_hodu(et, {'Z1': 10, 'Z2': 100}, {'Z1': {}}) == 100                                    # принятая — 100, даже если в реестре 10
    assert ng.pct_po_hodu(et, {}, {}) == 0
    assert ng.pct_po_hodu(et, {'Z1': 250, 'Z2': -5}, {}) == 60                                             # мусор в реестре — в рамки 0…100
    assert ng.pct_po_hodu([], {}, {}) is None


def test_gotovnost_pct_hod_prinyato_n_i_obshchaya_po_prinyatym():
    g = sg.gotovnost(sostav_dict(), {'Z1': {}}, {'Z1', 'Z2', 'Z4', 'Z5'}, zz())
    a, b, c, p = g['napravleniya']
    assert a['pct_hod'] == 100 and (a['prinyato_n'], a['vsego_n']) == (1, 2) and a['cel'] == 'модели как фото товара'     # по ходу 100 %, принято 1 из 2
    assert b['pct_hod'] == 0 and (b['prinyato_n'], b['vsego_n']) == (0, 1)
    assert g['obshchaya'] == 30 and a['pct'] == 60                                                         # прежнее: принятый вес Z1 = 30 из 100; доля внутри направления 30/50
    assert c['pct_hod'] is None and c['vsego_n'] == 0 and c['pct'] == 0 and c['net_zadach'] == 'план ещё пишется'    # без задач — не деление на ноль
    assert p['prochee'] is True and a['prochee'] is False


def test_gotovnost_bez_reestra_pct_hod_net_i_vne_sostava_ne_dayut_sto():
    assert sg.gotovnost(sostav_dict(), {}, set())['napravleniya'][0]['pct_hod'] is None
    d = sostav_dict()
    d['napravleniya'][0]['bez_vesa'] = ['Z9']
    rows = zz() + [dict(id='Z9', pr=10, razdel='', kto='', chto='x')]
    g = sg.gotovnost(d, {'Z1': {}, 'Z2': {}}, {'Z1', 'Z2', 'Z4', 'Z5', 'Z9'}, rows)
    assert g['napravleniya'][0]['pct_hod'] == 99 and g['napravleniya'][0]['vne'] == ['Z9']                 # открытая задача вне состава — не 100


# ── ориентир: «прошёл», «не успеваем», «по темпу» ────────────────────────────────────────────────────────────────────────────────
def napr_s_orientirom(kogda):
    n = sostav_dict()['napravleniya'][0]
    if kogda:
        n['orientir'] = {'kogda': kogda, 'kem': 'директор', 'postavil': '2026-12-23 10:00'}
    return n


def seriya_10_v_chas():
    return [(NOW - timedelta(hours=1), 40), (NOW, 50)]


def test_temp_i_po_tempu():
    assert ng.temp(seriya_10_v_chas()) == pytest.approx(10)
    assert ng.temp([(NOW, 50)]) is None and ng.temp([]) is None                                           # одна точка
    assert ng.temp([(NOW - timedelta(minutes=10), 40), (NOW, 50)]) is None                                # окно короче получаса
    assert ng.temp([(NOW - timedelta(hours=1), 50), (NOW, 50)]) is None and ng.temp([(NOW - timedelta(hours=1), 60), (NOW, 50)]) is None   # не растёт
    o = ng.ocenka(napr_s_orientirom('2026-12-23 17:00'), 50, seriya_10_v_chas(), NOW)
    assert o['po_tempu'].strftime('%H:%M') == '17:05' and o['status'] == 'ok'                             # позже на 5 минут — в запасе часа


def test_orientir_proshel():
    o = ng.ocenka(napr_s_orientirom('2026-12-23 11:00'), 50, seriya_10_v_chas(), NOW)
    assert o['status'] == 'proshel' and o['text'] == '❗ ориентир прошёл сегодня 11:00, новый не поставлен'
    o = ng.ocenka(napr_s_orientirom('2026-12-22 18:00'), 50, [], NOW)
    assert o['text'] == '❗ ориентир прошёл 22.12 18:00, новый не поставлен'
    assert ng.ocenka(napr_s_orientirom('2026-12-22 18:00'), 100, [], NOW)['status'] == 'gotovo'            # направление готово — прошедший ориентир не тревога


def test_po_tempu_ne_uspevaem():
    o = ng.ocenka(napr_s_orientirom('2026-12-23 14:00'), 50, seriya_10_v_chas(), NOW)                    # по темпу 17:05, ориентир 14:00 → больше часа
    assert o['status'] == 'ne_uspevaem' and o['text'] == '⚠ по темпу не успеваем к ориентиру'
    assert ng.ocenka(napr_s_orientirom('2026-12-23 16:10'), 50, seriya_10_v_chas(), NOW)['status'] == 'ok'   # 17:05 против 16:10 — меньше часа запаса
    assert ng.ocenka(napr_s_orientirom('2026-12-23 16:00'), 50, seriya_10_v_chas(), NOW)['status'] == 'ne_uspevaem'   # 65 минут — больше часа
    assert ng.ocenka(napr_s_orientirom('2026-12-23 14:00'), 50, [], NOW)['status'] == 'ok'                # темпа нет — тревогу не придумываем


def test_po_tempu_ne_v_proshlom():
    ser = [(NOW - timedelta(hours=4), 80), (NOW - timedelta(hours=3), 90)]                                # на 90 % три часа назад; 10 %/ч → конец был бы два часа назад
    o = ng.ocenka(napr_s_orientirom('2026-12-23 14:00'), 90, ser, NOW)
    assert o['po_tempu'].strftime('%H:%M') == '12:05' and o['status'] == 'ok'                             # «по темпу» не раньше «сейчас»


def test_net_orientira_i_stroka():
    o = ng.ocenka(napr_s_orientirom(None), 50, seriya_10_v_chas(), NOW)
    assert o['status'] == 'net' and o['text'] is None and ng.stroka_orientira({}, o, NOW) == 'ориентира нет'
    o = ng.ocenka(napr_s_orientirom('2026-12-23 17:00'), 50, seriya_10_v_chas(), NOW)
    assert ng.stroka_orientira({}, o, NOW) == 'ориентир сегодня 17:00 (по темпу 17:05)'
    o = ng.ocenka(napr_s_orientirom('2026-12-24 09:30'), 50, [], NOW)
    assert ng.stroka_orientira({}, o, NOW) == 'ориентир завтра 09:30'
    o = ng.ocenka(napr_s_orientirom('2026-12-26 09:30'), 50, [], NOW)
    assert ng.stroka_orientira({}, o, NOW) == 'ориентир 26.12 09:30'


def test_seriya_iz_proshlyh_ciklov():
    n = sostav_dict()['napravleniya'][0]
    cikly = [(NOW.isoformat(), json.dumps({'reestr': {'Z1': 50, 'Z2': 100}})),                            # от новых к старым
             ((NOW - timedelta(minutes=15)).isoformat(), json.dumps({'reestr': {'Z1': 40, 'Z2': 100}})),
             ((NOW - timedelta(minutes=30)).isoformat(), json.dumps({'zadachi': 3})),                      # без «reestr» — пропуск
             ((NOW - timedelta(minutes=45)).isoformat(), 'не json'),
             ((NOW - timedelta(minutes=60)).isoformat(), json.dumps({'reestr': {'Z1': 20, 'Z2': 100}}))]
    ser = ng.seriya(n, cikly)
    assert [p for _, p in ser] == [52, 64, 70]                                                             # от старых к новым, нынешние веса
    assert [t for t, _ in ser] == sorted(t for t, _ in ser)
    muchno = [((NOW - timedelta(minutes=15 * i)).isoformat(), json.dumps({'reestr': {'Z1': i, 'Z2': 0}})) for i in range(9)]
    assert len(ng.seriya(n, muchno)) == ng.OKNO_TEMPA


# ── время и команда orientir ─────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize('tekst,hranit', [('сегодня 17:00', '2026-12-23 17:00'), ('завтра 9:30', '2026-12-24 09:30'), ('24.12 18:00', '2026-12-24 18:00'),
                                          ('2026-12-24 18:00', '2026-12-24 18:00'), ('24.12.2026 18:00', '2026-12-24 18:00'), ('  завтра 09:30', '2026-12-24 09:30')])
def test_razobrat_vremya(tekst, hranit):
    assert ng.hranit(ng.razobrat_vremya(tekst, NOW)) == hranit


@pytest.mark.parametrize('plohoe', ['', 'к вечеру', '24.12', '18:00', '31.02 10:00', '24.12 25:00', 'послезавтра 10:00', None])
def test_razobrat_vremya_otkaz(plohoe):
    with pytest.raises(sg.Oshibka):
        ng.razobrat_vremya(plohoe, NOW)


def test_vremya_leto_i_styk_goda():
    leto = datetime(2026, 7, 15, 9, 0, tzinfo=timezone.utc)
    t = ng.razobrat_vremya('15.07 12:00', leto)
    assert t.utcoffset() == timedelta(hours=1) and t.astimezone(timezone.utc).hour == 11               # летом Лондон = UTC+1
    assert ng.hranit(ng.razobrat_vremya('02.01 10:00', datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc))) == '2027-01-02 10:00'


def fajl(tmp_path, d=None):
    p = tmp_path / 'sostav-proekta.json'
    p.write_text(json.dumps(d or sostav_dict(), ensure_ascii=False), encoding='utf-8')
    os.chmod(p, 0o640)
    return str(p)


def test_postavit_orientir_pishet_fajl_i_ostavlyaet_ego_razbiraemym(tmp_path):
    p = fajl(tmp_path)
    n = ng.postavit_orientir(p, '1', 'сегодня 17:00', 'tg-remlab/директор', NOW)
    assert n['orientir'] == {'kogda': '2026-12-23 17:00', 'kem': 'tg-remlab/директор', 'postavil': '2026-12-23 12:05'}
    sost, sha, prichina = sg.zagruzit(p)
    assert prichina is None and sost['napravleniya'][0]['orientir']['kogda'] == '2026-12-23 17:00'
    assert stat.S_IMODE(os.stat(p).st_mode) == 0o640 and sorted(os.listdir(tmp_path)) == ['sostav-proekta.json']   # права сохранены, временных файлов нет
    ng.postavit_orientir(p, 'b', 'завтра 10:00', 'директор', NOW)                                          # по id
    sost, sha2, _ = sg.zagruzit(p)
    assert sost['napravleniya'][1]['orientir']['kogda'] == '2026-12-24 10:00' and sha2 != sha


def test_orientir_menyaet_otpechatok_i_pishet_sobytie_sostava(tmp_path):
    p = fajl(tmp_path)
    db = tmp_path / 'ad2.sqlite'
    imp.import_folder(db, srez(tmp_path / 'vhod'))
    sost, sha, _ = sg.zagruzit(p)
    with s.tx(db) as c:
        sg.zapomnit(c, sha, sost, None)
    ng.postavit_orientir(p, '1', 'завтра 10:00', 'директор', NOW)
    sost, sha2, _ = sg.zagruzit(p)
    with s.tx(db) as c:
        sg.zapomnit(c, sha2, sost, None)
        n = c.execute("SELECT count(*) FROM history WHERE kind='ad2.sostav'").fetchone()[0]
    assert n == 2                                                                                          # смена ориентира видна в истории


@pytest.mark.parametrize('argumenty,zhdyom', [
    (('9', 'завтра 10:00', 'директор'), 'не найдено'), (('x', 'завтра 10:00', 'директор'), 'не найдено'), (('1', 'вчера 10:00', 'директор'), 'не понято'),
    (('1', 'сегодня 11:00', 'директор'), 'уже прошёл'), (('1', '23.12 12:05', 'директор'), 'уже прошёл'), (('1', 'завтра 10:00', ''), 'sessiya'),
])
def test_orientir_otkaz_fajl_ne_menyaetsya(tmp_path, argumenty, zhdyom):
    p = fajl(tmp_path)
    do = open(p, 'rb').read()
    with pytest.raises(sg.Oshibka, match=zhdyom):
        ng.postavit_orientir(p, argumenty[0], argumenty[1], argumenty[2], NOW)
    assert open(p, 'rb').read() == do


def test_orientir_ne_pishet_v_nenuzhnyj_fajl(tmp_path):
    with pytest.raises(sg.Oshibka, match='не прочитан'):
        ng.postavit_orientir(str(tmp_path / 'net.json'), '1', 'завтра 10:00', 'директор', NOW)
    (tmp_path / 'bad.json').write_text('{', encoding='utf-8')
    with pytest.raises(sg.Oshibka, match='не прочитан'):
        ng.postavit_orientir(str(tmp_path / 'bad.json'), '1', 'завтра 10:00', 'директор', NOW)


def test_cli_orientir(tmp_path, capsys):
    p = fajl(tmp_path)
    assert ng.main(['orientir', '1', 'завтра 10:00', '--sessiya', 'д', '--sostav', p], now=NOW) == 0
    assert '2026-12-24 10:00' in capsys.readouterr().out
    assert ng.main(['orientir', '1', 'вчера 10:00', '--sessiya', 'д', '--sostav', p], now=NOW) == 2 and 'отказ' in capsys.readouterr().err


# ── napravleniya.md — вывод из файла ─────────────────────────────────────────────────────────────────────────────────────────────
def md_dlya(d, pr=None, reestr=None, cikly=()):
    rows = reestr or zz()
    g = sg.gotovnost(d, pr or {}, {r['id'] for r in rows}, rows)
    return ng.md(d, g, rows, list(cikly), NOW).split('\n')


def stroki_md(L):
    return [x for x in L if x and not x.startswith('#')]


def test_md_stroki_nomera_prochee_net_zadach_i_orientir():
    d = sostav_dict()
    d['napravleniya'][0]['orientir'] = {'kogda': '2026-12-23 11:00', 'kem': 'д', 'postavil': '2026-12-22 10:00'}
    d['napravleniya'][1]['orientir'] = {'kogda': '2026-12-24 18:00', 'kem': 'д', 'postavil': '2026-12-22 10:00'}
    L = md_dlya(d)
    assert L[0].startswith('# Направления remlab') and L[1].startswith('# формат: № | направление | % | ориентир')
    st = stroki_md(L)
    assert len(st) == 3 and not any('Готовое' in x for x in st)                                           # «прочее» в коротком выводе нет
    a, b, c = (x.split(' | ') for x in st)
    assert a[:3] == ['1', 'Покраска', '46'] and a[3] == 'ориентир сегодня 11:00 · ❗ ориентир прошёл сегодня 11:00, новый не поставлен'
    assert a[4] == 'что делаем Z1 (принято 0 из 2)' and a[5] == 'модели как фото товара'
    assert b[:4] == ['2', 'Диапазоны', '0', 'ориентир завтра 18:00']
    assert c[:4] == ['3', 'Админ', '—', 'ориентира нет'] and c[4] == 'план ещё пишется'


def test_md_chto_dalshe_glavnaya_ili_samyj_vesomyj_otkrytyj():
    d = sostav_dict()
    assert 'что делаем Z1' in stroki_md(md_dlya(d))[0]                                                    # открытая Z1 (вес 30); Z2 уже 100 %
    d['napravleniya'][0]['glavnaya'] = 'Z2'
    assert 'что делаем Z2' in stroki_md(md_dlya(d))[0]
    assert 'принято 2 из 2' in stroki_md(md_dlya(d, {'Z1': {}, 'Z2': {}}))[0]
    d['napravleniya'][0].pop('glavnaya')
    assert 'что делаем Z1' in stroki_md(md_dlya(d, reestr=zz(Z1=10, Z2=50)))[0]                            # обе открыты: весомее Z1 (30 против 20)
    assert 'что делаем Z2' in stroki_md(md_dlya(d, {'Z1': {}}, reestr=zz(Z1=10, Z2=50)))[0]               # Z1 принята — остаётся Z2
    assert 'все задачи закрыты (принято 2 из 2)' in stroki_md(md_dlya(d, {'Z1': {}, 'Z2': {}}))[0]


def test_md_po_temp_iz_ciklov():
    d = sostav_dict()
    d['napravleniya'][1]['orientir'] = {'kogda': '2026-12-23 17:00', 'kem': 'д', 'postavil': '2026-12-22 10:00'}
    cikly = [(NOW.isoformat(), json.dumps({'reestr': {'Z4': 50}})), ((NOW - timedelta(hours=1)).isoformat(), json.dumps({'reestr': {'Z4': 40}}))]
    b = stroki_md(md_dlya(d, reestr=zz(Z4=50), cikly=cikly))[1].split(' | ')
    assert b[3] == 'ориентир сегодня 17:00 (по темпу 17:05)'


def test_cli_md_iz_bazy_i_fajla(tmp_path):
    vhod = srez(tmp_path / 'vhod')
    (vhod / 'zadachi-pokazano.txt').write_text('', encoding='utf-8')
    db = tmp_path / 'ad2.sqlite'
    imp.import_folder(db, vhod)
    out = tmp_path / 'napravleniya.md'
    assert ng.main(['md', '--db', str(db), '--sostav', fajl(tmp_path), '--v', str(out)], now=NOW) == 0
    a = [x for x in out.read_text(encoding='utf-8').split('\n') if x.startswith('1 | ')][0].split(' | ')
    assert a[1] == 'Покраска' and a[2] == '43' and 'р6' in a[4]                                              # реестр среза: Z1 5 %, Z2 100 % → (30·5 + 20·100)/50
    assert ng.main(['md', '--db', str(db), '--sostav', str(tmp_path / 'net.json')], now=NOW) == 2          # нет файла состава — отказ, не молчание
