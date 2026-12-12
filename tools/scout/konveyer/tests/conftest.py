"""Тесты конвейера не берут боевые замки по списку и не встают в общую очередь heavy-slot (`zamok.py`, `pamyat.py`): своя папка замков, память выключена.
На всю сессию, а не на тест: прогоны в модульных фикстурах (`test_kodom.py`) идут раньше фикстур теста. Проверки самой памяти включают её у себя (`test_zashchita_progona.py`)."""
import pytest


@pytest.fixture(autouse=True, scope='session')
def _svoi_zamki_bez_ocheredi(tmp_path_factory):
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv('KONVEYER_ZAMKI', str(tmp_path_factory.mktemp('zamki')))
        mp.setenv('KONVEYER_PAMYAT', '0')
        yield
