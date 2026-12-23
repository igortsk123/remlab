#!/usr/bin/env python3
"""Z101 Г1 (остаток): автопроверки стенда после трёх проверок А7 и до подписи «тест зелёный» — их зовёт `test_env_update.py`.

  env       имена переменных окружения app стенда ↔ снимок имён прода (`state/g1/prod-env.json`); значения — только у флагов
            (0/1/true/false/on/off/yes/no) и только у имён, не похожих на секрет; расхождение вне списка `g1-isklyucheniya.json` — красный
  shema     база стенда ↔ свежая временная база из `db/init` того же выпуска (таблицы, колонки, типы, NULL, умолчания, индексы)
  brauzer   Playwright по адресу стенда (`playwright.stend.config.ts`): смок-страницы на ПК и 375×667, «нет запросов на чужие хосты»,
            узкий e2e (`e2e/smoke.spec.ts`), не дольше 10 минут; кука личной ссылки — из stend.env, нигде не печатается

  g1_proverki.py imena < env.txt           # KEY=VAL по строке со stdin → JSON имён и флагов (секретов не печатает); для снимка прода:
      ssh <прод> 'docker inspect -f "{{range .Config.Env}}{{println .}}{{end}}" remlab-app | python3 -I <папка кода>/g1_proverki.py imena'
      → в stend/state/g1/prod-env.json (кладёт директор)
Каждая проверка → (ok, текст одной строкой). Нет настройки или снимка — красный «не проверено»: непроверенное не подписываем (Г1).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEKRET_RE = re.compile(r"KEY|TOKEN|SECRET|PASS|PWD|DSN|_URL$|^DATABASE|COOKIE|SALT|PRIVATE|CRED|WEBHOOK|AUTH|SIGN|SESSION", re.I)
FLAG_RE = re.compile(r"^(0|1|true|false|on|off|yes|no)$", re.I)
IMYA_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
SNIMOK_MAKS_S = 30 * 86400
BRAUZER_S = 600
SVERKA_BD = "remlab_g1_sverka"
FAJLY_BRAUZERA = ("playwright.stend.config.ts", "e2e/stend", "e2e/smoke.spec.ts", "e2e/cookies-seen.json")
SQL_SHEMA = ("SELECT 'c|'||table_name||'|'||column_name||'|'||data_type||'|'||is_nullable||'|'||coalesce(column_default,'') FROM "
             "information_schema.columns WHERE table_schema='public' UNION ALL SELECT 'i|'||tablename||'|'||indexname||'|'||indexdef "
             "FROM pg_indexes WHERE schemaname='public' ORDER BY 1")


def imena(tekst: str) -> dict:
    """KEY=VAL → {"imena": [...], "flagi": {имя: значение}}; значение берётся только у флага с несекретным именем"""
    im, fl = set(), {}
    for s in tekst.splitlines():
        k, est, v = s.partition("=")
        if not est or not IMYA_RE.match(k):
            continue
        im.add(k)
        if not SEKRET_RE.search(k) and FLAG_RE.match(v.strip()):
            fl[k] = v.strip().lower()
    return {"imena": sorted(im), "flagi": dict(sorted(fl.items()))}


def _pod(spisok, imya) -> bool:
    return any(re.fullmatch(p, imya) for p in spisok)


def sverit_env(prod: dict, test: dict, iskl: dict) -> tuple[bool, str]:
    tp, tt = set(prod["imena"]), set(test["imena"])
    tolko_p = sorted(x for x in tp - tt if not _pod(iskl.get("tolko_prod", []), x))
    tolko_t = sorted(x for x in tt - tp if not _pod(iskl.get("tolko_test", []), x))
    fp, ft = prod.get("flagi", {}), test.get("flagi", {})
    flagi = sorted(x for x in tp & tt if (x in fp or x in ft) and fp.get(x) != ft.get(x) and not _pod(iskl.get("flag_raznye", []), x))
    chto = []
    if tolko_p:
        chto.append("только на проде: " + ", ".join(tolko_p[:8]))
    if tolko_t:
        chto.append("только на стенде: " + ", ".join(tolko_t[:8]))
    if flagi:
        chto.append("флаги разные: " + ", ".join(f"{x} {fp.get(x, '—')}≠{ft.get(x, '—')}" for x in flagi[:8]))
    if chto:
        return False, "; ".join(chto)
    return True, f"имён {len(tt)}, флагов {len(set(fp) | set(ft))} — совпало (исключения по списку)"


def raznica_shemy(zhivaya: list[str], svezhaya: list[str]) -> tuple[bool, str]:
    z, s = set(zhivaya), set(svezhaya)
    if not s:
        return False, "свежая база из db/init пустая — сверять не с чем"
    lishnee, net = sorted(z - s), sorted(s - z)
    if not lishnee and not net:
        tab = len({x.split("|")[1] for x in s if x.startswith("c|")})
        return True, f"таблиц {tab}, строк схемы {len(s)} — совпало с db/init"
    kratko = lambda xs: ", ".join("|".join(x.split("|")[:3]) for x in xs[:5])     # noqa: E731
    return False, (f"лишнее на стенде {len(lishnee)}: {kratko(lishnee)}; " if lishnee else "") + (f"нет на стенде {len(net)}: {kratko(net)}" if net else "")


class Proverki:
    def __init__(self, env_dir: Path, rel: Path, sh, okr: dict, now=time.time, stend=None):
        self.env_dir, self.rel, self.sh, self.okr, self.now = env_dir, rel, sh, okr, now
        self.stend = stend or str(HERE / "stend.sh")

    def _out(self, r) -> str:
        return (r.stdout or b"").decode(errors="replace") if isinstance(r.stdout, (bytes, type(None))) else r.stdout

    def env_test(self) -> dict:
        r = self.sh([self.stend, "exec", "app", "printenv"], timeout=60)
        if r.returncode:
            raise RuntimeError("env app стенда не прочитан")
        return imena(self._out(r))

    def sverka_env(self_) -> tuple[bool, str]:
        p = self_.env_dir / "state" / "g1" / "prod-env.json"
        try:
            prod = json.loads(p.read_text())
            assert isinstance(prod.get("imena"), list) and isinstance(prod.get("flagi"), dict)
        except (OSError, ValueError, AssertionError):
            return False, "не проверено: нет снимка имён env прода (state/g1/prod-env.json)"
        if self_.now() - p.stat().st_mtime > SNIMOK_MAKS_S:
            return False, "не проверено: снимок имён env прода старше 30 дней — снять заново"
        try:
            iskl = json.loads((self_.rel / "infra" / "test-env" / "g1-isklyucheniya.json").read_text())
        except (OSError, ValueError):
            return False, "не проверено: нет списка исключений g1-isklyucheniya.json в выпуске"
        try:
            return sverit_env(prod, self_.env_test(), iskl)
        except (RuntimeError, OSError, subprocess.SubprocessError) as e:
            return False, f"не проверено: {str(e)[:150]}"

    def psql(self, baza: str, sql: str, timeout=120):
        return self.sh([self.stend, "exec", "db", "psql", "-U", "remlab", "-d", baza, "-v", "ON_ERROR_STOP=1", "-At", "-c", sql], timeout=timeout)

    def shema(self) -> tuple[bool, str]:
        try:
            drop = f"DROP DATABASE IF EXISTS {SVERKA_BD} WITH (FORCE)"
            if self.psql("postgres", drop).returncode or self.psql("postgres", f"CREATE DATABASE {SVERKA_BD}").returncode:
                return False, "не проверено: временная база не создана"
            try:
                psql = f"{self.stend} exec db psql -U remlab -d {SVERKA_BD} -q -v ON_ERROR_STOP=1"
                r = self.sh(["bash", str(self.rel / "tools/apply-db-init.sh")],
                            env={"TEST_ENV_DIR": str(self.env_dir), "PSQL_CMD": psql, "DB_INIT_DIR": str(self.rel / "db/init")}, timeout=300)
                if r.returncode:
                    return False, "не проверено: db/init выпуска не лёг на чистую базу"
                z, s = self.psql("remlab", SQL_SHEMA), self.psql(SVERKA_BD, SQL_SHEMA)
                if z.returncode or s.returncode:
                    return False, "не проверено: схема не прочитана"
                return raznica_shemy(self._out(z).splitlines(), self._out(s).splitlines())
            finally:
                self.psql("postgres", drop)
        except (OSError, subprocess.SubprocessError) as e:
            return False, f"не проверено: {type(e).__name__}"

    def brauzer(self) -> tuple[bool, str]:
        nm = self.okr.get("G1_NODE_MODULES", "")
        pw = Path(nm) / ".bin" / "playwright"
        if not nm or not os.path.isabs(nm) or not pw.exists():
            return False, "не проверено: Playwright не настроен (G1_NODE_MODULES в stend.env)"
        tok = self.okr.get("TEST_ACCESS_TOKEN", "")
        if not tok:
            return False, "не проверено: нет личной ссылки стенда"
        cfg = self.rel / "playwright.stend.config.ts"
        if not cfg.exists():
            return False, "не проверено: в выпуске нет playwright.stend.config.ts"
        link = self.rel / "node_modules"
        if not link.is_symlink():
            link.symlink_to(nm)
        okr = {"STEND_BASE_URL": self.okr.get("TEST_PUBLIC_URL") or "https://192.168.0.44:8443", "STEND_KUKA": tok, "CI": "1"}
        try:
            r = self.sh([str(pw), "test", "-c", str(cfg)], env=okr, timeout=BRAUZER_S, cwd=str(self.rel))
        except subprocess.TimeoutExpired:
            return False, f"браузер дольше {BRAUZER_S // 60} мин"
        except OSError as e:
            return False, f"не проверено: {type(e).__name__}"
        hvost = self._out(r).replace(tok, "***")
        itog = [s.strip() for s in hvost.splitlines() if re.search(r"\b\d+ (passed|failed|flaky|skipped)\b", s)]
        upali = [s.strip() for s in hvost.splitlines() if re.match(r"\s*\d+\) ", s)]
        if r.returncode == 0 and itog and not any("failed" in s or "flaky" in s for s in itog):
            return True, " · ".join(itog)[:200]
        return False, ("; ".join(upali[:4]) or " · ".join(itog) or "Playwright не дал итога")[:300]

    def vse(self) -> dict[str, tuple[bool, str]]:
        return {"g1_env": self.sverka_env(), "g1_shema": self.shema(), "g1_brauzer": self.brauzer()}


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["imena"]:
        d = imena(sys.stdin.read())
        d["at"] = int(time.time())
        print(json.dumps(d, ensure_ascii=False, indent=1))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
