"""Z2288 (r14, напр. 1): ложная петля пула — повторная выдача той же пары (окно, Z) после возврата на доработку (vozvrashchena между выдачами) НЕ петля;
настоящая петля (повторная выдача без возврата) по-прежнему выключает пул. Настоящая очередь (SQLite во временной папке) и настоящий журнал; живое ~/.local не трогается."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import ochered_rabochih as Q  # noqa: E402
import pul_merilo as PM  # noqa: E402
import raspredelenie_okon as R  # noqa: E402


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('PUL_ZHURNAL', str(tmp_path / 'pul-zhurnal.jsonl'))
    monkeypatch.setattr(R, 'VKL', str(tmp_path / 'pul.txt'))
    (tmp_path / 'pul.txt').write_text('on\n', encoding='utf-8')
    return tmp_path


def zap0(**kw):
    d = dict(t=1000, okon=2, s_rez=2, kand=2, gotovyh=2, nazn=2, popytok=2, vkl=True, vydano=2, dubli=[], ved=[], vtoraya=[], pary=['a Z1', 'b Z2'])
    d.update(kw)
    return d


def petli(prich):
    return [x for x in prich if 'петля' in x]


# ───────────── proverka: чистая логика ─────────────
def test_povtor_posle_vozvrata_ne_petlya():
    prich, m = PM.proverka(zap0(pary=['a Z1'], vozvr=['Z1']), [zap0(pary=['a Z1'])])
    assert prich == [] and m['petel'] == 0


def test_nastoyashchaya_petlya_bez_vozvrata_po_prezhnemu_otkat():
    prich, m = PM.proverka(zap0(pary=['a Z1']), [zap0(pary=['a Z1', 'b Z2'])])
    assert len(petli(prich)) == 1 and 'a Z1' in prich[0] and m['petel'] == 1


def test_vozvrat_drugoj_zadachi_ne_spasaet():
    prich, m = PM.proverka(zap0(pary=['a Z1'], vozvr=['Z9']), [zap0(pary=['a Z1'])])
    assert len(petli(prich)) == 1 and m['petel'] == 1


def test_vozvrat_do_pervoj_vydachi_ne_spasaet():
    # возврат записан в круге ДО первой выдачи, между выдачами его нет — петля
    prich, _ = PM.proverka(zap0(pary=['a Z1']), [zap0(pary=[], vydano=0, vozvr=['Z1']), zap0(pary=['a Z1'])])
    assert len(petli(prich)) == 1


def test_vozvrat_v_srednem_kruge_mezhdu_vydachami_zakonen():
    ran = [zap0(t=1000, pary=['a Z1']), zap0(t=1600, pary=[], vydano=0, vozvr=['Z1'])]
    prich, m = PM.proverka(zap0(t=2200, pary=['a Z1']), ran)
    assert petli(prich) == [] and m['petel'] == 0


def test_posle_zakonnogo_povtora_tretya_vydacha_bez_vozvrata_petlya():
    ran = [zap0(t=1000, pary=['a Z1']), zap0(t=1600, pary=['a Z1'], vozvr=['Z1'])]
    prich, _ = PM.proverka(zap0(t=2200, pary=['a Z1']), ran)
    assert len(petli(prich)) == 1


def test_para_dvazhdy_v_odnom_kruge_po_prezhnemu_petlya():
    prich, _ = PM.proverka(zap0(pary=['a Z1', 'a Z1']), [])
    assert len(petli(prich)) == 1


def test_vozvrat_s_probelom_v_imeni_okna():
    prich, _ = PM.proverka(zap0(pary=['work:remlab-a2 Z1'], vozvr=['Z1']), [zap0(pary=['work:remlab-a2 Z1'])])
    assert petli(prich) == []


def test_staryj_zhurnal_bez_polya_vozvr_schitaetsya_po_prezhnemu():
    prich, _ = PM.proverka(zap0(pary=['a Z1']), [zap0(pary=['a Z1'])])      # ни в одном круге нет vozvr
    assert len(petli(prich)) == 1


# ───────────── zapis_kruga: возвраты из очереди ─────────────
def _sobytie(c, t, z, dejstvie):
    c.execute('INSERT INTO sobytiya (t, z, napr, kto, dejstvie, tekst) VALUES (?,?,?,?,?,?)', (t, z, 1, 'c1', dejstvie, ''))
    c.commit()


def rows_vydano(okno='algor work:remlab-a2', z='Z1'):
    return [dict(okno=okno, z=z, z_nazn=z, nazn=True, itog='выдана')]


STROKI = [dict(mashina='algor', okno='work:remlab-a2')]
SVODKA = dict(kandidatov=1, gotovyh=1, nazn=1, vkl=True)


def test_zapis_kruga_beret_tolko_vozvraty_s_proshlogo_kruga():
    c = Q.otkryt()
    _sobytie(c, 900, 'Z0', 'vozvrashchena')      # до прошлого круга
    _sobytie(c, 1100, 'Z1', 'vozvrashchena')     # между кругами
    _sobytie(c, 1150, 'Z3', 'sdana')              # не возврат
    _sobytie(c, 1300, 'Z5', 'vozvrashchena')     # позже этого круга
    zap = PM.zapis_kruga(rows_vydano(), STROKI, {}, SVODKA, c, 1200, ot=1000)
    assert zap['vozvr'] == ['Z1']
    zap2 = PM.zapis_kruga(rows_vydano(), STROKI, {}, SVODKA, c, 1200)      # без ot — окно мерила назад (30 мин)
    assert zap2['vozvr'] == ['Z0', 'Z1']


def test_vozvrashchennye_bez_bazy_i_bez_tablicy_ne_padaet():
    import sqlite3
    assert PM.vozvrashchennye(None, 0, 10) == []
    assert PM.vozvrashchennye(sqlite3.connect(':memory:'), 0, 10) == []      # таблицы sobytiya нет


# ───────────── krug: от выдачи до отката, настоящий журнал ─────────────
def krug(c, teper, mir):
    return PM.krug(rows_vydano(), STROKI, {}, SVODKA, c, teper, False, put=str(mir / 'pul-zhurnal.jsonl'))


def pul(mir):
    return (mir / 'pul.txt').read_text(encoding='utf-8').strip()


def test_vydacha_sdacha_vozvrat_povtornaya_vydacha_pul_ostayotsya_vklyuchen(mir):
    c = Q.otkryt()
    out1 = krug(c, 1000, mir)
    assert not any(r['okno'] == 'пул: откат' for r in out1)
    _sobytie(c, 1100, 'Z1', 'sdana')
    _sobytie(c, 1200, 'Z1', 'vozvrashchena')      # CR: законный возврат тому же исполнителю
    out2 = krug(c, 1600, mir)
    assert not any(r['okno'] == 'пул: откат' for r in out2)
    assert pul(mir) == 'on'
    zh = [json.loads(x) for x in (mir / 'pul-zhurnal.jsonl').read_text(encoding='utf-8').splitlines()]
    assert [z.get('vozvr') for z in zh] == [[], ['Z1']] and not any('otkat' in z for z in zh)


def test_nastoyashchaya_petlya_stavit_paru_v_karantin_pul_ostayotsya(mir, monkeypatch):
    # Z2715 (директор 18:33): петля пары больше не выключает пул — пара (окно, Z) в карантин на 60 мин + ❗ в ХОД; прочие аварии выключают, как раньше (test_pul_petlya_z2715.py)
    monkeypatch.setenv('PUL_KARANTIN', str(mir / 'pul-karantin.json'))
    c = Q.otkryt()
    krug(c, 1000, mir)
    out2 = krug(c, 1600, mir)      # повторная выдача без возврата
    assert any(r['okno'] == 'пул: карантин' and 'КАРАНТИНЕ' in r['itog'] and '❗' in r['hod'] for r in out2)
    assert pul(mir) == 'on'
