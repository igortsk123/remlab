"""AD2 · Z113 (план советника 23.12, шаг 1): «стоит N ч» считается по ПЯТИ местам хода, а не по двум.
Случай 23.12: у Z113 `hod.txt` с 22.12 21:08, а в реестре «23.12 11:35 круг 9 … 350 passed» — владельцу ушло «стоит 17 ч». Здесь тот же снимок: ждём «не стоит»;
контроль — всё старое: «стоит», с названием места последнего хода. Запуск: `python -m pytest tools/ops/tests/test_ad2_z113_hod.py -q -p no:cacheprovider`."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_import import REESTR, ZHURNAL, srez  # noqa: E402  (remlab_tmp.use и путь к ad2 — там)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import hod_zadachi as hz  # noqa: E402
import import_tekushchee as imp  # noqa: E402
import store as s  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402

KOMMITY = hz.kommity                                             # настоящая функция — до подмены в фикстуре
NOW = datetime(2026, 12, 23, 12, 5, tzinfo=timezone.utc)        # зимой Лондон = UTC
HOD = NOW - timedelta(hours=15)                                 # 22.12 21:05 — как hod.txt Z113


def mir(tmp_path, kto='р6', zhurnal=None, hod=HOD):
    """База из подставного среза: Z1 «покрасить сотню» (5-я колонка реестра — kto), hod.txt папки Z1 с временем hod, при zhurnal — закрытие слова с адресом."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    vhod = srez(tmp_path / "vhod")
    (vhod / 'zadachi.tsv').write_text(REESTR.replace('\tр6\t', f'\t{kto}\t'), encoding='utf-8')
    (vhod / 'zadachi-pokazano.txt').write_text('Z2\n', encoding='utf-8')
    if zhurnal:
        (vhod / 'journal.jsonl').write_text(''.join(json.dumps(e, ensure_ascii=False) + '\n' for e in ZHURNAL + [zhurnal]), encoding='utf-8')
    db = tmp_path / 'ad2.sqlite'
    imp.import_folder(db, vhod)
    papka = tmp_path / 'dom' / 'remlab-logs' / 'T-20261216-k5-100'
    papka.mkdir(parents=True)
    (papka / 'hod.txt').write_text('р6: ступень 10 идёт\n', encoding='utf-8')
    (papka / 'status.txt').write_text('ступень 10 · сделано 7 · годно 5\n', encoding='utf-8')
    os.utime(papka / 'hod.txt', (hod.timestamp(), hod.timestamp()))
    import nablyudeniya as nab
    nab.sobrat(db, NOW, koren=str(tmp_path / 'dom'), okna={'algor': [], 'pakardev': []})
    return db


@pytest.fixture(autouse=True)
def bez_nastoyashchego_gita(monkeypatch):
    monkeypatch.delenv('AD2_BEZ_SETI', raising=False)          # git у сводки включён, но подставной: настоящий репозиторий в тест не попадает
    monkeypatch.setattr(hz, 'kommity', lambda now, **kw: {})


def stroka(db, now=NOW, shablon=False):
    with s.tx(db, True) as c:
        t = sv.kratkaya_iz_bazy(c, now, md=False, shablon=shablon)
    return '\n'.join(t)


def z1(t):
    return next((x for x in t.split('\n') if 'покрасить сотню' in x), '')


def test_vcherashnij_hod_txt_no_svezhee_vremya_v_reestre_ne_stoit(tmp_path):
    """Снимок Z113 23.12: hod.txt 22.12 21:05, реестр «23.12 11:35 круг 9 …» → не «стоит»."""
    t = stroka(mir(tmp_path, kto='23.12 11:35 круг 9 (советник router): 350 passed'))
    assert 'стоит' not in z1(t) and 'покрасить сотню' in t, t


def test_kontrol_vse_staroe_stoit_i_skazano_otkuda_posledniy_hod(tmp_path):
    t = stroka(mir(tmp_path))
    assert 'стоит 15 ч (последнее: hod.txt 22.12 21:05)' in z1(t), t


def test_reestr_staryj_stoit_s_metkoj_reestra(tmp_path):
    t = stroka(mir(tmp_path, kto='23.12 07:00 круг 8'))
    assert 'стоит 5 ч (последнее: реестр 07:00)' in z1(t), t


def test_reestr_novee_hod_txt_ne_vtoroe_mesto_stoit_po_novomu(tmp_path):
    t = stroka(mir(tmp_path, kto='22.12 10:00 круг 1'))          # реестр СТАРШЕ hod.txt → последнее остаётся hod.txt
    assert '(последнее: hod.txt 22.12 21:05)' in z1(t), t


def test_kommit_s_nomerom_zadachi_snimaet_stoit(tmp_path, monkeypatch):
    vyzovy = []
    monkeypatch.setattr(hz, 'kommity', lambda now, **kw: vyzovy.append(1) or {'Z1': (NOW - timedelta(minutes=40)).isoformat()})
    assert 'стоит' not in z1(stroka(mir(tmp_path)))
    assert vyzovy == [1]                                         # git зовётся один раз на сводку, не на задачу


def test_staryj_kommit_stoit_s_metkoj_kommita(tmp_path, monkeypatch):
    monkeypatch.setattr(hz, 'kommity', lambda now, **kw: {'Z1': (NOW - timedelta(hours=4)).isoformat(), 'Z2': NOW.isoformat()})   # чужой Z2 Z1 не помогает
    assert 'стоит 4 ч (последнее: коммит 08:05)' in z1(stroka(mir(tmp_path))), 'коммит'


def test_git_ne_zovetsya_kogda_nikto_ne_stoit(tmp_path, monkeypatch):
    vyzovy = []
    monkeypatch.setattr(hz, 'kommity', lambda now, **kw: vyzovy.append(1) or {})
    stroka(mir(tmp_path, kto='23.12 11:35 круг 9'))
    assert vyzovy == []


def test_zakrytie_slova_s_adresom_zadachi_snimaet_stoit(tmp_path):
    zak = {'t': 'zakryt', 'bot': 'tg-remlab', 'id': 7000, 'ts': (NOW - timedelta(minutes=20)).isoformat(), 'adres': 'задача Z1: ответил владельцу', 'kto': 'директор'}
    assert 'стоит' not in z1(stroka(mir(tmp_path, zhurnal=zak)))


def test_staroe_zakrytie_stoit_s_metkoj_zhurnala(tmp_path):
    zak = {'t': 'zakryt', 'bot': 'tg-remlab', 'id': 7000, 'ts': (NOW - timedelta(hours=6)).isoformat(), 'adres': 'задача Z1', 'kto': 'директор'}
    assert 'стоит 6 ч (последнее: журнал владельца 06:05)' in z1(stroka(mir(tmp_path, zhurnal=zak)))


def test_zakrytie_s_adresom_drugoj_zadachi_ne_pomogaet(tmp_path):
    zak = {'t': 'zakryt', 'bot': 'tg-remlab', 'id': 7000, 'ts': (NOW - timedelta(minutes=5)).isoformat(), 'adres': 'задача Z11 и Z2', 'kto': 'директор'}   # Z11 ≠ Z1
    assert 'стоит' in z1(stroka(mir(tmp_path, zhurnal=zak)))


def test_v_shablone_vladeltsu_tozhe_net_lozhnogo_stoit_i_est_istochnik(tmp_path):
    db = mir(tmp_path)
    t = stroka(db, shablon=True)
    mesh = next(x for x in t.split('\n') if x.startswith('• ') and 'покрасить сотню' in x and 'стоит' in x)   # строка блока «⛔️ Что мешает работе»
    assert 'стоит 15 ч (последнее: hod.txt 22.12 21:05)' in mesh, t   # ложь видна сразу
    assert 'Мешает:' not in t or 'последнее: hod.txt' in next(x for x in t.split('\n') if x.startswith('Мешает:'))
    t2 = stroka(mir(tmp_path / 'vtoraya', kto='23.12 11:35 круг 9'), shablon=True)
    assert 'стоит' not in t2, t2


def test_okna_rabochih_vkl_reestr_tozhe_schitaetsya(tmp_path, monkeypatch):
    okna = dict(naznach={}, hod={}, zanyaty=set(), zhdut=[])
    monkeypatch.setattr(sv, 'shablon_okna', lambda c, now: okna)
    assert 'стоит' not in z1(stroka(mir(tmp_path, kto='23.12 11:35 круг 9')))
    assert 'стоит 15 ч (последнее: hod.txt 22.12 21:05)' in z1(stroka(mir(tmp_path / 'b')))
    okna['zanyaty'] = {'Z1'}
    assert 'стоит' not in z1(stroka(mir(tmp_path / 'c')))        # окно задачи в ходе — не стоит, как раньше
    okna['zanyaty'] = set()
    okna['hod'] = {'Z1': (NOW - timedelta(minutes=30)).isoformat()}
    assert 'стоит' not in z1(stroka(mir(tmp_path / 'd')))        # событие рабочего — второе место хода


# ── узкие модульные проверки ──────────────────────────────────────────────────────────────────────────────────────────────────────
def test_vremya_reestra():
    assert hz.vremya_reestra('23.12 11:35 круг 9', NOW) == datetime(2026, 12, 23, 11, 35, tzinfo=timezone.utc)
    assert hz.vremya_reestra('5.12 9:05 x', NOW) == datetime(2026, 12, 5, 9, 5, tzinfo=timezone.utc)
    for plohoe in ('р6', '', None, '23.12 круг 9', '31.02 10:00 x', '2026-12-23 11:35', 'сегодня 11:35'):
        assert hz.vremya_reestra(plohoe, NOW) is None, plohoe
    assert hz.vremya_reestra('23.12 15:00 x', NOW) is None                                          # из будущего — не ход
    assert hz.vremya_reestra('30.12 10:00 x', datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)) == datetime(2026, 12, 30, 10, 0, tzinfo=timezone.utc)   # стык года
    assert hz.vremya_reestra('15.07 12:00 x', datetime(2026, 7, 20, 9, 0, tzinfo=timezone.utc)) == datetime(2026, 7, 15, 11, 0, tzinfo=timezone.utc)   # летом Лондон = UTC+1


def test_ocenit_osnova_i_porog():
    now = NOW
    iso = lambda ch: (now - timedelta(hours=ch)).isoformat()   # noqa: E731
    svezhee = {'reestr': iso(0.5)}
    assert hz.ocenit(None, None, False, svezhee, now, porog=2.0, okna=True)['stoit'] is None and hz.ocenit(None, None, False, svezhee, now, porog=2.0, okna=True)['svezho'] is None   # основы нет — «нет данных»
    assert hz.ocenit(iso(5), None, False, {}, now, porog=2.0, okna=True)['stoit'] == 5.0
    assert hz.ocenit(iso(5), None, False, svezhee, now, porog=2.0, okna=True)['stoit'] is None
    assert hz.ocenit(iso(2), None, False, {}, now, porog=2.0, okna=True)['stoit'] == 2.0               # ровно порог при vkl — стоит (как rabochie.stoit)
    assert hz.ocenit(iso(3), None, False, {}, now, porog=3, okna=False)['stoit'] is None               # без окон порог строго «больше»
    assert hz.ocenit(iso(3.5), None, False, {}, now, porog=3, okna=False)['stoit'] == pytest.approx(3.5)
    assert hz.ocenit(iso(9), None, True, {}, now, porog=2.0, okna=True)['stoit'] is None               # окно в ходе
    assert hz.ocenit(iso(9), iso(1), False, {}, now, porog=2.0, okna=False)['stoit'] == 9.0            # события рабочего без vkl не берутся
    for k in ('reestr', 'kommit', 'zhurnal'):
        assert hz.ocenit(iso(9), None, False, {k: iso(1)}, now, porog=2.0, okna=True)['stoit'] is None, k   # каждое из трёх новых мест снимает «стоит»
    o = hz.ocenit(iso(9), None, False, {'reestr': iso(5), 'kommit': iso(3), 'zhurnal': iso(4)}, now, porog=2.0, okna=True)
    assert o['posledniy'] == 'kommit' and o['ist'] == 'коммит 09:05'


def test_kommity_razbor_i_sboi():
    class R:
        def __init__(self, out, rc=0):
            self.stdout, self.returncode = out, rc
    vyzovy = []

    def run(argv, **kw):
        vyzovy.append(argv)
        return R('2026-12-23T11:00:00+00:00\x1fZ113: круг 9 (Z87 тоже)\n2026-12-23T10:00:00+00:00\x1fZ113 раньше\n2026-12-23T13:00:00+00:00\x1fZ5 из будущего\n2026-12-23T09:00:00+00:00\x1fбез номера\n')
    k = KOMMITY(NOW, repo='/x', run=run)
    assert k == {'Z113': '2026-12-23T11:00:00+00:00', 'Z87': '2026-12-23T11:00:00+00:00'}, k
    assert vyzovy[0][:4] == ['git', '-C', '/x', 'log'] and not {'push', 'fetch', 'pull', 'commit', 'reset', 'checkout'} & set(vyzovy[0])   # только чтение
    assert KOMMITY(NOW, run=lambda a, **kw: R('', 128)) == {}
    assert KOMMITY(NOW, run=lambda a, **kw: (_ for _ in ()).throw(OSError('нет git'))) == {}
