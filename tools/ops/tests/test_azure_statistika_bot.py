"""Z182-n2 · бот @RemLab_Azure_bot: меню из трёх кнопок + «Ещё», «📊 Статистика» читает ТОЛЬКО файл снимка (ни одного вызова Azure), карточка сервиса, «по состоянию на».
Поддельные Telegram и Azure из test_azure_bot_klyuch; живых вызовов нет."""
import json

import test_azure_bot_klyuch as T

B = T.B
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


def test_ostanovit_pokazyvaet_ostanovit_vse(tmp_path, monkeypatch):
    snimok(tmp_path, monkeypatch)
    mir = T.Mir()
    b, _ = T.bot(tmp_path, mir)
    b.obrabotat(T.cb('ostanovit'))
    ds = [k['callback_data'] for r in T.ekran_knopki(mir) for k in r]
    assert 'stop' in ds and 'menu' in ds
    assert json.dumps(mir.tg[-1][1], ensure_ascii=False).count('Остановить') >= 1
