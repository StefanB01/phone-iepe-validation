import json, numpy as np
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
# Figures 12 to 15 of the article (final tests V1, V2, V3 and the vertical calibration).
# Inputs: the analysis files of the lab scripts. By default the files from the original analysis in
# expected_results/analysis/; after reproduce.py, the newly computed files (reproduced/<version>/input_map.json).
import os, json as _json
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# the input map of reproduce.py (REPRODUCED_MAP, else the English run, else the original run)
_MAP = os.environ.get("REPRODUCED_MAP") or next((p for p in (os.path.join(ROOT, "reproduced", v, "input_map.json")
                                                for v in ("english", "original")) if os.path.exists(p)), "")
OUT = os.path.join(ROOT, "article", "out"); os.makedirs(OUT, exist_ok=True)
def F(name):
    """Path of an analysis file: the reproduced one if reproduce.py made it, else the original."""
    if os.path.exists(_MAP):
        m = _json.load(open(_MAP, encoding="utf-8"))
        if name in m:
            return m[name]
    return os.path.join(ROOT, "expected_results", "analysis", name)
BG="#fcfcfb"; GR="#86857f"; AXC="#bdbcb6"; BAND="#efeeea"; Y="#ee6a33"; X="#2b77d6"; Z="#7a4fc2"; TXT="#55544f"
plt.rcParams.update({"font.family":"DejaVu Sans","font.size":9,"axes.facecolor":BG,"figure.facecolor":BG,
  "axes.edgecolor":AXC,"axes.labelcolor":TXT,"xtick.color":TXT,"ytick.color":TXT,"axes.spines.top":False,
  "axes.spines.right":False,"axes.grid":True,"axes.grid.axis":"y","grid.color":"#e4e3df","grid.linewidth":0.8})
COL={"x":X,"y":Y,"z":Z}; AX={"x":0,"y":1,"z":2}
BANDS=["0.4-2.5","2.5-5.0","5.0-7.5","7.5-10.0","10.0-14.0","14.0-20.0","20.0-28.0","28.0-40.0","40.0-50.0"]
LAB=["0.4–2.5","2.5–5","5–7.5","7.5–10","10–14","14–20","20–28","28–40","40–50"]
def runs(f): return [r for r in json.load(open(F(f)))["runs"].values() if r["kind"] in ("T2","T3","T3Y","T3Z")]
V12=runs("validare_finala_analiza_20261202_195024.json")+runs("validare_finala_analiza_20261202_195214.json")
V3=runs("validare_finala_analiza_20261204_162606.json")
print(len(V12), len(V3))
out={}
# ---------------- Figure 12: bands, y and x, V1+V2 and V3 ----------------
fig,axs=plt.subplots(1,2,figsize=(6.7,3.35),dpi=300,sharey=True)
for ax,(axis,kinds,title) in zip(axs,(("y",("T2","T3"),"(a) y axis, T2 and T3 runs"),("x",("T3Y",),"(b) x axis, T3Y runs"))):
    ax.axhspan(0.93,1.07,color=BAND,zorder=0); ax.axhline(1,color=AXC,lw=1)
    a=AX[axis]; s12=[r for r in V12 if r["kind"] in kinds]; s3=[r for r in V3 if r["kind"] in kinds]
    for i,b in enumerate(BANDS):
        for grp,dx,mk,tag in ((s12,-0.19,"o","V1+V2"),(s3,0.19,"D","V3")):
            ev=[r["bands"][b] for r in grp if r["bands"][b]["evaluable"][a]]
            if not ev: continue
            for key,dd,c,mf in (("ratio_raw",-0.09,GR,"none"),("ratio",0.09,COL[axis],COL[axis])):
                v=np.array([e[key][a] for e in ev]); q=np.percentile(v,[25,50,75])
                ax.plot([i+dx+dd]*2,[q[0],q[2]],color=c,lw=1.2); ax.plot(i+dx+dd,q[1],mk,color=c,mfc=mf,ms=4 if mk=="o" else 3.6,mew=0.9)
            ok=sum(abs(e["ratio"][a]-1)<=0.07 for e in ev)
            ax.text(i+dx,0.635 if tag=="V1+V2" else 0.605,f"{ok}/{len(ev)}",ha="center",fontsize=5.6,color=TXT)
    ax.set_yscale("log"); ax.set_ylim(0.59,2.5)
    ax.set_yticks([0.7,0.8,0.9,1.0,1.1,1.25,1.5,2.0]); ax.set_yticklabels(["0.7","0.8","0.9","1.0","1.1","1.25","1.5","2.0"]); ax.minorticks_off()
    ax.set_xticks(range(9)); ax.set_xticklabels(LAB,rotation=40,ha="right",fontsize=7); ax.set_xlabel("Band (Hz)")
    ax.set_title(f"{title} (V1+V2: {len(s12)}, V3: {len(s3)})",fontsize=8.6,color="black")
axs[0].set_ylabel("Ratio, phone / reference")
axs[0].text(-0.75,0.635,"V1+V2",fontsize=5.6,color=TXT,ha="right"); axs[0].text(-0.75,0.605,"V3",fontsize=5.6,color=TXT,ha="right")
for a_ in axs: a_.set_xlim(-1.45,8.6)
h=[Line2D([],[],ls="",marker="o",color=GR,mfc="none",label="without correction, V1+V2"),
   Line2D([],[],ls="",marker="D",color=GR,mfc="none",ms=4,label="without correction, V3"),
   Line2D([],[],ls="",marker="o",color="#555",label="corrected in the app, V1+V2"),
   Line2D([],[],ls="",marker="D",color="#555",ms=4,label="corrected in the app, V3")]
fig.legend(handles=h,loc="lower center",ncol=4,frameon=False,fontsize=6.8,bbox_to_anchor=(0.5,-0.01))
fig.subplots_adjust(bottom=0.27,top=0.91,left=0.09,right=0.99,wspace=0.06)
fig.savefig(os.path.join(OUT, "fig12_bands_V1V2V3.png"),dpi=300); plt.close(fig)

# ---------------- Figure 13: Bland-Altman V1+V2 and V3, ratio vs amplitude ----------------
def ba(group,band):
    d=[];m=[];c=[]
    for r in group:
        p=r["pairs_"+band]; ph=np.array(p["phone"]); rf=np.array(p["ref"])
        d+=list(ph-rf); m+=list((ph+rf)/2); c+=[COL[r["motion_axis"]]]*len(ph)
    d=np.array(d); m=np.array(m); bias=d.mean(); sd=d.std(ddof=1); sl=np.polyfit(m,d,1)[0]
    return m,d,c,bias,sd,sl
fig=plt.figure(figsize=(6.7,8.2),dpi=300)
gs=fig.add_gridspec(3,2,height_ratios=[1,1,1.05],hspace=0.55,wspace=0.22)
for row,(grp,name) in enumerate(((V12,"V1+V2"),(V3,"V3"))):
    for col,(band,bl) in enumerate((("0.4-20.0","0.4–20 Hz"),("0.4-50.0","0.4–50 Hz"))):
        ax=fig.add_subplot(gs[row,col]); m,d,c,bias,sd,sl=ba(grp,band)
        idx=np.random.default_rng(1).permutation(len(m))
        ax.scatter(m[idx],d[idx],s=1.2,c=np.array(c)[idx],alpha=0.25,lw=0)
        ax.axhline(bias,color="#333",lw=1); ax.axhline(bias+1.96*sd,color="#333",lw=0.9,ls="--"); ax.axhline(bias-1.96*sd,color="#333",lw=0.9,ls="--")
        lim=0.45 if col==0 else 0.6; ax.set_ylim(-lim,lim); ax.set_xlim(-2.4,2.4)
        ax.text(0.97,0.95,f"bias {bias:+.4f}".replace("-0.0000","0.0000")+"\n"+f"LoA {bias-1.96*sd:+.3f} to {bias+1.96*sd:+.3f} m/s²",transform=ax.transAxes,ha="right",va="top",fontsize=6.8,color="#333")
        ax.set_title(f"({'abcd'[row*2+col]}) {name}, {bl}",fontsize=9.5,color="black")
        if col==0: ax.set_ylabel("Phone − reference (m/s²)")
        if row==1: ax.set_xlabel("Mean of phone and reference (m/s²)")
        out[f"{name}_{band}"]=dict(bias=bias,loa=1.96*sd,slope=sl,n=len(d))
ax=fig.add_subplot(gs[2,:]); ax.axhspan(0.93,1.07,color=BAND,zorder=0); ax.axhline(1,color=AXC,lw=1)
for grp,name,mk in ((V12,"V1+V2","o"),(V3,"V3","D")):
    for band,filled in (("0.4-20.0",True),("0.4-50.0",False)):
        for r in grp:
            a=AX[r["motion_axis"]]; rr=r[band][a]["ref_rms"]; ra=r[band][a]["ratio"]; cc=COL[r["motion_axis"]]
            ax.plot(rr,ra,mk,color=cc,mfc=cc if filled else "none",ms=4.2 if mk=="o" else 3.8,mew=1)
for band,ls in (("0.4-20.0","-"),("0.4-50.0",":")):
    for grp,name,col in ((V12,"V1+V2","#333"),(V3,"V3","#999")):
        x=np.log10([r[band][AX[r["motion_axis"]]]["ref_rms"] for r in grp]); yv=[r[band][AX[r["motion_axis"]]]["ratio"] for r in grp]
        k,b0=np.polyfit(x,yv,1); xs=np.linspace(min(x),max(x),10); ax.plot(10**xs,b0+k*xs,ls,color=col,lw=1.1)
        out[f"slope_{name}_{band}"]=k
ax.set_xscale("log"); ax.set_xticks([0.1,0.15,0.2,0.3,0.4,0.5,0.65]); ax.set_xticklabels(["0.1","0.15","0.2","0.3","0.4","0.5","0.65"]); ax.minorticks_off()
ax.set_ylim(0.92,1.08); ax.set_xlabel("Reference RMS along the motion (m/s²)"); ax.set_ylabel("Ratio, phone / reference")
ax.set_title("(e) Ratio against the amplitude of the motion",fontsize=9.5,color="black")
h=[Line2D([],[],ls="",marker="o",color="#555",label="V1+V2, 0.4–20 Hz"),Line2D([],[],ls="",marker="o",color="#555",mfc="none",label="V1+V2, 0.4–50 Hz"),
   Line2D([],[],ls="",marker="D",color="#555",ms=4,label="V3, 0.4–20 Hz"),Line2D([],[],ls="",marker="D",color="#555",mfc="none",ms=4,label="V3, 0.4–50 Hz"),
   Line2D([],[],color="#333",label="fit V1+V2 (solid 0.4–20, dotted 0.4–50 Hz)"),Line2D([],[],color="#999",label="fit V3"),
   Line2D([],[],ls="",marker="s",color=Y,label="y"),Line2D([],[],ls="",marker="s",color=X,label="x"),Line2D([],[],ls="",marker="s",color=Z,label="z")]
fig.legend(handles=h,loc="lower center",ncol=5,frameon=False,fontsize=6.6,bbox_to_anchor=(0.5,-0.005))
fig.subplots_adjust(bottom=0.1,top=0.97,left=0.1,right=0.98)
fig.savefig(os.path.join(OUT, "fig13_BA_V1V2V3.png"),dpi=300); plt.close(fig)
json.dump(out,open(os.path.join(OUT, "fig13_stats.json"),"w"),indent=1)
print(json.dumps(out,indent=1))
