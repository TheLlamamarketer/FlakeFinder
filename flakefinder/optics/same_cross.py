"""Fit and test the diffraction image of one verified physical cross."""

import argparse
import csv
from dataclasses import dataclass
import json
from pathlib import Path

import cv2
import numpy as np

from flakefinder.history import history_path
from scipy.ndimage import binary_fill_holes, distance_transform_edt, gaussian_filter, gaussian_filter1d, shift, zoom

from flakefinder.hardware.camera import white_balance_codes
from flakefinder.imaging.images import read_image
from flakefinder.optics.calibration import best_fit,edge_basis,edge_intensity
from flakefinder.optics.camera_response import CameraResponse
from flakefinder.optics.datasets import read_json,wavelength
from flakefinder.optics.diffraction import Pupil,disk_source,monochrome,reflection_map
from flakefinder.optics.edge_profiles import Edge,cross_edges,fringe_metrics,sample
from flakefinder.optics.fresnel import measured_pair
from flakefinder.optics.prepare import write_rows


REFERENCE = "2026-11-30/filter-cross50/600-nm/165527524/stack/stack.json"
REPEAT = "2026-11-30/filter-cross50/600-nm/154100971/stack/stack.json"


@dataclass(frozen=True)
class Sweep:
    manifest: str
    metadata: dict
    z: np.ndarray
    images: np.ndarray
    log: np.ndarray


def load_sweep(root, manifest, channel, band=600):
    p = history_path(root, manifest)
    record = read_json(p)
    if wavelength(manifest,record)["wavelength_nm"] != band:
        raise ValueError(f"{manifest} must be a {band} nm archive")
    heights = sorted({f["z_um"] for f in record["frames"]})
    images,scores = [],[]
    for z in heights:
        frames = [f for f in record["frames"] if f["z_um"]==z]
        if len(frames)!=2:
            raise ValueError(f"Expected two original frames at {z} µm")
        pair = np.array([read_image(p.parent/f["path"])[...,channel] for f in frames],np.float32)
        if np.any((pair==255).mean(axis=(1,2))>.01):
            raise ValueError(f"Clipping at {z} µm")
        images.append(pair)
        scores.append(np.mean([f["log_energy"] for f in frames]))
    return Sweep(manifest,record,np.asarray(heights),np.asarray(images),np.asarray(scores))


def verify_identity(a,b, *, require_matched_camera=True):
    for field in ("mounting_id","stage_mm","stage_rotation_deg","objective","roi_xywh"):
        if a.metadata[field]!=b.metadata[field]:
            raise ValueError(f"Cross identity differs in {field}")
    settings = ("gain","exposure_us","width","height","mode","color")
    all_metadata = [f["metadata"] for s in (a,b) for f in s.metadata["frames"]]
    camera = [(*[md[key] for key in settings],white_balance_codes(md)) for md in all_metadata]
    if require_matched_camera and len(set(camera))!=1:
        raise ValueError("The matched cross requires the same camera profile")
    return len(set(camera))==1


def photometry(image, mask=None):
    if mask is None:
        return float(np.median(image[:55,:55]))
    distance = distance_transform_edt(~mask)
    return float(np.median(image[(distance>24)&(distance<66)]))


def align_xy(reference,image, *, silhouette_only=False):
    """Estimate translation from the low-pass specimen shape."""
    def softened(a):
        return gaussian_filter(a.astype(np.float32),4.)

    a,b = map(softened,(reference,image))
    window = cv2.createHanningWindow(a.shape[::-1],cv2.CV_32F)
    xy,response = cv2.phaseCorrelate(a-a.mean(),b-b.mean(),window)
    if silhouette_only or response<.24 or np.linalg.norm(xy)>12:
        # A low phase-only peak is possible even for a visible, repeatable
        # outline when defocus changes the distribution of edge frequencies.
        margin = 15
        a,b = (gaussian_filter(frame,6.) for frame in (a,b))
        ncc = cv2.matchTemplate(b,a[margin:-margin,margin:-margin],cv2.TM_CCOEFF_NORMED)
        _,response,_,(x,y) = cv2.minMaxLoc(ncc)
        if 0<x<ncc.shape[1]-1 and 0<y<ncc.shape[0]-1 and response>=.85:
            samples = [(ncc[y,x-1],ncc[y,x+1]),(ncc[y-1,x],ncc[y+1,x])]
            offsets = [.5*(left-right)/(left-2*response+right) if left+right<2*response else 0
                       for left,right in samples]
            xy = np.array([x,y])-margin+np.clip(offsets,-.5,.5)
            if np.linalg.norm(xy)<=12:
                return xy,float(response)
        raise ValueError(f"Cross XY registration failed, response={response:.3f}, shift={xy}")
    return np.array(xy),float(response)


def component(level):
    n,labels,stats,centers = cv2.connectedComponentsWithStats((level>0).astype(np.uint8))
    y,x = np.asarray(level.shape)/2
    near = [i for i in range(1,n) if np.linalg.norm(centers[i]-[x,y])<min(x,y)*.42]
    if not near:
        raise ValueError("No centered material contour")
    return binary_fill_holes(labels==max(near,key=lambda i:stats[i,cv2.CC_STAT_AREA]))


def consensus_outline(images,supersample):
    """Use a common level set across training heights and remove enclosed fringes."""
    contrast = np.array([a/photometry(a) for a in images])
    consensus = np.median(contrast,axis=0)
    h,w = consensus.shape
    inside = np.median(consensus[h//2-9:h//2+10,w//2-9:w//2+10])
    sign = np.sign(inside-1.)
    if abs(inside-1.)<.1:
        raise ValueError("The training cross lacks a homogeneous contrast anchor")
    level = sign*(gaussian_filter(consensus,2.4)-.5*(inside+1.))
    fine = zoom(level,supersample,order=3,grid_mode=True,mode="grid-constant")
    return consensus,component(level),component(fine)


def fit_edges(consensus,mask):
    grid = np.arange(-3,3.01,.125)
    supersampled_boundary = distance_transform_edt(mask)-distance_transform_edt(~mask)
    fitted = []
    for edge in cross_edges(consensus):
        profile,_ = sample(supersampled_boundary[...,None],edge,grid)
        signed = profile[:,0]
        crossing = np.flatnonzero((signed[:-1]>0)&(signed[1:]<=0))
        if not len(crossing):
            continue
        i = crossing[np.argmin(abs(grid[crossing]))]
        x0 = grid[i]-signed[i]*(grid[i+1]-grid[i])/(signed[i+1]-signed[i])
        center = np.array(edge.center_xy)+x0*np.array(edge.normal_xy)
        fitted.append(Edge(edge.name,tuple(center),edge.tangent_xy,edge.normal_xy,edge.half_length_px))
    if len(fitted)<6:
        raise ValueError("The consensus outline needs straight edges on both orientations")
    return fitted


def edge_profiles(images,edges,x):
    return np.array([[sample(a[...,None],e,x)[0][:,0] for e in edges] for a in images])


def fit_models(z,profiles,pitches,x,ratio, *, wavelength_um=.600, models=None):
    """Compare nested hypotheses on the same training heights and edge geometry."""
    # Parameters are objective NA, source fill, axial zero, material phase,
    # outward contour displacement in pixels, spherical waves, and unsharp amount.
    initial = np.array([.60,.55,0.,-.8,0.,0.,0.])
    low = np.array([.40,.02,-1.45,-np.pi,-1.7,-.32,0.])
    high = np.array([.67,.9,1.45,np.pi,1.7,.32,1.1])
    controls = {
        "Nominal pupil": [1,2,3,4],
        "Fitted circular pupil": [0,1,2,3,4],
        "Circular + spherical": [0,1,2,3,4,5],
        "Circular + sharpening": [0,1,2,3,4,6],
    }

    def prediction(p):
        na,fill,z0,phase,normal_shift,spherical,sharpening = p
        rendered = []
        for pitch in pitches:
            basis = edge_basis(wavelength_um,z-z0,na,fill,pitch,(x-normal_shift)*pitch,
                               spherical=spherical,azimuth=8)
            y = edge_intensity(basis,ratio,phase)
            if sharpening:
                y += sharpening*(y-gaussian_filter1d(y,1/np.diff(x)[0],axis=1))
            rendered.append(y)
        return np.stack(rendered,axis=1)

    fits = {}
    for name,variables in controls.items():
        if models is not None and name not in models:
            continue
        variables = np.asarray(variables)

        def expanded(free):
            p = initial.copy()
            p[variables] = free
            return p

        starts = [np.array([n,f,o,p,0.,s,u])[variables] for n,f,o,p,s,u in (
            (.60,.46,-.20,-.9,0.,.04),(.52,.22,.35,1.3,-.08,.12),(.63,.67,-.45,-1.7,.10,.27))]
        solved,details = best_fit(lambda free:(prediction(expanded(free))-profiles).ravel(),
                                starts,(low[variables],high[variables]),max_nfev=62)
        fits[name] = dict(parameters=expanded(solved),details=details)
    return fits


def render_scene(signed,ratio,parameters,z,geometry,supersample):
    na,fill,z0,phase,contour_offset,spherical,sharpening = parameters[:7]
    if len(parameters)==9:
        signed = shift(signed,np.asarray(parameters[7:])[::-1]*supersample,order=1,mode="nearest")
    labels = signed+contour_offset*supersample>0
    sample_map = reflection_map(labels,measured_pair(ratio,phase))
    result = monochrome(sample_map,geometry/supersample,.600,z-z0,Pupil(na,spherical=spherical),
                        disk_source(na*fill,radial=2,azimuth=8),samples_per_pixel=supersample)
    return CameraResponse(sharpening=sharpening)(result)


def refine_outline(z,observed,x,pitches,normals,ratio,prior):
    """Re-estimate an outline translation and width from training edges alone."""
    starts = [np.r_[prior[:6],0.,0.],np.r_[prior[:4],2.7,prior[5],.32,-.32]]

    def residual(p):
        na,fill,z0,phase,width,spherical,dx,dy = p
        profiles = []
        for pitch,normal in zip(pitches,normals,strict=True):
            position = (x-width-normal@[dx,dy])*pitch
            basis = edge_basis(.600,z-z0,na,fill,pitch,position,spherical=spherical,azimuth=8)
            profiles.append(edge_intensity(basis,ratio,phase))
        return (np.stack(profiles,axis=1)-observed).ravel()

    solved,details = best_fit(residual,starts,([.4,.02,-1.45,-np.pi,-4,-.32,-2,-2],
                                               [.67,.9,1.45,np.pi,4,.32,2,2]),max_nfev=62)
    return dict(parameters=np.insert(solved,6,0.),details=details)


def evaluate(root,output,baseline=None):
    from matplotlib import pyplot as plt
    reference,repeat = [load_sweep(root,p,0) for p in (REFERENCE,REPEAT)]
    verify_identity(reference,repeat)
    geometry = np.array(read_json(history_path(root, "2026-11-30/objectives.json"))["objectives"]["50"]["pixel_to_stage_um"])
    train = np.arange(0,len(reference.z),2)
    within = np.setdiff1d(np.arange(len(reference.z)),train)
    peak = int(train[np.argmax(reference.log[train])])
    z_center = reference.z[peak]
    anchor = reference.images[peak].mean(axis=0)
    training = []
    for i in train:
        mean = reference.images[i].mean(axis=0)
        xy,_ = align_xy(anchor,mean)
        training.append(shift(mean,-xy[::-1],order=1,mode="nearest"))
    s = 2
    consensus,mask,fine = consensus_outline(training,s)
    boundary_distance = distance_transform_edt(mask)-distance_transform_edt(~mask)
    signed = distance_transform_edt(fine)-distance_transform_edt(~fine)
    signed -= .5*np.sign(signed)
    edge_region = abs(boundary_distance)<=9
    interior = boundary_distance>10
    normalized = np.asarray([a/photometry(a,mask) for a in training])
    ratio = float(np.median(normalized[:,interior]))
    edges = fit_edges(consensus,mask)
    x = np.arange(-13,13.01,.5)
    pitch = np.asarray([np.linalg.norm(geometry@edge.normal_xy) for edge in edges])
    # Pool edges by orientation, retaining the calibrated anisotropic pitches
    # in the fit and the full signed matrix in 2D propagation.
    orientations = [[i for i,e in enumerate(edges) if e.name.startswith(key)] for key in ("vertical","horizontal")]
    extracted = edge_profiles(normalized,edges,x)
    observed = np.stack([np.median(extracted[:,group],axis=1) for group in orientations],axis=1)
    previous = None
    if baseline:
        previous = read_json(baseline/"same-cross-fit.json")
        for key,value in (("calibration",REFERENCE),("repeat",REPEAT),("trained_heights_um",reference.z[train].tolist())):
            if previous[key]!=value:
                raise ValueError(f"Baseline differs in {key}")
        old_fields = previous["fits"][previous["winner"]]["parameters"]
        keys = sorted({(edge.name.split("_")[0],edge.name.split("_")[-1]) for edge in edges})
        sides = [[i for i,e in enumerate(edges) if (e.name.split("_")[0],e.name.split("_")[-1])==k] for k in keys]
        side_profiles = np.stack([np.median(extracted[:,group],axis=1) for group in sides],axis=1)
        fits = {"Circular + spherical + refined outline":refine_outline(
            reference.z[train]-z_center,side_profiles,x,[pitch[g].mean() for g in sides],
            [np.mean([edges[i].normal_xy for i in g],axis=0) for g in sides],ratio,old_fields)}
    else:
        fits = fit_models(reference.z[train]-z_center,observed,[pitch[group].mean() for group in orientations],x,ratio)

    repeat_registration = int(np.argmin(abs(repeat.z-z_center)))
    repeat_xy,response = align_xy(anchor,repeat.images[repeat_registration].mean(axis=0))
    landmarks = [sweep.metadata["focus"]["log_energy"]["forward"]["z_um"] for sweep in (reference,repeat)]
    axial_difference = landmarks[1]-landmarks[0]
    table,profile_table = [],[]
    arrays = dict(training_levels=reference.z[train],base_mask=mask,measured_x_px=x)
    examples = []
    configurations = [
        ("Within sweep",reference,within,0.,None),
        ("Repeat, recorded Z",repeat,np.delete(np.arange(len(repeat.z)),repeat_registration),0.,repeat_xy),
        ("Repeat, LoG-referenced Z",repeat,np.delete(np.arange(len(repeat.z)),repeat_registration),axial_difference,repeat_xy),
    ]
    for split,sweep,indices,axial,offset in configurations:
        for i in indices:
            raw = sweep.images[i].mean(axis=0)
            xy = offset if offset is not None else align_xy(anchor,raw)[0]
            expressed = shift(raw,-xy[::-1],order=1,mode="nearest")
            bg = photometry(expressed,mask)
            observed = expressed/bg
            measured_profiles = edge_profiles([observed],edges,x)[0]
            total_noise = np.sqrt(np.mean(np.diff(sweep.images[i],axis=0)**2)/2)/bg
            for name,fit in fits.items():
                z = sweep.z[i]-z_center-axial
                simulated = render_scene(signed,ratio,fit["parameters"],z,geometry,s)
                error = simulated-observed
                fitted_profiles = edge_profiles([simulated],edges,x)[0]
                table.append(dict(split=split,model=name,sweep=sweep.manifest,z_measured_um=float(sweep.z[i]),
                                  z_input_um=float(z),edge_rms=float(np.sqrt(np.mean(error[edge_region]**2))),
                                  edge_mae=float(np.mean(abs(error[edge_region]))),repeat_noise_single=float(total_noise),
                                  interior_camera_ratio=float(np.median(observed[interior])),
                                  interior_model_ratio=float(np.median(simulated[interior])),
                                  lateral_xy_px=xy.tolist()))
                for e,(edge,p,q) in enumerate(zip(edges,measured_profiles,fitted_profiles,strict=True)):
                    p_metrics,q_metrics = [fringe_metrics(x*pitch[e],k) for k in (p,q)]
                    for j,position in enumerate(x):
                        profile_table.append(dict(split=split,model=name,z_measured_um=sweep.z[i],edge=edge.name,
                                                  distance_um=position*pitch[e],measured=p[j],predicted=q[j]))
                    table[-1][f"overshoot_error_{edge.name}"] = q_metrics["overshoot"]-p_metrics["overshoot"]
                    table[-1][f"undershoot_error_{edge.name}"] = q_metrics["undershoot"]-p_metrics["undershoot"]
                if (split=="Within sweep" and i in within[[0,1,-1]]) or (
                        split=="Repeat, LoG-referenced Z" and i==np.argmin(abs(sweep.z-(z_center+axial+.65)))):
                    examples.append((split,i,float(sweep.z[i]),z,name,observed,simulated,measured_profiles,fitted_profiles))
    # Model selection sees only omitted heights of the calibration sweep.
    medians = {split:{m:float(np.median([r["edge_rms"] for r in table if r["split"]==split and r["model"]==m]))
                      for m in fits} for split,*_ in configurations}
    fit_details = {name:dict(parameters=d["parameters"].tolist(),**d["details"]) for name,d in fits.items()}
    if previous:
        for split in medians:
            medians[split].update(previous["median_edge_rms"][split])
        fit_details.update(previous["fits"])
        for filename,rows in (("cross-transfer.csv",table),("cross-profiles.csv",profile_table)):
            with (baseline/filename).open(encoding="utf-8",newline="") as stream:
                rows.extend(csv.DictReader(stream))
    chosen = min(fits,key=lambda m:medians["Within sweep"][m])
    if previous and medians["Within sweep"][chosen]>=medians["Within sweep"][previous["winner"]]:
        chosen = previous["winner"]
    write_rows(output/"cross-transfer.csv",table)
    write_rows(output/"cross-profiles.csv",profile_table)
    (output/"same-cross-fit.json").write_text(json.dumps(dict(
        calibration=REFERENCE,repeat=REPEAT,physical_xy_mm=reference.metadata["stage_mm"],wavelength_nm=600,
        objective=50,trained_heights_um=reference.z[train].tolist(),selection_heights_um=reference.z[within].tolist(),
        repeat_registration_height_um=float(repeat.z[repeat_registration]),repeat_translation_px=repeat_xy.tolist(),
        repeat_registration_response=response,repeat_minus_reference_log_landmark_um=axial_difference,
        material_ratio=ratio,calibrated_pixel_to_stage_um=geometry.tolist(),winner=chosen,median_edge_rms=medians,
        parameters=["objective_na","source_fill","focus_um_from_z_center","phase_rad","outward_contour_px",
                    "spherical_waves","unsharp_amount","outline_dx_px","outline_dy_px"],z_center_um=float(z_center),
        fits=fit_details),
        indent=2),encoding="utf-8")
    if previous and chosen==previous["winner"]:
        with np.load(baseline/"cross-transfer.npz",allow_pickle=False) as archive:
            for n,example in enumerate(examples):
                split,i,z,dz,*_ = example
                examples[n] = (split,i,z,dz,chosen,*(archive[f"example_{n}_{key}"] for key in
                    ("measured","predicted","measured_profiles","predicted_profiles")))
    plot_examples(output,examples,chosen,ratio,x,pitch,arrays,plt)
    print(json.dumps(dict(selected=chosen,median_edge_rms=medians),indent=2))


def plot_examples(output,examples,chosen,ratio,x,pitch,arrays,plt):
    selected = [q for q in examples if q[4]==chosen]
    fig,axes = plt.subplots(len(selected),4,figsize=(11,2.65*len(selected)),layout="constrained",squeeze=False)
    lim = .55
    level = max(np.max(np.median(v,axis=0)) for *_,p,q in selected for v in (p,q))
    for n,(split,i,z,dz,name,measured,fit,p,q) in enumerate(selected):
        error = measured-fit
        arrays[f"example_{n}_measured"] = measured
        arrays[f"example_{n}_predicted"] = fit
        arrays[f"example_{n}_measured_profiles"] = p
        arrays[f"example_{n}_predicted_profiles"] = q
        titles = ("Measured","Predicted","Measured − predicted")
        for j,values in enumerate((measured,fit,error)):
            crop = values[45:-45,45:-45]
            show = axes[n,j].imshow(crop,cmap="gray" if j<2 else "coolwarm",
                                    vmin=.78 if j<2 else -lim,vmax=ratio*1.11 if j<2 else lim)
            axes[n,j].set(xticks=[],yticks=[])
            if n==0:
                axes[n,j].set_title(titles[j])
        axes[n,0].set_ylabel(f"{'Omitted Z' if split=='Within sweep' else 'Repeat (Z aligned)'}\n{z:.2f} µm")
        axes[n,3].plot(x*pitch.mean(),np.median(p,axis=0),c="black",label="Measured")
        axes[n,3].plot(x*pitch.mean(),np.median(q,axis=0),c="#2674a3",label="Predicted")
        axes[n,3].axvline(0,color=".6",lw=.6)
        axes[n,3].set(xlabel="Edge-normal distance (µm)",ylabel="Intensity / substrate",
                     xlim=(-1.25,1.25),ylim=(0,level*1.035))
        if n==0:
            axes[n,3].set_title("Straight-edge profiles")
            axes[n,3].legend(fontsize=8,frameon=False)
    fig.colorbar(show,ax=axes[:,2],location="bottom",shrink=.75,label="Residual / substrate")
    fig.suptitle("Same cross · 600 nm · 50×")
    fig.savefig(output/"cross-transfer.png",dpi=165)
    plt.close(fig)
    np.savez_compressed(output/"cross-transfer.npz",**arrays)


def main(argv=None):
    import matplotlib
    matplotlib.use("Agg")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--baseline",type=Path,help="Re-score a refined outline alongside an existing same-cross comparison")
    args = p.parse_args(argv)
    args.output.mkdir(parents=True,exist_ok=False)
    evaluate(args.archive,args.output,args.baseline)


if __name__=="__main__":
    main()
