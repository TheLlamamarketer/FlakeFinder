import json
from types import SimpleNamespace
from unittest.mock import Mock

from tools.lab import dec17


def test_cross_wide_resumes_only_matching_exposure_and_filter_holder(tmp_path, monkeypatch):
    args = SimpleNamespace(phase="cross-wide", placement=None, filters=[620], ladder=False,
                           reference_run=None, filter_placement="slider", max_ms=30000,
                           dry_run=False)
    invoke = Mock()
    monkeypatch.setattr(dec17, "invoke", invoke)
    dec17.spectra(args, tmp_path)
    assert invoke.call_args_list[0].args == ("aperture", 8.5)
    assert "--no-dark" in invoke.call_args.args

    for suffix, cap in (("matching", 30000), ("older-cap", 5000)):
        folder = tmp_path / f"filter_reflectance_50x_{suffix}"
        folder.mkdir()
        (folder / "run.json").write_text(json.dumps({
            "status": "stopped", "created_utc": suffix,
            "configuration": {"mounting_id": "gold-20261217", "illumination": "December 17 cross-wide 50x BF",
                              "wavelengths": [620], "quick": True, "maximum_ms": cap, "filter_placement": "slider", "no_dark": True},
        }))
    invoke.reset_mock()
    dec17.spectra(args, tmp_path)
    invoke.assert_called_once()
    assert invoke.call_args.args[-2:] == ("--resume", tmp_path / "filter_reflectance_50x_matching")


def test_monolayer_iris_uses_stationary_samples_without_bursts(monkeypatch):
    invoke = Mock()
    monkeypatch.setattr(dec17, "invoke", invoke)
    dec17.mono_iris(SimpleNamespace(exposure_roi=None, z_range=[3000, 3200]), "mounted", ("--dry-run",))
    args = invoke.call_args.args
    assert args[:3] == ("research-acquire", "layers", "verified-mono-mounted-irises")
    assert args[args.index("--apertures") + 1] == "1.6,2,3.2,4"
    assert "--burst-seconds" not in args
    assert args[-1] == "--dry-run"


def test_archive_dry_run_does_not_export_or_copy(tmp_path, monkeypatch):
    invoke = Mock()
    monkeypatch.setattr(dec17, "invoke", invoke)
    dec17.closeout(tmp_path / "data", tmp_path / "archive", ("--dry-run",))
    invoke.assert_not_called()
    assert not (tmp_path / "archive").exists()
