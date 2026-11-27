import matplotlib.pyplot as plt
import numpy as np
from scipy.ndimage import gaussian_laplace, correlate1d, correlate1d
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
                output[i, j] = A[j] * g[0] + B[j] * g2[0] 
            
            for m in range(1, k):
                for j in range(W):
                    output[i, j] += (
                        A[j+m] * g[m] + B[j+m] * g2[m]
                    )     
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



set_num_threads(4)

image_size = 1024
arm_length = 500
arm_width = 120

image = np.zeros((image_size, image_size), dtype=float)
middle = image_size // 2
start = middle - arm_length // 2
stop = start + arm_length
thickness_start = middle - arm_width // 2
thickness_stop = thickness_start + arm_width
image[start:stop, thickness_start:thickness_stop] = 10
image[thickness_start:thickness_stop, start:stop] = 10

image += np.random.normal(0, 1, size=image.shape)

display_max = image.max()

s = 15
g, g2 = generate_LoG_kernel(s)

image = np.ascontiguousarray(image, dtype=np.float32)

blurred = convolve_2d(image, np.outer(g, g))


response = convolve_LoG(blurred, g, g2)

focus_score = focus_score_LoG(blurred, g, g2)

print(focus_score)
"""
chunk = 50
repeats = 5

# Warm-up
convolve_LoG(blurred, g, g2)

times_numba = np.array(timeit.repeat(
    lambda: convolve_LoG(blurred, g, g2),
    number=chunk,
    repeat=repeats
)) / chunk * 1000

times_scipy = np.array(timeit.repeat(
    lambda: focus_score_LoG(blurred, g, g2),
    number=chunk,
    repeat=repeats
)) / chunk * 1000

for name, times in [
    ("Numba", times_numba),
    ("SciPy", times_scipy)
]:
    print(f"\chunk{name}:")
    print(f"Minimum: {np.min(times):.3f} ms")
    print(f"Median:  {np.median(times):.3f} ms")
    print(f"Mean:    {np.mean(times):.3f} ms")
    print(f"Std:     {np.std(times):.3f} ms")
    print(f"Maximum: {np.max(times):.3f} ms")
"""

set_num_threads(4)


fig, (ax0, ax1, ax2) = plt.subplots(1, 3, figsize=(10, 5))
ax0.imshow(blurred)
ax0.set_title("Blurred image")

ax1.imshow(response)
ax1.set_title("LoG response")

response2 = gaussian_laplace(blurred, s)

ax2.imshow(response2)
ax2.set_title("LoG response2")

ax0.set_aspect("equal")
plt.tight_layout()
plt.show()









from scipy.ndimage import gaussian_filter

# Optical parameters
z0 = 1.3
dz = 1.0
k = 0.09
s0 = 2.5
# Analysis parameters
s_log = 2.0
noise_std = 1

heights = np.arange(-10, 10 + dz, dz)

# Generate fixed analysis kernels
g, g2 = generate_LoG_kernel(s_log)

# Recreate the clean cross without camera noise
image_clean = np.zeros(
    (image_size, image_size),
    dtype=np.float32
)

image_clean[
    start:stop,
    thickness_start:thickness_stop
] = 10

image_clean[
    thickness_start:thickness_stop,
    start:stop
] = 10

# Reproducible random noise
rng = np.random.default_rng(42)

scores = np.empty(len(heights))
blur_sigmas = np.empty(len(heights))

for i, z in enumerate(heights):

    # Optical blur at the current height
    sigma = blur_function(s0, z, z0, k)
    blur_sigmas[i] = sigma

    # Simulate the optical image
    image_blurred = gaussian_filter(
        image_clean,
        sigma=sigma,
        mode="mirror"
    )

    noise = rng.normal(
        0,
        noise_std,
        size=image_blurred.shape
    ).astype(np.float32)

    image_blurred += noise

    scores[i] = focus_score_LoG(
        image_blurred, g, g2
    )

# Find the measured maximum
peak_index = np.argmax(scores)
z_estimated = heights[peak_index]

print(f"True focus:      {z0:.3f} µm")
print(f"Estimated focus: {z_estimated:.3f} µm")
print(f"Absolute error:  {abs(z_estimated-z0):.3f} µm")

# Visualization
fig, (ax0, ax1) = plt.subplots(1, 2, figsize=(11, 4))

ax0.plot(heights, blur_sigmas, "o-")
ax0.axvline(z0, linestyle="--", label="True focus")
ax0.set_xlabel("Focus height z (µm)")
ax0.set_ylabel("Optical blur σ (px)")
ax0.legend()
ax0.grid(alpha=0.2)

ax1.plot(heights, scores, "o-", label="LoG score")
ax1.axvline(z0, linestyle="--", label="True focus")
ax1.axvline(
    z_estimated,
    linestyle=":",
    label="Estimated focus"
)
ax1.set_xlabel("Focus height z (µm)")
ax1.set_ylabel("Mean squared LoG response")
ax1.legend()
ax1.grid(alpha=0.2)

plt.tight_layout()
plt.show()