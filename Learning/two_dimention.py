import matplotlib.pyplot as plt
import numpy as np

T = np.array([
    0, 1, 0,
    1, 1, 1,
    0, 1, 0
])

T = np.zeros((9, 9))
for i in range(9):
    if i in (3, 4, 5):
        T[i, :] = 5
    else:
        T[i, 3:6] = 5

H_t, W_t = T.shape

I = np.array([
    [0, 0, 1, 0, 1, 0],
    [1, 0, 1, 1, 1, 1],
    [0, 1, 0, 0, 1, 0],
    [1, 1, 1, 1, 0, 0],
    [0, 1, 0, 0, 0, 0]
])

I = np.random.randint(0, 2, size=(8, 8))
I = np.zeros((40, 50))

H_x, W_x = I.shape
N = H_x - H_t + 1
M = W_x - W_t + 1

indices = [
    (np.random.randint(N), np.random.randint(M))
    for _ in range(3)
]

I[indices[0][0]:indices[0][0]+H_t, indices[0][1]:indices[0][1]+W_t] += T
I[indices[1][0]:indices[1][0]+H_t, indices[1][1]:indices[1][1]+W_t] += T
I[indices[2][0]:indices[2][0]+H_t, indices[2][1]:indices[2][1]+W_t] += T

I += np.random.randint(0, 3, size=I.shape)*0


T_mean = np.mean(T)
V = T - T_mean
v2 = np.sum(V**2)

tau = 0.65 # threshold of minimum score required for adequate fits
d_tau = 6 # minimum distance between maxima


maxima = []
maxima_centered = []

C = np.zeros((N, M))
for r in range(N):
    for c in range(M):
        
        W = I[r:r + H_t, c:c + W_t]
        U = W - np.mean(W)
        dem = np.sqrt(np.sum(U**2)*v2)
        
        C[r, c] = np.sum(U*V)/dem if not dem == 0 else np.nan

candidates = np.argwhere(np.isfinite(C) & (C >= tau))
candidates = sorted(candidates, key=lambda p: C[tuple(p)], reverse=True)

maxima = []
maxima_centered = []

for r, c in candidates:
    if all(np.hypot(r - mr, c - mc) >= d_tau for mr, mc in maxima):
        maxima.append((r, c))
        

if not maxima:
    print("No maxima found.")
else:
    maxima = np.asarray(maxima, dtype=float)
    max_r = maxima[:, 0]
    max_c = maxima[:, 1]

    maxima_centered = maxima + np.array(
        [(H_t - 1) / 2, (W_t - 1) / 2]
    )
    print(f"locations: {maxima.tolist()}")

fig, axes = plt.subplots(1, 3, figsize=(16, 4), constrained_layout=True)

axes[0].imshow(T, cmap="viridis", vmin=0, vmax=np.max(I), interpolation="nearest")
axes[0].set_title("Template")

axes[1].imshow(I, cmap="viridis", vmin=0, vmax=np.max(I), interpolation="nearest")
axes[1].set_title("Image")
axes[1].plot(
    maxima_centered[:, 1], maxima_centered[:, 0],
    marker="+", color="red", markersize=18, markeredgewidth=2, linestyle="None"
)

score_colors = plt.get_cmap("coolwarm").copy()
score_colors.set_bad("lightgray")  # Undefined scores (NaN).
score_plot = axes[2].imshow(
    C, cmap=score_colors, vmin=-1, vmax=1, interpolation="nearest"
)
axes[2].set_title("Normalized correlation")
fig.colorbar(score_plot, ax=axes[2], label="Score")

for ax, data in zip(axes, (T, I, C)):
    ax.set_xlabel("Column")
    ax.set_ylabel("Row")

axes[2].set_xlabel("Patch start column")
axes[2].set_ylabel("Patch start row")



plt.show()
