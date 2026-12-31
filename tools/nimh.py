"""Сваля varna.meteo.bg (НИМХ Варна) и записва nimh.json: прогнозата за морето и измерените вълнение и вода по станциите.
Сайтът е в windows-1251 и не позволява четене от браузъра на друг сайт, затова се сваля оттук на всеки час."""
import html, json, re, sys, time, urllib.request
from datetime import datetime, timezone

# varna.meteo.bg is sometimes down (29.11.2026: connection refused). Then its part is kept from the last good run for at most
# a day and a half, and the buoy, which the safety uses, is still read.
raw = b''
for k in range(3):
    try:
        raw = urllib.request.urlopen(urllib.request.Request('http://varna.meteo.bg/', headers={'User-Agent': 'ribolov-dnes/1.0'}), timeout=30).read()
        break
    except OSError as e:
        print('varna.meteo.bg:', e); time.sleep(5 * (k + 1))
s = raw.decode('cp1251', errors='replace')
t = re.sub(r'<script.*?</script>|<style.*?</style>', '', s, flags=re.S | re.I)
t = html.unescape(re.sub(r'<[^>]+>', '\n', t))
t = re.sub(r'[ \t\r\xa0]+', ' ', t)
lines = [l.strip() for l in t.split('\n') if l.strip()]
text = ' '.join(lines)

out = {'at': datetime.now(timezone.utc).isoformat(timespec='minutes'), 'source': 'http://varna.meteo.bg/'}
m = re.search(r'(ПРОГНОЗА ЗА ВРЕМЕТО[^.]*?г\.)\s*(.*?)(?=Вълнение на морето и температура на морската вода през|МЕЖДУНАРОДНО|$)', text)
if m:
    out['title'] = m.group(1).strip()
    out['text'] = m.group(2).strip()[:1500]
    sea = re.search(r'(Вълнение на морето.*?Температура на морската вода[^.]*\.)', m.group(2))
    if sea: out['sea'] = sea.group(1).strip()
m = re.search(r'Времето днес\s*(\d{2}\.\d{2}\.\d{4})\s*в\s*(\d{1,2})\s*часа', text)
if m: out['obs'] = f'{m.group(1)} {m.group(2)}:00'
stations = []
for name in ['Шабла', 'Калиакра', 'Варна', 'Емине', 'Еминe', 'Бургас', 'Ахтопол']:
    m = re.search(re.escape(name) + r'\s+(\d+)\s*бала\s+([\d.]*)\s*°C', text)
    if m:
        st = {'name': name.replace('Еминe', 'Емине'), 'bal': int(m.group(1))}
        try: st['sst'] = float(m.group(2))
        except ValueError: pass
        stations.append(st)
out['stations'] = stations
v = next((x for x in stations if x['name'] == 'Варна'), None)
if v: out['varna'] = v
path = sys.argv[1] if len(sys.argv) > 1 else 'nimh.json'
site = bool(stations or 'sea' in out)
if site:
    out['siteAt'] = out['at']
else:
    print('varna.meteo.bg: not read' if not raw else 'varna.meteo.bg: nothing parsed, the page has changed')
    try:
        old = json.load(open(path, encoding='utf-8')); since = old.get('siteAt') or old['at']
        if (datetime.now(timezone.utc) - datetime.fromisoformat(since)).total_seconds() < 36 * 3600:
            out.update({k: old[k] for k in ('title', 'text', 'sea', 'obs', 'stations', 'varna') if k in old}, siteAt=since)
    except (OSError, ValueError, KeyError) as e:
        print('old:', e)
# the NIMH buoy in Varna bay (sea.meteo-varna.net): measured waves, period, water and wind, the last ~2 days (times in UTC)
def num(x):
    m = re.search(r'-?\d+(?:\.\d+)?', x or '')
    return float(m.group()) if m else None
try:
    bs = urllib.request.urlopen(urllib.request.Request('http://sea.meteo-varna.net/', headers={'User-Agent': 'ribolov-dnes/1.0'}), timeout=30).read().decode('utf-8', errors='replace')
    cells = [re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', c))).strip() for c in re.findall(r'<td[^>]*>(.*?)(?=<td|</tr|</table)', bs, flags=re.S | re.I)]
    hist = []
    for k, c in enumerate(cells):
        if c != 'Варна-залив' or k + 10 >= len(cells): continue
        r = cells[k:k + 11]
        m = re.match(r'(\d{2})/(\d{2})/(\d{4}) (\d{2}):(\d{2})', r[1])
        if not m: continue
        hist.append({'t': f'{m.group(3)}-{m.group(2)}-{m.group(1)}T{m.group(4)}:{m.group(5)}Z', 'hs': num(r[2].split('/')[0]), 'dir': num(r[3]), 'per': num(r[5]),
                     'sst': num(r[8]), 'wind': num(r[9].split('/')[0]), 'wdir': num(r[10])})
    hist.sort(key=lambda x: x['t'])
    if hist:
        out['buoy'] = hist[-1]
        out['buoyHist'] = [{'t': x['t'], 'hs': x['hs'], 'sst': x['sst']} for x in hist[-60:]]
except Exception as e:
    print('buoy:', e)
if not site and 'buoy' not in out:
    sys.exit('neither the site nor the buoy could be read')
# ---- checking the forecast against the buoy. Each run keeps the model's waves and water for the next 24 h; when an hour
# comes round it is compared with what the buoy measured. The median error of the last 7 days goes to the app, which
# corrects the forecast with it. "lead0" is the model for the hour itself, "lead24" what it said a day before.
try:
    prev = json.load(open(path, encoding='utf-8'))
except (OSError, ValueError):
    prev = {}
ver = prev.get('verify', {'pred': {}, 'pairs': []})
try:
    m = json.load(urllib.request.urlopen('https://marine-api.open-meteo.com/v1/marine?latitude=43.19&longitude=27.97&hourly=wave_height,sea_surface_temperature&past_days=1&forecast_days=2&timezone=GMT', timeout=40))
    hh = m['hourly']; now = datetime.now(timezone.utc)
    model = {t + 'Z': (w, st) for t, w, st in zip(hh['time'], hh['wave_height'], hh['sea_surface_temperature'])}
    for t, (w, st) in model.items():  # remember what is forecast 20-28 h ahead, once per hour
        dt = (datetime.fromisoformat(t.replace('Z', '+00:00')) - now).total_seconds() / 3600
        if 20 <= dt <= 28 and t not in ver['pred']:
            ver['pred'][t] = [w, st]
    seen = {p['t'] for p in ver['pairs']}
    for b in out.get('buoyHist', []):
        t = b['t'][:13] + ':00Z'
        if t in seen or b.get('hs') is None or t not in model: continue
        w0, s0 = model[t]; p24 = ver['pred'].get(t)
        ver['pairs'].append({'t': t, 'hs': b['hs'], 'sst': b.get('sst'), 'w0': w0, 's0': s0, 'w24': p24[0] if p24 else None, 's24': p24[1] if p24 else None})
    cut = (now.timestamp() - 7 * 86400)
    ver['pairs'] = [p for p in ver['pairs'] if datetime.fromisoformat(p['t'].replace('Z', '+00:00')).timestamp() > cut][-400:]
    ver['pred'] = {t: v for t, v in ver['pred'].items() if datetime.fromisoformat(t.replace('Z', '+00:00')).timestamp() > now.timestamp() - 86400}
    def med(xs):
        xs = sorted(x for x in xs if x is not None)
        return round(xs[len(xs) // 2], 2) if xs else None
    def mae(xs):
        xs = [abs(x) for x in xs if x is not None]
        return round(sum(xs) / len(xs), 2) if xs else None
    P = ver['pairs']
    # a water reading the sea cannot have (a broken sensor) is left out; the same rule is in src/advice.js
    def sst_bad(p):
        return p.get('sst') is not None and p.get('s0') is not None and abs(p['sst'] - p['s0']) > (3.5 if int(p['t'][5:7]) in (11, 12, 1, 2, 3, 4) else 9)
    S = [{**p, 'sst': None} if sst_bad(p) else p for p in sorted(P, key=lambda p: p['t'])]
    d = lambda a, b: [p[a] - p[b] if p.get(a) is not None and p.get(b) is not None else None for p in S]
    # does the correction help on days it was not made from? the first half gives it, the second half tests it
    def helps(xs):
        xs = [x for x in xs if x is not None]
        if len(xs) < 72: return False
        k = med(xs[:len(xs) // 2]); t = xs[len(xs) // 2:]
        return sum(abs(x - k) for x in t) < 0.9 * sum(abs(x) for x in t)
    ver['bias'] = {'n': len(P), 'n24': sum(1 for p in P if p.get('w24') is not None),
                   'wave0': med(d('hs', 'w0')), 'wave24': med(d('hs', 'w24')), 'waveErr24': mae(d('hs', 'w24')), 'waveErr0': mae(d('hs', 'w0')),
                   'sst0': med(d('sst', 's0')), 'sst24': med(d('sst', 's24')), 'sstBad': sum(1 for p in P if sst_bad(p)),
                   'use': {'sst': helps(d('sst', 's0'))}, 'span': [P[0]['t'], P[-1]['t']] if P else None}
except Exception as e:
    print('verify:', e)
# ---- the same for the air: Varna airport (METAR LBWN, a real wind gauge and thermometer) against the model for the city
# point and the wind model the app uses (ECMWF). The bay buoy's wind is kept next to it: the airport is about 8 km inland and
# the buoy is out in the bay, so the shore lies between them.
try:
    ver.setdefault('apairs', []); ver.setdefault('predA', {})
    hrs = 48 if not any(p.get('m') == 'ecmwf' for p in ver['apairs']) else 12
    met = json.load(urllib.request.urlopen(urllib.request.Request(f'https://aviationweather.gov/api/data/metar?ids=LBWN&format=json&hours={hrs}', headers={'User-Agent': 'ribolov-dnes/1.0'}), timeout=40))
    fa = json.load(urllib.request.urlopen('https://api.open-meteo.com/v1/forecast?latitude=43.2&longitude=27.92&hourly=temperature_2m,wind_speed_10m&past_days=2&forecast_days=2&timezone=GMT&wind_speed_unit=ms&models=ecmwf_ifs', timeout=40))
    ha = fa['hourly']; now = datetime.now(timezone.utc)
    amodel = {t + 'Z': (ta, ws) for t, ta, ws in zip(ha['time'], ha['temperature_2m'], ha['wind_speed_10m'])}
    for t, v2 in amodel.items():
        dt = (datetime.fromisoformat(t.replace('Z', '+00:00')) - now).total_seconds() / 3600
        if 20 <= dt <= 28 and t not in ver['predA']: ver['predA'][t] = list(v2) + ['ecmwf']
    # pairs made with the old wind model are dropped
    ver['apairs'] = [p for p in ver['apairs'] if p.get('m') == 'ecmwf']
    if not all(len(v2) == 3 for v2 in ver['predA'].values()): ver['predA'] = {}
    bwind = {x['t'][:13] + ':00Z': x.get('wind') for x in hist} if 'hist' in globals() else {}
    seenA = {p['t'] for p in ver['apairs']}
    for p in ver['apairs']:  # the buoy's hour often comes after the airport's
        if p.get('bw') is None: p['bw'] = bwind.get(p['t'])
    for m in met:
        rt = (m.get('reportTime') or '')
        if rt[14:16] != '00' or m.get('temp') is None: continue
        t = rt[:13] + ':00Z'
        if t in seenA or t not in amodel: continue
        ws = m.get('wspd') if isinstance(m.get('wspd'), (int, float)) else None
        a0 = amodel[t]; a24 = ver['predA'].get(t)
        ver['apairs'].append({'t': t, 'ta': m['temp'], 'ws': round(ws * 0.5144, 1) if ws is not None else None, 't0': a0[0], 'f0': a0[1],
                              't24': a24[0] if a24 else None, 'f24': a24[1] if a24 else None, 'm': 'ecmwf', 'bw': bwind.get(t)})
        seenA.add(t)
    cut = now.timestamp() - 7 * 86400
    ver['apairs'] = sorted([p for p in ver['apairs'] if datetime.fromisoformat(p['t'].replace('Z', '+00:00')).timestamp() > cut], key=lambda p: p['t'])[-400:]
    ver['predA'] = {t: v2 for t, v2 in ver['predA'].items() if datetime.fromisoformat(t.replace('Z', '+00:00')).timestamp() > now.timestamp() - 86400}
    A = ver['apairs']
    da = lambda a, b: [p[a] - p[b] if p.get(a) is not None and p.get(b) is not None else None for p in A]
    ver.setdefault('bias', {}).update({'nA': len(A), 'nA24': sum(1 for p in A if p.get('t24') is not None),
        'windA0': med(da('ws', 'f0')), 'windA24': med(da('ws', 'f24')), 'windErrA0': mae(da('ws', 'f0')), 'windErrA24': mae(da('ws', 'f24')), 'windB0': med(da('bw', 'f0')), 'windErrB0': mae(da('bw', 'f0')), 'nB': sum(1 for p in A if p.get('bw') is not None), 'spanA': [A[0]['t'], A[-1]['t']] if A else None,
        'temp0': med(da('ta', 't0')), 'temp24': med(da('ta', 't24')), 'tempErr0': mae(da('ta', 't0')), 'tempErr24': mae(da('ta', 't24')),
        'sstErr0': mae(d('sst', 's0')), 'sstErr24': mae(d('sst', 's24'))})
except Exception as e:
    print('verify air:', e)
out['verify'] = ver
try:  # nothing new: keep the old file, so there is no commit (and no Pages rebuild) every hour
    old = json.load(open(path, encoding='utf-8'))
    if {k: v for k, v in old.items() if k not in ('at', 'siteAt')} == {k: v for k, v in out.items() if k not in ('at', 'siteAt')}:
        sys.exit(0)
except (OSError, ValueError):
    pass
json.dump(out, open(path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(json.dumps(out, ensure_ascii=False)[:400])
