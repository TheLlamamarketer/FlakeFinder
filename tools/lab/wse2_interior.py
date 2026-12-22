"""Compare WSe2 interior plateau predictions on eroded archived masks."""

import argparse
from pathlib import Path

import numpy as np
from scipy.ndimage import distance_transform_edt

from flakefinder.analysis.report import pyplot
from flakefinder.optics.prepare import write_rows
from flakefinder.optics.unified import Instrument, Specimen, contrast, plateau
from tools.lab.dec21_aperture_models import average_records, common_geometry, inputs, measure
from tools.lab.offline_color_transfer import aperture_data
from tools.lab.unified_evidence import read, read_csv
from tools.lab.unified_optics import CACHE, aperture_predict


OUT = Path("results/wse2-interior")
UNIFIED = Path("results/unified-optics")
MODELS = ("90 nm nominal", "110 nm from spectra", "110 nm + fitted pedestal", "Terrace color baseline")
COLORS = ("C0", "C1", "C3", "C2")
SPECTRAL_TRANSFER = "Measured-spectrum transfer"


def spectral_transfer(wave, weights):
    """Integrate measured spectral contrast using oxide-weighted band proxies."""
    audit = read_csv(Path("results/2026-12-21/optical-replay/scientific-audit/narrowband-fits.csv"))
    pairs = sorted((float(r["wavelength_nm"])/1000,float(r["archived_local_oxide_contrast_pct"]))
                   for r in audit if r["region"]=="1L" and r["preferred_channel"]=="True"
                   and r["wavelength_nm"] and r["archived_local_oxide_contrast_pct"]
                   and r["zero_origin_contrast_pct"])
    nodes,signed = np.array(pairs).T
    if wave.min()<nodes.min()-1e-10 or wave.max()>nodes.max()+1e-10:
        raise ValueError("Spectral transfer requires the RGB quadrature to lie inside the measured band range")
    bare = plateau(Specimen("wse2",90),Instrument(.45,.62),2.4,wave,np.eye(len(wave)))[0]
    proxy = weights*bare[:,None]
    return np.interp(wave,nodes,signed) @ (proxy/proxy.sum(axis=0))


def forecasts(iris, objective, wave, weights, train, fit):
    # The 50x pupil candidate was selected on gold cross data. The 20x
    # value remains the existing objective prior. No WSe2 RGB refitting.
    instrument = Instrument(.62,.52) if objective==50 else Instrument(.45,.62)
    full = plateau(Specimen("wse2",90),instrument,iris,wave,weights)
    adjusted = plateau(Specimen("wse2",90+fit[3]),instrument,iris,wave,weights)
    return dict(zip(MODELS,(contrast(full),contrast(adjusted),
                            contrast(adjusted+fit[1]*adjusted[:1]),
                            aperture_predict(train,iris,objective)),strict=True))


def summarize(out, rows):
    groups = {}
    for r in rows:
        if r["margin_px"] not in (0,24):
            continue
        key = (r["sample"],r["visit"],r["reference"],r["model"])
        groups.setdefault(key,[]).append(r)
    results = [dict(sample=k[0],visit=k[1],reference=k[2],model=k[3],observations=len(rr),
                    rms_pp=np.sqrt(np.mean([r["residual_pp"]**2 for r in rr])),
                    sign_errors=sum(r["predicted_pp"]*r["measured_pp"]<0 for r in rr))
               for k,rr in groups.items()]
    write_rows(out/"summary.csv",results)


def run(history,out):
    out.mkdir(parents=True,exist_ok=True)
    records = inputs(history,include_clipped=True,full_stacks=True)
    # The existing registrar uses the wide iris as its geometry anchor.
    work = Path(".local/wse2-interior")
    work.mkdir(parents=True,exist_ok=True)
    average_records(records,work)
    outline = common_geometry(history,Path("results/2026-12-21/optical-replay/broadband-average-50x.png"),records)
    records = [r for r in records if r["iris"]<=2.4]
    oxide,_,_ = measure(records,outline)

    spectra = read(UNIFIED/"radiometry.json")
    wave = np.array(spectra["effective_broadband_wavelength_um"])
    weights = np.array(spectra["effective_weights"])
    fit = read(UNIFIED/"spectral-fit.json")["fits"]["separate stack thickness"]["parameters"]
    old = aperture_data(CACHE)
    held = read(UNIFIED/"splits.json")["color_holdout_iris_mm"]
    train = [r for r in old if r["iris"] not in held]

    distances = [distance_transform_edt(outline==i) for i in (0,1,2)]
    outside = distance_transform_edt(~np.isin(outline,(1,2)))
    oxide_near = (distances[0]>25)&(outside<150)
    rows,plot = [],None
    for i,rec in enumerate(records):
        iris = rec["iris"]
        expected = forecasts(iris,50,wave,weights,train,fit)
        image = rec["image"]
        good = ~rec["invalid"] & (oxide[i]>5)
        contrast_map = 100*(image/oxide[i]-1)
        for margin in (12,18,24,30,36):
            for layer in (1,2):
                region = distances[layer]>margin
                for c,channel in enumerate("RGB"):
                    mask = region & good[:,:,c]
                    valid_oxide = oxide_near & good[:,:,c]
                    if mask.sum()<100 or valid_oxide.sum()<100:
                        continue
                    sub = np.median(image[:,:,c][valid_oxide])
                    data = [contrast_map[:,:,c][mask],100*(image[:,:,c][mask]/sub-1)]
                    for reference,values in zip(("oxide surface","nearby oxide median"),data,strict=True):
                        measured = float(values.mean())
                        for model,arr in expected.items():
                            if model==MODELS[-1] and iris not in held:
                                continue
                            p = arr[layer-1,c]
                            rows.append(dict(sample="provisional 50x terrace",visit=rec["name"],objective=50,
                                             iris_mm=iris,layer=layer,channel=channel,margin_px=margin,
                                             reference=reference,model=model,interior_pixels=int(mask.sum()),
                                             measured_pp=measured,spatial_sd_pp=values.std(ddof=1),
                                             predicted_pp=p,residual_pp=p-measured))
        if iris==2.4:
            masked = np.stack([(distances[l]>24)[:,:,None]&good for l in (1,2)])
            plot = (contrast_map,masked,expected)

    # Independent verified flake, previously inspected. Use measured native-frame
    # statistics from its frozen independent masks and the same spectral weights.
    prior = read_csv(UNIFIED/"refinement/verified-field-color.csv")
    matches = [p for p in prior if p["iris_mm"]=="2.4" and p["model"]=="nominal physical"]
    expected = forecasts(2.4,20,wave,weights,train,fit)
    expected[SPECTRAL_TRANSFER] = spectral_transfer(wave,weights)[None,:]
    for c,channel in enumerate("RGB"):
        group = [p for p in matches if p["channel"]==channel]
        y = np.array([float(r["measured_pp"]) for r in group])
        for model,arr in expected.items():
            value = arr[0,c]
            rows.append(dict(sample="verified 20x monolayer",visit=group[0]["field"], objective=20,iris_mm=2.4,
                             layer=1,channel=channel,margin_px=0,reference="archived independent masks",
                             model=model,measured_pp=y.mean(),temporal_sd_pp=y.std(ddof=1),
                             spatial_sd_pp=np.mean([float(r["spatial_sigma_pp"]) for r in group]),
                             predicted_pp=value,residual_pp=value-y.mean()))

    write_rows(out/"interior.csv",rows)
    summarize(out,rows)
    if plot is not None:
        chart(out,rows,*plot)


def chart(out,rows,observed,masks,expected):
    fig,axes = pyplot().subplots(1,2,figsize=(10,4.2),layout="constrained",sharey=True)
    for axis,objective in zip(axes,(50,20),strict=True):
        points = [r for r in rows if r["objective"]==objective and r["iris_mm"]==2.4 and (
                  (r["margin_px"],r["reference"])==(24,"oxide surface") if objective==50 else True)]
        nominal = [r for r in points if r["model"]==MODELS[0]]
        x = np.arange(len(nominal))
        axis.scatter(x,[r["measured_pp"] for r in nominal],color="black",label="Measured",zorder=4)
        for color,model in zip((*COLORS,"C4"),(*MODELS,SPECTRAL_TRANSFER),strict=True):
            group = [r for r in points if r["model"]==model]
            if group:
                axis.scatter(x,[r["predicted_pp"] for r in group],marker="x",color=color,label=model)
        axis.axhline(0,color=".7",linewidth=.7)
        axis.set(xticks=x,xticklabels=[f"{r['layer']}L {r['channel']}" for r in nominal],
                 title="50× provisional terraces" if objective==50 else "20× verified monolayer")
    axes[0].set_ylabel("Interior contrast relative to oxide (pp)")
    axes[1].legend(frameon=False,fontsize=8)
    fig.suptitle("2.4 mm iris · interiors only")
    fig.savefig(out/"interior-comparison.png",dpi=160)
    pyplot().close(fig)

    mask = masks.any(axis=(0,3))
    yy,xx=np.where(mask)
    view = np.s_[yy.min()-10:yy.max()+11,xx.min()-10:xx.max()+11]
    measured = np.where(masks.any(axis=0),observed,np.nan)
    residual = np.where(masks[0],expected[MODELS[2]][0]-measured,
                        np.where(masks[1],expected[MODELS[2]][1]-measured,np.nan))
    prediction = measured+residual
    fig,axes=pyplot().subplots(3,3,figsize=(8,7.5),layout="constrained")
    for a,data,title in zip(axes,(measured,prediction,residual),("Measured","Adjusted physical","Prediction − measurement"),strict=True):
        for i,axis in enumerate(a):
            heat=axis.imshow(data[view][...,i],vmin=-25,vmax=25,cmap="RdBu_r")
            axis.set(xticks=[],yticks=[],title=f"{title} · {'RGB'[i]}")
    fig.colorbar(heat,ax=axes,shrink=.8,label="Contrast (pp)")
    fig.suptitle("50× · 2.4 mm · 24 px clearance from boundaries")
    fig.savefig(out/"interior-map.png",dpi=160)
    pyplot().close(fig)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history",type=Path,default=Path("../lab-data"))
    parser.add_argument("--output",type=Path,default=OUT)
    args=parser.parse_args()
    run(args.history,args.output)
