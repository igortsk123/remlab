"""«Все предметы на месте» (директор 14.12): на первом фото «как на экране» молча пропали стулья, кресло и тумба — модели набора показа лежат только
в галерее, а выгрузка искала их в кэше и на сайте. Проверяем оба замка: модель берётся из галереи; чего-то нет в сцене — фото не снимаем и называем чего."""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import remlab_tmp             # noqa: E402 — временное теста на диске, не в /tmp (T-20261107-13)
remlab_tmp.use('test_scene_items_guard')
TMP = tempfile.mkdtemp(prefix='remlab-items-')
os.environ['SCENE3D_CACHE'] = os.path.join(TMP, 'cache')
import draft_render as DR      # noqa: E402
import render_exec as RE       # noqa: E402
import scene_inputs as SI      # noqa: E402


def test_model_only_in_gallery_is_taken():
    gallery, cache = os.path.join(TMP, 'gallery'), os.path.join(TMP, 'cache')
    os.makedirs(os.path.join(gallery, 'pokaz-1_2'))
    glb = os.path.join(gallery, 'pokaz-1_2', 'model.glb')
    open(glb, 'wb').write(b'g' * 2000)
    was = SI._gallery_dir, SI._mesh_cache_dir, DR.SCENE3D_CACHE, os.environ.get('MESH_HTTP')
    SI._gallery_dir, SI._mesh_cache_dir, DR.SCENE3D_CACHE = (lambda: gallery), (lambda: cache), cache
    os.environ['MESH_HTTP'] = 'http://127.0.0.1:9/none'      # сайт такой модели не отдаёт
    try:
        assert DR._scene3d_glb('pokaz-1_2') == glb
        assert DR._scene3d_glb('pokaz-9_9') is None
    finally:
        SI._gallery_dir, SI._mesh_cache_dir, DR.SCENE3D_CACHE = was[:3]
        os.environ.pop('MESH_HTTP') if was[3] is None else os.environ.update(MESH_HTTP=was[3])


class Qa:
    findings: list = []

    def preflight(self, dump, export, scene_dir):
        return {'findings': self.findings}


class Prep(RE.SceneExecutor):
    def __init__(self, root):
        super().__init__({'RENDER_WORK': os.path.join(TMP, 'work')})
        self.root, self.stored = root, 0

    def _prep_root(self):
        return self.root

    def _bundle(self, log):
        return TMP

    def _prep_key(self, snap, bundle, pr):
        return 'k'

    def _prepare_fresh(self, snap, job, log, pr, progress, timing):
        for d in ('scene', 'dump'):
            os.makedirs(os.path.join(job, d))
        return os.path.join(job, 'dump')

    def _prep_store(self, root, key, job):
        self.stored += 1


def lost(slot, code='NOT_IN_SCENE', level='error'):
    return {'level': level, 'code': code, 'slot': slot, 'why': ''}


def test_lost_item_stops_the_order_and_is_named():
    fake = Qa()
    was, RE._QA = RE._QA, fake
    gate = os.environ.get('RENDER_QA_GATE')
    os.environ['RENDER_QA_GATE'] = '0'          # выключатель ворот сторожа эту проверку не выключает
    try:
        ex = Prep(os.path.join(TMP, 'prep'))
        fake.findings = [lost('стул#0'), lost('стул 2#0'), lost('тв-тумба#0', 'GEOM_MISSING'), lost('стул#1'), lost('пол', 'SHELL_LOST'), lost('', 'NO_GLB')]
        try:
            ex._prepare({'scene_hash': 'a' * 64}, os.path.join(TMP, 'job1'), 'log', {}, lambda s: None, {})
        except RE.RenderError as e:
            assert e.code == 'items_missing'
            assert 'стул, стул 2, тв-тумба' in e.ru and '3 item' in e.en
        else:
            raise AssertionError('неполная сцена принята')
        assert ex.stored == 0                   # неполную сцену в кэш не кладём
        fake.findings = [lost('стул#0', level='warn')]
        ex._prepare({'scene_hash': 'a' * 64}, os.path.join(TMP, 'job2'), 'log', {}, lambda s: None, {})
        assert ex.stored == 1
    finally:
        RE._QA = was
        os.environ.pop('RENDER_QA_GATE') if gate is None else os.environ.update(RENDER_QA_GATE=gate)


if __name__ == '__main__':
    try:
        for name, fn in list(globals().items()):
            if name.startswith('test_'):
                fn()
                print('ok', name)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
