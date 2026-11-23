import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
import numpy as np

def gaussian(s):
    r = int(np.ceil(4*s))
    offset = np.arange(-r, r + 1)
    g = np.exp(- (offset**2) / (2 * s**2))
    return  g / np.sum(g)

def gaussian_2_deriv(s):
    r = int(np.ceil(4*s))
    offset = np.arange(-r, r + 1)
    return (offset**2 - s**2) * gaussian(s) / s**4
    
def convolve_2d(image, kernel):
    k = kernel.shape[0]
    H, W = image.shape
    
    p = k // 2
    
    padded = np.pad(image, p, mode="reflect")
    output = np.empty((H, W))
    for i in range(output.shape[0]):
        for j in range(output.shape[1]):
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

blurred = convolve_2d(image, np.outer(g, g))

kernel_2d = np.outer(g2, g) + np.outer(g, g2)
kernel_2d -= kernel_2d.mean()
response = convolve_2d(blurred, kernel_2d)

focus_score = np.mean(response**2)

fig, axs = plt.subplots(1, 2, figsize=(10, 5))
axs[0].imshow(blurred)
axs[0].set_title("Blurred image")

axs[1].imshow(response)
axs[1].set_title("LoG response")

axs[0].set_aspect("equal")
plt.tight_layout()
plt.close()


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
plt.show()