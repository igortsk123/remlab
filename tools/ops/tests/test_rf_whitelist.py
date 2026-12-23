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
    papka = _spisok(tmp_path, "0.0.0.0/0\n77.88.0.0/18\n")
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
