import unittest
import math
import sys
import os

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import mathutils
from tools import compute_car_camera_geometry, configure_camera_optics, blender_to_ac_camera_data


class TestCameraRig(unittest.TestCase):
    def setUp(self):
        import bpy
        # Clean test scene
        for obj in list(bpy.data.objects):
            bpy.data.objects.remove(obj, do_unlink=True)
        for cam in list(bpy.data.cameras):
            bpy.data.cameras.remove(cam, do_unlink=True)

        # Create a mock car body mesh
        mesh = bpy.data.meshes.new("BODY")
        # Simple box: X: [-0.9, 0.9], Y: [-2.1, 2.1], Z: [0.0, 1.45]
        verts = [
            (-0.9, -2.1, 0.0), (0.9, -2.1, 0.0), (0.9, 2.1, 0.0), (-0.9, 2.1, 0.0),
            (-0.9, -2.1, 1.45), (0.9, -2.1, 1.45), (0.9, 2.1, 1.45), (-0.9, 2.1, 1.45),
        ]
        faces = [(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (2, 3, 7, 6), (0, 3, 7, 4), (1, 2, 6, 5)]
        mesh.from_pydata(verts, [], faces)
        mesh.update()
        self.body_obj = bpy.data.objects.new("BODY", mesh)
        bpy.context.scene.collection.objects.link(self.body_obj)

        # Create steering wheel empty
        self.steer_obj = bpy.data.objects.new("STEER_HR", None)
        self.steer_obj.location = (0.375, -0.430, 0.920)
        bpy.context.scene.collection.objects.link(self.steer_obj)
        bpy.context.view_layer.update()

    def test_camera_geometry_calculation(self):
        import bpy
        specs = compute_car_camera_geometry(bpy.context)

        self.assertIn("AC_CAM_DRIVEREYES", specs)
        self.assertIn("AC_CAM_DASH", specs)
        self.assertIn("AC_CAM_BONNET", specs)
        self.assertIn("AC_CAM_BUMPER", specs)
        self.assertIn("AC_CAM_CHASE", specs)

        driver = specs["AC_CAM_DRIVEREYES"]
        dash = specs["AC_CAM_DASH"]
        bonnet = specs["AC_CAM_BONNET"]
        bumper = specs["AC_CAM_BUMPER"]
        chase = specs["AC_CAM_CHASE"]

        # Check focal lengths
        self.assertEqual(driver["lens"], 35.0)
        self.assertEqual(dash["lens"], 31.0)
        self.assertEqual(bonnet["lens"], 31.0)
        self.assertEqual(bumper["lens"], 26.0)
        self.assertEqual(chase["lens"], 42.0)

        # Check positions inside realistic bounds (roof = 1.45m)
        self.assertLess(driver["pos"].z, 1.45)
        self.assertGreater(driver["pos"].z, 0.80)
        self.assertAlmostEqual(driver["pos"].x, 0.375, places=2)

        # Bumper position at front tip
        self.assertAlmostEqual(bumper["pos"].y, -2.14, delta=0.1)
        self.assertAlmostEqual(bumper["pos"].z, 0.58, delta=0.1)

        # Chase position behind car
        self.assertGreater(chase["pos"].y, 2.10)
        self.assertGreater(chase["pos"].z, 1.45)

    def test_camera_optics_and_orientation(self):
        import bpy
        cam_data = bpy.data.cameras.new("TestCam")
        cam_obj = bpy.data.objects.new("TestCam", cam_data)
        bpy.context.scene.collection.objects.link(cam_obj)

        spec = {
            "pos": mathutils.Vector((0.375, -0.05, 1.12)),
            "lens": 35.0,
            "pitch": -2.5,
            "clip_start": 0.05,
            "clip_end": 2000.0,
        }
        configure_camera_optics(cam_obj, spec)

        self.assertEqual(cam_obj.data.lens_unit, 'MILLIMETERS')
        self.assertEqual(cam_obj.data.sensor_width, 36.0)
        self.assertEqual(cam_obj.data.lens, 35.0)
        self.assertAlmostEqual(cam_obj.data.clip_start, 0.05, places=3)
        self.assertAlmostEqual(cam_obj.data.clip_end, 2000.0, places=1)

        # Verify pitch extraction matches
        bpy.context.view_layer.update()
        ac_pos, ac_fwd, ac_up, pitch_deg = blender_to_ac_camera_data(cam_obj)
        self.assertAlmostEqual(pitch_deg, -2.5, places=1)

    def test_coordinate_transforms_invertible(self):
        from tools import blender_to_ac_pos, ac_to_blender_pos
        test_points = [
            mathutils.Vector((0.375, -0.05, 1.12)),
            mathutils.Vector((0.0, -2.15, 0.38)),
            mathutils.Vector((0.0, -1.15, 1.05)),
            mathutils.Vector((0.0, 5.90, 1.80)),
        ]
        for pt in test_points:
            ac_pt = blender_to_ac_pos(pt)
            b_pt = ac_to_blender_pos(ac_pt)
            self.assertAlmostEqual(pt.x, b_pt.x, places=4)
            self.assertAlmostEqual(pt.y, b_pt.y, places=4)
            self.assertAlmostEqual(pt.z, b_pt.z, places=4)

    def test_camera_export_uses_graphic_coordinates(self):
        import bpy
        import tempfile
        import configparser
        from tools import KN5_OT_SetupCarCameras, KN5_OT_ExportCarCameras

        bpy.ops.kn5.setup_car_cameras()
        driver_cam = bpy.data.objects.get("AC_CAM_DRIVEREYES")
        self.assertIsNotNone(driver_cam)
        # Driver cam should be at human eye level (~1.12m)
        self.assertAlmostEqual(driver_cam.location.z, 1.12, delta=0.1)

        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = os.path.join(tmpdir, "data")
            os.makedirs(data_dir, exist_ok=True)
            car_ini_path = os.path.join(data_dir, "car.ini")
            with open(car_ini_path, "w", encoding="utf-8") as f:
                f.write("[BASIC]\nGRAPHICS_OFFSET=0,-0.582,-0.346\n[GRAPHICS]\n")

            # Mock export
            bpy.ops.kn5.export_car_cameras(filepath=car_ini_path)

            cp = configparser.ConfigParser(strict=False)
            cp.read(car_ini_path)
            self.assertIn("GRAPHICS", cp)
            g = cp["GRAPHICS"]
            self.assertIn("DRIVEREYES", g)
            coords = [float(x.strip()) for x in g["DRIVEREYES"].split(",")]
            # In AC graphic coordinates, Y is UP.
            # Driver eyes Y MUST be around 1.12m, NOT subtracted by offset to 0.53m!
            self.assertAlmostEqual(coords[1], 1.12, delta=0.15)
            self.assertGreater(coords[1], 0.95, "DRIVEREYES Y must not be corrupted/dropped to floor level")


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0]])
