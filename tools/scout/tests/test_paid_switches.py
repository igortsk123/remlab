"""Сторож платных включателей (T-20261128 prewarm, Fable 28.11): `tools/scout/rules/paid-switches.json`.

Что проверяет:
 1. каждая переменная списка ЧИТАЕТСЯ в своём файле в форме `….get('VAR', <умолчание>) ==|!= '<on_value>'`; умолчание не равно «истине» (1/true/yes/on) —
    то есть в коде без переменной платная машина НЕ включается; сравнение — с `on_value` (форма `!= '0'` включает при пустой переменной — красный);
 2. исходник юнита службы включает её явно: строка `Environment=… VAR=1` (не в комментарии);
 3. ± контроль: подменённый текст с умолчанием «1» / `!= '0'` / без чтения / без строки в юните — функция проверки возвращает находки;
 4. служба кадров (`draft_service`): флаги «выкл»/нет/«0»/«true» — НЕ стартуют ни заготовка (`Prewarmer`, он может включить машину), ни постановщик тура; `RENDER_PREWARM=1` — оба;
    `RENDER_TOURWARM=1` — только постановщик тура (машину сам не включает).
Без сети и Salad: заготовка и гасилка подменены.
    python3 tools/scout/tests/test_paid_switches.py   (и pytest)"""
import json
import os
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(ROOT / 'services' / 'planner-solver'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_paid_switches')
os.environ.setdefault('INTERNAL_API_TOKEN', 'tok-test')
os.environ['RENDER_PREWARM_STATUS'] = os.path.join(tempfile.mkdtemp(), 'pw-status.json')

LIST = HERE.parent / 'rules' / 'paid-switches.json'
TRUTHY = {'1', 'true', 'yes', 'on'}


def read_re(env: str) -> 're.Pattern':
    return re.compile(r"(?:\.get|getenv)\(\s*['\"]" + re.escape(env) + r"['\"]\s*(?:,\s*([^)]*?))?\)\s*(==|!=)\s*['\"]([^'\"]*)['\"]")


def check_switch(sw: dict, on_value: str, code: str, unit: str | None) -> list:
    """→ список находок (пусто — чисто). `code` — текст файла с чтением, `unit` — текст исходника юнита (None — не проверять)."""
    out, env = [], sw['env']
    reads = read_re(env).findall(code)
    if not reads:
        out.append(f'{env}: чтение `.get(\'{env}\', …) ==|!= \'{on_value}\'` в {sw["file"]} не найдено')
    for dflt, op, lit in reads:
        d = (dflt or '').strip().strip('\'"')
        if lit != on_value:
            out.append(f'{env}: сравнение с «{lit}», а включает только «{on_value}» (форма `{op} \'{lit}\'` — не «включает только явная»: пустая переменная попадает в ветку «вкл»/умолчание не спасает)')
        if d.lower() in TRUTHY:
            out.append(f'{env}: умолчание в коде «{d}» — машина включится без переменной')
    want = sw.get('unit_value', on_value)          # что ставит боевая служба: по умолчанию «вкл»; «0» — выключено решением владельца (поле `unit_why`)
    if want != on_value and not sw.get('unit_why'):
        out.append(f'{env}: боевая служба держит «{want}» без `unit_why` — кто и когда так решил?')
    if unit is not None and re.findall(r'^\s*Environment=.*\b' + re.escape(env) + r'=(\S*)', unit, re.M) != [want]:
        out.append(f'{env}: в исходнике юнита {sw["unit"]} нет ровно одной строки `Environment=… {env}={want}`')
    return out


def load():
    return json.loads(LIST.read_text(encoding='utf-8'))


def test_list_shape():
    d = load()
    assert d['on_value'] == '1'
    names = [s['env'] for s in d['switches']]
    assert len(names) == len(set(names)) and {'TRIAL_TOUR_WARM', 'RENDER_PREWARM', 'RENDER_TOURWARM'} <= set(names), names
    for s in d['switches']:
        for k in ('env', 'enables', 'file', 'unit'):
            assert s.get(k), (s.get('env'), k)
        assert (ROOT / s['file']).is_file() and (ROOT / s['unit']).is_file(), s


def test_every_switch_off_by_default_and_unit_enables_it():
    d = load()
    bad = []
    for s in d['switches']:
        bad += check_switch(s, d['on_value'], (ROOT / s['file']).read_text(encoding='utf-8'), (ROOT / s['unit']).read_text(encoding='utf-8'))
    assert not bad, '\n'.join(bad)


def test_control_default_on_is_red():
    sw = {'env': 'X_PAID', 'file': 'f.py', 'unit': 'u.service'}
    unit = 'Environment=X_PAID=1\n'
    assert check_switch(sw, '1', "if os.environ.get('X_PAID', '0') == '1':\n", unit) == []                       # + контроль: чисто
    assert check_switch(sw, '1', "if os.environ.get('X_PAID', '0') != '1':\n    return\n", unit) == []         # форма «!= on_value → выход» — тоже выкл по умолчанию
    assert check_switch(sw, '1', "if os.environ.get('X_PAID', '1') == '0':\n", unit)                            # умолчание «1», сравнение с «0» — красный (так было у TRIAL_TOUR_WARM)
    assert check_switch(sw, '1', "if os.environ.get('X_PAID', '1') == '1':\n", unit)                            # умолчание «1» — красный
    assert check_switch(sw, '1', "if os.environ.get('X_PAID') != '0':\n", unit)                                 # `!= '0'` без умолчания включает при пустой — красный
    assert check_switch(sw, '1', "x = 1\n", unit)                                                               # чтения нет — красный (переменную переименовали, список устарел)
    assert check_switch(sw, '1', "if os.environ.get('X_PAID', '0') == '1':\n", '# Environment=X_PAID=1\n')    # в юните только комментарий — красный
    assert check_switch(sw, '1', "if os.environ.get('X_PAID', '0') == '1':\n", 'Environment=OTHER=1\n')        # юнит без переменной — красный


def test_control_unit_value_off():
    sw = {'env': 'X_PAID', 'file': 'f.py', 'unit': 'u.service', 'unit_value': '0', 'unit_why': 'только по нажатию'}
    code = "if os.environ.get('X_PAID', '0') == '1':\n"
    assert check_switch(sw, '1', code, 'Environment=X_PAID=0\n') == []
    assert check_switch(sw, '1', code, 'Environment=X_PAID=1\n')                                    # служба снова включает — красный
    assert check_switch(sw, '1', code, 'Environment=X_PAID=0\nEnvironment=X_PAID=1\n')             # вторая строка перебивает — красный
    assert check_switch({**sw, 'unit_why': ''}, '1', code, 'Environment=X_PAID=0\n')                # выключено без причины — красный


def test_photo_machine_only_by_button():
    assert {s['env']: s.get('unit_value') for s in load()['switches']} == {'TRIAL_TOUR_WARM': '0', 'RENDER_PREWARM': '0', 'RENDER_TOURWARM': '0'}


# ——— служба кадров: заготовка и гасилка стартуют вместе и только по «1»

def _import_ds():
    import draft_service as DS
    return DS


def test_service_flags_default_off_and_exactly_one():
    DS = _import_ds()
    for env, want in (({}, (False, False)), ({'RENDER_PREWARM': '0'}, (False, False)), ({'RENDER_PREWARM': ''}, (False, False)),
                      ({'RENDER_PREWARM': 'true'}, (False, False)), ({'RENDER_PREWARM': '2'}, (False, False)), ({'RENDER_PREWARM': '1'}, (True, True)),
                      ({'RENDER_TOURWARM': '0'}, (False, False)), ({'RENDER_TOURWARM': ''}, (False, False)), ({'RENDER_TOURWARM': 'true'}, (False, False)),
                      ({'RENDER_TOURWARM': '2'}, (False, False)), ({'RENDER_TOURWARM': 'yes'}, (False, False)),
                      ({'RENDER_TOURWARM': '1'}, (False, True)),                                    # только постановщик тура: заготовка (она включает машину) не стартует
                      ({'RENDER_TOURWARM': '1', 'RENDER_PREWARM': '0'}, (False, True)), ({'RENDER_TOURWARM': '0', 'RENDER_PREWARM': '1'}, (True, True)),
                      ({'RENDER_TOURWARM': '1', 'RENDER_PREWARM': '1'}, (True, True))):
        assert DS._render_warm_flags(env) == want, (env, DS._render_warm_flags(env))


class _Spy:
    """Подмена `Prewarmer` и `TourWarmer`: считаем, кто создан и запущен (запуск заготовки — единственный путь к `turn_on('prewarm')`)."""
    made = []

    def __init__(self, *a, **k):
        self.name = type(self).__name__
        _Spy.made.append(self.name)

    def start(self):
        _Spy.made.append(self.name + '.start')


class _FakePrewarmer(_Spy):
    pass


class _FakeTourWarmer(_Spy):
    pass


def _run_start(DS, prewarm, tourwarm):
    import types
    _Spy.made = []
    saved = {k: sys.modules.get(k) for k in ('render_prewarm', 'render_tour')}
    sys.modules['render_prewarm'] = types.SimpleNamespace(Prewarmer=_FakePrewarmer)
    sys.modules['render_tour'] = types.SimpleNamespace(TourWarmer=_FakeTourWarmer)
    old_cy, old_lo = DS._cy, DS._legacy_order
    Q = types.SimpleNamespace()

    class Ex:
        def machine(self):
            return object()
    DS._cy = lambda: {'q': Q, 'ex': Ex(), 'versions': {}}
    try:
        DS._render_prewarm_start(prewarm, tourwarm)
    finally:
        DS._cy = old_cy
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    return list(_Spy.made), Q


def test_service_start_flag_off_starts_neither_flag_on_starts_both():
    DS = _import_ds()
    made, Q = _run_start(DS, *DS._render_warm_flags({}))
    assert made == [] and not hasattr(Q, 'prewarm') and not hasattr(Q, 'tourwarm'), made          # выкл: ни заготовки (она включает машину), ни гасилки
    made, Q = _run_start(DS, *DS._render_warm_flags({'RENDER_PREWARM': '0'}))
    assert made == [], made
    made, Q = _run_start(DS, *DS._render_warm_flags({'RENDER_PREWARM': '1'}))
    assert made == ['_FakePrewarmer', '_FakePrewarmer.start', '_FakeTourWarmer', '_FakeTourWarmer.start'], made   # «1»: оба
    assert Q.prewarm.name == '_FakePrewarmer' and Q.tourwarm.name == '_FakeTourWarmer'
    made, Q = _run_start(DS, *DS._render_warm_flags({'RENDER_TOURWARM': '1'}))
    assert made == ['_FakeTourWarmer', '_FakeTourWarmer.start'] and not hasattr(Q, 'prewarm'), made   # только тур: `Prewarmer` (он МОЖЕТ включить машину) не создан
    assert Q.tourwarm.name == '_FakeTourWarmer'


def test_main_block_uses_flags_helper():
    """Старт службы читает флаги только через `_render_warm_flags` (одна точка умолчания) и не запускает поток при выкл."""
    src = (HERE.parent / 'draft_service.py').read_text(encoding='utf-8')
    assert "_pw_on, _tw_on = _render_warm_flags()" in src and 'if _pw_on or _tw_on:' in src
    assert "environ.get('RENDER_PREWARM'" not in src.replace("env.get('RENDER_PREWARM', '0')", '')
    assert "environ.get('RENDER_TOURWARM'" not in src.replace("env.get('RENDER_TOURWARM', '0')", '')


if __name__ == '__main__':
    n = 0
    for k, v in sorted(globals().items()):
        if k.startswith('test_') and callable(v):
            v()
            n += 1
            print('  ok ', k)
    print(f'ИТОГ: {n} проверок OK')
