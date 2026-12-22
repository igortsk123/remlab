"""Перезапуск задач после вытеснения spot — правила для контроллера (Z117; план r3 § 6а, шаг 2–3). Только решения, без сети и ключей:
сам перезапуск (по задаче: `puti_perezapuska` → `gh run rerun --job <id>`) и создание машины делает контроллер Z113 со своим токеном.

- Потеряна из-за вытеснения — задача кончилась `failure` и шла на раннере, чья машина ушла (метка сторожа `uhodit.json`, событие Azure
  или машины больше нет). `cancelled` не трогаем: так кончается запуск, отменённый человеком или новым пушем.
- Куда перезапуск: первое вытеснение — снова spot; второе подряд у той же задачи — обычная машина; больше 3 вытеснений за час по всему
  парку — все новые задачи на обычные (предохранитель, CI не стоит). Метка `runs-on` та же — разница только в типе машины, которую
  контроллер создаёт под задачу.
"""
from __future__ import annotations

PODRYAD_NA_OBYCHNUYU = 2
ZA_CHAS_VSE_NA_OBYCHNYE = 3


def poteryannye(zadachi: list[dict], ushedshie_rannery: set[str]) -> list[dict]:
    """zadachi — поле `jobs` ответа GET /repos/{owner}/{repo}/actions/runs/{run_id}/jobs."""
    return [z for z in zadachi
            if z.get("status") == "completed" and z.get("conclusion") == "failure" and z.get("runner_name") in ushedshie_rannery]


def puti_perezapuska(owner: str, repo: str, poteryannye_zadachi: list[dict]) -> list[str]:
    """POST-пути перезапуска КАЖДОЙ потерянной задачи отдельно (`gh run rerun --job <id>`). Повтор всех упавших (`--failed`) не годится: он повторит
    и настоящие красные задачи запуска — за деньги и без пользы. GitHub, насколько известно, повторяет задачу только после конца
    всего запуска — проверить на пробе (план § 6а); отказ «запуск ещё идёт» — повторить вызов, когда запуск кончится."""
    return [f"/repos/{owner}/{repo}/actions/jobs/{z['id']}/rerun" for z in poteryannye_zadachi]


def tip_mashiny(vytesneniy_podryad: int, vytesneniy_za_chas: int) -> str:
    """Приоритет новой машины Azure для перезапуска задачи: "Spot" или "Regular"."""
    if vytesneniy_podryad >= PODRYAD_NA_OBYCHNUYU or vytesneniy_za_chas > ZA_CHAS_VSE_NA_OBYCHNYE:
        return "Regular"
    return "Spot"
