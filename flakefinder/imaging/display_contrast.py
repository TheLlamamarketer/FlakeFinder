"""Build and apply display-only RGB lookup tables from substrate-relative contrast."""

import numpy as np

from .display_rgb import quantize_rgb


def crop_box(image, box):
    x,y,w,h = box
    if min(x,y)<0 or min(w,h)<1 or x+w>image.shape[1] or y+h>image.shape[0]:
        raise ValueError(f"ROI {box} is outside the native image")
    return image[y:y+h,x:x+w]


def contrast_profile(image, substrate, *, include=None, exclude=None, labels=None, purpose="discovery",
                     percentiles=(1,99), gains=(1,1,1), offsets=(0,0,0), thin_layers=(1,2),
                     classification_layers=(1,2,3,4,5), native_clipped=None):
    """Fit separately from rendering so exclusions never erase display pixels."""
    if image.ndim!=3 or image.shape[-1]!=3 or purpose not in ("discovery","classification"):
        raise ValueError("An RGB image and discovery or classification purpose are required")
    lo,hi = percentiles
    gain,offset = np.asarray(gains,float),np.asarray(offsets,float)
    if not (0<=lo<hi<=100 and gain.shape==offset.shape==(3,) and
            np.isfinite([gain,offset]).all() and (gain>0).all()):
        raise ValueError("Supply ordered percentiles and three finite gains and offsets")
    mask = np.isfinite(image).all(axis=2)
    if native_clipped is None:
        mask &= (image<255).all(axis=2)
    else:
        mask &= ~native_clipped.any(axis=2)
    if exclude is not None:
        mask &= ~np.asarray(exclude,bool)
    background = crop_box(image,substrate)[crop_box(mask,substrate)]
    if not len(background) or (np.median(background,axis=0)<=0).any():
        raise ValueError("The substrate ROI needs positive, unclipped samples")
    bare = np.median(background,axis=0)
    if include is not None:
        mask &= np.asarray(include,bool)
    contrast = 100*(image.astype(np.float32)/bare-1)
    groups = {}
    if labels is not None:
        wanted = (0,*thin_layers) if purpose=="discovery" else classification_layers
        for layer in wanted:
            values = contrast[(labels==layer) & mask]
            if len(values):
                groups[int(layer)] = values
        if not groups or purpose=="classification" and len(groups)<2:
            raise ValueError("Supply the required verified display-layer regions")
    elif purpose == "classification":
        raise ValueError("Classification display requires independently annotated layer regions")
    else:
        groups[0] = contrast[mask]
    if not all(len(group) for group in groups.values()):
        raise ValueError("No eligible pixels for the contrast stretch")
    spans = np.stack([np.percentile(group,[lo,hi],axis=0) for group in groups.values()])
    low,high = spans[:,0].min(axis=0),spans[:,1].max(axis=0)
    if purpose=="discovery":
        extent = np.maximum(abs(low),abs(high))
        low,high = -extent,extent
    else:
        # Keep display codes available to distinguish the selected layer interiors.
        low,high = (low+high)/2-np.maximum((high-low)/2,.05), (low+high)/2+np.maximum((high-low)/2,.05)
    high = np.maximum(high,low+.1)
    return dict(purpose=purpose,substrate_rgb_dn=bare.tolist(),lower_pct=low.tolist(),upper_pct=high.tolist(),
                gain_rgb=gain.tolist(),offset_rgb_dn=offset.tolist(),sample_count=sum(map(len,groups.values())),
                layers=list(groups) if labels is not None else [],display_only=True)


def display_table(profile):
    """Compile the same linear transform for an optional live preview."""
    if not profile.get("display_only") or not profile.get("live_compatible",True):
        raise ValueError("Choose a display preset fitted without a spatial flat-field map")
    return render_display(np.repeat(np.arange(256,dtype=np.float32)[:,None],3,axis=1),profile)


def render_display(image,profile):
    bare,low,high,gain,offset = [np.asarray(profile[key],float) for key in
        ("substrate_rgb_dn","lower_pct","upper_pct","gain_rgb","offset_rgb_dn")]
    if (any(v.shape!=(3,) for v in (bare,low,high,gain,offset)) or
            not np.isfinite([bare,low,high,gain,offset]).all() or
            (bare<=0).any() or (high<=low).any() or (gain<=0).any()):
        raise ValueError("Invalid substrate-relative display profile")
    contrast = 100*(image.astype(np.float32)/bare-1)
    scaled = 16+223*(contrast-low)/(high-low)
    rgb = 128+(scaled-128)*gain+offset
    if rgb.ndim == 3 and not profile.get("live_compatible",True):
        return quantize_rgb(np.nan_to_num(rgb,nan=0))
    return np.clip(np.rint(np.nan_to_num(rgb,nan=0)),0,255).astype(np.uint8)
