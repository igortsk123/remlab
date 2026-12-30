#!/usr/bin/env python3
"""Z101 Г2: бот выкладки @remlabpush_bot — демон `remlab-vorota-bot` на Hetzner (пользователь remlab-vorota; Docker, sudo и прод ему не даны).
Кодом, без модели. Решение выкладки принимает только он: по нажатию владельца подписывает решение ключом ворот; выкладывает не он, а
исполнитель ворот (`vorota_exec.py`, отдельный пользователь) и приёмщик /try на pakardev (`tools/ops/zhivoy_prinyat.py`).

  • `/start seychas|nochyu` (вход — кнопки /vylozhit_* в ботах проекта) от chat_id владельца в личном чате → сообщение «что уйдёт»
    (Z172-n2, простыми словами): «На тесте N изменений, на основном сайте их ещё нет» + список (названия задач Z из реестра, если путь
    `zadachi` есть в конфиге, иначе заголовки коммитов без технических префиксов), «Проверки пройдены / не пройдены», «Обновление базы:
    есть / нет» (по файлам db/init между продом и кандидатом); версия и digest — одной строкой внизу. /try — снимок и его отличия, время
    зелёного теста /try. Кнопки «Выложить сейчас|ночью» / «Отмена» (+ «Открыть тест», если в конфиге есть `test_url`).
    Предлагается только то, у чего есть запись «тест зелёный» с подписью ключа стенда (`zelenyj.py`); часть без новой версии — «без изменений».
    Сайт — только выпуск, который СТРОГО НОВЕЕ действующего на проде по порядку коммитов main (GitHub compare: status ahead); прод уже на
    этой версии, версия старше или ветки разошлись — не предлагается («нового нет»). Порядок не проверить — не предлагается, владельцу «не смог проверить».
    Кнопка одобряет ТОЛЬКО показанный digest: если после показа на тесте появилась другая версия (или прод сдвинулся), «Да» ничего не
    подписывает — «показ устарел», тут же новый показ.
  • Нажатие: только от chat_id владельца в его личном чате, на то самое сообщение (message_id), с nonce предложения, не позже 30 минут;
    предложение гасится один раз и атомарно (rename), включая «Отмена». Чужой id — игнор и строка в журнале.
    «Да» → записи теста проверяются заново (подпись и байты те же, что показаны) → решения с подписью ключом ворот:
      сайт — `resheniya/sajt/<nonce>.json` (+ .sig, пространство remlab-vyklad) для исполнителя ворот;
      /try — `resheniya/zhivoy/<nonce>.json` (+ .sig, вид Г5 `zhivoy_set --podpis`), «ночью» — в `resheniya/zhivoy-noch/`, в 02:00 МСК
      шаг `noch` переносит его в `zhivoy/`; новое согласие /try гасит прежнее ночное.
  • Уведомления исполнителя ворот и приёмщика (`uvedomleniya/*.json`) — владельцу в этом боте.
  • Токен — из файла (0400/0600, не ссылка), в журнал, ошибки и вывод не попадает. На старте — `getWebhookInfo`: чужой webhook → отказ.

  vorota_bot.py          # демон (длинный опрос getUpdates)
  vorota_bot.py noch     # 02:00 МСК: ночные решения /try → в выдачу приёмщику
  vorota_bot.py proba    # конфиг, ключи, кандидаты — без Telegram и без записи
Конфиг — один закреплённый файл KONFIG (root, на запись только владельцу; путей из аргументов не берёт)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import stat
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "test-env"))
import zelenyj as ZL  # noqa: E402

KONFIG = "/etc/remlab-vorota/bot.json"
NS_SAJT = "remlab-vyklad"
NS_ZHIVOY = "remlab-zhivoy"        # = zhivoy_set.NS_PODPISI
PODPISANT = "remlab-vorota"        # principal ключа ворот в allowed_signers исполнителя и приёмщика
SROK_KNOPKI = 30 * 60
POLYA_SAJT = ("deystvie", "rezhim", "sha", "digest", "image", "db_init_sha256", "zapis_sha256", "nonce", "srok", "chat_id", "at")
REZHIMY = {"seychas": "сейчас", "nochyu": "ночью в 02:00 МСК"}
MSK = ZoneInfo("Europe/Moscow")
KLYUCHI = ("token_fajl", "klyuch", "stend_allowed_signers", "sostoyanie", "github")
SHA40 = re.compile(r"[0-9a-f]{40}")
Z_RE = re.compile(r"\bZ(\d{1,4})(?:-n\d+)?\b")
Z_NACHALO = re.compile(r"^Z\d{1,4}(?:-n\d+)?(?![\w-])(?:\s*\([^)]*\))?\s*(?:шаг\s*\d+)?\s*[:—–-]?\s*")
T_NACHALO = re.compile(r"^T-\d{8}[\w-]*\s*[:—–-]?\s*")
PREFIKS = re.compile(r"^(?:feat|fix|chore|docs|test|tests|refactor|ci|build|perf|style|revert)(?:\([^)]*\))?!?:\s*", re.I)
SKOBKI_TG = re.compile(r"\s*\((?:[^()]*\b)?TG\b[^()]*\)")
DLINA_STROKI = 110
MAKS_PUNKTOV = 12
FAJLOV_V_SRAVNENII = 300          # GitHub compare отдаёт не больше 300 файлов и 250 коммитов
KANDIDATOV_SRAVNIT = 5


def mnogo(n: int) -> str:
    """«1 изменение», «2 изменения», «5 изменений»"""
    if n % 10 == 1 and n % 100 != 11:
        return "изменение"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return "изменения"
    return "изменений"


def korotko(t: str) -> str:
    t = re.sub(r"\s+", " ", t.replace("`", "")).strip()
    if len(t) > DLINA_STROKI:
        t = t[:DLINA_STROKI].rsplit(" ", 1)[0].rstrip(" ,;:—-") + "…"
    return t


def zagolovok_kommita(pervaya: str) -> str:
    """первая строка коммита без технических префиксов ([роль], T-…, Z…-n…:, feat:) и хвоста «(TG …)»; пусто — нечего показать"""
    t = pervaya.strip()
    for _ in range(3):
        t = re.sub(r"^\[[^\]]*\]\s*", "", t)
        t = T_NACHALO.sub("", t)
        t = Z_NACHALO.sub("", t)
        t = PREFIKS.sub("", t)
    t = korotko(SKOBKI_TG.sub("", t))
    return t[:1].upper() + t[1:] if t else ""


def reestr_zadach(put: str) -> dict:
    """реестр задач (tsv: Z-номер, раздел, название, …) → {«Z87»: название}; нет файла — пусто (показываем заголовки коммитов)"""
    if not put:
        return {}
    try:
        tekst = Path(put).read_text(encoding="utf-8")
    except OSError:
        return {}
    out = {}
    for ln in tekst.splitlines():
        c = ln.split("\t")
        if len(c) > 2 and re.fullmatch(r"Z\d{1,4}", c[0]) and c[2].strip():
            out[c[0]] = korotko(SKOBKI_TG.sub("", c[2]))
    return out


def github_sravnit(repo: str):
    """→ функция (base, head) → ответ GitHub compare; без токена (репозиторий открытый)"""
    def sravnit(base: str, head: str) -> dict:
        if not (SHA40.fullmatch(base or "") and SHA40.fullmatch(head or "")):
            raise Sboj("версия — не 40 hex")
        req = urllib.request.Request(f"https://api.github.com/repos/{repo}/compare/{base}...{head}",
                                     headers={"Accept": "application/vnd.github+json", "User-Agent": "remlab-vorota-bot"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            raise Sboj(f"GitHub compare: HTTP {e.code}") from None
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise Sboj(f"GitHub compare: {type(e).__name__}") from None
    return sravnit


class Sboj(Exception):
    pass


def kanon(d: dict) -> bytes:
    return (json.dumps(d, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def noch_posle(now: float) -> int:
    """ближайшие 02:00 по Москве после now (unix)"""
    t = datetime.fromtimestamp(now, MSK)
    n = t.replace(hour=2, minute=0, second=0, microsecond=0)
    if n <= t:
        n += timedelta(days=1)
    return int(n.timestamp())


def fajl_zakryt(p: str, chto: str, rezhim_maks: int) -> bytes:
    try:
        s = os.lstat(p)
    except FileNotFoundError:
        raise Sboj(f"{chto} нет: {p}") from None
    if stat.S_ISLNK(s.st_mode) or not stat.S_ISREG(s.st_mode):
        raise Sboj(f"{chto} — не обычный файл: {p}")
    if s.st_mode & 0o777 & ~rezhim_maks:
        raise Sboj(f"{chto}: права {oct(s.st_mode & 0o777)} шире {oct(rezhim_maks)}: {p}")
    return Path(p).read_bytes()


def konfig_chitat(put: str) -> dict:
    try:
        k = json.loads(fajl_zakryt(put, "конфиг бота", 0o644))
    except ValueError:
        raise Sboj("конфиг бота — не JSON") from None
    net = [x for x in KLYUCHI if not isinstance(k.get(x), str) or (x != "github" and not os.path.isabs(k[x]))]
    if net or type(k.get("chat_id")) is not int:
        raise Sboj("в конфиге бота нет: " + ", ".join(net + ([] if type(k.get("chat_id")) is int else ["chat_id (число)"])))
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", k["github"]):
        raise Sboj("github — «владелец/репо»")
    if "zadachi" in k and not (isinstance(k["zadachi"], str) and (k["zadachi"] == "" or os.path.isabs(k["zadachi"]))):
        raise Sboj("zadachi — абсолютный путь к реестру задач (или пусто)")
    g, t = k.get("gruppa_chat_id"), k.get("gruppa_tema")
    if (g is None) != (t is None) or (g is not None and not (type(g) is int and g < 0 and type(t) is int and t > 0)):
        raise Sboj("gruppa_chat_id (число меньше 0) и gruppa_tema (число больше 0) — только вместе")
    if "test_url" in k and not (isinstance(k["test_url"], str) and (k["test_url"] == "" or re.fullmatch(r"https?://\S+", k["test_url"]))):
        raise Sboj("test_url — адрес теста https://… (или пусто)")
    return k


class Api:
    """Bot API через urllib. Токен живёт только здесь: в исключениях — имя метода и код, не адрес."""

    def __init__(self, token: str, otkryt=urllib.request.urlopen):
        if not re.fullmatch(r"\d+:[A-Za-z0-9_-]{20,}", token):
            raise Sboj("токен бота не похож на токен (значение не печатаю)")
        self._url = "https://api.telegram.org/bot" + token + "/"
        self._otkryt = otkryt

    def __call__(self, metod: str, **par):
        req = urllib.request.Request(self._url + metod, data=json.dumps(par).encode(), headers={"Content-Type": "application/json"})
        try:
            with self._otkryt(req, timeout=par.get("timeout", 0) + 30) as r:
                otvet = json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            raise Sboj(f"Telegram {metod}: HTTP {e.code}") from None
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise Sboj(f"Telegram {metod}: {type(e).__name__}") from None
        if not otvet.get("ok"):
            raise Sboj(f"Telegram {metod}: {str(otvet.get('description'))[:120]}")
        return otvet.get("result")


class Bot:
    def __init__(self, k: dict, api, now=time.time, sravnit=None):
        self.k, self.api, self.now = k, api, now
        self.sravnit = sravnit or github_sravnit(k["github"])
        self._sravn = {}                                  # (прод, кандидат) → ответ compare: пара коммитов не меняется, кэш вечный
        self.S = Path(k["sostoyanie"])
        self.vladelec = k["chat_id"]
        self.gruppa, self.tema = k.get("gruppa_chat_id"), k.get("gruppa_tema")      # тема «Выкладка» группы; нет — только личный чат владельца

    # --- служебное ---
    def zhurnal(self, tekst: str):
        with open(self.S / "zhurnal.log", "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(self.now()))} {tekst}\n")

    def zapisat(self, p: Path, b: bytes):
        p.parent.mkdir(parents=True, exist_ok=True)
        t = p.with_name(p.name + ".tmp")
        t.write_bytes(b)
        os.replace(t, p)

    def podpis_v_pamyati(self, d: dict, ns: str, papka: Path) -> tuple:
        """З7 (приёмка r5, круг 2): подписать, ничего не записывая — запись обоих решений потом, одним шагом `zapisat_resheniya`"""
        dannye = kanon(d)
        return papka / f"{d['nonce']}.json", dannye, ZL.podpis_bajtov(dannye, Path(self.k["klyuch"]), ns)

    def zapisat_resheniya(self, plan: list):
        """plan: [(путь решения, байты, подпись, [(доп. файл, байты)], после записи — функция или None)]. Сбой на любом шаге — уже
        записанные решения этого нажатия гасятся (`ispolzovano/annulirovano-…`), как погашенное ночное: «Не принято» = не действует ничего"""
        zapisano = []
        try:
            for p, dannye, sig, dop, posle in plan:
                self.zapisat(p.with_name(p.name + ".sig"), sig)       # подпись раньше решения: решение без подписи не примут
                zapisano.append(p)
                self.zapisat(p, dannye)
                for f, b in dop:
                    self.zapisat(f, b)
                if posle:
                    posle()
        except BaseException:
            for p in zapisano:
                for x in (p, p.with_name(p.name + ".sig")):
                    try:
                        if x.exists():
                            os.replace(x, self.S / "ispolzovano" / ("annulirovano-" + x.name))
                    except OSError:
                        pass
                self.zhurnal(f"решение {p.parent.name}/{p.stem} погашено: запись второго решения не прошла")
            raise

    # --- что предлагать ---
    def dejstvuyushchij(self) -> dict:
        """действующий релиз сайта — пишет исполнитель ворот (`vypuski/sajt.json`), иначе — последнее согласие бота"""
        for p in (self.S / "vypuski" / "sajt.json", self.S / "vypuski" / "sajt-soglasie.json"):
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
        return {}

    def sravnenie(self, base: str, head: str) -> dict:
        """GitHub compare base...head (с кэшем): status ahead — head строго впереди base по порядку коммитов main"""
        kl = (base, head)
        if kl not in self._sravn:
            d = self.sravnit(base, head)
            if not isinstance(d, dict) or d.get("status") not in ("ahead", "behind", "identical", "diverged"):
                raise Sboj("GitHub compare: непонятный ответ о порядке версий")
            if len(self._sravn) > 200:
                self._sravn.clear()
            self._sravn[kl] = d
        return self._sravn[kl]

    def tekushchaya_versiya(self):
        """версия прода (40 hex) или None, если её нет/не похожа на версию — тогда порядок сверить не с чем"""
        tek = self.dejstvuyushchij().get("sha")
        return tek if isinstance(tek, str) and SHA40.fullmatch(tek) else None

    def kandidat_sajt(self):
        """→ (запись, байты) «тест зелёный» с верной подписью стенда, СТРОГО НОВЕЕ версии на проде по порядку коммитов main (самый далёкий
        впереди; при равных — позже по времени теста); иначе None. Прод неизвестен — самый свежий по времени теста (как раньше).
        Прод уже на этой версии, версия старше или ветки разошлись — не кандидат. Порядок не проверить — Sboj (молча «нового нет» нельзя)."""
        tek = self.tekushchaya_versiya()
        godnye = []
        for p in sorted((self.S / "vhod" / "zelenyj").glob("*.json")):
            try:
                b = p.read_bytes()
                digest = "sha256:" + p.stem
                d = ZL.proverit(b, Path(str(p) + ".sig").read_bytes(), Path(self.k["stend_allowed_signers"]), digest)
            except (ZL.Otkaz, OSError):
                continue
            if d["sha"] != self.dejstvuyushchij().get("sha"):
                godnye.append((d, b))
        godnye.sort(key=lambda x: x[0]["at"], reverse=True)
        if tek is None:
            return godnye[0] if godnye else None
        luchshij, oshibka, proverili = None, None, 0
        for d, b in godnye[:KANDIDATOV_SRAVNIT]:
            try:
                c = self.sravnenie(tek, d["sha"])
            except Sboj as e:
                oshibka = str(e)
                self.zhurnal(f"порядок версий {tek[:12]}…{d['sha'][:12]}: {e}")
                continue
            proverili += 1
            if c["status"] != "ahead":
                continue
            vperedi = c.get("ahead_by") if isinstance(c.get("ahead_by"), int) else len(c.get("commits") or [])
            if luchshij is None or (vperedi, d["at"]) > (luchshij[2], luchshij[0]["at"]):
                luchshij = (d, b, vperedi)
        if luchshij is None and oshibka and not proverili:
            raise Sboj("не смог проверить порядок версий на GitHub: " + oshibka)
        return luchshij and luchshij[:2]

    def kandidat_try(self):
        tek = {}
        try:
            tek = json.loads((self.S / "vypuski" / "try-soglasie.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        luchshij = None
        for p in sorted((self.S / "vhod" / "try").glob("*.json")):
            try:
                b = p.read_bytes()
                d = ZL.proverit_try(b, Path(str(p) + ".sig").read_bytes(), Path(self.k["stend_allowed_signers"]), p.stem)
            except (ZL.Otkaz, OSError):
                continue
            if d["sha_snimka"] != tek.get("sha_snimka") and (luchshij is None or d["at"] > luchshij[0]["at"]):
                luchshij = (d, b)
        return luchshij

    def izmeneniya(self, prev: str, sha: str) -> dict:
        """что изменилось между продом и кандидатом, простыми словами: {«elementy»: [строки], «baza»: True|False|None, «obrezano»: bool}.
        Задача Z из реестра — её название (по одной строке на задачу); коммит без Z — заголовок без технических префиксов; merge — нет."""
        c = self.sravnenie(prev, sha)
        reestr = reestr_zadach(self.k.get("zadachi") or "")
        elementy, videli = [], set()
        kommity = c.get("commits") if isinstance(c.get("commits"), list) else []
        for kom in kommity:
            msg = str(((kom or {}).get("commit") or {}).get("message") or "").strip()
            pervaya = msg.splitlines()[0] if msg else ""
            if not pervaya or pervaya.startswith("Merge "):
                continue
            m = Z_RE.search(pervaya)
            if m and f"Z{m.group(1)}" in reestr:
                kl, tekst = f"Z{m.group(1)}", reestr[f"Z{m.group(1)}"]
            else:
                kl = tekst = zagolovok_kommita(pervaya)
            if tekst and kl not in videli:
                videli.add(kl)
                elementy.append(tekst)
        fajly = c.get("files")
        if not isinstance(fajly, list):
            baza = None
        elif any(str((f or {}).get("filename") or "").startswith("db/init/") for f in fajly):
            baza = True
        else:
            baza = None if len(fajly) >= FAJLOV_V_SRAVNENII else False
        vperedi = c.get("ahead_by") if isinstance(c.get("ahead_by"), int) else len(kommity)
        return {"elementy": elementy, "baza": baza, "obrezano": vperedi > len(kommity)}

    @staticmethod
    def proverki_stroka(d: dict) -> str:
        pr = d.get("proverki") if isinstance(d.get("proverki"), dict) else {}
        plohie = [k for k, v in pr.items() if not (isinstance(v, dict) and v.get("ok") is True)]
        if plohie or not pr:
            return "❗ Проверки не пройдены: " + (", ".join(plohie) or "записи о них нет")
        return f"Проверки пройдены ({len(pr)} из {len(pr)}), тест зелёный: {d['at']}"

    def tekst_predlozheniya(self, rezhim, sajt, tr) -> str:
        s = []
        prev = self.tekushchaya_versiya()
        if sajt:
            d = sajt[0]
            izm = None
            if prev:
                try:
                    izm = self.izmeneniya(prev, d["sha"])
                except Sboj as e:
                    self.zhurnal(f"что изменилось {prev[:12]}…{d['sha'][:12]}: {e}")
            el = izm["elementy"] if izm else []
            if el:
                s += [f"На тесте {len(el)} {mnogo(len(el))}, на основном сайте их ещё нет.", ""]
                s += ["• " + x for x in el[:MAKS_PUNKTOV]]
                if len(el) > MAKS_PUNKTOV:
                    s.append(f"• и ещё {len(el) - MAKS_PUNKTOV}")
                if izm["obrezano"]:
                    s.append("• и другие изменения (GitHub показал не все)")
            else:
                s.append("На тесте есть новая версия сайта, на основном сайте её ещё нет.")
                s.append("Что именно изменилось, определить не удалось." if not izm else "Названий изменений в этом выпуске нет.")
            s += ["", self.proverki_stroka(d)]
            baza = izm["baza"] if izm else None
            s.append("Обновление базы: " + ("есть" if baza is True else "нет" if baza is False else "не удалось определить"))
        else:
            s.append("Сайт: без изменений")
        s.append("")
        if tr:
            d = tr[0]
            m = d["menyayu"]
            s += [f"/try: снимок {os.path.basename(d['snap'])} (sha256 {d['sha_snimka'][:12]}…), воркер {d['sha_vorkera'][:12]}",
                  f"отличий {len(m)}: " + (", ".join(m[:10]) + (f" и ещё {len(m) - 10}" if len(m) > 10 else "") if m else "—"),
                  f"тест /try зелёный: {d['at']}"]
        else:
            s.append("/try: без изменений")
        s += ["", f"Выкладка: {REZHIMY[rezhim]}. Кнопка действует 30 минут."]
        if sajt:
            s += ["", f"версия {sajt[0]['sha'][:12]} · digest {sajt[0]['digest'][7:19]}" + (f" · на сайте сейчас {prev[:12]}" if prev else "")]
        return "\n".join(s)[:3900]

    # --- Telegram ---
    def vladelec_lichno(self, frm: dict, chat: dict) -> bool:
        return frm.get("id") == self.vladelec and chat.get("id") == self.vladelec and chat.get("type") == "private"

    def mesto(self, frm: dict, m: dict) -> dict | None:
        """Куда отвечать, если это сам владелец: личный чат или его тема «Выкладка» в группе (Z101-knopka, TG 1255). Чужой человек, чужая
        группа или другая тема — None. Для группы нужны оба: id группы и номер темы из конфига."""
        chat = m.get("chat") or {}
        if self.vladelec_lichno(frm, chat):
            return {"chat_id": self.vladelec}
        if (frm.get("id") == self.vladelec and self.gruppa is not None and chat.get("id") == self.gruppa
                and chat.get("type") in ("group", "supergroup") and m.get("message_thread_id") == self.tema):
            return {"chat_id": self.gruppa, "message_thread_id": self.tema}
        return None

    def kuda_obshchee(self) -> dict:
        """уведомления без запроса владельца (итог выкладки, тревога): в тему «Выкладка», если она задана"""
        return {"chat_id": self.gruppa, "message_thread_id": self.tema} if self.gruppa is not None else {"chat_id": self.vladelec}

    def soobshchenie(self, m: dict):
        kuda = self.mesto(m.get("from") or {}, m)
        if not kuda:
            self.zhurnal(f"чужое сообщение: from {(m.get('from') or {}).get('id')} chat {(m.get('chat') or {}).get('id')} — игнор")
            return
        t = (m.get("text") or "").strip()
        mm = re.fullmatch(r"/start (seychas|nochyu)|/vylozhit_(seychas|nochyu)(?:@\w+)?", t)
        if not mm:
            if "message_thread_id" in kuda:      # в группе — кнопка «Выкладка»: две кнопки, нажатие показывает, что уйдёт (потом «Да»)
                self.api("sendMessage", text="Выкладка. Что выложить?", **kuda, reply_markup={"inline_keyboard": [[
                    {"text": "Выложить сейчас", "callback_data": "vy:seychas"}, {"text": "Выложить ночью (02:00 МСК)", "callback_data": "vy:nochyu"}]]})
                return
            self.api("sendMessage", **kuda, text="Бот выкладки. Выложить: /vylozhit_seychas — сейчас, /vylozhit_nochyu — ночью в 02:00 МСК.")
            return
        self.predlozhit(mm.group(1) or mm.group(2), kuda)

    def predlozhit(self, rezhim: str, kuda: dict | None = None):
        kuda = kuda or {"chat_id": self.vladelec}
        try:
            sajt, tr = self.kandidat_sajt(), self.kandidat_try()
        except Sboj as e:
            self.zhurnal(f"предложение не собрано: {e}")
            self.api("sendMessage", **kuda,
                     text="Не смог проверить, что на тесте новее основного сайта (GitHub не ответил). Ничего не выложено — попробуйте позже.")
            return
        if not sajt and not tr:
            self.api("sendMessage", **kuda,
                     text="Выкладывать нечего: нового нет — на тесте нет версии новее основного сайта с зелёным тестом (ни сайта, ни /try).")
            return
        nonce = secrets.token_hex(16)
        ryad = [[{"text": "Выложить сейчас" if rezhim == "seychas" else "Выложить ночью (02:00 МСК)", "callback_data": "da:" + nonce},
                 {"text": "Отмена", "callback_data": "net:" + nonce}]]
        tekst = self.tekst_predlozheniya(rezhim, sajt, tr)
        url = self.k.get("test_url")
        try:
            r = self.api("sendMessage", **kuda, text=tekst,
                         reply_markup={"inline_keyboard": ryad + ([[{"text": "Открыть тест", "url": url}]] if url else [])})
        except Sboj:
            if not url:
                raise
            self.zhurnal("Telegram не принял кнопку «Открыть тест» — шлю без неё")      # адрес стенда может быть закрытым — кнопки это не отменяет
            r = self.api("sendMessage", **kuda, text=tekst + f"\nТест: {url}", reply_markup={"inline_keyboard": ryad})
        pr = {"nonce": nonce, "message_id": r["message_id"], "chat": kuda["chat_id"], "rezhim": rezhim, "srok": int(self.now()) + SROK_KNOPKI,
              "prev": self.dejstvuyushchij().get("sha"),
              "sajt": sajt and {"zapis": sajt[0], "sha256": sha256(sajt[1])}, "try": tr and {"zapis": tr[0], "sha256": sha256(tr[1])}}
        self.zapisat(self.S / "predlozheniya" / f"{nonce}.json", kanon(pr))
        self.zhurnal(f"предложение {nonce} ({rezhim}): сайт {sajt[0]['sha'][:12] if sajt else '—'}, /try {tr[0]['sha_snimka'][:12] if tr else '—'}")

    def knopka(self, cq: dict):
        m = cq.get("message") or {}
        kuda = self.mesto(cq.get("from") or {}, m)
        if not kuda:
            self.zhurnal(f"чужое нажатие: from {(cq.get('from') or {}).get('id')} — игнор")
            return
        vy = re.fullmatch(r"vy:(seychas|nochyu)", str(cq.get("data")))
        if vy:      # кнопка «Выкладка» в теме: ничего не подписывает — показывает, что уйдёт, с кнопками «Да»/«Отмена»
            self.api("answerCallbackQuery", callback_query_id=cq["id"], text="Смотрю, что можно выложить")
            return self.predlozhit(vy.group(1), kuda)
        mm = re.fullmatch(r"(da|net):([0-9a-f]{32})", str(cq.get("data")))
        if not mm:
            self.zhurnal("нажатие без нашего nonce — игнор")
            return
        da, nonce = mm.group(1) == "da", mm.group(2)
        isp = self.S / "ispolzovano" / f"{nonce}.json"
        isp.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.rename(self.S / "predlozheniya" / f"{nonce}.json", isp)          # гасится один раз, атомарно, и «Да», и «Отмена»
        except FileNotFoundError:
            self.api("answerCallbackQuery", callback_query_id=cq["id"], text="Это предложение уже обработано")
            self.zhurnal(f"повторное нажатие {nonce} — отклонено")
            return
        pr = json.loads(isp.read_text(encoding="utf-8"))

        def otvet(itog: str, kratko: str):
            self.api("answerCallbackQuery", callback_query_id=cq["id"], text=kratko)
            self.api("editMessageText", chat_id=kuda["chat_id"], message_id=m.get("message_id"), text=(m.get("text") or "") + "\n\n" + itog)
            self.zhurnal(f"нажатие {nonce}: {kratko}")

        if pr["message_id"] != m.get("message_id") or pr.get("chat", self.vladelec) != kuda["chat_id"]:
            return otvet("❗ Кнопка не от этого сообщения — не принято.", "не принято: не то сообщение")
        if self.now() > pr["srok"]:
            return otvet("⌛ Срок кнопки истёк — нажмите /vylozhit_seychas или /vylozhit_nochyu снова.", "срок истёк")
        if not da:
            return otvet("❌ Отменено.", "отменено")
        try:
            ustarelo = self.ustarel(pr)
        except Sboj as e:
            return otvet(f"❗ Не принято: не смог проверить, что показ ещё актуален ({e}). Нажмите /vylozhit_{pr['rezhim']} снова.", "не принято")
        if ustarelo:
            otvet(f"⌛ Показ устарел: {ustarelo} Ничего не выложено — ниже новый показ.", "показ устарел")
            self.predlozhit(pr["rezhim"], kuda)
            return
        try:
            itog = self.prinyat(pr)
        except (ZL.Otkaz, Sboj, OSError) as e:
            return otvet(f"❗ Не принято: {e}", "не принято")
        return otvet("✅ " + itog, "принято")

    def ustarel(self, pr: dict):
        """показ устарел, если после него на тесте появилась ДРУГАЯ версия (или прод сдвинулся): → причина или None.
        Не найденная/подпорченная запись показанного — не «устарел»: это ловит `prinyat` («Не принято: …»)"""
        if pr["sajt"]:
            if "prev" in pr and pr["prev"] != self.dejstvuyushchij().get("sha"):
                return "основной сайт уже обновили."
            sejchas = self.kandidat_sajt()
            pokazan = pr["sajt"]["zapis"]
            if sejchas and sejchas[0]["digest"] != pokazan["digest"]:
                return "на тесте уже другая версия сайта."
            if not sejchas and pokazan["sha"] == self.dejstvuyushchij().get("sha"):
                return "эта версия уже на основном сайте."
        if pr["try"]:
            sejchas = self.kandidat_try()
            if sejchas and sejchas[0]["sha_snimka"] != pr["try"]["zapis"]["sha_snimka"]:
                return "на тесте уже другой снимок /try."
        return None

    def prinyat(self, pr: dict) -> str:
        now = int(self.now())
        srok = now + 3600 if pr["rezhim"] == "seychas" else noch_posle(now) + 3600
        chto = []
        if pr["sajt"]:                                  # С3 (приёмка r5): сперва ОБЕ записи теста, потом подписи — «Не принято» = ничего не подписано
            z = pr["sajt"]["zapis"]
            p = self.S / "vhod" / "zelenyj" / (z["digest"][7:] + ".json")
            b = p.read_bytes()
            ZL.proverit(b, Path(str(p) + ".sig").read_bytes(), Path(self.k["stend_allowed_signers"]), z["digest"], z["sha"])
            if sha256(b) != pr["sajt"]["sha256"]:
                raise Sboj("запись теста сайта изменилась после показа")
        if pr["try"]:
            z = pr["try"]["zapis"]
            p = self.S / "vhod" / "try" / (z["sha_snimka"] + ".json")
            b = p.read_bytes()
            ZL.proverit_try(b, Path(str(p) + ".sig").read_bytes(), Path(self.k["stend_allowed_signers"]), z["sha_snimka"], z["sha_vorkera"])
            if sha256(b) != pr["try"]["sha256"]:
                raise Sboj("запись теста /try изменилась после показа")
        plan = []                                       # З7: сперва ОБЕ подписи в памяти, потом запись; сбой второй — первую гасим
        if pr["sajt"]:
            z = pr["sajt"]["zapis"]
            d = {"deystvie": "vyklad", "rezhim": pr["rezhim"], "sha": z["sha"], "digest": z["digest"], "image": z["image"],
                 "db_init_sha256": z["db_init_sha256"], "zapis_sha256": pr["sajt"]["sha256"], "nonce": pr["nonce"], "srok": srok,
                 "chat_id": self.vladelec, "at": now}
            plan.append((*self.podpis_v_pamyati(d, NS_SAJT, self.S / "resheniya" / "sajt"),
                         [(self.S / "vypuski" / "sajt-soglasie.json", kanon({"sha": z["sha"], "digest": z["digest"], "nonce": pr["nonce"], "at": now}))], None))
            chto.append(f"сайт {z['sha'][:12]}")
        if pr["try"]:
            z = pr["try"]["zapis"]
            noch = self.S / "resheniya" / "zhivoy-noch"
            prezhnie = sorted(noch.glob("*.json")) if noch.is_dir() else []

            def pogasit_nochnye():                      # новое согласие гасит прежнее ночное — после того, как новое записано
                for st in prezhnie:
                    for x in (st, Path(str(st) + ".sig")):
                        if x.exists():
                            os.replace(x, self.S / "ispolzovano" / ("annulirovano-" + x.name))
                    self.zhurnal(f"ночное решение /try {st.stem} погашено новым согласием")
            d = {"deystvie": "vkl", "sha_snimka": z["sha_snimka"], "sha_vorkera": z["sha_vorkera"], "nonce": pr["nonce"],
                 "srok": srok, "chat_id": self.vladelec}
            plan.append((*self.podpis_v_pamyati(d, NS_ZHIVOY, self.S / "resheniya" / ("zhivoy" if pr["rezhim"] == "seychas" else "zhivoy-noch")),
                         [(self.S / "vypuski" / "try-soglasie.json", kanon({"sha_snimka": z["sha_snimka"], "nonce": pr["nonce"], "at": now}))],
                         pogasit_nochnye))
            chto.append(f"/try {os.path.basename(z['snap'])}")
        (self.S / "ispolzovano").mkdir(parents=True, exist_ok=True)
        self.zapisat_resheniya(plan)
        return ("Принято: " + " и ".join(chto) + (" — выкладываю сейчас." if pr["rezhim"] == "seychas"
                                                   else " — выложу ночью в 02:00 МСК именно эту версию."))

    def uvedomit(self):
        """уведомления исполнителя ворот и приёмщика → владельцу; отправленные — в список (файлы не наши — не удаляем)"""
        papka = self.S / "uvedomleniya"
        spisok = self.S / "uvedomleniya-otpravleno.txt"
        byli = set(spisok.read_text(encoding="utf-8").split()) if spisok.exists() else set()
        for p in sorted(papka.glob("*.json")) if papka.is_dir() else []:
            if p.name in byli:
                continue
            try:
                tekst = str(json.loads(p.read_text(encoding="utf-8"))["tekst"])[:3500]
            except (ValueError, KeyError, OSError):
                tekst = f"❗ уведомление {p.name} не читается"
            self.api("sendMessage", **self.kuda_obshchee(), text=tekst)
            with open(spisok, "a", encoding="utf-8") as f:
                f.write(p.name + "\n")

    def obnovlenie(self, u: dict):
        if "callback_query" in u:
            self.knopka(u["callback_query"])
        elif "message" in u:
            self.soobshchenie(u["message"])

    def start(self):
        w = self.api("getWebhookInfo")
        if w.get("url"):
            self.zhurnal("у бота стоит webhook — обновления уходят чужому получателю; не запускаюсь")
            raise Sboj("у бота стоит чужой webhook — не запускаюсь (снять: deleteWebhook, перевыпустить токен)")

    def krug(self):
        """один круг длинного опроса"""
        off_p = self.S / "offset"
        off = int(off_p.read_text()) if off_p.exists() else 0
        for u in self.api("getUpdates", offset=off, timeout=50, allowed_updates=["message", "callback_query"]) or []:
            try:
                self.obnovlenie(u)
            except Sboj as e:
                self.zhurnal(f"сбой обработки: {e}")
            self.zapisat(off_p, str(u["update_id"] + 1).encode())
        self.uvedomit()


def noch(k: dict, now=time.time) -> list:
    """02:00 МСК: ночные решения /try → в выдачу приёмщику (`resheniya/zhivoy/`); просроченные не переносим"""
    S = Path(k["sostoyanie"])
    out = []
    for p in sorted((S / "resheniya" / "zhivoy-noch").glob("*.json")):
        try:
            if json.loads(p.read_bytes())["srok"] < now():
                continue
        except (ValueError, KeyError, OSError):
            continue
        cel = S / "resheniya" / "zhivoy" / p.name
        cel.parent.mkdir(parents=True, exist_ok=True)
        os.replace(str(p) + ".sig", str(cel) + ".sig")
        os.replace(p, cel)
        out.append(p.stem)
    return out


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        k = konfig_chitat(KONFIG)
        if argv[:1] == ["noch"]:
            print("ночные решения /try переданы: %s" % (", ".join(noch(k)) or "нет"))
            return 0
        fajl_zakryt(k["klyuch"], "ключ ворот", 0o600)
        tok = fajl_zakryt(k["token_fajl"], "токен бота", 0o600).decode().strip()
        bot = Bot(k, Api(tok))
        del tok
        if argv[:1] == ["proba"]:
            s, t = bot.kandidat_sajt(), bot.kandidat_try()
            print("конфиг и ключи на месте; кандидат сайта: %s; /try: %s" % (s[0]["sha"][:12] if s else "нет", t[0]["sha_snimka"][:12] if t else "нет"))
            return 0
        bot.start()
        while True:
            try:
                bot.krug()
            except Sboj as e:
                bot.zhurnal(f"опрос: {e}")
                time.sleep(10)
    except Sboj as e:
        print(f"СБОЙ · {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
