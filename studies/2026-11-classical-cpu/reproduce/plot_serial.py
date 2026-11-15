"""Draw the family and matched-time figures from the audited single-worker CSV."""
import argparse
import csv
from collections import defaultdict, Counter
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

INK = "#203943"
SLATE = "#465D67"
TEAL = "#176D65"
BLUE = "#346384"
FAMILIES = [('layered','Layered'),('er','Erdős–Rényi'),('scale_free','Scale-free'),
            ('blocks','Block'),('copying','Copying')]
OUTCOMES = [('Pass',TEAL),('Rejected graph','#B25330'),('Fit error','#795778'),('Timeout','#E9C770')]
STATUS = {'pass':'Pass','class_rejected':'Rejected graph','invalid_graph':'Rejected graph',
          'fit_failed':'Fit error','timeout':'Timeout'}
NAMES = {'andrey':'Andrey','tetrad':'Tetrad'}
GROUPS = [('PC','causal-learn'),('PC','andrey'),('RFCI','pcalg'),('RFCI','tetrad'),
          ('FCI','causal-learn'),('FCI+','pcalg')]

def new_figure(height):
    fig,ax=plt.subplots(figsize=(7.8,height))
    ax.set_axisbelow(True)
    ax.spines[:].set_visible(False)
    ax.tick_params(axis='both',length=0,color=SLATE,labelcolor=INK)
    return fig,ax

def family_plot(rows,path):
    fig,ax=new_figure(2.65)
    fig.subplots_adjust(left=.184,right=.795,bottom=.045,top=.78)
    field='outcome'
    ys=range(5)
    ax.set(ylim=(4.51,-.62),xlim=(0,110),xticks=[])
    ax.set_yticks(ys,[name for _,name in FAMILIES],fontsize=10.4,weight='bold')
    ax.tick_params(axis='y',pad=10)
    fig.legend(handles=[Patch(facecolor=col,label=lab) for lab,col in OUTCOMES],
               loc='upper left',bbox_to_anchor=(.16,.985),ncol=4,frameon=False,
               labelcolor=INK,fontsize=9.7,handlelength=.95,columnspacing=1.55)
    for y,(key,_) in enumerate(FAMILIES):
        sel=[r for r in rows if r['family']==key]
        counts=Counter(STATUS[r[field]] for r in sel)
        by_input=defaultdict(list)
        for r in sel: by_input[r['dataset_id']].append(r)
        assert len(sel)==110 and len(by_input)==5 and all(len(x)==22 for x in by_input.values())
        successes=[sum(r[field]=='pass' for r in g) for g in by_input.values()]
        bounds=f'{min(successes)}–{max(successes)}' if min(successes)!=max(successes) else str(min(successes))
        ax.text(1.15,y,bounds,transform=ax.get_yaxis_transform(),ha='center',va='center',
                fontsize=10.3,color=INK,weight='bold')
        x=0
        for lab,col in OUTCOMES:
            n=counts[lab]
            if n:
                ax.barh(y,n,left=x,height=.56,color=col)
                if n<6:
                    ax.annotate(str(n),(x+n/2,y-.26),xytext=(0,3),
                                textcoords='offset points',va='bottom',ha='center',fontsize=8.3,
                                color=col,weight='bold')
                else:
                    ax.text(x+n/2,y,str(n),ha='center',va='center',fontsize=10,
                            weight='bold',color=INK if lab=='Timeout' else 'white')
                x+=n
    ax.text(1.15,1.045,'Passes per graph',ha='center',va='bottom',transform=ax.transAxes,
            fontsize=9.1,color=SLATE)
    fig.savefig(path,bbox_inches='tight',pad_inches=.055,metadata={'Title':'Run outcomes by SCMGen graph family'})
    plt.close(fig)

def time_plot(rows,path):
    fig,ax=new_figure(3.25)
    fig.subplots_adjust(left=.226,right=.972,bottom=.18,top=.84)
    ax.set_xscale('log',base=2)
    ticks=[.5,1,2,4,8,16,32]
    ax.set_xticks(ticks,[f'{x:g}×' for x in ticks]);ax.set_xlim(.38,43.5)
    ax.set_ylim(5.55,-.6)
    ax.grid(axis='x',color='#d9e2e3',lw=.6);ax.axvline(1,color='#68777d',lw=1.6)
    idx={(r['algorithm'],r['dataset_id']):r for r in rows if r['library']=='whydra'}
    groups=defaultdict(list)
    for r in rows:
        if r['library']=='whydra': continue
        w=idx[r['algorithm'],r['dataset_id']]
        if r['outcome']==w['outcome']=='pass' and r['graph_hash'] and r['graph_hash']==w['graph_hash']:
            groups[r['algorithm'],r['library']].append((r,w))
    assert set(groups)==set(GROUPS) and sum(map(len,groups.values()))==47
    for y,key in enumerate(GROUPS):
        for field,dy,col in [('fit_seconds',-.175,BLUE),('wall_seconds',.175,TEAL)]:
            v=median(float(peer[field])/float(w[field]) for peer,w in groups[key])
            ax.barh(y+dy,v-1,left=1,height=.235,color=col,zorder=2)
            ax.annotate(f'{v:.2f}×',(v,y+dy),xytext=(3 if v>=1 else -3,0),textcoords='offset points',
                        ha='left' if v>=1 else 'right',va='center',color=col,weight='bold',fontsize=8.6)
    ax.set_yticks(range(6),[f'{a} · {NAMES.get(l,l)}   ({len(groups[a,l])})' for a,l in GROUPS],
                  fontsize=9.4)
    fig.legend(handles=[Patch(color=BLUE,label='Fit only'),Patch(color=TEAL,label='End-to-end')],
               bbox_to_anchor=(.22,.995),loc='upper left',ncol=2,frameon=False,fontsize=9.5,
               labelcolor=INK,handlelength=1.0)
    ax.set_xlabel('Peer time ÷ Whydra time',fontsize=10.2,color=INK,labelpad=7)
    fig.savefig(path,bbox_inches='tight',pad_inches=.055,metadata={'Title':'Single-worker time relative to Whydra'})
    plt.close(fig)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('serial_csv',type=Path);parser.add_argument('output_dir',type=Path)
    args=parser.parse_args()
    with args.serial_csv.open(newline='') as f: rows=list(csv.DictReader(f))
    args.output_dir.mkdir(exist_ok=True,parents=True)
    plt.rcParams.update({'pdf.fonttype':42,'font.family':'DejaVu Sans'})
    family_plot(rows,args.output_dir/'01-graph-families.pdf')
    time_plot(rows,args.output_dir/'02-single-worker-time.pdf')
