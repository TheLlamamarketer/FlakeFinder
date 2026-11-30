import matplotlib.pyplot as plt
import numpy as np
from scipy.ndimage import gaussian_laplace, correlate1d, correlate1d, gaussian_filter
from scipy.optimize import minimize_scalar
from scipy.special import erf
import timeit
from numba import (
    njit,
    prange,
    get_thread_id,
    get_num_threads,
    set_num_threads
)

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

    partrial_scores = np.empty(n_threads, dtype=np.float64)
    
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
        partrial_scores[chunk] = total
        
    return np.sum(partrial_scores) / (H*W)


def convolve_2d(image, kernel):
    k = kernel.shape[0]
    H, W = image.shape
    
    p = k // 2
    
    padded = np.pad(image, p, mode="reflect")
    output = np.empty((H, W), dtype=image.dtype)
    for i in range(H):
        for j in range(W):
            patch = padded[i:i+k, j:j+k]
            output[i, j] = np.sum(patch * kernel[::-1, ::-1])
    return output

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

    A = np.sum(dq*dF)/ np.sum(dq**2)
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

def focus_uncertainty(z, F, z0, w, score_variances):
    q = physical_focus(z, z0, w)
    B, A = fit_linear(q, F)

    fitted = B + A*q
    residuals = F - fitted

    var = np.sum(residuals**2) / (len(z) - 3)
    
    J = focus_sensitivity(z, z0, w, A)

    # remove background B and Amplitude A directions
    Bj, Aj = fit_linear(q, J)
    J_eff = J - Bj - Aj*q
    
    information = np.sum(J_eff**2)
    variance_z = np.sum(J_eff**2*score_variances)/ information**2
    return np.sqrt(variance_z)

def edge_error(b_trial, x, x0, F):
    q = edge_response(x, x0, b_trial)
    B, A = fit_linear(q, F)
    error = np.sum((F - B - A*q)**2)
    return error

def fit_parabola(z, y):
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

    a = (Suu*SvY - Suv*SuY) / D
    c = (Svv*SuY - Suv*SvY) / D
    d = np.mean(y) - a*np.mean(u2)

    return a, c, d, z_ref

def fit_optical_blur(z, sigmas):
    k, c, d, z_ref = fit_parabola(z, sigmas**2)
    z0 = z_ref - c/(2*k)
    b0 = np.sqrt(d - c**2/(4*k))

    return b0, k, z0


set_num_threads(6)

image_size = 1024
arm_length = 500
arm_width = 120

image = np.zeros((image_size, image_size), dtype=np.float32)
middle = image_size // 2
start = middle - arm_length // 2
stop = start + arm_length
thickness_start = middle - arm_width // 2
thickness_stop = thickness_start + arm_width
image[
    start:stop, 
    thickness_start:thickness_stop
] = 10

image[
    thickness_start:thickness_stop, 
    start:stop
] = 10



edge_x = thickness_start

y0 = start + 40
y1 = start + 120
x0 = edge_x - 30
x1 = edge_x + 30





# Optical parameters
z0 = 1.3
dz = 1.0
k = 0.09
s0 = 2.5
# Analysis parameters
s_log = 4.3
noise_std = 1

w = np.sqrt( (s_log**2 + s0**2)/k )

heights = np.arange(-10, 10 + dz, dz)
heights_len = len(heights)

g, g2 = generate_LoG_kernel(s_log)

kernel = np.outer(g2, g) + np.outer(g, g2)

noise_floor = noise_std**2 * np.sum(kernel.astype(np.float64)**2)

# Reproducible random noise
rng = np.random.default_rng(62)

scores = np.empty(heights_len)
blur_sigmas = np.empty(heights_len)
profiles = np.empty((heights_len, x1-x0),
    dtype=np.float64
)
noise_variances = np.empty(heights_len)
sigmas_fitted = np.empty(heights_len)

x_edge = np.arange(x0, x1) - edge_x

images = np.empty(
    (heights_len, image_size, image_size),
    dtype=np.float32
)

for i, z in enumerate(heights):

    # Optical blur at the current height
    sigma = blur_function(s0, z, z0, k)
    blur_sigmas[i] = sigma

    # Simulate the optical image
    image_blurred = gaussian_filter(
        image,
        sigma=sigma,
        mode="mirror"
    )
    
    noise = rng.normal(
    0,
    noise_std,
    size=image.shape
    ).astype(np.float32)

    images[i] = image_blurred
    image_blurred += noise
    
    blank = np.ascontiguousarray(
        image_blurred[50:150, 50:150]
    )

    noise_variances[i] = np.var(
        blank,
        ddof=1,
        dtype=np.float64
    )
    
    measured_noise_floor = focus_score_LoG(
        blank, g, g2
    )

    scores[i] = focus_score_LoG(
        image_blurred, g, g2
    )
    
    roi = image_blurred[y0:y1, x0:x1]
    profiles[i] = np.mean(roi, axis=0)
    
    
    result = minimize_scalar(
        edge_error,
        args=(x_edge, -0.5, profiles[i]),
        bounds=(0.2, 15.0),
        method="bounded"
    )
    
    q = edge_response(x_edge, -0.5, result.x)
    B, A = fit_linear(q, profiles[i])
    
    sigmas_fitted[i] = result.x



b0_fit, k_fit, z_edge_fit = fit_optical_blur(
    heights, sigmas_fitted
)
print(b0_fit, k_fit, z_edge_fit)

w_fit = np.sqrt(
    (s_log**2 + b0_fit**2) / k_fit
)

z_fine = np.linspace(
    heights.min(), heights.max(), 200
)
blur_predicted = blur_function(
    b0_fit, z_fine, z_edge_fit, k_fit
)


noise_variance = np.mean(noise_variances)
noise_std_fit = np.sqrt(noise_variance)
noise_floor = noise_variance * np.sum(
    kernel.astype(np.float64)**2
)

result = minimize_scalar(
    focus_error,
    args=(w_fit, heights, scores),
    bounds=(heights.min(), heights.max()),
    method="bounded"
)
z_fitted = result.x

x = np.linspace(heights.min(), heights.max(), 40)

q = physical_focus(heights, z_fitted, w_fit)
B, A = fit_linear(q, scores)
focus_fitted = B + A * q
residuals = scores - focus_fitted

uncertainty = focus_uncertainty(
    heights, scores, z_fitted, w_fit
)

print(f"Focus uncertainty: {uncertainty:.4f} µm")

score_variance = np.sum(residuals**2)/(len(scores)-3)

# later implement score_variance = np.var(repeated_scores, ddof=1) from the same z measurement and get the 
print(score_variance)
print(f"True focus:      {z0:.3f} µm")
print(f"Fitted focus: {z_fitted:.3f} µm")
print(f"Absolute error:  {abs(z_fitted-z0):.3f} µm")

# Visualization
fig, (ax0, ax1, ax2) = plt.subplots(1, 3, figsize=(14, 4))

ax0.plot(heights, blur_sigmas, "-")
ax0.plot(z_fine, blur_predicted, label="Fitted optical blur" )
ax0.plot(heights, sigmas_fitted, "o")
ax0.axvline(z0, linestyle="--", label="True focus")
ax0.axvline(z_edge_fit, linestyle=":", label="Edge-based focus" )
ax0.set_xlabel("Focus height z (µm)")
ax0.set_ylabel("Optical blur σ (px)")
ax0.legend()
ax0.grid(alpha=0.2)

ax1.plot(heights, scores, "o", label="LoG score")
ax1.plot(heights, focus_fitted, "-", label="focus_fitted LoG")
ax1.axvline(z0, linestyle="--", label="True focus")
ax1.axvline(
    z_fitted,
    linestyle=":",
    label="Fitted focus"
)
ax1.set_xlabel("Focus height z (µm)")
ax1.set_ylabel("Mean squared LoG response")
ax1.legend()
ax1.grid(alpha=0.2)

ax2.imshow(gaussian_filter(image, blur_sigmas.max(), mode="mirror") + rng.normal(0, noise_std, size=image.shape))

plt.tight_layout()
plt.close()


n_trials = 10
scales = np.linspace(2, 8, 30)
fitted_positions = np.empty(
    (n_trials, len(scales))
)
uncertainties = np.empty_like(fitted_positions)

kernels = [
    generate_LoG_kernel(s)
    for s in scales
]

widths = np.sqrt(
    (scales**2 + b0_fit**2) / k_fit
)

all_scores = np.empty(
    (n_trials, len(scales), heights_len),
    dtype=np.float64
)


rng = np.random.default_rng(42)
for trial in range(n_trials):   
    scores = np.empty((len(scales), heights_len))

    
    for i in range(heights_len):
        noise = rng.normal(
            0,
            noise_std,
            size=image.shape
        ).astype(np.float32)
        
        noisy_image = images[i] + noise

        for j, (g, g2) in enumerate(kernels):
            scores[j, i] = focus_score_LoG(
                noisy_image, g, g2
            )

    all_scores[trial] = scores
        
    for j, w_fit in enumerate(widths):
        result = minimize_scalar(
            focus_error,
            args=(w_fit, heights, scores[j]),
            bounds=(heights.min(), heights.max()),
            method="bounded"
        )

        z_fitted = result.x

        fitted_positions[trial, j] = z_fitted

        uncertainties[trial, j] = focus_uncertainty(
            heights, scores[j], z_fitted, w_fit
        )


errors = fitted_positions - z0
bias = np.mean(errors, axis=0)
empirical_std = np.std(fitted_positions, axis=0, ddof=1)
rmse = np.sqrt(np.mean(errors**2, axis=0))
predicted_std = np.sqrt(np.mean(uncertainties**2, axis=0))

score_variances = np.var(
    all_scores,
    axis=0,
    ddof=1
)



plt.plot(scales, empirical_std, "o-",
         label="Empirical standard deviation")

plt.plot(scales, predicted_std, "o-",
         label="Predicted uncertainty")

plt.plot(scales, rmse, "o-",
         label="RMSE")

plt.plot(scales, np.abs(bias), "o-",
         label="Absolute bias")

plt.axvline(2*b0_fit, linestyle="--",
            label="Maximum curvature")

plt.xlabel("LoG scale (px)")
plt.ylabel("Focal-position error (µm)")
plt.legend()
plt.show()