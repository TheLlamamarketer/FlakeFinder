"""Fit shared conditional edge models and challenge them across archived stacks."""

import argparse
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
from scipy.optimize import least_squares
from scipy.special import ndtr

from flakefinder.analysis.report import pyplot
from flakefinder.imaging.images import read_image, write_json
from flakefinder.optics.edge_profiles import cross_edges, sample
from flakefinder.optics.fresnel import gold_cross_pair
from flakefinder.optics.prepare import write_rows
from flakefinder.optics.research_physical import FIT_FILE, optical_terms
from tools.lab.dec21_aperture_models import annotated_edges, average_records, inputs, profiles
from tools.lab.dec21_broadband_50x import load
from tools.lab.dec21_color_physics import read_csv
from tools.lab.dec21_fringe_audit import metrics


X = np.arange(-24., 25.)
FIT_X = np.abs(X) <= 14


def rotation_geometry(image, initial_angle):
    """Use a color silhouette near focus to locate the rotated cross arms."""
    relative = image[..., 0].astype(np.float32)-image[..., 1]
    n, _, props, centers = cv2.connectedComponentsWithStats((relative > 22).astype(np.uint8))
    middle = np.asarray(image.shape[1::-1])/2
    valid = [i for i in range(1, n) if props[i, 4] > 1000 and np.linalg.norm(centers[i]-middle) < 160]
    if not valid:
        raise ValueError("No centered gold-colored rotation reference")
    center = centers[max(valid, key=lambda i:props[i, 4])]
    best = []
    for angle in initial_angle+np.arange(-10., 11., 2.):
        transform = cv2.getRotationMatrix2D(tuple(center), angle, 1)
        transform[:, 2] += 230-center
        reverse = cv2.invertAffineTransform(transform)
        crop = cv2.warpAffine(relative, transform, (460, 460))
        found = cross_edges(crop)
        if len(found)>len(best):
            best = [replace(edge, center_xy=tuple(reverse[:,:2]@edge.center_xy+reverse[:,2]),
                            normal_xy=tuple(reverse[:,:2]@edge.normal_xy),
                            tangent_xy=tuple(reverse[:,:2]@edge.tangent_xy)) for edge in found]
    return best


def extract(folder, wavelength, aperture, channel, family, name, measured_rotation=None):
    log = load(folder/"stack.json")
    all_frames = [r for r in log["frames"] if r.get("direction") == "forward"]
    focus_fit = (log.get("focus") or {}).get("log_energy", {}).get("forward", {})
    if not all_frames:
        raise ValueError("No forward frames")
    if not focus_fit.get("accepted"):
        raise ValueError("Reference focus failed archive quality gate")
    z0 = focus_fit["z_um"]
    nearby = sorted({min((r["z_um"] for r in all_frames), key=lambda h: abs(h-z0-at))
                     for at in (-.90, -.60, -.30, 0., .30, .60, .90)})
    anchor_row = min(all_frames, key=lambda row: abs(row["z_um"]-z0))
    anchor = read_image(folder/anchor_row["path"])
    if measured_rotation is not None:
        edges = rotation_geometry(anchor, measured_rotation)
    elif "rotated" in name or "original-stack" in name:
        edges = rotation_geometry(anchor, -45. if "rotated" in name else 0.)
    else:
        edges = cross_edges(anchor, channel=channel)
    if len(edges) < 4:
        raise ValueError(f"Only {len(edges)} usable axis-aligned edges")
    gray = anchor[..., channel].astype(np.float32)
    window = cv2.createHanningWindow(gray.shape[::-1], cv2.CV_32F)
    texture = gray-cv2.GaussianBlur(gray, (0, 0), 5.)
    rows = []
    for z in nearby:
        visit = [r for r in all_frames if r["z_um"] == z]
        signals = []
        horizontal, vertical = [], []
        for r in visit:
            frame = read_image(folder/r["path"])
            gray = frame[..., channel].astype(np.float32)
            delta, _ = cv2.phaseCorrelate(texture.copy(), gray-cv2.GaussianBlur(gray, (0, 0), 5.), window)
            # Report displacement as a diagnostic only. The reference contour
            # remains fixed through defocus to avoid tracking the fringe itself.
            horizontal.append(delta[0])
            vertical.append(delta[1])
            traces = []
            for edge in edges:
                # cross_edges convention is gold on the negative side.
                moved = replace(edge, normal_xy=tuple(-np.asarray(edge.normal_xy)))
                y, _, clipped = sample(frame, moved, X, point_clipping=True)
                signal = y[:, channel]
                if clipped[:, channel].any() or signal[X <= -19].mean() < 7:
                    traces.append(np.full(len(X), np.nan))
                else:
                    traces.append(signal/signal[X <= -19].mean()-1)
            signals.append(traces)
        mean = np.mean(signals, axis=0)
        for edge, y in zip(edges, mean, strict=True):
            ratio = 1+y[X >= 19].mean()
            if not np.isfinite(y).all() or ratio <= .05:
                continue
            direction = -np.asarray(edge.normal_xy)
            rows.append(dict(family=family, visit=name, band_nm=wavelength, iris_mm=aperture, defocus_um=z-z0,
                             orientation="X-facing" if abs(direction[0]) > abs(direction[1]) else "Y-facing",
                             edge=edge.name, normal=direction, observed=y, ratio=ratio,
                             observed_xy_shift_px=np.median([horizontal, vertical], axis=1).tolist(),
                             frames=[r["path"] for r in visit]))
    if not rows:
        raise ValueError("No unclipped, oxide-referenced traces")
    return rows


def datasets(history, cache):
    root = history/"2026-11-30/Spectra/filter-cross50"
    out, exclusions = [], []
    for row in load(cache/"dec11-review/gold-filtered-inputs.json")["visits"]:
        nm = int(row["wavelength_nm"])
        if nm not in (500, 520, 540, 560, 600, 620):
            continue
        token = row["visit"]
        try:
            out.extend(extract(root/token/"stack", nm, 2., "RGB".index(row["channel"]), "filtered cross", token))
        except ValueError as exc:
            exclusions.append(dict(visit=token, reason=str(exc)))
    root = history/"2026-12-07/Camera and setup/optics/aperture-focus-curves"
    for token, iris in (("aperture-1.2mm",1.2), ("aperture-1.6mm",1.6), ("aperture-2mm",2.0),
                        ("matched-exposure/aperture-2mm",2.), ("matched-exposure/aperture-2.4mm",2.4)):
        try:
            out.extend(extract(root/token, None, iris, 1, "broadband cross", token))
        except ValueError as exc:
            exclusions.append(dict(visit=token, reason=str(exc)))
    root = history/"2026-12-04/Studies/Linear and darkfield qualification"
    for token in ("cross-original-stack-161947048", "cross-rotated-stack-162603132"):
        try:
            out.extend(extract(root/token, None, None, 1, "broadband cross", token))
        except ValueError as exc:
            exclusions.append(dict(visit=token, reason=str(exc)))
    root = history/"2026-12-07/Studies/rotary-cross-live"
    angle_rows = read_csv(root/"image-angles.csv")
    for orientation in ("020", "050", "090", "130", "180"):
        journal = root/orientation/"adaptive-followup"
        if not (journal/"stack.json").exists():
            journal = root/orientation
        values = [float(r["image_offset_deg"]) for r in angle_rows if r["orientation"]==orientation]
        if not values:
            continue
        angle = float((np.median(values)+45)%90-45)
        try:
            out.extend(extract(journal, None, 2., 1, "broadband cross", "rotary-"+orientation, angle))
        except ValueError as exc:
            exclusions.append(dict(visit="rotary-"+orientation, reason=str(exc)))
    records = inputs(history, include_clipped=True, full_stacks=True)
    native = Path(".local/offline-fringe-averages")
    native.mkdir(parents=True, exist_ok=True)
    average_records(records, native)
    edges, pairs = annotated_edges(cache/"dec11-review")
    pick = [edge for edge,pair in zip(edges, pairs, strict=True) if tuple(pair)==(1,2)]
    for r in records:
        traces = profiles(r["average"], pick, r["registration"], r["clipped"])
        for edge, y in zip(pick, traces[..., 0]/100, strict=True):
            ratio = 1+y[X >= 19].mean()
            if not np.isfinite(y).all() or ratio <= .05:
                continue
            out.append(dict(family="broadband WSe2 terrace", visit=r["name"], band_nm=None, iris_mm=r["iris"],
                            defocus_um=r["selected_z"]-r["focus"],
                            orientation="Y-facing" if edge.name in ("P3","P6") else "X-facing",
                            edge=edge.name, normal=edge.normal_xy, observed=y, ratio=ratio,
                            observed_xy_shift_px=r["registration"].tolist(), frames=[f["path"] for f in r["selected"]]))
    return out, exclusions


def split(row):
    if row["family"] == "filtered cross" and row["band_nm"] not in (540,560):
        return "wavelength / visit holdout"
    if row["family"] == "broadband cross":
        if row["visit"].startswith("rotary"):
            return "rotary series holdout"
        if "rotated" in row["visit"]:
            return "45° rotation holdout"
        if "original-stack" in row["visit"]:
            return "rotation reference holdout"
        if row["iris_mm"] not in (1.2, 2.):
            return "aperture / visit holdout"
        if row["visit"].startswith("matched-exposure/"):
            return "repeat holdout"
    if row["family"] == "broadband WSe2 terrace":
        if row["iris_mm"] not in (1.2,2.0):
            return "aperture / visit holdout"
        if row["visit"].startswith("03-aperture-1.2"):
            return "repeat holdout"
    if row["orientation"] == "Y-facing":
        return "orientation holdout"
    if abs(row["defocus_um"]) > .48:
        return "Z holdout"
    return "training"


def empirical_model(batch, train, transferred=None):
    z = np.array([row["defocus_um"] for row in batch])[:, None]
    iris = np.array([row["iris_mm"] or 2. for row in batch])[:, None]
    plateau = np.array([row["ratio"]-1 for row in batch])[:, None]
    values = np.array([row["observed"] for row in batch])

    def predict(p, fringe=False):
        distance = X[None, :]-p[2]
        width = np.hypot(p[0], p[1]*z)
        base = plateau*ndtr(distance/width)
        if fringe:
            u = distance/p[3]
            angle = 2*np.pi*distance/p[4]
            strength = np.exp(-p[5]*np.maximum(iris-1.2, 0))
            base += np.exp(-u*u/2)*strength*((p[6]+p[7]*z)*np.sin(angle)+(p[8]+p[9]*z)*np.cos(angle))
        return base

    results = {}
    for name, fringe in (("Gaussian step", False), ("Shared empirical fringe", True)):
        args = [2., 2., 0., 8., 10., .3, .1, .1, .1, .1]
        low = [.4, 0., -5., 2., 4., 0., -1., -1., -1., -1.]
        high = [9., 10., 5., 20., 35., 4., 1., 1., 1., 1.]
        n = len(args) if fringe else 3
        fit = least_squares(lambda p: (predict(p, fringe)-values)[train][:, FIT_X].ravel(),
                            args[:n], bounds=(low[:n],high[:n]), loss="soft_l1", f_scale=.04)
        results[name] = (predict(fit.x, fringe), dict(parameters=fit.x.tolist(), bounds=[low[:n], high[:n]]))
    if transferred is not None:
        results["Cross fit transferred"] = (predict(np.asarray(transferred), True), dict(parameters=transferred))
    return results


def optical_model(batch, train):
    # Calibrate shared optics on the X-facing traces near focus at 540/560 nm.
    # Gold phase uses the provisional 150 nm Au / 280 nm SiO2 specimen.
    optical = load(FIT_FILE)
    pupil = optical["parameters"]
    output = {}
    ratio = np.array([row["ratio"] for row in batch])[:, None]
    observed = np.array([row["observed"] for row in batch])
    groups = {}
    for i, row in enumerate(batch):
        groups.setdefault(row["band_nm"], []).append(i)
    for variant, prior in (("Frozen pupil", pupil),
                            ("Symmetric pupil", pupil | {k: 0. for k in ("source_x","source_y","coma_x","coma_y","astig_0","astig_45")}),
                            ("Smaller pupil", pupil | {"na": .52, "filtered_fill": .52})):
        nodes, weights = np.polynomial.legendre.leggauss(3)
        terms = []
        for nm, ids in groups.items():
            height, zidx = np.unique([batch[i]["defocus_um"] for i in ids], return_inverse=True)
            normal, eidx = np.unique([batch[i]["normal"] for i in ids], axis=0, return_inverse=True)
            for point, weight in zip(nm/1000+nodes*.01, weights/2, strict=True):
                a,b = optical_terms(prior, float(point), None, height, -X, optical["matrix"], -normal)
                bare, gold = gold_cross_pair(float(point), .150, .280)
                terms.append((ids, float(point), weight, a[zidx,eidx], b[zidx,eidx], np.angle(gold/bare)))

        def replay(p):
            result = np.zeros_like(observed)
            for ids, wave, weight, a, b, stack_phase in terms:
                delta = np.sqrt(ratio[ids])*np.exp(1j*(stack_phase+2*np.pi*p[0]/wave))-1
                result[ids] += weight*(2*np.real(a*delta)+b*abs(delta)**2)
            shift = float(p[1])
            return np.array([np.interp(X-shift, X, row) for row in result])

        trials = [least_squares(lambda p: (replay(p)-observed)[train][:, FIT_X].ravel(), [opd,0.],
                                bounds=([-.3,-4.],[.3,4.]), loss="soft_l1", f_scale=.04)
                  for opd in (-.2, 0., .2)]
        best = min(trials, key=lambda v: v.cost)
        output[variant] = (replay(best.x), dict(opd_um=best.x[0], contour_offset_px=best.x[1],
                                              bounds=dict(opd_um=[-.3,.3],contour_px=[-4,4]), pupil=prior))
    return output


def run(history, cache, out):
    raw, rejected = datasets(history, cache)
    rows, curves, fitted = [], [], {}
    families = ("filtered cross", "broadband cross", "broadband WSe2 terrace")
    for family in families:
        batch = [r for r in raw if r["family"] == family]
        if not batch:
            continue
        subsets = np.array([split(r) for r in batch])
        train = subsets == "training"
        if not train.any():
            raise ValueError(f"No training traces for {family}")
        transferred = fitted.get("broadband cross/Shared empirical fringe", {}).get("parameters")
        models = empirical_model(batch, train, transferred if family=="broadband WSe2 terrace" else None)
        if family == "filtered cross":
            models.update(optical_model(batch, train))
        for name,(prediction,params) in models.items():
            fitted[f"{family}/{name}"] = params
            for i,(r,p) in enumerate(zip(batch,prediction,strict=True)):
                y = r["observed"]
                metric, expected = metrics(X, y*100), metrics(X,p*100)
                record = {k:v for k,v in r.items() if k not in ("observed","normal")}
                record.update(model=name, split=subsets[i], rms_pp=float(100*np.sqrt(np.mean((p-y)[FIT_X]**2))))
                for key in ("excursion_pp", "overshoot_x_px", "undershoot_x_px", "overshoot_fwhm_px",
                            "undershoot_fwhm_px", "amplitude_asymmetry", "plateau_step_pp"):
                    a,b = metric.get(key),expected.get(key)
                    record.update({f"observed_{key}":a, f"predicted_{key}":b,
                                   f"residual_{key}":b-a if a is not None and b is not None else None})
                rows.append(record)
                if r["orientation"] == "Y-facing" and abs(r["defocus_um"]) < .2:
                    curves.append(record | {"measured_profile_pp":(y*100).tolist(), "predicted_profile_pp":(p*100).tolist()})
    write_rows(out/"fringe-transfer.csv", rows)
    write_rows(out/"fringe-examples.csv", curves)
    write_json(out/"fringe-fit.json", dict(parameters=fitted, rejected=rejected, x_camera_px=X.tolist(),
               provenance="Filtered cross uses historical camera output. Broadband uses no representative wavelength model."))
    fig,axes = pyplot().subplots(2,3,figsize=(15,7.3),layout="constrained")
    for ax,family in zip(axes[0],families,strict=True):
        selection = [r for r in rows if r["family"]==family]
        groups = list(dict.fromkeys(r["split"] for r in selection if r["split"]!="training"))
        methods = list(dict.fromkeys(r["model"] for r in selection))
        for method in methods:
            for i, group in enumerate(groups):
                score = np.median([r["rms_pp"] for r in selection if r["split"]==group and r["model"]==method])
                ax.scatter(i,score,label=method if i==0 else None,color=f"C{methods.index(method)}")
        ax.set(title=family, xticks=range(len(groups)), xticklabels=[g.replace(" holdout","") for g in groups],
               ylabel="Median conditional edge RMS (pp)")
        ax.tick_params(axis="x", labelrotation=19)
        ax.legend(frameon=False,fontsize=8)
    examples = (("filtered cross", lambda r: r["band_nm"]==600, "Held 600 nm"),
                ("broadband cross", lambda r: "rotated" in r["visit"], "Held 45° cross"),
                ("broadband WSe2 terrace", lambda r: r["iris_mm"]==2.4 and r["edge"]=="P3", "Held 2.4 mm terrace"))
    for ax, (family, keep, title) in zip(axes[1], examples, strict=True):
        matching = [r for r in curves if r["family"]==family and keep(r)]
        if not matching:
            ax.set_axis_off()
            continue
        ref = min(matching,key=lambda r:abs(r["defocus_um"]))
        selected = [r for r in matching if (r["visit"],r["edge"],r["defocus_um"]) ==
                    (ref["visit"],ref["edge"],ref["defocus_um"])]
        ax.scatter(X,ref["measured_profile_pp"],c="#242424",s=13,label="Measured")
        for r in selected:
            if r["model"] in ("Gaussian step","Shared empirical fringe","Smaller pupil","Cross fit transferred"):
                ax.plot(X,r["predicted_profile_pp"],label=r["model"],linewidth=1.2)
        ax.set(xlim=(-17,17),xlabel="Distance toward covered side (px)",ylabel="Local contrast (%)",title=title)
        ax.legend(frameon=False,fontsize=7)
    fig.savefig(out/"fringe-transfer.png",dpi=150)
    pyplot().close(fig)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--cache",type=Path,default=Path("results/offline-optics-followup/inputs"))
    args = parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    run(args.history,args.cache,args.output)
