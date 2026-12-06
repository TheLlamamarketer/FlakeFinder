"""Fresnel power budget for WSe2 / 90 nm SiO2 / Si at the filter labels.

WSe2 n,k from Hsu et al. (doi:10.1002/adom.201900239), authors' data via
refractiveindex.info WSe2/Hsu-{1L,2L}, linearly interpolated. Si n,k from
Green (doi:10.1016/j.solmat.2008.06.009), table 1. Silica from Malitson
(doi:10.1364/JOSA.55.001205). Model predictions, with no free fit to RGB data.
"""
import csv
from pathlib import Path
import numpy as np

WSE2 = np.array([[440,3.95922,1.55587,4.14375,1.92955],[460,4.54371,1.45889,4.71697,1.81899],[480,4.63584,1.5149,4.68734,1.4142],[500,4.58396,1.87901,4.48055,1.41519],[520,3.80376,2.13833,4.17963,1.69188],[540,4.07774,2.17425,4.32503,1.81245],[560,5.32815,1.53685,5.11676,1.55075],[580,5.51105,1.13175,5.22303,1.08215],[600,5.50124,0.958903,5.11111,0.808733],[620,5.44044,0.601757,5.09786,0.536247]])
SILICON = [(4.812,.107), (4.587,.071), (4.419,.055), (4.294,.044), (4.193,.036),
           (4.112,.030), (4.045,.026), (3.988,.023), (3.940,.020), (3.898,.017)]


def silica(wl):
    lam2 = (wl/1000)**2
    b = np.array([.6961663,.4079426,.8974794])
    c = np.array([.0684043,.1162414,9.896161])**2
    return np.sqrt(1 + np.sum(b*lam2/(lam2-c)))


def budget(wl,n,depth,q,p_pol):
    """Reflected, absorbed in WSe2, and entering semi-infinite Si."""
    kz = np.sqrt(np.array(n,dtype=complex)**2-q*q)
    y = np.asarray(n)**2/kz if p_pol else kz
    films = []
    for z,adm,d in zip(kz[1:-1],y[1:-1],depth,strict=True):
        phase = 2*np.pi*z*d/wl
        c,s = np.cos(phase), -1j*np.sin(phase)
        films.append(np.array([[c,s/adm],[s*adm,c]]))
    total = films[0] @ films[1]
    incoming = total @ np.array([1.,y[-1]])
    r = (y[0]*incoming[0]-incoming[1])/(y[0]*incoming[0]+incoming[1])
    silicon = (1+r)/incoming[0]*np.array([1.,y[-1]])

    def flux(fields):
        return np.real(fields[0]*fields[1].conjugate())/y[0].real

    result = np.array([abs(r)**2,flux(total@silicon)-flux(films[1]@silicon),flux(silicon)])
    assert np.isclose(result.sum(),1,atol=1e-10)
    assert result.min()>=-1e-10
    return result


def estimate(wl, nk, layers, silicon, na):
    # Uniformly filled angular pupil is an illustrative scenario. The actual
    # illumination pupil was not recorded. 0.649 nm per WSe2 layer follows Li et al.
    q = na*np.sqrt((np.arange(100)+.5)/100) if na else [0.]
    return 100*np.mean([budget(wl,[1.,nk,silica(wl),silicon],[.649*layers,90.],x,pol)
                        for x in q for pol in (False,True)],axis=0)


def main():
    directory = Path(__file__).resolve().parent/"contrast-by-objective"
    with (directory/"filter-matched-terrace-contrast.csv").open(newline="",encoding="utf-8") as file:
        frames = list(csv.DictReader(file))
    output = []
    for index,((wl,n1,k1,n2,k2),(si_n,si_k)) in enumerate(zip(WSE2,SILICON,strict=True)):
        channel = "BBBGGGGGRR"[index]
        data = [r for r in frames if r["objective"]=="50" and int(r["nominal_wavelength_nm"])==wl
                and r["channel"]==channel and r["frame"].startswith("rgb")
                and float(r["exposure_ms"])==(2000 if wl==480 else 950)]
        obs = {k:np.mean([float(r["contrast_pct"]) for r in data if r["region"]==k]) for k in ("A","B","C")}
        row = dict(nominal_wavelength_nm=int(wl),observed_camera_channel=channel,
                   observed_1L_DN_contrast_pct=(obs["A"]+obs["C"])/2,observed_2L_DN_contrast_pct=obs["B"])
        silicon = complex(si_n,si_k)
        for label,na in [("normal",0),("full_pupil_NA_0p60",.60)]:
            bare, A0, _ = estimate(wl,1.,0,silicon,na)
            assert abs(A0)<1e-10
            row[f"{label}_bare_R_pct"]=bare
            for layers,nk in [(1,complex(n1,k1)),(2,complex(n2,k2))]:
                R,A,T = estimate(wl,nk,layers,silicon,na)
                Rk0,Ak0,_ = estimate(wl,nk.real,layers,silicon,na)
                assert abs(Ak0)<1e-10
                prefix = f"{label}_{layers}L"
                row.update({f"{prefix}_R_pct":R,f"{prefix}_WSe2_absorptance_pct":A,
                            f"{prefix}_Si_absorptance_pct":T,f"{prefix}_relative_R_pct":100*(R/bare-1),
                            f"{prefix}_k0_counterfactual_relative_R_pct":100*(Rk0/bare-1)})
        output.append(row)
        keys = ["observed_1L_DN_contrast_pct","observed_2L_DN_contrast_pct","normal_bare_R_pct",
                "normal_1L_relative_R_pct","normal_2L_relative_R_pct",
                "normal_1L_WSe2_absorptance_pct","normal_2L_WSe2_absorptance_pct",
                "full_pupil_NA_0p60_1L_relative_R_pct","full_pupil_NA_0p60_2L_relative_R_pct",
                "normal_1L_k0_counterfactual_relative_R_pct","normal_2L_k0_counterfactual_relative_R_pct"]
        print(int(wl),*[round(row[k],1) for k in keys])
    with (directory/"wse2-90nm-physical-model.csv").open("w",newline="",encoding="utf-8") as file:
        writer=csv.DictWriter(file,fieldnames=list(output[0]))
        writer.writeheader()
        writer.writerows(output)


if __name__=="__main__":
    main()
