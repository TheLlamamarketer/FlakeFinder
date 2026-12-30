# Offline measurement catalogue

From the checkout use the configured scientific Python interpreter. The [existing journal CSV](datasets.csv) and archive browser remain valid. The SQLite snapshot adds individual files, nested acquisitions, settings, review evidence and legacy roots.

~~~powershell
python -m flakefinder.datasets summary
python -m flakefinder.datasets find --root history --material WSe2 --objective 20 --linear --frames
python -m flakefinder.datasets find --substrate PDMS --focus
python -m flakefinder.datasets find --root archive --substrate PDMS
python -m flakefinder.datasets sweeps
python -m flakefinder.datasets find --site verified-mono-20261216-124602 --aperture 2.4 --linear
python -m flakefinder.datasets find --annotated
python -m flakefinder.datasets find --root history --candidate
python -m flakefinder.datasets missing
~~~

Use the first CSV column as the ID for `show ID` (evidence and settings), `files ID` (subtree), `find --dataset ID --frames` (local files), or `flats ID` (objective-compatible profiles and rejection reasons). The example below is the first 20x independent field burst. Its Linear flat at the same objective has different exposure, processing and white balance. The second 20x profile uses a different scene. Neither establishes a compatible correction.

~~~powershell
python -m flakefinder.datasets flats 6e899391ae6a2f867c83
python -m flakefinder.datasets --db .local/new-review.sqlite3 build
python -m flakefinder.datasets --db .local/new-review.sqlite3 export .local/new-review-tables
~~~

The supplied database is `.local/datasets.sqlite3`. Rebuild on a different workstation to discover the local mounts. Use a fresh name for each build and export. The indexer uses the existing workspace roots, relocation map, PNG companions, SDK header decoder and journal definitions. It walks the dated history, archived snapshots, hardware references, offline analysis, selected derived caches, project results and calibration assets. Review inventories point back to source files so exported crops, ZIP entries and duplicates cannot inflate acquisition counts. A checkout root only resolves manifest entries. The reference tree is file-level evidence. Runtime caches and general workstation documents are outside scope. Unavailable configured roots are listed in roots.available.

## Reading the index

The index also opens in any SQLite browser with JSON support. Open it read-only. The following query returns only individually recorded, locally resolved Linear files. Use the root to resolve relative addresses.

~~~sql
SELECT m.id, r.location, m.path, m.source, m.pointer, m.site,
       m.aperture_mm, m.exposure_us, m.gain, m.wb
FROM measurements m JOIN roots r ON r.name=m.root
WHERE m.root='history' AND m.objective=20 AND m.material='WSe2'
  AND m.role='frame' AND m.scene=80
ORDER BY m.date,m.folder,m.path;
~~~

Use `site` and `mounting` together before comparing fields. The same site can have different crops, iris, exposure, orientation and focus. Join `legacy_links` and `inventories` on source and original for earlier claims; use `checks` for path reconciliation and `copies` for review-volume locations. `files` includes unclassified items. The analytical and reference trees have file entries even where no raw measurement folder was created. Derived caches are limited to LOCAL_EVIDENCE in the module. The 236 source inventory entries describe code history.

For layer labels check the actual registration evidence. For exposure controls keep clipped returns and references separate using the file path and journal. `exposures` contains delivered profiles and optics when available, `settings` preserves other scoped readbacks and calibration matrices. The camera profile checks use exact recorded settings, a verified gain-file digest and recorded validation. Missing calibration metadata blocks a positive result. With no same-objective profile the command emits an explicit reason. A flat validated for overlap brightness is not an absolute reflectance calibration.

## Tables and interpretation

- A dataset is one evidence folder, which can be a campaign parent, visit, journal, focus stack, spectral exposure group, calibration, legacy example or analysis folder. A dataset ID is the first 20 hex characters of SHA-256 over root alias and original relative address. Join roots.location to datasets.folder or measurements.path. Use datasets.original for historical references and files for every discovered path. A TIFF companion can have a different suffix. Paths are relative to the indicated root unless the evidence quotes an original workstation path.
- SQL NULL means unknown. The evidence JSON maps fields to a provenance category and source. Recorded context can come from the parent campaign. Documented claims cite the operator note, saved selection or lab report. Inferred labels are searchable, including folder dates and prototype substrate names. Inspect quality, links, notes and settings before accepting a value. A nominal oxide entry has no independent thickness verification. Pixel calibration may be a 2-by-2 matrix in micrometres per pixel. Leave NA and scale unknown without applicable evidence. Retain the rotation code alongside its value.
- Use measurements for per-image joins. source and pointer identify the journal and row. Sensor width and height can exceed the stored crop. stored_images gives both. target_um and z_um in frames are commanded and measured heights. exposure_us is in microseconds, gain and white balance are camera codes. Direction, repeats, clipping, frame numbers, metadata scope and frame-level readbacks are stored when linked. Burst retention and temporal moments are distinct from an averaged frame. Exposure profiles and optics are in exposures. Settings-only records never certify an image. Exposure groups do not inherit scene from a sibling, initial profile, reference or browser row. An image without a journal link stays unlinked even when it resembles a raw frame.
- A folder returned by --linear contains at least one delivered Linear image. Add --frames to select only scene 80. Inspect coverage.scene_scope for partial, mixed and unknown groups. Frame references can include darks, exposure probes, repeated targets and paired crops/full frames. Counts describe image files, not independent samples. Sensor scene verification alone does not establish exposure linearity or calibration.
- Sweeps require a shared recorded mount, site, objective and position with multiple aperture settings. Registration and sample identity still need review. --annotated locates the independently selected 20x field. Its mask applies to registered pixels at the reference pose. Other operator boxes, provisional terraces, literature assets, masks and legacy folder labels have separate evidence. A reported 50x field does not inherit the 20x mask. Use annotations for the file list and links or references_by_field for scope.
- Candidate stacks pass journal, measured Z, repeat coverage, crop, unit and camera consistency checks. Rejected optical curves can be valuable failure controls. Read focus.flags and the focus_decision rows of links, then replay the pixels. A candidate has no implied height accuracy, correct PDMS interface or safe motion envelope. Scenes other than Linear remain useful for focus controls.
- Checks distinguishes missing, native, companion, archived records and recompression evidence. Legacy journal hashes and profile gains are checked where applicable. Presence, size or archive membership does not prove pixel integrity. Keep the raw logs read-only. Missing reports cover declared references and compared inventories. They cannot detect an acquisition never saved or mentioned.

Read the [measured inventory](offline_snapshot/README.md) for counts, coverage and open limitations. The [offline replay audit](../offline_audit.md) records the focus and surface controls.

### Snapshot details

Data are scoped to a saved folder and its journals. A parent run can label its children, while a more specific observation takes precedence. A conflicting recorded setting is flagged. Use `show` to see the winning source. Values are recorded, documented, inferred or unknown. Unknown numeric fields are NULL. An evidence entry can mention an absolute historical path that no longer exists on this workstation. Use `links.path` and `roots.location` to retrieve local originals.

To find unlinked files, use `SELECT root,path FROM measurements WHERE role='unlinked'`. An unlinked PNG can be a preview or a useful reference. To find review-only stack decisions, use `SELECT d.id,d.folder,z.flags FROM focus z JOIN datasets d ON d.id=z.dataset WHERE z.candidate=0`. Use `SELECT * FROM issues` and `SELECT * FROM checks WHERE status IN ('missing','size_changed')` alongside root availability. A missing root cannot establish a clean inventory.

Only the December 16 terrace spectral attempt at 17:54:52 has a scoped operator correction for the nominal 540 nm label. The corrected value is 560 nm. The nominal value remains searchable. Stationary oxide captures from December 17 retain their own readbacks; a planned exposure elsewhere cannot supply their objective or aperture. PDMS-labelled legacy examples belong to the archive root. The current lab history has no PDMS stacks.
