import os
import tempfile
import unittest

import bpy

from KN5Export import exporter, tools


class TestWorkflowUpgrades(unittest.TestCase):
    def setUp(self):
        bpy.ops.preferences.addon_enable(module="KN5Export")
        self._cleanup_objs = []
        self._cleanup_mats = []
        self._cleanup_imgs = []
        self._cleanup_cols = []

    def tearDown(self):
        bpy.context.scene.kn5_lights.entries.clear()
        for cname in self._cleanup_cols:
            c = bpy.data.collections.get(cname)
            if c:
                for o in list(c.objects):
                    c.objects.unlink(o)
                    if o.name.startswith("TEST_WF_") or "_LOD_" in o.name:
                        bpy.data.objects.remove(o, do_unlink=True)
                bpy.data.collections.remove(c)
        for o in list(bpy.data.objects):
            if o.name.startswith("TEST_WF_"):
                bpy.data.objects.remove(o, do_unlink=True)
        for m in list(bpy.data.materials):
            if m.name.startswith("TEST_WF_"):
                bpy.data.materials.remove(m)
        for img in list(bpy.data.images):
            if img.name.startswith("TEST_WF_"):
                bpy.data.images.remove(img)

    def test_visible_only_filters_hidden_objects(self):
        m = bpy.data.meshes.new("TEST_WF_VIS")
        o_vis = bpy.data.objects.new("TEST_WF_VISIBLE", m)
        o_hid = bpy.data.objects.new("TEST_WF_HIDDEN", m.copy())
        bpy.context.scene.collection.objects.link(o_vis)
        bpy.context.scene.collection.objects.link(o_hid)
        o_hid.hide_set(True)

        exp = exporter.KN5Exporter(bpy.context, "dummy.kn5", {"visible_only": True})
        targets = exp._get_target_objects()
        names = {o.name for o in targets}
        self.assertIn("TEST_WF_VISIBLE", names)
        self.assertNotIn("TEST_WF_HIDDEN", names)

    def test_diagnostics_detects_and_syncs_node_textures(self):
        img = bpy.data.images.new("TEST_WF_DIFF.png", width=4, height=4)
        mat = bpy.data.materials.new("TEST_WF_MAT_UNSYNCED")
        mat.use_nodes = True
        nt = mat.node_tree
        tex_node = nt.nodes.new("ShaderNodeTexImage")
        tex_node.image = img
        bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
        nt.links.new(tex_node.outputs["Color"], bsdf.inputs["Base Color"])

        mesh = bpy.data.meshes.new("TEST_WF_MAT_OBJ")
        obj = bpy.data.objects.new("TEST_WF_MAT_OBJ", mesh)
        obj.data.materials.append(mat)
        bpy.context.scene.collection.objects.link(obj)

        bpy.ops.kn5.run_diagnostics()
        msgs = [iss.message for iss in bpy.context.scene.kn5_diagnostics.issues]
        self.assertTrue(any("TEST_WF_MAT_UNSYNCED" in msg and "empty KN5 slots" in msg for msg in msgs))

        res = bpy.ops.kn5.sync_all_from_nodes()
        self.assertIn("FINISHED", res)
        slots = mat.assettoCorsa.texture_slots
        self.assertTrue(any(s.slot_name == "txDiffuse" and s.image == img for s in slots))

    def test_turn_signal_bbox_fallback_for_origin_zero(self):
        # Create two meshes whose object origins are both at (0,0,0), but geometry vertices sit at +0.7 (Left) and -0.7 (Right)
        def make_offset_mesh(name, x_center):
            mesh = bpy.data.meshes.new(name)
            verts = [
                (x_center - 0.05, -0.5, 0.5),
                (x_center + 0.05, -0.5, 0.5),
                (x_center + 0.05, -0.4, 0.6),
            ]
            mesh.from_pydata(verts, [], [(0, 1, 2)])
            obj = bpy.data.objects.new(name, mesh)
            bpy.context.scene.collection.objects.link(obj)
            return obj

        o_l = make_offset_mesh("TEST_WF_SIG_A", 0.7)
        o_r = make_offset_mesh("TEST_WF_SIG_B", -0.7)
        lp = bpy.context.scene.kn5_lights
        lp.entries.clear()
        for o in (o_l, o_r):
            e = lp.entries.add()
            tools._init_light_entry_from_obj(e, o, "TURN")

        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = os.path.join(tmpdir, "data")
            os.makedirs(data_dir, exist_ok=True)
            lights_ini = os.path.join(data_dir, "lights.ini")
            tools._export_lights_to_file(bpy.context, lights_ini)
            ext_ini = os.path.join(tmpdir, "extension", "ext_config.ini")
            with open(ext_ini, "r", encoding="utf-8") as f:
                ext_txt = f.read()
            self.assertIn("[EMISSIVE_TURNSIGNAL_LEFT_", ext_txt)
            self.assertIn("TEST_WF_SIG_A", ext_txt)
            self.assertIn("[EMISSIVE_TURNSIGNAL_RIGHT_", ext_txt)
            self.assertIn("TEST_WF_SIG_B", ext_txt)

    def test_generate_lods_creates_collections(self):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=8, location=(0, 0, 0))
        sph = bpy.context.active_object
        sph.name = "TEST_WF_BODY_SPHERE"
        self._cleanup_cols.extend(["LOD_B", "LOD_C", "LOD_D"])

        res = bpy.ops.kn5.generate_lods()
        self.assertIn("FINISHED", res)
        for cname in ("LOD_B", "LOD_C", "LOD_D"):
            col = bpy.data.collections.get(cname)
            self.assertIsNotNone(col)
            self.assertTrue(any(o.name == f"TEST_WF_BODY_SPHERE_{cname}" for o in col.objects))

    def test_detect_lights_skips_lod_collections(self):
        m = bpy.data.meshes.new("TEST_WF_Light_Head_Refl")
        o_main = bpy.data.objects.new("TEST_WF_Light_Head_Refl", m)
        bpy.context.scene.collection.objects.link(o_main)

        lod_col = bpy.data.collections.new("LOD_B")
        bpy.context.scene.collection.children.link(lod_col)
        o_lod = bpy.data.objects.new("TEST_WF_Light_Head_Refl_LOD_B", m.copy())
        lod_col.objects.link(o_lod)
        self._cleanup_cols.append("LOD_B")

        bpy.ops.kn5.detect_light_meshes(only_prefix=False)
        names = {e.mesh_name for e in bpy.context.scene.kn5_lights.entries}
        self.assertIn("TEST_WF_Light_Head_Refl", names)
        self.assertNotIn("TEST_WF_Light_Head_Refl_LOD_B", names)


if __name__ == "__main__":
    unittest.main()
