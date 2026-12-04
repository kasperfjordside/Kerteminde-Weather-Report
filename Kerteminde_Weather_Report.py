"""Portable Kerteminde water level and weather reporter."""
import argparse
import contextlib
import io
import datetime as dt
import json
import math
from pathlib import Path
from urllib.request import urlopen
from zoneinfo import ZoneInfo

BASE = 'https://www.dmi.dk/NinJo2DmiDk/ninjo2dmidk?cmd=odj&stations=28198&datatype='
TZ = ZoneInfo('Europe/Copenhagen')

def parse_time(s):
    return dt.datetime.fromisoformat(s.replace('Z', '+00:00')).astimezone(TZ)

def parse_dmi_payload(raw, kind):
    """Select an unambiguous series for the requested station and data kind."""
    records = raw if isinstance(raw, list) else [raw] if isinstance(raw, dict) else []
    def describe(record):
        if not isinstance(record, dict):
            return type(record).__name__
        return f"stationId={record.get('stationId')!r}, dataType={record.get('dataType')!r}, generatedTime={record.get('generatedTime')!r}"
    details = '; '.join(describe(r) for r in records[:10]) or 'empty or invalid response'
    candidates = []
    for obj in records:
        if not isinstance(obj, dict) or str(obj.get('stationId', '')).strip() != '28198':
            continue
        label = ' '.join(str(obj.get('dataType', '')).lower().replace('_', ' ').replace('-', ' ').split())
        # DMI's chart endpoint can use different model labels. Keep the
        # station check and reject tide-only/observation series for forecasts.
        is_obs = 'observ' in label or label in ('obs', 'measurement', 'measurements', 'measured')
        is_forecast = not is_obs and ('forecast' in label or label == 'fcst' or 'prognos' in label or 'dkss' in label or 'arima' in label or label in ('modeldata', 'model data', 'model'))
        if kind == 'observations' and not is_obs or kind == 'forecast' and not is_forecast:
            continue
        try:
            generated = parse_time(obj['generatedTime'])
            rows = obj['values']
            if not isinstance(rows, list):
                continue
            points = {}
            for row in rows:
                if not isinstance(row, dict):
                    continue
                val = row.get('value')
                if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
                    points[parse_time(row['time'])] = round(val)
            if not points:
                continue
            # A forecast must actually have values after its generation time.
            if kind == 'forecast' and not any(t > generated for t in points):
                continue
            candidates.append((generated, points, obj.get('dataType')))
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
    if not candidates:
        raise ValueError(f'No valid DMI {kind} series for station 28198. Received: {details}')
    newest = max(c[0] for c in candidates)
    selected = [c for c in candidates if c[0] == newest]
    if any(c[1] != selected[0][1] for c in selected[1:]):
        raise ValueError(f'Ambiguous DMI {kind} series for station 28198. Received: {details}')
    generated, points, label = selected[0]
    print(f'DMI {kind}: station 28198, type={label}, generated {generated:%Y-%m-%d %H:%M:%S %Z}, {len(points)} values')
    return generated, points


def load(kind, folder):
    suffix = 'obs' if kind == 'observations' else 'fcst'
    if folder:
        raw = json.loads((folder / f'dmi_{kind}.json').read_text(encoding='utf-8-sig'))
    else:
        raw = get_json(BASE + suffix)
    return parse_dmi_payload(raw, kind)

def write_report(args, now, last, obs, fg, window):
    print('Kerteminde Harbour I - Water level report')
    if args.sample_dir:
        print('TEST: saved data, not a live report')
    print(now.strftime('%Y-%m-%d %H:%M %Z'))
    print(f'Latest measurement: {obs[last]:+d} cm at {last:%H:%M}')
    print(f'Forecast data generated: {fg:%Y-%m-%d %H:%M:%S %Z}')
    print('Hourly water level (cm, DMI reference level):')
    for t, val, kind in window[::6]:
        print(f'{t:%H:%M}: {val:+d} cm ({kind})' if val is not None else f'{t:%H:%M}: unavailable')
    if any(v is None for _,v,_ in window):
        print('Incomplete coverage: full-period range cannot be calculated.')
    else:
        for kind in ('Measured', 'Forecast'):
            subset = [(t,v) for t,v,k in window if k == kind]
            if subset:
                for label, fn in [('Lowest', min), ('Highest', max)]:
                    value = fn(v for _,v in subset)
                    times = ', '.join(t.strftime('%H:%M') for t,v in subset if v == value)
                    print(f'{label} {kind.lower()}: {value:+d} cm at {times}')
        vals = [v for _,v,_ in window]
        print(f'Total 08:00-16:00 range: {max(vals)-min(vals)} cm')
    print('Official warning status: not checked.')
    print('Water level source: https://www.dmi.dk/vandstand')

def plot_graph(window, now, fg, path, sample):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import matplotlib.dates as mdates
    fig, ax = plt.subplots(figsize=(10, 5), dpi=160)
    for kind, color, style in [('Measured', '#0879bd', '-'), ('Forecast', '#444444', '--')]:
        if any(k == kind for _, _, k in window):
            ax.plot([t for t, _, _ in window],
                    [v if k == kind else float('nan') for _, v, k in window],
                    label=kind, color=color, linestyle=style, linewidth=2.4, marker='o', markersize=2)
    # Join adjacent observation/forecast endpoints only; do not bridge missing data.
    for (t1, v1, k1), (t2, v2, k2) in zip(window, window[1:]):
        if k1 == 'Measured' and k2 == 'Forecast':
            ax.plot([t1, t2], [v1, v2], color='#444444', linestyle='--', linewidth=2.4)
    ax.axhline(0, color='#777777', linewidth=0.8)
    ax.set_xlim(window[0][0], window[-1][0])
    ax.xaxis.set_major_locator(mdates.HourLocator(tz=TZ))
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M', tz=TZ))
    ax.set_ylabel('Water level (cm, DMI reference level)')
    ax.set_xlabel('Local Danish time')
    ax.set_title(f'Kerteminde Harbour I | {now:%d %B %Y}' + (' | SAVED DATA TEST' if sample else ''), loc='left', fontweight='bold')
    ax.grid(alpha=0.22)
    if ax.get_legend_handles_labels()[0]:
        ax.legend(loc='best', frameon=False)
    fig.text(0.10, 0.02, f'Source: DMI | Forecast generated {fg:%H:%M %Z} | Official warnings not checked', fontsize=9)
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    fig.savefig(path, bbox_inches='tight', facecolor='white')
    plt.close(fig)


import csv
import gzip
import zlib
import sys
import subprocess
import os
import tempfile
import ssl
import certifi
from statistics import mean
from collections import Counter
from urllib.request import Request
from urllib.parse import urlencode

LABELS = {1:'Sunny',2:'Partly cloudy',3:'Cloudy',4:'Rain',5:'Snow',6:'Storm'}
COLUMNS = ['Weather AM','Weather PM','Temp Air (°C)','Temp Water (°C)','Wind AM (m/s)','Wind PM (m/s)']
EDR='https://opendataapi.dmi.dk/v1/forecastedr/collections/'
OCEAN='https://opendataapi.dmi.dk/v2/oceanObs/collections/observation/items'
PARAMS=('temperature-2m','wind-speed-10m','fraction-of-cloud-cover','visibility','total-precipitation','precipitation-type','probability-of-lightning','time-integral-of-total-solid-precipitation-flux','rain-precipitation-rate','total-snowfall-rate-water-equivalent','graupel-precipitation-rate')
DIAGNOSTICS=[]

def get_json(url):
    # Bundled CA certificates on macOS, where Python's system CA path may be absent.
    context = ssl.create_default_context()
    context.load_verify_locations(cafile=certifi.where())
    with urlopen(Request(url,headers={'Accept':'application/json, application/geo+json','User-Agent':'KertemindeWeatherReport/2.7','Accept-Encoding':'gzip, deflate'}),timeout=25,context=context) as response:
        data=response.read()
        if response.headers.get('Content-Encoding')=='gzip': data=gzip.decompress(data)
        elif response.headers.get('Content-Encoding')=='deflate': data=zlib.decompress(data)
        return json.loads(data)

def number(v):
    return float(v) if isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) else None

def utc(t):
    return t.astimezone(dt.timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')

def edr_url(collection,coords,params,start,end,instance=None):
    path=EDR+collection+('/instances/'+instance if instance else '')+'/position'
    return path+'?'+urlencode({'coords':f'POINT({coords[0]} {coords[1]})','crs':'crs84','f':'GeoJSON','parameter-name':','.join(params),'datetime':utc(start)+'/'+utc(end)})

def edr_rows(raw):
    if raw.get('type')!='FeatureCollection': raise ValueError('Expected DMI GeoJSON FeatureCollection')
    out={}
    for f in raw['features']:
        p=f['properties']; t=parse_time(p['step'])
        if t in out and p!=out[t]: raise ValueError('Ambiguous forecast data at '+str(t))
        out[t]=p
    if not out: raise ValueError('No DMI forecast points')
    return out

def bounded(v, low, high):
    n=number(v)
    return n if n is not None and low<=n<=high else None

def increment(p,nxt,key):
    a=bounded(p.get(key),0,10000); b=bounded(nxt.get(key),0,10000)
    return max(0,b-a) if a is not None and b is not None and b>=a-1e-5 else None

def weather_summary(raw,now):
    rows=edr_rows(raw); hours={}; missing_optional=[]; fallback=[]
    start=now.replace(hour=8,minute=0,second=0,microsecond=0)
    for h in range(8,17):
        t=start+dt.timedelta(hours=h-8); p=rows.get(t,{})
        nxt=rows.get(t+dt.timedelta(hours=1),{})
        a=bounded(p.get('temperature-2m'),200,340); a=a-273.15 if a is not None else None
        w=bounded(p.get('wind-speed-10m'),0,100)
        cloud=bounded(p.get('fraction-of-cloud-cover'),0,1)
        vis=bounded(p.get('visibility'),0,1000000)
        lightning=bounded(p.get('probability-of-lightning'),0,1)
        if vis is None or lightning is None:
            missing_optional.append(f'{h:02d}:00 '+','.join(k for k,v in [('visibility',vis),('lightning',lightning)] if v is None))
        rain=increment(p,nxt,'total-precipitation')
        solid=increment(p,nxt,'time-integral-of-total-solid-precipitation-flux')
        typ=number(nxt.get('precipitation-type'))
        # If accumulated precipitation is unavailable, documented instantaneous
        # rates at the hour provide an explicitly labelled approximation.
        rr=bounded(p.get('rain-precipitation-rate'),0,1)
        sr=bounded(p.get('total-snowfall-rate-water-equivalent'),0,1)
        gr=bounded(p.get('graupel-precipitation-rate'),0,1)
        if rain is None and all(v is not None for v in (rr,sr,gr)):
            rain=(rr+sr+gr)*3600; solid=(sr+gr)*3600; fallback.append(f'{h:02d}:00 instantaneous precipitation rates')
        code=None
        if (w is not None and w>=24.5) or (lightning is not None and lightning>=.5): code=6
        elif rain is not None and w is not None:
            if rain>=.1-1e-6:
                if solid is not None and solid>=.1-1e-6: code=5
                elif typ in (2,3,6,7): code=5
                elif typ in (0,1,4,5) or solid is not None: code=4
            elif cloud is not None:
                if (vis is not None and vis<1000) or cloud>=.8: code=3
                elif cloud<=.2: code=1
                else: code=2
        hours[h]=(code,a,w)
        DIAGNOSTICS.append({'hour':t.isoformat(),'weather_code':code,'cloud_fraction':cloud,'precipitation_mm':rain,'solid_mm':solid,'precipitation_type':typ,'visibility':vis,'lightning':lightning,'wind':w,'raw_properties':p,'next_properties':nxt})
    def calc(hs,i,fn):
        values=[hours[h][i] for h in hs]
        return fn(values) if all(v is not None for v in values) else None
    am,pm,day=range(8,12),range(12,17),range(8,17)
    note=''
    if missing_optional: note+=' Optional fields unavailable: '+ '; '.join(missing_optional)+'. Fog or thunder may not be detected for those hours; classification uses available cloud, precipitation and wind data.'
    if fallback: note+=' Approximation: '+ '; '.join(fallback)+'.'
    return [calc(am,0,max),calc(pm,0,max),calc(day,1,mean),None,calc(am,2,mean),calc(pm,2,mean)],note

def fetch_harmonie_weather(now,sample_dir):
    start=now.replace(hour=8,minute=0,second=0,microsecond=0); end=start+dt.timedelta(hours=9)
    if sample_dir:
        raw=json.loads((sample_dir/'dmi_weather.json').read_text(encoding='utf-8-sig'))
        vals,detail=weather_summary(raw,now)
        return vals,'TEST: saved DMI weather fixture.'+detail
    # Use one model run for the whole day, including earlier forecast hours.
    # If the latest run lacks early hours, try explicitly dated earlier runs.
    midnight=start.astimezone(dt.timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0)
    runs=[None]+[(midnight+dt.timedelta(hours=h)).strftime('%Y-%m-%dT%H%M%SZ') for h in (21,18,15,12,9,6,3,0,-3,-6) if now.astimezone(dt.timezone.utc)-dt.timedelta(hours=24)<midnight+dt.timedelta(hours=h)<=start.astimezone(dt.timezone.utc)][:3]
    best=[None]*6; best_note='No complete DMI weather values.'; errors=[]
    for run in runs:
        try:
            try:
                raw=get_json(edr_url('harmonie_dini_sf',(10.6636,55.4494),PARAMS,start,end,run))
            except Exception as exc:
                DIAGNOSTICS.append({'weather_run':run,'extended_query_error':str(exc)})
                raw=get_json(edr_url('harmonie_dini_sf',(10.6636,55.4494),PARAMS[:7],start,end,run))
            DIAGNOSTICS.append({'weather_run':run or 'latest','parameters':list(PARAMS)})
            vals,detail=weather_summary(raw,now)
            note='DMI HARMONIE weather forecast, model run '+(run or 'latest available (exact run not supplied)')+'; Kerteminde 55.4494 N, 10.6636 E. Past hours are model forecasts, not observations.'+detail
            if sum(v is not None for v in vals)>sum(v is not None for v in best): best,best_note=vals,note
            if all(vals[i] is not None for i in (0,1,2,4,5)): return vals,note
        except Exception as exc: errors.append(str(exc)); DIAGNOSTICS.append({'weather_run':run,'error':str(exc)})
    return best,best_note+' Incomplete coverage. '+('; '.join(errors) if errors else '')

# DMI Byvejr website endpoint (not a guaranteed public API).
BYVEJR = 'https://www.dmi.dk/NinJo2DmiDk/ninjo2dmidk?cmd=llj&id=2618944'
# DMI icon filenames on https://www.dmi.dk/dmis-vejrprodukter/vejrsymboler/
# Night variants follow the documented +100 numbering; 103, 145, 160 and
# 163 are also present in the supplied actual Byvejr response.
BYVEJR_SYMBOLS = {1:1, 2:2, 3:3, 45:3, 60:4, 63:4,
                   68:5, 69:5, 70:5, 73:5, 80:4, 81:4,
                   83:5, 84:5, 85:5, 86:5}
BYVEJR_SYMBOLS.update({k+100:v for k,v in tuple(BYVEJR_SYMBOLS.items())})
# Conventional thunder codes, if emitted by this endpoint; DMI's public
# icon legend does not list these, so record their use in diagnostics.
THUNDER_CODES = {95, 96, 97, 99, 195, 196, 197, 199}

def byvejr_cache_path(now):
    if sys.platform == 'win32':
        base = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local')
    elif sys.platform == 'darwin':
        base = Path.home() / 'Library' / 'Application Support'
    else:
        base = Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache')
    return base / 'KertemindeWeatherReport' / f'byvejr_{now:%Y-%m-%d}.json'


def byvejr_update(raw, now):
    if not isinstance(raw,dict) or str(raw.get('id'))!='2618944' or raw.get('city')!='Kerteminde' or raw.get('timezone')!='Europe/Copenhagen':
        raise ValueError('Unexpected Byvejr location or timezone')
    updated=dt.datetime.strptime(str(raw['lastupdate']), '%Y%m%d%H%M%S').replace(tzinfo=TZ)
    if not dt.timedelta(minutes=-10)<=now-updated<=dt.timedelta(hours=6):
        raise ValueError(f'Byvejr update stale or future-dated: {updated.isoformat()}')
    return updated


def merge_byvejr_cache(raw, now, path):
    """Keep earlier forecasts for the same local date only; current data wins."""
    updated = byvejr_update(raw, now)
    def valid_hour(r):
        t = parse_time(r['localTimeIso'])
        if t.date()==now.date() and 8<=t.hour<=16 and not t.minute and not t.second:
            return t.hour
    old = {}
    try:
        saved = json.loads(path.read_text(encoding='utf-8'))
        if saved.get('city_id')=='2618944' and saved.get('date')==now.date().isoformat():
            for entry in saved['entries']:
                h=valid_hour(entry['row']); stamp=parse_time(entry['updated'])
                if h is not None and stamp<=now+dt.timedelta(minutes=10) and stamp.date()<=now.date():
                    old[h]=entry
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        old={}
    current = {}
    for r in raw['timeserie']:
        h=valid_hour(r)
        if h is None: continue
        if h in current: raise ValueError(f'Duplicate Byvejr hour {h}')
        current[h]={'row':r,'updated':updated.isoformat()}
    merged=dict(old)
    merged.update(current)
    cached_hours=sorted(set(old)-set(current))
    note=''
    if cached_hours:
        note='Earlier saved Byvejr forecasts (not observations): '+', '.join(f'{h:02d}:00 (update {parse_time(old[h]["updated"]):%H:%M %Z})' for h in cached_hours)+'. '
    try:
        path.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as f:
            tmp=Path(f.name)
            json.dump({'city_id':'2618944','date':now.date().isoformat(),'entries':[merged[h] for h in sorted(merged)]},f,ensure_ascii=False)
        try: tmp.replace(path)
        finally: tmp.unlink(missing_ok=True)
    except OSError as exc:
        note+=f'Local Byvejr cache could not be saved: {exc}. '
    for h in cached_hours:
        DIAGNOSTICS.append({'source':'DMI Byvejr cache','hour':h,'original_forecast_update':old[h]['updated']})
    return dict(raw,timeserie=[merged[h]['row'] for h in sorted(merged)]),note


def byvejr_summary(raw, now):
    updated=byvejr_update(raw,now)
    rows={}; notes=[]
    for r in raw['timeserie']:
        t=parse_time(r['localTimeIso'])
        if t.date()!=now.date() or not 8<=t.hour<=16 or t.minute or t.second: continue
        h=t.hour
        if h in rows: raise ValueError(f'Duplicate Byvejr hour {h}')
        symbol=r.get('symbol'); wind=bounded(r.get('windSpeed'),0,100); temp=bounded(r.get('temp'),-80,60)
        code=BYVEJR_SYMBOLS.get(symbol) if isinstance(symbol,int) and not isinstance(symbol,bool) else None
        if symbol in THUNDER_CODES:
            code=6; notes.append(f'{h:02d}:00 conventional thunder code {symbol}; not listed in DMI public icon legend')
        if wind is not None and wind>=24.5: code=6
        rows[h]=(code,temp,wind)
        DIAGNOSTICS.append({'source':'DMI Byvejr','hour':t.isoformat(),'symbol':symbol,'weather_code':code,'temp_c':temp,'wind_ms':wind})
    def category(hours):
        present=[rows[h][0] for h in hours if h in rows]
        if 6 in present: return 6
        if len(present)<math.ceil(len(hours)/2) or any(v is None for v in present): return None
        counts=Counter(present)
        return max(counts,key=lambda v:(counts[v],v))
    def average(hours,i):
        vals=[rows[h][i] for h in hours if h in rows and rows[h][i] is not None]
        return mean(vals) if len(vals)>=math.ceil(len(hours)/2) else None
    am,pm,day=range(8,12),range(12,17),range(8,17)
    for label, hours in [('AM',am),('PM',pm),('day',day)]:
        missing=[f'{h:02d}:00' for h in hours if h not in rows]
        if missing: notes.append(f'{label}: available {len(hours)-len(missing)}/{len(hours)} hours; missing '+', '.join(missing))
    for h,(code,temp,wind) in rows.items():
        if code is None: notes.append(f'{h:02d}:00 unknown/missing DMI symbol')
        if temp is None or wind is None: notes.append(f'{h:02d}:00 missing air temperature or wind')
    note=f'DMI Byvejr Kerteminde (city 2618944), updated {updated:%Y-%m-%d %H:%M:%S %Z}. Forecasts, not observed weather. '
    note+='Partial periods use available hours only (at least half required, except storm override). '
    if notes: note+='Coverage/quality: '+'; '.join(notes)+'. '
    return [category(am),category(pm),average(day,1),None,average(am,2),average(pm,2)],note

def fetch_weather(now,sample_dir):
    vals=[None]*6; notes=[]
    try:
        raw=json.loads((sample_dir/'dmi_byvejr.json').read_text(encoding='utf-8-sig')) if sample_dir else get_json(BYVEJR)
        cache_note=''
        if not sample_dir:
            raw,cache_note=merge_byvejr_cache(raw,now,byvejr_cache_path(now))
        vals,note=byvejr_summary(raw,now)
        note+=cache_note
        notes.append(('TEST: saved Byvejr data. ' if sample_dir else '')+note)
    except Exception as exc:
        notes.append(f'DMI Byvejr unavailable: {exc}')
        DIAGNOSTICS.append({'source':'DMI Byvejr','error':str(exc)})
    # Retain the former working source only for missing numeric fields.
    # Never substitute the old rainfall-based classification for icons.
    if any(vals[i] is None for i in (2,4,5)):
        try:
            backup,note=fetch_harmonie_weather(now,sample_dir)
            filled=[]
            for i in (2,4,5):
                if vals[i] is None and backup[i] is not None:
                    vals[i]=backup[i]; filled.append(COLUMNS[i])
            if filled: notes.append('HARMONIE numeric fallback for '+', '.join(filled)+'. '+note)
        except Exception as exc:
            notes.append(f'HARMONIE numeric fallback unavailable: {exc}')
    return vals,' '.join(notes)

def water_temperature(now,sample_dir):
    issues=[]
    try:
        if sample_dir: raw=json.loads((sample_dir/'dmi_water_temperature.json').read_text(encoding='utf-8-sig'))
        else: raw=get_json(OCEAN+'?'+urlencode({'parameterId':'tw','stationId':'28231','datetime':utc(now-dt.timedelta(hours=24))+'/'+utc(now),'limit':200,'sortorder':'observed,DESC'}))
        DIAGNOSTICS.append({'water_station':'28231','ocean_response':raw})
        candidates=[]
        for f in raw['features']:
            p=f['properties']; v=number(p.get('value'))
            if str(p.get('stationId'))!='28231' or p.get('parameterId')!='tw' or v is None or not -3<=v<=40: continue
            t=parse_time(p['observed'])
            if dt.timedelta(0)<=now-t<=dt.timedelta(hours=24): candidates.append((t,v))
        if candidates:
            t,v=max(candidates)
            return v,f'Measured water temperature, DMI Slipshavn II (OceanObs station 28231), {t:%Y-%m-%d %H:%M %Z}; regional proxy, not a Kerteminde harbour or enclosure measurement.'
        issues.append('No valid Slipshavn II measurement within 24 hours.'); DIAGNOSTICS.append({'water_station':'28231','ocean_observation_count':len(raw.get('features',[]))})
    except Exception as exc: issues.append(str(exc)); DIAGNOSTICS.append({'water_error':str(exc)})
    try:
        if sample_dir: raw=json.loads((sample_dir/'dmi_marine.json').read_text(encoding='utf-8-sig'))
        else: raw=get_json(edr_url('dkss_idw',(10.7000,55.4500),('water-temperature',),now-dt.timedelta(hours=3),now+dt.timedelta(hours=3)))
        DIAGNOSTICS.append({'marine_model':'dkss_idw','response':raw})
        candidates=[]
        for t,p in edr_rows(raw).items():
            v=number(p.get('water-temperature'))
            if v is not None and -3<=v<=40 and abs(t-now)<=dt.timedelta(hours=3): candidates.append((abs(t-now),t,v))
        if candidates:
            _,t,v=min(candidates)
            return v,f'No valid recent Slipshavn II observation available. MODELLED water temperature, DMI DKSS_IDW, offshore Kerteminde Bay (55.4500, 10.7000), valid {t:%Y-%m-%d %H:%M %Z}; not a harbour or enclosure measurement.'
    except Exception as exc: issues.append(str(exc)); DIAGNOSTICS.append({'water_error':str(exc)})
    issues.append('No valid marine model surface temperature in time window.')
    return None,'Water temperature unavailable. '+'; '.join(issues)

def pick_folder(args):
    if args.output_dir is not None: return args.output_dir
    try:
        import tkinter as tk
        from tkinter import filedialog
        root=tk.Tk(); root.withdraw()
    except Exception as exc:
        if getattr(sys, 'frozen', False):
            raise RuntimeError('Could not open the folder chooser: '+str(exc)) from exc
        dest=input('Output folder (blank to cancel): ').strip().strip('"')
    else:
        try: dest=filedialog.askdirectory(title='Choose folder for today’s Kerteminde report',mustexist=True,parent=root)
        finally: root.destroy()
    return Path(dest).expanduser() if dest else None

def copy_excel_row(row):
    # Native clipboard helpers persist after the app exits.
    if sys.platform == 'darwin':
        subprocess.run(['/usr/bin/pbcopy'],input=row.encode('utf-8'),check=True,timeout=10)
        return
    if sys.platform!='win32': raise RuntimeError('Automatic clipboard supported on macOS and Windows only')
    import os
    # Explicit UTF-16LE BOM prevents clip.exe guessing ASCII bytes as UTF-16.
    clip=Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32'/'clip.exe'
    subprocess.run([str(clip)],input=b'\xff\xfe'+row.encode('utf-16-le'),check=True,timeout=10,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))

def main():
    parser=argparse.ArgumentParser(description='Kerteminde daily water level and weather report. No messages are sent.')
    parser.add_argument('--output-dir',type=Path,help='Skip folder dialog; useful for scheduled runs')
    parser.add_argument('--sample-dir',type=Path,help='Read saved DMI JSON and optional weather fixtures; no network calls')
    parser.add_argument('--no-weather',action='store_true',help='Skip DMI weather and water temperature queries')
    parser.add_argument('--copy',action='store_true',help='Copy Excel row on command-line runs (macOS and Windows)')
    parser.add_argument('--no-copy',action='store_true',help='Do not copy the Excel row')
    args=parser.parse_args()
    manual = args.output_dir is None
    output=pick_folder(args)
    if output is None:
        print('Cancelled; no files saved.')
        return
    output.mkdir(parents=True,exist_ok=True)
    og,obs=load('observations',args.sample_dir)
    fg,fc=load('forecast',args.sample_dir)
    now=max(og,fg) if args.sample_dir else dt.datetime.now(TZ)
    last=max(t for t in obs if t<=now)
    if not args.sample_dir:
        for name,stamp in [('forecast',fg),('observations',og),('latest measurement',last)]:
            if not dt.timedelta(minutes=-5)<=now-stamp<=dt.timedelta(hours=2):
                raise ValueError(f'Stale or future-dated {name}: {stamp}')
    start=now.replace(hour=8,minute=0,second=0,microsecond=0)
    window=[]
    for i in range(49):
        t=start+dt.timedelta(minutes=10*i)
        if t<=now and t in obs:
            window.append((t,obs[t],'Measured'))
        elif t in fc:
            window.append((t,fc[t],'Forecast'))
        else:
            window.append((t,None,'Unavailable'))
    weather=[None]*6
    weather_note='Weather skipped.'
    water_note='Water temperature skipped.'
    if not args.no_weather:
        try:
            weather,weather_note=fetch_weather(now,args.sample_dir)
        except Exception as exc:
            weather_note=f'DMI weather unavailable: {exc}'
        try:
            weather[3],water_note=water_temperature(now,args.sample_dir)
        except Exception as exc:
            water_note=f'DMI water temperature unavailable: {exc}'
    report=io.StringIO()
    with contextlib.redirect_stdout(report):
        write_report(args,now,last,obs,fg,window)
        print('\nWeather and temperatures (Kerteminde, local time):')
        for i,(name,value) in enumerate(zip(COLUMNS,weather)):
            if value is None:
                display='N/A'
            elif i<2:
                display=f'{value} - {LABELS[value]}'
            else:
                display=f'{value:.1f}'
            print(f'{name}: {display}')
        print('\n'+weather_note)
        print(water_note)
        print('Weather categories: 1 Sunny; 2 Partly cloudy; 3 Cloudy; 4 Rain; 5 Snow; 6 Storm.')
        print('AM: 08:00–11:00; PM: 12:00–16:00. Most frequent category from DMI Byvejr icons; ties use higher category. Storm/thunder takes priority; storm also if sustained wind >=24.5 m/s. Fog counts as cloudy; sleet counts as snow. Clear night counts as sunny (category label only). Code 6 is not an official warning. Unknown symbols are not guessed.')
        print('Air temperature: mean of available hourly forecast values 08–16; wind: mean of available AM/PM hourly windSpeed values. At least half of planned samples required. Coverage limitations and any HARMONIE numeric fallback are stated above.')
        print('Data source: DMI, adapted and aggregated. https://www.dmi.dk/frie-data')
        print('Weather: '+BYVEJR+' ; water temperature: https://www.dmi.dk/friedata/dokumentation/apis/oceanographic-observation-and-tidewater-api')
    stem=now.strftime('%Y-%m-%d')+('_TEST' if args.sample_dir else '')
    suffixes=('waterlevel_report.txt','waterlevel_graph.png','weather.csv','weather_excel_row.txt','dmi_diagnostics.json')
    if any((output/f'{stem}_{suffix}').exists() for suffix in suffixes):
        base_stem=stem+'_'+now.strftime('%H%M%S')
        stem=base_stem
        counter=2
        while any((output/f'{stem}_{suffix}').exists() for suffix in suffixes):
            stem=f'{base_stem}_{counter}'
            counter+=1
        print('Existing report preserved; new files use a time suffix.')
    report_path=output/f'{stem}_waterlevel_report.txt'
    graph_path=output/f'{stem}_waterlevel_graph.png'
    csv_path=output/f'{stem}_weather.csv'
    row_path=output/f'{stem}_weather_excel_row.txt'
    vals=['' if v is None else str(v) if i<2 else f'{v:.1f}'.replace('.',',') for i,v in enumerate(weather)]
    diagnostic_path=output/f'{stem}_dmi_diagnostics.json'
    diagnostic_path.write_text(json.dumps(DIAGNOSTICS,indent=2,ensure_ascii=False),encoding='utf-8')
    report_path.write_text(report.getvalue(),encoding='utf-8')
    with csv_path.open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f,delimiter=';')
        writer.writerow(COLUMNS)
        writer.writerow(vals)
    row_path.write_text('\t'.join(vals)+'\n',encoding='utf-8')
    print(report.getvalue(),end='')
    graph_ok=False
    try:
        plot_graph(window,now,fg,graph_path,bool(args.sample_dir))
        graph_ok=True
        print(f'Graph saved: {graph_path}')
    except Exception as exc:
        print(f'Graph not saved: {exc}')
    print(f'Report saved: {report_path}\nWeather CSV: {csv_path}\nExcel row: {row_path}\nDMI diagnostics: {diagnostic_path}')
    if any(v is None for v in weather):
        print('Some weather fields are missing; blank CSV cells are intentional.')
    clipboard='Not copied (automatic clipboard is for manual live runs on macOS and Windows).'
    if not args.no_copy and not args.sample_dir and (manual or args.copy):
        if all(v is None for v in weather):
            clipboard='No weather data: clipboard left unchanged. Do not paste old values.'
        else:
            try:
                copy_excel_row('\t'.join(vals))
                shortcut = 'Cmd+V' if sys.platform == 'darwin' else 'Ctrl+V'
                clipboard=f'Excel row copied. Select column C in the correct row and press {shortcut}.'
            except Exception as exc:
                clipboard=f'Clipboard unavailable: {exc}. Use the saved Excel row text file.'
    print(clipboard)
    return {'output':str(output),'missing':[name for name,v in zip(COLUMNS,weather) if v is None], 'report':str(report_path),'clipboard':clipboard,'graph_ok':graph_ok}

if __name__=='__main__':
    try:
        main()
    except Exception as exc:
        raise SystemExit(f'Report failed: {exc}') from exc
