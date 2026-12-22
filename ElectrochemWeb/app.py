from pathlib import Path, PurePosixPath
import json, uuid, zipfile, shutil, hashlib, datetime, sys, os, subprocess, threading, math
import numpy as np
import pandas as pd
from fastapi import FastAPI, File, Form, UploadFile, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from ingest import load
from agents import analysis, plotting, reporting, integration
import plotly
ROOT=Path(__file__).resolve().parent
RUNS=ROOT/'workspace'; RUNS.mkdir(exist_ok=True)
app=FastAPI(title='Electrochem Research Studio', docs_url=None, redoc_url=None)
lock=threading.Lock()
@app.middleware('http')
async def local_only(request:Request, call_next):
    # Loopback-only browser app. Reject foreign Origin and Host, including DNS rebinding.
    host=request.headers.get('host','').split(':')[0]
    origin=request.headers.get('origin')
    if host not in ('127.0.0.1','localhost','testserver') or (origin and origin not in ('http://127.0.0.1:8765','http://localhost:8765','http://testserver')):
        return JSONResponse({'detail':'Local application only'},status_code=403)
    response=await call_next(request)
    response.headers['X-Content-Type-Options']='nosniff'
    return response
app.mount('/static',StaticFiles(directory=ROOT/'static'),name='static')
@app.get('/')
def home():return FileResponse(ROOT/'static/index.html')
@app.get('/plotly.js')
def plotly_js():return FileResponse(Path(plotly.__file__).parent/'package_data/plotly.min.js',media_type='application/javascript')
def run_dir(run_id):
    try: uid=uuid.UUID(run_id)
    except ValueError:raise HTTPException(404,'Unknown analysis')
    d=RUNS/str(uid)
    if not (d/'summary.json').is_file():raise HTTPException(404,'Unknown analysis')
    return d
def validate_zip(p):
    try:
        with zipfile.ZipFile(p) as z:
            infos=z.infolist(); names=[i.filename for i in infos]
            if len(infos)>5000 or sum(i.file_size for i in infos)>300*1024**2:raise ValueError('Archive exceeds expanded size or file-count limit')
            if len(set(names))!=len(names):raise ValueError('Duplicate archive member names')
            for i in infos:
                n=PurePosixPath(i.filename.replace('\\','/'))
                if n.is_absolute() or '..' in n.parts or ':' in i.filename or i.flag_bits&1:raise ValueError('Unsafe or encrypted archive member')
                if i.file_size>50*1024**2:raise ValueError('Individual member exceeds 50 MB')
            if not any(n.lower().endswith('.txt') for n in names):raise ValueError('ZIP has no CHI text exports')
    except (zipfile.BadZipFile,ValueError) as e:raise HTTPException(400,str(e))
def config_from(raw):
    c=json.loads((ROOT/'config.json').read_text())
    try:
        d=json.loads(raw)
        for k in ['reaction','potential_reference','electrolyte']:
            v=d.get(k); c[k]=str(v).strip()[:200] if v else None
        for k in ['pH','temperature_K','electrode_area_cm2']:
            v=d.get(k); c[k]=float(v) if v not in ('',None) else None
            if c[k] is not None and not math.isfinite(c[k]):raise ValueError(k)
        if c['electrode_area_cm2'] is not None and c['electrode_area_cm2']<=0:raise ValueError('Area must be positive')
        if c['temperature_K'] is not None and c['temperature_K']<=0:raise ValueError('Temperature must be positive')
        c['lsv_probe_potentials_V']=sorted(set(float(x) for x in d.get('lsv_probe_potentials_V',c['lsv_probe_potentials_V'])))
        if len(c['lsv_probe_potentials_V'])>20 or not all(math.isfinite(x) for x in c['lsv_probe_potentials_V']):raise ValueError('Maximum 20 finite probe potentials')
        c['cv_plot_last_cycles']=int(d.get('cv_plot_last_cycles',1))
        if not 1<=c['cv_plot_last_cycles']<=100:raise ValueError('CV cycles must be 1–100')
        c['cp_target_fraction']=float(d.get('cp_target_fraction',.99))
        if not 0<c['cp_target_fraction']<=1:raise ValueError('CP threshold must be between 0 and 1')
        c['ir_correction_status']=d.get('ir_correction_status','unknown')
        if c['ir_correction_status'] not in ('unknown','confirmed_applied','confirmed_not_applied'):raise ValueError('Invalid iR status')
        c['cp_current_unit_confirmed']=d.get('cp_current_unit_confirmed') is True
    except (TypeError,ValueError,AttributeError) as e:raise HTTPException(400,f'Invalid settings: {e}')
    return c
def csv_records(p):return json.loads(pd.read_csv(p).to_json(orient='records'))
def make_zip(d, kind):
    p=d/f'{kind}.zip'; out=d/'results'
    with zipfile.ZipFile(p,'w',zipfile.ZIP_DEFLATED) as z:
        for f in (out if kind=='results' else out/'origin_import').rglob('*'):
            if f.is_file():z.write(f,str(f.relative_to(out)))
        if kind=='origin':
            z.write(ROOT/'origin_import.py','origin_import.py')
            z.writestr('README.txt','Windows with installed Origin/OriginPro and Python:\npython -m pip install originpro pandas\npython origin_import.py origin_import new_project.opju\nNative Origin automation has not been verified on this system.\n')
    return p
@app.post('/api/analyze')
def analyze(config:str=Form('{}'),demo:bool=Form(False),file:UploadFile|None=File(None)):
    c=config_from(config); rid=str(uuid.uuid4()); d=RUNS/rid; d.mkdir(); p=d/'input.zip'; out=d/'results';out.mkdir()
    try:
        if demo:shutil.copyfile(ROOT/'demo/synthetic.zip',p); source='synthetic.zip (bundled example)'
        elif file:
            source=Path(file.filename or 'upload.zip').name
            with p.open('wb') as f:
                size=0
                while chunk:=file.file.read(1024*1024):
                    size+=len(chunk)
                    if size>100*1024**2:raise HTTPException(413,'Upload exceeds 100 MB')
                    f.write(chunk)
        else:raise HTTPException(400,'Upload a CHI ZIP or choose the example')
        validate_zip(p)
        records,failures=load(p)
        if not records:raise HTTPException(422,{'message':'No supported CHI datasets','failures':failures})
        with lock:
            metrics=analysis.run(records,c,out); figs=plotting.run(records,c,out); manifest=integration.run(records,c,out); reporting.run(records,metrics,failures,figs,c,out)
        provenance={'harness_version':'0.2.0','run_id':rid,'source':source,'source_sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'run_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'config':c,'records':[{k:v for k,v in r.items() if k!='df'} for r in records],'parse_failures':failures}
        (out/'provenance.json').write_text(json.dumps(provenance,ensure_ascii=False,indent=2),encoding='utf-8')
        (out/'output_hashes.json').write_text(json.dumps({str(f.relative_to(out)):hashlib.sha256(f.read_bytes()).hexdigest() for f in out.rglob('*') if f.is_file()},indent=2),encoding='utf-8')
        summary={'id':rid,'source':source,'count':len(records),'samples':sorted(set(r['sample'] for r in records)),'counts':{t:sum(r['type']==t for r in records) for t in ['CV','LSV','CP']},'failures':failures,'metrics':csv_records(out/'metrics.csv'),'qc':csv_records(out/'qc_flags.csv'),'pairs':csv_records(out/'lsv_candidate_pairs.csv'),'manifest':manifest,'figures':figs,'config':c,'origin_windows':sys.platform=='win32'}
        (d/'summary.json').write_text(json.dumps(summary,ensure_ascii=False),encoding='utf-8')
        make_zip(d,'results');make_zip(d,'origin')
        return summary
    except HTTPException:
        shutil.rmtree(d,ignore_errors=True);raise
    except Exception as e:
        shutil.rmtree(d,ignore_errors=True);raise HTTPException(500,f'Analysis failed: {e}')
@app.get('/api/runs')
def list_runs():
    items=[]
    for d in RUNS.iterdir():
        if (d/'summary.json').exists():
            s=json.loads((d/'summary.json').read_text(encoding='utf-8'));items.append({k:s[k] for k in ['id','source','count']})
    return items[::-1]
@app.get('/api/runs/{rid}')
def get_run(rid:str):return json.loads((run_dir(rid)/'summary.json').read_text(encoding='utf-8'))
@app.get('/api/runs/{rid}/curve/{record_id}')
def curve(rid:str,record_id:str):
    d=run_dir(rid); s=json.loads((d/'summary.json').read_text(encoding='utf-8')); m=next((m for m in s['manifest'] if m['id']==record_id),None)
    if not m:raise HTTPException(404,'Unknown record')
    df=pd.read_csv(d/'results/origin_import'/m['file']);return {'columns':list(df.columns),'data':{k:json.loads(df[k].to_json(orient='values')) for k in df.columns}}
@app.get('/api/runs/{rid}/download/{kind}')
def download(rid:str,kind:str):
    d=run_dir(rid)
    files={'results':d/'results.zip','origin':d/'origin.zip','metrics':d/'results/metrics.csv','qc':d/'results/qc_flags.csv','pairs':d/'results/lsv_candidate_pairs.csv','provenance':d/'results/provenance.json','opju':d/'electrochem.opju'}
    p=files.get(kind)
    if not p or not p.is_file():raise HTTPException(404,'File unavailable')
    return FileResponse(p,filename=p.name)
@app.get('/api/runs/{rid}/report/{name:path}')
def report(rid:str,name:str):
    out=run_dir(rid)/'results'; p=(out/name).resolve()
    if not p.is_relative_to(out.resolve()) or not p.is_file() or (name!='report.html' and (not name.startswith('figures/') or p.suffix not in ('.png','.svg'))):raise HTTPException(404,'File unavailable')
    return FileResponse(p)
@app.post('/api/runs/{rid}/origin')
def origin(rid:str):
    d=run_dir(rid); p=d/'electrochem.opju'
    if sys.platform!='win32':raise HTTPException(409,'Origin automation requires Windows with Origin/OriginPro installed')
    summary=json.loads((d/'summary.json').read_text(encoding='utf-8'))
    cv_cycles=str(summary.get('config',{}).get('cv_plot_last_cycles',1))
    with lock:
        p.unlink(missing_ok=True)
        try:
            r=subprocess.run([sys.executable,str(ROOT/'origin_import.py'),str(d/'results/origin_import'),str(p),'--cv-cycles',cv_cycles],capture_output=True,text=True,timeout=300)
        except subprocess.TimeoutExpired:raise HTTPException(504,'Origin automation timed out; inspect the Origin session')
    if r.returncode or not p.is_file():raise HTTPException(500,(r.stderr or r.stdout or 'Origin project not created')[-1500:])
    return {'status':'created'}
if __name__=='__main__':
    import uvicorn
    uvicorn.run(app,host='127.0.0.1',port=8765)
