"""salad/migrate_groups.api(): повтор при сетевой ошибке (DNS «Temporary failure in name resolution» 12.12 10:04 уронил опрос групп и остановил все 4 группы прогона 52).
Правило (совет 297 § 1.1): повторять только то, что безопасно — запрос НЕ ушёл (socket.gaierror, отказ соединения) для любого метода, и любой сбой для GET.
Таймаут POST/DELETE после отправки не повторяется (группа могла создаться → второй POST создал бы её дважды). HTTP-ответ не повторяется. Без сети: urlopen подменён.
    pytest tools/scout/konveyer/tests/test_salad_api_set.py"""
import os
import socket
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, '..', '..', 'salad')))
import migrate_groups as M  # noqa: E402

DNS = lambda: urllib.error.URLError(socket.gaierror(-3, 'Temporary failure in name resolution'))  # noqa: E731


class _Otvet:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return b'{"ok": 1}'


def _podmena(monkeypatch, sbojev, oshibka):
    vyzovy = []

    def fake(req, timeout=0):
        vyzovy.append(req.get_method())
        if len(vyzovy) <= sbojev:
            raise oshibka()
        return _Otvet()
    monkeypatch.setattr(urllib.request, 'urlopen', fake)
    monkeypatch.setattr(M, 'NET_PAUZA_S', 0)
    monkeypatch.setenv('SALAD_API_KEY', 'x')
    return vyzovy


def test_get_dns_sboj_povtoryaetsya_i_otvet_prihodit(monkeypatch):
    v = _podmena(monkeypatch, 3, DNS)
    assert M.api('/g') == (200, {'ok': 1})
    assert v == ['GET'] * 4


def test_post_dns_sboj_povtoryaetsya_zapros_ne_ushel(monkeypatch):
    v = _podmena(monkeypatch, 2, DNS)
    assert M.api('/', 'POST', {'name': 'g'})[0] == 200
    assert v == ['POST'] * 3


def test_post_otkaz_soedineniya_povtoryaetsya(monkeypatch):
    v = _podmena(monkeypatch, 1, lambda: urllib.error.URLError(ConnectionRefusedError(111, 'refused')))
    assert M.api('/', 'POST', {'name': 'g'})[0] == 200 and len(v) == 2


def test_post_tajmaut_posle_otpravki_NE_povtoryaetsya(monkeypatch):
    """Главное: таймаут POST — запрос мог дойти и группа создаться; повтор создал бы вторую."""
    for oshibka in (lambda: TimeoutError('timed out'), lambda: urllib.error.URLError(TimeoutError('timed out')),
                    lambda: ConnectionResetError('reset')):
        v = _podmena(monkeypatch, 10 ** 6, oshibka)
        try:
            M.api('/', 'POST', {'name': 'g'})
            assert False, 'должно было подняться исключение'
        except (OSError, urllib.error.URLError):
            pass
        assert v == ['POST'], v


def test_delete_tajmaut_ne_povtoryaetsya_a_dns_povtoryaetsya(monkeypatch):
    v = _podmena(monkeypatch, 10 ** 6, lambda: TimeoutError('timed out'))
    try:
        M.api('/g', 'DELETE')
    except OSError:
        pass
    assert v == ['DELETE']
    v = _podmena(monkeypatch, 1, DNS)
    assert M.api('/g', 'DELETE')[0] == 200 and v == ['DELETE', 'DELETE']


def test_get_tajmaut_povtoryaetsya(monkeypatch):
    v = _podmena(monkeypatch, 1, lambda: TimeoutError('timed out'))
    assert M.api('/g')[0] == 200 and len(v) == 2


def test_get_ischerpanie_popytok_podnimaet_kak_ranshe(monkeypatch):
    v = _podmena(monkeypatch, 10 ** 6, DNS)
    try:
        M.api('/g')
        assert False, 'должно было подняться исключение'
    except urllib.error.URLError:
        pass
    assert len(v) == M.NET_POPYTOK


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
