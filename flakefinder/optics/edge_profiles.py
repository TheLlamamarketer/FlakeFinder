"""Subpixel samples in coordinates perpendicular to straight cross arms."""

from dataclasses import dataclass

import numpy as np
from scipy.ndimage import gaussian_filter1d, map_coordinates
from scipy.signal import find_peaks,peak_widths


@dataclass(frozen=True)
class Edge:
    name: str
    center_xy: tuple[float,float]
    tangent_xy: tuple[float,float]
    normal_xy: tuple[float,float]
    half_length_px: float


def cross_edges(image, *, channel=None):
    """Locate both straight sides on each arm of a centered, approximately axial cross.

    The normal points from the arm interior toward substrate. Refine the
    slope using the edge positions along each arm before perpendicular sampling.
    """
    image = np.asarray(image,float)
    gray = image.mean(axis=2) if channel is None and image.ndim == 3 else (
        image[...,channel] if image.ndim == 3 else image)
    h,w = gray.shape
    edges = []
    for transposed in (False,True):
        axes = gray.T if transposed else gray
        length,width = axes.shape
        c,mid = (length-1)/2,(width-1)/2
        r = int(width*.195)
        cols = np.arange(int(mid)-r,int(mid)+r+1)
        for arm in (-1,1):
            tangent = np.arange(round(c+arm*length*.18-length*.045),round(c+arm*length*.18+length*.045)+1)
            zone = axes[np.ix_(tangent,cols)]
            avg = np.median(zone,axis=0)
            scale = max(.7,width/420)
            gradient = gaussian_filter1d(avg,scale,order=1)
            peaks = find_peaks(abs(gradient))[0]
            peaks = sorted(sorted(peaks,key=lambda i:abs(gradient[i]),reverse=True)[:14])
            pairs = []
            for left in peaks:
                for right in peaks:
                    span = right-left
                    if not width*.045 <= span <= width*.133 or gradient[left]*gradient[right]>=0:
                        continue
                    flank = max(3,round(.37*span))
                    guard = max(2,round(.11*span))
                    if left<flank+guard or right+flank+guard>=len(avg):
                        continue
                    inside = np.median(avg[left+flank:right-flank+1])
                    outside = np.array([np.median(avg[left-guard-flank:left-guard]),
                                        np.median(avg[right+guard:right+guard+flank])])
                    contrasts = np.sign(gradient[left])*(inside-outside)
                    if contrasts.min()<1:
                        continue
                    strength = contrasts.min()+2*min(abs(gradient[left]),abs(gradient[right]))
                    pairs.append((strength,left,right))
            if not pairs:
                continue
            _,left,right = max(pairs)
            for side,k in ((-1,left),(1,right)):
                sign = np.sign(gradient[k])
                # Local three-point vertices for tangent-wise slopes. Restrict
                # the search around the common edge to avoid locking to fringes.
                g = gaussian_filter1d(zone,scale,order=1,axis=1)*sign
                window = np.arange(max(1,k-3),min(len(cols)-1,k+4))
                j = window[np.argmax(g[:,window],axis=1)]
                indices = np.arange(len(j))
                a,b,d = g[indices,j-1],g[indices,j],g[indices,j+1]
                curve = a-2*b+d
                adjustment = np.divide(.5*(a-d),curve,out=np.zeros_like(curve),where=curve<0)
                u = cols[j]+np.clip(adjustment,-.5,.5)
                centered_tangent = tangent-tangent.mean()
                slope,offset = np.polyfit(centered_tangent,u,1)
                good = abs(u-(slope*centered_tangent+offset)) <= 1.5
                if good.sum() < max(5,len(j)*.55):
                    continue
                slope,offset = np.polyfit(centered_tangent[good],u[good],1)
                if abs(slope) > .27:
                    continue
                basis = np.array([slope,1.])/np.hypot(slope,1.)
                normal = side*np.array([1.,-slope])/np.hypot(slope,1.)
                center = np.array([offset,tangent.mean()])
                if transposed:
                    center,basis,normal = [p[::-1] for p in (center,basis,normal)]
                edges.append(Edge(f"{'horizontal' if transposed else 'vertical'}_{arm:+d}_{side:+d}",
                                  tuple(center),tuple(basis),tuple(normal),float(np.ptp(tangent)*.45)))
    return edges


def sample(image, edge, x_px, *, native_clipping=False, point_clipping=False, native=None):
    """Median along the tangent, with bilinear camera samples and exact edge normals."""
    tangent = np.linspace(-edge.half_length_px,edge.half_length_px,max(5,int(2*edge.half_length_px)+1))
    xy = (np.array(edge.center_xy)+tangent[:,None,None]*np.array(edge.tangent_xy)
          +np.asarray(x_px)[None,:,None]*np.array(edge.normal_xy))
    if np.any(xy < 0) or np.any(xy[...,0] > image.shape[1]-1) or np.any(xy[...,1] > image.shape[0]-1):
        raise ValueError(f"{edge.name} profile extends outside the image")
    x0, y0 = np.floor(xy.min(axis=(0, 1))).astype(int)
    x1, y1 = np.ceil(xy.max(axis=(0, 1))).astype(int) + 1
    coordinates = (xy - [x0, y0])[..., ::-1].transpose(2, 0, 1)
    channels = np.moveaxis(image[y0:y1, x0:x1], -1, 0)
    original = channels if native is None else np.moveaxis(native[y0:y1,x0:x1],-1,0)
    values = np.stack([map_coordinates(c.astype(float), coordinates, order=1, prefilter=False)
                       for c in channels], axis=-1)
    median = np.median(values, axis=0)
    if point_clipping:
        def endpoint_hits(endpoint):
            return np.stack([map_coordinates((c == endpoint).astype(np.float32), coordinates,
                                             order=1, prefilter=False) > 0
                             for c in original], axis=-1)
        floor, ceiling = endpoint_hits(0), endpoint_hits(255)
        # A clipped tangent sample only affects the median if it can change a middle order statistic.
        lower = np.median(np.where(floor, -np.inf, values), axis=0)
        upper = np.median(np.where(ceiling, np.inf, values), axis=0)
        return median, (floor | ceiling).mean(axis=(0, 1)), lower != upper
    if native_clipping:
        clipped = np.stack([map_coordinates(((c == 0) | (c == 255)).astype(np.float32), coordinates,
                                            order=1, prefilter=False) > 0
                            for c in original], axis=-1)
    else:
        clipped = (values >= 254.5) | (values <= .5)
    return median, clipped.mean(axis=(0, 1))


def align(x_px, profile, reference_channel, maximum_shift_px):
    """Find the nearest compatible half-height crossing and retain its shift."""
    p = profile[:,reference_channel]
    left,right = np.median(p[:len(p)//5]),np.median(p[-len(p)//5:])
    if abs(left-right) < 1:
        return profile,np.nan
    normalized = gaussian_filter1d((p-(left+right)/2)/(right-left),.8)
    crossings = np.flatnonzero((normalized[:-1]<=0)&(normalized[1:]>0))
    if not len(crossings):
        return profile,np.nan
    roots = x_px[crossings]-normalized[crossings]*np.diff(x_px)[crossings]/np.diff(normalized)[crossings]
    shift = roots[np.argmin(abs(roots))]
    if abs(shift) > maximum_shift_px:
        return profile,np.nan
    return np.array([np.interp(x_px+shift,x_px,p) for p in profile.T]).T, float(shift)


def fringe_metrics(x, normalized):
    """Peak overshoot and undershoot, including prominence and positions."""
    expected_high,expected_low = max(normalized[0],normalized[-1]),min(normalized[0],normalized[-1])
    upper,_ = find_peaks(normalized)
    lower,_ = find_peaks(-normalized)
    maximum = max(upper,key=lambda i:normalized[i],default=None)
    minimum = min(lower,key=lambda i:normalized[i],default=None)
    dx = (x[-1]-x[0])/(len(x)-1)
    return dict(overshoot=max(0.,float(normalized[maximum]-expected_high)) if maximum is not None else 0.,
                undershoot=max(0.,float(expected_low-normalized[minimum])) if minimum is not None else 0.,
                overshoot_x=float(x[maximum]) if maximum is not None else np.nan,
                undershoot_x=float(x[minimum]) if minimum is not None else np.nan,
                overshoot_fwhm=float(peak_widths(normalized,[maximum])[0][0]*dx) if maximum is not None else np.nan,
                undershoot_fwhm=float(peak_widths(-normalized,[minimum])[0][0]*dx) if minimum is not None else np.nan)
