"""Флаг «слова на листе» с пределом потоков (T-20261214-r3): заранее в тот же кэш, предел до движка, сбой не портит кэш."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import ocr_flag  # noqa: E402

# поддельный words_on_sheet: движок RapidOCR создаётся при чтении — записываем в кэш, какой предел он получил
WS = '''
import hashlib, json, os
CACHE = os.environ['WORDS_FLAGS_CACHE']
def words_cached(path):
    from rapidocr import RapidOCR
    params = RapidOCR(params={}).params
    c = json.load(open(CACHE)) if os.path.exists(CACHE) else {}
    c[hashlib.sha256(open(path, 'rb').read()).hexdigest()] = {'words': False, 'params': params}
    json.dump(c, open(CACHE, 'w'))
    return c
'''
RAPID = 'class RapidOCR:\n    def __init__(self, config_path=None, params=None):\n        self.params = params\n'


def stend(tmp_path, ws_text=WS):
    vdir, run, libs = tmp_path / 'snimok', tmp_path / 'run', tmp_path / 'libs'
    for d in (vdir, libs):
        d.mkdir()
    (vdir / 'words_on_sheet.py').write_text(ws_text, encoding='utf-8')
    (vdir / 'words_flags.json').write_text(json.dumps({'staryj': {'words': True}}), encoding='utf-8')
    (libs / 'rapidocr.py').write_text(RAPID, encoding='utf-8')
    (libs / 'cv2.py').write_text('def setNumThreads(n):\n    pass\n', encoding='utf-8')
    py = tmp_path / 'py'                                       # «питон ocr-trial»: тот же интерпретатор, поддельные библиотеки первыми
    py.write_text('#!%s\nimport runpy, sys\nsys.path.insert(0, %r)\nargv = [a for a in sys.argv[1:] if a not in ("-I", "-B")]\n'
                  'sys.argv = argv\nsys.dont_write_bytecode = True\nrunpy.run_path(argv[0], run_name="__main__")\n' % (sys.executable, str(libs)), encoding='utf-8')
    py.chmod(0o755)
    sheet = tmp_path / 'plan.png'
    sheet.write_bytes(b'list')
    return vdir, run, str(py), sheet


def test_flag_lozhitsya_v_kesh_progona_s_predelom(tmp_path):
    vdir, run, py, sheet = stend(tmp_path)
    assert ocr_flag.zapolnit(vdir, run, sheet, py) is True
    kesh = json.loads((run / 'words_flags.json').read_text(encoding='utf-8'))
    assert kesh['staryj'] == {'words': True}                    # кэш снимка сохранён, как у самого прогонщика
    novaya = next(v for k, v in kesh.items() if k != 'staryj')
    assert novaya['params']['EngineConfig.onnxruntime.intra_op_num_threads'] == 2
    assert sorted(p.name for p in vdir.iterdir()) == ['words_flags.json', 'words_on_sheet.py']   # в снимок ничего не пишем
    assert [p.name for p in run.iterdir()] == ['words_flags.json']


def test_sboj_ne_sozdayot_i_ne_portit_kesh(tmp_path):
    vdir, run, py, sheet = stend(tmp_path, 'raise RuntimeError("нет движка")\n')
    assert ocr_flag.zapolnit(vdir, run, sheet, py) is False
    assert list(run.iterdir()) == []                            # прогонщик сам скопирует кэш снимка и посчитает, как раньше
    (run / 'words_flags.json').write_text('{"a": 1}', encoding='utf-8')
    assert ocr_flag.zapolnit(vdir, run, sheet, py) is False
    assert (run / 'words_flags.json').read_text(encoding='utf-8') == '{"a": 1}'


def test_net_ocr_ili_fajla_nichego_ne_delaet(tmp_path):
    vdir, run, py, sheet = stend(tmp_path)
    assert ocr_flag.zapolnit(vdir, run, sheet, str(tmp_path / 'net-pitona')) is False
    assert ocr_flag.zapolnit(tmp_path / 'pusto', run, sheet, py) is False
    assert not run.exists()


def test_try_etazhi_schitaet_flag_do_progonshchika():
    src = (ROOT / 'tools' / 'floorplan' / 'try_etazhi.py').read_text(encoding='utf-8')
    shag = src[src.index('def agent_step('):]
    assert shag.index('flag_ocr_zaranee(ctx)') < shag.index('subprocess.Popen(cmd')
