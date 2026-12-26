"""Z148: мост бота кабинета для закрытого стенда (`infra/test-env/lk-tg-most.py`). Telegram и контейнер — подставные; оболочка забора исходящих гоняется настоящим `sh`."""
import importlib.util
import json
import subprocess
import urllib.error
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[3] / 'infra' / 'test-env' / 'lk-tg-most.py'
spec = importlib.util.spec_from_file_location('lk_tg_most', SRC)
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)

TOKEN = '123456:ТОКЕН-ДЛЯ-ТЕСТА'


class FakeTg:
    def __init__(self, updates=None, fail_send=None):
        self.updates, self.fail_send, self.calls = updates or [], dict(fail_send or {}), []

    def __call__(self, token, method, params, timeout):
        assert token == TOKEN
        self.calls.append((method, params))
        if method == 'getUpdates':
            ups, self.updates = self.updates, []
            return ups
        n = sum(1 for m, _ in self.calls if m == 'sendMessage')
        if n in self.fail_send:
            raise M.TgError(*self.fail_send[n])
        return {'message_id': n}


class FakeApp:
    """Контейнер: вебхук отвечает `hook_answers` по очереди; файловые команды запоминает."""
    def __init__(self, hook_answers=('200',), outbox_out=''):
        self.hook_answers, self.outbox_out, self.calls = list(hook_answers), outbox_out, []

    def __call__(self, argv, stdin=None, timeout=60):
        self.calls.append((argv, stdin))
        if argv[0] == 'node':
            return 0, (self.hook_answers.pop(0) if self.hook_answers else '200') + '\n'
        if argv[:2] == ['sh', '-c'] and ': > ' not in argv[2] and 'cat >' not in argv[2]:
            return 0, self.outbox_out
        return 0, ''


def upd(i, text='/start'):
    return {'update_id': i, 'message': {'text': text, 'chat': {'id': 5, 'type': 'private'}}}


def line(chat, text, markup=None):
    d = {'chat_id': chat, 'text': text}
    if markup:
        d['reply_markup'] = markup
    return json.dumps(d, ensure_ascii=False)


def test_vhodyashchie_otdayut_kazhdoe_v_vebhuk_i_sdvigayut_offset():
    tg, app = FakeTg([upd(10), upd(11, 'привет')]), FakeApp()
    m = M.Most(TOKEN, tg, app)
    assert m.vhodyashchie(wait_s=1) == 2
    hooks = [(a, s) for a, s in app.calls if a[0] == 'node']
    assert [json.loads(s)['update_id'] for _, s in hooks] == [10, 11]
    assert hooks[0][0] == ['node', '-e', M.HOOK_JS]
    assert m.offset == 12
    assert tg.calls[0] == ('getUpdates', {'offset': 0, 'timeout': 1, 'allowed_updates': ['message']})


def test_vebhuk_ne_prinyal_offset_ne_dvigaetsya_dalshe():
    tg, app = FakeTg([upd(10), upd(11), upd(12)]), FakeApp(['200', '500', '200'])
    m = M.Most(TOKEN, tg, app)
    assert m.vhodyashchie(wait_s=1) == 1
    assert m.offset == 11            # 11 повторится на следующем круге
    assert sum(1 for a, _ in app.calls if a[0] == 'node') == 2


def test_sekret_vebhuka_beretsya_iz_okruzheniya_kontejnera_a_ne_iz_morta():
    assert 'process.env.LK_TG_WEBHOOK_SECRET' in M.HOOK_JS
    assert 'x-telegram-bot-api-secret-token' in M.HOOK_JS
    assert 'LK_TG_TOKEN' not in M.HOOK_JS and 'LK_TG_TOKEN' not in SRC.read_text(encoding='utf-8').replace("'LK_TG_TOKEN'", '')


def test_ischodyashchie_shlyut_s_klaviaturoj_i_ochishchayut_ostatok():
    out = '\n'.join([line(5, 'Код: 123456'), line(5, 'Поделитесь', {'remove_keyboard': True})]) + '\n'
    tg, app = FakeTg(), FakeApp(outbox_out=out)
    assert M.Most(TOKEN, tg, app).ischodyashchie() == 2
    sends = [p for m, p in tg.calls if m == 'sendMessage']
    assert sends == [{'chat_id': 5, 'text': 'Код: 123456'}, {'chat_id': 5, 'text': 'Поделитесь', 'reply_markup': {'remove_keyboard': True}}]
    assert any(': > ' in a[2] for a, _ in app.calls if a[:2] == ['sh', '-c'])


def test_vremennyj_sboj_telegram_vozvrashchaet_ostatok_v_fajl():
    out = '\n'.join([line(1, 'a'), line(2, 'b'), line(3, 'c')]) + '\n'
    tg, app = FakeTg(fail_send={2: (0, 'URLError')}), FakeApp(outbox_out=out)
    assert M.Most(TOKEN, tg, app).ischodyashchie() == 1
    back = [(a, s) for a, s in app.calls if a[:2] == ['sh', '-c'] and 'cat >' in a[2]]
    assert len(back) == 1 and back[0][1] == line(2, 'b') + '\n' + line(3, 'c') + '\n'
    assert not any(': > ' in a[2] for a, _ in app.calls if a[:2] == ['sh', '-c'])   # очищать нельзя


def test_postoyannyj_otkaz_cheloveka_propuskaetsya_ostalnye_idut():
    out = '\n'.join([line(1, 'a'), line(2, 'b')]) + '\n'
    tg, app = FakeTg(fail_send={1: (403, 'bot was blocked')}), FakeApp(outbox_out=out)
    assert M.Most(TOKEN, tg, app).ischodyashchie() == 1
    assert [p['chat_id'] for m, p in tg.calls if m == 'sendMessage'] == [1, 2]


def test_bitaya_stroka_propuskaetsya_i_pustoj_fajl_nichego_ne_shlet():
    tg, app = FakeTg(), FakeApp(outbox_out='не json\n' + line(9, 'ok') + '\n')
    assert M.Most(TOKEN, tg, app).ischodyashchie() == 1
    tg2 = FakeTg()
    assert M.Most(TOKEN, tg2, FakeApp(outbox_out='')).ischodyashchie() == 0
    assert tg2.calls == []


def test_tekst_soobshcheniya_ne_popadaet_v_zhurnal(capsys):
    out = line(1, 'Код для входа: 424242') + '\n' + line(2, 'x') + '\n'
    tg, app = FakeTg(fail_send={1: (403, 'x'), 2: (0, 'URLError')}), FakeApp(outbox_out=out)
    M.Most(TOKEN, tg, app).ischodyashchie()
    assert '424242' not in capsys.readouterr().out
    tg, app = FakeTg(), FakeApp(outbox_out='Код 424242 {битая\n')
    M.Most(TOKEN, tg, app).ischodyashchie()
    assert '424242' not in capsys.readouterr().out


def _sh_runner(argv, stdin=None, timeout=60):
    p = subprocess.run(argv, input=stdin, capture_output=True, text=True, timeout=30)
    return p.returncode, p.stdout


def test_zabor_ispolzuet_nastoyashchij_sh_mv_i_ostatok_perezhivaet_sboj(tmp_path):
    """Файл исходящих → .work → отправка; при временном сбое остаток лежит в .work и уходит на следующем круге, дубля первой нет."""
    box = tmp_path / 'out.jsonl'
    box.write_text(line(1, 'a') + '\n' + line(2, 'b') + '\n', encoding='utf-8')
    tg = FakeTg(fail_send={2: (0, 'URLError')})
    m = M.Most(TOKEN, tg, _sh_runner)
    m.outbox = str(box)
    assert m.ischodyashchie() == 1
    assert not box.exists()
    assert (tmp_path / 'out.jsonl.work').read_text(encoding='utf-8') == line(2, 'b') + '\n'
    # во время сбоя сервер дописал новое: оно идёт отдельным файлом и ждёт, пока .work не пуст
    box.write_text(line(3, 'c') + '\n', encoding='utf-8')
    tg2 = FakeTg()
    m.tg = tg2
    assert m.ischodyashchie() == 1
    assert [p['chat_id'] for mm, p in tg2.calls if mm == 'sendMessage'] == [2]
    assert (tmp_path / 'out.jsonl.work').read_text(encoding='utf-8') == ''
    assert m.ischodyashchie() == 1          # теперь берётся новый файл
    assert [p['chat_id'] for mm, p in tg2.calls if mm == 'sendMessage'] == [2, 3]


def test_oshibka_seti_ne_vydayot_adres_s_tokenom(monkeypatch):
    def boom(req, timeout=0):
        raise urllib.error.URLError(f'ошибка к {req.full_url}')
    monkeypatch.setattr(M.urllib.request, 'urlopen', boom)
    with pytest.raises(M.TgError) as e:
        M.tg_call(TOKEN, 'getMe', {}, 1)
    assert TOKEN not in str(e.value) and e.value.text == 'URLError'


def test_main_bez_fajla_tokena_ne_zapuskaetsya(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv('LK_MOST_TOKEN_FILE', str(tmp_path / 'net'))
    assert M.main(['--minutes', '0.01']) == 2
    f = tmp_path / 'pusto'
    f.write_text('\n', encoding='utf-8')
    monkeypatch.setenv('LK_MOST_TOKEN_FILE', str(f))
    assert M.main(['--minutes', '0.01']) == 2


def test_main_zhivyot_do_sroka_i_vyhodit_nule_i_ne_pechataet_token(monkeypatch, tmp_path, capsys):
    f = tmp_path / 'token'
    f.write_text(TOKEN + '\n', encoding='utf-8')
    monkeypatch.setenv('LK_MOST_TOKEN_FILE', str(f))
    calls = []

    def fake_tg(token, method, params, timeout):
        calls.append(method)
        return {'username': 'Test_bot'} if method == 'getMe' else []
    monkeypatch.setattr(M, 'tg_call', fake_tg)
    monkeypatch.setattr(M.Most, '__init__', lambda self, token, tg=fake_tg, run=lambda *a, **k: (0, ''): _init(self, token, tg, run))
    monkeypatch.setattr(M, 'OUTBOX_EVERY_S', 0.01)
    assert M.main(['--minutes', '0.001']) == 0
    out = capsys.readouterr().out
    assert TOKEN not in out and 'Test_bot' in out and 'getMe' in calls


def _init(self, token, tg, run):
    self.token, self.tg, self.run, self.offset, self.outbox = token, tg, run, 0, M.OUTBOX
