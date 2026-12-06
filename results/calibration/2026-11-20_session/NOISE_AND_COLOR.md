# Focus robustness and RGB channel differences

The fast 50× grid's saved images reveal two effects. Increasing the LoG filter scale preserved focus fits under injected noise and shifted the clean-data peaks. Measuring each RGB channel independently exposed a repeatable **0.60 µm median gap between the red and green score peaks** on the archived crosses. That gap is three times the fast recipe's Z spacing.

[Comparison figure](noise_and_color.png) · [Per-sweep results](noise_and_color.json) · [Replay script](../../../flakefinder/analysis/replay_noise_and_color.py)

## Synthetic measurements with known answers

The artificial 192 × 192 RGB fiducial has unequal channel contrasts. At each of 11 heights, spaced by 0.2 µm, the simulator creates two images. The Gaussian blur in each channel grows with distance from its assigned best-focus Z. The control aligns all three focus heights. The displaced case sets red and blue at −0.35 and +0.35 µm relative to green and shifts their edges by opposite translations of 1.25 pixels in X and 0.75 pixels in Y. Each noisy level uses 12 deterministic random seeds and independent additive Gaussian noise in the 8-bit pixel values.

- With aligned, clean channels, the grayscale methods recovered the known focus within **0.008 µm** in this model. In the displaced case they all passed the normal fit checks and missed the central Z by **0.142–0.155 µm**. Independent channel fits recovered the three assigned Z values within **0.015 µm**.
- At 5 digital levels (DN) of added noise, the median of the three channel fits was within **0.009 µm** of the modeled center at the median across 12/12 accepted trials. At 10 DN it accepted **4/12**, mainly because the weaker blue-channel fits failed. The deliberately symmetric offsets give the channel median an advantage in this fixture.
- Gradient phase correlation recovered both injected XY translations within **0.081 pixels** on the clean displaced fixture. At 5 DN, median error was **0.085 px for red** and **0.157 px for blue**. The fixture models lateral displacement within a local region. A field-wide lateral calibration measures changes across field position, including relative magnification. [Nikon’s reference on axial and lateral chromatic aberration](https://www.microscopyu.com/tutorials/chromatic)

## Replay on saved microscope pixels

The replay used **324 scored 512 × 512 crops** from the 18 forward and reverse fine sweeps at the nine fast-grid sites. The lateral check used the central 512 × 512 region in each of the nine verification images. The replay uses the repository LoG and Tenengrad functions and the existing focus fitter. On untouched crops, the σ=1 estimates match the earlier crop replay to the recorded precision. Added noise is a stress test in digital levels and its amplitude is uncalibrated to sensor gain or exposure.

| Added noise SD | LoG σ=1 | LoG σ=1.5 | LoG σ=2 | Tenengrad |
| --- | ---: | ---: | ---: | ---: |
| 0 DN | 18/18 | 18/18 | 18/18 | 18/18 |
| 2 DN | 18/18 | 18/18 | 18/18 | 18/18 |
| 5 DN | 2/18 | 18/18 | 18/18 | 0/18 |
| 10 DN | 0/18 | 18/18 | 18/18 | 0/18 |

- LoG σ=1 and Tenengrad primarily failed because added noise reduced curve prominence. With 10 DN added, σ=1.5 shifted its own clean estimate by **0.020 µm median** and **0.053 µm maximum**. Its clean peaks were **0.057 µm higher at the median** than clean σ=1. For σ=2 the clean shift was **+0.161 µm**. This makes σ=1.5 the closer candidate if robustness becomes important. A metric change would also change the reported height reference.
- A plane fitted to the nine forward crop peaks gave slopes of **−1.012, −0.525 µm/mm** with σ=1 and **−1.003, −0.563 µm/mm** with σ=1.5 in stage X and Y. These are unweighted fits on a 0.4 mm patch. Most of the difference here appears as a common reference-height shift of approximately **+0.060 µm**. Transfer to the outer crosses remains to be measured.
- Red focused **0.600 µm lower than green at the median** across 17 paired fits, and blue focused **0.395 µm lower** across 14. Every accepted comparison had the same sign. The highest-to-lowest channel separation was **0.583 µm at the median** when all three channels fitted. Red and green had median forward/reverse differences of **0.034 and 0.042 µm** respectively when both directions fitted. The pattern measures the colored fiducials through this camera pipeline. Isolating lens aberration calls for a neutral target with shared physical edges across channels.
- The channel median passed only **13/18** untouched sweeps, or both directions at **4/9** sites. The real channel ordering also differed from the symmetric fixture. This limits its suitability as a replacement for the grayscale recipe.
- Apparent red-to-green image displacement was **0.77 px at the median**, mostly in positive X. Blue phase correlation was weak and inconsistent, including negative correlation-response values. A field-wide lateral assessment requires neutral edges at several image positions.

## Reproduce

From the repository root, point the module at the saved fast-grid directory and give it a new output path.

```powershell
python -m flakefinder.analysis.replay_noise_and_color "C:/Users/Alexander/Documents/Uni/Bachelor/FlakeFinder_2026-11-20/take_home/03_fast_3x3" "results/calibration/2026-11-20_session/noise_and_color_repeat.json"
```
