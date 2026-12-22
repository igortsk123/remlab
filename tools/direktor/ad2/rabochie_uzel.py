"""AD2 · снимок рабочих НА УЗЛЕ (Z76 этап 1). Запускается rabochie.py по ssh: `python3 - < rabochie_uzel.py` — только чтение, печатает JSON.
Источник — реестр сессий Claude Code ~/.claude/sessions/<pid>.json (окно tmux, status busy/idle и когда, sessionId) и хвост записи разговора
~/.claude/projects/<папка>/<sessionId>.jsonl: поручения директора (ввод) и строки отчёта рабочего с временем. Экран окна — только хвост
(диалог разрешения, лимит, «контекст 0%»): Claude Code рисует экран целиком, истории прокрутки у окна нет (22.12: 50 строк).
Только стандартная библиотека; секреты не читает (.key рядом — мимо)."""
import glob
import json
import os
import re
import subprocess

SESSIYA = 'рабочие:'
HVOST_B = 4_000_000                    # хвост записи разговора, байт (поручение может быть часами раньше)
VVOD = re.compile(r'\[директор\]|\[рабочий[^\]]*\]|\bZ\d+\b|T-\d{8}-')   # поручение: шапка, номер задачи, папка
OTCHET = re.compile(r'(?i:\b(?:SHA|коммит)\b)|\b\d+ passed\b|❓|\bПРИНЯЛ\b|T-\d{8}-')


def tekst(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return '\n'.join(x.get('text', '') for x in content if isinstance(x, dict) and x.get('type') == 'text')
    return ''


def zhiv(pid):
    try:
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        return False


def okno(panel):
    try:
        r = subprocess.run(['tmux', 'display-message', '-p', '-t', panel, '#{window_name}'], capture_output=True, text=True, timeout=10)
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:  # noqa: BLE001
        return None


def ekran(panel):
    try:
        r = subprocess.run(['tmux', 'capture-pane', '-p', '-t', panel], capture_output=True, text=True, timeout=10)
        return [x.rstrip() for x in r.stdout.split('\n') if x.strip()][-15:]
    except Exception:  # noqa: BLE001
        return []


def zapis(cwd, sid):
    put = os.path.expanduser(f"~/.claude/projects/{re.sub(r'[^A-Za-z0-9]', '-', cwd)}/{sid}.jsonl")
    if not os.path.isfile(put):
        return [], []
    with open(put, 'rb') as f:
        f.seek(max(0, os.path.getsize(put) - HVOST_B))
        hvost = f.read().decode('utf-8', 'replace').split('\n')[1:]
    vvod, otchety = [], []
    for line in hvost:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        m = e.get('message') or {}
        ts = e.get('timestamp')
        if e.get('type') == 'user':
            v = tekst(m.get('content'))
            if VVOD.search(v) and not v.startswith('This session is being continued'):   # сводка сжатия — не поручение
                vvod.append([ts, v[:600]])
        elif e.get('type') == 'assistant':
            for x in tekst(m.get('content')).split('\n'):
                if OTCHET.search(x):
                    otchety.append([ts, x.strip()[:300]])
    return vvod[-10:], otchety[-60:]


out = []
for f in glob.glob(os.path.expanduser('~/.claude/sessions/*.json')):
    try:
        s = json.load(open(f, encoding='utf-8'))
    except (OSError, ValueError):
        continue
    panel = str(s.get('tmux') or '')
    if not panel.startswith(SESSIYA) or not zhiv(int(s.get('pid') or 0)):
        continue
    p = panel.split('.')[-1]
    imya = okno(p)
    if not imya or 'sovetnik' in imya or 'совет' in imya:
        continue
    vvod, otchety = zapis(s.get('cwd') or '', s.get('sessionId') or '')
    out.append(dict(okno=imya, status=s.get('status'), status_ms=s.get('statusUpdatedAt'), sessiya=s.get('sessionId'),
                    ekran=ekran(p), vvod=vvod, otchety=otchety))
print(json.dumps(out, ensure_ascii=False))
