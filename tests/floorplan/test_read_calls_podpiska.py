"""Z195-Э4 (допол. c2 16:25, итоги ЭТАЖИ-ТЕСТ1): чтение по ПОДПИСКЕ тоже пишется в общий учёт вызовов (read_calls, path=subscription) — расход чтений виден «подписка или API».
Вокруг `uchetki.run_claude` (вход `main_claude`): open → request_sent → close с токенами; денег по подписке нет (usd не шлём). Сбой сервера учёта бесплатное чтение НЕ останавливает (в отличие от API).
Модель и сеть не зовутся: `run_claude` и сервер учёта подменены."""
import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import api_opus as A  # noqa: E402
import opus_agent as AG  # noqa: E402
import uchetki as U  # noqa: E402
import vyzovy_uchet as VU  # noqa: E402

JOB = 'JOB1abcdefgh'


class Uchet:
    def __init__(self, otkaz=None, down=False):
        self.ops, self.otkaz, self.down = [], otkaz, down

    def _go(self):
        if self.down:
            raise VU.UchetNedostupen('сервер учёта не отвечает')

    def open(self, call):
        self._go()
        self.ops.append(('open', call))
        return {'ok': False, 'code': self.otkaz} if self.otkaz else {'ok': True, 'again': False}

    def event(self, cid, kind, detail=None):
        self._go()
        self.ops.append(('event', kind))
        return {'ok': True}

    def close(self, cid, **kw):
        self._go()
        self.ops.append(('close', kw))
        return {'ok': True}

    def kinds(self):
        return [o[0] if o[0] != 'event' else 'event:' + o[1] for o in self.ops]


ENV = {'TRIAL_OPUS_ZADANIE': JOB, 'TRIAL_WORKER_ID': 'w1', 'TRIAL_UCHET_ATTEMPT': '2', 'TRIAL_UCHET_LEASE': 'L' * 20, 'TRIAL_OPUS_FAZA': 'raster'}
ARGV = AG.build_cmd('/x/claude', 'medium')[1:]


def data(text='прочитай лист'):
    return json.dumps(AG.build_message_text(text), ensure_ascii=False) + '\n'


def result(usage=None, is_error=False, text='{"rooms": []}'):
    return json.dumps({'type': 'result', 'is_error': is_error, 'result': text, 'usage': usage or {'input_tokens': 1200, 'output_tokens': 340}}) + '\n' + \
        json.dumps({'type': 'uchetka', 'uchetka': 'pak', 'zapasy': {}, 'propushcheny': {}, 'popytki': [{'uchetka': 'pak', 'itog': 'ok', 'rc': 0}]}) + '\n'


def vyzvat(monkeypatch, ret, uchet, env=ENV, d=None):
    vyzovy = []

    def fake(argv, dat, *a, **k):
        vyzovy.append(dat)
        if isinstance(ret, Exception):
            raise ret
        return ret
    monkeypatch.setattr(U, 'run_claude', fake)
    return U.vyzov_s_uchetom(ARGV, d or data(), env=env, uchet=uchet), vyzovy


def test_podpiska_uspeh_open_sent_close_s_tokenami_bez_deneg(monkeypatch):
    u = Uchet()
    (rc, out, err), vyz = vyzvat(monkeypatch, (0, result(), ''), u)
    assert (rc, len(vyz)) == (0, 1) and json.loads(out.splitlines()[0])['result'] == '{"rooms": []}'
    assert u.kinds() == ['open', 'event:request_sent', 'close']
    op = u.ops[0][1]
    assert (op['jobId'], op['path'], op['transition'], op['attempt'], op['workerId'], op['phase']) == (JOB, 'subscription', False, 2, 'w1', 'raster') and op['key'] and len(op['id']) >= 16
    cl = u.ops[-1][1]
    assert cl['ok'] is True and cl['tokensIn'] == 1200 and cl['tokensOut'] == 340 and 'usd' not in cl and cl.get('requestSent') is True
    assert cl['account'] == 'pak'                                                 # какая из наших подписок читала (владельцу в «Загрузках», Z177-n82)


def test_podpiska_net_uchetki_zapros_ne_uhodil_void(monkeypatch):
    u = Uchet()
    otvet = json.dumps({'type': 'result', 'is_error': True, 'result': U.OTVET_NET_UCHETKI + ' — все заняты'}, ensure_ascii=False) + '\n'
    (rc, out, err), _ = vyzvat(monkeypatch, (1, otvet, 'x'), u)
    assert rc == 1 and out == otvet
    cl = u.ops[-1][1]
    assert (cl['ok'], cl['errorCode'], cl['requestSent']) == (False, 'sub_no_account', False)


def test_podpiska_vse_otkazali_po_limitu_kod_sub_limit(monkeypatch):
    u = Uchet()
    out = json.dumps({'type': 'result', 'is_error': True, 'result': 'You have hit your limit'}) + '\n' + json.dumps(
        {'type': 'uchetka', 'uchetka': 'pak', 'popytki': [{'uchetka': 'pak', 'itog': 'limit', 'prichina': 'You have hit your limit · resets 5pm'}]}) + '\n'
    vyzvat(monkeypatch, (1, out, ''), u)
    cl = u.ops[-1][1]
    assert (cl['ok'], cl['errorCode']) == (False, 'sub_limit') and cl.get('requestSent') is not False


def test_podpiska_ispolnenie_upalo_vyzov_zakryt_i_oshibka_idet_dalshe(monkeypatch):
    u = Uchet()
    with pytest.raises(U.NoAccount):
        vyzvat(monkeypatch, U.NoAccount('нет учёток'), u)
    assert u.kinds() == ['open', 'event:request_sent', 'close'] and u.ops[-1][1]['ok'] is False and u.ops[-1][1]['errorCode'] == 'sub_no_account'


def test_podpiska_server_uchyota_ne_otvechaet_chtenie_idet_bez_zapisi(monkeypatch):
    u = Uchet(down=True)
    (rc, out, err), vyz = vyzvat(monkeypatch, (0, result(), ''), u)
    assert rc == 0 and len(vyz) == 1 and u.ops == []                              # бесплатное чтение не стоит из-за сервера учёта


def test_podpiska_zapis_ne_poluchena_otkaz_servera_chtenie_idet(monkeypatch):
    for kod in ('lease_lost', 'api_cap'):
        u = Uchet(otkaz=kod)
        (rc, _out, _err), vyz = vyzvat(monkeypatch, (0, result(), ''), u)
        assert rc == 0 and len(vyz) == 1 and u.kinds() == ['open']                # нет записи — нет и закрытия


def test_podpiska_bez_nastroennogo_ucheta_kak_ranshe(monkeypatch):
    (rc, out, err), vyz = vyzvat(monkeypatch, (0, result(), ''), None, env={})
    assert rc == 0 and len(vyz) == 1                                              # экзамены, мерки: ни open, ни close, ни сети


def test_kontrolnyj_vyzov_ne_pishetsya(monkeypatch):
    u = Uchet()
    d = json.dumps(AG.build_message_text(A.KONTROL)) + '\n'
    vyzvat(monkeypatch, (0, result(), ''), u, d=d)
    assert u.ops == []


def test_main_claude_podpiska_pishet_vyzov(monkeypatch):
    u = Uchet()
    monkeypatch.setattr(VU, 'iz_okruzheniya', lambda env: u)
    monkeypatch.setattr(U, 'run_claude', lambda argv, dat, *a, **k: (0, result(), ''))
    monkeypatch.setattr(A, 'beret_na_sebya', lambda argv: False)
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    out = io.BytesIO()
    monkeypatch.setattr(sys, 'stdin', SimpleNamespace(buffer=io.BytesIO(data().encode('utf-8'))))
    monkeypatch.setattr(sys, 'stdout', SimpleNamespace(buffer=out))
    monkeypatch.setattr(sys, 'stderr', SimpleNamespace(buffer=io.BytesIO()))
    assert U.main_claude(ARGV) == 0
    assert u.kinds() == ['open', 'event:request_sent', 'close'] and u.ops[0][1]['path'] == 'subscription' and b'rooms' in out.getvalue()


def test_perehod_na_api_posle_podpiski_dva_vyzova_po_odnomu_klyuchu(monkeypatch):
    """Подписка отказала → тот же запрос идёт на API: в учёте две записи с одним отпечатком, у API — transition; подписочная закрыта до открытия API."""
    u = Uchet()
    monkeypatch.setattr(VU, 'iz_okruzheniya', lambda env: u)
    otvet = json.dumps({'type': 'result', 'is_error': True, 'result': U.OTVET_NET_UCHETKI + ' — нет'}, ensure_ascii=False) + '\n'
    monkeypatch.setattr(U, 'run_claude', lambda argv, dat, *a, **k: (1, otvet, 'x'))
    monkeypatch.setattr(A, 'beret_na_sebya', lambda argv: False)
    monkeypatch.setattr(A, 'mozhno_bez_uchetok', lambda argv: True)
    vzyaty = {}
    monkeypatch.setattr(U, 'perehod_na_api', lambda argv, dat, why: vzyaty.setdefault('why', why) and 0)
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(sys, 'stdin', SimpleNamespace(buffer=io.BytesIO(data().encode('utf-8'))))
    assert U.main_claude(ARGV) == 0 and 'why' in vzyaty
    assert u.kinds() == ['open', 'event:request_sent', 'close'] and u.ops[-1][1]['ok'] is False
