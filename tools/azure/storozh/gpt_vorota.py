"""Z113 2.4 (P0-4, TG 5910 + решение владельца 403, 26.12): ворота GPT — один общий замок над расходом Astra.
Запрос к GPT сперва «резервирует» верхнюю оценку цены (под замком, до отправки), после ответа «закрывает» резерв фактом — ровно один раз. Пока резерв не закрыт, его сумма держится:
упавший или неопределённый запрос не освобождает деньги сам (отпустить может только `otpustit` с причиной). Одно допуск-решение считает ВСЕ пределы разом: за сутки и за месяц (по Лондону):
факт из журнала + открытые резервы + эта оценка; открытых резервов одновременно — не больше MAKS_PARALLEL.
Закрыто по умолчанию: журнала расхода нет или он не читается — это отказ, а не «ноль долларов».
Три режима (файл режима рядом с резервами, нет файла/мусор — «schitaet»): «schitaet» — только считает и пишет «отказал бы», запросы НЕ останавливает; «proverka» — то же, плюс в журнале ворот
отдельной строкой; «otkazy» — реально отказывает (включается только отдельным «да» владельца; кодом по умолчанию не включается).
Только стандартная библиотека. Ничего не отправляет в Azure."""
import fcntl
import json
import math
import os
import sys
import tempfile
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from remlab_guard import chitat as chitat_porogi  # noqa: E402  — ТА ЖЕ функция чтения, что у сторожа (одна на оба; своей не пишем)

POROGI = '/etc/remlab-guard.d/porogi.json'   # файл порогов сторожа (его правит директор); другой — env GUARD_POROGI или аргумент put
SUTKI_PO_UMOLCHANIYU = 30.0   # долл. в сутки на службу gpt — ТОЛЬКО если порогов нет/не читаются (Z113-n9: источник — gpt_sutki в порогах, 28.12 владелец TG 7393: 50)
MESYAC_PO_UMOLCHANIYU = 1000.0   # долл. в месяц — то же для potolki.gpt
MAKS_PARALLEL = 4             # открытых резервов одновременно (Z113 2.4: лимит параллельности; число — рабочее, правится здесь)
REZHIMY = ('schitaet', 'proverka', 'otkazy')
PO_UMOLCHANIYU = 'schitaet'
LONDON = ZoneInfo('Europe/London')


class Otkaz(Exception):
    """Ворота отказали (только в режиме «otkazy») или дело неисправно: журнал расхода не читается."""


def _chislo(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0 else None


def predely(put=None):
    """(сутки, месяц, пометки) — из порогов сторожа: gpt_sutki и potolki.gpt. Нет файла / не JSON-словарь / нет поля / не положительное число — прежнее (30 и 1000) и пометка в `пометки`
    (её печатает вызывающий). Читается при каждом вызове: пороги правит директор, перезапуск не нужен."""
    put = put or os.environ.get('GUARD_POROGI') or POROGI
    d = chitat_porogi(put, None)
    pometki = []
    if not isinstance(d, dict):
        pometki.append(f'пороги не прочитаны ({put}) — суточный {SUTKI_PO_UMOLCHANIYU:.0f} и месячный {MESYAC_PO_UMOLCHANIYU:.0f} долл. по умолчанию')
        return SUTKI_PO_UMOLCHANIYU, MESYAC_PO_UMOLCHANIYU, pometki
    s = _chislo(d.get('gpt_sutki'))
    if s is None:
        pometki.append(f'в порогах нет gpt_sutki числом ({put}) — суточный {SUTKI_PO_UMOLCHANIYU:.0f} долл. по умолчанию')
        s = SUTKI_PO_UMOLCHANIYU
    p = d.get('potolki')
    m = _chislo(p.get('gpt')) if isinstance(p, dict) else None
    if m is None:
        pometki.append(f'в порогах нет potolki.gpt числом ({put}) — месячный {MESYAC_PO_UMOLCHANIYU:.0f} долл. по умолчанию')
        m = MESYAC_PO_UMOLCHANIYU
    return s, m, pometki


def _dir(put):
    d = os.path.dirname(os.path.abspath(put))
    os.makedirs(d, exist_ok=True)
    return d


def rezhim(fajl):
    try:
        r = open(fajl, encoding='utf-8').read().strip()
    except OSError:
        return PO_UMOLCHANIYU
    return r if r in REZHIMY else PO_UMOLCHANIYU


def _zhurnal_summy(zhurnal, now):
    """(за сутки, за месяц) по журналу rashod-azure.tsv (день и месяц — по Лондону). Нет файла или строка не разобрана — Otkaz (закрыто по умолчанию)."""
    seg, mes = now.astimezone(LONDON).strftime('%Y-%m-%d'), now.astimezone(LONDON).strftime('%Y-%m')
    s = m = 0.0
    try:
        with open(zhurnal, encoding='utf-8') as f:
            for ln in f:
                c = ln.rstrip('\n').split('\t')
                if len(c) < 7 or c[1] != 'gpt':
                    continue
                if c[0].startswith(mes):
                    d = float(c[6])
                    m += d
                    if c[0].startswith(seg):
                        s += d
    except (OSError, ValueError) as e:
        raise Otkaz(f'журнал расхода GPT не читается ({type(e).__name__}) — закрыто по умолчанию') from None
    return s, m


def _chitat(fajl):
    try:
        d = json.load(open(fajl, encoding='utf-8'))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise Otkaz('файл резервов GPT испорчен — закрыто по умолчанию') from None
    if not isinstance(d, dict) or any(not isinstance(v, dict) for v in d.values()):
        raise Otkaz('файл резервов GPT испорчен — закрыто по умолчанию')
    return d


def _zapisat(fajl, d):
    fd, tmp = tempfile.mkstemp(dir=_dir(fajl), prefix='.rez-')
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(json.dumps(d, ensure_ascii=False, sort_keys=True))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, fajl)


class Zamok:
    def __init__(self, fajl):
        self.fajl = fajl + '.lock'

    def __enter__(self):
        _dir(self.fajl)
        self.f = open(self.fajl, 'a')
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def _otkryto(d):
    return {k: v for k, v in d.items() if v.get('status') == 'otkryt'}


def _tip_otkaza(summa, seg, mes, otkryto, summa_otkr):
    pr = []
    SUTKI, MESYAC, _ = predely()
    if len(otkryto) >= MAKS_PARALLEL:
        pr.append(f'открытых запросов GPT уже {len(otkryto)} (не больше {MAKS_PARALLEL})')
    if seg + summa_otkr + summa > SUTKI:
        pr.append(f'за сутки станет {seg + summa_otkr + summa:.2f} (предел {SUTKI:.0f} долл.)')
    if mes + summa_otkr + summa > MESYAC:
        pr.append(f'за месяц станет {mes + summa_otkr + summa:.2f} (предел {MESYAC:.0f} долл.)')
    return pr


def zarezervirovat(rezervy, zhurnal, id_, summa, now, rezhim_fajl=None):
    """Под замком: допуск по всем пределам разом и запись резерва ДО отправки запроса. Тот же id — тот же резерв (повтор не удваивает).
    Возвращает dict(reshenie='razresheno'|'otkazano', rezhim, prichiny, id). В режимах schitaet/proverka «otkazano» — только запись «отказал бы», запрос идёт; Otkaz — только в «otkazy»."""
    if not isinstance(id_, str) or not id_.strip() or len(id_) > 120 or '\n' in id_:
        raise Otkaz('нужен уникальный номер запроса')
    if not isinstance(summa, (int, float)) or isinstance(summa, bool) or not 0 < summa < 1000:
        raise Otkaz('оценка запроса не задана или негодна')
    rz = rezhim(rezhim_fajl) if rezhim_fajl else PO_UMOLCHANIYU
    with Zamok(rezervy):
        d = _chitat(rezervy)
        if id_ in d:                                                            # повтор после падения: резерв уже стоит
            return dict(reshenie='razresheno', rezhim=rz, prichiny=[], id=id_, povtor=True)
        try:
            seg, mes = _zhurnal_summy(zhurnal, now)
        except Otkaz as e:
            pr = [str(e)]
        else:
            otk = _otkryto(d)
            pr = _tip_otkaza(float(summa), seg, mes, otk, sum(float(v.get('summa', 0)) for v in otk.values()))
        res = dict(reshenie='otkazano' if pr else 'razresheno', rezhim=rz, prichiny=pr, id=id_)
        if pr and rz == 'otkazy':
            raise Otkaz('; '.join(pr))
        d[id_] = dict(status='otkryt', summa=float(summa), ts=now.isoformat(), otkazal_by=bool(pr), prichiny=pr, rezhim=rz)   # резерв держится, даже когда режим только считает
        _zapisat(rezervy, d)
        return res


def zakryt(rezervy, id_, fakt, now):
    """Закрыть резерв фактом — ровно один раз. Повтор — 'uzhe' (ничего не меняет), нет такого — 'net'."""
    if not isinstance(fakt, (int, float)) or isinstance(fakt, bool) or fakt < 0:
        raise Otkaz('факт запроса негоден')
    with Zamok(rezervy):
        d = _chitat(rezervy)
        r = d.get(id_)
        if not r:
            return 'net'
        if r.get('status') != 'otkryt':
            return 'uzhe'
        r.update(status='zakryt', fakt=float(fakt), zakryt_ts=now.isoformat())
        _zapisat(rezervy, d)
        return 'zakryt'


def otpustit(rezervy, id_, prichina, now):
    """Освободить зависший резерв (запрос так и не ушёл, проверено руками). Причина обязательна."""
    if not isinstance(prichina, str) or not prichina.strip():
        raise Otkaz('нужна причина')
    with Zamok(rezervy):
        d = _chitat(rezervy)
        r = d.get(id_)
        if not r or r.get('status') != 'otkryt':
            return 'net'
        r.update(status='otpushchen', prichina_otpuska=prichina, zakryt_ts=now.isoformat())
        _zapisat(rezervy, d)
        return 'otpushchen'


def sostoyanie(rezervy):
    """Открытые резервы: (число, сумма, самый старый ts) — для сводки и сторожа."""
    with Zamok(rezervy):
        otk = _otkryto(_chitat(rezervy))
    return len(otk), sum(float(v.get('summa', 0)) for v in otk.values()), min((v.get('ts') for v in otk.values()), default=None)


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if len(a) < 3 or a[0] not in ('zarezervirovat', 'zakryt', 'otpustit', 'sostoyanie'):
        sys.exit('режимы: zarezervirovat <резервы> <журнал> <id> <оценка> | zakryt <резервы> <id> <факт> | otpustit <резервы> <id> <причина> | sostoyanie <резервы> -')
    now = datetime.now(timezone.utc)
    try:
        if a[0] == 'zarezervirovat':
            print(json.dumps(zarezervirovat(a[1], a[2], a[3], float(a[4]), now, a[1] + '.rezhim'), ensure_ascii=False))
        elif a[0] == 'zakryt':
            print(zakryt(a[1], a[2], float(a[3]), now))
        elif a[0] == 'otpustit':
            print(otpustit(a[1], a[2], a[3], now))
        else:
            print(json.dumps(sostoyanie(a[1]), ensure_ascii=False))
    except (Otkaz, ValueError, IndexError) as e:
        print(f'СТОП: {e}')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
