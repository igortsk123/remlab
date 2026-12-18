"""Защита от молчаливого упора в суточный потолок прогонов (владелец TG 7431/7433, 17.12: сотня встала на 200/200, никто не знал).
(1) пачка сверяет остаток потолка с размером ДО подачи; (2) воркер пишет статус потолка и причину с временем освобождения; (3) сторож 90 % ДЕЙСТВУЮЩЕГО потолка."""
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import potolok_proverka as pp  # noqa: E402
import try_etazhi as te  # noqa: E402
import worker as wk  # noqa: E402

NOW = 1_800_000_000.0


def _runs(base, n, start_ago=1000, step=10):
    for i in range(n):
        te.record_run(base, f'J{i}', NOW - start_ago + i * step)


def test_cap_status_free_at_is_oldest_run_holding_the_cap(tmp_path):
    _runs(tmp_path, 5, start_ago=5000, step=100)                                   # самый старый — NOW-5000
    st = te.cap_status(tmp_path, {'TRIAL_ETAZHI_DAY_CAP': '5'}, NOW)
    assert (st['cap'], st['used'], st['left']) == (5, 5, 0) and st['free_at'] == NOW - 5000 + 86400
    st = te.cap_status(tmp_path, {'TRIAL_ETAZHI_DAY_CAP': '3'}, NOW)               # перебор на 2: освободится, когда уйдёт 3-й по возрасту
    assert st['left'] == -2 and st['free_at'] == NOW - 4800 + 86400
    st = te.cap_status(tmp_path, {'TRIAL_ETAZHI_DAY_CAP': '6'}, NOW)               # место есть — времени освобождения нет
    assert st['left'] == 1 and st['free_at'] is None


def test_cap_reason_names_free_time_and_keeps_old_prefix(tmp_path):
    _runs(tmp_path, 4, start_ago=300, step=10)
    why = te.queue_busy(tmp_path, env={'TRIAL_ETAZHI_DAY_CAP': '4'}, now=NOW, numbers=lambda: (1, int(NOW) + 100, 1, int(NOW) + 100))
    first = NOW - 300 + 86400
    assert why.startswith('потолок прогонов за сутки: 4 из 4')
    assert f'освободится в {time.strftime("%H:%M", time.gmtime(first))} UTC' in why
    assert f'свободно с {time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(first))}' in why


def test_cap_reason_without_recorded_runs_has_no_time(tmp_path):
    """Потолок упёрт только заданиями в пути (прогон ещё не записан) — времени освобождения не знаем и не выдумываем."""
    why = te.queue_busy(tmp_path, env={'TRIAL_ETAZHI_DAY_CAP': '2'}, now=NOW, numbers=lambda: (1, int(NOW) + 100, 1, int(NOW) + 100), pending=['A', 'B'])
    assert why and 'в пути' in why and 'свободно с' not in why


def test_write_and_read_status_effective_cap(tmp_path):
    _runs(tmp_path, 3)
    st = te.write_potolok(tmp_path, {'TRIAL_ETAZHI_DAY_CAP': '260'}, NOW)
    got = te.read_potolok(tmp_path, NOW + 10)
    assert st['cap'] == 260 and got['cap'] == 260 and got['used'] == 3 and got['left'] == 257 and got['free_at'] is None
    assert not list(tmp_path.glob('*.tmp'))                                          # временный файл не остаётся
    assert te.read_potolok(tmp_path, NOW + 301) is None                              # старше 5 мин — воркер молчит, статус не верим
    assert te.read_potolok(tmp_path / 'нет', NOW) is None


def test_proverka_hvataet_ne_hvataet_ne_znayu(tmp_path):
    assert pp.proverit(tmp_path, 40, NOW)[0] == pp.NE_ZNAYU                          # статуса нет — вслепую не подаём
    _runs(tmp_path, 200)
    te.write_potolok(tmp_path, {'TRIAL_ETAZHI_DAY_CAP': '260'}, NOW)
    code, line = pp.proverit(tmp_path, 60, NOW + 1)
    assert code == pp.OK and 'осталось 60 из 260' in line and 'хватает' in line
    code, line = pp.proverit(tmp_path, 61, NOW + 1)
    assert code == pp.NE_HVATAET and line.startswith('потолок: осталось 60, пачке нужно 61')


def test_proverka_vychitaet_ochered_servera_i_pomechaet_neizvestnuyu(tmp_path):
    _runs(tmp_path, 200)
    env = {'TRIAL_ETAZHI_DAY_CAP': '260'}
    te.write_potolok(tmp_path, env, NOW, queued=25)                                  # осталось 60, из них 25 уже стоят в очереди → пачке доступно 35
    code, line = pp.proverit(tmp_path, 35, NOW + 1)
    assert code == pp.OK and 'осталось 35 из 260' in line and 'в очереди сервера 25' in line
    code, line = pp.proverit(tmp_path, 36, NOW + 1)
    assert code == pp.NE_HVATAET and line.startswith('потолок: осталось 35, пачке нужно 36') and 'в очереди сервера 25' in line
    te.write_potolok(tmp_path, env, NOW, queued=None)                                # воркер очередь не отдал — не блокируем, но говорим
    code, line = pp.proverit(tmp_path, 60, NOW + 1)
    assert code == pp.OK and 'очередь сервера не учтена' in line
    te.write_potolok(tmp_path, env, NOW, queued=500)                                 # очередь больше остатка — остаток 0, не минус
    assert pp.proverit(tmp_path, 1, NOW + 1)[0] == pp.NE_HVATAET and pp.proverit(tmp_path, 0, NOW + 1)[0] == pp.OK
    assert te.read_potolok(tmp_path, NOW + 1)['queued'] == 500


def test_vorota_otkaz_pishet_stroku_direktoru_a_bez_proverki_propuskaet(tmp_path):
    _runs(tmp_path, 10)
    te.write_potolok(tmp_path, {'TRIAL_ETAZHI_DAY_CAP': '12'}, time.time(), queued=1)
    said, hod = [], tmp_path / 'hod.txt'
    assert pp.vorota(5, tmp_path, hod=hod, who='t', out=said.append) == pp.NE_HVATAET
    assert 'в очереди сервера 1' in said[0] and 'London] t → директор: потолок: осталось 1, пачке нужно 5' in hod.read_text(encoding='utf-8')
    said2, hod2 = [], tmp_path / 'hod2.txt'
    assert pp.vorota(5, tmp_path, bez_proverki=True, hod=hod2, out=said2.append) == pp.OK
    assert 'проверка обойдена' in said2[0] and not hod2.exists()                      # обход виден в строке, директору не пишется


def test_proverka_cli_pishet_stroku_direktoru(tmp_path):
    _runs(tmp_path, 10)
    te.write_potolok(tmp_path, {'TRIAL_ETAZHI_DAY_CAP': '10'}, time.time())
    hod = tmp_path / 'hod.txt'
    assert pp.main(['--batch', '5', '--base', str(tmp_path), '--hod', str(hod)]) == pp.NE_HVATAET
    s = hod.read_text(encoding='utf-8')
    assert s.startswith('[') and 'London] p1 → директор: потолок: осталось 0, пачке нужно 5' in s
    hod2 = tmp_path / 'hod2.txt'
    assert pp.main(['--batch', '0', '--base', str(tmp_path), '--hod', str(hod2)]) == pp.OK and not hod2.exists()     # хватает — строки нет


def test_storozh_90_procentov_ot_dejstvuyushchego_potolka(tmp_path):
    env = {'TRIAL_TREVOGA_FILE': str(tmp_path / 'tr.log'), 'TRIAL_ETAZHI_DAY_CAP': '260'}
    _runs(tmp_path, 233, step=1)                                                   # 89,6 % от 260 — тихо
    st = te.cap_status(tmp_path, env, NOW)
    armed, line = te.potolok_trevoga(st, True, env, NOW)
    assert armed and line is None and not (tmp_path / 'tr.log').exists()
    te.record_run(tmp_path, 'J-more', NOW - 5)                                     # 234 = 90,0 % — тревога
    st = te.cap_status(tmp_path, env, NOW)
    armed, line = te.potolok_trevoga(st, True, env, NOW)
    assert not armed and '234 из 260' in line and '90 %' in line
    assert (tmp_path / 'tr.log').read_text(encoding='utf-8').splitlines() == [line]
    armed2, line2 = te.potolok_trevoga(st, armed, env, NOW + 60)                    # пока выше порога — повторов нет
    assert not armed2 and line2 is None and len((tmp_path / 'tr.log').read_text(encoding='utf-8').splitlines()) == 1
    env500 = {**env, 'TRIAL_ETAZHI_DAY_CAP': '500'}                                  # потолок 500: те же 234 — 47 %, считается от действующего
    armed3, line3 = te.potolok_trevoga(te.cap_status(tmp_path, env500, NOW), armed2, env500, NOW)
    assert armed3 and line3 is None                                                  # ниже порога — сторож взведён снова


class _Api:
    """Ответ `GET /api/trial/worker/queue`: (статус, тело) или сетевой сбой."""
    def __init__(self, st=200, body=None, boom=False):
        self.st, self.body, self.boom, self.paths = st, {'ok': True, 'queued': 0} if body is None else body, boom, []

    def call(self, method, path, *a, **k):
        self.paths.append((method, path))
        if self.boom:
            raise wk.NetError('нет сети')
        return self.st, self.body


def _worker(tmp_path, reader='etazhi', api=None):
    w = wk.Worker.__new__(wk.Worker)
    w.api = api or _Api()
    w.cfg = SimpleNamespace(base=tmp_path, reader=reader)
    w.lock = __import__('threading').Lock()
    w.active = {}
    w.potolok_at, w.potolok_armed = 0.0, True
    return w


def test_trevoga_direktoru_idet_cherez_stroka_py_i_vozvrashchaet_prichinu():
    seen = {}

    def run(cmd, **kw):
        seen['cmd'] = cmd
        return SimpleNamespace(returncode=0, stderr='')
    assert te.trevoga_direktoru('ТРЕВОГА 234 из 260', {}, run) == ''
    assert seen['cmd'][1].endswith('tools/direktor/stroka.py') and seen['cmd'][-1] == 'ТРЕВОГА 234 из 260' and '[потолок /try] ' in seen['cmd']
    assert te.trevoga_direktoru('x', {}, lambda c, **k: SimpleNamespace(returncode=1, stderr='❗ не вставлено: окно занято\n')) == '❗ не вставлено: окно занято'
    assert te.trevoga_direktoru('x', {}, lambda c, **k: (_ for _ in ()).throw(OSError('нет python'))).startswith('OSError')
    assert 'выключено' in te.trevoga_direktoru('x', {'TRIAL_TREVOGA_OKNO': '0'}, run)


def test_worker_vstavlyaet_trevogu_v_okno_direktora_odin_raz_za_perekhod(tmp_path, monkeypatch):
    monkeypatch.setenv('TRIAL_ETAZHI_DAY_CAP', '10')
    monkeypatch.setenv('TRIAL_TREVOGA_FILE', str(tmp_path / 'tr.log'))
    sent = []
    monkeypatch.setattr(te, 'trevoga_direktoru', lambda line, *a, **k: sent.append(line) or '')
    _runs(tmp_path, 9, start_ago=100, step=5)
    w = _worker(tmp_path)
    w.potolok_tick(NOW)
    w.trevoga_thread.join(5)
    assert len(sent) == 1 and '9 из 10' in sent[0]
    w.potolok_tick(NOW + 31)                                                         # выше порога по-прежнему — повтора нет
    assert len(sent) == 1


def test_worker_potolok_tick_pishet_status_i_trevogu_raz_v_30_s(tmp_path, monkeypatch):
    monkeypatch.setenv('TRIAL_TREVOGA_OKNO', '0')
    monkeypatch.setenv('TRIAL_ETAZHI_DAY_CAP', '10')
    monkeypatch.setenv('TRIAL_TREVOGA_FILE', str(tmp_path / 'tr.log'))
    _runs(tmp_path, 9, start_ago=100, step=5)
    w = _worker(tmp_path)
    w.potolok_tick(NOW)
    assert te.read_potolok(tmp_path, NOW)['used'] == 9
    assert len((tmp_path / 'tr.log').read_text(encoding='utf-8').splitlines()) == 1
    te.record_run(tmp_path, 'X', NOW - 1)
    w.potolok_tick(NOW + 10)                                                         # чаще раза в 30 с не пишет
    assert te.read_potolok(tmp_path, NOW + 10)['used'] == 9
    w.potolok_tick(NOW + 31)
    st = te.read_potolok(tmp_path, NOW + 31)
    assert st['used'] == 10 and st['left'] == 0 and st['free_at']                    # время освобождения записано
    assert len((tmp_path / 'tr.log').read_text(encoding='utf-8').splitlines()) == 1  # одна тревога за переход, не по строке на проход


def test_worker_queue_size_chitaet_server_i_ne_padaet(tmp_path):
    w = _worker(tmp_path, api=_Api(body={'ok': True, 'queued': 7}))
    assert w.queue_size() == 7 and w.api.paths == [('GET', '/api/trial/worker/queue')]
    assert _worker(tmp_path, api=_Api(st=404, body=None)).queue_size() is None       # сервер ещё без маршрута
    assert _worker(tmp_path, api=_Api(boom=True)).queue_size() is None               # нет сети
    assert _worker(tmp_path, api=_Api(body={'queued': -1})).queue_size() is None     # мусор не принимаем
    assert _worker(tmp_path, api=_Api(body={'queued': True})).queue_size() is None


def test_worker_potolok_tick_kladet_ochered_servera_v_status(tmp_path, monkeypatch):
    monkeypatch.setenv('TRIAL_TREVOGA_OKNO', '0')
    monkeypatch.setenv('TRIAL_ETAZHI_DAY_CAP', '100')
    monkeypatch.setenv('TRIAL_TREVOGA_FILE', str(tmp_path / 'tr.log'))
    _runs(tmp_path, 4)
    _worker(tmp_path, api=_Api(body={'ok': True, 'queued': 9})).potolok_tick(NOW)
    assert te.read_potolok(tmp_path, NOW)['queued'] == 9
    _worker(tmp_path, api=_Api(boom=True)).potolok_tick(NOW + 40)                    # сервер не ответил — статус всё равно пишется, очередь «не знаю»
    st = te.read_potolok(tmp_path, NOW + 40)
    assert st['used'] == 4 and st['queued'] is None


def test_worker_potolok_tick_tolko_put_etazhi(tmp_path):
    w = _worker(tmp_path, reader='legacy')
    w.potolok_tick(NOW)
    assert not (tmp_path / te.POTOLOK_FILE).exists()
