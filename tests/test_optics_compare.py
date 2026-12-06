"""Exercise the offline optics comparison with synthetic hardware readbacks."""
import json

from flakefinder import cli


def test_optics_compare_retains_unavailable_and_measured_changes(tmp_path, capsys):
    for label, aperture, z, mode in [('before', .5, 600, 1), ('after', .6, 601, 2), ('restored', .5, 600, 1)]:
        row = dict(connected={'value':1}, simulation={'value':0}, utc=label,
                   EpiApertureStop={'Value': {'value':aperture, 'status':'read'}},
                   ZDrive={'Position':{'value':z,'status':'read'}},
                   preset_observation_mode={'value':mode,'status':'read'})
        folder = tmp_path/label
        folder.mkdir()
        (folder/'optics.json').write_text(json.dumps(row),encoding='utf8')
    assert cli.main(['optics-compare',str(tmp_path/'before'),str(tmp_path/'after'),
                    '--restored',str(tmp_path/'restored')]) == 0
    report = json.loads(capsys.readouterr().out)
    assert set(report['changed_fields']) == {'preset_observation_mode','ZDrive.Position','EpiApertureStop.Value'}
    assert report['readings']['ZDrive.Position']['matches_baseline_after_return'] is True
    assert report['readings']['EpiLamp.Voltage']['change'] == 'unavailable'
    assert report['physical_illumination'] == 'requires independent observation'
