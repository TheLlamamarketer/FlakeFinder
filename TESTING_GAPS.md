# Remaining hardware evidence gaps

17 November 2026. This ledger separates reported demonstrations, saved observations, implementation coverage and unverified behavior. See [TESTING_REVIEW.md](TESTING_REVIEW.md) for source/report citations and [TESTING_PLAN.md](TESTING_PLAN.md) for proposed experiments. No new hardware tests ran during this audit.

## Already established — do not rediscover routinely

| Capability | Evidence | Limit |
|---|---|---|
| Physical DS-Fi3 acquisition and original image saving | Earlier raw/pixel comparisons; new viewer and acquisition outputs | Not a guarantee of uninterrupted operation |
| Z access via generated NikonLv and Dispatch | Six successful reports across three new comparisons | Static reads alone do not prove freshness |
| Z relative movement in both directions | User reports +1 µm: 78.15→79.15; −1 µm: 79.15→78.15, unchanged XY; confirms arguments `1`, then `-1` | Exact called function still unspecified; wrapper versus direct COM affects raw arguments; not independent metrology |
| Tango read access | New COM7 result `[54.598,27.6277]` | Current readback only; no new displacement calibration |
| Local storage advantage over network repository | Twelve identical readbacks; large write-time difference | Short benchmark, not sustained recording certification |
| Camera acquisition in fresh processes after soak failure | Two successful short reopens | Does not prove every native resource was cleanly released |
| Bounded image retention and RAM over observed short intervals | ~71.6 MB main new visit; soak RSS ~138–140 MB before crash | Full-duration memory stability unresolved |
| Live viewer operation and explicit snapshot | Two completed viewer sessions; one completed snapshot | Not a motion synchronization test |

## Missing versus inadequate tests

| Capability/question | Classification | Why it remains open | Next evidence |
|---|---|---|---|
| Exact minimal working Z startup and command sequence | Inadequate record, not wholly missing behavior | Broad diagnostics omit the actual successful NikonFocus sequence; software-state changes not annotated | Z1; S1 if needed |
| Repeatable bidirectional relative motion | Demonstrated once by operator; repeated experiment missing | No repeated timestamped pairs/return errors | Z1, three pairs |
| Command-unit versus readback-unit contract | Existing implementation/test inadequate | New wrapper uses one scale; working old code uses asymmetric conversion | Preserve exact ±1 command arguments; revise contract and mock before automation |
| Absolute Z positioning | Not established by the supplied ±1 relative experiment | Presence of MoveZAbsolute is not a demonstrated call | Later separately authorized tiny absolute-target test after unit review; not a prerequisite for relative baseline |
| Displacement agreement with command | Partly demonstrated at controller-readback level | Reported ±1 result, no repeated errors/resolution ledger | Z1 |
| Independent physical Z accuracy | Genuinely missing | Controller reporting its own target is not an independent distance reference | Later traceable displacement/optical reference suited to required precision |
| Movement completion | Code exists; hardware validation inadequate | `wait_at` mocks do not demonstrate real drive timing; current unit mismatch undermines wrapper comparison | Z1 timestamps/stable readback |
| Optical settling and exposure-after-move association | Genuinely missing physical evidence | Fresh-frame helper timing has no motion or optical ground truth | F1 consecutive ROI observations after logged movement |
| XY/Z coordinate consistency | Operator observed unchanged XY; joint timestamped test missing | `XYZPosition` calls XYPosition twice, so its X/Y are not one atomic sample; axes read sequentially | Z1 start/end with timestamps; no claim of simultaneous XYZ |
| Concurrent Z control and camera acquisition | Genuinely missing | Separate successes and presence of Nikon processes do not establish safe sharing | F1 after independent checks |
| Long camera reliability | Tested but failed | Soak native crash; earlier SDK -10 remains a separate unresolved event | C1 short controlled path, then longer confirmation |
| Z-watch process stability | Tested but failed in one state | Repeated unavailable-instrument exceptions followed by access violation | S1 plus controlled instrumentation comparison; preserve first distinct error |
| Native crash cause | Genuinely unresolved | Fatal traces near periodic 30 s dumps; Python stack location is not native root cause | Controlled one-factor comparisons; native fault detail if reproducible |
| Software state before/after tests | Partial/inadequate | Process lists and COM flags exist, but operator actions, ownership and restored state are incomplete | All proposed summaries |
| Recovery after failure | Partial | Short camera reopens pass; user confirms opening NIS or changing its microscope connection before Z-watch recovery; exact action and causal mechanism unresolved | C1 single reopen; S1 controlled state transition |
| Z abort, limits, speed and collision protection | Not physically validated here | Methods/configuration exist; old abort/speed helpers have suspicious method/name differences; reported limits are not specimen clearance | Review methods and separate operator-approved safety validation; do not test by approaching limits |
| Real focus curve and focus-height uncertainty | Proposed test exists; no new dataset | New results contain stationary metrics, not a height-indexed cross sweep | F1 |
| Optimal Gaussian derivative sigma | Missing empirical focus-stack evidence | Synthetic blur experiments cannot determine optimum on real Z acquisition | Offline fixed-ROI comparison on F1 repeats |
| Cross-grid registration, per-objective planes and sample tilt | No new validated physical result | No cross-height map with measured coordinates/uncertainties | Defer until single-site focus is repeatable |
| µm/pixel and objective metadata calibration | Still unverified for active optical path | Approximate cross dimensions and historical config are insufficient | Later measured scale/export checked against actual objective/camera mode |
| Rotation/transfer-stage automation | Outside this audit's validation scope | LabVIEW inventory is architectural evidence only | Continue the separately scoped LabVIEW capability analysis when approved |

## Questions that matter before implementation

1. Which exact function received the confirmed arguments `1` and `-1`: NikonFocus.MoveZRelative or the direct COM method?
2. The user confirmed a Nikon software-state change between the failed 15:16 watch and successful 15:17 watch. Was that opening NIS, changing its microscope connection, or both? Does access persist after closing NIS once initialized? The latter needs a controlled read-only comparison, not an assumption.
3. What focus-height repeatability is needed for the first intended experiment? Without a requirement, measured spread can be reported but a precision acceptance threshold would be arbitrary.

The most useful next step is a short recorded repeat of the working Z behavior and an independent controlled camera stream. More broad COM property enumeration would add little evidence at this point.
