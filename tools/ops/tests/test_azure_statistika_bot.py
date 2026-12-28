"""Z182-n2 · бот @RemLab_Azure_bot: меню из трёх кнопок + «Ещё», «📊 Статистика» читает ТОЛЬКО файл снимка (ни одного вызова Azure), карточка сервиса, «по состоянию на».
Поддельные Telegram и Azure из test_azure_bot_klyuch; живых вызовов нет."""
import json

import test_azure_bot_klyuch as T

B = T.B
PG = T.PG
SN = B.SR
SE = B.ST

SCHET = {'2026-12-22': {'Foundry Models': 5.0, 'Redis Cache': 0.9}, '2026-12-23': {'Foundry Models': 3.0, 'Redis Cache': 0.2}}
GPT = {'2026-12-23': 12.5, '2026-12-22': 4.0}


def snimok(tmp_path, monkeypatch, sn=None):
    p = tmp_path / 'raskhod-snimok.json'
    sn = sn or SN.sobrat(None, SCHET, [], GPT, T.T0)
    SN.zapisat(str(p), sn)
    monkeypatch.setattr(B, 'SNIMOK_FAJL', str(p))
    return p


def test_statistika_iz_fajla_bez_azure(tmp_path, monkeypatch):
    snimok(tmp_path, monkeypatch)
    mir = T.Mir()
    b, _ = T.bot(tmp_path, mir)
    for komanda in ('/statistika', '📊 Статистика'):
        b.obrabotat(T.upd(komanda))
        o = T.otvety(mir)[-1]
        assert 'по состоянию на 23.12 12:00 (Лондон)' in o and 'GPT (Astra и Luna)' in o and 'Salad — нет данных' in o
    assert [m for m, u, _ in mir.vyzovy if 'api.telegram.org' not in u] == []           # ни входа, ни чтения Azure


def test_statistika_net_fajla_chestno(tmp_path, monkeypatch):
    monkeypatch.setattr(B, 'SNIMOK_FAJL', str(tmp_path / 'net.json'))
    mir = T.Mir()
    b, _ = T.bot(tmp_path, mir)
    b.obrabotat(T.cb('statistika'))
    assert 'Данных ещё нет' in T.ekran(mir)
    assert [m for m, u, _ in mir.vyzovy if 'api.telegram.org' not in u] == []


def test_statistika_knopka_kartochka_servisa_i_nazad(tmp_path, monkeypatch):
    snimok(tmp_path, monkeypatch)
    mir = T.Mir()
    b, _ = T.bot(tmp_path, mir)
    b.obrabotat(T.cb('statistika'))
    ds = [k['callback_data'] for r in T.ekran_knopki(mir) for k in r]
    assert 'menu' in ds and any(d.startswith('st:') for d in ds)
    b.obrabotat(T.cb('st:Foundry Models', n=2))
    assert mir.tg[-1][0] == 'editMessageText' and 'GPT' in T.ekran(mir) and 'по состоянию на' in T.ekran(mir)
    assert [m for m, u, _ in mir.vyzovy if 'api.telegram.org' not in u] == []


def test_menyu_tri_knopki_i_esche(tmp_path, monkeypatch):
    snimok(tmp_path, monkeypatch)
    mir = T.Mir()
    b, _ = T.bot(tmp_path, mir)
    b.obrabotat(T.upd('/start'))
    assert [k['text'] for r in mir.tg[-1][1]['reply_markup']['inline_keyboard'] for k in r] == ['📊 Статистика', '💰 Пороги денег', '⛔ Остановить сервис', '⋯ Ещё']
    b.obrabotat(T.cb('esche'))
    nadpisi = [k['text'] for r in T.ekran_knopki(mir) for k in r]
    for nuzhno in ('🔑 Вставить данные Azure', '🛡 Сторож', '🔔 Тревоги', '🔍 Проверить ключ', '📈 Ступень Microsoft', 'ℹ️ Помощь', '🏠 Меню'):
        assert nuzhno in nadpisi, nuzhno


def test_staroe_dostupno_komandami_i_stupen_zhiva(tmp_path, monkeypatch):
    snimok(tmp_path, monkeypatch)
    mir = T.Mir()
    b, _ = T.bot(tmp_path, mir)
    for komanda in ('/status', '/storozh', '/trevogi', '/zapushcheno', '/servisy', '/stupen', '/help'):
        assert komanda in B.KOMANDY or komanda == '/stupen', komanda
    b.obrabotat(T.upd('/stupen'))
    assert T.otvety(mir)                      # прежняя «Статистика» (ступень Microsoft) отвечает, как раньше


def _vkl(pf):
    return json.loads(pf.read_text()).get('servisy_vkl', {})


def test_ostanovit_servis_ot_knopki_do_zapisi(tmp_path):
    mir = T.Mir()
    b, pf, _zh = T.bot_porogi(tmp_path, mir)
    b.obrabotat(T.cb('ostanovit'))
    ds = [k['callback_data'] for r in T.ekran_knopki(mir) for k in r]
    assert {'sv:gpt', 'sv:cpu', 'stop', 'menu'} <= set(ds) and len(ds) == 13 + 2 and 'Остановленных сервисов нет' in T.ekran(mir)
    b.obrabotat(T.cb('sv:gpt', n=2))
    assert 'Остановить: Сервис «GPT»' in T.ekran(mir) and _vkl(pf) == {}                  # вопрос показан, файл ещё не тронут
    tok = T.zapros_id(mir)
    b.obrabotat(T.cb('pg_da:' + tok, n=3))
    assert _vkl(pf) == {'gpt': False} and 'остановлен' in T.ekran(mir) and 'Контроллер не примет' in T.ekran(mir)
    assert PG.proverit(json.loads(pf.read_text())) == []                                    # файл по-прежнему годен для контроллера и сторожа
    assert [m for m, u, _ in mir.vyzovy if 'api.telegram.org' not in u] == []
    b.obrabotat(T.cb('ostanovit', n=4))
    assert 'Остановлены сейчас: GPT' in T.ekran(mir) and '▶️ GPT' in [k['text'] for r in T.ekran_knopki(mir) for k in r]


def test_vklyuchit_obratno_zhdet_15_minut_i_otmena_ne_trogaet(tmp_path):
    mir = T.Mir()
    b, pf, _zh = T.bot_porogi(tmp_path, mir)
    p = json.loads(pf.read_text())
    p['servisy_vkl'] = {'gpt': False}
    pf.write_text(json.dumps(p))
    b.obrabotat(T.cb('sv:gpt'))
    assert 'Включить: Сервис «GPT»' in T.ekran(mir) and '15 минут' in T.ekran(mir)
    b.obrabotat(T.cb('pg_da:' + T.zapros_id(mir), n=2))
    assert _vkl(pf) == {'gpt': False} and 'Вступит в' in T.ekran(mir)                      # включение — только через 15 минут
    b.obrabotat(T.cb('sv:cpu', n=3))
    assert 'Остановить: Сервис «Обычные машины»' in T.ekran(mir)                           # остановка соседнего сервиса не ждёт
    b.obrabotat(T.cb('pg_net:' + T.zapros_id(mir), n=4))
    assert _vkl(pf) == {'gpt': False}


def test_servis_cherez_set_i_chuzhoe_imya_ne_prohodyat(tmp_path):
    mir = T.Mir()
    b, pf, _zh = T.bot_porogi(tmp_path, mir)
    do = pf.read_text()
    b.obrabotat(T.upd('/set servisy_vkl.gpt 0'))
    assert 'Как менять порог' in T.otvety(mir)[-1] and 'servisy_vkl' not in T.otvety(mir)[-1] and pf.read_text() == do
    for dannye in ('sv:net_takogo', 'sv:', 'pg:servisy_vkl.gpt'):
        b.obrabotat(T.cb(dannye, n=5))
    assert pf.read_text() == do


def test_ostanovit_bez_fajla_porogov_chestno_i_stop_vsyo_ostayotsya(tmp_path):
    mir = T.Mir()
    b, _ = T.bot(tmp_path, mir, porogi_file=str(tmp_path / 'net.json'))
    b.obrabotat(T.cb('ostanovit'))
    ds = [k['callback_data'] for r in T.ekran_knopki(mir) for k in r]
    assert ds == ['stop', 'menu'] and 'Файл порогов не прочитал' in T.ekran(mir)
