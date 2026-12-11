"""Bounded bidirectional focus stacks with read-only XY verification."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from dataclasses import replace
import csv
import hashlib
import math
from pathlib import Path
import time

import cv2
import numpy as np

from flakefinder.hardware.camera import ConstantSettings, NikonCamera
from flakefinder.storage.capture_archive import CaptureArchive
from flakefinder.imaging.focus import estimate_focus, stack_sigma, tenengrad
from flakefinder.imaging.images import gray, write_json, write_png as save_png, write_tiff
from flakefinder.calibration.imaging_profile import exposure_predictions
from flakefinder.imaging.log_backends import grayscale_energy as log_energy
from flakefinder.storage.local_output import local_run_path
from flakefinder.ui.map_preview import MapPreview, OperatorStop
from flakefinder.calibration.map_recipe import read_recipe
from flakefinder.hardware.motion import wait_at
from flakefinder.trace import span
from flakefinder.hardware.z_diagnostics import open_owner, read_property
from flakefinder.hardware.nikon_dispatch import FocusDispatch
from flakefinder.runtime import checkpoint, progress
from flakefinder.telemetry import observed


Z_FEEDBACK_MAX_AGE_S = .14


def validate(args):
    if not args.allow_motion:
        raise ValueError('This experiment moves Z; explicitly supply --allow-motion at the microscope.')
    for name in ('step', 'command_units_per_um', 'settle', 'tolerance', 'timeout', 'sigma'):
        if not math.isfinite(getattr(args, name)) or getattr(args, name) <= 0:
            raise ValueError(f'{name} must be positive and finite')
    start_z = getattr(args, 'start_z', None)
    end_z = getattr(args, 'end_z', None)
    if start_z is None and end_z is None:
        if args.half_range is None or not math.isfinite(args.half_range) or not 0 < args.half_range <= 20:
            raise ValueError('Half-range mode requires 0 < --half-range <= 20 um')
        span = 2*args.half_range
        minimum_intervals = 4
    else:
        if args.half_range is not None or start_z is None or end_z is None:
            raise ValueError('Supply --start-z and --end-z together, without --half-range')
        if not math.isfinite(start_z) or not math.isfinite(end_z) or start_z == end_z:
            raise ValueError('Supply two distinct finite Z endpoints')
        lower, upper = sorted((start_z, end_z))
        span = upper-lower
        minimum_intervals = 1
        if args.z_min is None and args.z_max is None:
            args.z_min, args.z_max = lower, upper
        if args.z_min is not None and args.z_max is not None and not args.z_min <= lower < upper <= args.z_max:
            raise ValueError('Sweep endpoints must be inside the approved Z bounds')
    if (args.z_min is None or args.z_max is None or not math.isfinite(args.z_min)
            or not math.isfinite(args.z_max) or args.z_min >= args.z_max):
        raise ValueError('Supply both --z-min and --z-max for a finite, approved Z interval')
    intervals = span/args.step
    if (not math.isfinite(intervals) or not math.isclose(intervals, round(intervals), rel_tol=0, abs_tol=1e-8)
            or not minimum_intervals <= round(intervals) <= 40):
        raise ValueError(f'--step must divide the sweep span evenly and produce {minimum_intervals+1}..41 heights')
    if not 1 <= args.repeats <= 5:
        raise ValueError('Use 1..5 repeats per height')
    if args.tolerance*2 >= args.step or args.settle >= args.timeout:
        raise ValueError('Tolerance must be below half a step, and settle shorter than timeout')
    if args.sigma > 10:
        raise ValueError('Use sigma <=10 pixels for this experiment')
    roi_limit = 2880 if getattr(args, "native_roi", False) else 1024
    if args.roi and (min(args.roi[:2]) < 0 or min(args.roi[2:]) < 16 or max(args.roi[2:]) > roi_limit):
        raise ValueError(f'ROI origin must be nonnegative and size 16..{roi_limit} pixels')


class RelativeZ:
    """NikonFocus convention: Position is um; MoveRelative takes command units.

    No automatic Connect, device selection, limit write or origin reset.
    """
    def __init__(self, drive, args, *, native=None):
        self.drive, self.args = drive, args
        self.native = native
        self.uncertain = False

    def position(self):
        if self.native is None:
            value = float(read_property(self.drive, 'Position'))
        else:
            with span("com.getter", member="Position"):
                value = float(self.native.position())
        if not math.isfinite(value):
            raise RuntimeError('Nonfinite Z readback')
        observed('z_um',value)
        return value

    def check(self, target):
        if not math.isfinite(target) or not self.args.z_min <= target <= self.args.z_max:
            raise ValueError(f'Z {target:g} um lies outside the approved interval')

    def move(self, target, *, expected_z=None, dwell_s=None):
        checkpoint('before Z movement')
        self.check(target)
        with span("motion.initial_read") as timing:
            current = self.position()
            timing["z_um"] = current
        return self._move_from(target, current, expected_z, dwell_s)

    def move_from_feedback(self, target, *, feedback, expected_z):
        checkpoint('before feedback-checked Z movement')
        current, sampled_at = feedback
        self.check(target)
        if abs(target-expected_z) > .3 + 1e-9:
            raise ValueError("Continuous Z move exceeds 0.30 um")
        self.check(current)
        if abs(current-expected_z) > self.args.tolerance:
            raise RuntimeError(f"Unexpected previous Z: expected {expected_z}, read {current}")
        age = time.perf_counter()-sampled_at
        if not 0 <= age <= Z_FEEDBACK_MAX_AGE_S:
            with span("motion.refresh_stale_feedback", age_s=age):
                current = self.position()
        return self._move_from(target, current, expected_z, 0., check_transit=True)

    def _move_from(self, target, current, expected_z, dwell_s, *, check_transit=False):
        if self.uncertain:
            raise RuntimeError("Previous Z movement is uncertain; inspect the instrument before another move")
        self.check(current)
        if expected_z is not None and abs(current-expected_z) > self.args.tolerance:
            raise RuntimeError(f"Unexpected Z before move: expected {expected_z}, read {current}")
        raw = round((target-current)*self.args.command_units_per_um)
        if not -(2**31) <= raw < 2**31:
            raise ValueError('Relative command exceeds signed 32-bit range')
        predicted = current + raw/self.args.command_units_per_um
        self.check(target if math.isclose(predicted, target, rel_tol=0, abs_tol=1e-10) else predicted)
        if abs(predicted-target) > self.args.tolerance:
            raise ValueError('Requested height cannot be represented within tolerance')
        if raw:
            self.uncertain = True
            with span("motion.relative_command", raw_delta=raw, target_um=target):
                if self.native is None:
                    self.drive.MoveRelative(raw)
                else:
                    self.native.move_relative(raw)
        dwell = self.args.settle if dwell_s is None else dwell_s
        with span("motion.poll_and_settle", settle_s=dwell):
            read = self.position
            if check_transit:
                lower, upper = sorted((current, target))

                def read():
                    value = self.position()
                    self.check(value)
                    if not lower-self.args.tolerance <= value <= upper+self.args.tolerance:
                        raise RuntimeError(f"Unexpected Nikon readback during continuous Z move: {value}")
                    return value

            actual = float(wait_at(read, target, self.args.tolerance, self.args.timeout, dwell))
        self.check(actual)
        self.uncertain = False
        return actual

    def abort(self):
        if self.native is None:
            self.drive.AbortZ()
        else:
            self.native.abort()


def verify_z_readback_unit(drive):
    unit = str(read_property(drive, 'Unit')).strip().lower()
    if unit not in ('um', 'µm', 'μm'):
        raise RuntimeError(f'Expected Position in um, got Unit={unit!r}; no guessed conversion applied')


@contextmanager
def real_z(args, *, connect=False):
    import pythoncom
    with span("com.initialize"):
        pythoncom.CoInitialize()
    owner = drive = controller = None
    try:
        with span("com.open_owner"):
            owner = open_owner('direct')
        with span("com.get_device"):
            device = owner.Device
        if read_property(device, 'IsSimulation') != 0:
            raise RuntimeError('Selected Nikon instrument is not confirmed physical')
        if connect:
            if read_property(device, 'IsAvailable') != 1 or read_property(owner, 'IsLocked') != 0:
                raise RuntimeError('Physical Nikon controller is unavailable or locked')
            if read_property(device, 'Connected') != 1:
                with span("com.connect"):
                    device.Connect()
            if read_property(device, 'Connected') != 1:
                raise RuntimeError('Physical Nikon controller did not connect')
        with span("com.get_drive"):
            drive = owner.ZDrive
        if read_property(drive, 'IsMounted') != 1:
            raise RuntimeError('Z not mounted in this session. Use the known working Nikon software startup state.')
        verify_z_readback_unit(drive)
        controller = RelativeZ(drive, args, native=FocusDispatch(drive))
        if connect:
            controller.owner = owner
        yield controller
    finally:
        if controller is not None:
            if connect:
                controller.owner = None
            controller.native = None
            controller.drive = None
        device = drive = owner = None
        pythoncom.CoUninitialize()


def read_active_objective(owner):
    nose = owner.Nosepiece
    if read_property(nose, 'IsMounted') != 1:
        raise RuntimeError('Nikon nosepiece is not available')
    slot = read_property(nose, 'Position')
    for objective in nose.Objectives:
        if read_property(objective, 'Position') == slot:
            magnification = float(read_property(objective, 'Magnification'))
            if (math.isfinite(magnification) and magnification > 0
                    and read_property(nose, 'Position') == slot):
                observed('objective',dict(slot=int(slot),magnification=magnification))
                return int(slot), magnification
            break
    raise RuntimeError(f'Cannot confirm an active magnification for Nikon slot {slot!r}')


def summarize(rows, *, require_five=False):
    result = {}
    for metric in ('log_energy', 'tenengrad'):
        fits = {}
        for direction in ('forward', 'reverse'):
            selected = [r for r in rows if r['direction'] == direction]
            if not selected:
                fits[direction] = dict(accepted=False, flags=['direction_not_acquired'], sampled_z_um=None,
                                       z_um=None, z_positions_um=[], scores=[])
                continue
            fits[direction] = estimate_focus([r['z_um'] for r in selected],
                [r.get(f'combined_{metric}', r[metric]) for r in selected],
                sample_groups=[r['target_um'] for r in selected],require_five=require_five)
        a, b = fits['forward'], fits['reverse']
        fits['direction_difference_um'] = abs(a['z_um']-b['z_um']) if a['accepted'] and b['accepted'] else None
        result[metric] = fits
    return result


def collect(camera, z, args, directory, *, context=None, verify_xy=None):
    """Dependencies are injected only for offline tests; CLI always uses hardware."""
    out = Path(directory)
    rows = []
    score_input = {1: 'single_frame', 2: 'mean_rgb_pixels'}.get(args.repeats, 'median_frame_scores')
    journal = {'status': 'incomplete', 'objective': args.objective, 'frames': rows,
               'settings': {k: str(v) if isinstance(v, Path) else v for k,v in vars(args).items()},
               'readback_units': 'um, no division by command scale',
               'score_input': score_input,
               'note': 'Exposure timing is not independently verified. See pose_source for each height.'}
    journal.update(context or {})
    if getattr(args, "repeat_near_focus_bounds", None) is not None:
        journal["score_input"] = "mean_rgb_near_focus_single_frame_far"
    metric = getattr(args,"focus_metric","opencv_cached")
    selected_curve = "tenengrad" if metric=="tenengrad" else "log_energy"
    log_backend = "opencv_cached" if metric=="tenengrad" else metric
    journal.update(focus_metric=metric,selected_focus_curve=selected_curve,
                   target_type=getattr(args,"target_type","generic"),log_backend=log_backend,log_sigma_px=args.sigma)
    write_json(out/'stack.json', journal)
    (out/'SUMMARY.md').write_text('# Focus stack\n\nINCOMPLETE: acquisition started. If no final summary appears, inspect stack.json for the last operation. No automatic return is guaranteed after a native crash.\n')
    objective_slot = getattr(args, 'objective_slot', None)
    if objective_slot is not None:
        journal['objective_slot'] = objective_slot

    def check_objective():
        if objective_slot is not None and read_active_objective(z.owner) != (objective_slot, args.objective):
            raise RuntimeError('Active objective changed during the focus stack')

    best = None
    average_only = getattr(args, 'average_only', False) and args.repeats == 2
    full_frames = getattr(args, 'full_frames', False)
    crop_only = getattr(args, 'crop_only', False) or (average_only and not full_frames)
    motion_attempted = False
    image_writer = stream = writer = None
    pending_heights = deque()
    start_time = time.perf_counter()
    postprocess = None

    def write_height(first_index, common, pair, crops):
        start_scoring = time.perf_counter()
        combined_log = combined_tenengrad = None
        if len(crops) == 2:
            averaged = cv2.addWeighted(crops[0], .5, crops[1], .5, 0)
            combined_log = log_energy(averaged,args.sigma,log_backend)
            combined_tenengrad = tenengrad(averaged)
            if average_only:
                metadata = dict(pair[0].metadata, source_frames=[
                    {key: frame.metadata[key] for key in ('frame_number', 'sdk_end_time64') if key in frame.metadata}
                    for frame in pair
                ], pixel_processing='mean_rgb_pixels')
                pixels = (cv2.addWeighted(pair[0].pixels, .5, pair[1].pixels, .5, 0)
                          if full_frames else averaged)
                pair = [replace(pair[0], pixels=pixels, metadata=metadata)]
                crops = [averaged]
        records = []
        best_at_height = None
        for repeat, (frame, crop) in enumerate(zip(pair, crops)):
            index = first_index + repeat
            row = {**common, 'repeat':repeat, 'elapsed_s':time.perf_counter()-start_time,
                   'frame_number':frame.metadata['frame_number'],
                   'log_energy':combined_log if average_only else log_energy(crop,args.sigma,log_backend),
                   'tenengrad':combined_tenengrad if average_only else tenengrad(crop),
                   'mean':float(gray(crop).mean()),
                   'clipped_channel_fraction':float(np.mean(crop == np.iinfo(crop.dtype).max)),
                   'path':f'roi_{index:04d}.tif'}
            if repeat:
                row.update(move_settle_s=0., acquire_readback_s=0.)
            if combined_log is not None and not average_only:
                row.update(combined_log_energy=combined_log, combined_tenengrad=combined_tenengrad)
            row['score_s'] = time.perf_counter()-start_scoring
            write_tiff(out/row['path'], crop, frame.metadata)
            if full_frames:
                row['full_frame_path'] = ''
                if repeat == 0 or getattr(args, 'all_full_frames', False):
                    row['full_frame_path'] = f'full_{index:04d}.tif'
                    write_tiff(out/row['full_frame_path'], frame.pixels, frame.metadata)
            records.append((row, frame.metadata))
            if best_at_height is None or row[selected_curve] > best_at_height[0]:
                pixels = crop if crop_only else frame.pixels
                best_at_height = (row[selected_curve], pixels, dict(row), frame.metadata)
            start_scoring = time.perf_counter()
        return records, best_at_height

    def commit_height(result):
        nonlocal writer, best
        records, best_at_height = result
        if writer is None:
            writer = csv.DictWriter(stream, fieldnames=list(records[0][0]))
            writer.writeheader()
        for row, metadata in records:
            writer.writerow(row)
            rows.append({**row, 'metadata':metadata})
            if postprocess:
                postprocess.submit(out/row["path"], roi=journal["roi_xywh"], metadata=metadata)
                if row.get("full_frame_path"):
                    postprocess.submit(out/row["full_frame_path"], metadata=metadata)
        stream.flush()
        if best is None or best_at_height[0] > best[0]:
            best = best_at_height
        write_json(out/'stack.json', journal)
        score = row.get('combined_'+selected_curve,row[selected_curve])
        move = records[0][0]['move_settle_s']
        print(f'{row["direction"]:7s} Z={row["z_um"]:.4f} um  {selected_curve}={score:.5g}  move/settle={move:.3f}s', flush=True)

    def finish_heights(*, wait=False):
        while pending_heights and (wait or pending_heights[0].done()):
            commit_height(pending_heights.popleft().result())

    try:
        initial = z.position()
        z.check(initial)
        start_z = getattr(args, 'start_z', None)
        explicit = getattr(args, "science_positions", None)
        if explicit is not None:
            positions = np.asarray(explicit, dtype=float)
            if (positions.ndim != 1 or len(positions) < 5
                    or not np.isfinite(positions).all() or np.any(np.diff(positions) <= 0)):
                raise ValueError("Explicit science positions must be finite and strictly increasing")
        elif start_z is None:
            positions = initial + np.linspace(-args.half_range, args.half_range,
                                              round(2*args.half_range/args.step)+1)
        else:
            positions = np.linspace(start_z, args.end_z, round(abs(args.end_z-start_z)/args.step)+1)
        for target in positions:
            z.check(float(target))
            raw = round((float(target)-initial)*args.command_units_per_um)
            predicted = initial+raw/args.command_units_per_um
            # Round only numerical noise so representable endpoints stay in bounds.
            z.check(float(target) if math.isclose(predicted, target, rel_tol=0, abs_tol=1e-10) else predicted)
            if abs(predicted-target) > args.tolerance:
                raise ValueError('Sweep contains unrepresentable heights for the declared command scale')
        upward_only = getattr(args, 'upward_only', False)
        first_approach = float(positions[0]-args.step) if upward_only or getattr(args,"preposition_upward",False) else None
        if first_approach is not None:
            z.check(first_approach)
        guard = ConstantSettings()
        reference = camera.next_frame(args.timeout)
        guard.check(reference)
        archive_png = getattr(args, "archive_png", False)
        flatfield = getattr(args, "flatfield_profile", None)
        if archive_png or flatfield:
            postprocess = CaptureArchive(out, png=archive_png, profile=flatfield)
            postprocess.check_profile(args.objective, journal.get("illumination") or getattr(args, "illumination", None),
                                      reference.metadata,optics=journal.get("optics"))
        h, w = reference.pixels.shape[:2]
        x, y, rw, rh = args.roi or (max(0,(w-512)//2), max(0,(h-512)//2), min(w,512), min(h,512))
        if x+rw > w or y+rh > h:
            raise ValueError('ROI extends outside the acquired image')
        warm_roi = reference.pixels[y:y+rh,x:x+rw]
        log_energy(warm_roi,args.sigma,log_backend)  # validate and warm before motion
        from flakefinder.workflows.recover_scan import (CONTINUOUS_BLOCK_SIZE, SHORT_DWELL_MAX_UM, check_order,
                                   continuous_camera, sweep_frame_selection)
        selection, reason = sweep_frame_selection(
            args.objective, reference.metadata, continuous_requested=getattr(args, 'continuous_requested', getattr(args, 'fast_short_moves', False)),
            streaming=isinstance(camera, MapPreview) and verify_xy is not None,
        )
        continuous_enabled = selection == 'continuous_pair'
        require_continuous = getattr(args, 'require_continuous', getattr(args, 'require_fast', False))
        if continuous_enabled and any(abs(b-a) > SHORT_DWELL_MAX_UM + 1e-9
                                      for a, b in zip(positions, positions[1:])):
            selection, reason = 'stationary_pair', 'step_exceeds_continuous_limit'
            continuous_enabled = False
        if require_continuous and not continuous_enabled:
            journal.update(sweep_frame_selection=selection, sweep_selection_reason=reason)
            raise RuntimeError(f'Continuous Z acquisition unavailable ({reason}). Stopped before motion.')
        if continuous_enabled and first_approach is None and abs(positions[0]-initial) > SHORT_DWELL_MAX_UM:
            first_approach = float(positions[0])
        if args.repeats == 1:
            selection = 'continuous_single' if continuous_enabled else 'stationary_single'

        def boundary(expected):
            measured_xy = verify_xy()
            actual = z.position()
            z.check(actual)
            if abs(actual-expected) > args.tolerance:
                raise RuntimeError('Z left tolerance at the continuous block boundary')
            return measured_xy, (actual, time.perf_counter())

        if continuous_enabled:
            image_writer = ThreadPoolExecutor(max_workers=1)
            if log_backend=="numba":
                image_writer.submit(log_energy,warm_roi,args.sigma,log_backend).result()
        last_target, block_id = initial, 0
        journal.update(initial_z_um=initial, roi_xywh=[x,y,rw,rh], reference_metadata=reference.metadata,
                       continuous_blocks_enabled=continuous_enabled, sweep_frame_selection=selection,
                       sweep_selection_reason=reason,
                       matched_exposures_us=exposure_predictions(args.objective,reference.metadata))
        write_json(out/'stack.json', journal)
        print(f'Z sweep: {selection} ({reason})', flush=True)
        print(f'Z start {initial:g} um; sweep {positions[0]:g}..{positions[-1]:g} um; ROI {x,y,rw,rh}', flush=True)
        stream = (out/'measurements.csv').open('x', newline='', encoding='utf8')
        index = 0
        if first_approach is not None:
            check_objective()
            if verify_xy is not None:
                verify_xy()
            journal['operation'] = {'action':'first_upward_approach', 'target_um':first_approach}
            write_json(out/'stack.json', journal)
            motion_attempted = True
            z.move(first_approach, expected_z=initial)
            last_target = first_approach
        passes = [('forward', positions)]
        if not upward_only:
            passes.append(('reverse', positions[::-1]))
        previous = reference.metadata
        for direction, targets in passes:
            check_objective()
            feedback = measured_xy = None
            moves = 0
            for target in map(float, targets):
                distance = abs(target-last_target)
                use_block = continuous_enabled and distance <= SHORT_DWELL_MAX_UM + 1e-9
                finish_heights(wait=not use_block)
                if len(pending_heights) >= 2:
                    commit_height(pending_heights.popleft().result())
                journal['operation'] = {'action':'move', 'target_um':target, 'direction':direction}
                write_json(out/'stack.json', journal)
                t0 = time.perf_counter()
                motion_attempted = True
                progress(f'{direction.capitalize()} focus sweep | target Z {target:.2f} um')
                if isinstance(camera, MapPreview):
                    camera.label = f'{direction} {target:.2f} um'
                    camera.checkpoint()
                if use_block:
                    if moves == 0:
                        block_id += 1
                    if feedback is None:
                        measured_xy, feedback = boundary(last_target)
                    before_z = z.move_from_feedback(target, feedback=feedback, expected_z=last_target)
                    feedback = (before_z, time.perf_counter())
                else:
                    if moves:
                        boundary(last_target)
                    feedback = None
                    moves = 0
                    if isinstance(camera, MapPreview):
                        check_objective()
                    if verify_xy is not None:
                        verify_xy()
                    before_z = z.move(target)
                move_s = time.perf_counter()-t0
                t1 = time.perf_counter()
                first = camera.next_frame if use_block else camera.fresh_frame
                pair = [first(args.timeout)]
                repeats = args.repeats
                limit = getattr(args, "repeat_near_focus_bounds", None)
                if limit is not None and not limit[0] <= target <= limit[1]:
                    repeats = 1
                pair.extend(camera.next_frame(args.timeout) for _ in range(repeats-1))
                captured_s = time.perf_counter()-start_time
                sample_xy = measured_xy
                metadata = [previous, *(frame.metadata for frame in pair)]
                if use_block or all('sdk_end_time64' in frame for frame in metadata):
                    check_order(metadata)
                previous = metadata[-1]
                if use_block:
                    after_z = before_z
                    moves += 1
                    if moves == CONTINUOUS_BLOCK_SIZE:
                        measured_xy, feedback = boundary(target)
                        moves = 0
                else:
                    after_z = z.position()
                    sample_xy = verify_xy() if verify_xy is not None else None
                capture_s = time.perf_counter()-t1
                if max(abs(before_z-target), abs(after_z-target)) > args.tolerance:
                    raise RuntimeError('Z readback left tolerance during acquisition')
                last_target = target
                frame_ids = [frame.metadata['frame_number'] for frame in pair]
                if any(not 0 < (b-a) % 65536 < 32768 for a,b in zip(frame_ids, frame_ids[1:])):
                    raise RuntimeError('Repeated or reversed frame in focus stack')
                crops = []
                for frame in pair:
                    guard.check(frame)
                    if use_block and not continuous_camera(frame.metadata):
                        raise RuntimeError('Continuous acquisition camera profile changed')
                    if frame.pixels.shape != reference.pixels.shape or frame.pixels.dtype != reference.pixels.dtype:
                        raise RuntimeError('Image shape/bit depth changed')
                    crops.append(frame.pixels[y:y+rh,x:x+rw])
                fields = {'direction':direction, 'target_um':target, 'z_before_um':before_z, 'z_um':after_z,
                          'captured_s':captured_s, 'continuous_block':block_id if use_block else None,
                          'pose_source':'in_range_before_capture' if use_block else 'after_capture',
                          'move_settle_s':move_s, 'acquire_readback_s':capture_s}
                if sample_xy is not None:
                    fields["x_mm"], fields["y_mm"] = sample_xy["stage_mm"]
                    fields["rotation_readback"] = sample_xy["stage_rotation_deg"]
                if use_block:
                    # Frames own their pixels. At most two heights wait for scoring and local writes.
                    pending_heights.append(image_writer.submit(write_height, index, fields, pair, crops))
                else:
                    commit_height(write_height(index, fields, pair, crops))
                index += 1 if average_only else len(pair)
            if moves:
                boundary(last_target)
        finish_heights(wait=True)
        check_objective()
        if verify_xy is not None:
            verify_xy()
        journal['operation'] = {'action':'return_to_start', 'target_um':initial}
        write_json(out/'stack.json', journal)
        if isinstance(camera, MapPreview):
            camera.checkpoint()
            check_objective()
        journal['final_z_um'] = z.move(initial)
        journal['focus'] = summarize(rows,require_five=getattr(args,"require_five",False) or metric=="numba")
        save_png(out/'best_sample.png', best[1])
        journal['best_sample'] = {'measurement':best[2], 'metadata':best[3],
                                  'image_region':'roi' if crop_only else 'full_frame',
                                  'note':f'Highest sampled {selected_curve} score',
                                  'pixel_processing': 'mean_rgb_pixels' if average_only else 'original'}
        journal.update(status='complete', operation={'action':'finished'}, elapsed_s=time.perf_counter()-start_time)
        write_json(out/'stack.json', journal)
    except OperatorStop:
        try:
            finish_heights(wait=True)
        except Exception as write_exc:
            journal['image_write_error'] = str(write_exc)
        journal.update(status='stopped', elapsed_s=time.perf_counter()-start_time)
        if best is not None:
            save_png(out/'best_sample.png',best[1])
        write_json(out/'stack.json',journal)
        (out/'SUMMARY.md').write_text(f'Operator stopped the stack after {len(rows)} samples. See stack.json and measurements.csv.',encoding='utf8')
        return journal
    except BaseException as exc:
        journal.update(status='failed', error=f'{type(exc).__name__}: {exc}')
        if motion_attempted:
            try:
                z.abort()
            except Exception as abort_exc:
                journal['abort_error'] = str(abort_exc)
        try:
            finish_heights(wait=True)
        except Exception as write_exc:
            journal['image_write_error'] = str(write_exc)
        write_json(out/'stack.json', journal)
        (out/'SUMMARY.md').write_text(f'# Focus stack\n\nFAILED: {journal["error"]}\n\nRetained {len(rows)} samples. No return move was attempted after failure. Inspect stack.json; verify position at the microscope before further motion.\n', encoding='utf8')
        raise
    finally:
        if image_writer is not None:
            image_writer.shutdown(wait=True)
        if stream is not None:
            stream.close()
        if postprocess:
            progress("Checking the lossless image archive")
            outcome = postprocess.finish(complete=journal["status"] == "complete")
            journal.update(read_recipe(out/"stack.json"))
            journal["background_processing"] = outcome
            write_json(out/"stack.json", journal)
            if outcome["status"] == "failed":
                print(f'Background processing requires review: {outcome["error"]}', flush=True)
    return journal


def report(out, journal):
    from flakefinder.analysis.report import pyplot
    plt = pyplot()
    fig, axes = plt.subplots(1, 2, figsize=(11, 4))
    lines = ['# Focus stack', '', f'Acquisition complete: {len(journal["frames"])} samples; returned to {journal["final_z_um"]:.4f} um.', '',
             'Peak uncertainty is heuristic, not calibrated accuracy. Forward/reverse difference includes backlash, drift and metric variation.', '']
    if 'objective_slot' in journal:
        lines[2:2] = [f'Objective: {journal["objective"]:g}x (Nikon slot {journal["objective_slot"]}).', '']
    for ax, metric in zip(axes, ('log_energy','tenengrad')):
        fits = journal['focus'][metric]
        lines.append(f'## {metric}')
        lines.append('')
        for direction in ('forward','reverse'):
            fit = fits[direction]
            ax.plot(fit['z_positions_um'],fit['scores'],'o-',label=direction)
            samples = [r for r in journal['frames'] if r['direction'] == direction]
            ax.scatter([r['z_um'] for r in samples], [r[metric] for r in samples], s=8, alpha=.3)
            lines.append(f'- {direction}: sampled peak {fit["sampled_z_um"]} um; fitted peak {fit["z_um"]}; accepted={fit["accepted"]}; flags={fit["flags"]}.')
        lines.extend([f'- Direction difference: {fits["direction_difference_um"]} um (only for two accepted fits).',''])
        ax.set(xlabel='Measured Z [um]', ylabel=metric)
        ax.legend()
    clipped = max(r['clipped_channel_fraction'] for r in journal['frames'])
    best = journal['best_sample']
    best_region = 'crop' if best['image_region'] == 'roi' else 'full frame'
    processing = 'averaged' if best.get('pixel_processing') == 'mean_rgb_pixels' else 'original'
    selected = journal.get('selected_focus_curve','log_energy')
    lines += [f'Maximum clipped channel fraction: {clipped:.2%}. Inspect clipping before trusting focus/color comparisons.', '',
              'Boundary peak: change the operator-approved interval and repeat. Flat/multiple peaks: inspect the saved ROI and exposure before widening the sweep.', '',
              f'best_sample.png saves the {processing} {best_region} with the highest sampled {selected} score. The stage returned to its starting height.']
    fig.tight_layout()
    fig.savefig(out/'focus_curves.png')
    plt.close(fig)
    (out/'SUMMARY.md').write_text('\n'.join(lines)+'\n',encoding='utf8')


def main(args):
    from flakefinder.calibration.config import MotionSettings
    from flakefinder.calibration.map_recipe import XY_TOL_MM
    from flakefinder.hardware.motion import TangoXY
    from flakefinder.ui.viewer_stage import verify_tango_port
    from flakefinder.workflows.recover_map import checked_rotation

    override = args.sigma
    args.sigma = stack_sigma(args.objective,getattr(args,"target_type","generic"),override,1.)
    validate(args)  # No hardware access for invalid arguments.
    out = local_run_path('focus_stack',args.output_root).resolve()
    out.mkdir(parents=True, exist_ok=False)
    print(f'Results: {out.resolve()}', flush=True)
    import inspect
    sources = [Path(__file__), Path(inspect.getfile(NikonCamera)), Path(inspect.getfile(open_owner)),
               Path(inspect.getfile(FocusDispatch)), Path(inspect.getfile(log_energy))]
    write_json(out/'run.json', {'utc':datetime.now(timezone.utc).isoformat(),
               'source_sha256':{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in sources}})
    try:
        with ExitStack() as opened:
            z = opened.enter_context(real_z(args, connect=True))
            expected = args.objective
            slot, magnification = read_active_objective(z.owner)
            if expected is not None and not math.isclose(expected, magnification):
                raise ValueError(f'Expected {expected:g}x but Nikon reports {magnification:g}x in slot {slot}')
            args.objective = magnification
            args.sigma = stack_sigma(magnification,getattr(args,"target_type","generic"),override,1.)
            args.objective_slot = slot
            print(f'Objective: {magnification:g}x (Nikon slot {slot})', flush=True)
            args.continuous_requested = args.settle == .1
            verify_xy = None
            if magnification == 50 and args.continuous_requested:
                verify_tango_port(args.xy_port)
                xy = opened.enter_context(TangoXY(MotionSettings(xy_port=args.xy_port)))
                initial_xy = np.asarray(xy.position_native(), dtype=float)
                initial_rotation, units = checked_rotation(xy)

                def verify_xy():
                    if read_active_objective(z.owner) != (slot, magnification):
                        raise RuntimeError('Active objective changed during the focus stack')
                    pos = np.asarray(xy.position_native(), dtype=float)
                    rotation, _ = checked_rotation(xy, units)
                    if (not np.isfinite([*initial_xy, *pos, initial_rotation, rotation]).all()
                            or np.max(abs(pos-initial_xy)) > XY_TOL_MM or abs(rotation-initial_rotation) > .02):
                        raise RuntimeError('XY or stage rotation changed during the focus stack')
                    return dict(stage_mm=pos.tolist(), stage_rotation_deg=rotation)

            camera = opened.enter_context(MapPreview(args.dll))
            journal = collect(camera, z, args, out, verify_xy=verify_xy)
    except BaseException as exc:
        if not (out/'SUMMARY.md').exists():
            (out/'SUMMARY.md').write_text(f'Prerequisite failed before stack acquisition: {type(exc).__name__}: {exc}\n',encoding='utf8')
        print(f'Stack stopped: {exc}. Evidence: {out.resolve()}',flush=True)
        return 2
    try:
        if journal['status'] == 'stopped':
            return 0
        report(out,journal)
    except Exception as exc:
        (out/'SUMMARY.md').write_text(f'Acquisition COMPLETE and returned to start; plot/report generation failed: {exc}. All measurements are in stack.json and measurements.csv.\n',encoding='utf8')
        print(f'Data saved; plotting failed: {exc}',flush=True)
        return 2
    print(f'Complete. Read {out / "SUMMARY.md"}',flush=True)
    return 0
