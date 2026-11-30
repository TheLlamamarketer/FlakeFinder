"""Offline inspection of A0. Run beside your existing autofocus.py.
First run: preview a single crop. Then set EDGE_ROI and MANIFEST if desired.
No hardware access; no data files are modified.
"""
from pathlib import Path
import csv
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
import imageio.v3 as iio
from scipy.optimize import curve_fit
from numba import set_num_threads, get_num_threads
from autofocus import (generate_LoG_kernel, convolve_LoG, fit_edge_profile, focus_score_LoG,
                       fit_optical_blur, blur_function, fit_focus, physical_focus, fit_parabola)
from collections import defaultdict


ROOT = Path(r'C:\Users\Alexander\Documents\Uni\Bachelor\FlakeFinder Data\2026-11-27\objective-points\50\A0_stack')
PREVIEW = 'roi_0012.png'  # example frame, not assumed to be best focus
MANIFEST = None  # e.g. ROOT / 'forward.csv' (z_um,frame1,frame2)
EDGE_ROI = (305, 375, 200, 260)   # (y0,y1,x0,x1), choose using preview axes
EDGE_AXIS = 0    # vertical edge: 0; horizontal edge: 1
S_LOG = 4.0      # initial test value, not calibrated optimum
THREADS = 4
NAMES = ('R', 'G', 'B', 'gray')
COLORS = ('tab:red', 'tab:green', 'tab:blue', 'black')


def load_rgb(path):
    rgb = iio.imread(path)
    if rgb.ndim != 3 or rgb.shape[2] not in (3, 4):
        raise ValueError(f'Expected RGB image: {path}, {rgb.shape}')
    if rgb.dtype != np.uint8:
        raise ValueError(f'Expected 8-bit RGB: {path}, {rgb.dtype}')
    return rgb[:, :, :3].astype(np.float32)


def channels(rgb):
    gray = rgb @ np.array([.2126, .7152, .0722], dtype=np.float32)
    return [np.ascontiguousarray(a) for a in (*np.moveaxis(rgb, -1, 0), gray)]


def profile(a):
    y0, y1, x0, x1 = EDGE_ROI
    if not (0 <= y0 < y1 <= a.shape[0] and 0 <= x0 < x1 <= a.shape[1]):
        raise ValueError('EDGE_ROI outside crop')
    return a[y0:y1, x0:x1].mean(axis=EDGE_AXIS, dtype=np.float64)


def energy(response):
    return np.mean(response.astype(np.float64)**2)


def preview(rgb, g, g2):
    planes = channels(rgb)
    responses = [convolve_LoG(a, g, g2) for a in planes]
    limit = max(float(np.max(np.abs(a))) for a in responses) or 1
    fig, axes = plt.subplots(2, 4, figsize=(14, 7), constrained_layout=True)
    for j, (name, a, r) in enumerate(zip(NAMES, planes, responses)):
        im = axes[0,j].imshow(a, cmap='gray', vmin=0, vmax=255)
        axes[0,j].set_title(name)
        lm = axes[1,j].imshow(r, cmap='RdBu_r', vmin=-limit, vmax=limit)
        axes[1,j].set_title(f'LoG energy = {energy(r):.4g}')
        if EDGE_ROI is not None:
            y0,y1,x0,x1 = EDGE_ROI
            axes[0,j].add_patch(Rectangle((x0-.5,y0-.5),x1-x0,y1-y0,
                                         fill=False,edgecolor='yellow'))
    fig.colorbar(im, ax=axes[0,:], shrink=.8, label='Intensity (DN)')
    fig.colorbar(lm, ax=axes[1,:], shrink=.8, label='Signed LoG response')
    fig.suptitle(f'{PREVIEW} — common display scales, sigma={S_LOG:g} px')
    if EDGE_ROI is not None:
        fig2, ax = plt.subplots(2, 1, sharex=True, figsize=(8,6))
        for name,c,a in zip(NAMES,COLORS,planes):
            y = profile(a); x = np.arange(len(y))
            ax[0].plot(x,y,'.',color=c,label=name)
            try:
                xe,b,B,A,res = fit_edge_profile(x,y)
                ax[0].plot(x,y-res,color=c)
                ax[1].plot(x,res,color=c,label=name)
                print(f'{name}: blur={b:.3f}px, contrast={A:.2f} DN, residual RMS={np.sqrt(np.mean(res**2)):.3f} DN')
            except ValueError as exc:
                print(name,exc)
        ax[0].legend(); ax[0].set_ylabel('Intensity (DN)')
        ax[1].axhline(0,color='0.5'); ax[1].set_ylabel('ESF residual (DN)')
        ax[1].set_xlabel('Position across edge (px)'); fig2.tight_layout()


def gaussian(z, B, A, peak, width):
    return B + A*np.exp(-.5*((z-peak)/width)**2)


def inspect_stack(manifest, g, g2):
    # One row per measured position, one direction only. Never infer Z from filenames.
    with manifest.open(newline='',encoding='utf-8-sig') as f:
        rows = sorted(csv.DictReader(f),key=lambda r:float(r['z_um']))
    z = np.array([float(r['z_um']) for r in rows])
    if len(z)<5 or not np.all(np.isfinite(z)) or len(np.unique(z))!=len(z):
        raise ValueError('Need >=5 unique finite measured Z values from ONE sweep')
    scores = np.empty((len(z),4,3))  # first, second, averaged image
    scores.fill(np.nan)
    blur = np.full((len(z),4),np.nan)
    floors = np.full_like(blur,np.nan)
    expected_shape = None
    for i,r in enumerate(rows):
        a = load_rgb(manifest.parent/r['frame1'])
        b = load_rgb(manifest.parent/r['frame2']) if r.get('frame2','').strip() else None
        if expected_shape is None: expected_shape=a.shape
        if a.shape!=expected_shape or (b is not None and b.shape!=a.shape):
            raise ValueError('Frame shapes differ')
        for j,c1 in enumerate(channels(a)):
            l1=convolve_LoG(c1,g,g2)
            scores[i,j,0]=energy(l1)
            mean=c1
            if b is not None:
                c2=channels(b)[j]
                l2=convolve_LoG(c2,g,g2)
                scores[i,j,1]=energy(l2)
                scores[i,j,2]=energy((l1+l2)*.5)
                floors[i,j]=energy(l1-l2)/4
                mean=(c1+c2)*.5
            else:
                scores[i,j,2]=scores[i,j,0]
            if EDGE_ROI is not None:
                y=profile(mean)
                try: blur[i,j]=fit_edge_profile(np.arange(len(y)),y)[1]
                except ValueError as exc: print(f'{z[i]} {NAMES[j]}: {exc}')
    fine=np.linspace(z.min(),z.max(),300)
    fig,axes=plt.subplots(2,4,figsize=(15,7),constrained_layout=True)
    for j,name in enumerate(NAMES):
        f=scores[:,j,2]
        ax=axes[0,j]; ax.plot(z,f,'o',label='Mean image')
        if np.all(np.isfinite(scores[:,j,1])):
            ax.plot(z,scores[:,j,0],'.',alpha=.5,label='Frame 1')
            ax.plot(z,scores[:,j,1],'.',alpha=.5,label='Frame 2')
            ax.plot(z,floors[:,j],'--',alpha=.6,label='Pair noise floor')
        ax.set_title(name); ax.set_xlabel('Measured Z (µm)'); ax.set_ylabel('Raw LoG energy')
        print(f'\n{name}: discrete peak {z[np.argmax(f)]:.4f} µm')
        if np.argmax(f) not in (0,len(z)-1) and np.ptp(f)>0:
            try:
                p,_=curve_fit(gaussian,z,f,p0=(f.min(),np.ptp(f),z[np.argmax(f)],np.ptp(z)/3),
                              bounds=([0,0,z.min(),1e-6],[np.inf,np.inf,z.max(),np.inf]),maxfev=5000)
                ax.plot(fine,gaussian(fine,*p),label='Gaussian')
                print(f'Gaussian peak {p[2]:.4f} µm')
            except (ValueError,RuntimeError) as exc: print('Gaussian:',exc)
        axb=axes[1,j]; axb.set_xlabel('Measured Z (µm)'); axb.set_ylabel('ESF width (px)')
        good=np.isfinite(blur[:,j]); axb.plot(z[good],blur[good,j],'o')
        if np.count_nonzero(good)>=5:
            try:
                b0,k,ze=fit_optical_blur(z[good],blur[good,j])
                if not z.min()<ze<z.max(): raise ValueError('Edge minimum outside sweep')
                axb.plot(fine,blur_function(b0,fine,ze,k))
                print(f'b0={b0:.4g} px, k={k:.4g} px²/µm², edge focus={ze:.4f} µm')
                w=np.sqrt((S_LOG**2+b0**2)/k)
                peak,B,A,u,res=fit_focus(z,f,w)
                ax.plot(fine,B+A*physical_focus(fine,peak,w),label='Physical')
                print(f'Physical peak {peak:.4f} µm, residual-based uncertainty {u:.4g} µm')
            except ValueError as exc: print('Calibration/physical fit:',exc)
        ax.legend(fontsize=8)
    fig.suptitle(f'{manifest.name} — sigma={S_LOG:g} px; separate channel fits')





with (ROOT / "measurements.csv").open(newline="") as f:
    rows = list(csv.DictReader(f))

groups = defaultdict(list)

for row in rows:
    if row["direction"] == "reverse":
        z = float(row["target_um"])
        groups[z].append(row)

heights = []
images = []

for target_z, frames in sorted(groups.items()):

    pair = [
        iio.imread(ROOT / frame["path"]).astype(np.float32)
        for frame in frames
    ]

    images.append(np.mean(pair, axis=0))

    heights.append(np.mean([
        float(frame["z_um"]) for frame in frames
    ]))

images = np.asarray(images)
heights = np.asarray(heights)

y0, y1, x0, x1 = EDGE_ROI

profiles = np.mean(
    images[:, y0:y1, x0:x1, :],
    axis=1
)

fig, axs = plt.subplots(1, 3, figsize=(12, 5))

for c, name in enumerate("RGB"):

    im = axs[c].pcolormesh(
        np.arange(profiles.shape[1]),
        heights,
        profiles[:, :, c],
        shading="auto",
        cmap="gray"
    )

    axs[c].set_title(name)
    axs[c].set_xlabel("Edge position (px)")
    axs[c].set_ylabel("Z (µm)")

    fig.colorbar(im, ax=axs[c])

plt.tight_layout()
plt.show()

g, g2 = generate_LoG_kernel(1)

scores = np.empty((len(heights), 4))

for i, image in enumerate(images):

    gray = image @ np.array(
        [0.2126, 0.7152, 0.0722],
        dtype=np.float32
    )

    channels_plane = [
        image[:, :, 0],
        image[:, :, 1],
        image[:, :, 2],
        gray
    ]

    for c, channel in enumerate(channels_plane):

        channel = np.ascontiguousarray(
            channel,
            dtype=np.float32
        )

        scores[i, c] = focus_score_LoG(
            channel, g, g2
        )

scores[:, 3] = np.sum(scores[:, :3], axis=1)

fig, axs = plt.subplots(1, 2, figsize=(12, 5))

for c, name in enumerate(["R", "G", "B", "gray"]):

    color = ["red", "green", "blue", "black"][c]

    axs[0].plot(
        heights, scores[:, c],
        "o-", color=color, label=name
    )

    axs[1].plot(
        heights,
        scores[:, c] / scores[:, c].max(),
        "o-", color=color, label=name
    )

axs[0].set_title("Absolute LoG scores")
axs[1].set_title("Normalized LoG scores")

for ax in axs:
    ax.set_xlabel("Measured Z (µm)")
    ax.legend()
    ax.grid(alpha=0.2)

plt.tight_layout()
plt.show()


scales = [0.75, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0]

scores = np.empty(
    (len(scales), len(heights), 5)
)

gray_weights = np.array(
    [0.2126, 0.7152, 0.0722],
    dtype=np.float32
)

for j, s in enumerate(scales):

    g, g2 = generate_LoG_kernel(s)

    for i, image in enumerate(images):

        channels_plane = [
            image[:, :, 0],
            image[:, :, 1],
            image[:, :, 2],
            image @ gray_weights
        ]

        for c, channel in enumerate(channels_plane):

            channel = np.ascontiguousarray(
                channel,
                dtype=np.float32
            )

            scores[j, i, c] = focus_score_LoG(
                channel, g, g2
            )

        scores[j, i, 4] = np.sum(scores[j, i, :3])

fig, axs = plt.subplots(
    2, 3,
    figsize=(15, 9),
    sharex=True
)

names = ["Red", "Green", "Blue", "Gray", "RGB energy"]

for c, name in enumerate(names):

    ax = axs.flat[c]

    for j, s in enumerate(scales):

        F = scores[j, :, c]

        ax.plot(
            heights,
            F / F.max(),
            "o-",
            label=f"σ = {s}"
        )

    ax.set_title(name)
    ax.set_xlabel("Z (µm)")
    ax.set_ylabel("Normalized LoG energy")
    ax.grid(alpha=0.2)
    ax.legend()

axs.flat[5].axis("off")

plt.tight_layout()
plt.show()

original_log = []
original_tenengrad = []

for target_z, frames in sorted(groups.items()):

    original_log.append(np.mean([
        float(frame["log_energy"])
        for frame in frames
    ]))

    original_tenengrad.append(np.mean([
        float(frame["tenengrad"])
        for frame in frames
    ]))

original_log = np.asarray(original_log)
original_tenengrad = np.asarray(original_tenengrad)

plt.figure()

plt.plot(
    heights,
    original_log / original_log.max(),
    "o-", label="Original LoG"
)

plt.plot(
    heights,
    original_tenengrad / original_tenengrad.max(),
    "o-", label="Original Tenengrad"
)

for j, s in enumerate(scales):

    F = scores[j, :, 3]

    plt.plot(
        heights,
        F / F.max(),
        label=f"New LoG σ = {s}"
    )

plt.xlabel("Z (µm)")
plt.ylabel("Normalized focus score")
plt.legend()
plt.grid(alpha=0.2)
plt.show()



peaks = np.full(len(scales), np.nan)

for j, s in enumerate(scales):

    F = scores[j, :, 3]  # Grayscale
    idx = np.argmax(F)

    # Require two measured points on either side
    if idx < 2 or idx >= len(F) - 2:
        continue

    z_local = heights[idx-2:idx+3]
    F_local = F[idx-2:idx+3]

    a, c, d, z_ref = fit_parabola(z_local, F_local)

    if a >= 0:
        continue

    peak = z_ref - c / (2*a)

    if z_local.min() <= peak <= z_local.max():
        peaks[j] = peak
plt.plot(scales, peaks, "o-")
plt.xlabel("LoG scale (px)")
plt.ylabel("Fitted focal position (µm)")
plt.grid(alpha=0.2)
plt.show()

if __name__=='__main__':
    set_num_threads(min(THREADS,get_num_threads()))
    g,g2=generate_LoG_kernel(S_LOG)
    print('Dataset:',ROOT)
    with (ROOT/'measurements.csv').open(newline='',encoding='utf-8-sig') as f:
        reader=csv.reader(f)
        for _,row in zip(range(4),reader): print(row)
    preview(load_rgb(ROOT/PREVIEW),g,g2)
    if MANIFEST is not None: inspect_stack(Path(MANIFEST),g,g2)
    plt.show()
