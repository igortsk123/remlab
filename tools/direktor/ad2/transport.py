#!/usr/bin/env python3
"""AD2 · ОТВЕТ ТРАНСПОРТА (аудит 16 п. 5): что бот на самом деле отправил и какой номер вернул Telegram.

Источник — запись разговора действующей сессии директора: вызов отправки плагина Telegram и его ответ «sent (id: N)». Номер берётся
отсюда, а не из рук. Наружу — без текстов: чат, номера, исход, отпечатки строк, попытка (id вызова), сессия, машина.

    transport.py sobrat --ot ISO [--do ISO]      JSONL на машине директора; на другой машине его читает dostavka.py … --transport ФАЙЛ

Исходы попытки: sent (номера есть) · otkaz (Telegram точно отклонил) · neizvestno (сеть, обрыв, часть кусков) · net_otveta.
Решение по выпуску (`reshit`): confirmed · unknown · drugoj (ушёл другой текст) · otkaz · ne_otpravlen (сессия выпуск видела, отправки нет) ·
net_dannyh (эта запись разговора выпуск не видела — судить нельзя). AD2_TRANSPORT — шаблон путей к записям."""
import argparse
import glob
import hashlib
import json
import os
import re
import socket
import sys
from datetime import datetime, timedelta

SHABLON = '~/.claude/projects/-home-pakar-igor-remlab/*.jsonl'
VYPUSK = re.compile(r'remlab-p070/[0-9T:+.-]+/[0-9a-f]{64}')
OTKAZ = re.compile(r"Call to 'send\w+' failed! \(4\d\d|not allowlisted|InputValidationError|No such tool")
KUSKI = re.compile(r'failed after (\d+) of \d+ chunk')


def t(x):
    return datetime.fromisoformat(x.replace('Z', '+00:00'))


def sha(x):
    return hashlib.sha256(x.encode('utf-8', 'replace')).hexdigest()


def vid_vladeltsa(tekst):
    """Текст MarkdownV2 так, как его видит владелец после разбора Telegram: без экранирующих «\\» и без «*»."""
    return re.sub(r'\\(.)', r'\1', tekst).replace('*', '')


SHAPKA_OBRAZCA = re.compile(r'RemLab\s*\\?\|\s*Статус на \d')      # Z104 сверка: шапка сводки по образцу владельца (TG 5846)


def eto_shapka(pervaya):
    """Первая строка похожа на шапку выпуска: прежняя «Обход …» или образец владельца «📊 RemLab | Статус на ЧЧ:ММ …» (в MarkdownV2 «|» с «\\»)."""
    return 'Обход' in pervaya[:12] or bool(SHAPKA_OBRAZCA.search(pervaya[:40]))


def tema_otpravki(i):
    """Z165-n4: тема группы (message_thread_id) вызова отправки; None — без темы (личка или общее сообщение группы)."""
    v = i.get('message_thread_id')
    return None if v in (None, '') else str(v)


def otpechatok(tekst):
    """Отпечаток текста. Z110 п. 2 (№5771, №5776): `sha` — именно ОТПРАВЛЕННОГО текста (параметр вызова бота), плюс размеры до и после разметки (`bajty`, `bajty_vid`),
    чтобы расхождение «выпуск ≠ отправлено» разбиралось по числам, а не по памяти. Записи транспорта, снятые раньше, этих полей не имеют (None)."""
    stroki = [x.strip() for x in tekst.strip().splitlines() if x.strip()]
    return dict(sha=sha(tekst.strip()), stroki=[sha(x)[:16] for x in stroki], shapka=bool(stroki) and eto_shapka(stroki[0]),
                bajty=len(tekst.strip().encode('utf-8', 'replace')), bajty_vid=len(vid_vladeltsa(tekst.strip()).encode('utf-8', 'replace')))


def nachalo(fh, razmer, ot):
    """Смещение, с которого читать: записи до него старше ot. Файлы по гигабайту — с конца шагами."""
    shag = 16 << 20
    while shag < razmer:
        fh.seek(razmer - shag)
        fh.readline()
        mesto = fh.tell()
        for line in fh:
            m = re.search(rb'"timestamp":"([^"]+)"', line)
            if m:
                if t(m[1].decode()) < ot:
                    return mesto
                break
        shag *= 4
    return 0


def ishod(text, oshibka):
    if text.startswith('sent') and 'id' in text and not oshibka:
        n = re.findall(r'\d+', text.split('id', 1)[1])
        return ('sent', n) if n else ('neizvestno', [])
    k = KUSKI.search(text)
    if k and int(k[1]) > 0:
        return 'neizvestno', []
    return ('otkaz' if OTKAZ.search(text) else 'neizvestno'), []


def sobrat(ot, do=None, shablon=None):
    """Записи с момента ot: отправки (с исходом) и упоминания выпусков — доказательство, что эта сессия выпуск получила."""
    ot = ot - timedelta(seconds=1)
    out = []
    for f in sorted(glob.glob(os.path.expanduser(shablon or os.environ.get('AD2_TRANSPORT') or SHABLON))):
        if os.path.getmtime(f) < ot.timestamp():
            continue
        otkuda = dict(sessiya=os.path.basename(f)[:8], mashina=socket.gethostname())
        vyz, videl = {}, set()
        with open(f, 'rb') as fh:
            fh.seek(nachalo(fh, os.path.getsize(f), ot))
            for line in fh:
                if b'__reply' not in line and b'tool_result' not in line and b'remlab-p070/' not in line:
                    continue
                try:
                    o = json.loads(line)
                    kogda = t(o['timestamp'])
                except (ValueError, KeyError, TypeError):
                    continue
                if kogda < ot or (do and kogda > do):
                    continue
                for v in set(VYPUSK.findall(line.decode('utf-8', 'replace'))) - videl:
                    videl.add(v)
                    out.append(dict(otkuda, vid='vypusk', vypusk=v, vremya=o['timestamp']))
                c = (o.get('message') or {}).get('content')
                for b in c if isinstance(c, list) else []:
                    if not isinstance(b, dict):
                        continue
                    if b.get('type') == 'tool_use' and re.search(r'telegram.*__reply$', b.get('name', '')):
                        i = b.get('input') or {}
                        vyz[b['id']] = dict(otkuda, vid='otpravka', popytka=b['id'], vremya=o['timestamp'], chat=str(i.get('chat_id')), tema=tema_otpravki(i),
                                            ishod='net_otveta', nomera=[], **otpechatok(str(i.get('text') or '')))
                        out.append(vyz[b['id']])
                    elif b.get('type') == 'tool_result' and b.get('tool_use_id') in vyz:
                        x = b.get('content')
                        x = x if isinstance(x, str) else ' '.join(y.get('text', '') for y in x or [] if isinstance(y, dict))
                        z = vyz[b['tool_use_id']]
                        z['ishod'], z['nomera'] = ishod(x, b.get('is_error'))
                        z['otvet_vremya'] = o['timestamp']
    return sorted(out, key=lambda z: t(z['vremya']))


def iz_fajla(put):
    with open(put, encoding='utf-8') as fh:
        return [json.loads(x) for x in fh if x.strip()]


def sravnit(nash, z):
    """Насколько отправленное — этот выпуск: tochno · dobavleno (все строки выпуска есть) · drugoj · None (другое сообщение)."""
    if z['sha'] == nash['sha']:
        return 'tochno'
    est = sum(x in z['stroki'] for x in nash['stroki'])
    if est == len(nash['stroki']):
        return 'dobavleno'
    return 'drugoj' if z['shapka'] or est * 2 >= len(nash['stroki']) else None


def reshit_temu(tekst, chat, tema, zapisi, ot, do=None):
    """Z165-n4: сообщение в тему группы (tema — message_thread_id строкой): confirmed — ушёл ровно этот текст в этот чат и тему; unknown — ответа нет/неясно; otkaz; ne_otpravlen."""
    nash = otpechatok(tekst)
    est = [z for z in zapisi if z['vid'] == 'otpravka' and z['chat'] == chat and z.get('tema') == tema and t(z['vremya']) >= ot and (do is None or t(z['vremya']) < do)
           and sravnit(nash, z) == 'tochno']
    for z in est:
        if z['ishod'] == 'sent':
            return dict(ishod='confirmed', zapis=z)
    if est:
        return dict(ishod='unknown' if est[-1]['ishod'] in ('neizvestno', 'net_otveta') else 'otkaz', zapis=est[-1])
    return dict(ishod='ne_otpravlen', zapis=None)


def reshit(rid, tekst, chat, zapisi, ot, do=None, tema=None):
    """→ dict(ishod, zapis, sovpalo, povtory). Время попытки — между выдачей выпуска (ot) и выдачей следующего (do).
    tema — тема группы (message_thread_id строкой); None — сообщение без темы (личка, общее сообщение группы): отправки в темы выпуск не подтверждают (Z165-n4)."""
    nash = otpechatok(tekst)
    v_okne = [z for z in zapisi if t(z['vremya']) >= ot and (do is None or t(z['vremya']) < do)]
    po = [(sravnit(nash, z), z) for z in v_okne if z['vid'] == 'otpravka' and z['chat'] == chat and z.get('tema') == tema]
    svoi = [(k, z) for k, z in po if k in ('tochno', 'dobavleno')]
    ushli = [(k, z) for k, z in svoi if z['ishod'] == 'sent']
    if ushli:
        k, z = ushli[0]
        return dict(ishod='confirmed', sovpalo=k, zapis=z, povtory=[n for _, p in ushli[1:] for n in p['nomera']])
    neyasno = [(k, z) for k, z in svoi if z['ishod'] in ('neizvestno', 'net_otveta')]
    if neyasno:
        return dict(ishod='unknown', sovpalo=neyasno[-1][0], zapis=neyasno[-1][1], povtory=[])
    drugie = [z for k, z in po if k == 'drugoj' and z['ishod'] == 'sent']
    if drugie:
        return dict(ishod='drugoj', sovpalo='drugoj', zapis=drugie[0], povtory=[])
    if svoi:
        return dict(ishod='otkaz', sovpalo=svoi[-1][0], zapis=svoi[-1][1], povtory=[])
    znal = any(z['vid'] == 'vypusk' and z['vypusk'] == rid for z in v_okne)
    return dict(ishod='ne_otpravlen' if znal else 'net_dannyh', sovpalo=None, zapis=None, povtory=[])


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('cmd', choices=['sobrat']); a.add_argument('--ot', required=True); a.add_argument('--do')
    x = a.parse_args()
    for z in sobrat(t(x.ot), t(x.do) if x.do else None):
        sys.stdout.write(json.dumps(z, ensure_ascii=False) + '\n')
