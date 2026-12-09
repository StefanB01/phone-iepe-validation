import json, numpy as np, collections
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
BG="#fcfcfb"; GR="#86857f"; AX="#bdbcb6"; BAND="#efeeea"; Y="#ee6a33"; X="#2b77d6"; Z="#7a4fc2"; TXT="#55544f"
plt.rcParams.update({"font.family":"DejaVu Sans","font.size":9,"axes.facecolor":BG,"figure.facecolor":BG,
  "axes.edgecolor":AX,"axes.labelcolor":TXT,"xtick.color":TXT,"ytick.color":TXT,"axes.spines.top":False,
  "axes.spines.right":False,"axes.grid":True,"axis.grid.axis" if False else "axes.grid.axis":"y","grid.color":"#e4e3df","grid.linewidth":0.8})
def crit(ax): ax.axhspan(0.93,1.07,color=BAND,zorder=0); ax.axhline(1,color=AX,lw=1,zorder=1)
BANDS=["0.4-2.5","2.5-5.0","5.0-7.5","7.5-10.0","10.0-14.0","14.0-20.0","20.0-28.0","28.0-40.0","40.0-50.0"]
LAB=["0.4–2.5","2.5–5","5–7.5","7.5–10","10–14","14–20","20–28","28–40","40–50"]

# ---------- Figure 14: vertical calibration ----------
rep=json.load(open(F("corectie_verticala_20261204_124016.json")))
cache=json.load(open(F("figura_calibrare_verticala_cache.json")))
fig=plt.figure(figsize=(6.7,5.6),dpi=300)
gs=fig.add_gridspec(2,2,height_ratios=[1,1],hspace=0.62,wspace=0.22)
ax=fig.add_subplot(gs[0,:]); g=rep["gains_z"]; xs=np.arange(9)
ax.plot(xs,[b["old"] for b in g],"s--",color=GR,mfc="white",ms=5,lw=1,label="before (fit on horizontal runs)")
newc=[b["new"] for b in g]; rep_=[b["replaced"] for b in g]
ax.plot(xs,newc,"-",color=Z,lw=1.2,zorder=2)
for i,b in enumerate(g):
    if b["replaced"]:
        ax.errorbar(i,b["new"],yerr=b["sd_mounts"],fmt="o",color=Z,ms=5.5,capsize=2.5,lw=1,zorder=3)
    else:
        ax.plot(i,b["new"],"o",color=Z,mfc="white",ms=5.5,zorder=3)
    ax.text(i,0.33,f"n = {b['n']}",ha="center",va="bottom",fontsize=7,color=TXT)
ax.set_xticks(xs); ax.set_xticklabels(LAB,fontsize=8); ax.set_ylim(0.3,1.25)
ax.set_xlabel("Band (Hz)"); ax.set_ylabel("Gain of the z axis\n(reference / phone)")
ax.set_title("(a) Gains of the vertical axis",fontsize=10,color="black")
h=[Line2D([],[],ls="--",marker="s",color=GR,mfc="white",ms=5,label="before (fit on horizontal runs)"),
   Line2D([],[],marker="o",color=Z,ms=5.5,label="after, median ± SD between mountings"),
   Line2D([],[],ls="",marker="o",color=Z,mfc="white",ms=5.5,label="after, kept (below 5 Hz or no evaluable run)")]
ax.legend(handles=h,fontsize=7,frameon=False,loc="lower left",bbox_to_anchor=(0.0,0.08))
rids=sorted(cache["runs"]); xr=np.arange(len(rids))
for k,(band,t) in enumerate((("0.4-20.0","(b) 0.4–20 Hz"),("0.4-50.0","(c) 0.4–50 Hz"))):
    ax=fig.add_subplot(gs[1,k]); crit(ax)
    K=lambda d,*ks: next(d[k] for k in ks if k in d)   # original keys "brut"/"vechi", English "raw"/"old"
    raw=[K(cache["runs"][r],"brut","raw")[band] for r in rids]; old=[K(cache["runs"][r],"vechi","old")[band] for r in rids]
    new=[cache["runs"][r]["lomo"][band] for r in rids]
    ax.plot(xr,raw,"o",color=GR,mfc="none",ms=4,mew=1)
    ax.plot(xr,old,"D",color="#b9b7b0",ms=3.6)
    ax.plot(xr,new,"o",color=Z,ms=4.2)
    for m in range(1,8):
        i=[j for j,r in enumerate(rids) if r.startswith(f"Z{m+1}_")][0]; ax.axvline(i-0.5,color=AX,lw=0.6,ls=":")
    ax.set_xticks([np.mean([j for j,r in enumerate(rids) if r.startswith(f"Z{m}_")]) for m in range(1,9)])
    ax.set_xticklabels([f"Z{m}" for m in range(1,9)],fontsize=7.5); ax.set_xlabel("Mounting (T3Z runs)")
    ax.set_title(t,fontsize=10,color="black")
    if k==0: ax.set_ylabel("Ratio, phone / reference, z")
    ax.set_ylim(0.78,1.6) if k==1 else ax.set_ylim(0.78,1.12)
h=[Line2D([],[],ls="",marker="o",color=GR,mfc="none",label="without correction"),
   Line2D([],[],ls="",marker="D",color="#b9b7b0",ms=4,label="correction of V1 and V2"),
   Line2D([],[],ls="",marker="o",color=Z,label="new correction, mounting left out")]
fig.legend(handles=h,loc="lower center",ncol=3,frameon=False,fontsize=8,bbox_to_anchor=(0.5,-0.01))
fig.subplots_adjust(bottom=0.17,top=0.95,left=0.11,right=0.98)
fig.savefig(os.path.join(OUT, "fig14_vertical_calibration.png"),dpi=300); plt.close(fig)

# ---------- Figure 15: final test V3 ----------
d=json.load(open(F("validare_finala_analiza_20261204_162606.json")))
axn={"x":0,"y":1,"z":2}; col={"x":X,"y":Y,"z":Z}
def label(n,r):
    k=r["kind"]; tag=n.split("_r")[0]
    if k=="T2": return "T2"
    if k=="T3": return "T3 stops" if "opriri" in n else "T3 "+{"025":"0.025","050":"0.05","100":"0.10","200":"0.20"}[tag.split("-v")[1]]
    if k=="T3Y": return "T3Y "+{"025":"0.025","050":"0.05"}[tag.split("-v")[1]]
    if k=="T3Z": return "T3Z "+{"025":"0.025","050":"0.05","100":"0.10","200":"0.20"}[tag.split("-v")[1]]
order=["T3Z 0.025","T3Z 0.05","T3Z 0.10","T3Z 0.20","T2","T3 0.025","T3 0.05","T3 0.10","T3 0.20","T3 stops","T3Y 0.025","T3Y 0.05"]
grp=collections.defaultdict(list)
for n,r in sorted(d["runs"].items()):
    if r["kind"] in ("T2","T3","T3Y","T3Z"): grp[label(n,r)].append(r)
fig=plt.figure(figsize=(6.7,6.3),dpi=300)
gs=fig.add_gridspec(2,2,height_ratios=[1.05,1],hspace=0.75,wspace=0.24)
for k,(band,t) in enumerate((("0.4-20.0","(a) 0.4–20 Hz"),("0.4-50.0","(b) 0.4–50 Hz"))):
    ax=fig.add_subplot(gs[0,k]); crit(ax); off=0
    for i,lab in enumerate(order):
        rs=grp[lab]; jit=np.linspace(-0.18,0.18,len(rs))
        for j,r in enumerate(rs):
            a=axn[r["motion_axis"]]
            rr=r["raw_"+band][a]["ratio"]; rc=r[band][a]["ratio"]
            ax.plot(i+jit[j]-0.08,min(rr,1.24 if k==0 else 1.58),"o",color=GR,mfc="none",ms=3.4,mew=0.9)
            ax.plot(i+jit[j]+0.08,rc,"o",color=col[r["motion_axis"]],ms=3.8)
    ax.set_xticks(range(len(order))); ax.set_xticklabels(order,rotation=55,ha="right",fontsize=7)
    ax.set_ylim((0.85,1.25) if k==0 else (0.85,1.6)); ax.set_title(t,fontsize=10,color="black")
    if k==0: ax.set_ylabel("Ratio, phone / reference,\naxis along the motion")
    if k==1: ax.text(11.4,1.33,"off scale, without correction:\nT3Y runs, 1.69 to 2.11",ha="right",va="top",fontsize=6.5,color=TXT)
# (c) bands on z, T3Z runs
ax=fig.add_subplot(gs[1,0]); crit(ax)
z=[r for r in d["runs"].values() if r["kind"]=="T3Z"]
for i,b in enumerate(BANDS):
    ev=[r["bands"][b] for r in z if r["bands"][b]["evaluable"][2]]
    if not ev: ax.text(i,0.66,"0/0",ha="center",fontsize=6.5,color=TXT); continue
    for key,dx,c,mf in (("ratio_raw",-0.14,GR,"none"),("ratio",0.14,Z,Z)):
        v=np.array([e[key][2] for e in ev]); q=np.percentile(v,[25,50,75])
        ax.plot([i+dx,i+dx],[q[0],q[2]],color=c,lw=1.4); ax.plot(i+dx,q[1],"o",color=c,mfc=mf,ms=4.6,mew=1)
    ok=sum(abs(e["ratio"][2]-1)<=0.07 for e in ev); ax.text(i,0.66,f"{ok}/{len(ev)}",ha="center",fontsize=6.5,color=TXT)
ax.set_yscale("log"); ax.set_ylim(0.62,2.2); ax.set_yticks([0.7,0.8,0.9,1.0,1.1,1.25,1.5,2.0]); ax.set_yticklabels(["0.7","0.8","0.9","1.0","1.1","1.25","1.5","2.0"])
ax.minorticks_off(); ax.set_xticks(range(9)); ax.set_xticklabels(LAB,rotation=45,ha="right",fontsize=7)
ax.set_xlabel("Band (Hz)"); ax.set_ylabel("Ratio, phone / reference, z"); ax.set_title("(c) z axis in each band, T3Z runs",fontsize=10,color="black")
# (d) sine runs
ax=fig.add_subplot(gs[1,1]); crit(ax)
for j,a in enumerate("xyz"):
    rs=[r for r in d["runs"].values() if r["kind"]==f"T8-{a}"]
    for f_i,f in enumerate((1.0,2.0,3.0)):
        v=[s["ratio"] for r in rs for s in r["sine"] if s["f"]==f]
        ax.plot([f_i+(j-1)*0.2]*len(v),v,"o",color={"x":Y,"y":X,"z":Z}[a],ms=4.2)
ax.set_xticks([0,1,2]); ax.set_xticklabels(["1 Hz","2 Hz","3 Hz"]); ax.set_ylim(0.9,1.13)
ax.set_title("(d) Sine runs, ratio at f",fontsize=10,color="black")
ax.text(-0.25,0.905,"sine along base X, Y, Z:\nphone y, x, z",ha="left",va="bottom",fontsize=6.5,color=TXT)
h=[Line2D([],[],ls="",marker="o",color=GR,mfc="none",label="without correction"),
   Line2D([],[],ls="",marker="o",color=Y,label="corrected in the app, y"),
   Line2D([],[],ls="",marker="o",color=X,label="corrected in the app, x"),
   Line2D([],[],ls="",marker="o",color=Z,label="corrected in the app, z")]
fig.legend(handles=h,loc="lower center",ncol=4,frameon=False,fontsize=7.6,bbox_to_anchor=(0.5,-0.005))
fig.subplots_adjust(bottom=0.13,top=0.95,left=0.11,right=0.98)
fig.savefig(os.path.join(OUT, "fig15_final_test_V3.png"),dpi=300); plt.close(fig)
print("ok")
