"""Rebuild the consolidated optical calibration and blinded-by-split archive benchmarks."""

import argparse
from pathlib import Path

import cv2
import numpy as np
from scipy.ndimage import distance_transform_edt
from scipy.optimize import least_squares
from scipy.special import ndtr

from flakefinder.analysis.report import pyplot
from flakefinder.imaging.images import read_image, write_json
from flakefinder.optics.prepare import write_rows
from flakefinder.optics.unified import (Instrument, Specimen, band_quadrature, contrast, edge_power, edge_profile,
                                      field_table, hybrid_scales, image_power, plateau)
from tools.lab.dec21_aperture_models import annotated_edges, average_records, common_geometry, inputs, measure, profiles
from tools.lab.dec21_color_physics import read_csv
from tools.lab.dec21_fringe_audit import metrics
from tools.lab.offline_color_transfer import aperture_data
from tools.lab.offline_fringe_transfer import X, extract
from tools.lab.unified_evidence import PRIOR, independent_spatial, inventory, radiation, read, spectral


ROOT = Path("results/unified-optics")
CACHE = PRIOR/"inputs"
MATRIX = read(Path("results/2026-12-16/objective-matrices.json"))["objectives"]
MODELS = ("nominal physical", "constrained physical", "empirical", "hybrid")


def matrix(objective):
    return np.asarray(MATRIX[str(objective)]["pixel_to_stage_um"])


def instrument(objective, calibrated=False, *, legacy=False):
    if objective==50 and calibrated:
        # Freeze the independent gold-stack candidate from the December cross replay.
        return Instrument(.52,.52 if legacy else .62,0.0 if legacy else 2.4)
    if objective==50:
        return Instrument(.50,.62)
    return Instrument(.45,.62)


def aperture_predict(train, query, objective):
    result = np.empty((2,3))
    for layer in (1,2):
        for i,ch in enumerate("RGB"):
            group = [r for r in train if r["layer"]==layer and r["channel"]==ch and r["objective"]==objective]
            grouped = {}
            for r in group:
                grouped.setdefault(r["iris"],[]).append(r["measured"])
            x = np.array(sorted(grouped))
            y = np.array([np.mean(grouped[v]) for v in x])
            transform = (lambda a:a*a/(a*a+2.4**2)) if objective==50 else (lambda a:np.log(a/2.4))
            a = np.linalg.lstsq(np.c_[np.ones(len(x)),transform(x)],y,rcond=None)[0] if len(x)>1 else [y.mean(),0.]
            result[layer-1,i] = np.array([1.,transform(query)])@a
    return result


def flat_proxy(wave, weights):
    """Neutral spectrum sensitivity comparator over the same observed support."""
    plain = np.array(weights>0,float)
    return plain/plain.sum(axis=0)


def aperture(out, wave, weights, protocol, stack_fit):
    rows = aperture_data(CACHE)
    held = protocol["color_holdout_iris_mm"]
    train = [r for r in rows if r["iris"] not in held]
    fit = stack_fit["separate stack thickness"]["parameters"]
    upgraded = Specimen("wse2",90+fit[3])

    def predictions(objective, iris):
        reference = Specimen("wse2",90)
        outlook = aperture_predict(train,iris,objective)
        return (contrast(plateau(reference,instrument(objective),iris,wave,flat_proxy(wave,weights))),
                contrast(plateau(upgraded,instrument(objective,True),iris,wave,weights)), outlook,outlook)

    color_rows = []
    for r in rows:
        if r["iris"] not in held:
            continue
        scores = predictions(r["objective"],r["iris"])
        for mode, value in zip(MODELS,scores,strict=True):
            y = value[r["layer"]-1,"RGB".index(r["channel"])]
            color_rows.append(r | dict(model=mode,split="whole aperture holdout",predicted_pp=float(y),
                                       residual_pp=float(y-r["measured"])))
    gaps = []
    for r in color_rows:
        if r["layer"]!=1:
            continue
        match = next((t for t in color_rows if t["layer"]==2 and all(r[k]==t[k] for k in
                     ("objective","visit","iris","channel","model"))),None)
        if match:
            measured = match["measured"]-r["measured"]
            predicted = match["predicted_pp"]-r["predicted_pp"]
            gaps.append({k:r[k] for k in ("objective","visit","iris","channel","model")} |
                        dict(observed_gap_pp=measured,predicted_gap_pp=predicted,residual_pp=predicted-measured))
    write_rows(out/"aperture-benchmark.csv",color_rows)
    write_rows(out/"layer-gap-benchmark.csv",gaps)
    return train,color_rows,gaps,upgraded


def model_edges(sample, settings, iris, z, normals, pair, wave, weights, scales=None, opd=0.):
    return edge_profile(sample,settings,iris,z,X,matrix(50),normals,pair,wave,weights,scales,opd)


def fit_shared_phase(sample, settings, wave, weights, training, pair):
    """Fit one OPD per material step to all training apertures and normals."""
    cache=[]
    for iris,z,normals,observed,forecast in training:
        z=np.broadcast_to(z,(len(normals),))
        heights,i=np.unique(z,return_inverse=True)
        normals,j=np.unique(normals,axis=0,return_inverse=True)
        scales=hybrid_scales(plateau(sample,settings,iris,wave,weights),forecast)
        terms=[]
        for wl,w in zip(wave,weights,strict=True):
            basis=settings.basis(float(wl),iris,heights,X,matrix(50),normals)
            a,b,dc,src=basis
            basis=(a[i,j][:,None],b[i,j][:,None],dc[i],src)
            amplitude=field_table(sample,[wl],np.linalg.norm(src[:,:2],axis=1))[0]
            terms.append((wl,w,basis,amplitude))
        valid=np.isfinite(observed)&(abs(X)[None,:,None]<=14)
        cache.append((observed,valid,terms,scales))

    def residual(p):
        errors=[]
        for observed,valid,terms,scales in cache:
            signal=np.zeros(observed.shape)
            background=np.zeros((len(observed),observed.shape[-1]))
            for wl,rows,basis,amplitude in terms:
                phase=np.exp(2j*np.pi*p[0]*np.arange(amplitude.shape[-1])/wl)
                for c,w in enumerate(rows):
                    if w>0:
                        high,low=edge_power(basis,amplitude*phase*scales[:,c],*pair)
                        signal[...,c] += w*high[:,0]
                        background[:,c] += w*low
            errors.append((100*(signal/background[:,None,:]-1)-observed)[valid])
        return np.concatenate(errors)
    fits=[least_squares(residual,[v],bounds=([-.3],[.3]),loss="soft_l1",f_scale=4.)
          for v in (-.17,0.,.17)]
    best=min(fits,key=lambda z:z.cost)
    errors=residual(best.x)
    return float(best.x[0]),dict(bounds_um=[-.3,.3],training_rms_pp=float(np.sqrt(np.mean(errors**2))),
                                 samples=len(errors), alternative_optima_um=[float(r.x[0]) for r in fits])


def edge_row(r, model, observed, predicted, output, traces):
    ref, fit = metrics(X,observed),metrics(X,predicted)
    error=predicted-observed
    output.append(r | dict(model=model,residual_pp=float(np.sqrt(np.mean(error[abs(X)<=14]**2))),
                           **{f"{key}_{term}": stats.get(key) for key in ref for term,stats in
                              (("measured",ref),("predicted",fit))}))
    if (r["orientation"]=="Y-facing" and abs(r["defocus_um"])<.2) or r.get("panel"):
        traces.append(r | dict(model=model,observed_pp=observed.tolist(),predicted_pp=predicted.tolist()))


def gold_edges(history, out, protocol, wave, weights, stack_fit):
    legacy = history/"2026-11-30/Spectra/filter-cross50"
    rows, rejected = [],[]
    for point in read(CACHE/"dec11-review/gold-filtered-inputs.json")["visits"]:
        nm,site = int(point["wavelength_nm"]),point["visit"]
        try:
            rows.extend(extract(legacy/site/"stack",nm,2.,"RGB".index(point["channel"]),"legacy",site))
        except ValueError as exc:
            rejected.append(dict(visit=site,reason=str(exc)))
    train = [r for r in rows if r["band_nm"] in protocol["gold_legacy_spatial_train_nm"] and
             abs(r["defocus_um"])<=protocol["gold_training_abs_z_um"] and r["orientation"]=="X-facing"]
    waves = sorted(set(r["band_nm"] for r in train))
    ratios = [np.median([r["ratio"] for r in train if r["band_nm"]==nm]) for nm in waves]
    train_power = np.array([r["observed"] for r in train])*100
    def gaussian(p,x=X):
        return ndtr(x/p[0])
    step = (np.array([r["ratio"] for r in train])-1)*100
    baseline_width = least_squares(lambda p:(step[:,None]*gaussian(p)-train_power)[:,abs(X)<=14].ravel(),
                                   [2.],bounds=([.4],[9.])).x
    legacy_nominal = Specimen("gold",280)
    offset = stack_fit["separate stack thickness"]["parameters"][4]
    legacy_constrained = Specimen("gold",280+offset)
    physical = instrument(50,True,legacy=True)
    rings = {}
    for nm in waves:
        group = [r for r in train if r["band_nm"]==nm]
        z = np.array([r["defocus_um"] for r in group])
        normals = np.array([r["normal"] for r in group])
        _, zi = np.unique(z,return_inverse=True)
        _, ni = np.unique(normals,axis=0,return_inverse=True)
        ring = []
        wav, pri = band_quadrature([nm])
        amplitudes = plateau(legacy_constrained,physical,2.,wav[0],pri[:,None])
        scaling=hybrid_scales(amplitudes,[[100*(ratios[waves.index(nm)]-1)]])
        for wl,w in zip(wav[0],pri,strict=True):
            a,b,dc,src=physical.basis(float(wl),2.,np.unique(z),X,matrix(50),np.unique(normals,axis=0))
            terms=(a[zi,ni][:,None],b[zi,ni][:,None],dc[zi],src)
            fields = field_table(legacy_constrained,[wl],np.linalg.norm(src[:,:2],axis=1))[0]*scaling[:,0]
            ring.append((wl,w,terms,fields))
        rings[nm]=(np.array([r["observed"] for r in group])*100,ring)
    def objective(p):
        pieces=[]
        for truth,ring in rings.values():
            lines=np.zeros(truth.shape)
            oxide=np.zeros(len(truth))
            for nm,w,terms,amplitude in ring:
                updated=amplitude.copy()
                updated[...,1] *= np.exp(2j*np.pi*p[0]/nm)
                pred,low=edge_power(terms,updated,0,1)
                lines += w*pred[:,0]
                oxide += w*low
            pieces.append((100*(lines/oxide[:,None]-1)-truth)[:,abs(X)<=14].ravel())
        return np.concatenate(pieces)
    result = min([least_squares(objective,[s],bounds=([-.3],[.3]),loss="soft_l1",f_scale=4.)
                  for s in (-.2,0.,.2)],key=lambda t:t.cost)
    opd=float(result.x[0])
    data,traces=[],[]
    for nm in sorted(set(r["band_nm"] for r in rows)):
        collection = [r for r in rows if r["band_nm"]==nm]
        z,zi = np.unique([r["defocus_um"] for r in collection],return_inverse=True)
        normal,ni = np.unique([r["normal"] for r in collection],axis=0,return_inverse=True)
        wav,w = band_quadrature([nm])
        w=w[:,None]
        step = 100*(np.interp(nm,waves,ratios)-1)
        amp=plateau(legacy_constrained,physical,2.,wav[0],w)
        scales=hybrid_scales(amp,[[step]])
        preds=(model_edges(legacy_nominal,instrument(50),2.,z,normal,(0,1),wav[0],w)[zi,ni,:,0],
               model_edges(legacy_constrained,physical,2.,z,normal,(0,1),wav[0],w)[zi,ni,:,0],
               np.broadcast_to(step*gaussian(baseline_width),(len(collection),len(X))),
               model_edges(legacy_constrained,physical,2.,z,normal,(0,1),wav[0],w,scales,opd)[zi,ni,:,0])
        for i,r in enumerate(collection):
            orientation = r["orientation"]
            split = ("omitted wavelength" if nm not in waves else "orientation holdout" if orientation=="Y-facing"
                     else "Z holdout" if abs(r["defocus_um"])>protocol["gold_training_abs_z_um"] else "train")
            for mode,p in zip(MODELS,preds,strict=True):
                edge_row(dict(dataset="legacy gold scene 16",visit=r["visit"],edge=r["edge"],wavelength_nm=nm,
                              defocus_um=r["defocus_um"],orientation=orientation,split=split,
                              shift_xy_px=r["observed_xy_shift_px"]),mode,r["observed"]*100,p[i],data,traces)

    rotary = history/"2026-12-07/Studies/rotary-cross-live"
    angles=read_csv(rotary/"image-angles.csv")
    broad = history/"2026-12-07/Camera and setup/optics/aperture-focus-curves"
    references=[]
    for visit,iris in (("aperture-1.2mm",1.2),("aperture-2mm",2.0)):
        references.extend(extract(broad/visit,None,iris,1,"linear gold",visit))
    iris_base = {d:np.median([r["ratio"] for r in references if r["iris_mm"]==d]) for d in (1.2,2.)}
    checks=[(broad/v,iris,v,None,"aperture holdout") for v,iris in
            (("aperture-1.6mm",1.6),("matched-exposure/aperture-2.4mm",2.4))]
    for visit in sorted({r["orientation"] for r in angles}):
        folder=rotary/visit
        for candidate in (folder/"adaptive-followup",folder):
            if (candidate/"stack.json").is_file():
                folder=candidate
                break
        value=float((np.median([float(r["image_offset_deg"]) for r in angles if r["orientation"]==visit])+45)%90-45)
        checks.append((folder,2.,visit,value,"additional orientation holdout"
                       if visit in protocol["gold_linear_new_orientation_codes"] else "prior orientation replay"))
    green=weights[:,1:2]
    active=green[:,0]>0
    phase_train=[]
    for iris in iris_base:
        group=[r for r in references if r["iris_mm"]==iris and abs(r["defocus_um"])<=.48 and
               r["orientation"]=="X-facing"]
        phase_train.append((iris,[r["defocus_um"] for r in group],[r["normal"] for r in group],
                            np.array([r["observed"] for r in group])[...,None]*100,
                            [[100*(iris_base[iris]-1)]]))
    broad_opd,broad_proof=fit_shared_phase(legacy_constrained,instrument(50,True),wave[active],green[active],
                                          phase_train,(0,1))
    def broad_predict(z,normals,iris):
        amp=plateau(legacy_constrained,instrument(50,True),iris,wave,green)
        step=100*(np.interp(iris,list(iris_base),list(iris_base.values()))-1)
        scales=hybrid_scales(amp,[[step]])
        return (model_edges(legacy_nominal,instrument(50),iris,z,normals,(0,1),wave[active],green[active]),
                model_edges(legacy_constrained,instrument(50,True),iris,z,normals,(0,1),wave[active],green[active]),
                np.broadcast_to(step*gaussian(baseline_width)[None,None,:,None],(len(z),len(normals),len(X),1)),
                model_edges(legacy_constrained,instrument(50,True),iris,z,normals,(0,1),wave[active],green[active],scales,broad_opd))
    for folder,iris,id_,angle,split in checks:
        try:
            collection=extract(folder,None,iris,1,"linear gold",id_,angle)
        except (ValueError,FileNotFoundError) as exc:
            rejected.append(dict(visit=id_,reason=str(exc)))
            continue
        z,zi=np.unique([r["defocus_um"] for r in collection],return_inverse=True)
        norm,ni=np.unique([r["normal"] for r in collection],axis=0,return_inverse=True)
        for mode,p in zip(MODELS,broad_predict(z,norm,iris),strict=True):
            for k,r in enumerate(collection):
                edge_row(dict(dataset="Dec07 gold broadband Linear campaign",visit=id_,edge=r["edge"],iris_mm=iris,
                              defocus_um=r["defocus_um"],orientation=r["orientation"],split=split,
                              shift_xy_px=r["observed_xy_shift_px"]),mode,r["observed"]*100,p[zi[k],ni[k],:,0],data,traces)
    write_json(out/"edge-calibration.json",dict(legacy_hybrid_opd_um=opd,legacy_gaussian_width_px=float(baseline_width[0]),
               legacy_training_nm=waves,legacy_plateau_ratios=ratios,linear_gold_training_plateaus=iris_base,
               linear_gold_opd_um=broad_opd,linear_gold_phase_proof=broad_proof,rejected=rejected))
    return data,traces


def wse2_image(history,out,protocol,train,wave,weights,upgraded,radiometry):
    visits=inputs(history,include_clipped=True,full_stacks=True)
    work=Path(".local/unified-optics-averages")
    work.mkdir(parents=True,exist_ok=True)
    average_records(visits,work)
    training_anchor=visits[0]
    labels=common_geometry(history,Path("results/2026-12-21/optical-replay/broadband-average-50x.png"),[training_anchor])
    origin=training_anchor["registration"]
    # Freeze the training camera coordinate plane. Holdout offsets are diagnostics only.
    labels=cv2.warpAffine(labels,np.column_stack((np.eye(2),origin)),labels.shape[::-1],
                         flags=cv2.INTER_NEAREST,borderValue=255)
    for r in visits:
        r["native_drift_diagnostic_px"]=r["registration"]
        r["registration"]=np.zeros(2)
    oxide, _, _=measure(visits,labels)
    edges,pairs=annotated_edges(CACHE/"dec11-review")
    pick=[e for e,p in zip(edges,pairs,strict=True) if tuple(p)==(1,2)]
    normals=np.array([e.normal_xy for e in pick])
    # Cross-calibrated shapes and empirical RGB forecasts from other aperture settings.
    # No held-target plateaus, fitted translation or contrast correction enters predictions.
    image_rows,edge_rows,traces=[],[],[]
    y0,x0=np.rint(pick[2].center_xy[::-1]).astype(int)-112
    bounds=np.s_[y0:y0+224,x0:x0+224]
    lab=labels[bounds].copy()
    known=lab<=2
    edge_mask=(cv2.dilate(lab,np.ones((3,3),np.uint8))!=cv2.erode(lab,np.ones((3,3),np.uint8)))&known
    edge_dist=distance_transform_edt(~edge_mask)
    valid_geom=distance_transform_edt(known)>10
    valid_geom[:12]=valid_geom[-12:]=valid_geom[:,:12]=valid_geom[:,-12:]=False
    prop=np.where(known,lab,0)
    train_visits=[i for i,v in enumerate(visits) if v["iris"] not in protocol["full_field_holdout_mm"]]
    phase_train=[]
    for i in train_visits:
        record=visits[i]
        if record["iris"] not in (1.2,2.) or "repeat" in record["name"]:
            continue
        data=profiles(record["average"],pick,record["registration"],record["clipped"])
        keep=[a for a,e in enumerate(pick) if e.name not in ("P3","P6")]
        phase_train.append((record["iris"],record["selected_z"]-record["focus"],normals[keep],data[keep],
                            aperture_predict([r for r in train if r["iris"]!=record["iris"]],record["iris"],50)))
    opd,proof=fit_shared_phase(upgraded,instrument(50,True),wave,weights,phase_train,(1,2))
    write_json(out/"wse2-geometry-phase.json",dict(shared_opd_um=opd,fit=proof,anchor=training_anchor["name"],
               crop_xywh=[int(x0),int(y0),224,224],holdout_placements="native camera coordinates; no target shifts",
               registration_diagnostics_px={r["name"]:r["native_drift_diagnostic_px"].tolist() for r in visits}))
    rates=np.array([np.median(oxide[i],axis=(0,1))/visits[i]["exposure_ms"] for i in train_visits
                    if visits[i]["iris"]!=4.])
    absrate=np.nanmedian(rates,axis=0)
    surfaces=np.array([oxide[i]/np.median(oxide[i],axis=(0,1)) for i in train_visits if visits[i]["iris"]!=4.])
    shading=np.median(surfaces,axis=0)
    sample_size=(labels.shape[1]//2,labels.shape[0]//2)
    def down(image):
        return cv2.resize(image,sample_size,interpolation=cv2.INTER_AREA)
    field_labels=cv2.resize(labels,sample_size,interpolation=cv2.INTER_NEAREST)
    field_known=field_labels<=2
    field_geom=distance_transform_edt(field_known)>5
    field_geom[:6]=field_geom[-6:]=field_geom[:,:6]=field_geom[:,-6:]=False
    field_edges=(cv2.dilate(field_labels,np.ones((3,3),np.uint8))!=
                 cv2.erode(field_labels,np.ones((3,3),np.uint8)))&field_known
    field_distance=2*distance_transform_edt(~field_edges)
    field_prop=np.where(field_known,field_labels,0)
    figures=[]
    for i,record in enumerate(visits):
        iris=record["iris"]
        if iris not in protocol["full_field_holdout_mm"]:
            continue
        z=record["selected_z"]-record["focus"]
        empirical=aperture_predict(train,iris,50)
        nom=Specimen("wse2",90)
        nf=instrument(50)
        cf=instrument(50,True)
        flat=flat_proxy(wave,weights)
        a=plateau(nom,nf,iris,wave,flat)
        b=plateau(upgraded,cf,iris,wave,weights)
        scales=hybrid_scales(b,empirical)
        smooth=ndtr(X/2)
        empirical_step=100*((1+empirical[1]/100)/(1+empirical[0]/100)-1)
        pred_edges=(model_edges(nom,nf,iris,[z],normals,(1,2),wave,flat)[0],
                    model_edges(upgraded,cf,iris,[z],normals,(1,2),wave,weights)[0],
                    np.broadcast_to(smooth[None,:,None]*empirical_step,(len(pick),len(X),3)),
                    model_edges(upgraded,cf,iris,[z],normals,(1,2),wave,weights,scales,opd)[0])
        observed=profiles(record["average"],pick,record["registration"],record["clipped"])
        for mode, pred in zip(MODELS,pred_edges,strict=True):
            for k,e in enumerate(pick):
                for c,channel in enumerate("RGB"):
                    if np.isfinite(observed[k,:,c]).all():
                        edge_row(dict(dataset="WSe2 provisional terrace",visit=record["name"],edge=e.name,
                                      defocus_um=z,split="aperture holdout",orientation="Y-facing" if e.name in ("P3","P6") else "X-facing",
                                      iris_mm=iris,channel=channel,panel=e.name=="P3"),
                                 mode,observed[k,:,c],pred[k,:,c],edge_rows,traces)
        comparisons=(
            ("crop",prop,valid_geom,edge_dist,record["image"][bounds],oxide[i][bounds],
             record["invalid"][bounds],shading[bounds],1),
            ("field",field_prop,field_geom,field_distance,down(record["image"]),down(oxide[i]),
             down(record["invalid"].astype(np.float32))>0,down(shading),2),
        )
        for scope,geom,known,distance,pixels,reference,invalid,spatial,step in comparisons:
            normalized=pixels/reference
            valid=known[...,None]&~invalid&np.isfinite(normalized)
            truth=100*(normalized-1)
            mapping=step*matrix(50)
            pred=[image_power(geom,nom,nf,iris,z,mapping,wave,flat)/a[0],
                  image_power(geom,upgraded,cf,iris,z,mapping,wave,weights)/b[0],
                  cv2.GaussianBlur(np.vstack([np.ones(3),1+empirical/100])[geom],(0,0),2/step),
                  image_power(geom,upgraded,cf,iris,z,mapping,wave,weights,scales,opd_um=opd)/b[0]]
            for mode,p in zip(MODELS,pred,strict=True):
                raw_prediction=radiometry.render(p,record["exposure_ms"],absrate,spatial)
                for domain,mask in (("full "+scope,valid),(scope+" interior",valid&(distance>=8)[...,None]),
                                    (scope+" edge",valid&(distance<8)[...,None])):
                    for c,ch in enumerate("RGB"):
                        ok=mask[...,c]
                        if ok.any():
                            d=100*(p[...,c]-1)-truth[...,c]
                            err=raw_prediction[...,c]-pixels[...,c]
                            image_rows.append(dict(visit=record["name"],iris_mm=iris,channel=ch,model=mode,mask=domain,
                                                   sampling_step=step,pixels=int(ok.sum()),rms_pp=float(np.sqrt(np.mean(d[ok]**2))),
                                                   bias_pp=float(np.mean(d[ok])),reference_frozen_rms_dn=float(np.sqrt(np.mean(err[ok]**2))),
                                                   typical_repeat_noise_dn=float(np.median(radiometry.sigma(
                                                       pixels[ok],len(record["selected"]))[:,c]))))
            if scope == "crop":
                figures.append((iris,truth,np.array(pred)*100-100,valid))
    write_rows(out/"image-benchmark.csv",image_rows)
    return image_rows,edge_rows,traces,figures


def plots(out,spectral_rows,color_rows,edge_rows,traces,images):
    plt=pyplot()
    fig,ax=plt.subplots(2,2,figsize=(11,6.5),layout="constrained")
    for column,material in enumerate(("WSe2","gold")):
        rows=[r for r in spectral_rows if r["specimen"]==material and r["split"]=="holdout"]
        first=[r for r in rows if r["model"]=="nominal"]
        ax[0,column].scatter([r["wavelength_nm"] for r in first],[r["observed_pp"] for r in first],c="black",label="Measured",zorder=4)
        for mode in dict.fromkeys(r["model"] for r in rows):
            values=[r for r in rows if r["model"]==mode]
            ax[0,column].scatter([r["wavelength_nm"] for r in values],[r["predicted_pp"] for r in values],label=mode,s=25)
            ax[1,column].scatter([r["wavelength_nm"] for r in values],[r["residual_pp"] for r in values],s=25)
        ax[0,column].set(title=material,ylabel="Contrast (%)")
        ax[1,column].axhline(0,color=".55",linewidth=.7)
        ax[1,column].set(xlabel="Omitted wavelength (nm)",ylabel="Signed residual (pp)")
        ax[0,column].legend(frameon=False,fontsize=7)
    fig.savefig(out/"spectral-holdouts.png",dpi=150)
    plt.close(fig)
    fig,ax=plt.subplots(2,2,figsize=(11,7),layout="constrained")
    for a,iris in zip(ax[0],(2.4,8.5),strict=True):
        rows=[r for r in traces if r.get("panel") and r.get("iris_mm")==iris and r.get("channel")=="R"]
        if rows:
            a.scatter(X,rows[0]["observed_pp"],c="black",s=13,label="Observed")
            for r in rows:
                a.plot(X,r["predicted_pp"],label=r["model"])
        a.set(title=f"50× terrace edge · held {iris:g} mm",ylabel="Relative contrast (%)",xlabel="Distance (px)")
    for a,objective in zip(ax[1],(20,50),strict=True):
        for mode in MODELS:
            r=[r for r in color_rows if r["objective"]==objective and r["model"]==mode]
            a.scatter([x["measured"] for x in r],[x["predicted_pp"] for x in r],label=mode,s=16)
        a.axline((0,0),slope=1,c=".6",linewidth=.7)
        a.set(title=f"{objective}× omitted-aperture interior",xlabel="Measured contrast (%)",ylabel="Predicted contrast (%)")
    ax[0,0].legend(frameon=False,fontsize=7)
    fig.savefig(out/"color-and-edges.png",dpi=150)
    plt.close(fig)
    if images:
        iris,truth,pred,valid=images[0]
        fig,ax=plt.subplots(2,5,figsize=(13,5.3),layout="constrained")
        for i,(name,field) in enumerate(zip(("Measured",*MODELS),(truth,*pred),strict=True)):
            for j,data in enumerate((field,field-truth)):
                a=ax[j,i]
                m=a.imshow(np.where(valid[...,0],data[...,0],np.nan),cmap="RdBu_r",vmin=-15,vmax=15)
                a.set(title=name if j==0 else "Signed residual" if i else "Reference",xticks=[],yticks=[])
        fig.colorbar(m,ax=ax,label="Red contrast or residual (pp)")
        fig.suptitle(f"Fixed annotation · {iris:g} mm omitted aperture · 224 px native window")
        fig.savefig(out/"image-holdout.png",dpi=150)
        plt.close(fig)


def aggregate(out, spectral_rows,color,gaps,edge,image):
    summary=[]
    for dataset,rows,key,groups in (
        ("spectral holdout",[r for r in spectral_rows if r["split"]=="holdout"],"residual_pp",("specimen",)),
        ("aperture color",color,"residual_pp",("objective",)),
        ("layer separation",gaps,"residual_pp",("objective",)),
        ("edge profiles",[r for r in edge if r["split"]!="train"],"residual_pp",("dataset","split")),
        ("image crop",image,"rms_pp",("mask","iris_mm"))):
        combined={}
        for r in rows:
            combined.setdefault((r["model"],*(r[k] for k in groups)),[]).append(r[key])
        for (model,*keys),values in combined.items():
            summary.append(dict(task=dataset,model=model,group=" | ".join(map(str,keys)),samples=len(values),
                                rms_pp=float(np.sqrt(np.mean(np.square(values)))),
                                median_absolute_pp=float(np.median(np.abs(values)))))
    write_rows(out/"benchmark.csv",summary)


def run(history,out):
    cv2.setNumThreads(2)
    out.mkdir(parents=True,exist_ok=True)
    protocol=read(ROOT/"splits.json")
    inventory(history,out)
    rad,wave,weights=radiation(history,out,protocol)
    independent_spatial(history,out)
    spectral_rows,fitted=spectral(out,protocol)
    train,color,gaps,upgraded=aperture(out,wave,weights,protocol,fitted)
    print("Archive, radiometry and plateaus complete",flush=True)
    gold,traces=gold_edges(history,out,protocol,wave,weights,fitted)
    print("Cross stacks complete",flush=True)
    image,wse,details,figures=wse2_image(history,out,protocol,train,wave,weights,upgraded,rad)
    edge=gold+wse
    write_rows(out/"edge-benchmark.csv",edge)
    write_rows(out/"edge-traces.csv",traces+details)
    aggregate(out,spectral_rows,color,gaps,edge,image)
    plots(out,spectral_rows,color,edge,traces+details,figures)
    from tools.lab.unified_detector import detector
    detector(history,out,train,wave,weights,upgraded)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("history",type=Path)
    cli.add_argument("output",type=Path,nargs="?",default=ROOT)
    cli.add_argument("--refine",action="store_true",help="compare physical corrections under the frozen archive protocol")
    args=cli.parse_args()
    if args.refine:
        from tools.lab.unified_refinement import refine
        cv2.setNumThreads(2)
        refine(args.history,args.output)
    else:
        run(args.history,args.output)
