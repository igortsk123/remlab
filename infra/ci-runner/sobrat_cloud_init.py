#!/usr/bin/env python3
"""Собирает infra/ci-runner/cloud-init.yaml из файлов этой папки (один источник: правят файлы, cloud-init — только этим скриптом).
  python3 infra/ci-runner/sobrat_cloud_init.py          — записать cloud-init.yaml
  python3 infra/ci-runner/sobrat_cloud_init.py --check  — код 1, если cloud-init.yaml отстал от файлов (тест test_ci_runner_azure.py)
"""
from __future__ import annotations

import sys
from pathlib import Path

PAPKA = Path(__file__).resolve().parent
CEL = "/usr/local/lib/ci-runner"
FAJLY = [("ci-runner.sh", "0755"), ("storozh_vytesneniya.py", "0755"), ("kesh_instrumentov.py", "0755"), ("ci-runner.service", "0644"),
         ("ci-runner-storozh.service", "0644"), ("ustanovka.sh", "0755")]


def sobrat(papka: Path = PAPKA) -> str:
    s = ["#cloud-config",
         "# СОБРАНО infra/ci-runner/sobrat_cloud_init.py — руками не править (Z117). Для машины из чистой Ubuntu 24.04 x64:",
         "# кладёт файлы раннера и ставит его; JIT-настройку раннера контроллер передаёт отдельно — в userData машины, не здесь.",
         "write_files:"]
    for imya, prava in FAJLY:
        tekst = (papka / imya).read_text(encoding="utf-8")
        assert tekst.endswith("\n") and "\t" not in tekst, f"{imya}: нужен перевод строки в конце и без табуляций"
        s += [f"  - path: {CEL}/{imya}", f"    permissions: '{prava}'", "    content: |"]
        s += [("      " + st) if st else "" for st in tekst[:-1].split("\n")]
    s += ["runcmd:", f"  - [bash, {CEL}/ustanovka.sh]", "  - [systemctl, start, --no-block, ci-runner-storozh.service, ci-runner.service]"]
    return "\n".join(s) + "\n"


def glavnaya(argv: list[str]) -> int:
    cel = PAPKA / "cloud-init.yaml"
    novoe = sobrat()
    if "--check" in argv:
        if not cel.exists() or cel.read_text(encoding="utf-8") != novoe:
            print("cloud-init.yaml отстал от файлов: python3 infra/ci-runner/sobrat_cloud_init.py")
            return 1
        print("cloud-init.yaml совпадает с файлами")
        return 0
    cel.write_text(novoe, encoding="utf-8")
    print(f"записан {cel} ({len(novoe)} байт)")
    return 0


if __name__ == "__main__":
    sys.exit(glavnaya(sys.argv[1:]))
