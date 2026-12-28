"""Тесты сторожа темпа падения диска `tools/ops/disk_tempo.py` (Z150-n4). Только временные файлы и подставные читатели: настоящий диск, docker и /proc не трогаем.
Запуск: `python -m pytest tools/ops/tests/test_disk_tempo.py -q -p no:cacheprovider`."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

OPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(OPS))
import disk_tempo as dt  # noqa: E402

R = {"okna_min": [10, 30], "warn_h": 2, "min_rate_gb_h": 3, "alert_every_min": 30, "history_h": 3, "sample_s": 0, "free_path": "/",
     "dirs_roots": [], "dirs_since_min": 10, "dirs_min_mb": 20, "dirs_deadline_s": 5}
NOW = 1_800_000_000.0


def hist_fall(rate_gb_h, free_now, minutes=(30, 25, 20, 15, 10, 5)):
    """Точки истории за прошлые минуты: free_now + rate·t."""
    return [(NOW - m * 60, free_now + rate_gb_h * m / 60) for m in minutes]


def st(hist=None, alerted_t=0.0, alerted_h=None):
    return {"hist": hist or [], "alerted_t": alerted_t, "alerted_h": alerted_h}


def test_rate_takes_largest_window_and_needs_history():
    h = hist_fall(37, 20.0)
    rate, okno = dt.rate_gb_h(h, NOW, 20.0, [10, 30])
    assert round(rate) == 37 and okno in (10, 30)
    assert dt.rate_gb_h([], NOW, 20.0, [10, 30]) == (None, None)                           # нет истории
    assert dt.rate_gb_h([(NOW - 60, 25.0)], NOW, 20.0, [10, 30]) == (None, None)            # минута — меньше половины окна
    spike = [(NOW - 30 * 60, 20.0), (NOW - 10 * 60, 20.0), (NOW - 5 * 60, 20.0)]
    assert dt.rate_gb_h(spike, NOW, 14.0, [10, 30])[0] > 30                                  # короткий всплеск ловит окно 10 мин (36 ГБ/ч), а не усреднённые 12 за 30 мин


def test_hours_to_full_and_min_rate():
    assert dt.hours_to_full(18.0, 37.0, 3) == pytest.approx(18 / 37)
    assert dt.hours_to_full(18.0, 2.0, 3) is None                                            # медленно — не считаем
    assert dt.hours_to_full(18.0, -5.0, 3) is None                                           # место прибывает
    assert dt.hours_to_full(18.0, None, 3) is None


def test_alarm_when_less_than_2h_and_not_when_slow_or_far(tmp_path):
    sent = []
    line = dt.run(R, now=NOW, free=18.0, st=st(hist_fall(37, 18.0)), send=lambda x: sent.append(x) or "", writers_fn=lambda r, n: ["docker tamara-pg ≈ 12 МБ/с"], sp=str(tmp_path / "s.json"))
    assert sent and "свободно 18.0 ГБ" in line and "37 ГБ/ч" in line and "≈ 0.5 ч" in line and "docker tamara-pg" in line
    sent.clear()
    assert dt.run(R, now=NOW, free=400.0, st=st(hist_fall(37, 400.0)), send=sent.append, sp=str(tmp_path / "s2.json")) == "" and not sent   # 400 ГБ / 37 = 10 ч — тихо
    assert dt.run(R, now=NOW, free=18.0, st=st(hist_fall(1.5, 18.0)), send=sent.append, sp=str(tmp_path / "s3.json")) == "" and not sent    # 1,5 ГБ/ч — ниже min_rate


def test_repeat_not_sooner_than_30_min_unless_twice_as_fast(tmp_path):
    sent = []
    base = st(hist_fall(37, 18.0), alerted_t=NOW - 600, alerted_h=0.6)
    out = dt.run(R, now=NOW, free=18.0, st=base, send=lambda x: sent.append(x) or "", writers_fn=lambda r, n: ["x"], sp=str(tmp_path / "a.json"))
    assert not sent and "уже ушла" in out                                                      # 10 мин назад слали, темп тот же
    faster = st(hist_fall(37, 18.0), alerted_t=NOW - 600, alerted_h=1.5)                       # было «1,5 ч», стало «0,5 ч» — втрое быстрее
    dt.run(R, now=NOW, free=18.0, st=faster, send=lambda x: sent.append(x) or "", writers_fn=lambda r, n: ["x"], sp=str(tmp_path / "b.json"))
    assert len(sent) == 1
    old = st(hist_fall(37, 18.0), alerted_t=NOW - 31 * 60, alerted_h=0.6)
    dt.run(R, now=NOW, free=18.0, st=old, send=lambda x: sent.append(x) or "", writers_fn=lambda r, n: ["x"], sp=str(tmp_path / "c.json"))
    assert len(sent) == 2


def test_failed_send_is_visible_and_not_remembered(tmp_path):
    s = st(hist_fall(37, 18.0))
    out = dt.run(R, now=NOW, free=18.0, st=s, send=lambda x: "окно директора закрыто", writers_fn=lambda r, n: ["x"], sp=str(tmp_path / "d.json"))
    assert "не ушла: окно директора закрыто" in out and s["alerted_t"] == 0.0                  # не запомнили — следующий запуск повторит


def test_dry_writes_nothing_and_sends_nothing(tmp_path):
    sp = tmp_path / "e.json"
    sent = []
    out = dt.run(R, now=NOW, free=18.0, st=st(hist_fall(37, 18.0)), send=sent.append, writers_fn=lambda r, n: ["x"], dry=True, sp=str(sp))
    assert out and not sent and not sp.exists()


def test_history_is_kept_and_trimmed(tmp_path):
    sp = tmp_path / "f.json"
    old = [(NOW - 5 * 3600, 50.0), (NOW - 600, 50.0)]
    dt.run(R, now=NOW, free=49.0, st=st(old), send=lambda x: "", sp=str(sp))
    saved = json.loads(sp.read_text(encoding="utf-8"))
    assert [round(f) for _, f in saved["hist"]] == [50, 49]                                    # 5-часовая точка срезана, новая добавлена
    assert dt.load_state(str(sp))["hist"][-1] == (NOW, 49.0)


def test_safe_cmd_drops_secrets_and_limits_words():
    raw = b"docker\0run\0-e\0MASTER_DSN=postgresql://u:parol@127.0.0.1/db\0--net\0host\0img\0x\0" + b"y" * 120
    out = dt.safe_cmd(raw)
    assert "parol" not in out and "MASTER_DSN" not in out and "127.0.0.1" not in out
    assert len(out.split()) <= 5 and len(out) <= 100
    assert dt.safe_cmd(b"") == ""


def test_writers_ranks_processes_and_docker_and_reports_no_own_files():
    p1, p2 = {1: 0, 2: 0, 3: 0}, {1: 50 * dt.MB, 2: 10 * dt.MB, 3: 1}
    d1, d2 = {"tamara-pg": 0.0, "idle": 0.0}, {"tamara-pg": 300 * dt.MB, "idle": 0.0}
    calls = {"io": 0, "dk": 0}

    def io_fn():
        calls["io"] += 1
        return p1 if calls["io"] == 1 else p2

    def dk_fn():
        calls["dk"] += 1
        return d1 if calls["dk"] == 1 else d2
    out = dt.writers(dict(R, sample_s=1), NOW, io_fn=io_fn, docker_fn=dk_fn, dirs_fn=lambda *a: [], cmd_fn=lambda pid: f"cmd{pid}", sleep=lambda s: None)
    assert out[0].startswith("docker-контейнер tamara-pg") and "300.0 МБ/с" in out[0]
    assert "pid 1 cmd1" in out[1] and "pid 2 cmd2" in out[2] and "pid 3" not in " ".join(out)
    assert "нет — пишет не наш код" in out[-1]


def test_writers_survive_broken_sources():
    def boom(*a, **k):
        raise OSError("нет")
    out = dt.writers(R, NOW, io_fn=lambda: {}, docker_fn=lambda: {}, dirs_fn=boom, sleep=lambda s: None)
    assert out and "пишет не наш код" in out[-1]


def test_fresh_big_counts_only_recent_big_files_by_top_folder(tmp_path):
    a, b = tmp_path / "root" / "T-1", tmp_path / "root" / "T-2"
    a.mkdir(parents=True)
    b.mkdir(parents=True)
    (a / "new.big").write_bytes(b"0" * (3 * dt.MB))
    (a / "small.txt").write_bytes(b"0")
    (b / "old.big").write_bytes(b"0" * (3 * dt.MB))
    now = time.time()
    os.utime(b / "old.big", (now - 7200, now - 7200))                                         # два часа назад — не свежий
    os.symlink(b, tmp_path / "root" / "lnk")
    got = dt.fresh_big([str(tmp_path / "root")], 600, 1, now, 5)
    assert [os.path.basename(k) for _, k in got] == ["T-1"] and got[0][0] == 3 * dt.MB


def test_docker_bytes_parser():
    assert dt._bytes("112GB") == 112e9 and dt._bytes("729MB") == 729e6 and dt._bytes("0B") == 0 and dt._bytes("1.5GiB") == 1.5 * 1024 ** 3 and dt._bytes("??") == 0


def test_read_proc_io_parses_fake_proc(tmp_path):
    (tmp_path / "10").mkdir()
    (tmp_path / "10" / "io").write_text("rchar: 1\nwrite_bytes: 4096\n", encoding="utf-8")
    (tmp_path / "11").mkdir()                                                                  # чужой процесс: файла io нет — пропуск
    (tmp_path / "self").mkdir()
    assert dt.read_proc_io(str(tmp_path)) == {10: 4096}


def test_no_tempo_section_means_off(tmp_path, monkeypatch):
    f = tmp_path / "r.json"
    f.write_text(json.dumps({"start_min_free_gb": 15}), encoding="utf-8")
    assert dt.load_rules(str(f)) == {} and dt.run({}) == "" and dt.load_rules(str(tmp_path / "нет.json")) == {}
    monkeypatch.setenv("DISK_TEMPO_RULES", str(f))
    assert dt.main(["--dry"]) == 0


def test_real_rules_file_has_tempo_keys():
    r = dt.load_rules(dt.RULES_PATH)
    assert r["warn_h"] == 2 and r["okna_min"] == [10, 30] and r["min_rate_gb_h"] > 0 and r["alert_every_min"] == 30 and r["free_path"] == "/"
    assert r["dirs_roots"] and all(x.startswith("~/") for x in r["dirs_roots"])
