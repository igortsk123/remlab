"""ОБВЯЗКА ТЕСТОВ ГЕРМЕТИЧНОГО ВЫГРУЗЧИКА: «герметичный = сторож чтений включён» (авария 14.12 — тесты шли без сторожа и были зелёными, а на службе каждый
новый кадр падал `inputs_undeclared`). Тест, которому нужен герметичный режим, входит в него только отсюда; порядок тот же, что у `export_scene.main_export`."""
import contextlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, os.path.join(HERE, '..', 'cycles_probe'))
sys.path.insert(0, os.path.join(HERE, '..', '..', '..', 'services', 'planner-solver'))
import draft_render as DR  # noqa: E402
import export_scene as ES  # noqa: E402
import read_guard as RG  # noqa: E402

OFF = dict(on=False, orient={}, demo_base='', violate=None, mesh_file=None, img_file=None, public_file=None)


@contextlib.contextmanager
def hermetic(job: str, D: dict | None = None):
    """Заказ в каталоге `job` под сторожем и с перехватчиками выгрузчика. → словарь, в который на выходе ляжет отчёт чтений (`reads-py.json`)."""
    D = {**(D or {}), 'hermetic': 1}
    scene = os.path.join(job, 'scene')
    os.makedirs(scene, exist_ok=True)
    report: dict = {}
    if not RG.begin(scene, D):
        raise AssertionError('сторож чтений не включился')
    try:
        DR.HERMETIC.update(ES.hermetic_hooks(D))
        yield report
    finally:
        DR.HERMETIC.update(OFF)
        report.update(RG.end(scene) or {})
