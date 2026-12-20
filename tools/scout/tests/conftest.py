"""Тесты сцены тура не пишут файловые кэши проверки плиток в домашнюю папку (`opus_dekor._DiskCache`): путь — во временную папку теста."""
import pytest


@pytest.fixture(autouse=True)
def _kesh_plitok_vo_vremennoj_papke(monkeypatch, tmp_path):
    monkeypatch.setenv('OPUS_DEKOR_PROD_CACHE', str(tmp_path / 'kesh-na-prode.json'))
    monkeypatch.setenv('OPUS_DEKOR_ART_CACHE', str(tmp_path / 'kesh-art.json'))
    yield
