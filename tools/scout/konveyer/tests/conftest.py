"""Тесты конвейера не берут боевые замки по списку и не встают в общую очередь heavy-slot (`zamok.py`, `pamyat.py`): своя папка замков, память выключена.
На всю сессию, а не на тест: прогоны в модульных фикстурах (`test_kodom.py`) идут раньше фикстур теста. Проверки самой памяти включают её у себя (`test_zashchita_progona.py`).И своя копия правил партии: тесты не пишут в боевой счёт денег, не зовут git ради «это main?» и не обходят боевые папки страницы; кто проверяет эти правила — ставит свои."""
import json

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
        mp.setattr(R, '_papki_konvejera', lambda klyuch: [])
        mp.setattr(R.PT, 'RASHOD_CLORE', str(d / 'rashod.tsv'))
        yield
