# FlakeFinder formulas and scientific models

This reference covers the main models implemented in the repository, from camera measurements and focus to thin-film optics and flake detection. Some equations describe the acquisition workflow. Others are offline comparisons or research prototypes. [Method registry](../flakefinder/methods.json) · [Scientific evidence and validation](scientific_evidence.md)

**Notation.** $I$ is image intensity in digital numbers (DN) unless otherwise specified, $c$ is an RGB channel, $t$ is exposure, and $Z$ is stage focus height. The optical solvers use µm for wavelength and length. Contrast $C$ is a fraction. Its displayed value $100C$ is a percentage, and differences between displayed values are percentage points (pp).

## 1. Camera response, averaging and illumination correction

| Purpose | Implementation and formula |
|---|---|
| Exposure and white-balance calibration | $I_c(t)=\operatorname{clip}_{[0,255]}[b_c+t_{\rm ms}g_cL_c]$. $b_c$ is the camera offset, $L_c$ is the incident channel signal, and $g_c$ is effective radiometric gain, which can include white balance. The narrowband audit compares dark-subtracted origin-constrained fits with free-intercept fits and rejects clipped or inconsistent levels. Slope contrast is $s_{\rm flake}/s_{\rm oxide}-1$. Scene 80 is the quantitative acquisition profile, with linearity checked in the usable range. [Camera model](../flakefinder/optics/camera_response.py) · [Exposure audit](../tools/lab/dec21_narrowband_audit.py) |
| Optional camera-processing model | $J_c=\max(g_c I_c,0)^{1/\gamma}$, then $I'_c=J_c+k[J_c-G_\sigma*J_c]+b_c$. The extra term is unsharp masking. This model is an opt-in simulation of camera processing. [Camera response](../flakefinder/optics/camera_response.py) |
| Repeated-frame noise | Average registered frames as $\bar I=N^{-1}\sum_j I_j$. Independent equal-variance temporal noise gives $\sigma_{\bar I}=\sigma_I/\sqrt N$. Drift, clipping and specimen-fixed texture require separate checks. The mosaic replay propagates camera-floor and clipped masks into the average. [Noise replay](../flakefinder/analysis/replay_noise_and_color.py) · [Burst comparison](../tools/lab/offline_mosaic_replay.py) |
| Flat-field calibration from stage dithers | For one specimen point seen at sensor locations $u_i,u_j$, fit $\log[(I_i-D_i)/(I_j-D_j)]\simeq b(u_i)-b(u_j)$. Compare radial $b=a_1r^2+a_2r^4$ with a 2D polynomial through degree four. Apply inverse gain $e^{-b(u)}$ to dark-subtracted intensity. Registered overlaps separate sensor shading from specimen texture. Shared and per-channel fits are compared, and the applied map depends on the optical profile. [Overlap flat-field](../flakefinder/workflows/flatfield_review.py) |
| Oxide referencing and signed contrast | $C_c(x,y)=[I_c(x,y)-B_c(x,y)]/B_c(x,y)$ with $B_c$ measured or estimated on neighboring oxide. Implementations use local ROI medians, a robust RGB plane or quadratic surface, and local interpolation. A common multiplicative gain cancels when comparing linear, offset-corrected signals within one channel. [Layer-region method](layer_region_method.md) · [Detector ablation](../results/offline-optics-followup/README.md#empirical-color-and-region-detection) |

## 2. Focus, stage coordinates and mosaics

| Purpose | Implementation and formula |
|---|---|
| Focus score from a native ROI | The working cross-focus score is Laplacian-of-Gaussian energy $S(Z)=\langle[\nabla^2(G_\sigma*I_Z)]^2\rangle_{\rm interior}$. The repository also implements Tenengrad $\langle I_x^2+I_y^2\rangle$ with Sobel derivatives, variance of the discrete Laplacian, and Brenner $\langle[I(x+2,y)-I(x,y)]^2\rangle$. [LoG implementation](../flakefinder/imaging/log_backends.py) · [Alternative focus scores](../flakefinder/imaging/focus.py) |
| Focus peak and uncertainty | Fit $S(Z)=a(Z-Z_0)^2+b(Z-Z_0)+c$ near the sampled maximum and take $Z_*=Z_0-b/(2a)$. Repeats contribute median scores and median measured heights. Acceptance checks peak prominence, concavity and neighboring Z support. The reported uncertainty has a sample-spacing floor $\Delta Z/\sqrt{12}$ and incorporates fit and readback variation. It describes local estimator precision. [Peak estimator](../flakefinder/imaging/focus.py) |
| Comparative focus-curve shapes | Offline fits compare polynomials, $S=B+A\exp[-(Z-Z_*)^2/(2w^2)]$, and the edge-energy form $S=B+A[1+((Z-Z_*)/w)^2]^{-3/2}$. These compare peak location and sampling sensitivity across channels. [Focus benchmark](../flakefinder/analysis/autofocus_benchmark.py) · [RGB focus replay](../flakefinder/analysis/rgb_focus.py) |
| Pixel-to-stage calibration | For a pixel offset $\Delta \mathbf u$, $\Delta\mathbf X=M\Delta\mathbf u$ with a measured $2\times2$ objective-specific matrix in µm/px. Pixel area is $\lvert\det M\rvert$. For a camera normal $\mathbf n$, the physical unit normal is $M^{-T}\mathbf n/\lVert M^{-T}\mathbf n\rVert$, with normal distance per camera pixel $1/\lVert M^{-T}\mathbf n\rVert$. [Stage geometry](../flakefinder/calibration/geometry.py) · [Edge geometry](../flakefinder/optics/directional.py) |
| Fiducials and in-plane orientation | Gold crosses use image template matching. Square-grid orientation uses $\hat\theta=\tfrac14\arg\langle e^{4i\theta_k}\rangle$ over nearby center-to-center directions, followed by a lattice fit $\mathbf u_{ij}=\mathbf u_0+i\mathbf a+j\mathbf b$. The fourfold factor gives orientation modulo 90°. [Cross detector](../flakefinder/calibration/crosses.py) · [Lattice fit](../flakefinder/calibration/geometry.py) |
| Chip focus surface | Robust plane $Z=a(X-X_0)+b(Y-Y_0)+c$, with accepted reference heights weighted by $1/\sigma_i^2$. Offline comparisons include a quadratic surface and triangle-based piecewise linear interpolation. The drift-corrected variants subtract the interpolated change in a repeatedly measured reference cross before fitting. [Robust plane](../flakefinder/calibration/geometry.py) · [Surface comparison](../flakefinder/calibration/surface_models.py) |
| Overlap registration and objective transfer | Stage readback seeds matching. Patch correlation constrains shifts between overlapping tiles. The mosaic replay estimates per-tile corrections $d_i$ by minimizing $\sum_{ij}\lVert d_j-d_i-\Delta_{ij}\rVert^2+\lambda\sum_i\lVert d_i\rVert^2$. Other paths use phase correlation for translations and SIFT correspondences plus a RANSAC partial affine fit $\mathbf u'=sR\mathbf u+\mathbf t$ across objectives. [Tile registration](../flakefinder/analysis/overlap_registration.py) · [Mosaic replay](../tools/lab/offline_mosaic_replay.py) · [Cross-objective registration](../flakefinder/detection/compare_views.py) |

## 3. Forward optics and spectral color

### Planar thin-film reflection

For a conserved transverse optical coordinate $q=n_0\sin\theta_0$, define the reduced longitudinal wave number $k_j=\sqrt{n_j^2-q^2}$. Optical admittances are $Y_j^{(s)}=k_j$ and $Y_j^{(p)}=n_j^2/k_j$ using tangential electric fields. The interface coefficient is $r_{ij}=(Y_i-Y_j)/(Y_i+Y_j)$. The multilayer solver starts at the deepest interface and recurses toward air:

$$
r_{\rm eff}=\frac{r_{ij}+r_{\rm deeper}e^{4\pi i k_jd_j/\lambda}}
                  {1+r_{ij}r_{\rm deeper}e^{4\pi i k_jd_j/\lambda}},
\qquad R=|r_{\rm eff}|^2 .
$$

The independent implementation multiplies layer characteristic matrices with diagonal $\cos\delta_j$ and off-diagonal entries $-i\sin\delta_j/Y_j$ and $-iY_j\sin\delta_j$, where $\delta_j=2\pi k_jd_j/\lambda$. The convention is passive $n+i\kappa$ with forward $e^{ikz}$. The WSe₂ prior uses layer-specific Hsu indices, 0.70 nm per layer, a nominal 90 nm SiO₂ film, and tabulated Si. Silica uses $n^2=1+\sum_j B_j\lambda^2/(\lambda^2-C_j^2)$. The separate Au cross model permits an adhesion layer and includes phase from elevation above the adjacent oxide reference plane. [Fresnel stacks](../flakefinder/optics/fresnel.py) · [Independent matrix check](../tools/lab/offline_optical_transfer.py)

### Source, filter and camera integration

With nonnegative spectral/source/polarization weights, the pre-camera channel response of specimen $m$ is

$$
L_{m,c}=\sum_{\lambda,q,p}w_c(\lambda)w(q)w(p)R_m(\lambda,q,p),
\qquad
C_c=\frac{L_{{\rm flake},c}}{L_{{\rm oxide},c}}-1 .
$$

Spectral quadrature weights include lamp spectrum, filter transmission, camera response and wavelength bin width. Source averaging is over illumination angles, typically sampled over a circular pupil area. Bare oxide and flake intensities are integrated separately before their ratio. The nominal WSe₂ sign discrepancy remains unresolved. Bounds on visible leakage and local-reference error are calculated without adjusting dielectric constants. Historical three-wavelength RGB visualizations are approximate diagnostics. [Spectral quadrature](../flakefinder/optics/diffraction.py) · [No-fit optical bounds](../results/offline-mosaic-replay/README.md#physical-optical-discriminants)

**Stack sensitivity and historical fitted variants.** The current sensitivity studies vary SiO₂ thickness, illumination cone, surface residue or a buried gap with fixed literature WSe₂ indices. Earlier search variants also used $n_{\rm fit}=\sqrt{1+a\,\mathrm{Re}\chi+i b\,\mathrm{Im}\chi}$, with $\chi=n_{\rm lit}^2(\lambda+\Delta\lambda)-1$, and a clipped log-iris cone law ${\rm NA}(D)=\operatorname{clip}({\rm NA}_0+k\log(D/2.4))$. A shared stray-light pedestal equal to a fraction $\eta$ of the oxide signal gives $C'=C/(1+\eta)$. These historical fits were exploratory. In the fixed-stack leakage check, $C_{\rm mix}=(1-f)C_{\rm band}+fC_{\rm leak}$, where $f$ is the fraction of detected **oxide** signal from the leak. The most favorable in-band and out-of-band contrasts bound how much leak would be needed. [Historical model search](../tools/lab/dec21_model_iterations.py) · [Constrained stack comparison](../tools/lab/offline_optical_transfer.py) · [Leakage discriminants](../tools/lab/offline_optical_discriminants.py)

## 4. Diffraction, fringes and signed defocus

**Scalar Abbe imaging.** The object is a complex reflectivity map $r_{\lambda,\mathbf q}(\mathbf x)$. For spatial frequency $\mathbf f$, the circular pupil transfer is

$$
H_\lambda(\mathbf f,Z)=
\mathbf 1_{\lVert \mathbf f\rVert\le {\rm NA}/\lambda}
\exp\!\left(2\pi i\left[
Z\left(\sqrt{(n/\lambda)^2-\lVert \mathbf f\rVert^2}-n/\lambda\right)+W(\mathbf f)
\right]\right).
$$

Here $W$ is an optional pupil phase in waves, with astigmatism, coma and spherical terms. Each illumination direction shifts the sampled pupil by $\mathbf q/\lambda$. The model propagates the complex field and then sums intensities:

$$
I_\lambda(\mathbf x,Z)=
\sum_{\mathbf q}w_{\mathbf q}
\left|\mathcal F^{-1}\!\left[
H_\lambda(\mathbf f+\mathbf q/\lambda,Z)\,
\mathcal F\{r_{\lambda,\mathbf q}\}(\mathbf f)\right]\right|^2 .
$$

The FFT implementation averages fine-grid intensity over detector pixels. Broadband images can integrate these predictions using the spectral weights above. Source cone and objective NA are distinct. A mechanical iris diameter has no universal NA conversion. [Abbe model and pupil](../flakefinder/optics/diffraction.py) · [Shared physical fits](../flakefinder/optics/research_physical.py)

**Conditional edge model.** When the plateaus are taken from the image, the reference field is 1 and the other field is $\sqrt{I_2/I_1}\,e^{i\phi}$. Let $\Delta=\sqrt{I_2/I_1}\,e^{i\phi}-1$. For precomputed normalized edge terms $A,B$, the predicted contrast profile is $I/I_1-1=2\operatorname{Re}(A\Delta)+B|\Delta|^2$. A shared optical path offset can contribute phase $2\pi\,{\rm OPD}/\lambda$. With measured plateaus this tests the spatial fringe shape separately from material reflectance. [Angle-resolved edge basis](../flakefinder/optics/directional_physics.py) · [Fringe transfer replay](../tools/lab/offline_fringe_transfer.py)

**Empirical fringe and focus baselines.** Compare a blurred step $P\Phi[(x-x_0)/w]$, where $\Phi$ is the standard normal CDF and $P$ is the measured plateau step, with a damped fringe:

$$
C(x)=P\Phi\!\left(\frac{u}{\sqrt{w_0^2+(w_ZZ)^2}}\right)
+e^{-u^2/(2s^2)}e^{-k\max(D-1.2,0)}
\left[(a+bZ)\sin(2\pi u/T)+(c+dZ)\cos(2\pi u/T)\right],
\qquad u=x-x_0 .
$$

$D$ is iris diameter in mm. The profile library also uses shape-preserving cubic interpolation along measured Z, with a directional basis $I_0+U\cos\alpha+V\sin\alpha+Q\cos2\alpha$ and an optional $\sin2\alpha$ term. A bounded match minimizes squared residual over Z and, in some variants, a common image shift or gain/offset. A broad, boundary or competing minimum can reject the result. [Empirical fringes](../tools/lab/offline_fringe_transfer.py) · [Directional interpolation](../flakefinder/optics/directional.py) · [Single-image defocus matching](../flakefinder/optics/defocus_estimation.py)

## 5. Empirical color, layer classification and flake proposals

| Purpose | Implementation and formula |
|---|---|
| Aperture color interpolation | Compare a constant, $C_c(D)=a_c+b_c\log(D/2.4)$, and $C_c(D)=a_c+b_cD^2/(D^2+2.4^2)$, with $D$ in mm. Coefficients depend on objective, channel and provisional layer. Whole apertures are omitted in the replay. [Aperture color replay](../tools/lab/offline_color_transfer.py) |
| Registered photograph transfer | A recorded field supplies the spatial content through a measured warp. Color adjustment uses registered oxide and camera settings. This benchmark measures transfer of a photographed specimen. The forward optical image model starts from material labels and reflectivity. [Transfer and forward benchmarks](../results/2026-12-17/README.md#independent-audit-of-the-december-21-optical-analysis) |
| Layer-color classification | For RGB contrast vector $\mathbf C$, score candidate layer $\ell$ by $d_\ell^2=(\mathbf C-\boldsymbol\mu_\ell)^T\Sigma_\ell^{-1}(\mathbf C-\boldsymbol\mu_\ell)$. Normalize by an empirical cutoff and require separation from the next class. Means/covariances come from annotated interiors. Alternatives include Euclidean color distance and exploratory k-means on substrate-relative RGB. Cluster IDs require independent layer evidence. [Region classifier](../flakefinder/detection/region_layer_map.py) · [Unsupervised SiO₂ replay](../flakefinder/detection/sio2_regions.py) |
| Region construction | The layer-map path fills small enclosed holes, erodes to broad cores, and uses distance-transform watershed to separate connected regions. The experimental mosaic path uses chromatic hysteresis, morphology, physical size gates and region RGB medians. Default gates are 5 µm axial extent and 5 µm² support. Registered overlapping masks are merged by union after corroboration. [Layer-map geometry](layer_region_method.md#region-geometry) · [Mosaic proposals](../tools/lab/mosaic_regions.py) |
| Mosaic chromatic comparisons | For smoothed relative RGB $(r,g,b)$, compare scores $-r$, $\min(g-r,-2r)$, $\sqrt{(r-g)^2+(r+g-2b)^2/3}$, and $\min(\max((g+b)/2-r,\ g-(r+b)/2),\ 2\max(g,b))$. The last expression tests two color directions and admits green-dominant regions with positive red contrast. Weak support grows from a stronger color core. Revisit priority uses median strength divided by region dispersion with a floor. [Mosaic proposal scores](../tools/lab/mosaic_regions.py) · [Sensitivity and revisit results](../results/offline-mosaic-replay/README.md) |

## 6. Common scientific comparisons

| Quantity | Definition and use |
|---|---|
| Signed prediction residual and RMS | $e_i=\hat y_i-y_i$, ${\rm RMS}=\sqrt{\langle e_i^2\rangle}$. Retain sign for systematic shifts and use RMS for aggregate comparison in the same units. Omit whole wavelengths, apertures, visits or orientations as appropriate. [Stack validation](../results/offline-optics-followup/README.md#physical-stack-and-radiometry) |
| Layer separability | A channel gap is $\Delta C=C_2-C_1$. The audit divides its magnitude by pooled temporal or spatial noise, $\sigma_{\rm pool}=\sqrt{(\sigma_1^2+\sigma_2^2)/2}$, and reports oxide variation separately. ROI repeat noise and within-field pixel variation answer different questions. [Layer separability audit](../tools/lab/dec21_optical_audit.py) |
| Fringe mismatch | Measure excursion relative to the plateaus, extrema positions, widths at half prominence and amplitude asymmetry. This distinguishes a wrong plateau, a shifted or broadened fringe, and a wrong fringe amplitude. [Fringe metrics](../flakefinder/optics/edge_profiles.py) · [Conditional holdouts](../results/offline-optics-followup/README.md#conditional-diffraction-and-geometry-transfer) |
| Mask overlap and candidate burden | Intersection-over-union is $\lvert A\cap B\rvert/\lvert A\cup B\rvert$ after registration. Interior recall is the recovered fraction of a verified mask. False-proposal density requires known negative area and is candidates per valid mm². Counts from unlabelled mosaics measure review workload. [Mosaic review and results](../results/offline-mosaic-replay/README.md) |
