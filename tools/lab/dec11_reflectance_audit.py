"""Replay the fixed-stack optical audit and camera controls, without fitting diffraction."""

import argparse
import csv
import hashlib
import json
import re
from pathlib import Path

from flakefinder.history import history_path

import numpy as np

from flakefinder.analysis.optical_research import recorded_image
from flakefinder.analysis.report import pyplot
from flakefinder.hardware.camera import processing_codes, white_balance_codes
from flakefinder.imaging.images import read_image, write_json
from flakefinder.optics.diffraction import disk_source
from flakefinder.optics.edge_profiles import cross_edges, sample
from flakefinder.optics.fresnel import gold_cross_pair, optical_constants, oxide_stack, tabulated_index
from flakefinder.optics.prepare import write_rows
from flakefinder.optics.research_calibration import recorded_filters
from flakefinder.workflows.research_mount import manual_surface


SPECIMEN = Path("flakefinder/calibration/assets/research-gold-cross-specimen.json")
WSE = Path("data/wse2/sample.json")
ANGLE_CASES = ("normal", "2mm disk proxy")
PASSBANDS = ("rectangular", "super-Gaussian n=2", "super-Gaussian n=4", "super-Gaussian n=8")


def read(path):
    return json.loads(path.read_bytes())


def table_file(path):
    line = re.compile(r"^\s+([0-9.eE+-]+)\s+([0-9.eE+-]+)\s+([0-9.eE+-]+)\s*$")
    values = np.asarray([tuple(map(float, m.groups())) for row in path.read_text(encoding="utf-8").splitlines()
                         if (m := line.match(row))])
    if values.ndim!=2 or len(values)<3 or not np.all(np.diff(values[:,0])>0):
        raise ValueError(f"{path} lacks an increasing n,k table")
    return values


def reflectance(pair, wavelength, source_na):
    """Unpolarized intensities for each material. Radial quadrature suffices for planar isotropic layers."""
    result = np.zeros(2)
    for qx,qy,weight in disk_source(source_na,radial=4,azimuth=1):
        radius = np.hypot(qx,qy)
        for pol in ("s","p"):
            result += .5*weight*abs(np.asarray(pair(wavelength,radius,pol)))**2
    return result


def extract_filtered(history):
    failures = []
    measured = recorded_filters(history,all_visits=True,failures=failures)
    rows = []
    for visit in measured:
        band,number = visit.name.split("/")
        folder = history_path(history, "2026-11-30/filter-cross50")/band/number/"stack"
        journal = read(folder/"stack.json")
        focus = journal["focus"]["log_energy"]
        frames = [f for f in journal["frames"] if focus[f["direction"]]["accepted"]]
        frame = min(frames,key=lambda f:abs(f["z_um"]-focus[f["direction"]]["z_um"]))
        native = read_image(recorded_image(folder,frame))
        c = "RGB".index(visit.channel)
        geometry = cross_edges(native,channel=c)
        values = np.asarray([sample(native[...,c:c+1],e,np.arange(-25.,26.),point_clipping=True)[0][:,0]
                             for e in geometry])
        sensor_substrate = float(np.median(values[:,-8:]))
        sensor_film = float(np.median(values[:,:8]))
        observed = float(np.nanmedian(visit.ratio))
        meta = frame["metadata"]
        rows.append(dict(visit=visit.name,channel=visit.channel,wavelength_nm=visit.wave*1000,
                         observed_ratio=observed,near_focus_substrate_dn=sensor_substrate,
                         near_focus_gold_dn=sensor_film,near_focus_max_dn=int(native[...,c].max()),
                         scene=processing_codes(meta)["scene"],wb=list(white_balance_codes(meta)),
                         gain_code=meta.get("gain"),exposure_us=meta.get("exposure_us"),
                         native_ceiling_fraction=float((native[...,c]==255).mean())))
    return dict(visits=rows, failures=failures)


def filter_quadrature(center, shape, spec):
    """Return wavelengths in nm and power weights for a filter in air."""
    if shape == "measured":
        waves = np.asarray(spec["wavelength_nm"], float)
        transmission = np.asarray(spec["transmission"], float)
        if (waves.ndim != 1 or len(waves) < 2 or waves.shape != transmission.shape
                or not np.isfinite(waves).all() or not np.isfinite(transmission).all()
                or np.any(np.diff(waves) <= 0) or np.any(waves <= 0)
                or np.any((transmission < 0) | (transmission > 1))):
            raise ValueError("Measured filters require increasing wavelength_nm and transmission fractions")
        grid = np.unique(np.r_[waves, np.linspace(waves[0], waves[-1], int(np.ceil((waves[-1]-waves[0])*4))+1)])
        transmission = np.interp(grid, waves, transmission)
    else:
        half_span = 10 if shape == "rectangular" else 60
        grid = center + np.linspace(-half_span, half_span, 8*half_span+1)
        if shape == "rectangular":
            transmission = np.ones_like(grid)
        else:
            order = int(shape.rsplit("=", 1)[1])
            transmission = np.exp(-np.log(2)*(abs(grid-center)/10)**order)

    angles = np.asarray(spec.get("angle_deg", [0]), float)
    powers = np.asarray(spec.get("angle_weights", [1]), float)
    if (angles.ndim != 1 or angles.shape != powers.shape or not np.isfinite(np.r_[angles,powers]).all()
            or np.any(abs(angles) >= 90) or np.any(powers < 0) or powers.sum() <= 0):
        raise ValueError("Specify filter incidence angles and matching nonnegative ray powers")
    scale = np.ones_like(angles)
    if np.any(angles):
        index = float(spec.get("effective_index", 0))
        if not np.isfinite(index) or index <= 1:
            raise ValueError("Off-axis filter shifts require a supplied effective coating index")
        scale = np.sqrt(1-(np.sin(np.deg2rad(angles))/index)**2)
    delta = np.diff(grid)/2
    weights = transmission * (np.r_[delta,0]+np.r_[0,delta])
    quadrature = (powers[:,None]/powers.sum()*scale[:,None]*weights).ravel()
    if quadrature.sum() <= 0:
        raise ValueError("Filter transmits no power over its supplied wavelength span")
    return (scale[:,None]*grid).ravel(), quadrature


def gold_audit(history, out, record, filters=None):
    filters = filters or {}
    oxide = record["oxide_um"]
    low,high = record["gold_um_range"]
    optics = record["optics"]
    na = optics["objective_na"]*optics["historical_filter_source_fill_proxy"]
    candidates = (low,(low+high)/2,high)
    tables = optical_constants()
    lower_nm = int(np.ceil(1000*max(tables[k][0,0] for k in ("si","au_johnson"))))
    upper_nm = int(np.floor(1000*min(tables[k][-1,0] for k in ("si","au_johnson"))))
    wavelengths = np.arange(lower_nm,upper_nm+1)/1000
    rows = []
    spectra = {}
    for d in candidates:
        def pair(w, a, p):
            return gold_cross_pair(w,d,oxide,transverse_na=a,polarization=p)
        for angle,fill in zip(ANGLE_CASES,(0,na),strict=True):
            spectra[d, angle] = [reflectance(pair,w,fill) for w in wavelengths]
            for w,(substrate,gold) in zip(wavelengths,spectra[d,angle],strict=True):
                rows.append(dict(wavelength_nm=1000*w, au_nm=1000*d, oxide_nm=1000*oxide,
                                 angular_case=angle, substrate_reflectance=substrate,
                                 gold_reflectance=gold, ratio=gold/substrate))
    write_rows(out/"gold-spectral-reflectance.csv",rows)
    input_file = history/"gold-filtered-inputs.json"
    measurements = read(input_file) if input_file.is_file() else extract_filtered(history)
    write_json(out/"gold-filtered-inputs.json",measurements)
    write_json(out/"gold-unscored-filtered-visits.json",measurements["failures"])
    measured = measurements["visits"]
    comparisons = []
    sensitivity = []
    for center, channel in sorted({(v["wavelength_nm"],v["channel"]) for v in measured}):
        spec = filters.get(f"{center:g}-nm", {})
        shapes = (*PASSBANDS, "measured") if "wavelength_nm" in spec else PASSBANDS
        for shape in shapes:
            grid, weight = filter_quadrature(center, shape, spec)
            # Ignore only numerically negligible synthetic tails outside the optical tables.
            supported = (grid >= wavelengths[0]*1000) & (grid <= wavelengths[-1]*1000)
            omitted = weight[~supported].sum()/weight.sum()
            if omitted > 1e-10 or (shape == "measured" and omitted > 0):
                raise ValueError(f"{center:g} nm {shape} has transmission outside the optical tables")
            for (d, angle), spectrum in spectra.items():
                substrate, gold = [np.average(np.interp(grid[supported], wavelengths*1000, y),
                                              weights=weight[supported]) for y in np.asarray(spectrum).T]
                sensitivity.append(dict(wavelength_nm=center,channel=channel,shape=shape,angular_case=angle,
                    au_nm=d*1000,filter_angle_deg=spec.get("angle_deg",[0]),effective_index=spec.get("effective_index"),
                    effective_wavelength_nm=np.average(grid[supported],weights=weight[supported]),
                    substrate_reflectance=substrate,gold_reflectance=gold,predicted_ratio=gold/substrate,
                    filter_source=spec.get("source") if shape=="measured" else None))
    write_rows(out/"gold-filter-passband-sensitivity.csv",sensitivity)
    for visit in measured:
        sensor_substrate = visit["near_focus_substrate_dn"]
        sensor_film = visit["near_focus_gold_dn"]
        observed = visit["observed_ratio"]
        primary = "measured" if "wavelength_nm" in filters.get(f"{visit['wavelength_nm']:g}-nm", {}) else "rectangular"
        for row in sensitivity:
            if row["wavelength_nm"] != visit["wavelength_nm"] or row["shape"] != primary:
                continue
            ratio = row["predicted_ratio"]
            camera_ratio = min(255,ratio*sensor_substrate)/sensor_substrate
            comparisons.append(dict(visit | row,near_focus_plateau_ratio=sensor_film/sensor_substrate,
                    residual=ratio-observed,camera_ceiling_ratio=camera_ratio,
                    required_black_dn=sensor_substrate*(ratio-observed)/(ratio-1) if abs(ratio-1)>.05 else None,
                    required_power_exponent=np.log(observed)/np.log(ratio) if ratio>1 and observed>0 else None))
    write_rows(out/"gold-filtered-residuals.csv",comparisons)

    fig,axes = pyplot().subplots(3,1,figsize=(8,8),sharex=True,layout="constrained")
    for d in candidates:
        select = [r for r in rows if r["au_nm"]==1000*d and r["angular_case"]==ANGLE_CASES[1]]
        for i,k in enumerate(("substrate_reflectance","gold_reflectance","ratio")):
            if i==0 and d!=candidates[0]:
                continue
            axes[i].plot([r["wavelength_nm"] for r in select],[r[k] for r in select],
                         label="280 nm SiO₂/Si" if i==0 else f"{1000*d:g} nm Au")
    axes[2].scatter([v["wavelength_nm"] for v in measured],[v["observed_ratio"] for v in measured],label="Filtered camera DN ratios",
                    c="black",s=13,zorder=3)
    nominal = [r for r in comparisons if r["au_nm"]==1000*candidates[1] and r["angular_case"]==ANGLE_CASES[1]]
    axes[2].scatter([r["wavelength_nm"] for r in nominal],[r["predicted_ratio"] for r in nominal],
                    label="150 nm Au, integrated filter", marker="x", color="tab:red", s=24, zorder=4)
    for ax,title in zip(axes,("Absolute substrate reflectance","Absolute covered reflectance","Gold / substrate"),strict=True):
        ax.set_ylabel(title)
        ax.legend()
    axes[-1].set(xlabel="Wavelength (nm)",xlim=(397,850))
    fig.savefig(out/"gold-absolute-and-ratio.png",dpi=150)
    pyplot().close(fig)

def wse_audit(out, tables, record):
    oxide = read(WSE)["oxide_thickness_nm"]/1000
    optics = record["optics"]
    na = optics["objective_na"]*optics["broadband_source_fill_at_2mm"]
    constants = optical_constants()
    provenance = []
    for n in range(1,6):
        name = f"Gu-{n}L" if n>3 else f"Hsu-{n}L"
        path = tables/f"{name}.yml"
        if not path.is_file():
            raise FileNotFoundError(f"Supply the published table {path}")
        values = table_file(path)
        equal = np.array_equal(values,constants[f"wse2_{n}"]) if n<=3 else None
        if n<=3 and not equal:
            raise ValueError(f"Archived input differs from author-provided transcription {name}")
        provenance.append(dict(layer=n, table=name, field="tabulated wavelength in um, n, k",
                               sha256=hashlib.sha256(path.read_bytes()).hexdigest(), archive_exact_match=equal,
                               publication="Hsu et al. AOM 2019" if n<=3 else "Gu et al. Nanoscale 2019",
                               applicability="exfoliated literature specimens" if n<=3 else
                               "sapphire-grown film comparator, not verified for the exfoliated field"))
        constants[f"wse2_{n}"] = values
    write_json(out/"wse2-table-provenance.json",provenance)
    waves = np.linspace(.397,.850,907)
    rows, limits = [], []
    # 280 nm is a counterfactual for the flake. It is the known gold-cross oxide.
    cases = [("nominal",oxide,.0007),("oxide 85 nm",.085,.0007),("oxide 95 nm",.095,.0007),
             ("thickness 0.6 nm/layer",oxide,.0006),("thickness 0.8 nm/layer",oxide,.0008),
             ("280 nm counterfactual",.280,.0007)]
    for case,d,t in cases:
        for n in range(1,6 if case=="nominal" else 3):
            def pair(w,a,p):
                substrate = oxide_stack(w,d,transverse_na=a,polarization=p)
                film = oxide_stack(w,d,[(tabulated_index(w,constants[f"wse2_{n}"]),n*t)],
                                   transverse_na=a,polarization=p)
                return substrate,film
            # Evaluate all knots as well as a uniform grid for the bound on each layer.
            tab = constants[f"wse2_{n}"][:,0]
            grid = np.unique(np.r_[waves,tab[(tab>=waves[0])&(tab<=waves[-1])]])
            predictions = np.asarray([reflectance(pair,w,na) for w in grid])
            contrast = 100*(predictions[:,1]/predictions[:,0]-1)
            limits.append(dict(case=case,layer=n,oxide_nm=d*1000,thickness_per_layer_nm=t*1000,
                               min_contrast_pct=contrast.min(),max_contrast_pct=contrast.max(),
                               max_at_nm=1000*grid[contrast.argmax()],
                               positive_wavelength_samples=int((contrast>0).sum())))
            rows.extend(dict(case=case,layer=n,wavelength_nm=1000*w,oxide_nm=1000*d,
                             layer_reflectance=b,substrate_reflectance=a,contrast_pct=c)
                        for w,(a,b),c in zip(grid,predictions,contrast,strict=True))
    write_rows(out/"wse2-spectral-reflectance.csv",rows)
    write_rows(out/"wse2-nonnegative-spectral-bounds.csv",limits)
    with (tables/"dec11-wse2-interior.csv").open(encoding="utf-8",newline="") as handle:
        measured = [r for r in csv.DictReader(handle) if float(r["aperture_mm"])==2 and r["layer"] in ("1","2")]
    comparisons = []
    for row in measured:
        n = int(row["layer"])
        upper = next(r["max_contrast_pct"] for r in limits if r["case"]=="nominal" and r["layer"]==n)
        for channel, observed in zip("RGB",json.loads(row["signed_contrast_pct"]),strict=True):
            comparisons.append(dict(layer=n,channel=channel,observed_contrast_pct=observed,
                                    model_upper_bound_pct=upper,observed_minus_model_upper_pp=observed-upper))
    write_rows(out/"wse2-measured-vs-spectral-bound.csv",comparisons)
    fig,axes = pyplot().subplots(2,1,figsize=(8,7),sharex=True,layout="constrained")
    for n in range(1,6):
        selected = [r for r in rows if r["case"]=="nominal" and r["layer"]==n]
        x = [r["wavelength_nm"] for r in selected]
        if n==1:
            axes[0].plot(x,[r["substrate_reflectance"] for r in selected],color=".25",label="0L substrate")
        label = f"{n}L " + ("Hsu" if n<=3 else "Gu comparator")
        for ax,k in zip(axes,("layer_reflectance","contrast_pct"),strict=True):
            ax.plot(x,[r[k] for r in selected],label=label,linestyle="--" if n>=4 else "-")
    axes[1].axhline(0,color=".6")
    axes[0].set_ylabel("Absolute reflectance")
    axes[1].set(xlabel="Wavelength (nm)",ylabel="Film − substrate / substrate (%)")
    for ax in axes:
        ax.legend(ncols=2)
    fig.savefig(out/"wse2-layer-spectra.png",dpi=150)
    pyplot().close(fig)


def camera_audit(history, out):
    root = history_path(history, "2026-12-04/flakefinder/dec04-candidate")
    data = read(root/"linear50-reference-focused-WB/response.json")
    dark = read(root/"linear-dark-154816-290875/matched-response.json")
    write_json(out/"nikon-dark-and-scene-controls.json",dark)
    baseline = {f["exposure_us"]:f for f in data["frames"] if f["label"]=="baseline"}
    rows = []
    for frame in data["frames"]:
        origin = baseline[frame["exposure_us"]]
        def summary(f,key):
            samples = [shot["regions"][key] for shot in f["samples"]]
            return np.mean([shot["mean"] for shot in samples],axis=0), np.max([shot["clipped"] for shot in samples],axis=0)
        ref,ref_clip = summary(origin,"oxide")
        now,now_clip = summary(frame,"oxide")
        factor = now/ref
        for layer in ("A","B","C"):
            before,bc = summary(origin,layer)
            observed,sc = summary(frame,layer)
            valid = np.maximum.reduce((ref_clip,now_clip,bc,sc))==0
            expected = before*factor
            meta = frame["samples"][0]["metadata"]
            rows.append(dict(condition=frame["label"],exposure_us=frame["exposure_us"],region=layer,
                 wb=white_balance_codes(meta),processing=processing_codes(meta),gain_code=meta["gain"],
                 oxide_factor=factor.tolist(),observed_dn=observed.tolist(),expected_diagonal_dn=expected.tolist(),
                 residual_dn=np.where(valid,observed-expected,np.nan).tolist(),
                 relative_contrast_pct=np.where(valid,100*(observed/now-1),np.nan).tolist(),
                 maximum_clip=np.maximum.reduce((ref_clip,now_clip,bc,sc)).tolist()))
    write_rows(out/"nikon-white-balance-controls.csv",rows)


def historical_surface(history, out):
    """Compare saved visual focus with native rim stacks before assigning a side bias."""
    root = history_path(history, "2026-11-27/chip-edge-focus")
    report = read(root/"edge_plane.json")
    rows = []
    for site in report["edges"]:
        rows.append(dict(site=site["site"],side=site["side"],manual_z_um=site["manual_z_um"],
                         fitted_z_um=site["z_um"],rim_minus_manual_um=-site["manual_minus_fit_um"],
                         direction_gap_um=site["direction_gap_um"],status="accepted"))
    for site in report["rejected"]:
        rows.append(dict(site=site["site"],side=site["site"].split("_")[0],status="rejected"))
    write_rows(out/"historical-rim-and-manual.csv",rows)
    pilot = history_path(history, "2026-12-07/chip-initialization/live-pilot-recovery")
    pilot_data = read(pilot/"surface-review.json")
    residuals = np.asarray(pilot_data["model"]["residuals_um"])
    right = []
    for point in pilot_data["sites"]:
        path = Path(point["stack"].replace("\\","/"))
        if point["role"]=="edge" and path.parts[1].startswith("S2-"):
            plane = pilot_data["model"]
            expected = np.r_[np.asarray(point["xy"])-plane["origin_xy"],1.] @ plane["coefficients"]
            residual = point["z"]-expected
            np.testing.assert_allclose(np.min(abs(residuals-residual)),0,atol=1e-10)
            right.append(dict(site=path.parts[1],residual_um=residual,image=path.with_name("best_sample.png")))
    write_rows(out/"dec07-right-focus-residuals.csv",[dict(site=r["site"],residual_um=r["residual_um"]) for r in right])
    fixture = dict(xy_bounds_mm=[[35,52],[17,33]], z_bounds_um=[600,660],
                   stage_rotation_deg=0, stage_rotation_unit_code=2)
    nov = read(root/"manual-outline-and-plane.json")
    sides = {site: side for side, sites in nov["groups"].items() for site in sites}
    points = [dict(xy_mm=p["edge_xy_mm"],z_um=p["pose_xyz"][2],
                   side=sides[int(Path(p["file"]).stem.split("_")[-1])]) for p in nov["edge_sites"]]
    perimeter = manual_surface(dict(**fixture,method="perimeter",points=points))["surface"]
    np.testing.assert_allclose(perimeter["coefficients"],nov["manual_plane_coefficients"],atol=1e-10)
    heldout = []
    for point in nov["independent_crosses"]:
        pred = np.r_[np.asarray(point["xy_mm"])-perimeter["origin_xy"],1.] @ perimeter["coefficients"]
        heldout.append(dict(xy_mm=point["xy_mm"],observed_um=point["z_um"],predicted_um=pred,
                            residual_um=point["z_um"]-pred))
    dec = read(history_path(history, "2026-12-02/flake-session-20261202/plane50.json"))
    anchor,*probes = dec["models"][dec["selected"]]["rows"]
    # Rotation and limits above serve the offline replay only. Anchor uncertainty does not change the fit.
    anchored = manual_surface(dict(**fixture,method="anchored",anchor=dict(**anchor,sigma_um=.05),
                                   points=probes))["surface"]
    np.testing.assert_allclose(anchored["coefficients"],dec["plane"]["coefficients"],atol=1e-10)
    write_json(out/"manual-scan-baseline-replay.json",dict(nov27=perimeter,nov27_heldout=heldout,
        nov27_heldout_rms_um=float(np.sqrt(np.mean([p["residual_um"]**2 for p in heldout]))),
        dec02=anchored,dec02_including_anchor_rms_um=anchored["rms_um"]*np.sqrt(3/4),
        dec02_independent_holdout=None))
    current = next(history_path(history, "2026-12-11/research/2026-12-11/mounts/cross-chip").glob(
        "*/edge/right_1_alt2-96831d/fine/best_sample.png")).parents[3]
    fig,axes = pyplot().subplots(2,3,figsize=(10,6),layout="constrained")
    images = [(root/"stacks/right_3/best_sample.png","Nov 27 right, accepted"),
              (root/"stacks/left_3/best_sample.png","Nov 27 left, accepted"),
              (current/"edge/right_1_alt2-96831d/fine/best_sample.png","Dec 11 right 1"),
              (current/"edge/right_2_alt-3a1f32/fine/best_sample.png","Dec 11 right 2")]
    images.extend((pilot/r["image"],f"Dec 7 right {r['residual_um']:+.2f} µm") for r in right)
    for ax,(path,title) in zip(axes.flat,images,strict=True):
        ax.imshow(read_image(path))
        ax.set_title(title)
        ax.axis("off")
    fig.savefig(out/"historical-rim-comparison.png",dpi=140)
    pyplot().close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--table-directory",type=Path,required=True)
    parser.add_argument("--filters",type=Path,help="Measured transmission and optional incidence geometry by filter band")
    args = parser.parse_args()
    if not args.output.is_dir():
        parser.error("Use an existing output directory")
    record = read(SPECIMEN)
    gold_audit(args.history,args.output,record,read(args.filters) if args.filters else None)
    wse_audit(args.output,args.table_directory,record)
    camera_audit(args.history,args.output)
    historical_surface(args.history,args.output)


if __name__=="__main__":
    main()
