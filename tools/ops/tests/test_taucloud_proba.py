"""Проба домены → Taucloud: только чтение, без сети — команды подменены (`run`)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import taucloud_proba as P  # noqa: E402

HDR = "HTTP/2 200\r\nserver: nginx\r\nvia: 1.1 tau\r\ncontent-type: text/html\r\nx-secret: no\r\n"


def fake(ns_by, curl_out, curl_rc=0, log=None):
    def run(cmd, timeout=20):
        if log is not None:
            log.append(cmd)
        if cmd[0] == "dig":
            dom, res = cmd[-2], cmd[-1].lstrip("@")
            v = ns_by.get((dom, res))
            return (0, v) if v is not None else (9, "")
        return curl_rc, curl_out
    return run


def test_taucloud_and_site_ok():
    ns = {(d, r): "ns.taucloud.ru.\nns2.taucloud.ru.\n" for d in P.DOMENY for r in P.RESOLVERY}
    run = fake(ns, HDR)
    it = P.proverit(run=run)
    assert all(P.gotov(z) for z in it)
    assert "Taucloud" in P.stroka(it[0]) and "HTTP 200 server=nginx via=1.1 tau" in P.stroka(it[0]) and "x-secret" not in P.stroka(it[0])
    assert P.main([], run=run) == 0


def test_old_ns_or_no_answer_not_ready():
    ns = {("remont-lab.online", "1.1.1.1"): "ns63.domaincontrol.com.\nns64.domaincontrol.com.\n",
          ("remont-lab.online", "77.88.8.8"): "ns.taucloud.ru.\n"}
    it = P.proverit(("remont-lab.online",), run=fake(ns, HDR))
    assert not P.gotov(it[0])
    s = P.stroka(it[0])
    assert "1.1.1.1: не Taucloud" in s and "77.88.8.8: Taucloud" in s
    it = P.proverit(("x.test",), run=fake({}, HDR))
    assert "нет ответа" in P.stroka(it[0]) and not P.gotov(it[0])


def test_site_down_and_5xx():
    ns = {("a.test", r): "ns.taucloud.ru.\n" for r in P.RESOLVERY}
    z = P.proverit(("a.test",), run=fake(ns, "", curl_rc=28))[0]
    assert "сайт не отвечает (curl rc=28)" in P.stroka(z) and not P.gotov(z)
    z = P.proverit(("a.test",), run=fake(ns, "HTTP/2 502\r\nserver: x\r\n"))[0]
    assert not P.gotov(z)


def test_only_reading_commands():
    log = []
    ns = {("a.test", r): "ns.taucloud.ru.\n" for r in P.RESOLVERY}
    P.proverit(("a.test",), run=fake(ns, HDR, log=log))
    assert {c[0] for c in log} == {"dig", "curl"}
    for c in log:
        if c[0] == "curl":
            assert "-sI" in c and not any(x in c for x in ("-X", "-d", "--data", "-T", "-F", "-H"))
            assert "--max-redirs" in c and c[c.index("--max-redirs") + 1] == "0" and "-L" not in c and "--location" not in c, c  # без перехода по редиректам: видим ответ САМОГО домена
        else:
            assert "NS" in c
    src = open(P.__file__, encoding="utf-8").read()
    assert "Authorization" not in src and "token" not in src.lower()
