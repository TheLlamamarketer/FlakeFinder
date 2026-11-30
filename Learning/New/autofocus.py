"""Reusable autofocus mathematics. Inputs to LoG: contiguous 2-D float images,
matching symmetric kernels from generate_LoG_kernel. Z in micrometers, blur in pixels.
"""
import numpy as np
from numba import njit, prange, get_num_threads
from scipy.special import erf
from scipy.optimize import minimize_scalar, least_squares

def generate_LoG_kernel(s):
    if not np.isfinite(s) or s <= 0:
        raise ValueError("s must be a positive finite number.")

    p = int(np.ceil(4*s))
    
    x = np.arange(-p, p + 1, dtype=np.float64)
    u2 = (x / s)**2
    
    g = np.exp(-u2 / 2)
    g /= np.sum(g)
    
    g2 = (u2 - 1) * g
    g2 -= np.mean(g2)    
    
    return g.astype(np.float32), g2.astype(np.float32)


@njit(fastmath=True)
def convolve_row_LoG(image, g, g2, i, A, B, C):
    H, W = image.shape
    k = len(g2)
    p = k // 2
    
    for j in range(W):
        v = image[i, j]
        A[j + p] = v * g2[p]
        B[j + p] = v * g[p]
        
    for m in range(p):
        d = p - m
        lower = abs(i - d)
        upper = H - 1 - abs((H - 1 - i) - d)
        
        c = g[m]
        c2 = g2[m]
        
        for j in range(W):
            v = image[upper, j] + image[lower, j]
            A[j + p] += v * c2
            B[j + p] += v * c

    for t in range(p):
        A[t] = A[2*p - t]
        B[t] = B[2*p - t]
        
        A[W+p+t] = A[W + p - 2 - t]
        B[W+p+t] = B[W + p - 2 - t]

    for j in range(W):
        C[j] = A[j] * g[0] + B[j] * g2[0] 
    
    for m in range(1, k):
        for j in range(W):
            C[j] += (
                A[j+m] * g[m] + B[j+m] * g2[m]
            )


@njit(fastmath=True, parallel=True)
def convolve_LoG(image, g, g2):
    H, W = image.shape
    k = len(g2)
    p = k // 2
    
    if p >= min(H, W):
        raise ValueError("Padding radius exceeds image dimensions.")
    if k == 0 or k % 2 == 0 or len(g) != k:
        raise ValueError("Kernels must have equal, odd lengths.")
    
    n_threads = get_num_threads()

    output = np.empty((H, W), dtype=image.dtype)
    
    for chunk in prange(n_threads):
        A = np.empty(W + 2*p, dtype=image.dtype)
        B = np.empty(W + 2*p, dtype=image.dtype)
        
        start = H * chunk // n_threads
        stop = H * (chunk + 1) // n_threads
        
        for i in range(start, stop):
            convolve_row_LoG(image, g, g2, i, A, B, output[i])    
    return output


@njit(fastmath=True, parallel=True)
def focus_score_LoG(image, g, g2):
    H, W = image.shape
    k = len(g2)
    p = k // 2
    
    if p >= min(H, W):
        raise ValueError("Padding radius exceeds image dimensions.")
    if k == 0 or k % 2 == 0 or len(g) != k:
        raise ValueError("Kernels must have equal, odd lengths.")
    
    n_threads = get_num_threads()

    partial_scores = np.empty(n_threads, dtype=np.float64)
    
    for chunk in prange(n_threads):
        A = np.empty(W + 2*p, dtype=image.dtype)
        B = np.empty(W + 2*p, dtype=image.dtype)
        C = np.empty(W, dtype=image.dtype)
        
        total = 0.0
        
        start = H * chunk // n_threads
        stop = H * (chunk + 1) // n_threads

        for i in range(start, stop):
            convolve_row_LoG(image, g, g2, i, A, B, C)   
            
            for j in range(W):
                v = np.float64(C[j])
                total += v*v
        partial_scores[chunk] = total
        
    return np.sum(partial_scores) / (H*W)


def blur_function(s, z, z0, k):
    return np.sqrt(s**2 + k * (z - z0)**2)


def physical_focus(z, z0, w):
    u = (z - z0) / w
    return (1 + u**2)**(-1.5)


def edge_response(x, x0, b):
    return 0.5 * (1 + erf( (x-x0)/(np.sqrt(2)*b) ))


def fit_linear(q, F):
    q_mean = np.mean(q)
    F_mean = np.mean(F)

    dq = q - q_mean
    dF = F - F_mean

    denominator = np.sum(dq**2)
    if denominator <= 0 or not np.isfinite(denominator):
        raise ValueError("Degenerate linear fit")
    A = np.sum(dq*dF)/denominator
    B = F_mean - A*q_mean
    return B, A


def focus_error(z_trial, w, z, F):
    q = physical_focus(z, z_trial, w)
    B, A = fit_linear(q, F)
    error = np.sum((F - B - A*q)**2)
    return error


def focus_sensitivity(z, z0, w, A):
    u = (z - z0) / w

    return 3*A*u/w * (1 + u**2)**(-2.5)


def focus_uncertainty(z, F, z0, w, score_variances=None):
    q = physical_focus(z, z0, w)
    B, A = fit_linear(q, F)

    fitted = B + A*q
    residuals = F - fitted

    if len(z) <= 3:
        return np.nan
    if score_variances is None:
        score_variances = np.sum(residuals**2) / (len(z) - 3)
    else:
        score_variances = np.asarray(score_variances, dtype=float)
        if score_variances.shape != np.shape(z) or np.any(~np.isfinite(score_variances)) or np.any(score_variances < 0):
            raise ValueError("Invalid score variances")
    
    J = focus_sensitivity(z, z0, w, A)

    # remove background B and Amplitude A directions
    Bj, Aj = fit_linear(q, J)
    J_eff = J - Bj - Aj*q
    
    information = np.sum(J_eff**2)
    if not np.isfinite(information) or information <= 0:
        return np.inf
    variance_z = np.sum(J_eff**2*score_variances)/ information**2
    return np.sqrt(variance_z)


def edge_error(b_trial, x, x0, F):
    q = edge_response(x, x0, b_trial)
    B, A = fit_linear(q, F)
    error = np.sum((F - B - A*q)**2)
    return error


def fit_parabola(z, y):
    z = np.asarray(z, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    if z.ndim != 1 or z.shape != y.shape or len(np.unique(z)) < 3 or not np.all(np.isfinite(z)) or not np.all(np.isfinite(y)):
        raise ValueError("Need at least three distinct finite coordinates")
    z_ref = np.mean(z)

    u = z - z_ref
    u2 = u**2

    v = u2 - np.mean(u2)
    Y = y - np.mean(y)

    Svv = np.sum(v*v)
    Suu = np.sum(u*u)
    Suv = np.sum(u*v)

    SvY = np.sum(v*Y)
    SuY = np.sum(u*Y)

    D = Svv*Suu - Suv**2

    if D <= 1e-12*Svv*Suu:
        raise ValueError("Degenerate quadratic fit")
    a = (Suu*SvY - Suv*SuY) / D
    c = (Svv*SuY - Suv*SvY) / D
    d = np.mean(y) - a*np.mean(u2)

    return a, c, d, z_ref


def fit_optical_blur(z, sigmas):
    sigmas = np.asarray(sigmas, dtype=np.float64)
    if np.any(sigmas <= 0):
        raise ValueError("Blur widths must be positive")
    
    k, c, d, z_ref = fit_parabola(z, sigmas**2)
    if k <= 0 or d - c**2/(4*k) <= 0:
        raise ValueError("Nonphysical optical fit")
    
    z0 = z_ref - c/(2*k)
    b0 = np.sqrt(d - c**2/(4*k))

    return b0, k, z0


def fit_focus(z, scores, w):
    """Fixed-width physical fit; returns z0, B, A, local uncertainty, residuals.
    Rejects obvious unbracketed/flat peaks, not a production acceptance test.
    """
    z = np.asarray(z, dtype=float)
    scores = np.asarray(scores, dtype=float)
    if z.ndim != 1 or z.shape != scores.shape or len(np.unique(z)) < 4 or not np.all(np.isfinite(z)) or not np.all(np.isfinite(scores)) or not np.isfinite(w) or w <= 0:
        raise ValueError("Invalid focus data or width")
    
    lo, hi = z.min(), z.max()
    if z[np.argmax(scores)] in (lo, hi):
        raise ValueError("Measured peak is not bracketed")
    
    result = minimize_scalar(focus_error, args=(w,z,scores), bounds=(lo,hi), method="bounded")
    
    B, A = fit_linear(physical_focus(z, result.x, w), scores)
    if not result.success or A <= 0 or min(result.x-lo,hi-result.x) < 1e-5*(hi-lo):
        raise ValueError("Unreliable focus fit")
    
    return result.x, B, A, focus_uncertainty(z,scores,result.x,w), scores - B - A*physical_focus(z, result.x, w)


def fit_edge_profile(x, profile):
    """Fit unknown edge location and positive blur, with linear contrast/background.
    Assumes a single straight edge and a Gaussian ESF. Returns x0,b,B,A,residuals.
    """
    x=np.asarray(x,dtype=float); profile=np.asarray(profile,dtype=float)
    if x.ndim != 1 or x.shape != profile.shape or len(x)<8 or not np.all(np.isfinite(profile)) or not np.all(np.isfinite(x)) or np.any(np.diff(x)<=0):
        raise ValueError("Invalid edge profile")
    span=x[-1]-x[0]
    def residual(params):
        q=edge_response(x,*params)
        B,A=fit_linear(q,profile)
        return B+A*q-profile
    mid=x[np.argmin(np.abs(profile-(np.mean(profile[:3])+np.mean(profile[-3:]))/2))]
    result=least_squares(residual,[mid,min(2.,span/4)],bounds=([x[0],.2],[x[-1],span/2]))
    if not result.success or np.any(result.active_mask):
        raise ValueError("Edge fit failed or reached bounds")
    xe,b=result.x; B,A=fit_linear(edge_response(x,xe,b),profile)
    return xe,b,B,A,profile-B-A*edge_response(x,xe,b)


def frame_pair(frame1,frame2):
    """Return mean image and difference (signed float32). Frames must be aligned."""
    a=np.asarray(frame1,dtype=np.float32); b=np.asarray(frame2,dtype=np.float32)
    if a.shape!=b.shape: raise ValueError("Frame shapes differ")
    return (a+b)*np.float32(.5),a-b
