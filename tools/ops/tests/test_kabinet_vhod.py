"""Z120 · страж входа кабинета партнёра и «Админ» — к открытию `/lk*`, `/admin*`, `/api/lk/*`, `/api/admin/*` в `caddy/Caddyfile.rem-lab` (директор 25.12 ❓1).

Caddy пускает эти пути на основное имя целиком, поэтому «без входа — отказ, а не страница» держит ТОЛЬКО приложение. Здесь (без сборки и базы) проверяется код:
  · каждая ручка `app/api/admin/**/route.ts` и `app/api/lk/**/route.ts` в КАЖДОМ своём методе проверяет вход раньше, чем что-либо читает или пишет
    (`isAdminRequest` / `isAdmin` — «Админ», `partnerOfRequest` / `gate` — кабинет); до проверки допустимы только разбор адреса и тела и частота;
  · публичны по устройству только: вход по телефону (`/api/lk/login`, `/login/verify`), вебхук бота кабинета (секрет в заголовке), вход владельца
    по телефону (`/admin/enter`: код в бот или постоянный код, без ключа), выходы (только стирают cookie) — список ниже; новая публичная ручка — только строкой сюда с причиной;
  · страницы `/admin/**` — под каркасом с `requireAdmin()` (без входа 404), страницы кабинета — под каркасом с `requirePartner()` (→ /lk/vhod;
    вне каркаса — только списком VNE_KARKASA с причиной и обязательной проверкой: корень, вход, «Документация API» → /partner/api),
    и сами страницы данных из базы не читают (только оболочка; данные — через ручки выше), так что пропуск каркаса ничего не открывает.
Отказ ручек «вживую» — тесты `tests/unit/lk-admin-partners-db.test.ts` и др.; на стенде — `infra/test-env/stend-papi-zhivaya.sh`.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
APP = ROOT / "app"
STRAZHI = {"admin": ("isAdminRequest(", "isAdmin("), "lk": ("partnerOfRequest(", "gate(")}
PUBLICHNYE = {  # путь ручки → почему без входа
    "api/lk/login/route.ts": "вход по телефону: шлёт код, частота по адресу и номеру",
    "api/lk/login/verify/route.ts": "проверка кода входа: выдаёт cookie, частота по адресу",
    "api/lk/tg/webhook/route.ts": "вебхук бота кабинета: секрет Telegram в заголовке; на основном имени Caddy его не пускает",
    "admin/enter/route.ts": "вход «Админ» по телефону: шлёт код администратору и проверяет его (ADMIN_PHONES), частота по адресу и номеру",
    "admin/exit/route.ts": "выход: только стирает cookie",
    "lk/exit/route.ts": "выход: только стирает cookie",
}
VNE_KARKASA = {  # страница кабинета вне `(kabinet)` → (почему, что обязано стоять в ней до показа)
    "lk/page.tsx": ("корень кабинета: только переадресация — вошёл → /lk/limit, нет → /lk/vhod", "redirect((await partnerSession("),   # partnerSession(true) — остановленный тоже входит (Z134), всё равно проверка входа до показа
    "lk/vhod/page.tsx": ("страница входа: её смотрят как раз без входа", "export default"),
    "lk/dokumentaciya/page.tsx": ("«Документация API» (Z119, 76daa8409): не вошёл — переадресация на открытую /partner/api с тем же текстом; "
                                  "каркас отправил бы программиста партнёра на вход", "if (!partner) redirect(PUBLIC_DOCS_HREF)"),
}
DO_STRAZHA = re.compile(r"await (ctx\.params|params|guard\(req|bodyOf\(req\)|readJson\(req\)|req\.json\(\))")
BAZA = re.compile(r"from \"(drizzle-orm|@/lib/trial/sql|@/lib/db[^\"]*)\"|\bsql`|\brows<")


def ruchki() -> list[Path]:
    return sorted(p for p in APP.glob("**/route.ts") if re.match(r"(api/)?(lk|admin)/", p.relative_to(APP).as_posix()))


def metody(text: str) -> list[tuple[str, str]]:
    """[(метод, тело обработчика)] — от `export async function METHOD` до следующего такого же или конца файла."""
    m = list(re.finditer(r"^export (?:async )?function (GET|HEAD|POST|PUT|PATCH|DELETE)\b", text, re.M))
    return [(x.group(1), text[x.end(): m[i + 1].start() if i + 1 < len(m) else len(text)]) for i, x in enumerate(m)]


def test_spisok_ruchek_ne_pust():
    rel = {p.relative_to(APP).as_posix() for p in ruchki()}
    assert len(rel) >= 25 and "api/admin/partners/route.ts" in rel and "api/lk/keys/route.ts" in rel, sorted(rel)
    assert set(PUBLICHNYE) <= rel, f"публичная ручка из списка пропала — убрать строку: {set(PUBLICHNYE) - rel}"


def test_kazhdyj_metod_proveryaet_vhod_ran_she_dela():
    plohie = []
    for p in ruchki():
        rel = p.relative_to(APP).as_posix()
        if rel in PUBLICHNYE:
            continue
        straz = STRAZHI["admin" if "admin/" in rel else "lk"]
        ms = metody(p.read_text(encoding="utf-8"))
        if not ms:
            plohie.append(f"{rel}: нет обработчиков export async function METHOD")
        for metod, telo in ms:
            pos = [telo.find(s) for s in straz if s in telo]
            if not pos:
                plohie.append(f"{rel} {metod}: нет проверки входа ({' / '.join(straz)})")
                continue
            pered = telo[: min(pos)]
            lishnee = [a for a in re.findall(r"await [\w.]+\(?[^;\n]*", pered) if not DO_STRAZHA.match(a)]
            if lishnee:
                plohie.append(f"{rel} {metod}: до проверки входа — {lishnee[0][:60]}")
    assert not plohie, "\n".join(plohie)


def test_publichnye_ruchki_ne_razroslis():
    for rel in PUBLICHNYE:
        t = (APP / rel).read_text(encoding="utf-8")
        assert not BAZA.search(t), f"{rel}: публичная ручка сама читает базу — проверить, что без входа ничего не отдаёт"
    enter = (APP / "admin/enter/route.ts").read_text(encoding="utf-8")
    assert "verifyAdminCode(" in enter and "requestAdminCode(" in enter and "ownerKeyMatches(" not in enter, "вход «Админ»: только по телефону и коду, ключа владельца нет"
    assert "checkLimits(" in enter and "foreignOrigin(" in enter, "вход «Админ»: частота и проверка Origin"


def test_karkasy_trebuyut_vhoda_a_stranicy_ne_chitayut_bazu():
    assert "requireAdmin()" in (APP / "admin/(kabinet)/layout.tsx").read_text(encoding="utf-8")
    # каркас кабинета обязан звать requirePartner (с аргументом или без: requirePartner(true) — остановленный входит и только читает, Z134)
    assert re.search(r"await requirePartner\(", (APP / "lk/(kabinet)/layout.tsx").read_text(encoding="utf-8")), "каркас кабинета не требует входа: нет await requirePartner("
    stranicy = sorted(APP.glob("admin/**/page.tsx")) + sorted(APP.glob("lk/**/page.tsx"))
    assert len(stranicy) >= 9, stranicy
    for p in stranicy:
        rel = p.relative_to(APP).as_posix()
        t = p.read_text(encoding="utf-8")
        assert not BAZA.search(t), f"{rel}: страница сама читает базу — данные только через ручки с проверкой входа"
        if rel in VNE_KARKASA:
            nado = VNE_KARKASA[rel][1]
            assert nado in t, f"{rel}: вне каркаса ({VNE_KARKASA[rel][0]}), но нет «{nado}»"
            pokaz = t.find("return (")
            assert pokaz == -1 or t.find(nado) < pokaz, f"{rel}: страница показывается раньше «{nado}»"
        elif rel.startswith("lk/"):
            assert rel.startswith("lk/(kabinet)/"), f"{rel}: страница кабинета вне каркаса с requirePartner() — или строкой в VNE_KARKASA с причиной"
    assert {r for r in VNE_KARKASA if (APP / r).exists()} == set(VNE_KARKASA), "страница из VNE_KARKASA пропала — убрать строку"
    docs = (ROOT / "components/partner-docs/ApiDocs.tsx").read_text(encoding="utf-8")
    assert not BAZA.search(docs) and 'PUBLIC_DOCS_HREF = "/partner/api"' in docs, "документация API: без входа — открытый текст без базы"


def test_isadminrequest_vsegda_s_await():
    """Z130 (CI 25.12, c9aeea63f): isAdminRequest стала async (отозванные сессии, дыра 9), а ручки Z134 звали её без await — `!Promise` всегда ложь, ручка пускала всех без входа (200 вместо 404)." 
    Любой вызов — только `await isAdminRequest(`; сам `export const isAdminRequest` и упоминания в комментариях не считаются."""
    plohie = []
    for base in (ROOT / "app", ROOT / "lib", ROOT / "components"):
        for p in sorted(base.glob("**/*.ts*")):
            for n, s in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                kod = s.split("//")[0]
                if re.search(r"(?<!await )(?<![\w.])isAdminRequest\(", kod) and "export const isAdminRequest" not in kod:
                    plohie.append(f"{p.relative_to(ROOT)}:{n}")
    assert not plohie, f"isAdminRequest без await (Promise всегда истинен — вход не проверяется): {plohie}"
