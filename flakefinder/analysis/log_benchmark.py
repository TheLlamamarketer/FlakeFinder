"""Time production, cached OpenCV and experimental Numba LoG on saved microscope images."""

import argparse
from contextlib import contextmanager
from importlib.metadata import version
import os
from pathlib import Path
import socket
from threading import Event, Thread
from time import perf_counter, sleep

import cv2
import numpy as np

from flakefinder.analysis.evidence_plots import manifest, plt, save_figure
from flakefinder.imaging.images import gray, read_image, write_json
from flakefinder.imaging.log_backends import BACKENDS, score
from flakefinder.analysis.autofocus_benchmark import write_table
from flakefinder.analysis.rgb_focus import channels


def target(pixels, size):
    if size == 0:
        return pixels
    h, w = pixels.shape[:2]
    if size > min(h, w):
        return None
    y, x = (h-size)//2, (w-size)//2
    return pixels[y:y+size, x:x+size]


def workload(pixels, sigma, backend, mode):
    planes = [gray(pixels)] if mode == "gray" else list(channels(pixels).values())
    return [score(plane, sigma, backend) for plane in planes]


def contention_trial(reader, seconds, job=None):
    ready, stop = Event(), Event()
    timestamps, service, failures = [], [], []

    def receive():
        try:
            with reader() as next_frame:
                next_frame()
                ready.set()
                while not stop.is_set():
                    start = perf_counter()
                    next_frame()
                    received = perf_counter()
                    service.append(1000*(received-start))
                    timestamps.append(received)
        except BaseException as exc:
            failures.append(exc)
        finally:
            ready.set()

    worker = Thread(target=receive, daemon=True)
    worker.start()
    try:
        if not ready.wait(12) or failures:
            raise RuntimeError("Camera contention reader failed to start") from (failures[0] if failures else None)
        start = perf_counter()
        times = []
        while perf_counter()-start < seconds and not failures:
            if job is None:
                sleep(.01)
            else:
                begin = perf_counter()
                job()
                times.append(1000*(perf_counter()-begin))
        end = perf_counter()
        elapsed = end-start
    finally:
        stop.set()
        worker.join(12)
    if worker.is_alive() or failures:
        raise RuntimeError("Camera contention reader did not finish cleanly") from (failures[0] if failures else None)
    samples = [(t, value) for t, value in zip(timestamps, service) if start <= t < end]
    intervals = 1000*np.diff([t for t, _ in samples])
    return dict(elapsed_s=elapsed, delivered_frames=len(samples), delivered_fps=len(samples)/elapsed,
                p95_delivery_interval_ms=float(np.percentile(intervals, 95)) if len(intervals) else None,
                p95_reader_call_ms=float(np.percentile([value for _, value in samples], 95)) if samples else None,
                workload_median_ms=float(np.median(times)) if times else None,
                workload_p95_ms=float(np.percentile(times, 95)) if times else None)


def replay_reader(image):
    """Pace full-image copy and BGR conversion at 15 Hz with the recorded frame."""
    bgr = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)

    @contextmanager
    def reader():
        next_at = perf_counter()

        def read():
            nonlocal next_at
            next_at += 1/15
            sleep(max(0., next_at-perf_counter()))
            return cv2.cvtColor(bgr.copy(), cv2.COLOR_BGR2RGB)
        yield read
    return reader


@contextmanager
def live_reader():
    from flakefinder.hardware.camera import ConstantSettings, NikonCamera

    with NikonCamera() as camera:
        guard = ConstantSettings()

        def read():
            frame = camera.next_frame(3)
            guard.check(frame)
            return frame
        yield read


def plots(dest, rows, contention):
    products = {}
    fig, axes = plt.subplots(2, 2, figsize=(9, 7), layout="constrained")
    # Plot the timings for a single field so the curves differ by method, not source.
    image = rows[0]["image"]
    for (mode, axis_row) in zip(("gray", "rgb_gray"), axes):
        for sigma, ax in zip(sorted({row["sigma_px"] for row in rows})[:2], axis_row):
            labels = sorted({row["label"] for row in rows if row["image"] == image})
            for label in labels:
                points = sorted((r for r in rows if (r["image"], r["label"], r["mode"], r["sigma_px"])
                                == (image, label, mode, sigma)), key=lambda r: r["pixels"])
                if points:
                    ax.plot([r["pixels"] for r in points], [r["median_ms"] for r in points], "o-", label=label)
            ax.set(xscale="log", yscale="log", xlabel="ROI pixels", ylabel="Median scoring time (ms)",
                   title=f"{mode.replace('_', ' + ')} · σ={sigma:g} px")
    axes[0, 0].legend(frameon=False, fontsize=7)
    fig.suptitle(Path(image).name)
    products["log_backend_performance"] = save_figure(fig, dest, "log_backend_performance")
    if contention:
        fig, ax = plt.subplots(figsize=(8, 4), layout="constrained")
        ax.bar([r["label"] for r in contention], [r["p95_delivery_interval_ms"] or 0 for r in contention])
        ax.tick_params(axis="x", labelrotation=25)
        ax.set(ylabel="p95 frame-delivery interval (ms)", title=contention[0]["source"])
        products["camera_thread_contention"] = save_figure(fig, dest, "camera_thread_contention")
    return products


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("images", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sizes", type=int, nargs="+", default=[64, 128, 256, 512, 0],
                        help="Centered ROI sides in pixels. 0 selects the full image.")
    parser.add_argument("--sigmas", type=float, nargs="+", default=[1., 2.])
    parser.add_argument("--repeats", type=int, default=15)
    parser.add_argument("--numba-threads", type=int, nargs="+", default=[1, 3, 6])
    parser.add_argument("--opencv-only", action="store_true")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--replay-camera", action="store_true", help="Paced recorded-image producer on this host")
    source.add_argument("--live-camera", action="store_true", help="Stationary DS-Fi3 stream on BOLOTIN18")
    parser.add_argument("--confirm-exclusive-control", action="store_true")
    parser.add_argument("--seconds", type=float, default=3.)
    args = parser.parse_args(argv)
    if args.repeats < 1 or min(args.sizes) < 0 or not 1 <= args.seconds <= 30:
        parser.error("Use positive repeats, nonnegative sizes and 1–30 seconds per contention trial")
    if not all(np.isfinite(sigma) and sigma > 0 for sigma in args.sigmas):
        parser.error("Use positive finite sigmas")
    if args.live_camera and (socket.gethostname().casefold() != "bolotin18" or not args.confirm_exclusive_control):
        parser.error("Live contention requires BOLOTIN18 and exclusive camera control")
    threads = None
    variants = [(backend, None) for backend in BACKENDS if backend != "numba"]
    if not args.opencv_only:
        import numba
        threads = numba
        if not all(1 <= n <= numba.config.NUMBA_NUM_THREADS for n in args.numba_threads):
            parser.error(f"Use Numba thread counts in 1..{numba.config.NUMBA_NUM_THREADS}")
        variants.extend(("numba", n) for n in args.numba_threads)
    previous_cv = cv2.getNumThreads()
    previous_nb = threads.get_num_threads() if threads else None
    cv2.setNumThreads(1)
    rows, contention, warm = [], [], {}
    images = [read_image(path) for path in args.images]
    try:
        for backend, n in variants:
            label = backend if n is None else f"numba ({n})"
            if n is not None:
                threads.set_num_threads(n)
            begin = perf_counter()
            workload(images[0][:128, :128], args.sigmas[0], backend, "rgb_gray")
            warm[label] = 1000*(perf_counter()-begin)
        for path, pixels in zip(args.images, images):
            for size in args.sizes:
                roi = target(pixels, size)
                if roi is None:
                    continue
                for sigma in args.sigmas:
                    if min(roi.shape[:2]) <= 2*np.ceil(4*sigma):
                        continue
                    for mode in ("gray", "rgb_gray"):
                        reference = np.asarray(workload(roi, sigma, "opencv", mode))
                        for backend, n in variants:
                            if n is not None:
                                threads.set_num_threads(n)
                            values = np.asarray(workload(roi, sigma, backend, mode))
                            times = []
                            for _ in range(args.repeats):
                                begin = perf_counter()
                                workload(roi, sigma, backend, mode)
                                times.append(1000*(perf_counter()-begin))
                            error = abs(values-reference)
                            rows.append(dict(image=str(path.resolve()), height=roi.shape[0], width=roi.shape[1],
                                             pixels=roi.shape[0]*roi.shape[1], sigma_px=sigma, mode=mode, backend=backend,
                                             label=backend if n is None else f"numba ({n})", numba_threads=n,
                                             scores=values.tolist(), max_abs_error=float(error.max()),
                                             max_relative_error=float((error/np.maximum(abs(reference), 1e-10)).max()),
                                             agrees=bool(np.allclose(values, reference, rtol=1e-4, atol=1e-6)),
                                             median_ms=float(np.median(times)), p95_ms=float(np.percentile(times, 95))))
        if args.replay_camera or args.live_camera:
            image = max(images, key=lambda im: im.shape[0]*im.shape[1])
            roi = target(image, 512)
            if roi is None:
                roi = image
            source_label = "Live stationary DS-Fi3 reader" if args.live_camera else "Recorded-image producer at 15 Hz"
            reader = live_reader if args.live_camera else replay_reader(image)
            contention.append(dict(source=source_label, label="reader only", **contention_trial(reader, args.seconds)))
            for backend, n in variants:
                if n is not None:
                    threads.set_num_threads(n)
                contention.append(dict(source=source_label, label=backend if n is None else f"numba ({n})",
                                       **contention_trial(reader, args.seconds,
                                                          lambda: workload(roi, 2., backend, "rgb_gray"))))
    finally:
        cv2.setNumThreads(previous_cv)
        if threads is not None:
            threads.set_num_threads(previous_nb)
    if not rows:
        parser.error("No requested ROI had a valid interior")
    args.output.mkdir(parents=True, exist_ok=False)
    write_table(args.output/"timings.csv", rows)
    write_table(args.output/"contention.csv", contention)
    write_json(args.output/"conditions.json", dict(host=socket.gethostname(), logical_cpus=os.cpu_count(),
               cv_threads=1, repeats=args.repeats,
               numba_warmup_ms=warm, opencv=cv2.__version__, numpy=np.__version__,
               numba=version("numba") if threads else None, agreeing_rows=sum(row["agrees"] for row in rows),
               rows=len(rows)))
    manifest(args.output, args.images, plots(args.output, rows, contention),
             data_kind="saved microscope images; contention mode recorded separately in contention.csv",
             code=(__file__, Path(__file__).parents[1]/"imaging/log_backends.py",
                   Path(__file__).parents[1]/"imaging/log_numba.py",
                   Path(__file__).parents[1]/"workflows/focus_experiment.py"))
    print(args.output.resolve())


if __name__ == "__main__":
    main()
