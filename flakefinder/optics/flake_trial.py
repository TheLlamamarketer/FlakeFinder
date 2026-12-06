"""Transfer an approximate operator-labeled WSe₂ terrace boundary from 50× to 100×."""

import argparse
import csv
import importlib.util
import json
from pathlib import Path

import cv2
import numpy as np

from flakefinder.imaging.images import read_image
from flakefinder.optics.diffraction import Pupil,disk_source,monochrome,reflection_map
from flakefinder.optics.edge_profiles import Edge,sample
from flakefinder.optics.fresnel import reflection
from flakefinder.optics.prepare import write_rows


# Hand-drawn outline of the A (1L) and B (2L) left-tip regions in the
# registered 20x contrast panel. Only the shared boundary is evaluated.
# The panel placement maps to the native 20x crop, before any 50x/100x fitting.
PANEL_ORIGIN = np.array([6,94])
PANEL_SCALE = np.array([461/513,395/440])
PANEL_CROP_ORIGIN = np.array([30,40])
TERRACES = (
    [[88,400],[118,392],[156,392],[218,401],[236,413],[143,460],[113,442],[99,417]],
    [[143,460],[236,413],[236,448],[224,465],[186,478],[161,471]],
)


def extract_geometry(matrix, original):
    shapes = [(np.asarray(points)-PANEL_ORIGIN)*PANEL_SCALE+PANEL_CROP_ORIGIN for points in TERRACES]
    projected = [p@matrix[:,:2].T+matrix[:,2] for p in shapes]
    points = np.concatenate(projected)
    left,top = np.maximum(0,np.floor(points.min(axis=0)-26).astype(int))
    right,bottom = np.minimum(original.shape[1::-1],np.ceil(points.max(axis=0)+26).astype(int))
    labels = np.zeros((bottom-top,right-left),np.uint8)
    for i,polygon in enumerate(projected,start=1):
        cv2.fillPoly(labels,[np.rint(polygon-[left,top]).astype(np.int32)],i)
    a,b = projected[0][4:6]-[left,top]
    tangent = (b-a)/np.linalg.norm(b-a)
    normal = np.array([-tangent[1],tangent[0]])
    center = (a+b)/2
    test = np.rint(center+4*normal).astype(int)
    if labels[test[1],test[0]] != 2:
        normal *= -1
    return original[top:bottom,left:right],labels,Edge("A_to_B",tuple(center),tuple(tangent),
                                                      tuple(normal),float(np.linalg.norm(b-a)*.22))


def main(argv=None):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("material_reference",type=Path)
    p.add_argument("fit",type=Path)
    p.add_argument("output",type=Path)
    args = p.parse_args(argv)
    args.output.mkdir(parents=True,exist_ok=False)
    spec = importlib.util.spec_from_file_location("material_reference",args.material_reference/"model_wse2_reflectance.py")
    reference = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reference)
    archive = args.material_reference/"contrast-by-objective"
    registration = json.loads((archive/"sources-and-registration.json").read_text())
    with (archive/"filter-matched-terrace-contrast.csv").open(newline="",encoding="utf-8") as file:
        measurements = list(csv.DictReader(file))
    fit = json.loads(args.fit.read_text(encoding="utf-8"))["shared"]
    wavelength = .440
    _,n1,k1,n2,k2 = reference.WSE2[0]
    oxide,si = reference.silica(440),complex(*reference.SILICON[0])
    fig,axes = plt.subplots(2,3,figsize=(11,6),layout="constrained")
    data = {}
    rows = []
    for i,(objective,nominal,reference_set) in enumerate(((50,.60,"50x-balanced-burst"),(100,.90,"100x-wb100-burst"))):
        selected = [r for r in measurements if r["objective"]==str(objective) and r["nominal_wavelength_nm"]=="440"
                    and r["channel"]=="B" and r["region"] in ("A","B") and r["frame"]=="rgb_1.png"
                    and r["contrast_pct"] and float(r["saturation_fraction"])<.01]
        a = next(r for r in selected if r["region"]=="A")
        b = next(r for r in selected if r["region"]=="B" and r["source"]==a["source"])
        transform = np.array(next(r["canonical_to_image"] for r in registration if r["dataset"]==reference_set))
        transform[:,2] += [float(a["shift_x_px"]),float(a["shift_y_px"])]
        raw,labels,edge = extract_geometry(transform,read_image(Path(a["source"])))
        # 20x sampling from the stage calibration, then the measured image-to-image scale.
        pitch = .241/np.sqrt(abs(np.linalg.det(transform[:,:2])))
        na = nominal*fit["na_scale"]
        source = disk_source(na*fit["illumination_fill"])
        pupil = Pupil(na)
        high = np.repeat(np.repeat(labels,2,axis=0),2,axis=1)
        models = [[1,oxide,si],[1,complex(n1,k1),oxide,si],[1,complex(n2,k2),oxide,si]]
        thickness = [[.090],[.000649,.090],[.001298,.090]]
        intensity = np.zeros(labels.shape)
        baseline = 0.
        for pol in ("s","p"):
            def at_angle(qx,qy):
                amplitudes = [reflection(wavelength,model,depth,transverse_na=np.hypot(qx,qy),polarization=pol)
                              for model,depth in zip(models,thickness,strict=True)]
                return reflection_map(high,amplitudes)

            intensity += monochrome(at_angle,pitch/2,wavelength,0.,pupil,source,samples_per_pixel=2)
            baseline += sum(w*abs(reflection(wavelength,models[0],thickness[0],transverse_na=np.hypot(qx,qy),
                                             polarization=pol))**2 for qx,qy,w in source)
        prediction = 100*(intensity/baseline-1)
        measured = 100*(raw[...,2]/float(a["substrate_dn"])-1)
        distance = np.linspace(-2.2,2.2,121)
        observed_profile,_ = sample(measured[...,None],edge,distance/pitch)
        predicted_profile,_ = sample(prediction[...,None],edge,distance/pitch)
        data.update({f"{objective}_labels":labels,f"{objective}_raw_rgb":raw,
                     f"{objective}_measured_pct":measured,f"{objective}_predicted_pct":prediction,
                     f"{objective}_distance_um":distance,f"{objective}_measured_profile":observed_profile[:,0],
                     f"{objective}_predicted_profile":predicted_profile[:,0]})
        for j,r in enumerate((a,b),start=1):
            interior = cv2.erode((labels==j).astype(np.uint8),np.ones((7,7),np.uint8)).astype(bool)
            rows.append(dict(objective=objective,wavelength_nm=440,region=r["region"],layer=j,source=r["source"],
                             measured_interior_dn_contrast_pct=float(r["contrast_pct"]),
                             modeled_interior_reflectance_contrast_pct=float(np.median(prediction[interior])),
                             profile_rmse_pp=float(np.sqrt(np.mean((observed_profile-predicted_profile)**2))),
                             magnification_pitch_um=pitch,model_defocus_um=0.,model_na=na))
        limit = max(10,float(np.quantile(np.abs(np.r_[measured.ravel(),prediction.ravel()]),.97)))
        for ax,image,title in zip(axes[i,:2],(measured,prediction),("Measured camera contrast","Modeled reflectance contrast"),strict=True):
            view = ax.imshow(image,cmap="coolwarm",vmin=-limit,vmax=limit)
            ax.contour(labels,levels=[.5,1.5],colors="0.35",linewidths=.55)
            ax.set(xticks=[],yticks=[],title=title)
            fig.colorbar(view,ax=ax,shrink=.7,label="%")
        axes[i,0].set_ylabel(f"{objective}× · 440 nm")
        axes[i,2].plot(distance,observed_profile,label="Measured")
        axes[i,2].plot(distance,predicted_profile,label="Model")
        axes[i,2].set(xlabel="Distance from A/B boundary (µm)",ylabel="Contrast (%)")
        axes[i,2].legend()
    write_rows(args.output/"flake-edge-and-interiors.csv",rows)
    np.savez_compressed(args.output/"flake-edge-and-interiors.npz",**data)
    fig.savefig(args.output/"flake-edge-transfer.png",dpi=160)
    plt.close(fig)


if __name__ == "__main__":
    main()
