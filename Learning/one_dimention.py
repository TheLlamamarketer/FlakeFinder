import matplotlib.pyplot as plt
import numpy as np

t = np.array([0, 1, 1])
x = np.array([0, 1, 2, 4, 0])
h = np.array([1, 2, 0])

M = len(t)
N = len(x)
K = N - M + 1
r = np.empty(K)
y = np.empty(K)
c = np.empty(K)


t_mean = np.mean(t)
v = t - t_mean
v2 = np.sum(v**2)
for k in range(K):
    w = x[k:k+M]
    w_mean = np.mean(w)
    u = w - w_mean
    u2 = np.sum(u**2)
    rk = np.sum(u*v)/(np.sqrt(u2*v2)) if not u2*v2 == 0 else np.nan

    r[k] = rk
    y[k] = np.sum(w*h[::-1])
    c[k] = np.sum(w*h)

print(r)
print(c)
print(y)

fig, (ax1, ax2, ax3) = plt.subplots(3, 1, sharex=True)

width = len(t)
shift = 0
colors = dict(cmap="viridis", vmin=0, vmax=max(x))

centers = np.arange(K) + (M - 1) / 2


ax1.imshow([t], extent=(shift - 0.5, shift + width - 0.5, 0.5, -0.5), **colors)
ax2.imshow([x], **colors)
ax3.stem(centers, r)
ax3.grid()

ax1.set_xlim(-0.5, N + .5)

plt.tight_layout()
plt.show()
