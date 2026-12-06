# Application architecture

The supported operating mode is a local checkout. `ff.ps1` and `python -m flakefinder` enter the same CLI. Offline commands work with saved measurements or the session database. Live commands submit an allowlisted job to a Windows-local service. No network listener, updater or cloud service is required.

| Component | State and responsibility |
|---|---|
| `flakefinder.service` | Owns one instrument reservation and accepts one live job at a time. Each job runs in a supervised worker bound to a particular service process lifetime. Stationary capture has a watchdog for an unresponsive native call. A failed worker cannot receive a second job. Interrupted jobs are marked failed on the next service startup. |
| `flakefinder.ownership` | SQLite transaction checks process ID and creation time, removes dead memberships and admits the owner and its spawned workers. Participating processes use one arbitration location independent of data roots. |
| `flakefinder.runtime` | Records the workflow journal, serializes operator requests, checks viewer heartbeat at acquisition boundaries and publishes one reduced preview. Grouped coordinated moves reach their completion boundary before acknowledging pause. |
| `flakefinder.observer` | Displays workflow status, segment number, image age, delivered camera fields and available timestamped readbacks. Sends pause, resume, cancel and operator responses. It has no device handles. |
| `flakefinder.hardware` | DS-Fi3 acquisition against the reviewed ABI, installed COM dispatch and read-only optical accessory survey. Tango and bounded Z movement continue through the established adapters in `Nikon_test.calibration`. |
| `flakefinder.imaging` and `flakefinder.calibration` | Pixel validation, native file I/O, focus metrics, geometry and surface models. Compatibility imports preserve existing call sites and module identity. |
| `flakefinder.sessions` | Stores physical chip, mounting, approximate location, optical boundary evidence, fitted surface and holdout results in SQLite. Separate mount IDs preserve repeated placements of the same chip. |
| `flakefinder.detection` and `optical_model` | Analyze saved pixels and evaluate optical hypotheses. Runtime acquisition has no dependency on the learning tree. |

## Storage contracts

Scientific TIFFs carry delivered frame metadata and retain native pixel type, dimensions and channel interpretation. New capture runs also write an adjacent JSON record and an append-only event journal. Older workflows retain their native manifests and optical-profile checks. Archives remain readable through the historical readers. The scientific method registry records scope and evidence. [Method registry](../flakefinder/methods.json)

The local operational database belongs to the Windows account under LocalAppData/FlakeFinder. It contains service identity, run state, viewer activity, operator prompts and one JPEG display frame. The dataset itself belongs in the configured data root. A job's CLI arguments, source journals and quality flags provide the link between operation and analysis. Backup scientific data separately from the ephemeral service database.

## Qualification boundary

The manual viewer owns its established camera/stage workers under the service reservation. Experiment workflows reuse the existing acquisition path and publish delivered pixels to a separate observer. The previous manual GUI still has its own lifecycle. A live manual window occupies the reservation until it closes. Historical specialist commands that have not been adapted retain their original operating procedure. The installation still requires an attended regression on the physical microscope. [Qualification record](hardware_capabilities.md)
