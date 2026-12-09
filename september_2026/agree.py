import numpy as np, pickle
from pipeline import *
from measurement_signal import fit_kabsch, agreement_metrics

D=pickle.load(open("out/data.pkl","rb")); S=D["S"]; tq=D["tq"]; Q=D["Q"]; AL=pickle.load(open("out/align.pkl","rb"))
tp=S["phone_t"]; fsp=S["fs_phone_own"]
onset=AL["onset_main"]; turn=AL["turn"]; end=AL["end"]
cO,cR,So,Sr=AL["cO"],AL["cR"],AL["So_mag"],AL["Sr_mag"]

def shift_at(tau):                       # drift-corrected mapping, phone time -> reference time
    return So + (Sr-So)*(tau-cO)/(cR-cO)

def paired(lo, hi, phone=None, t_phone=None, fs_phone=None):
    """band-limit each channel on its own uniform grid, then nearest-sample join (no interpolation)"""
    phone = S["phone"] if phone is None else phone
    t_phone = tp if t_phone is None else t_phone
    fs_phone = fsp if fs_phone is None else fs_phone
    Pf = bandpass(phone, fs_phone, lo, hi)
    Qf = bandpass(Q, FS, lo, hi)
    idx = nearest_join(tq, t_phone + shift_at(t_phone))
    return Pf, Qf[idx], np.abs(tq[idx] - (t_phone + shift_at(t_phone)))

legs = {"outbound": (tp>=onset)&(tp<turn), "return": (tp>=turn)&(tp<=end)}

def rot_angle(R1, R2):
    c = (np.trace(R1.T @ R2) - 1) / 2
    return np.degrees(np.arccos(np.clip(c, -1, 1)))

def euler_zyx(R):
    yaw=np.degrees(np.arctan2(R[1,0],R[0,0])); pitch=np.degrees(-np.arcsin(np.clip(R[2,0],-1,1))); roll=np.degrees(np.arctan2(R[2,1],R[2,2]))
    return roll,pitch,yaw

def crossfit(lo, hi, fit_band=(0.4,20), phone=None, t_phone=None, fs_phone=None):
    """rotation fitted on one leg in the motion band, applied to the other leg in band [lo,hi]"""
    Pfit, Qfit, _ = paired(*fit_band, phone, t_phone, fs_phone)
    Pev, Qev, perr = paired(lo, hi, phone, t_phone, fs_phone)
    out = {}
    for train, test in (("outbound","return"),("return","outbound")):
        cal = fit_kabsch(Qfit[legs[train]], Pfit[legs[train]])   # reference ~= R*phone + b
        out[test] = dict(R=cal.rotation, b=cal.bias,
                         phone=cal.apply(Pev[legs[test]]), ref=Qev[legs[test]], mask=legs[test])
    return out, perr

if __name__ == "__main__":
    import json
    res = {}
    for band,(lo,hi) in (("0.4-20 Hz",(0.4,20)),("0.4-50 Hz",(0.4,50))):
        cf, perr = crossfit(lo, hi)
        ph = np.vstack([cf["return"]["phone"], cf["outbound"]["phone"]])
        rf = np.vstack([cf["return"]["ref"], cf["outbound"]["ref"]])
        res[band] = dict(cf=cf, ph=ph, rf=rf)
        print(f"\n=== band {band}: held-out evaluation, both folds pooled (n = {len(ph)}) ===")
        print(f"   pairing error |t_ref - t_phone|: median {np.median(perr)*1e3:.2f} ms, max {perr.max()*1e3:.2f} ms")
        for leg in ("return","outbound"):
            rs=[pearson(cf[leg]['phone'][:,i], cf[leg]['ref'][:,i]) for i in range(3)]
            print(f"   {leg:<9} (rotation from the other leg): X {rs[0]:.4f}  Y {rs[1]:.4f}  Z {rs[2]:.4f}  mean {np.mean(rs):.4f}")
        print(f"   {'axis':<5}{'r':>8}{'CCC':>8}{'RMSE':>8}{'bias':>9}{'LoA low':>9}{'LoA up':>9}{'amp ratio':>11}")
        for i,ax in enumerate("XYZ"):
            m=agreement_metrics(rf[:,i], ph[:,i]); amp=ph[:,i].std()/rf[:,i].std()
            print(f"   {ax:<5}{m['pearson_r']:>8.4f}{m['lin_ccc']:>8.4f}{m['rmse_m_s2']:>8.4f}{m['bland_altman_bias_m_s2']:>+9.4f}"
                  f"{m['bland_altman_lower_95_m_s2']:>+9.4f}{m['bland_altman_upper_95_m_s2']:>+9.4f}{amp:>11.3f}")
        tot = np.sqrt((ph.var(0)).sum()/(rf.var(0)).sum())
        print(f"   overall RMS amplitude ratio phone/reference (rotation-invariant): {tot:.3f}")
    cf = res["0.4-20 Hz"]["cf"]
    R_o = cf["return"]["R"]; R_r = cf["outbound"]["R"]     # rotation fitted on outbound / on return
    print(f"\nrotation fitted on outbound vs on return: they differ by {rot_angle(R_o,R_r):.2f} degrees")
    print("   roll/pitch/yaw (deg), fitted on outbound:", np.round(euler_zyx(R_o),2))
    print("   roll/pitch/yaw (deg), fitted on return:  ", np.round(euler_zyx(R_r),2))
    pickle.dump(res, open("out/agree.pkl","wb"))
