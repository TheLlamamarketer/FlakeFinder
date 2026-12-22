"""Independent Abbe step experiment for the saved 50x gold and WSe2 stacks."""

import argparse
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
from scipy.interpolate import interp1d
from scipy.optimize import minimize_scalar
from scipy.special import ndtr

from flakefinder.analysis.report import pyplot
from flakefinder.imaging.images import write_json
from flakefinder.optics.prepare import write_rows
from flakefinder.optics.unified import Instrument, Specimen
from tools.lab.dec21_aperture_models import annotated_edges, average_records, inputs, profiles
from tools.lab.dec21_aperture_recheck import image_stack
from tools.lab.dec21_fringe_audit import metrics
from tools.lab.offline_fringe_transfer import X, extract
from tools.lab.terrace_edge_physics import (
    ROOT as PRIOR, REFERENCES, contour_case, diffraction_basis, group_by, load_edges,
    propagate, reference_instrument, rms,
)
from tools.lab.unified_evidence import read, read_csv
from tools.lab.unified_optics import matrix


OUT = Path("results/terrace-image-formation")
NEAR = abs(X) <= 14
PAIR_Z = np.array([.15, .30, .45, .60, .75, .90])


@dataclass(frozen=True)
class Optics:
    na: float = .52
    fill: float = .62
    iris_power: float = 1.
    chromatic: float = 0.
    spherical: float = 0.
    astig: tuple = (0., 0.)
    ellipse: float = 0.
    imbalance: tuple = (0., 0.)
    annular: float = 0.

    def source(self, iris, order):
        radial, azimuth = order
        t, w = np.polynomial.legendre.leggauss(radial)
        inner = self.annular**2
        radius = self.na*min(.985, self.fill*(iris/2)**self.iris_power)
        radius *= np.sqrt(inner+(1-inner)*(t+1)/2)
        angle = np.arange(azimuth)*2*np.pi/azimuth
        q = (radius[:,None,None]*np.stack((np.cos(angle),np.sin(angle)),axis=-1)).reshape(-1,2)
        weight = np.repeat(w/(2*azimuth), azimuth)
        if radius.max() > 0:
            weight *= 1+(q@self.imbalance)/radius.max()
        return q, weight


def abbe(wave, z, normals, iris, optics, *, camera, order=(3,16), period=48., sub=4, ramp_px=0.):
    """Propagate a unit step directly on a periodic physical-coordinate grid.

    The other jump is half a period away. The DC field is conjugated before
    averaging the bilinear and quadratic terms of |E0 + delta * E_step|^2.
    """
    normals = np.atleast_2d(normals)
    covectors = normals @ np.linalg.inv(camera)
    pitch = 1/np.linalg.norm(covectors,axis=1)
    directions = covectors*pitch[:,None]
    q, weights = optics.source(iris,order)
    q = q/wave
    dx = pitch.min()/sub
    n = 2**int(np.ceil(np.log2(period/dx)))
    step_x = (np.arange(n)-n/2+.5)*dx
    f = np.fft.fftfreq(n,dx)
    # Triangle bound for the shifted pupil, including transition-bin support.
    extent = optics.na*(1+abs(optics.ellipse))/wave+np.linalg.norm(q,axis=1).max()+2/(n*dx)
    keep = abs(f)<=extent
    pupil_f = q[None,:,None,:]+directions[:,None,None,:]*f[None,None,keep,None]
    positions = X[None,:,None]*pitch[:,None,None]
    offsets = (np.arange(6)+.5)/6-.5
    footprint = np.array(np.meshgrid(offsets,offsets)).reshape(2,-1)
    positions = positions+(directions@camera@footprint)[:,None,:]

    def pupil(freq):
        u,v = np.moveaxis(freq,-1,0)*wave/optics.na
        rho2 = u*u+v*v
        elliptical = np.sqrt((u/(1+optics.ellipse))**2+(v/(1-optics.ellipse))**2)
        # Average the discontinuous stop over one frequency bin.
        stop = np.clip(.5+(1-elliptical)/(wave/optics.na/(n*dx)),0,1)
        opd = (optics.spherical*(6*rho2**2-6*rho2+1)
               +optics.astig[0]*(u*u-v*v)+optics.astig[1]*2*u*v)
        kz = np.sqrt(np.maximum(0,1-optics.na**2*rho2))-1
        z_eff = np.asarray(z)-optics.chromatic*(wave-.540)
        return stop*np.exp((2j*np.pi/wave)*(opd+z_eff.reshape((-1,)+(1,)*opd.ndim)*kz))

    a,b = [],[]
    dc = pupil(q[:,None,:])
    norm = (abs(dc[...,0])**2)@weights
    for i, frequencies in enumerate(pupil_f):
        obj = np.clip(.5+step_x/(ramp_px*pitch[i]),0,1) if ramp_px else (step_x>0)
        spectrum = np.zeros((len(z),len(q),n),complex)
        spectrum[...,keep] = pupil(frequencies)*np.fft.fft(obj)[keep]
        field = np.fft.ifft(spectrum,axis=-1)
        a_grid = np.einsum("s,zsf->zf",weights,dc.conj()*field)/norm[:,None]
        b_grid = np.einsum("s,zsf->zf",weights,abs(field)**2)/norm[:,None]
        a.append([np.interp(positions[i],step_x,y).mean(axis=-1) for y in a_grid])
        b.append([np.interp(positions[i],step_x,y).mean(axis=-1) for y in b_grid])
    return np.swapaxes(a,0,1),np.swapaxes(b,0,1)


def tensor(wave,z,normals,iris,optics,**options):
    a,b = zip(*(abbe(w,z,normals,iris,optics,camera=matrix(50),**options) for w in wave),strict=True)
    return np.asarray(a),np.asarray(b)


def image(basis, wave, weights, ratio, opd=0., phase=0.):
    a,b = basis
    delta = np.sqrt(np.where(ratio>.05,ratio,1))[None]*np.exp(
        1j*(2*np.pi*opd/wave+phase)[:,None,None,None])-1
    return 100*np.einsum("wzexc,wc->zexc",2*np.real(a[...,None]*delta[...,None,:])
                        +b[...,None]*abs(delta[...,None,:])**2,weights,optimize=False)


def components(y):
    minus,plus = np.split(y,2,axis=0)
    return (plus+minus)/2,(plus-minus)/2


def fit_opd(loss):
    grid = np.linspace(-.12,.12,37)
    i = int(np.argmin([loss(q) for q in grid]))
    low,high = grid[max(0,i-1)],grid[min(i+1,len(grid)-1)]
    result = minimize_scalar(loss,method="bounded",bounds=(low,high),options={"xatol":1e-7})
    return float(result.x)


def numerical(out):
    rows = []
    norm = np.array([[.6,.8],[1.,0.]])
    z = np.array([-.65,0.,.65])
    wave = np.array([.5])
    weight = np.ones((1,1))
    ratio = np.full((3,2,1),1.08)
    for fill in (0.,.62):
        optics = Optics(fill=fill)
        basis = tensor(wave,z,norm,2.,optics,order=(10,80),period=96.,sub=8)
        ref = image(basis,wave,weight,ratio,.035)
        old = diffraction_basis(Instrument(.52,fill),2.,z,norm,wave)
        u = image(basis,wave,weight,np.ones_like(ratio))
        assert np.max(abs(u)) < 1e-10
        flipped = image(basis,wave,weight,ratio,-.035)[::-1]
        assert np.max(abs(ref-flipped)) < 1e-9
        for period,sub,order in ((16.,4,(2,8)),(48.,4,(2,8)),(48.,4,(3,16)),
                                 (48.,8,(6,40)),(96.,4,(10,80))):
            a = tensor(wave,z,norm,2.,optics,order=order,period=period,sub=sub)
            y = image(a,wave,weight,ratio,.035)
            rows.append(dict(fill=fill,period_um=period,subpixels=sub,radial=order[0],azimuth=order[1],
                             convergence_rms_pp=rms((y-ref)[:,:,NEAR]),
                             max_error_pp=float(np.max(abs(y-ref))),
                             near_focus_left=y[1,0,0,0],near_focus_right=y[1,0,-1,0]))
        y = propagate(old,ratio,wave,weight,opd=.035,phase=False)
        same_order = image(tensor(wave,z,norm,2.,optics,order=(2,8),period=16.),
                           wave,weight,ratio,.035)
        rows.append(dict(fill=fill,period_um="existing",convergence_rms_pp=rms((y-ref)[:,:,NEAR]),
                         max_error_pp=float(np.max(abs(y-ref))),matched_grid_rms_pp=rms((y-same_order)[:,:,NEAR]),
                         near_focus_left=y[1,0,0,0],near_focus_right=y[1,0,-1,0]))
    write_rows(out/"numerical.csv",rows)

def gold_controls(history, wave, weights, out, base):
    root = history/"2026-12-07/Camera and setup/optics/aperture-focus-curves"
    visits = []
    for name,iris in (("aperture-1.2mm",1.2),("aperture-2mm",2.),
                      ("aperture-1.6mm",1.6),("matched-exposure/aperture-2.4mm",2.4)):
        visits += extract(root/name,None,iris,1,"Linear gold",name)
    rotary = history/"2026-12-07/Studies/rotary-cross-live"
    angles = read_csv(rotary/"image-angles.csv")
    codes = read(Path("results/unified-optics/splits.json"))["gold_linear_new_orientation_codes"]
    for name in codes:
        folder = next((p for p in (rotary/name/"adaptive-followup",rotary/name)
                       if (p/"stack.json").is_file()),None)
        if folder:
            angle = (np.median([float(r["image_offset_deg"]) for r in angles if r["orientation"]==name])+45)%90-45
            visits += extract(folder,None,2.,1,"Linear gold","rotation "+name,float(angle))
    trains = [r for r in visits if r["iris_mm"] in (1.2,2.) and not r["visit"].startswith("rotation")
              and abs(r["defocus_um"])<=.48 and abs(r["ratio"]-1)>=.1]
    holds = [r for r in visits if abs(r["ratio"]-1)>=.1]
    gold = Specimen("gold",280)
    field = gold.fields(wave,0.,"s")
    phi = np.angle(field[:,1]/field[:,0])
    configs = {
        "reference":[base],
        "NA":[replace(base,na=v,fill=base.na*base.fill/v) for v in (.45,.62)],
        "fill":[replace(base,fill=v) for v in (.42,.82)],
        "iris law":[replace(base,iris_power=v) for v in (.65,1.35)],
        "off-axis source":[replace(base,imbalance=(.30,.15))],
        "annular source":[replace(base,annular=.5)],
        "elliptical pupil":[replace(base,ellipse=v) for v in (-.10,.10)],
        "spherical":[replace(base,spherical=v) for v in (-.07,-.035,.035,.07)],
        "astigmatism":[replace(base,astig=v) for v in ((-.035,0),(.035,0),(0,-.035),(0,.035))],
        "chromatic":[replace(base,chromatic=v) for v in (0.,2.4)],
    }
    groups = group_by(holds,lambda r:r["visit"])
    train_ids = {id(r) for r in trains}
    written, best, profile_rows = [],{},[]
    for name, candidates in configs.items():
        results = []
        for config in candidates:
            arrays = {}
            for visit,rows in groups.items():
                z,zi = np.unique([r["defocus_um"] for r in rows],return_inverse=True)
                ns,ni = np.unique(np.array([r["normal"] for r in rows]),axis=0,return_inverse=True)
                raw = tensor(wave,z,ns,rows[0]["iris_mm"],config,order=(2,8),period=24.)
                basis = tuple(a[:,zi,ni,:][:,:,None,:] for a in raw)
                ratio = np.array([r["ratio"] for r in rows])[:,None,None]
                y = 100*np.array([r["observed"] for r in rows])[:,None,:,None]
                arrays[visit] = basis,ratio,y,rows

            def predict(opd, item):
                basis,ratio,y,_ = item
                return image(basis,wave,weights,ratio,opd,phi),y

            train_arrays = []
            for basis,ratio,y,rows in arrays.values():
                k = [i for i,r in enumerate(rows) if id(r) in train_ids]
                if k:
                    train_arrays.append((tuple(a[:,k] for a in basis),ratio[k],y[k],None))

            def loss(opd):
                errors = []
                for item in train_arrays:
                    p,y = predict(opd,item)
                    errors.extend(((p-y)/(item[1][:,:,None,:]-1))[:,:,NEAR,:].ravel())
                return rms(errors)

            opd = fit_opd(loss)
            classes = {}
            for visit,item in arrays.items():
                p,y = predict(opd,item)
                for i,r in enumerate(item[-1]):
                    split = ("rotation" if visit.startswith("rotation") else "held aperture"
                             if r["iris_mm"] not in (1.2,2.) else "train" if id(r) in train_ids else "held Z")
                    classes.setdefault(split,[]).append(rms((p-y)[i,0,NEAR,0]/(r["ratio"]-1)))
                    if visit=="matched-exposure/aperture-2.4mm" and r["edge"]=="vertical_-1_-1" and abs(r["defocus_um"])<.4:
                        profile_rows.append(dict(hypothesis=name,parameters=str(config),z_um=r["defocus_um"],
                                                 observed_pp=y[i,0,:,0].tolist(),predicted_pp=p[i,0,:,0].tolist()))
            scores = {k:rms(v) for k,v in classes.items()}
            row = dict(hypothesis=name,opd_um=opd,**config.__dict__,**scores)
            written.append(row)
            results.append((scores["train"],config,row))
        _, selected, row = min(results,key=lambda r:r[0])
        row["selected_on_gold_train"] = True
        best[name] = selected
        print("Gold:",name,flush=True)
    write_rows(out/"gold-controls.csv",written)
    write_rows(out/"gold-profiles.csv",profile_rows)
    return best

def wavelength_profiles(out,optics,opd):
    rows = read_csv(PRIOR/"spectral-edge-traces.csv")
    profiles, scores = [],[]
    for (nm,edge,channel),data in group_by(rows,lambda r:(int(r["wavelength_nm"]),r["edge"],r["channel"])).items():
        if edge!="P2":
            continue
        wl = np.array([nm/1000])
        y = np.array([float(r["observed_pp"]) for r in data])
        source = read(PRIOR/"conditional-input.json")
        z = np.array([-.31,0.,.31])
        basis = tensor(wl,z,[source["normals"][edge]],2.4,optics)
        ratio = np.full((len(z),1,1),1+y[X>=19].mean()/100)
        hs = Specimen("wse2",90).fields(wl,0.,"s")
        phi = np.angle(hs[:,2]/hs[:,1])
        for name,value,phase in (("odd-calibrated OPD",opd,0.),("Hsu material phase",0.,phi)):
            pred = image(basis,wl,np.ones((1,1)),ratio,value,phase)[:,0,:,0]
            for i,zz in enumerate(z):
                profiles.append(dict(wavelength_nm=nm,channel=channel,model=name,z_um=zz,
                                     observed_pp=y.tolist(),predicted_pp=pred[i].tolist()))
                scores.append(dict(wavelength_nm=nm,channel=channel,model=name,z_um=zz,
                                   rms_pp=rms((pred[i]-y)[NEAR]),
                                   measured_excursion_pp=metrics(X,y)["excursion_pp"],
                                   predicted_excursion_pp=metrics(X,pred[i])["excursion_pp"]))
    write_rows(out/"spectral-profiles.csv",profiles)
    write_rows(out/"spectral-scores.csv",scores)
    fig,axes = pyplot().subplots(1,3,figsize=(11,3.8),sharey=True,layout="constrained")
    for ax,((nm,c),data) in zip(axes,group_by(profiles,lambda r:(r["wavelength_nm"],r["channel"])).items(),strict=True):
        ax.plot(X,data[0]["observed_pp"],"k",label="Measured")
        for model,color in (("odd-calibrated OPD","C0"),("Hsu material phase","C1")):
            selected = [r for r in data if r["model"]==model]
            draws = np.array([r["predicted_pp"] for r in selected])
            ax.fill_between(X,draws.min(axis=0),draws.max(axis=0),color=color,alpha=.16)
            ax.plot(X,draws[1],color=color,label=model)
        ax.set(xlim=(-17,17),title=f"{nm} nm · {c}",xlabel="Across edge (px)")
    axes[0].set_ylabel("Contrast to low side (%)")
    axes[0].legend(frameon=False,fontsize=8)
    fig.savefig(out/"narrowband.png",dpi=150)
    pyplot().close(fig)


def experimental(out,series,edges,outline,wave,weights,base,gold):
    groups = group_by(series,lambda r:r["visit"])
    visits = {r[0]["iris"]:r for r in groups.values()}
    training = visits[2.]
    normal = [e.normal_xy for e in edges]
    p2 = next(i for i,e in enumerate(edges) if e.name=="P2")
    fit_edges = ~np.isin([e.name for e in edges],["P3","P6"])
    k = len(PAIR_Z)
    z_pairs = np.r_[-PAIR_Z,PAIR_Z]
    y = interp1d([r["z"] for r in training],[r["observed"] for r in training],axis=0)(z_pairs)
    mask = np.isfinite(y[:k])&np.isfinite(y[k:])&fit_edges[None,:,None,None]&NEAR[None,None,:,None]
    obs_parts = components(y)
    ratio = np.broadcast_to(training[0]["ratio"],(2*k,len(edges),3))
    fits = {}
    parameters = {}
    all_configs = {"reference odd":base,"reference even":base,"reference full":base,
                   "Hsu fixed":base,"amplitude only":base,"constant radians":base,
                   **{f"gold {key}":config for key,config in gold.items() if config!=base},
                   "finite 1 px ramp":base,"finite 3 px ramp":base,
                   "red tail 10%":base,"red tail 25%":base}
    def grid(name):
        mass = .10 if name=="red tail 10%" else .25 if name=="red tail 25%" else 0
        if not mass:
            return wave,weights
        tail = np.arange(.63,.701,.01)
        ext = np.zeros((len(tail),3))
        ext[:,0] = mass/len(tail)
        scale = np.array([1-mass,1,1])
        return np.r_[wave,tail], np.vstack([weights*scale,ext])

    def phase_for(wl,name,opd):
        if name=="Hsu fixed":
            hs = Specimen("wse2",90).fields(wl,0.,"s")
            return np.angle(hs[:,2]/hs[:,1])
        return np.full(len(wl),2*np.pi*opd/.54) if name=="constant radians" else np.zeros(len(wl))

    def ramp_for(name):
        return 1 if name=="finite 1 px ramp" else 3 if name=="finite 3 px ramp" else 0

    cache = {}
    for name,config in all_configs.items():
        w,s = grid(name)
        key = (config,tuple(w),ramp_for(name))
        if key not in cache:
            cache[key] = tensor(w,z_pairs,normal,2.,config,ramp_px=ramp_for(name))
        basis = cache[key]

        def predict(opd):
            return components(image(basis,w,s,ratio,0. if name=="constant radians" else opd,phase_for(w,name,opd)))

        def loss(opd):
            pred = predict(opd)
            diffs = [(a-b)[mask] for a,b in zip(pred,obs_parts,strict=True)]
            if name=="reference even":
                return rms(diffs[0])
            return rms(np.concatenate(diffs)) if name=="reference full" else rms(diffs[1])

        opd = 0. if name in ("Hsu fixed","amplitude only") else fit_opd(loss)
        predictions = predict(opd)
        fits[name] = opd
        parameters[name] = dict(opd_um=opd, optics=config.__dict__,
                                train_even_rms_pp=rms((predictions[0]-obs_parts[0])[mask]),
                                train_odd_rms_pp=rms((predictions[1]-obs_parts[1])[mask]))
    write_json(out/"parameters.json",dict(models=parameters,train_edges=[e.name for i,e in enumerate(edges) if fit_edges[i]],
                                          paired_offsets_um=PAIR_Z.tolist(),pixel_to_stage_um=matrix(50).tolist(),
                                          gold_opd_fit_bounds_um=[-.12,.12],terrace_opd_fit_bounds_um=[-.12,.12],
                                          wave_um=wave.tolist(),weights=weights.tolist()))
    comparisons,individual,parity = [],[],[]
    highlighted = ("Gaussian","reference odd","reference even","reference full","Hsu fixed")
    center_comparison = {}
    for label,rows in groups.items():
        iris = rows[0]["iris"]
        if iris>2.4:
            continue
        z = np.array([r["z"] for r in rows])
        center = int(np.argmin(abs(z)))
        observed = np.array([r["observed"] for r in rows])
        rr = np.array([r["ratio"] for r in rows])
        has_pairs = len(rows)>1
        eval_z = np.r_[z,z_pairs] if has_pairs else z
        if has_pairs:
            observed_parts = components(interp1d(z,observed,axis=0)(z_pairs))
        gaussian = 100*(rr[:,:,None,:]-1)*ndtr(X[None,None,:,None]/.448292613)
        prediction = {"Gaussian":gaussian}
        part_baseline = parts = None
        if has_pairs:
            part_baseline = components(interp1d(z,gaussian,axis=0)(z_pairs))
        cache.clear()
        for name,config in all_configs.items():
            w,s = grid(name)
            key = (config,tuple(w),ramp_for(name))
            if key not in cache:
                cache[key] = tensor(w,eval_z,normal,iris,config,ramp_px=ramp_for(name))
            opd = fits[name]
            ratio_full = np.concatenate((rr,np.broadcast_to(rr[0],(2*k,len(edges),3)))) if has_pairs else rr
            values = image(cache[key],w,s,ratio_full,0. if name=="constant radians" else opd,phase_for(w,name,opd))
            prediction[name] = values[:len(z)]
            if has_pairs:
                parts = components(values[len(z):])
                for j,part in enumerate(("even","odd")):
                    diff = parts[j]-observed_parts[j]
                    p2_diff = diff[:,p2,NEAR,0]
                    parity.append(dict(visit=label,iris_mm=iris,model=name,component=part,
                                       p2_red_rms_pp=rms(p2_diff),
                                       all_rgb_rms_pp=rms(diff[:,:,NEAR,:][np.isfinite(diff[:,:,NEAR,:])]),
                                       p2_red_baseline_rms_pp=rms((part_baseline[j]-observed_parts[j])[:,p2,NEAR,0])))
                if iris==2.4 and name in highlighted:
                    center_comparison[name] = parts
        if iris==2.4:
            plot_parity(out,observed_parts,center_comparison,part_baseline,p2)
            plot_profiles(out,z,observed,prediction,p2,highlighted)
        for name,calc in prediction.items():
            delta = calc-observed
            for scope, sel in (("all",np.ones(len(edges),bool)),("held edges",~fit_edges)):
                error = delta[:,sel][:,:,NEAR,:]
                comparisons.append(dict(visit=label,iris_mm=iris,model=name,scope=scope,
                                        rms_pp=rms(error[np.isfinite(error)])))
            for iz,zz in enumerate(z):
                for i,e in enumerate(edges):
                    obs,sim = observed[iz,i,:,0],calc[iz,i,:,0]
                    if not np.isfinite(obs).all():
                        continue
                    individual.append(dict(visit=label,iris_mm=iris,edge=e.name,z_um=zz,nearest_focus=iz==center,
                                           model=name,rms_pp=rms((sim-obs)[NEAR]),
                                           **{"obs_"+k:v for k,v in metrics(X,obs).items()},
                                           **{"sim_"+k:v for k,v in metrics(X,np.round(sim,11)).items()}))
        print("Terrace:",label,flush=True)
    write_rows(out/"parity.csv",parity)
    write_rows(out/"transfer.csv",comparisons)
    write_rows(out/"fringes.csv",individual)
    geom = [r for r in read_csv(PRIOR/"fringe-geometry.csv") if r["edge"]=="P2"]
    _,_,quality = contour_case(edges[p2],outline)
    write_json(out/"edge-structure.json",dict(outline=quality, prior_finite_outline=geom,
               finite_ramps_px=[1,3],implied_camera_um_per_px=float(np.sqrt(abs(np.linalg.det(matrix(50)))))))
    return fits["reference odd"]


def plot_parity(out,observed,models,gauss,p2):
    fig,axes = pyplot().subplots(2,3,figsize=(11,6),sharex=True,layout="constrained")
    colors = {"reference odd":"C0","reference full":"C2","Hsu fixed":"C1"}
    traces = []
    for j,title in enumerate(("Even in defocus","Odd in defocus")):
        for i,k in enumerate((0,2,4)):
            ax = axes[j,i]
            measured = observed[j][k,p2,:,0]
            ax.plot(X,measured,"k",linewidth=2,label="Measured")
            ax.plot(X,gauss[j][k,p2,:,0],color=".55",label="Gaussian")
            for name,color in colors.items():
                p = models[name][j][k,p2,:,0]
                ax.plot(X,p,color=color,label=name)
                traces.append(dict(component=title,abs_z_um=PAIR_Z[k],model=name,
                                   measured_pp=measured.tolist(),predicted_pp=p.tolist()))
            ax.set(title=f"{title} · ±{PAIR_Z[k]:.2f} µm",xlim=(-16,16))
            if i==0:
                ax.set_ylabel("Contrast (pp)")
            if j==1:
                ax.set_xlabel("Across edge (px)")
    axes[0,0].legend(frameon=False,fontsize=7)
    fig.suptitle("P2 · 2.4 mm · measured defocus symmetry")
    fig.savefig(out/"defocus-parity.png",dpi=155)
    pyplot().close(fig)
    write_rows(out/"parity-profiles.csv",traces)


def plot_profiles(out,z,observed,models,p2,selected):
    fig,axes = pyplot().subplots(1,3,figsize=(11,3.8),layout="constrained",sharey=True)
    traces = []
    for ax,at in zip(axes,(-.5,0,.5),strict=True):
        i = np.argmin(abs(z-at))
        ax.plot(X,observed[i,p2,:,0],"k",linewidth=2,label="Measured")
        for j,name in enumerate(selected):
            p = models[name][i,p2,:,0]
            ax.plot(X,p,label=name,color=f"C{j}")
            traces.append(dict(z_um=z[i],model=name,
                               measured_pp=observed[i,p2,:,0].tolist(),predicted_pp=p.tolist()))
        subtitle = "Near focus" if at==0 else f"Axial offset {z[i]:+.2f} µm"
        ax.set(title=subtitle,xlim=(-17,17),xlabel="Across edge (px)")
    axes[0].set_ylabel("Red contrast to low side (%)")
    axes[0].legend(frameon=False,fontsize=7)
    fig.suptitle("P2 · 2.4 mm · fixed measured plateaus")
    fig.savefig(out/"p2-through-focus.png",dpi=150)
    pyplot().close(fig)
    write_rows(out/"p2-profiles.csv",traces)


def aperture_profiles(out,series,edges,wave,weights,base,opd):
    """Apply the measured blue spectral amplitude slope at fixed RGB plateaus."""
    p2 = next(i for i,e in enumerate(edges) if e.name=="P2")
    anchors = [r for r in read_csv(PRIOR/"spectral-edge-summary.csv") if r["edge"]=="P2" and r["channel"]=="B"]
    anchors.sort(key=lambda r:float(r["wavelength_nm"]))
    x = [float(r["wavelength_nm"])/1000 for r in anchors]
    v = [1+float(r["measured_plateau_step_pp"])/100 for r in anchors]
    shape = np.interp(wave,x,v)
    spectral_ratio = shape[:,None]/(shape@weights)[None,:]
    visits = [rows for rows in group_by(series,lambda r:r["visit"]).values() if rows[0]["iris"]<=2.4]
    fig,axes = pyplot().subplots(1,len(visits),figsize=(13,3.8),sharey=True,layout="constrained")
    data = []
    for ax,rows in zip(axes,visits,strict=True):
        row = min(rows,key=lambda r:abs(r["z"]))
        y = row["observed"][p2,:,0]
        ratio = row["ratio"][p2][None,None,:]
        basis = tensor(wave,[row["z"]],[edges[p2].normal_xy],row["iris"],base)
        step = image(basis,wave,weights,ratio,opd)[0,0,:,0]
        # Inside each source/wavelength term apply the amplitude ratio there.
        # Normalize the *power* weighted ratio to the measured camera plateau.
        delta = np.sqrt(ratio[None]*spectral_ratio[:,None,None,:])*np.exp(2j*np.pi*opd/wave)[:,None,None,None]-1
        a,b = basis
        varying = 100*np.einsum("wzexc,wc->zexc",2*np.real(a[...,None]*delta[...,None,:])
                                +b[...,None]*abs(delta[...,None,:])**2,weights)[0,0,:,0]
        ax.plot(X,y,"k",linewidth=2,label="Measured")
        ax.plot(X,step,color="C0",label="Constant intensity ratio")
        ax.plot(X,varying,color="C3",linestyle="--",label="460/500 nm ratio sensitivity")
        ax.set(title=f"{row['iris']:.1f} mm"+(" return" if row["visit"].startswith("03-aperture-1.2") else ""),
               xlim=(-15,15),xlabel="Across edge (px)")
        for name,p in (("constant",step),("spectral ratio",varying)):
            data.append(dict(iris_mm=row["iris"],visit=row["visit"],z_um=row["z"],model=name,
                             rms_pp=rms((p-y)[NEAR]),excursion_pp=metrics(X,p)["excursion_pp"],
                             measured_pp=y.tolist(),predicted_pp=p.tolist()))
    axes[0].set_ylabel("Red contrast to low side (%)")
    axes[0].legend(frameon=False,fontsize=7)
    fig.suptitle("P2 · near focus · aperture transfer")
    fig.savefig(out/"aperture-transfer.png",dpi=150)
    pyplot().close(fig)
    write_rows(out/"aperture-profiles.csv",data)


def channel_transfer(out,series,edges,wave,weights,base,shared):
    """Check whether pooling RGB discarded a phase indicated by red alone."""
    by_iris = group_by(series,lambda r:r["iris"])
    z = np.r_[-PAIR_Z,PAIR_Z]
    normal = [e.normal_xy for e in edges]
    held = np.isin([e.name for e in edges],["P3","P6"])
    training = by_iris[2.]
    observed = interp1d([r["z"] for r in training],[r["observed"] for r in training],axis=0)(z)
    truth = components(observed)[1]
    ratio = np.broadcast_to(training[0]["ratio"],(len(z),len(edges),3))
    basis = tensor(wave,z,normal,2.,base)
    results = []
    for c,channel in enumerate("RGB"):
        mask = np.isfinite(truth[...,c]) & ~held[None,:,None] & NEAR[None,None,:]
        w = weights[:,c:c+1]
        r = ratio[:,:,c:c+1]

        def loss(opd):
            p = components(image(basis,wave,w,r,opd))[1][...,0]
            return rms((p-truth[...,c])[mask])

        separate = fit_opd(loss)
        target = by_iris[2.4]
        near = min(target,key=lambda r:abs(r["z"]))
        observed = interp1d([r["z"] for r in target],[r["observed"] for r in target],axis=0)(z)
        using = tensor(wave,np.r_[z,near["z"]],normal,2.4,base)
        target_ratio = np.broadcast_to(near["ratio"][:,c:c+1],(len(z)+1,len(edges),1))
        p2 = next(i for i,e in enumerate(edges) if e.name=="P2")
        y = near["observed"][p2,:,c]
        for key,opd in (("shared RGB",shared),("own channel",separate)):
            result = image(using,wave,w,target_ratio,opd)
            a,b = components(result[:-1])
            a_obs,b_obs = components(observed)
            calc = result[-1,p2,:,0]
            results.append(dict(channel=channel,fit=key,opd_um=opd,training_odd_rms_pp=loss(opd),
                                p2_even_rms_pp=rms((a[:,p2,:,0]-a_obs[:,p2,:,c])[:,NEAR]),
                                p2_odd_rms_pp=rms((b[:,p2,:,0]-b_obs[:,p2,:,c])[:,NEAR]),
                                measured_excursion_pp=metrics(X,y)["excursion_pp"],
                                predicted_excursion_pp=metrics(X,calc)["excursion_pp"],
                                near_focus_rms_pp=rms((calc-y)[NEAR])))
    write_rows(out/"channel-transfer.csv",results)


def contour_transfer(out,series,edges,outline,wave,weights,base,opd):
    rows = [r for r in series if r["iris"]==2.4]
    z = np.array([r["z"] for r in rows])
    basis = tensor(wave,z,[e.normal_xy for e in edges],2.4,base)
    ratio = np.array([r["ratio"] for r in rows])
    fields = Specimen("wse2",90).fields(wave,0.,"s")
    hsu = np.angle(fields[:,2]/fields[:,1])
    output = []
    near = int(np.argmin(abs(z)))
    gaussian = 100*(ratio[:,:,None,:]-1)*ndtr(X[None,None,:,None]/.448292613)
    panels = []
    for model,pred in (("Gaussian",gaussian),("odd OPD",image(basis,wave,weights,ratio,opd)),
                       ("Hsu phase",image(basis,wave,weights,ratio,0.,hsu))):
        for i,e in enumerate(edges):
            _,_,q = contour_case(e,outline)
            measured = np.array([r["observed"][i,:,0] for r in rows])
            for label,offset in (("manual",0.),("outline",q["outline_origin_px"])):
                p = np.array([np.interp(X-offset,X,y) for y in pred[:,i,:,0]])
                trace = metrics(X,p[near])
                output.append(dict(edge=e.name,model=model,geometry=label,offset_px=offset,
                                   stack_rms_pp=rms((p-measured)[:,NEAR]),
                                   near_rms_pp=rms((p-measured)[near,NEAR]),**trace))
                if e.name=="P2":
                    panels.append((model,label,p))
    write_rows(out/"contour-transfer.csv",output)
    fig,axes = pyplot().subplots(1,3,figsize=(11,3.8),sharey=True,layout="constrained")
    p2 = next(i for i,e in enumerate(edges) if e.name=="P2")
    for target,ax in zip((-.5,0.,.5),axes,strict=True):
        j = int(np.argmin(abs(z-target)))
        ax.plot(X,rows[j]["observed"][p2,:,0],"k",linewidth=2,label="Measured")
        for model,label,p in panels:
            if (model,label) in (("Gaussian","manual"),("Hsu phase","manual"),
                                 ("Hsu phase","outline"),("Gaussian","outline")):
                color = "C1" if model=="Hsu phase" else ".55"
                ax.plot(X,p[j],c=color,linestyle="-" if label=="outline" else "--",label=f"{model} · {label}")
        ax.set(title=f"Axial offset {z[j]:+.2f} µm",xlim=(-16,16),xlabel="Across manual edge (px)")
    axes[0].set_ylabel("Red contrast to low side (%)")
    axes[0].legend(frameon=False,fontsize=7)
    fig.suptitle("P2 · 2.4 mm · independent contour placement")
    fig.savefig(out/"contour-transfer.png",dpi=150)
    pyplot().close(fig)


def along_edge(history,out):
    """Check whether the even lobe survives across separate portions of P2."""
    records = inputs(history,include_clipped=True,full_stacks=True)
    work = Path(".local/terrace-edge-physics")
    work.mkdir(parents=True,exist_ok=True)
    average_records(records,work)
    edges,_ = annotated_edges(REFERENCES)
    edge = next(e for e in edges if e.name=="P2")
    along = np.array([-10.,0.,10.])
    short = [replace(edge,center_xy=tuple(np.array(edge.center_xy)+v*np.array(edge.tangent_xy)),
                     half_length_px=4.) for v in along]
    rows = []
    for rec in records:
        if rec["iris"] not in (1.2,2.4,8.5):
            continue
        def replay(z):
            frames = [f for f in rec["frames"] if f.get("z_um",f.get("z_before_um"))==z]
            stack = image_stack(rec["folder"],frames,crop=rec["crop"])
            return profiles(stack.mean(axis=0),short,rec["registration"],(stack>=250).any(axis=0))[:,:,0]
        near = rec["selected_z"]
        profiles_by_z = {"near focus":replay(near)}
        if rec["iris"]==2.4:
            z = sorted({f["z_um"] for f in rec["frames"]})
            a,b = [min(z,key=lambda item:abs(item-near-offset)) for offset in (-.4,.4)]
            profiles_by_z["defocus average ±0.4 µm"] = (replay(a)+replay(b))/2
        for component,values in profiles_by_z.items():
            for offset,trace in zip(along,values,strict=True):
                result = metrics(X,trace)
                if result:
                    rows.append(dict(iris_mm=rec["iris"],visit=rec["name"],component=component,
                                     tangent_offset_px=offset,**result,trace_pp=trace.tolist()))
    write_rows(out/"p2-along-edge.csv",rows)


def newer_crosses(history,out,wave,weights,config):
    """Test Dec07 gold calibration on independent Dec11 Linear cross visits."""
    root = history/"2026-12-11/Studies/Objective and aperture campaign/aperture-cross/cross-aperture"
    selected = [r for r in read_csv(out/"gold-controls.csv") if r["selected_on_gold_train"]=="True"]
    opd = float(next(r for r in selected if r["hypothesis"]=="NA")["opd_um"])
    field = Specimen("gold",280).fields(wave,0.,"s")
    phi = np.angle(field[:,1]/field[:,0])
    output = []
    for iris,pattern,journal in ((1.2,"04-aperture-1.2-*","diffraction"),
                                 (2.,"02-aperture-2-*","reference"),
                                 (2.4,"03-aperture-2.4-*","diffraction")):
        path, = root.glob(pattern)
        try:
            data = extract(path/journal,None,iris,1,"Dec11 Linear gold",path.name)
        except ValueError as exc:
            output.append(dict(iris_mm=iris,visit=path.name,rejected=str(exc)))
            continue
        data = [r for r in data if abs(r["ratio"]-1)>=.1]
        if not data:
            output.append(dict(iris_mm=iris,visit=path.name,rejected="low plateau contrast"))
            continue
        z,zi = np.unique([r["defocus_um"] for r in data],return_inverse=True)
        normals,ni = np.unique([r["normal"] for r in data],axis=0,return_inverse=True)
        terms = tensor(wave,z,normals,iris,config,order=(2,8),period=24.)
        ratio = np.array([r["ratio"] for r in data])[:,None,None]
        calc = image(tuple(a[:,zi,ni,:][:,:,None,:] for a in terms),wave,weights,ratio,opd,phi)[:,0,:,0]
        for r,p in zip(data,calc,strict=True):
            y = r["observed"]*100
            gauss = 100*(r["ratio"]-1)*ndtr(X/2.)
            output.append(dict(iris_mm=iris,visit=path.name,edge=r["edge"],z_um=r["defocus_um"],
                               gold_opd_um=opd,shape_rms_pct_of_step=rms((p-y)[NEAR]/(r["ratio"]-1)),
                               gaussian_sigma_px=2.,gaussian_shape_rms_pct_of_step=rms((gauss-y)[NEAR]/(r["ratio"]-1)),
                               observed_pp=y.tolist(),predicted_pp=p.tolist()))
    write_rows(out/"dec11-cross-transfer.csv",output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history",type=Path,default=Path("../lab-data"))
    parser.add_argument("--output",type=Path,default=OUT)
    parser.add_argument("--reuse-gold",action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    numerical(args.output)
    radiometry = read(Path("results/unified-optics/radiometry.json"))
    wave = np.array(radiometry["effective_broadband_wavelength_um"])
    weights = np.array(radiometry["effective_weights"])
    weights /= weights.sum(axis=0)
    base = Optics(chromatic=reference_instrument().chromatic_um_per_um)
    if args.reuse_gold:
        from ast import literal_eval
        gold = {}
        for row in read_csv(args.output/"gold-controls.csv"):
            if row["selected_on_gold_train"]=="True":
                gold[row["hypothesis"]] = Optics(**{k:literal_eval(row[k]) for k in base.__dict__})
    else:
        green = weights[::3,1:2]
        gold = gold_controls(args.history,wave[::3],green/green.sum(),args.output,base)
    series,edges,outline = load_edges(args.history,args.output)
    opd = experimental(args.output,series,edges,outline,wave,weights,base,gold)
    wavelength_profiles(args.output,base,opd)
    aperture_profiles(args.output,series,edges,wave,weights,base,opd)
    channel_transfer(args.output,series,edges,wave,weights,base,opd)
    contour_transfer(args.output,series,edges,outline,wave,weights,base,opd)
    along_edge(args.history,args.output)
    green = weights[::3,1:2]
    newer_crosses(args.history,args.output,wave[::3],green/green.sum(),gold["NA"])


if __name__=="__main__":
    main()
