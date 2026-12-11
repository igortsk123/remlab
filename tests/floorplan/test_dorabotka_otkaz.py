"""«Доработать»: отказ сборки листа — причина для человека (T-20261211-dorabotka). Без сети и моделей: подменяется только запуск дочернего процесса.
Проба 11.12: три листа дошли до сборки и встали на сторожe диска (DiskLow, на / 14,7 ГБ при пороге 15) — человек видел бы сырой JSON с rc=3."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools' / 'floorplan'))
import dorabotka_worker as W  # noqa: E402


def zapusk(monkeypatch, wd, error, rc=3):
    def fake(cmd, **kw):
        if error is not None:
            (wd / 'error.json').write_text(json.dumps(error, ensure_ascii=False), encoding='utf-8')
        return subprocess.CompletedProcess(cmd, rc)
    monkeypatch.setattr(W.subprocess, 'run', fake)


def test_disklow_govoritsya_slovami_i_bez_syrogo_json(monkeypatch, tmp_path):
    zapusk(monkeypatch, tmp_path, {'code': 'pipeline_error', 'detail': 'etazhi: полный путь сторожа не запустился: DiskLow: ❗ диск pakardev: свободно 14.7 ГБ на / — меньше порога 15 ГБ'})
    with pytest.raises(W.Otkaz) as e:
        W.sobrat(tmp_path, 900)
    assert 'не хватает места на диске' in str(e.value)
    assert '{' not in str(e.value) and 'rc=' not in str(e.value)


def test_drugoj_sboj_ostayotsya_s_rc_i_prichinoj(monkeypatch, tmp_path):
    zapusk(monkeypatch, tmp_path, {'code': 'pipeline_error', 'detail': 'etazhi: что-то другое'})
    with pytest.raises(W.Otkaz) as e:
        W.sobrat(tmp_path, 900)
    assert 'rc=3' in str(e.value) and 'что-то другое' in str(e.value)
