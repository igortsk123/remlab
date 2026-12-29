"""Z195-Э2, приёмка c2 (❓4): общий учёт вызовов должен ДОХОДИТЬ до `claude`-обёртки внутри opus_agent. Платных вызовов нет: подставная программа печатает своё окружение.
Находка: `opus_agent.clean_env` убирает имена с TOKEN/KEY/SECRET — токен воркера до обёртки не доходит, и учёт молча выключался бы. Токен воркера агенту не даём (он сильнее нужного):
обёртка ходит в ручку учёта по токену АРЕНДЫ задания (`TRIAL_UCHET_LEASE`), ручка принимает его для open/event/close (tests/unit/z195-call-route-db.test.ts)."""
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FP = ROOT / 'tools' / 'floorplan'
sys.path.insert(0, str(FP))
import opus_agent as AG  # noqa: E402
import vyzovy_uchet as VU  # noqa: E402

WORKER_ENV = {'PATH': '/usr/bin:/bin', 'TRIAL_API_URL': 'https://stend.example', 'TRIAL_WORKER_TOKEN': 'sekret-vorkera', 'TRIAL_UCHET_LEASE': 'L' * 24,
              'TRIAL_UCHET_ATTEMPT': '2', 'TRIAL_WORKER_ID': 'w-1', 'TRIAL_OPUS_ZADANIE': 'JOB1abcdefgh', 'TRIAL_OPUS_AVTO': '1', 'VERCEL_AI_GATEWAY_KEY': 'vck_sekret'}
FAKE_CLAUDE = ("import json, os, sys\nsys.stdin.read()\n"
               "print(json.dumps({k: os.environ.get(k) for k in ['TRIAL_API_URL','TRIAL_WORKER_TOKEN','TRIAL_UCHET_LEASE','TRIAL_UCHET_ATTEMPT','TRIAL_WORKER_ID','TRIAL_OPUS_ZADANIE','VERCEL_AI_GATEWAY_KEY']}))\n")


def test_uchet_dohodit_do_processa_claude_v_ochishchennom_okruzhenii(tmp_path, monkeypatch):
    monkeypatch.setattr(AG, 'CWD', str(tmp_path / 'cwd-empty'))                                     # папки ещё нет: _run сам её создаёт (на раннере CI её нет); в домашнюю папку тест не пишет
    fake = tmp_path / 'fake_claude.py'
    fake.write_text(FAKE_CLAUDE, encoding='utf-8')
    env, removed = AG.clean_env(WORKER_ENV)
    p = AG._run([sys.executable, str(fake)], AG.build_message_text('x'), env)
    seen = json.loads(p.stdout.strip().splitlines()[-1])
    assert seen['TRIAL_UCHET_LEASE'] == 'L' * 24 and seen['TRIAL_API_URL'] == 'https://stend.example' and seen['TRIAL_UCHET_ATTEMPT'] == '2' and seen['TRIAL_OPUS_ZADANIE'] == 'JOB1abcdefgh'
    assert seen['TRIAL_WORKER_TOKEN'] is None and seen['VERCEL_AI_GATEWAY_KEY'] is None                  # секреты воркера и шлюза агенту по-прежнему не даём
    assert 'TRIAL_WORKER_TOKEN' in removed
    assert VU.iz_okruzheniya(env) is not None                                                           # учёт в очищенном окружении настроен (адрес + аренда)


def test_bez_adresa_ili_arendy_ucheta_net():
    assert VU.iz_okruzheniya({'TRIAL_API_URL': 'https://x'}) is None
    assert VU.iz_okruzheniya({'TRIAL_UCHET_LEASE': 'L' * 24}) is None


def test_zapros_bez_tokena_vorkera_nesyot_token_arendy():
    seen = []

    class R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"ok": true}'

    def opener(req, timeout):
        seen.append((req.get_header('Authorization'), json.loads(req.data)))
        return R()

    u = VU.iz_okruzheniya({'TRIAL_API_URL': 'https://x', 'TRIAL_UCHET_LEASE': 'L' * 24})
    u.opener = opener
    u.event('c1', 'request_sent')
    u.close('c1', ok=True, usd=0.1)
    assert [s[0] for s in seen] == [None, None]                                                         # токена воркера нет — заголовка нет
    assert [s[1].get('leaseToken') for s in seen] == ['L' * 24, 'L' * 24]                                # ручка сверяет вызов с арендой
    w = VU.iz_okruzheniya({'TRIAL_API_URL': 'https://x', 'TRIAL_UCHET_LEASE': 'L' * 24, 'TRIAL_WORKER_TOKEN': 't' * 20})
    w.opener = opener
    w.event('c2', 'request_sent')
    assert seen[-1][0] == 'Bearer ' + 't' * 20                                                          # у воркера (токен есть) — как прежде


def test_run_sam_sozdayot_rabochuyu_papku(tmp_path, monkeypatch):
    cwd = tmp_path / 'net' / 'takoj' / 'papki'
    monkeypatch.setattr(AG, 'CWD', str(cwd))
    assert not cwd.exists()
    fake = tmp_path / 'fake_claude.py'
    fake.write_text("import sys\nsys.stdin.read()\nprint('ok')\n", encoding='utf-8')
    p = AG._run([sys.executable, str(fake)], AG.build_message_text('x'), {'PATH': '/usr/bin:/bin'})
    assert p.returncode == 0 and p.stdout.strip() == 'ok' and cwd.is_dir()
