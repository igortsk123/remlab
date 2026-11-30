"""T-try-bystro-tablica (владелец TG 2265–2276): таблица комнат /try на экран сразу после читателей, OCR листа (только подсветка) — в фоне.

Мерка брифа: таблица пишется до OCR (с пометкой «сверяем»); OCR пришёл → подсветка добавлена, файлы и экран те же строки; «Далее» уже нажато —
сверка ничего не трогает; OCR упал — таблица без подсветки, пометка снята; читатели labels5 и labels6-try идут параллельно; фаза build OCR не
запускает; −контроль (без фона — как было). Правила — явные (RO), не боевые: флаг `proverka_ocr` можно менять без падений. Модели и OCR подменены.
"""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(1, str(ROOT / 'tools' / 'ops'))
sys.path.insert(2, str(Path(__file__).resolve().parent))
import pipeline  # noqa: E402,F401 — `pipeline` листа (floorplan) ДО остальных (одноимённый scout-скрипт исполняет прогон при импорте)
import komnaty_tablica as KT  # noqa: E402
import try_etazhi as te  # noqa: E402
from test_try_etazhi import fake_chain, job_args, sheet  # noqa: E402,F401 — `sheet` — фикстура

RO = {**KT.rules(), 'proverka_ocr': True, 'ocr_povoroty': [0, 90, 270], 'nechyotkij_dolya': 0}   # OCR включён (явно), «нечёткий лист» выключен
RB = {**RO, 'proverka_ocr': False}


def room(name, area=None, pt=(500, 500)):
    return {'name': name, 'area_text': area, 'area_m2': None, 'pt': list(pt), 'type': 'other', 'unsure': False}


L6 = {'rooms': [room('Кухня', '11,9', (300, 300)), room('Спальня', '14,2', (700, 700))], 'dims': [], 'totals': []}
OCR_OK = [['Кухня 11,9', 0.95, 0]]                                     # 11,9 на листе нашёлся, 14,2 — нет → «проверьте» у Спальни


@pytest.fixture
def ro(monkeypatch):
    monkeypatch.setattr(KT, 'rules', lambda path=None: dict(RO))
    monkeypatch.setattr(te, 'ocr_ready', lambda: True)
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)


def _komnaty(tmp_path, sheet, monkeypatch, order, spawn=True, ocr_cache=None):
    """Фаза komnaty: читатели подменены, OCR — только кэш (`ocr_cache`), запуск OCR с ожиданием — ошибка теста."""
    def ocr(ctx, run=True):
        order.append(f'ocr run={run}')
        assert not run, 'фаза komnaty ждёт OCR'
        return ocr_cache
    monkeypatch.setattr(te, '_komnaty_ocr', ocr)
    ch = fake_chain(tmp_path, calls=order)
    ch['labels6'] = lambda ctx: (order.append('labels6'), L6)[1]
    if spawn:
        ch['sverka_spawn'] = lambda ctx, a: (order.append('spawn'), True)[1]
    a = job_args(tmp_path, sheet, phase='komnaty')
    assert te.run_job(a, ch) == 0
    _komnaty.chain = ch
    return Path(a.workdir)


def test_table_written_before_ocr_with_sverka_mark(tmp_path, sheet, monkeypatch, ro):
    order = []
    wd = _komnaty(tmp_path, sheet, monkeypatch, order)
    assert order.index('spawn') < order.index('labels5')               # фон OCR — с начала фазы, до читателей
    assert 'ocr run=True' not in order and not (wd / 'result.json').exists()
    doc = json.loads((wd / te.EKRAN_FILE).read_text(encoding='utf-8'))
    assert doc['sverka'] == RO['sverka_tekst'] and [r['name'] for r in doc['rows']] == ['Кухня', 'Спальня']   # слово вида — без номера листа (TG 2334; было «Кухня 1», «Спальня 2» — T-nomera-komnat)
    assert not any(c['yellow'] for r in doc['rows'] for c in r['cells'].values() if c['src'] == 'plan')   # подсветки ещё нет
    vhod = json.loads((wd / te.VHOD_FILE).read_text(encoding='utf-8'))
    assert vhod['sverka'] == 'idet' and vhod['chitatel'] == 'labels6-try' and vhod['src'] == L6


def test_readers_run_in_parallel(tmp_path, sheet, monkeypatch, ro):
    started = threading.Event()
    seen = {}
    monkeypatch.setattr(te, '_komnaty_ocr', lambda ctx, run=True: None)
    ch = fake_chain(tmp_path)
    l5 = ch['labels5']

    def labels5(ctx):
        seen['l6_started'] = started.wait(5)                          # подряд — labels6 ещё не начат и ждать бесполезно (5 с → False)
        return l5(ctx)
    ch['labels5'] = labels5
    ch['labels6'] = lambda ctx: (started.set(), L6)[1]
    ch['sverka_spawn'] = lambda ctx, a: True
    assert te.run_job(job_args(tmp_path, sheet, phase='komnaty'), ch) == 0
    assert seen['l6_started'] is True


def test_cached_ocr_used_at_once_no_mark_no_spawn(tmp_path, sheet, monkeypatch, ro):
    order = []
    wd = _komnaty(tmp_path, sheet, monkeypatch, order, ocr_cache=OCR_OK)
    assert 'spawn' not in order                                        # в кэше есть — фон не нужен
    doc = json.loads((wd / te.EKRAN_FILE).read_text(encoding='utf-8'))
    assert doc['sverka'] is None and doc['rows'][1]['cells']['ploshchad']['yellow'] is True
    assert not (wd / te.VHOD_FILE).exists()                            # фоновой сверки нет — и входа ей не нужно


def test_negative_control_ocr_off_no_mark_no_spawn(tmp_path, sheet, monkeypatch, ro):
    monkeypatch.setattr(KT, 'rules', lambda path=None: dict(RB))
    order = []
    wd = _komnaty(tmp_path, sheet, monkeypatch, order)
    assert 'spawn' not in order and not any(x.startswith('ocr') for x in order)
    assert json.loads((wd / te.EKRAN_FILE).read_text(encoding='utf-8'))['sverka'] is None


def test_sverka_adds_highlight_same_rows_and_posts(tmp_path, sheet, monkeypatch, ro):
    wd = _komnaty(tmp_path, sheet, monkeypatch, [])
    sent = []
    out = te.run_sverka(wd, lambda: OCR_OK, lambda doc: (sent.append(doc), 200)[1], wait_s=2, poll_s=0.01)
    assert 'подсветка готова' in out and '→ сайт 200' in out
    doc = json.loads((wd / te.EKRAN_FILE).read_text(encoding='utf-8'))
    assert sent == [doc] and doc['sverka'] is None
    assert [r['n'] for r in doc['rows']] == [0, 1]
    assert doc['rows'][0]['cells']['ploshchad']['yellow'] is False and doc['rows'][1]['cells']['ploshchad']['yellow'] is True   # 14,2 OCR не нашёл
    tab = json.loads((wd / 'komnaty.json').read_text(encoding='utf-8'))
    assert tab['sverka'] == 'gotovo' and tab['ocr']['est'] is True
    assert json.loads((wd / te.VHOD_FILE).read_text(encoding='utf-8'))['sverka'] == 'gotovo'
    assert te.run_sverka(wd, lambda: OCR_OK, lambda doc: sent.append(doc), wait_s=1, poll_s=0.01).startswith('таблица уже с OCR')   # второй раз — ничего
    assert len(sent) == 1


def test_sverka_keeps_ne_plan_refusal(tmp_path, sheet, monkeypatch, ro):
    """T-try-ne-plan: фоновая сверка пересобирает таблицу и экран — решение «не план» (из входа сверки) не теряется: экран отказа остаётся, komnaty.json с ne_plan."""
    wd = _komnaty(tmp_path, sheet, monkeypatch, [])
    vp = wd / te.VHOD_FILE
    vhod = json.loads(vp.read_text(encoding='utf-8'))
    npl = {'chitatel_plan': {'plan': 'no', 'plan_raw': 'no', 'kind': 'screenshot', 'what': 'снимок экрана'},
           'ne_plan': {'otkaz': True, 'put': 'kod+chitatel', 'kod': None, 'zhurnal': []}}
    vp.write_text(json.dumps({**vhod, 'npl': npl}, ensure_ascii=False), encoding='utf-8')
    sent = []
    out = te.run_sverka(wd, lambda: OCR_OK, lambda doc: (sent.append(doc), 200)[1], wait_s=2, poll_s=0.01)
    assert 'подсветка готова' in out
    assert sent[0]['refusal'] == {'put': 'kod+chitatel'}
    assert json.loads((wd / te.EKRAN_FILE).read_text(encoding='utf-8'))['refusal'] == {'put': 'kod+chitatel'}
    assert json.loads((wd / 'komnaty.json').read_text(encoding='utf-8'))['ne_plan']['otkaz'] is True
    # −контроль: без решения о плане (обычный вход) экран без refusal
    wd2 = _komnaty(tmp_path / 'b', sheet, monkeypatch, [])
    sent2 = []
    te.run_sverka(wd2, lambda: OCR_OK, lambda doc: (sent2.append(doc), 200)[1], wait_s=2, poll_s=0.01)
    assert 'refusal' not in sent2[0]


def test_sverka_after_next_touches_nothing(tmp_path, sheet, monkeypatch, ro):
    wd = _komnaty(tmp_path, sheet, monkeypatch, [])
    pravki = [{'stroka': 1, 'pole': 'ploshchad', 'bylo': 14.2, 'stalo': 15.0, 'vremya': '2026-11-29T17:00:00Z'}]
    (wd / 'komnaty-pravki.json').write_text(json.dumps(pravki), encoding='utf-8')   # «Далее» с правкой человека
    before = {f: (wd / f).read_bytes() for f in ('komnaty.json', te.EKRAN_FILE, te.VHOD_FILE)}
    sent = []
    out = te.run_sverka(wd, lambda: OCR_OK, lambda doc: sent.append(doc), wait_s=1, poll_s=0.01)
    assert '«Далее» уже нажато' in out and sent == []
    assert {f: (wd / f).read_bytes() for f in before} == before
    assert json.loads((wd / 'komnaty-pravki.json').read_text(encoding='utf-8')) == pravki


def test_sverka_ocr_failed_table_unchanged_mark_removed(tmp_path, sheet, monkeypatch, ro):
    wd = _komnaty(tmp_path, sheet, monkeypatch, [])
    was = json.loads((wd / te.EKRAN_FILE).read_text(encoding='utf-8'))
    sent = []
    out = te.run_sverka(wd, lambda: None, lambda doc: (sent.append(doc), 200)[1], wait_s=1, poll_s=0.01)
    assert 'OCR не получился' in out
    doc = json.loads((wd / te.EKRAN_FILE).read_text(encoding='utf-8'))
    assert doc['sverka'] is None and {**doc, 'sverka': was['sverka']} == was   # та же таблица без подсветки, пометка снята
    assert sent == [doc]


def test_sverka_without_table_input_gives_up(tmp_path):
    assert te.run_sverka(tmp_path, lambda: OCR_OK, None, wait_s=0.05, poll_s=0.01).startswith('нет входа таблицы')
    assert not (tmp_path / 'komnaty.json').exists()


def test_build_phase_never_runs_ocr(tmp_path, sheet, monkeypatch, ro):
    order = []
    _komnaty(tmp_path, sheet, monkeypatch, order)
    order.clear()
    ch = _komnaty.chain                                                # тот же снимок и подмены, что у фазы komnaty («Далее» — та же папка)
    ch['sverka_spawn'] = lambda ctx, a: (order.append('spawn'), True)[1]
    assert te.run_job(job_args(tmp_path, sheet, phase='build'), ch) == 0
    assert order.count('ocr run=False') == 1 and 'ocr run=True' not in order and 'spawn' not in order


def test_post_sverka_retries_until_table_reaches_server():
    got = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            got.append((self.path, self.headers.get('Authorization'), body['id']))
            code = 425 if len(got) < 3 else 200                       # первые два раза воркер ещё не отдал таблицу
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(b'{}')

        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        st = te.post_sverka(f'http://127.0.0.1:{srv.server_address[1]}', 'tok', 'J1', {'v': 1}, wait_s=5, pause_s=0.01)
    finally:
        srv.shutdown()
    assert st == 200 and len(got) == 3 and got[0] == ('/api/trial/worker/komnaty/sverka', 'Bearer tok', 'J1')


def test_spawn_sverka_command_is_detached(tmp_path, monkeypatch):
    seen = {}

    class P:
        def __init__(self, cmd, **kw):
            seen.update(cmd=cmd, **kw)
    monkeypatch.setattr(te.subprocess, 'Popen', P)
    ctx = te.Ctx(tmp_path, {'dir': str(tmp_path / 'snap')}, 'AbC-1', tmp_path / 'sheet.png', '', lambda s: None, 1.0, sys.executable, slot=False,
                 runs_base=tmp_path / 'runs')
    assert te.spawn_sverka(ctx, None) is True
    assert seen['start_new_session'] is True and seen['stdin'] is te.subprocess.DEVNULL
    assert seen['cmd'][2] == 'sverka' and '--job-id=AbC-1' in seen['cmd'] and str(tmp_path / 'runs') in seen['cmd']
