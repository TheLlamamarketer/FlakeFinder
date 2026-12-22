"""Controlled transfer and aperture study on the frozen unified benchmark."""

from dataclasses import replace
from itertools import product
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares
from scipy.special import ndtr

from flakefinder.analysis.report import pyplot
from flakefinder.imaging.focus import estimate_focus
from flakefinder.imaging.images import write_json
from flakefinder.optics.prepare import write_rows
from flakefinder.optics.unified import SpectralCalibration, Specimen, band_quadrature
from tools.lab.dec21_color_physics import read_csv
from tools.lab.dec21_fringe_audit import metrics
from tools.lab.offline_fringe_transfer import X, extract
from tools.lab.unified_evidence import AUDIT, DEC4, PRIOR, read


ROOT = Path("results/unified-optics")
SETS = (("oxide",),("band shift",),("pedestal",),("cone",))
GOLD = Path("2026-12-07/Camera and setup/optics/aperture-focus-curves")


def spectral_transfer(out, wave, weights):
    from tools.lab.unified_optics import instrument
    fitted=SpectralCalibration(*read(ROOT/"spectral-fit.json")["fits"]["separate stack thickness"]["parameters"])
    spectral_rows=[r for r in read_csv(ROOT/"spectral-benchmark.csv") if r["model"]=="nominal" and r["split"]=="holdout"]
    aperture_rows=[r for r in read_csv(ROOT/"aperture-benchmark.csv") if r["model"]=="nominal physical"]
    rows=[]
    for oxide, shift, pedestal, cone in product((False,True),repeat=4):
        names=[n[0] for n,a in zip(SETS,(oxide,shift,pedestal,cone),strict=True) if a]
        mode=" + ".join(names) or "matched nominal"
        calibration=replace(fitted,shift_nm=fitted.shift_nm if shift else 0.,
                            pedestal=fitted.pedestal if pedestal else 0.,cone_na=fitted.cone_na if cone else .35,
                            wse2_oxide_offset_nm=fitted.wse2_oxide_offset_nm if oxide else 0.,
                            gold_oxide_offset_nm=fitted.gold_oxide_offset_nm if oxide else 0.)
        for r in spectral_rows:
            nodes,w=band_quadrature([float(r["wavelength_nm"])+calibration.shift_nm])
            sample=calibration.specimen(r["specimen"].lower())
            expected=calibration.predict(sample,calibration.instrument(.75,2.),2.,nodes[0],w[:,None])[0,0]
            rows.append(dict(task="narrowband omitted wavelength",specimen=r["specimen"],model=mode,
                             wavelength_nm=r["wavelength_nm"],measured_pp=float(r["observed_pp"]),predicted_pp=expected,
                             residual_pp=expected-float(r["observed_pp"]), cone_clipped=False))
        # A filter-center offset has no automatic white-light interpretation. Include
        # shifting the whole grid only as an explicit alternate hypothesis.
        for r in aperture_rows:
            objective,iris=int(r["objective"]),float(r["iris"])
            prior=instrument(objective,True)
            settings=(replace(prior,fill_at_2mm=2*calibration.cone_na/(2.4*prior.objective_na)) if cone else prior)
            expected=calibration.predict(calibration.specimen("wse2"),settings,iris,wave,weights,shift_grid=shift)
            value=expected[int(r["layer"])-1,"RGB".index(r["channel"])]
            rows.append(dict(task="broadband omitted setting",specimen="WSe2",model=mode,objective=objective,iris_mm=iris,
                             visit=r["visit"],channel=r["channel"],layer=r["layer"],measured_pp=float(r["measured"]),
                             predicted_pp=value,residual_pp=value-float(r["measured"]),
                             cone_clipped=settings.fill_at_2mm*iris/2>.985))
    write_rows(out/"parameter-ablation.csv",rows)
    write_json(out/"parameter-provenance.json",dict(
        stage_pixel_matrix="Measured stage displacement and image offsets, objective specific",
        band_shift="Bounded fit to specimen spectra; white-light grid shift only a counterfactual",
        pedestal="Bounded dimensionless fit; extrapolating its fraction of oxide assumes constant relative stray intensity",
        illumination_cone="Fitted narrowband effective NA. Broadband transfer anchors at measured iris 2.4 mm and tests linear radius until the model clips at .985 pupil fill.",
        pupil="No direct pupil images. Source and objective parameters are tested hypotheses, not certified metrology.",
        oxide="Nominal specimen thickness from records; fitted offsets are hypotheses",
        spectral_weights="Same archived effective weights for every broadband ablation",
        chromatic_focus="Per-channel through-Z focus from independent stacks; broad-band proxy only",
        scope="No ablation optimized on scores. The earlier bundled constrained scores are retained in benchmark.csv."))
    return rows


def focus_controls(history,out, wave,weights):
    from flakefinder.analysis.rgb_focus import read_stack
    from flakefinder.imaging.images import read_image
    from flakefinder.imaging.log_backends import score
    candidates=[(history/GOLD/name/"stack.json",name) for name in
                ("aperture-1.6mm","matched-exposure/aperture-2mm","matched-exposure/aperture-2.4mm")]
    candidates += [(p/"stack.json",p.name) for p in (history/DEC4).glob("cross-*-stack-*") if (p/"stack.json").is_file()]
    rows=[]
    for path,name in candidates:
        try:
            if name.startswith("cross-"):
                frames=[]
                for frame in read(path)["frames"]:
                    pixels=read_image(path.parent/frame["path"])
                    for i,c in enumerate("RGB"):
                        values=pixels[...,i]
                        frames.append(dict(direction=frame["direction"],band=c,sigma_px=1.,
                                           clip_fraction=float(np.mean(values>=250)),z_um=frame["z_um"],
                                           score=score(values,1.)))
            else:
                frames=list(read_stack(path,"opencv_cached"))
            for direction in sorted({f["direction"] for f in frames}):
                group={}
                for c in "RGB":
                    f=[x for x in frames if x["direction"]==direction and x["band"]==c and x["sigma_px"]==1.]
                    if not f or max(x["clip_fraction"] for x in f)>.01:
                        continue
                    result=estimate_focus([x["z_um"] for x in f],[x["score"] for x in f])
                    if result["accepted"]:
                        group[c]=result
                for c,g in group.items():
                    i="RGB".index(c)
                    rows.append(dict(visit=name,direction=direction,channel=c,z_um=g["z_um"],sigma_um=g["sigma_um"],
                                     effective_wavelength_um=float(wave@weights[:,i]),
                                     offset_to_green_um=g["z_um"]-group["G"]["z_um"] if "G" in group else None,
                                     source=path.relative_to(history).as_posix()))
        except (ValueError, KeyError,FileNotFoundError) as exc:
            rows.append(dict(visit=name,source=path.relative_to(history).as_posix(),rejection=str(exc)))
    write_rows(out/"chromatic-focus-controls.csv",rows)
    pairs=[r for r in rows if r.get("offset_to_green_um") is not None and r["channel"]!="G"
           and r["visit"]=="matched-exposure/aperture-2mm"]
    if not pairs:
        return 0.
    x=np.array([r["effective_wavelength_um"]-wave@weights[:,1] for r in pairs])
    return float(np.dot(x,[r["offset_to_green_um"] for r in pairs])/np.dot(x,x))


def spatial_shape(history,out,wave,weights,chromatic,protocol):
    from tools.lab.unified_optics import fit_shared_phase, instrument, model_edges
    root=history/GOLD
    green=weights[:,1:2]
    keep=green[:,0]>0
    wave,green=wave[keep],green[keep]
    sample=Specimen("gold",280)
    reference=instrument(50,True)
    configs={"Gaussian shape":None,"reference pupil":reference,
             "narrower pupil":replace(reference,objective_na=.45,fill_at_2mm=reference.cone(2)/.45),
             "wider pupil":replace(reference,objective_na=.62,fill_at_2mm=reference.cone(2)/.62),
             "lower fill":replace(reference,fill_at_2mm=.42),"higher fill":replace(reference,fill_at_2mm=.82),
             "focus-control chromatic":replace(reference,chromatic_um_per_um=chromatic),
             "symmetric axial":replace(reference,chromatic_um_per_um=0.),
             "source imbalance prior":replace(reference,imbalance=(.30,.15))}
    visits=[]
    for name,iris in (("aperture-1.2mm",1.2),("aperture-2mm",2.),("aperture-1.6mm",1.6),
                      ("matched-exposure/aperture-2.4mm",2.4)):
        visits.extend(extract(root/name,None,iris,1,"Linear gold",name))
    rotary=history/"2026-12-07/Studies/rotary-cross-live"
    angles=read_csv(rotary/"image-angles.csv")
    for name in protocol["gold_linear_new_orientation_codes"]:
        folder=next((p for p in (rotary/name/"adaptive-followup",rotary/name) if (p/"stack.json").is_file()),None)
        if folder is None:
            continue
        alpha=float((np.median([float(r["image_offset_deg"]) for r in angles if r["orientation"]==name])+45)%90-45)
        visits.extend(extract(folder,None,2.,1,"Linear gold",f"rotation {name}",alpha))
    visits=[r for r in visits if abs(r["ratio"]-1)>=.1]
    def role(r):
        if r["visit"].startswith("rotation"):
            return "extra rotations"
        if r["iris_mm"] not in (1.2,2.):
            return "omitted aperture"
        if r["orientation"]=="Y-facing":
            return "held orientation"
        return "held Z" if abs(r["defocus_um"])>.48 else "train"
    def shape(trace):
        left=trace[...,X<=-19].mean(-1)[...,None]
        right=trace[...,X>=19].mean(-1)[...,None]
        return (trace-left)/(right-left)
    train=[r for r in visits if role(r)=="train"]
    gauss=least_squares(lambda p:(ndtr(X/p[0])-shape(np.array([r["observed"] for r in train])))[:,abs(X)<=14].ravel(),
                        [2.],bounds=([.4],[9.])).x[0]
    training=[]
    # One shared material phase piston, with one measured amplitude used only to condition shape.
    for iris in (1.2,2.):
        group=[r for r in train if r["iris_mm"]==iris]
        ratio=np.median([r["ratio"] for r in group])
        values=shape(np.array([r["observed"] for r in group]))*100*(ratio-1)
        training.append((iris,[r["defocus_um"] for r in group],[r["normal"] for r in group],values[...,None],[[100*(ratio-1)]]))
    rows,traces,fits=[],[],{}
    for name,settings in configs.items():
        if settings is not None:
            opd,evidence=fit_shared_phase(sample,settings,wave,green,training,(0,1))
            fits[name]=evidence | {"opd_um":opd,"instrument":settings.__dict__}
        for visit in sorted({r["visit"] for r in visits}):
            group=[r for r in visits if r["visit"]==visit]
            if not group:
                continue
            iris=group[0]["iris_mm"]
            z,zi=np.unique([r["defocus_um"] for r in group],return_inverse=True)
            normals,ni=np.unique([r["normal"] for r in group],axis=0,return_inverse=True)
            if settings is None:
                pred=np.broadcast_to(ndtr(X/gauss),(len(group),len(X)))
            else:
                from flakefinder.optics.unified import hybrid_scales, plateau
                ratios=[r["ratio"] for r in train if r["iris_mm"]==iris] or [r["ratio"] for r in train]
                scales=hybrid_scales(plateau(sample,settings,iris,wave,green),[[100*(np.median(ratios)-1)]])
                pred=shape(model_edges(sample,settings,iris,z,normals,(0,1),wave,green,scales,opd)[zi,ni,:,0])
            for i,r in enumerate(group):
                obs=shape(r["observed"])
                rms=100*np.sqrt(np.mean((pred[i,abs(X)<=14]-obs[abs(X)<=14])**2))
                fm,fp=metrics(X,obs*100),metrics(X,pred[i]*100)
                item=dict(model=name,split=role(r),visit=r["visit"],iris_mm=iris,edge=r["edge"],z_um=r["defocus_um"],
                          orientation=r["orientation"],shape_rms_pct_of_step=rms)
                rows.append(item|{f"{k}_measured":v for k,v in fm.items()}|{f"{k}_predicted":v for k,v in fp.items()})
                if r["visit"]=="matched-exposure/aperture-2.4mm" and i==len(group)//2:
                    traces.append(item|dict(observed=(100*obs).tolist(),predicted=(100*pred[i]).tolist()))
    write_rows(out/"pupil-shape-benchmark.csv",rows)
    write_json(out/"pupil-shape-fit.json",fits)
    return rows,traces


def aperture_tradeoff(history,out):
    from tools.lab.dec21_aperture_models import annotated_edges, average_records, inputs, profiles
    from tools.lab.unified_optics import matrix
    cache=PRIOR/"inputs"
    records=inputs(history,include_clipped=True,full_stacks=True)
    work=Path(".local/unified-optics-averages")
    work.mkdir(parents=True,exist_ok=True)
    average_records(records,work)
    edges,pairs=annotated_edges(cache/"dec11-review")
    pick=[e for e,p in zip(edges,pairs,strict=True) if tuple(p)==(1,2)]
    p=np.sqrt(abs(np.linalg.det(matrix(50))))
    rows=[]
    for r in records:
        traces=profiles(r["average"],pick,r["registration"],r["clipped"])
        for i,e in enumerate(pick):
            for c,ch in enumerate("RGB"):
                y=traces[i,:,c]
                if not np.isfinite(y).all():
                    continue
                left,right=y[X<=-19].mean(),y[X>=19].mean()
                if abs(right-left)<.3:
                    continue
                relative=(y-left)/(right-left)
                crossings=[]
                for level in (.1,.9):
                    ids=np.flatnonzero((relative[1:]>=level)&(relative[:-1]<level))
                    values=[X[k]+(level-relative[k])/(relative[k+1]-relative[k]) for k in ids]
                    crossings.append(min(values,key=abs) if values else np.nan)
                width=crossings[1]-crossings[0]
                rows.append(dict(iris_mm=r["iris"],visit=r["name"],exposure_ms=r["exposure_ms"],channel=ch,
                                 edge=e.name,z_relative_um=r["selected_z"]-r["focus"],
                                 edge_10_90_um=width*p if np.isfinite(width) and width>=0 else None,
                                 gap_pp=right-left,**metrics(X,y)))
    write_rows(out/"aperture-edge-measurements.csv",rows)
    data=read_csv(AUDIT/"layer-separability.csv")
    measurements=[]
    for r in data:
        if (r["lower"],r["upper"]) not in (("1","2"),("1L eroded mask","2L eroded mask")):
            continue
        cnr=float(r["temporal_cnr"] or "nan")
        exposure=float(r["exposure_ms"])
        measurements.append(r|dict(temporal_cnr_squared_per_ms=cnr**2/exposure,
                                   nominal_noise_equivalent_ms_for_cnr4=16*exposure/cnr**2 if cnr>0 else None))
    write_rows(out/"aperture-operating-tradeoff.csv",measurements)
    return rows,measurements,records


def image_transfer(history,out,records,wave,weights,calibration,protocol):
    from scipy.ndimage import distance_transform_edt
    import cv2
    from flakefinder.optics.unified import image_power, plateau
    from tools.lab.dec21_aperture_models import common_geometry, measure
    from tools.lab.unified_optics import instrument, matrix
    anchor=records[0]
    labels=common_geometry(history,Path("results/2026-12-21/optical-replay/broadband-average-50x.png"),[anchor])
    labels=cv2.warpAffine(labels,np.column_stack((np.eye(2),anchor["registration"])),labels.shape[::-1],
                         flags=cv2.INTER_NEAREST,borderValue=255)
    for r in records:
        r["registration"]=np.zeros(2)
    oxide,_,_=measure(records,labels)
    view=np.s_[427:651,448:672]
    lab=labels[view]
    geometry=np.where(lab<=2,lab,0)
    valid_geometry=distance_transform_edt(lab<=2)>10
    valid_geometry[:12]=valid_geometry[-12:]=valid_geometry[:,:12]=valid_geometry[:,-12:]=False
    material_edge=(cv2.dilate(geometry,np.ones((3,3),np.uint8))!=cv2.erode(geometry,np.ones((3,3),np.uint8)))
    distance=distance_transform_edt(~material_edge)
    rows=[]
    fig,ax=pyplot().subplots(2,5,figsize=(12,5.6),layout="constrained")
    base=instrument(50,True)
    for i,r in enumerate(records):
        iris=r["iris"]
        if iris not in protocol["full_field_holdout_mm"]:
            continue
        z=r["selected_z"]-r["focus"]
        obs=100*(r["image"][view]/oxide[i][view]-1)
        allowed=valid_geometry[...,None]&~r["invalid"][view]&np.isfinite(obs)
        configs=(
            ("matched nominal",Specimen("wse2",90),base,wave,SpectralCalibration()),
            ("oxide only",calibration.specimen("wse2"),base,wave,SpectralCalibration()),
            ("oxide + pedestal",calibration.specimen("wse2"),base,wave,calibration),
            ("joint transfer",calibration.specimen("wse2"),
             replace(base,fill_at_2mm=2*calibration.cone_na/(2.4*base.objective_na)),wave+calibration.shift_nm/1000,calibration),
        )
        for j,(name,sample,optics,nodes,adjust) in enumerate(configs):
            powers=image_power(geometry,sample,optics,iris,z,matrix(50),nodes,weights)
            predicted=100*(adjust.relative_image(powers,plateau(sample,optics,iris,nodes,weights)[0])-1)
            residual=predicted-obs
            for c,ch in enumerate("RGB"):
                for domain,mask in (("native crop",allowed[...,c]),("edge",allowed[...,c]&(distance<8)),
                                    ("interior",allowed[...,c]&(distance>=8))):
                    if mask.any():
                        rows.append(dict(iris_mm=iris,model=name,channel=ch,domain=domain,pixels=int(mask.sum()),
                                         rms_pp=np.sqrt(np.mean(residual[...,c][mask]**2)),
                                         bias_pp=np.mean(residual[...,c][mask])))
            if iris==2.4:
                ax[0,j+1].imshow(np.where(allowed[...,0],predicted[...,0],np.nan),cmap="RdBu_r",vmin=-15,vmax=15)
                ax[0,j+1].set_title(name)
                m=ax[1,j+1].imshow(np.where(allowed[...,0],residual[...,0],np.nan),cmap="RdBu_r",vmin=-15,vmax=15)
        if iris==2.4:
            ax[0,0].imshow(np.where(allowed[...,0],obs[...,0],np.nan),cmap="RdBu_r",vmin=-15,vmax=15)
            ax[0,0].set_title("Measured")
    ax[1,0].axis("off")
    for a in ax.flat:
        a.set(xticks=[],yticks=[])
    fig.colorbar(m,ax=ax,label="Red contrast or signed residual (pp)")
    fig.suptitle("Native 50× crop · held 2.4 mm · same RGB weights and fixed contour")
    fig.savefig(out/"broadband-physical-transfer.png",dpi=150)
    pyplot().close(fig)
    write_rows(out/"broadband-image-ablation.csv",rows)


def summarize(out, ablation, shapes, traces, edges, practical):
    groups={}
    for r in ablation:
        group=(r["task"],r["specimen"],r.get("objective"),r.get("iris_mm"),r["model"])
        groups.setdefault(group,[]).append(r["residual_pp"])
    write_rows(out/"parameter-ablation-summary.csv",[dict(task=k[0],specimen=k[1],objective=k[2],iris_mm=k[3],model=k[4],
                   rows=len(y),rms_pp=np.sqrt(np.mean(np.square(y)))) for k,y in groups.items()])
    med={}
    for r in shapes:
        med.setdefault((r["model"],r["split"]),[]).append(r["shape_rms_pct_of_step"])
    write_rows(out/"pupil-shape-summary.csv",[dict(model=m,split=s,profiles=len(y),median_shape_rms=np.median(y))
                                             for (m,s),y in med.items()])
    plt=pyplot()
    fig,ax=plt.subplots(2,2,figsize=(11,7),layout="constrained")
    select=[r for r in ablation if r["task"].startswith("broadband") and r["objective"]==50 and r["iris_mm"]==2.4]
    for name in ("matched nominal","oxide","cone","oxide + band shift + pedestal + cone"):
        q=[r for r in select if r["model"]==name]
        ax[0,0].scatter([r["measured_pp"] for r in q],[r["predicted_pp"] for r in q],label=name)
    ax[0,0].axline((0,0),slope=1,c=".45",lw=.8)
    ax[0,0].set(title="50×, 2.4 mm · matched weights",xlabel="Measured contrast (%)",ylabel="Predicted contrast (%)")
    ax[0,0].legend(frameon=False,fontsize=7)
    if traces:
        ax[0,1].scatter(X,traces[0]["observed"],color="black",s=12,label="Observed")
    for r in traces:
        if r["model"] in ("Gaussian shape","reference pupil","narrower pupil","focus-control chromatic"):
            ax[0,1].plot(X,r["predicted"],label=r["model"])
    ax[0,1].set(title="Gold edge · held 2.4 mm",xlabel="Distance (px)",ylabel="Percent of observed step")
    ax[0,1].legend(frameon=False,fontsize=7)
    for c in "RGB":
        rows=[r for r in practical if r["objective"]=="50" and r["channel"]==c and r["temporal_cnr"] and float(r["iris_mm"])<=2.4]
        ax[1,0].scatter([float(r["exposure_ms"]) for r in rows],[float(r["temporal_cnr"]) for r in rows],label=c)
    ax[1,0].set(title="50× provisional 1L–2L · practical apertures",xlabel="Recorded exposure (ms)",ylabel="Temporal CNR")
    ax[1,0].legend(frameon=False)
    red=[r for r in edges if r["channel"]=="R"]
    ax[1,1].scatter([r["iris_mm"] for r in red],[r["excursion_pp"] for r in red],s=16,alpha=.6)
    ax[1,1].set(title="Measured 50× red edge fringes",xlabel="Iris (mm)",ylabel="Fringe excursion (pp)")
    fig.savefig(out/"physical-refinement.png",dpi=150)
    plt.close(fig)


def refine(history,out):
    from tools.lab.unified_detector import detector
    from tools.lab.unified_optics import CACHE, aperture_data
    out.mkdir(parents=True,exist_ok=True)
    fit=read(ROOT/"spectral-fit.json")["fits"]["separate stack thickness"]["parameters"]
    protocol=read(ROOT/"splits.json")
    radiometry=read(ROOT/"radiometry.json")
    wave,weights=(np.asarray(radiometry[key]) for key in ("effective_broadband_wavelength_um","effective_weights"))
    ablation=spectral_transfer(out,wave,weights)
    chromatic=focus_controls(history,out,wave,weights)
    print("Transfer ablations and independent focus controls complete",flush=True)
    rows,traces=spatial_shape(history,out,wave,weights,chromatic,protocol)
    edges,practical,records=aperture_tradeoff(history,out)
    summarize(out,ablation,rows,traces,edges,practical)
    image_transfer(history,out,records,wave,weights,SpectralCalibration(*fit),protocol)
    train=[r for r in aperture_data(CACHE) if r["iris"] not in protocol["color_holdout_iris_mm"]]
    detector(history,out,train,wave,weights,SpectralCalibration(*fit).specimen("wse2"))
