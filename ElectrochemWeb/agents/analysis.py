import numpy as np
import pandas as pd

def num(d,k):
    try:return float(d[k])
    except (KeyError,ValueError,TypeError):return None

def run(records,config,out):
    metrics=[]; probes=config['lsv_probe_potentials_V']; qc=[]
    for r in records:
        d=r['df']; m=r['metadata']; t=r['type']; flags=list(r['flags']); base={'id':r['id'],'sample':r['sample'],'type':t,'role':r['role'],'n_points':len(d),'source':r['source']}
        if t=='CP':
            target=num(m,'T1 (s)'); last=float(d.time_s.iloc[-1]); current=num(m,'i1 (V)')
            # CHI export labels i1 (V) despite the multi-current technique; preserve ambiguity.
            frac=last/target if target and target>0 else None
            if frac is not None and frac<config['cp_target_fraction']:flags.append('CP_SHORTER_THAN_PROGRAMMED')
            if not config['cp_current_unit_confirmed']:flags.append('CP_SETPOINT_UNIT_UNVERIFIED')
            base.update(last_time_s=last,target_time_s=target,completion_fraction=frac,cp_setpoint_raw=current,cp_setpoint_header='i1 (V)',first_potential_V=float(d.potential_V.iloc[0]),last_potential_V=float(d.potential_V.iloc[-1]),delta_potential_V=float(d.potential_V.iloc[-1]-d.potential_V.iloc[0]))
        elif t=='LSV':
            base.update(scan_rate_V_s=num(m,'Scan Rate (V/s)'),comp_R_ohm=num(m,'Comp R (ohm)'),potential_min_V=float(d.potential_V.min()),potential_max_V=float(d.potential_V.max()))
            if config['ir_correction_status']=='unknown':flags.append('IR_STATUS_UNVERIFIED')
            if 'LSV_NONMONOTONIC' not in flags and 'NONFINITE' not in flags and 'UNPARSED_ROWS' not in flags:
                a=d.sort_values('potential_V'); x=a.potential_V.to_numpy(); y=a.current_A.to_numpy()
                for e in probes:
                    base[f'I_mA_at_{e:g}V']=float(np.interp(e,x,y)*1000) if x[0]<=e<=x[-1] else None
        else:
            base.update(scan_rate_V_s=num(m,'Scan Rate (V/s)'),observed_segments=int(d.segment.max()),nominal_segments=num(m,'Segment'),current_min_A=float(d.current_A.min()),current_max_A=float(d.current_A.max()))
            if int(d.segment.max())%2:flags.append('CV_LAST_CYCLE_INCOMPLETE')
        if not config['potential_reference']:flags.append('REFERENCE_UNSPECIFIED')
        base['qc_flags']=' | '.join(flags); metrics.append(base)
        for f in flags:qc.append({'id':r['id'],'source':r['source'],'flag':f})
    df=pd.DataFrame(metrics); df.to_csv(out/'metrics.csv',index=False)
    pd.DataFrame(qc,columns=['id','source','flag']).to_csv(out/'qc_flags.csv',index=False)
    # Pair all pre candidates without implicitly choosing one or averaging repeats.
    pairs=[]
    for sample in sorted({r['sample'] for r in records}):
        pre=[r for r in metrics if r['sample']==sample and r['role']=='pre_cp_candidate']; post=[r for r in metrics if r['sample']==sample and r['role']=='post_cp']
        for a in pre:
            for b in post:
                for e in probes:
                    k=f'I_mA_at_{e:g}V'; x=a.get(k); y=b.get(k)
                    pairs.append({'sample':sample,'pre_id':a['id'],'post_id':b['id'],'potential_V':e,'pre_mA':x,'post_mA':y,'delta_mA':y-x if x is not None and y is not None else None,'status':'filename_candidate_pair_unverified'})
    pd.DataFrame(pairs,columns=['sample','pre_id','post_id','potential_V','pre_mA','post_mA','delta_mA','status']).to_csv(out/'lsv_candidate_pairs.csv',index=False)
    return df
