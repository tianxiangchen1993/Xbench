import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import AutoMinorLocator

def run(records,config,out):
    p=out/'figures';p.mkdir(); figures=[]
    plt.rcParams.update({'font.family':'DejaVu Sans','font.size':10,'axes.linewidth':1,'pdf.fonttype':42,'svg.fonttype':'none'})
    samples=sorted({r['sample'] for r in records}); colors={s:plt.get_cmap('tab10')(i%10) for i,s in enumerate(samples)}
    specs=[('CV','cv_last_cycles','CV: last observed cycle(s)'),('LSV','lsv_pre','LSV: pre-CP candidates'),('LSV','lsv_post','LSV: post-CP candidates'),('CP','cp','CP: raw potential vs recorded time')]
    for typ,name,title in specs:
        subset=[r for r in records if r['type']==typ and (typ!='LSV' or r['role']==('post_cp' if name=='lsv_post' else 'pre_cp_candidate'))]
        if not subset:continue
        fig,ax=plt.subplots(figsize=(6.6,4.4)); seen={}
        for r in subset:
            d=r['df'];s=r['sample'];seen[s]=seen.get(s,0)+1; label=s if seen[s]==1 else f'{s} ({seen[s]})'
            if typ=='CP': x=d.time_s/3600;y=d.potential_V; xl='Recorded time (h)';yl='Potential (V, as exported)'
            else:
                if typ=='CV':d=d[d.cycle>d.cycle.max()-config['cv_plot_last_cycles']]
                x=d.potential_V;y=d.current_A*1000;xl='Potential (V, as exported)';yl='Current (mA)'
            ax.plot(x,y,label=label,color=colors[s],lw=1.4,ls='--' if seen[s]>1 else '-')
        ax.set(xlabel=xl,ylabel=yl,title=title);ax.tick_params(direction='in',top=True,right=True);ax.xaxis.set_minor_locator(AutoMinorLocator());ax.yaxis.set_minor_locator(AutoMinorLocator());ax.legend(frameon=False,ncol=2,fontsize=8);fig.tight_layout()
        for ext in ('png','svg'):fig.savefig(p/f'{name}.{ext}',dpi=config['plot_dpi'])
        plt.close(fig);figures.append(f'figures/{name}.png')
    # Individual before/after comparisons avoid pooling samples.
    for sample in samples:
        subset=[r for r in records if r['sample']==sample and r['type']=='LSV']; roles={r['role'] for r in subset}
        if len(roles)<2:continue
        fig,ax=plt.subplots(figsize=(6.2,4.2))
        for r in subset:
            d=r['df'];ax.plot(d.potential_V,d.current_A*1000,label=r['source'].split('/')[-1],lw=1.4,ls='--' if r['role']=='post_cp' else '-')
        ax.set(xlabel='Potential (V, as exported)',ylabel='Current (mA)',title=f'{sample}: filename-based before/after candidates');ax.legend(frameon=False);fig.tight_layout()
        name=f'pair_{subset[0]["id"].split("_")[0]}'
        for ext in ('png','svg'):fig.savefig(p/f'{name}.{ext}',dpi=config['plot_dpi'])
        plt.close(fig);figures.append(f'figures/{name}.png')
    return figures
