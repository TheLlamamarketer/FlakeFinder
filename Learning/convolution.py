import matplotlib.pyplot as plt
import numpy as np


x = np.array([2, 3, 1, 2, 3, 9, 11, 10, 9, 11])
h = np.array([1/3, 1/3, 1/3]) # kernel for moving average

M = len(h)
N = len(x)
K = N - M + 1

y = np.empty(K)

for k in range(K):
    y[k] = np.sum(x[k:k+M]*h[::-1])
    
print(y)


fig, (ax1, ax2, ax3, ax4) = plt.subplots(4, 1, sharex=True)

shift = 0
colors = dict(cmap="viridis", vmin=0, vmax=max(x))

centers = np.arange(K) + (M - 1) / 2


ax1.imshow([h], **colors)
ax2.imshow([x], **colors)
ax3.imshow([y], **colors)
ax4.stem(centers, y)
ax4.grid()

ax1.set_xlim(-0.5, N + .5)

plt.tight_layout()
plt.show()
