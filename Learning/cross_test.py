import matplotlib.pyplot as plt
import numpy as np
from scipy.ndimage import gaussian_laplace, convolve1d
from numba import njit
import timeit


@njit
def gaussian(s):
    r = int(np.ceil(4*s))
    offset = np.arange(-r, r + 1)
    g = np.exp(- (offset**2) / (2 * s**2))
    return  g / np.sum(g)
 
@njit
def gaussian_2_deriv(s):
    r = int(np.ceil(4*s))
    offset = np.arange(-r, r + 1)
    return (offset**2 - s**2) * gaussian(s) / s**4


@njit
def reflect_index(i, n):
    if n == 1:
        return 0

    period = 2 * (n - 1)
    i %= period
    
    if i >= n:
        i = period - i
        
    return i

@njit(boundscheck=True)
def pad_reflect(image, p, axis):
    H, W = image.shape

    if axis == 0:
        padded = np.empty((H + 2*p, W), dtype=image.dtype)
        indicies = np.empty(W+2*p, dtype=np.int64)
        for j in range(W + 2*p):
            indicies[j] = reflect_index(j - p, W)
        for i in range(H + 2*p):
            for j in range(W + 2*p):
                padded[i, j] = image[i, indicies[j]]
                
    else:
        padded = np.empty((H, W + 2*p), dtype=image.dtype)
        padded[:, p:p+W] = image

        for i in range(H):
            for j in range(p):
                padded[i, j] = 1

    return padded


@njit(fastmath=True)
def convolve_LoG(image, g, g2, s):
    H, W = image.shape
    k = len(g2)
    p = k // 2
        
    padded = pad_reflect(image, p, 0)
    output_H = np.empty_like(image)
    output_W = np.empty_like(image)
    output = np.zeros_like(image)
    
    for i in range(H):
        for j in range(W):
            pad = padded[i+p, j]
            output_H[i, j] = pad* g2[p]
            output_W[i, j] = pad* g[p]
            
        for m in range(p):
            for j in range(W):
                pad_intr = padded[i+m, j] + padded[i + k - 1 - m, j]
                output_H[i, j] += (pad_intr) * g2[m]
                output_W[i, j] += (pad_intr) * g[m]
        
    output_H = pad_reflect(output_H, p, 1)
    output_W = pad_reflect(output_W, p, 1)
    
    for i in range(H):
        for m in range(k):
            for j in range(W):
                output[i, j] += output_H[i, j+m] * g[m]
                output[i, j] += output_W[i, j+m] * g2[m]
    output *= s**2
    return output
 






def convolve_LoG_scipy(image, s):
    g = gaussian(s)
    g2 = gaussian_2_deriv(s)
    g2 -= np.mean(g2)

    term_g2 = convolve1d(image, g2, axis=0, mode="mirror")
    term_g2 = convolve1d(term_g2, g, axis=1, mode="mirror")
    term_g = convolve1d(image, g, axis=0, mode="mirror")
    term_g = convolve1d(term_g, g2, axis=1, mode="mirror")

    return s**2 * (term_g2 + term_g)





def convolve_2d(image, kernel):
    k = kernel.shape[0]
    H, W = image.shape
    
    p = k // 2
    
    padded = np.pad(image, p, mode="reflect")
    output = np.empty((H, W))
    for i in range(H):
        for j in range(W):
            patch = padded[i:i+k, j:j+k]
            output[i, j] = np.sum(patch * kernel[::-1, ::-1])
    return output

def blur_function(s, z, z0, k):
    return np.sqrt(s**2 + k * (z - z0)**2)

image_size = 211
arm_length = 141
arm_width = 31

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

s = 4
g = gaussian(s)
g2 = gaussian_2_deriv(s)
g2 -= np.mean(g2)

blurred = convolve_2d(image, np.outer(g, g))

response = convolve_LoG(blurred, g, g2, s)

focus_score = np.mean(response**2)




n = 500
repeats = 10

# Warm-up
convolve_LoG(image, g, g2, s)
convolve_LoG_scipy(image, s)

times_numba = np.array(timeit.repeat(
    lambda: convolve_LoG(image, g, g2, s),
    number=n,
    repeat=repeats
)) / n * 1000

times_scipy = np.array(timeit.repeat(
    lambda: convolve_LoG_scipy(image, s),
    number=n,
    repeat=repeats
)) / n * 1000

for name, times in [
    ("Numba", times_numba),
    ("SciPy", times_scipy)
]:
    print(f"\n{name}:")
    print(f"Minimum: {np.min(times):.3f} ms")
    print(f"Median:  {np.median(times):.3f} ms")
    print(f"Mean:    {np.mean(times):.3f} ms")
    print(f"Std:     {np.std(times):.3f} ms")
    print(f"Maximum: {np.max(times):.3f} ms")


plt.boxplot(
    [times_numba, times_scipy],
    tick_labels=["Numba", "SciPy"]
)

plt.ylabel("Execution time [ms]")
plt.grid(axis="y")
plt.show()




fig, axs = plt.subplots(1, 3, figsize=(10, 5))
axs[0].imshow(blurred)
axs[0].set_title("Blurred image")

axs[1].imshow(response)
axs[1].set_title("LoG response")

response2 = gaussian_laplace(blurred, s)

axs[2].imshow(response2)
axs[2].set_title("LoG response2")

axs[0].set_aspect("equal")
plt.tight_layout()
plt.close()

"""
z0 = 1.3
dz = 1
k = 0.09
s0 = 2
heights = np.arange(-5*dz, 5*dz + dz, dz)

scores = []

for z in heights:
    sigma = blur_function(s0, z, z0, k)
    image_blurred = convolve_2d(image, np.outer(gaussian(sigma), gaussian(sigma)))
    image_blurred += np.random.normal(0, 0.5, size=image_blurred.shape)
    
    response = convolve_2d(image_blurred, kernel_2d)
    focus_score = np.mean(response**2)
    scores.append(focus_score)
    
plt.plot(heights, scores, "o-")
plt.axvline(z0, linestyle="--", label="True focus")
plt.xlabel("Focus position z")
plt.ylabel("Mean squared LoG response")
plt.legend()
plt.tight_layout()
plt.show()"""