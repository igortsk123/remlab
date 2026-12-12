"""salad/migrate_groups.api(): сетевая ошибка (DNS «Temporary failure in name resolution») — не ответ API, а повтор (12.12 10:04 такой сбой уронил опрос групп
и остановил все 4 группы прогона 52). HTTP-ответ повторов не вызывает. Без сети: urlopen подменён, паузы 0.
    pytest tools/scout/konveyer/tests/test_salad_api_set.py"""
import os
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, '..', '..', 'salad')))
import migrate_groups as M  # noqa: E402


class _Otvet:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return b'{"ok": 1}'


def _podmena(monkeypatch, sbojev, oshibka=None):
    vyzovy = []

    def fake(req, timeout=0):
        vyzovy.append(1)
        if len(vyzovy) <= sbojev:
            raise oshibka or urllib.error.URLError('[Errno -3] Temporary failure in name resolution')
        return _Otvet()
    monkeypatch.setattr(urllib.request, 'urlopen', fake)
    monkeypatch.setattr(M, 'NET_PAUZA_S', 0)
    monkeypatch.setenv('SALAD_API_KEY', 'x')
    return vyzovy


def test_dns_sboj_povtoryaetsya_i_otvet_prihodit(monkeypatch):
    v = _podmena(monkeypatch, 3)
    assert M.api('/g') == (200, {'ok': 1})
    assert len(v) == 4


def test_oshibka_seti_posle_vseh_popytok_podnimaetsya_kak_ranshe(monkeypatch):
    v = _podmena(monkeypatch, 10 ** 6)
    try:
        M.api('/g')
        assert False, 'должно было подняться исключение'
    except urllib.error.URLError:
        pass
    assert len(v) == M.NET_POPYTOK


def test_tajmaut_soketa_tozhe_povtor(monkeypatch):
    v = _podmena(monkeypatch, 1, oshibka=TimeoutError('timed out'))
    assert M.api('/g')[0] == 200 and len(v) == 2


def test_http_otvet_ne_povtoryaetsya(monkeypatch):
    vyzovy = []

    def fake(req, timeout=0):
        vyzovy.append(1)
        raise urllib.error.HTTPError('u', 404, 'nf', {}, None)
    monkeypatch.setattr(urllib.request, 'urlopen', fake)
    monkeypatch.setattr(M, 'NET_PAUZA_S', 0)
    monkeypatch.setenv('SALAD_API_KEY', 'x')
    try:
        M.api('/g')
    except Exception:  # noqa: BLE001 — HTTPError без тела: e.read() может упасть; важно число вызовов
        pass
    assert len(vyzovy) == 1
