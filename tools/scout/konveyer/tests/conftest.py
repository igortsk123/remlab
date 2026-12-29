"""Тесты конвейера не берут боевые замки по списку и не встают в общую очередь heavy-slot (`zamok.py`, `pamyat.py`): своя папка замков, память выключена.
На всю сессию, а не на тест: прогоны в модульных фикстурах (`test_kodom.py`) идут раньше фикстур теста. Проверки самой памяти включают её у себя (`test_zashchita_progona.py`).И своя копия правил партии: тесты не пишут в боевой счёт денег, не зовут git ради «это main?» и не обходят боевые папки страницы; кто проверяет эти правила — ставит свои."""
import json
import os
import sys

import pytest


@pytest.fixture(autouse=True, scope='session')
def _svoi_zamki_bez_ocheredi(tmp_path_factory):
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv('KONVEYER_ZAMKI', str(tmp_path_factory.mktemp('zamki')))
        mp.setenv('KONVEYER_PAMYAT', '0')
        from tools.scout.konveyer import run as R
        d = tmp_path_factory.mktemp('partiya')
        (d / 'pravila.json').write_text(json.dumps({'vorota_ot_tovarov': 10 ** 9, 'schet_deneg': str(d / 'schet'),
                                                    'konvejery': [{'klyuch': k, 'potolok_dollary': 1e9} for k in ('k1', 'k2', 'k3', 'k4')]}), encoding='utf-8')
        mp.setattr(R, 'PRAVILA_PARTII', str(d / 'pravila.json'))
        mp.setattr(R, '_prichina_ne_main', lambda: '')
        mp.setattr(R, 'klyuch_shlyuza_est', lambda: True)          # в CI ключа нет; проверка ключа — test_noch_zashchity
        mp.setattr(R, '_papki_konvejera', lambda klyuch: [])
        mp.setattr(R, '_papki_vseh_konvejerov', lambda: [])
        mp.setattr(R.PT, 'RASHOD_CLORE', str(d / 'rashod.tsv'))
        yield


@pytest.fixture
def disk_polon(tmp_path, monkeypatch):
    """Настоящий heavy-slot отказывает по диску (порог выше любого свободного). Платный драйвер в таких тестах ещё и подменён (`gen_python=/bin/true`)."""
    pravila = tmp_path / 'dev-disk.json'
    pravila.write_text(json.dumps({'start_min_free_gb': 10 ** 9, 'start_guard_path': str(tmp_path)}), encoding='utf-8')
    for k, v in {'DISK_GUARD_RULES': str(pravila), 'DISK_GUARD_ALERT': '/bin/true', 'DISK_GUARD_STATE': str(tmp_path / 'dg-state'), 'DISK_GUARD_LOG': str(tmp_path / 'dg.log'),
                 'HEAVY_SLOT_DIR': str(tmp_path / 'hs'), 'HEAVY_SLOT_LOG': str(tmp_path / 'hs.log'), 'KONVEYER_PAMYAT': '1'}.items():
        monkeypatch.setenv(k, v)
    for k in ('HEAVY_SLOT_HELD', 'DISK_GUARD'):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture(autouse=True)
def _realnyj_otpravitel_direktoru_nedostizhim(monkeypatch):
    """Тесты конвейера НИКОГДА не вставляют строку в окно директора (`puls.stroka_direktoru` → tmux → настоящая тревога, 29.12 18:07: тест без заглушки
    прислал «❓ пополнить кошелёк Clore»). Модуль `puls` на время теста подменён: он ничего не отправляет, а тест, который до него дошёл
    (`vzamen_clore.soobschit` / `storozh_pachki` без своей заглушки в dop/аргументе), падает на выходе — заглушку ставит сам тест (`dop['stroka_direktoru']`).
    Тест, который проверяет сам страж, забирает вызовы себе: `otpravitel_direktoru_vyzovy.clear()`."""
    vyzovy = []
    direktor = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'direktor')   # tools/direktor
    monkeypatch.syspath_prepend(direktor)
    sys.modules.pop('puls', None)
    import puls as nastoyashchij
    nastoyashchaya = nastoyashchij.stroka_direktoru

    def stroka_direktoru(stroka='', *a, **k):
        if k.get('run') is not None:             # тест сам подставил запуск (проверка вставки puls на пустышке) — настоящего tmux нет
            return nastoyashchaya(stroka, *a, **k)
        vyzovy.append(str(stroka)[:80])
        return 'в тесте реальный отправитель директору недостижим'
    monkeypatch.setattr(nastoyashchij, 'stroka_direktoru', stroka_direktoru)
    monkeypatch.setattr(nastoyashchij, 'ZAGLUSHKA_TESTA', True, raising=False)
    monkeypatch.setitem(sys.modules, 'puls', nastoyashchij)
    for k in ('TELEGRAM_BOT_TOKEN', 'TELEGRAM_TOKEN', 'BOT_TOKEN', 'TMUX', 'TMUX_PANE'):          # ни токена бота, ни родного tmux у отправителя нет, даже если подмену обойдут
        monkeypatch.delenv(k, raising=False)
    yield vyzovy
    assert not vyzovy, f'тест дошёл до отправки директору без своей заглушки (dop["stroka_direktoru"]): {vyzovy}'


@pytest.fixture
def otpravitel_direktoru_vyzovy(_realnyj_otpravitel_direktoru_nedostizhim):
    return _realnyj_otpravitel_direktoru_nedostizhim
