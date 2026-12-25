"""T-20261214-landing: /try читает через API Vercel по рубильнику (api_opus.py) и шлёт траты подписчикам @remlabmoney_bot (tg_money.py).

Сети нет: шлюз, Telegram и ключ — поддельные. Ни один тест модель не зовёт."""
import io
import json
import os
import sys
import time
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


# ── кнопка «Сводка» (T-20261216-traty-svodka, владелец TG 5881/5886) ────────────────────────────────────────

def zapros(papka, job, t, vyzovy=(), shag=None):
    """Запрос /try: строка в etazhi-runs.jsonl и (если есть) вызовы Opus в <job>/a1-1/etazhi/run/vetka-a/calls.jsonl."""
    with open(papka / 'etazhi-runs.jsonl', 'a', encoding='utf-8') as f:
        f.write(json.dumps(dict({'t': t, 'job': job}, **({'shag': shag} if shag else {}))) + '\n')
    if vyzovy:
        d = papka / job / 'a1-1' / 'etazhi' / 'run' / 'vetka-a'
        d.mkdir(parents=True)
        (d / 'calls.jsonl').write_text(''.join(json.dumps(v, ensure_ascii=False) + '\n' for v in vyzovy), encoding='utf-8')


def vyzov_opus(uchetka='algor', vhod=1000, vyhod=5000, spisok=0.25):
    return {'at': '11:29:50', 'учётка': uchetka, 'tokens_in': vhod, 'tokens_out': vyhod, 'usd': 0.0, 'usd_list': spisok, 'ok': True}


@pytest.fixture
def work(tmp_path, bot):
    (tmp_path / 'work').mkdir()
    return dict(bot, TRIAL_WORK_DIR=str(tmp_path / 'work'))


def test_svodka_schitaet_okna_15_min_1_chas_24_chasa(work):
    import svodka_try as SV
    now, w = 1_800_000_000.0, Path(work['TRIAL_WORK_DIR'])
    zapros(w, 'JOBaaaaaaaa', now - 300, [vyzov_opus(vhod=1000, vyhod=2000), vyzov_opus('pakardev', 10, 20)])      # 15 мин
    zapros(w, 'JOBbbbbbbbb', now - 2000, [vyzov_opus(vhod=100, vyhod=200)])                                       # 1 ч
    zapros(w, 'JOBccccccc', now - 5000)                                                                          # 24 ч, вызовов Opus нет
    zapros(w, 'JOBdddddddd', now - 90000, [vyzov_opus(vhod=7, vyhod=7)])                                           # старше суток — не считается
    zapros(w, 'JOBeeeeeeee', now - 60, shag='uluchsh')                                                           # улучшатель — не запрос
    zapros(w, 'JOBbbbbbbbb', now - 1900)                                                                         # то же задание записано дважды — один запрос, вызовы не задваиваются
    d = SV.schitat(work, now)
    assert [d['okna'][s]['zaprosov'] for s in (900, 3600, 86400)] == [1, 2, 3]
    assert d['okna'][900]['vyzovov'] == 2 and d['okna'][900]['vhod'] == 1010 and d['okna'][900]['vyhod'] == 2020
    assert d['okna'][86400]['vhod'] == 1110 and d['okna'][86400]['bez_vyzovov'] == 1
    assert set(d['uchetki']) == {'algor', 'pakardev'} and d['uchetki']['algor']['vyzovov'] == 2
    t = SV.tekst(work, now, {'balance': 95.5, 'total_used': 4.5})
    for part in ('За 15 мин: запросов 1', 'За 1 ч: запросов 2', 'За 24 ч: запросов 3', 'вход 1 110', 'Темп в час: 2,0 (за 1 ч), 0,1 (за 24 ч)',
                 'подписка algor: вызовов 2', 'подписка pakardev: вызовов 1', 'API Vercel: вызовов 0', 'Последний запрос:', 'JOBaaaaa',
                 'остаток $95.50'):
        assert part in t, part
    assert 'JOBccccc' not in t.split('Последний запрос:')[0]                                                        # «последний» — по времени: самый поздний из запросов


def test_svodka_api_po_traty_a_ne_dvazhdy(work):
    import svodka_try as SV
    now, w = time.time(), Path(work['TRIAL_WORK_DIR'])
    zapros(w, 'JOBapi00000', now - 100, [vyzov_opus('api-vercel', 1000, 2000), vyzov_opus('algor', 5, 6)])
    vyzov_row(work, 'JOBapi00000', 0.5, 0)                                                                         # настоящие деньги — traty.jsonl
    t = SV.tekst(work, now)
    assert 'API Vercel: вызовов 1, вход 1 000, выход 5 000 — $0.500' in t and 'подписка algor: вызовов 1' in t and 'подписка api-vercel' not in t


def test_svodka_chego_net_pishet_net_dannyh(work):
    import svodka_try as SV
    t = SV.tekst(work, 1_800_000_000.0, None)                                       # ни etazhi-runs.jsonl, ни баланса
    assert 'Запросы: нет данных' in t and 'баланс — нет данных' in t and 'За 15 мин' not in t
    w = Path(work['TRIAL_WORK_DIR'])
    zapros(w, 'JOBnotokens', 1_800_000_000.0 - 10)                                  # запрос есть, вызовов Opus ещё нет
    t = SV.tekst(work, 1_800_000_000.0, None)
    assert 'За 15 мин: запросов 1, токены: нет данных' in t and 'по подписке вызовов за 24 ч нет' in t


class TgTela(Tg):
    """Tg, который помнит и тело sendMessage целиком (reply_markup)."""

    def __call__(self, req, timeout):
        if req.full_url.endswith('/sendMessage'):
            self.tela = getattr(self, 'tela', []) + [json.loads(req.data)]
        return super().__call__(req, timeout)


@pytest.mark.parametrize('slovo', ['Сводка', '/svodka', '/svodka@remlabmoney_bot', ' сводка '])
def test_knopka_svodka_otvechaet_tolko_podpischiku_i_s_klaviaturoj(work, slovo):
    t = TgTela([upd(1, 5), upd(2, 6), upd(3, 5, slovo), upd(4, 9, slovo)])        # 5 и 6 подписаны, 9 — нет
    r = TM.obhod(work, opener=t, key_get=lambda: KEY)
    assert r == {'подписчиков': 2, 'отчётов': 0} and [c for c, _ in t.sent] == [5]
    assert t.sent[0][1].startswith('Сводка /try,') and 'Запросы: нет данных' in t.sent[0][1]
    assert t.tela[0]['reply_markup']['keyboard'] == [[{'text': 'Сводка'}]] and KEY not in json.dumps(t.sent)
    TM.obhod(work, opener=t, key_get=lambda: KEY)
    assert len(t.sent) == 1                                                         # то же нажатие второй раз не обрабатывается


def test_svodka_ostavlyaet_sled_v_zhurnale_i_neponyatnoe_tozhe(work, capsys):
    """Успех отправки раньше нигде не писался — «не работает» нечем было проверить (16.12): теперь строка в stderr (= worker.log)."""
    t = TgTela([upd(1, 5), upd(2, 5, 'Сводка'), upd(3, 5, 'сводка за час')])
    TM.obhod(work, opener=t, key_get=lambda: KEY)
    err = capsys.readouterr().err
    assert 'сводка по просьбе — ушла в 1 из 1 чатов' in err and "непонятное сообщение подписчика: 'сводка за час'" in err
    assert len(t.sent) == 1


def test_opros_dolgij_v_fone_i_korotkij_po_umolchaniyu(work):
    """Нажатие «Сводка» должно приходить сразу (TG 5956: «долго собиралась» — опрос раз в 30 с): в потоке воркера getUpdates ждёт до ZHDAT_S, без аргумента — как раньше (0)."""
    vidno = []

    class T(Tg):
        def __call__(self, req, timeout):
            if req.full_url.endswith('/getUpdates'):
                vidno.append((json.loads(req.data)['timeout'], timeout))
            return super().__call__(req, timeout)

    TM.obhod(work, opener=T([upd(1, 5)]), key_get=lambda: KEY)
    TM.obhod(work, opener=T([]), key_get=lambda: KEY, zhdat=TM.ZHDAT_S)
    assert vidno[0] == (0, 15) and vidno[1] == (TM.ZHDAT_S, TM.ZHDAT_S + 15)               # срок соединения больше ожидания Telegram — иначе оборвёт до ответа
    assert 1 <= TM.PAUZA_S <= 2 and TM.ZHDAT_S <= 30 and TM.SHAG_S >= 10                  # без «молотилки» после сбоя


def test_otchyot_posle_zaprosa_tozhe_s_knopkoj(bot):
    t = TgTela([upd(1, 5)])
    vyzov_row(bot, 'aaaaaaaa1', 0.5, 0)
    A.zapisat({'vid': 'konec', 'zadanie': 'aaaaaaaa1', 'phase': 'build'}, bot)
    TM.obhod(bot, opener=t, key_get=lambda: KEY)
    assert t.tela[0]['reply_markup']['keyboard'][0][0]['text'] == 'Сводка'


# ── нет учётки — шлюз Vercel сам (T-20261215-try-api, владелец TG 3624/3625) ────────────────────────────────

NET = 'ни у одной учётки нет запаса (pakardev — 5 ч 100 %)'


def podpischik(bot, chat=5):
    st = TM.sostoyanie(bot)
    st['chats'] = [chat]
    TM.sohranit(st, bot)


def test_soobshchenie_o_perehode_raz_v_chas_s_rashodom(bot):
    podpischik(bot)
    A.zapisat({'vid': 'vyzov', 'zadanie': 'J0', 'usd': 0.25, 'ok': True}, bot)
    t = Tg()
    kw = dict(opener=t, key_get=lambda: None)
    now = A.stroki_trat(bot)[0]['t'] + 100
    assert TM.perehod(NET, bot, now, **kw) == 'otpravleno'
    assert TM.perehod(NET, bot, now + 60, **kw) == 'rano' and TM.perehod(NET, bot, now + 3599, **kw) == 'rano'
    assert len(t.sent) == 1
    text = t.sent[0][1]
    assert text.startswith('/try: учёток нет — включён шлюз Vercel') and NET in text and 'за сутки $0.25 (запросов: 1), всего $0.25' in text
    assert TOK not in text and KEY not in text
    assert TM.perehod(NET, bot, now + 3601, **kw) == 'otpravleno' and len(t.sent) == 2        # через час — снова


def test_soobshchenie_o_perehode_bez_bota_podpischikov_i_pri_sboe(tmp_path, bot):
    t = Tg()
    kw = dict(opener=t, key_get=lambda: None)
    assert TM.perehod(NET, dict(bot, REMLABMONEY_ENV_FILE=str(tmp_path / 'net')), 1e9, **kw) == 'net_bota'
    assert TM.perehod(NET, bot, 1e9, **kw) == 'nikomu' and not t.sent
    podpischik(bot, chat=7)
    bad = Tg(blocked=[7])
    assert TM.perehod(NET, bot, 1e9, opener=bad, key_get=lambda: None) == 'sboj'          # не дошло: час не потрачен
    assert TM.perehod(NET, bot, 1e9 + 100, opener=t, key_get=lambda: None) == 'rano'            # но и не чаще чем раз в 5 минут
    assert TM.perehod(NET, bot, 1e9 + 301, opener=t, key_get=lambda: None) == 'otpravleno' and len(t.sent) == 1


def test_net_uchetok_pick(monkeypatch):
    real = U.net_uchetok.__wrapped__
    monkeypatch.setattr(U, 'pick', lambda *a, **k: {'blocked': False, 'skipped': {}})
    assert real() is None
    monkeypatch.setattr(U, 'pick', lambda *a, **k: {'blocked': True, 'skipped': {'pakardev': '5 ч 100 %', 'common': 'неделя 100 %'}})
    assert 'pakardev — 5 ч 100 %' in real() and 'common — неделя 100 %' in real()
    monkeypatch.setattr(U, 'pick', lambda *a, **k: (_ for _ in ()).throw(U.NoAccount('ни одна учётка не ответила')))
    assert real() == 'ни одна учётка не ответила'


@pytest.fixture
def perehod(monkeypatch, tmp_path):
    """Задание /try без рубильника; сообщение о переходе записывается, журнал выбора — в tmp."""
    monkeypatch.setenv('UCHETKI_LOG', str(tmp_path / 'uchetki.jsonl'))
    monkeypatch.setenv('TRIAL_OPUS_ZADANIE', 'J1')
    said: list = []
    monkeypatch.setattr(A, 'soobshchit_perehod', lambda why, env=None: said.append(why))
    return said


def vyzov_stub(monkeypatch, rc=0, out='API-OTVET\n'):
    got = []
    monkeypatch.setattr(A, 'vyzov', lambda a, d, *x, **k: got.append((a, d)) or (rc, out, ''))
    return got


def stdin(monkeypatch, text):
    monkeypatch.setattr(sys, 'stdin', SimpleNamespace(buffer=io.BytesIO(text.encode('utf-8'))))


@pytest.mark.parametrize('otvet', [U.OTVET_NET_ZAPASA + ' (pakardev — 5 ч 100 %)', U.OTVET_NET_UCHETKI + ' — ни одна учётка не ответила'])
def test_net_uchetki_vyzov_idet_na_api_i_soobshchenie_odin_raz(monkeypatch, capsys, tmp_path, perehod, otvet):
    stdin(monkeypatch, data())
    monkeypatch.setattr(U, 'run_claude', lambda a, d: (1, json.dumps({'type': 'result', 'is_error': True, 'result': otvet}) + '\n', 'why'))
    got = vyzov_stub(monkeypatch)
    assert U.main_claude(argv()) == 0
    assert capsys.readouterr().out == 'API-OTVET\n' and got == [(argv(), data())]                 # тот же вход, что ушёл бы в claude
    assert perehod == [otvet]
    log = [json.loads(ln) for ln in (tmp_path / 'uchetki.jsonl').read_text(encoding='utf-8').splitlines()]
    assert log[-1]['итог'] == 'нет учётки — шлюз Vercel' and log[-1]['ошибка'] == otvet


def test_net_uchetki_noaccount_tozhe_na_api(monkeypatch, capsys, perehod):
    stdin(monkeypatch, data())
    monkeypatch.setattr(U, 'run_claude', lambda a, d: (_ for _ in ()).throw(U.NoAccount('файл правил учёток не читается')))
    vyzov_stub(monkeypatch)
    assert U.main_claude(argv()) == 0 and capsys.readouterr().out == 'API-OTVET\n' and perehod == ['файл правил учёток не читается']


def test_uchetka_est_api_ne_trogaem(monkeypatch, capsys, perehod):
    stdin(monkeypatch, data())
    ok = json.dumps({'type': 'result', 'is_error': False, 'result': 'готово'}) + '\n'
    monkeypatch.setattr(U, 'run_claude', lambda a, d: (0, ok, ''))
    monkeypatch.setattr(A, 'vyzov', lambda *a, **k: (_ for _ in ()).throw(AssertionError('шлюз не зовём')))
    assert U.main_claude(argv()) == 0 and capsys.readouterr().out == ok and perehod == []
    # обычный отказ по лимиту одной учётки (перебор уже был внутри run_claude) — не «учётки нет»: как раньше
    lim = json.dumps({'type': 'result', 'is_error': True, 'result': 'usage limit reached'}) + '\n'
    stdin(monkeypatch, data())
    monkeypatch.setattr(U, 'run_claude', lambda a, d: (1, lim, ''))
    assert U.main_claude(argv()) == 1 and perehod == []


def test_net_uchetki_ne_zadanie_try_ili_chuzhaya_model_ne_platim(monkeypatch, capsys, perehod):
    net = json.dumps({'type': 'result', 'is_error': True, 'result': U.OTVET_NET_ZAPASA + ' (x)'}) + '\n'
    monkeypatch.setattr(U, 'run_claude', lambda a, d: (1, net, 'x'))
    monkeypatch.setattr(A, 'vyzov', lambda *a, **k: (_ for _ in ()).throw(AssertionError('платно нельзя')))
    monkeypatch.delenv('TRIAL_OPUS_ZADANIE')                                    # экзамен/мерка: пометки задания нет
    stdin(monkeypatch, data())
    assert U.main_claude(argv()) == 1 and capsys.readouterr().out == net
    monkeypatch.setenv('TRIAL_OPUS_ZADANIE', 'J1')
    stdin(monkeypatch, data())
    assert U.main_claude(argv('claude-fable-5-2')) == 1                         # другую модель по API не подменяем
    monkeypatch.setenv('TRIAL_OPUS_BEZ_UCHETOK', '0')                           # выключено
    stdin(monkeypatch, data())
    assert U.main_claude(argv()) == 1 and perehod == []


def test_zadanie_bez_uchetki_na_starte_idet_na_api_a_s_uchetkoj_na_podpiske(monkeypatch, tmp_path, perehod):
    e = {'TRIAL_OPUS_PUT_FILE': str(tmp_path / 'put')}
    monkeypatch.setattr(U, 'net_uchetok', lambda *a, **k: NET)
    assert A.otmetit_zadanie(e, 'J7') == 'api' and e['TRIAL_OPUS_PUT'] == 'api' and e['TRIAL_OPUS_AVTO'] == '1' and perehod == [NET]
    assert A.beret_na_sebya(argv(), e)                                          # дальше весь путь задания — как при рубильнике «api»
    e = {'TRIAL_OPUS_PUT_FILE': str(tmp_path / 'put'), 'TRIAL_OPUS_BEZ_UCHETOK': '0'}
    assert A.otmetit_zadanie(e, 'J8') == 'podpiska' and 'TRIAL_OPUS_AVTO' not in e   # выключено
    e = {'TRIAL_OPUS_PUT_FILE': str(tmp_path / 'put')}
    monkeypatch.setattr(U, 'net_uchetok', lambda *a, **k: None)                 # учётка освободилась — подписка, сообщения нет
    assert A.otmetit_zadanie(e, 'J9') == 'podpiska' and 'TRIAL_OPUS_AVTO' not in e and len(perehod) == 1
    (tmp_path / 'put').write_text('api', encoding='utf-8')                      # рубильник «api» — как был, без опроса учёток и без сообщения
    monkeypatch.setattr(U, 'net_uchetok', lambda *a, **k: (_ for _ in ()).throw(AssertionError('не спрашиваем')))
    e = {'TRIAL_OPUS_PUT_FILE': str(tmp_path / 'put')}
    assert A.otmetit_zadanie(e, 'J10') == 'api' and 'TRIAL_OPUS_AVTO' not in e and len(perehod) == 1



def test_povtor_zapisi_nikogda_ne_na_api(monkeypatch, tmp_path, perehod):
    # стенд в режиме повтора записи: учётки не опрашиваются, на API не переходит ни при «нет учётки», ни при рубильнике «api» (Z101 23.12)
    monkeypatch.setattr(U, 'net_uchetok', lambda *a, **k: (_ for _ in ()).throw(AssertionError('не спрашиваем')))
    for rub in ('', 'api'):
        (tmp_path / 'put').write_text(rub, encoding='utf-8')
        e = {'TRIAL_OPUS_PUT_FILE': str(tmp_path / 'put'), 'TRIAL_POVTOR_ZAPISI': str(tmp_path / 'zapisi')}
        assert A.otmetit_zadanie(e, 'J11') == 'podpiska' and e['TRIAL_OPUS_PUT'] == 'podpiska' and 'TRIAL_OPUS_AVTO' not in e
        assert not A.beret_na_sebya(argv(), e)
    assert perehod == []

def test_sboj_oprosa_uchetok_ne_vklyuchaet_platnoe(monkeypatch, tmp_path):
    monkeypatch.setattr(U, 'net_uchetok', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('ssh')))
    e = {'TRIAL_OPUS_PUT_FILE': str(tmp_path / 'put')}
    assert A.otmetit_zadanie(e, 'J1') == 'podpiska'


def test_vorota_i_pul_propuskayut_kogda_uchyotki_net(monkeypatch, tmp_path):
    import worker as wk
    now = 1000.0
    zakryto = lambda: (100, 2000, 0, 0)
    assert 'пятичасовое' in te.queue_busy(tmp_path, now=now, numbers=zakryto)       # учётка с запасом есть (но окно ≥ порога) — очередь ждёт, как раньше
    monkeypatch.setattr(U, 'net_uchetok', lambda *a, **k: NET)
    assert te.queue_busy(tmp_path, now=now, numbers=zakryto) is None                # учётки нет — задание берём, оно пойдёт по API
    assert te.queue_busy(tmp_path, now=now, numbers=lambda: (_ for _ in ()).throw(ValueError('никто не ответил'))) is None
    assert 'потолок' in te.queue_busy(tmp_path, env=dict(os.environ, TRIAL_ETAZHI_DAY_CAP='0'), now=now, numbers=zakryto)    # суточный потолок остаётся
    monkeypatch.setenv('TRIAL_OPUS_BEZ_UCHETOK', '0')
    assert 'пятичасовое' in te.queue_busy(tmp_path, now=now, numbers=zakryto)
    monkeypatch.delenv('TRIAL_OPUS_BEZ_UCHETOK')
    # пул: учёток нет совсем — подписка число чтений не ограничивает
    me = SimpleNamespace(cfg=SimpleNamespace(reader='etazhi', pool_pct=10), room_seen=(0.0, None))
    monkeypatch.setattr(U, 'pick', lambda *a, **k: {'blocked': True, 'order': [], 'states': []})
    assert wk.Worker.acct_room(me) == 10 ** 6
    me.room_seen = (0.0, None)
    monkeypatch.setattr(U, 'pick', lambda *a, **k: {'blocked': False, 'order': ['a'], 'states': [{'name': 'a', 'p5': 30}]})
    assert wk.Worker.acct_room(me) == 4                                              # (70 − 30) / 10, как и было


# --- 22.12: getUpdates не отвечает (пропал DNS), подписчики известны → раньше пауза PAUZA_S=1 и строка в секунду (19–20.12: 71 924 строки в worker.log) ---
_OBHOD = TM.obhod


def _potok(monkeypatch, opener):
    """Шаг потока воркера (`TM.shag`) с поддельной сетью: opener подставлен в проход (настоящий проход, не заглушка)."""
    monkeypatch.setattr(TM, 'obhod', lambda env, zhdat=0, sboi=None: _OBHOD(env, zhdat=zhdat, sboi=sboi, opener=opener, key_get=lambda: KEY))


def test_potok_getupdates_upal_pri_izvestnyh_podpischikah_zhdyot_shag_i_pishet_prichinu_raz(bot, monkeypatch):
    TM.obhod(bot, opener=Tg([upd(1, 5)]), key_get=lambda: KEY)                     # подписчик известен
    prichina = {'tekst': 'Temporary failure in name resolution'}

    def net(req, timeout):
        if req.full_url.endswith('/getUpdates'):
            raise urllib.error.URLError(OSError(-3, prichina['tekst']))
        return Tg()(req, timeout)

    _potok(monkeypatch, net)
    log = []
    bylo = None
    pauzy = []
    for _ in range(5):                                                              # пять сбоев подряд — не пять строк и не пять быстрых повторов
        pauza, bylo = TM.shag(bot, log.append, bylo)
        pauzy.append(pauza)
    assert pauzy == [TM.SHAG_S] * 5 and TM.SHAG_S > TM.PAUZA_S
    assert len(log) == 1 and 'name resolution' in log[0] and 'URLError' in log[0] and TOK not in log[0]   # с текстом причины, не только имя класса
    prichina['tekst'] = 'Network is unreachable'                                    # новая причина — новая строка
    pauza, bylo = TM.shag(bot, log.append, bylo)
    assert len(log) == 2 and 'unreachable' in log[1] and pauza == TM.SHAG_S
    _potok(monkeypatch, Tg())                                                       # связь вернулась — обычная пауза, память о причине сброшена
    pauza, bylo = TM.shag(bot, log.append, bylo)
    assert (pauza, bylo, len(log)) == (TM.PAUZA_S, None, 2)
    _potok(monkeypatch, net)                                                        # та же причина после выздоровления — это снова новая запись
    TM.shag(bot, log.append, bylo)
    assert len(log) == 3


def test_potok_getupdates_upal_bez_podpischikov_tozhe_zhdyot_shag(bot, monkeypatch):
    def net(req, timeout):
        raise urllib.error.URLError(OSError(-3, 'Temporary failure in name resolution'))

    _potok(monkeypatch, net)
    log = []
    pauza, bylo = TM.shag(bot, log.append, None)
    pauza2, _ = TM.shag(bot, log.append, bylo)
    assert (pauza, pauza2, len(log)) == (TM.SHAG_S, TM.SHAG_S, 1) and 'name resolution' in log[0]


def test_prichina_sboya_svyazi_s_tekstom_bez_tokena():
    def net(req, timeout):
        raise OSError('connect to https://api.telegram.org/bot%s/getUpdates failed' % TOK)

    with pytest.raises(TM.TgOshibka) as e:
        TM.tg(TOK, 'getUpdates', {}, net)
    m = str(e.value)
    assert 'OSError' in m and 'failed' in m and TOK not in m and TOK.split(':')[0] not in m and 'bot***' in m and len(m) < 220
    assert e.value.__cause__ is None
    assert TM.prichina(ValueError('x ' + TOK), TOK) == 'ValueError: x ***'


# ── любая ошибка подписочных учёток — сразу API, не ждать (владелец TG 4848, 23.12) ─────────────────────────────────────────────

_RUN_CLAUDE = U.run_claude                                                                    # настоящий перебор (тесты ниже подменяют U.run_claude)


def _perebor(kinds):
    """Выход `run_claude` при заданных ответах учёток a, b…: (rc, поток) — через настоящий перебор, подделка вместо claude."""
    from types import SimpleNamespace as NS
    rl = {'porog': {'pyat_chasov': 100, 'nedelya': 100, 'predpochtenie_pyat_chasov': 100, 'predpochtenie_nedelya': 100}, 'tajmaut_schetchika_s': 5,
          'uchetki': [{'name': n, 'enabled': True, 'host': 'u@h-%s' % n, 'home': '/h', 'cwd': '/h/c', 'claude': '/h/claude', 'limit': '/h/limit'} for n in kinds]}

    def run(cmd, **kw):
        h = next(c.split('@')[1][2:] for c in cmd if c.startswith('u@h-'))
        if cmd[-1].endswith('--chisla'):
            return NS(returncode=0, stdout='1 4102444800 1 4102444800\n', stderr='')
        return kinds[h]
    rc, out, err = _RUN_CLAUDE(['-p'], 'x', rl, env={}, run=run, now=1_800_000_000.0)
    return rc, out, err


PAST = "Claude Code can't use your Claude subscription, usually because a payment is past due"


@pytest.mark.parametrize('kinds', [
    {'a': SimpleNamespace(returncode=1, stdout=json.dumps({'type': 'result', 'is_error': True, 'result': PAST}) + '\n', stderr='')},
    {'a': SimpleNamespace(returncode=7, stdout='', stderr='boom'), 'b': SimpleNamespace(returncode=255, stdout='', stderr='ssh: no route')},
    {'a': SimpleNamespace(returncode=1, stdout=json.dumps({'type': 'result', 'is_error': True, 'result': 'usage limit reached'}) + '\n', stderr=''),
     'b': SimpleNamespace(returncode=0, stdout='', stderr='')},
], ids=['оплата', 'сбой+ssh', 'лимит+пусто'])
def test_all_subscription_accounts_failed_any_way_goes_to_api_with_log_line(monkeypatch, capsys, perehod, kinds):
    rc, out, err = _perebor(kinds)
    monkeypatch.setattr(U, 'run_claude', lambda a, d: (rc, out, err))
    stdin(monkeypatch, data())
    got = vyzov_stub(monkeypatch)
    assert U.main_claude(argv()) == 0 and len(got) == 1                                                    # то же задание, тот же вход — по API
    cap = capsys.readouterr()
    assert cap.out == 'API-OTVET\n' and 'ушло на API: ' in cap.err                                         # строка в журнал воркера
    assert len(perehod) == 1 and all(n in perehod[0] for n in kinds)                                       # причина по каждой учётке в сообщении


def test_api_line_in_worker_log_names_reason(monkeypatch, capsys, perehod):
    rc, out, err = _perebor({'a': SimpleNamespace(returncode=7, stdout='', stderr='boom')})
    monkeypatch.setattr(U, 'run_claude', lambda a, d: (rc, out, err))
    stdin(monkeypatch, data())
    vyzov_stub(monkeypatch)
    U.main_claude(argv())
    assert 'ушло на API: a — boom' in capsys.readouterr().err


def test_one_account_answered_means_no_api_and_not_try_task_never_pays(monkeypatch, capsys, perehod):
    ok = SimpleNamespace(returncode=0, stdout=json.dumps({'type': 'result', 'is_error': False, 'result': 'готово'}) + '\n', stderr='')
    rc, out, err = _perebor({'a': SimpleNamespace(returncode=7, stdout='', stderr='boom'), 'b': ok})
    assert rc == 0
    monkeypatch.setattr(U, 'run_claude', lambda a, d: (rc, out, err))
    monkeypatch.setattr(A, 'vyzov', lambda *a, **k: (_ for _ in ()).throw(AssertionError('платно нельзя')))
    stdin(monkeypatch, data())
    assert U.main_claude(argv()) == 0 and perehod == []
    rc, out, err = _perebor({'a': SimpleNamespace(returncode=7, stdout='', stderr='boom')})
    monkeypatch.setattr(U, 'run_claude', lambda a, d: (rc, out, err))
    monkeypatch.delenv('TRIAL_OPUS_ZADANIE')                                                                 # экзамен/мерка — не задание /try: по API не платим
    stdin(monkeypatch, data())
    assert U.main_claude(argv()) != 0 and perehod == []


def test_quarantine_alarm_from_test_goes_to_tmp_file_not_to_director(monkeypatch, tmp_path, trevogi_popen):
    """Сценарий 23.12: тест карантина без своих настроек тревог. Окно директора выключено conftest, файл — в tmp, отправка не запускалась."""
    import os
    monkeypatch.setenv('UCHETKI_LOG', str(tmp_path / 'uchetki.jsonl'))                           # файл карантина — рядом с журналом, боевой не трогаем
    assert os.environ['TRIAL_TREVOGA_OKNO'] == '0' and 'remlab-logs' not in os.environ['TRIAL_TREVOGA_FILE']
    assert U.karantin_mark('a', 'подписка не оплачена (past due)', {}, 1_800_000_000.0, alarm=True) is True
    assert 'учётка a: подписка не оплачена' in open(os.environ['TRIAL_TREVOGA_FILE'], encoding='utf-8').read()
    assert trevogi_popen == []


# ── Z120: живая проверка на одном задании — отказ только у помеченного, остальные задания идут по подписке (владелец TG 4901) ──


def _pomechennoe_zadanie(monkeypatch, tmp_path, zid, otmechennoe="J1"):
    """main_claude настоящим перебором (`_RUN_CLAUDE`), учётки подделаны: считаем, кого позвали. Метка отказа стоит на задании `otmechennoe`, идёт задание `zid`."""
    from types import SimpleNamespace as NS
    (tmp_path / "otkaz-zadanij.json").write_text(json.dumps({otmechennoe: {"t": 1_800_000_000.0, "why": "Z120 проба"}}), encoding="utf-8")
    monkeypatch.setenv("TRIAL_OPUS_ZADANIE", zid)
    rl = {"porog": {"pyat_chasov": 100, "nedelya": 100, "predpochtenie_pyat_chasov": 100, "predpochtenie_nedelya": 100}, "tajmaut_schetchika_s": 5,
          "uchetki": [{"name": n, "enabled": True, "host": "u@h-%s" % n, "home": "/h", "cwd": "/h/c", "claude": "/h/claude", "limit": "/h/limit"} for n in "ab"]}
    zvali = []
    ok = NS(returncode=0, stdout=json.dumps({"type": "result", "is_error": False, "result": "готово"}) + "\n", stderr="")

    def run(cmd, **kw):
        h = next(c.split("@")[1][2:] for c in cmd if c.startswith("u@h-"))
        if cmd[-1].endswith("--chisla"):
            return NS(returncode=0, stdout="1 4102444800 1 4102444800\n", stderr="")
        zvali.append(h)
        return ok
    monkeypatch.setattr(U, "run_claude", lambda a, d: _RUN_CLAUDE(a, d, rl, env=os.environ, run=run, now=1_800_000_000.0))
    return zvali


def test_otkaz_odnogo_zadaniya_ono_idet_na_api_uchetki_ne_zvany_drugoe_zadanie_na_podpiske(monkeypatch, capsys, tmp_path, perehod):
    zvali = _pomechennoe_zadanie(monkeypatch, tmp_path, "J1")
    stdin(monkeypatch, data())
    got = vyzov_stub(monkeypatch)
    assert U.main_claude(argv()) == 0 and len(got) == 1 and zvali == []                               # помеченное: по API, подписочные учётки не зовутся
    cap = capsys.readouterr()
    assert cap.out == "API-OTVET\n" and "ушло на API: " in cap.err and "проба отказа для задания J1" in cap.err
    assert U.karantin_marked({}, 1_800_000_001.0) == {}                                                # боевой карантин не тронут


def test_otkaz_odnogo_zadaniya_chuzhoe_zadanie_v_tot_zhe_chas_idet_po_podpiske(monkeypatch, capsys, tmp_path, perehod):
    zvali = _pomechennoe_zadanie(monkeypatch, tmp_path, "J2")                                          # метка на J1, идёт J2
    stdin(monkeypatch, data())
    got = vyzov_stub(monkeypatch)
    assert U.main_claude(argv()) == 0 and got == [] and len(zvali) == 1                                # API не зовётся, учётка ответила
    assert "ушло на API" not in capsys.readouterr().err



# ── 23.12, директор + советник: потолок 2 перехода на API на задание; расход пишется и при обрыве по сроку; ошибка запроса не идёт на API ──

def _na_api(monkeypatch, tmp_path, opener):
    """Настоящий `vyzov` с подставными сетью и ключом; журнал трат — в tmp; задание J1 (fixture perehod)."""
    monkeypatch.setenv('TRIAL_API_DIR', str(tmp_path / 'traty'))
    real = A.vyzov
    monkeypatch.setattr(A, 'vyzov', lambda a, d, *x, **k: real(a, d, os.environ, opener, lambda: KEY, **k))
    return tmp_path / 'traty'


def _vse_otkazali(monkeypatch):
    rc, out, err = _perebor({'a': SimpleNamespace(returncode=7, stdout='', stderr='boom')})
    monkeypatch.setattr(U, 'run_claude', lambda a, d: (rc, out, err))


def test_third_transition_to_api_for_one_task_is_honest_refusal_not_payment(monkeypatch, capsys, tmp_path, perehod):
    zv = []
    td = _na_api(monkeypatch, tmp_path, lambda req, timeout: zv.append(1) or otvet())
    _vse_otkazali(monkeypatch)
    for i in range(2):
        stdin(monkeypatch, data())
        assert U.main_claude(argv()) == 0
    assert len(zv) == 2 and len(perehod) == 2
    capsys.readouterr()
    stdin(monkeypatch, data())
    rc = U.main_claude(argv())
    cap = capsys.readouterr()
    assert rc == 1 and len(zv) == 2                                                                # третий вызов — без запроса в сеть
    r = AG.parse_stream(cap.out)['result']
    assert r['is_error'] and 'потолок' in r['result'] and 'на API уже ушло 2' in r['result'] and 'a — boom' in r['result']        # причина — в тексте отказа
    assert len(perehod) == 2                                                                       # владельцу «ушло на API» за отказ не шлём
    rows = [json.loads(x) for x in (td / 'traty.jsonl').read_text(encoding='utf-8').splitlines()]
    assert [r_['vid'] for r_ in rows].count('vyzov') == 2 and [r_['vid'] for r_ in rows].count('potolok') == 1


def test_transition_cap_is_per_task_and_not_for_the_api_switch_or_other_tasks(monkeypatch, capsys, tmp_path, perehod):
    zv = []
    _na_api(monkeypatch, tmp_path, lambda req, timeout: zv.append(1) or otvet())
    _vse_otkazali(monkeypatch)
    for job in ('J1', 'J1', 'J2', 'J2'):                                                           # потолок — на задание: у J2 свои два перехода
        monkeypatch.setenv('TRIAL_OPUS_ZADANIE', job)
        stdin(monkeypatch, data())
        assert U.main_claude(argv()) == 0, job
    assert len(zv) == 4
    for _ in range(4):                                                                             # прямой `vyzov` (рубильник api: выбор владельца) потолком не ограничен
        A.vyzov(argv(), data(), dict(os.environ), lambda req, timeout: otvet(), lambda: KEY)
    assert A.perehodov_zadaniya('J1') == 2 and A.perehodov_zadaniya('J2') == 2 and A.perehodov_zadaniya('J3') == 0


def test_transition_cap_is_a_rule_and_zero_means_no_api_after_refusals(monkeypatch, capsys, tmp_path, perehod):
    zv = []
    _na_api(monkeypatch, tmp_path, lambda req, timeout: zv.append(1) or otvet())
    monkeypatch.setattr(A, 'rules', lambda: dict(json.loads(A.RULES.read_text(encoding='utf-8')), perehodov_na_zadanie=0))
    _vse_otkazali(monkeypatch)
    stdin(monkeypatch, data())
    assert U.main_claude(argv()) == 1 and zv == []


def test_request_error_does_not_go_to_api_and_costs_nothing(monkeypatch, capsys, tmp_path, perehod):
    zv = []
    _na_api(monkeypatch, tmp_path, lambda req, timeout: zv.append(1) or otvet())
    bad = lambda t: SimpleNamespace(returncode=1, stdout=json.dumps({'type': 'result', 'is_error': True, 'result': t}) + '\n', stderr='')
    rc, out, err = _perebor({'a': bad('Prompt is too long: 250001 tokens'), 'b': bad('Prompt is too long: 250099 tokens')})
    monkeypatch.setattr(U, 'run_claude', lambda a, d: (rc, out, err))
    stdin(monkeypatch, data())
    assert U.main_claude(argv()) == 1 and zv == [] and perehod == []                              # API не зовём, владельцу о переходе не пишем
    assert 'Prompt is too long' in capsys.readouterr().out                                        # честный текст ошибки потребителю


class Stall:
    """Поток, который прислал начало и замолчал: читатель блокируется, пока его не закроют (как закрывает сторож по сроку)."""
    def __init__(self):
        self.ev, self.sent = __import__('threading').Event(), False

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __iter__(self):
        return self

    def __next__(self):
        if not self.sent:
            self.sent = True
            return b'data: ' + json.dumps({'type': 'message_start', 'message': {'id': 'm1', 'usage': {'input_tokens': 1000}}}).encode() + b'\n'
        self.ev.wait(10)
        raise ValueError('I/O operation on closed file')

    def close(self):
        self.ev.set()


def test_stalled_stream_is_cut_by_deadline_and_the_spend_is_written(env, monkeypatch):
    monkeypatch.setattr(A, 'rules', lambda: dict(json.loads(A.RULES.read_text(encoding='utf-8')), srok_s=0.3))
    t0 = time.time()
    rc, out, err = A.vyzov(argv(), data(), env, lambda req, timeout: Stall(), lambda: KEY)
    assert time.time() - t0 < 5 and rc == 1 and 'срок ответа вышел' in err                          # молчащий поток не держит вызов до убийства обёртки
    row = A.stroki_trat(env)[0]
    assert row['vid'] == 'vyzov' and row['ok'] is False and row['input'] == 1000 and row['usd'] > 0 and 'срок' in row['oshibka']


def test_call_is_logged_before_request_so_a_killed_process_still_costs(env):
    seen = {}

    def opener(req, timeout):
        seen['raw'] = A.stroki_trat_syrye(env)
        return otvet()

    A.vyzov(argv(), data(), env, opener, lambda: KEY, perehod=True)
    assert [r['vid'] for r in seen['raw']] == ['nachalo'] and seen['raw'][0]['perehod'] is True and seen['raw'][0]['ocenka_usd'] > 0    # «начато» записано ДО запроса
    rows = A.stroki_trat(env)
    assert [r['vid'] for r in rows] == ['vyzov'] and rows[0]['nachalo_id'] == seen['raw'][0]['id']                                      # закрытый вызов — одна строка, без дубля


def test_killed_before_write_shows_as_estimated_spend_after_deadline_only(env):
    A.zapisat({'vid': 'nachalo', 'zadanie': 'JOB1abcdefgh', 'id': 'c1', 'model': 'm', 'perehod': True, 'vhod_tokenov': 50000, 'ocenka_usd': 0.2}, env)
    t = A.stroki_trat_syrye(env)[0]['t']
    assert A.stroki_trat(env, now=t + 100) == []                                                   # ещё идёт: срок ответа 570 с + 90
    rows = A.stroki_trat(env, now=t + 700)
    assert len(rows) == 1 and rows[0]['vid'] == 'vyzov' and rows[0]['ocenka'] is True and rows[0]['usd'] == 0.2 and rows[0]['ok'] is False
    assert rows[0]['perehod'] is True and 'убит по сроку' in rows[0]['oshibka'] and A.perehodov_zadaniya('JOB1abcdefgh', env) == 1
    assert TM.po_zadaniyam(rows)['JOB1abcdefgh'] if hasattr(TM, 'po_zadaniyam') else True


def test_input_estimate_counts_text_and_images_not_base64():
    msg = {'message': {'content': [{'type': 'text', 'text': 'x' * 3000}, {'type': 'image', 'source': {'data': 'A' * 2_000_000}}]}}
    assert A.vhod_tokenov(msg, 'y' * 300) == 100 + 1000 + 1600


def test_api_transition_counter_per_utc_day_in_log_line(monkeypatch, tmp_path, capsys):
    """Расход (р3, 23.12): рядом с причиной «ушло на API» — сколько раз за сутки; вчерашние строки и другие итоги журнала не считаются."""
    import json
    jr = tmp_path / 'uchetki.jsonl'
    monkeypatch.setenv('UCHETKI_LOG', str(jr))
    t = 1_800_000_000.0                                                                # 2027-01-15 08:00:00 UTC
    day = __import__('time').strftime('%Y-%m-%d', __import__('time').gmtime(t))
    rows = [{'итог': U.PEREHOD_ITOG, 't': day + ' 01:00:00 UTC'}, {'итог': U.PEREHOD_ITOG, 't': day + ' 07:00:00 UTC'},
            {'итог': U.PEREHOD_ITOG, 't': '2020-01-01 07:00:00 UTC'}, {'итог': 'выбрана router', 't': day + ' 07:30:00 UTC'}]
    jr.write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) + '\nне json строка\n', encoding='utf-8')
    assert U.perehodov_za_sutki(t) == 2
    monkeypatch.setenv('UCHETKI_LOG', str(tmp_path / 'net-takogo.jsonl'))
    assert U.perehodov_za_sutki(t) == 0
    monkeypatch.setenv('UCHETKI_LOG', str(jr))
    import api_opus
    api_opus._zhurnal_perehoda('все учётки отказали', 'задание X')
    assert 'ушло на API (задание X): все учётки отказали (вызовов на API за сутки: 1)' in capsys.readouterr().err   # настоящее «сегодня»: старые строки не в счёте
