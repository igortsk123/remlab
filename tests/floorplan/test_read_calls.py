"""Z195-Э2 (план vyzyvalshchik-01, Астра § 4 п. 5, 7, 8 и § 7): общий учёт платных вызовов чтения и единые коды ошибок на стороне воркера.

Сети нет: шлюз Vercel, ключ и сервер учёта — поддельные. Ни один тест модель не зовёт и денег не тратит.
Учёт: `vyzovy_uchet` — клиент ручки сервера `/api/trial/worker/call` (open → event → close); решает сервер (lib/trial/read-calls.ts), воркер лишь спрашивает и пишет.
"""
import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FP = ROOT / 'tools' / 'floorplan'
sys.path.insert(0, str(FP))
import api_opus as A  # noqa: E402
import opus_agent as AG  # noqa: E402
import read_errors as RE  # noqa: E402
import try_etazhi as te  # noqa: E402
import vyzovy_uchet as VU  # noqa: E402

KEY = 'vck_secret_ne_pechatat'
JOB = 'JOB1abcdefgh'


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def otvet(text='{"rooms": []}'):
    ev = [{'type': 'message_start', 'message': {'id': 'msg_1', 'usage': {'input_tokens': 1000, 'output_tokens': 1}}},
          {'type': 'content_block_delta', 'delta': {'type': 'text_delta', 'text': text}},
          {'type': 'message_delta', 'delta': {'stop_reason': 'end_turn'}, 'usage': {'output_tokens': 500}}, {'type': 'message_stop'}]
    return Resp(''.join('event: %s\ndata: %s\n\n' % (e['type'], json.dumps(e)) for e in ev).encode())


class Uchet:
    """Подменный сервер учёта: помнит порядок обращений; `otkaz` — что ответит на open; `down` — сервер недоступен."""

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
        return {'ok': True, 'state': 'settled' if kw.get('ok') else 'failed'}

    def kinds(self):
        return [o[0] if o[0] != 'event' else 'event:' + o[1] for o in self.ops]


@pytest.fixture
def env(tmp_path):
    return {'TRIAL_API_DIR': str(tmp_path / 'traty'), 'TRIAL_OPUS_PUT_FILE': str(tmp_path / 'put'), 'TRIAL_OPUS_PUT': 'api', 'TRIAL_OPUS_ZADANIE': JOB,
            'TRIAL_OPUS_AVTO': '1'}                       # AVTO — API включился сам из-за нехватки учётки (не рубильник владельца): это переход, он под потолком


def argv():
    return AG.build_cmd('/x/claude', 'medium')[1:]


def data(text='прочитай лист'):
    return json.dumps(AG.build_message_text(text), ensure_ascii=False) + '\n'


# ── коды ошибок: одна таблица на TS и Python ────────────────────────────────────────────────────────────────────────────────────────────

CASES = json.loads((ROOT / 'tests' / 'fixtures' / 'read-errors-cases.json').read_text(encoding='utf-8'))['cases']


@pytest.mark.parametrize('c', CASES, ids=[c['name'] for c in CASES])
def test_kody_oshibok_te_zhe_chto_v_ts(c):
    r = RE.classify(c['in'])
    assert (r['code'], r['action'], r['alarm'], r['sub_limit'], r['request_sent']) == (c['code'], c['action'], c['alarm'], c['sub_limit'], c.get('request_sent', True))


def test_tablica_kodov_odna_u_python_i_ts():
    codes = set(json.loads((FP / 'rules' / 'read-errors.json').read_text(encoding='utf-8'))['codes'])
    assert codes == {c['code'] for c in CASES}


def test_429_shlyuza_ne_limit_podpiski_v_prichine_ozhidaniya():
    assert te.prichina_ozhidaniya('API Vercel: rate limit, HTTP 429 [api_rate_limit]') == 'api_limit'
    assert te.prichina_ozhidaniya('API Vercel: нет денег на счёте (quota), HTTP 402 [api_no_money]') == 'dengi'
    assert te.prichina_ozhidaniya('You have hit your limit · resets 5pm') == 'podpiska'      # настоящий лимит подписки — как было


# ── вызов API пишет в общий учёт ────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_udachnyj_vyzov_pishet_chetyre_sobytiya_po_poryadku(env):
    u = Uchet()
    rc, out, err = A.vyzov(argv(), data(), env, lambda req, timeout: otvet(), lambda: KEY, uchet=u)
    assert rc == 0 and not err
    assert u.kinds() == ['open', 'event:request_sent', 'event:answer_received', 'close']
    op = u.ops[0][1]
    assert (op['jobId'], op['path'], op['transition']) == (JOB, 'api', True) and op['key'] and len(op['id']) >= 16
    assert u.ops[-1][1]['ok'] is True and u.ops[-1][1]['usd'] > 0 and u.ops[-1][1]['tokensIn'] == 1000


def test_potolok_na_starte_zadaniya_dejstvuet_i_zapros_ne_idet(env):
    """Дыра 5 Астры: автоматический API на старте задания (TRIAL_OPUS_AVTO) обходил потолок «≤2 перехода» — теперь решает сервер, а не локальный журнал."""
    u = Uchet(otkaz='api_cap')
    ne_zvat = []

    def opener(req, timeout):
        ne_zvat.append(1)
        return otvet()

    rc, out, err = A.vyzov(argv(), data(), env, opener, lambda: KEY, uchet=u)
    assert rc == 1 and not ne_zvat and u.kinds() == ['open']
    assert 'api_cap' in err and 'потолок' in err
    assert A.stroki_trat(env) == []                                                # денег не было — и строки расхода нет


def test_rubilnik_vladelca_ne_perehod(env):
    env = {k: v for k, v in env.items() if k != 'TRIAL_OPUS_AVTO'}
    u = Uchet()
    A.vyzov(argv(), data(), env, lambda req, timeout: otvet(), lambda: KEY, uchet=u)
    assert u.ops[0][1]['transition'] is False


def test_net_vremeni_zaprosa_net_i_api_chosen_ne_pishetsya(env):
    """Дыра 7 Астры: «ушло на API» писалось раньше проверки срока. Теперь срок меньше минимума — учёта нет совсем (ни open, ни события), код api_no_time."""
    env = dict(env, TRIAL_OPUS_DO=str(__import__('time').time() + 70))             # осталось 70 с: меньше 60 + 20 запаса
    u = Uchet()
    rc, out, err = A.vyzov(argv(), data(), env, lambda req, timeout: pytest.fail('в сеть нельзя'), lambda: KEY, uchet=u)
    assert rc == 1 and u.ops == [] and 'api_no_time' in err


def test_net_klyucha_vyzov_zakryt_pustym(env):
    u = Uchet()
    rc, out, err = A.vyzov(argv(), data(), env, lambda req, timeout: pytest.fail('в сеть нельзя'), lambda: None, uchet=u)
    assert rc == 1 and 'api_no_key' in err and u.ops == []                          # ключа нет — вызов даже не открываем (резерв перехода не занимаем)


@pytest.mark.parametrize('status,code', [(402, 'api_no_money'), (429, 'api_rate_limit'), (503, 'api_server')])
def test_oshibka_shlyuza_zakryvaetsya_svoim_kodom(env, status, code):
    def opener(req, timeout):
        raise urllib.error.HTTPError(req.full_url, status, 'x', {}, io.BytesIO(b'{}'))

    u = Uchet()
    rc, out, err = A.vyzov(argv(), data(), env, opener, lambda: KEY, uchet=u)
    close = u.ops[-1][1]
    assert rc == 1 and u.ops[-1][0] == 'close' and close['ok'] is False and close['errorCode'] == code and close['requestSent'] is True
    assert '[%s]' % code in err and str(status) in err                              # слова прежние (по ним opus_agent откладывает задание) + код


def test_oshibka_seti_i_srok_otvet_ne_perepytany(env):
    def seti(req, timeout):
        raise OSError('connection reset')

    u = Uchet()
    A.vyzov(argv(), data(), env, seti, lambda: KEY, uchet=u)
    assert u.ops[-1][1]['errorCode'] == 'api_network' and u.ops[-1][1]['requestSent'] is True


def test_uchet_nedostupen_platnyj_vyzov_ne_idet(env):
    """Решение осторожности (❓ c2 в ХОД): сервер учёта молчит — платить вслепую нельзя, потолок не проверить. Прежние строки traty.jsonl остаются для Э4."""
    rc, out, err = A.vyzov(argv(), data(), env, lambda req, timeout: pytest.fail('в сеть нельзя'), lambda: KEY, uchet=Uchet(down=True))
    assert rc == 1 and 'api_ledger' in err


def test_uchet_ne_nastroen_vyzov_kak_byl(env):
    """Воркер без ручки учёта (старый путь, экзамены, мерки): `uchet=None` и нет адреса сервера → без учёта, как до Э2; тесты прежнего поведения не меняются."""
    rc, out, err = A.vyzov(argv(), data(), env, lambda req, timeout: otvet(), lambda: KEY)
    assert rc == 0 and A.stroki_trat(env)[0]['ok'] is True


def test_poterya_otveta_na_zakrytie_ne_rushit_chtenie(env):
    """Ответ получен, а закрыть вызов на сервере не вышло: результат читателю отдаём (деньги потрачены), строка расхода в журнале есть."""
    class Rvyotsya(Uchet):
        def close(self, cid, **kw):
            raise VU.UchetNedostupen('нет связи')

    rc, out, err = A.vyzov(argv(), data(), env, lambda req, timeout: otvet(), lambda: KEY, uchet=Rvyotsya())
    assert rc == 0 and AG.parse_stream(out)['result']['result'] == '{"rooms": []}' and A.stroki_trat(env)[0]['ok'] is True


def test_z195_e4_rubilnik_na_servere_api_off_zadanie_zhdet_a_ne_otkaz(env):
    """Z195-Э4: сервер выключил платное чтение — open вернул api_off: запроса к шлюзу нет, денег нет, в тексте код [api_off] и слово «пауза», по нему задание ждёт (не отказ)."""
    u = Uchet(otkaz="api_off")
    ne_zvat = []

    def opener(req, timeout):
        ne_zvat.append(1)
        return otvet()

    rc, out, err = A.vyzov(argv(), data(), env, opener, lambda: KEY, uchet=u)
    assert rc == 1 and not ne_zvat and u.kinds() == ["open"]
    assert "[api_off]" in err and "пауза" in err.lower()
    assert A.stroki_trat(env) == []
    assert te.prichina_ozhidaniya(err) == "api_off"                                   # ждём, пока директор не включит; не «лимит подписки» и не «нет денег»
    assert RE.classify({"via": "api", "kind": "off", "text": ""})["code"] == "api_off"
