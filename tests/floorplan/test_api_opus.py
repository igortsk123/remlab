"""T-20261214-landing: /try читает через API Vercel по рубильнику (api_opus.py) и шлёт траты подписчикам @remlabmoney_bot (tg_money.py).

Сети нет: шлюз, Telegram и ключ — поддельные. Ни один тест модель не зовёт."""
import io
import json
import os
import sys
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest

FP = Path(__file__).resolve().parents[2] / 'tools' / 'floorplan'
sys.path.insert(0, str(FP))
import api_opus as A  # noqa: E402
import opus_agent as AG  # noqa: E402
import tg_money as TM  # noqa: E402
import try_etazhi as te  # noqa: E402
import uchetki as U  # noqa: E402

KEY = 'vck_secret_ne_pechatat'
TOK = '123456:SECRET-bot-token'


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def sse(*events) -> Resp:
    return Resp(''.join('event: %s\ndata: %s\n\n' % (e['type'], json.dumps(e)) for e in events).encode())


def otvet(text='{"rooms": []}', stop=True):
    ev = [{'type': 'message_start', 'message': {'id': 'msg_1', 'usage': {'input_tokens': 1000, 'output_tokens': 1, 'cache_creation_input_tokens': 200,
                                                                          'cache_read_input_tokens': 300}}},
          {'type': 'content_block_delta', 'delta': {'type': 'thinking_delta', 'thinking': 'думаю'}},
          {'type': 'content_block_delta', 'delta': {'type': 'text_delta', 'text': text[:3]}},
          {'type': 'content_block_delta', 'delta': {'type': 'text_delta', 'text': text[3:]}},
          {'type': 'message_delta', 'delta': {'stop_reason': 'end_turn'}, 'usage': {'output_tokens': 5000}}]
    return sse(*(ev + [{'type': 'message_stop'}] if stop else ev))


@pytest.fixture
def env(tmp_path):
    return {'TRIAL_API_DIR': str(tmp_path / 'traty'), 'TRIAL_OPUS_PUT_FILE': str(tmp_path / 'put'), 'TRIAL_OPUS_PUT': 'api', 'TRIAL_OPUS_ZADANIE': 'JOB1abcdefgh'}


def argv(model=None, effort='medium'):
    a = AG.build_cmd('/x/claude', effort)[1:]
    if model:
        a[a.index('--model') + 1] = model
    return a


def data(text='прочитай лист'):
    return json.dumps(AG.build_message_text(text), ensure_ascii=False) + '\n'


def test_rubilnik(tmp_path):
    e = {'TRIAL_OPUS_PUT_FILE': str(tmp_path / 'put')}
    assert A.put(e) == 'podpiska'                                  # файла нет — как было
    for txt, want in (('api\n', 'api'), ('API', 'api'), ('podpiska', 'podpiska'), ('да', 'podpiska'), ('', 'podpiska')):
        (tmp_path / 'put').write_text(txt, encoding='utf-8')
        assert A.put(e) == want, txt
    assert A.put({}) == 'podpiska'


def test_rubilnik_komandoj(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv('TRIAL_OPUS_PUT_FILE', str(tmp_path / 'cfg' / 'put'))
    assert A.main(['api']) == 0 and A.put() == 'api'
    assert A.main(['podpiska']) == 0 and A.put() == 'podpiska'
    assert A.main(['chto-to']) == 2 and A.put() == 'podpiska'


def test_na_sebya_beret_tolko_nashu_model_i_pomechennoe_zadanie(env):
    assert A.beret_na_sebya(argv(), env) and A.beret_na_sebya(['--version'], env)
    assert not A.beret_na_sebya(argv('claude-fable-5-2'), env)
    assert not A.beret_na_sebya(argv(), dict(env, TRIAL_OPUS_PUT='podpiska'))
    assert not A.beret_na_sebya(argv(), {})


def test_vyzov_otvechaet_potokom_kak_claude_i_pishet_rashod(env):
    seen = {}

    def opener(req, timeout):
        seen.update(url=req.full_url, head=dict(req.header_items()), body=json.loads(req.data))
        return otvet()

    rc, out, err = A.vyzov(argv(), data(), env, opener, lambda: KEY)
    p = AG.parse_stream(out)
    assert rc == 0 and not err
    assert p['init']['apiKeySource'] == 'none' and p['uchetka']['uchetka'] == 'api-vercel'
    assert p['result']['result'] == '{"rooms": []}' and p['result']['is_error'] is False and p['result']['stop_reason'] == 'end_turn'
    usd = (1000 * 4 + 5000 * 20 + 300 * 0.2 + 200 * 5) / 1e6
    assert p['result']['total_cost_usd'] == pytest.approx(usd) and p['result']['usage']['output_tokens'] == 5000
    b = seen['body']
    assert seen['url'].endswith('/v1/messages') and b['model'] == 'anthropic/claude-opus-5.5' and b['stream'] is True
    assert b['thinking'] == {'type': 'adaptive'} and b['output_config'] == {'effort': 'high'}       # TG 3102: effort high
    assert b['system'] == AG.SYSTEM and b['messages'][0]['content'][0]['text'] == 'прочитай лист' and 'temperature' not in b
    row = A.stroki_trat(env)[0]
    assert (row['zadanie'], row['input'], row['output'], row['cache_read'], row['cache_write'], row['ok']) == ('JOB1abcdefgh', 1000, 5000, 300, 200, True)
    assert row['usd'] == pytest.approx(usd)
    assert KEY not in out + json.dumps(row)


def test_kontrolnyj_vyzov_proverki_besplaten(env):
    def nelzya(*a, **k):
        raise AssertionError('в сеть ходить нельзя')

    rc, out, _ = A.vyzov(argv(), data(A.KONTROL), env, nelzya, nelzya)
    assert rc == 0 and AG.parse_stream(out)['result']['result'] == 'OK' and A.stroki_trat(env) == []


@pytest.mark.parametrize('code', [402, 429])
def test_net_deneg_ili_limit_zadanie_otkladyvaetsya(env, code):
    def opener(req, timeout):
        raise urllib.error.HTTPError(req.full_url, code, 'x', {}, io.BytesIO(b'{}'))

    rc, out, err = A.vyzov(argv(), data(), env, opener, lambda: KEY)
    r = AG.parse_stream(out)['result']
    assert rc == 1 and r['is_error'] and AG.LIMIT_RX.search(r['result']) and str(code) in err     # по этим словам — «очередь занята», не провал
    assert A.stroki_trat(env)[0]['ok'] is False and A.stroki_trat(env)[0]['usd'] == 0


def test_obryv_potoka_oshibka_a_potrachennoe_zapisano(env):
    rc, out, err = A.vyzov(argv(), data(), env, lambda req, timeout: otvet(stop=False), lambda: KEY)
    assert rc == 1 and AG.parse_stream(out)['result']['is_error'] and 'оборвался' in err
    assert A.stroki_trat(env)[0]['usd'] > 0


def test_bez_klyucha_v_set_ne_hodim(env):
    def nelzya(*a, **k):
        raise AssertionError('в сеть ходить нельзя')

    rc, out, err = A.vyzov(argv(), data(), env, nelzya, lambda: None)
    assert rc == 1 and 'нет ключа' in err


def test_obyortka_i_schetchik_po_pometke(monkeypatch, capsys):
    monkeypatch.setenv('TRIAL_OPUS_PUT', 'api')
    monkeypatch.setattr(A, 'main_claude', lambda a: 7)
    assert U.main_claude(argv()) == 7
    monkeypatch.setattr(U, 'best_numbers', lambda: (_ for _ in ()).throw(AssertionError('учётки не спрашиваем')))
    assert U.main_limit(['--chisla']) == 0 and capsys.readouterr().out.split() == ['0', '0', '0', '0']


def test_vorota_try_po_api_ne_zhdut_okno_no_derzhat_sutochnyj_potolok(tmp_path, env):
    def nelzya():
        raise AssertionError('окна подписки не спрашиваем')

    Path(env['TRIAL_OPUS_PUT_FILE']).write_text('api', encoding='utf-8')
    assert te.queue_busy(tmp_path, env=env, numbers=nelzya) is None
    assert 'потолок' in te.queue_busy(tmp_path, env=dict(env, TRIAL_ETAZHI_DAY_CAP='0'), numbers=nelzya)
    Path(env['TRIAL_OPUS_PUT_FILE']).write_text('podpiska', encoding='utf-8')
    assert 'пятичасовое' in te.queue_busy(tmp_path, env=env, now=1000.0, numbers=lambda: (100, 2000, 0, 0))


def test_pul_po_api_ne_schitaet_uchyotki(monkeypatch, tmp_path):
    import worker as wk
    f = tmp_path / 'put'
    f.write_text('api', encoding='utf-8')
    monkeypatch.setenv('TRIAL_OPUS_PUT_FILE', str(f))
    assert wk.Worker.acct_room(SimpleNamespace(cfg=SimpleNamespace(reader='etazhi'))) is None


@pytest.mark.parametrize('put,marks', [('api', 1), ('podpiska', 0)])
def test_zadanie_pomechaetsya_i_otmechaet_konec_tolko_na_api(monkeypatch, tmp_path, put, marks):
    (tmp_path / 'put').write_text(put, encoding='utf-8')
    monkeypatch.setenv('TRIAL_OPUS_PUT_FILE', str(tmp_path / 'put'))
    monkeypatch.setenv('TRIAL_API_DIR', str(tmp_path / 'traty'))
    got = {}

    def run_job(a):
        got['put'] = os.environ.get('TRIAL_OPUS_PUT')
        (Path(a.workdir) / 'spent').write_text('0.004600', encoding='utf-8')
        return 0

    monkeypatch.setattr(te, 'run_job', run_job)
    assert te.main(['job', '--input', str(tmp_path / 'i.jpg'), '--mime', 'image/jpeg', '--workdir', str(tmp_path), '--vlm-root', str(tmp_path),
                    '--job-id=J1', '--cap-usd', '0.1', '--phase', 'build']) == 0
    rows = A.stroki_trat()
    assert got['put'] == put and len(rows) == marks
    if marks:
        assert rows[0]['vid'] == 'konec' and rows[0]['podpisi_usd'] == pytest.approx(0.0046)


# ── бот трат ───────────────────────────────────────────────────────────────────────────────────────────────

class Tg:
    """Поддельные Telegram и шлюз: отвечают на getUpdates / sendMessage / credits, помнят отправленное."""

    def __init__(self, updates=(), blocked=()):
        self.updates, self.blocked, self.sent = list(updates), set(blocked), []

    def __call__(self, req, timeout):
        url = req.full_url
        if url == TM.CREDITS_URL:
            return Resp(json.dumps({'balance': '95.50', 'total_used': '4.50'}).encode())
        body = json.loads(req.data)
        if url.endswith('/getUpdates'):
            res = [u for u in self.updates if u['update_id'] >= body['offset']]
        else:
            if body['chat_id'] in self.blocked:
                raise urllib.error.HTTPError(url, 403, 'blocked', {}, io.BytesIO(b'{}'))
            self.sent.append((body['chat_id'], body['text']))
            res = {}
        return Resp(json.dumps({'ok': True, 'result': res}).encode())


def upd(i, chat, text='/start'):
    return {'update_id': i, 'message': {'chat': {'id': chat}, 'text': text}}


@pytest.fixture
def bot(tmp_path, env):
    (tmp_path / 'bot.env').write_text('REMLABMONEY_BOT_TOKEN=%s\n' % TOK, encoding='utf-8')
    return dict(env, REMLABMONEY_ENV_FILE=str(tmp_path / 'bot.env'))


def vyzov_row(e, job, usd, t, ok=True, oshibka=None):
    A.zapisat({'vid': 'vyzov', 'zadanie': job, 'effort': 'high', 'input': 1000, 'output': 5000, 'cache_read': 0, 'cache_write': 0, 'usd': usd,
               'ok': ok, 'oshibka': oshibka}, e)


def test_token_tolko_iz_fajla(tmp_path, bot):
    assert TM.token(bot) == TOK
    (tmp_path / 'b2').write_text('export REMLABMONEY_BOT_TOKEN="%s"\n' % TOK, encoding='utf-8')
    assert TM.token({'REMLABMONEY_ENV_FILE': str(tmp_path / 'b2')}) == TOK
    assert TM.token({'REMLABMONEY_ENV_FILE': str(tmp_path / 'net')}) is None


def test_podpischiki_start_stop_i_blokirovka():
    st = {'offset': 0, 'chats': [9]}
    t = Tg([upd(1, 5), upd(2, 6, '/start@remlabmoney_bot'), upd(3, 5, '/start'), upd(4, 7, 'привет'), upd(5, 6, '/stop'),
            {'update_id': 6, 'my_chat_member': {'chat': {'id': 9}, 'new_chat_member': {'status': 'kicked'}}}])
    TM.sobrat_podpischikov(st, TOK, t)
    assert st['chats'] == [5] and st['offset'] == 7


def test_otchyot_posle_zaprosa_odin_raz_s_itogom_i_balansom(bot):
    t = Tg([upd(1, 5), upd(2, 6)])
    vyzov_row(bot, 'aaaaaaaa1', 0.5, 0)
    A.zapisat({'vid': 'konec', 'zadanie': 'aaaaaaaa1', 'phase': 'build', 'podpisi_usd': 0.0046}, bot)
    r = TM.obhod(bot, opener=t, key_get=lambda: KEY)
    assert r == {'подписчиков': 2, 'отчётов': 1} and [c for c, _ in t.sent] == [5, 6]
    msg = t.sent[0][1]
    for part in ('aaaaaaaa', 'вход 1 000', 'выход 5 000', '$0.500', 'Gemini): $0.005', 'Итого за запрос: $0.505', 'Всего по /try через API: $0.50 (запросов: 1)',
                 'остаток $95.50', 'всего потрачено по шлюзу $4.50'):
        assert part in msg, part
    TM.obhod(bot, opener=t, key_get=lambda: KEY)
    assert len(t.sent) == 2                                                     # повторно не шлём
    vyzov_row(bot, 'bbbbbbbb2', 1.0, 0)
    A.zapisat({'vid': 'konec', 'zadanie': 'bbbbbbbb2', 'phase': 'all'}, bot)
    TM.obhod(bot, opener=t, key_get=lambda: KEY)
    assert 'Всего по /try через API: $1.50 (запросов: 2)' in t.sent[-1][1]          # накопительно
    assert KEY not in json.dumps(t.sent) and TOK not in (Path(bot['TRIAL_API_DIR']) / 'bot.json').read_text()


def test_otchyot_zhdyot_konca_zadaniya_ili_tishiny(bot):
    t = Tg([upd(1, 5)])
    vyzov_row(bot, 'j', 0.5, 0)
    A.zapisat({'vid': 'konec', 'zadanie': 'j', 'phase': 'komnaty'}, bot)           # конец фазы komnaty — агент ещё может идти
    assert TM.obhod(bot, opener=t, key_get=lambda: KEY)['отчётов'] == 0
    last = A.stroki_trat(bot)[0]['t']
    assert TM.obhod(bot, now=last + TM.TISHINA_S + 1, opener=t, key_get=lambda: KEY)['отчётов'] == 1


def test_zablokirovavshij_otpisyvaetsya_a_povtornaya_oshibka_ne_spamit(bot):
    t = Tg([upd(1, 5), upd(2, 6)], blocked={6})
    for n in (1, 2):
        vyzov_row(bot, 'j', 0.0, 0, ok=False, oshibka='API Vercel: нет денег на счёте (quota), HTTP 402')
        A.zapisat({'vid': 'konec', 'zadanie': 'j', 'phase': 'build'}, bot)
        TM.obhod(bot, opener=t, key_get=lambda: KEY)
    assert [c for c, _ in t.sent] == [5] and 'HTTP 402' in t.sent[0][1]             # один раз на задание, пока денег не тратит
    assert TM.sostoyanie(bot)['chats'] == [5]


def test_sboj_telegram_ne_vydayot_token_i_ne_teryaet_otchyot(bot):
    def upal(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 500, 'x', {}, io.BytesIO(b''))

    vyzov_row(bot, 'j', 0.5, 0)
    A.zapisat({'vid': 'konec', 'zadanie': 'j', 'phase': 'build'}, bot)
    with pytest.raises(TM.TgOshibka) as e:
        TM.obhod(bot, opener=upal, key_get=lambda: KEY)
    assert TOK not in str(e.value) and e.value.__cause__ is None
    t = Tg([upd(1, 5)])
    assert TM.obhod(bot, now=A.stroki_trat(bot)[0]['t'] + TM.SBOR_S + 1, opener=t, key_get=lambda: KEY)['отчётов'] == 1


def test_sbor_start_upal_a_izvestnym_otchyot_vsyo_ravno_uhodit(bot):
    t = Tg([upd(1, 5)])
    vyzov_row(bot, 'j', 0.5, 0)
    A.zapisat({'vid': 'konec', 'zadanie': 'j', 'phase': 'build'}, bot)
    TM.obhod(bot, opener=t, key_get=lambda: KEY)

    def bez_sbora(req, timeout):
        if req.full_url.endswith('/getUpdates'):
            raise urllib.error.HTTPError(req.full_url, 409, 'webhook', {}, io.BytesIO(b''))
        return t(req, timeout)

    vyzov_row(bot, 'k', 0.5, 0)
    A.zapisat({'vid': 'konec', 'zadanie': 'k', 'phase': 'build'}, bot)
    assert TM.obhod(bot, opener=bez_sbora, key_get=lambda: KEY)['отчётов'] == 1 and len(t.sent) == 2


def test_bez_tokena_tishina(tmp_path, env):
    e = dict(env, REMLABMONEY_ENV_FILE=str(tmp_path / 'net'))
    assert TM.obhod(e) == {'подписчиков': 0, 'отчётов': 0} and TM.start_fon(lambda _s: None, e) is None


def test_pod_pytest_boevogo_bota_net():
    assert TM.token() is None                                # фикстура _rubilnik_podpiska уводит файл ключа в пустоту
