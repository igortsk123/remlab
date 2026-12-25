"""T-20261213-etazhi-12: задание чтения раннер берёт из `--prompt` или из своего снимка, а не по зашитому пути на чужой."""
import ast
import hashlib
import os
from pathlib import Path

SRC = (Path(__file__).resolve().parents[2] / 'tools' / 'floorplan' / 'etazhi' / 'run_sb100.agent.py').read_text(encoding='utf-8')


def _prochitat():
    fn = next(n for n in ast.walk(ast.parse(SRC)) if isinstance(n, ast.FunctionDef) and n.name == 'prochitat_prompt')
    ns = {'os': os, 'hashlib': hashlib}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), 'runner', 'exec'), ns)  # noqa: S102
    return ns['prochitat_prompt']


def _snimok(tmp_path, tekst):
    d = tmp_path / 'snap' / 'planwalk-src' / 'repo' / 'docs'
    d.mkdir(parents=True)
    (d / 'PROMPT.md').write_text(tekst, encoding='utf-8')
    return tmp_path / 'snap' / 'run_sb100.agent.py'


def test_bez_argumenta_chitaetsya_prompt_svoego_snimka(tmp_path):
    runner = _snimok(tmp_path, 'задание своего снимка\n')
    tekst, info = _prochitat()(None, str(runner))
    assert tekst == 'задание своего снимка\n'
    assert info['imya'] == 'PROMPT.md' and info['put'].startswith(str(tmp_path / 'snap'))
    assert info['sha256'] == hashlib.sha256(tekst.encode('utf-8')).hexdigest()


def test_argument_vazhnee_snimka_i_imya_s_sha_ot_prochitannogo_fajla(tmp_path):
    runner = _snimok(tmp_path, 'старое\n')
    v12 = tmp_path / 'v12.md'
    v12.write_text('новое\n', encoding='utf-8')
    tekst, info = _prochitat()(str(v12), str(runner))
    assert tekst == 'новое\n' and info['imya'] == 'v12.md'
    assert info['sha256'] == hashlib.sha256(v12.read_bytes()).hexdigest()


def test_net_prompta_v_snimke_ponyatnaya_oshibka(tmp_path):
    """Z118: снимок собран без закрытой папки — файла PROMPT.md нет: понятная остановка про закрытую папку, не голый traceback."""
    import pytest
    runner = tmp_path / 'snap' / 'run_sb100.agent.py'
    runner.parent.mkdir()
    with pytest.raises(FileNotFoundError, match='снимок собран без промптов'):
        _prochitat()(None, str(runner))


def test_pustoj_prompt_v_snimke_ne_podstavlyaetsya(tmp_path):
    import pytest
    runner = _snimok(tmp_path, '  \n')
    with pytest.raises(ValueError, match='пуст'):
        _prochitat()(None, str(runner))
    v12 = tmp_path / 'pusto.md'
    v12.write_text('', encoding='utf-8')
    with pytest.raises(ValueError, match='пуст'):
        _prochitat()(str(v12), str(runner))


def test_v_rannere_net_zashitogo_puti_k_promptu():
    zadaniya = [n for n in ast.walk(ast.parse(SRC)) if isinstance(n, ast.Constant) and isinstance(n.value, str)
                and n.value.startswith('/') and n.value.endswith('PROMPT.md')]
    assert zadaniya == []
