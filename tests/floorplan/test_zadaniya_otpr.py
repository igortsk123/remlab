"""Отправитель заданий моделей владельцу (кнопки «Задание» на Э2/Э4; T-try-S3 ч.2, совет 104 § 1): воркер /try кладёт в документ таблицы
(POST komnaty) задание Gemini, в result.etazhi — задание Opus, ТЕКСТОМ КАК УШЁЛ модели.

  • Gemini — из трассы читателя (`vlm6/<id>/trace-try.jsonl`: promptText, promptVersion, model — пишет сам читатель в момент вызова);
  • Opus — PROMPT.md снимка + приписка кодом раннера снимка; отдаётся, ТОЛЬКО если sha256 = text_sha256 вызова агента (calls.jsonl).
    П4 (`try_ploshchad`) после агента переписывает `listing.json` своей строкой «общая N м²», исходная добавка агента — ключом `dlya_llm_agent`
    (живой 43a40: агенту — «no listing…», в файле — «общая 31 м²»; без этого ключа отпечаток не сходился ни на одном живом задании);
  • реальный прогон: `tests/unit/_trial-zadaniya-real.json` — выход этих функций на папке живого задания 43a40; DB-тест сайта
    (`tests/unit/_trial-zadaniya-db.ts`) шлёт его POST komnaty / result и читает GET ?o= (тот же md5; без ?o= — 404).
−контроли: чужой отпечаток, нет трассы, нет вызова, длинный текст, П4 без ключа — кнопки нет, чтение не падает."""
import hashlib
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_try_etazhi as T  # noqa: E402

te = T.te
sheet = T.sheet                                                       # фикстура листа (pytest берёт по имени в модуле)
from test_try_bystro import ro  # noqa: E402,F401 — фикстура: правила таблицы со сверкой OCR
ROOT = HERE.parents[1]
REAL = ROOT / 'tests' / 'unit' / '_trial-zadaniya-real.json'
SID = 'try-AbCdEfGhIjKlMnOpQr'
PROMPT = 'You turn a floor plan image into a JSON file.\nRules…\n'
NO_LISTING = te.NO_LISTING

RUNNER = '''import json


def addendum(plans, sid):
    d = json.load(open('%s/%s/listing.json' % (plans, sid), encoding='utf-8'))
    t = (d.get('obyavlenie') or {}).get('dlya_llm')
    return ('\\n\\nFrom the listing of this apartment (in Russian, may be inexact): "%s". The sheet may show several apartments or only a part of a floor; '
            'trace only the apartment that matches these numbers. If a number is not listed, do not assume it is absent.' % t)


def main():
    prompt0 = open(@PUT@, encoding='utf-8').read()
    raise SystemExit('в тесте раннер не исполняется')
'''


def add(t):
    """Приписка — независимая копия текста раннера: тест не берёт её из кода, который проверяет."""
    return ('\n\nFrom the listing of this apartment (in Russian, may be inexact): "%s". The sheet may show several apartments or only a part of a floor; '
            'trace only the apartment that matches these numbers. If a number is not listed, do not assume it is absent.' % t)


def sha(s):
    return hashlib.sha256(s.encode('utf-8')).hexdigest()


def md5_8(s):
    return hashlib.md5(s.encode('utf-8')).hexdigest()[:8]


def snimok(tmp: Path, put: str | None = None) -> Path:
    """Снимок как живой: раннер с `prompt0 = open('<абсолютный путь PROMPT.md>')` и `addendum`, PROMPT.md в planwalk-src, SHA256SUMS, ZHIVOY."""
    d = tmp / 'voronka' / 'versii' / '20261129-0953'
    pd = d / 'planwalk-src' / 'repo' / 'docs'
    pd.mkdir(parents=True)
    (pd / 'PROMPT.md').write_text(PROMPT, encoding='utf-8')
    files = {'run_sb100.agent.py': RUNNER.replace('@PUT@', repr(put or str(pd / 'PROMPT.md'))), 'reader_v2.py': '# reader\n', 'plan_to_result.py': T.STUB_P2R}
    for n, t in files.items():
        (d / n).write_text(t, encoding='utf-8')
    names = [*files, 'planwalk-src/repo/docs/PROMPT.md']
    (d / 'SHA256SUMS').write_text(''.join(f'{te.sha_file(d / n)}  {n}\n' for n in names), encoding='utf-8')
    (tmp / 'voronka' / 'ZHIVOY').write_text(f'versii/{d.name}\n{te.sha_file(d / "SHA256SUMS")}\n', encoding='utf-8')
    return d


def papka(tmp: Path, snap: Path, listing: dict | None, calls: list | None, trace: list | None = None):
    """Папка задания для функций заданий: plans/<id>/listing.json, run/vetka-a/calls.jsonl, run/vlm6/<id>/trace-try.jsonl."""
    run, plans = tmp / 'run', tmp / 'plans'
    (plans / SID).mkdir(parents=True)
    if listing is not None:
        (plans / SID / 'listing.json').write_text(json.dumps({'obyavlenie': listing}, ensure_ascii=False), encoding='utf-8')
    if calls is not None:
        (run / 'vetka-a').mkdir(parents=True)
        (run / 'vetka-a' / 'calls.jsonl').write_text(''.join(json.dumps(c) + '\n' for c in calls), encoding='utf-8')
    if trace is not None:
        (run / 'vlm6' / SID).mkdir(parents=True)
        (run / 'vlm6' / SID / 'trace-try.jsonl').write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in trace), encoding='utf-8')
    return SimpleNamespace(run=run, sid=SID, plans=plans, snap={'dir': str(snap)})


def vyzov(text, sid=SID):
    return {'id': f'{sid}__b', 'model': 'claude-opus-5-5', 'called': True, 'addendum': True, 'text_sha256': sha(text)}


# ── Gemini: трасса читателя ─────────────────────────────────────────────────────────────────────────────────────

def test_labels_kak_ushlo_iz_trassy(tmp_path):
    t = 'MAIN RULE: write down only what you can see.\n' * 3
    ctx = papka(tmp_path, tmp_path, None, None, trace=[{'promptText': 'старый вызов', 'promptVersion': 'labels6-try', 'model': 'x'},
                                                         {'promptText': t, 'promptVersion': 'labels7-try', 'model': 'google/gemini-3.8-flash'},
                                                         {'event': 'ответ без текста задания'}])
    z = te.zadanie_labels(ctx)
    assert z == {'shag': 'labels', 'nazvanie': 'Таблица комнат (Gemini)', 'model': 'gemini-3.8-flash', 'versiya': 'labels7-try', 'md5': md5_8(t), 'text': t}


def test_labels_net_trassy_ili_teksta_knopki_net(tmp_path):
    assert te.zadanie_labels(papka(tmp_path / 'a', tmp_path, None, None)) is None                                     # читатель не звался
    assert te.zadanie_labels(papka(tmp_path / 'b', tmp_path, None, None, trace=[{'event': 'x'}])) is None
    dlinnyj = [{'promptText': 'я' * (te.ZADANIE_MAX + 1), 'promptVersion': 'v', 'model': 'm'}]
    assert te.zadanie_labels(papka(tmp_path / 'c', tmp_path, None, None, trace=dlinnyj)) is None                      # сервер отбросил бы весь список
    (tmp_path / 'd' / 'run' / 'vlm6' / SID).mkdir(parents=True)
    (tmp_path / 'd' / 'run' / 'vlm6' / SID / 'trace-try.jsonl').write_text('{битый\n', encoding='utf-8')
    assert te.zadanie_labels(SimpleNamespace(run=tmp_path / 'd' / 'run', sid=SID)) is None


# ── улучшатель плохого листа (A9c): шаг `try_uluchshatel` в той же трассе — только если звался (совет 110 § 1) ───────────────────

T_UL = 'You redraw a bad photo of a floor plan as a clean schema.\nW=1200 H=900, area 54 m2.\n'
SHAG_LABELS = {'stepName': 'try_labels6', 'promptText': 'MAIN RULE: write down only what you can see.', 'promptVersion': 'labels7-try', 'model': 'google/gemini-3.8-flash'}


def shag_ul(text=T_UL, provider='claude-subscription'):
    """Строка трассы как пишет `try_uluchshatel._step` → `try_trace._step`: вызов агента — с текстом; кэш — без текста."""
    r = {'stepName': 'try_uluchshatel', 'kind': 'vision', 'provider': provider, 'model': 'claude-opus-5-5', 'promptId': 'uluchshatel' if text else None,
         'promptVersion': 'A9d md5 6936f23d' if text else None}
    return {**r, 'promptText': text} if text else r


def test_uluchsh_kak_ushlo_iz_trassy(tmp_path):
    ctx = papka(tmp_path, tmp_path, None, None, trace=[shag_ul(), SHAG_LABELS])
    assert te.zadanie_uluchsh(ctx) == {'shag': 'uluchsh', 'nazvanie': 'Улучшатель плохих фото (Opus)', 'model': 'claude-opus-5-5', 'versiya': 'A9d-6936f23d',
                                      'md5': md5_8(T_UL), 'text': T_UL}
    assert te.zadanie_labels(ctx)['versiya'] == 'labels7-try'


def test_labels_ne_beryot_zadanie_uluchshatelya(tmp_path):
    """Улучшатель позвался ПОСЛЕ читателя (тот же файл трассы, дозапись) — кнопка Gemini всё равно показывает задание Gemini."""
    ctx = papka(tmp_path, tmp_path, None, None, trace=[SHAG_LABELS, shag_ul()])
    assert te.zadanie_labels(ctx)['text'] == SHAG_LABELS['promptText'] and te.zadanie_uluchsh(ctx)['text'] == T_UL


def test_uluchsh_ne_zvalsya_knopki_net(tmp_path):
    assert te.zadanie_uluchsh(papka(tmp_path / 'a', tmp_path, None, None)) is None                                   # трассы нет
    assert te.zadanie_uluchsh(papka(tmp_path / 'b', tmp_path, None, None, trace=[SHAG_LABELS])) is None              # выключен: шага нет
    assert te.zadanie_uluchsh(papka(tmp_path / 'c', tmp_path, None, None, trace=[shag_ul(None, 'cache')])) is None    # ответ из кэша — модели ничего не ушло
    dlinnyj = [shag_ul('я' * (te.ZADANIE_MAX + 1))]
    assert te.zadanie_uluchsh(papka(tmp_path / 'd', tmp_path, None, None, trace=dlinnyj)) is None                    # сервер отбросил бы весь список


# ── окно Э2: процесс улучшателя шлёт задание прогона вместе с ok/fail (совет 110 § 1, вариант А директора) ──────────────────

JOB = 'AbCdEfGhIjKlMnOp'


def _ul():
    sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
    import try_uluchshatel as U
    return U


def _wd_s_trassoj(tmp: Path, trace: list) -> Path:
    """Папка задания, как у воркера: трасса — там же, куда пишет улучшатель (`try_uluchshatel.trace_file`)."""
    f = _ul().trace_file(tmp, JOB)
    f.parent.mkdir(parents=True)
    f.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in trace), encoding='utf-8')
    return tmp


def test_okno_e2_zadanie_s_ok_fail_tot_zhe_razbor_chto_u_itoga(tmp_path):
    U = _ul()
    wd = _wd_s_trassoj(tmp_path, [SHAG_LABELS, shag_ul()])
    sent = []
    post = U.otpravit(lambda path, body: sent.append((path, body)) or 200, JOB, wd)
    post('wait', None, None)
    post('ok', None, None)
    post('fail', 'chertezh', None)
    assert [p for p, _ in sent] == [f'/api/trial/worker/{JOB}/uluchsh'] * 3
    assert 'zadanie' not in sent[0][1]                                                                               # wait — задания ещё нет
    import try_trace
    ctx = SimpleNamespace(run=wd / 'etazhi' / 'run', sid=try_trace.sid_of(JOB))                                      # папка воркера → Ctx итога
    assert sent[1][1]['zadanie'] == sent[2][1]['zadanie'] == te.zadanie_uluchsh(ctx)                                  # один источник с итогом (Э4)
    assert sent[1][1]['zadanie']['versiya'] == 'A9d-6936f23d' and sent[1][1]['zadanie']['text'] == T_UL


def test_minus_okno_e2_kesh_bez_wd_sboj_zadaniya_net(tmp_path, monkeypatch):
    U = _ul()
    wd = _wd_s_trassoj(tmp_path / 'kesh', [SHAG_LABELS, shag_ul(None, 'cache')])
    sent = []
    U.otpravit(lambda path, body: sent.append(body) or 200, JOB, wd)('ok', None, None)
    assert sent == [{'id': JOB, 'state': 'ok', 'why': None}]                                                         # кэш — модели ничего не ушло
    sent.clear()
    U.otpravit(lambda path, body: sent.append(body) or 200, JOB)('ok', None, None)
    assert sent == [{'id': JOB, 'state': 'ok', 'why': None}]                                                         # без папки — как раньше, побайтно
    sent.clear()
    import try_etazhi                                                                                                 # тот модуль, что грузит otpravit
    monkeypatch.setattr(try_etazhi, 'zadanie_uluchsh_iz', lambda p: 1 / 0)
    wd2 = _wd_s_trassoj(tmp_path / 'sboj', [shag_ul()])
    assert U.otpravit(lambda path, body: sent.append(body) or 200, JOB, wd2)('fail', 'oshibka', None) == 200          # сбой разбора отправку не валит
    assert sent == [{'id': JOB, 'state': 'fail', 'why': 'oshibka'}]


def test_job_ulushatelya_peredaet_papku_v_otpravit(tmp_path, monkeypatch):
    """`job` (фоновый процесс шага) отдаёт `otpravit` папку задания — иначе задание в окно не уйдёт."""
    U = _ul()
    seen = {}
    real = U.otpravit
    monkeypatch.setattr(U, 'otpravit', lambda pj, jid, wd=None: seen.update(wd=wd) or real(pj, jid, wd))
    monkeypatch.setattr(U, 'uluchshit', lambda *a, **k: {'state': 'off'})
    U.job(tmp_path, JOB, tmp_path / 'list.png', tmp_path, post_json=lambda p, b: 200)
    assert Path(seen['wd']) == tmp_path


# ── Opus: PROMPT снимка + приписка, сверка по text_sha256 ───────────────────────────────────────────────────────────

def test_reader_posle_p4_beryot_dobavku_agenta(tmp_path, monkeypatch):
    """Живой случай: П4 переписал dlya_llm на «общая 31 м²», агенту ушло «no listing…» (ключ dlya_llm_agent) — задание = как ушло."""
    monkeypatch.setattr('tempfile.tempdir', str((tmp_path / 'tmp').resolve()))
    (tmp_path / 'tmp').mkdir()
    snap = snimok(tmp_path / 's')
    ushlo = PROMPT + add(NO_LISTING)
    ctx = papka(tmp_path / 'j', snap, {'dlya_llm': 'общая 31 м²', 'dlya_llm_agent': NO_LISTING}, [vyzov(ushlo)])
    z = te.zadanie_reader(ctx)
    assert z == {'shag': 'reader', 'nazvanie': 'Чтение плана (Opus)', 'model': 'claude-opus-5-5', 'versiya': 'P-' + md5_8(PROMPT), 'md5': md5_8(ushlo), 'text': ushlo}
    assert list((tmp_path / 'tmp').iterdir()) == []                                                                       # временная папка листа убрана
    assert json.loads((ctx.plans / SID / 'listing.json').read_text(encoding='utf-8'))['obyavlenie']['dlya_llm'] == 'общая 31 м²'   # файл не тронут


def test_reader_do_p4_nyneshnij_listing(tmp_path):
    snap = snimok(tmp_path / 's')
    ushlo = PROMPT + add('общая 48,7 м²')
    z = te.zadanie_reader(papka(tmp_path / 'j', snap, {'dlya_llm': 'общая 48,7 м²'}, [vyzov(ushlo)]))
    assert z and z['text'] == ushlo and z['md5'] == md5_8(ushlo)


def test_reader_bez_klyucha_p4_ne_shoditsya_knopki_net(tmp_path, capsys):
    """−контроль (как было до починки): в файле только строка П4, агенту ушло другое — текст не тот, кнопке не отдаём, строка в журнал."""
    snap = snimok(tmp_path / 's')
    assert te.zadanie_reader(papka(tmp_path / 'j', snap, {'dlya_llm': 'общая 31 м²'}, [vyzov(PROMPT + add(NO_LISTING))])) is None
    assert 'не сошёлся с text_sha256' in capsys.readouterr().out


def test_reader_chuzhoj_otpechatok_net_vyzova_chuzhoj_list(tmp_path):
    snap = snimok(tmp_path / 's')
    L = {'dlya_llm': NO_LISTING}
    assert te.zadanie_reader(papka(tmp_path / 'a', snap, L, [vyzov(PROMPT + add(NO_LISTING) + ' HINT')])) is None       # вариант d / чужой текст
    assert te.zadanie_reader(papka(tmp_path / 'b', snap, L, None)) is None                                                  # агент не звался
    assert te.zadanie_reader(papka(tmp_path / 'c', snap, L, [vyzov(PROMPT + add(NO_LISTING), sid='try-drugoj')])) is None
    assert te.zadanie_reader(papka(tmp_path / 'd', snap, L, [{'id': f'{SID}__b', 'called': False}])) is None              # отказ без вызова


def test_reader_put_runnera_ustarel_beryot_prompt_snimka(tmp_path):
    """Снимок переложили (живой: versii-kandidat → копия): путь в раннере ведёт в никуда — берётся PROMPT.md самого снимка, сверка та же."""
    snap = snimok(tmp_path / 's', put=str(tmp_path / 'net' / 'PROMPT.md'))
    ushlo = PROMPT + add(NO_LISTING)
    assert te.zadanie_reader(papka(tmp_path / 'j', snap, {'dlya_llm': NO_LISTING}, [vyzov(ushlo)]))['text'] == ushlo


def test_reader_snimok_bez_runnera_ne_padaet(tmp_path, capsys):
    (tmp_path / 'pusto').mkdir()
    assert te.zadanie_reader(papka(tmp_path / 'j', tmp_path / 'pusto', {'dlya_llm': NO_LISTING}, [vyzov('x')])) is None
    assert 'задание Opus: сбой' in capsys.readouterr().out


def test_reader_dlinnyj_tekst_ne_otdaetsya(tmp_path, monkeypatch):
    monkeypatch.setattr(te, 'ZADANIE_MAX', 50)
    snap = snimok(tmp_path / 's')
    assert te.zadanie_reader(papka(tmp_path / 'j', snap, {'dlya_llm': NO_LISTING}, [vyzov(PROMPT + add(NO_LISTING))])) is None


# ── задание целиком: фаза «таблица» (документ POST komnaty) и результат (result.etazhi) ─────────────────────────────

L6 = {'plan': 'yes', 'kind': 'floor_plan', 'rooms': T.L5['rooms'], 'dims': [], 'totals': []}
T_GEMINI = 'MAIN RULE: write down only what you can see on this image.'


def chain(tmp: Path, otpechatok=None, ul=None):
    snap = snimok(tmp / 'snap')
    ch = T.fake_chain(tmp)
    ch['snapshot'] = lambda spec: te.resolve_snapshot(str(snap))
    agent0 = ch['agent']

    def labels6(ctx):
        d = te.labels6_dir(ctx) / ctx.sid
        d.mkdir(parents=True, exist_ok=True)
        rows = ([ul] if ul else []) + [{'promptText': T_GEMINI, 'promptVersion': 'labels7-try', 'model': 'gemini-3.8-flash'}]   # улучшатель пишет в ту же трассу
        (d / 'trace-try.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')
        return L6

    def agent(ctx):                                                    # подмена агента: как opus_agent.one — отпечаток текста, что ушёл бы (PROMPT + приписка из listing.json)
        t = PROMPT + add(json.loads((ctx.plans / ctx.sid / 'listing.json').read_text(encoding='utf-8'))['obyavlenie']['dlya_llm'])
        (ctx.run / 'vetka-a').mkdir(parents=True, exist_ok=True)
        (ctx.run / 'vetka-a' / 'calls.jsonl').write_text(json.dumps({'id': f'{ctx.sid}__b', 'model': 'claude-opus-5-5', 'text_sha256': otpechatok or sha(t)}) + '\n')
        return agent0(ctx)
    ch.update(labels6=labels6, agent=agent)
    return ch


def test_job_tablica_i_rezultat_nesut_zadaniya(tmp_path, sheet, monkeypatch):
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    monkeypatch.setattr(te, '_komnaty_ocr', lambda c, run=True: None)
    a = T.job_args(tmp_path, sheet, phase='komnaty')
    assert te.run_job(a, chain(tmp_path)) == 0
    doc = json.loads((Path(a.workdir) / te.EKRAN_FILE).read_text(encoding='utf-8'))
    assert doc['zadaniya'] == [{'shag': 'labels', 'nazvanie': 'Таблица комнат (Gemini)', 'model': 'gemini-3.8-flash', 'versiya': 'labels7-try',
                                'md5': md5_8(T_GEMINI), 'text': T_GEMINI}]
    b = T.job_args(tmp_path / 'all', sheet)
    assert te.run_job(b, chain(tmp_path / 'all')) == 0
    z = json.loads((Path(b.workdir) / 'result.json').read_text(encoding='utf-8'))['etazhi']['zadaniya']
    ushlo = PROMPT + add(NO_LISTING)
    assert [x['shag'] for x in z] == ['labels', 'reader'] and z[1]['text'] == ushlo and z[1]['md5'] == md5_8(ushlo) and z[1]['versiya'] == 'P-' + md5_8(PROMPT)


def test_job_otpechatok_ne_tot_v_rezultate_tolko_gemini(tmp_path, sheet, monkeypatch):
    """−контроль: агенту ушёл не тот текст, что собирается (другой раннер/схема) — кнопки Opus нет, чтение идёт как обычно."""
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    monkeypatch.setattr(te, '_komnaty_ocr', lambda c, run=True: None)
    a = T.job_args(tmp_path, sheet)
    assert te.run_job(a, chain(tmp_path, otpechatok='0' * 64)) == 0
    res = json.loads((Path(a.workdir) / 'result.json').read_text(encoding='utf-8'))
    assert [x['shag'] for x in res['etazhi']['zadaniya']] == ['labels'] and res['etazhi']['verdict'] == 'ready'


def test_job_rezultat_neset_zadanie_uluchshatelya(tmp_path, sheet, monkeypatch):
    """Улучшатель звался — в результате три задания по порядку шагов; Э2 (документ таблицы) задание улучшателя не несёт — там только Gemini.
    −контроль: шаг улучшателя из кэша (без текста) — заданий два, как без улучшателя."""
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    monkeypatch.setattr(te, '_komnaty_ocr', lambda c, run=True: None)
    a = T.job_args(tmp_path, sheet, phase='komnaty')
    assert te.run_job(a, chain(tmp_path, ul=shag_ul())) == 0
    assert [z['shag'] for z in json.loads((Path(a.workdir) / te.EKRAN_FILE).read_text(encoding='utf-8'))['zadaniya']] == ['labels']
    b = T.job_args(tmp_path / 'all', sheet)
    assert te.run_job(b, chain(tmp_path / 'all', ul=shag_ul())) == 0
    z = json.loads((Path(b.workdir) / 'result.json').read_text(encoding='utf-8'))['etazhi']['zadaniya']
    assert [x['shag'] for x in z] == ['labels', 'uluchsh', 'reader'] and z[1]['text'] == T_UL and z[1]['md5'] == md5_8(T_UL) and z[0]['text'] == T_GEMINI
    c = T.job_args(tmp_path / 'kesh', sheet)
    assert te.run_job(c, chain(tmp_path / 'kesh', ul=shag_ul(None, 'cache'))) == 0
    assert [x['shag'] for x in json.loads((Path(c.workdir) / 'result.json').read_text(encoding='utf-8'))['etazhi']['zadaniya']] == ['labels', 'reader']


def test_fonovaya_sverka_ne_teryaet_zadanie(tmp_path, sheet, monkeypatch, ro):
    """Фоновая сверка (OCR) пересобирает экран Э2: задание Gemini из прежнего экрана переносится — воркер мог ещё не отправить первый."""
    import test_try_bystro as B
    wd = B._komnaty(tmp_path, sheet, monkeypatch, [])
    ek = wd / te.EKRAN_FILE
    z = te._zadanie('labels', 'Таблица комнат (Gemini)', 'gemini-3.8-flash', 'labels7-try', T_GEMINI)
    ek.write_text(json.dumps({**json.loads(ek.read_text(encoding='utf-8')), 'zadaniya': [z]}, ensure_ascii=False), encoding='utf-8')
    sent = []
    assert 'подсветка готова' in te.run_sverka(wd, lambda: B.OCR_OK, lambda doc: (sent.append(doc), 200)[1], wait_s=2, poll_s=0.01)
    assert json.loads(ek.read_text(encoding='utf-8'))['zadaniya'] == [z] and sent[0]['zadaniya'] == [z]
    wd2 = B._komnaty(tmp_path / 'b', sheet, monkeypatch, [])                                                              # −контроль: задания не было — не появилось
    te.run_sverka(wd2, lambda: B.OCR_OK, None, wait_s=2, poll_s=0.01)
    assert 'zadaniya' not in json.loads((wd2 / te.EKRAN_FILE).read_text(encoding='utf-8'))


# ── реальный прогон: фикстура DB-теста сайта = выход функций на живом задании 43a40 ─────────────────────────────────

def test_fikstura_realnogo_progona_soglasna(tmp_path):
    d = json.loads(REAL.read_text(encoding='utf-8'))
    (lab,), (rd,) = d['komnaty'], d['etazhi']
    for z in (lab, rd):
        assert te._zadanie(z['shag'], z['nazvanie'], z['model'], z['versiya'], z['text']) == z                       # md5 = начало md5 текста, поля по контракту
    assert (lab['versiya'], lab['md5'], rd['versiya'], rd['md5']) == ('labels6-try', '4a7a6a01', 'P-1ef1734f', 'd93b5a5f')
    assert rd['text'].endswith(add(NO_LISTING)) and 'общая 31' not in rd['text']                                       # ушло до П4


ZHIVOE = Path(os.path.expanduser('~/remlab-logs/trial/43a40flNLR_5r0OU22c20A/a1-184704/etazhi'))
SNIMOK = Path(os.path.expanduser('~/remlab-logs/etazhi-walls/voronka/versii-kandidat/20261129-0953-bez-podpisej-A'))


@pytest.mark.skipif(not (ZHIVOE.is_dir() and SNIMOK.is_dir()), reason='папка живого задания 43a40 и его снимок — только на DEV')
def test_zhivoe_zadanie_daet_tu_zhe_fiksturu():
    d = json.loads(REAL.read_text(encoding='utf-8'))
    ctx = SimpleNamespace(run=ZHIVOE / 'run', sid=next(p.name for p in (ZHIVOE / 'plans').iterdir()), plans=ZHIVOE / 'plans', snap={'dir': str(SNIMOK)})
    assert [te.zadanie_labels(ctx)] == d['komnaty'] and [te.zadanie_reader(ctx)] == d['etazhi']
