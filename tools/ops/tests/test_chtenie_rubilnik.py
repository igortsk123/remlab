"""Z195-Э4: команда рубильника платного чтения (chtenie_rubilnik.py) — подменный сервер, токен не печатается."""
import io
import json
import os
import sys

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(KORNI, 'tools', 'ops'))
import chtenie_rubilnik as RB  # noqa: E402

TOKEN = 'secret-internal-token-ne-pechatat'
ENV = {'INTERNAL_API_TOKEN': TOKEN, 'REMLAB_INTERNAL_URL': 'http://app:3000/'}


class Resp:
    def __init__(self, d):
        self.d = d

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return json.dumps(self.d).encode()


def server(seen, otvet):
    def op(req, timeout=None):
        seen.append((req.get_method(), req.full_url, req.get_header('X-internal-token'), json.loads(req.data) if req.data else None))
        return Resp(otvet)
    return op


def test_vykl_shlet_post_s_prichinoj_i_pechataet_sostoyanie():
    seen, out = [], io.StringIO()
    rc = RB.main(['off', 'нет денег на шлюзе', 'владелец'], ENV, server(seen, {'ok': True, 'off': True, 'reason': 'нет денег на шлюзе', 'by': 'владелец'}), out)
    assert rc == 0 and seen == [('POST', 'http://app:3000/api/internal/read-switch', TOKEN, {'paidOff': True, 'reason': 'нет денег на шлюзе', 'by': 'владелец'})]
    assert 'ВЫКЛЮЧЕНО' in out.getvalue() and 'нет денег на шлюзе' in out.getvalue() and TOKEN not in out.getvalue()


def test_vkl_i_status():
    seen, out = [], io.StringIO()
    assert RB.main(['on'], ENV, server(seen, {'ok': True, 'off': False}), out) == 0 and seen[0][3] == {'paidOff': False, 'reason': '', 'by': 'директор'}
    assert RB.main(['status'], ENV, server(seen, {'ok': True, 'off': False}), out) == 0 and seen[1][0] == 'GET' and 'включено' in out.getvalue()


def test_oshibki_bez_tokena_v_tekste(capsys):
    assert RB.main(['status'], {}, server([], {}), io.StringIO()) == 2
    def plokho(req, timeout=None):
        raise OSError('boom ' + TOKEN)
    assert RB.main(['status'], ENV, plokho, io.StringIO()) == 1
    assert RB.main(['status'], ENV, server([], {'ok': False}), io.StringIO()) == 1
    assert RB.main(['chto'], ENV, server([], {}), io.StringIO()) == 2
    assert TOKEN not in capsys.readouterr().err
