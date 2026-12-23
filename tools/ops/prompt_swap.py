#!/usr/bin/env python3
"""Экспресс-замена промпта /try — Opus или Gemini (T-20261208-12, владелец TG 4538). Минуты, без общих тестов; без сети и моделей.

  ~/venvs/scout/bin/python tools/ops/prompt_swap.py --opus <файл>                         # СУХО: всё проверить, на бою ничего не менять
  ~/venvs/scout/bin/python tools/ops/prompt_swap.py --gemini <файл> --zapis --osnovanie "TG 4511" [--push]
  ключи: --versiya v5 (иначе берётся из имени файла) · --zadanie <папка задания /try для дыма>. Один запуск — один промпт.
  ОТКАТ — той же командой с прежней версией из каталога: --opus tools/floorplan/prompty/opus/v3.md --zapis --osnovanie "откат"
  Z101 Г5: если меняется снимок /try (Opus) и замок включён, --zapis — только с --podpis <решение кнопки владельца> (иначе СТОП до записи;
  zhivoy_set без неё — код 4). Замка нет (до установки ворот) — переходный режим: zhivoy_set пишет с «ЗАМОК НЕ ВКЛЮЧЁН» (С9).
  Подпись — на ТОТ ЖЕ кандидат (приёмка r8): 1) --sobrat — кандидат в voronka/versii-kandidat/prompt-<кто>-<версия>-<SHA12>, дым, печать «ДЛЯ ПОДПИСИ: sha_snimka,
  sha_vorkera»; 2) владелец подписывает эти sha; 3) та же команда с --zapis --podpis — берёт эту же папку (сверив файлы), не пересобирая. Кандидат воспроизводим:
  наложение — коммит с постоянными автором и датой (дата основы), папка без метки времени → те же входы дают те же SHA.
  sha_vorkera = SHA основного репо кандидата (FLOORPLAN-SHA.txt): без закрытого репо — наложение, с закрытым — SHA основного репо живого снимка.

ШАГИ. 1) файл проверен (не пуст, есть то, без чего код не разберёт ответ), версия свободна; 2) кандидат снимка = SHA ЖИВОГО снимка + только файлы промптов
(git commit-tree, рабочая копия не меняется) → make_snapshot_sha; чужие правки main с промптом на сайт не уезжают; 3) кандидат против живого: отличаться вправе
только промпты, иначе СТОП; 4) дым без сети: копия сохранённого задания, вместо claude — заглушка, sha ушедшего в вызов текста = sha файла;
5) только с --zapis: файл и AKTIVNYE.json в рабочую копию, коммит этих двух путей, zhivoy_set vkl (в журнале ZHIVOY — строка и команда отката снимка);
с --push — push в main (крюк гоняет только тест промптов).
Запускать из ОСНОВНОЙ копии репо: Gemini читает промпт из неё (действует сразу после записи, и на идущие прогоны тоже), Opus — из снимка.
ЗАКРЫТЫЙ РЕПО (Z118): если задан --private-repo (или REMLAB_PRIVATE_DIR) И живой снимок собран с закрытым репо (в его MANIFEST.md есть строка «закрытый репо … SHA»), то
каталог промптов читается и пишется В ЗАКРЫТОМ репо: наложение — коммитом поверх закрытого SHA живого снимка, кандидат собирается из SHA основного репо живого снимка + это наложение
(make_snapshot_sha --private-repo/--private-sha), --zapis/--push работают в закрытом репо; основной репо не трогается. Иначе — прежний путь целиком (каталог в основном репо).
Коды: 0 готово/проверено · 1 СТОП."""
import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import zhivoy as Z  # noqa: E402
import zhivoy_set as ZS  # noqa: E402

KATALOG_REPO = 'tools/floorplan/prompty'
PROMPT_V_SNIMKE = 'planwalk-src/repo/docs/PROMPT.md'
TRIAL = os.path.expanduser('~/remlab-logs/trial')


class Stop(Exception):
    pass


def sha(b):
    return hashlib.sha256(b).hexdigest()


def skazat(*a):
    print(*a, flush=True)


def katalog_modul(repo):
    """prompty_aktivnye той копии репо, с которой работаем."""
    import importlib.util
    spec = importlib.util.spec_from_file_location('prompty_aktivnye_swap', os.path.join(repo, 'tools/floorplan/prompty_aktivnye.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def zakrytyj_repo(a):
    """Рабочая копия закрытого репо: --private-repo, иначе REMLAB_PRIVATE_DIR; не задано — None (прежний путь)."""
    p = getattr(a, 'private_repo', None) or os.environ.get('REMLAB_PRIVATE_DIR')
    return os.path.abspath(os.path.expanduser(p)) if p else None


def sha_zakrytogo_zhivogo(snap):
    """SHA закрытого репо, из которого собран снимок (строка MANIFEST.md); собран без закрытого репо — None. Разбор — один, в zhivoy_set."""
    return ZS.sha_zakrytogo(snap)


def versiya_iz_imeni(imya):
    """`ZADANIE-gemini-v3-2-checked.md` → v3-2; не одна версия в имени — None."""
    vse = re.findall(r'(?<![a-zA-Z0-9])v\d+(?:-\d+)*(?![0-9])', os.path.basename(imya))
    return vse[0] if len(vse) == 1 else None


def plan_zameny(repo, kto, fajl, versiya=None, koren=None):
    """Проверки входа и то, что станет в репо. → dict: kto, versiya, staraya, sha256, fajly {путь в репо: байты}, aktivnye, zamechaniya.
    `koren` — где лежит каталог промптов: основной репо (по умолчанию) или рабочая копия закрытого репо (те же пути внутри)."""
    PA = katalog_modul(repo)
    kat = os.path.join(koren or repo, KATALOG_REPO)
    if not os.path.isfile(os.path.join(kat, PA.AKTIVNYE)):
        raise Stop('в %s нет %s/%s — %s' % (koren or repo, KATALOG_REPO, PA.AKTIVNYE,
                                              'в закрытом репо нет каталога промптов' if koren and koren != repo else
                                              'эта копия ещё без каталога промптов (вынесен в закрытый репо? тогда задайте --private-repo и соберите живой снимок с закрытым репо)'))
    try:
        with open(fajl, 'rb') as f:
            b = f.read()
        b.decode('utf-8')
    except (OSError, UnicodeDecodeError) as e:
        raise Stop('файл промпта не читается: %s' % e)
    if not b.strip():
        raise Stop('файл промпта пуст')
    net = PA.chego_net(kto, b)
    if net:
        raise Stop('в тексте нет того, без чего код сайта не разберёт ответ: %s — не включаю' % ', '.join(net))
    v = versiya or versiya_iz_imeni(fajl)
    if not v or not PA.IMYA_VERSII.fullmatch(v):
        raise Stop('версия не видна из имени файла — задайте --versiya (вид v5 или v3-3)')
    cel = PA.put(kto, v, kat)
    if cel.exists() and cel.read_bytes() != b:
        raise Stop('версия %s %s уже есть с ДРУГИМ текстом — готовую версию не переписывают, дайте новую (--versiya)' % (kto, v))
    akt = PA.aktivnye(kat)
    drugoj = next(k for k in PA.KTO if k != kto)
    new = {**akt, kto: {'versiya': v, 'sha256': sha(b)}}
    rel = lambda k, ver: '%s/%s/%s.md' % (KATALOG_REPO, k, ver)   # noqa: E731
    fajly = {rel(kto, v): b, '%s/%s' % (KATALOG_REPO, PA.AKTIVNYE): (json.dumps(new, ensure_ascii=False, indent=1) + '\n').encode('utf-8')}
    zamechaniya = []
    if b'\r' in b:
        zamechaniya.append('в файле есть символы CR (Windows-переносы) — кладу байт в байт')
    if kto == 'opus':
        zamechaniya += neznakomye_tipy(repo, b.decode('utf-8'))
    return {'kto': kto, 'versiya': v, 'staraya': akt[kto]['versiya'], 'sha256': sha(b), 'fajly': fajly, 'aktivnye': new,
            'drugoj': {rel(drugoj, akt[drugoj]['versiya']): PA.bajty(drugoj, katalog=kat)}, 'zamechaniya': zamechaniya}


def neznakomye_tipy(repo, tekst):
    """Имена комнат из списка задания, которых код не знает (не стоп — предупреждение)."""
    m = re.search(r'Выбирай `name` только из списка: (.+)\.', tekst)
    try:
        with open(os.path.join(repo, 'tools/floorplan/rules/tipy_pomeshchenij.json'), encoding='utf-8') as f:
            znaem = {t['tip'] for t in json.load(f)['tipy']}
    except (OSError, ValueError, KeyError):
        return []
    if not m:
        return ['список имён комнат в задании не найден — сверить с кодом не смог']
    novye = [x for x in m.group(1).split(', ') if x not in znaem]
    return ['имена комнат, которых код не знает: %s' % ', '.join(novye)] if novye else []


def git(repo, *args, vhod=None, env=None):
    p = subprocess.run(['git', '-C', repo, *args], input=vhod, capture_output=True, env=env)
    if p.returncode != 0:
        raise Stop('git %s: %s' % (' '.join(args[:2]), p.stderr.decode('utf-8', 'replace').strip()[-300:]))
    return p.stdout.decode('utf-8', 'replace').strip()


def sha_zhivogo(snap):
    try:
        with open(os.path.join(snap, 'FLOORPLAN-SHA.txt'), encoding='utf-8') as f:
            m = re.search(r'^SHA ([0-9a-f]{40})$', f.read(), re.M)
    except OSError as e:
        raise Stop('у живого снимка нет FLOORPLAN-SHA.txt: %s' % e)
    if not m:
        raise Stop('в FLOORPLAN-SHA.txt живого снимка нет строки SHA')
    return m.group(1)


KTO_NALOZHENIE = {'GIT_AUTHOR_NAME': 'prompt_swap', 'GIT_AUTHOR_EMAIL': 'prompt_swap@remlab.invalid',
                  'GIT_COMMITTER_NAME': 'prompt_swap', 'GIT_COMMITTER_EMAIL': 'prompt_swap@remlab.invalid'}


def kommit_poverh(repo, baza, fajly, index, soobshchenie):
    """Коммит = baza + fajly, через свой индекс: рабочую копию, её индекс и ветки не трогает.
    Воспроизводим (Z101, подпись против кандидата): автор, коммиттер и обе даты постоянные (дата = дата коммита baza), без подписи gpg —
    те же baza и fajly дают тот же SHA в любой запуск и на любой машине."""
    env = {**os.environ, 'GIT_INDEX_FILE': index}
    git(repo, 'read-tree', baza, env=env)
    for put, b in sorted(fajly.items()):
        blob = git(repo, 'hash-object', '-w', '--stdin', vhod=b)
        git(repo, 'update-index', '--add', '--cacheinfo', '100644,%s,%s' % (blob, put), env=env)
    tree = git(repo, 'write-tree', env=env)
    kogda = '@%s +0000' % git(repo, 'show', '-s', '--format=%ct', baza)
    env = {**os.environ, **KTO_NALOZHENIE, 'GIT_AUTHOR_DATE': kogda, 'GIT_COMMITTER_DATE': kogda}
    return git(repo, '-c', 'commit.gpgSign=false', 'commit-tree', tree, '-p', baza, '-m', soobshchenie, env=env)


def imya_kandidata(kto, versiya, overlay):
    """Папка кандидата в воронке — без метки времени: тот же кандидат при тех же входах (sha_snimka подписи зависит и от пути папки)."""
    return 'prompt-%s-%s-%s' % (kto, versiya, overlay[:12])


def menyaetsya_do_sborki(zhivoj, P):
    """Пути промптов, которые замена поменяет в снимке, — по файлам живого снимка, ДО сборки кандидата (для раннего СТОП «нужна подпись»)."""
    def te_zhe(put, b):
        try:
            with open(os.path.join(zhivoj, put), 'rb') as f:
                return f.read() == b
        except OSError:
            return False
    return [p for p, b in sorted(P['fajly'].items()) if not te_zhe(p, b)]


def sverit_kandidat(dest, snap_sha, zakr_sha=None):
    """Уже собранная папка кандидата (шаг --sobrat): каждый файл SHA256SUMS на месте и совпал, собрана из того же SHA (и того же закрытого наложения)."""
    sums = os.path.join(dest, 'SHA256SUMS')
    bad, n = [], 0
    try:
        stroki = open(sums, encoding='utf-8').read().splitlines()
    except OSError:
        stroki = []
    for line in stroki:
        m = re.match(r'^([0-9a-f]{64})\s{2}(\S.*)$', line)
        if not m:
            continue
        n += 1
        fp = os.path.join(dest, m.group(2))
        if not os.path.isfile(fp) or Z.sha_file(fp) != m.group(1):
            bad.append(m.group(2))
    if not n or bad:
        raise Stop('папка кандидата %s уже есть, но не сходится с SHA256SUMS (%s) — убрать её (mv в ~/remlab-logs/_k-ubore/) и собрать заново'
                   % (dest, ', '.join(bad[:5]) or 'SHA256SUMS пуст или нет'))
    if sha_zhivogo(dest) != snap_sha or (zakr_sha and sha_zakrytogo_zhivogo(dest) != zakr_sha):
        raise Stop('папка кандидата %s собрана не из %s — убрать её (mv в ~/remlab-logs/_k-ubore/) и собрать заново' % (dest, snap_sha[:9]))
    return Z.sha_file(sums)


def lishnie_otlichiya(raznica, kto):
    """Отличия кандидата от живого, которых замена промпта не объясняет."""
    vse = sorted({r for k in raznica for r in raznica[k]})
    mozhno = lambda r: r.startswith(KATALOG_REPO + '/') or (kto == 'opus' and r == PROMPT_V_SNIMKE)   # noqa: E731
    return [r for r in vse if not mozhno(r)], [r for r in vse if mozhno(r)]


def zadanie_dlya_dyma(base=TRIAL):
    """Свежее готовое задание /try с сохранёнными ответами читателей — на нём дым без сети."""
    gotovye = sorted(glob.glob(os.path.join(base, '*', 'a*-*', 'result.json')), key=os.path.getmtime, reverse=True)
    for r in gotovye:
        d = os.path.dirname(r)
        if all(os.path.isfile(os.path.join(d, n)) for n in ('sheet.png', 'listing.txt')) \
                and glob.glob(os.path.join(d, 'etazhi/run/vlm2/*/labels5.json')) and glob.glob(os.path.join(d, 'etazhi/run/vlm6/*/labels6-try.json')):
            return d
    raise Stop('нет готового задания для дыма в %s — задайте --zadanie' % base)


ZAGLUSHKA = '''#!/usr/bin/python3
import json, sys
if '--version' in sys.argv:
    print('zaglushka'); sys.exit(0)
if 'Reply with the single word: OK' in sys.stdin.read():
    print(json.dumps({'type': 'system', 'subtype': 'init', 'apiKeySource': 'none'}))
    print(json.dumps({'type': 'result', 'is_error': False, 'result': 'OK', 'usage': {}}))
    sys.exit(0)
sys.exit(1)   # задание листа принято и записано раннером; ответа нет — модель не зовётся
'''


def dym_vnutri(repo, snap, zadanie, rabota):
    """Отдельный процесс без сети: что уходит в Gemini и в Opus на кандидате. Печатает одну строку JSON."""
    from pathlib import Path
    sys.path.insert(0, os.path.join(repo, 'tools/floorplan'))
    import prompty_aktivnye as PA
    PA.KATALOG = Path(snap) / KATALOG_REPO                       # промпты КАНДИДАТА — до импорта читателя
    import reader_labels6_try as L6
    import try_etazhi as TE
    rabota, src = Path(rabota), Path(zadanie)
    wd = rabota / 'zadanie'
    shutil.copytree(src, wd, symlinks=True)
    claude, limit = rabota / 'claude-zaglushka.py', rabota / 'limit-zaglushka.sh'
    claude.write_text(ZAGLUSHKA, encoding='utf-8')
    limit.write_text('#!/bin/sh\necho "0 0 0 0"\n', encoding='utf-8')
    claude.chmod(0o755)
    limit.chmod(0o755)
    ctx = TE.Ctx(wd, TE.resolve_snapshot(str(snap)), src.parent.name, wd / 'sheet.png', (wd / 'listing.txt').read_text(encoding='utf-8'),
                 lambda s: None, 300, sys.executable)
    ctx.slot, ctx.runs_base = False, None
    # заглушки вместо claude и счётчика — в окружение ЭТОГО процесса (только дым): agent_step зовёт раннер с env=_env(ctx, …) = os.environ + своё;
    # поля ctx.agent_env с 0da4d9c69 нет (приёмка r8: дым падал на любом прогоне)
    os.environ.update(OPUS_AGENT_CLAUDE=str(claude), OPUS_AGENT_LIMIT_CMD=str(limit))
    ushlo = {}

    def chat(model, msg, **kw):
        ushlo['text'] = msg[0]['content'][0]['text']
        return {'choices': [{'message': {'content': '{"plan": "yes", "rooms": []}'}, 'finish_reason': 'stop'}], 'usage': {}}
    if ctx.opus.exists():
        ctx.opus.rename(wd / '_otvet-do-dyma')                   # прежний ответ в сторону: агент идёт с начала
    L6.read_one(ctx.sid, str(ctx.plans), str(rabota / 'gemini'), chat=chat)
    TE.agent_step(ctx)
    z = TE.zadanie_reader(ctx)
    prompt = (Path(ctx.snap['dir']) / PROMPT_V_SNIMKE).read_bytes()
    opus_ok = False
    if z is not None:
        rows = [json.loads(x) for x in open(ctx.run / 'vetka-a' / 'calls.jsonl', encoding='utf-8') if x.strip()]
        w, h = rows[-1]['razmer_posle']
        opus_ok = z['text'].startswith(prompt.decode('utf-8').replace('{W}', str(w)).replace('{H}', str(h)))
    skazat('DYM ' + json.dumps({'gemini_sha256': sha(ushlo['text'].encode('utf-8')), 'gemini_versiya': L6.VERSIYA,
                                'opus_sha256': sha(prompt) if opus_ok else None}))


def dym(repo, snap, zadanie, rabota, py, ozhidaem, private=None):
    os.makedirs(rabota)
    env = {'HOME': os.environ.get('HOME', ''), 'PATH': os.environ.get('PATH', ''), 'LANG': 'C.UTF-8'}
    if private:
        env['REMLAB_PRIVATE_DIR'] = private                     # правила-режимы читателей (opus-edit и пр.) — из закрытой папки; промпты кандидата — из снимка
    for k in ('HTTP_PROXY', 'HTTPS_PROXY', 'http_proxy', 'https_proxy', 'ALL_PROXY'):
        env[k] = 'http://127.0.0.1:9'                           # сети нет: любой выход наружу упрётся в закрытый порт
    p = subprocess.run([py, '-B', os.path.abspath(__file__), '--dym-vnutri', repo, snap, zadanie, rabota], env=env, capture_output=True, text=True, timeout=400)
    line = next((x[4:] for x in p.stdout.splitlines() if x.startswith('DYM ')), None)
    if p.returncode != 0 or line is None:
        raise Stop('дым не прошёл (rc=%s): %s' % (p.returncode, (p.stdout + p.stderr)[-1200:]))
    got = json.loads(line)
    for kto in ('opus', 'gemini'):
        if got['%s_sha256' % kto] != ozhidaem[kto]['sha256']:
            raise Stop('дым: в вызов %s ушёл не тот текст (sha %s, нужен %s)' % (kto, got['%s_sha256' % kto], ozhidaem[kto]['sha256']))
    return got


def nuzhna_podpis(nashi, a, pointer):
    """Г5 + С9 (приёмка r5, круг 2): замена, меняющая снимок /try, с --zapis без --podpis стопорится ДО записи и коммита, только
    если замок включён (`ZS.zamok_vklyuchen`: папка замка или потраченная подпись) — тогда zhivoy_set всё равно дал бы код 4.
    Замка нет — переходный режим до установки ворот: идём в zhivoy_set, он пропустит с громкой строкой «ЗАМОК НЕ ВКЛЮЧЁН»."""
    return bool(nashi and a.zapis and not getattr(a, 'podpis', None) and ZS.zamok_vklyuchen(zamok_iz(a), pointer))


NUZHNA_PODPIS = ('снимок /try меняется (%s): включение на прод — только с подписью кнопки владельца (--podpis), Z101 Г5. Порядок: --sobrat (кандидат и sha '
                 'для подписи) → подпись владельца → та же команда с --zapis --podpis. Без --zapis — сухой прогон')


def zamok_iz(a):
    return os.path.abspath(getattr(a, 'zamok', None) or ZS.ZAMOK)


def zapusk(cmd, chto):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise Stop('%s (код %s):\n%s' % (chto, p.returncode, (p.stdout + p.stderr)[-1500:]))
    return p.stdout


def zamena(a):
    repo = os.path.abspath(a.repo)
    kto, fajl = ('opus', a.opus) if a.opus else ('gemini', a.gemini)
    if a.zapis and not a.osnovanie.strip():
        raise Stop('--zapis без --osnovanie (слово владельца/директора для журнала) не делаю')
    if a.push and not a.zapis:
        raise Stop('--push без --zapis не бывает')
    sobrat = bool(getattr(a, 'sobrat', False))
    if sobrat and a.zapis:
        raise Stop('--sobrat и --zapis — два шага: сперва --sobrat (SHA для подписи), потом --zapis --podpis')
    priv = zakrytyj_repo(a)
    zh_pre, base_priv = None, None
    if priv:                                                          # закрытый репо задан: идём им, только если живой снимок собран с ним (иначе прежний путь)
        try:
            zh_pre = Z.verify(os.path.abspath(a.pointer or os.path.join(os.path.abspath(a.voronka), 'ZHIVOY')), files=True)
            base_priv = sha_zakrytogo_zhivogo(zh_pre[0])
        except Z.ZhivoyError:
            zh_pre = None                                             # дальше то же сообщение даст обычная проверка живого снимка
        if base_priv:
            try:
                git(priv, 'cat-file', '-e', base_priv + '^{commit}')
            except Stop:
                raise Stop('в закрытом репо %s нет коммита %s, из которого собран живой снимок — сперва git fetch там' % (priv, base_priv[:9]))
    koren = priv if base_priv else repo
    if base_priv:
        skazat('закрытый репо: %s · живой снимок собран из его коммита %s' % (priv, base_priv[:9]))
        e = os.environ.get('REMLAB_PRIVATE_DIR')
        if a.zapis and kto == 'gemini' and (not e or os.path.abspath(os.path.expanduser(e)) != priv):
            skazat('ВНИМАНИЕ · Gemini читает промпт из папки REMLAB_PRIVATE_DIR воркера: она должна быть этой же копией (%s), иначе новый текст туда не дойдёт' % priv)
    P = plan_zameny(repo, kto, fajl, a.versiya, koren)
    skazat('ПРОМПТ %s: %s → %s · sha256 %s' % (kto, P['staraya'], P['versiya'], P['sha256']))
    for z in P['zamechaniya']:
        skazat('ВНИМАНИЕ · %s' % z)
    if a.zapis:
        if git(koren, 'status', '--porcelain', '--', KATALOG_REPO):
            raise Stop('в %s есть незакоммиченные правки — сперва разобраться с ними' % KATALOG_REPO)
        if a.push:
            git(koren, 'fetch', '-q', 'origin')
            if git(koren, 'rev-parse', '--abbrev-ref', 'HEAD') != 'main' or git(koren, 'rev-parse', 'HEAD') != git(koren, 'rev-parse', 'origin/main'):
                raise Stop('--push: копия должна стоять на main = origin/main (сперва `git merge --ff-only origin/main` / push своих коммитов)')

    voronka = os.path.abspath(a.voronka)
    pointer = os.path.abspath(a.pointer or os.path.join(voronka, 'ZHIVOY'))
    journal = os.path.abspath(a.journal or os.path.join(voronka, 'ZHIVOY-ZHURNAL.md'))
    try:
        zhivoj, zhivoj_sha = zh_pre or Z.verify(pointer, files=True)
    except Z.ZhivoyError as e:
        raise Stop('живой снимок не читается или не сходится: %s' % e)
    with open(pointer, encoding='utf-8') as f:
        zhivoj_kak_v_ukazatele = f.readline().strip()
    if nuzhna_podpis(menyaetsya_do_sborki(zhivoj, P), a, pointer):     # п.3 приёмки r8: СТОП ДО сборки и дыма — без папки кандидата и refs/snimki
        raise Stop(NUZHNA_PODPIS % ', '.join(menyaetsya_do_sborki(zhivoj, P)))
    stamp = time.strftime('%Y%m%d-%H%M%S')
    os.makedirs(os.path.abspath(a.rabota), exist_ok=True)              # рабочая папка — своя на запуск (два в одну секунду не сталкиваются); в кандидат не входит
    rabota = tempfile.mkdtemp(prefix='%s-prompt-%s-%s-' % (stamp, kto, P['versiya']), dir=os.path.abspath(a.rabota))

    osn_sha = sha_zhivogo(zhivoj)
    overlay = kommit_poverh(koren, base_priv or osn_sha, {**P['drugoj'], **P['fajly']}, os.path.join(rabota, 'index'),
                            'снимок: промпт /try %s %s поверх живого' % (kto, P['versiya']))
    snap_sha = osn_sha if base_priv else overlay                      # что собирает сборщик: SHA основного репо (+ закрытое наложение) или наложение на основной
    # SHA воркера (sha_vorkera подписи, --repo zhivoy_set) = SHA основного репо, из которого собран кандидат (его FLOORPLAN-SHA.txt): этот код исполняет
    # воркер, его 40 hex ждут стенд, ворота и zhivoy_set. Наложение закрытого репо — данные снимка: его держит sha_snimka (промпты и строка MANIFEST в SHA256SUMS),
    # в журнал его пишет zhivoy_set из MANIFEST. Прежнее «osn+overlay» подписать было нельзя (не 40 hex).
    metka_repo = snap_sha
    imya = imya_kandidata(kto, P['versiya'], overlay)
    v_voronku = a.zapis or sobrat
    dest = os.path.join(voronka, 'versii-kandidat', imya) if v_voronku else os.path.join(rabota, 'kandidat')
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if v_voronku:
        git(koren, 'update-ref', 'refs/snimki/%s' % imya, overlay)      # чтобы уборка git не съела коммит живого снимка
    if v_voronku and os.path.exists(dest):                            # шаг 2 после --sobrat: та же папка — та же подпись; не пересобираем
        sverit_kandidat(dest, snap_sha, overlay if base_priv else None)
        skazat('кандидат: папка %s уже собрана из того же SHA — файлы сходятся, не пересобираю' % dest)
    else:
        extra = [x for k, v in (('--base-2234', a.base_2234), ('--base-2105', a.base_2105), ('--list', a.list)) if v for x in (k, v)] + (['--bez-pravok'] if a.bez_pravok else [])
        skazat('кандидат: собираю из SHA живого + промпты (%s)…' % overlay[:9])
        zakr = ['--private-repo', koren, '--private-sha', overlay] if base_priv else []
        zapusk([a.py, '-I', os.path.join(repo, 'tools/ops/make_snapshot_sha.py'), snap_sha, dest, '--ne-dlya-vklyucheniya', '--repo', repo, *zakr, *extra], 'снимок не собрался')
    lishnie, nashi = lishnie_otlichiya(ZS.sravnit(zhivoj, dest), kto)
    if lishnie:
        raise Stop('кандидат отличается от живого не только промптами: %s%s. Это не экспресс-замена — включать обычным путём (zhivoy_set)'
                   % (', '.join(lishnie), ' (текст Opus в копии репо не тот, что на сайте)' if PROMPT_V_SNIMKE in lishnie else ''))
    skazat('кандидат против живого: отличий %d — %s' % (len(nashi), ', '.join(nashi) or 'нет'))
    zadanie = os.path.abspath(a.zadanie) if a.zadanie else zadanie_dlya_dyma()
    skazat('дым без сети на копии задания %s…' % zadanie)
    got = dym(repo, dest, zadanie, os.path.join(rabota, 'dym'), a.py, P['aktivnye'], koren if base_priv else None)
    skazat('дым: в Opus ушёл sha256 %s · в Gemini (%s) sha256 %s — сошлось' % (got['opus_sha256'][:16], got['gemini_versiya'], got['gemini_sha256'][:16]))

    uzhe_v_repo = all(os.path.isfile(os.path.join(koren, p)) and open(os.path.join(koren, p), 'rb').read() == b for p, b in P['fajly'].items())
    if uzhe_v_repo and not nashi:
        skazat('ГОТОВО · %s %s уже активна и в репо, и на сайте — менять нечего' % (kto, P['versiya']))
        return 0

    def vkl(zapis):
        snap_arg = os.path.relpath(dest, voronka) if dest.startswith(voronka + os.sep) and os.path.dirname(pointer) == voronka else dest
        cmd = [a.py, '-I', os.path.join(repo, 'tools/ops/zhivoy_set.py'), 'vkl', '--snap', snap_arg, '--sha', Z.sha_file(os.path.join(dest, 'SHA256SUMS')),
               '--otkat-snap', zhivoj_kak_v_ukazatele, '--otkat-sha', zhivoj_sha, '--menyayu', ','.join(nashi), '--repo', metka_repo,
               '--osnovanie', a.osnovanie.strip() or 'сухой прогон', '--voronka', voronka, '--pointer', pointer, '--journal', journal]
        if kto == 'opus':
            cmd += ['--prompt-sha', P['sha256']]                       # замена заявлена: sha256 нового текста; без него zhivoy_set видит откат промпта и стопорит
        if getattr(a, 'podpis', None):
            cmd += ['--podpis', a.podpis]                              # Z101 Г5: решение кнопки владельца — zhivoy_set проверит и в сухом прогоне
        cmd += ['--zamok', zamok_iz(a)]                                # тот же замок, по которому nuzhna_podpis решала (С9)
        return zapusk(cmd + (['--zapis'] if zapis else []), 'zhivoy_set')

    if nuzhna_podpis(nashi, a, pointer):                               # Г5/С9 страховка (основной СТОП — до сборки): без кнопки zhivoy_set vkl --zapis даст код 4
        raise Stop(NUZHNA_PODPIS % ', '.join(nashi))
    if nashi:
        vkl(False)                                                  # договор «репо ↔ снимок» и сверка — до любой записи
        skazat('zhivoy_set (проверка): сходится')
    if sobrat:
        skazat('ДЛЯ ПОДПИСИ · deystvie vkl · sha_snimka %s · sha_vorkera %s · папка %s' % (Z.sha_file(os.path.join(dest, 'SHA256SUMS')), metka_repo, dest))
        skazat('СОБРАНО · ничего не включено и не закоммичено. Дальше: подпись владельца на эти sha → та же команда с --zapis --osnovanie … --podpis <файл> '
               '(возьмёт эту же папку)')
        return 0
    otkat = 'prompt_swap.py --%s %s/%s/%s.md --zapis --osnovanie "откат"%s' % (kto, KATALOG_REPO, kto, P['staraya'], ' --private-repo %s' % koren if base_priv else '')
    if not a.zapis:
        skazat('СУХО · ничего на бою и в репо не менял. С --zapis: %s + коммит, затем включение снимка. Рабочая папка: %s' % (', '.join(sorted(P['fajly'])), rabota))
        return 0

    for p in sorted(P['fajly'], key=lambda x: x.endswith('.json')):   # сперва файл версии, потом AKTIVNYE.json
        cel = os.path.join(koren, p)
        os.makedirs(os.path.dirname(cel), exist_ok=True)
        with open(cel + '.new', 'wb') as f:
            f.write(P['fajly'][p])
        os.replace(cel + '.new', cel)
    git(koren, 'add', '--', *sorted(P['fajly']))
    kommit = None
    if git(koren, 'status', '--porcelain', '--', KATALOG_REPO):
        git(koren, 'commit', '-q', '-m', 'промпт /try: %s %s (sha256 %s) — %s' % (kto, P['versiya'], P['sha256'][:8], a.osnovanie.strip()), '--', *sorted(P['fajly']))
        kommit = git(koren, 'rev-parse', 'HEAD')
    if nashi:
        try:
            skazat(vkl(True).strip().splitlines()[-1])
        except Stop:
            if kommit:
                git(koren, 'revert', '--no-edit', kommit)
                skazat('включение не прошло — коммит промпта отменён (git revert)')
            raise
    if a.push:
        try:
            git(koren, 'push', '-q', 'origin', 'HEAD:main')
            skazat('push в main: прошёл')
        except Stop as e:
            raise Stop('промпт уже ВКЛЮЧЁН, но push не прошёл — довести руками: %s' % e)
    else:
        skazat('коммит %s лежит локально — запушить в main' % (kommit or '—')[:9])
    skazat('ГОТОВО · %s %s на /try · ОТКАТ: %s' % (kto, P['versiya'], otkat))
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ['--dym-vnutri']:
        dym_vnutri(*argv[1:5])
        return 0
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--opus', metavar='ФАЙЛ')
    g.add_argument('--gemini', metavar='ФАЙЛ')
    ap.add_argument('--versiya')
    ap.add_argument('--zapis', action='store_true')
    ap.add_argument('--osnovanie', default='')
    ap.add_argument('--podpis', metavar='ФАЙЛ', help='Z101 Г5: решение кнопки владельца (JSON + ФАЙЛ.sig) для zhivoy_set vkl; без него --zapis с заменой снимка — СТОП')
    ap.add_argument('--sobrat', action='store_true', help='Z101: собрать кандидат в воронку, дым, напечатать sha для подписи владельца; запись — потом с --zapis --podpis')
    ap.add_argument('--push', action='store_true')
    ap.add_argument('--zadanie')
    ap.add_argument('--repo', default=ROOT)
    ap.add_argument('--private-repo', help='Z118: рабочая копия закрытого репо с каталогом промптов (иначе REMLAB_PRIVATE_DIR); работает, если живой снимок собран с закрытым репо')
    ap.add_argument('--voronka', default=Z.VORONKA)
    ap.add_argument('--pointer')
    ap.add_argument('--journal')
    ap.add_argument('--rabota', default=os.path.expanduser('~/remlab-logs/prompty-swap'))
    py = os.path.expanduser('~/venvs/scout/bin/python')
    ap.add_argument('--py', default=py if os.path.exists(py) else sys.executable)
    for k in ('--base-2234', '--base-2105', '--list'):
        ap.add_argument(k, help=argparse.SUPPRESS)
    ap.add_argument('--bez-pravok', action='store_true', help=argparse.SUPPRESS)
    ap.add_argument('--zamok', help=argparse.SUPPRESS)   # папка замка zhivoy_set (по умолчанию ZS.ZAMOK; для тестов)
    t0 = time.time()
    try:
        rc = zamena(ap.parse_args(argv))
    except Stop as e:
        skazat('СТОП · %s' % e)
        return 1
    skazat('время: %.0f с' % (time.time() - t0))
    return rc


if __name__ == '__main__':
    sys.exit(main())
