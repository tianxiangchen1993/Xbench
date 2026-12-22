from pathlib import Path, PurePosixPath
import zipfile, hashlib, re, json
import numpy as np
import pandas as pd

ROW = re.compile(r'^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*,\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*$')
TYPES={'Cyclic Voltammetry':'CV','Linear Sweep Voltammetry':'LSV','Multi-Current Steps':'CP'}
def load(source):
    source=Path(source)
    if source.is_dir():
        items={p.relative_to(source).as_posix():p.read_bytes() for p in source.rglob('*') if p.is_file() and p.suffix.lower() in ('.txt','.bin')}
    else:
        with zipfile.ZipFile(source) as z:
            items={n:z.read(n) for n in z.namelist() if PurePosixPath(n).suffix.lower() in ('.txt','.bin')}
    records=[]; failures=[]
    for name, raw in sorted(items.items()):
        if not name.lower().endswith('.txt'):continue
        try:
            lines=raw.decode('utf-8-sig',errors='replace').splitlines(); typ=TYPES[lines[1].strip()]
            header='Time/sec, Potential/V' if typ=='CP' else 'Potential/V, Current/A'
            start=next(i for i,l in enumerate(lines) if l.strip()==header)
            meta={k.strip():v.strip() for l in lines[:start] if '=' in l for k,v in [l.split('=',1)]}
            nums=[]; bad=[]
            for i,l in enumerate(lines[start+1:],start+2):
                if not l.strip():continue
                m=ROW.fullmatch(l)
                if m:nums.append([float(x) for x in m.groups()])
                else:bad.append(i)
            if not nums:raise ValueError('No numeric data rows')
            p=PurePosixPath(name); sample=p.parent.name; stem=p.stem
            rid=re.sub(r'[^A-Za-z0-9_-]','_',sample+'_'+stem)+'_'+hashlib.sha256(name.encode()).hexdigest()[:8]
            role='post_cp' if typ=='LSV' and 'after' in stem.lower() else 'pre_cp_candidate' if typ=='LSV' else typ.lower()
            cols=['time_s','potential_V'] if typ=='CP' else ['potential_V','current_A']
            df=pd.DataFrame(nums,columns=cols); flags=[]
            if bad:flags.append('UNPARSED_ROWS')
            if not np.isfinite(df.to_numpy()).all():flags.append('NONFINITE')
            if typ=='CP' and (np.diff(df.time_s)<=0).any():flags.append('TIME_NOT_STRICTLY_INCREASING')
            if typ=='LSV' and not ((np.diff(df.potential_V)>0).all() or (np.diff(df.potential_V)<0).all()):flags.append('LSV_NONMONOTONIC')
            if typ=='CV':
                # Infer sweeps from actual change in scan direction, not filename or Results block.
                delta=np.diff(df.potential_V.to_numpy()); sign=np.sign(delta)
                nz=np.flatnonzero(sign); switches=[]
                for a,b in zip(nz[:-1],nz[1:]):
                    if sign[a]!=sign[b]:switches.append(b)
                # Turning point belongs to the new segment; rows are never duplicated.
                df['segment']=np.searchsorted(switches,np.arange(len(df)),side='right')+1
                df['cycle']=(df.segment+1)//2
                expected=int(float(meta.get('Segment','0')))
                if expected and df.segment.max()!=expected:flags.append('CV_SEGMENT_COUNT_MISMATCH')
            pair=next((n for n in items if n.lower()==str(p.with_suffix('.bin')).lower()),None)
            if not pair:flags.append('BIN_PAIR_MISSING')
            records.append({'id':rid,'sample':sample,'source':name,'sha256':hashlib.sha256(raw).hexdigest(),'binary_source':pair,'binary_sha256':hashlib.sha256(items[pair]).hexdigest() if pair else None,'type':typ,'role':role,'instrument':next((l.split(':',1)[1].strip() for l in lines if l.startswith('Instrument Model:')),None),'header_timestamp':lines[0],'metadata':meta,'unparsed_lines':bad,'flags':flags,'df':df})
        except Exception as exc:failures.append({'source':name,'error':str(exc)})
    return records, failures
