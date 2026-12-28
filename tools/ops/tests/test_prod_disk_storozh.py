"""Z172-n16 (д): тревога диска прода 85/90/95 — решения и текст (без ssh)."""
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location('prod_disk_storozh', os.path.join(HERE, '..', 'prod_disk_storozh.py'))
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)

H = 3600.0


def test_uroven():
    assert [S.uroven(p)[0] for p in (60, 84, 85, 89, 90, 94, 95, 99)] == [0, 0, 85, 85, 90, 90, 95, 95]


def test_pervaya_trevoga_i_povtory():
    assert S.reshenie(86, {}, 1000.0) == ('trevoga', 85)
    st = {'uroven': 85, 'kogda': 1000.0}
    assert S.reshenie(86, st, 1000.0 + 23 * H) == ('molchat', 85)      # жёлтая — раз в 24 ч
    assert S.reshenie(86, st, 1000.0 + 25 * H) == ('trevoga', 85)
    st = {'uroven': 95, 'kogda': 1000.0}
    assert S.reshenie(96, st, 1000.0 + 5 * H) == ('molchat', 95)       # красная — раз в 6 ч
    assert S.reshenie(96, st, 1000.0 + 7 * H) == ('trevoga', 95)


def test_vyshe_uroven_srazu():
    st = {'uroven': 85, 'kogda': 1000.0}
    assert S.reshenie(91, st, 1000.0 + 600) == ('trevoga', 90)
    assert S.reshenie(96, {'uroven': 90, 'kogda': 1000.0}, 1000.0 + 600) == ('trevoga', 95)


def test_norma_odin_raz():
    assert S.reshenie(70, {'uroven': 90, 'kogda': 1.0}, 5.0) == ('norma', 0)
    assert S.reshenie(70, {'uroven': 0}, 5.0) == ('molchat', 0)
    assert S.reshenie(84, {}, 5.0) == ('molchat', 0)


def test_tekst_prosto():
    t = S.tekst(94, 2400, 90, 'оранжевый')
    assert '94 %' in t and '2.3 ГБ' in t and 'сайт и демо встанут' in t


def test_main_proba_ne_pishet(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(S, 'izmerit', lambda: (92, 3000))
    monkeypatch.setattr(S, 'STATE', str(tmp_path / 'st.json'))
    monkeypatch.setattr(S, 'HOD', str(tmp_path / 'hod.txt'))
    sent = []
    monkeypatch.setattr(S, 'otpravit_tg', lambda m: sent.append(m) or True)
    assert S.main(['--proba']) == 0
    assert not sent and not (tmp_path / 'hod.txt').exists() and not (tmp_path / 'st.json').exists()
    assert 'trevoga' in capsys.readouterr().out


def test_main_trevoga_pishet_hod_i_sostoyanie(tmp_path, monkeypatch):
    monkeypatch.setattr(S, 'izmerit', lambda: (96, 1500))
    monkeypatch.setattr(S, 'STATE', str(tmp_path / 'st.json'))
    monkeypatch.setattr(S, 'HOD', str(tmp_path / 'hod.txt'))
    sent = []
    monkeypatch.setattr(S, 'otpravit_tg', lambda m: sent.append(m) or True)
    assert S.main([]) == 0
    assert len(sent) == 1 and 'отправлено' in (tmp_path / 'hod.txt').read_text()
    assert json.load(open(tmp_path / 'st.json'))['uroven'] == 95
    S.main([])                                              # сразу повторно — тишина
    assert len(sent) == 1
