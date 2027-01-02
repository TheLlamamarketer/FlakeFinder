"""Operate the microscope and replay local evidence from one checkout."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import sys
import uuid

from .history import history_path
from .workspace import roots

OFFLINE_WORKFLOWS = {
    'positions': ('flakefinder.positioning', 'positions'),
    'single-scan': ('flakefinder.workflows.single_scan', None),
    'find-flakes': ('flakefinder.detection.catalogue', None),
    'flake-results': ('flakefinder.ui.flake_results', None),
    'focus-replay': ('flakefinder.analysis.sparse_focus', None),
    'replay': ('flakefinder.replay', None),
    'burst-review': ('flakefinder.workflows.color_test', 'burst-review'),
    'research-storage-benchmark': ('flakefinder.analysis.research_storage', None),
    'research-export': ('flakefinder.analysis.optical_research', None),
    'compact-images': ('flakefinder.analysis.compact_tiff_archive', None),
    'mosaic-repair': ('flakefinder.analysis.small_mosaic', 'repair'),
    'edge-candidates': ('flakefinder.workflows.monday_targets', 'find'),
    'motion-envelope': ('flakefinder.workflows.friday', 'envelope'),
    'objective-calibration': ('flakefinder.workflows.friday', 'objectives'),
    'raster-plan': ('flakefinder.workflows.predicted_raster', 'plan'),
    'route-plan': ('flakefinder.workflows.friday', 'route-plan'),
    'surface-survey-plan': ('flakefinder.workflows.sample_surface', 'plan'),
    'cross-map-plan': ('flakefinder.workflows.recover_map', 'plan'),
}

LIVE_WORKFLOWS = {
    'autofocus': ('flakefinder.workflows.autofocus', None),
    'live-scan': ('flakefinder.workflows.attended_scan', None),
    'research-acquire': ('flakefinder.workflows.optical_research', None),
    'research-mosaic': ('flakefinder.workflows.research_mosaic', None),
    'research-init': ('flakefinder.workflows.research_mount', None),
    **{k: ('flakefinder.positioning', k) for k in ('position','move','move-relative')},
    'manual': ('flakefinder.diagnostics.cli', 'view'),
    'spectra': ('flakefinder.workflows.filter_reflectance', None),
    'flatfield': ('flakefinder.workflows.flatfield_profiles', 'capture-manual'),
    'camera-series': ('flakefinder.workflows.color_test', None),
    'raster': ('flakefinder.workflows.predicted_raster', 'run'),
    'route': ('flakefinder.workflows.friday', 'route-run'),
    'point': ('flakefinder.workflows.friday', 'point'),
    'stack': ('flakefinder.workflows.friday', 'stack'),
    'focus-stack': ('flakefinder.workflows.run_focus_stack', None),
    'cross-map': ('flakefinder.workflows.recover_map', 'scan'),
    'surface-survey': ('flakefinder.workflows.sample_surface', 'capture'),
    'camera-rate': ('flakefinder.workflows.camera_rate', None),
}


def emit(value):
    print(json.dumps(value,indent=2,ensure_ascii=True,allow_nan=False,default=str))


def capture(directory,count,timeout, *, dll=None, index=None, raw=False, expect_scene='linear',
            exposure_us=None, archive_png=False, tiff_level=5):
    from flakefinder.hardware.camera import (
        EXPOSURE_RANGE_MS, SCENE_PRESETS, ConstantSettings, NikonCamera, exposure_matches, first_scene_frame,
        processing_codes, require_scene, valid_manual_exposure, verified_exposure, white_balance_codes,
    )
    from flakefinder.imaging.images import require_scan_tiff,write_tiff,write_json
    from flakefinder.storage.capture_archive import CaptureArchive
    from .runtime import checkpoint,event
    if exposure_us is not None and not valid_manual_exposure(exposure_us):
        raise ValueError(f"Manual exposure must be {EXPOSURE_RANGE_MS}")
    expected = None if expect_scene == 'current' else SCENE_PRESETS[expect_scene]
    revision=None
    if not archive_png:
        require_scan_tiff(tiff_level)
    archive = CaptureArchive(directory, png=True) if archive_png else None
    complete = False
    try:
        with NikonCamera(dll, index, retain_raw=raw) as camera:
            for i in range(count):
                segment=checkpoint(f'capture {i+1}/{count}',segmented=True)
                frame = first_scene_frame(camera, expected, timeout) if i == 0 else camera.fresh_frame(timeout)
                if exposure_us is not None:
                    if i == 0:
                        frame = verified_exposure(camera,exposure_us,initial=frame,timeout=timeout)
                    elif not exposure_matches(frame.metadata, exposure_us):
                        raise RuntimeError('Delivered exposure differs from the requested capture setting')
                if expected is not None:
                    require_scene(frame.metadata, expected)
                if revision!=segment:
                    guard=ConstantSettings()
                    profile=(white_balance_codes(frame.metadata),processing_codes(frame.metadata))
                    event('segment_settings',segment=segment,expected_scene_code=expected,delivered=frame.metadata)
                    revision=segment
                if count>1:
                    guard.check(frame)
                    if (white_balance_codes(frame.metadata),processing_codes(frame.metadata))!=profile:
                        raise RuntimeError('Delivered color profile changed during the burst')
                name=f'frame_{i+1:04d}'
                metadata={**frame.metadata,'schema_version':1,'segment':segment,'frame_index':i+1}
                image = directory/(name+'.tif')
                write_tiff(image,frame.pixels,metadata,zstd_level=None if archive_png else tiff_level)
                write_json(directory/(name+'.json'),metadata)
                if raw:
                    with (directory/(name+'.bin')).open('xb') as stream:
                        stream.write(frame.raw)
                if archive:
                    archive.submit(image)
                event('saved',frame=name,segment=segment)
        complete = True
    finally:
        if archive:
            outcome = archive.finish(complete=complete)
            event('background_processing', **outcome)
            if outcome["status"] == "failed":
                print(f'Background processing requires review: {outcome["error"]}', flush=True)


def parser():
    root=argparse.ArgumentParser(prog='ff',description=__doc__)
    root.add_argument('--session', dest='attached_session',
                      help='Attach a live experiment or optics survey to an existing session')
    commands=root.add_subparsers(dest='command',required=True)
    for key in ('positions','autofocus','live-scan','single-scan','position','move','move-relative','find-flakes','flake-results','focus-replay'):
        commands.add_parser(key)
    for name,help_text in [('doctor','Inspect installed dependencies and storage offline'),
                           ('serve','Run the local instrument owner on the microscope PC'),
                           ('service-status','Inspect the local instrument owner and current workflow'),
                           ('service-stop','Shut down the idle instrument service'),
                           ('optics-status','Read installed Nikon accessory properties without changing optics'),
                           ('methods','Show scientific method selections and evidence')]:
        commands.add_parser(name,help=help_text)
    p=commands.add_parser('view',help='Observe a live experiment or review saved images and journals')
    p.add_argument('--saved',type=Path,nargs='?',const=True,
                   help='Browse the configured history or open a saved folder, image or journal offline')
    p=commands.add_parser('optics-compare',help='Compare saved read-only Nikon surveys without hardware')
    p.add_argument('before',type=Path)
    p.add_argument('after',type=Path)
    p.add_argument('--restored',type=Path,help='Optional survey after returning to the starting setting')
    p=commands.add_parser('aperture', help='Set the Nikon epi aperture at the attended 50x brightfield setup')
    p.add_argument('mm', type=float, nargs='?', default=2.0, help='Aperture opening in millimetres within Nikon readback limits (default: 2.0)')
    p=commands.add_parser('illumination',help='Apply an attended Nikon preset at the demonstrated 100x BD setup')
    p.add_argument('mode',choices=('bf','df'))
    p.add_argument('--point',type=Path,required=True)
    p.add_argument('--envelope',type=Path,required=True)
    p.add_argument('--confirm-bd-and-clearance',action='store_true',help=argparse.SUPPRESS)
    p=commands.add_parser('tango-status',help='Read Tango firmware identity, axis units, state, and native position')
    p.add_argument('--port',default='COM7')
    p.add_argument('--baud',type=int,default=9600)
    p=commands.add_parser('catalogue',help='Index saved acquisition metadata into a new CSV')
    p.add_argument('output',type=Path)
    p.add_argument('--root',type=Path)
    p=commands.add_parser('review-friday',help='Replay the 4 December archive into a new JSON file')
    p.add_argument('output',type=Path)
    p.add_argument('--root',type=Path,help='dec04-candidate directory')
    p=commands.add_parser('session-new',help='Start a persistent local session')
    p.add_argument('--note',default='')
    p=commands.add_parser('register',help='Register an approximate chip position for this mounting')
    for key in ('session','chip','mount','support'):
        p.add_argument(key)
    pose=p.add_mutually_exclusive_group(required=True)
    pose.add_argument('--xy-mm',type=float,nargs=2)
    pose.add_argument('--point',type=Path,help='Use recorded stage XY and mounting from a stationary observation')
    p.add_argument('--substrate')
    p.add_argument('--material')
    p.add_argument('--substrate-profile',help='Link the physical chip to a registered substrate profile ID')
    p=commands.add_parser('substrate-profile',help='Register a reusable versioned substrate profile from JSON')
    p.add_argument('source',type=Path)
    p=commands.add_parser('session-show',help='Inspect mounting and surface evidence')
    p.add_argument('session')
    p=commands.add_parser('session-check',help='Compare a fresh observation with a recorded surface')
    p.add_argument('mount')
    p.add_argument('observation',type=Path)
    p=commands.add_parser('boundary',help='Measure mounting corners from marked edges and matching optics')
    p.add_argument('mount')
    p.add_argument('points',type=Path)
    p.add_argument('optics',type=Path)
    p.add_argument('--objective',type=int,required=True,choices=(5,10,20,50,100))
    p=commands.add_parser('chip-init-plan',help='Estimate a registered chip boundary and order candidates from a saved overview')
    p.add_argument('mount')
    p.add_argument('overview',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--template',type=Path,help='Optional independently selected interior cross template')
    p.add_argument('--edge-reserves',type=int,choices=(1,2,3),default=1)
    p=commands.add_parser('surface',help='Fit a mounting surface and evaluate independent interior stacks')
    p.add_argument('mount')
    surface_input=p.add_mutually_exclusive_group(required=True)
    surface_input.add_argument('layout',type=Path,nargs='?',help='Existing stack layout JSON')
    surface_input.add_argument('--evidence-dir',type=Path,help='Read edge and interior run folders directly')
    p.add_argument('--max-holdout-error-um',type=float,help='Required tolerance for --evidence-dir')
    p=commands.add_parser('capture',help='Acquire native RGB frames as compressed TIFFs')
    p.add_argument('--frames',type=int,default=1)
    p.add_argument('--timeout',type=float,default=10)
    p.add_argument('--session',help='Attach output to an existing session')
    p.add_argument('--output', type=Path, help='Explicit new output directory for a standalone capture')
    p.add_argument('--dll', type=Path, help='Explicit camera SDK DLL')
    p.add_argument('--index', type=int, help='Physical DS-Fi3 device index')
    p.add_argument('--raw', action='store_true', help='Also retain the complete original SDK buffer')
    p.add_argument('--archive-png', action=argparse.BooleanOptionalAction, default=False,
                   help='Convert captures to verified PNGs instead of keeping compressed TIFFs')
    p.add_argument('--tiff-level',type=int,choices=(1,5),default=5,
                   help='ZSTD level (1 for speed, default: 5)')
    p.add_argument('--exposure-us',type=int,help='Request and verify an exact manual exposure in microseconds')
    p.add_argument('--expect-scene', choices=('linear','wafer-ic','default','current'), default='linear',
                   help='Select and verify the Nikon scene (default: linear); current leaves it as configured')
    for name,help_text in [('compact-images','Convert and verify a local TIFF folder as reversible PNGs'),
                           ('replay','Inspect recorded microscope frames and positions offline'),
                           ('mosaic-repair','Validate and rebuild a small saved grid offline'),
                           ('edge-candidates','Find chip edges in a saved coarse overview for review'),
                           ('motion-envelope','Record operator-reviewed limits for a mounted chip'),
                           ('objective-calibration','Evaluate measured objective offsets from saved data'),
                           ('raster-plan','Prepare a predicted raster from saved observations'),
                           ('route-plan','Prepare a survey or revisit from saved observations'),
                           ('surface-survey-plan','Review a saved surface-survey recipe'),
                           ('cross-map-plan','Review a saved cross-grid recipe'),
                           ('manual','Open established interactive DS-Fi3 and stage controls'),
                           ('spectra','Acquire the existing filter-reflectance sequence'),
                           ('flatfield','Acquire an operator-positioned flat-field grid'),
                           ('camera-series','Measure stationary exposure, gain, white balance, noise or stability'),
                           ('point','Record a stationary mounted sample and instrument pose'),
                           ('stack','Acquire the existing motion-envelope-checked single-site stack'),
                           ('research-storage-benchmark','Verify lossless storage alternatives on saved TIFFs'),
                           ('burst-review','Analyze saved stationary burst frames offline'),
                           ('research-export','Replay and archive saved optical research measurements'),
                           ('focus-stack','Acquire a standalone bounded focus stack'),
                           ('research-acquire','Run an attended optical research experiment'),
                           ('research-mosaic','Acquire a reviewed native-frame research mosaic'),
                           ('research-init','Initialize a reviewed research-chip mounting'),
                           ('cross-map','Acquire a reviewed cross grid'),
                           ('surface-survey','Acquire a reviewed sample-surface survey'),
                           ('camera-rate','Measure delivered full-frame rate at specified exposures'),
                           ('raster','Execute an existing approved predicted-raster plan'),
                           ('route','Execute a previously prepared survey or revisit route')]:
        commands.add_parser(name,help=help_text,add_help=False)
    return root


def main(argv=None, *, in_service=False):
    argv=list(sys.argv[1:] if argv is None else argv)
    if len(argv) >= 3 and argv[0] == '--session':
        attached = argv[1]
        argv = argv[2:]
    else:
        attached = None
    command=argv[0] if argv else None
    forwarded=command in OFFLINE_WORKFLOWS or command in LIVE_WORKFLOWS
    a=parser().parse_args(argv[:1] if forwarded else argv)
    command=a.command
    from . import service
    if attached and (command not in service.LIVE or command=='manual'):
        parser().error('--session requires an experiment or optics survey')
    if command in OFFLINE_WORKFLOWS:
        from importlib import import_module
        module, action = OFFLINE_WORKFLOWS[command]
        return import_module(module).main(([action] if action else []) + argv[1:]) or 0
    manual_surface = command == 'research-init' and any(
        arg == '--manual-survey' or arg.startswith('--manual-survey=') for arg in argv[1:])
    if manual_surface or (command in ('research-acquire', 'research-init', 'research-mosaic') and '--dry-run' in argv[1:]):
        from importlib import import_module
        module, _ = LIVE_WORKFLOWS[command]
        return import_module(module).main(argv[1:])
    if command in ("live-scan", "research-init", "research-mosaic", "research-acquire") and not any(
            flag in argv for flag in ("--help", "-h")):
        import os
        import socket
        if socket.gethostname().casefold() == "bolotin18":
            location = roots()["data"]
            configured_data = os.environ.get("FLAKEFINDER_DATA")
            explicit_data_directory = bool(configured_data and location.is_absolute()
                                           and location != location.parent and location.is_dir())
            if (location.drive.casefold() == os.environ.get("SystemDrive", "").casefold()
                    and not explicit_data_directory):
                parser().error("Configure the local data root on the acquisition drive before a research run")
    if command in service.LIVE and not in_service and not any(arg in ('--help','-h') for arg in argv):
        return service.submit((['--session',attached] if attached else [])+argv)
    if command=='serve':
        service.serve()
    elif command=='optics-compare':
        from .hardware.optics import compare
        emit(compare(a.before,a.after,a.restored))
    elif command=='service-status':
        emit(service.status())
    elif command=='service-stop':
        service.stop()
    elif command=='doctor':
        import importlib.util
        import platform
        emit(dict(host=platform.node(),python=sys.version,roots=roots(),
                  available={m:importlib.util.find_spec(m) is not None for m in
                             ('numpy','cv2','scipy','tifffile','PIL','skimage','matplotlib','psutil',
                              'tkinter','PyQt6','serial','pythoncom')}))
    elif command=='methods':
        emit(json.loads(Path(__file__).with_name('methods.json').read_bytes()))
    elif command=='catalogue':
        from .catalogue import catalogue
        print(catalogue(a.root or roots()['history'],a.output),'journals indexed')
    elif command=='review-friday':
        from .friday_review import review
        root=a.root or history_path(roots()['history'], '2026-12-04/flakefinder/dec04-candidate')
        if a.output.resolve().is_relative_to(root.resolve()):
            raise ValueError('Store replay products outside the source dataset')
        if a.output.exists():
            raise FileExistsError(a.output)
        result=review(root)
        with a.output.open('x',encoding='utf8') as stream:
            json.dump(result,stream,indent=2,allow_nan=False)
        print(a.output)
    elif command in ('session-new','register','session-show','session-check','surface','boundary','substrate-profile','chip-init-plan'):
        from . import sessions
        with sessions.database() as db:
            if command=='session-new':
                print(sessions.start(db,a.note))
            elif command=='substrate-profile':
                emit(sessions.store_substrate_profile(db,a.source))
            elif command=='register':
                if a.point:
                    sessions.register_point(db,a.session,a.chip,a.mount,a.support,a.point,a.substrate,a.material,
                                            substrate_profile=a.substrate_profile)
                else:
                    sessions.register(db,a.session,a.chip,a.mount,a.support,a.xy_mm,a.substrate,a.material,
                                      substrate_profile=a.substrate_profile)
                emit(sessions.describe(db,a.session))
            elif command=='boundary':
                emit(sessions.boundary(db,a.mount,a.points,a.optics,a.objective))
            elif command=='chip-init-plan':
                from .workflows.chip_initialization import plan
                emit(plan(db,a.mount,a.overview,a.output,template=a.template,reserves=a.edge_reserves))
            elif command=='surface':
                if (a.evidence_dir is None) != (a.max_holdout_error_um is None):
                    parser().error('--evidence-dir and --max-holdout-error-um must be supplied together')
                emit(sessions.calibrate(db,a.mount,a.layout,evidence=a.evidence_dir,
                                        holdout_limit=a.max_holdout_error_um))
            elif command=='session-check':
                emit(sessions.check_observation(db,a.mount,a.observation))
            else:
                emit(sessions.describe(db,a.session))
    elif command=='view':
        if a.saved is not None:
            source = roots()['history'] if a.saved is True else a.saved
            if not source.exists():
                parser().error(f'Saved evidence path does not exist: {source}')
            from .ui.saved_view import show
            show(source)
        else:
            from .ui.observer import show
            show()
    else:
        from .runtime import run
        if command=='optics-status':
            from .hardware.optics import survey
            workflow=survey
        elif command=='aperture':
            from .hardware.optics import set_aperture
            def workflow(directory):
                return set_aperture(directory, a.mm)
        elif command=='illumination':
            from .hardware.optics import set_observation_mode
            def workflow(directory):
                return set_observation_mode(directory, 1 if a.mode=='bf' else 2, a.point, a.envelope)
        elif command=='tango-status':
            from .hardware.tango_status import survey
            def workflow(directory):
                return survey(directory,a.port,a.baud)
        elif command=='capture':
            if not (1<=a.frames<=1000 and 0<a.timeout<=120):
                raise ValueError('Capture requires 1..1000 frames and a finite timeout in (0,120] s')
            if a.output and (attached or a.session):
                raise ValueError('A session capture uses its session directory. For an explicit output, omit --session.')
            def workflow(directory):
                return capture(directory,a.frames,a.timeout,dll=a.dll,index=a.index,raw=a.raw,
                               expect_scene=a.expect_scene,exposure_us=a.exposure_us,archive_png=a.archive_png,
                               tiff_level=a.tiff_level)
        else:
            from importlib import import_module
            module, action = LIVE_WORKFLOWS[command]
            execute = import_module(module).main
            args = ([action] if action else []) + argv[1:]
            if command=='camera-series' and args and args[0] not in (
                    '--help','-h','exposure','gain','white-balance','one-push','noise-burst','high-snr','dark','flat','stability'):
                raise ValueError('Select a physical camera-series mode or use --help')
            if any(arg in ('--help','-h') for arg in args):
                return execute(args)
            if command=='manual':
                import socket
                if socket.gethostname().casefold()!='bolotin18':
                    raise RuntimeError('Live controls require BOLOTIN18')
                return execute(args)
            def workflow(directory):
                return execute(args)
        location=roots()['data']
        session = attached or getattr(a,'session',None)
        if session:
            from .sessions import database, require_session
            with database() as db:
                require_session(db,session)
            location=location/'sessions'/session
        run_dir=getattr(a,'output',None) or location/(command+'_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:8])
        run_dir=run_dir.resolve()
        journal_args = (['--session',attached] if attached else [])+argv
        print(run(command,run_dir,workflow,retain_owner=in_service,argv=journal_args))
    return 0
