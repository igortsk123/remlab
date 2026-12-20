"""AD2 · рабочие со ВСЕХ машин (20.12, директор pakardev: сводка 12:32 писала «👷 Рабочих 1: algor 1», а рабочие были на router 3,
algor 1, common 1 — наблюдения опрашивали только algor и pakardev, сводка считала только их).
Проверяем: список машин наблюдений = kto.MASHINY = машины limity-mashin; опрос идёт к каждой (ssh по адресу kto, своя — на месте),
не ответившая — «?», остальные считаются; строка сводки складывает все машины."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_svodka import NOW, mir  # noqa: E402  (remlab_tmp.use, путь к ad2)
import kto  # noqa: E402  (tools/direktor — в пути через nablyudeniya)
import nablyudeniya as nab  # noqa: E402
import store as s  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402

LIMITY = os.path.expanduser('~/.local/bin/limity-mashin')


def test_mashiny_kak_kto_i_limity():
    imena = [imya for imya, _ in nab.MASHINY]
    assert imena == sorted(kto.MASHINY) and set(imena) >= {'algor', 'common', 'pakardev', 'router'}
    for imya, pre in nab.MASHINY:
        assert pre == ([] if kto.MASHINY[imya].ssh is None else pre[:-1] + [kto.MASHINY[imya].ssh])
        assert not pre or ('BatchMode=yes' in pre and 'ConnectTimeout=8' in pre)
    if os.path.isfile(LIMITY):                     # на машине директора: тот же состав, что в таблице лимитов (там «pakardev:local»)
        m = re.search(r'^MASHINY="([^"]*)"', open(LIMITY, encoding='utf-8').read(), re.M)
        assert m and {x.split(':')[0] for x in m[1].split()} == set(imena)


def test_opros_vsekh_mashin(monkeypatch):
    monkeypatch.delenv('AD2_BEZ_SETI', raising=False)
    adr = {m.ssh: imya for imya, m in kto.MASHINY.items() if m.ssh}
    otvet = {'router': 'рабочий 1\nрабочий 2\nрабочий 4\n', 'algor': 'рабочий 1\n', 'common': 'рабочий 1\nbash\n', 'pakardev': ''}
    vyzovy = []

    class R:
        def __init__(self, out, rc=0):
            self.stdout, self.returncode, self.stderr = out, rc, ''

    def run(argv, **kw):
        imya = 'pakardev' if argv[:2] == ['sh', '-c'] else adr[argv[-2]]
        vyzovy.append(imya)
        assert argv[-1] == nab.OKNA and kw['timeout'] == 40
        return R(otvet[imya])
    okna = nab.okna_rabochih(run=run)
    assert sorted(vyzovy) == sorted(kto.MASHINY)
    assert {k: len(v) for k, v in okna.items()} == {'algor': 1, 'common': 1, 'pakardev': 0, 'router': 3}
    otvet['common'] = None                                              # машина молчит → «?», остальные считаются

    def run2(argv, **kw):
        imya = 'pakardev' if argv[:2] == ['sh', '-c'] else adr[argv[-2]]
        if otvet[imya] is None:
            raise TimeoutError('ssh')
        return R(otvet[imya])
    okna = nab.okna_rabochih(run=run2)
    assert okna['common'] is None and len(okna['router']) == 3


def test_svodka_vse_mashiny(tmp_path):
    db, dom = mir(tmp_path)
    okna = {'algor': ['рабочий 1'], 'common': ['рабочий 1'], 'pakardev': [], 'router': ['рабочий 1', 'рабочий 2', 'рабочий 4']}
    r = nab.sobrat(db, NOW, koren=dom, okna=okna)
    assert r['facts']['workers'].startswith('algor 1 · common 1 · pakardev 0 · router 3')
    with s.tx(db, True) as c:
        t = sv.sobrat(c, NOW, md=False)
    assert t[3] == '👷 Рабочих 5: algor 1 · common 1 · router 3 · 🖥 Salad ? машин · Clore ?'
    okna['router'] = None
    nab.sobrat(db, NOW.replace(minute=59), koren=dom, okna=okna)
    with s.tx(db, True) as c:
        t = sv.sobrat(c, NOW, md=False)
    assert t[3].startswith('👷 Рабочих 2+?: algor 1 · common 1 · router ?')
