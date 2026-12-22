"""Focused material and measured-plateau image-formation tests on the 50× terrace."""

import argparse
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
from scipy.interpolate import interp1d
from scipy.ndimage import distance_transform_edt
from scipy.optimize import least_squares
from scipy.special import ndtr

from flakefinder.analysis.report import pyplot
from flakefinder.detection.compare_views import register_views
from flakefinder.imaging.images import read_image, write_json
from flakefinder.optics.diffraction import Pupil, disk_source, monochrome
from flakefinder.optics.edge_profiles import sample
from flakefinder.optics.fresnel import optical_constants, oxide_stack
from flakefinder.optics.prepare import write_rows
from flakefinder.optics.unified import Instrument, Specimen, band_quadrature, film_rt
from tools.lab.dec21_aperture_models import annotated_edges, average_records, common_geometry, inputs, profiles
from tools.lab.dec21_aperture_recheck import image_stack
from tools.lab.dec21_fringe_audit import metrics
from tools.lab.offline_fringe_transfer import X
from tools.lab.unified_evidence import AUDIT, DEC4, PRIOR, read, read_csv
from tools.lab.unified_optics import matrix


ROOT=Path("results/terrace-edge-physics")
REFERENCES=PRIOR/"inputs/dec11-review"
NEAR=abs(X)<=14


def nk_table(file):
    data = file.read_text(encoding="utf-8").split("data: |", 1)[1].split("\nCONDITIONS:")[0]
    rows = [line.split() for line in data.splitlines() if line.strip()]
    values=np.asarray(rows,float)
    if not np.all(np.diff(values[:,0])>0):
        raise ValueError(f"Wavelength order in {file}")
    return values


def material_curves(bands, thicknesses, source_na):
    """Competing fixed literature responses and a tangential sheet limit."""
    wave,qw=band_quadrature(bands)
    rays,qr=np.polynomial.legendre.leggauss(5)
    rays=source_na*np.sqrt((rays+1)/2)
    tables={"Hsu film":[optical_constants()[f"wse2_{i}"] for i in (1,2)],
            "Gu/Song film":[nk_table(ROOT/f"Gu-{i}L.yml") for i in (1,2)]}
    curves={}
    for oxide_nm in thicknesses:
        bare=np.array([[[oxide_stack(w,oxide_nm/1000,transverse_na=q,polarization=p)
                        for p in ("s","p")] for q in rays] for w in wave.ravel()])
        k0=np.sqrt(1-rays**2)
        y0=np.stack([k0,1/k0],axis=1)[None]
        load_y=y0*(1-bare)/(1+bare)
        reference=np.einsum("bwqp,w,q->b",abs(bare.reshape(wave.shape+(len(rays),2)))**2,qw,qr/4)
        for material,tableset in tables.items():
            for layer,table in enumerate(tableset,1):
                w=wave.ravel()
                n=np.interp(w,table[:,0],table[:,1])+1j*np.interp(w,table[:,0],table[:,2])
                depth=layer*(.0007 if material=="Hsu film" else .00075)
                film=np.array([[[oxide_stack(wl,oxide_nm/1000,[(index,depth)],transverse_na=q,polarization=p)
                                 for p in ("s","p")] for q in rays] for wl,index in zip(w,n,strict=True)])
                sheet_y=-2j*np.pi*depth*(n*n-1)/w
                sheet=(y0-load_y-sheet_y[:,None,None])/(y0+load_y+sheet_y[:,None,None])
                fields=[(material,film)]
                if material=="Hsu film":
                    fields.append(("Hsu tangential sheet",sheet))
                for name,field in fields:
                    power=np.einsum("bwqp,w,q->b",abs(field.reshape(wave.shape+(len(rays),2)))**2,qw,qr/4)
                    for band,value in zip(bands,100*(power/reference-1),strict=True):
                        curves[band,name,layer,oxide_nm]=float(value)
    return curves


def fixed_stack_perturbations(accepted, out):
    """Physical scale checks, using one stack and no estimated parameters."""
    mono = [r for r in accepted if r["region"] == "1L"]
    hypotheses = {
        "Nominal SiO2": (90, 0., 0., 0.),
        "Uniform 2 nm water overlayer": (90, .002, .002, 0.),
        "Uniform 5 nm polymer overlayer": (90, .005, .005, 0.),
        "Flake-only 5 nm polymer": (90, .005, 0., 0.),
        "Flake-only 2 nm interfacial gap": (90, 0., 0., .002),
        "Flake-only 5 nm interfacial gap": (90, 0., 0., .005),
        "110 nm SiO2": (110, 0., 0., 0.),
    }
    q, wq = np.polynomial.legendre.leggauss(5)
    rays = .35*np.sqrt((q+1)/2)
    tables = optical_constants()
    result = []
    for measurement in mono:
        wave, weight = band_quadrature([measurement["nm"]])
        for label, (oxide, top, common, gap) in hypotheses.items():
            n = 1.33 if "water" in label else 1.49
            sample, bare = [], []
            for wl in wave[0]:
                silica = np.sqrt(1+sum(b*wl**2/(wl**2-c**2) for b,c in
                                       ((.6961663,.0684043),(.4079426,.1162414),(.8974794,9.896161))))
                ni = lambda key: np.interp(wl, tables[key][:,0], tables[key][:,1]+1j*tables[key][:,2])
                index = ni("wse2_1")
                coatings = ([(n, top)] if top else [])+[(index, .0007)]+([(1., gap)] if gap else [])
                oxide_ref = [(n, common)] if common else []
                for films, target in ((coatings, sample), (oxide_ref, bare)):
                    idx, d = zip(*[*films,(silica,oxide/1000)], strict=True)
                    power = []
                    for pol in ("s","p"):
                        r = film_rt(wl, [1,*idx,ni("si")], d, rays, pol)[0]
                        independent = [oxide_stack(wl, oxide/1000, films, transverse_na=ray, polarization=pol)
                                       for ray in rays]
                        np.testing.assert_allclose(r, independent, atol=2e-15, rtol=0)
                        power.append(abs(r)**2)
                    target.append(np.asarray(power) @ wq/4)
            model = float(100*((weight @ np.sum(sample,axis=1))/(weight @ np.sum(bare,axis=1))-1))
            result.append(dict(hypothesis=label, wavelength_nm=measurement["nm"], observed_pp=measurement["mean_pp"],
                               predicted_pp=model,residual_pp=model-measurement["mean_pp"]))
    write_rows(out/"fixed-stack-perturbations.csv",result)


def spectra(history,out):
    for i in (1,2):
        np.testing.assert_array_equal(nk_table(REFERENCES/f"Hsu-{i}L.yml"),optical_constants()[f"wse2_{i}"])
    accepted=[]
    for row in read_csv(AUDIT/"narrowband-fits.csv"):
        if (row["region"] not in ("A","B","1L") or row["preferred_channel"]!="True"
                or not row["wavelength_nm"] or not row["zero_origin_contrast_pct"]):
            continue
        nm=int(float(row["wavelength_nm"]))
        if not 430<=nm<=650:
            continue
        # Preserve evidence levels and distinct local and distant reference estimands.
        local=row["archived_local_oxide_contrast_pct"]
        accepted.append(dict(run=row["run"],region=row["region"],nm=nm,channel=row["channel"],
                             status=row["fit_status"],matched_darks=row["accepted_dark_matched_levels"],
                             mean_pp=float(local or row["free_intercept_contrast_pct"] or row["zero_origin_contrast_pct"]),
                             reference="edge-adjacent oxide" if local else "far ROI slope baseline",
                             oxide_mismatch_pct=row["oxide_mismatch_pct"],return_shift_pp=row["return_contrast_shift_pp"]))
    appendix=read(history/DEC4/"reference-terrace-spectra-focused.json")["series"]
    for name,rows in appendix.items():
        nm=560 if "560nm" in name else 600 if "600nm" in name else 0
        if not nm:
            continue
        c=1 if nm==560 else 0
        for r in rows:
            for key in ("A","B","C"):
                region=r["roi"][key]
                y=region["contrast_pct"][c]
                if y is not None and region["max_clip_rgb"][c]<.001:
                    accepted.append(dict(run="Dec04 refocused "+name,region=key,nm=nm,channel="RGB"[c],
                                         status="qualified camera profile; unknown layer",matched_darks="",
                                         exposure_us=r["exposure_us"],mean_pp=y,reference="adjacent ROI"))
    bands=sorted({r["nm"] for r in accepted})
    fixed_stack_perturbations(accepted, out)
    thickness=(85,90,95,105,110,115)
    curves={na:material_curves(bands,thickness,na) for na in (0.,.35,.52)}
    details=[]
    for r in accepted:
        for na,model in curves.items():
            for (nm,name,layer,oxide),value in model.items():
                if nm!=r["nm"] or (r["region"]=="1L" and layer!=1):
                    continue
                details.append(r|dict(table=name,hypothesized_layer=layer,oxide_nm=oxide,source_na=na,
                                      theory_pp=value,signed_residual_pp=value-r["mean_pp"]))
    write_rows(out/"interior-contrast.csv",details)
    costs=[]
    for (name,oxide,cone,layer),points in group_by(details,lambda r:(r["table"],r["oxide_nm"],r["source_na"],r["hypothesized_layer"])).items():
        mono=[r for r in points if r["region"]=="1L"]
        if mono:
            costs.append(dict(table=name,oxide_nm=oxide,source_na=cone,verified_bands=len(mono),
                              verified_rms_pp=rms([r["signed_residual_pp"] for r in mono]),
                              verified_sign_errors=sum(r["theory_pp"]*r["mean_pp"]<0 for r in mono)))
    write_rows(out/"interior-verified-summary.csv",costs)
    axes_fig,ax=pyplot().subplots(1,2,figsize=(11,4.2),layout="constrained")
    for axis,group in zip(ax,(lambda r:r["region"]=="1L",lambda r:r["region"]=="A" and r["matched_darks"] not in ("","0")),strict=True):
        select=[r for r in accepted if group(r)]
        axis.scatter([r["nm"] for r in select],[r["mean_pp"] for r in select],label="Measured",color="black",zorder=4)
        for material,color in (("Hsu film","C0"),("Gu/Song film","C1"),("Hsu tangential sheet","C2")):
            for oxide,marker in ((90,"o"),(110,"^")):
                theory=curves[.35]
                axis.scatter(bands,[theory[b,material,1,oxide] for b in bands],s=22,marker=marker,
                             color=color,label=f"{material} · {oxide} nm")
        axis.axhline(0,color=".6",linewidth=.7)
        axis.set(xlabel="Physical or nominal band center (nm)",ylabel="Contrast to oxide (%)")
    ax[0].set_title("Verified 1L · estimated local oxide")
    ax[1].set_title("Dark-matched Dec16 terrace A · label provisional")
    ax[0].legend(frameon=False,fontsize=7)
    axes_fig.savefig(out/"interior-contrast.png",dpi=150)
    pyplot().close(axes_fig)


def rms(a):
    return float(np.sqrt(np.mean(np.square(a))))


def group_by(rows,key):
    groups={}
    for r in rows:
        groups.setdefault(key(r),[]).append(r)
    return groups


def focus_translation(reference, image, edges):
    """Independent, spatially separated tiles with the six scored traces excluded."""
    tile = 256
    window = cv2.createHanningWindow((tile,tile),cv2.CV_32F)
    votes = []
    for y in range(0, reference.shape[0]-tile+1, tile):
        for x in range(0, reference.shape[1]-tile+1, tile):
            if any(x-35<e.center_xy[0]<x+tile+35 and y-35<e.center_xy[1]<y+tile+35 for e in edges):
                continue
            blocks = []
            for frame in (reference, image):
                # Emphasize structures coarser than the green diffraction footprint.
                block = frame[y:y+tile,x:x+tile,1].astype(np.float32)
                blocks.append(cv2.GaussianBlur(block,(0,0),3)-cv2.GaussianBlur(block,(0,0),12))
            if blocks[0].std()<.6:
                continue
            shift, score = cv2.phaseCorrelate(*blocks, window)
            if score>.3 and np.linalg.norm(shift)<25:
                votes.append(shift)
    if len(votes)<2:
        return np.zeros(2), len(votes), None
    votes = np.asarray(votes)
    center = np.median(votes,axis=0)
    return center, len(votes), float(np.median(np.linalg.norm(votes-center,axis=1)))


def load_edges(history,out):
    records=inputs(history,include_clipped=True,full_stacks=True)
    staging=Path(".local/terrace-edge-physics")
    staging.mkdir(parents=True,exist_ok=True)
    average_records(records,staging)
    edges,pairs=annotated_edges(REFERENCES)
    pick=[e for e,p in zip(edges,pairs,strict=True) if tuple(p)==(1,2)]
    series, geometry_rows, repeat_rows = [], [], []
    for visit in records:
        heights=group_by(visit["frames"],lambda r:r.get("z_um",r.get("z_before_um")))
        measurements=[]
        for z,frames in sorted(heights.items()):
            if any(f["metadata"]["recorded_camera_profile"]["processing"]["scene"]!=80 for f in frames):
                raise ValueError(f"Not a scene-80 terrace observation: {visit['name']}")
            images=image_stack(visit["folder"],frames,crop=visit["crop"])
            mean, clip = images.mean(0), (images>=250).any(0)
            shift, tiles, spread = focus_translation(visit["average"], mean, pick)
            values=profiles(mean,pick,visit["registration"],clip)
            # An independently measured shift is used only when multiple tiles agree.
            use_shift = spread is not None and spread < 1 and tiles >= 3
            corrected = profiles(mean,pick,visit["registration"]+shift,clip) if use_shift else values
            measurements.append((z,values,corrected))
            if len(images)>1:
                # Spatially averaged per-frame noise, expressed in contrast points.
                native = np.array([profiles(f,pick,visit["registration"],clip) for f in images])
                tails = native[:,:,X>=19,:].mean(axis=2)
                for e,c in zip(*np.where(np.isfinite(tails).all(axis=0)),strict=True):
                    excursions = [metrics(X,y).get("excursion_pp",np.nan) for y in native[:,e,:,c]]
                    repeat_rows.append(dict(visit=visit["name"], iris_mm=visit["iris"], z_stage_um=z,
                                            edge=pick[e].name, channel="RGB"[c], repeat_count=len(native),
                                            far_step_pp=float(tails[:,e,c].mean()),
                                            far_step_se_pp=float(tails[:,e,c].std(ddof=1)/np.sqrt(len(native))),
                                            point_contrast_se_pp=float(np.median(native[:,e,NEAR,c].std(axis=0,ddof=1))/np.sqrt(len(native))),
                                            excursion_min_pp=min(excursions),excursion_max_pp=max(excursions)))
            geometry_rows.append(dict(visit=visit["name"], iris_mm=visit["iris"], z_stage_um=z,
                                      defocus_um=z-visit["focus"], shift_x_px=shift[0], shift_y_px=shift[1],
                                      agreeing_tiles=tiles, median_distance_from_shift_px=spread,
                                      applied=use_shift))
        # Same-setting, nearest-focus side strips define the plateau, frozen over Z.
        # Outlying Z samples never get to refit a plateau.
        ratio=1+next(y for z,y,_ in measurements if z==visit["selected_z"])[:,X>=19,:].mean(axis=1)/100
        clean=np.isfinite(ratio)&(ratio>.2)
        for z,value,corrected in measurements:
            valid=clean&np.isfinite(value).all(axis=1)
            series.append(dict(iris=visit["iris"],visit=visit["name"],z=z-visit["focus"],
                               actual=z,ratio=ratio,valid=valid,observed=value,registered=corrected))
    write_rows(out/"z-registration.csv",geometry_rows)
    write_rows(out/"repeat-noise.csv",repeat_rows)
    write_json(out/"conditional-input.json",dict(plateau="nearest-focus native frames, far side strips; frozen per visit, edge, channel",
               transverse_origin="fixed manual contour transferred by existing session translation",
               normals={e.name:list(e.normal_xy) for e in pick},
               records=[{k:np.where(np.isfinite(v),v,None).tolist() if isinstance(v,np.ndarray) else v
                         for k,v in r.items() if k not in ("observed","valid","registered")}
                        for r in series if abs(r["z"])<.06]))
    anchor = Path("results/2026-12-21/optical-replay/broadband-average-50x.png")
    outline = common_geometry(history, anchor, records)
    return series,pick,outline


def diffraction_basis(settings,iris,z,normals,wave):
    linear,square,phase=[],[],[]
    sample=Specimen("wse2",90)
    for wl in wave:
        a,b,dc,src=settings.basis(float(wl),iris,z,X,matrix(50),normals)
        weights=src[:,2]
        norm=dc@weights
        linear.append(np.einsum("zesx,s->zex",a,weights)/norm[:,None,None])
        square.append(np.einsum("zesx,s->zex",b,weights)/norm[:,None,None])
        fields=sample.fields(wl,0.,"s")
        phase.append(np.angle(fields[2]/fields[1]))
    return np.array(linear),np.array(square),np.array(phase)


def propagate(basis,ratio,wave,weights,opd=0.,phase=True,weak=False):
    A,B,fresnel=basis
    phase_wave=(fresnel if phase else np.zeros(len(wave)))+2*np.pi*opd/wave
    h=np.sqrt(np.where(np.isfinite(ratio),ratio,1))[None]*np.exp(1j*phase_wave[:,None,None,None])-1
    a=2*np.real(A[...,None]*h[...,None,:])
    b=B[...,None]*abs(h[...,None,:])**2
    if weak:
        # Keep the exact measured intensity jump while linearizing phase scattering.
        a=2*(np.real(A[...,None])*(np.where(np.isfinite(ratio),ratio,1)-1)[None,...,None,:]/2
             -np.imag(A[...,None])*phase_wave[:,None,None,None,None])
        b=0
    return 100*np.einsum("wzexc,wc->zexc",a+b,weights)


def reference_instrument():
    rows = read_csv(Path("results/unified-optics/refinement/chromatic-focus-controls.csv"))
    rows = [r for r in rows if r["visit"] == "matched-exposure/aperture-2mm"]
    green = next(float(r["effective_wavelength_um"]) for r in rows if r["channel"] == "G")
    dw = np.array([float(r["effective_wavelength_um"])-green for r in rows])
    dz = np.array([float(r["offset_to_green_um"]) for r in rows])
    return Instrument(.52, .62, float(dw @ dz / (dw @ dw)))


def fit_phase(train, edges, settings, wave, weights):
    """Use only the component that changes under defocus reversal."""
    positive = np.array([.2, .35, .5, .7, .9])
    symmetric_z = np.r_[-positive, positive]
    values = interp1d([r["z"] for r in train], [r["observed"] for r in train], axis=0)(symmetric_z)
    odd = (values[5:]-values[:5])/2
    hold = np.isin([e.name for e in edges], ["P3", "P6"])
    mask = np.isfinite(odd) & ~hold[None,:,None,None] & NEAR[None,None,:,None]
    ratio = np.broadcast_to(train[0]["ratio"], (len(symmetric_z), len(edges), 3))
    basis = diffraction_basis(settings, 2., symmetric_z, [e.normal_xy for e in edges], wave)

    def residual(p):
        pred = propagate(basis, ratio, wave, weights, opd=p[0], phase=False)
        return ((pred[5:]-pred[:5])/2-odd)[mask]

    attempts = [least_squares(residual, [p], bounds=([-.12], [.12])) for p in (-.08, 0., .08)]
    best = min(attempts, key=lambda a: a.cost)
    return float(best.x[0]), dict(opd_um=float(best.x[0]), bounds_um=[-.12,.12],
                                 paired_abs_z_um=positive.tolist(), samples=int(mask.sum()),
                                 odd_rms_pp=rms(best.fun), zero_opd_odd_rms_pp=rms(residual([0.])))


def gaussian_width(train, edges):
    center = min(train, key=lambda r: abs(r["z"]))
    hold = np.isin([e.name for e in edges], ["P3", "P6"])
    mask = center["valid"][:,None,:] & ~hold[:,None,None] & NEAR[None,:,None]

    def residual(p):
        y = 100*(center["ratio"][:,None,:]-1)*ndtr(X[None,:,None]/p[0])
        return (y-center["observed"])[mask]

    return float(least_squares(residual, [2.], bounds=([.2],[15.])).x[0])


def fit_focus_origin(train, edges, settings, wave, weights):
    # Test the uncertain physical focus origin independently of the 2.4 mm field.
    subset = [r for r in train if .15<abs(r["z"])<.92]
    z = np.array([r["z"] for r in subset])
    hold = np.isin([e.name for e in edges], ["P3","P6"])
    y = np.array([r["registered"] for r in subset])
    ratio = np.array([r["ratio"] for r in subset])
    mask = np.isfinite(y) & np.isfinite(ratio[:,:,None,:]) & ~hold[None,:,None,None] & NEAR[None,None,:,None]
    grid = np.linspace(-1.3,1.3,53)
    a,b,p = diffraction_basis(settings,2.,grid,[e.normal_xy for e in edges],wave)
    funcs = [interp1d(grid, x, axis=1) for x in (a,b)]

    def residual(parameters):
        opd, shift = parameters
        basis = (*(f(z-shift) for f in funcs),p)
        calc = propagate(basis,ratio,wave,weights,opd=opd,phase=False)
        return (calc-y)[mask]

    bounds = ([-.12,-.35],[.12,.35])
    attempts = [least_squares(residual,[start,0.],bounds=bounds) for start in (-.08,0.,.08)]
    best = min(attempts,key=lambda a:a.cost)
    return dict(opd_um=float(best.x[0]), focus_shift_um=float(best.x[1]), bounds_um=bounds,
                tested_z_stage_um=[r["actual"] for r in subset], rms_pp=rms(best.fun), samples=int(mask.sum()))


def evaluate(rows, edges, model, pred):
    details = []
    for iz, row in enumerate(rows):
        for ie, ic in zip(*np.where(row["valid"]), strict=True):
            obs = row["observed"][ie,:,ic]
            calc = np.round(pred[iz,ie,:,ic],12)  # Prevent roundoff extrema on flat Gaussian tails.
            obs_metrics = metrics(X, obs)
            calc_metrics = metrics(X, calc)
            obs_odd = (obs[NEAR]-obs[NEAR][::-1])/2
            calc_odd = (calc[NEAR]-calc[NEAR][::-1])/2
            details.append(dict(model=model, iris_mm=row["iris"], visit=row["visit"], z_stage_um=row["actual"],
                                defocus_um=row["z"], edge=edges[ie].name, channel="RGB"[ic],
                                rms_pp=rms((calc-obs)[NEAR]), spatially_odd_rms_pp=rms(calc_odd-obs_odd),
                                **{f"measured_{k}":v for k,v in obs_metrics.items()},
                                **{f"predicted_{k}":v for k,v in calc_metrics.items()}))
    return details


def summarize_traces(records):
    result = []
    for model, group in group_by(records, lambda r:r["model"]).items():
        for scope, selected in (("all heights", group),
                                ("near focus", [r for r in group if abs(r["defocus_um"])<.06]),
                                ("held angles", [r for r in group if r["edge"] in ("P3","P6")])):
            for channel in ("RGB", "R", "G", "B"):
                data = [r for r in selected if r["channel"] in channel]
                if not data:
                    continue
                summaries = {key:np.median([r[key] for r in data])
                             for key in ("measured_excursion_pp","predicted_excursion_pp")}
                errors = {}
                for key in ("excursion_pp","overshoot_x_px","undershoot_x_px","overshoot_fwhm_px",
                            "undershoot_fwhm_px","amplitude_asymmetry"):
                    paired = [(r[f"predicted_{key}"],r[f"measured_{key}"]) for r in data]
                    differences = [abs(p-m) for p,m in paired if p is not None and m is not None]
                    errors[f"{key}_mae"] = float(np.mean(differences)) if differences else None
                    errors[f"{key}_pairs"] = len(differences)
                result.append(dict(model=model, iris_mm=data[0]["iris_mm"], visit=data[0]["visit"], scope=scope,
                                   channel=channel, traces=len(data), rms_pp=rms([r["rms_pp"] for r in data]),
                                   **summaries, **errors))
    return result


def contour_case(edge, outline):
    center = np.array(edge.center_xy)
    x0,y0 = np.floor(center).astype(int)-48
    labels = outline[y0:y0+96,x0:x0+96]
    local = replace(edge, center_xy=tuple(center-[x0,y0]))
    known = np.isin(labels,(1,2))
    nearest = distance_transform_edt(~known, return_distances=False, return_indices=True)
    high = labels[tuple(nearest)]==2
    low_fraction = sample((labels==1)[...,None],local,X)[0][:,0]
    high_fraction = sample((labels==2)[...,None],local,X)[0][:,0]
    unknown = sample((~known)[...,None],local,X)[0][:,0]
    fraction = sample(high[...,None],local,X)[0][:,0]
    crossings = np.where((fraction[:-1]<=.5)&(fraction[1:]>.5))[0]
    k = min(crossings,key=lambda i:abs(X[i]))
    origin = np.interp(.5,fraction[k:k+2],X[k:k+2])
    quality = dict(edge=edge.name,outline_origin_px=origin, unknown_outline_fraction=unknown[NEAR].mean(),
                   low_tail_label_fraction=low_fraction[X<=-19].mean(),
                   high_tail_label_fraction=high_fraction[X>=19].mean())
    return high,local,quality


def select_edge(out, rows, edges, outline, predictions):
    center = min(range(len(rows)), key=lambda i:abs(rows[i]["z"]))
    y = rows[center]["observed"][:,:,0]
    choices = []
    for ie, edge in enumerate(edges):
        _,_,quality = contour_case(edge,outline)
        # Rank outline completeness and straight-edge placement without using fringe residuals.
        penalty = (1-min(quality["low_tail_label_fraction"],quality["high_tail_label_fraction"])
                   +quality["unknown_outline_fraction"]+abs(quality["outline_origin_px"])/14)
        choices.append(quality|dict(index=ie,geometry_penalty=penalty))
    chosen = min(choices,key=lambda r:r["geometry_penalty"])
    write_rows(out/"edge-selection.csv", [r|dict(preferred=r is chosen) for r in choices])
    fig,axes = pyplot().subplots(2,3,figsize=(11,6),layout="constrained",sharex=True,sharey=True)
    for ax, choice in zip(axes.flat,choices,strict=True):
        i = choice["index"]
        ax.plot(X,y[i],color="black",linewidth=1.8,label="Measured")
        ax.plot(X,predictions["Odd-Z phase · filled"][center,i,:,0],color="C0",label="Conditional phase model")
        ax.axvline(choice["outline_origin_px"],color=".6",linewidth=.8,label="Independent outline")
        ax.set(title=choice["edge"]+(" · cleanest geometry" if choice is chosen else ""),xlim=(-18,18))
    for ax in axes[-1]:
        ax.set_xlabel("Across manual edge (px)")
    for ax in axes[:,0]:
        ax.set_ylabel("Red contrast to low side (%)")
    axes[0,0].legend(frameon=False,fontsize=7)
    fig.suptitle("50× terrace · 2.4 mm iris · near focus")
    fig.savefig(out/"edge-selection.png",dpi=160)
    pyplot().close(fig)
    return chosen["index"]


def finite_geometry(out, rows, edges, outline, wave, weights, instrument, opd, straight):
    """Change the geometry alone, with an independent wide-iris outline."""
    details = []
    z_values = np.array([r["z"] for r in rows])
    source = disk_source(instrument.cone(2.4))
    pupil = Pupil(instrument.objective_na)
    for ie, edge in enumerate(edges):
        high,local,quality = contour_case(edge,outline)
        sub = 2
        fine = np.repeat(np.repeat(high,sub,axis=0),sub,axis=1)
        shifted_x = X-quality["outline_origin_px"]
        for target in (-.5,0.,.5):
            iz = int(np.argmin(abs(z_values-target)))
            row = rows[iz]
            z = z_values[iz]
            if not row["valid"][ie,0]:
                continue
            measured = row["observed"][ie,:,0]
            original = straight[iz,ie,:,0]
            centered = np.interp(shifted_x,X,original)
            power = np.zeros(high.shape)
            ratio = row["ratio"][ie,0]
            for wl, w in zip(wave,weights[:,0],strict=True):
                if w==0:
                    continue
                h = np.sqrt(ratio)*np.exp(2j*np.pi*opd/wl)
                obj = 1+(h-1)*fine
                power += w*monochrome(obj,matrix(50)/sub,wl,instrument.focus(wl,z),pupil,source,
                                      samples_per_pixel=sub)
            raw = sample(power[...,None],local,X)[0][:,0]
            finite = 100*(raw-1)
            for model,pred in (("Manual straight edge",original),("Outline-centered straight edge",centered),
                               ("2D outline diffraction",finite)):
                details.append(dict(**quality,defocus_um=z,model=model,rms_pp=rms((pred-measured)[NEAR]),
                                    **{f"measured_{k}":v for k,v in metrics(X,measured).items()},
                                    **{f"predicted_{k}":v for k,v in metrics(X,pred).items()}))
    write_rows(out/"fringe-geometry.csv",details)


def spatial(history, out):
    series, edges, outline = load_edges(history, out)
    normals = [e.normal_xy for e in edges]
    visits = group_by(series, lambda r:r["visit"])
    train = next(rows for rows in visits.values() if rows[0]["iris"] == 2.)
    radiometry = read(Path("results/unified-optics/radiometry.json"))
    wave = np.array(radiometry["effective_broadband_wavelength_um"])
    weights = np.array(radiometry["effective_weights"])
    weights /= weights.sum(axis=0)
    instrument = reference_instrument()
    gold_fit = read(Path("results/unified-optics/refinement/pupil-shape-fit.json"))
    gold_source = tuple(gold_fit["source imbalance prior"]["instrument"]["imbalance"])
    pupil = {
        "filled": instrument,
        "axial": replace(instrument, fill_at_2mm=0.),
        "prior chromatic sign": replace(instrument, chromatic_um_per_um=2.4),
        "gold illumination asymmetry": replace(instrument, imbalance=gold_source),
    }
    phases, phase_fits = {}, {}
    for name, inst in pupil.items():
        phases[name], phase_fits[name] = fit_phase(train, edges, inst, wave, weights)
    width = gaussian_width(train, edges)
    focus_fit = fit_focus_origin(train, edges, instrument, wave, weights)
    write_json(out/"spatial-parameters.json", dict(
        calibration_visit=train[0]["visit"], held_edges=["P3", "P6"], scored_x_px=[-14,14],
        chromatic_slope_um_per_um=instrument.chromatic_um_per_um, fill_2mm=instrument.fill_at_2mm,
        objective_na=instrument.objective_na, gold_prior_imbalance=gold_source, gaussian_sigma_px=width,
        phase_train=phase_fits, focus_origin_sensitivity=focus_fit,
        spectrum_um=wave.tolist(), spectrum_weights=weights.tolist()))

    summaries, details, replay = [], [], {}
    for visit, rows in visits.items():
        iris = rows[0]["iris"]
        z = np.array([r["z"] for r in rows])
        ratios = np.array([r["ratio"] for r in rows])
        measured_at_z = 1+np.array([r["observed"][:,X>=19,:].mean(axis=1) for r in rows])/100
        predictions = {"Gaussian": 100*(ratios[:,:,None,:]-1)*ndtr(X[None,None,:,None]/width)}
        for name, inst in pupil.items():
            basis = diffraction_basis(inst, iris, z, normals, wave)
            predictions[f"Odd-Z phase · {name}"] = propagate(basis, ratios, wave, weights,
                                                             opd=phases[name], phase=False)
            if name == "filled":
                predictions["Amplitude only"] = propagate(basis, ratios, wave, weights, phase=False)
                predictions["Hsu phase"] = propagate(basis, ratios, wave, weights)
                predictions["Weak object"] = propagate(basis, ratios, wave, weights, opd=phases[name],
                                                       phase=False, weak=True)
                predictions["Gaussian · same-Z plateau"] = 100*(measured_at_z[:,:,None,:]-1)*ndtr(X[None,None,:,None]/width)
                predictions["Odd-Z phase · same-Z plateau"] = propagate(basis, measured_at_z, wave, weights,
                                                                       opd=phases[name], phase=False)
                at_focus = diffraction_basis(inst, iris, np.array([0.]), normals, wave)
                predictions["Odd-Z phase · fixed focus"] = propagate(at_focus, ratios, wave, weights,
                                                                    opd=phases[name], phase=False)
                shifted = diffraction_basis(inst, iris,z-focus_fit["focus_shift_um"],normals,wave)
                predictions["Phase + focus shift"] = propagate(shifted, ratios, wave, weights,
                                                               opd=focus_fit["opd_um"], phase=False)
        for name, pred in predictions.items():
            records = evaluate(rows, edges, name, pred)
            if name in ("Gaussian","Hsu phase","Odd-Z phase · filled","Phase + focus shift"):
                corrected = [r|dict(observed=r["registered"],
                                    valid=r["valid"]&np.isfinite(r["registered"]).all(axis=1)) for r in rows]
                records += evaluate(corrected, edges, name+" · tracked", pred)
            details.extend(records)
            summaries.extend(summarize_traces(records))
        if iris in (2.,2.4):
            replay[iris] = (rows, predictions)
        print(f"Analyzed {visit}: {len(rows)} recorded heights", flush=True)
    write_rows(out/"fringe-summary.csv", summaries)
    write_rows(out/"fringe-metrics.csv", details)
    rows, predictions = replay[2.4]
    representative = select_edge(out,rows,edges,outline,predictions)
    fringe_figure(out, rows, predictions, edges, representative)
    finite_geometry(out,rows,edges,outline,wave,weights,instrument,phases["filled"],predictions["Odd-Z phase · filled"])


def fringe_figure(out, rows, predictions, edges, edge):
    fig, axes = pyplot().subplots(2, 2, figsize=(11,7), layout="constrained")
    name = edges[edge].name
    z = np.array([r["z"] for r in rows])
    measured = np.array([r["observed"][edge,:,0] for r in rows])
    display = {"Gaussian":"C2", "Hsu phase":"C1", "Odd-Z phase · filled":"C0", "Phase + focus shift":"C4"}
    for ax, target in zip(axes.flat[:3], (0., -.5, .5), strict=True):
        k = np.argmin(abs(z-target))
        ax.plot(X, measured[k], color="black", linewidth=2, label="Measured")
        for model, color in display.items():
            ax.plot(X, predictions[model][k,edge,:,0], color=color, label=model)
        ax.axvline(0,color=".7", linewidth=.8)
        ax.set(xlim=(-19,19), xlabel="Across edge (px)", ylabel="Red contrast to low side (%)",
               title=f"{name} · axial offset {z[k]:+.2f} µm")
    axes[0,0].legend(frameon=False, fontsize=8)
    ax = axes[1,1]
    ax.plot(z, [metrics(X,y).get("excursion_pp",np.nan) for y in measured], color="black", label="Measured")
    for model, color in display.items():
        ax.plot(z, [metrics(X,y)["excursion_pp"] for y in predictions[model][:,edge,:,0]], color=color, label=model)
    ax.set(xlabel="Axial offset from archived reference (µm)", ylabel="Red excursion outside plateaus (pp)",
           title=f"{name} · through-focus fringe amplitude")
    fig.suptitle("50× terrace · 2.4 mm iris · measured interior intensities")
    fig.savefig(out/"conditional-fringe.png",dpi=160)
    pyplot().close(fig)
    traces = []
    for k,row in enumerate(rows):
        for i,x in enumerate(X):
            if not np.isfinite(measured[k,i]):
                continue
            sample = dict(edge=name, channel="R", z_um=row["actual"], defocus_um=z[k], x_px=x,
                          measured_pp=measured[k,i], tracked_pp=row["registered"][edge,i,0])
            for model in display:
                value = predictions[model][k,edge,i,0]
                sample[f"{model} pp"] = value
                sample[f"{model} residual pp"] = value-measured[k,i]
            traces.append(sample)
    write_rows(out/"selected-edge-red-traces.csv",traces)


def spectral_edges(history, out):
    """Use dark-matched 2.4 mm terrace exposures to test contrast and shape by band."""
    audit = read_csv(AUDIT/"narrowband-exposures.csv")
    accepted = [r for r in audit if r["day"]=="2026-12-16" and r["region"]=="A" and
                r["fit_used"]=="True" and r["dark_dn"] and "175452" in r["run"]]
    visits = inputs(history, include_clipped=True, full_stacks=True)
    anchor_visit = visits[-1]
    frame = next(f for f in anchor_visit["frames"] if f["path"]=="roi_0024.tif")
    anchor = image_stack(anchor_visit["folder"],[frame],crop=anchor_visit["crop"])[0].astype(np.uint8)
    annotated,pairs = annotated_edges(REFERENCES)
    edges = [e for e,pair in zip(annotated,pairs,strict=True) if tuple(pair)==(1,2)]
    calibration = read(out/"spatial-parameters.json")
    opd = calibration["phase_train"]["filled"]["opd_um"]
    z_values = np.array([-.3,0.,.3])
    instrument = reference_instrument()
    raw, exclusions = [], []
    first_run = history/"2026-12-16/Spectra"/accepted[0]["run"]
    unfiltered_path, = first_run.glob("unfiltered-end-*/light-wb0-30000/frame-01.tif")
    unfiltered = read_image(unfiltered_path)
    # Register with the color-matched end frame, then verify each filtered
    # visit using unsigned gradient locations away from the test profiles.
    geometry = register_views(anchor,unfiltered,np.full(anchor.shape[:2],255,np.uint8),{},exclude_bottom=0)
    if (geometry is None or geometry["inliers"]<8 or geometry["inlier_reference_coverage"]<.15
            or geometry["inlier_rmse_target_px"]>1.5
            or not .97<geometry["pixel_scale_relative_to_reference"]<1.03):
        raise ValueError(f"Broadband bridge registration failed: {geometry}")
    base = np.array(geometry["matrix_reference_to_target"])

    def structure(img):
        img = cv2.GaussianBlur(np.asarray(img,np.float32),(0,0),2)
        return np.hypot(cv2.Sobel(img,cv2.CV_32F,1,0),cv2.Sobel(img,cv2.CV_32F,0,1))

    def verify_band(img):
        aligned = cv2.warpAffine(img,base,anchor.shape[1::-1],
                                flags=cv2.INTER_LINEAR|cv2.WARP_INVERSE_MAP)
        ref_texture = structure(anchor[:,:,0])
        target_texture = structure(aligned)
        votes = []
        side,margin = 220,18
        for y in range(margin,anchor.shape[0]-side-margin,side):
            for x in range(margin,anchor.shape[1]-side-margin,side):
                if any(x-35<e.center_xy[0]<x+side+35 and y-35<e.center_xy[1]<y+side+35 for e in edges):
                    continue
                block = ref_texture[y:y+side,x:x+side]
                if block.std()<1.5:
                    continue
                go = target_texture[y-margin:y+side+margin,x-margin:x+side+margin]
                _,score,_,location = cv2.minMaxLoc(cv2.matchTemplate(go,block,cv2.TM_CCOEFF_NORMED))
                shift = np.array(location,float)-margin
                if score>=.43 and np.max(abs(shift))<margin:
                    votes.append(shift)
        if len(votes)<3:
            return None,len(votes),None
        shift = np.median(votes,axis=0)
        spread = float(np.median(np.linalg.norm(votes-shift,axis=1)))
        return shift,len(votes),spread

    for (run_name,attempt,nm), band in group_by(accepted,lambda r:(r["run"],r["attempt"],int(r["wavelength_nm"]))).items():
        run = history/"2026-12-16/Spectra"/run_name/attempt
        strongest = max(band,key=lambda r:float(r["mean_dn"]))
        group_cache = {}

        def capture(group):
            if group not in group_cache:
                journal = read(run/group/"capture.json")
                images = [read_image(run/f["file"]) for f in journal["frames"]]
                if any(f["metadata"]["recorded_camera_profile"]["processing"]["scene"]!=80 for f in journal["frames"]):
                    raise ValueError(f"Not Linear: {run/group}")
                group_cache[group] = np.mean(images,axis=0,dtype=np.float32),np.any(np.array(images)>=250,axis=0)
            return group_cache[group]

        ref,_ = capture(strongest["group"])
        c = "RGB".index(strongest["channel"])
        band_shift,tiles,spread = verify_band(ref[:,:,c])
        if band_shift is None or spread>1.5:
            exclusions.append(dict(wavelength_nm=nm,attempt=attempt,reason="independent registration failed",
                                   accepted_tiles=tiles,median_tile_disagreement_px=spread))
            continue
        transform = base.copy()
        transform[:,2] += transform[:,:2]@band_shift
        linear = transform[:,:2]
        scale = np.linalg.norm(linear[:,0])
        wave,qw = band_quadrature([nm])
        basis = diffraction_basis(instrument,2.4,z_values,[e.normal_xy for e in edges],wave[0])
        ref_shift = np.array([float(strongest[f"shift_{axis}_px"]) for axis in ("x","y")])
        for channel, levels in group_by(band,lambda r:r["channel"]).items():
            c = "RGB".index(channel)
            for ie,edge in enumerate(edges):
                rates, times = [], []
                for level in levels:
                    group = level["group"]
                    exposure = float(level["exposure_ms"])
                    shift = np.array([float(level[f"shift_{axis}_px"]) for axis in ("x","y")])-ref_shift
                    landed = replace(edge, center_xy=tuple(linear@edge.center_xy+transform[:,2]+shift),
                                     tangent_xy=tuple(linear@edge.tangent_xy/scale),
                                     normal_xy=tuple(linear@edge.normal_xy/scale),
                                     half_length_px=edge.half_length_px*scale)
                    img,clipped = capture(group)
                    unusable = sample(clipped[...,c,None],landed,X*scale)[0][:,0]
                    if np.any(unusable>0):
                        continue
                    dark, _ = capture(group.replace("light-","dark-",1))
                    trace = sample(img[...,c,None],landed,X*scale)[0][:,0]
                    trace -= sample(dark[...,c,None],landed,X*scale)[0][:,0]
                    if np.mean(trace[X<=-19])<8:
                        continue
                    rates.append(trace/exposure)
                    times.append(exposure)
                if not rates:
                    exclusions.append(dict(wavelength_nm=nm,attempt=attempt,edge=edge.name,channel=channel,
                                           reason="no unclipped edge with sufficient signal"))
                    continue
                rate = np.average(rates,axis=0,weights=np.square(times))
                y = 100*(rate/rate[X<=-19].mean()-1)
                ratio = np.ones((len(z_values),len(edges),1))
                ratio[:,ie,0] += y[X>=19].mean()/100
                prediction = propagate(basis,ratio,wave[0],qw[:,None],opd=opd,phase=False)[:,ie,:,0]
                for i,x in enumerate(X):
                    raw.append(dict(wavelength_nm=nm,attempt=attempt,edge=edge.name,channel=channel,x_px=x,
                                    accepted_exposure_ms=" ".join(map(str,times)),registration_inliers=geometry["inliers"],
                                    registration_rms_px=geometry["inlier_rmse_target_px"],band_registration_tiles=tiles,
                                    median_tile_disagreement_px=spread,observed_pp=y[i],
                                    defocus_zero_pp=prediction[1,i],defocus_minus_0p3_pp=prediction[0,i],
                                    defocus_plus_0p3_pp=prediction[2,i],residual_at_zero_pp=prediction[1,i]-y[i]))
    write_rows(out/"spectral-edge-traces.csv",raw)
    write_rows(out/"spectral-edge-exclusions.csv",exclusions)
    summary = []
    for (nm,edge,channel), traces in group_by(raw,lambda r:(r["wavelength_nm"],r["edge"],r["channel"])).items():
        measured = np.array([r["observed_pp"] for r in traces])
        predicted = np.array([r["defocus_zero_pp"] for r in traces])
        comparison = dict(wavelength_nm=nm,edge=edge,channel=channel,rms_at_zero_pp=rms((predicted-measured)[NEAR]),
                          **{f"measured_{k}":v for k,v in metrics(X,measured).items()},
                          **{f"predicted_{k}":v for k,v in metrics(X,predicted).items()})
        for field in ("defocus_minus_0p3_pp","defocus_plus_0p3_pp"):
            comparison[f"rms_{field}"] = rms((np.array([r[field] for r in traces])-measured)[NEAR])
        summary.append(comparison)
    write_rows(out/"spectral-edge-summary.csv",summary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history", type=Path, default=Path("../lab-data"))
    parser.add_argument("--output", type=Path, default=ROOT)
    parser.add_argument("--part", choices=("spectra", "spatial", "spectral-edges", "both"), default="both")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    if args.part in ("spectra", "both"):
        spectra(args.history, args.output)
    if args.part in ("spatial", "both"):
        spatial(args.history, args.output)
    if args.part in ("spectral-edges", "both"):
        spectral_edges(args.history, args.output)


if __name__ == "__main__":
    main()
