"""T-20261202-8 (владелец TG 3223/3225/3229/3231): агент читает лист фоном с конца фазы komnaty, «строим» берёт готовый ответ по отпечатку входа; замер времени по шагам.

Тесты БЕЗ модели: агент (`te.agent_step`) подменён; «процесс агента фоном» отрабатывает тут же (подставной Popen зовёт `te.main(['agent-fon', …])` в этом процессе),
остановка группы — подменённый `os.killpg`. Пять обязательных случая плана советника (`otvet-parallel.md` § 4): совпал → агент не звался; не совпал → группа остановлена и агент
звался; фон rc ≠ 0 не берётся; «не план» → фона нет; выключатель выкл → путь прежний. Плюс: срок, потолок «≤ 2 сразу», очередь занята, равные файлы не переписываются,
строка «время шагов»."""
import json
import re
import signal
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(1, str(ROOT / 'tools' / 'ops'))
import try_etazhi as te  # noqa: E402
from test_try_etazhi import KOD_NE, L5, fake_chain, job_args, mk_ctx, refusal_chain, sheet  # noqa: E402,F401  (sheet — фикстура)

JOB = 'AbCdEfGhIjKlMnOpQrStUv'
SID = 'try-' + JOB[:16]
L6_OK = {'plan': 'yes', 'kind': 'floor_plan', 'what': 'план квартиры', 'rooms': L5['rooms'], 'dims': [], 'totals': []}
ON = {'TRIAL_AGENT_FON': '1'}


@pytest.fixture(autouse=True)
def _tiho(monkeypatch):
    prev = signal.getsignal(signal.SIGTERM)                       # `run_agent_fon` ставит свой SIGTERM — тесту не оставляем
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    monkeypatch.setattr(te, '_komnaty_ocr', lambda c, run=True: None)
    yield
    signal.signal(signal.SIGTERM, prev)


class SyncPopen:
    """Подставной Popen: «агент фоном» отрабатывает сразу, в этом процессе (как закончивший к «Далее»)."""
    log: list = []
    pid = 424242
    run = True

    def __init__(self, cmd, **kw):
        SyncPopen.log.append((cmd, kw))
        if SyncPopen.run:
            te.main(cmd[2:])


def patch_popen(monkeypatch, on_fon):
    """Подменить запуск процесса `agent-fon` (cmd[2] == 'agent-fon'); остальные процессы (переходник снимка, раннер-заглушка) — настоящие."""
    real = te.subprocess.Popen

    def fake(cmd, *a, **kw):
        if isinstance(cmd, (list, tuple)) and len(cmd) > 2 and cmd[2] == 'agent-fon':
            return on_fon(cmd, **kw)
        return real(cmd, *a, **kw)
    monkeypatch.setattr(te.subprocess, 'Popen', fake)


@pytest.fixture
def popen(monkeypatch):
    SyncPopen.log, SyncPopen.run, SyncPopen.pid = [], True, 424242
    patch_popen(monkeypatch, SyncPopen)
    return SyncPopen


class Mir:
    """Две фазы одного задания в одной папке + счётчики вызовов: `fon_agent` — агент фона, `build_agent` — агент «строим», `calls`."""

    def __init__(self, tmp_path, sheet, monkeypatch, kod_ne=False):
        self.tmp, self.sheet = tmp_path, sheet
        self.calls: list = []
        self.fon_calls: list = []
        self.chain = refusal_chain(tmp_path, self.calls, l6=L6_OK, kod=dict(KOD_NE, ne_plan=kod_ne))
        self.agent = self.chain['agent']                           # агент «строим»: пишет те же файлы, что настоящий
        fon_agent = fake_chain(tmp_path / 'fonagent', calls=self.fon_calls)['agent']
        self.fon_agent_fn = fon_agent
        monkeypatch.setattr(te, 'agent_step', lambda ctx: fon_agent(ctx))   # агент ФОНА (тело процесса `agent-fon` зовёт `te.agent_step`)
        self.wd = tmp_path / 'wd'

    def komnaty(self, hooks=True):
        ch = dict(self.chain)
        if hooks:
            ch['agent_fon_spawn'] = lambda c, a_: te.spawn_agent_fon(c, a_, env=ON, busy=lambda base: None)
        return te.run_job(job_args(self.tmp, self.sheet, phase='komnaty'), ch)

    def build(self, hooks=True, agent=None):
        def build_agent(ctx):
            self.calls.append('agent-build')
            return (agent or self.agent)(ctx)
        ch = dict(self.chain, agent=build_agent)
        if hooks:
            ch['agent_fon_vzyat'] = te.fon_vzyat
        return te.run_job(job_args(self.tmp, self.sheet, phase='build'), ch)

    @property
    def fon_dir(self) -> Path:
        return self.wd / 'etazhi' / te.FON_DIR


# ── пять случаев плана ────────────────────────────────────────────────────────────────────────────────────────

def test_fon_sovpal_agent_v_stroim_ne_zvalsya(tmp_path, sheet, monkeypatch, popen):
    m = Mir(tmp_path, sheet, monkeypatch)
    assert m.komnaty() == 0
    assert len(popen.log) == 1 and popen.log[0][0][2] == 'agent-fon' and popen.log[0][1]['start_new_session'] is True    # своя сессия: воркер процесс не ждёт и не гасит
    assert m.fon_calls == ['agent']                                                          # агент фона прочитал лист один раз
    st = json.loads((m.fon_dir / te.FON_START).read_text())
    assert st['pid'] == 424242 and (m.fon_dir / te.FON_OTPECHATOK).exists() and json.loads((m.fon_dir / te.FON_ITOG).read_text())['rc'] == 0
    assert m.build() == 0
    assert 'agent-build' not in m.calls and m.calls.count('labels5') == 2                    # агент «строим» не звался; подписи — как всегда в обеих фазах
    res = json.loads((m.wd / 'result.json').read_text(encoding='utf-8'))
    assert res['etazhi']['verdict'] == 'ready' and (m.wd / 'stage').read_text() == 'export'  # итог собран из ответа фона
    assert not (m.wd / 'etazhi' / te.FON_OTBROS).exists() and not (m.fon_dir / te.FON_OTBROS_REC).exists()


def test_fon_ne_sovpal_gruppa_ostanovlena_i_agent_zvalsya(tmp_path, sheet, monkeypatch, popen):
    m = Mir(tmp_path, sheet, monkeypatch)
    assert m.komnaty() == 0
    ot = json.loads((m.fon_dir / te.FON_OTPECHATOK).read_text())
    ot['kvartira_kn'] = {'K': 2, 'N': 3}                                                     # человек выбрал другую квартиру: вход фона уже не тот
    (m.fon_dir / te.FON_OTPECHATOK).write_text(json.dumps(ot))
    (m.fon_dir / te.FON_ITOG).unlink()                                                       # «фон ещё идёт»
    killed: list = []
    monkeypatch.setattr(te, '_fon_zhiv', lambda pid, wd=None: not killed)
    monkeypatch.setattr(te.os, 'killpg', lambda pid, sig: killed.append((pid, sig)))
    run = m.wd / 'etazhi' / 'run'
    assert (run / SID / 'opus' / 'answer.txt').exists() and (run / 'vlm2' / SID / 'calls.jsonl').exists()   # (подставной читатель кладёт calls.jsonl)
    assert m.build() == 0
    assert killed[0] == (424242, signal.SIGTERM)                                             # группа фона остановлена (своя группа, по pid из метки)
    assert 'agent-build' in m.calls                                                          # агент — как прежде
    why = json.loads((m.fon_dir / te.FON_OTBROS_REC).read_text())['why']
    assert why == 'otpechatok: kvartira_kn'                                                  # по расхождению видно, что именно
    assert (m.wd / 'etazhi' / te.FON_OTBROS / SID / 'opus' / 'answer.txt').exists()          # написанное фоном — рядом, не потеряно и не перемешано
    assert (run / 'vlm2' / SID / 'calls.jsonl').exists()                                     # кэш читателей подписей остался: платный вызов не повторяется
    assert (run / SID / 'opus' / 'answer.txt').read_text() == 'ответ агента'                 # в run/ — свежий ответ агента «строим»


@pytest.mark.parametrize('how', ['raises', 'no_answer'])
def test_fon_rc_ne_nol_ne_beryotsya(tmp_path, sheet, monkeypatch, popen, how):
    m = Mir(tmp_path, sheet, monkeypatch)
    if how == 'raises':
        def boom(ctx):
            raise te.EtazhiError('read_timeout', False, 'агент: срок вышел')
        monkeypatch.setattr(te, 'agent_step', boom)
    else:
        monkeypatch.setattr(te, 'agent_step', lambda ctx: 0)                                  # лимит: STOP-файла нет, ответа тоже
    assert m.komnaty() == 0
    itog = json.loads((m.fon_dir / te.FON_ITOG).read_text())
    assert (itog['rc'], itog['kod']) == ((3, 'read_timeout') if how == 'raises' else (0, None))
    assert m.build() == 0
    assert 'agent-build' in m.calls                                                          # чужой/пустой исход фона не берётся
    assert json.loads((m.fon_dir / te.FON_OTBROS_REC).read_text())['why'].startswith('fon_ne_dal_otveta: rc=%d' % itog['rc'])


def test_fon_ne_plan_fona_net(tmp_path, sheet, monkeypatch):
    patch_popen(monkeypatch, lambda *a, **k: pytest.fail('для «не план» фон не нужен'))
    m = Mir(tmp_path, sheet, monkeypatch, kod_ne=True)
    m.chain['labels6'] = lambda c: {'plan': 'no', 'kind': 'screenshot', 'what': 'снимок экрана', 'rooms': [], 'dims': [], 'totals': []}
    assert m.komnaty() == 0
    doc = json.loads((m.wd / te.EKRAN_FILE).read_text(encoding='utf-8'))
    assert doc['refusal'] == {'put': 'kod+chitatel'} and not m.fon_dir.exists()               # экран отказа есть, фона и метки нет


def test_fon_vyklyuchatel_vykl_put_prezhnij(tmp_path, sheet, monkeypatch):
    monkeypatch.delenv('TRIAL_AGENT_FON', raising=False)
    patch_popen(monkeypatch, lambda *a, **k: pytest.fail('выключатель выкл — процесс не запускается'))
    a_ = Mir(tmp_path / 'a', sheet, monkeypatch)
    monkeypatch.setattr(te, 'agent_step', lambda ctx: pytest.fail('агент фона не должен звать'))
    # со «строим»-крючками фона, но выкл
    ch = dict(a_.chain, agent_fon_spawn=lambda c, a2: te.spawn_agent_fon(c, a2, env={}, busy=lambda b: pytest.fail('очередь не смотрим при выкл')))
    assert te.run_job(job_args(a_.tmp, sheet, phase='komnaty'), ch) == 0
    assert a_.build() == 0
    # контроль: тот же ход без крючков фона вовсе
    b_ = Mir(tmp_path / 'b', sheet, monkeypatch)
    assert b_.komnaty(hooks=False) == 0 and b_.build(hooks=False) == 0
    assert a_.calls == b_.calls and a_.calls.count('agent-build') == 1
    for m in (a_, b_):
        assert not m.fon_dir.exists() and not (m.wd / 'etazhi' / te.FON_OTBROS).exists()
    pa, pb = (x.wd / 'etazhi' / 'plans' / SID for x in (a_, b_))
    assert (pa / 'plan.png').read_bytes() == (pb / 'plan.png').read_bytes()
    assert (pa / 'listing.json').read_bytes() == (pb / 'listing.json').read_bytes()           # входы агента побайтно те же


# ── ворота запуска ────────────────────────────────────────────────────────────────────────────────────────────

def test_spawn_off_ochered_i_potolok(tmp_path, sheet, monkeypatch, popen):
    popen.run = False                                                                           # только запуск, без «работы» процесса
    ctx = mk_ctx(tmp_path, sheet)
    assert te.spawn_agent_fon(ctx, None, env={}) is False and not popen.log                    # выкл
    assert te.spawn_agent_fon(ctx, None, env=ON, busy=lambda b: 'пятичасовое окно 71 % ≥ 70 %') is False and not popen.log   # очередь занята
    reestr = te.fon_reestr(ctx.runs_base)
    reestr.mkdir(parents=True)
    for j in ('A', 'B'):
        (reestr / f'{j}.json').write_text(json.dumps({'job': j, 'pid': 4000, 'wd': str(tmp_path / j)}))
    monkeypatch.setattr(te, '_fon_zhiv', lambda pid, wd=None: pid == 4000)
    assert te.spawn_agent_fon(ctx, None, env=ON, busy=lambda b: None) is False and not popen.log   # уже 2 из 2 — третьему без фона
    assert te.spawn_agent_fon(ctx, None, env=dict(ON, TRIAL_AGENT_FON_MAX='3'), busy=lambda b: None) is True and len(popen.log) == 1
    assert te.spawn_agent_fon(ctx, None, env=ON, busy=lambda b: None) is True and len(popen.log) == 1   # повтор фазы: второго процесса нет


def test_spawn_oserror_leaves_no_marker(tmp_path, sheet, monkeypatch):
    ctx = mk_ctx(tmp_path, sheet)

    def boom(cmd, **k):
        raise OSError('нет процессов')
    patch_popen(monkeypatch, boom)
    assert te.spawn_agent_fon(ctx, None, env=ON, busy=lambda b: None) is False
    assert not (te.fon_papka(ctx) / te.FON_START).exists()                                      # метки нет → «строим» фона не ждёт


# ── приём в «строим» ──────────────────────────────────────────────────────────────────────────────────────────

def test_fon_vzyat_net_metki_nichego_ne_trogaet(tmp_path, sheet):
    ctx = mk_ctx(tmp_path, sheet)
    before = sorted(p.name for p in Path(ctx.wd).rglob('*'))
    assert te.fon_vzyat(ctx) == {'vzyat': False, 'why': 'net_fona'}
    assert sorted(p.name for p in Path(ctx.wd).rglob('*')) == before


def test_fon_vzyat_srok_bez_otveta_gasit_i_sbrasyvaet(tmp_path, sheet, monkeypatch):
    ctx = mk_ctx(tmp_path, sheet)
    d = te.fon_papka(ctx)
    d.mkdir(parents=True)
    (d / te.FON_START).write_text(json.dumps({'t0': 1000.0, 'pid': 424242}))
    (d / te.FON_OTPECHATOK).write_text(json.dumps(te.fon_otpechatok(ctx)))                      # вход тот же
    (ctx.run / 'STOP').write_text('что-то фон успел написать')
    killed: list = []
    monkeypatch.setattr(te, '_fon_zhiv', lambda pid, wd=None: not killed)
    monkeypatch.setattr(te.os, 'killpg', lambda pid, sig: killed.append((pid, sig)))
    r = te.fon_vzyat(ctx, env={'TRIAL_AGENT_SROK_S': '600'}, sleep=lambda s: None, now=lambda: 1700.0)
    assert r['vzyat'] is False and r['why'].startswith('srok: 600') and killed[0] == (424242, signal.SIGTERM)
    assert not (ctx.run / 'STOP').exists() and (ctx.root / te.FON_OTBROS / 'STOP').exists()


def test_fon_vzyat_zhdyot_otpechatok_i_otvet_potom_beryot(tmp_path, sheet, monkeypatch):
    ctx = mk_ctx(tmp_path, sheet)
    d = te.fon_papka(ctx)
    d.mkdir(parents=True)
    (d / te.FON_START).write_text(json.dumps({'t0': 1000.0, 'pid': 424242}))
    monkeypatch.setattr(te, '_fon_zhiv', lambda pid, wd=None: True)
    ticks = []

    def sleep(s):                                                                              # фон «работает»: сперва вход, потом ответ и исход
        ticks.append(s)
        if len(ticks) == 1:
            (d / te.FON_OTPECHATOK).write_text(json.dumps(te.fon_otpechatok(ctx)))
        if len(ticks) == 2:
            ctx.opus.mkdir(parents=True, exist_ok=True)
            (ctx.opus / 'answer.txt').write_text('ответ')
            (d / te.FON_ITOG).write_text(json.dumps({'rc': 0, 'kod': None, 't': {'slot_wait': 1.5, 'agent': 90.0}}))
    r = te.fon_vzyat(ctx, sleep=sleep, now=lambda: 1100.0)
    assert r == {'vzyat': True, 'why': 'otpechatok_soshelsya'} and len(ticks) == 2
    assert ctx.shagi['fon_agent'] == 90.0 and ctx.shagi['fon_slot_wait'] == 1.5


def test_fon_otpechatok_menyaetsya_ot_kazhdoj_chasti_vhoda(tmp_path, sheet):
    ctx = mk_ctx(tmp_path, sheet)
    base = te.fon_otpechatok(ctx)
    assert base == te.fon_otpechatok(ctx) and set(base) == {'plan_png', 'listing', 'kvartira_kn', 'effort', 'snimok', 'shema'}
    (te.Path(ctx.plans) / ctx.sid / 'listing.json').write_text(json.dumps({'obyavlenie': {'dlya_llm': 'другое объявление'}}), encoding='utf-8')
    assert te.fon_otpechatok(ctx)['listing'] != base['listing']
    (Path(ctx.plans) / ctx.sid / 'plan.png').write_bytes('\x89PNG другой лист'.encode('utf-8'))
    assert te.fon_otpechatok(ctx)['plan_png'] != base['plan_png']


def test_prepare_plans_ravnye_fajly_ne_perepisyvaet(tmp_path, sheet, monkeypatch):
    ctx = mk_ctx(tmp_path, sheet)
    d = Path(ctx.plans) / ctx.sid
    before = {n: (d / n).stat().st_mtime_ns for n in ('plan.png', 'listing.json')}
    copied: list = []
    monkeypatch.setattr(te.shutil, 'copy', lambda *a, **k: copied.append(a))
    te.prepare_plans(ctx)
    assert not copied and before == {n: (d / n).stat().st_mtime_ns for n in ('plan.png', 'listing.json')}   # равный лист не копируем: фон может его читать
    te.prepare_plans(ctx, force=True)
    assert len(copied) == 1                                                                     # force — переписываем в любом случае
    # приписка успела положить kvartira_kn, фон жив — файл не трогаем; фона нет — переписываем в базовый вид (как всегда); force — всегда
    lt = json.loads((d / 'listing.json').read_text(encoding='utf-8'))
    lt['obyavlenie']['kvartira_kn'] = {'K': 1, 'N': 2}
    (d / 'listing.json').write_text(json.dumps(lt, ensure_ascii=False), encoding='utf-8')
    monkeypatch.setattr(te, 'fon_zhiv', lambda c: True)
    te.prepare_plans(ctx)
    assert 'kvartira_kn' in json.loads((d / 'listing.json').read_text(encoding='utf-8'))['obyavlenie']
    te.prepare_plans(ctx, force=True)
    assert 'kvartira_kn' not in json.loads((d / 'listing.json').read_text(encoding='utf-8'))['obyavlenie']


def test_stop_group_pid_term_potom_kill(monkeypatch):
    got: list = []
    monkeypatch.setattr(te.os, 'killpg', lambda pid, sig: got.append((pid, sig)))
    monkeypatch.setattr(te, '_fon_zhiv', lambda pid, wd=None: True)                           # не гаснет за срок
    te.stop_group_pid(31337, grace_s=0.0, sleep=lambda s: None)
    assert got == [(31337, signal.SIGTERM), (31337, signal.SIGKILL)]


# ── часть Б: время шагов ─────────────────────────────────────────────────────────────────────────────────────

def vremya(out: str) -> dict:
    ln = [x for x in out.splitlines() if x.startswith('[try_etazhi] время шагов: ')]
    assert len(ln) == 1                                                                          # одна строка, один словарь, один вывод в конце процесса
    return json.loads(ln[0].split('время шагов: ', 1)[1])


def test_stroka_vremeni_shagov_build_i_komnaty(tmp_path, sheet, monkeypatch, capsys):
    m = Mir(tmp_path, sheet, monkeypatch)
    assert m.komnaty(hooks=False) == 0
    k = vremya(capsys.readouterr().out)
    assert k['faza'] == 'komnaty' and {'labels6', 'komnaty', 'do_tablicy'} <= set(k)            # labels5 — секунды настоящего читателя (подменён)
    assert m.build(hooks=False) == 0
    b = vremya(capsys.readouterr().out)
    assert b['faza'] == 'build'
    need = {'ozhidanie_fona', 'agent', 'polnyj', 'tolshchina', 'proemy', 'podtyazhka', 'poisk_formy', 'imena', 'perehodnik'}
    assert need <= set(b)                                                                        # все шаги на месте: сделан — секунды, выключен/подменён — null
    for k_ in ('tolshchina', 'proemy', 'podtyazhka', 'imena', 'perehodnik', 'collect', 'plan_po_pravilam', 'plan_po_rukam'):
        assert isinstance(b[k_], float) and b[k_] >= 0, k_
    assert b['ozhidanie_fona'] is None and b['vsego_processa'] >= 0                              # фона не было — шаг не выполнялся
    assert re.fullmatch(r'\d+(\.\d)?', str(b['vsego_processa']))


def test_stroka_vremeni_shagov_v_otkaze_tozhe(tmp_path, sheet, monkeypatch, capsys):
    m = Mir(tmp_path, sheet, monkeypatch)
    assert m.komnaty(hooks=False) == 0
    capsys.readouterr()
    assert m.build(hooks=False, agent=lambda ctx: (_ for _ in ()).throw(te.EtazhiError('pipeline_error', False, 'агент упал'))) == 3
    b = vremya(capsys.readouterr().out)                                                          # отказ задания — строка всё равно в журнале
    assert b['faza'] == 'build' and 'agent' in b


def test_vremya_ne_idyot_v_timings_servera(tmp_path, sheet, monkeypatch):
    """`res['timings']` ← `ctx.t` (на сервере ≤ 30 ключей по ≤ 40 знаков): новые шаги живут в `ctx.shagi` и в результат не попадают."""
    m = Mir(tmp_path, sheet, monkeypatch)
    assert m.komnaty(hooks=False) == 0 and m.build(hooks=False) == 0
    res = json.loads((m.wd / 'result.json').read_text(encoding='utf-8'))
    assert not {'tolshchina', 'proemy', 'perehodnik', 'ozhidanie_fona', 'imena', 'collect'} & set(res['timings'])
    assert len(res['timings']) <= 30 and all(len(k) <= 40 for k in res['timings'])
