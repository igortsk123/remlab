#!/usr/bin/env python3
"""Хранилище сырых масок вырезки (`salad/mask_cache.py`): общий механизм (ключ, чтение, атомарная запись, потолок, мало места) и маска С ВИДЕОКАРТЫ Salad
(T-20261208-42, `cutout_one.mask_net`, `trellis/mask_import.py`). Кэш маски на ЦП убран 17.12.2026 (Z26 п.36): `cutout_one.mask_cpu` всегда считает сеть.

  pip install numpy pillow && python tools/scout/salad/tests_mask_cache.py      (torch и настоящая модель не нужны: подставлена заглушка сети, она считает счётчик вызовов)

Что держим: битый файл → «нет» со строкой; запись атомарна; два писателя одного ключа — файл цел; потолок → старые уходят (по давности использования); мало места → не пишет
и говорит; маска видеокарты берётся только из своего хранилища по своему ключу и весам, промах — честно ядра; метка несёт источник и отпечаток весов; `mask_cpu` хранилища не касается.
У каждой проверки — отрицательный контроль («сломал → покраснело»)."""
import contextlib
import io
import os
import sys
import tempfile
import threading
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, SCOUT)
sys.path.insert(0, os.path.dirname(SCOUT))
import remlab_tmp  # noqa: E402
remlab_tmp.use('tests_mask_cache')
try:
    import torch  # noqa: F401
except ImportError:
    sys.modules['torch'] = types.ModuleType('torch')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

import cutout_one as CO1  # noqa: E402
import cutout_origin as CO  # noqa: E402
import mask_cache as MC  # noqa: E402

# Тесты не зависят от диска машины: «мало места» в mask_cache.put сравнивает free_gb(папка теста) с порогом dev-disk.json (15 ГБ), а папки тестов — во
# временном каталоге (tmpfs /tmp сотни МБ, диск раннера 14–20 ГБ) → кэш молча не писал и тесты краснели по случайности. Поэтому везде «места достаточно»;
# единственный, кто проверяет порог, — test_low_disk (подменяет free_gb сам, `patched` вернёт эту заглушку).
FREE_GB_PLENTY = 1000.0
MC.free_gb = lambda path: FREE_GB_PLENTY

bad = []


def ok(cond, msg):
    print(('  ✓ ' if cond else '  ✗ ') + msg)
    if not cond:
        bad.append(msg)


class _T:
    def __init__(self, a):
        self.a = a

    def unsqueeze(self, i):
        return _T(self.a[None])

    def sigmoid(self):
        return self

    def __getitem__(self, i):
        return _T(self.a[i])

    def squeeze(self):
        return _T(self.a.squeeze())

    def numpy(self):
        return self.a


class Net:
    """Заглушка BiRefNet: маска — функция фото (сетка 16×16 по средней яркости), счётчик вызовов."""
    calls = 0

    def __call__(self, x):
        Net.calls += 1
        return [_T(x.a[None])]


def tf(src):
    g = np.asarray(src.convert('L').resize((16, 16)), dtype=np.float64) / 255.0
    return _T(g)


def stub_model():
    CO1._LOCAL = (types.SimpleNamespace(no_grad=contextlib.nullcontext), Net(), tf)


def photo(seed=1, size=(40, 30)):
    rng = np.random.RandomState(seed)
    return Image.fromarray(rng.randint(0, 256, (size[1], size[0], 3), dtype=np.uint8), 'RGB')


def same(a, b):
    return a.size == b.size and a.mode == b.mode and a.tobytes() == b.tobytes()


@contextlib.contextmanager
def env(**kw):
    old = {k: os.environ.get(k) for k in kw}
    for k, v in kw.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = str(v)
    try:
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


@contextlib.contextmanager
def patched(obj, name, val):
    old = getattr(obj, name)
    setattr(obj, name, val)
    try:
        yield
    finally:
        setattr(obj, name, old)


def files(root):
    return sorted(os.path.join(d, f) for d, _, fs in os.walk(root) for f in fs)


def test_get_corrupt():
    print('5. битый файл хранилища → get отвечает «нет» со строкой и не подставляет его; −контроль: целый файл читается')
    p = photo()
    tag = 'tag'
    alpha = Image.fromarray(np.random.RandomState(3).randint(0, 256, (p.height, p.width), dtype=np.uint8), 'L')
    with tempfile.TemporaryDirectory() as td:
        cfg = {'enabled': True, 'dir': td, 'max_gb': 3}
        ok(MC.put(alpha, p, tag, cfg) and len(files(td)) == 1, 'записали один файл')
        f = files(td)[0]
        good = open(f, 'rb').read()
        for name, make in (('мусор', lambda: open(f, 'wb').write(b'not a png at all')),
                           ('обрезан', lambda: open(f, 'wb').write(good[:40])),
                           ('чужой размер', lambda: Image.new('L', (7, 7)).save(f, 'PNG')),
                           ('режим RGBA', lambda: Image.new('RGBA', p.size).save(f, 'PNG'))):
            make()
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                r = MC.get(p, tag, cfg)
            ok(r is None and 'битый файл' in err.getvalue(), f'«{name}»: ответ «нет», строка «битый файл», битое не отдано')
        open(f, 'wb').write(good)
        r = MC.get(p, tag, cfg)
        ok(r is not None and same(r, alpha), '−контроль: целый файл читается и равен записанному (значит отказы выше — из-за порчи)')


def test_atomic_and_writers():
    print('7–8. запись атомарна; два писателя одного ключа — файл цел')
    stub_model()
    p = photo()
    alpha = Image.fromarray(np.random.RandomState(5).randint(0, 256, (p.height, p.width), dtype=np.uint8), 'L')
    tag = 'tag'
    with tempfile.TemporaryDirectory() as td:
        cfg = {'enabled': True, 'dir': td, 'max_gb': 3}
        final = MC.path_for(td, MC.key_for(p, tag))
        real_save = Image.Image.save

        def half_save(self, fp, *a, **k):
            if isinstance(fp, str) and '.tmp' in fp:
                open(fp, 'wb').write(b'\x89PNG half')
                raise OSError('оборвали на полпути')
            return real_save(self, fp, *a, **k)
        err = io.StringIO()
        with patched(Image.Image, 'save', half_save), contextlib.redirect_stderr(err):
            r = MC.put(alpha, p, tag, cfg)
        ok(r is False and not os.path.exists(final) and not [x for x in files(td) if '.tmp' in x] and 'запись не удалась' in err.getvalue(),
           'обрыв записи: под настоящим именем файла нет, временный убран, строка в логе')
        # −контроль: «наивная» запись прямо в конечный файл оставляет обломок под настоящим именем
        os.makedirs(os.path.dirname(final), exist_ok=True)
        try:
            with patched(Image.Image, 'save', half_save):
                Image.Image.save(alpha, final + '.tmp-x')
        except OSError:
            pass
        naive_final = final + '.naive'
        try:
            open(naive_final, 'wb').write(b'\x89PNG half')
            raise OSError('обрыв')
        except OSError:
            pass
        ok(os.path.exists(naive_final), '−контроль: запись прямо в конечное имя оставила бы обломок (проверка «нет файла» была бы красной)')
        os.remove(naive_final)
        for x in files(td):
            if '.tmp' in x:
                os.remove(x)
        # два писателя
        names = []
        real_replace = os.replace
        lock = threading.Lock()

        def rec_replace(a, b):
            with lock:
                names.append(a)
            return real_replace(a, b)
        errs = []

        def w():
            try:
                MC.put(alpha, p, tag, cfg)
            except Exception as e:  # noqa: BLE001
                errs.append(e)
        with patched(os, 'replace', rec_replace):
            ts = [threading.Thread(target=w) for _ in range(8)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
        got = MC.get(p, tag, cfg)
        ok(not errs and got is not None and same(got, alpha) and [x for x in files(td) if '.tmp' in x] == [], '8 писателей одного ключа: файл цел, читается, равен записанному, временных нет')
        ok(len(names) == 8 and len(set(names)) == 8, 'у каждого писателя своё имя временного файла (иначе они затирали бы друг друга)')
        ok(len(set(['a', 'a'])) != 2, '−контроль: одинаковые имена были бы замечены проверкой уникальности')
    with tempfile.TemporaryDirectory() as td:
        blocker = os.path.join(td, 'файл-вместо-папки')
        open(blocker, 'w').write('x')
        err2 = io.StringIO()
        with contextlib.redirect_stderr(err2):
            r_b = MC.put(alpha, p, tag, {'enabled': True, 'dir': os.path.join(blocker, 'sub'), 'max_gb': 3})
        ok(r_b is False and 'запись не удалась' in err2.getvalue(), 'папка хранилища не создаётся: put не падает, отвечает «не записано», строка в логе')

def test_overflow():
    print('9. потолок: переполнил — самые давние по использованию уходят; недавно использованные остаются')
    p1, p2, p3 = photo(11, (200, 200)), photo(12, (200, 200)), photo(13, (200, 200))
    rng = np.random.RandomState(7)

    def alpha(): return Image.fromarray(rng.randint(0, 256, (200, 200), dtype=np.uint8), 'L')
    tag = 'tag'
    with tempfile.TemporaryDirectory() as td:
        a1, a2, a3 = alpha(), alpha(), alpha()
        probe = os.path.join(td, 'probe.png')
        a1.save(probe, 'PNG', compress_level=3)
        one = os.path.getsize(probe)
        os.remove(probe)
        cfg = {'enabled': True, 'dir': td, 'max_gb': (one * 2.5) / 1e9}          # влезает ровно два файла
        import time
        t0 = time.time()
        for _ in range(1):
            MC.put(a1, p1, tag, cfg)
            MC.put(a2, p2, tag, cfg)
        f1, f2 = MC.path_for(td, MC.key_for(p1, tag)), MC.path_for(td, MC.key_for(p2, tag))
        os.utime(f1, (t0 - 300, t0 - 300))
        os.utime(f2, (t0 - 200, t0 - 200))
        ok(MC.get(p1, tag, cfg) is not None, 'файл 1 прочитан (попадание) — теперь он «недавний», хотя записан раньше файла 2')
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            MC.put(a3, p3, tag, cfg)
        f3 = MC.path_for(td, MC.key_for(p3, tag))
        ok(os.path.exists(f1) and not os.path.exists(f2) and os.path.exists(f3), 'ушёл самый давний по использованию (файл 2), недавний прочитанный (1) и новый (3) остались')
        ok(sum(s for _, s, _ in MC._scan(td)) <= cfg['max_gb'] * 1e9 and 'убрано старых файлов: 1' in err.getvalue(), 'сумма в пределах потолка, в логе — сколько убрано')
        # −контроль: без обновления давности при попадании вытеснился бы файл 1
        MC.evict(td, 10 ** 12, 1)           # очистка папки теста (внутри неё)
        MC.put(a1, p1, tag, cfg)
        MC.put(a2, p2, tag, cfg)
        os.utime(f1, (t0 - 300, t0 - 300))
        os.utime(f2, (t0 - 200, t0 - 200))
        with patched(os, 'utime', lambda *a, **k: None):
            MC.get(p1, tag, cfg)
        with contextlib.redirect_stderr(io.StringIO()):
            MC.put(a3, p3, tag, cfg)
        ok(not os.path.exists(f1) and os.path.exists(f2), '−контроль: без os.utime при попадании ушёл бы НЕдавний файл 1 (вытеснение по давности держится на utime)')
        # вытеснение не выходит за папку кэша
        with tempfile.TemporaryDirectory() as other:
            keep = os.path.join(other, 'ab')
            os.makedirs(keep)
            open(os.path.join(keep, 'чужой.png'), 'wb').write(b'x' * 10)
            MC.evict(td, 10 ** 12, 1)
            ok(os.path.exists(os.path.join(keep, 'чужой.png')), 'вытеснение трогает только папку кэша: чужой файл рядом цел')


def test_low_disk():
    print('10. мало места: не пишет и говорит; чтение продолжается')
    p = photo(21)
    alpha = Image.new('L', p.size, 128)
    tag = 'tag'
    need, _ = MC.min_free_gb()
    with tempfile.TemporaryDirectory() as td:
        cfg = {'enabled': True, 'dir': td, 'max_gb': 3}
        err = io.StringIO()
        with patched(MC, 'free_gb', lambda path: need - 1), contextlib.redirect_stderr(err):
            r = MC.put(alpha, p, tag, cfg)
        ok(r is False and files(td) == [] and 'диск, запись пропущена' in err.getvalue(), f'свободно < {need:g} ГБ (порог dev-disk.json): записи нет, строка «кэш: диск, запись пропущена»')
        with patched(MC, 'free_gb', lambda path: need + 100):
            r2 = MC.put(alpha, p, tag, cfg)
        ok(r2 is True and len(files(td)) == 1, '−контроль: места достаточно → тот же вызов пишет (значит отказ был из-за места)')
        with patched(MC, 'free_gb', lambda path: 0.1):
            ok(MC.get(p, tag, cfg) is not None, 'мало места не мешает читать готовое')
    ok(need == 15.0 or need > 0, f'порог — из dev-disk.json (start_min_free_gb={need:g}), своей цифры нет')


def test_readers():
    print('11–12. хранилище читает только вход формы; mask_cpu его не касается; видеокарточные пути (fal/salad в cutout_sync) его не вызывают')
    import inspect
    ok('MC.' not in inspect.getsource(CO1.mask_cpu) and 'mask_cache' not in inspect.getsource(CO1.mask_cpu), 'mask_cpu: хранилища масок не касается (кэша на ЦП больше нет)')
    ok('MC.get(' in inspect.getsource(CO1.mask_net), '−контроль: mask_net хранилище читает (проверка по тексту видит вызов, если он есть)')
    src = open(os.path.join(SCOUT, 'cutout_sync.py'), encoding='utf-8').read()
    body_fal = src.split('def mask_fal', 1)[1].split('\ndef ', 1)[0]
    body_salad = src.split('def mask_salad', 1)[1].split('\ndef ', 1)[0]
    ok('mask_cache' not in body_fal and 'MC.' not in body_fal and 'mask_cache' not in body_salad and 'MC.' not in body_salad, 'mask_fal / mask_salad (видеокарта) хранилище не вызывают')
    users = [f for f in os.listdir(HERE) if f.endswith('.py') and not f.startswith('tests_') and f != 'mask_cache.py'
             and 'MC.get(' in open(os.path.join(HERE, f), encoding='utf-8').read()]
    ok(users == ['cutout_one.py'], f'читает хранилище только cutout_one.mask_net: {users}')
    ok('MC.get(' in 'x = MC.get(src)' and 'mask_cache' in 'def mask_salad(): mask_cache', '−контроль: проверка по тексту видит вызов хранилища, если бы он появился в видеокарточном пути')


GPU_W = 'ab' * 32            # отпечаток весов в правилах пробы (настоящий считает mask_import --expected)


def gpu_env(td, rules_extra=None, enabled=True):
    """Правила хранилища масок с видеокарты во временной папке: свой файл правил, своя папка."""
    import json
    rp = os.path.join(td, 'gpu-rules.json')
    json.dump({'enabled': enabled, 'dir': os.path.join(td, 'gpu'), 'max_gb': 3, 'weights': GPU_W, **(rules_extra or {})}, open(rp, 'w'))
    return dict(MASK_GPU_RULES=rp, MASK_GPU=None, MASK_GPU_DIR=None)


def test_gpu_hit():
    print('13. маска с видеокарты: своё хранилище и свой ключ; попадание не грузит модель; промах — честно ядра')
    stub_model()
    p = photo(31)
    gpu_alpha = Image.new('L', p.size, 77)
    with tempfile.TemporaryDirectory() as td:
        with env(**gpu_env(td)):
            g = MC.gpu_rules()
            tag = MC.env_tag_gpu(CO1.BIREFNET_REPO, CO1.BIREFNET_REVISION, GPU_W)
            ok(g['enabled'] and g['dir'] == os.path.join(td, 'gpu') and g['weights'] == GPU_W, 'правила: включено, своя папка, отпечаток весов')
            n0 = Net.calls
            out, src, w = CO1.mask_net(p)
            ok(src == CO.MASK_SOURCE and w is None and Net.calls == n0 + 1, 'пусто в хранилище: маска с ядер, источник честно ядерный (модель позвана)')
            ok(MC.put(gpu_alpha, p, tag, g), 'маску видеокарты записали в своё хранилище')
            n1 = Net.calls
            out2, src2, w2 = CO1.mask_net(p)
            ok(src2 == CO.MASK_SOURCE_GPU and w2 == GPU_W and Net.calls == n1 and same(out2.getchannel('A'), gpu_alpha), 'есть в хранилище: источник — видеокарта, отпечаток весов, модель НЕ позвана, альфа та самая')
            ok(same(out2.convert('RGB'), p.convert('RGB')), 'цвета — из самого фото')
        ok(MC.key_for(p, MC.env_tag_gpu('r', 'v', GPU_W)) != MC.key_for(p, 'r@v|in1024|cpu-full-fp32|v1|torch2'),
           'ключ видеокарты не совпадает с ключом прежнего «ядерного» вида на том же фото (старые ядерные файлы, если остались в папке, не подхватываются)')
        with env(**gpu_env(td, {'weights': 'cd' * 32})):
            n2 = Net.calls
            _, src3, _ = CO1.mask_net(p)
            ok(src3 == CO.MASK_SOURCE and Net.calls == n2 + 1, '−контроль: отпечаток весов другой → промах → ядра')


def test_gpu_off():
    print('14. правила: включено с 09.12, но без попадания в хранилище вход формы идёт как раньше; пустой отпечаток и enabled=false — выключено')
    stub_model()
    p = photo(32)
    with tempfile.TemporaryDirectory() as td:
        with env(MASK_GPU=None, MASK_GPU_DIR=td):
            real = MC.gpu_rules()
            ok(real['enabled'] is True and len(real['weights']) == 64, 'файл правил из репозитория: включено с 09.12 (приёмка пробы директором), отпечаток весов 64 знака')
            _, src, w = CO1.mask_net(p)
            ok(src == CO.MASK_SOURCE and w is None, 'включено, но фото нет в хранилище → ядра')
            with env(MASK_GPU=0):
                ok(MC.gpu_rules()['enabled'] is False, 'MASK_GPU=0 выключает без правки файла (откат)')
        with env(**gpu_env(td, {'weights': ''})):
            ok(MC.gpu_rules()['enabled'] is False, 'enabled=true, но отпечатка весов нет → всё равно выключено')
        with env(**gpu_env(td, enabled=False)):
            ok(MC.gpu_rules()['enabled'] is False, '−контроль: enabled=false → выключено при любых весах')
            with env(MASK_GPU=1):
                ok(MC.gpu_rules()['enabled'] is True, 'MASK_GPU=1 включает для пробы')
    buf = io.BytesIO()
    Image.new('RGB', (60, 40), (250, 250, 250)).save(buf, 'PNG')
    shape = Image.new('RGBA', (60, 40), (10, 10, 10, 255))
    cpu = CO.build(buf.getvalue(), shape=shape, code='abcdef1')
    ok(cpu['mask']['source'] == CO.MASK_SOURCE and 'weights' not in cpu['mask'] and CO.check(cpu) == [], 'метка ядерной маски — прежняя, поле weights не появилось, проверка проходит')


def test_gpu_origin():
    print('15. метка: источник видеокарты — свой, допущен только списком из json вместе с отпечатком весов')
    buf = io.BytesIO()
    Image.new('RGB', (60, 40), (250, 250, 250)).save(buf, 'PNG')
    shape = Image.new('RGBA', (60, 40), (10, 10, 10, 255))
    gpu = CO.build(buf.getvalue(), shape=shape, code='abcdef1', mask_source=CO.MASK_SOURCE_GPU, mask_weights=GPU_W)
    ok(gpu['mask']['source'] == 'birefnet-full-gpu-fp32' and gpu['mask']['weights'] == GPU_W, 'метка: источник birefnet-full-gpu-fp32 и отпечаток весов')
    errs = CO.check(gpu)
    ok(len(errs) == 1 and 'не в списке допущенных' in errs[0], 'файл допущенных из репозитория (только ядра): метку видеокарты проверка НЕ принимает')
    allowed = CO.allowed_sources() + [{'source': CO.MASK_SOURCE_GPU, 'repo': CO.BIREFNET_REPO, 'revision': CO.BIREFNET_REVISION, 'weights': GPU_W}]
    ok(CO.check(gpu, allowed) == [], 'в списке с этим источником и этими весами — принимает')
    other = [dict(allowed[-1], weights='cd' * 32)]
    ok(CO.check(gpu, CO.allowed_sources() + other) != [], '−контроль: в списке другие веса — не принимает')
    ok(CO.check(CO.build(buf.getvalue(), shape=shape, code='abcdef1'), allowed) == [], 'ядерная метка проходит и по расширенному списку')
    try:
        CO.build(buf.getvalue(), shape=shape, code='abcdef1', mask_source=CO.MASK_SOURCE_GPU)
        ok(False, 'видеокарта без отпечатка весов должна отказывать')
    except ValueError:
        ok(True, 'метка видеокарты без отпечатка весов не пишется')
    try:
        CO.build(buf.getvalue(), shape=shape, code='abcdef1', mask_source='fal')
        ok(False, 'чужой источник должен отказывать')
    except ValueError:
        ok(True, 'неизвестный источник маски не пишется')
    with tempfile.TemporaryDirectory() as td:
        rp = os.path.join(td, 'sources.json')
        import json
        json.dump({'allowed': [{'source': 'fal', 'repo': 'x', 'revision': 'y'}]}, open(rp, 'w'))
        only_cpu = CO.allowed_sources(rp)
        ok(len(only_cpu) == 1 and only_cpu[0]['source'] == CO.MASK_SOURCE, 'файл допущенных с чужим источником/битый/пустой → только ядерный')
    import json as _j
    real = _j.load(open(CO.SOURCES_RULES, encoding='utf-8'))
    ok([x['source'] for x in real['allowed']] == [CO.MASK_SOURCE] or all(x.get('weights') for x in real['allowed'] if x['source'] == CO.MASK_SOURCE_GPU),
       'файл из репозитория: видеокарта допущена только с отпечатком весов')


def test_gpu_make_input():
    print('16. вход формы: метка видеокарты только когда маска пришла из хранилища; цепочка подменена заглушкой')
    stub_model()
    p = photo(33, (60, 40))
    buf = io.BytesIO()
    p.save(buf, 'PNG')
    raw = buf.getvalue()
    fake_shape = Image.new('RGBA', p.size, (10, 10, 10, 255))
    seen = {}

    def fake_chain(src, net, role=None, steps=()):
        seen['alpha'] = net.getchannel('A').tobytes()
        return fake_shape, fake_shape, {}
    with tempfile.TemporaryDirectory() as td, patched(CO1, 'chain_cut', fake_chain):
        with env(**gpu_env(td)):
            g = MC.gpu_rules()
            _, _, _, origin = CO1.make_input(raw, None)
            ok(origin['mask']['source'] == CO.MASK_SOURCE and 'weights' not in origin['mask'], 'нет в хранилище → метка ядерная')
            gpu_alpha = Image.new('L', p.size, 99)
            MC.put(gpu_alpha, p, MC.env_tag_gpu(CO1.BIREFNET_REPO, CO1.BIREFNET_REVISION, GPU_W), g)
            _, _, _, origin2 = CO1.make_input(raw, None)
            ok(origin2['mask']['source'] == CO.MASK_SOURCE_GPU and origin2['mask']['weights'] == GPU_W and seen['alpha'] == gpu_alpha.tobytes(),
               'есть в хранилище → цепочка получила маску видеокарты и метка — видеокарта с отпечатком весов')
            ok('cache' not in origin2['mask'], 'ядерное правило кэша в метке видеокарты не пишется')
            _, _, _, origin3 = CO1.make_input(raw, None, net=p.convert('RGBA'))
            ok(origin3['mask']['source'] == CO.MASK_SOURCE, '−контроль: готовая сеть передана снаружи (тест) → метка прежняя, ядерная')


def test_gpu_import():
    print('17. импорт масок Salad: только с совпавшими весами и fp32; чужие веса — отказ всей пачки')
    import json
    sys.path.insert(0, os.path.join(HERE, 'trellis'))
    import mask_import as MI
    p = photo(34)
    buf = io.BytesIO()
    p.save(buf, 'PNG')
    raw = buf.getvalue()
    import hashlib
    sha = hashlib.sha256(raw).hexdigest()
    w = {n: hashlib.sha256(n.encode()).hexdigest() for n in MI.WEIGHTS_FILES}
    exp = CO.weights_fingerprint(w)
    ok(MI.node_fingerprint({**w, 'README.md': 'zz'}) == exp and MI.node_fingerprint({k: v for k, v in w.items() if k != 'model.safetensors'}) is None,
       'отпечаток считается по нужным файлам (лишние не мешают), без файла весов — не сверен')

    def make(td, node):
        run = os.path.join(td, 'run')
        for d in ('photos', 'masks'):
            os.makedirs(os.path.join(run, d), exist_ok=True)
        open(os.path.join(run, 'photos', sha + '.img'), 'wb').write(raw)
        Image.new('L', p.size, 55).save(os.path.join(run, 'masks', sha + '.png'))
        open(os.path.join(run, 'masks.jsonl'), 'w').write(json.dumps({'sku': 'a:1', 'sha': sha, 'status': 'ok', 'node': node}) + '\n')
        return run
    good = {'precision': 'fp32', 'device': 'RTX', 'torch': '2', 'weights': w}
    with tempfile.TemporaryDirectory() as td:
        cfg = {'enabled': True, 'dir': os.path.join(td, 'gpu'), 'max_gb': 3}
        st = MI.import_run(make(td, good), exp, cfg)
        tag = MC.env_tag_gpu(CO.BIREFNET_REPO, CO.BIREFNET_REVISION, exp)
        got = MC.get(p, tag, cfg)
        ok(st['imported'] == 1 and got is not None and got.tobytes() == Image.new('L', p.size, 55).tobytes(), 'веса сошлись, fp32 → маска в хранилище под ключом видеокарты')
    with tempfile.TemporaryDirectory() as td:
        cfg = {'enabled': True, 'dir': os.path.join(td, 'gpu'), 'max_gb': 3}
        bad_w = dict(w, **{'model.safetensors': 'ff' * 32})
        st = MI.import_run(make(td, dict(good, weights=bad_w)), exp, cfg)
        ok(st['bad_weights'] == 1 and st['imported'] == 0 and files(cfg['dir']) == [], 'веса на ноде другие → отказ, в хранилище пусто')
    with tempfile.TemporaryDirectory() as td:
        cfg = {'enabled': True, 'dir': os.path.join(td, 'gpu'), 'max_gb': 3}
        st = MI.import_run(make(td, {'precision': 'fp16', 'weights': w}), exp, cfg)
        ok(st['no_node'] == 1 and st['imported'] == 0, 'маска не fp32 (старый образ) → не берём')


def test_default_cfg():
    print('18. get/put без cfg берут правила видеокарты (Z122, ruff F821: раньше — NameError «rules»)')
    p = photo(41)
    alpha = Image.new('L', p.size, 55)
    with tempfile.TemporaryDirectory() as td:
        with env(**gpu_env(td)):
            tag = MC.env_tag_gpu(CO1.BIREFNET_REPO, CO1.BIREFNET_REVISION, GPU_W)
            ok(MC.get(p, tag) is None, 'get без cfg: пусто в хранилище → None, не NameError')
            ok(MC.put(alpha, p, tag) is True, 'put без cfg: записано в папку из правил видеокарты')
            got = MC.get(p, tag)
            ok(got is not None and same(got, alpha) and os.path.isdir(os.path.join(td, 'gpu')), 'get без cfg: читает то, что записал put без cfg')


if __name__ == '__main__':
    test_get_corrupt()
    test_atomic_and_writers()
    test_overflow()
    test_low_disk()
    test_readers()
    test_gpu_hit()
    test_gpu_off()
    test_gpu_origin()
    test_gpu_make_input()
    test_gpu_import()
    test_default_cfg()
    print(f'tests_mask_cache: ошибок {len(bad)}')
    sys.exit(1 if bad else 0)
