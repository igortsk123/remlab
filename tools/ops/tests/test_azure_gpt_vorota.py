"""Z113 2.4 (P0-4, владелец 26.12, решение 403): ворота GPT — замок с резервом ДО запроса и закрытием ровно один раз (tools/azure/storozh/gpt_vorota.py).
Режим по умолчанию — «schitaet»: только считает и пишет «отказал бы»; реально отказывает только режим «otkazy» (включается отдельным «да» владельца)."""
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(KORNI, 'tools', 'azure', 'storozh'))
import gpt_vorota as V  # noqa: E402

NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)


def zhurnal(tmp_path, *strok):
    p = tmp_path / 'rashod-azure.tsv'
    p.write_text(''.join(f'{d}\tgpt\tgpt-6.3-astra\t1\t0\t1\t{s:.4f}\tq\tp\n' for d, s in strok))
    return str(p)


@pytest.fixture
def st(tmp_path):
    class S:
        rez = str(tmp_path / 'rezervy.json')
        zh = zhurnal(tmp_path, ('2026-12-26 09:00', 2.0))
        rezhim_f = str(tmp_path / 'rezervy.json.rezhim')
        t = tmp_path

        def res(self, id_, summa, now=NOW):
            return V.zarezervirovat(self.rez, self.zh, id_, summa, now, self.rezhim_f)

        def dannye(self):
            return json.load(open(self.rez, encoding='utf-8'))

        def rezhim(self, r):
            open(self.rezhim_f, 'w').write(r)
    return S()


def test_rezerv_i_zakrytie_rovno_odin_raz(st):
    assert st.res('q1', 3.0)['reshenie'] == 'razresheno' and st.dannye()['q1']['status'] == 'otkryt'
    assert V.sostoyanie(st.rez)[:2] == (1, 3.0)
    assert V.zakryt(st.rez, 'q1', 2.4, NOW) == 'zakryt'
    assert V.zakryt(st.rez, 'q1', 9.9, NOW) == 'uzhe'                                      # повтор закрытия ничего не меняет
    assert st.dannye()['q1']['fakt'] == 2.4 and V.sostoyanie(st.rez)[:2] == (0, 0.0)
    assert V.zakryt(st.rez, 'netu', 1.0, NOW) == 'net'


def test_povtor_zayavki_posle_padeniya_ne_uvelichivaet_rezerv(st):
    st.res('q1', 5.0)
    r = st.res('q1', 5.0)                                                                  # запрос упал между резервом и закрытием, повтор с тем же номером
    assert r.get('povtor') is True and V.sostoyanie(st.rez)[:2] == (1, 5.0)


def test_neopredelennyj_zapros_derzhit_summu_poka_ne_razreshen(st):
    st.res('q1', 14.0)
    st.res('q2', 14.0)
    r = st.res('q3', 3.0)                                                                  # 2 (факт) + 28 (открытые) + 3 > 30
    assert r['reshenie'] == 'otkazano' and 'за сутки станет 33.00' in r['prichiny'][0]
    assert V.otpustit(st.rez, 'q2', 'запрос не уходил, проверил руками', NOW) == 'otpushchen'
    assert st.res('q4', 3.0)['reshenie'] == 'razresheno'                                   # держали — отпустили — место появилось
    with pytest.raises(V.Otkaz):
        V.otpustit(st.rez, 'q1', '  ', NOW)                                                 # причина обязательна


def test_reshenie_vse_predely_srazu_sutki_mesyac_parallelnost(st):
    st.zh = zhurnal(st.t, ('2026-12-26 09:00', 1.0), ('2026-12-10 09:00', 985.0))          # сутки 1, месяц 986
    r = st.res('a', 15.0)
    assert r['reshenie'] == 'otkazano' and len(r['prichiny']) == 1 and 'за месяц станет 1001.00' in r['prichiny'][0]
    st.zh = zhurnal(st.t, ('2026-12-26 09:00', 29.5))
    st.rez = str(st.t / 'rezervy-s.json')                                                  # прежний резерв «a» держится — берём чистый файл
    r = st.res('s', 1.0)
    assert r['reshenie'] == 'otkazano' and len(r['prichiny']) == 1 and 'за сутки станет 30.50' in r['prichiny'][0]      # предел суток сам по себе
    st.zh = zhurnal(st.t, ('2026-12-26 09:00', 1.0))
    st.rez = str(st.t / 'rezervy2.json')                                                   # в режиме «schitaet» отказанный запрос всё равно уходит и держит резерв — начинаем с чистого
    for k in range(V.MAKS_PARALLEL):
        assert st.res(f'p{k}', 0.1)['reshenie'] == 'razresheno'
    r = st.res('p-lishnij', 0.1)
    assert r['reshenie'] == 'otkazano' and 'открытых запросов GPT уже' in r['prichiny'][0]


def test_sutki_po_londonu_vcherashnee_v_sutki_ne_vhodit_a_v_mesyac_vhodit(st):
    st.zh = zhurnal(st.t, ('2026-12-25 23:59', 29.0), ('2026-12-26 00:01', 1.0))
    assert st.res('a', 20.0)['reshenie'] == 'razresheno'                                   # вчера 29 — не в счёт суток; сегодня 1 + 20 ≤ 30
    st.zh = zhurnal(st.t, ('2026-12-26 00:01', 29.5))
    assert st.res('b', 1.0)['reshenie'] == 'otkazano'


def test_sutki_po_londonu_letom_polnoch_po_bst_a_ne_po_utc(st):
    """23:30 UTC 1 июля = 00:30 по Лондону 2 июля: строка журнала от 00:10 2 июля — уже сегодняшняя."""
    now = datetime(2026, 7, 1, 23, 30, tzinfo=timezone.utc)
    st.zh = zhurnal(st.t, ('2026-07-02 00:10', 29.5))
    r = st.res('a', 1.0, now)
    assert r['reshenie'] == 'otkazano' and 'за сутки станет 30.50' in r['prichiny'][0]
    st.zh = zhurnal(st.t, ('2026-07-01 12:00', 29.5))                                      # вчерашнее по Лондону
    assert st.res('b', 1.0, now)['reshenie'] == 'razresheno'


def test_zakryto_po_umolchaniyu_net_zhurnala_eto_otkaz_a_ne_nol(st):
    st.zh = str(st.t / 'net-takogo.tsv')
    r = st.res('a', 1.0)
    assert r['reshenie'] == 'otkazano' and 'закрыто по умолчанию' in r['prichiny'][0]
    st.rezhim('otkazy')
    with pytest.raises(V.Otkaz, match='закрыто по умолчанию'):
        st.res('b', 1.0)
    (st.t / 'plohoj.tsv').write_text('2026-12-26 09:00\tgpt\tm\t1\t0\t1\tне-число\tq\tp\n')
    st.zh = str(st.t / 'plohoj.tsv')
    with pytest.raises(V.Otkaz, match='не читается'):
        st.res('c', 1.0)


def test_rezhimy_schitaet_ne_ostanavlivaet_otkazy_ostanavlivaet_i_ne_pishet_rezerv(st):
    big = 29.0
    r = st.res('a', big)                                                                   # режима нет — «schitaet»: отказал бы, но запрос идёт
    assert r['rezhim'] == 'schitaet' and r['reshenie'] == 'otkazano' and st.dannye()['a']['otkazal_by'] is True
    for plohoj in ('', 'OTKAZY', 'мусор'):
        st.rezhim(plohoj)
        assert V.rezhim(st.rezhim_f) == 'schitaet'
    st.rezhim('proverka')
    assert st.res('b', big)['rezhim'] == 'proverka'
    st.rezhim('otkazy')
    with pytest.raises(V.Otkaz, match='за сутки станет'):
        st.res('c', big)
    assert 'c' not in st.dannye()                                                          # отказ — резерва нет
    st.rez = str(st.t / 'rezervy3.json')
    assert st.res('d', 0.5)['reshenie'] == 'razresheno'


def test_parallelnye_zaprosy_pod_zamkom_rovno_stolko_skolko_vlezaet(st):
    st.rezhim('otkazy')
    st.zh = zhurnal(st.t)                                                                  # пустой журнал, сутки 30
    def odin(n):
        try:
            st.res(f'z{n}', 10.0)
            return 1
        except V.Otkaz:
            return 0
    with ThreadPoolExecutor(8) as p:
        itog = sum(p.map(odin, range(8)))
    assert itog == 3 and len(st.dannye()) == 3 and V.sostoyanie(st.rez)[:2] == (3, 30.0)


def test_ispochennyj_fajl_rezervov_zakryto_a_plohie_vhody_otkloneny(st):
    open(st.rez, 'w').write('{plohoj json')
    with pytest.raises(V.Otkaz, match='испорчен'):
        st.res('a', 1.0)
    open(st.rez, 'w').write(json.dumps({'a': 5}))
    with pytest.raises(V.Otkaz, match='испорчен'):
        V.zakryt(st.rez, 'a', 1.0, NOW)
    open(st.rez, 'w').write('{}')
    for id_, summa in (('', 1.0), ('  ', 1.0), ('x\ny', 1.0), ('a' * 121, 1.0), ('a', 0), ('a', -1), ('a', True), ('a', 'x'), ('a', 1000)):
        with pytest.raises(V.Otkaz):
            st.res(id_, summa)
    with pytest.raises(V.Otkaz):
        V.zakryt(st.rez, 'a', -1.0, NOW)


def test_komandnaya_stroka(st, capsys):
    argv = ['zarezervirovat', st.rez, st.zh, 'cli1', '2.5']
    assert V.main(argv) == 0
    assert json.loads(capsys.readouterr().out)['reshenie'] == 'razresheno'
    assert V.main(['sostoyanie', st.rez, '-']) == 0 and json.loads(capsys.readouterr().out)[:2] == [1, 2.5]
    assert V.main(['zakryt', st.rez, 'cli1', '2.0']) == 0 and capsys.readouterr().out.strip() == 'zakryt'
    assert V.main(['zarezervirovat', st.rez, st.zh, 'cli2', 'не-число']) == 1 and 'СТОП' in capsys.readouterr().out
    assert V.main(['zarezervirovat', st.rez, st.zh, 'cli3']) == 1 and 'СТОП' in capsys.readouterr().out
    # Ворота не трогают чужие дни: старые закрытые резервы не считаются открытыми
    assert V.sostoyanie(st.rez)[:2] == (0, 0.0) and (NOW + timedelta(days=1)) > NOW


# ——— 2.4б: подключение astra_rashod (pered / posle) к воротам ———
import astra_rashod as R  # noqa: E402


@pytest.fixture
def rr(tmp_path, monkeypatch):
    monkeypatch.setattr(R, 'ZHURNAL', zhurnal(tmp_path, ('2026-12-26 09:00', 2.0)))
    monkeypatch.setattr(R, 'REZERVY', str(tmp_path / 'gpt-rezervy.json'))
    monkeypatch.setattr(R, 'seichas', lambda: NOW.astimezone(V.LONDON))
    monkeypatch.setattr(R, 'datetime', type('D', (), {'now': staticmethod(lambda tz=None: NOW if tz else NOW.astimezone(V.LONDON))}))   # время не настоящее — тест не зависит от дня
    return R


def test_pered_bez_nomera_kak_ran_she_nichego_ne_rezerviruet(rr, capsys):
    assert rr.pered() == 0
    assert not os.path.exists(rr.REZERVY)


def test_pered_s_nomerom_rezerviruet_i_posle_zakryvaet_faktom_odin_raz(rr, tmp_path, capsys):
    assert rr.pered('q-1', 3.0) == 0
    assert 'резерв 3.00 долл. под номером q-1' in capsys.readouterr().out
    assert V.sostoyanie(rr.REZERVY)[:2] == (1, 3.0)
    papka = tmp_path / 'otvet'
    papka.mkdir()
    (papka / 'sobytiya.jsonl').write_text(json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 100000, 'cached_input_tokens': 0, 'output_tokens': 1000}}) + chr(10))
    (papka / 'otvet.md').write_text('ok')
    assert rr.posle(str(papka), 'vopros.md', 'q-1') == 0
    assert 'резерв q-1 — zakryt' in capsys.readouterr().out
    assert V.sostoyanie(rr.REZERVY)[:2] == (0, 0.0)
    fakt = json.load(open(rr.REZERVY, encoding='utf-8'))['q-1']['fakt']
    assert fakt > 0.5 and fakt == pytest.approx(R.AZ.cena_zaprosa(R.MODEL, 100000, 0, 1000), abs=1e-6)   # закрыто фактом, не нулём и не оценкой
    assert rr.posle(str(papka), 'vopros.md', 'q-1') == 0
    assert 'резерв q-1 — uzhe' in capsys.readouterr().out                                  # второй раз — ничего не закрывает


def test_posle_bez_nomera_ne_trogaet_vorota(rr, tmp_path):
    papka = tmp_path / 'o2'
    papka.mkdir()
    assert rr.posle(str(papka), 'v.md') == 0
    assert not os.path.exists(rr.REZERVY)


def test_vorota_v_rezhime_schitaet_ne_ostanavlivayut_a_v_otkazy_ostanavlivayut(rr, capsys):
    assert rr.pered('big-1', 29.0) == 0                                                    # старые проверки пройдены, ворота «отказал бы» — запрос идёт
    assert 'отказал бы' in capsys.readouterr().out
    open(rr.REZERVY + '.rezhim', 'w').write('otkazy')
    assert rr.pered('big-2', 29.0) == 1
    assert 'ворота GPT: СТОП' in capsys.readouterr().out


def test_staryj_potolok_ostayotsya_i_do_vorot(rr, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(R, 'ZHURNAL', zhurnal(tmp_path, ('2026-12-26 09:00', 29.5)))
    assert rr.pered('x-1', 1.0) == 1 and 'СТОП: до суточного потолка' in capsys.readouterr().out
    assert not os.path.exists(rr.REZERVY)                                                  # отказ старой проверкой — резерва нет


def test_otsenka_sverhu_idet_po_samoj_dorogoj_cene_bez_kesha():
    assert R.otsenka_sverhu(100_000, 0) == pytest.approx(1.0)
    assert R.otsenka_sverhu(100_000, 1_000) > R.otsenka_sverhu(100_000, 0)


import pytest as _pytest_porogi  # noqa: E402


@_pytest_porogi.fixture(autouse=True)
def _porogov_net(monkeypatch):
    """Z113-n9: потолки GPT берутся из /etc/remlab-guard.d/porogi.json; тест не должен зависеть от живого файла машины — порогов нет → прежние 30 и 1000."""
    monkeypatch.setenv('GUARD_POROGI', '/nonexistent/porogi.json')
