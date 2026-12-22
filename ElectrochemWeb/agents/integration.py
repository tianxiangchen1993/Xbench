import json
import pandas as pd

def run(records,config,out):
    dest=out/'origin_import';dest.mkdir(); manifest=[]
    for r in records:
        d=r['df']; f=dest/f'{r["id"]}.csv';d.to_csv(f,index=False)
        manifest.append({'id':r['id'],'sample':r['sample'],'type':r['type'],'role':r['role'],'file':f.name,'source':r['source'],'columns':list(d.columns)})
    (dest/'manifest.json').write_text(json.dumps(manifest,indent=2,ensure_ascii=False),encoding='utf-8')
    return manifest
