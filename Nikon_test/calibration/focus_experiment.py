"""Small step-and-settle experiment; no XY control or optional COM probes."""
from contextlib import contextmanager
from datetime import datetime, timezone
import csv
import hashlib
import math
from pathlib import Path
import time

import cv2
import numpy as np

from .camera import ConstantSettings, NikonCamera
from .focus import estimate_focus, tenengrad
from .images import gray, write_json
from .local_output import local_run_path
from .map_preview import MapPreview, OperatorStop
from .motion import wait_at
from .latency_trace import span
from .z_diagnostics import open_owner, read_property
from .nikon_dispatch import FocusDispatch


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
    if args.roi and (min(args.roi[:2]) < 0 or min(args.roi[2:]) < 16 or max(args.roi[2:]) > 1024):
        raise ValueError('ROI origin must be nonnegative and size 16..1024 pixels')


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
        return value

    def check(self, target):
        if not math.isfinite(target) or not self.args.z_min <= target <= self.args.z_max:
            raise ValueError(f'Z {target:g} um lies outside the approved interval')

    def move(self, target, *, expected_z=None, dwell_s=None):
        self.check(target)
        with span("motion.initial_read") as timing:
            current = self.position()
            timing["z_um"] = current
        return self._move_from(target, current, expected_z, dwell_s)

    def move_from_feedback(self, target, *, feedback, expected_z):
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
                return int(slot), magnification
            break
    raise RuntimeError(f'Cannot confirm an active magnification for Nikon slot {slot!r}')


def log_energy(pixels, sigma):
    """Convolve with Gxx + Gyy; no extra artificial blur of the real image."""
    x = np.arange(-math.ceil(4*sigma), math.ceil(4*sigma)+1, dtype=np.float64)
    g = np.exp(-x*x/(2*sigma*sigma))
    g /= g.sum()
    d2 = (x*x/sigma**4 - 1/sigma**2)*g
    d2 -= d2.mean()  # finite sampled kernel must reject constant intensity
    image = pixels if pixels.ndim == 2 and pixels.dtype == np.float32 else gray(pixels)
    response = (cv2.sepFilter2D(image, cv2.CV_32F, d2, g) +
                cv2.sepFilter2D(image, cv2.CV_32F, g, d2))
    margin = len(g)//2
    if min(image.shape) <= 2*margin:
        raise ValueError('ROI too small for derivative sigma')
    return float(np.mean(response[margin:-margin, margin:-margin]**2))


def save_png(path, pixels):
    with span("storage.png_encode"):
        data = cv2.cvtColor(pixels, cv2.COLOR_RGB2BGR) if pixels.ndim == 3 else pixels
        ok, encoded = cv2.imencode('.png', data, [cv2.IMWRITE_PNG_COMPRESSION, 3])
    if not ok:
        raise RuntimeError('PNG encoding failed')
    with span("storage.png_write"):
        with Path(path).open('xb') as stream:
            stream.write(encoded.tobytes())


def summarize(rows):
    result = {}
    for metric in ('log_energy', 'tenengrad'):
        fits = {}
        for direction in ('forward', 'reverse'):
            selected = [r for r in rows if r['direction'] == direction]
            fits[direction] = estimate_focus([r['z_um'] for r in selected],
                [r[metric] for r in selected], sample_groups=[r['target_um'] for r in selected])
        a, b = fits['forward'], fits['reverse']
        fits['direction_difference_um'] = abs(a['z_um']-b['z_um']) if a['accepted'] and b['accepted'] else None
        result[metric] = fits
    return result


def collect(camera, z, args, directory, *, context=None, verify_xy=None):
    """Dependencies are injected only for offline tests; CLI always uses hardware."""
    out = Path(directory)
    rows = []
    journal = {'status': 'incomplete', 'objective': args.objective, 'frames': rows,
               'settings': {k: str(v) if isinstance(v, Path) else v for k,v in vars(args).items()},
               'readback_units': 'um, no division by command scale',
               'note': 'Step-and-settle association; optical exposure timing is not independently verified.'}
    journal.update(context or {})
    write_json(out/'stack.json', journal)
    (out/'SUMMARY.md').write_text('# Focus stack\n\nINCOMPLETE: acquisition started. If no final summary appears, inspect stack.json for the last operation. No automatic return is guaranteed after a native crash.\n')
    objective_slot = getattr(args, 'objective_slot', None)
    if objective_slot is not None:
        journal['objective_slot'] = objective_slot

    def check_objective():
        if objective_slot is not None and read_active_objective(z.owner) != (objective_slot, args.objective):
            raise RuntimeError('Active objective changed during the focus stack')

    best = None
    crop_only = getattr(args,'crop_only',False)
    motion_attempted = False
    start_time = time.perf_counter()
    try:
        initial = z.position()
        z.check(initial)
        start_z = getattr(args, 'start_z', None)
        if start_z is None:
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
        guard = ConstantSettings()
        reference = camera.next_frame(args.timeout)
        guard.check(reference)
        h, w = reference.pixels.shape[:2]
        x, y, rw, rh = args.roi or (max(0,(w-512)//2), max(0,(h-512)//2), min(w,512), min(h,512))
        if x+rw > w or y+rh > h:
            raise ValueError('ROI extends outside the acquired image')
        log_energy(reference.pixels[y:y+rh,x:x+rw], args.sigma)  # validate before motion
        journal.update(initial_z_um=initial, roi_xywh=[x,y,rw,rh], reference_metadata=reference.metadata)
        write_json(out/'stack.json', journal)
        print(f'Z start {initial:g} um; sweep {positions[0]:g}..{positions[-1]:g} um; ROI {x,y,rw,rh}', flush=True)
        with (out/'measurements.csv').open('x', newline='', encoding='utf8') as stream:
            writer = None
            for direction, targets in [('forward', positions), ('reverse', positions[::-1])]:
                check_objective()
                for target in targets:
                    journal['operation'] = {'action':'move', 'target_um':float(target), 'direction':direction}
                    write_json(out/'stack.json', journal)
                    t0 = time.perf_counter()
                    motion_attempted = True
                    if isinstance(camera, MapPreview):
                        camera.label = f'{direction} {target:.2f} um'
                        camera.checkpoint()
                        check_objective()
                    if verify_xy is not None:
                        verify_xy()
                    before_z = z.move(float(target))
                    move_s = time.perf_counter()-t0
                    t1 = time.perf_counter()
                    pair = [camera.fresh_frame(args.timeout)]
                    pair.extend(camera.next_frame(args.timeout) for _ in range(args.repeats-1))
                    after_z = z.position()
                    measured_xy = verify_xy() if verify_xy is not None else None
                    capture_s = time.perf_counter()-t1
                    if max(abs(before_z-target), abs(after_z-target)) > args.tolerance:
                        raise RuntimeError('Z readback left tolerance during acquisition')
                    frame_ids = [frame.metadata['frame_number'] for frame in pair]
                    if any(not 0 < (b-a) % 65536 < 32768 for a,b in zip(frame_ids, frame_ids[1:])):
                        raise RuntimeError('Repeated or reversed frame in focus stack')
                    for repeat, frame in enumerate(pair):
                        guard.check(frame)
                        if frame.pixels.shape != reference.pixels.shape or frame.pixels.dtype != reference.pixels.dtype:
                            raise RuntimeError('Image shape/bit depth changed')
                        crop = frame.pixels[y:y+rh,x:x+rw]
                        row = {'direction':direction, 'target_um':float(target), 'z_before_um':before_z,
                               'z_um':after_z, 'repeat':repeat, 'elapsed_s':time.perf_counter()-start_time,
                               'move_settle_s':move_s if repeat == 0 else 0,
                               'acquire_readback_s':capture_s if repeat == 0 else 0.,
                               'frame_number':frame.metadata['frame_number'],
                               'log_energy':log_energy(crop,args.sigma), 'tenengrad':tenengrad(crop),
                               'mean':float(gray(crop).mean()),
                               'clipped_channel_fraction':float(np.mean(crop == np.iinfo(crop.dtype).max)),
                               'path':f'roi_{len(rows):04d}.png'}
                        if measured_xy is not None:
                            row["x_mm"], row["y_mm"] = measured_xy["stage_mm"]
                            row["rotation_readback"] = measured_xy["stage_rotation_deg"]
                        save_png(out/row['path'], crop)
                        if getattr(args,'full_frames',False):
                            row['full_frame_path'] = f'full_{len(rows):04d}.png' if repeat == 0 else ''
                            if row['full_frame_path']:
                                save_png(out/row['full_frame_path'], frame.pixels)
                        if writer is None:
                            writer = csv.DictWriter(stream, fieldnames=list(row))
                            writer.writeheader()
                        writer.writerow(row)
                        stream.flush()
                        rows.append({**row, 'metadata':frame.metadata})
                        write_json(out/'stack.json', journal)
                        if best is None or row['log_energy'] > best[0]:
                            best_pixels = crop if crop_only else frame.pixels
                            best = (row['log_energy'], best_pixels.copy(), dict(row), frame.metadata)
                    print(f'{direction:7s} Z={after_z:.4f} um  LoG={row["log_energy"]:.5g}  move/settle={move_s:.3f}s', flush=True)
        check_objective()
        if verify_xy is not None:
            verify_xy()
        journal['operation'] = {'action':'return_to_start', 'target_um':initial}
        write_json(out/'stack.json', journal)
        if isinstance(camera, MapPreview):
            camera.checkpoint()
            check_objective()
        journal['final_z_um'] = z.move(initial)
        journal['focus'] = summarize(rows)
        save_png(out/'best_sample.png', best[1])
        journal['best_sample'] = {'measurement':best[2], 'metadata':best[3],
                                  'image_region':'roi' if crop_only else 'full_frame',
                                  'note':'Best observed single LoG sample; not a newly acquired fitted-focus image.'}
        journal.update(status='complete', operation={'action':'finished'}, elapsed_s=time.perf_counter()-start_time)
        write_json(out/'stack.json', journal)
    except OperatorStop:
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
        write_json(out/'stack.json', journal)
        (out/'SUMMARY.md').write_text(f'# Focus stack\n\nFAILED: {journal["error"]}\n\nRetained {len(rows)} samples. No return move was attempted after failure. Inspect stack.json; verify position at the microscope before further motion.\n', encoding='utf8')
        raise
    return journal


def report(out, journal):
    from .report import pyplot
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
    best_region = 'crop' if journal.get('settings', {}).get('crop_only') else 'full frame'
    lines += [f'Maximum clipped channel fraction: {clipped:.2%}. Inspect clipping before trusting focus/color comparisons.', '',
              'Boundary peak: change the operator-approved interval and repeat. Flat/multiple peaks: inspect the saved ROI and exposure before widening the sweep.', '',
              f'best_sample.png saves the original {best_region} with the highest single-sample LoG score. The stage returned to its starting height.']
    fig.tight_layout()
    fig.savefig(out/'focus_curves.png')
    plt.close(fig)
    (out/'SUMMARY.md').write_text('\n'.join(lines)+'\n',encoding='utf8')


def main(args):
    validate(args)  # No hardware access for invalid arguments.
    out = local_run_path('focus_stack',args.output_root).resolve()
    out.mkdir(parents=True, exist_ok=False)
    print(f'Results: {out.resolve()}', flush=True)
    sources = [Path(__file__), Path(__file__).with_name('camera.py'), Path(__file__).with_name('z_diagnostics.py'),
               Path(__file__).with_name('nikon_dispatch.py')]
    write_json(out/'run.json', {'utc':datetime.now(timezone.utc).isoformat(),
               'source_sha256':{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in sources}})
    try:
        with real_z(args, connect=True) as z:
            expected = args.objective
            slot, magnification = read_active_objective(z.owner)
            if expected is not None and not math.isclose(expected, magnification):
                raise ValueError(f'Expected {expected:g}x but Nikon reports {magnification:g}x in slot {slot}')
            args.objective = magnification
            args.objective_slot = slot
            print(f'Objective: {magnification:g}x (Nikon slot {slot})', flush=True)
            with MapPreview(args.dll) as camera:
                journal = collect(camera, z, args, out)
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
