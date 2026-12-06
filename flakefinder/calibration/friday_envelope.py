"""Record operator-cleared XY/Z limits for one mount, objective and rotation."""

from datetime import datetime, timezone

from flakefinder.imaging.images import write_json
from flakefinder.calibration.map_recipe import check_xy, finite_array, read_recipe, snapped_z
from flakefinder.calibration.objective_review import observation


IDENTITY = ("mounting_id", "objective", "slot", "stage_rotation_deg", "stage_rotation_unit_code")


def checked_bounds(xy, z, point):
    xy = finite_array(xy, (4,), "XY limits [XMIN XMAX YMIN YMAX]")
    z = finite_array(z, (2,), "Z limits [ZMIN ZMAX]")
    if z[0] >= z[1]:
        raise ValueError("ZMIN must be below ZMAX")
    check_xy(point["stage_mm"], {"xy_bounds_mm": xy.reshape(2, 2)})
    snapped_z(point["z_um"], z)
    return dict(xy_mm=xy.tolist(), z_um=z.tolist())


def create(args):
    scopes = {}
    point = observation(args.point)
    for scope in ("local", "scan"):
        xy, z = getattr(args, scope+"_xy"), getattr(args, scope+"_z")
        if xy is not None or z is not None:
            scopes[scope] = checked_bounds(xy, z, point)
    if not scopes or not args.approved_by.strip():
        raise ValueError("Supply reviewed bounds for at least one scope and the operator's name")
    if args.output.exists():
        raise FileExistsError(args.output)
    record = dict(**{key: point[key] for key in IDENTITY}, scopes=scopes,
                  approved_by=args.approved_by.strip(),
                  approved_utc=datetime.now(timezone.utc).isoformat(),
                  review_observation=str(args.point.resolve()))
    write_json(args.output, record)
    print(args.output)


def resolve(args, point, scope, *, needs_xy=True):
    """Use one approved record or the explicit legacy bound arguments."""
    path = getattr(args, "envelope", None)
    xy, z = getattr(args, "xy_bounds", None), args.z_bounds
    if path is None:
        if (needs_xy and xy is None) or z is None:
            raise ValueError("Supply --envelope or all explicit bounds")
        return xy, z, None
    if xy is not None or z is not None:
        raise ValueError("Use one envelope or explicit bounds")
    record = read_recipe(path)
    if (not record["approved_by"].strip()
            or any(record[key] != point[key] for key in IDENTITY if key != "stage_rotation_deg")
            or abs(record["stage_rotation_deg"]-point["stage_rotation_deg"]) > .02):
        raise ValueError("Envelope approval belongs to a different mount, objective, slot or rotation")
    if scope not in record["scopes"]:
        raise ValueError(f"Envelope has no reviewed {scope} limits")
    limits = record["scopes"][scope]
    checked = checked_bounds(limits["xy_mm"], limits["z_um"], point)
    return checked["xy_mm"], checked["z_um"], dict(path=str(path.resolve()), scope=scope, **record)
