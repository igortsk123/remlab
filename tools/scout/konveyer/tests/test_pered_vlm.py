"""Перёд нейросетью (З1 плана konveyer-75-vse-01): разбор ответа, два запроса в разном порядке, кадры модели. Сеть не зовётся — ответ подменён."""
import numpy as np
from PIL import Image

from tools.scout.konveyer import postanovka as PO  # noqa: F401 — выставляет sys.path на tools/scout
from tools.scout.konveyer import pered_vlm as PV


def _foto():
    a = np.zeros((40, 60, 4), np.uint8)
    a[5:35, 10:50] = (200, 100, 50, 255)
    return a


def _kadry(n):
    return [Image.new('RGB', (PV.PX, PV.PX), (i * 40, 0, 0)) for i in range(n)]


def test_razbor_otveta():
    assert PV.razbor('{"nomer": 2, "confidence": 0.8}', 2) == (2, 0.8)
    assert PV.razbor('вот ответ: {"nomer": 3, "confidence": 0.9}', 2) == (None, 0.9)      # номер вне 1..n — нет ответа
    assert PV.razbor('не знаю', 2) == (None, 0.0)
    assert PV.razbor('', 4) == (None, 0.0)


def test_reshit_dva_zaprosa_soglasny():
    """Кадры идут то прямо, то в обратном порядке; ответ приводится к индексу кандидата. Модель «видит» кандидата 1."""
    vyzovy = []

    def fake(foto, kadry, role):
        vyzovy.append(len(kadry))
        # в прямом порядке кандидат 1 — кадр №2; в обратном (кадры [2,1,0]) кандидат 1 — кадр №2 из трёх
        return 2, 0.9
    r = PV.reshit(_foto(), _kadry(3), 'тумба', 0.6, sprosit=fake)
    assert r['zaprosov'] == 2 and vyzovy == [3, 3]
    assert r['indeks'] == 1 and r['uverennost'] == 0.9


def test_reshit_otvety_raznye_ne_reshaet():
    otv = iter([(1, 0.9), (1, 0.9)])                                                       # прямой: кандидат 0; обратный: кадр 1 = кандидат 1
    r = PV.reshit(_foto(), _kadry(2), 'комод', 0.6, sprosit=lambda f, k, role: next(otv))
    assert r['indeks'] is None and 'разошлись' in r['prichina']


def test_reshit_nizkaya_uverennost_ne_reshaet():
    otv = iter([(1, 0.9), (2, 0.5)])                                                       # согласны (кандидат 0), но уверенность 0,5 < 0,6
    r = PV.reshit(_foto(), _kadry(2), 'комод', 0.6, sprosit=lambda f, k, role: next(otv))
    assert r['indeks'] is None and '0.50' in r['prichina']


def test_reshit_set_nedostupna_ne_padaet():
    def boom(f, k, role):
        raise OSError('нет сети')
    r = PV.reshit(_foto(), _kadry(2), 'комод', 0.6, sprosit=boom)
    assert r['indeks'] is None and 'недоступна' in r['prichina'] and r['zaprosov'] == 0


def test_kadr_risuet_model():
    # коробка 1.4×0.6×0.5 м: кадр непустой, предмет по рамке, фон белый
    x, y, z = 0.7, 0.3, 0.25
    V = np.array([[sx * x, sy * y + y, sz * z] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)], float)
    F = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])
    im = PV.kadr(V, F, 20.0, 10.0)
    a = np.asarray(im)
    assert a.shape == (PV.PX, PV.PX, 3)
    assert (a < 250).any() and (a == 255).any()
    ys, xs = np.where((a < 250).any(2))
    assert xs.max() - xs.min() > ys.max() - ys.min()                                       # коробка шире, чем выше


def test_vlm_pered_vyklyuchen_pravilom():
    out = {'shagi': {}}
    R = dict(PO.DEFAULTS, vlm_pered=False)
    assert PO._vlm_pered(None, None, 0.0, [0, 2], [], _foto(), {'role': 'тумба'}, R, out, '.') is None
    assert 'pered_vlm' not in out['shagi'] and 'vlm_zaprosov' not in out


def test_reshit_net_klyucha_shljuza_ne_ubivaet_process():
    """draft_render.gw_key при пустом ключе делает SystemExit (не Exception) — постановка не должна падать, перёд остаётся спорным."""
    def net_klyucha(f, k, role):
        raise SystemExit('нет VERCEL_AI_GATEWAY_KEY')
    r = PV.reshit(_foto(), _kadry(2), 'комод', 0.6, sprosit=net_klyucha)
    assert r['indeks'] is None and 'недоступна' in r['prichina']


# draft_render на уровне модуля тянет planner.scene, а в job scout-render его нет (CI 13.12): в отдельном процессе вместо него
# пустышка — ключу планировщик не нужен, а sys.modules остальных тестов не трогаем.
_GW_KEY_V_PROCESSE = """
import sys, types
sys.path.insert(0, sys.argv[1])
planner, scene = types.ModuleType('planner'), types.ModuleType('planner.scene')
scene.Camera = scene.cameras_for = scene.clay_render = scene.compile_scene = type('Pustyshka', (), {})
planner.scene = scene
sys.modules.update({'planner': planner, 'planner.scene': scene})
import draft_render as DR
DR.HERE = sys.argv[2]
print(DR.gw_key())
"""


def test_gw_key_iz_worktree_bez_env(tmp_path):
    """Настоящий worktree без своего .env: ключ берётся из основной копии. k5-10 13.12: без этого перёд у двух товаров остался спорным."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    nashi = ('VERCEL_AI_GATEWAY_KEY', 'GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_INDEX_FILE')
    env = {k: v for k, v in os.environ.items() if k not in nashi}
    osn, wt = tmp_path / 'osn', tmp_path / 'wt'
    osn.mkdir()

    def git(*a):
        subprocess.run(['git', '-C', str(osn), '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', '-c', 'core.hooksPath=/dev/null', *a],
                       check=True, capture_output=True, env=env)

    git('init', '-q')
    git('commit', '-q', '--allow-empty', '-m', 't')
    git('worktree', 'add', '-q', '--detach', str(wt))
    for koren in (osn, wt):
        (koren / 'tools' / 'scout').mkdir(parents=True)
    (osn / 'tools' / 'scout' / '.env').write_text('VERCEL_AI_GATEWAY_KEY=iz-osnovnoj-kopii\n', encoding='utf-8')
    scout = Path(__file__).resolve().parents[2]
    r = subprocess.run([sys.executable, '-c', _GW_KEY_V_PROCESSE, str(scout), str(wt / 'tools' / 'scout')], capture_output=True, text=True, env=env, timeout=300)
    assert r.returncode == 0, r.stderr[-2000:]
    assert r.stdout.strip().splitlines()[-1] == 'iz-osnovnoj-kopii'
