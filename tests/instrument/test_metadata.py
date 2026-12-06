from pathlib import Path
import tempfile
import unittest

import numpy as np
import tifffile

from flakefinder.calibration.metadata import inspect_tiff, xml_fields


class MetadataTests(unittest.TestCase):
    def test_camera_identity_and_scale_are_candidates_only(self):
        xml = '<variant><m_GrabberString value="Nikon DS-Ri2"/><m_SWNameString value="NIS-Elements D"/></variant>'
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"fixture.tif"
            blob = xml.encode("utf-16-le")
            tifffile.imwrite(path,np.zeros((10,10),np.uint8),metadata=None,
                             extratags=[(65326,"d",1,0.03,False),(65332,"B",len(blob),blob,False)])
            result = inspect_tiff(path)
            self.assertEqual(result["camera_name"],"Nikon DS-Ri2")
            self.assertEqual(result["nis_65326_candidate_um_per_pixel"],0.03)
            self.assertFalse(result["calibration_applied"])
            self.assertTrue(any("not the target" in warning for warning in result["warnings"]))

    def test_generic_dpi_does_not_become_microscope_scale(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"fixture.tif"
            tifffile.imwrite(path,np.zeros((10,10),np.uint8),resolution=(300,300),resolutionunit="INCH")
            self.assertIsNone(inspect_tiff(path)["nis_65326_candidate_um_per_pixel"])

    def test_readable_xml_on_odd_boundary_and_malformed_xml(self):
        xml = '<variant><m_GrabberString value="Nikon DS-Fi3"/></variant>'
        self.assertEqual(xml_fields(b"x"+xml.encode("utf-16-le"))["m_GrabberString"],"Nikon DS-Fi3")
        self.assertEqual(xml_fields('<variant><broken></variant>'.encode("utf-16-le")),{})
