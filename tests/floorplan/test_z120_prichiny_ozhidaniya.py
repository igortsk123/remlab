"""Z120 (план устойчивости /try, слабое место 3 и 6): «лимит подписки» и «нет денег на API» — разные причины, и директору — суточная строка.

* Лимит подписки/неделя проходят сами — задание ждёт молча, как было. Нет денег на счёте API (402) само не пройдёт: ждать бесполезно, пока владелец
  не пополнит, поэтому в окно директора уходит ОДНА тревога за 6 часов; в `error.json` задания причина названа словами («лимит подписки — …» / «нет денег на API — …»).
* `svodka_try.stroka_direktoru`: «заданий / по подписке / по API / переходов на API / долл.» за 24 ч — те же числа, что в сводке владельцу.
"""
import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(1, str(ROOT / 'tools' / 'ops'))
sys.path.insert(2, str(Path(__file__).resolve().parent))
import pipeline  # noqa: E402,F401 — `pipeline` листа (floorplan) ДО остальных: `tools/scout/pipeline.py` того же имени исполняет прогон при импорте
import try_etazhi as te  # noqa: E402
from test_try_etazhi import fake_chain, job_args, sheet  # noqa: E402,F401 — `sheet` — фикстура
from test_api_opus import bot, env, vyzov_opus, vyzov_row, work, zapros  # noqa: E402,F401 — фикстуры и помощники сводки

DENGI = 'API Vercel: нет денег на счёте (quota), HTTP 402'
PODPISKA = 'неделя 61 % ≥ 60 % (сброс 03.12)'


@pytest.mark.parametrize('why,kind', [
    (DENGI, 'dengi'),
    ('stderr про лимит: API Vercel: нет денег на счёте (quota)', 'dengi'),        # «quota» стоит в обоих текстах — деньги проверяются первыми
    ('HTTP 402', 'dengi'),
    (PODPISKA, 'podpiska'),
    ('лимит подписки: 5-hour limit reached', 'podpiska'),
    ('API Vercel: rate limit, HTTP 429', 'api_limit'),                            # 429 шлюза — не лимит подписки (Z195-Э1/Э2, test_z195_vyzyvalshchik:231); пройдёт сам
    ('quota', 'podpiska'),
    ('', 'podpiska'),
])
def test_prichina_ozhidaniya(why, kind):
    assert te.prichina_ozhidaniya(why) == kind


def _otkaz(tmp_path, sheet, monkeypatch, stop_text):
    """Задание: агент отказал с этим STOP-текстом → (rc, error.json, тревоги)."""
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    monkeypatch.setenv('TRIAL_TREVOGA_FILE', str(tmp_path / 'trevogi.log'))
    trevogi = []
    monkeypatch.setattr(te, 'trevoga_direktoru', lambda line, env=None, run=None, shapka='': trevogi.append((shapka, line)) or '')
    ch = fake_chain(tmp_path, refuse='nothing')
    agent = ch['agent']

    def agent_stop(ctx):
        agent(ctx)
        (ctx.run / 'STOP').write_text(stop_text)
        return 0
    ch['agent'] = agent_stop
    a = job_args(tmp_path, sheet)
    rc = te.run_job(a, ch)
    return rc, json.loads((Path(a.workdir) / 'error.json').read_text(encoding='utf-8')), trevogi


def test_podpiska_zhdyot_molcha_s_podpisyu_prichiny(tmp_path, sheet, monkeypatch):
    rc, err, trevogi = _otkaz(tmp_path, sheet, monkeypatch, PODPISKA)
    assert rc == 3 and err['code'] == 'waiting_capacity' and err['retryAfterSec'] == 1800
    assert err['detail'].startswith('etazhi: лимит подписки — ') and 'неделя 61 %' in err['detail']
    assert trevogi == []                                                          # лимит подписки проходит сам — директора не будим


def test_net_deneg_api_zhdyot_i_zovyot_direktora(tmp_path, sheet, monkeypatch):
    rc, err, trevogi = _otkaz(tmp_path, sheet, monkeypatch, DENGI)
    assert rc == 3 and err['code'] == 'waiting_capacity' and err['retryable'] is True      # задание не пропадает: вернётся в очередь, как при лимите
    assert err['detail'].startswith('etazhi: нет денег на API — ') and '402' in err['detail']
    assert len(trevogi) == 1 and trevogi[0][0] == '[деньги API] '
    assert 'нет денег' in trevogi[0][1] and 'владелец' in trevogi[0][1] and 'подписка тут ни при чём' in trevogi[0][1]
    assert 'ТРЕВОГА /try' in (tmp_path / 'trevogi.log').read_text(encoding='utf-8')         # та же строка — в журнал тревог


def test_trevoga_dengi_ne_chashche_raza_v_6_chasov(tmp_path, monkeypatch):
    env = {'TRIAL_TREVOGA_FILE': str(tmp_path / 'trevogi.log')}
    monkeypatch.setattr(te, 'trevoga_direktoru', lambda *a, **k: '')
    t0 = 1_800_000_000.0
    assert te.trevoga_dengi(DENGI, env, t0) == 'ok'
    assert te.trevoga_dengi(DENGI, env, t0 + 3600) == ''                          # час спустя — тихо
    assert te.trevoga_dengi(DENGI, env, t0 + te.DENGI_TREVOGA_S - 1) == ''
    assert te.trevoga_dengi(DENGI, env, t0 + te.DENGI_TREVOGA_S + 1) == 'ok'      # через 6 часов — снова
    assert len((tmp_path / 'trevogi.log').read_text(encoding='utf-8').splitlines()) == 2


def test_trevoga_dengi_sboj_okna_ne_teryaet_zadanie(tmp_path, monkeypatch):
    env = {'TRIAL_TREVOGA_FILE': str(tmp_path / 'trevogi.log')}
    monkeypatch.setattr(te, 'trevoga_direktoru', lambda *a, **k: 'окно занято')
    assert te.trevoga_dengi(DENGI, env, 1_800_000_000.0) == 'окно занято'         # причина сбоя возвращается, исключения нет


def test_trevoga_dengi_idyot_cherez_okno_direktora_s_svoej_shapkoj(tmp_path, trevogi_popen):
    """Без подмены: тревога про деньги — тот же путь `trevoga_direktoru` (в тесте — заглушка conftest, настоящего окна не трогаем), шапка своя."""
    env = {'TRIAL_TREVOGA_FILE': str(tmp_path / 'trevogi.log')}
    assert te.trevoga_dengi(DENGI, env, 1_800_000_000.0) == 'ok'
    assert len(trevogi_popen) == 1 and trevogi_popen[0][-3:-1] == ['--shapka', '[деньги API] '] and 'нет денег' in trevogi_popen[0][-1]
    trevogi_popen.clear()


# ── суточная строка директору ─────────────────────────────────────────────────────────────────────────────────

def test_stroka_direktoru_chisla_za_sutki(work, monkeypatch, tmp_path):
    import svodka_try as SV
    monkeypatch.setenv('UCHETKI_LOG', str(tmp_path / 'uchetki.jsonl'))
    now, w = time.time(), Path(work['TRIAL_WORK_DIR'])                              # строку трат `zapisat` датирует сама — «сейчас» настоящее
    zapros(w, 'JOBaaaaaaaa', now - 300, [vyzov_opus(vhod=1000, vyhod=2000), vyzov_opus('pakardev', 10, 20)])
    zapros(w, 'JOBbbbbbbbb', now - 2000, [vyzov_opus(vhod=100, vyhod=200)])
    zapros(w, 'JOBdddddddd', now - 5000, [vyzov_opus(vhod=5, vyhod=5)])              # старше часа, но в сутках — считается (окно именно 24 ч)
    zapros(w, 'JOBcccccccc', now - 90000, [vyzov_opus(vhod=7, vyhod=7)])           # старше суток — не считается
    zapros(w, 'JOBapi00000', now - 100, [vyzov_opus('api-vercel', 1000, 2000)])
    vyzov_row(work, 'JOBapi00000', 0.5, now - 100)                                 # настоящие деньги по API
    t = SV.stroka_direktoru(work, now)
    assert 'заданий 4' in t and 'вызовов по подписке 4' in t and 'по API 1' in t and '0.500 долл.' in t, t
    assert '\n' not in t                                                           # одна строка
    assert 'переходов на API 0' in t
    import uchetki
    for _ in range(2):
        uchetki.journal({'режим': 'вызов', 'итог': uchetki.PEREHOD_ITOG, 'ошибка': 'все учётки в карантине'})
    assert 'переходов на API 2' in SV.stroka_direktoru(work, time.time())            # переходы — из журнала выбора учёток, за сутки UTC


def test_komanda_stroka_pechataet_i_s_flagom_zovyot_okno(work, monkeypatch, capsys, trevogi_popen):
    import svodka_try as SV
    for k, v in work.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv('TRIAL_TREVOGA_OKNO', raising=False)                                       # окно «включено»; run по умолчанию — заглушка conftest
    assert SV.main(['--stroka']) == 0
    assert capsys.readouterr().out.startswith('/try за 24 ч') and trevogi_popen == []            # без флага окно директора не трогаем
    assert SV.main(['--stroka', '--direktoru']) == 0
    assert len(trevogi_popen) == 1 and trevogi_popen[0][-3:-1] == ['--shapka', '[/try за сутки] '] and trevogi_popen[0][-1].startswith('/try за 24 ч')
    trevogi_popen.clear()


def test_stroka_direktoru_chego_net_pishet_net_dannyh(work):
    import svodka_try as SV
    t = SV.stroka_direktoru(work, 1_800_000_000.0)                                 # нет etazhi-runs.jsonl
    assert 'заданий: нет данных' in t and 'по подписке: нет данных' in t and 'заданий 0' not in t
