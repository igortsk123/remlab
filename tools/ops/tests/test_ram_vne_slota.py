"""Тяжёлый процесс вне очереди тяжёлых прогонов виден обходу (14.12: 9 ГБ мимо heavy-slot сняли чужие службы)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ram_vne_slota as R  # noqa: E402

PROCS = {
    10: (1, 9.0, '/x', 'python render.py'),        # вне очереди
    20: (1, 0.1, '/x', 'python3 heavy_slot.py'),   # держатель
    21: (20, 0.1, '/x', 'bash -c'),
    22: (21, 8.0, '/x', 'python внук держателя'),
    30: (1, 7.0, '/x', 'python сам держатель'),
    40: (1, 3.9, '/x', 'python меньше порога'),
}


def test_nahodit_tolko_vne_ocheredi():
    assert [x[0] for x in R.naiti(PROCS, {20, 30})] == [10]


def test_bez_derzhatelej_vse_tyazhyolye_i_porog():
    assert [x[0] for x in R.naiti(PROCS, set())] == [10, 22, 30]
    assert [x[0] for x in R.naiti(PROCS, set(), porog_gb=3.0)] == [10, 22, 30, 40]
    assert R.naiti({10: (1, 0.5, '/x', 'a')}, set()) == []


def test_derzhateli_iz_papki_zamkov(tmp_path):
    (tmp_path / 'holder').write_text('pid=20\nlabel=a\n', encoding='utf-8')
    (tmp_path / 'holder3').write_text('pid=30\n', encoding='utf-8')
    (tmp_path / 'holder2.tmp-1-2').write_text('pid=99\n', encoding='utf-8')
    (tmp_path / 'slot.lock').write_text('pid=77\n', encoding='utf-8')
    assert R.derzhateli(str(tmp_path)) == {20, 30}


def test_derzhateli_papka_s_tmp_v_puti(tmp_path):
    """Имя папки с «.tmp-» (TMPDIR cpu1) не прячет держателей: отбрасываются только временные ФАЙЛЫ holderN.tmp-…"""
    papka = tmp_path / 'x.tmp-1' / 'zamki'
    papka.mkdir(parents=True)
    (papka / 'holder').write_text('pid=20\n', encoding='utf-8')
    (papka / 'holder3').write_text('pid=30\n', encoding='utf-8')
    (papka / 'holder2.tmp-1-2').write_text('pid=99\n', encoding='utf-8')
    assert R.derzhateli(str(papka)) == {20, 30}


def test_zapusk_na_zhivoj_sisteme(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('HEAVY_SLOT_DIR', str(tmp_path))
    assert R.main(['--gb', '100000']) == 0 and '✓' in capsys.readouterr().out
    assert R.main(['--gb', '0']) == 1
    assert f'pid {os.getpid()} ' in capsys.readouterr().out
