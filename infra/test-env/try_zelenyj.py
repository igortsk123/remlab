"""Z101 · проверка /try на стенде → запись «тест /try зелёный» (Г5/Г2; план v3.5 п. 2.3, 2.6).

Тот же снимок и тот же воркер, что пойдут в бой, на эталонном наборе листов по записанным ответам нейросети (без звонка наружу, 0 долл.)
+ сверка планов с прежним снимком. Зелёное — и только оно — подписывается ключом стенда (`zelenyj.podpisat_try`) в
`state/try-zelenyj/<sha снимка>.json(.sig)`; её показывает бот выкладки, по ней ворота подписывают кнопку, приёмщик включает снимок.

Две команды:
  etalon   — на pakardev (пользователь с доступом к записям и прод-итогам): листы записей + их итоги на прежнем снимке + контрольный
             лист без записи (тот же лист, повёрнутый на 90°) → папка набора (ETALON.json + листы). На стенд её кладут в
             `<стенд>/try-etalon/` (владелец — пользователь стенда).
  proverit — под пользователем стенда (`remlab-test`, ключ подписи стенда): что проверяется — см. `Proverka.projti`. Ничего не ставит,
             воркер и указатель не трогает; загрузок на стенд ≤ MAKS_ZAGRUZOK (лимит сайта — 10 в час).
Кука стенда и ключи правки заданий не печатаются и не пишутся на диск.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import ssl
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import zelenyj as Z  # noqa: E402

VID_ETALON = "remlab-try-etalon/1"
VID_ITOGI = "remlab-try-itogi/1"
MIN_LISTOV = 3                        # Ю3 (приёмка r5): набор из 1–2 листов «зелёным» не считается
PROMPT_V_SNIMKE = "planwalk-src/repo/docs/PROMPT.md"   # промпт чтения Opus в снимке (тот же путь — zhivoy_set.PROMPT_V_SNIMKE)
MAKS_LISTOV = 8                       # листов с записью; + 1 контроль = 9 загрузок на проверку
MAKS_ZAGRUZOK = MAKS_LISTOV + 1
SROK_ZADANIYA_S = 900
SLUZHBA = "remlab-stend-worker"
POLZOVATEL_VORKERA = "remlab-stend-worker"
VORKER_OPT = "/opt/remlab-stend-worker"
STEND_ADRES = "https://192.168.0.44:8443"
RAZRESHENO_SETI = {"192.168.0.44/32", "127.0.0.0/8", "::1/128"}
ZAPRET_SETI = ({"0.0.0.0/0", "::/0"}, {"any"})
RANNIE_STADII = {"queued", "raster"}  # контроль без записи должен упасть до чтения (labels и дальше — уже нейросеть)
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class Krasnyj(Exception):
    """проверка не прошла: причина — человеку и в отчёт"""


def sha_bajtov(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha_fajla(p) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for kusok in iter(lambda: f.read(1 << 20), b""):
            h.update(kusok)
    return h.hexdigest()


def plan_kratko(res: dict) -> list:
    """что сверяем с прежним снимком: на каждом этаже комнаты (имя, вид, площадь, площадь контура, вершин) + число стен и проёмов"""
    out = []
    for p in (res or {}).get("panels") or []:
        for r in p.get("rooms") or []:
            out.append([r.get("name"), r.get("kind"), r.get("areaM2"), r.get("areaContourM2"), len(r.get("contour") or [])])
        out.append(["стен", len(p.get("walls") or []), "проёмов", len(p.get("openings") or [])])
    return out


def raznica(bylo: list, stalo: list) -> str:
    komn = lambda x: [r for r in x if r[0] != "стен"]          # noqa: E731
    steny = lambda x: [r for r in x if r[0] == "стен"]          # noqa: E731
    chto = []
    if len(komn(bylo)) != len(komn(stalo)):
        chto.append(f"комнат {len(komn(bylo))} → {len(komn(stalo))}")
    else:
        n = sum(1 for a, b in zip(komn(bylo), komn(stalo)) if a != b)
        if n:
            chto.append(f"комнат иначе {n}")
    if steny(bylo) != steny(stalo):
        chto.append("стены/проёмы " + "; ".join(f"{a[1]}/{a[3]}" for a in steny(bylo)) + " → " + "; ".join(f"{a[1]}/{a[3]}" for a in steny(stalo)))
    return ", ".join(chto) or ("иначе" if bylo != stalo else "")


def zapisat_atomarno(p: Path, b: bytes, rezhim=0o644):
    p.parent.mkdir(parents=True, exist_ok=True)
    t = p.with_name(p.name + ".tmp")
    t.write_bytes(b)
    os.chmod(t, rezhim)
    os.replace(t, p)


# ── etalon: собрать набор (pakardev) ─────────────────────────────────────────────────────────────────────────

def sobrat_etalon(zapisi: Path, ids: list, kontrol_iz: str, kuda: Path, povernut=None) -> dict:
    """листы записей `ids` (ISTOCHNIK.json каждой: id, iz, sha256_lista) + итог прод-задания на прежнем снимке + контроль → kuda"""
    if not ids or len(ids) > MAKS_LISTOV or len(set(ids)) != len(ids):
        raise Krasnyj(f"листов в наборе 1…{MAKS_LISTOV}, без повторов")
    if kontrol_iz not in ids:
        raise Krasnyj("контроль делается из листа набора (повёрнутый на 90° — записи на него нет)")
    istochniki = {}
    for p in sorted(zapisi.glob("*/ISTOCHNIK.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        istochniki[d.get("id")] = d
    if kuda.exists() and any(kuda.iterdir()):
        raise Krasnyj(f"{kuda} не пустая — набор не перезаписываю")
    kuda.mkdir(parents=True, exist_ok=True)
    nabor, itogi, snimki = [], {}, set()
    for i in ids:
        if not ID_RE.fullmatch(i) or i not in istochniki:
            raise Krasnyj(f"нет записи {i!r} в {zapisi}")
        ist = istochniki[i]
        iz = Path(ist["iz"])
        raw = (iz / "input.jpg").read_bytes()
        if sha_bajtov(raw) != ist.get("sha256_lista"):
            raise Krasnyj(f"{i}: лист прода не равен ключу записи")
        res = json.loads((iz / "result.json").read_text(encoding="utf-8"))
        sn = ((res.get("etazhi") or {}).get("snapshot") or {}).get("sha256")
        if not SHA256_RE.fullmatch(str(sn)):
            raise Krasnyj(f"{i}: в итоге прода нет снимка")
        snimki.add(sn)
        zapisat_atomarno(kuda / f"{i}.jpg", raw)
        nabor.append({"id": i, "list": f"{i}.jpg", "sha256_lista": ist["sha256_lista"], "job_prod": ist.get("job")})
        itogi[i] = plan_kratko(res)
    if len(snimki) != 1:
        raise Krasnyj(f"итоги прода с разных снимков ({len(snimki)}) — сверять не с чем одним")
    raw_k = (povernut or povernut_90)((kuda / f"{kontrol_iz}.jpg").read_bytes())
    if sha_bajtov(raw_k) == next(x["sha256_lista"] for x in nabor if x["id"] == kontrol_iz):
        raise Krasnyj("контроль не отличается от листа")
    zapisat_atomarno(kuda / "kontrol.jpg", raw_k)
    d = {"vid": VID_ETALON, "sobran": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "nabor": nabor,
         "kontrol": {"list": "kontrol.jpg", "sha256_lista": sha_bajtov(raw_k), "iz": kontrol_iz, "kak": "повёрнут на 90°"},
         "osnova": {"vid": VID_ITOGI, "sha_snimka": snimki.pop(), "otkuda": "итоги прод-заданий записей", "itogi": itogi}}
    zapisat_atomarno(kuda / "ETALON.json", json.dumps(d, ensure_ascii=False, indent=1, sort_keys=True).encode())
    return d


def povernut_90(raw: bytes) -> bytes:
    import io
    from PIL import Image  # только в etalon (на pakardev); проверке на стенде PIL не нужен
    im = Image.open(io.BytesIO(raw))
    buf = io.BytesIO()
    im.convert("RGB").transpose(Image.Transpose.ROTATE_90).save(buf, "JPEG", quality=92)
    return buf.getvalue()


# ── proverit: прогон на стенде ───────────────────────────────────────────────────────────────────────────────

def systemctl_show(run=subprocess.run) -> dict:
    r = run(["systemctl", "show", SLUZHBA, "--timestamp=unix", "-p", "ActiveState", "-p", "ExecMainStartTimestamp", "-p", "ExecMainPID",
             "-p", "ExecStart", "-p", "User", "-p", "IPAddressDeny", "-p", "IPAddressAllow", "-p", "BindReadOnlyPaths"],
            capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise Krasnyj(f"systemctl show {SLUZHBA}: код {r.returncode}")
    return dict(ln.split("=", 1) for ln in r.stdout.splitlines() if "=" in ln)


def api_stenda(env_dir: Path, base: str):
    """→ zapros(method, path, data, ctype) → (код, JSON|None). Кука — из stend.env, в вывод не попадает."""
    env = dict(ln.split("=", 1) for ln in (env_dir / "stend.env").read_text(encoding="utf-8").splitlines() if "=" in ln)
    kuka = "rt_k=" + env["TEST_ACCESS_TOKEN"].strip()
    ctx = ssl.create_default_context(cafile=str(env_dir / "certs" / "ca.pem"))

    def zapros(method, path, data=None, ctype=None):
        h = {"Cookie": kuka, "User-Agent": "remlab-try-zelenyj"}
        if ctype:
            h["Content-Type"] = ctype
        rq = urllib.request.Request(base + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(rq, context=ctx, timeout=60) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"null")
            except ValueError:
                return e.code, None
        except (urllib.error.URLError, OSError, ValueError) as e:      # текст без адреса и ключа
            return 0, {"error": type(e).__name__}
    return zapros


def multipart(raw: bytes) -> tuple:
    b = uuid.uuid4().hex
    parts = [f'--{b}\r\nContent-Disposition: form-data; name="{n}"\r\n\r\n'.encode() + v + b"\r\n" for n, v in (("consent", b"yes"), ("listing", b""))]
    parts.append(f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="plan.jpg"\r\nContent-Type: image/jpeg\r\n\r\n'.encode() + raw + b"\r\n")
    parts.append(f"--{b}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={b}"


class Proverka:
    def __init__(self, env_dir: Path, sha: str, menyayu: list, prompt_sha=None, sha_vorkera=None, prezhnij=None, menyaetsya=(),
                 etalon=None, api=None, run=subprocess.run, sleep=time.sleep, now=time.time, vorker_opt=VORKER_OPT, root_uid=0, podpisat=True):
        if not SHA256_RE.fullmatch(sha or ""):
            raise Krasnyj("--sha: sha256 SHA256SUMS снимка-кандидата, 64 hex")
        self.env_dir, self.sha, self.menyayu, self.prompt_sha = Path(env_dir), sha, list(menyayu), prompt_sha
        self.sha_vorkera_nado, self.prezhnij, self.menyaetsya = sha_vorkera, prezhnij, set(menyaetsya)
        self.etalon = Path(etalon) if etalon else self.env_dir / "try-etalon"
        self.fajly_kandidata = {}
        self.state = self.env_dir / "state"
        self.api, self.run, self.sleep, self.now = api, run, sleep, now
        self.vorker_opt, self.root_uid, self.podpisat = vorker_opt, root_uid, podpisat
        self.proverki, self.zagruzheno, self.otchet = {}, 0, {"sha_snimka": sha, "listy": {}}

    # --- до загрузок ---
    def vorker(self) -> dict:
        cur = Path(self.vorker_opt) / "current"
        st = os.lstat(cur)
        if not stat.S_ISLNK(st.st_mode) or st.st_uid != self.root_uid:
            raise Krasnyj(f"{cur}: не ссылка root")
        cel = os.readlink(cur)
        sha_v = os.path.basename(cel.rstrip("/"))
        if not Z.SHA_RE.fullmatch(sha_v) or os.path.dirname(cel.rstrip("/")) != str(Path(self.vorker_opt)):
            raise Krasnyj(f"код воркера {cel!r}: не {self.vorker_opt}/<40 hex>")
        sd = os.stat(cel)
        if sd.st_uid != self.root_uid or sd.st_mode & 0o022:
            raise Krasnyj("папка кода воркера не root или пишется не только владельцу")
        s = systemctl_show(self.run)
        if s.get("ActiveState") != "active":
            raise Krasnyj(f"служба {SLUZHBA} не работает ({s.get('ActiveState')})")
        if f"{self.vorker_opt}/current/tools/floorplan/worker.py" not in s.get("ExecStart", ""):
            raise Krasnyj("служба запускает воркер не из current")
        try:
            start = int(s.get("ExecMainStartTimestamp", "").lstrip("@"))
        except ValueError:
            raise Krasnyj("время запуска службы не прочитано") from None
        if start < int(st.st_mtime):
            raise Krasnyj("код воркера сменили после запуска службы — служба не перезапущена")
        if self.sha_vorkera_nado and sha_v != self.sha_vorkera_nado:
            raise Krasnyj(f"на стенде воркер {sha_v[:12]}, а нужен {self.sha_vorkera_nado[:12]}")
        return {"sha": sha_v, "start": start, "pid": s.get("ExecMainPID"), "show": s}

    def kontur(self, s: dict) -> str:
        if s.get("User") != POLZOVATEL_VORKERA:
            raise Krasnyj(f"воркер не под {POLZOVATEL_VORKERA}")
        deny = set(s.get("IPAddressDeny", "").split())
        if not any(z <= deny for z in ZAPRET_SETI):
            raise Krasnyj("у службы не закрыт выход в сеть (IPAddressDeny)")
        allow = set(s.get("IPAddressAllow", "").split())
        if not allow or not allow <= RAZRESHENO_SETI:
            raise Krasnyj("служба ходит не только к стенду: " + " ".join(sorted(allow - RAZRESHENO_SETI)))
        return f"под {POLZOVATEL_VORKERA}, сеть закрыта, можно только {' '.join(sorted(allow))}"

    def snimok(self, s: dict) -> tuple:
        ptr = self.env_dir / "voronka" / "ZHIVOY"
        lines = [x.strip() for x in ptr.read_text(encoding="utf-8").splitlines() if x.strip()]
        if len(lines) < 2 or lines[1] != self.sha:
            raise Krasnyj(f"указатель стенда не на кандидате ({(lines[1] if len(lines) > 1 else '—')[:12]} ≠ {self.sha[:12]})")
        put = os.path.normpath(lines[0])
        if not os.path.isabs(put):
            raise Krasnyj("путь снимка в указателе стенда не абсолютный")
        kopiya = None
        for zap in s.get("BindReadOnlyPaths", "").split():
            chasti = zap.lstrip("-").split(":")
            if len(chasti) >= 2 and os.path.normpath(chasti[1]) == put:
                kopiya = Path(chasti[0])
        kandidaty = (self.env_dir / "voronka" / "versii-kandidat").resolve()
        if kopiya is None or kopiya.resolve().parent != kandidaty:
            raise Krasnyj("служба не видит копию кандидата стенда по пути указателя (BindReadOnlyPaths)")
        if sha_fajla(kopiya / "SHA256SUMS") != self.sha:
            raise Krasnyj("SHA256SUMS копии на стенде ≠ кандидату")
        n, plohie = 0, []
        for ln in (kopiya / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            h, f = ln.split(None, 1)
            f = f.strip().lstrip("*")
            n += 1
            self.fajly_kandidata[f] = h
            p = kopiya / f
            if ".." in Path(f).parts or not p.is_file() or sha_fajla(p) != h:
                plohie.append(f)
        if plohie or not n:
            raise Krasnyj(f"копия кандидата на стенде не сошлась с SHA256SUMS: {', '.join(plohie[:5]) or 'пусто'}")
        return put, kopiya.name, n

    def nabor(self) -> tuple:
        e = json.loads((self.etalon / "ETALON.json").read_text(encoding="utf-8"))
        if e.get("vid") != VID_ETALON:
            raise Krasnyj("ETALON.json не того вида")
        nabor = e["nabor"]
        if len(nabor) < MIN_LISTOV or len(nabor) > MAKS_LISTOV:
            raise Krasnyj(f"листов в наборе {len(nabor)}, нужно {MIN_LISTOV}…{MAKS_LISTOV}")
        neizv = self.menyaetsya - {x["id"] for x in nabor}
        if neizv:
            raise Krasnyj("заявлены изменения листов не из набора: " + ", ".join(sorted(neizv)))
        prezhnij = self.prezhnij or e["osnova"]["sha_snimka"]
        p = self.state / "try-itogi" / f"{prezhnij}.json"
        if p.exists():
            osnova = json.loads(p.read_text(encoding="utf-8"))
        elif e["osnova"].get("sha_snimka") == prezhnij:
            osnova = e["osnova"]
        else:
            raise Krasnyj(f"нет итогов прежнего снимка {prezhnij[:12]} — сверять не с чем")
        if osnova.get("sha_snimka") != prezhnij or not all(x["id"] in osnova.get("itogi", {}) for x in nabor):
            raise Krasnyj("итоги прежнего снимка не на весь набор")
        listy = []
        for x in nabor + [dict(e["kontrol"], id="kontrol")]:
            raw = (self.etalon / Path(x["list"]).name).read_bytes()
            if sha_bajtov(raw) != x["sha256_lista"]:
                raise Krasnyj(f"лист {x['id']} набора изменён")
            listy.append((x["id"], raw))
        return listy, osnova, prezhnij

    # --- прогон ---
    def zadanie(self, raw: bytes) -> dict:
        if self.zagruzheno >= MAKS_ZAGRUZOK:
            raise Krasnyj(f"больше {MAKS_ZAGRUZOK} загрузок за проверку — не гружу")
        data, ctype = multipart(raw)
        self.zagruzheno += 1
        st, body = self.api("POST", "/api/trial", data, ctype)
        if st == 429:
            raise Krasnyj("лимит загрузок стенда (10 в час) — повторить через час")
        if st != 201 or not isinstance(body, dict) or not body.get("id") or not body.get("editKey"):
            raise Krasnyj(f"загрузка листа: код {st}, {(body or {}).get('error') if isinstance(body, dict) else ''}")
        jid, k = str(body["id"]), str(body["editKey"])
        if not ID_RE.fullmatch(jid):
            raise Krasnyj("номер задания странный")
        t0, job = self.now(), {}
        while self.now() - t0 < SROK_ZADANIYA_S:
            st, b = self.api("GET", f"/api/trial/{jid}?k={k}", None, None)
            job = (b or {}).get("job") or {} if isinstance(b, dict) else {}
            if job.get("status") in ("done", "failed", "expired"):
                break
            self.sleep(5)
        else:
            raise Krasnyj(f"задание {jid} не закончилось за {SROK_ZADANIYA_S // 60} мин ({job.get('status')}, {job.get('stage')})")
        z = {"id": jid, "status": job.get("status"), "errorCode": job.get("errorCode"), "sekund": round(self.now() - t0),
             "stadii": [s.get("stage") for s in job.get("stages") or [] if isinstance(s, dict)]}
        if z["status"] == "done":
            st, b = self.api("GET", f"/api/trial/{jid}/result?k={k}", None, None)
            res = (b or {}).get("result", b) if isinstance(b, dict) else None
            if st != 200 or not isinstance(res, dict):
                raise Krasnyj(f"итог задания {jid}: код {st}")
            z["plan"] = plan_kratko(res)
            z["snimok"] = ((res.get("etazhi") or {}).get("snapshot") or {}).get("sha256")
            z["dollarov"] = [res.get("costUsd"), (res.get("etazhi") or {}).get("costUsd")]
        return z

    def sverit_zayavlennoe(self):
        """Ю2 (приёмка r5): то, что попадёт в подписанную запись и бот покажет владельцу, — сверено с кандидатом, а не взято на слово:
        каждый файл `--menyayu` есть в SHA256SUMS кандидата; `prompt_sha` — sha256 промпта чтения В КАНДИДАТЕ (задан другой — красный).
        Точное «кандидат против живого» (что ничего не забыто) делает zhivoy_set vkl на проде — там же живой снимок."""
        net = sorted(m for m in self.menyayu if os.path.normpath(m) not in self.fajly_kandidata)
        if net:
            raise Krasnyj("заявлены отличия, которых нет в кандидате: " + ", ".join(net[:5]))
        u_kandidata = self.fajly_kandidata.get(PROMPT_V_SNIMKE)
        if self.prompt_sha is not None and self.prompt_sha.lower() != u_kandidata:
            raise Krasnyj(f"--prompt-sha {self.prompt_sha[:12]} ≠ промпту чтения в кандидате ({(u_kandidata or 'файла нет')[:12]})")
        if self.prompt_sha is not None or PROMPT_V_SNIMKE in self.menyayu:
            self.prompt_sha = u_kandidata
        return f"отличия ({len(self.menyayu)}) есть в кандидате" + (f"; промпт чтения {self.prompt_sha[:12]} — из кандидата" if self.prompt_sha else "")

    def otozvat(self) -> str | None:
        """Ю1 (приёмка r5): красный прогон отзывает прежнюю зелёную запись ЭТОГО снимка — переносом в `try-zelenyj/_otozvano/`
        (не удаление): поломку среды при том же снимке и воркере иначе ворота не увидят"""
        papka = self.state / "try-zelenyj"
        zap = papka / f"{self.sha}.json"
        if not (zap.exists() or Path(str(zap) + ".sig").exists()):
            return None
        kuda = papka / "_otozvano"
        kuda.mkdir(parents=True, exist_ok=True)
        metka = time.strftime("%Y%m%d-%H%M%S", time.gmtime(self.now()))
        for x in (Path(str(zap) + ".sig"), zap):          # сперва подпись: решение без подписи ворота не примут
            if x.exists():
                os.replace(x, kuda / f"{metka}-{x.name}")
        return str(kuda)

    def projti(self) -> dict:
        """→ отчёт; зелёный — с путём подписанной записи. Порядок: воркер → контур → снимок → набор → прогон → тот же воркер и снимок."""
        try:
            v = self.vorker()
            self.proverki["vorker"] = (True, f"{v['sha'][:12]} из {self.vorker_opt}/current, служба запущена после выкладки кода")
            self.proverki["kontur"] = (True, self.kontur(v["show"]))
            put, imya, n = self.snimok(v["show"])
            self.proverki["snimok"] = (True, f"указатель стенда на {imya} {self.sha[:12]}, копия сверена целиком ({n} файлов)")
            self.proverki["zayavleno"] = (True, self.sverit_zayavlennoe())
            listy, osnova, prezhnij = self.nabor()
            itogi, raznye, zhdal = {}, [], []
            for i, raw in listy:
                z = self.zadanie(raw)
                self.otchet["listy"][i] = {k: z[k] for k in ("status", "errorCode", "sekund", "stadii")}
                if i == "kontrol":
                    if z["status"] != "failed" or z["errorCode"] != "pipeline_error" or not set(z["stadii"]) <= RANNIE_STADII:
                        raise Krasnyj(f"контроль без записи не отказал честно до чтения ({z['status']}, {z['errorCode']}, {'/'.join(z['stadii'])})")
                    continue
                if z["status"] != "done":
                    raise Krasnyj(f"лист {i}: {z['status']} ({z['errorCode']}) — по записи должен пройти")
                if z["snimok"] != self.sha:
                    raise Krasnyj(f"лист {i} прочитан снимком {str(z['snimok'])[:12]}, а не кандидатом")
                if any(c not in (None, 0) for c in z["dollarov"]):
                    raise Krasnyj(f"лист {i}: расход {z['dollarov']} — на стенде платного быть не может")
                itogi[i] = z["plan"]
                r = raznica(osnova["itogi"][i], z["plan"])
                if r:
                    (zhdal if i in self.menyaetsya else raznye).append(f"{i}: {r}")
            ne_izm = sorted(self.menyaetsya - {x.split(":")[0] for x in zhdal})
            if raznye:
                raise Krasnyj("план не совпал с прежним снимком " + prezhnij[:12] + ": " + "; ".join(raznye[:5]))
            v2 = self.vorker()
            if (v2["sha"], v2["start"], v2["pid"]) != (v["sha"], v["start"], v["pid"]):
                raise Krasnyj("воркер перезапустили или сменили посреди проверки")
            if self.snimok(v2["show"])[0] != put:
                raise Krasnyj("указатель стенда сменился посреди проверки")
            k = len(itogi)
            self.proverki["zapisannye"] = (True, f"{k}/{k} листов по записям: план совпал с прежним снимком {prezhnij[:12]}"
                                           + (f"; изменились, как заявлено: {'; '.join(zhdal)}" if zhdal else "")
                                           + (f"; заявлены, но не изменились: {', '.join(ne_izm)}" if ne_izm else ""))
            self.proverki["kontrol"] = (True, "лист без записи — честный отказ pipeline_error до чтения")
            self.proverki["platnoe"] = (True, f"0 долл. на всех {k} листах; все прочитаны кандидатом {self.sha[:12]}")
            zap = Z.zapis_try(self.sha, put, v["sha"], self.menyayu, self.prompt_sha, self.proverki,
                              time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now())), listov=k)
            if self.podpisat:
                self.otchet["zapis"] = str(Z.podpisat_try(zap, self.env_dir / Z.KLYUCH, self.state / "try-zelenyj"))
                # итоги — основа следующей сверки — только после успешной подписи (прогон без подписи основой не становится)
                zapisat_atomarno(self.state / "try-itogi" / f"{self.sha}.json",
                                 json.dumps({"vid": VID_ITOGI, "sha_snimka": self.sha, "otkuda": "проверка /try стенда", "itogi": itogi},
                                            ensure_ascii=False, sort_keys=True).encode())
            self.otchet["zelenyj"] = True
        except (Krasnyj, Z.Otkaz, OSError, ValueError, KeyError, TypeError) as e:
            self.otchet["zelenyj"] = False
            self.otchet["prichina"] = str(e) if isinstance(e, (Krasnyj, Z.Otkaz)) else f"{type(e).__name__}: {e}"
            try:
                o = self.otozvat()
                if o:
                    self.otchet["otozvano"] = o
            except OSError as e2:
                self.otchet["otozvano"] = f"НЕ ОТОЗВАНО ({type(e2).__name__}) — прежняя зелёная запись этого снимка на месте"
        self.otchet["proverki"] = {k: t for k, (_, t) in self.proverki.items()}
        self.otchet["zagruzheno"] = self.zagruzheno
        zapisat_atomarno(self.state / "try-proverka" / f"{time.strftime('%Y%m%d-%H%M%S', time.gmtime(self.now()))}-{self.sha[:12]}.json",
                         json.dumps(self.otchet, ensure_ascii=False, indent=1).encode())
        return self.otchet


def stroka(o: dict) -> str:
    if o.get("zelenyj"):
        return (f"Тест /try зелёный: снимок {o['sha_snimka'][:12]}, " + "; ".join(o["proverki"].values())
                + (f" · запись {o['zapis']}" if o.get("zapis") else " · без подписи"))
    return f"Тест /try красный: снимок {o['sha_snimka'][:12]} — {o.get('prichina')}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a1 = sub.add_parser("etalon", help="собрать набор (pakardev)")
    a1.add_argument("--zapisi", required=True)
    a1.add_argument("--ids", required=True, help="через запятую, ≤ %d" % MAKS_LISTOV)
    a1.add_argument("--kontrol-iz", required=True)
    a1.add_argument("--kuda", required=True)
    a2 = sub.add_parser("proverit", help="прогон на стенде (пользователь стенда)")
    a2.add_argument("--env-dir", default=os.environ.get("TEST_ENV_DIR", "/mnt/test-sreda/stend"))
    a2.add_argument("--sha", required=True, help="sha256 SHA256SUMS кандидата (= вторая строка указателя стенда)")
    a2.add_argument("--menyayu", default="", help="файлы снимка, отличные от живого (для zhivoy_set vkl --menyayu), через запятую")
    a2.add_argument("--prompt-sha")
    a2.add_argument("--sha-vorkera", help="если задан — воркер стенда должен быть этим")
    a2.add_argument("--prezhnij", help="sha прежнего снимка для сверки (по умолчанию — основа набора)")
    a2.add_argument("--menyaetsya", default="", help="листы набора, чей план должен измениться, через запятую")
    a2.add_argument("--etalon")
    a2.add_argument("--adres", default=STEND_ADRES)
    a2.add_argument("--bez-podpisi", action="store_true", help="прогнать и сверить, запись не подписывать")
    a = ap.parse_args(argv)
    spisok = lambda s: [x.strip() for x in s.split(",") if x.strip()]   # noqa: E731
    try:
        if a.cmd == "etalon":
            d = sobrat_etalon(Path(a.zapisi), spisok(a.ids), a.kontrol_iz, Path(a.kuda))
            print(f"набор: {len(d['nabor'])} листов + контроль, основа — снимок {d['osnova']['sha_snimka'][:12]} → {a.kuda}")
            return 0
        env_dir = Path(a.env_dir)
        o = Proverka(env_dir, a.sha, spisok(a.menyayu), a.prompt_sha, a.sha_vorkera, a.prezhnij, spisok(a.menyaetsya), a.etalon,
                     api=api_stenda(env_dir, a.adres), podpisat=not a.bez_podpisi).projti()
        print(stroka(o))
        return 0 if o["zelenyj"] else 1
    except (Krasnyj, Z.Otkaz, OSError, ValueError, KeyError) as e:
        print(f"ОТКАЗ: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
