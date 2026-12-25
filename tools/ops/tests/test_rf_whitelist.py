"""Замок DNS русского входа: белый список РФ. Сеть подменена (`get`), время передаётся — без часов и без интернета."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import rf_whitelist as W  # noqa: E402

NOW = datetime(2026, 12, 23, 20, 0, tzinfo=timezone.utc)
CIDR = "# комментарий\n77.88.0.0/18\n5.45.192.0/18  # хвост\nмусор\n2a02:6b8::/32\n"
IPS = "158.160.1.5\n\n"


def commits(date):
    return json.dumps([{"commit": {"committer": {"date": date}}}]).encode()


def fake_get(cidr=CIDR, ips=IPS, date="2026-07-24T10:00:00Z", log=None):
    def get(url):
        if log is not None:
            log.append(url)
        if url.startswith(W.RAW.format("")):
            return (cidr if url.endswith("cidrwhitelist.txt") else ips).encode()
        if "api.github.com" in url:
            return commits(date)
        raise AssertionError(url)
    return get


@pytest.fixture
def papka(tmp_path):
    W.obnovit(tmp_path, fake_get(), NOW)
    return tmp_path


def test_parsing_skips_comments_and_garbage():
    s = W.seti_iz_teksta(CIDR + IPS)
    assert len(s) == 4 and all(n.version in (4, 6) for n in s)


def test_obnovit_writes_files_and_meta_with_edit_date(papka):
    m = W.chitat_meta(papka)
    assert m["setej"] == {"cidrwhitelist.txt": 3, "ipwhitelist.txt": 1}
    assert set(m["pravka"]) == set(W.FAJLY) and m["pravka"]["ipwhitelist.txt"] == "2026-07-24T10:00:00Z"
    assert len(W.zagruzit(papka)) == 4
    assert sorted(os.listdir(papka)) == sorted([*W.FAJLY, "meta.json"]), "временные файлы не остались"


def test_obnovit_only_gets_public_urls(tmp_path):
    log = []
    W.obnovit(tmp_path, fake_get(log=log), NOW)
    assert log and all(u.startswith(("https://raw.githubusercontent.com/", "https://api.github.com/")) for u in log)


def test_obnovit_empty_download_keeps_old_list(papka):
    with pytest.raises(ValueError):
        W.obnovit(papka, fake_get(cidr="# пусто\n"), NOW + timedelta(hours=1))
    assert len(W.zagruzit(papka)) == 4 and W.chitat_meta(papka)["skachano"] == NOW.isoformat()


def test_obnovit_without_edit_date_still_ok(tmp_path):
    def get(url):
        if "api.github.com" in url:
            raise OSError("rate limit")
        return fake_get()(url)
    m = W.obnovit(tmp_path, get, NOW)
    assert m["pravka"] == {}
    ok, _, warns = W.sostoyanie(tmp_path, NOW)
    assert ok and any("неизвестна" in w for w in warns)


def test_lock_allows_address_in_list(papka):
    ok, why = W.razreshit_zapis("remont-lab.online", "77.88.1.1", papka, NOW)
    assert ok and "77.88.0.0/18" in why
    ok, _ = W.razreshit_zapis("remont-lab.online", "158.160.1.5", papka, NOW)
    assert ok and W.razreshit_zapis("x.test", "2a02:6b8::5", papka, NOW)[0]


def test_lock_ipv4_mapped_address_counts_as_ipv4(papka):
    assert W.razreshit_zapis("x.test", "::ffff:77.88.1.1", papka, NOW)[0]
    assert not W.razreshit_zapis("x.test", "::ffff:89.167.127.0", papka, NOW)[0]


def test_proverit_and_status_refuse_on_stale_list(papka, capsys):
    m = W.chitat_meta(papka)
    m["skachano"] = (datetime.now(timezone.utc) - timedelta(hours=W.SVEZHEST_CH + 1)).isoformat()
    (papka / "meta.json").write_text(json.dumps(m))
    assert W.main(["--papka", str(papka), "proverit", "77.88.1.1"]) == 2
    assert "отказ" in capsys.readouterr().out
    assert W.main(["--papka", str(papka), "status"]) == 2
    assert "НЕ годен" in capsys.readouterr().out


def test_lock_refuses_address_not_in_list(papka):
    for ip in ("89.167.127.0", "193.187.96.6", "77.88.64.1", "158.160.1.6"):
        ok, why = W.razreshit_zapis("remont-lab.online", ip, papka, NOW)
        assert not ok and "нет в белом списке" in why, ip


def test_lock_refuses_garbage_inputs(papka):
    assert not W.razreshit_zapis("x.test", "не-адрес", papka, NOW)[0]
    assert not W.razreshit_zapis("x.test", "", papka, NOW)[0]
    assert not W.razreshit_zapis("", "77.88.1.1", papka, NOW)[0]
    assert not W.razreshit_zapis("x.test", "77.88.1.1/24", papka, NOW)[0]  # сеть вместо адреса — не запись


def test_lock_refuses_when_list_missing_stale_or_empty(tmp_path, papka):
    ok, why = W.razreshit_zapis("x.test", "77.88.1.1", tmp_path / "net", NOW)
    assert not ok and "не скачан" in why
    ok, why = W.razreshit_zapis("x.test", "77.88.1.1", papka, NOW + timedelta(hours=W.SVEZHEST_CH + 1))
    assert not ok and "нужен `obnovit`" in why
    assert W.razreshit_zapis("x.test", "77.88.1.1", papka, NOW + timedelta(hours=W.SVEZHEST_CH - 1))[0]
    for f in W.FAJLY:
        (papka / f).write_text("")
    ok, why = W.razreshit_zapis("x.test", "77.88.1.1", papka, NOW)
    assert not ok and "пуст" in why


def test_old_edit_date_is_a_warning_not_a_refusal(papka):
    ok, why = W.razreshit_zapis("x.test", "77.88.1.1", papka, NOW)
    assert ok and "⚠" in why and "24.07.2026" in why  # правка в источнике 24.07 — давнее 120 дней
    (papka / "meta.json").write_text(json.dumps({"skachano": NOW.isoformat(), "pravka": {"a": "2026-12-20T00:00:00Z"}}))
    ok, why = W.razreshit_zapis("x.test", "77.88.1.1", papka, NOW)
    assert ok and "⚠" not in why


def test_cli_exit_codes(papka, capsys):
    args = ["--papka", str(papka)]
    m = W.chitat_meta(papka)
    m["skachano"] = (datetime.now(timezone.utc) - timedelta(hours=W.SVEZHEST_CH + 1)).isoformat()
    (papka / "meta.json").write_text(json.dumps(m))
    assert W.main(args + ["zapis", "remont-lab.online", "77.88.1.1"]) == 2  # скачан давно — отказ даже для адреса из списка
    assert "obnovit" in capsys.readouterr().out
    m["skachano"] = datetime.now(timezone.utc).isoformat()
    (papka / "meta.json").write_text(json.dumps(m))
    assert W.main(args + ["zapis", "remont-lab.online", "77.88.1.1"]) == 0
    assert "МОЖНО" in capsys.readouterr().out
    assert W.main(args + ["zapis", "remont-lab.online", "89.167.127.0"]) == 2
    assert "ОТКАЗ" in capsys.readouterr().out
    assert W.main(args + ["proverit", "yandex=77.88.1.1", "hetzner=89.167.127.0"]) == 2
    out = capsys.readouterr().out
    assert "yandex\t77.88.1.1\tДА" in out and "hetzner\t89.167.127.0\tнет" in out
    assert W.main(args + ["proverit", "77.88.1.1"]) == 0
    assert W.main(args + ["status"]) == 0
    assert W.main(["--papka", str(papka / "нет"), "status"]) == 2
    assert W.main(["--papka", str(papka / "нет"), "zapis", "x.test", "77.88.1.1"]) == 2


def test_cli_obnovit_network_failure_is_exit_3(tmp_path, capsys):
    def get(url):
        raise OSError("нет сети")
    assert W.main(["--papka", str(tmp_path), "obnovit"], get=get) == 3
    assert not (tmp_path / "meta.json").exists()


def test_module_has_no_dns_or_taucloud_writes():
    src = open(W.__file__, encoding="utf-8").read()
    for bad in ("taucloud.ru", "Authorization", "token", "method=\"PUT\"", "method='PUT'", "POST"):
        assert bad not in src, bad


def _spisok(tmp_path, cidr, ips="", now=NOW):
    """Список скачан в момент `now`. Тесты через `W.main` берут НАСТОЯЩИЕ часы: им передавать now=datetime.now(timezone.utc),
    иначе через 36 ч от NOW список «протухнет» и тест упадёт (так лёг test_wide_networks… 25.12)."""
    W.obnovit(tmp_path, fake_get(cidr=cidr, ips=ips or IPS), now)
    return tmp_path


def test_lock_ignores_too_wide_networks(tmp_path):
    """Приёмка r4: `0.0.0.0/0` в источнике не должен разрешать всё. Короче /8 (IPv4) и /16 (IPv6) — не принимаем."""
    papka = _spisok(tmp_path, "0.0.0.0/0\n::/0\n0.0.0.0/7\n128.0.0.0/1\n8.0.0.0/7\n2000::/3\n2a00::/12\n77.88.0.0/18\n")
    for ip in ("8.8.8.8", "127.0.0.1", "::ffff:8.8.8.8", "2001:4860:4860::8888", "89.167.127.0"):
        ok, why = W.razreshit_zapis("remont-lab.online", ip, papka, NOW)
        assert not ok, (ip, why)
    assert W.razreshit_zapis("remont-lab.online", "77.88.1.1", papka, NOW)[0]
    seti, shir = W.zagruzit_i_shirokie(papka)
    assert {str(n) for n in shir} == {"0.0.0.0/0", "::/0", "0.0.0.0/7", "128.0.0.0/1", "8.0.0.0/7", "2000::/3", "2a00::/12"}
    assert all(n.prefixlen >= W.MIN_PREFIKS[n.version] for n in seti)


def test_lock_wide_network_boundary_is_slash_8_and_slash_16(tmp_path):
    papka = _spisok(tmp_path, "9.0.0.0/8\n2a02:6b8::/16\n")  # ровно на границе — годны
    assert W.razreshit_zapis("x.test", "9.9.9.9", papka, NOW)[0]
    assert W.razreshit_zapis("x.test", "2a02:6b8::5", papka, NOW)[0]
    papka2 = _spisok(tmp_path / "b", "8.0.0.0/7\n2a02::/15\n9.0.0.0/8\n")  # на один бит шире — отброшены, /8 остался
    assert not W.razreshit_zapis("x.test", "8.8.8.8", papka2, NOW)[0]
    assert not W.razreshit_zapis("x.test", "2a02:6b8::5", papka2, NOW)[0]
    assert W.razreshit_zapis("x.test", "9.9.9.9", papka2, NOW)[0]


def test_wide_networks_do_not_leak_through_proverit_and_status(tmp_path, capsys):
    papka = _spisok(tmp_path, "0.0.0.0/0\n77.88.0.0/18\n", now=datetime.now(timezone.utc))  # main берёт настоящие часы
    assert W.main(["--papka", str(papka), "proverit", "8.8.8.8"]) == 2
    out = capsys.readouterr().out
    assert "8.8.8.8\t8.8.8.8\tнет" in out and "слишком широких" in out and "0.0.0.0/0" in out
    assert W.main(["--papka", str(papka), "status"]) == 0
    assert "слишком широких" in capsys.readouterr().out


def test_list_of_only_wide_networks_is_empty_and_refused(tmp_path):
    papka = tmp_path / "p"
    with pytest.raises(ValueError):  # обновление с одними широкими сетями старый список не заменяет
        W.obnovit(papka, fake_get(cidr="0.0.0.0/0\n", ips="::/0\n"), NOW)
    for f_, txt in zip(W.FAJLY, ("0.0.0.0/0\n", "::/0\n")):  # а если такой файл всё же лёг на диск
        papka.mkdir(exist_ok=True)
        (papka / f_).write_text(txt)
    (papka / "meta.json").write_text(json.dumps({"skachano": NOW.isoformat(), "pravka": {}}))
    ok, why = W.razreshit_zapis("x.test", "8.8.8.8", papka, NOW)
    assert not ok and "пуст" in why and "широких" in why


def test_lock_refuses_non_public_addresses_even_when_network_is_listed(tmp_path):
    papka = _spisok(tmp_path, "10.0.0.0/8\n127.0.0.0/8\n192.168.0.0/16\n169.254.0.0/16\n224.0.0.0/8\n240.0.0.0/8\n100.64.0.0/10\n0.0.0.0/8\n::1/128\nfe80::/16\n77.88.0.0/18\n")
    for ip in ("10.0.0.1", "127.0.0.1", "192.168.0.5", "169.254.1.1", "224.0.0.1", "240.0.0.1", "100.64.0.1", "0.0.0.0", "::1", "fe80::1",
               "::ffff:127.0.0.1", "::ffff:10.0.0.1"):
        ok, why = W.razreshit_zapis("remont-lab.online", ip, papka, NOW)
        assert not ok and "не публичный" in why, (ip, why)
        assert W.v_spiske(ip, W.zagruzit(papka)) is None, ip  # и `proverit` их «в списке» не покажет
    assert W.razreshit_zapis("remont-lab.online", "77.88.1.1", papka, NOW)[0]


def test_cli_refuses_wide_list_loopback(tmp_path, capsys):
    papka = _spisok(tmp_path, "0.0.0.0/0\n77.88.0.0/18\n", now=datetime.now(timezone.utc))
    for ip in ("8.8.8.8", "127.0.0.1", "::ffff:8.8.8.8"):
        assert W.main(["--papka", str(papka), "zapis", "remont-lab.online", ip]) == 2, ip
        assert "ОТКАЗ" in capsys.readouterr().out
    assert W.main(["--papka", str(papka), "zapis", "remont-lab.online", "77.88.1.1"]) == 0


def test_freshness_boundary_is_exactly_36_hours(papka):
    """Скачан ровно 36 ч назад — ещё годен; на секунду позже — отказ (граница `>`, не `>=`)."""
    assert W.SVEZHEST_CH == 36
    granica = NOW + timedelta(hours=36)
    assert W.sostoyanie(papka, granica)[0] and W.razreshit_zapis("x.test", "77.88.1.1", papka, granica)[0]
    pozzhe = granica + timedelta(seconds=1)
    ok, why = W.razreshit_zapis("x.test", "77.88.1.1", papka, pozzhe)
    assert not W.sostoyanie(papka, pozzhe)[0] and not ok and "36 ч" in why and "obnovit" in why
    assert W.razreshit_zapis("x.test", "77.88.1.1", papka, granica - timedelta(seconds=1))[0]


RUAPI, PROXY_IP = "ruapi.rem-lab.online", "193.187.96.6"


def test_exceptions_table_is_exactly_the_approved_one():
    """Исключение — только по слову директора: таблица сверяется целиком, лишняя строка = красный тест."""
    assert set(W.ISKLYUCHENIYA) == {(RUAPI, PROXY_IP)}
    prichina = W.ISKLYUCHENIYA[(RUAPI, PROXY_IP)]
    assert "рамки партнёров" in prichina and "не выдавать" in prichina
    assert all(i == i.lower() and not i.endswith(".") for i, _ in W.ISKLYUCHENIYA)


def test_ruapi_exception_allows_exactly_that_pair(papka):
    ok, why = W.razreshit_zapis(RUAPI, PROXY_IP, papka, NOW)
    assert ok and "ИСКЛЮЧЕНИЕ" in why and "не выдавать" in why and PROXY_IP in why
    for imya in ("RUAPI.rem-lab.online", " ruapi.rem-lab.online. "):  # регистр и точка в конце — то же имя
        assert W.razreshit_zapis(imya, PROXY_IP, papka, NOW)[0], imya
    assert W.razreshit_zapis(RUAPI, "::ffff:193.187.96.6", papka, NOW)[0]  # тот же адрес в обёртке — тот же адрес


def test_exception_does_not_leak_to_other_names_or_addresses(papka):
    # настоящий русский вход на этом адресе — по-прежнему отказ (адреса нет в списке)
    for imya in ("remont-lab.online", "www.remont-lab.online", "rem-lab.online", "api.rem-lab.online", "x.ruapi.rem-lab.online", "ruapi.rem-lab.online.evil.test",
                 "ruapi2.rem-lab.online", "ruapi", ""):
        ok, why = W.razreshit_zapis(imya, PROXY_IP, papka, NOW)
        assert not ok and "ИСКЛЮЧЕНИЕ" not in why, imya
    # ruapi на другой адрес не из списка — отказ
    for ip in ("89.167.127.0", "193.187.96.7", "193.187.96.0", "127.0.0.1", "не-адрес", "193.187.96.6/32", ""):
        ok, why = W.razreshit_zapis(RUAPI, ip, papka, NOW)
        assert not ok and "ИСКЛЮЧЕНИЕ" not in why, ip
    # ruapi на адрес из списка — можно обычным путём, не как исключение
    ok, why = W.razreshit_zapis(RUAPI, "77.88.1.1", papka, NOW)
    assert ok and "ИСКЛЮЧЕНИЕ" not in why
    # а сам адрес proxy по-прежнему не в белом списке: proverit говорит «нет»
    assert W.v_spiske(PROXY_IP, W.zagruzit(papka)) is None


def test_exception_does_not_depend_on_list_state_and_is_visible_in_cli(tmp_path, capsys):
    """Список не скачан: обычная запись — отказ, а исключение — решение директора, от списка не зависит; в CLI оно видно словом ИСКЛЮЧЕНИЕ."""
    net = tmp_path / "net"
    assert not W.razreshit_zapis("remont-lab.online", "77.88.1.1", net, NOW)[0]
    assert W.razreshit_zapis(RUAPI, PROXY_IP, net, NOW)[0]
    assert W.main(["--papka", str(net), "zapis", RUAPI, PROXY_IP]) == 0
    out = capsys.readouterr().out
    assert out.startswith("МОЖНО: ИСКЛЮЧЕНИЕ") and "не выдавать" in out
    assert W.main(["--papka", str(net), "zapis", "remont-lab.online", PROXY_IP]) == 2
    assert "ОТКАЗ" in capsys.readouterr().out


# --- `domeny`: наши русские имена — адреса A в списке / исключении и сайт отвечает (только чтение; DNS и сайт подменены) ---
def fake_run(dns, kody=None, log=None):
    """dns: {(имя, резолвер): текст `dig +short` | None (резолвер молчит)}; kody: {имя: код | None (curl не ответил)}."""
    kody = kody or {}

    def run(cmd):
        if log is not None:
            log.append(cmd)
        if cmd[0] == "dig":
            out = dns.get((cmd[-2], cmd[-1][1:]), "")
            return (9, "") if out is None else (0, out)
        if cmd[0] == "curl":
            dm = cmd[-1].split("/")[2]
            k = kody.get(dm, "200")
            return (k, "000") if isinstance(k, int) else (28, "000") if k is None else (0, k)
        raise AssertionError(cmd)
    return run


def domeny(papka, capsys, dns, kody=None, args=(), log=None, pravka="2026-12-20T00:00:00Z"):
    """Список скачан сейчас (main берёт настоящие часы), правка в источнике — `pravka` (свежая по умолчанию)."""
    m = W.chitat_meta(papka)
    if m and m["skachano"] == NOW.isoformat():
        m["skachano"], m["pravka"] = datetime.now(timezone.utc).isoformat(), {f: pravka for f in W.FAJLY}
        (papka / "meta.json").write_text(json.dumps(m))
    rc = W.main(["--papka", str(papka), "domeny", *args], run=fake_run(dns, kody, log))
    return rc, capsys.readouterr().out


def vse_dns(ip="77.88.1.1", imena=W.DOMENY_RF):
    return {(d, r): f"{ip}\n" for d in imena for r in W.RESOLVERY}


def test_domeny_all_in_list_ok_and_line_per_domain(papka, capsys):
    log = []
    rc, out = domeny(papka, capsys, vse_dns(), log=log)
    stroki = out.strip().splitlines()
    assert rc == 0 and len(stroki) == len(W.DOMENY_RF) + 1
    for d, s in zip(W.DOMENY_RF, stroki):
        assert s.startswith(f"✅ {d}: 77.88.1.1 в списке (77.88.0.0/18)") and s.endswith("сайт 200")
    assert stroki[-1].startswith(f"итог: годны {len(W.DOMENY_RF)} из {len(W.DOMENY_RF)}") and "не из России" in stroki[-1]
    assert {c[0] for c in log} == {"dig", "curl"}                                       # только чтение: dig A и curl -I
    assert all(c[:6] == ["dig", "+short", "+time=3", "+tries=1", "A", c[5]] for c in log if c[0] == "dig")
    assert all("-I" in c and "-X" not in c and "-d" not in c for c in log if c[0] == "curl")


def test_domeny_address_not_in_list(papka, capsys):
    dns = vse_dns()
    dns[("remont-lab.online", "77.88.8.8")] = dns[("remont-lab.online", "1.1.1.1")] = "8.8.8.8\n"
    rc, out = domeny(papka, capsys, dns)
    assert rc == 2 and "❗ remont-lab.online: 8.8.8.8 НЕТ в списке; сайт 200" in out and f"годны {len(W.DOMENY_RF) - 1} из" in out


def test_domeny_ruapi_exception_only_for_its_pair(papka, capsys):
    dns = vse_dns()
    dns[("ruapi.rem-lab.online", "1.1.1.1")] = dns[("ruapi.rem-lab.online", "77.88.8.8")] = "193.187.96.6\n"
    rc, out = domeny(papka, capsys, dns)
    assert rc == 0 and "✅ ruapi.rem-lab.online: 193.187.96.6 — исключение" in out
    dns[("rem-lab.online", "1.1.1.1")] = dns[("rem-lab.online", "77.88.8.8")] = "193.187.96.6\n"
    rc, out = domeny(papka, capsys, dns)
    assert rc == 2 and "❗ rem-lab.online: 193.187.96.6 НЕТ в списке" in out


def test_domeny_cname_lines_skipped_and_mixed_answers(papka, capsys):
    dns = vse_dns()
    dns[("www.remont-lab.online", "1.1.1.1")] = "remont-lab.online.\n77.88.1.1\n"
    dns[("www.remont-lab.online", "77.88.8.8")] = "remont-lab.online.\n77.88.1.1\n8.8.4.4\n"
    rc, out = domeny(papka, capsys, dns)
    s = next(x for x in out.splitlines() if "www.remont-lab.online" in x)
    assert rc == 2 and s.startswith("❗") and "8.8.4.4 НЕТ в списке" in s and "резолверы отвечают по-разному" in s and "remont-lab.online." not in s.split(":")[1]


def test_domeny_resolver_silent_or_no_a(papka, capsys):
    dns = vse_dns()
    dns[("rem-lab.online", "77.88.8.8")] = None
    dns[("www.rem-lab.online", "1.1.1.1")] = dns[("www.rem-lab.online", "77.88.8.8")] = ""
    rc, out = domeny(papka, capsys, dns)
    a = next(x for x in out.splitlines() if x.startswith("❗ rem-lab.online"))
    b = next(x for x in out.splitlines() if "www.rem-lab.online" in x)
    assert rc == 2 and "не ответил резолвер 77.88.8.8" in a and b.startswith("❗") and "адресов A нет" in b
    dns[("www.rem-lab.online", "1.1.1.1")] = dns[("www.rem-lab.online", "77.88.8.8")] = None
    assert "DNS не ответил" in domeny(papka, capsys, dns)[1]


@pytest.mark.parametrize("kod,goden", [("301", True), ("404", True), ("502", False), (None, False)])
def test_domeny_site_code(papka, capsys, kod, goden):
    rc, out = domeny(papka, capsys, vse_dns(), {"rem-lab.online": kod})
    s = next(x for x in out.splitlines() if x.startswith(("✅ rem-lab.online", "❗ rem-lab.online")))
    assert s.startswith("✅" if goden else "❗") and (s.endswith(f"сайт {kod}") if kod else s.endswith("сайт не отвечает (нет ответа за 10 с, curl 28)"))
    assert rc == (0 if goden else 2)


def test_domeny_non_public_address_not_ok_even_if_listed(tmp_path, capsys):
    p = _spisok(tmp_path, "10.0.0.0/8\n77.88.0.0/18\n")
    rc, out = domeny(p, capsys, vse_dns("10.1.2.3"))
    assert rc == 2 and "10.1.2.3 НЕТ в списке" in out


def test_domeny_refuses_on_stale_list_and_runs_nothing(papka, capsys):
    W.obnovit(papka, fake_get(), NOW - timedelta(hours=40))
    log = []
    rc, out = domeny(papka, capsys, vse_dns(), log=log)
    assert rc == 2 and out.startswith("отказ: ") and log == []


def test_domeny_own_names_and_resolver(papka, capsys):
    log = []
    rc, out = domeny(papka, capsys, {("x.example", "9.9.9.9"): "77.88.1.2\n"}, args=("--domen", "x.example", "--resolver", "9.9.9.9"), log=log)
    assert rc == 0 and out.startswith("✅ x.example: 77.88.1.2 в списке") and {c[-1] for c in log if c[0] == "dig"} == {"@9.9.9.9"}


def test_domeny_names_are_caddy_blocks():
    caddy = open(os.path.join(os.path.dirname(__file__), "..", "..", "..", "caddy", "Caddyfile.rem-lab"), encoding="utf-8").read()
    bloki = {m.split()[0] for m in caddy.splitlines() if m.endswith("{") and not m.startswith((" ", "\t", "(", "#"))}
    assert set(W.DOMENY_RF) <= bloki, set(W.DOMENY_RF) - bloki
    assert "ruapi.rem-lab.online" in W.DOMENY_RF and "remont-lab.online" in W.DOMENY_RF


@pytest.mark.parametrize("rc,prichina", [(60, "сертификат не подходит"), (35, "TLS"), (7, "соединение не принято"), (77, "сбой, curl 77")])
def test_domeny_site_failure_reason(papka, capsys, rc, prichina):
    rc_, out = domeny(papka, capsys, vse_dns(), {"rem-lab.online": rc})
    s = next(x for x in out.splitlines() if " rem-lab.online:" in x)
    assert rc_ == 2 and s.startswith("❗") and prichina in s and s.endswith(f"curl {rc})")


# --- дата списка и старый список (директор 24.12 по живому прогону: список от 11.05 — «нет в списке» не вывод) ---
def test_domeny_itog_names_list_source_and_date(papka, capsys):
    rc, out = domeny(papka, capsys, vse_dns())
    itog = out.strip().splitlines()[-1]
    assert rc == 0 and f"список {W.REPO}, правка 20.12.2026, скачан " in itog and "❓" not in itog


@pytest.mark.parametrize("pravka", ["2026-05-11T15:50:54Z", None])
def test_domeny_old_or_unknown_list_is_dont_know_not_verdict(papka, capsys, pravka):
    dns = vse_dns()
    dns[("remont-lab.online", "1.1.1.1")] = dns[("remont-lab.online", "77.88.8.8")] = "8.8.8.8\n"
    dns[("ruapi.rem-lab.online", "1.1.1.1")] = dns[("ruapi.rem-lab.online", "77.88.8.8")] = "193.187.96.6\n"
    if pravka is None:
        m = W.chitat_meta(papka)
        m["pravka"] = {}
        (papka / "meta.json").write_text(json.dumps(m))
        m["skachano"] = NOW.isoformat()
    rc, out = domeny(papka, capsys, dns, pravka=pravka or "")
    stroki = out.strip().splitlines()
    s = next(x for x in stroki if " remont-lab.online:" in x)
    assert rc == 2 and s.startswith("❓ remont-lab.online: 8.8.8.8 нет в старом списке — не знаем") and "НЕТ в списке" not in out
    assert next(x for x in stroki if "ruapi" in x).startswith("✅")                  # исключение и адрес из списка — вывод и при старом
    assert next(x for x in stroki if " rem-lab.online:" in x).startswith("✅")
    assert f"❓ список старше {W.VYVOD_DNEJ} дн." in stroki[-1] and ("правка 11.05.2026" in stroki[-1] if pravka else "правка неизвестна" in stroki[-1])


@pytest.mark.parametrize("ip", ["77.88.1.1", "8.8.8.8"])                # адрес в списке и вне старого списка
def test_domeny_old_list_site_down_is_still_red(papka, capsys, ip):
    dns = vse_dns()
    dns[("rem-lab.online", "1.1.1.1")] = dns[("rem-lab.online", "77.88.8.8")] = ip + "\n"
    rc, out = domeny(papka, capsys, dns, {"rem-lab.online": 35}, pravka="2026-05-11T15:50:54Z")
    assert next(x for x in out.splitlines() if " rem-lab.online:" in x).startswith("❗")


def test_domeny_old_list_resolver_down_is_still_red(papka, capsys):
    dns = vse_dns()
    dns[("rem-lab.online", "1.1.1.1")] = "8.8.8.8\n"
    dns[("rem-lab.online", "77.88.8.8")] = None
    rc, out = domeny(papka, capsys, dns, pravka="2026-05-11T15:50:54Z")
    assert next(x for x in out.splitlines() if " rem-lab.online:" in x).startswith("❗")


@pytest.mark.parametrize("chasov,staryj", [(-1, False), (1, True)])      # час до 30 дн. и час после
def test_vyvod_boundary_is_30_days(papka, capsys, chasov, staryj):
    gran = (datetime.now(timezone.utc) - timedelta(days=W.VYVOD_DNEJ, hours=chasov)).isoformat()
    assert ("❓ список" in domeny(papka, capsys, vse_dns(), pravka=gran)[1].splitlines()[-1]) is staryj


def test_pravka_spiska_is_newest_of_files():
    assert W.pravka_spiska({"pravka": {"a": "2026-05-09T10:41:42Z", "b": "2026-12-20T00:00:00Z"}}).day == 20
    assert W.pravka_spiska({"pravka": {}}) is None and W.pravka_spiska(None) is None and W.pravka_spiska({"pravka": "x"}) is None
