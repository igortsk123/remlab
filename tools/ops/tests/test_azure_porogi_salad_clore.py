"""Z182-n10 (celi-napr6 п.1): «Статистика» показывает Azure + Salad + Clore, «Пороги денег» — пороги Azure и ворот Salad, Clore — «порога нет, только смотрю».
Поддельные Telegram и Azure из test_azure_bot_klyuch; файл счётчика — свой, живых вызовов нет."""
import json
import time

import test_azure_bot_klyuch as T
import test_azure_statistika_bot as TS

B = T.B


def _vnesh(tmp_path, monkeypatch, porogi=True, **kw):
    d = {'v': 1, 'at': time.time(), 'vorota': {},
         'salad': {'ok': True, 'machines': 1, 'running': 1, 'usd_h': 0.1, 'za_sutki': 2.4, 'ostatok': 90.0},
         'clore': {'ok': True, 'zakazov': 0, 'balans_usd': 12.5, 'usd_sutki': None, 'cena_chitaetsya': True}}
    if porogi:
        d['porogi'] = porogi if isinstance(porogi, dict) else {'mashin': 1, 'usd_sutki': 5.0}
    d.update(kw)
    p = tmp_path / 'salad-clore.json'
    p.write_text(json.dumps(d), encoding='utf-8')
    monkeypatch.setattr(B, 'SALAD_FAJL_NAME', 'net-takogo.json')
    monkeypatch.setenv('GUARD_SALAD_CLORE', str(p))
    return p


def test_porogi_pokazyvayut_salad_i_clore(tmp_path, monkeypatch):
    _vnesh(tmp_path, monkeypatch)
    mir = T.Mir()
    b, _pf, _zh = T.bot_porogi(tmp_path, mir)
    b.obrabotat(T.cb('porogi'))
    e = T.ekran(mir)
    assert 'Salad: больше 1 живой машины или больше 5,00 долл. за сутки — тревога сразу сюда (меняет директор, не кнопка)' in e
    assert 'сейчас — за 24 ч ≈2,40' in e and 'Clore: порога нет, только смотрю — заказов 0 · баланс 12,50 $' in e
    assert e.index('Остаток кредита') < e.index('Salad:') < e.index('Clore:')                  # рядом с порогами Azure, после них
    assert not any(k['callback_data'].startswith(('pg:salad', 'pg:clore')) for r in T.ekran_knopki(mir) for k in r)   # кнопок правки у Salad/Clore нет


def test_porogi_bez_chisel_v_fajle_chestno(tmp_path, monkeypatch):
    _vnesh(tmp_path, monkeypatch, porogi=False)
    mir = T.Mir()
    b, _pf, _zh = T.bot_porogi(tmp_path, mir)
    b.obrabotat(T.cb('porogi'))
    assert 'пороги тревоги счётчик в файл не записал' in T.ekran(mir) and 'Clore: порога нет' in T.ekran(mir)


def test_porogi_net_fajla_schetchika_strok_net(tmp_path, monkeypatch):
    monkeypatch.setenv('GUARD_SALAD_CLORE', str(tmp_path / 'net.json'))
    mir = T.Mir()
    b, _pf, _zh = T.bot_porogi(tmp_path, mir)
    b.obrabotat(T.cb('porogi'))
    assert 'Salad:' not in T.ekran(mir) and 'Clore:' not in T.ekran(mir)


def test_porogi_chuzhie_znacheniya_ne_lomayut_ekran(tmp_path, monkeypatch):
    _vnesh(tmp_path, monkeypatch, porogi={'mashin': '<b>', 'usd_sutki': True})
    mir = T.Mir()
    b, _pf, _zh = T.bot_porogi(tmp_path, mir)
    b.obrabotat(T.cb('porogi'))
    assert 'пороги тревоги счётчик в файл не записал' in T.ekran(mir) and '<b>' not in T.ekran(mir).split('Salad:')[1].split('\n')[0]


def test_statistika_pokazyvaet_azure_salad_clore_vmeste(tmp_path, monkeypatch):
    _vnesh(tmp_path, monkeypatch)
    TS.snimok(tmp_path, monkeypatch)
    mir = T.Mir()
    b, _ = T.bot(tmp_path, mir)
    b.obrabotat(T.upd('📊 Статистика'))
    o = T.otvety(mir)[-1]
    assert '<b>Сегодня' in o and '— всего ≈' in o and 'Salad — за 24 ч ≈2,40' in o and 'Clore — заказов 0' in o                 # Azure (сервисы), Salad и Clore на одном экране
