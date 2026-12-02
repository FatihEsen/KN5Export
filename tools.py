# Assetto Corsa KN5 Studio - Scene Tools, Helpers, and Pre-flight Validator
# Provides track spawn generator, car hierarchy setup, surface tagging, and validation.

import bpy
import re
import os
import struct
import math
import mathutils
import configparser
from typing import Optional, List, Dict, Set, Tuple
from bpy_extras.io_utils import ExportHelper, ImportHelper
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)

try:
    from .dds import rgba_pixels_to_bgra_dds, is_dds_bytes
except (ImportError, ValueError):
    from dds import rgba_pixels_to_bgra_dds, is_dds_bytes




class KN5_NodeProperties(bpy.types.PropertyGroup):
    """Assetto Corsa specific properties attached to bpy.types.Object."""
    cast_shadows: BoolProperty(
        name="Cast Shadows",
        default=True,
        description="Whether this mesh casts real-time sun/light shadows"
    )
    visible: BoolProperty(
        name="Visible",
        default=True,
        description="Controls in-game visibility"
    )
    transparent: BoolProperty(
        name="Transparent",
        default=False,
        description="Marks mesh as transparent for rendering order"
    )
    renderable: BoolProperty(
        name="Renderable",
        default=True,
        description="Toggles if the object should be rendered by the graphics engine"
    )
    layer: IntProperty(
        name="Layer",
        default=0,
        min=0,
        max=3,
        description="Render layer index (0 is standard)"
    )
    lod_in: FloatProperty(
        name="LOD In Distance",
        default=0.0,
        min=0.0,
        unit='LENGTH',
        description="Nearest distance at which this LOD becomes visible (0 = always visible)"
    )
    lod_out: FloatProperty(
        name="LOD Out Distance",
        default=0.0,
        min=0.0,
        unit='LENGTH',
        description="Farthest distance at which this LOD remains visible (0 = infinite)"
    )


class KN5_OT_CreateTrackDummy(bpy.types.Operator):
    """Adds a standard Assetto Corsa track dummy / spawn point."""
    bl_idname = "kn5.create_track_dummy"
    bl_label = "Add Track Dummy"
    bl_description = "Creates a properly named Empty for start grids, pit boxes, or timing gates"
    bl_options = {'REGISTER', 'UNDO'}

    dummy_type: StringProperty(name="Dummy Type", default="AC_START_")

    def execute(self, context):
        prefix = self.dummy_type

        # Calculate next available index for numbered spawns
        existing_names = [o.name for o in context.scene.objects]
        idx = 0
        if prefix.endswith("_"):
            while f"{prefix}{idx}" in existing_names:
                idx += 1
            target_name = f"{prefix}{idx}"
        else:
            target_name = prefix

        empty = bpy.data.objects.new(target_name, None)
        context.collection.objects.link(empty)

        # Visual style
        if "START" in prefix or "PIT" in prefix or "HOTLAP" in prefix:
            empty.empty_display_type = 'SINGLE_ARROW'
            empty.empty_display_size = 2.0
        elif "TIME" in prefix:
            empty.empty_display_type = 'CUBE'
            empty.empty_display_size = 1.0
        else:
            empty.empty_display_type = 'PLAIN_AXES'
            empty.empty_display_size = 1.0

        # Position at 3D cursor
        empty.location = context.scene.cursor.location

        # Select the new object
        for o in context.selected_objects:
            o.select_set(False)
        empty.select_set(True)
        context.view_layer.objects.active = empty

        self.report({'INFO'}, f"Created track dummy '{target_name}' at cursor.")
        return {'FINISHED'}


class KN5_OT_SyncObjectMeshNames(bpy.types.Operator):
    """Synchronizes mesh data-block names with object names (e.g. obj.data.name = obj.name)."""
    bl_idname = "kn5.sync_object_mesh_names"
    bl_label = "Sync Object & Mesh Names"
    bl_description = "Sets each mesh data name to match its object name (prevents CSP, LOD, and export naming mismatches)"
    bl_options = {'REGISTER', 'UNDO'}

    scope: EnumProperty(
        name="Scope",
        items=[
            ('ALL', "All Meshes", "Sync mesh data names for all mesh objects in scene"),
            ('SELECTED', "Selected Only", "Sync mesh data names only for selected objects"),
        ],
        default='ALL',
    )

    align_damage: BoolProperty(
        name="Align Damage Meshes",
        default=True,
        description="Auto-align Front/Rear Bumper and Hood mesh names with data/damage.ini (e.g. Front_Bumper -> FRONT_BUMPER)"
    )

    def execute(self, context):
        objs = context.selected_objects if self.scope == 'SELECTED' else context.scene.objects
        synced = 0
        aligned = 0

        # Optional alignment with data/damage.ini
        if self.align_damage:
            car_dir = find_car_directory(context)
            if car_dir:
                dmg_ini = os.path.join(car_dir, "data", "damage.ini")
                if os.path.isfile(dmg_ini):
                    try:
                        with open(dmg_ini, 'r', encoding='utf-8', errors='ignore') as fh:
                            for line in fh:
                                line = line.split(';', 1)[0].split('#', 1)[0]
                                m = re.match(r'\s*NAME\s*=\s*(.+?)\s*$', line)
                                if m:
                                    for dmg_n in m.group(1).split(','):
                                        dmg_n = dmg_n.strip()
                                        if not dmg_n:
                                            continue
                                        norm_dmg = dmg_n.lower().replace("_", "")
                                        for obj in objs:
                                            if obj.type == 'MESH':
                                                if obj.name != dmg_n and obj.name.lower().replace("_", "") == norm_dmg:
                                                    obj.name = dmg_n
                                                    aligned += 1
                    except Exception as e:
                        print(f"[KN5 Studio] Damage align note: {e}")

        for obj in objs:
            if obj.type == 'MESH' and obj.data:
                if obj.data.name != obj.name:
                    obj.data.name = obj.name
                    synced += 1

        msg = f"Synced {synced} mesh data name(s) to match object name(s)."
        if aligned > 0:
            msg += f" Aligned {aligned} mesh(es) with damage.ini."
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class KN5_OT_SetupCarHierarchy(bpy.types.Operator):
    """Sets up standard Assetto Corsa vehicle wheel and cockpit empty hierarchy."""
    bl_idname = "kn5.setup_car_hierarchy"
    bl_label = "Setup Car Hierarchy"
    bl_description = "Generates standard empties for car wheels (LF, RF, LR, RR), suspension, steer, and cockpit"
    bl_options = {'REGISTER', 'UNDO'}

    car_name: StringProperty(name="Car Root Name", default="CAR_ROOT")

    def execute(self, context):
        existing_root = context.scene.objects.get(self.car_name)
        if existing_root:
            self.report({'INFO'}, f"'{self.car_name}' already exists; hierarchy was not duplicated.")
            return {'FINISHED'}

        col = context.collection

        # Root empty
        root = bpy.data.objects.new(self.car_name, None)
        root.empty_display_type = 'PLAIN_AXES'
        root.empty_display_size = 1.5
        col.objects.link(root)

        wheel_positions = {
            "LF": (0.69, -1.336, 0.322),
            "RF": (-0.69, -1.336, 0.322),
            "LR": (0.69, 1.161, 0.322),
            "RR": (-0.69, 1.161, 0.322),
        }

        for side, pos in wheel_positions.items():
            # Suspension dummy
            susp = bpy.data.objects.new(f"SUSP_{side}", None)
            susp.parent = root
            susp.location = pos
            susp.rotation_euler = (0.0, 0.0, 0.0)
            susp.empty_display_type = 'SINGLE_ARROW'
            susp.empty_display_size = 0.4
            col.objects.link(susp)

            # Wheel dummy
            wheel = bpy.data.objects.new(f"WHEEL_{side}", None)
            wheel.parent = susp
            wheel.location = (0.0, 0.0, 0.0)
            wheel.rotation_euler = (0.0, 0.0, 0.0)
            wheel.empty_display_type = 'CIRCLE'
            wheel.empty_display_size = 0.35
            col.objects.link(wheel)

        # Cockpit and steering (-Y is front, +Y is rear, +X is left)
        cockpit = bpy.data.objects.new("COCKPIT_HR", None)
        cockpit.parent = root
        cockpit.location = (0.36, -0.20, 0.80)
        cockpit.empty_display_type = 'CUBE'
        cockpit.empty_display_size = 0.5
        col.objects.link(cockpit)

        steer = bpy.data.objects.new("STEER_HR", None)
        steer.parent = cockpit
        steer.location = (0.0, -0.18, -0.15)
        steer.empty_display_type = 'CIRCLE'
        steer.empty_display_size = 0.18
        col.objects.link(steer)

        # Driver position and eye dummy
        driver_pos = bpy.data.objects.new("DRIVER_POS", None)
        driver_pos.parent = cockpit
        driver_pos.location = (0.0, 0.24, -0.37)
        driver_pos.rotation_euler = (0.0, 0.0, math.radians(-90))
        driver_pos.empty_display_type = 'SINGLE_ARROW'
        driver_pos.empty_display_size = 0.35
        col.objects.link(driver_pos)

        driver_eyes = bpy.data.objects.new("DRIVER_EYES", None)
        driver_eyes.parent = driver_pos
        driver_eyes.location = (0.0, -0.08, 0.58)
        driver_eyes.empty_display_type = 'SPHERE'
        driver_eyes.empty_display_size = 0.12
        col.objects.link(driver_eyes)

        self.report({'INFO'}, f"Created complete vehicle dummy hierarchy under '{self.car_name}'.")
        return {'FINISHED'}


class KN5_OT_CreateAutoCollider(bpy.types.Operator):
    """Automatically generates an optimized, quad-based physics collision mesh (COLLIDER) fitted to the vehicle."""
    bl_idname = "kn5.create_auto_collider"
    bl_label = "Auto-Generate Collider"
    bl_description = "Calculates car dimensions and generates a clean quad-based Assetto Corsa physics collision box (COLLIDER)"
    bl_options = {'REGISTER', 'UNDO'}

    preset: EnumProperty(
        name="Type",
        items=[
            ('AERO_BOX', "Aerodynamic Quad Hull (Recommended)", "Optimized 100% quad mesh with sloped nose, tail, and tapered roof (easy to edit)"),
            ('BOX_SIMPLE', "Simple Box Quads", "Simple 6-quad collision cube fitted to vehicle dimensions"),
            ('BOUNDING_HULL', "Exact Convex Hull", "Wraps body meshes into a tight low-poly convex hull (triangulated)"),
        ],
        default='AERO_BOX'
    )

    ground_clearance: FloatProperty(
        name="Ground Clearance (m)",
        default=0.14,
        min=0.04,
        max=0.40,
        description="Bottom height above ground (prevents car from snagging on curbs and track kerbs)"
    )

    width_inset: FloatProperty(
        name="Width Inset (m)",
        default=0.03,
        min=0.0,
        max=0.15,
        description="Distance to inset sides to prevent wheels rubbing against collider"
    )

    roof_taper: FloatProperty(
        name="Roof Taper",
        default=0.82,
        min=0.5,
        max=1.0,
        description="Narrowing factor for roof/greenhouse area"
    )

    use_selected: BoolProperty(
        name="Only Selected Meshes",
        default=False,
        description="Calculate collider only from currently selected meshes (leave unchecked to auto-measure entire vehicle)"
    )

    def execute(self, context):
        import bmesh
        excluded_kws = [
            "WHEEL", "RIM", "TYRE", "TIRE", "CALIPER", "KALIPER", "SUSP", "DRIVER", "COLLIDER", "STEER",
            "SAT", "ANTENNA", "ANTEN", "AERIAL", "CAM", "CAMERA", "GPS", "ROOF_RACK", "RACK",
            "BEACON", "LIGHTBAR", "SIREN", "STROBE", "DUMMY", "EMPTY", "LIGHT_", "GLASS_001"
        ]
        target_meshes = []

        if self.use_selected:
            selected_meshes = [o for o in context.selected_objects if o.type == 'MESH' and not any(k in o.name.upper() for k in ["COLLIDER", "WHEEL", "RIM"])]
            if selected_meshes:
                target_meshes = selected_meshes

        if not target_meshes:
            for o in context.scene.objects:
                if o.type == 'MESH':
                    up = o.name.upper()
                    if not any(k in up for k in excluded_kws) and not o.name.startswith("__"):
                        target_meshes.append(o)

        if not target_meshes:
            self.report({'ERROR'}, "No car body meshes found to measure for collider generation.")
            return {'CANCELLED'}

        min_x = float('inf')
        max_x = float('-inf')
        min_y = float('inf')
        max_y = float('-inf')
        min_z = float('inf')
        max_z = float('-inf')

        for obj in target_meshes:
            for corner in obj.bound_box:
                world_pt = obj.matrix_world @ mathutils.Vector(corner)
                min_x = min(min_x, world_pt.x)
                max_x = max(max_x, world_pt.x)
                min_y = min(min_y, world_pt.y)
                max_y = max(max_y, world_pt.y)
                min_z = min(min_z, world_pt.z)
                max_z = max(max_z, world_pt.z)

        # Cap max_z with body mesh if body mesh exists to avoid roof-mounted antennas/cameras inflating the roof
        body_objs = [o for o in target_meshes if any(k in o.name.upper() for k in ["BODY", "CHASSIS", "CAR_BASE", "BASE"])]
        if body_objs:
            body_max_z = max(max((o.matrix_world @ mathutils.Vector(c)).z for c in o.bound_box) for o in body_objs)
            max_z = min(max_z, body_max_z)

        # Remove previous COLLIDER if exists
        old_collider = context.scene.objects.get("COLLIDER")
        if old_collider:
            bpy.data.objects.remove(old_collider, do_unlink=True)

        mesh_data = bpy.data.meshes.new("COLLIDER_Mesh")
        bm = bmesh.new()

        if self.preset == 'AERO_BOX':
            length = max(max_y - min_y, 1.0)
            height = max(max_z - min_z, 0.5)
            hw = max(((max_x - min_x) / 2.0) - self.width_inset, 0.35)
            cx = (max_x + min_x) / 2.0
            hw_roof = hw * self.roof_taper

            z_bot = min_z + self.ground_clearance
            z_bumper = min_z + height * 0.36
            z_hood = min_z + height * 0.58
            z_belt = min_z + height * 0.62
            z_trunk = min_z + height * 0.65
            z_roof = max_z - 0.02

            # 7 longitudinal stations along length (Front to Rear):
            stations = [
                # (y, z_top, hw_top, z_bot_offset, hw_bot)
                (min_y + 0.02,          z_bumper, hw * 0.75, 0.06, hw * 0.75),  # 0: Front bumper tip
                (min_y + length * 0.16, z_hood,   hw * 0.90, 0.02, hw * 0.90),  # 1: Hood front
                (min_y + length * 0.32, z_belt,   hw * 0.96, 0.00, hw * 0.96),  # 2: Cowl / Windshield base
                (min_y + length * 0.44, z_roof,   hw_roof,   0.00, hw),         # 3: Roof front
                (max_y - length * 0.28, z_roof,   hw_roof,   0.00, hw),         # 4: Roof rear
                (max_y - length * 0.14, z_trunk,  hw * 0.92, 0.02, hw * 0.92),  # 5: Trunk deck
                (max_y - 0.02,          z_bumper, hw * 0.78, 0.06, hw * 0.78),  # 6: Rear bumper tip
            ]

            v_top_l, v_top_r = [], []
            v_bot_l, v_bot_r = [], []

            for y, z_t, hw_t, z_bot_off, hw_b in stations:
                v_top_r.append(bm.verts.new(mathutils.Vector((cx + hw_t, y, z_t))))
                v_top_l.append(bm.verts.new(mathutils.Vector((cx - hw_t, y, z_t))))
                v_bot_r.append(bm.verts.new(mathutils.Vector((cx + hw_b, y, z_bot + z_bot_off))))
                v_bot_l.append(bm.verts.new(mathutils.Vector((cx - hw_b, y, z_bot + z_bot_off))))

            bm.verts.ensure_lookup_table()

            # Front bumper face (Quad)
            bm.faces.new([v_top_l[0], v_top_r[0], v_bot_r[0], v_bot_l[0]])
            # Rear bumper face (Quad)
            bm.faces.new([v_top_r[6], v_top_l[6], v_bot_l[6], v_bot_r[6]])

            # Longitudinal slices (All clean Quads)
            for i in range(len(stations) - 1):
                # Top face (Hood / Windshield / Roof / Trunk)
                bm.faces.new([v_top_l[i], v_top_l[i+1], v_top_r[i+1], v_top_r[i]])
                # Bottom floor (Floorpan / Skidplate with approach chamfers)
                bm.faces.new([v_bot_r[i], v_bot_r[i+1], v_bot_l[i+1], v_bot_l[i]])
                # Right side
                bm.faces.new([v_top_r[i], v_top_r[i+1], v_bot_r[i+1], v_bot_r[i]])
                # Left side
                bm.faces.new([v_bot_l[i], v_bot_l[i+1], v_top_l[i+1], v_top_l[i]])

        elif self.preset == 'BOX_SIMPLE':
            hw = max(((max_x - min_x) / 2.0) - self.width_inset, 0.35)
            cx = (max_x + min_x) / 2.0
            z_bot = min_z + self.ground_clearance
            z_top = max_z - 0.02
            y_f = min_y + 0.02
            y_r = max_y - 0.02
            v_fl_t = bm.verts.new(mathutils.Vector((cx - hw, y_f, z_top)))
            v_fr_t = bm.verts.new(mathutils.Vector((cx + hw, y_f, z_top)))
            v_rl_t = bm.verts.new(mathutils.Vector((cx - hw, y_r, z_top)))
            v_rr_t = bm.verts.new(mathutils.Vector((cx + hw, y_r, z_top)))
            v_fl_b = bm.verts.new(mathutils.Vector((cx - hw, y_f, z_bot)))
            v_fr_b = bm.verts.new(mathutils.Vector((cx + hw, y_f, z_bot)))
            v_rl_b = bm.verts.new(mathutils.Vector((cx - hw, y_r, z_bot)))
            v_rr_b = bm.verts.new(mathutils.Vector((cx + hw, y_r, z_bot)))
            bm.verts.ensure_lookup_table()
            bm.faces.new([v_fl_t, v_fr_t, v_fr_b, v_fl_b])
            bm.faces.new([v_rr_t, v_rl_t, v_rl_b, v_rr_b])
            bm.faces.new([v_fl_t, v_rl_t, v_rr_t, v_fr_t])
            bm.faces.new([v_fl_b, v_fr_b, v_rr_b, v_rl_b])
            bm.faces.new([v_fr_t, v_rr_t, v_rr_b, v_fr_b])
            bm.faces.new([v_rl_t, v_fl_t, v_fl_b, v_rl_b])

        else:
            sample_pts = []
            for obj in target_meshes[:8]:
                step = max(1, len(obj.data.vertices) // 40)
                for i in range(0, len(obj.data.vertices), step):
                    v = obj.data.vertices[i]
                    pt = obj.matrix_world @ v.co
                    pt.z = min(max(pt.z, min_z + self.ground_clearance), max_z)
                    sample_pts.append(pt)

            for pt in sample_pts:
                bm.verts.new(pt)
            bm.verts.ensure_lookup_table()
            bmesh.ops.convex_hull(bm, input=bm.verts)

        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(mesh_data)
        bm.free()

        collider_obj = bpy.data.objects.new("COLLIDER", mesh_data)
        collider_obj.display_type = 'WIRE'
        collider_obj.show_in_front = True
        context.collection.objects.link(collider_obj)

        ac_obj = getattr(collider_obj, "assettoCorsa", None)
        if ac_obj:
            ac_obj.renderable = False
            ac_obj.cast_shadows = False
            ac_obj.transparent = True

        col_mat = bpy.data.materials.get("collider_mat")
        if not col_mat:
            col_mat = bpy.data.materials.new("collider_mat")
            col_mat.diffuse_color = (0.2, 0.8, 1.0, 0.4)
            if hasattr(col_mat, "blend_method"):
                col_mat.blend_method = 'BLEND'
            ac_m = getattr(col_mat, "assettoCorsa", None)
            if ac_m:
                ac_m.shader_name = "ksPerPixel"
                ac_m.blend_mode = "1"
        collider_obj.data.materials.append(col_mat)

        for o in context.selected_objects:
            o.select_set(False)
        collider_obj.select_set(True)
        context.view_layer.objects.active = collider_obj

        quad_count = sum(1 for p in collider_obj.data.polygons if len(p.vertices) == 4)
        poly_count = len(collider_obj.data.polygons)
        dims = collider_obj.dimensions
        msg = f"Created 'COLLIDER' ({poly_count} polygons, {quad_count} quads, {dims.x:.2f}m W x {dims.y:.2f}m L x {dims.z:.2f}m H). Wireframe mode enabled."
        print(f"[KN5 Studio] {msg}")
        self.report({'INFO'}, msg)
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Aerodynamic Wings Adjustment & aero.ini Synchronization
# ---------------------------------------------------------------------------

class KN5_OT_SetupAeroWings(bpy.types.Operator):
    """Creates or imports aerodynamic wing helper objects inside the 'AERO_WINGS' collection."""
    bl_idname = "kn5.setup_aero_wings"
    bl_label = "Setup / Import Aero Wings"
    bl_description = "Reads data/aero.ini or creates standard aerodynamic wings inside the AERO_WINGS collection"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        import bmesh
        car_dir = find_car_directory(context)
        data_dir = find_car_data_dir(context)
        offset_ac = get_car_graphics_offset(car_dir)

        # 1. Collection
        col_name = "AERO_WINGS"
        coll = bpy.data.collections.get(col_name)
        if not coll:
            coll = bpy.data.collections.new(col_name)
            context.scene.collection.children.link(coll)

        # Helper material
        mat = bpy.data.materials.get("ac_aero_wing_mat")
        if not mat:
            mat = bpy.data.materials.new("ac_aero_wing_mat")
            mat.diffuse_color = (0.0, 0.85, 0.7, 0.5)
            if hasattr(mat, "blend_method"):
                mat.blend_method = 'BLEND'

        # 2. Check data/aero.ini
        aero_path = os.path.join(data_dir, "aero.ini") if data_dir else None
        wings_data = []

        if aero_path and os.path.isfile(aero_path):
            import configparser
            cp = configparser.ConfigParser(inline_comment_prefixes=(';', '#'), strict=False)
            cp.optionxform = str
            try:
                with open(aero_path, 'r', encoding='utf-8', errors='ignore') as f:
                    cp.read_file(f)
                for sec in cp.sections():
                    if sec.upper().startswith("WING_"):
                        w_name = cp.get(sec, "NAME", fallback=sec).strip()
                        chord = float(cp.get(sec, "CHORD", fallback="0.4"))
                        span = float(cp.get(sec, "SPAN", fallback="1.4"))
                        pos_str = cp.get(sec, "POSITION", fallback="0,0,0")
                        angle_deg = float(cp.get(sec, "ANGLE", fallback="0"))
                        coords = [float(p.strip()) for p in pos_str.split(',') if p.strip()]
                        while len(coords) < 3:
                            coords.append(0.0)
                        pos_ac = mathutils.Vector((coords[0], coords[1], coords[2]))
                        blender_pos = ac_physics_to_blender_pos(pos_ac, offset_ac)
                        wings_data.append({
                            "section": sec,
                            "name": w_name,
                            "chord": chord,
                            "span": span,
                            "pos": blender_pos,
                            "angle": angle_deg
                        })
            except Exception as e:
                print(f"[KN5 Studio] Error reading aero.ini: {e}")

        # If no wings in aero.ini, create standard vehicle defaults
        if not wings_data:
            body_objs = [o for o in context.scene.objects if o.type == 'MESH' and not any(k in o.name.upper() for k in ["WHEEL", "COLLIDER"])]
            min_y, max_y, max_z = -2.0, 2.0, 1.2
            if body_objs:
                min_y = min(min((o.matrix_world @ mathutils.Vector(c)).y for c in o.bound_box) for o in body_objs)
                max_y = max(max((o.matrix_world @ mathutils.Vector(c)).y for c in o.bound_box) for o in body_objs)
                max_z = max(max((o.matrix_world @ mathutils.Vector(c)).z for c in o.bound_box) for o in body_objs)

            wings_data = [
                {"section": "WING_0", "name": "BODY", "chord": 1.4, "span": 1.7, "pos": mathutils.Vector((0.0, (min_y + max_y) * 0.45, max_z * 0.45)), "angle": 0.0},
                {"section": "WING_1", "name": "FRONT_SPLITTER", "chord": 0.35, "span": 1.5, "pos": mathutils.Vector((0.0, min_y + 0.15, max_z * 0.22)), "angle": 0.0},
                {"section": "WING_2", "name": "REAR_WING", "chord": 0.30, "span": 1.4, "pos": mathutils.Vector((0.0, max_y - 0.25, max_z * 0.90)), "angle": 3.0},
            ]

        # 3. Create or update wing 3D mesh objects
        created_count = 0
        for w in wings_data:
            obj_name = f"AERO_{w['section']}_{w['name']}"
            obj = context.scene.objects.get(obj_name)
            if not obj:
                mesh = bpy.data.meshes.new(f"{obj_name}_Mesh")
                bm = bmesh.new()
                hw_span = w["span"] / 2.0
                hc_chord = w["chord"] / 2.0

                # Clean quad airfoil representation (Leading edge at -Y, Trailing edge at +Y)
                v1 = bm.verts.new(mathutils.Vector((hw_span, -hc_chord, 0.0)))
                v2 = bm.verts.new(mathutils.Vector((-hw_span, -hc_chord, 0.0)))
                v3 = bm.verts.new(mathutils.Vector((-hw_span, hc_chord, 0.03)))
                v4 = bm.verts.new(mathutils.Vector((hw_span, hc_chord, 0.03)))
                bm.faces.new([v1, v2, v3, v4])
                bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
                bm.to_mesh(mesh)
                bm.free()

                obj = bpy.data.objects.new(obj_name, mesh)
                obj.data.materials.append(mat)
                obj.show_in_front = True
                coll.objects.link(obj)
                created_count += 1
            else:
                if obj.name not in coll.objects:
                    coll.objects.link(obj)

            obj.location = w["pos"]
            obj.rotation_euler.x = math.radians(-w["angle"])
            obj["wing_section"] = w["section"]
            obj["wing_name"] = w["name"]
            obj["wing_chord"] = w["chord"]
            obj["wing_span"] = w["span"]

        msg = f"Setup {len(wings_data)} aerodynamic wings in collection '{col_name}'."
        print(f"[KN5 Studio] {msg}")
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class KN5_OT_ExportAeroWingsToIni(bpy.types.Operator):
    """Exports updated wing positions, spans, chords, and angles from Blender objects back to data/aero.ini."""
    bl_idname = "kn5.export_aero_wings_to_ini"
    bl_label = "Sync Wings to aero.ini"
    bl_description = "Exports positions, angles, and dimensions of objects in AERO_WINGS collection to data/aero.ini"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        car_dir = find_car_directory(context)
        data_dir = find_car_data_dir(context)
        if not data_dir:
            self.report({'ERROR'}, "Active car data/ directory not found.")
            return {'CANCELLED'}

        aero_path = os.path.join(data_dir, "aero.ini")
        offset_ac = get_car_graphics_offset(car_dir)

        coll = bpy.data.collections.get("AERO_WINGS")
        wing_objs = []
        if coll:
            wing_objs = [o for o in coll.objects if o.name.startswith("AERO_WING_")]
        if not wing_objs:
            wing_objs = [o for o in context.scene.objects if o.name.startswith("AERO_WING_")]

        if not wing_objs:
            self.report({'WARNING'}, "No wing objects found. Run 'Setup / Import Aero Wings' first.")
            return {'CANCELLED'}

        updates = {}
        for obj in wing_objs:
            sec = obj.get("wing_section")
            if not sec:
                parts = obj.name.split('_')
                if len(parts) >= 3 and parts[1] == "WING":
                    sec = f"WING_{parts[2]}"
                else:
                    sec = "WING_0"

            pos_phys = blender_to_ac_physics_pos(obj.matrix_world.translation, offset_ac)
            pitch_deg = -math.degrees(obj.rotation_euler.x)
            span_val = obj.dimensions.x if obj.dimensions.x > 0.05 else float(obj.get("wing_span", 1.4))
            chord_val = obj.dimensions.y if obj.dimensions.y > 0.05 else float(obj.get("wing_chord", 0.4))

            if sec not in updates:
                updates[sec] = {}

            updates[sec]["POSITION"] = f"{pos_phys.x:.4f},{pos_phys.y:.4f},{pos_phys.z:.4f}"
            updates[sec]["SPAN"] = f"{span_val:.3f}"
            updates[sec]["CHORD"] = f"{chord_val:.3f}"
            updates[sec]["ANGLE"] = f"{pitch_deg:.1f}"

        update_ini_file_values(aero_path, updates, create_missing_sections=True)
        msg = f"Synchronized {len(updates)} wing(s) into {os.path.basename(aero_path)}!"
        print(f"[KN5 Studio] {msg}")
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class KN5_OT_CreatePartAnimation(bpy.types.Operator):
    """Create an Assetto Corsa animation pivot and preview keyframes."""
    bl_idname = "kn5.create_part_animation"
    bl_label = "Create Door / Wiper Animation"
    bl_description = "Parent selected meshes to a pivot at the 3D cursor and create preview keyframes"
    bl_options = {'REGISTER', 'UNDO'}

    animation_type: EnumProperty(
        name="Animation",
        items=[
            ('DOOR', "Door", "Create a one-way open animation"),
            ('WIPER', "Wiper", "Create repeated back-and-forth wiper motion"),
        ],
        default='DOOR',
    )
    door_side: EnumProperty(
        name="Door Side",
        items=[('L', "Left", "Export as the left-door animation clip"),
               ('R', "Right", "Export as the right-door animation clip")],
        default='L',
    )
    axis: EnumProperty(
        name="Rotation Axis",
        items=[('X', "X", "Rotate around Blender X"),
               ('Y', "Y", "Rotate around Blender Y"),
               ('Z', "Z", "Rotate around Blender Z")],
        default='Z',
    )
    angle_degrees: FloatProperty(
        name="Angle (degrees)",
        description="Door opening angle or wiper sweep amplitude",
        default=65.0,
        min=1.0,
        max=180.0,
    )
    frames_per_motion: IntProperty(
        name="Frames per Motion",
        description="Door opening time or duration of one complete wiper sweep cycle",
        default=20,
        min=2,
        max=1000,
    )
    wiper_cycles: IntProperty(
        name="Preview Cycles",
        description="Number of wiper cycles to create on the timeline",
        default=6,
        min=1,
        max=50,
    )

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=360)

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "animation_type")
        if self.animation_type == 'DOOR':
            layout.prop(self, "door_side")
        layout.prop(self, "axis")
        layout.prop(self, "angle_degrees")
        layout.prop(self, "frames_per_motion")
        if self.animation_type == 'WIPER':
            layout.prop(self, "wiper_cycles")
        layout.label(text="Place the 3D Cursor at the hinge or wiper axle.", icon='CURSOR')

    def execute(self, context):
        parts = [obj for obj in context.selected_objects if obj.type == 'MESH']
        if not parts:
            self.report({'ERROR'}, "Select one or more mesh parts first.")
            return {'CANCELLED'}

        active_part = context.active_object if context.active_object in parts else parts[0]
        selected_parts = set(parts)
        active_root = active_part
        while active_root.parent in selected_parts:
            active_root = active_root.parent
        if self.animation_type == 'DOOR':
            pivot_name = f"ANIM_DOOR_{self.door_side}_{re.sub(r'[^A-Za-z0-9_]+', '_', active_part.name)}"
            clip_name = f"car_door_{self.door_side}"
        else:
            pivot_name = f"ANIM_WIPER_{re.sub(r'[^A-Za-z0-9_]+', '_', active_part.name)}"
            clip_name = "car_wiper"
        pivot = bpy.data.objects.new(pivot_name, None)
        pivot.empty_display_type = 'ARROWS'
        pivot.empty_display_size = 0.25
        pivot.rotation_mode = 'XYZ'
        pivot["kn5_animation_clip"] = clip_name
        context.collection.objects.link(pivot)
        pivot.parent = active_root.parent
        pivot.matrix_world = mathutils.Matrix.Translation(context.scene.cursor.location)

        part_roots = [obj for obj in parts if obj.parent not in selected_parts]
        world_matrices = {obj: obj.matrix_world.copy() for obj in part_roots}
        for obj in part_roots:
            obj.parent = pivot
            obj.matrix_world = world_matrices[obj]

        axis_index = {'X': 0, 'Y': 1, 'Z': 2}[self.axis]
        amplitude = math.radians(self.angle_degrees)
        start_frame = 1
        if self.animation_type == 'DOOR':
            pivot.rotation_euler[axis_index] = 0.0
            pivot.keyframe_insert(data_path="rotation_euler", index=axis_index, frame=start_frame)
            pivot.rotation_euler[axis_index] = amplitude
            end_frame = start_frame + self.frames_per_motion
            pivot.keyframe_insert(data_path="rotation_euler", index=axis_index, frame=end_frame)
            description = "door open animation"
        else:
            duration = self.frames_per_motion
            for cycle in range(self.wiper_cycles):
                cycle_start = start_frame + cycle * duration
                cycle_mid = cycle_start + max(1, duration // 2)
                cycle_end = cycle_start + duration
                pivot.rotation_euler[axis_index] = -amplitude
                pivot.keyframe_insert(data_path="rotation_euler", index=axis_index, frame=cycle_start)
                pivot.rotation_euler[axis_index] = amplitude
                pivot.keyframe_insert(data_path="rotation_euler", index=axis_index, frame=cycle_mid)
                pivot.rotation_euler[axis_index] = -amplitude
                pivot.keyframe_insert(data_path="rotation_euler", index=axis_index, frame=cycle_end)
            end_frame = start_frame + duration * self.wiper_cycles
            description = f"{self.wiper_cycles} wiper preview cycles"

        pivot["kn5_animation_end_frame"] = end_frame

        action = pivot.animation_data.action if pivot.animation_data else None
        if action:
            for fcurve in getattr(action, "fcurves", ()):
                if fcurve.data_path == "rotation_euler" and fcurve.array_index == axis_index:
                    for key in fcurve.keyframe_points:
                        key.interpolation = 'LINEAR'

        context.scene.frame_end = max(context.scene.frame_end, end_frame)
        context.scene.frame_set(start_frame)
        pivot.select_set(True)
        context.view_layer.objects.active = pivot
        self.report({'INFO'}, f"Created {description} on '{pivot.name}'. Adjust the pivot at the 3D Cursor if needed.")
        return {'FINISHED'}


class KN5_OT_ExportAnimationFBX(bpy.types.Operator, ExportHelper):
    """Export the active animation pivot and hierarchy for conversion in ksEditor."""
    bl_idname = "kn5.export_animation_fbx"
    bl_label = "Export Animation FBX for ksEditor"
    bl_description = "Export this animated hierarchy as FBX; ksEditor converts it to the game's .ksanim clip"
    bl_options = {'REGISTER'}

    filename_ext = ".fbx"
    filter_glob: StringProperty(default="*.fbx", options={'HIDDEN'})
    filepath: StringProperty(subtype='FILE_PATH')
    # Operator properties cannot hold Blender datablock pointers; store the name.
    animation_pivot_name: StringProperty(name="Animation Pivot", options={'HIDDEN'})

    def invoke(self, context, event):
        pivot = context.active_object
        clip_name = pivot.get("kn5_animation_clip", "") if pivot else ""
        if not clip_name:
            self.report({'ERROR'}, "Select the animation pivot created by KN5 Studio first.")
            return {'CANCELLED'}
        self.animation_pivot_name = pivot.name
        if not self.filepath:
            if bpy.data.filepath:
                self.filepath = os.path.join(os.path.dirname(bpy.data.filepath), clip_name + ".fbx")
            else:
                self.filepath = clip_name + ".fbx"
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        pivot = bpy.data.objects.get(self.animation_pivot_name) or context.active_object
        clip_name = pivot.get("kn5_animation_clip", "") if pivot else ""
        if not clip_name:
            self.report({'ERROR'}, "Select the animation pivot created by KN5 Studio first.")
            return {'CANCELLED'}

        export_objects = {pivot, *pivot.children_recursive}
        parent = pivot.parent
        while parent:
            export_objects.add(parent)
            parent = parent.parent

        old_selected = list(context.selected_objects)
        old_active = context.view_layer.objects.active
        old_frame_start = context.scene.frame_start
        old_frame_end = context.scene.frame_end
        old_frame_current = context.scene.frame_current
        try:
            for obj in context.selected_objects:
                obj.select_set(False)
            for obj in export_objects:
                obj.select_set(True)
            context.view_layer.objects.active = pivot
            context.scene.frame_start = 1
            context.scene.frame_end = max(2, int(pivot.get("kn5_animation_end_frame", old_frame_end)))
            context.scene.frame_set(1)

            bpy.ops.export_scene.fbx(
                filepath=self.filepath,
                use_selection=True,
                object_types={'EMPTY', 'MESH'},
                add_leaf_bones=False,
                bake_anim=True,
                bake_anim_use_nla_strips=False,
                bake_anim_use_all_actions=False,
                bake_anim_force_startend_keying=True,
                bake_anim_step=1.0,
                bake_anim_simplify_factor=0.0,
                axis_forward='-Z',
                axis_up='Y',
            )
        except Exception as exc:
            self.report({'ERROR'}, f"Animation FBX export failed: {exc}")
            return {'CANCELLED'}
        finally:
            context.scene.frame_start = old_frame_start
            context.scene.frame_end = old_frame_end
            context.scene.frame_set(old_frame_current)
            for obj in context.selected_objects:
                obj.select_set(False)
            for obj in old_selected:
                if obj.name in context.view_layer.objects:
                    obj.select_set(True)
            if old_active and old_active.name in context.view_layer.objects:
                context.view_layer.objects.active = old_active

        self.report({'INFO'}, f"Exported {self.filepath}. Open it in ksEditor to create {clip_name}.ksanim.")
        return {'FINISHED'}


def compute_smart_cockpit_anchors(context) -> dict:
    """
    Intelligently computes world-space positions for COCKPIT_HR, STEER_HR, DRIVER_POS, and DRIVER_EYES.
    Vehicle orientation: -Y is Front, +Y is Rear, +Z is Up, +X is Left (LHD driver side), -X is Right (RHD).
    """
    import mathutils
    from mathutils import Vector

    steer_mesh = None
    steer_center = None
    steer_radius = 0.18

    # 1. Look for steering wheel mesh
    steer_keywords = ['volante', 'steer', 'steering', 'int_volante', 'volant', 'lenkrad', 'direksiyon']
    for o in context.scene.objects:
        if o.type == 'MESH':
            n = o.name.lower()
            if any(k in n for k in steer_keywords) and 'column' not in n and 'shaft' not in n:
                steer_mesh = o
                break

    if steer_mesh:
        if steer_mesh.bound_box:
            bb_w = [steer_mesh.matrix_world @ Vector(v) for v in steer_mesh.bound_box]
            steer_center = sum(bb_w, Vector()) / 8.0
            dim_x = max(v.x for v in bb_w) - min(v.x for v in bb_w)
            dim_z = max(v.z for v in bb_w) - min(v.z for v in bb_w)
            steer_radius = max(min(dim_x, dim_z), 0.25) / 2.0
        else:
            steer_center = steer_mesh.matrix_world.translation.copy()
    else:
        # Check if STEER_HR empty already exists
        steer_empty = context.scene.objects.get("STEER_HR")
        if steer_empty and steer_empty.type == 'EMPTY':
            steer_center = steer_empty.matrix_world.translation.copy()

    # 2. Look for driver seat mesh (to refine seating height/depth)
    seat_keywords = ['seat', 'asiento', 'koltuk', 'chair', 'sedile', 'driver_seat', 'int_seat']
    seat_center = None
    seat_candidates = []
    for o in context.scene.objects:
        if o.type == 'MESH':
            n = o.name.lower()
            if any(k in n for k in seat_keywords) and 'rail' not in n and 'bracket' not in n and 'belt' not in n:
                seat_candidates.append(o)

    # Determine driver side: if steer_center known, match its sign of X, otherwise assume LHD (X > 0)
    driver_side_sign = (1 if steer_center.x >= 0 else -1) if steer_center else 1
    best_seat = None
    for s in seat_candidates:
        s_pos = s.matrix_world.translation
        if (s_pos.x * driver_side_sign) > 0.05:
            best_seat = s
            break
    if not best_seat and seat_candidates:
        best_seat = seat_candidates[0]

    if best_seat and best_seat.bound_box:
        bb_s = [best_seat.matrix_world @ Vector(v) for v in best_seat.bound_box]
        min_z = min(v.z for v in bb_s)
        max_z = max(v.z for v in bb_s)
        mid_y = (min(v.y for v in bb_s) + max(v.y for v in bb_s)) / 2.0
        cushion_z = min_z + (max_z - min_z) * 0.25
        seat_center = Vector(((min(v.x for v in bb_s) + max(v.x for v in bb_s)) / 2.0, mid_y, cushion_z))

    # 3. Compute final coordinates
    if not steer_center:
        if seat_center:
            steer_pos = Vector((seat_center.x, seat_center.y - 0.42, seat_center.z + 0.25))
        else:
            # Default LHD: X=0.36, Y=-0.38, Z=0.65
            steer_pos = Vector((0.36, -0.38, 0.65))
    else:
        steer_pos = steer_center

    drv_x = steer_pos.x

    if seat_center:
        drv_y = seat_center.y
        drv_z = seat_center.z + 0.05
    else:
        drv_y = steer_pos.y + 0.42
        drv_z = steer_pos.z - 0.22

    eyes_x = drv_x
    eyes_y = drv_y - 0.08
    eyes_z = drv_z + 0.58

    cockpit_pos = Vector((0.0, steer_pos.y + 0.20, steer_pos.z))

    return {
        "steer_mesh": steer_mesh,
        "steer_pos": steer_pos,
        "steer_radius": steer_radius,
        "driver_pos": Vector((drv_x, drv_y, drv_z)),
        "driver_eyes": Vector((eyes_x, eyes_y, eyes_z)),
        "cockpit_pos": cockpit_pos,
    }


def get_car_root(context) -> Optional[bpy.types.Object]:
    """Finds the car root object (CAR_ROOT, blend name, 2010_symbol, etc.)."""
    blend_base = os.path.splitext(os.path.basename(bpy.data.filepath))[0] if bpy.data.filepath else ""
    names = ["CAR_ROOT"]
    if blend_base:
        names.append(blend_base)
    names.extend(["2010_symbol", "symbol", "thalia", "clio_symbol", "SCENE_ROOT", "RootNode"])
    for n in names:
        obj = context.scene.objects.get(n)
        if obj:
            return obj
    for obj in context.scene.objects:
        if obj.parent is None and obj.type == 'EMPTY':
            up = obj.name.upper()
            if up in ("CAR_ROOT", "ROOT", "ROOTNODE", "SCENE_ROOT") or (blend_base and up == blend_base.upper()):
                return obj
    return None


class KN5_OT_CreateDriverDummies(bpy.types.Operator):
    """Creates standard Assetto Corsa driver seating and eye position empties."""
    bl_idname = "kn5.create_driver_dummies"
    bl_label = "Add Driver Dummies"
    bl_description = "Creates DRIVER_POS (seating anchor) and DRIVER_EYES (cockpit view camera) empties"
    bl_options = {'REGISTER', 'UNDO'}

    auto_detect: BoolProperty(
        name="Auto-Detect from Cockpit / Steering",
        description="Automatically compute realistic driver position from steering wheel or seat mesh",
        default=True,
    )
    seat_height: FloatProperty(
        name="Driver Seat Height (Z)",
        description="Height (Z in Blender) of the driver pelvis / seat cushion",
        default=0.45,
        unit='LENGTH',
    )
    lateral_offset: FloatProperty(
        name="Driver Lateral Position (X)",
        description="Lateral position (X in Blender, positive = left drive, negative = right drive)",
        default=0.36,
        unit='LENGTH',
    )

    def invoke(self, context, event):
        anchors = compute_smart_cockpit_anchors(context)
        self.lateral_offset = round(anchors["driver_pos"].x, 3)
        self.seat_height = round(anchors["driver_pos"].z, 3)
        return self.execute(context)

    def execute(self, context):
        col = context.collection or context.scene.collection
        anchors = compute_smart_cockpit_anchors(context)

        root = get_car_root(context)

        cockpit_hr = context.scene.objects.get("COCKPIT_HR")
        if not cockpit_hr:
            cockpit_hr = bpy.data.objects.new("COCKPIT_HR", None)
            cockpit_hr.empty_display_type = 'CUBE'
            cockpit_hr.empty_display_size = 0.5
            cockpit_hr.location = anchors["cockpit_pos"]
            if root:
                cockpit_hr.parent = root
            col.objects.link(cockpit_hr)

        # Steering wheel dummy
        steer_hr = context.scene.objects.get("STEER_HR")
        if not steer_hr:
            steer_hr = bpy.data.objects.new("STEER_HR", None)
            steer_hr.empty_display_type = 'CIRCLE'
            steer_hr.empty_display_size = anchors["steer_radius"]
            steer_hr.location = anchors["steer_pos"]
            steer_hr.parent = cockpit_hr
            steer_hr.matrix_parent_inverse = cockpit_hr.matrix_world.inverted()
            col.objects.link(steer_hr)
            
            # If steering wheel mesh exists and unparented, parent it
            s_mesh = anchors["steer_mesh"]
            if s_mesh and s_mesh.parent != steer_hr:
                orig_m = s_mesh.matrix_world.copy()
                s_mesh.parent = steer_hr
                s_mesh.matrix_parent_inverse = steer_hr.matrix_world.inverted()
                s_mesh.matrix_world = orig_m

        if self.auto_detect:
            pos_x = anchors["driver_pos"].x
            pos_y = anchors["driver_pos"].y
            pos_z = anchors["driver_pos"].z
            eyes_x = anchors["driver_eyes"].x
            eyes_y = anchors["driver_eyes"].y
            eyes_z = anchors["driver_eyes"].z
        else:
            pos_x = self.lateral_offset
            pos_y = anchors["driver_pos"].y
            pos_z = self.seat_height
            eyes_x = self.lateral_offset
            eyes_y = pos_y - 0.08
            eyes_z = pos_z + 0.58

        # Driver seat / pelvis anchor
        driver_pos = context.scene.objects.get("DRIVER_POS")
        if not driver_pos:
            driver_pos = bpy.data.objects.new("DRIVER_POS", None)
            driver_pos.empty_display_type = 'SINGLE_ARROW'
            driver_pos.empty_display_size = 0.35
            col.objects.link(driver_pos)

        driver_pos.location = (pos_x, pos_y, pos_z)
        driver_pos.rotation_euler = (0.0, 0.0, math.radians(-90))
        if cockpit_hr:
            driver_pos.parent = cockpit_hr
            driver_pos.matrix_parent_inverse = cockpit_hr.matrix_world.inverted()

        # Driver eyes / cockpit camera
        driver_eyes = context.scene.objects.get("DRIVER_EYES")
        if not driver_eyes:
            driver_eyes = bpy.data.objects.new("DRIVER_EYES", None)
            driver_eyes.empty_display_type = 'SPHERE'
            driver_eyes.empty_display_size = 0.12
            col.objects.link(driver_eyes)

        driver_eyes.location = (eyes_x, eyes_y, eyes_z)
        driver_eyes.parent = driver_pos
        driver_eyes.matrix_parent_inverse = driver_pos.matrix_world.inverted()

        # Select DRIVER_POS
        for o in context.selected_objects:
            o.select_set(False)
        driver_pos.select_set(True)
        context.view_layer.objects.active = driver_pos

        self.report({'INFO'}, f"Created/Updated DRIVER_POS ({pos_x:.3f}, {pos_y:.3f}, {pos_z:.3f}) and DRIVER_EYES ({eyes_x:.3f}, {eyes_y:.3f}, {eyes_z:.3f}).")
        return {'FINISHED'}


class KN5_OT_AutoRigWheels(bpy.types.Operator):
    """Automatically detects, repairs, and parents rims, tires, and brake discs to proper WHEEL_XX empties."""
    bl_idname = "kn5.auto_rig_wheels"
    bl_label = "Auto-Rig Wheels & Rims"
    bl_description = "Detects rims, tires, and brake discs, repairs naming typos (e.g. WHELL_RR), removes empty duplicates, and parents parts to WHEEL_LF, RF, LR, RR"
    bl_options = {'REGISTER', 'UNDO'}

    center_dummies: BoolProperty(
        name="Center Dummies to Wheels",
        description="Recenter WHEEL_XX dummy origins to the geometric bounding box center of their tires/rims",
        default=True,
    )
    clean_orphans: BoolProperty(
        name="Clean Orphan / Duplicate Empties",
        description="Removes unused duplicate empties (.001, .002) and FBX import leftovers",
        default=True,
    )
    wheel_rotation: EnumProperty(
        name="Wheel Rotation",
        items=[
            ('NONE', "0° (Kunos Standard)", "Do not rotate - Assetto Corsa requires 0,0,0 identity rotation"),
            ('Z_NEG90', "Z: -90° (Align -Y)", "Rotate -90 degrees on Z axis"),
            ('Y_90', "Y: 90°", "Rotate 90 degrees on Y axis"),
            ('X_90', "X: 90°", "Rotate 90 degrees on X axis"),
        ],
        default='NONE',
        description="Rotation applied to WHEEL_XX empties (Keep 0° for Assetto Corsa)",
    )

    def execute(self, context):
        import mathutils

        # 1. Repair common dummy naming typos & rename conflicting MESH objects
        typo_map = {
            "WHELL_LF": "WHEEL_LF",
            "WHELL_RF": "WHEEL_RF",
            "WHELL_LR": "WHEEL_LR",
            "WHELL_RR": "WHEEL_RR",
            "WHEEL_FL": "WHEEL_LF",
            "WHEEL_FR": "WHEEL_RF",
            "WHEEL_RL": "WHEEL_LR",
        }
        for o in list(context.scene.objects):
            up = o.name.upper()
            if up in typo_map:
                o.name = typo_map[up]

        # Critical: If any MESH object is named WHEEL_LF/RF/LR/RR, rename it to RIM_XX
        # so that the actual empty dummy can own the required Assetto Corsa WHEEL_XX name.
        corners = ["LF", "RF", "LR", "RR"]
        for o in list(context.scene.objects):
            if o.type == 'MESH':
                for c in corners:
                    if o.name.upper() == f"WHEEL_{c}":
                        candidate_name = f"RIM_{c}"
                        if candidate_name in context.scene.objects:
                            candidate_name = f"WHEEL_MESH_{c}"
                        print(f"Auto-Rig: Renamed conflicting MESH '{o.name}' -> '{candidate_name}'")
                        o.name = candidate_name

        # 2. Clean orphan/leftover FBX duplicates if enabled
        if self.clean_orphans:
            for o in list(context.scene.objects):
                if "FBX:_childa" in o.name:
                    bpy.data.objects.remove(o, do_unlink=True)
                elif o.type == 'EMPTY' and (o.name.endswith(".001") or o.name.endswith(".002")):
                    if "WHEEL_" in o.name.upper() or "SUSP_" in o.name.upper():
                        if not o.children:
                            bpy.data.objects.remove(o, do_unlink=True)

        # 3. Locate or create standard WHEEL_XX dummies (guaranteed clean name)
        wheel_dummies = {}

        for c in corners:
            # Check exact match
            dummy = context.scene.objects.get(f"WHEEL_{c}")
            if dummy and dummy.type == 'EMPTY':
                wheel_dummies[c] = dummy
            else:
                # Search for case-insensitive or .001 empty
                for o in context.scene.objects:
                    if o.type == 'EMPTY' and (o.name.upper() == f"WHEEL_{c}" or o.name.upper().startswith(f"WHEEL_{c}.")):
                        o.name = f"WHEEL_{c}"
                        dummy = o
                        break
                if dummy and dummy.type == 'EMPTY':
                    wheel_dummies[c] = dummy

        corner_parts = {c: [] for c in corners}
        corner_calipers = {c: [] for c in corners}
        ignored_keywords = [
            'LIGHT', 'LAMP', 'LAMB', 'LAMBA', 'FAR', 'STOP', 'FREN', 'SIGNAL', 'SINYAL',
            'EMISSIVE', 'REFL', 'REFLECTOR', 'GL', 'ANTIFOG', 'FOG', 'HEADLIGHT', 'TAILLIGHT',
            'BRAKELIGHT', 'INDICATOR', 'GLASS', 'WINDOW', 'WINDSHIELD', 'MIRROR', 'DOOR',
            'BODY', 'BUMPER', 'HOOD', 'BONNET', 'TRUNK', 'BOOT', 'ROOF', 'WING', 'SPOILER',
            'CHASSIS', 'COCKPIT', 'INTERIOR', 'STEER', 'SEAT', 'CHAIR', 'PEDAL', 'HANDBRAKE',
            'SHIFTER', 'GEAR', 'LEVER', 'DASH', 'CLUSTER', 'CONSOLE', 'EXHAUST', 'ENGINE',
            'WIPER', 'BASE', 'RAIL', 'COLUMN',
        ]

        scene_light_names = set()
        scene_lights = getattr(context.scene, "kn5_lights", None)
        if scene_lights:
            for entry in scene_lights.entries:
                if entry.mesh_name:
                    scene_light_names.add(entry.mesh_name.upper())
                if entry.mesh_object:
                    scene_light_names.add(entry.mesh_object.name.upper())

        def _get_wheel_corner(name: str) -> Optional[str]:
            import re
            up = name.upper()
            patterns = [
                (r"(?:^|[_\.\s])(LF|FL|FRONT_LEFT|FRONT_L|F_L)(?:[_\.\s]|\.\d+|$)", "LF"),
                (r"(?:^|[_\.\s])(RF|FR|FRONT_RIGHT|FRONT_R|F_R)(?:[_\.\s]|\.\d+|$)", "RF"),
                (r"(?:^|[_\.\s])(LR|RL|REAR_LEFT|BACK_LEFT|REAR_L|BACK_L|R_L|B_L|BL)(?:[_\.\s]|\.\d+|$)", "LR"),
                (r"(?:^|[_\.\s])(RR|REAR_RIGHT|BACK_RIGHT|REAR_R|BACK_R|R_R|B_R|BR)(?:[_\.\s]|\.\d+|$)", "RR"),
            ]
            for pattern, corner in patterns:
                if re.search(pattern, up):
                    return corner
            return None

        wheel_keywords = ['RIM', 'TYRE', 'TIRE', 'WHEEL', 'DISC', 'DISK', 'ROTOR']
        caliper_keywords = ['CALIPER', 'KALIPER', 'PINZA']

        for o in context.scene.objects:
            if o.type != 'MESH':
                continue
            name_upper = o.name.upper()

            # Skip registered lights or light/body/interior objects
            if name_upper in scene_light_names:
                continue
            if any(k in name_upper for k in ignored_keywords):
                continue

            is_caliper = (
                any(k in name_upper for k in caliper_keywords)
                or name_upper.startswith(("CALIPER_", "KALIPER_", "PINZA_"))
            )

            # Must be a legitimate wheel component
            is_component = (
                is_caliper
                or any(k in name_upper for k in wheel_keywords)
                or name_upper.startswith(("RIM_", "TYRE_", "TIRE_", "WHEEL_MESH_", "DISC_", "DISK_", "ROTOR_"))
            )
            if not is_component:
                for slot in getattr(o, "material_slots", []):
                    if slot.material:
                        ac = getattr(slot.material, "assettoCorsa", None)
                        if ac and getattr(ac, "shader_name", "").lower() == "ksbrakedisc":
                            is_component = True
                            break

            if not is_component:
                continue

            # Match corner tag with boundary protection
            matched = _get_wheel_corner(name_upper)
            if matched:
                if is_caliper:
                    corner_calipers[matched].append(o)
                else:
                    corner_parts[matched].append(o)

        # 5. Create missing dummies, accurately center without transform drift, and parent parts
        parented_count = 0
        car_root = get_car_root(context)

        def get_target_wheel_rot(corner: str):
            if self.wheel_rotation == 'Z_NEG90':
                return (0.0, 0.0, math.radians(-90))
            elif self.wheel_rotation == 'Y_90':
                return (0.0, math.radians(90 if corner in ('LF', 'LR') else -90), 0.0)
            elif self.wheel_rotation == 'X_90':
                return (math.radians(90), 0.0, 0.0)
            return (0.0, 0.0, 0.0)

        for c in corners:
            parts = corner_parts[c]
            calipers = corner_calipers[c]
            if not parts and not calipers and c not in wheel_dummies:
                continue

            # Compute bounding box center across rotating parts in world coordinates (ignoring off-center caliper)
            centers = []
            for p in parts:
                if p.bound_box:
                    bb_w = [p.matrix_world @ mathutils.Vector(v) for v in p.bound_box]
                    centers.append(sum(bb_w, mathutils.Vector()) / 8.0)
                else:
                    centers.append(p.matrix_world.translation.copy())

            dummy = wheel_dummies.get(c)
            target_center = (sum(centers, mathutils.Vector()) / len(centers)) if centers else (dummy.matrix_world.translation.copy() if dummy else None)
            target_rot = get_target_wheel_rot(c)

            if not dummy:
                dummy = bpy.data.objects.new(f"WHEEL_{c}", None)
                dummy.empty_display_type = 'CIRCLE'
                dummy.empty_display_size = 0.35
                context.collection.objects.link(dummy)
                # Wheel dummies in AC must be direct children of the car root (top-level)
                dummy.parent = None
                if target_center is not None:
                    dummy.matrix_world.translation = target_center
                dummy.rotation_euler = target_rot
                context.view_layer.update()
                wheel_dummies[c] = dummy
            elif target_center is not None and (self.center_dummies or dummy.location.length_squared < 0.001 or abs(dummy.location.x) < 0.1):
                # Recenter existing dummy to geometric center and apply orientation without causing child drift
                diff = (dummy.matrix_world.translation - target_center).length
                rot_diff = sum(abs(a - b) for a, b in zip(dummy.rotation_euler, target_rot))
                if diff > 0.0001 or (self.wheel_rotation != 'NONE' and rot_diff > 0.001):
                    child_transforms = [(child, child.matrix_world.copy()) for child in dummy.children]
                    
                    # If parent is a SUSP_ empty, move SUSP_ dummy and zero out WHEEL_ location
                    if dummy.parent and "SUSP_" in dummy.parent.name.upper():
                        susp = dummy.parent
                        susp.matrix_world.translation = target_center
                        if self.wheel_rotation != 'NONE':
                            susp.rotation_euler = target_rot
                        dummy.location = (0.0, 0.0, 0.0)
                        dummy.rotation_euler = (0.0, 0.0, 0.0)
                    else:
                        dummy.matrix_world.translation = target_center
                        if self.wheel_rotation != 'NONE':
                            dummy.rotation_euler = target_rot

                    context.view_layer.update()
                    for child, orig_wmat in child_transforms:
                        child.matrix_world = orig_wmat
                        child.matrix_parent_inverse = dummy.matrix_world.inverted()
                    context.view_layer.update()

            # Parent rotating parts (rim, tyre, disc) to the wheel dummy preserving world matrix
            for p in parts:
                if p.parent != dummy:
                    orig_mat = p.matrix_world.copy()
                    p.parent = dummy
                    p.matrix_parent_inverse = dummy.matrix_world.inverted()
                    p.matrix_world = orig_mat
                    parented_count += 1

            # Parent brake calipers under SUSP_XX dummy so they steer/travel with suspension but NEVER spin
            if calipers:
                susp_empty = context.scene.objects.get(f"SUSP_{c}")
                if not susp_empty or susp_empty.type != 'EMPTY':
                    for o in context.scene.objects:
                        if o.type == 'EMPTY' and (o.name.upper() == f"SUSP_{c}" or o.name.upper().startswith(f"SUSP_{c}.")):
                            o.name = f"SUSP_{c}"
                            susp_empty = o
                            break
                if not susp_empty:
                    susp_empty = bpy.data.objects.new(f"SUSP_{c}", None)
                    susp_empty.empty_display_type = 'SINGLE_ARROW'
                    susp_empty.empty_display_size = 0.4
                    context.collection.objects.link(susp_empty)
                    susp_empty.matrix_world.translation = dummy.matrix_world.translation
                    if car_root:
                        susp_empty.parent = car_root
                        susp_empty.matrix_parent_inverse = car_root.matrix_world.inverted()
                    context.view_layer.update()

                for cal in calipers:
                    if cal.parent != susp_empty:
                        orig_mat = cal.matrix_world.copy()
                        cal.parent = susp_empty
                        cal.matrix_parent_inverse = susp_empty.matrix_world.inverted()
                        cal.matrix_world = orig_mat
                        parented_count += 1

        context.view_layer.update()
        msg = f"Auto-Rig Wheels: Configured 4 wheel hubs, parented {parented_count} meshes (rims, tires, discs, non-spinning calipers under SUSP)."
        print(msg)
        self.report({'INFO'}, msg)
        return {'FINISHED'}


def update_ini_file_values(filepath, updates, create_missing_sections=True):
    """Updates key=value pairs within sections in an INI file while preserving formatting."""
    if not os.path.exists(filepath):
        os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
        with open(filepath, 'w', encoding='utf-8') as f:
            for sec, kv in updates.items():
                f.write(f"[{sec}]\n")
                for k, v in kv.items():
                    f.write(f"{k}={v}\n")
                f.write("\n")
        return True
    try:
        with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
            lines = f.readlines()

        written_keys = {sec: set() for sec in updates}
        processed_sections = set()

        current_section = None
        new_lines = []

        def flush_unwritten_keys(sec):
            if sec and sec in updates:
                for k, v in updates[sec].items():
                    if k not in written_keys[sec]:
                        new_lines.append(f"{k}={v}\n")
                        written_keys[sec].add(k)

        for line in lines:
            stripped = line.strip()
            sec_match = re.match(r'^\[([^\]]+)\]', stripped)
            if sec_match:
                flush_unwritten_keys(current_section)
                current_section = sec_match.group(1).strip()
                processed_sections.add(current_section)
                new_lines.append(line)
                continue

            if current_section and current_section in updates:
                sec_updates = updates[current_section]
                key_match = re.match(r'^([A-Za-z0-9_]+)\s*=', stripped)
                if key_match:
                    key = key_match.group(1).strip()
                    if key in sec_updates:
                        comment = ""
                        if ";" in line:
                            comment = " ;" + line.split(";", 1)[1].rstrip()
                        new_val = sec_updates[key]
                        new_lines.append(f"{key}={new_val}{comment}\n")
                        written_keys[current_section].add(key)
                        continue
            new_lines.append(line)

        flush_unwritten_keys(current_section)

        # If any section in updates was entirely missing from file, append it only if requested
        if create_missing_sections:
            for sec, kv in updates.items():
                if sec not in processed_sections:
                    new_lines.append(f"\n[{sec}]\n")
                    for k, v in kv.items():
                        new_lines.append(f"{k}={v}\n")

        with open(filepath, 'w', encoding='utf-8') as f:
            f.writelines(new_lines)
        return True
    except Exception as e:
        print(f"Error updating {filepath}: {e}")
        return False


class KN5_OT_SyncModelToPhysicsINI(bpy.types.Operator):
    """Measures 3D car model dimensions, wheelbase, track, tyres, and colliders, and automatically updates data/*.ini files."""
    bl_idname = "kn5.sync_model_to_physics_ini"
    bl_label = "Auto-Sync 3D Model to Physics INI"
    bl_description = "Calculates exact 3D wheelbase, track width, tyre radius, inertia box, colliders, and aero positions and writes them to suspensions.ini, car.ini, tyres.ini, colliders.ini, aero.ini"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        car_dir = find_car_directory(context)
        if not car_dir:
            self.report({'WARNING'}, "Could not locate car folder (data/ folder not found).")
            return {'CANCELLED'}
        data_dir = os.path.join(car_dir, "data")
        if not os.path.exists(data_dir):
            self.report({'WARNING'}, f"data/ directory does not exist in {car_dir}.")
            return {'CANCELLED'}

        # Extract 3D metrics from Blender scene
        all_verts = []
        for o in context.scene.objects:
            if o.type == 'MESH' and not o.name.startswith("__"):
                for v in o.data.vertices:
                    w_co = o.matrix_world @ v.co
                    all_verts.append(w_co)

        if not all_verts:
            self.report({'WARNING'}, "No mesh objects found in scene to measure.")
            return {'CANCELLED'}

        min_x, max_x = min(v.x for v in all_verts), max(v.x for v in all_verts)
        min_y, max_y = min(v.y for v in all_verts), max(v.y for v in all_verts)
        min_z, max_z = min(v.z for v in all_verts), max(v.z for v in all_verts)

        total_width = max_x - min_x
        total_length = max_y - min_y
        total_height = max_z - min_z
        front_bumper_z = -min_y
        rear_bumper_z = -max_y

        w_lf = context.scene.objects.get("WHEEL_LF")
        w_rf = context.scene.objects.get("WHEEL_RF")
        w_lr = context.scene.objects.get("WHEEL_LR")
        w_rr = context.scene.objects.get("WHEEL_RR")

        front_track = abs(w_lf.matrix_world.translation.x - w_rf.matrix_world.translation.x) if (w_lf and w_rf) else 1.38
        rear_track = abs(w_lr.matrix_world.translation.x - w_rr.matrix_world.translation.x) if (w_lr and w_rr) else 1.38
        front_axle_z = -(w_lf.matrix_world.translation.y + w_rf.matrix_world.translation.y) / 2.0 if (w_lf and w_rf) else 1.336
        rear_axle_z = -(w_lr.matrix_world.translation.y + w_rr.matrix_world.translation.y) / 2.0 if (w_lr and w_rr) else -1.161
        wheelbase = abs(front_axle_z - rear_axle_z)
        cg_loc = abs(rear_axle_z) / wheelbase if wheelbase > 0.001 else 0.50

        # Collect all wheel mesh parts to accurately measure tyre radius (tyre is always outer-most / largest)
        wheel_candidates = []
        if w_lf:
            wheel_candidates.extend([c for c in w_lf.children if c.type == 'MESH'])
        for name in ["TYRE_LF", "WHEEL_MESH_LF", "TIRE_LF", "WHEEL_LF", "RIM_LF"]:
            obj = context.scene.objects.get(name)
            if obj and obj not in wheel_candidates and obj.type == 'MESH':
                wheel_candidates.append(obj)

        mesh_radii = [max(c.dimensions.y, c.dimensions.z) / 2.0 for c in wheel_candidates]
        mesh_widths = [c.dimensions.x for c in wheel_candidates]
        # Tyre radius must be the maximum radius (tire is larger than rim; rim is ~0.20-0.22m, tyre is ~0.28-0.34m)
        tyre_radius = max(mesh_radii) if mesh_radii else 0.320
        if tyre_radius < 0.26:
            tyre_radius = 0.320
        tyre_width = max(mesh_widths) if mesh_widths else 0.185

        # Read existing suspensions.ini values to preserve custom camber/basey/cg if present
        susp_file = os.path.join(data_dir, "suspensions.ini")
        existing_basey_f = -0.260
        existing_basey_r = -0.270
        existing_cg = cg_loc
        if os.path.exists(susp_file):
            try:
                import configparser
                sp = configparser.ConfigParser(inline_comment_prefixes=(';', '#'), strict=False)
                with open(susp_file, 'r', encoding='utf-8', errors='ignore') as sf:
                    sp.read_file(sf)
                existing_basey_f = float(sp.get('FRONT', 'BASEY', fallback='-0.260'))
                existing_basey_r = float(sp.get('REAR', 'BASEY', fallback='-0.270'))
                existing_cg = float(sp.get('BASIC', 'CG_LOCATION', fallback=str(cg_loc)))
            except Exception:
                pass

        # Calculate exact GRAPHICS_OFFSET for car.ini [BASIC] section:
        model_wheel_y = (w_lf.matrix_world.translation.z + w_rf.matrix_world.translation.z) / 2.0 if (w_lf and w_rf) else tyre_radius
        calc_offset_y = round(-(model_wheel_y - existing_basey_f), 3)
        phys_front_z = wheelbase * (1.0 - existing_cg)
        calc_offset_z = round(phys_front_z - front_axle_z, 3)

        # 1. suspensions.ini
        update_ini_file_values(susp_file, {
            "BASIC": {
                "WHEELBASE": f"{wheelbase:.3f}",
                "CG_LOCATION": f"{existing_cg:.3f}",
            },
            "FRONT": {
                "TRACK": f"{front_track:.3f}",
                "BASEY": f"{existing_basey_f:.3f}",
            },
            "REAR": {
                "TRACK": f"{rear_track:.3f}",
                "BASEY": f"{existing_basey_r:.3f}",
            },
            "GRAPHICS_OFFSETS": {
                "WHEEL_LF": "0.0",
                "SUSP_LF": "0.0",
                "WHEEL_RF": "0.0",
                "SUSP_RF": "0.0",
                "WHEEL_LR": "0.0",
                "SUSP_LR": "0.0",
                "WHEEL_RR": "0.0",
                "SUSP_RR": "0.0",
            }
        })

        # 2. car.ini - Critical: GRAPHICS_OFFSET belongs in [BASIC], NOT [GRAPHICS]!
        car_ini_file = os.path.join(data_dir, "car.ini")
        if os.path.exists(car_ini_file):
            with open(car_ini_file, 'r', encoding='utf-8', errors='ignore') as cf:
                clines = cf.readlines()
            # Clean stray GRAPHICS_OFFSET
            clines = [l for l in clines if not l.strip().startswith("GRAPHICS_OFFSET")]
            with open(car_ini_file, 'w', encoding='utf-8') as cf:
                cf.writelines(clines)

        update_ini_file_values(car_ini_file, {
            "BASIC": {
                "GRAPHICS_OFFSET": f"0,{calc_offset_y},{calc_offset_z}",
                "INERTIA": f"{min(total_width, 1.75):.2f}, {min(total_height, 1.50):.2f}, {total_length:.2f}",
            }
        })

        # 3. tyres.ini - Only update compounds that exist in the file! Never create empty stub compounds without RATE/DAMP.
        tyre_ini_file = os.path.join(data_dir, "tyres.ini")
        if os.path.exists(tyre_ini_file):
            # Clean any broken/empty compound sections that lack RATE or DAMP
            try:
                import configparser
                tp = configparser.ConfigParser(inline_comment_prefixes=(';', '#'), strict=False)
                with open(tyre_ini_file, 'r', encoding='utf-8', errors='ignore') as tf:
                    tp.read_file(tf)
                broken_tyre_secs = []
                for s in tp.sections():
                    s_up = s.upper()
                    if (s_up.startswith("FRONT_") or s_up.startswith("REAR_")) and not s_up.startswith("THERMAL"):
                        opts = {o.upper() for o in tp.options(s)}
                        if not {"RATE", "DAMP"}.issubset(opts):
                            broken_tyre_secs.append(s)
                if broken_tyre_secs:
                    with open(tyre_ini_file, 'r', encoding='utf-8', errors='ignore') as tf:
                        tlines = tf.readlines()
                    cleaned_tlines = []
                    skip_sec = False
                    for l in tlines:
                        sm = re.match(r'^\[([^\]]+)\]', l.strip())
                        if sm:
                            skip_sec = sm.group(1).strip() in broken_tyre_secs
                        if not skip_sec:
                            cleaned_tlines.append(l)
                    with open(tyre_ini_file, 'w', encoding='utf-8') as tf:
                        tf.writelines(cleaned_tlines)
            except Exception as e:
                print(f"Auto-clean tyres warning: {e}")

            tyre_updates = {}
            for sec in ["FRONT", "REAR", "FRONT_1", "REAR_1", "FRONT_2", "REAR_2", "FRONT_3", "REAR_3"]:
                tyre_updates[sec] = {
                    "RADIUS": f"{tyre_radius:.3f}",
                    "WIDTH": f"{tyre_width:.3f}",
                }
            update_ini_file_values(tyre_ini_file, tyre_updates, create_missing_sections=False)

        # 4. colliders.ini (skid plate at the bottom of the chassis, relative to CoG)
        floor_center_z = (front_bumper_z + rear_bumper_z) / 2.0
        floor_len = total_length * 0.88
        update_ini_file_values(os.path.join(data_dir, "colliders.ini"), {
            "COLLIDER_0": {
                "CENTRE": f"0, -0.25, {floor_center_z:.2f}",
                "SIZE": f"{min(total_width*0.85, 1.55):.2f}, 0.08, {floor_len:.2f}",
            }
        })

        # 5. aero.ini
        update_ini_file_values(os.path.join(data_dir, "aero.ini"), {
            "WING_0": {
                "POSITION": f"0, {total_height*0.45:.2f}, {floor_center_z:.2f}",
            },
            "WING_1": {
                "POSITION": f"0, 0.35, {front_bumper_z - 0.25:.2f}",
            },
            "WING_2": {
                "POSITION": f"0, 0.85, {rear_bumper_z + 0.20:.2f}",
            }
        })

        # 6. ambient_shadows.ini
        update_ini_file_values(os.path.join(data_dir, "ambient_shadows.ini"), {
            "SETTINGS": {
                "WIDTH": f"{total_width:.2f}",
                "LENGTH": f"{total_length:.2f}",
            }
        })

        msg = f"Synced 3D Model to INI! WB={wheelbase:.3f}m, CG={cg_loc:.3f}, Track={front_track:.3f}m, Length={total_length:.2f}m"
        print(msg)
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class KN5_OT_AlignWheelsToPhysics(bpy.types.Operator):
    """Calculates and aligns wheel positions or GRAPHICS_OFFSET from suspensions.ini and car.ini."""
    bl_idname = "kn5.align_wheels_physics"
    bl_label = "Align Wheels from INI Data"
    bl_description = "Reads suspensions.ini and car.ini to inspect and align wheel geometry or calculate car.ini GRAPHICS_OFFSET"
    bl_options = {'REGISTER', 'UNDO'}

    apply_to_car_ini: BoolProperty(
        name="Write GRAPHICS_OFFSET to car.ini",
        description="Explicitly write the calculated visual offset; disabled by default so alignment is read-only",
        default=False,
    )

    def execute(self, context):
        import configparser

        car_dir = find_car_directory(context)
        found_data = os.path.join(car_dir, "data") if car_dir else None
        if not found_data or not os.path.exists(os.path.join(found_data, "suspensions.ini")):
            blend_dir = os.path.dirname(bpy.data.filepath) if bpy.data.filepath else ""
            for cand in [os.path.join(blend_dir, "data"), os.path.join(blend_dir, "..", "data")]:
                if os.path.exists(os.path.join(cand, "suspensions.ini")):
                    found_data = cand
                    break

        if not found_data:
            self.report({'WARNING'}, "Could not find suspensions.ini in standard car folders.")
            return {'CANCELLED'}

        susp_path = os.path.join(found_data, "suspensions.ini")
        car_path = os.path.join(found_data, "car.ini")

        try:
            susp_parser = configparser.ConfigParser(inline_comment_prefixes=(';', '#'), strict=False)
            with open(susp_path, 'r', encoding='utf-8', errors='ignore') as susp_file:
                susp_parser.read_file(susp_file, source=susp_path)

            wb = float(susp_parser.get('BASIC', 'WHEELBASE', fallback='2.473'))
            cg = float(susp_parser.get('BASIC', 'CG_LOCATION', fallback='0.60'))
            track_f = float(susp_parser.get('FRONT', 'TRACK', fallback='1.38'))
            basey_f = float(susp_parser.get('FRONT', 'BASEY', fallback='-0.26'))

            # Front and rear physics wheel Z coordinates (AC DirectX: +Z = forward, -Z = backward)
            phys_front_z = wb * (1.0 - cg)
            phys_rear_z = -wb * cg

            # Check Blender wheel dummies
            wheel_lf = context.scene.objects.get("WHEEL_LF")
            wheel_lr = context.scene.objects.get("WHEEL_LR")

            if wheel_lf and wheel_lr:
                # Blender (X, Y, Z) -> AC (X, Z, -Y)
                model_front_z = -wheel_lf.matrix_world.translation.y
                model_rear_z = -wheel_lr.matrix_world.translation.y
                model_wheel_y = wheel_lf.matrix_world.translation.z

                front_offset_z = phys_front_z - model_front_z
                rear_offset_z = phys_rear_z - model_rear_z
                calc_offset_z = round((front_offset_z + rear_offset_z) / 2.0, 3)
                calc_offset_y = round(basey_f - model_wheel_y, 3)
                axle_delta = round(front_offset_z - rear_offset_z, 3)

                msg = (f"Physics WB={wb:.3f}m, CG={cg:.3f}. "
                       f"Front/rear Z offsets={front_offset_z:.3f}/{rear_offset_z:.3f}m "
                       f"(axle mismatch {axle_delta:+.3f}m). "
                       f"Mean GRAPHICS_OFFSET=0,{calc_offset_y},{calc_offset_z}")
                print(msg)

                if self.apply_to_car_ini and os.path.exists(car_path):
                    with open(car_path, 'r', encoding='utf-8', errors='ignore') as f:
                        lines = f.readlines()
                    # Clean stray GRAPHICS_OFFSET from anywhere
                    lines = [l for l in lines if not l.strip().startswith("GRAPHICS_OFFSET")]
                    new_lines = []
                    inserted = False
                    for l in lines:
                        new_lines.append(l)
                        if l.strip().startswith("[BASIC]") and not inserted:
                            new_lines.append(f"GRAPHICS_OFFSET=0,{calc_offset_y},{calc_offset_z}\t\t; 3 axis correction (x,y,z), applies to 3D model (meters)\n")
                            inserted = True
                    with open(car_path, 'w', encoding='utf-8') as f:
                        f.writelines(new_lines)
                    self.report({'INFO'}, f"Updated car.ini [BASIC] GRAPHICS_OFFSET=0,{calc_offset_y},{calc_offset_z}.")
                else:
                    self.report({'INFO'}, msg)
            else:
                self.report({'INFO'}, f"Read physics data: Wheelbase={wb:.3f}m, CG={cg:.2f}, Track={track_f:.3f}m")

            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'}, f"Failed to parse suspension data: {e}")
            return {'CANCELLED'}


class KN5_OT_ExportDriverKNH(bpy.types.Operator, ExportHelper):
    """Exports Assetto Corsa driver_base_pos.knh to set driver model position in game."""
    bl_idname = "kn5.export_driver_knh"
    bl_label = "Export driver_base_pos.knh"
    bl_description = "Exports the driver_base_pos.knh file to set driver model seating position and height in Assetto Corsa"
    bl_options = {'REGISTER', 'UNDO'}

    filename_ext = ".knh"
    filter_glob: StringProperty(default="*.knh", options={'HIDDEN'})

    offset_x: FloatProperty(
        name="Lateral (X)",
        description="Left/Right position in meters (AC coordinates: + = right, - = left)",
        default=0.0,
    )
    offset_y: FloatProperty(
        name="Height (Y)",
        description="Vertical height in meters (higher raises driver, lower sinks driver)",
        default=0.28,
    )
    offset_z: FloatProperty(
        name="Longitudinal (Z)",
        description="Forward/Backward position in meters (AC coordinates: + = forward, - = backward)",
        default=0.0,
    )
    use_selected: BoolProperty(
        name="Read from Selected Object",
        description="Read coordinates from selected DRIVER_POS or Empty in Blender",
        default=True,
    )

    def invoke(self, context, event):
        if not self.filepath:
            self.filepath = "driver_base_pos.knh"

        sel = context.active_object
        if sel and self.use_selected:
            # Blender (X, Y, Z) -> AC DirectX (X, Z, -Y)
            loc = sel.matrix_world.translation if sel.parent else sel.location
            self.offset_x = round(loc.x, 3)
            self.offset_y = round(loc.z, 3)
            self.offset_z = round(-loc.y, 3)

        return super().invoke(context, event)

    def execute(self, context):
        x = self.offset_x
        y = self.offset_y
        z = self.offset_z

        name = b"SCENE_ROOT"
        matrix_floats = [
            1.0, 0.0, 0.0, 0.0,
            0.0, 1.0, 0.0, 0.0,
            0.0, 0.0, 1.0, 0.0,
            float(x), float(y), float(z), 1.0,
            0.0
        ]
        raw = struct.pack("<I", len(name)) + name + struct.pack(f"<{len(matrix_floats)}f", *matrix_floats)

        try:
            with open(self.filepath, "wb") as f:
                f.write(raw)
            msg = f"Saved driver_base_pos.knh (X={x:.3f}m, Height Y={y:.3f}m, Z={z:.3f}m) to {os.path.basename(self.filepath)}"
            print(msg)
            self.report({'INFO'}, msg)
            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'}, f"Failed to write driver_base_pos.knh: {e}")
            return {'CANCELLED'}


class KN5_OT_ImportDriverKNH(bpy.types.Operator, ImportHelper):
    """Imports Assetto Corsa driver_base_pos.knh to read and apply driver model seating position."""
    bl_idname = "kn5.import_driver_knh"
    bl_label = "Import driver_base_pos.knh"
    bl_description = "Reads driver_base_pos.knh and sets driver seating position (DRIVER_POS) in Blender"
    bl_options = {'REGISTER', 'UNDO'}

    filename_ext = ".knh"
    filter_glob: StringProperty(default="*.knh", options={'HIDDEN'})

    def execute(self, context):
        if not os.path.exists(self.filepath):
            self.report({'ERROR'}, f"File not found: {self.filepath}")
            return {'CANCELLED'}

        try:
            with open(self.filepath, "rb") as f:
                data = f.read()

            if len(data) < 72:
                self.report({'ERROR'}, f"Invalid KNH file size: {len(data)} bytes")
                return {'CANCELLED'}

            name_len = struct.unpack("<I", data[:4])[0]
            name = data[4:4+name_len].decode("utf-8", errors="ignore")
            floats = struct.unpack("<17f", data[4+name_len:4+name_len+68])

            ac_x = floats[12]
            ac_y = floats[13]
            ac_z = floats[14]

            # In AC driver_base_pos.knh:
            # X = lateral offset, Y = height offset (up), Z = longitudinal offset
            # Convert to Blender coords: X = X, Y = -Z, Z = Y
            # Or if applying to DRIVER_POS
            driver_pos = context.scene.objects.get("DRIVER_POS")
            if not driver_pos:
                driver_pos = bpy.data.objects.new("DRIVER_POS", None)
                driver_pos.empty_display_type = 'SINGLE_ARROW'
                driver_pos.empty_display_size = 0.35
                context.collection.objects.link(driver_pos)
                cockpit_hr = context.scene.objects.get("COCKPIT_HR")
                if cockpit_hr:
                    driver_pos.parent = cockpit_hr
                    driver_pos.matrix_parent_inverse = cockpit_hr.matrix_world.inverted()

            # Base seated position: lateral default -0.38m (driver side), seat height 0.45m + ac_y
            driver_pos.location.z = max(0.20, 0.45 + ac_y if ac_y < 0.20 else ac_y)
            if abs(ac_x) > 0.05:
                driver_pos.location.x = ac_x
            if abs(ac_z) > 0.05:
                driver_pos.location.y = -ac_z

            # Sync DRIVER_EYES if exists
            driver_eyes = context.scene.objects.get("DRIVER_EYES")
            if driver_eyes and driver_eyes.parent == driver_pos:
                driver_eyes.location = (0.0, 0.05, 0.60)

            bpy.context.view_layer.update()
            msg = f"Imported driver position: X={ac_x:.3f}m, Height Y={ac_y:.3f}m, Z={ac_z:.3f}m (DRIVER_POS Z={driver_pos.location.z:.3f}m)"
            print(msg)
            self.report({'INFO'}, msg)
            return {'FINISHED'}

        except Exception as e:
            self.report({'ERROR'}, f"Failed to import KNH: {e}")
            return {'CANCELLED'}


# ---------------------------------------------------------------------------
# Vehicle Cameras System (Cockpit, Bonnet, Bumper, Chase & cameras.ini)
# ---------------------------------------------------------------------------

def ac_to_blender_pos(ac_vec: mathutils.Vector) -> mathutils.Vector:
    """AC DirectX (X right, Y up, Z forward) -> Blender (X right, Y forward, Z up)"""
    return mathutils.Vector((float(ac_vec.x), float(-ac_vec.z), float(ac_vec.y)))


def blender_to_ac_pos(b_vec: mathutils.Vector) -> mathutils.Vector:
    """Blender (X right, Y forward, Z up) -> AC DirectX (X right, Y up, Z forward)"""
    return mathutils.Vector((float(b_vec.x), float(b_vec.z), float(-b_vec.y)))


def ac_to_blender_camera_matrix(pos: mathutils.Vector, fwd: mathutils.Vector, up: mathutils.Vector) -> mathutils.Matrix:
    """Reconstructs Blender camera 4x4 matrix from AC position, forward and up vectors."""
    b_pos = mathutils.Vector((float(pos.x), float(-pos.z), float(pos.y)))
    b_fwd = mathutils.Vector((float(fwd.x), float(-fwd.z), float(fwd.y))).normalized()
    b_up = mathutils.Vector((float(up.x), float(-up.z), float(up.y))).normalized()
    b_right = b_fwd.cross(b_up).normalized()
    b_up_clean = b_right.cross(b_fwd).normalized()

    # Blender camera looks down -Z, +Y is up, +X is right
    rot_3x3 = mathutils.Matrix((
        (b_right.x, b_up_clean.x, -b_fwd.x),
        (b_right.y, b_up_clean.y, -b_fwd.y),
        (b_right.z, b_up_clean.z, -b_fwd.z),
    ))
    mat = rot_3x3.to_4x4()
    mat.translation = b_pos
    return mat


def blender_to_ac_camera_data(cam_obj: bpy.types.Object):
    """Extracts AC position, forward vector, up vector, and pitch angle (deg) from a Blender camera."""
    try:
        bpy.context.view_layer.update()
    except Exception:
        pass
    mw = cam_obj.matrix_world
    if mw.translation.length_squared < 1e-6 and cam_obj.location.length_squared > 1e-4:
        mw = cam_obj.matrix_basis
    b_pos = mw.translation
    ac_pos = mathutils.Vector((
        float(b_pos.x),
        float(b_pos.z),
        float(-b_pos.y)
    ))

    # Blender camera looks down -Z, +Y is up
    b_fwd = mw.to_3x3() @ mathutils.Vector((0, 0, -1))
    b_up = mw.to_3x3() @ mathutils.Vector((0, 1, 0))

    ac_fwd = mathutils.Vector((float(b_fwd.x), float(b_fwd.z), float(-b_fwd.y))).normalized()
    ac_up = mathutils.Vector((float(b_up.x), float(b_up.z), float(-b_up.y))).normalized()

    # Pitch angle in degrees
    pitch_deg = math.degrees(math.asin(max(-1.0, min(1.0, ac_fwd.y))))
    return ac_pos, ac_fwd, ac_up, pitch_deg


def find_car_data_dir(context) -> str:
    """Locates the nearest car data/ directory from blend filepath or active workspace."""
    candidates = []
    # Dynamic discovery via find_car_directory
    try:
        car_dir = find_car_directory(context)
        if car_dir:
            candidates.append(os.path.join(car_dir, "data"))
    except Exception:
        pass

    if bpy.data.filepath:
        b_dir = os.path.dirname(bpy.data.filepath)
        candidates.append(os.path.join(b_dir, "data"))
        candidates.append(b_dir)
        candidates.append(os.path.join(os.path.dirname(b_dir), "data"))

    # Common workspace and game installation paths
    candidates.append(r"D:\Saved Games\Steam\steamapps\common\assettocorsa\content\cars\2010_symbol\data")
    candidates.append(r"D:\Saved Games\SteamLibrary\steamapps\common\assettocorsa\content\cars\2010_symbol\data")
    candidates.append(r"C:\Users\Fatih\Desktop\2010_symbol\data")
    candidates.append(r"D:\Saved Games\SteamLibrary\steamapps\common\assettocorsa\content\cars\my_custom_car\data")
    candidates.append(r"C:\Users\Fatih\Desktop\thalia\data")
    candidates.append(r"D:\Saved Games\SteamLibrary\steamapps\common\assettocorsa\content\cars\thalia\data")

    for c in candidates:
        if os.path.isdir(c) and (os.path.exists(os.path.join(c, "car.ini")) or os.path.exists(os.path.join(c, "cameras.ini"))):
            return c
    return ""


def update_ini_text_file(filepath: str, section: str, key_values: dict):
    """Updates key=value pairs in an INI file while preserving comments and layout."""
    if not os.path.exists(filepath):
        # Create fresh INI if not present
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(f"[{section}]\n")
            for k, v in key_values.items():
                f.write(f"{k}={v}\n")
        return

    with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
        lines = f.readlines()

    out_lines = []
    in_target_section = False
    updated_keys = set()
    section_found = False

    sec_header = f"[{section.upper()}]"

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if in_target_section:
                # Add any missing keys before leaving the target section
                for k, v in key_values.items():
                    if k not in updated_keys:
                        out_lines.append(f"{k}={v}\n")
                        updated_keys.add(k)
                in_target_section = False

            if stripped.upper() == sec_header:
                in_target_section = True
                section_found = True
            out_lines.append(line)
            continue

        if in_target_section and "=" in line and not stripped.startswith((";", "#")):
            parts = line.split("=", 1)
            key = parts[0].strip()
            if key in key_values:
                # Preserve inline comment if present
                comment = ""
                if ";" in parts[1]:
                    comment = " ;" + parts[1].split(";", 1)[1]
                elif "#" in parts[1]:
                    comment = " #" + parts[1].split("#", 1)[1]
                out_lines.append(f"{key}={key_values[key]}{comment}\n")
                updated_keys.add(key)
                continue

        out_lines.append(line)

    if in_target_section:
        for k, v in key_values.items():
            if k not in updated_keys:
                out_lines.append(f"{k}={v}\n")
                updated_keys.add(k)

    if not section_found:
        out_lines.append(f"\n[{section}]\n")
        for k, v in key_values.items():
            out_lines.append(f"{k}={v}\n")

    with open(filepath, "w", encoding="utf-8") as f:
        f.writelines(out_lines)


def compute_car_camera_geometry(context):
    """
    Measures the vehicle in the 3D scene and calculates physically realistic,
    geometry-aware camera positions and optical specifications (focal length, clip, pitch)
    for Assetto Corsa camera rigs:
      - Cockpit / Driver Eyes: 35.0 mm focal length (FOV ~56 deg), clip_start 0.05m, pitch -2.5 deg
      - Dashboard: 31.0 mm focal length (FOV ~60 deg), clip_start 0.05m, pitch -2.0 deg
      - Bonnet / Hood: 31.0 mm focal length (FOV ~60 deg), clip_start 0.10m, pitch -3.5 deg
      - Front Bumper: 26.0 mm focal length (FOV ~68 deg), clip_start 0.05m, pitch -1.0 deg
      - Chase / 3rd Person: 42.0 mm focal length (FOV ~48 deg), clip_start 0.20m, pitch -8.0 deg
    """
    mesh_objs = [
        o for o in context.scene.objects
        if o.type == 'MESH' and not o.name.startswith(('__', 'AC_CAM_', 'AERO_', 'COLLIDER', 'AC_AERO_'))
    ]

    all_verts = []
    for o in mesh_objs:
        for v in o.data.vertices:
            all_verts.append(o.matrix_world @ v.co)

    if all_verts:
        min_x = min(v.x for v in all_verts)
        max_x = max(v.x for v in all_verts)
        min_y = min(v.y for v in all_verts)
        max_y = max(v.y for v in all_verts)
        min_z = min(v.z for v in all_verts)
        max_z = max(v.z for v in all_verts)
    else:
        min_x, max_x = -0.85, 0.85
        min_y, max_y = -2.10, 2.10
        min_z, max_z = 0.0, 1.45

    center_x = (min_x + max_x) / 2.0
    length = max_y - min_y
    height = max_z - min_z
    width = max_x - min_x

    # Measure actual cabin roof height (ignoring thin roof antennas/satellites)
    body_zs = []
    for o in mesh_objs:
        o_name = o.name.upper()
        if any(k in o_name for k in ['BODY', 'ROOF', 'DOOR', 'SEAT', 'GLASS', 'WINDSHIELD']):
            for v in o.data.vertices:
                body_zs.append((o.matrix_world @ v.co).z)
    roof_z = max(body_zs) if body_zs else (min_z + height * 0.90)

    # Detect Hood / Bonnet
    hood_obj = (
        context.scene.objects.get('MOTORHOOD') or
        context.scene.objects.get('HOOD') or
        context.scene.objects.get('BONNET') or
        context.scene.objects.get('BODY_HOOD')
    )
    if hood_obj and hood_obj.type == 'MESH' and len(hood_obj.data.vertices) > 0:
        hood_verts = [hood_obj.matrix_world @ v.co for v in hood_obj.data.vertices]
        hood_max_z = max(v.z for v in hood_verts)
        hood_rear_y = max(v.y for v in hood_verts)
    else:
        hood_max_z = min_z + (roof_z - min_z) * 0.65
        hood_rear_y = min_y + length * 0.28

    # Steering wheel reference
    steer_obj = (
        context.scene.objects.get('STEER_HR') or
        context.scene.objects.get('STEER_LR') or
        context.scene.objects.get('STEER') or
        context.scene.objects.get('STEERING_WHEEL')
    )
    steer_pos = steer_obj.matrix_world.translation if steer_obj else None

    # Detect driver side if steering wheel is absent (check front/rear left wheels or left signal lights)
    default_driver_side = 0.35
    wheel_l = context.scene.objects.get('WHEEL_LF') or context.scene.objects.get('WHEEL_LR')
    if wheel_l and wheel_l.matrix_world.translation.x < 0:
        default_driver_side = -0.35

    driver_x = steer_pos.x if steer_pos else (center_x + default_driver_side)
    # Driver eye position: 48cm behind steering wheel (calibrated from Kunos Giulietta QV benchmark)
    driver_y = (steer_pos.y + 0.48) if steer_pos else (min_y + length * 0.48)
    driver_z = (steer_pos.z + 0.23) if steer_pos else (min_z + (roof_z - min_z) * 0.76)

    # Clamping driver eyes to stay realistically inside cabin (~1.12m - 1.18m eye height)
    driver_z = max(min_z + 1.05, min(driver_z, roof_z - 0.12))

    # Dashboard camera: over instrument binnacle cowl looking through windscreen (behind steering wheel rim)
    dash_y = (steer_pos.y + 0.21) if steer_pos else (driver_y - 0.27)
    dash_z = (steer_pos.z + 0.20) if steer_pos else (driver_z - 0.03)
    dash_z = max(min_z + 0.95, min(dash_z, roof_z - 0.15))

    # Bonnet camera: placed on rear third of hood forward of windshield cowl
    bonnet_y = (hood_rear_y - 0.05) if hood_rear_y else (min_y + length * 0.25)
    bonnet_z = (hood_max_z + 0.12) if hood_obj else (min_z + (roof_z - min_z) * 0.68)
    bonnet_z = max(min_z + 0.95, min(bonnet_z, roof_z - 0.18))

    bumper_y = min_y - 0.02
    bumper_z = min_z + 0.58

    chase_y = max_y + 3.60
    chase_z = roof_z + 0.35

    return {
        "AC_CAM_DRIVEREYES": {
            "label": "Cockpit / Driver Eyes",
            "pos": mathutils.Vector((driver_x, driver_y, driver_z)),
            "lens": 35.0,
            "fov": 56.0,
            "pitch": -3.5,
            "clip_start": 0.05,
            "clip_end": 2000.0,
        },
        "AC_CAM_DASH": {
            "label": "Dashboard Camera",
            "pos": mathutils.Vector((driver_x, dash_y, dash_z)),
            "lens": 31.0,
            "fov": 60.0,
            "pitch": -2.0,
            "clip_start": 0.05,
            "clip_end": 2000.0,
        },
        "AC_CAM_BONNET": {
            "label": "Bonnet / Hood Camera",
            "pos": mathutils.Vector((center_x, bonnet_y, bonnet_z)),
            "lens": 31.0,
            "fov": 60.0,
            "pitch": -8.0,
            "clip_start": 0.05,
            "clip_end": 2000.0,
        },
        "AC_CAM_BUMPER": {
            "label": "Front Bumper Camera",
            "pos": mathutils.Vector((center_x, bumper_y, bumper_z)),
            "lens": 26.0,
            "fov": 68.0,
            "pitch": 0.0,
            "clip_start": 0.05,
            "clip_end": 2000.0,
        },
        "AC_CAM_CHASE": {
            "label": "Chase / 3rd Person Camera",
            "pos": mathutils.Vector((center_x, chase_y, chase_z)),
            "lens": 42.0,
            "fov": 48.0,
            "pitch": -5.0,
            "clip_start": 0.20,
            "clip_end": 2000.0,
        },
        "_bounds": {
            "min_x": min_x, "max_x": max_x,
            "min_y": min_y, "max_y": max_y,
            "min_z": min_z, "max_z": max_z,
            "roof_z": roof_z,
        }
    }


def configure_camera_optics(cam_obj: bpy.types.Object, spec: dict):
    """Configures focal length, sensor, clipping and forward pitch orientation for an AC camera."""
    cam_data = cam_obj.data
    cam_data.sensor_fit = 'HORIZONTAL'
    cam_data.sensor_width = 36.0
    cam_data.lens_unit = 'MILLIMETERS'
    cam_data.lens = spec["lens"]
    cam_data.clip_start = spec["clip_start"]
    cam_data.clip_end = spec["clip_end"]

    pitch = spec.get("pitch", 0.0)
    rx = math.radians(90.0 + pitch)
    cam_obj.rotation_mode = 'XYZ'
    cam_obj.rotation_euler = (rx, 0.0, math.radians(180.0))
    cam_obj.location = spec["pos"]


class KN5_OT_SetupCarCameras(bpy.types.Operator):
    """Creates a standard Assetto Corsa vehicle camera rig in Blender with calibrated optics and interactive views."""
    bl_idname = "kn5.setup_car_cameras"
    bl_label = "Setup Car Cameras Rig"
    bl_description = "Creates calibrated vehicle cameras (Cockpit 35mm, Dash 31mm, Bonnet 31mm, Bumper 26mm, Chase 42mm) aligned to 3D mesh"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        col_name = "AC_CAMERAS"
        cam_col = bpy.data.collections.get(col_name)
        if not cam_col:
            cam_col = bpy.data.collections.new(col_name)
            context.scene.collection.children.link(cam_col)

        # Move/isolate any TV replay cameras (AC_CAMERA_0..5) to dedicated AC_REPLAY_CAMERAS collection
        replay_col_name = "AC_REPLAY_CAMERAS"
        cam_replay_col = bpy.data.collections.get(replay_col_name)
        for obj in list(cam_col.objects):
            if obj.name.upper().startswith("AC_CAMERA_"):
                cam_col.objects.unlink(obj)
                if not cam_replay_col:
                    cam_replay_col = bpy.data.collections.new(replay_col_name)
                    context.scene.collection.children.link(cam_replay_col)
                    cam_replay_col.hide_viewport = True
                if obj.name not in cam_replay_col.objects:
                    cam_replay_col.objects.link(obj)

        geo_specs = compute_car_camera_geometry(context)

        # Allow reasonable custom pitch overrides from car.ini if present (-25 to +15)
        data_dir = find_car_data_dir(context)
        if data_dir:
            c_path = os.path.join(data_dir, "car.ini")
            if os.path.exists(c_path):
                try:
                    cp = configparser.ConfigParser(strict=False, inline_comment_prefixes=(';', '#'))
                    cp.read(c_path)
                    if 'GRAPHICS' in cp:
                        g = cp['GRAPHICS']
                        if 'ON_BOARD_PITCH_ANGLE' in g:
                            p = float(g['ON_BOARD_PITCH_ANGLE'])
                            if -25.0 <= p <= 15.0:
                                geo_specs["AC_CAM_DRIVEREYES"]["pitch"] = p
                                geo_specs["AC_CAM_DASH"]["pitch"] = p
                        if 'BONNET_CAMERA_PITCH' in g:
                            p = float(g['BONNET_CAMERA_PITCH'])
                            if -25.0 <= p <= 15.0:
                                geo_specs["AC_CAM_BONNET"]["pitch"] = p
                        if 'BUMPER_CAMERA_PITCH' in g:
                            p = float(g['BUMPER_CAMERA_PITCH'])
                            if -25.0 <= p <= 15.0:
                                geo_specs["AC_CAM_BUMPER"]["pitch"] = p
                        if 'CHASE_CAMERA_PITCH' in g:
                            p = float(g['CHASE_CAMERA_PITCH'])
                            if -25.0 <= p <= 15.0:
                                geo_specs["AC_CAM_CHASE"]["pitch"] = p
                except Exception as e:
                    print(f"[KN5 Studio] Pitch override notice: {e}")

        created_count = 0
        for cam_name, spec in geo_specs.items():
            if cam_name.startswith("_"):
                continue
            cam_obj = bpy.data.objects.get(cam_name)
            if not cam_obj:
                cam_data = bpy.data.cameras.new(cam_name)
                cam_obj = bpy.data.objects.new(cam_name, cam_data)
                cam_col.objects.link(cam_obj)
                created_count += 1
            configure_camera_optics(cam_obj, spec)

        # Sync DRIVER_EYES dummy if present
        driver_cam = bpy.data.objects.get("AC_CAM_DRIVEREYES")
        driver_dummy = bpy.data.objects.get("DRIVER_EYES")
        if driver_cam and driver_dummy and driver_dummy != driver_cam:
            driver_dummy.matrix_world.translation = driver_cam.matrix_world.translation.copy()

        # Set cockpit as active
        if driver_cam:
            context.scene.camera = driver_cam

        bpy.context.view_layer.update()
        msg = f"Configured calibrated camera rig: 5 cameras (Cockpit 35mm, Dash 31mm, Bonnet 31mm, Bumper 26mm, Chase 42mm)."
        print(msg)
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class KN5_OT_SwitchActiveCamera(bpy.types.Operator):
    """Switches Blender active camera to the chosen car viewpoint and enters camera view."""
    bl_idname = "kn5.switch_active_camera"
    bl_label = "Switch Viewpoint"
    bl_description = "Activates the specified vehicle camera and switches 3D viewport to camera perspective"
    bl_options = {'REGISTER', 'UNDO'}

    camera_type: EnumProperty(
        name="Camera View",
        items=[
            ("DRIVEREYES", "Cockpit View", "Driver eye viewpoint inside cockpit"),
            ("DASH", "Dashboard View", "Dashboard mounted view behind steering wheel"),
            ("BONNET", "Bonnet View", "Mounted on hood looking forward"),
            ("BUMPER", "Bumper View", "Low-mounted on front bumper"),
            ("CHASE", "Chase View", "3rd person trailing view behind car"),
        ],
        default="DRIVEREYES"
    )

    def execute(self, context):
        target_name = f"AC_CAM_{self.camera_type}"
        cam_obj = context.scene.objects.get(target_name)

        if not cam_obj or cam_obj.type != 'CAMERA':
            # Create camera rig if missing
            bpy.ops.kn5.setup_car_cameras()
            cam_obj = context.scene.objects.get(target_name)

        if cam_obj:
            context.scene.camera = cam_obj
            # Switch active 3D view to camera perspective
            for area in context.screen.areas:
                if area.type == 'VIEW_3D':
                    for space in area.spaces:
                        if space.type == 'VIEW_3D':
                            space.region_3d.view_perspective = 'CAMERA'
            self.report({'INFO'}, f"Switched active view to {cam_obj.name}")
            return {'FINISHED'}

        self.report({'WARNING'}, f"Camera '{target_name}' not found.")
        return {'CANCELLED'}


class KN5_OT_ImportCarCameras(bpy.types.Operator, ImportHelper):
    """Imports camera positions and parameters from car.ini and cameras.ini into Blender."""
    bl_idname = "kn5.import_car_cameras"
    bl_label = "Import Cameras from INI"
    bl_description = "Reads car.ini [GRAPHICS] cameras and cameras.ini [CAMERA_X] into Blender camera objects"
    bl_options = {'REGISTER', 'UNDO'}

    filename_ext = ".ini"
    filter_glob: StringProperty(default="*.ini", options={'HIDDEN'})

    def execute(self, context):
        filepath = self.filepath
        if not os.path.exists(filepath):
            self.report({'ERROR'}, f"File not found: {filepath}")
            return {'CANCELLED'}

        data_dir = os.path.dirname(filepath)
        filename = os.path.basename(filepath).lower()

        # Find car.ini and cameras.ini
        car_ini_path = filepath if filename == "car.ini" else os.path.join(data_dir, "car.ini")
        cameras_ini_path = filepath if filename == "cameras.ini" else os.path.join(data_dir, "cameras.ini")

        # 1. Collection
        col_name = "AC_CAMERAS"
        cam_col = bpy.data.collections.get(col_name)
        if not cam_col:
            cam_col = bpy.data.collections.new(col_name)
            context.scene.collection.children.link(cam_col)

        imported_count = 0
        geo_baseline = compute_car_camera_geometry(context)
        roof_z = geo_baseline["_bounds"]["roof_z"]
        min_z = geo_baseline["_bounds"]["min_z"]
        max_y = geo_baseline["_bounds"]["max_y"]
        min_y = geo_baseline["_bounds"]["min_y"]

        offset_y = 0.0
        offset_z = 0.0
        if os.path.exists(car_ini_path):
            try:
                cp_off = configparser.ConfigParser(strict=False, inline_comment_prefixes=(';', '#'))
                cp_off.read(car_ini_path)
                if 'BASIC' in cp_off and 'GRAPHICS_OFFSET' in cp_off['BASIC']:
                    parts = [float(p.strip()) for p in cp_off['BASIC']['GRAPHICS_OFFSET'].split(',')]
                    if len(parts) >= 3:
                        offset_y, offset_z = parts[1], parts[2]
            except Exception:
                pass
        offset_ac = mathutils.Vector((0.0, offset_y, offset_z))

        # 2. Parse car.ini [GRAPHICS] with offset compensation and sanity guards
        if os.path.exists(car_ini_path):
            cp = configparser.ConfigParser(strict=False, inline_comment_prefixes=(';', '#'))
            cp.optionxform = str
            cp.read(car_ini_path)
            if 'GRAPHICS' in cp:
                g = cp['GRAPHICS']
                car_cam_map = {
                    "AC_CAM_DRIVEREYES": {
                        "pos_key": "DRIVEREYES",
                        "pitch_key": "ON_BOARD_PITCH_ANGLE",
                        "lens": 35.0,
                        "default_pitch": -3.5,
                        "clip_start": 0.05,
                        "max_z": roof_z - 0.05,
                        "min_z": min_z + 0.30,
                        "is_chassis_space": False,
                    },
                    "AC_CAM_BONNET": {
                        "pos_key": "BONNET_CAMERA_POS",
                        "pitch_key": "BONNET_CAMERA_PITCH",
                        "lens": 31.0,
                        "default_pitch": 0.0,
                        "clip_start": 0.10,
                        "max_z": roof_z - 0.10,
                        "min_z": min_z + 0.35,
                        "is_chassis_space": True,
                    },
                    "AC_CAM_BUMPER": {
                        "pos_key": "BUMPER_CAMERA_POS",
                        "pitch_key": "BUMPER_CAMERA_PITCH",
                        "lens": 26.0,
                        "default_pitch": 0.0,
                        "clip_start": 0.05,
                        "max_z": min_z + 0.85,
                        "min_z": min_z - 0.15,
                        "is_chassis_space": False,
                        "is_bumper": True,
                    },
                }

                for cam_name, info in car_cam_map.items():
                    if info["pos_key"] in g:
                        raw_pos = [float(x.strip()) for x in g[info["pos_key"]].split(",")[:3]]
                        pos_ac = mathutils.Vector(raw_pos)
                        if info.get("is_chassis_space", False):
                            # Convert from AC chassis/physics coordinates to visual mesh space by subtracting GRAPHICS_OFFSET
                            pos_ac_vis = pos_ac - offset_ac
                            blender_pos = ac_to_blender_pos(pos_ac_vis)
                        elif info.get("is_bumper", False):
                            # BUMPER_CAMERA_POS has direct height (Y) from ground, with offset_z on Z
                            pos_ac_vis = mathutils.Vector((pos_ac.x, pos_ac.y, pos_ac.z - offset_ac.z))
                            blender_pos = ac_to_blender_pos(pos_ac_vis)
                        else:
                            blender_pos = ac_to_blender_pos(pos_ac)
                    else:
                        blender_pos = geo_baseline[cam_name]["pos"].copy()

                    pitch_val = float(g.get(info["pitch_key"], info["default_pitch"]))
                    if not (-25.0 <= pitch_val <= 15.0):
                        pitch_val = info["default_pitch"]

                    # Sanity check against sky-floating donor car coordinates
                    if blender_pos.z > info["max_z"] or blender_pos.z < info["min_z"]:
                        blender_pos = geo_baseline[cam_name]["pos"].copy()

                    cam_obj = bpy.data.objects.get(cam_name)
                    if not cam_obj:
                        cam_data = bpy.data.cameras.new(cam_name)
                        cam_obj = bpy.data.objects.new(cam_name, cam_data)
                        cam_col.objects.link(cam_obj)

                    configure_camera_optics(cam_obj, {
                        "pos": blender_pos,
                        "lens": info["lens"],
                        "pitch": pitch_val,
                        "clip_start": info["clip_start"],
                        "clip_end": 2000.0,
                    })
                    imported_count += 1

        # 3. Parse cameras.ini [CAMERA_X] into dedicated AC_REPLAY_CAMERAS collection
        if os.path.exists(cameras_ini_path):
            replay_col_name = "AC_REPLAY_CAMERAS"
            cam_replay_col = bpy.data.collections.get(replay_col_name)
            if not cam_replay_col:
                cam_replay_col = bpy.data.collections.new(replay_col_name)
                context.scene.collection.children.link(cam_replay_col)
                # Hidden by default in viewport to prevent 3D viewport clutter
                cam_replay_col.hide_viewport = True

            cp_cam = configparser.ConfigParser(strict=False, inline_comment_prefixes=(';', '#'))
            cp_cam.optionxform = str
            cp_cam.read(cameras_ini_path)

            for sec in cp_cam.sections():
                if sec.upper().startswith("CAMERA_"):
                    c_sec = cp_cam[sec]
                    if 'POSITION' in c_sec and 'FORWARD' in c_sec:
                        pos_floats = [float(v) for v in c_sec['POSITION'].split(",")[:3]]
                        fwd_floats = [float(v) for v in c_sec['FORWARD'].split(",")[:3]]
                        up_floats = [float(v) for v in c_sec.get('UP', '0,1,0').split(",")[:3]]
                        fov_val = float(c_sec.get('FOV', '60'))

                        pos_ac = mathutils.Vector(pos_floats)
                        fwd_ac = mathutils.Vector(fwd_floats).normalized()
                        up_ac = mathutils.Vector(up_floats).normalized()

                        cam_name = f"AC_{sec.upper()}"
                        cam_obj = bpy.data.objects.get(cam_name)
                        if not cam_obj:
                            cam_data = bpy.data.cameras.new(cam_name)
                            cam_obj = bpy.data.objects.new(cam_name, cam_data)
                            cam_replay_col.objects.link(cam_obj)
                        else:
                            if cam_obj.name in cam_col.objects:
                                cam_col.objects.unlink(cam_obj)
                            if cam_obj.name not in cam_replay_col.objects:
                                cam_replay_col.objects.link(cam_obj)
                        cam_obj.data.angle = math.radians(fov_val)
                        cam_obj.matrix_world = ac_to_blender_camera_matrix(pos_ac, fwd_ac, up_ac)
                        imported_count += 1

        bpy.context.view_layer.update()
        msg = f"Imported {imported_count} cameras from INI data into Blender."
        print(msg)
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class KN5_OT_ExportCarCameras(bpy.types.Operator, ExportHelper):
    """Exports updated camera positions and pitch angles from Blender into car.ini and cameras.ini."""
    bl_idname = "kn5.export_car_cameras"
    bl_label = "Export Cameras to INI"
    bl_description = "Writes Blender camera coordinates and angles to car.ini [GRAPHICS] and cameras.ini [CAMERA_X]"
    bl_options = {'REGISTER', 'UNDO'}

    filename_ext = ".ini"
    filter_glob: StringProperty(default="*.ini", options={'HIDDEN'})

    def execute(self, context):
        filepath = self.filepath
        data_dir = os.path.dirname(filepath) if os.path.isdir(os.path.dirname(filepath)) else ""
        if not data_dir:
            data_dir = find_car_data_dir(context)

        car_ini_path = filepath if os.path.basename(filepath).lower() == "car.ini" else (os.path.join(data_dir, "car.ini") if data_dir else filepath)
        cameras_ini_path = filepath if os.path.basename(filepath).lower() == "cameras.ini" else (os.path.join(data_dir, "cameras.ini") if data_dir else "")

        updated_items = 0
        offset_y = 0.0
        offset_z = 0.0
        if car_ini_path and os.path.exists(car_ini_path):
            try:
                import configparser
                cp = configparser.ConfigParser(strict=False, inline_comment_prefixes=(';', '#'))
                cp.read(car_ini_path)
                if 'BASIC' in cp and 'GRAPHICS_OFFSET' in cp['BASIC']:
                    parts = [float(p.strip()) for p in cp['BASIC']['GRAPHICS_OFFSET'].split(',')]
                    if len(parts) >= 3:
                        offset_y, offset_z = parts[1], parts[2]
            except Exception:
                pass

        offset_ac = mathutils.Vector((0.0, offset_y, offset_z))

        # 1. Update car.ini [GRAPHICS] (DRIVEREYES in visual space, BONNET & BUMPER in chassis space)
        car_updates = {}
        cam_cockpit = context.scene.objects.get("AC_CAM_DRIVEREYES")
        if cam_cockpit:
            pos_ac, fwd_ac, up_ac, pitch_deg = blender_to_ac_camera_data(cam_cockpit)
            car_updates["DRIVEREYES"] = f"{pos_ac.x:.4f},{pos_ac.y:.4f},{pos_ac.z:.4f}"
            car_updates["ON_BOARD_PITCH_ANGLE"] = f"{pitch_deg:.1f}"

        cam_bonnet = context.scene.objects.get("AC_CAM_BONNET")
        if cam_bonnet:
            pos_ac, fwd_ac, up_ac, pitch_deg = blender_to_ac_camera_data(cam_bonnet)
            pos_ac_chassis = pos_ac + offset_ac
            car_updates["BONNET_CAMERA_POS"] = f"{pos_ac_chassis.x:.6f},{pos_ac_chassis.y:.6f},{pos_ac_chassis.z:.6f}"
            car_updates["BONNET_CAMERA_PITCH"] = f"{pitch_deg:.1f}"

        cam_bumper = context.scene.objects.get("AC_CAM_BUMPER")
        if cam_bumper:
            pos_ac, fwd_ac, up_ac, pitch_deg = blender_to_ac_camera_data(cam_bumper)
            pos_ac_chassis = mathutils.Vector((pos_ac.x, pos_ac.y, pos_ac.z + offset_ac.z))
            car_updates["BUMPER_CAMERA_POS"] = f"{pos_ac_chassis.x:.6f},{pos_ac_chassis.y:.6f},{pos_ac_chassis.z:.6f}"
            car_updates["BUMPER_CAMERA_PITCH"] = f"{pitch_deg:.1f}"

        cam_chase = context.scene.objects.get("AC_CAM_CHASE")
        if cam_chase:
            pos_ac, fwd_ac, up_ac, pitch_deg = blender_to_ac_camera_data(cam_chase)
            car_updates["CHASE_CAMERA_PITCH"] = f"{pitch_deg:.1f}"

        if car_updates:
            update_ini_text_file(car_ini_path, "GRAPHICS", car_updates)
            updated_items += len(car_updates)
            print(f"Updated car.ini at {car_ini_path}: {car_updates}")

        # 2. Update cameras.ini if present or if cameras like AC_CAMERA_0 exist
        cam_objects = [o for o in context.scene.objects if o.type == 'CAMERA' and o.name.upper().startswith("AC_CAMERA_")]
        if cam_objects and cameras_ini_path:
            for c_obj in cam_objects:
                sec_name = c_obj.name.replace("AC_", "")
                pos_ac, fwd_ac, up_ac, pitch_deg = blender_to_ac_camera_data(c_obj)
                fov_deg = math.degrees(c_obj.data.angle)
                cam_dict = {
                    "POSITION": f"{pos_ac.x:.6f},{pos_ac.y:.6f},{pos_ac.z:.6f}",
                    "FORWARD": f"{fwd_ac.x:.6f},{fwd_ac.y:.6f},{fwd_ac.z:.6f}",
                    "UP": f"{up_ac.x:.6f},{up_ac.y:.6f},{up_ac.z:.6f}",
                    "FOV": f"{fov_deg:.1f}",
                }
                update_ini_text_file(cameras_ini_path, sec_name, cam_dict)
                updated_items += 1

        msg = f"Exported camera configuration to INI files ({updated_items} parameters updated)."
        print(msg)
        self.report({'INFO'}, msg)
        return {'FINISHED'}


def get_ac_pitch_from_obj(obj: bpy.types.Object) -> float:
    """Calculates AC camera pitch angle (degrees) from object world orientation."""
    rot = obj.matrix_world.to_euler()
    deg_x = math.degrees(rot.x)
    if 45.0 <= deg_x <= 135.0:
        return round(deg_x - 90.0, 1)
    elif -135.0 <= deg_x <= -45.0:
        return round(deg_x + 90.0, 1)
    return round(deg_x, 1)


class KN5_OT_SyncCamerasToIni(bpy.types.Operator):
    """Automatically synchronizes all camera empties and rigs from 3D Viewport into car.ini and cameras.ini."""
    bl_idname = "kn5.sync_cameras_to_ini"
    bl_label = "Sync Cameras to car.ini"
    bl_description = "Reads current positions and angles of camera empties/rigs and writes directly to car.ini [GRAPHICS] and cameras.ini"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        data_dir = find_car_data_dir(context)
        if not data_dir:
            self.report({'ERROR'}, "Could not locate the car 'data/' directory. Please save the blend file inside the car folder or use Export Cameras.")
            return {'CANCELLED'}

        car_ini_path = os.path.join(data_dir, "car.ini")
        cameras_ini_path = os.path.join(data_dir, "cameras.ini")

        updated_items = 0
        car_updates = {}

        # Read GRAPHICS_OFFSET from car.ini to map 3D Blender coordinates into AC vehicle physics space
        offset_y = 0.0
        offset_z = 0.0
        if os.path.exists(car_ini_path):
            try:
                import configparser
                cp = configparser.ConfigParser(inline_comment_prefixes=(';', '#'), strict=False)
                with open(car_ini_path, 'r', encoding='utf-8', errors='ignore') as f:
                    cp.read_file(f)
                offset_str = cp.get('BASIC', 'GRAPHICS_OFFSET', fallback='0,0,0')
                parts = [float(p.strip()) for p in offset_str.split(',')]
                if len(parts) >= 3:
                    offset_y, offset_z = parts[1], parts[2]
            except Exception:
                pass

        def to_ac_space(vec):
            """Converts Blender world translation to AC camera coordinates."""
            return mathutils.Vector((
                float(vec.x),
                float(vec.z),
                float(-vec.y)
            ))

        # 1. Cockpit / Driver Eyes (in 3D graphic mesh space)
        cam_driver = context.scene.objects.get("AC_CAM_DRIVEREYES") or context.scene.objects.get("AC_CAM_COCKPIT")
        obj_driver = cam_driver or context.scene.objects.get("CAM_DRIVER_EYES") or context.scene.objects.get("DRIVER_EYES")
        if obj_driver:
            pos_ac, fwd_ac, up_ac, pitch_deg = blender_to_ac_camera_data(obj_driver)
            car_updates["DRIVEREYES"] = f"{pos_ac.x:.4f},{pos_ac.y:.4f},{pos_ac.z:.4f}"
            car_updates["ON_BOARD_PITCH_ANGLE"] = f"{pitch_deg:.1f}"

            # Synchronize root DRIVER_EYES dummy in model tree
            driver_eyes_dummy = context.scene.objects.get("DRIVER_EYES")
            if driver_eyes_dummy and driver_eyes_dummy != obj_driver:
                driver_eyes_dummy.matrix_world.translation = obj_driver.matrix_world.translation.copy()

        offset_ac = mathutils.Vector((0.0, offset_y, offset_z))

        # 2. Bonnet / Hood Camera (chassis space)
        obj_bonnet = context.scene.objects.get("AC_CAM_BONNET") or context.scene.objects.get("CAM_BONNET")
        if obj_bonnet:
            pos_ac, fwd_ac, up_ac, pitch_deg = blender_to_ac_camera_data(obj_bonnet)
            pos_ac_chassis = pos_ac + offset_ac
            car_updates["BONNET_CAMERA_POS"] = f"{pos_ac_chassis.x:.6f},{pos_ac_chassis.y:.6f},{pos_ac_chassis.z:.6f}"
            car_updates["BONNET_CAMERA_PITCH"] = f"{pitch_deg:.1f}"

        # 3. Front Bumper Camera (direct ground height Y + offset_z)
        obj_bumper = context.scene.objects.get("AC_CAM_BUMPER") or context.scene.objects.get("CAM_BUMPER")
        if obj_bumper:
            pos_ac, fwd_ac, up_ac, pitch_deg = blender_to_ac_camera_data(obj_bumper)
            pos_ac_chassis = mathutils.Vector((pos_ac.x, pos_ac.y, pos_ac.z + offset_ac.z))
            car_updates["BUMPER_CAMERA_POS"] = f"{pos_ac_chassis.x:.6f},{pos_ac_chassis.y:.6f},{pos_ac_chassis.z:.6f}"
            car_updates["BUMPER_CAMERA_PITCH"] = f"{pitch_deg:.1f}"

        # 4. Chase Camera Pitch
        obj_chase = context.scene.objects.get("AC_CAM_CHASE") or context.scene.objects.get("CAM_CHASE")
        if obj_chase:
            pos_ac, fwd_ac, up_ac, pitch_deg = blender_to_ac_camera_data(obj_chase)
            car_updates["CHASE_CAMERA_PITCH"] = f"{pitch_deg:.1f}"

        # 5. Mirror Anchor
        obj_mirror = context.scene.objects.get("MIRROR_C") or context.scene.objects.get("MIRROR_L")
        if obj_mirror:
            mw = obj_mirror.matrix_world
            pos_ac = blender_to_ac_pos(mw.translation)
            car_updates["MIRROR_POSITION"] = f"{pos_ac.x:.4f},{pos_ac.y:.4f},{pos_ac.z:.4f}"

        if car_updates and os.path.exists(car_ini_path):
            update_ini_text_file(car_ini_path, "GRAPHICS", car_updates)
            updated_items += len(car_updates)
            print(f"Updated car.ini at {car_ini_path}: {car_updates}")

        # 6. Update dash_cam.ini
        dash_cam_obj = context.scene.objects.get("AC_CAM_DASH") or context.scene.objects.get("CAM_DASH")
        dash_ini_path = os.path.join(data_dir, "dash_cam.ini")
        if dash_cam_obj:
            pos_ac, fwd_ac, up_ac, pitch_deg = blender_to_ac_camera_data(dash_cam_obj)
            with open(dash_ini_path, "w", encoding="utf-8") as f:
                f.write("[DASH_CAM]\n")
                f.write(f"POS={pos_ac.x:.6f},{pos_ac.y:.6f},{pos_ac.z:.6f}\n")
                f.write(f"PITCH={pitch_deg:.1f}\n")
                f.write("EXP=25\n")
            updated_items += 1

        # 7. Update cameras.ini if custom cameras or onboard empties exist
        if os.path.exists(cameras_ini_path):
            onboard_cams = [
                ("AC_CAM_ROOF", "CAM_ROOF", "CAMERA_0", 65.0),
                ("AC_CAM_DASH", "CAM_DASH", "CAMERA_3", 60.0),
            ]
            for cam_n, emp_n, sec_n, def_fov in onboard_cams:
                c_obj = context.scene.objects.get(cam_n) or context.scene.objects.get(emp_n)
                if c_obj:
                    mw = c_obj.matrix_world
                    pos_ac = blender_to_ac_pos(mw.translation)
                    pitch_deg = get_ac_pitch_from_obj(c_obj)
                    pitch_rad = math.radians(pitch_deg)
                    fwd_ac = mathutils.Vector((0.0, math.sin(pitch_rad), math.cos(pitch_rad))).normalized()
                    up_ac = mathutils.Vector((0.0, 1.0, 0.0))
                    fov_deg = math.degrees(c_obj.data.angle) if c_obj.type == 'CAMERA' else def_fov

                    cam_dict = {
                        "POSITION": f"{pos_ac.x:.6f},{pos_ac.y:.6f},{pos_ac.z:.6f}",
                        "FORWARD": f"{fwd_ac.x:.6f},{fwd_ac.y:.6f},{fwd_ac.z:.6f}",
                        "UP": f"{up_ac.x:.6f},{up_ac.y:.6f},{up_ac.z:.6f}",
                        "FOV": f"{fov_deg:.1f}",
                    }
                    update_ini_text_file(cameras_ini_path, sec_n, cam_dict)
                    updated_items += 1

        msg = f"Synced {updated_items} camera & dummy parameters into car.ini / cameras.ini!"
        print(msg)
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class KN5_OT_SyncBlurredObjectsIni(bpy.types.Operator):
    """Generates or updates data/blurred_objects.ini with static and blurred rim meshes."""
    bl_idname = "kn5.sync_blurred_objects_ini"
    bl_label = "Sync Rim Blur (blurred_objects.ini)"
    bl_description = "Detects RIM_* and RIM_BLUR_* meshes in the scene and writes/updates data/blurred_objects.ini"
    bl_options = {'REGISTER', 'UNDO'}

    static_max_speed: IntProperty(
        name="Static Rim Max Speed (km/h)",
        description="Speed above which static rims are hidden",
        default=40,
        min=5, max=250
    )
    blur_min_speed: IntProperty(
        name="Blur Rim Min Speed (km/h)",
        description="Speed above which blurred rims become visible (creates hysteresis overlap)",
        default=30,
        min=5, max=250
    )

    def execute(self, context):
        data_dir = find_car_data_dir(context)
        if not data_dir:
            self.report({'ERROR'}, "Could not locate the car 'data/' directory. Please ensure the car folder contains data/.")
            return {'CANCELLED'}

        ini_path = os.path.join(data_dir, "blurred_objects.ini")

        # Corner definitions: (Corner, Wheel Index)
        # 0 = Left Front, 1 = Right Front, 2 = Left Rear, 3 = Right Rear
        corners = [
            ("LF", 0),
            ("RF", 1),
            ("LR", 2),
            ("RR", 3)
        ]

        scene_names_upper = {o.name.upper(): o.name for o in context.scene.objects}
        objects_to_write = []

        for c, w_idx in corners:
            # 1. Look for static rim mesh
            static_name = None
            for cand in [f"RIM_{c}", f"WHEEL_MESH_{c}", f"WHEEL_{c}_MESH", f"WHEEL_{c}"]:
                if cand.upper() in scene_names_upper:
                    static_name = scene_names_upper[cand.upper()]
                    break

            # 2. Look for blurred rim mesh
            blur_name = None
            for cand in [f"RIM_BLUR_{c}", f"WHEEL_BLUR_{c}", f"BLUR_{c}", f"RIM_{c}_BLUR"]:
                if cand.upper() in scene_names_upper:
                    blur_name = scene_names_upper[cand.upper()]
                    break

            if static_name:
                objects_to_write.append({
                    "WHEEL_INDEX": w_idx,
                    "NAME": static_name,
                    "MIN_SPEED": 0,
                    "MAX_SPEED": self.static_max_speed,
                })

            if blur_name:
                objects_to_write.append({
                    "WHEEL_INDEX": w_idx,
                    "NAME": blur_name,
                    "MIN_SPEED": self.blur_min_speed,
                    "MAX_SPEED": 10000,
                })

        if not objects_to_write:
            self.report({'WARNING'}, "No RIM_* or RIM_BLUR_* meshes found in the scene to write to blurred_objects.ini.")
            return {'CANCELLED'}

        lines = [
            "; WHEEL INDEXES",
            "; 0=    LEFT FRONT",
            "; 1=    RIGHT FRONT",
            "; 2=    LEFT REAR",
            "; 3=    RIGHT REAR",
            ""
        ]

        for idx, item in enumerate(objects_to_write):
            lines.append(f"[OBJECT_{idx}]")
            lines.append(f"WHEEL_INDEX={item['WHEEL_INDEX']}")
            lines.append(f"NAME={item['NAME']}")
            lines.append(f"MIN_SPEED={item['MIN_SPEED']}")
            lines.append(f"MAX_SPEED={item['MAX_SPEED']}")
            lines.append("")

        try:
            with open(ini_path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines))
        except Exception as e:
            self.report({'ERROR'}, f"Failed to write {ini_path}: {e}")
            return {'CANCELLED'}

        blur_count = sum(1 for o in objects_to_write if "BLUR" in o["NAME"].upper())
        static_count = len(objects_to_write) - blur_count
        msg = f"Generated data/blurred_objects.ini: {static_count} static rims, {blur_count} blurred rims."
        print(f"[KN5 Studio] {msg}")
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class KN5_OT_CreateRimBlurMeshes(bpy.types.Operator):
    """Automatically duplicates static RIM meshes to create RIM_BLUR meshes parented to WHEEL_* dummies."""
    bl_idname = "kn5.create_rim_blur_meshes"
    bl_label = "Auto-Create RIM_BLUR Meshes"
    bl_description = "Creates missing RIM_BLUR_LF/RF/LR/RR meshes by copying RIM meshes and parenting them to WHEEL_* dummies"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        corners = ["LF", "RF", "LR", "RR"]
        created = 0

        # Try to find or create a blur material
        blur_mat = bpy.data.materials.get("RIM_BLUR") or bpy.data.materials.get("BLUR")
        if not blur_mat:
            blur_mat = bpy.data.materials.new(name="RIM_BLUR")
            blur_mat.use_nodes = True
            if hasattr(blur_mat, "blend_method"):
                blur_mat.blend_method = 'BLEND'
            ac_mat = getattr(blur_mat, "assettoCorsa", None)
            if ac_mat:
                ac_mat.shader_name = "ksTyres"
                ac_mat.blend_mode = 1

        for c in corners:
            blur_obj = context.scene.objects.get(f"RIM_BLUR_{c}")
            if blur_obj:
                continue

            rim_obj = context.scene.objects.get(f"RIM_{c}") or context.scene.objects.get(f"WHEEL_MESH_{c}")
            if not rim_obj or rim_obj.type != 'MESH':
                continue

            new_mesh = rim_obj.data.copy()
            new_mesh.name = f"RIM_BLUR_{c}"
            new_obj = bpy.data.objects.new(f"RIM_BLUR_{c}", new_mesh)
            new_obj.matrix_world = rim_obj.matrix_world.copy()

            if blur_mat:
                new_obj.data.materials.clear()
                new_obj.data.materials.append(blur_mat)

            col = rim_obj.users_collection[0] if rim_obj.users_collection else context.collection
            col.objects.link(new_obj)

            wheel_dummy = context.scene.objects.get(f"WHEEL_{c}")
            if wheel_dummy:
                new_obj.parent = wheel_dummy
                new_obj.matrix_parent_inverse = wheel_dummy.matrix_world.inverted()
            elif rim_obj.parent:
                new_obj.parent = rim_obj.parent
                new_obj.matrix_parent_inverse = rim_obj.parent.matrix_world.inverted()

            created += 1

        if created > 0:
            self.report({'INFO'}, f"Created {created} RIM_BLUR mesh(es) and parented to wheels.")
        else:
            self.report({'INFO'}, "All RIM_BLUR meshes already exist or no RIM meshes found to duplicate.")
        return {'FINISHED'}


class KN5_OT_SyncBrakesIni(bpy.types.Operator):
    """Synchronizes brake disc meshes to data/brakes.ini [DISCS_GRAPHICS] and configures ksBrakeDisc shader."""
    bl_idname = "kn5.sync_brakes_ini"
    bl_label = "Sync Brakes (brakes.ini)"
    bl_description = "Finds DISC_LF/RF/LR/RR meshes and writes them to data/brakes.ini [DISCS_GRAPHICS], with optional ksBrakeDisc material setup"
    bl_options = {'REGISTER', 'UNDO'}

    setup_materials: BoolProperty(
        name="Configure ksBrakeDisc Material",
        description="Automatically assign ksBrakeDisc shader to brake disc materials",
        default=True
    )
    front_glow: FloatProperty(name="Front Max Glow", default=40.0, min=0.0, max=100.0)
    rear_glow: FloatProperty(name="Rear Max Glow", default=20.0, min=0.0, max=100.0)

    def execute(self, context):
        data_dir = find_car_data_dir(context)
        if not data_dir:
            self.report({'ERROR'}, "Could not locate the car 'data/' directory.")
            return {'CANCELLED'}

        brakes_ini = os.path.join(data_dir, "brakes.ini")
        scene_names_upper = {o.name.upper(): o.name for o in context.scene.objects if o.type == 'MESH'}

        corners = ["LF", "RF", "LR", "RR"]
        disc_map = {}
        for c in corners:
            found = None
            for cand in [f"DISC_{c}", f"BRAKE_DISC_{c}", f"ROTOR_{c}", f"DISC_BRAKE_{c}"]:
                if cand.upper() in scene_names_upper:
                    found = scene_names_upper[cand.upper()]
                    break
            if found:
                disc_map[f"DISC_{c}"] = found

        if not disc_map:
            self.report({'WARNING'}, "No brake disc meshes (DISC_LF/RF/LR/RR) found in scene.")
            return {'CANCELLED'}

        updates = {
            "DISCS_GRAPHICS": {
                **disc_map,
                "FRONT_MAX_GLOW": f"{self.front_glow:.1f}",
                "REAR_MAX_GLOW": f"{self.rear_glow:.1f}",
                "LAG_HOT": "0.997",
                "LAG_COOL": "0.99",
            }
        }
        update_ini_file_values(brakes_ini, updates, create_missing_sections=True)

        mats_updated = 0
        if self.setup_materials:
            for disc_name in disc_map.values():
                obj = context.scene.objects.get(disc_name)
                if obj and obj.data and obj.data.materials:
                    for mat in obj.data.materials:
                        if mat:
                            ac = getattr(mat, "assettoCorsa", None)
                            if ac and ac.shader_name != "ksBrakeDisc":
                                ac.shader_name = "ksBrakeDisc"
                                mats_updated += 1

        msg = f"Synced {len(disc_map)} brake discs to data/brakes.ini!"
        if mats_updated > 0:
            msg += f" (Configured {mats_updated} ksBrakeDisc materials)"
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class KN5_OT_SyncMirrorsIni(bpy.types.Operator):
    """Synchronizes mirror meshes to data/mirrors.ini, updates car.ini [GRAPHICS] MIRROR_POSITION, and sets up CSP Smart Mirrors."""
    bl_idname = "kn5.sync_mirrors_ini"
    bl_label = "Sync Mirrors (mirrors.ini)"
    bl_description = "Writes MIRROR_C, MIRROR_R, MIRROR_L to data/mirrors.ini and aligns car.ini virtual mirror position"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        data_dir = find_car_data_dir(context)
        if not data_dir:
            self.report({'ERROR'}, "Could not locate the car 'data/' directory.")
            return {'CANCELLED'}

        mirrors_ini = os.path.join(data_dir, "mirrors.ini")
        car_ini = os.path.join(data_dir, "car.ini")
        scene_names_upper = {o.name.upper(): o.name for o in context.scene.objects if o.type == 'MESH'}

        mirror_slots = [
            ("MIRROR_C", ["MIRROR_C", "MIRROR_CENTER", "REARVIEW_MIRROR", "MIRROR_REARVIEW"]),
            ("MIRROR_R", ["MIRROR_R", "MIRROR_RIGHT", "MIRROR_PASSENGER"]),
            ("MIRROR_L", ["MIRROR_L", "MIRROR_LEFT", "MIRROR_DRIVER"]),
        ]

        found_mirrors = []
        for default_name, cands in mirror_slots:
            name_found = None
            for cand in cands:
                if cand.upper() in scene_names_upper:
                    name_found = scene_names_upper[cand.upper()]
                    break
            if name_found:
                found_mirrors.append(name_found)

        if not found_mirrors:
            self.report({'WARNING'}, "No mirror meshes (MIRROR_C, MIRROR_L, MIRROR_R) found in scene.")
            return {'CANCELLED'}

        lines = []
        for idx, m_name in enumerate(found_mirrors):
            lines.append(f"[MIRROR_{idx}]")
            lines.append(f"NAME={m_name}")
            lines.append("")

        try:
            with open(mirrors_ini, "w", encoding="utf-8") as f:
                f.write("\n".join(lines))
        except Exception as e:
            self.report({'ERROR'}, f"Failed to write {mirrors_ini}: {e}")
            return {'CANCELLED'}

        mirror_c_obj = context.scene.objects.get(found_mirrors[0]) if found_mirrors else None
        if mirror_c_obj and os.path.exists(car_ini):
            pos_ac = blender_to_ac_pos(mirror_c_obj.matrix_world.translation)
            try:
                cp = configparser.ConfigParser(inline_comment_prefixes=(';', '#'), strict=False)
                with open(car_ini, 'r', encoding='utf-8', errors='ignore') as f:
                    cp.read_file(f)
                offset_str = cp.get('BASIC', 'GRAPHICS_OFFSET', fallback='0,0,0')
                parts = [float(p.strip()) for p in offset_str.split(',')]
                if len(parts) >= 3:
                    pos_ac = mathutils.Vector((pos_ac.x, pos_ac.y - parts[1], pos_ac.z - parts[2]))
            except Exception:
                pass
            update_ini_text_file(car_ini, "GRAPHICS", {"MIRROR_POSITION": f"{pos_ac.x:.4f},{pos_ac.y:.4f},{pos_ac.z:.4f}"})

        msg = f"Synced {len(found_mirrors)} mirror(s) to data/mirrors.ini and car.ini!"
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class KN5_OT_SyncDamageIni(bpy.types.Operator):
    """Synchronizes deformable and detachable visual objects (bumpers, hood, trunk) to data/damage.ini."""
    bl_idname = "kn5.sync_damage_ini"
    bl_label = "Sync Damage (damage.ini)"
    bl_description = "Detects FRONT_BUMPER, MOTORHOOD, REAR_BUMPER, TRUNK and writes [VISUAL_OBJECT_*] entries in data/damage.ini"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        data_dir = find_car_data_dir(context)
        if not data_dir:
            self.report({'ERROR'}, "Could not locate the car 'data/' directory.")
            return {'CANCELLED'}

        damage_ini = os.path.join(data_dir, "damage.ini")
        scene_names_upper = {o.name.upper(): o.name for o in context.scene.objects if o.type == 'MESH'}

        damage_templates = [
            {
                "cands": ["FRONT_BUMPER", "BUMPER_F", "GEO_BUMPER_F"],
                "rot_axis": "-1,0,0", "rot_angle": "3", "mult_g": "0.1", "zone": "FRONT",
                "min_spd": "30", "full_spd": "100", "osc_axis": "-1,0,0", "osc_min": "1", "osc_max": "5", "allowed_g": "1,0.1,0.1"
            },
            {
                "cands": ["MOTORHOOD", "HOOD", "BONNET", "GEO_HOOD"],
                "rot_axis": "1,0,0", "rot_angle": "-1", "mult_g": "0.1", "zone": "FRONT",
                "min_spd": "30", "full_spd": "100", "osc_axis": "1,0,0", "osc_min": "0", "osc_max": "-2", "allowed_g": "1,0,0"
            },
            {
                "cands": ["REAR_BUMPER", "BUMPER_R", "GEO_BUMPER_R"],
                "rot_axis": "1,0,0", "rot_angle": "4", "mult_g": "0.4", "zone": "REAR",
                "min_spd": "30", "full_spd": "100", "osc_axis": "1,0,0", "osc_min": "1", "osc_max": "6", "allowed_g": "1,1,1"
            },
            {
                "cands": ["TRUNK", "BOOT", "TAILGATE"],
                "rot_axis": "-1,0,0", "rot_angle": "-2", "mult_g": "0.2", "zone": "REAR",
                "min_spd": "35", "full_spd": "100", "osc_axis": "-1,0,0", "osc_min": "1", "osc_max": "3", "allowed_g": "1,0.2,0.2"
            },
            {
                "cands": ["WING", "SPOILER"],
                "rot_axis": "1,0,0", "rot_angle": "5", "mult_g": "0.5", "zone": "REAR",
                "min_spd": "40", "full_spd": "120", "osc_axis": "1,0,0", "osc_min": "1", "osc_max": "4", "allowed_g": "1,1,1"
            },
        ]

        found_objects = []
        for tmpl in damage_templates:
            matched_name = None
            for c in tmpl["cands"]:
                if c.upper() in scene_names_upper:
                    matched_name = scene_names_upper[c.upper()]
                    break
            if matched_name:
                found_objects.append((matched_name, tmpl))

        if not found_objects:
            self.report({'WARNING'}, "No bumper, hood, trunk, or wing meshes found in scene.")
            return {'CANCELLED'}

        existing_lines = []
        if os.path.exists(damage_ini):
            with open(damage_ini, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if re.match(r'^\[VISUAL_OBJECT_\d+\]', line.strip(), re.IGNORECASE):
                        break
                    existing_lines.append(line)
        else:
            existing_lines = [
                "[SCRATCHES]\nMAX_SPEED=20\nMIN_SPEED=0\n\n",
                "[OSCILLATIONS]\nENABLED=1\n\n",
                "[DAMAGE]\nINITIAL_LEVEL=20\n\n",
            ]

        out_content = "".join(existing_lines).rstrip() + "\n\n"
        for idx, (name, tmpl) in enumerate(found_objects):
            out_content += (
                f"[VISUAL_OBJECT_{idx}]\n"
                f"NAME={name}\n"
                f"STATIC_ROTATION_AXIS={tmpl['rot_axis']}\n"
                f"STATIC_ROTATION_ANGLE={tmpl['rot_angle']}\n"
                f"MULT_G={tmpl['mult_g']}\n"
                f"DAMAGE_ZONE={tmpl['zone']}\n"
                f"MIN_SPEED={tmpl['min_spd']}\n"
                f"FULL_SPEED={tmpl['full_spd']}\n"
                f"OSCILLATION_AXIS={tmpl['osc_axis']}\n"
                f"OSCILLATION_MIN_ANGLE={tmpl['osc_min']}\n"
                f"OSCILLATION_MAX_ANGLE={tmpl['osc_max']}\n"
                f"ALLOWED_G={tmpl['allowed_g']}\n\n"
            )

        with open(damage_ini, "w", encoding="utf-8") as f:
            f.write(out_content)

        msg = f"Synced {len(found_objects)} visual damage parts to data/damage.ini!"
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class KN5_OT_SyncInstrumentsIni(bpy.types.Operator):
    """Synchronizes analog speedometer and tachometer needle meshes to data/analog_instruments.ini."""
    bl_idname = "kn5.sync_instruments_ini"
    bl_label = "Sync Gauges (analog_instruments.ini)"
    bl_description = "Detects SPEED_NEEDLE, RPM_NEEDLE, FUEL_NEEDLE, WATER_NEEDLE and writes data/analog_instruments.ini"
    bl_options = {'REGISTER', 'UNDO'}

    rpm_step: FloatProperty(name="RPM Step", default=0.033, description="Degrees rotation per RPM", precision=4)
    speed_step: FloatProperty(name="Speed Step", default=1.0, description="Degrees rotation per km/h", precision=3)

    def execute(self, context):
        data_dir = find_car_data_dir(context)
        if not data_dir:
            self.report({'ERROR'}, "Could not locate the car 'data/' directory.")
            return {'CANCELLED'}

        ini_path = os.path.join(data_dir, "analog_instruments.ini")
        scene_names_upper = {o.name.upper(): o.name for o in context.scene.objects}

        rpm_needle = None
        for cand in ["RPM_NEEDLE", "ARROW_RPM", "NEEDLE_RPM", "GEO_RPM_NEEDLE"]:
            if cand.upper() in scene_names_upper:
                rpm_needle = scene_names_upper[cand.upper()]
                break

        speed_needle = None
        for cand in ["SPEED_NEEDLE", "ARROW_SPEED", "NEEDLE_SPEED", "GEO_SPEED_NEEDLE"]:
            if cand.upper() in scene_names_upper:
                speed_needle = scene_names_upper[cand.upper()]
                break

        fuel_needle = None
        for cand in ["FUEL_NEEDLE", "ARROW_FUEL", "NEEDLE_FUEL"]:
            if cand.upper() in scene_names_upper:
                fuel_needle = scene_names_upper[cand.upper()]
                break

        water_needle = None
        for cand in ["WATER_NEEDLE", "ARROW_WATER", "NEEDLE_WATER", "ARROW_WTEMP"]:
            if cand.upper() in scene_names_upper:
                water_needle = scene_names_upper[cand.upper()]
                break

        if not any([rpm_needle, speed_needle, fuel_needle, water_needle]):
            self.report({'WARNING'}, "No needle objects (SPEED_NEEDLE, RPM_NEEDLE, etc.) found in scene.")
            return {'CANCELLED'}

        lines = ["; Generated by KN5 Studio", ""]
        if rpm_needle:
            lines.extend([
                "[RPM_INDICATOR]",
                f"OBJECT_NAME={rpm_needle}",
                "ZERO=0",
                f"STEP={self.rpm_step:.4f}",
                "MIN_VALUE=0",
                ""
            ])
        if speed_needle:
            lines.extend([
                "[SPEED_INDICATOR]",
                f"OBJECT_NAME={speed_needle}",
                "ZERO=0",
                f"STEP={self.speed_step:.3f}",
                ""
            ])
        if fuel_needle:
            lines.extend([
                "[FUEL_INDICATOR]",
                f"OBJECT_NAME={fuel_needle}",
                "ZERO=0",
                "STEP=2.1",
                ""
            ])
        if water_needle:
            lines.extend([
                "[WATER_TEMP]",
                f"OBJECT_NAME={water_needle}",
                "ZERO=-5",
                "STEP=1.0",
                "MIN_VALUE=50",
                "LUT=(50=-1|70=23|90=45|110=67|130=90)",
                ""
            ])

        with open(ini_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))

        self.report({'INFO'}, f"Synced gauges to data/analog_instruments.ini!")
        return {'FINISHED'}


class KN5_OT_CreateExhaustDummy(bpy.types.Operator):
    """Creates standard EXHAUST_0 dummy positioned at vehicle exhaust tip or rear bumper."""
    bl_idname = "kn5.create_exhaust_dummy"
    bl_label = "Add Exhaust Dummy (EXHAUST_0)"
    bl_description = "Creates an empty dummy named EXHAUST_0 positioned at exhaust pipe or rear bumper"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        existing = context.scene.objects.get("EXHAUST_0")
        if existing:
            self.report({'INFO'}, "EXHAUST_0 already exists in scene.")
            return {'FINISHED'}

        col = context.collection or context.scene.collection
        root = get_car_root(context)

        pos = mathutils.Vector((0.45, 1.95, 0.28))
        tube_obj = None
        for o in context.scene.objects:
            if o.type == 'MESH':
                up = o.name.upper()
                if "TUBE" in up or "EXHAUST" in up or "EGZOZ" in up:
                    tube_obj = o
                    break

        if tube_obj and tube_obj.bound_box:
            bb = [tube_obj.matrix_world @ mathutils.Vector(v) for v in tube_obj.bound_box]
            max_y = max(v.y for v in bb)
            avg_x = sum(v.x for v in bb) / len(bb)
            avg_z = sum(v.z for v in bb) / len(bb)
            pos = mathutils.Vector((avg_x, max_y, avg_z))
        else:
            rear_bumper = context.scene.objects.get("REAR_BUMPER")
            if rear_bumper and rear_bumper.bound_box:
                bb = [rear_bumper.matrix_world @ mathutils.Vector(v) for v in rear_bumper.bound_box]
                pos = mathutils.Vector((0.40, max(v.y for v in bb), min(v.z for v in bb) + 0.10))

        empty = bpy.data.objects.new("EXHAUST_0", None)
        empty.empty_display_type = 'SINGLE_ARROW'
        empty.empty_display_size = 0.3
        empty.rotation_euler = (math.radians(-90), 0, 0)
        empty.location = pos
        if root:
            empty.parent = root
        col.objects.link(empty)

        self.report({'INFO'}, f"Created EXHAUST_0 dummy at {tuple(round(v, 2) for v in pos)}.")
        return {'FINISHED'}


class KN5_OT_SyncExhaustFlamesCSP(bpy.types.Operator):
    """Synchronizes EXHAUST_0 dummy coordinates into extension/ext_config.ini [EXHAUST_FLAMES]."""
    bl_idname = "kn5.sync_exhaust_flames_csp"
    bl_label = "Sync CSP Exhaust Flames"
    bl_description = "Calculates EXHAUST_0 position and updates [EXHAUST_FLAMES] in extension/ext_config.ini"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        car_dir = find_car_directory(context)
        if not car_dir:
            self.report({'ERROR'}, "Could not locate the car directory.")
            return {'CANCELLED'}

        ex_obj = context.scene.objects.get("EXHAUST_0") or context.scene.objects.get("EXHAUST")
        if not ex_obj:
            self.report({'WARNING'}, "EXHAUST_0 dummy not found. Click 'Add Exhaust Dummy' first.")
            return {'CANCELLED'}

        ext_dir = os.path.join(car_dir, "extension")
        os.makedirs(ext_dir, exist_ok=True)
        ext_ini = os.path.join(ext_dir, "ext_config.ini")

        pos_ac = blender_to_ac_pos(ex_obj.matrix_world.translation)

        car_ini = os.path.join(car_dir, "data", "car.ini")
        if os.path.exists(car_ini):
            try:
                cp = configparser.ConfigParser(inline_comment_prefixes=(';', '#'), strict=False)
                with open(car_ini, 'r', encoding='utf-8', errors='ignore') as f:
                    cp.read_file(f)
                offset_str = cp.get('BASIC', 'GRAPHICS_OFFSET', fallback='0,0,0')
                parts = [float(p.strip()) for p in offset_str.split(',')]
                if len(parts) >= 3:
                    pos_ac = mathutils.Vector((pos_ac.x, pos_ac.y - parts[1], pos_ac.z - parts[2]))
            except Exception:
                pass

        updates = {
            "EXHAUST_FLAMES": {
                "POSITION": f"{pos_ac.x:.4f}, {pos_ac.y:.4f}, {pos_ac.z:.4f}",
                "DIRECTION": "0.0, 0.0, -1.0",
                "DAMAGE_ZONE": "REAR",
                "DISCHARGE_DELAY": "0.1",
                "FLAME_CHANCE": "0.7",
            }
        }
        update_ini_file_values(ext_ini, updates, create_missing_sections=True)

        self.report({'INFO'}, f"Updated [EXHAUST_FLAMES] in extension/ext_config.ini ({pos_ac.x:.3f}, {pos_ac.y:.3f}, {pos_ac.z:.3f})!")
        return {'FINISHED'}



# ---------------------------------------------------------------------------
# Comprehensive INI Synchronization & CSP Procedural Wiper Solver
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Car Physics <-> Graphics Offset Mathematics & Dead Reference Purger
# ---------------------------------------------------------------------------

def get_car_graphics_offset(car_dir: str) -> mathutils.Vector:
    """Reads GRAPHICS_OFFSET (Vector3 in AC coordinates: X, Y, Z) from car.ini [BASIC] or [GRAPHICS]."""
    if not car_dir:
        return mathutils.Vector((0.0, 0.0, 0.0))
    car_ini = os.path.join(car_dir, "data", "car.ini") if os.path.isdir(os.path.join(car_dir, "data")) else os.path.join(car_dir, "car.ini")
    if os.path.exists(car_ini):
        try:
            import configparser
            cp = configparser.ConfigParser(strict=False, inline_comment_prefixes=(';', '#'))
            cp.read(car_ini, encoding='utf-8')
            for sec in ('BASIC', 'GRAPHICS'):
                if sec in cp and 'GRAPHICS_OFFSET' in cp[sec]:
                    parts = [float(p.strip()) for p in cp[sec]['GRAPHICS_OFFSET'].split(',')[:3]]
                    if len(parts) == 3:
                        return mathutils.Vector(parts)
        except Exception:
            pass
    return mathutils.Vector((0.0, 0.0, 0.0))


def ac_physics_to_blender_pos(pos_ac_phys: mathutils.Vector, offset_ac: mathutils.Vector) -> mathutils.Vector:
    """
    Converts Assetto Corsa physics coordinates into Blender 3D world coordinates.
    Formula: Graph_AC = Phys_AC - Graphics_Offset
             Blender = (Graph_AC.x, -Graph_AC.z, Graph_AC.y)
    """
    graph_x = pos_ac_phys.x - offset_ac.x
    graph_y = pos_ac_phys.y - offset_ac.y
    graph_z = pos_ac_phys.z - offset_ac.z
    return mathutils.Vector((graph_x, -graph_z, graph_y))


def blender_to_ac_physics_pos(blender_pos: mathutils.Vector, offset_ac: mathutils.Vector) -> mathutils.Vector:
    """
    Converts Blender 3D world coordinates into Assetto Corsa physics coordinates.
    Formula: Graph_AC = (blender.x, blender.z, -blender.y)
             Phys_AC = Graph_AC + Graphics_Offset
    """
    graph_x = blender_pos.x
    graph_y = blender_pos.z
    graph_z = -blender_pos.y
    return mathutils.Vector((graph_x + offset_ac.x, graph_y + offset_ac.y, graph_z + offset_ac.z))


def purge_dead_ini_references(car_dir: str, context) -> int:
    """
    Scans data/lights.ini, data/brakes.ini, and extension/ext_config.ini.
    Removes sections referencing meshes that have been deleted from the Blender scene.
    Returns the total number of dead sections purged.
    """
    if not car_dir or not os.path.isdir(car_dir):
        return 0

    scene_meshes = {o.name.lower() for o in context.scene.objects if o.type == 'MESH'}
    scene_all = {o.name.lower() for o in context.scene.objects}
    # Also collect materials for CSP checks
    scene_mats = {m.name.lower() for m in bpy.data.materials}
    valid_targets = scene_meshes | scene_mats

    purged_total = 0
    data_dir = os.path.join(car_dir, "data")

    # 1. Purge data/lights.ini
    lights_ini = os.path.join(data_dir, "lights.ini")
    if os.path.exists(lights_ini):
        try:
            with open(lights_ini, 'r', encoding='utf-8', errors='ignore') as f:
                lines = f.readlines()

            sections = []
            curr_sec = None
            curr_lines = []
            for line in lines:
                m = re.match(r'^\[([^\]]+)\]', line.strip())
                if m:
                    if curr_sec is not None:
                        sections.append((curr_sec, curr_lines))
                    curr_sec = m.group(1).strip()
                    curr_lines = [line]
                else:
                    if curr_sec is None:
                        sections.append(("_HEADER_", [line]))
                    else:
                        curr_lines.append(line)
            if curr_sec is not None:
                sections.append((curr_sec, curr_lines))

            # Filter valid sections
            kept_sections = []
            light_idx = 0
            brake_idx = 0
            for sec_name, s_lines in sections:
                if sec_name == "_HEADER_":
                    kept_sections.append((sec_name, s_lines))
                    continue

                # Check NAME = ...
                sec_mesh_name = None
                for sl in s_lines:
                    km = re.match(r'^NAME\s*=\s*([^;\r\n]+)', sl.strip())

                    if km:
                        sec_mesh_name = km.group(1).strip()
                        break

                if sec_mesh_name and sec_mesh_name.lower() not in scene_meshes:
                    print(f"[KN5 Studio Purge] Removing dead lights.ini section [{sec_name}] referencing deleted mesh '{sec_mesh_name}'")
                    purged_total += 1
                    continue

                # Renumber LIGHT_X and BRAKE_X
                if sec_name.upper().startswith("LIGHT_"):
                    new_sec_name = f"LIGHT_{light_idx}"
                    s_lines[0] = f"[{new_sec_name}]\n"
                    light_idx += 1
                elif sec_name.upper().startswith("BRAKE_"):
                    new_sec_name = f"BRAKE_{brake_idx}"
                    s_lines[0] = f"[{new_sec_name}]\n"
                    brake_idx += 1

                kept_sections.append((sec_name, s_lines))

            with open(lights_ini, 'w', encoding='utf-8') as f:
                for _, s_lines in kept_sections:
                    f.writelines(s_lines)

        except Exception as e:
            print(f"[KN5 Studio Purge] Note on lights.ini: {e}")

    # 2. Purge dead references in extension/ext_config.ini
    ext_ini = os.path.join(car_dir, "extension", "ext_config.ini")
    if os.path.exists(ext_ini):
        try:
            with open(ext_ini, 'r', encoding='utf-8', errors='ignore') as f:
                lines = f.readlines()

            sections = []
            curr_sec = None
            curr_lines = []
            for line in lines:
                m = re.match(r'^\[([^\]]+)\]', line.strip())
                if m:
                    if curr_sec is not None:
                        sections.append((curr_sec, curr_lines))
                    curr_sec = m.group(1).strip()
                    curr_lines = [line]
                else:
                    if curr_sec is None:
                        sections.append(("_HEADER_", [line]))
                    else:
                        curr_lines.append(line)
            if curr_sec is not None:
                sections.append((curr_sec, curr_lines))

            kept_sections = []
            for sec_name, s_lines in sections:
                if sec_name == "_HEADER_":
                    kept_sections.append((sec_name, s_lines))
                    continue

                # Look for NAME = ... or MESHES = ... or OBJECT_NAME = ... and clean comma-separated lists
                cleaned_slines = []
                sec_has_live_target = True
                for sl in s_lines:
                    handled = False
                    for k in ("NAME", "MESHES", "OBJECT_NAME", "BIND_TO"):
                        km = re.match(rf'^{k}\s*=\s*([^;\r\n]+)', sl.strip())
                        if km:
                            raw_vals = [v.strip() for v in km.group(1).split(',') if v.strip()]
                            surviving = [v for v in raw_vals if v.lower() in valid_targets or v.lower().startswith("cockpit") or v.lower().startswith("dummy")]
                            if not surviving:
                                sec_has_live_target = False
                            elif len(surviving) != len(raw_vals):
                                comment = (" ;" + sl.split(";", 1)[1].rstrip()) if ";" in sl else ""
                                cleaned_slines.append(f"{k} = {', '.join(surviving)}{comment}\n")
                                handled = True
                                purged_total += 1
                                print(f"[KN5 Studio Purge] Cleaned deleted refs from [{sec_name}] {k}: {set(raw_vals) - set(surviving)}")
                            break
                    if not handled:
                        cleaned_slines.append(sl)

                if not sec_has_live_target:
                    print(f"[KN5 Studio Purge] Removing dead ext_config.ini section [{sec_name}]")
                    purged_total += 1
                    continue
                s_lines = cleaned_slines

                kept_sections.append((sec_name, s_lines))

            with open(ext_ini, 'w', encoding='utf-8') as f:
                for _, s_lines in kept_sections:
                    f.writelines(s_lines)

        except Exception as e:
            print(f"[KN5 Studio Purge] Note on ext_config.ini: {e}")

    return purged_total


class KN5_OT_PurgeDeadReferences(bpy.types.Operator):
    """Purges references to deleted meshes from data/lights.ini, brakes.ini and ext_config.ini."""
    bl_idname = "kn5.purge_dead_references"
    bl_label = "Purge Dead INI References"
    bl_description = "Cleans up lights.ini, brakes.ini and ext_config.ini by removing sections referencing deleted meshes"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        car_dir = find_car_directory(context)
        if not car_dir:
            self.report({'ERROR'}, "Could not locate active car directory.")
            return {'CANCELLED'}
        purged = purge_dead_ini_references(car_dir, context)
        msg = f"Purged {purged} dead section(s) from INI files."
        print(f"[KN5 Studio] {msg}")
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class KN5_OT_OpenCarProject(bpy.types.Operator, ImportHelper):
    """Opens a car .blend file and automatically aligns wheels, steer, driver, wipers, and standard 5 cameras from INI data."""
    bl_idname = "kn5.open_car_project"
    bl_label = "Open Car Project (.blend)"
    bl_description = "Opens car .blend file and synchronizes all wheels, suspension, cameras, wipers, and steering from INI files"
    bl_options = {'REGISTER'}

    filename_ext = ".blend"
    filter_glob: StringProperty(default="*.blend", options={'HIDDEN'})

    def execute(self, context):
        filepath = self.filepath
        if not os.path.exists(filepath):
            self.report({'ERROR'}, f"File not found: {filepath}")
            return {'CANCELLED'}

        # Open the blend file
        bpy.ops.wm.open_mainfile(filepath=filepath)
        
        # Deep synchronization
        def run_open_sync():
            try:
                bpy.ops.kn5.sync_all_inis_from_disk()
            except Exception as ex:
                print(f"[KN5 Studio] Open sync note: {ex}")
            return None
        bpy.app.timers.register(run_open_sync, first_interval=0.1)

        self.report({'INFO'}, f"Car project opened: {os.path.basename(filepath)}")
        return {'FINISHED'}


class KN5_OT_ExportAllCarProject(bpy.types.Operator):
    """One-click master exporter: purges dead INI refs, updates cameras, syncs wipers, exports KN5 and syncs to Steam."""
    bl_idname = "kn5.export_all_car_project"
    bl_label = "Export All (KN5 + INIs)"
    bl_description = "Purges dead INI refs, updates 5 cameras, procedural wipers, exports .kn5 and syncs to Steam"
    bl_options = {'REGISTER'}

    def execute(self, context):
        car_dir = find_car_directory(context)
        if not car_dir:
            self.report({'ERROR'}, "Could not locate active car directory.")
            return {'CANCELLED'}

        # 1. Purge dead references from lights.ini and ext_config.ini
        purged = purge_dead_ini_references(car_dir, context)

        # 2. Sync procedural wipers
        try:
            bpy.ops.kn5.sync_wipers_csp()
        except Exception as e:
            print(f"[KN5 Studio] Wiper sync note: {e}")

        # 3. Export all INIs (5 standard cameras with GRAPHICS_OFFSET compensation)
        try:
            bpy.ops.kn5.export_all_inis_to_disk()
        except Exception as e:
            print(f"[KN5 Studio] INI export note: {e}")

        # 3b. Sync aerodynamic wings if present in scene
        try:
            if bpy.data.collections.get("AERO_WINGS") or any(o.name.startswith("AERO_WING_") for o in context.scene.objects):
                bpy.ops.kn5.export_aero_wings_to_ini()
        except Exception as e:
            print(f"[KN5 Studio] Aero wings export note: {e}")

        # 4. Save blend file so camera & wiper changes persist
        try:
            bpy.ops.wm.save_mainfile()
        except Exception as e:
            print(f"[KN5 Studio] Save blend note: {e}")

        # 5. Export KN5 model (keep sync_skins=False so custom skin paints are never overwritten)
        car_name = os.path.basename(car_dir)
        kn5_path = os.path.join(car_dir, f"{car_name}.kn5")
        res_kn5 = bpy.ops.export_scene.kn5(filepath=kn5_path, sync_skins=False)

        # 6. Sync to Steam content folder
        try:
            bpy.ops.kn5.sync_to_steam_content()
        except Exception as e:
            print(f"[KN5 Studio] Steam sync note: {e}")

        msg = f"Master Export Completed: Cleaned {purged} dead refs, updated 5 cameras & wipers, compiled {car_name}.kn5 and synced to Steam!"
        print(f"[KN5 Studio] {msg}")
        self.report({'INFO'}, msg)
        return {'FINISHED'}



class KN5_OT_SyncAllInisFromDisk(bpy.types.Operator):
    """Automatically synchronizes standard 5 camera objects, viewpoints, and wiper helper empties in Blender with GRAPHICS_OFFSET compensation."""
    bl_idname = "kn5.sync_all_inis_from_disk"
    bl_label = "Sync All INIs to Scene"
    bl_description = "Reads car.ini, dash_cam.ini and ext_config.ini, compensates GRAPHICS_OFFSET, and synchronizes 5 standard cameras & wipers"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        data_dir = find_car_data_dir(context)
        car_dir = find_car_directory(context)
        if not data_dir:
            self.report({'WARNING'}, "Could not locate the car data/ directory.")
            return {'CANCELLED'}

        car_ini_path = os.path.join(data_dir, "car.ini")
        dash_ini_path = os.path.join(data_dir, "dash_cam.ini")
        ext_ini_path = os.path.join(car_dir, "extension", "ext_config.ini") if car_dir else ""
        offset_ac = get_car_graphics_offset(car_dir)

        col_name = "AC_CAMERAS"
        cam_col = bpy.data.collections.get(col_name)
        if not cam_col:
            cam_col = bpy.data.collections.new(col_name)
            context.scene.collection.children.link(cam_col)

        # Clean any redundant AC_CAMERA_* (TV/Replay) cameras so user only sees the 5 standard cameras
        for o in list(context.scene.objects):
            if o.name.startswith("AC_CAMERA_"):
                bpy.data.objects.remove(o, do_unlink=True)

        imported_count = 0

        # Measured geometry baseline for bounds validation and calibrated focal lengths
        geo_baseline = compute_car_camera_geometry(context)
        roof_z = geo_baseline["_bounds"]["roof_z"]
        min_z = geo_baseline["_bounds"]["min_z"]
        max_y = geo_baseline["_bounds"]["max_y"]
        min_y = geo_baseline["_bounds"]["min_y"]

        def get_or_create_cam(name):
            obj = bpy.data.objects.get(name)
            if not obj:
                c_data = bpy.data.cameras.new(name)
                obj = bpy.data.objects.new(name, c_data)
                cam_col.objects.link(obj)
            return obj

        # 1. Parse car.ini [GRAPHICS] with GRAPHICS_OFFSET compensation & sanity bounds
        if os.path.exists(car_ini_path):
            cp = configparser.ConfigParser(strict=False, inline_comment_prefixes=(';', '#'))
            cp.optionxform = str
            try:
                cp.read(car_ini_path, encoding='utf-8')
                if 'GRAPHICS' in cp:
                    g = cp['GRAPHICS']
                    
                    # Cockpit / Driver Eyes (35.0 mm calibrated)
                    if 'DRIVEREYES' in g:
                        raw_pos = [float(v.strip()) for v in g['DRIVEREYES'].split(',')[:3]]
                        pitch_val = float(g.get('ON_BOARD_PITCH_ANGLE', '-2.5'))
                        pos_ac = mathutils.Vector(raw_pos)
                        blender_pos = ac_to_blender_pos(pos_ac)

                        # Sanity guard: prevent camera floating in the clouds from corrupted donor car INIs
                        if blender_pos.z > roof_z + 0.10 or blender_pos.z < min_z + 0.30 or abs(blender_pos.y) > max(abs(min_y), abs(max_y)) + 3.0:
                            print(f"[KN5 Studio] DRIVEREYES from car.ini (Z={blender_pos.z:.2f}m) floats outside cabin roof ({roof_z:.2f}m). Using calibrated geometric position.")
                            blender_pos = geo_baseline["AC_CAM_DRIVEREYES"]["pos"]

                        cam_obj = get_or_create_cam("AC_CAM_DRIVEREYES")
                        configure_camera_optics(cam_obj, {
                            "pos": blender_pos,
                            "lens": 35.0,
                            "pitch": pitch_val if (-25.0 <= pitch_val <= 15.0) else -2.5,
                            "clip_start": 0.05,
                            "clip_end": 2000.0,
                        })
                        
                        driver_eyes_dummy = context.scene.objects.get("DRIVER_EYES")
                        if driver_eyes_dummy and driver_eyes_dummy != cam_obj:
                            driver_eyes_dummy.matrix_world.translation = blender_pos.copy()
                        imported_count += 1

                    # Bonnet (31.0 mm calibrated, chassis space in INI)
                    if 'BONNET_CAMERA_POS' in g:
                        raw_pos = [float(v.strip()) for v in g['BONNET_CAMERA_POS'].split(',')[:3]]
                        pitch_val = float(g.get('BONNET_CAMERA_PITCH', '0.0'))
                        pos_ac = mathutils.Vector(raw_pos)
                        blender_pos = ac_to_blender_pos(pos_ac - offset_ac)

                        if blender_pos.z > roof_z + 0.05 or blender_pos.z < min_z + 0.30:
                            print(f"[KN5 Studio] BONNET_CAMERA_POS from car.ini (Z={blender_pos.z:.2f}m) floats above roof. Using calibrated geometric position.")
                            blender_pos = geo_baseline["AC_CAM_BONNET"]["pos"]

                        cam_obj = get_or_create_cam("AC_CAM_BONNET")
                        configure_camera_optics(cam_obj, {
                            "pos": blender_pos,
                            "lens": 31.0,
                            "pitch": pitch_val if (-25.0 <= pitch_val <= 15.0) else 0.0,
                            "clip_start": 0.10,
                            "clip_end": 2000.0,
                        })
                        imported_count += 1

                    # Bumper (26.0 mm calibrated, direct ground height Y + offset_z)
                    if 'BUMPER_CAMERA_POS' in g:
                        raw_pos = [float(v.strip()) for v in g['BUMPER_CAMERA_POS'].split(',')[:3]]
                        pitch_val = float(g.get('BUMPER_CAMERA_PITCH', '0.0'))
                        pos_ac = mathutils.Vector(raw_pos)
                        pos_ac_vis = mathutils.Vector((pos_ac.x, pos_ac.y, pos_ac.z - offset_ac.z))
                        blender_pos = ac_to_blender_pos(pos_ac_vis)

                        if blender_pos.z > min_z + 0.85 or blender_pos.z < min_z - 0.15:
                            print(f"[KN5 Studio] BUMPER_CAMERA_POS from car.ini (Z={blender_pos.z:.2f}m) outside bumper zone. Using calibrated geometric position.")
                            blender_pos = geo_baseline["AC_CAM_BUMPER"]["pos"]

                        cam_obj = get_or_create_cam("AC_CAM_BUMPER")
                        configure_camera_optics(cam_obj, {
                            "pos": blender_pos,
                            "lens": 26.0,
                            "pitch": pitch_val if (-25.0 <= pitch_val <= 15.0) else 0.0,
                            "clip_start": 0.05,
                            "clip_end": 2000.0,
                        })
                        imported_count += 1

                    # Chase (42.0 mm calibrated)
                    pitch_chase = float(g.get('CHASE_CAMERA_PITCH', '-8.0'))
                    cam_chase = get_or_create_cam("AC_CAM_CHASE")
                    configure_camera_optics(cam_chase, {
                        "pos": geo_baseline["AC_CAM_CHASE"]["pos"],
                        "lens": 42.0,
                        "pitch": pitch_chase if (-25.0 <= pitch_chase <= 15.0) else -8.0,
                        "clip_start": 0.20,
                        "clip_end": 2000.0,
                    })
                    imported_count += 1

                    # Mirror
                    if 'MIRROR_POSITION' in g:
                        raw_pos = [float(v.strip()) for v in g['MIRROR_POSITION'].split(',')[:3]]
                        pos_ac = mathutils.Vector(raw_pos)
                        mirror_obj = context.scene.objects.get("MIRROR_C") or context.scene.objects.get("AC_MIRROR_C")
                        if mirror_obj:
                            mirror_obj.matrix_world.translation = ac_to_blender_pos(pos_ac)
                            imported_count += 1
            except Exception as e:
                print(f"[KN5 Studio] Sync car.ini warning: {e}")

        # 2. Parse dash_cam.ini (31.0 mm calibrated) with GRAPHICS_OFFSET compensation & sanity bounds
        if os.path.exists(dash_ini_path):
            cp_dash = configparser.ConfigParser(strict=False, inline_comment_prefixes=(';', '#'))
            cp_dash.optionxform = str
            try:
                cp_dash.read(dash_ini_path, encoding='utf-8')
                if 'DASH_CAM' in cp_dash:
                    dc = cp_dash['DASH_CAM']
                    if 'POS' in dc:
                        raw_pos = [float(v.strip()) for v in dc['POS'].split(',')[:3]]
                        pitch_val = float(dc.get('PITCH', '-2.0'))
                        pos_ac = mathutils.Vector(raw_pos)
                        blender_pos = ac_to_blender_pos(pos_ac)

                        if blender_pos.z > roof_z + 0.05 or blender_pos.z < min_z + 0.35:
                            print(f"[KN5 Studio] DASH_CAM POS from dash_cam.ini (Z={blender_pos.z:.2f}m) floats outside cabin. Using calibrated geometric position.")
                            blender_pos = geo_baseline["AC_CAM_DASH"]["pos"]

                        cam_obj = get_or_create_cam("AC_CAM_DASH")
                        configure_camera_optics(cam_obj, {
                            "pos": blender_pos,
                            "lens": 31.0,
                            "pitch": pitch_val if (-25.0 <= pitch_val <= 15.0) else -2.0,
                            "clip_start": 0.05,
                            "clip_end": 2000.0,
                        })
                        imported_count += 1
            except Exception as e:
                print(f"[KN5 Studio] Sync dash_cam.ini warning: {e}")

        # 3. Parse ext_config.ini for Wiper Pivots & Axes
        if ext_ini_path and os.path.exists(ext_ini_path):
            cp_ext = configparser.ConfigParser(strict=False, inline_comment_prefixes=(';', '#'))
            cp_ext.optionxform = str
            try:
                cp_ext.read(ext_ini_path, encoding='utf-8')
                wiper_col = bpy.data.collections.get("AC_WIPER_HELPERS")
                if not wiper_col:
                    wiper_col = bpy.data.collections.new("AC_WIPER_HELPERS")
                    context.scene.collection.children.link(wiper_col)

                for sec in cp_ext.sections():
                    if sec.upper().startswith("ANIMATED_WIPER_"):
                        w_sec = cp_ext[sec]
                        obj_name = w_sec.get('OBJECT_NAME', '')
                        pivot_str = w_sec.get('PIVOT', '')
                        axis_str = w_sec.get('AXIS', '')
                        if pivot_str:
                            p_floats = [float(v.strip()) for v in pivot_str.split(',')[:3]]
                            pos_ac = mathutils.Vector(p_floats)
                            world_p = ac_to_blender_pos(pos_ac)

                            h_name = f"AC_WIPER_AXIS_{obj_name or sec}"
                            h_obj = bpy.data.objects.get(h_name)
                            if not h_obj:
                                h_obj = bpy.data.objects.new(h_name, None)
                                h_obj.empty_display_type = 'SINGLE_ARROW'
                                h_obj.empty_display_size = 0.25
                                wiper_col.objects.link(h_obj)
                            h_obj.matrix_world.translation = world_p

                            if axis_str:
                                a_floats = [float(v.strip()) for v in axis_str.split(',')[:3]]
                                axis_ac = mathutils.Vector(a_floats).normalized()
                                world_dir = mathutils.Vector((axis_ac.x, -axis_ac.z, axis_ac.y)).normalized()
                                rot_quat = mathutils.Vector((0, 0, 1)).rotation_difference(world_dir)
                                h_obj.rotation_euler = rot_quat.to_euler()
                            imported_count += 1
            except Exception as e:
                print(f"[KN5 Studio] Sync ext_config.ini wipers warning: {e}")

        context.view_layer.update()
        msg = f"Synced 5 standard vehicle cameras & wiper helpers (GRAPHICS_OFFSET compensated)!"
        print(f"[KN5 Studio] {msg}")
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class KN5_OT_ExportAllInisToDisk(bpy.types.Operator):
    """Surgically exports updated standard 5 camera viewpoints, positions, angles and wiper parameters to INI files."""
    bl_idname = "kn5.export_all_inis_to_disk"
    bl_label = "Export All INIs to Disk"
    bl_description = "Surgically updates car.ini, dash_cam.ini and ext_config.ini from Blender coordinates with GRAPHICS_OFFSET compensation"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        data_dir = find_car_data_dir(context)
        car_dir = find_car_directory(context)
        if not data_dir:
            self.report({'ERROR'}, "Could not locate the car data/ directory.")
            return {'CANCELLED'}

        car_ini_path = os.path.join(data_dir, "car.ini")
        dash_ini_path = os.path.join(data_dir, "dash_cam.ini")
        offset_ac = get_car_graphics_offset(car_dir)

        updated_count = 0
        car_updates = {}

        # 1. Driver Eyes (in 3D graphic mesh space)
        obj_driver = context.scene.objects.get("AC_CAM_DRIVEREYES") or context.scene.objects.get("AC_CAM_COCKPIT") or context.scene.objects.get("DRIVER_EYES")
        if obj_driver:
            pos_ac = blender_to_ac_pos(obj_driver.matrix_world.translation)
            pitch_deg = get_ac_pitch_from_obj(obj_driver)
            car_updates["DRIVEREYES"] = f"{pos_ac.x:.4f},{pos_ac.y:.4f},{pos_ac.z:.4f}"
            car_updates["ON_BOARD_PITCH_ANGLE"] = f"{pitch_deg:.1f}"
            d_dummy = context.scene.objects.get("DRIVER_EYES")
            if d_dummy and d_dummy != obj_driver:
                d_dummy.matrix_world.translation = obj_driver.matrix_world.translation.copy()

        # 2. Bonnet (chassis space)
        obj_bonnet = context.scene.objects.get("AC_CAM_BONNET")
        if obj_bonnet:
            pos_ac = blender_to_ac_pos(obj_bonnet.matrix_world.translation) + offset_ac
            pitch_deg = get_ac_pitch_from_obj(obj_bonnet)
            car_updates["BONNET_CAMERA_POS"] = f"{pos_ac.x:.6f},{pos_ac.y:.6f},{pos_ac.z:.6f}"
            car_updates["BONNET_CAMERA_PITCH"] = f"{pitch_deg:.1f}"

        # 3. Bumper (chassis space)
        obj_bumper = context.scene.objects.get("AC_CAM_BUMPER")
        if obj_bumper:
            pos_ac = blender_to_ac_pos(obj_bumper.matrix_world.translation) + offset_ac
            pitch_deg = get_ac_pitch_from_obj(obj_bumper)
            car_updates["BUMPER_CAMERA_POS"] = f"{pos_ac.x:.6f},{pos_ac.y:.6f},{pos_ac.z:.6f}"
            car_updates["BUMPER_CAMERA_PITCH"] = f"{pitch_deg:.1f}"

        # 4. Chase
        obj_chase = context.scene.objects.get("AC_CAM_CHASE")
        if obj_chase:
            pitch_deg = get_ac_pitch_from_obj(obj_chase)
            car_updates["CHASE_CAMERA_PITCH"] = f"{pitch_deg:.1f}"

        # 5. Mirror
        obj_mirror = context.scene.objects.get("MIRROR_C") or context.scene.objects.get("AC_MIRROR_C")
        if obj_mirror:
            pos_ac = blender_to_ac_pos(obj_mirror.matrix_world.translation)
            car_updates["MIRROR_POSITION"] = f"{pos_ac.x:.4f},{pos_ac.y:.4f},{pos_ac.z:.4f}"

        if car_updates and os.path.exists(car_ini_path):
            update_ini_file_values(car_ini_path, {"GRAPHICS": car_updates}, create_missing_sections=False)
            updated_count += len(car_updates)

        # 6. Dash Cam
        obj_dash = context.scene.objects.get("AC_CAM_DASH")
        if obj_dash:
            pos_ac = blender_to_ac_pos(obj_dash.matrix_world.translation)
            pitch_deg = get_ac_pitch_from_obj(obj_dash)
            fov_deg = math.degrees(obj_dash.data.angle) if obj_dash.type == 'CAMERA' else 60.0
            dash_updates = {
                "DASH_CAM": {
                    "POS": f"{pos_ac.x:.6f},{pos_ac.y:.6f},{pos_ac.z:.6f}",
                    "PITCH": f"{pitch_deg:.1f}",
                    "FOV": f"{fov_deg:.1f}"
                }
            }
            update_ini_file_values(dash_ini_path, dash_updates, create_missing_sections=True)
            updated_count += 1

        msg = f"Exported standard 5 cameras surgically into car.ini & dash_cam.ini (in 3D graphic mesh space)!"
        print(f"[KN5 Studio] {msg}")
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class KN5_OT_SyncWipersCSP(bpy.types.Operator):
    """Calculates wiper pivots and glass normal spindle axes, then writes procedural wipers to extension/ext_config.ini."""
    bl_idname = "kn5.sync_wipers_csp"
    bl_label = "Smart Wiper Solver (CSP)"
    bl_description = "Calculates exact wiper pivots, surface normal spindle axes from windscreen mesh, and configures CSP procedural wipers"
    bl_options = {'REGISTER', 'UNDO'}

    sweep_angle: bpy.props.FloatProperty(name="Sweep Angle", default=85.0, min=30.0, max=140.0)
    sweep_speed: bpy.props.FloatProperty(name="Speed Multiplier", default=4.0, min=1.0, max=10.0)

    def execute(self, context):
        car_dir = find_car_directory(context)
        if not car_dir:
            self.report({'ERROR'}, "Could not locate the car directory.")
            return {'CANCELLED'}

        ext_dir = os.path.join(car_dir, "extension")
        os.makedirs(ext_dir, exist_ok=True)
        ext_ini = os.path.join(ext_dir, "ext_config.ini")

        # 1. Discover Wiper Meshes
        wipers = {}
        for o in context.scene.objects:
            if o.type == 'MESH':
                up = o.name.upper()
                if "WIPER" in up:
                    if "_L" in up or "LEFT" in up:
                        wipers["L"] = o
                    elif "_R" in up or "RIGHT" in up:
                        wipers["R"] = o
                    elif "WIPER_0" in up:
                        wipers["0"] = o
                    elif "WIPER_1" in up:
                        wipers["1"] = o

        if not wipers:
            for o in context.scene.objects:
                if "WIPER" in o.name.upper() and o.type == 'MESH':
                    wipers[o.name] = o

        if not wipers:
            self.report({'WARNING'}, "No wiper meshes found (e.g. WIPER_L, WIPER_R).")
            return {'CANCELLED'}

        # 2. Find Windshield Mesh
        glass_obj = None
        for cand in ["Windshield", "WindSchield_Line", "EXT_GLASS", "GEO_WINDSCREEN", "windscreen", "glass_front"]:
            for o in context.scene.objects:
                if o.name.lower() == cand.lower() and o.type == 'MESH':
                    glass_obj = o
                    break
            if glass_obj:
                break

        if not glass_obj:
            for o in context.scene.objects:
                if o.type == 'MESH' and ("WIND" in o.name.upper() or "GLASS" in o.name.upper()):
                    glass_obj = o
                    break

        glass_name = glass_obj.name if glass_obj else "EXT_GLASS"

        # 3. Collection for helper empties
        col_name = "AC_WIPER_HELPERS"
        col = bpy.data.collections.get(col_name)
        if not col:
            col = bpy.data.collections.new(col_name)
            context.scene.collection.children.link(col)

        updates = {
            "BASIC": {
                "DISABLE_WIPER_KSANIM": "1"
            }
        }

        wiper_items = list(wipers.items())
        wiper_items.sort(key=lambda x: 0 if x[0] in ('L', '0') else 1)

        for idx, (side_tag, w_obj) in enumerate(wiper_items):
            sec_name = f"ANIMATED_WIPER_{idx}"
            world_p = w_obj.matrix_world.translation.copy()
            pos_ac = blender_to_ac_pos(world_p)

            # Windshield normal calculation
            axis_ac = mathutils.Vector((-0.070, -0.860, -0.510))
            if glass_obj and glass_obj.type == 'MESH':
                try:
                    local_p = glass_obj.matrix_world.inverted() @ world_p
                    hit, closest_loc, normal_loc, face_idx = glass_obj.closest_point_on_mesh(local_p)
                    if hit:
                        world_norm = (glass_obj.matrix_world.to_3x3() @ normal_loc).normalized()
                        norm_ac = mathutils.Vector((world_norm.x, world_norm.z, -world_norm.y)).normalized()
                        axis_ac = -norm_ac
                except Exception as ex:
                    print(f"Normal calculation note for {w_obj.name}: {ex}")

            # Visual visualizer empty in Blender
            axis_obj_name = f"AC_WIPER_AXIS_{w_obj.name}"
            axis_empty = bpy.data.objects.get(axis_obj_name)
            if not axis_empty:
                axis_empty = bpy.data.objects.new(axis_obj_name, None)
                axis_empty.empty_display_type = 'SINGLE_ARROW'
                axis_empty.empty_display_size = 0.25
                col.objects.link(axis_empty)

            axis_empty.matrix_world.translation = world_p
            world_dir = mathutils.Vector((axis_ac.x, -axis_ac.z, axis_ac.y)).normalized()
            rot_quat = mathutils.Vector((0, 0, 1)).rotation_difference(world_dir)
            axis_empty.rotation_euler = rot_quat.to_euler()

            updates[sec_name] = {
                "OBJECT_NAME": w_obj.name,
                "AXIS": f"{axis_ac.x:.4f}, {axis_ac.y:.4f}, {axis_ac.z:.4f}",
                "AXIS_OFFSET": "0.00",
                "PIVOT": f"{pos_ac.x:.4f}, {pos_ac.y:.4f}, {pos_ac.z:.4f}",
                "SPEED": f"{self.sweep_speed:.1f}",
                "ANGLE": f"{self.sweep_angle:.1f}",
                "OFFSET": "0.0"
            }

        wiper_names = [w.name for _, w in wiper_items]
        updates["WIPERS_TRACE_0"] = {
            "SURFACE": glass_name,
            "WIPERS": ", ".join(wiper_names)
        }

        update_ini_file_values(ext_ini, updates, create_missing_sections=True)

        # 4. Quarantine donor car_wiper.ksanim if present to prevent frozen wiper pose
        anim_file = os.path.join(car_dir, "animations", "car_wiper.ksanim")
        if os.path.exists(anim_file):
            backup_dir = os.path.join(car_dir, "animations", "_backup")
            os.makedirs(backup_dir, exist_ok=True)
            backup_file = os.path.join(backup_dir, "car_wiper.ksanim")
            try:
                if os.path.exists(backup_file):
                    os.remove(backup_file)
                os.rename(anim_file, backup_file)
                print(f"[KN5 Studio] Quarantined donor car_wiper.ksanim -> {backup_file}")
            except Exception as e:
                print(f"[KN5 Studio] Could not move car_wiper.ksanim: {e}")

        msg = f"Smart Wiper Solver: Configured {len(wiper_items)} procedural wipers on '{glass_name}' in ext_config.ini!"
        print(msg)
        self.report({'INFO'}, msg)
        return {'FINISHED'}


DEFAULT_STEAM_CARS_DIR = r"D:\Saved Games\Steam\steamapps\common\assettocorsa\content\cars"


def get_steam_cars_dir(context=None) -> str:
    """Return configured Assetto Corsa content/cars path from add-on preferences, or default."""
    ctx = context or getattr(bpy, "context", None)
    prefs = getattr(ctx, "preferences", None) if ctx else None
    addons = getattr(prefs, "addons", None) if prefs else None
    if addons:
        pkg = __package__ or "KN5Export"
        addon = addons.get(pkg) or addons.get("KN5Export")
        if addon and getattr(addon, "preferences", None):
            raw = getattr(addon.preferences, "steam_cars_dir", "") or ""
            if raw.strip():
                abspath = bpy.path.abspath(raw) if hasattr(bpy, "path") else raw
                return os.path.normpath(abspath.strip())
    return DEFAULT_STEAM_CARS_DIR


class KN5_OT_SyncToSteamContent(bpy.types.Operator):
    """Syncs data/, extension/, skins/ and *.kn5 from current car workspace to Steam Assetto Corsa content folder."""
    bl_idname = "kn5.sync_to_steam_content"
    bl_label = "Sync to Steam Content"
    bl_description = "Copies active car data, extension, and kn5 files directly to Steam game folder"
    bl_options = {'REGISTER'}

    def execute(self, context):
        src_car_dir = find_car_directory(context)
        if not src_car_dir:
            self.report({'ERROR'}, "Could not detect active car directory.")
            return {'CANCELLED'}

        car_name = os.path.basename(src_car_dir)
        steam_base = get_steam_cars_dir(context)
        if not steam_base:
            self.report({'ERROR'}, "Assetto Corsa cars folder is not configured in Add-on Preferences.")
            return {'CANCELLED'}
        dest_car_dir = os.path.join(steam_base, car_name)

        if os.path.abspath(src_car_dir).lower() == os.path.abspath(dest_car_dir).lower():
            self.report({'INFO'}, "Current project is already inside the Steam content folder.")
            return {'FINISHED'}

        if not os.path.exists(dest_car_dir):
            os.makedirs(dest_car_dir, exist_ok=True)

        copied = 0
        import shutil

        # Copy data folder
        src_data = os.path.join(src_car_dir, "data")
        if os.path.exists(src_data):
            dest_data = os.path.join(dest_car_dir, "data")
            shutil.copytree(src_data, dest_data, dirs_exist_ok=True)
            copied += 1

        # Copy extension folder
        src_ext = os.path.join(src_car_dir, "extension")
        if os.path.exists(src_ext):
            dest_ext = os.path.join(dest_car_dir, "extension")
            shutil.copytree(src_ext, dest_ext, dirs_exist_ok=True)
            copied += 1

        # Copy KN5 files
        for f in os.listdir(src_car_dir):
            if f.lower().endswith(".kn5"):
                shutil.copy2(os.path.join(src_car_dir, f), os.path.join(dest_car_dir, f))
                copied += 1

        msg = f"Synced {copied} component(s) to Steam: {dest_car_dir}"
        print(f"[KN5 Studio] {msg}")
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class KN5_OT_TagSurface(bpy.types.Operator):

    """Prefixes selected mesh object with Assetto Corsa physical surface name."""
    bl_idname = "kn5.tag_surface"
    bl_label = "Tag Surface"
    bl_description = "Add or update AC physical surface prefix (e.g. 1ROAD, 1KERB, 1WALL)"
    bl_options = {'REGISTER', 'UNDO'}

    surface_prefix: StringProperty(name="Prefix", default="1ROAD_")

    def execute(self, context):
        objs = context.selected_objects
        if not objs:
            self.report({'WARNING'}, "No objects selected to tag.")
            return {'CANCELLED'}

        count = 0
        for obj in objs:
            if obj.type != 'MESH':
                continue
            # Strip any existing AC surface prefix
            clean_name = re.sub(r'^(1ROAD|1KERB|1GRASS|1SAND|1WALL|2ROAD)_?', '', obj.name, flags=re.IGNORECASE)
            prefix = self.surface_prefix.rstrip("_") + "_"
            obj.name = prefix + clean_name
            count += 1

        self.report({'INFO'}, f"Tagged {count} object(s) with surface prefix '{self.surface_prefix}'.")
        return {'FINISHED'}


class KN5_OT_ValidateScene(bpy.types.Operator):
    """Performs a comprehensive pre-flight scan of the scene for AC export issues."""
    bl_idname = "kn5.validate_scene"
    bl_label = "Validate Scene for AC"
    bl_description = "Check scene for vertex count limits, missing materials, missing UVs, and unapplied transforms"

    def execute(self, context):
        issues = []
        warnings = []
        mesh_count = 0
        dummy_count = 0

        for obj in context.scene.objects:
            if obj.name.startswith("__"):
                continue

            if obj.type == 'EMPTY':
                dummy_count += 1
                # Check scale
                scale = obj.scale
                if abs(scale[0] - 1.0) > 0.001 or abs(scale[1] - 1.0) > 0.001 or abs(scale[2] - 1.0) > 0.001:
                    warnings.append(f"Dummy '{obj.name}' has non-1.0 scale: ({scale[0]:.2f}, {scale[1]:.2f}, {scale[2]:.2f}). Recommended to Apply Scale.")

            elif obj.type == 'MESH':
                mesh_count += 1
                mesh = obj.data

                # Check materials
                if not obj.material_slots or not any(slot.material for slot in obj.material_slots):
                    issues.append(f"Mesh '{obj.name}' has no material assigned!")

                for idx, slot in enumerate(obj.material_slots):
                    if not slot.material:
                        issues.append(f"Mesh '{obj.name}' has empty material slot {idx}!")

                # Check UV map
                if not mesh.uv_layers:
                    warnings.append(f"Mesh '{obj.name}' has NO UV map (auto UV fallback will be used).")

                # Check vertex count
                vert_count = len(mesh.vertices)
                if vert_count > 65535:
                    warnings.append(f"Mesh '{obj.name}' has {vert_count:,} vertices (>65,535). Exporter will auto-split it.")

                # Check unapplied scale
                scale = obj.scale
                if abs(scale[0] - 1.0) > 0.001 or abs(scale[1] - 1.0) > 0.001 or abs(scale[2] - 1.0) > 0.001:
                    warnings.append(f"Mesh '{obj.name}' has unapplied scale ({scale[0]:.2f}, {scale[1]:.2f}, {scale[2]:.2f}).")

        # Format report message
        msg_lines = [
            f"=== Assetto Corsa Scene Validation ===",
            f"Total Meshes: {mesh_count}, Total Dummies: {dummy_count}",
            "",
        ]

        if issues:
            msg_lines.append(f"CRITICAL ISSUES ({len(issues)}):")
            for iss in issues:
                msg_lines.append(f"  • {iss}")
            msg_lines.append("")

        if warnings:
            msg_lines.append(f"WARNINGS / RECOMMENDATIONS ({len(warnings)}):")
            for w in warnings[:15]:
                msg_lines.append(f"  • {w}")
            if len(warnings) > 15:
                msg_lines.append(f"  ... and {len(warnings)-15} more warnings.")
            msg_lines.append("")

        if not issues and not warnings:
            msg_lines.append("PERFECT! Scene is 100% clean and ready for KN5 export.")

        full_msg = "\n".join(msg_lines)
        print(full_msg)

        if issues:
            self.report({'ERROR'}, f"Found {len(issues)} critical issue(s). Check System Console for details.")
        elif warnings:
            self.report({'WARNING'}, f"Scene is exportable with {len(warnings)} warning(s). Check System Console.")
        else:
            self.report({'INFO'}, "Scene is 100% ready for KN5 export!")

        return {'FINISHED'}


class KN5_OT_AutoFixScene(bpy.types.Operator):
    """Auto-fixes common export issues: applies transforms and ensures default UVs."""
    bl_idname = "kn5.auto_fix_scene"
    bl_label = "Auto-Fix Scene"
    bl_description = "Applies scale on selected objects and creates default UV maps if missing"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        if context.mode != 'OBJECT' and bpy.ops.object.mode_set.poll():
            try:
                bpy.ops.object.mode_set(mode='OBJECT')
            except Exception:
                pass

        objs = list(context.selected_objects)
        if not objs:
            objs = [o for o in context.scene.objects if not o.name.startswith("__")]

        fixed_scale = 0
        fixed_uv = 0

        prev_active = context.view_layer.objects.active
        prev_selected = list(context.selected_objects)

        for obj in objs:
            if obj.type == 'MESH':
                # Apply scale if not 1.0
                if any(abs(s - 1.0) > 0.001 for s in obj.scale):
                    for o in context.selected_objects:
                        o.select_set(False)
                    obj.select_set(True)
                    context.view_layer.objects.active = obj
                    try:
                        if hasattr(context, "temp_override"):
                            with context.temp_override(selected_objects=[obj], active_object=obj):
                                bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
                        else:
                            bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
                        fixed_scale += 1
                    except Exception as e:
                        print(f"Auto-fix warning on '{obj.name}': {e}")

                # Ensure UV map exists
                if not obj.data.uv_layers:
                    obj.data.uv_layers.new(name="UVMap")
                    fixed_uv += 1

        # 3. Check and clean any broken tyre compounds in data/tyres.ini
        fixed_tyres_count = 0
        car_dir = find_car_directory(context)
        if car_dir:
            tyre_ini_file = os.path.join(car_dir, "data", "tyres.ini")
            if os.path.exists(tyre_ini_file):
                try:
                    import configparser
                    tp = configparser.ConfigParser(inline_comment_prefixes=(';', '#'), strict=False)
                    with open(tyre_ini_file, 'r', encoding='utf-8', errors='ignore') as tf:
                        tp.read_file(tf)
                    broken_tyre_secs = []
                    for s in tp.sections():
                        s_up = s.upper()
                        if (s_up.startswith("FRONT_") or s_up.startswith("REAR_")) and not s_up.startswith("THERMAL"):
                            opts = {o.upper() for o in tp.options(s)}
                            if not {"RATE", "DAMP"}.issubset(opts):
                                broken_tyre_secs.append(s)
                    if broken_tyre_secs:
                        with open(tyre_ini_file, 'r', encoding='utf-8', errors='ignore') as tf:
                            tlines = tf.readlines()
                        cleaned_tlines = []
                        skip_sec = False
                        for l in tlines:
                            sm = re.match(r'^\[([^\]]+)\]', l.strip())
                            if sm:
                                skip_sec = sm.group(1).strip() in broken_tyre_secs
                            if not skip_sec:
                                cleaned_tlines.append(l)
                        with open(tyre_ini_file, 'w', encoding='utf-8') as tf:
                            tf.writelines(cleaned_tlines)
                        fixed_tyres_count = len(broken_tyre_secs)
                except Exception as e:
                    print(f"Auto-fix tyres warning: {e}")

        # Restore previous selection safely
        for o in context.selected_objects:
            o.select_set(False)
        for o in prev_selected:
            if o.name in context.scene.objects:
                o.select_set(True)
        if prev_active and prev_active.name in context.scene.objects:
            context.view_layer.objects.active = prev_active

        msg_parts = [f"Applied scale to {fixed_scale} object(s)", f"added UV map to {fixed_uv} mesh(es)"]
        if fixed_tyres_count > 0:
            msg_parts.append(f"cleaned {fixed_tyres_count} broken tyre compound(s) from tyres.ini")
        self.report({'INFO'}, f"Auto-fix complete: {', '.join(msg_parts)}.")
        return {'FINISHED'}


class KN5_OT_SetupTransparentMeshes(bpy.types.Operator):
    """Automatically detects and configures all glass, windows, and transparent light meshes for Assetto Corsa."""
    bl_idname = "kn5.setup_transparent_meshes"
    bl_label = "Auto-Configure Glass & Transparent Meshes"
    bl_description = "Identifies car windows and light glass, enables transparency, disables shadow casting, and tunes shaders"
    bl_options = {'REGISTER', 'UNDO'}

    tune_materials: BoolProperty(
        name="Tune Glass Materials",
        default=True,
        description="Automatically configures ksPerPixelAlpha shader, blend/depth modes, and realistic glass Fresnel/specular"
    )
    fix_viewport: BoolProperty(
        name="Update Blender Viewport",
        default=True,
        description="Sets BSDF transmission and viewport blend method so glass looks transparent in Blender"
    )

    def execute(self, context):
        glass_keywords = ["wind", "window", "glas", "glass", "cam", "vetro", "vitre", "defrost"]
        non_glass_keywords = ["frame", "line", "trim", "rubber", "base", "housing", "cloth", "pillar", "direk"]
        internal_light_keywords = ["lamp", "bulb", "ampul", "lenses", "signal", "indicator"]

        glass_objs = []
        bulb_objs = []

        for obj in context.scene.objects:
            if obj.type != 'MESH':
                continue
            name_lower = obj.name.lower()
            mats = [s.material for s in obj.material_slots if s.material]
            mat_names_lower = [m.name.lower() for m in mats]

            is_frame = any(k in name_lower for k in non_glass_keywords)
            has_glass_name = any(k in name_lower for k in glass_keywords) and not is_frame
            has_glass_mat = any(any(k in mn for k in ["window", "glass", "defrost", "vetro", "vitre"]) for mn in mat_names_lower) and not is_frame

            is_internal_bulb = any(k in name_lower for k in internal_light_keywords) or any("bulb" in mn or "ampul" in mn for mn in mat_names_lower)

            if has_glass_name or has_glass_mat:
                glass_objs.append((obj, mats))
            elif is_internal_bulb:
                bulb_objs.append((obj, mats))

        # 1. Configure Glass Objects
        configured_glass_objs = 0
        configured_mats = set()

        for obj, mats in glass_objs:
            ac_obj = getattr(obj, "assettoCorsa", None)
            if ac_obj:
                # Dedicated glass meshes (single material or all glass) are marked transparent
                # Compound objects (e.g. car door with body paint + glass window) remain opaque at object level
                has_opaque_mats = any(not any(k in m.name.lower() for k in ["window", "glass", "defrost", "vetro", "vitre", "glow"]) for m in mats)
                if not has_opaque_mats:
                    ac_obj.transparent = True
                    ac_obj.cast_shadows = False
                    configured_glass_objs += 1
                else:
                    ac_obj.transparent = False
                    ac_obj.cast_shadows = True

            if self.tune_materials:
                for mat in mats:
                    if mat in configured_mats:
                        continue
                    mn = mat.name.lower()
                    is_inner = any(k in obj.name.lower() or k in mn for k in ["int_", "inner", "cockpit", "ic_cam", "iccam", "_in."])

                    if any(k in mn for k in ["window", "glass", "defrost", "vetro", "vitre", "wind"]):
                        ac_mat = getattr(mat, "assettoCorsa", None)
                        if ac_mat:
                            if is_inner:
                                # Interior glass / Cockpit inner windscreen: Must use ksPerPixelAlpha with minimal specular/fresnel
                                # to eliminate outside road/ground reflections from flashing on the windscreen in cockpit view!
                                ac_mat.shader_name = "ksPerPixelAlpha"
                                ac_mat.blend_mode = "1"
                                ac_mat.depth_mode = "0"
                                ac_mat.alpha_tested = False
                                ac_mat.set_property("ksAmbient", 0.15)
                                ac_mat.set_property("ksDiffuse", 0.05)
                                ac_mat.set_property("ksSpecular", 0.15)
                                ac_mat.set_property("ksSpecularEXP", 60.0)
                                ac_mat.set_property("fresnelC", 0.015)
                                ac_mat.set_property("fresnelEXP", 5.5)
                                ac_mat.set_property("fresnelMaxLevel", 0.15)
                                ac_mat.set_property("isAdditive", 0.0)
                            elif any(k in mn for k in ["wind", "on_cam", "oncam"]):
                                # Exterior Windscreen: physical glass Fresnel IOR ~1.52 (fresnelC=0.045, fresnelEXP=5.0)
                                ac_mat.shader_name = "ksWindscreen"
                                ac_mat.blend_mode = "1"
                                ac_mat.depth_mode = "1"
                                ac_mat.alpha_tested = False
                                ac_mat.set_property("ksAmbient", 0.12)
                                ac_mat.set_property("ksDiffuse", 0.05)
                                ac_mat.set_property("ksSpecular", 1.50)
                                ac_mat.set_property("ksSpecularEXP", 350.0)
                                ac_mat.set_property("fresnelC", 0.045)
                                ac_mat.set_property("fresnelEXP", 5.0)
                                ac_mat.set_property("fresnelMaxLevel", 0.55)
                                ac_mat.set_property("isAdditive", 0.0)
                            else:
                                # Exterior Windows / Headlight Glass: physical Fresnel reflection
                                ac_mat.shader_name = "ksPerPixelReflection"
                                ac_mat.blend_mode = "1"
                                ac_mat.depth_mode = "0"
                                ac_mat.alpha_tested = False
                                ac_mat.set_property("ksAmbient", 0.08)
                                ac_mat.set_property("ksDiffuse", 0.05)
                                ac_mat.set_property("ksSpecular", 2.50)
                                ac_mat.set_property("ksSpecularEXP", 350.0)
                                ac_mat.set_property("fresnelC", 0.045)
                                ac_mat.set_property("fresnelEXP", 5.0)
                                ac_mat.set_property("fresnelMaxLevel", 0.60)
                                ac_mat.set_property("isAdditive", 0.0)
                    elif "glow" in mn:
                        ac_mat = getattr(mat, "assettoCorsa", None)
                        if ac_mat:
                            ac_mat.shader_name = "ksPerPixelAlpha"
                            ac_mat.blend_mode = "1"
                            ac_mat.depth_mode = "1"
                            ac_mat.alpha_tested = False
                            ac_mat.set_property("ksAmbient", 0.20)
                            ac_mat.set_property("ksDiffuse", 0.10)
                            ac_mat.set_property("isAdditive", 0.0)

                    if self.fix_viewport:
                        if hasattr(mat, "blend_method"):
                            mat.blend_method = 'BLEND'
                        if hasattr(mat, "shadow_method"):
                            mat.shadow_method = 'NONE'
                        if mat.use_nodes and mat.node_tree:
                            for node in mat.node_tree.nodes:
                                if node.type == 'BSDF_PRINCIPLED':
                                    trans_sock = node.inputs.get("Transmission Weight") or node.inputs.get("Transmission")
                                    if trans_sock:
                                        trans_sock.default_value = 0.95 if is_inner else 0.88
                                    if "Roughness" in node.inputs:
                                        node.inputs["Roughness"].default_value = 0.04 if is_inner else 0.02
                                    if "Alpha" in node.inputs:
                                        node.inputs["Alpha"].default_value = 0.15 if is_inner else 0.30

                    configured_mats.add(mat)

        # 2. Fix Internal Bulbs / Reflectors (Must be OPAQUE to prevent depth sorting bugs)
        fixed_bulb_objs = 0
        for obj, mats in bulb_objs:
            ac_obj = getattr(obj, "assettoCorsa", None)
            if ac_obj:
                ac_obj.transparent = False
                ac_obj.cast_shadows = True
                fixed_bulb_objs += 1

            for mat in mats:
                mn = mat.name.lower()
                if "bulb" in mn or "ampul" in mn:
                    ac_mat = getattr(mat, "assettoCorsa", None)
                    if ac_mat:
                        ac_mat.shader_name = "ksPerPixel"
                        ac_mat.blend_mode = "0"
                        ac_mat.depth_mode = "0"
                        ac_mat.alpha_tested = False
                    if hasattr(mat, "blend_method"):
                        mat.blend_method = 'OPAQUE'

        msg = f"Glass configured: {configured_glass_objs} mesh(es), {len(configured_mats)} material(s). Fixed {fixed_bulb_objs} internal bulb(s) to Opaque."
        print(f"[KN5 Studio] {msg}")
        self.report({'INFO'}, msg)
        return {'FINISHED'}



# ---------------------------------------------------------------------------
# Lights.ini & CSP System - Complete AC + CSP light categories, Import/Export
# ---------------------------------------------------------------------------

# Shaders and material name patterns that indicate emissive/light meshes
_LIGHT_SHADERS = {"gl", "ksperpixelatmultimap_emissive", "ksemissive"}
_DRL_KEYWORDS = {
    "drl", "daytime", "gunduz", "gündüz", "angeleye", "angel_eye", "angel",
    "halo", "running", "strip_led", "led_strip", "eyebrow"
}
_FOG_REAR_KEYWORDS = {
    "fog_rear", "rear_fog", "antifog_rear", "fog_r", "sis_arka", "arka_sis", "back_fog", "retrofog"
}
_FOG_FRONT_KEYWORDS = {
    "fog_front", "front_fog", "antifog_front", "fog_f", "sis_on", "sis_ön", "on_sis", "ön_sis",
    "fog", "sis", "antiniebla", "faro_niebla", "antifog", "nebel"
}
_REVERSE_KEYWORDS = {
    "reverse", "geri", "retro", "marcia_indietro", "rueckfahr", "back_light", "reverse_light", "rev_light"
}
_TURN_KEYWORDS = {
    "turn", "signal", "blink", "intermitente", "wing_light", "indicator", "sinyal", "flasher"
}
_HAZARD_KEYWORDS = {"hazard", "dortlu", "dörtlü"}
_DASH_TURN_KEYWORDS = {"signal_indicator", "turn_in", "dash_turn", "left_turn_in", "right_turn_in"}
_DASH_KEYWORDS = {"dash_light", "dash_lights", "dash_backlight", "cluster_light", "gauge_light", "kadran_isik"}
_HANDBRAKE_KEYWORDS = {"handbrake_ind", "handbrake_light", "elfreni", "el_freni", "park_brake_ind"}
_ABS_KEYWORDS = {"abs_ind", "abs_warn", "dash_abs"}
_TC_KEYWORDS = {"tc_ind", "traction_ind", "esc_ind", "esp_ind"}
_OPENDOORS_KEYWORDS = {"opendoors", "open_door", "dome_light", "dome", "tavan", "interior_light", "cabin_light"}
_PARKING_KEYWORDS = {"park", "parking", "position", "pos_light", "license_plate", "plaka", "tail_park"}
_HIGHBEAM_KEYWORDS = {"highbeam", "high_beam", "uzun_far", "uzun"}
_BRAKE_KEYWORDS = {
    "brake", "fren", "stop", "tail", "ferno", "glow_rear", "taillight", "taillights",
    "rear_light", "arka_far", "stop_light", "stoplight"
}
_HEADLIGHT_KEYWORDS = {
    "headlamp", "headlight", "headlights", "head_refl", "faro", "lamp", "lamps",
    "refl", "reflector", "beam", "kisa", "lowbeam", "far", "on_far", "ön_far"
}
_EXTRA_KEYWORDS = {
    "extra", "ambient", "ambiyans", "strobe", "cakar", "çakar"
}
_DISC_KEYWORDS = {"disc", "disk", "rotor", "caliper", "kaliper", "pinza", "pad", "disco"}
_GLASS_TOKENS = {
    "glass", "glas", "windscreen", "windshield", "window", "vetro", "vitre",
    "fenster", "cam", "far_cam", "stop_cam", "lens", "cover", "kapak"
}
_EMITTER_CORE_TOKENS = {"refl", "reflector", "lamp", "lamps", "bulb", "bulbs", "ampul", "led", "leds"}
_INDICATOR_TOKENS = _EMITTER_CORE_TOKENS | {"light", "lights", "ind", "indicator", "warn", "warning", "dash"}
_NON_LIGHT_ALWAYS_PREFIXES = (
    "wheel_", "rim_", "tyre_", "tire_", "disc_", "disk_", "susp_", "caliper_",
    "arrow_", "needle_", "pedal_", "footrest", "collider", "ac_cam_",
)
_NON_LIGHT_HARDWARE_PREFIXES = (
    "body_", "door_", "front_bumper", "rear_bumper", "motorhood", "trunk", "fender",
    "grill_", "seal_", "trim_", "wiper_", "exhaust_", "steer_", "steering_",
    "shift_", "paddle_", "handbrake", "dashboard_", "int_", "mirror_",
    "seat", "belt", "rollcage", "engine", "driver",
)
_NON_LIGHT_HARDWARE_TOKENS = {
    "arrow", "needle", "pedal", "footrest", "collider", "wiper", "exhaust",
    "seat", "seats", "belts", "rollcage", "engine", "grill", "grille",
    "seal", "trim", "bumper", "motorhood", "trunk", "fender", "chassis", "shifter"
}

# Unified specification for every supported AC + CSP light type.
# Enum numbers 0..8 are preserved for backward compatibility with existing .blend files.
_LIGHT_TYPE_SPECS = {
    'HEADLIGHT': {
        "num": 0, "label": "Headlight", "enum_label": "Headlight (Lowbeam)",
        "desc": "Main headlight / lowbeam (lights.ini [LIGHT_N])",
        "icon": 'LIGHT_SUN', "group": 'EXTERIOR',
        "color": "200,200,100", "csp_intensity": 20, "csp_prefix": "EMISSIVE_HEADLIGHT_",
        "location": "FRONT", "cast_light": 1, "vanilla": 'LIGHT',
    },
    'HIGHBEAM': {
        "num": 9, "label": "High Beam", "enum_label": "High Beam (CSP)",
        "desc": "High beam / flasher headlights (CSP [EMISSIVE_HIGHBEAM_N])",
        "icon": 'LIGHT_SPOT', "group": 'EXTERIOR',
        "color": "255,250,235", "csp_intensity": 30, "csp_prefix": "EMISSIVE_HIGHBEAM_",
        "location": "FRONT", "cast_light": 1, "vanilla": None,
    },
    'PARKING': {
        "num": 10, "label": "Parking/Tail", "enum_label": "Parking / Position / Plate (CSP)",
        "desc": "Parking, tail position & license plate lights (CSP [EMISSIVE_PARKING_LIGHTS_N])",
        "icon": 'LIGHT_HEMI', "group": 'EXTERIOR',
        "color": "255,220,160", "csp_intensity": 8, "csp_prefix": "EMISSIVE_PARKING_LIGHTS_",
        "location": "REAR", "cast_light": 0, "vanilla": None,
    },
    'DRL': {
        "num": 3, "label": "DRL", "enum_label": "DRL (Daytime Running)",
        "desc": "Daytime Running Lights / Angel Eyes (CSP [EMISSIVE_DRL_N] + lights.ini)",
        "icon": 'LIGHT_HEMI', "group": 'EXTERIOR',
        "color": "220,230,255", "csp_intensity": 10, "csp_prefix": "EMISSIVE_DRL_",
        "location": "FRONT", "cast_light": 0, "vanilla": 'LIGHT',
    },
    'BRAKE': {
        "num": 1, "label": "Brake", "enum_label": "Brake (BRAKE)",
        "desc": "Brake / stop light (lights.ini [BRAKE_N])",
        "icon": 'COLORSET_01_VEC', "group": 'EXTERIOR',
        "color": "220,0,0", "csp_intensity": 30, "csp_prefix": "EMISSIVE_BRAKE_",
        "location": "REAR", "cast_light": 1, "vanilla": 'BRAKE',
    },
    'REVERSE': {
        "num": 6, "label": "Reverse", "enum_label": "Reverse (CSP)",
        "desc": "Reverse gear light (CSP [EMISSIVE_REVERSE_N])",
        "icon": 'DRIVER', "group": 'EXTERIOR',
        "color": "220,220,220", "csp_intensity": 20, "csp_prefix": "EMISSIVE_REVERSE_",
        "location": "REAR", "cast_light": 1, "vanilla": None,
    },
    'TURN': {
        "num": 2, "label": "Signal", "enum_label": "Turn Signal Exterior (CSP)",
        "desc": "Exterior turn signal (Front/Side/Back L/R + Hazard)",
        "icon": 'COLORSET_09_VEC', "group": 'EXTERIOR',
        "color": "255,120,0", "csp_intensity": 25, "csp_prefix": "EMISSIVE_TURNSIGNAL_",
        "location": "FRONT", "cast_light": 0, "vanilla": 'LIGHT',
    },
    'HAZARD': {
        "num": 11, "label": "Hazard", "enum_label": "Hazard Switch / Lamp (CSP)",
        "desc": "Hazard flasher switch/lamp (CSP [EMISSIVE_HAZARD_N])",
        "icon": 'ERROR', "group": 'EXTERIOR',
        "color": "255,60,0", "csp_intensity": 10, "csp_prefix": "EMISSIVE_HAZARD_",
        "location": "NONE", "cast_light": 0, "vanilla": None,
    },
    'FOG_FRONT': {
        "num": 4, "label": "Front Fog", "enum_label": "Front Fog (CSP Extra A)",
        "desc": "Front fog lights (CSP [EMISSIVE_FOG_LIGHTS_N] + ACT_AS_EXTRA_A)",
        "icon": 'LIGHT_SPOT', "group": 'EXTERIOR',
        "color": "255,255,220", "csp_intensity": 25, "csp_prefix": "EMISSIVE_FOG_LIGHTS_",
        "location": "FRONT", "cast_light": 1, "vanilla": 'LIGHT',
        "extra_lines": ("ACT_AS_EXTRA_A = 1",),
    },
    'FOG_REAR': {
        "num": 5, "label": "Rear Fog", "enum_label": "Rear Fog (CSP Extra B)",
        "desc": "Rear fog lights (CSP [EMISSIVE_FOG_REAR_N] + ACT_AS_EXTRA_B)",
        "icon": 'COLORSET_02_VEC', "group": 'EXTERIOR',
        "color": "255,10,10", "csp_intensity": 20, "csp_prefix": "EMISSIVE_FOG_REAR_",
        "location": "REAR", "cast_light": 0, "vanilla": 'LIGHT',
        "extra_lines": ("ACT_AS_EXTRA_B = 1",),
    },
    'OPENDOORS': {
        "num": 12, "label": "Door/Cabin", "enum_label": "Door / Dome Light (CSP)",
        "desc": "Interior dome / door open courtesy light (CSP [EMISSIVE_OPENDOORS_N])",
        "icon": 'HOME', "group": 'EXTERIOR',
        "color": "255,235,190", "csp_intensity": 8, "csp_prefix": "EMISSIVE_OPENDOORS_",
        "location": "NONE", "cast_light": 0, "vanilla": None,
    },
    'DASH': {
        "num": 13, "label": "Dash Light", "enum_label": "Dash Backlight (CSP)",
        "desc": "Instrument cluster / button backlight (CSP [EMISSIVE_DASH_N])",
        "icon": 'CONSOLE', "group": 'DASH',
        "color": "255,180,80", "csp_intensity": 5, "csp_prefix": "EMISSIVE_DASH_",
        "location": "NONE", "cast_light": 0, "vanilla": 'LIGHT',
    },
    'DASH_TURN': {
        "num": 14, "label": "Dash Signal", "enum_label": "Dash Turn Arrow (CSP Green)",
        "desc": "Cockpit left/right turn signal arrow indicator (Green, LOCATION=NONE)",
        "icon": 'STRIP_COLOR_04', "group": 'DASH',
        "color": "20,255,50", "csp_intensity": 8, "csp_prefix": "EMISSIVE_TURNSIGNAL_",
        "location": "NONE", "cast_light": 0, "vanilla": None,
        "extra_lines": ("TOGGLE_VISIBILITY = 0",),
    },
    'HANDBRAKE': {
        "num": 15, "label": "Handbrake", "enum_label": "Handbrake Indicator (CSP)",
        "desc": "Dashboard handbrake warning light (CSP [EMISSIVE_HANDBRAKE_N])",
        "icon": 'CANCEL', "group": 'DASH',
        "color": "255,20,20", "csp_intensity": 6, "csp_prefix": "EMISSIVE_HANDBRAKE_",
        "location": "NONE", "cast_light": 0, "vanilla": None,
    },
    'ABS': {
        "num": 16, "label": "ABS Warn", "enum_label": "ABS Indicator (CSP)",
        "desc": "Dashboard ABS warning/active indicator (CSP [EMISSIVE_ABS_N])",
        "icon": 'INFO', "group": 'DASH',
        "color": "255,160,0", "csp_intensity": 6, "csp_prefix": "EMISSIVE_ABS_",
        "location": "NONE", "cast_light": 0, "vanilla": None,
    },
    'TRACTIONCONTROL': {
        "num": 17, "label": "TC Warn", "enum_label": "TC / ESC Indicator (CSP)",
        "desc": "Dashboard traction control indicator (CSP [EMISSIVE_TRACTIONCONTROL_N])",
        "icon": 'MOD_PHYSICS', "group": 'DASH',
        "color": "255,160,0", "csp_intensity": 6, "csp_prefix": "EMISSIVE_TRACTIONCONTROL_",
        "location": "NONE", "cast_light": 0, "vanilla": None,
    },
    'EXTRA_A': {
        "num": 7, "label": "Extra A", "enum_label": "Extra A (CSP Alt+Num7)",
        "desc": "CSP Extra Switch A ([EMISSIVE_EXTRA_A_N])",
        "icon": 'LIGHT_AREA', "group": 'EXTRA',
        "color": "200,200,150", "csp_intensity": 15, "csp_prefix": "EMISSIVE_EXTRA_A_",
        "location": "NONE", "cast_light": 0, "vanilla": None,
    },
    'EXTRA_B': {
        "num": 8, "label": "Extra B", "enum_label": "Extra B (CSP Alt+Num8)",
        "desc": "CSP Extra Switch B ([EMISSIVE_EXTRA_B_N])",
        "icon": 'LIGHT_POINT', "group": 'EXTRA',
        "color": "200,200,200", "csp_intensity": 15, "csp_prefix": "EMISSIVE_EXTRA_B_",
        "location": "NONE", "cast_light": 0, "vanilla": None,
    },
    'EXTRA_C': {
        "num": 18, "label": "Extra C", "enum_label": "Extra C (CSP Switch)",
        "desc": "CSP Extra Switch C ([EMISSIVE_EXTRA_C_N])",
        "icon": 'LIGHT_POINT', "group": 'EXTRA',
        "color": "200,220,255", "csp_intensity": 15, "csp_prefix": "EMISSIVE_EXTRA_C_",
        "location": "NONE", "cast_light": 0, "vanilla": None,
    },
    'EXTRA_D': {
        "num": 19, "label": "Extra D", "enum_label": "Extra D (CSP Switch)",
        "desc": "CSP Extra Switch D ([EMISSIVE_EXTRA_D_N])",
        "icon": 'LIGHT_POINT', "group": 'EXTRA',
        "color": "255,200,160", "csp_intensity": 15, "csp_prefix": "EMISSIVE_EXTRA_D_",
        "location": "NONE", "cast_light": 0, "vanilla": None,
    },
    'EXTRA_E': {
        "num": 20, "label": "Extra E", "enum_label": "Extra E (CSP Switch)",
        "desc": "CSP Extra Switch E ([EMISSIVE_EXTRA_E_N])",
        "icon": 'LIGHT_POINT', "group": 'EXTRA',
        "color": "180,255,200", "csp_intensity": 15, "csp_prefix": "EMISSIVE_EXTRA_E_",
        "location": "NONE", "cast_light": 0, "vanilla": None,
    },
    'EXTRA_F': {
        "num": 21, "label": "Extra F", "enum_label": "Extra F (CSP Switch)",
        "desc": "CSP Extra Switch F ([EMISSIVE_EXTRA_F_N])",
        "icon": 'LIGHT_POINT', "group": 'EXTRA',
        "color": "255,180,220", "csp_intensity": 15, "csp_prefix": "EMISSIVE_EXTRA_F_",
        "location": "NONE", "cast_light": 0, "vanilla": None,
    },
}

_LIGHT_ENUM_ITEMS = [
    (k, v["enum_label"], v["desc"], v["icon"], v["num"])
    for k, v in _LIGHT_TYPE_SPECS.items()
]


def _format_rgb3(color_str: str, fallback: str = "200,200,100") -> str:
    """Return R,G,B (first 3 numeric channels) for vanilla lights.ini."""
    raw = (color_str or "").strip() or fallback
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if len(parts) >= 3:
        return f"{parts[0]},{parts[1]},{parts[2]}"
    return fallback


def _format_rgba4(color_str: str, default_intensity: int = 15, fallback: str = "200,200,100") -> str:
    """Return R, G, B, Intensity for CSP ext_config.ini."""
    raw = (color_str or "").strip() or fallback
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if len(parts) >= 4:
        return f"{parts[0]}, {parts[1]}, {parts[2]}, {parts[3]}"
    if len(parts) == 3:
        return f"{parts[0]}, {parts[1]}, {parts[2]}, {default_intensity}"
    fb = _format_rgb3(fallback).split(",")
    return f"{fb[0]}, {fb[1]}, {fb[2]}, {default_intensity}"


def _normalize_for_tokens(text: str):
    """Return (wrapped_snake_str, token_set) with camelCase split and word boundaries."""
    if not text:
        return "__", set()
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", text)
    snake = re.sub(r"[^a-z0-9]+", "_", spaced.lower()).strip("_")
    tokens = set(snake.split("_")) if snake else set()
    return f"_{snake}_", tokens


def _has_light_kw(wrapped: str, tokens: set, keywords) -> bool:
    """Word-boundary check so 'sis' never matches 'chassis' and 'fog_r' never matches 'fog_rf'."""
    for kw in keywords:
        if "_" in kw:
            if f"_{kw}_" in wrapped:
                return True
        elif kw in tokens:
            return True
    return False


def _is_glass_material(mat) -> bool:
    """Return True if a Blender material represents non-emissive glass/window."""
    if not mat:
        return False
    ac = getattr(mat, "assettoCorsa", None)
    shader = getattr(ac, "shader_name", "").lower() if ac else ""
    if shader in _LIGHT_SHADERS or "emissive" in shader or shader == "gl":
        return False
    if shader == "kswindscreen":
        return True
    m_wrapped, m_tokens = _normalize_for_tokens(mat.name)
    return _has_light_kw(m_wrapped, m_tokens, _GLASS_TOKENS)


def _is_disc_or_wheel_part(mesh_name: str, mat_name: str = "", obj=None) -> bool:
    """Returns True if the object, mesh, or material represents a brake disc/rotor/caliper/wheel part."""
    name_up = mesh_name.upper()
    if name_up.startswith(("DISC_", "WHEEL_", "RIM_", "TYRE_", "TIRE_", "SUSP_")):
        return True
    wrapped, tokens = _normalize_for_tokens(mesh_name + " " + mat_name)
    if _has_light_kw(wrapped, tokens, _DISC_KEYWORDS):
        return True
    if obj:
        if obj.parent and any(wp in obj.parent.name.upper() for wp in ["WHEEL_", "SUSP_"]):
            return True
        for slot in getattr(obj, "material_slots", []):
            if slot.material:
                ac = getattr(slot.material, "assettoCorsa", None)
                if ac and getattr(ac, "shader_name", "").lower() == "ksbrakedisc":
                    return True
    return False


def _is_non_light_mesh(mesh_name: str, mat_name: str = "", obj=None) -> bool:
    """Exclude AC naming-system structural parts, controls, needles, and outer light glass lenses."""
    if _is_disc_or_wheel_part(mesh_name, mat_name, obj):
        return True

    m_wrapped, m_tokens = _normalize_for_tokens(mesh_name)
    name_lower = mesh_name.lower()

    if name_lower.startswith(_NON_LIGHT_ALWAYS_PREFIXES) or (m_tokens & {"arrow", "needle", "pedal", "footrest"}):
        return True

    # Light glass / lens covers (e.g. Glass_TAILLIGHTS, Headlamp_Glass, LIGHT_HEADLIGHTS with Glass mat)
    # Explicit glass/lens token in mesh name excludes it (even 'Headlamp_Glass'), unless explicitly refl/bulb.
    has_refl_or_bulb = bool(m_tokens & {"refl", "reflector", "bulb", "bulbs", "ampul"})
    if not has_refl_or_bulb:
        if name_lower.startswith(("glass_", "ext_glass")) or _has_light_kw(m_wrapped, m_tokens, _GLASS_TOKENS):
            return True
        if not bool(m_tokens & _EMITTER_CORE_TOKENS) and obj:
            mats = [s.material for s in getattr(obj, "material_slots", []) if s.material]
            if mats and all(_is_glass_material(m) for m in mats):
                return True

    # Structural bodywork / interior hardware roles from KN5 naming system
    has_indicator = bool(m_tokens & _INDICATOR_TOKENS)
    if name_lower.startswith(_NON_LIGHT_HARDWARE_PREFIXES) or (m_tokens & _NON_LIGHT_HARDWARE_TOKENS):
        # Allow genuine indicator/light exceptions like INT_DOME_LIGHT or Indicator_Handbrake
        if name_lower.startswith("handbrake") and not bool(m_tokens & (_EMITTER_CORE_TOKENS | {"light", "ind", "indicator", "warn", "warning", "dash"})):
            return True
        if not has_indicator:
            return True

    return False


def _guess_light_type(mesh_name: str, mat_name: str) -> str:
    """Heuristic to classify a light mesh into Assetto Corsa & CSP light categories."""
    if _is_disc_or_wheel_part(mesh_name, mat_name):
        return "HEADLIGHT"
    wrapped, tokens = _normalize_for_tokens(mesh_name + " " + mat_name)

    if _has_light_kw(wrapped, tokens, _DASH_TURN_KEYWORDS):
        return "DASH_TURN"
    if _has_light_kw(wrapped, tokens, _DASH_KEYWORDS) or ("dash" in tokens and bool(tokens & {"backlight", "cluster", "gauge"})):
        return "DASH"
    if _has_light_kw(wrapped, tokens, _HANDBRAKE_KEYWORDS) or ("handbrake" in tokens and bool(tokens & {"ind", "indicator", "light", "lamp", "warn", "warning", "dash"})):
        return "HANDBRAKE"
    if _has_light_kw(wrapped, tokens, _ABS_KEYWORDS):
        return "ABS"
    if _has_light_kw(wrapped, tokens, _TC_KEYWORDS) or ("traction" in tokens or "tcs" in tokens):
        return "TRACTIONCONTROL"
    if _has_light_kw(wrapped, tokens, _HAZARD_KEYWORDS):
        return "HAZARD"
    if _has_light_kw(wrapped, tokens, _OPENDOORS_KEYWORDS):
        return "OPENDOORS"
    if _has_light_kw(wrapped, tokens, _REVERSE_KEYWORDS):
        return "REVERSE"
    if _has_light_kw(wrapped, tokens, _TURN_KEYWORDS):
        return "TURN"

    has_rear_side = bool(tokens & {"rear", "back", "arka", "lr", "rr"})
    has_front_side = bool(tokens & {"front", "on", "ön", "lf", "rf"})
    if _has_light_kw(wrapped, tokens, _FOG_REAR_KEYWORDS) or (
        ("fog" in tokens or "antifog" in tokens or "sis" in tokens) and has_rear_side
    ):
        return "FOG_REAR"
    if _has_light_kw(wrapped, tokens, _FOG_FRONT_KEYWORDS) or (
        ("fog" in tokens or "antifog" in tokens or "sis" in tokens) and has_front_side
    ):
        return "FOG_FRONT"

    if _has_light_kw(wrapped, tokens, _DRL_KEYWORDS):
        return "DRL"
    if _has_light_kw(wrapped, tokens, _PARKING_KEYWORDS):
        return "PARKING"
    if _has_light_kw(wrapped, tokens, _HIGHBEAM_KEYWORDS):
        return "HIGHBEAM"
    for suffix in ("c", "d", "e", "f"):
        if f"_extra_{suffix}_" in wrapped:
            return f"EXTRA_{suffix.upper()}"
    if _has_light_kw(wrapped, tokens, _EXTRA_KEYWORDS):
        return "EXTRA_A"
    if _has_light_kw(wrapped, tokens, _BRAKE_KEYWORDS):
        return "BRAKE"
    if _has_light_kw(wrapped, tokens, _HEADLIGHT_KEYWORDS):
        return "HEADLIGHT"
    return "HEADLIGHT"


def _default_color_for_type(light_type: str) -> str:
    """Returns a sensible default COLOR value for a given light type."""
    spec = _LIGHT_TYPE_SPECS.get(light_type)
    return spec["color"] if spec else "200,200,100"


def _light_mesh_poll(self, obj):
    return obj is not None and obj.type == 'MESH'


def _select_light_mesh_in_viewport(context, entry):
    """Automatically selects and activates the mesh object in the 3D Viewport."""
    if not context or not hasattr(context, "view_layer") or not entry:
        return
    obj = getattr(entry, "mesh_object", None)
    if not obj and getattr(entry, "mesh_name", ""):
        obj = context.scene.objects.get(entry.mesh_name)
    if obj and obj.name in context.scene.objects:
        try:
            for o in context.selected_objects:
                o.select_set(False)
            obj.select_set(True)
            context.view_layer.objects.active = obj
        except Exception:
            pass


def _update_light_mesh_name(self, context):
    if self.mesh_object:
        self.mesh_name = self.mesh_object.name
        _select_light_mesh_in_viewport(context, self)


def _on_light_active_index_changed(self, context):
    idx = self.active_index
    if 0 <= idx < len(self.entries):
        _select_light_mesh_in_viewport(context, self.entries[idx])


class KN5_LightEntry(bpy.types.PropertyGroup):
    """A single light entry for Assetto Corsa lights.ini and CSP ext_config.ini."""
    mesh_name: StringProperty(name="Mesh Name", default="")
    mesh_object: PointerProperty(
        name="Mesh",
        type=bpy.types.Object,
        poll=_light_mesh_poll,
        update=_update_light_mesh_name,
        description="Pick the actual light mesh from the scene or viewport",
    )
    light_type: EnumProperty(
        name="Type",
        items=_LIGHT_ENUM_ITEMS,
        default='HEADLIGHT',
    )
    color: StringProperty(name="Color", default="200,200,100",
                          description="RGB or RGB,Intensity (e.g. 200,200,100 or 20,255,50,8)")
    off_color: StringProperty(name="Off Color", default="",
                              description="Color when light is off (optional, e.g. 1.7,0,0)")
    pitline: BoolProperty(name="Pitline", default=False,
                          description="Light activates in pit lane")
    special: BoolProperty(name="Special", default=False,
                          description="Special light flag (turn signals, etc.)")


class KN5_LightsSceneProperties(bpy.types.PropertyGroup):
    """Scene-level collection of light entries and filter controls."""
    entries: bpy.props.CollectionProperty(type=KN5_LightEntry)
    active_index: IntProperty(
        name="Active Light",
        default=0,
        update=_on_light_active_index_changed
    )
    search_query: StringProperty(
        name="Search",
        default="",
        description="Filter lights by mesh name or type",
    )
    filter_group: EnumProperty(
        name="Group",
        items=[
            ('ALL', "All", "Show all light entries"),
            ('EXTERIOR', "Exterior", "Headlights, brake, turn, fog, DRL, reverse, parking"),
            ('DASH', "Dash", "Cockpit backlight, turn arrows, handbrake, ABS, TC"),
            ('EXTRA', "Extra", "CSP Extra A–F switches"),
        ],
        default='ALL',
    )


class KN5_OT_SelectLightMesh(bpy.types.Operator):
    """Select and focus the chosen light mesh in the 3D Viewport and detail editor."""
    bl_idname = "kn5.select_light_mesh"
    bl_label = "Select Light Mesh in 3D View"
    bl_description = "Selects and highlights the chosen light mesh in the 3D Viewport"
    bl_options = {'REGISTER', 'UNDO'}

    index: IntProperty(name="Index", default=-1)

    def execute(self, context):
        lights_props = getattr(context.scene, "kn5_lights", None)
        if not lights_props:
            return {'CANCELLED'}
        idx = self.index if self.index >= 0 else lights_props.active_index
        if 0 <= idx < len(lights_props.entries):
            if lights_props.active_index != idx:
                lights_props.active_index = idx
            entry = lights_props.entries[idx]
            _select_light_mesh_in_viewport(context, entry)
            return {'FINISHED'}
        return {'CANCELLED'}


def _init_light_entry_from_obj(entry, obj, light_type=None):
    """Populate a KN5_LightEntry from a mesh object and guessed/explicit type."""
    entry.mesh_name = obj.name
    entry.mesh_object = obj
    mat = obj.active_material
    mat_name = mat.name if mat else ""
    lt = light_type or _guess_light_type(obj.name, mat_name)
    entry.light_type = lt
    entry.color = _default_color_for_type(lt)
    if lt == "BRAKE":
        entry.off_color = "1.7,0,0"
    elif lt == "TURN":
        entry.pitline = True
        entry.special = True


class KN5_OT_DetectLightMeshes(bpy.types.Operator):
    """Auto-detect light meshes in the scene and populate the light list."""
    bl_idname = "kn5.detect_light_meshes"
    bl_label = "Auto-Detect Light Meshes"
    bl_description = (
        "Scans light_*, refl/reflector, lamp, dashboard indicators, and GL/emissive meshes "
        "(excludes outer glass lenses and non-light car roles)"
    )
    bl_options = {'REGISTER', 'UNDO'}

    only_prefix: BoolProperty(
        name="Only light_ Prefix",
        default=False,
        description="Only detect mesh objects whose names start with 'light_' (case-insensitive)",
    )

    def execute(self, context):
        lights_props = context.scene.kn5_lights
        existing_names = {e.mesh_name for e in lights_props.entries}

        all_keywords = (
            _HEADLIGHT_KEYWORDS | _HIGHBEAM_KEYWORDS | _PARKING_KEYWORDS |
            (_BRAKE_KEYWORDS - {"rear"}) | _TURN_KEYWORDS | _HAZARD_KEYWORDS |
            _DASH_TURN_KEYWORDS | _DASH_KEYWORDS | _HANDBRAKE_KEYWORDS |
            _ABS_KEYWORDS | _TC_KEYWORDS | _OPENDOORS_KEYWORDS |
            _DRL_KEYWORDS | _FOG_FRONT_KEYWORDS | _FOG_REAR_KEYWORDS |
            _REVERSE_KEYWORDS | _EXTRA_KEYWORDS | _EMITTER_CORE_TOKENS
        )

        lod_tags = ("LOD_B", "LOD_C", "LOD_D", "LODB", "LODC", "LODD")
        found = 0
        sorted_objs = sorted(context.scene.objects, key=lambda o: o.name.lower())
        for obj in sorted_objs:
            if obj.type != 'MESH':
                continue
            up_name = obj.name.upper()
            if any(f"_{t}" in up_name for t in lod_tags) or any(
                any(t in c.name.upper() for t in lod_tags) for c in obj.users_collection
            ):
                continue

            name_lower = obj.name.lower()
            if self.only_prefix and not name_lower.startswith("light_"):
                continue

            mesh_name = obj.name
            if mesh_name in existing_names:
                continue

            mat_name = ""
            shader_match = False
            for slot in obj.material_slots:
                mat = slot.material
                if not mat:
                    continue
                if not mat_name:
                    mat_name = mat.name
                ac = getattr(mat, "assettoCorsa", None)
                if not ac:
                    continue
                shader = getattr(ac, "shader_name", "").lower()
                if shader == "ksbrakedisc":
                    continue
                if shader in _LIGHT_SHADERS or "emissive" in shader or shader == "gl":
                    shader_match = True
                    mat_name = mat.name
                    break

            if _is_non_light_mesh(obj.name, mat_name, obj):
                continue

            is_light_prefixed = name_lower.startswith(("light_", "signal_indicator", "dash_light"))
            wrapped, tokens = _normalize_for_tokens(obj.name + " " + mat_name)
            name_match = _has_light_kw(wrapped, tokens, all_keywords)

            if is_light_prefixed or shader_match or name_match:
                entry = lights_props.entries.add()
                _init_light_entry_from_obj(entry, obj)
                existing_names.add(mesh_name)
                found += 1

        prefix_note = " ('light_' prefix)" if self.only_prefix else ""
        if found == 0:
            self.report({'WARNING'}, f"No new light meshes detected{prefix_note}.")
        else:
            self.report({'INFO'}, f"Detected {found} light mesh(es){prefix_note}.")
        return {'FINISHED'}


def _resolve_car_lights_ini_path(context) -> Optional[str]:
    """Return <car_dir>/data/lights.ini path if car directory can be resolved."""
    data_dir = find_car_data_dir(context)
    if data_dir:
        return os.path.join(data_dir, "lights.ini")
    car_dir = find_car_directory(context)
    if car_dir:
        return os.path.join(car_dir, "data", "lights.ini")
    return None


def _import_lights_from_file(context, filepath: str):
    """Load entries from lights.ini and adjacent extension/ext_config.ini."""
    config = configparser.ConfigParser(inline_comment_prefixes=(';', '#'), strict=False)
    config.optionxform = str
    try:
        config.read(filepath, encoding='utf-8')
    except Exception:
        config.read(filepath, encoding='latin-1')

    lights_props = context.scene.kn5_lights
    lights_props.entries.clear()

    brake_idx = 0
    light_idx = 0

    for section in config.sections():
        sec_upper = section.upper()
        if sec_upper == "HEADER":
            continue

        raw_name = config.get(section, "NAME", fallback="")
        color = config.get(section, "COLOR", fallback="200,200,100").strip()
        off_color = config.get(section, "OFF_COLOR", fallback="").strip()
        pitline = config.get(section, "PITLINE", fallback="0").strip() == "1"
        special = config.get(section, "SPECIAL", fallback="0").strip() == "1"
        is_brake_flag = config.get(section, "BRAKE", fallback="0").strip() == "1"
        is_rev_flag = config.get(section, "REVERSE", fallback="0").strip() == "1"

        if not raw_name:
            continue

        for mname in (p.strip() for p in raw_name.split(",") if p.strip()):
            entry = lights_props.entries.add()
            entry.mesh_name = mname
            entry.mesh_object = context.scene.objects.get(mname)
            entry.color = color
            entry.off_color = off_color
            entry.pitline = pitline
            entry.special = special

            if sec_upper.startswith("BRAKE") or is_brake_flag:
                entry.light_type = 'BRAKE'
                brake_idx += 1
            elif is_rev_flag:
                entry.light_type = 'REVERSE'
                light_idx += 1
            else:
                mat_name = ""
                if entry.mesh_object and entry.mesh_object.active_material:
                    mat_name = entry.mesh_object.active_material.name
                if special or pitline:
                    entry.light_type = 'TURN'
                else:
                    entry.light_type = _guess_light_type(mname, mat_name)
                light_idx += 1

    # Import all CSP [EMISSIVE_*] entries from extension/ext_config.ini
    csp_count = 0
    car_dir = os.path.dirname(os.path.abspath(filepath))
    if os.path.basename(car_dir).lower() == "data":
        car_dir = os.path.dirname(car_dir)
    ext_ini_path = os.path.join(car_dir, "extension", "ext_config.ini")
    if os.path.exists(ext_ini_path):
        csp_cfg = configparser.ConfigParser(inline_comment_prefixes=(';', '#'), strict=False)
        csp_cfg.optionxform = str
        try:
            csp_cfg.read(ext_ini_path, encoding='utf-8')
        except Exception:
            csp_cfg.read(ext_ini_path, encoding='latin-1')

        mesh_to_entry = {e.mesh_name: e for e in lights_props.entries}
        csp_prefix_map = [
            ("EMISSIVE_HEADLIGHT_", "HEADLIGHT"),
            ("EMISSIVE_HIGHBEAM_", "HIGHBEAM"),
            ("EMISSIVE_PARKING_LIGHTS_", "PARKING"),
            ("EMISSIVE_DRL_", "DRL"),
            ("EMISSIVE_FOG_LIGHTS_", "FOG_FRONT"),
            ("EMISSIVE_FOG_FRONT_", "FOG_FRONT"),
            ("EMISSIVE_FOG_REAR_", "FOG_REAR"),
            ("EMISSIVE_BRAKE_", "BRAKE"),
            ("EMISSIVE_REVERSE_", "REVERSE"),
            ("EMISSIVE_TURNSIGNAL_", "TURN"),
            ("EMISSIVE_HAZARD_", "HAZARD"),
            ("EMISSIVE_OPENDOORS_", "OPENDOORS"),
            ("EMISSIVE_DASH_", "DASH"),
            ("EMISSIVE_HANDBRAKE_", "HANDBRAKE"),
            ("EMISSIVE_ABS_", "ABS"),
            ("EMISSIVE_TRACTIONCONTROL_", "TRACTIONCONTROL"),
            ("EMISSIVE_EXTRA_A_", "EXTRA_A"),
            ("EMISSIVE_EXTRA_B_", "EXTRA_B"),
            ("EMISSIVE_EXTRA_C_", "EXTRA_C"),
            ("EMISSIVE_EXTRA_D_", "EXTRA_D"),
            ("EMISSIVE_EXTRA_E_", "EXTRA_E"),
            ("EMISSIVE_EXTRA_F_", "EXTRA_F"),
        ]

        for sec in csp_cfg.sections():
            sec_up = sec.upper()
            matched_type = None
            for prefix, l_type in csp_prefix_map:
                if sec_up.startswith(prefix):
                    matched_type = l_type
                    break
            if not matched_type:
                continue

            m_names = csp_cfg.get(sec, "NAME", fallback="")
            color_val = csp_cfg.get(sec, "COLOR", fallback="").strip()
            loc_val = csp_cfg.get(sec, "LOCATION", fallback="").strip().upper()
            if matched_type == "FOG_FRONT" and csp_cfg.get(sec, "ACT_AS_EXTRA_B", fallback="0").strip() == "1":
                matched_type = "FOG_REAR"

            for item in m_names.split(","):
                clean_m = item.strip()
                if not clean_m:
                    continue
                eff_type = matched_type
                if matched_type == "TURN" and (loc_val == "NONE" or any(k in clean_m.lower() for k in _DASH_TURN_KEYWORDS)):
                    eff_type = "DASH_TURN"

                if clean_m in mesh_to_entry:
                    mesh_to_entry[clean_m].light_type = eff_type
                    if color_val:
                        mesh_to_entry[clean_m].color = color_val
                else:
                    new_e = lights_props.entries.add()
                    new_e.mesh_name = clean_m
                    new_e.mesh_object = context.scene.objects.get(clean_m)
                    new_e.light_type = eff_type
                    new_e.color = color_val if color_val else _default_color_for_type(eff_type)
                    mesh_to_entry[clean_m] = new_e
                    csp_count += 1

    return len(lights_props.entries), brake_idx, light_idx, csp_count


def _object_world_center(obj):
    """Return world position, falling back to mesh bounding-box center when origin is at (0,0,0)."""
    if not obj:
        return mathutils.Vector((0.0, 0.0, 0.0))
    trans = obj.matrix_world.translation
    if abs(trans.x) > 1e-4 or abs(trans.y) > 1e-4:
        return trans
    if obj.type == 'MESH' and obj.data and len(obj.data.vertices) > 0:
        pts = [obj.matrix_world @ mathutils.Vector(c) for c in obj.bound_box]
        return sum(pts, mathutils.Vector((0.0, 0.0, 0.0))) / len(pts)
    return trans


def _export_lights_to_file(context, filepath: str):
    """Write lights.ini and all CSP [EMISSIVE_*] sections to extension/ext_config.ini."""
    lights_props = context.scene.kn5_lights
    lines = [
        "[HEADER]",
        "VERSION=3",
        "FLASHING_BLINK_TIME=0.5",
        "FLASHING_REPEAT=8",
        "",
    ]

    brake_idx = 0
    light_idx = 0
    csp_groups = {k: [] for k in _LIGHT_TYPE_SPECS}

    for entry in lights_props.entries:
        mesh_name = entry.mesh_name.strip() or (entry.mesh_object.name if entry.mesh_object else "")
        if not mesh_name:
            continue
        lt = entry.light_type
        spec = _LIGHT_TYPE_SPECS.get(lt, _LIGHT_TYPE_SPECS['HEADLIGHT'])
        rgb3 = _format_rgb3(entry.color, spec["color"])

        if lt in csp_groups:
            csp_groups[lt].append(entry)

        vanilla_sec = spec.get("vanilla")
        if vanilla_sec == 'BRAKE':
            lines.append(f"[BRAKE_{brake_idx}]")
            brake_idx += 1
            lines.append(f"NAME={mesh_name}")
            lines.append(f"COLOR={rgb3}")
            if entry.off_color:
                lines.append(f"OFF_COLOR={entry.off_color}")
            lines.append("")
        elif vanilla_sec == 'LIGHT':
            lines.append(f"[LIGHT_{light_idx}]")
            light_idx += 1
            lines.append(f"NAME={mesh_name}")
            lines.append(f"COLOR={rgb3}")
            if entry.off_color:
                lines.append(f"OFF_COLOR={entry.off_color}")
            if lt == 'TURN' or entry.pitline:
                lines.append("PITLINE=1")
            if lt == 'TURN' or entry.special:
                lines.append("SPECIAL=1")
            lines.append("")

    os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
    with open(filepath, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    # Build CSP ext_config.ini sections for all CSP-managed types
    csp_types_active = any(
        csp_groups[k] for k in _LIGHT_TYPE_SPECS
        if k not in ('HEADLIGHT', 'BRAKE')
    )
    csp_count = 0
    if csp_types_active:
        car_dir = find_car_directory(context)
        if not car_dir:
            car_dir = os.path.dirname(os.path.abspath(filepath))
            if os.path.basename(car_dir).lower() == "data":
                car_dir = os.path.dirname(car_dir)
        ext_dir = os.path.join(car_dir, "extension")
        os.makedirs(ext_dir, exist_ok=True)
        ext_ini_path = os.path.join(ext_dir, "ext_config.ini")

        csp_blocks = [
            "; ==============================================================================",
            "; CSP LIGHTS & EMISSIVES (Generated by KN5 Studio)",
            "; ==============================================================================",
        ]

        # 1. Exterior Turn Signals (Left / Right, Front / Side / Back)
        idx_l = 0
        idx_r = 0
        turn_entries = csp_groups['TURN']
        if turn_entries:
            left_front, left_side, left_rear = [], [], []
            right_front, right_side, right_rear = [], [], []
            for te in turn_entries:
                mname = te.mesh_name.strip() or (te.mesh_object.name if te.mesh_object else "")
                up = mname.upper()
                obj = te.mesh_object or context.scene.objects.get(mname)
                wc = _object_world_center(obj)
                pos_x = wc.x
                pos_y = wc.y
                is_left = ("LEFT" in up or "_LF" in up or "_LR" in up or "SOL" in up or "_L_" in up or up.endswith(("_L", ".L")) or pos_x > 0.05)
                is_side = ("WING" in up or "SIDE" in up or "CAMURLUK" in up or (abs(pos_y) < 1.1 and abs(pos_x) > 0.5))
                is_rear = ("REAR" in up or "BACK" in up or "ARKA" in up or "_LR" in up or "_RR" in up or pos_y > 1.1)
                target_list = (left_rear if is_rear else (left_side if is_side else left_front)) if is_left else \
                              (right_rear if is_rear else (right_side if is_side else right_front))
                if mname and mname not in target_list:
                    target_list.append(mname)

            turn_color = _format_rgba4(turn_entries[0].color, _LIGHT_TYPE_SPECS['TURN']["csp_intensity"], _LIGHT_TYPE_SPECS['TURN']["color"])
            for loc_tag, m_list in [("FRONT", left_front), ("SIDE", left_side), ("BACK", left_rear)]:
                if m_list:
                    csp_blocks.extend([
                        f"[EMISSIVE_TURNSIGNAL_LEFT_{idx_l}]",
                        f"NAME = {', '.join(m_list)}",
                        f"COLOR = {turn_color}",
                        "LAG = 0.1",
                        "SIMULATE_HEATING = 0",
                        f"LOCATION = {loc_tag}\n",
                    ])
                    idx_l += 1
                    csp_count += len(m_list)
            for loc_tag, m_list in [("FRONT", right_front), ("SIDE", right_side), ("BACK", right_rear)]:
                if m_list:
                    csp_blocks.extend([
                        f"[EMISSIVE_TURNSIGNAL_RIGHT_{idx_r}]",
                        f"NAME = {', '.join(m_list)}",
                        f"COLOR = {turn_color}",
                        "LAG = 0.1",
                        "SIMULATE_HEATING = 0",
                        f"LOCATION = {loc_tag}\n",
                    ])
                    idx_r += 1
                    csp_count += len(m_list)

        # 2. Dashboard / Cockpit Turn Signal Indicators (Left / Right, LOCATION=NONE, CAST_LIGHT=0)
        dash_turn_entries = csp_groups['DASH_TURN']
        if dash_turn_entries:
            dt_left, dt_right = [], []
            xs = []
            for de in dash_turn_entries:
                mname = de.mesh_name.strip() or (de.mesh_object.name if de.mesh_object else "")
                obj = de.mesh_object or context.scene.objects.get(mname)
                if obj:
                    xs.append(_object_world_center(obj).x)
            center_x = sum(xs) / len(xs) if xs else 0.345
            for de in dash_turn_entries:
                mname = de.mesh_name.strip() or (de.mesh_object.name if de.mesh_object else "")
                up = mname.upper()
                obj = de.mesh_object or context.scene.objects.get(mname)
                pos_x = _object_world_center(obj).x if obj else center_x
                if "LEFT" in up or "SOL" in up or up.endswith(("_L", ".L")):
                    is_left = True
                elif "RIGHT" in up or "SAG" in up or up.endswith(("_R", ".R")):
                    is_left = False
                else:
                    is_left = pos_x >= center_x
                (dt_left if is_left else dt_right).append(mname)

            dt_spec = _LIGHT_TYPE_SPECS['DASH_TURN']
            dt_color = _format_rgba4(dash_turn_entries[0].color, dt_spec["csp_intensity"], dt_spec["color"])
            if dt_left:
                csp_blocks.extend([
                    f"[EMISSIVE_TURNSIGNAL_LEFT_{idx_l}]",
                    f"NAME = {', '.join(dt_left)}",
                    f"COLOR = {dt_color}",
                    "LAG = 0.05",
                    "SIMULATE_HEATING = 0",
                    "CAST_LIGHT = 0",
                    "TOGGLE_VISIBILITY = 0",
                    "LOCATION = NONE\n",
                ])
                csp_count += len(dt_left)
            if dt_right:
                csp_blocks.extend([
                    f"[EMISSIVE_TURNSIGNAL_RIGHT_{idx_r}]",
                    f"NAME = {', '.join(dt_right)}",
                    f"COLOR = {dt_color}",
                    "LAG = 0.05",
                    "SIMULATE_HEATING = 0",
                    "CAST_LIGHT = 0",
                    "TOGGLE_VISIBILITY = 0",
                    "LOCATION = NONE\n",
                ])
                csp_count += len(dt_right)

        # 3. All other standard CSP light types emitted uniformly via _LIGHT_TYPE_SPECS
        simple_csp_order = (
            'HIGHBEAM', 'PARKING', 'DRL', 'FOG_FRONT', 'FOG_REAR', 'REVERSE',
            'HAZARD', 'OPENDOORS', 'DASH', 'HANDBRAKE', 'ABS', 'TRACTIONCONTROL',
            'EXTRA_A', 'EXTRA_B', 'EXTRA_C', 'EXTRA_D', 'EXTRA_E', 'EXTRA_F',
        )
        for lt_key in simple_csp_order:
            entries_for_type = csp_groups.get(lt_key, [])
            if not entries_for_type:
                continue
            spec = _LIGHT_TYPE_SPECS[lt_key]
            names = [e.mesh_name.strip() or (e.mesh_object.name if e.mesh_object else "") for e in entries_for_type]
            clean_names = [n for n in names if n]
            if not clean_names:
                continue
            rgba = _format_rgba4(entries_for_type[0].color, spec["csp_intensity"], spec["color"])
            csp_blocks.append(f"[{spec['csp_prefix']}0]")
            csp_blocks.append(f"NAME = {', '.join(clean_names)}")
            csp_blocks.append(f"COLOR = {rgba}")
            csp_blocks.append("LAG = 0.05" if spec["group"] == 'DASH' else "LAG = 0.1")
            csp_blocks.append("SIMULATE_HEATING = 0")
            if spec.get("cast_light", 1) == 0:
                csp_blocks.append("CAST_LIGHT = 0")
            if spec.get("location"):
                csp_blocks.append(f"LOCATION = {spec['location']}")
            for extra_line in spec.get("extra_lines", ()):
                csp_blocks.append(extra_line)
            csp_blocks.append("")
            csp_count += len(clean_names)

        existing_ext = ""
        if os.path.exists(ext_ini_path):
            with open(ext_ini_path, "r", encoding="utf-8", errors="ignore") as ef:
                existing_ext = ef.read()

        managed_prefixes = (
            "[EMISSIVE_TURNSIGNAL_",
            "[EMISSIVE_HIGHBEAM_",
            "[EMISSIVE_PARKING_LIGHTS_",
            "[EMISSIVE_REVERSE_",
            "[EMISSIVE_DRL_",
            "[EMISSIVE_FOG_",
            "[EMISSIVE_HAZARD_",
            "[EMISSIVE_OPENDOORS_",
            "[EMISSIVE_DASH_",
            "[EMISSIVE_HANDBRAKE_",
            "[EMISSIVE_ABS_",
            "[EMISSIVE_TRACTIONCONTROL_",
            "[EMISSIVE_EXTRA_A_",
            "[EMISSIVE_EXTRA_B_",
            "[EMISSIVE_EXTRA_C_",
            "[EMISSIVE_EXTRA_D_",
            "[EMISSIVE_EXTRA_E_",
            "[EMISSIVE_EXTRA_F_",
            "; ==============================================================================",
            "; CSP LIGHTS & EMISSIVES",
            "; CSP TURN SIGNALS",
        )
        cleaned_ext_lines = []
        skipping = False
        for eline in existing_ext.splitlines():
            trimmed = eline.strip()
            if any(trimmed.startswith(p) for p in managed_prefixes):
                skipping = True
                continue
            elif trimmed.startswith("[") and skipping:
                skipping = False
            if not skipping:
                cleaned_ext_lines.append(eline)

        base_ext_text = "\n".join(cleaned_ext_lines).rstrip()
        final_ext_text = (base_ext_text + "\n\n" if base_ext_text else "") + "\n".join(csp_blocks) + "\n"
        with open(ext_ini_path, "w", encoding="utf-8") as ef:
            ef.write(final_ext_text)

    return brake_idx, light_idx, csp_count


class KN5_OT_QuickLoadLights(bpy.types.Operator):
    """Load data/lights.ini and extension/ext_config.ini from the active car folder in 1 click."""
    bl_idname = "kn5.quick_load_lights"
    bl_label = "Load Car Lights"
    bl_description = "Instantly loads lights.ini and CSP ext_config.ini lights from the active car folder"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        path = _resolve_car_lights_ini_path(context)
        if not path or not os.path.exists(path):
            self.report({'WARNING'}, "data/lights.ini not found in active car folder. Use Import... to browse.")
            return {'CANCELLED'}
        total, brk, lgt, csp = _import_lights_from_file(context, path)
        self.report({'INFO'}, f"Loaded {total} light(s) ({brk} brake, {lgt} light, {csp} CSP) from active car.")
        return {'FINISHED'}


class KN5_OT_QuickSaveLights(bpy.types.Operator):
    """Save current light list directly to data/lights.ini and extension/ext_config.ini in 1 click."""
    bl_idname = "kn5.quick_save_lights"
    bl_label = "Save Car Lights"
    bl_description = "Instantly writes lights.ini and CSP ext_config.ini into the active car folder"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        lights_props = context.scene.kn5_lights
        if len(lights_props.entries) == 0:
            self.report({'WARNING'}, "No light entries to save. Run Auto-Detect or Load first.")
            return {'CANCELLED'}
        path = _resolve_car_lights_ini_path(context)
        if not path:
            self.report({'WARNING'}, "Active car data/ folder not detected. Use Export... to choose path.")
            return {'CANCELLED'}
        brk, lgt, csp = _export_lights_to_file(context, path)
        csp_info = f" + {csp} CSP" if csp else ""
        self.report({'INFO'}, f"Saved {brk} brake + {lgt} light{csp_info} → {path}")
        return {'FINISHED'}


class KN5_OT_ImportLightsINI(bpy.types.Operator, ImportHelper):
    """Import an existing lights.ini (and ext_config.ini) and populate the light entry list."""
    bl_idname = "kn5.import_lights_ini"
    bl_label = "Import lights.ini"
    bl_description = "Reads an existing lights.ini and CSP ext_config.ini into the editor"
    bl_options = {'REGISTER', 'UNDO'}

    filename_ext = ".ini"
    filter_glob: StringProperty(default="*.ini", options={'HIDDEN'})

    def execute(self, context):
        if not os.path.exists(self.filepath):
            self.report({'ERROR'}, f"File not found: {self.filepath}")
            return {'CANCELLED'}
        total, brk, lgt, csp = _import_lights_from_file(context, self.filepath)
        self.report({'INFO'}, f"Imported {total} light entries ({brk} brake, {lgt} light, {csp} CSP).")
        return {'FINISHED'}


class KN5_OT_ExportLightsINI(bpy.types.Operator, ExportHelper):
    """Export the current light list to a lights.ini (and CSP ext_config.ini) file."""
    bl_idname = "kn5.export_lights_ini"
    bl_label = "Export lights.ini"
    bl_description = "Writes light entries to Assetto Corsa lights.ini and CSP ext_config.ini"
    bl_options = {'REGISTER', 'UNDO'}

    filename_ext = ".ini"
    filter_glob: StringProperty(default="*.ini", options={'HIDDEN'})
    filename: StringProperty(default="lights")

    def invoke(self, context, event):
        data_dir = find_car_data_dir(context)
        if data_dir:
            self.filepath = os.path.join(data_dir, "lights.ini")
        elif bpy.data.filepath:
            self.filepath = os.path.join(os.path.dirname(bpy.data.filepath), "lights.ini")
        else:
            self.filepath = "lights.ini"
        self.filename = "lights"
        return ExportHelper.invoke(self, context, event)

    def execute(self, context):
        if os.path.basename(self.filepath).casefold() != "lights.ini":
            self.report({'ERROR'}, "Assetto Corsa expects this file to be named lights.ini. Choose that exact filename in the car's data folder.")
            return {'CANCELLED'}

        lights_props = context.scene.kn5_lights
        if len(lights_props.entries) == 0:
            self.report({'WARNING'}, "No light entries to export. Use Auto-Detect first.")
            return {'CANCELLED'}

        brake_idx, light_idx, csp_count = _export_lights_to_file(context, self.filepath)
        csp_info = f" (+ {csp_count} CSP ext_config.ini entries)" if csp_count else ""
        self.report({'INFO'}, f"Exported lights.ini: {brake_idx} brake + {light_idx} light entries{csp_info} → {self.filepath}")
        return {'FINISHED'}


class KN5_OT_AddLightEntry(bpy.types.Operator):
    """Add selected viewport mesh(es) or a blank entry to the light list."""
    bl_idname = "kn5.add_light_entry"
    bl_label = "Add Light Entry"
    bl_description = "Adds all selected mesh objects (or a blank entry if none selected) to the light list"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        lights_props = context.scene.kn5_lights
        existing = {e.mesh_name for e in lights_props.entries}
        selected_meshes = [o for o in context.selected_objects if o.type == 'MESH']
        if not selected_meshes and context.active_object and context.active_object.type == 'MESH':
            selected_meshes = [context.active_object]

        added = 0
        for obj in selected_meshes:
            if obj.name in existing:
                continue
            entry = lights_props.entries.add()
            _init_light_entry_from_obj(entry, obj)
            existing.add(obj.name)
            added += 1

        if added == 0 and not selected_meshes:
            lights_props.entries.add()
            lights_props.active_index = len(lights_props.entries) - 1
        elif added > 0:
            lights_props.active_index = len(lights_props.entries) - 1
            self.report({'INFO'}, f"Added {added} mesh(es) to light list.")
        else:
            self.report({'INFO'}, "Selected mesh(es) are already in the light list.")
        return {'FINISHED'}


class KN5_OT_ApplyLightQuickPreset(bpy.types.Operator):
    """Apply a light type and sensible default color to the active light entry in 1 click."""
    bl_idname = "kn5.apply_light_quick_preset"
    bl_label = "Set Light Type Preset"
    bl_options = {'REGISTER', 'UNDO'}

    light_type: StringProperty(name="Light Type", default="HEADLIGHT")

    def execute(self, context):
        lights_props = getattr(context.scene, "kn5_lights", None)
        if not lights_props or not (0 <= lights_props.active_index < len(lights_props.entries)):
            return {'CANCELLED'}
        entry = lights_props.entries[lights_props.active_index]
        lt = self.light_type
        if lt not in _LIGHT_TYPE_SPECS:
            return {'CANCELLED'}
        entry.light_type = lt
        entry.color = _default_color_for_type(lt)
        entry.off_color = "1.7,0,0" if lt == "BRAKE" else ""
        entry.pitline = (lt == "TURN")
        entry.special = (lt == "TURN")
        return {'FINISHED'}


class KN5_OT_SetLightColorPreset(bpy.types.Operator):
    """Set a common RGB light color preset on the active light entry in 1 click."""
    bl_idname = "kn5.set_light_color_preset"
    bl_label = "Set Light Color"
    bl_options = {'REGISTER', 'UNDO'}

    color: StringProperty(name="Color", default="255,220,160")

    def execute(self, context):
        lights_props = getattr(context.scene, "kn5_lights", None)
        if not lights_props or not (0 <= lights_props.active_index < len(lights_props.entries)):
            return {'CANCELLED'}
        lights_props.entries[lights_props.active_index].color = self.color
        return {'FINISHED'}


class KN5_OT_RemoveLightEntry(bpy.types.Operator):
    """Remove the selected light entry."""
    bl_idname = "kn5.remove_light_entry"
    bl_label = "Remove Light Entry"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        lights_props = context.scene.kn5_lights
        idx = lights_props.active_index
        if 0 <= idx < len(lights_props.entries):
            lights_props.entries.remove(idx)
            lights_props.active_index = min(idx, len(lights_props.entries) - 1)
        return {'FINISHED'}


class KN5_OT_ClearLightEntries(bpy.types.Operator):
    """Clear all light entries."""
    bl_idname = "kn5.clear_light_entries"
    bl_label = "Clear All Lights"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        context.scene.kn5_lights.entries.clear()
        context.scene.kn5_lights.active_index = 0
        self.report({'INFO'}, "Cleared all light entries.")
        return {'FINISHED'}


class KN5_OT_SortLightEntries(bpy.types.Operator):
    """Sort light entries alphabetically by mesh name."""
    bl_idname = "kn5.sort_light_entries"
    bl_label = "Sort Lights A-Z"
    bl_description = "Sorts all light entries alphabetically by mesh name"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        lights_props = getattr(context.scene, "kn5_lights", None)
        if not lights_props or len(lights_props.entries) <= 1:
            return {'FINISHED'}

        active_mesh_name = ""
        if 0 <= lights_props.active_index < len(lights_props.entries):
            active_mesh_name = lights_props.entries[lights_props.active_index].mesh_name

        data = []
        for e in lights_props.entries:
            data.append({
                "mesh_name": e.mesh_name,
                "mesh_object": e.mesh_object,
                "light_type": e.light_type,
                "color": e.color,
                "off_color": e.off_color,
                "pitline": e.pitline,
                "special": e.special,
            })

        data.sort(key=lambda x: (x["mesh_name"] or (x["mesh_object"].name if x["mesh_object"] else "")).lower())

        lights_props.entries.clear()
        for idx, d in enumerate(data):
            entry = lights_props.entries.add()
            entry.mesh_name = d["mesh_name"]
            entry.mesh_object = d["mesh_object"]
            entry.light_type = d["light_type"]
            entry.color = d["color"]
            entry.off_color = d["off_color"]
            entry.pitline = d["pitline"]
            entry.special = d["special"]
            if d["mesh_name"] == active_mesh_name:
                lights_props.active_index = idx

        self.report({'INFO'}, f"Sorted {len(lights_props.entries)} light entries alphabetically.")
        return {'FINISHED'}


class KN5_UL_LightEntryList(bpy.types.UIList):
    """UI list for light entries with search/group filtering and green active indicator."""
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {'DEFAULT', 'COMPACT'}:
            row = layout.row(align=True)
            active_obj = context.active_object
            m_text = item.mesh_name or (item.mesh_object.name if item.mesh_object else "")
            is_active_mesh = bool(active_obj and (active_obj.name == m_text or (item.mesh_object and item.mesh_object == active_obj)))

            spec = _LIGHT_TYPE_SPECS.get(item.light_type, _LIGHT_TYPE_SPECS['HEADLIGHT'])
            ic = spec["icon"]
            if is_active_mesh:
                row.label(text="", icon='STRIP_COLOR_04')
            else:
                row.label(text="", icon=ic)

            row.label(text=m_text)
            type_text = spec["label"]
            if is_active_mesh:
                row.label(text=type_text, icon='CHECKMARK')
            else:
                row.label(text=type_text, icon='NONE')
        elif self.layout_type == 'GRID':
            layout.alignment = 'CENTER'
            layout.label(text=item.mesh_name)

    def filter_items(self, context, data, propname):
        items = getattr(data, propname)
        flt_flags = []
        flt_neworder = []

        if not items:
            return flt_flags, flt_neworder

        query = (getattr(data, "search_query", "") or "").strip().lower()
        group = getattr(data, "filter_group", "ALL") or "ALL"

        for item in items:
            m_text = (item.mesh_name or (item.mesh_object.name if item.mesh_object else "")).lower()
            spec = _LIGHT_TYPE_SPECS.get(item.light_type, _LIGHT_TYPE_SPECS['HEADLIGHT'])
            group_ok = (group == "ALL" or spec["group"] == group)
            query_ok = (not query or query in m_text or query in spec["label"].lower() or query in item.light_type.lower())
            flt_flags.append(self.bitflag_filter_item if (group_ok and query_ok) else 0)

        flt_neworder = [
            i[0] for i in sorted(
                enumerate(items),
                key=lambda x: (x[1].mesh_name or (x[1].mesh_object.name if x[1].mesh_object else "")).lower()
            )
        ]

        return flt_flags, flt_neworder



# ---------------------------------------------------------------------------
# Car Texture Sync & Automatic Ambient Occlusion (AO) Baking
# ---------------------------------------------------------------------------

def find_car_directory(context=None, filepath=None):
    """Finds the Assetto Corsa car folder containing skins/ or data/."""
    candidates = []
    if filepath:
        candidates.append(os.path.dirname(os.path.abspath(filepath)))
    if bpy.data.filepath:
        candidates.append(os.path.dirname(os.path.abspath(bpy.data.filepath)))

    for base in candidates:
        curr = base
        for _ in range(4):
            if os.path.exists(os.path.join(curr, "skins")) or os.path.exists(os.path.join(curr, "data")):
                return curr
            parent = os.path.dirname(curr)
            if parent == curr:
                break
            curr = parent

    fallbacks = [
        r"D:\Saved Games\Steam\steamapps\common\assettocorsa\content\cars\2010_symbol",
        r"D:\Saved Games\SteamLibrary\steamapps\common\assettocorsa\content\cars\2010_symbol",
        r"C:\Users\Fatih\Desktop\2010_symbol",
        r"D:\Saved Games\SteamLibrary\steamapps\common\assettocorsa\content\cars\my_custom_car",
        r"C:\Users\Fatih\Desktop\thalia",
        r"D:\Saved Games\SteamLibrary\steamapps\common\assettocorsa\content\cars\thalia",
    ]
    for fb in fallbacks:
        if os.path.exists(os.path.join(fb, "skins")) or os.path.exists(os.path.join(fb, "data")):
            return fb

    return candidates[0] if candidates else None


def sync_textures_to_car_skins(car_dir, texture_names=None):
    """
    Finds textures (e.g. EXT_body.dds) in car_dir and copies/syncs them
    into all subfolders in car_dir/skins/*/.
    Returns (num_synced, list_of_skin_names).
    """
    if not car_dir or not os.path.exists(car_dir):
        return 0, []
    skins_dir = os.path.join(car_dir, "skins")
    if not os.path.exists(skins_dir):
        return 0, []

    skin_folders = [os.path.join(skins_dir, d) for d in os.listdir(skins_dir)
                    if os.path.isdir(os.path.join(skins_dir, d))]
    if not skin_folders:
        return 0, []

    target_names = texture_names or ["EXT_body.dds", "EXT_body.png"]
    available = []
    for t in target_names:
        src = os.path.join(car_dir, t)
        if os.path.exists(src):
            available.append(src)

    tex_dir = os.path.join(car_dir, "texture")
    if os.path.exists(tex_dir):
        for t in target_names:
            src = os.path.join(tex_dir, t)
            if os.path.exists(src) and src not in available:
                available.append(src)

    if not available:
        return 0, []

    import shutil
    synced_count = 0
    synced_skins = []
    for skin_path in skin_folders:
        skin_name = os.path.basename(skin_path)
        copied_any = False
        for src_file in available:
            dest_file = os.path.join(skin_path, os.path.basename(src_file))
            try:
                shutil.copy2(src_file, dest_file)
                synced_count += 1
                copied_any = True
            except Exception as e:
                print(f"Error copying {src_file} to {dest_file}: {e}")
        if copied_any:
            synced_skins.append(skin_name)

    return synced_count, synced_skins


class KN5_OT_SyncCarSkins(bpy.types.Operator):
    """Synchronize car body textures (EXT_body.dds) to all skin subfolders."""
    bl_idname = "kn5.sync_car_skins"
    bl_label = "Sync Textures to Skins"
    bl_description = "Automatically copies EXT_body.dds from car folder into all skins/*/ folders so changes appear in game/showroom immediately"
    bl_options = {'REGISTER', 'UNDO'}

    car_directory: StringProperty(
        name="Car Directory",
        description="Path to car directory (leave empty to auto-detect from .blend file)",
        default="",
        subtype='DIR_PATH'
    )

    def execute(self, context):
        car_dir = self.car_directory.strip() or find_car_directory(context)
        if not car_dir or not os.path.exists(car_dir):
            self.report({'ERROR'}, "Could not locate Assetto Corsa car directory (ensure file is saved in car folder).")
            return {'CANCELLED'}

        count, skins = sync_textures_to_car_skins(car_dir)
        if count > 0:
            self.report({'INFO'}, f"Synced {count} texture(s) across {len(skins)} skin(s): {', '.join(skins[:5])}")
            return {'FINISHED'}
        else:
            self.report({'WARNING'}, f"Found skins folder, but no EXT_body.dds found in {car_dir} to sync.")
            return {'CANCELLED'}


class KN5_OT_BakeCarAO(bpy.types.Operator):
    """Automatically bake Ambient Occlusion for all car body panels and sync to all skins."""
    bl_idname = "kn5.bake_car_ao"
    bl_label = "Auto-Bake Car Body AO"
    bl_description = "Bakes full Ambient Occlusion for all body panels using Cycles, converts to DDS, and syncs to all skins"
    bl_options = {'REGISTER', 'UNDO'}

    resolution: EnumProperty(
        name="Resolution",
        items=[
            ("1024", "1024 x 1024", "Fast 1K resolution"),
            ("2048", "2048 x 2048", "Standard 2K resolution (Recommended)"),
            ("4096", "4096 x 4096", "Ultra High 4K resolution"),
        ],
        default="2048"
    )
    samples: IntProperty(name="Cycles Samples", default=24, min=4, max=128)
    margin: IntProperty(name="Bake Margin (px)", default=8, min=0, max=32)
    auto_sync_skins: BoolProperty(name="Auto-Sync to Skins", default=True, description="Immediately copy to all skins/*/EXT_body.dds")
    fill_white: BoolProperty(name="Fill Background White", default=True, description="Sets unmapped/background pixels to white to prevent black artifacts")

    def execute(self, context):
        # 1. Identify target body material and objects
        active_mat = getattr(context, "material", None)
        target_mat_name = "EXT_body"
        if active_mat and "body" in active_mat.name.lower():
            target_mat_name = active_mat.name

        body_objs = []
        for obj in context.scene.objects:
            if obj.type == 'MESH':
                for slot in obj.material_slots:
                    if slot.material and slot.material.name == target_mat_name:
                        body_objs.append(obj)
                        break

        if not body_objs:
            if active_mat:
                for obj in context.scene.objects:
                    if obj.type == 'MESH' and any(s.material == active_mat for s in obj.material_slots):
                        body_objs.append(obj)
            if not body_objs:
                body_objs = [o for o in context.selected_objects if o.type == 'MESH']

        if not body_objs:
            self.report({'ERROR'}, f"No objects found using material '{target_mat_name}' or active material.")
            return {'CANCELLED'}

        # 2. Setup image for baking
        res = int(self.resolution)
        img_name = f"{target_mat_name}.dds"
        bake_img = bpy.data.images.get(img_name)
        if not bake_img or bake_img.size[0] != res or bake_img.size[1] != res:
            if bake_img:
                bpy.data.images.remove(bake_img)
            bake_img = bpy.data.images.new(img_name, width=res, height=res, alpha=True)

        # 3. Inject temp texture node into target materials
        target_materials = set()
        for o in body_objs:
            for s in o.material_slots:
                if s.material:
                    target_materials.add(s.material)

        temp_nodes = []
        for m in target_materials:
            if hasattr(m, "use_nodes"):
                m.use_nodes = True
            if m.node_tree:
                t_node = m.node_tree.nodes.new('ShaderNodeTexImage')
                t_node.name = "__KN5_AO_BAKE__"
                t_node.image = bake_img
                m.node_tree.nodes.active = t_node
                temp_nodes.append((m, t_node))

        # 4. Configure selection and render engine
        for o in context.selected_objects:
            o.select_set(False)
        for o in body_objs:
            o.select_set(True)
        context.view_layer.objects.active = body_objs[0]

        scene = context.scene
        orig_engine = scene.render.engine
        scene.render.engine = 'CYCLES'
        scene.cycles.bake_type = 'AO'
        scene.cycles.samples = self.samples
        scene.render.bake.margin = self.margin

        try:
            self.report({'INFO'}, f"Baking AO for {len(body_objs)} objects at {res}x{res}...")
            bpy.ops.object.bake(type='AO')
        except Exception as e:
            for m, t_node in temp_nodes:
                if m.node_tree and t_node.name in m.node_tree.nodes:
                    m.node_tree.nodes.remove(t_node)
            scene.render.engine = orig_engine
            self.report({'ERROR'}, f"Bake failed: {e}")
            return {'CANCELLED'}

        for m, t_node in temp_nodes:
            if m.node_tree and t_node.name in m.node_tree.nodes:
                m.node_tree.nodes.remove(t_node)
        scene.render.engine = orig_engine

        # 5. Post-process pixels
        pixels = list(bake_img.pixels)
        if self.fill_white:
            num_px = res * res
            for i in range(num_px):
                idx = i * 4
                r, g, b, a = pixels[idx], pixels[idx+1], pixels[idx+2], pixels[idx+3]
                if a < 0.01 or (r < 0.001 and g < 0.001 and b < 0.001):
                    pixels[idx] = 1.0
                    pixels[idx+1] = 1.0
                    pixels[idx+2] = 1.0
                    pixels[idx+3] = 1.0
                else:
                    pixels[idx+3] = 1.0
            bake_img.pixels = pixels

        # 6. Convert to DDS bytes and save
        dds_bytes = rgba_pixels_to_bgra_dds(pixels, res, res)
        car_dir = find_car_directory(context)
        if car_dir:
            out_dds = os.path.join(car_dir, f"{target_mat_name}.dds")
            try:
                with open(out_dds, "wb") as f:
                    f.write(dds_bytes)
            except Exception as e:
                print(f"Failed to write {out_dds}: {e}")

            tex_dir = os.path.join(car_dir, "texture")
            if os.path.exists(tex_dir):
                out_tex_dds = os.path.join(tex_dir, f"{target_mat_name}.dds")
                try:
                    with open(out_tex_dds, "wb") as f:
                        f.write(dds_bytes)
                except Exception:
                    pass

            if self.auto_sync_skins:
                sync_textures_to_car_skins(car_dir, [f"{target_mat_name}.dds"])

        # Update AC material slot
        target_mat = bpy.data.materials.get(target_mat_name)
        if target_mat:
            ac = getattr(target_mat, "assettoCorsa", None)
            if ac:
                found_slot = False
                for slot in ac.texture_slots:
                    if slot.slot_name == "txDiffuse":
                        slot.image = bake_img
                        slot.override_filename = f"{target_mat_name}.dds"
                        found_slot = True
                        break
                if not found_slot:
                    s = ac.texture_slots.add()
                    s.slot_name = "txDiffuse"
                    s.image = bake_img
                    s.override_filename = f"{target_mat_name}.dds"

        self.report({'INFO'}, f"Successfully baked AO ({res}x{res}) for {len(body_objs)} parts and synced to skins!")
        return {'FINISHED'}


class KN5_OT_CreateCleanPaint(bpy.types.Operator):
    """Instantly creates a solid clean paint texture without baking and syncs to all skins."""
    bl_idname = "kn5.create_clean_paint"
    bl_label = "Create Clean Solid Paint"
    bl_description = "Instantly clears all black artifacts by generating a solid neutral base texture and syncing to all skins"
    bl_options = {'REGISTER', 'UNDO'}

    color: FloatVectorProperty(
        name="Paint Color",
        subtype='COLOR',
        size=4,
        default=(1.0, 1.0, 1.0, 1.0),
        min=0.0, max=1.0,
        description="Base color for clean paint"
    )

    def execute(self, context):
        res = 2048
        pixels = list(self.color) * (res * res)
        dds_bytes = rgba_pixels_to_bgra_dds(pixels, res, res)
        car_dir = find_car_directory(context)
        if not car_dir:
            self.report({'ERROR'}, "Could not locate Assetto Corsa car directory.")
            return {'CANCELLED'}

        out_dds = os.path.join(car_dir, "EXT_body.dds")
        try:
            with open(out_dds, "wb") as f:
                f.write(dds_bytes)
        except Exception as e:
            self.report({'ERROR'}, f"Failed to save {out_dds}: {e}")
            return {'CANCELLED'}

        tex_dir = os.path.join(car_dir, "texture")
        if os.path.exists(tex_dir):
            try:
                with open(os.path.join(tex_dir, "EXT_body.dds"), "wb") as f:
                    f.write(dds_bytes)
            except Exception:
                pass

        count, skins = sync_textures_to_car_skins(car_dir, ["EXT_body.dds"])
        self.report({'INFO'}, f"Clean paint generated and synced to {count} skin(s)!")
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Object Renaming & Assetto Corsa Naming Checklist Tools
# ---------------------------------------------------------------------------

class KN5_OT_QuickRenameRole(bpy.types.Operator):
    """Assign standard Assetto Corsa name/role to selected object(s)."""
    bl_idname = "kn5.quick_rename_role"
    bl_label = "Assign AC Role Name"
    bl_description = "Renames the active object to the standard Assetto Corsa object/dummy name"
    bl_options = {'REGISTER', 'UNDO'}

    role_name: StringProperty(name="Role Name", default="COCKPIT_HR")

    def execute(self, context):
        obj = context.active_object
        if not obj:
            self.report({'ERROR'}, "Please select an object first.")
            return {'CANCELLED'}

        old_name = obj.name
        obj.name = self.role_name
        self.report({'INFO'}, f"Renamed '{old_name}' -> '{obj.name}'")
        return {'FINISHED'}


class KN5_OT_SmartAutoRename(bpy.types.Operator):
    """Smart scan and auto-rename objects to standard Assetto Corsa naming conventions."""
    bl_idname = "kn5.smart_auto_rename"
    bl_label = "Smart Auto-Rename Objects"
    bl_description = "Intelligently scans scene objects and assigns standard AC names (Wheels, Cockpit, Steer, Glass, Mirrors, Body) based on geometry and keywords"
    bl_options = {'REGISTER', 'UNDO'}

    scope: EnumProperty(
        name="Scope",
        items=[
            ('SELECTED', "Selected Objects Only", "Only scan and rename currently selected objects"),
            ('ALL', "All Scene Objects", "Scan all objects in the scene"),
        ],
        default='ALL'
    )
    rename_wheels: BoolProperty(name="Rename Wheels & Rims", default=True)
    rename_cockpit: BoolProperty(name="Rename Cockpit & Steering", default=True)
    rename_glass: BoolProperty(name="Rename Glass & Windows", default=True)
    rename_mirrors: BoolProperty(name="Rename Mirrors", default=True)
    rename_body: BoolProperty(name="Rename Body & Panels", default=True)

    def execute(self, context):
        target_objs = context.selected_objects if (self.scope == 'SELECTED' and context.selected_objects) else list(context.scene.objects)
        renamed_count = 0

        def get_world_pos(o):
            if hasattr(o, "matrix_world"):
                return o.matrix_world.translation
            return o.location

        # Compute dynamic center from wheel/susp candidates in target objects
        wheel_candidates = [
            o for o in target_objs
            if any(k in o.name.lower() for k in ['wheel', 'llanta', 'rim', 'tire', 'tyre', 'rueda', 'freno', 'disc', 'disk', 'caliper', 'susp'])
        ]
        if wheel_candidates:
            w_ys = [get_world_pos(o).y for o in wheel_candidates]
            w_xs = [get_world_pos(o).x for o in wheel_candidates]
            center_y = (min(w_ys) + max(w_ys)) / 2.0
            center_x = (min(w_xs) + max(w_xs)) / 2.0
        else:
            center_y = 0.0
            center_x = 0.0

        for obj in target_objs:
            n = obj.name.lower()
            pos = get_world_pos(obj)
            new_name = None

            # 1. Steering wheel
            if self.rename_cockpit and any(k in n for k in ['volante', 'steering', 'steer_wheel', 'steer_mesh', 'int_volante', 'direksiyon']) and 'steer_hr' not in n:
                new_name = "STEER_HR"

            # 2. Cockpit / Interior
            elif self.rename_cockpit and any(k in n for k in ['interior', 'cockpit', 'salpicadero', 'dashboard', 'int_cockpit']) and 'cockpit_hr' not in n and 'steer' not in n:
                if obj.type == 'EMPTY':
                    new_name = "COCKPIT_HR"
                else:
                    new_name = "GEO_COCKPIT_HR"

            # 3. Wheels / Rims / Tyres / Discs
            elif self.rename_wheels and any(k in n for k in ['wheel', 'llanta', 'rim', 'tire', 'tyre', 'rueda', 'freno', 'disc', 'disk', 'caliper', 'kaliper', 'susp']):
                # In Blender coordinate system: -Y is Front, +Y is Rear
                # Facing -Y from behind: +X is Left, -X is Right
                is_front = pos.y < center_y
                is_left = pos.x > center_x

                # Check corner tags in name
                if any(tag in n for tag in ['_lf', '_fl', ' lf', ' fl']) or n.endswith(('lf', 'fl')):
                    is_front, is_left = True, True
                elif any(tag in n for tag in ['_rf', '_fr', ' rf', ' fr']) or n.endswith(('rf', 'fr')):
                    is_front, is_left = True, False
                elif any(tag in n for tag in ['_lr', '_rl', '_bl', ' lr', ' rl', ' bl']) or n.endswith(('lr', 'rl', 'bl')):
                    is_front, is_left = False, True
                elif any(tag in n for tag in ['_rr', '_br', ' rr', ' br']) or n.endswith(('rr', 'br')):
                    is_front, is_left = False, False
                else:
                    if any(k in n for k in ['delantera', 'delant', 'front', 'avant', 'vorne', '_on_', 'on_']):
                        is_front = True
                    elif any(k in n for k in ['trasera', 'tras', 'rear', 'back', 'arriere', 'heck', '_arka_', 'arka_']):
                        is_front = False

                    if any(k in n for k in ['izq', 'izqda', 'left', 'sinistra', 'gauche', 'links', 'sol', '_l_']):
                        is_left = True
                    elif any(k in n for k in ['der', 'derecha', 'right', 'destra', 'droite', 'rechts', 'sag', 'sağ', '_r_']):
                        is_left = False

                prefix = "LF" if (is_front and is_left) else ("RF" if (is_front and not is_left) else ("LR" if (not is_front and is_left) else "RR"))

                if any(k in n for k in ['blur', 'flou']):
                    if any(k in n for k in ['tyre', 'tire']):
                        new_name = f"TYRE_BLUR_{prefix}"
                    else:
                        new_name = f"RIM_BLUR_{prefix}"
                elif any(k in n for k in ['rim', 'llanta']):
                    new_name = f"RIM_{prefix}"
                elif any(k in n for k in ['caliper', 'kaliper', 'pinza']):
                    new_name = f"CALIPER_{prefix}"
                elif any(k in n for k in ['disc', 'disk', 'rotor', 'freno', 'brake']):
                    new_name = f"DISC_{prefix}"
                elif any(k in n for k in ['susp', 'amortiguador']):
                    new_name = f"SUSP_{prefix}"
                elif any(k in n for k in ['tyre', 'tire']):
                    new_name = f"TYRE_{prefix}"
                else:
                    new_name = f"WHEEL_{prefix}"

            # 4. Mirrors
            elif self.rename_mirrors and any(k in n for k in ['mirror', 'espejo', 'retrovisor', 'ayna']):
                if pos.x > 0.2 or any(k in n for k in ['izq', 'left', 'izqda', 'sol', '_l_']):
                    new_name = "MIRROR_L"
                elif pos.x < -0.2 or any(k in n for k in ['dch', 'der', 'right', 'derecha', 'sag', 'sağ', '_r_']):
                    new_name = "MIRROR_R"
                else:
                    new_name = "MIRROR_C"

            # 5. Glass / Windows
            elif self.rename_glass and any(k in n for k in ['cristal', 'glass', 'window', 'parabrisas', 'luneta', 'cam']):
                if 'int' in n or any(k in n for k in ['interior', 'inside', 'ic_cam', 'iç_cam']):
                    new_name = "INT_GLASS"
                else:
                    new_name = "EXT_GLASS"

            # 6. Body / Chassis
            elif self.rename_body and any(k in n for k in ['chapa', 'body', 'carroceria', 'exterior_body', 'kaporta', 'gövde', 'govde']) and 'door' not in n and 'puerta' not in n and 'kapi' not in n and 'kapı' not in n:
                new_name = "BODY"

            # 7. Bumpers, Hood, Trunk, Wing (Damage & Visuals)
            elif any(k in n for k in ['bumper', 'paragolpes', 'parachoques', 'tampon', 'sto-stange', 'stoßstange']):
                if pos.y < center_y or any(k in n for k in ['front', 'delant', 'on_', '_on_', 'avant', 'vorne']):
                    new_name = "FRONT_BUMPER"
                else:
                    new_name = "REAR_BUMPER"
            elif any(k in n for k in ['hood', 'bonnet', 'capo', 'capot', 'motorhood', 'motor_hood', 'kaput']):
                new_name = "MOTORHOOD"
            elif any(k in n for k in ['trunk', 'boot', 'maletero', 'coffre', 'bagaj']):
                new_name = "TRUNK"
            elif any(k in n for k in ['spoiler', 'aleron', 'spoyler', 'wing']) and 'wing_base' not in n and 'signal' not in n:
                new_name = "WING"

            # 8. Wipers
            elif any(k in n for k in ['wiper', 'limpia', 'essuie', 'silecek']):
                if pos.x > 0.05 or 'left' in n or '_l' in n:
                    new_name = "WIPER_L"
                else:
                    new_name = "WIPER_R"

            # 9. Gauges & Needles
            elif any(k in n for k in ['needle', 'arrow', 'aguja', 'ibre', 'ibre_']):
                if any(k in n for k in ['rpm', 'devir', 'tacho']):
                    new_name = "RPM_NEEDLE"
                elif any(k in n for k in ['speed', 'kmh', 'mph', 'hiz', 'hız']):
                    new_name = "SPEED_NEEDLE"
                elif any(k in n for k in ['fuel', 'benzin', 'yakit', 'yakıt']):
                    new_name = "FUEL_NEEDLE"
                elif any(k in n for k in ['water', 'temp', 'hararet', 'su']):
                    new_name = "WATER_NEEDLE"

            # 10. Exhaust
            elif any(k in n for k in ['exhaust', 'escape', 'auspuff', 'egzoz']) or (n.startswith('tube') or '_tube' in n):
                new_name = "EXHAUST_0"

            # 11. Doors
            elif any(k in n for k in ['door', 'puerta', 'kapi', 'kapı', 'tur']):
                is_front = pos.y < center_y
                is_left = pos.x > center_x
                if any(tag in n for tag in ['_lf', '_fl', ' lf', ' fl']) or n.endswith(('lf', 'fl')):
                    is_front, is_left = True, True
                elif any(tag in n for tag in ['_rf', '_fr', ' rf', ' fr']) or n.endswith(('rf', 'fr')):
                    is_front, is_left = True, False
                elif any(tag in n for tag in ['_lr', '_rl', '_bl', ' lr', ' rl', ' bl']) or n.endswith(('lr', 'rl', 'bl')):
                    is_front, is_left = False, True
                elif any(tag in n for tag in ['_rr', '_br', ' rr', ' br']) or n.endswith(('rr', 'br')):
                    is_front, is_left = False, False
                else:
                    if any(k in n for k in ['delant', 'front', 'on_', '_on_', 'avant', 'vorne']):
                        is_front = True
                    elif any(k in n for k in ['tras', 'rear', 'back', 'arka_', '_arka_', 'heck']):
                        is_front = False
                    if any(k in n for k in ['left', 'izq', 'sol', '_l_']):
                        is_left = True
                    elif any(k in n for k in ['right', 'der', 'sag', 'sağ', '_r_']):
                        is_left = False
                prefix = "LF" if (is_front and is_left) else ("RF" if (is_front and not is_left) else ("LR" if (not is_front and is_left) else "RR"))
                new_name = f"DOOR_{prefix}"

            # 12. Shifter / Handbrake / Pedals / Interior
            elif any(k in n for k in ['shifter', 'vites', 'gear_stick', 'gearstick', 'shift_knob', 'shift_hr']) or n == 'shift':
                new_name = "SHIFT_HR"
            elif any(k in n for k in ['handbrake', 'el_freni', 'freno_mano', 'hand_brake']):
                new_name = "HANDBRAKE"
            elif any(k in n for k in ['paddle', 'kulakcik', 'kulakçık']):
                if pos.x > 0.0 or any(k in n for k in ['left', 'izq', 'sol', '_l']):
                    new_name = "PADDLE_L"
                else:
                    new_name = "PADDLE_R"
            elif any(k in n for k in ['pedal', 'gas_pedal', 'gaz_pedal', 'accelerat']):
                if any(k in n for k in ['gas', 'gaz', 'accel']):
                    new_name = "PEDAL_GAS"
                elif any(k in n for k in ['brake', 'fren']):
                    new_name = "PEDAL_BRAKE"
                elif any(k in n for k in ['clutch', 'debriyaj']):
                    new_name = "PEDAL_CLUTCH"
            elif any(k in n for k in ['seat', 'koltuk', 'asiento']) and 'belt' not in n:
                new_name = "SEATS"
            elif any(k in n for k in ['belt', 'kemer', 'cinturon']):
                new_name = "BELTS"
            elif any(k in n for k in ['rollcage', 'cage', 'takla']):
                new_name = "ROLLCAGE"
            elif any(k in n for k in ['engine', 'motor']) and 'hood' not in n and 'bonnet' not in n and 'capo' not in n and 'mount' not in n:
                new_name = "ENGINE"

            if new_name and obj.name != new_name:
                if new_name in bpy.data.objects and bpy.data.objects[new_name] != obj:
                    obj.name = f"{new_name}_001"
                else:
                    obj.name = new_name
                renamed_count += 1

        self.report({'INFO'}, f"Smart Auto-Rename completed: {renamed_count} object(s) updated.")
        return {'FINISHED'}


class KN5_OT_CreateMissingDummies(bpy.types.Operator):
    """Automatically create all missing required Assetto Corsa dummies and helpers."""
    bl_idname = "kn5.create_missing_dummies"
    bl_label = "Create All Missing Dummies"
    bl_description = "Generates missing essential AC empties (COCKPIT_HR, STEER_HR, DRIVER_POS, DRIVER_EYES, Wheels, Suspensions)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        col = context.collection or context.scene.collection
        created = []

        root = get_car_root(context)
        anchors = compute_smart_cockpit_anchors(context)

        # 1. Cockpit HR
        cockpit = context.scene.objects.get("COCKPIT_HR")
        if not cockpit:
            cockpit = bpy.data.objects.new("COCKPIT_HR", None)
            cockpit.empty_display_type = 'CUBE'
            cockpit.empty_display_size = 0.5
            cockpit.location = anchors["cockpit_pos"]
            if root:
                cockpit.parent = root
            col.objects.link(cockpit)
            created.append("COCKPIT_HR")

        # 2. Steering Wheel dummy
        steer = context.scene.objects.get("STEER_HR")
        if not steer:
            steer = bpy.data.objects.new("STEER_HR", None)
            steer.empty_display_type = 'CIRCLE'
            steer.empty_display_size = anchors["steer_radius"]
            steer.location = anchors["steer_pos"]
            if cockpit:
                steer.parent = cockpit
                steer.matrix_parent_inverse = cockpit.matrix_world.inverted()
            col.objects.link(steer)
            created.append("STEER_HR")

            # Parent steering mesh if unparented
            s_mesh = anchors["steer_mesh"]
            if s_mesh and s_mesh.parent != steer:
                orig_m = s_mesh.matrix_world.copy()
                s_mesh.parent = steer
                s_mesh.matrix_parent_inverse = steer.matrix_world.inverted()
                s_mesh.matrix_world = orig_m

        # 3. Driver Pos & Eyes
        driver_pos = context.scene.objects.get("DRIVER_POS")
        if not driver_pos:
            driver_pos = bpy.data.objects.new("DRIVER_POS", None)
            driver_pos.empty_display_type = 'SINGLE_ARROW'
            driver_pos.empty_display_size = 0.35
            driver_pos.location = anchors["driver_pos"]
            driver_pos.rotation_euler = (0.0, 0.0, math.radians(-90))
            if cockpit:
                driver_pos.parent = cockpit
                driver_pos.matrix_parent_inverse = cockpit.matrix_world.inverted()
            col.objects.link(driver_pos)
            created.append("DRIVER_POS")

        driver_eyes = context.scene.objects.get("DRIVER_EYES")
        if not driver_eyes:
            driver_eyes = bpy.data.objects.new("DRIVER_EYES", None)
            driver_eyes.empty_display_type = 'SPHERE'
            driver_eyes.empty_display_size = 0.12
            driver_eyes.location = anchors["driver_eyes"]
            if driver_pos:
                driver_eyes.parent = driver_pos
                driver_eyes.matrix_parent_inverse = driver_pos.matrix_world.inverted()
            col.objects.link(driver_eyes)
            created.append("DRIVER_EYES")

        # 4. Suspensions & Wheels (-Y is Front, +Y is Rear, +X is Left, -X is Right)
        wheel_positions = {
            "LF": (0.76, -1.28, 0.31),
            "RF": (-0.76, -1.28, 0.31),
            "LR": (0.76, 1.28, 0.31),
            "RR": (-0.76, 1.28, 0.31),
        }
        for side, pos in wheel_positions.items():
            susp = context.scene.objects.get(f"SUSP_{side}")
            if not susp:
                susp = bpy.data.objects.new(f"SUSP_{side}", None)
                susp.empty_display_type = 'SINGLE_ARROW'
                susp.empty_display_size = 0.35
                susp.location = pos
                susp.rotation_euler = (0.0, 0.0, 0.0)
                if root:
                    susp.parent = root
                col.objects.link(susp)
                created.append(f"SUSP_{side}")

            wheel = context.scene.objects.get(f"WHEEL_{side}")
            if not wheel:
                wheel = bpy.data.objects.new(f"WHEEL_{side}", None)
                wheel.empty_display_type = 'CIRCLE'
                wheel.empty_display_size = 0.31
                wheel.location = pos
                wheel.rotation_euler = (0.0, 0.0, 0.0)
                if susp:
                    wheel.parent = susp
                col.objects.link(wheel)
                created.append(f"WHEEL_{side}")

        if created:
            self.report({'INFO'}, f"Created {len(created)} missing dummies: {', '.join(created[:5])}...")
        else:
            self.report({'INFO'}, "All standard dummies are already present!")
        return {'FINISHED'}


class KN5_OT_GeneratePowerGraph(bpy.types.Operator):
    """Reads engine.ini and power.lut to compute torque and power curves, writing them to ui/ui_car.json."""
    bl_idname = "kn5.generate_power_graph"
    bl_label = "Auto-Generate Power Graph (ui_car.json)"
    bl_description = "Calculates torque & power curves from data/power.lut and updates ui/ui_car.json"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        import json

        car_dir = find_car_directory(context)
        if not car_dir or not os.path.exists(car_dir):
            self.report({'ERROR'}, "Could not locate Assetto Corsa car directory.")
            return {'CANCELLED'}

        data_dir = os.path.join(car_dir, "data")
        ui_dir = os.path.join(car_dir, "ui")
        os.makedirs(ui_dir, exist_ok=True)
        ui_car_path = os.path.join(ui_dir, "ui_car.json")

        power_file_name = "power.lut"
        engine_ini_path = os.path.join(data_dir, "engine.ini")
        if os.path.exists(engine_ini_path):
            with open(engine_ini_path, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if line.strip().upper().startswith("POWER_CURVE"):
                        parts = line.split("=")
                        if len(parts) >= 2:
                            val = parts[1].split(";")[0].strip()
                            if val:
                                power_file_name = val
                                break

        power_lut_path = os.path.join(data_dir, power_file_name)
        if not os.path.exists(power_lut_path):
            alt = os.path.join(data_dir, "power_curva.lut")
            if os.path.exists(alt):
                power_lut_path = alt

        if not os.path.exists(power_lut_path):
            self.report({'ERROR'}, f"Could not find power curve LUT file at {power_lut_path}.")
            return {'CANCELLED'}

        torque_curve = []
        power_curve = []
        max_torque = 0.0
        rpm_at_max_torque = 0
        max_bhp = 0.0
        rpm_at_max_bhp = 0

        with open(power_lut_path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("/") or line.startswith(";"):
                    continue
                parts = line.split("|")
                if len(parts) == 2:
                    try:
                        rpm = float(parts[0].strip())
                        torque = float(parts[1].strip())
                        bhp = (torque * rpm) / 7120.8 if rpm > 0 else 0.0
                        torque_curve.append([rpm, round(torque, 1)])
                        power_curve.append([rpm, round(bhp, 1)])
                        if torque > max_torque:
                            max_torque = torque
                            rpm_at_max_torque = int(rpm)
                        if bhp > max_bhp:
                            max_bhp = bhp
                            rpm_at_max_bhp = int(rpm)
                    except ValueError:
                        pass

        if not torque_curve:
            self.report({'ERROR'}, f"No valid curve data found in {power_lut_path}.")
            return {'CANCELLED'}

        ui_data = {}
        if os.path.exists(ui_car_path):
            try:
                with open(ui_car_path, "r", encoding="utf-8", errors="ignore") as f:
                    ui_data = json.load(f)
            except Exception:
                ui_data = {}

        ui_data["torqueCurve"] = torque_curve
        ui_data["powerCurve"] = power_curve
        if "specs" not in ui_data or not isinstance(ui_data["specs"], dict):
            ui_data["specs"] = {}
        ui_data["specs"]["bhp"] = f"{int(round(max_bhp))} bhp"
        ui_data["specs"]["torque"] = f"{int(round(max_torque))} Nm"

        with open(ui_car_path, "w", encoding="utf-8") as f:
            json.dump(ui_data, f, indent=4, ensure_ascii=False)

        msg = f"Generated {len(torque_curve)} points: {int(round(max_bhp))} BHP @ {rpm_at_max_bhp} RPM, {int(round(max_torque))} Nm @ {rpm_at_max_torque} RPM."
        self.report({'INFO'}, f"Updated ui_car.json: {msg}")
        return {'FINISHED'}




# ---------------------------------------------------------------------------
# Live INI Inspector (Multi-file 2-way sync & live mesh matching)
# ---------------------------------------------------------------------------

class KN5_IniEntry(bpy.types.PropertyGroup):
    """A single section/key/value entry in the INI inspector."""
    section: StringProperty(name="Section", default="")
    key: StringProperty(name="Key", default="")
    value: StringProperty(name="Value", default="")
    is_mesh_ref: BoolProperty(name="Is Mesh", default=False)
    mesh_found: BoolProperty(name="Mesh Found", default=True)
    status: StringProperty(name="Status", default="OK")


def _on_ini_file_changed(self, context):
    try:
        bpy.ops.kn5.load_ini_to_inspector()
    except Exception:
        pass


class KN5_IniInspectorSceneProperties(bpy.types.PropertyGroup):
    """Scene properties for the Live INI Inspector."""
    selected_file: EnumProperty(
        name="INI File",
        items=[
            ('car.ini', "car.ini (Core & Dimensions)", "Body mass, graphic offset, inertia, and cameras"),
            ('lights.ini', "lights.ini (Lighting & Flares)", "Light meshes, flare coordinates, and colors"),
            ('mirrors.ini', "mirrors.ini (Rearview Mirrors)", "Mirror meshes, rotation angles, and positions"),
            ('ext_config.ini', "ext_config.ini (CSP Extension)", "Custom Shaders Patch configuration and procedural wipers"),
            ('blurred_objects.ini', "blurred_objects.ini (Wheel Blur)", "Rim and tire blur animation mesh pairs"),
            ('brakes.ini', "brakes.ini (Brakes & Thermal Glow)", "Brake disc meshes and temperature glow"),
            ('lods.ini', "lods.ini (LOD Model List)", "Level of detail distance thresholds and KN5 file list"),
            ('damage.ini', "damage.ini (Body Damage Meshes)", "Deformation and glass cracking mesh lists"),
        ],
        default='car.ini',
        update=_on_ini_file_changed,
    )
    entries: CollectionProperty(type=KN5_IniEntry)
    active_index: IntProperty(name="Active Entry", default=0)
    filter_missing_only: BoolProperty(
        name="Missing Only",
        default=False,
        description="Filter to display only keys with missing or dangling 3D mesh references"
    )
    search_query: StringProperty(name="Search", default="", description="Filter entries by section or key name")
    file_path: StringProperty(name="File Path", default="")
    last_loaded: StringProperty(name="Last Loaded", default="")


class KN5_OT_LoadIniToInspector(bpy.types.Operator):
    """Loads and parses the chosen INI file, cross-checking all referenced meshes against the 3D scene."""
    bl_idname = "kn5.load_ini_to_inspector"
    bl_label = "Load / Refresh INI"
    bl_description = "Reload active INI file from disk and check mesh references against Blender scene"
    bl_options = {'REGISTER'}

    def execute(self, context):
        import time, configparser
        car_dir = find_car_directory(context)
        if not car_dir:
            self.report({'WARNING'}, "Active car directory not found. Save or open a car .blend file.")
            return {'CANCELLED'}

        inspector = context.scene.kn5_ini_inspector
        ini_name = inspector.selected_file

        if ini_name == "ext_config.ini":
            ini_path = os.path.join(car_dir, "extension", "ext_config.ini")
        else:
            ini_path = os.path.join(car_dir, "data", ini_name)

        inspector.file_path = ini_path
        inspector.entries.clear()

        if not os.path.isfile(ini_path):
            self.report({'WARNING'}, f"File not found: {ini_path}")
            return {'CANCELLED'}

        cp = configparser.ConfigParser(inline_comment_prefixes=(';', '#'), strict=False)
        cp.optionxform = str
        try:
            with open(ini_path, 'r', encoding='utf-8', errors='ignore') as f:
                cp.read_file(f)
        except Exception as e:
            self.report({'ERROR'}, f"Failed to parse {ini_name}: {e}")
            return {'CANCELLED'}

        scene_objs = {o.name for o in context.scene.objects}
        scene_objs_lower = {o.name.lower(): o.name for o in context.scene.objects}

        mesh_keys = {"NAME", "MESH", "OBJECT", "BODY", "SUSP", "WHEEL", "SURFACE", "WIPERS", "GLASS"}

        for sec in cp.sections():
            for k, v in cp.items(sec):
                entry = inspector.entries.add()
                entry.section = sec
                entry.key = k
                entry.value = v

                k_upper = k.upper()
                is_mesh = any(mk in k_upper for mk in mesh_keys) or (sec.upper().startswith("LIGHT_") and k_upper == "NAME")
                entry.is_mesh_ref = is_mesh

                if is_mesh:
                    names = [n.strip() for n in v.split(',') if n.strip()]
                    all_found = True
                    for n in names:
                        if n.lower().endswith(".ksanim") or n.upper().startswith("DRIVER") or ":" in n:
                            continue
                        if n not in scene_objs and n.lower() not in scene_objs_lower:
                            all_found = False
                            break
                    entry.mesh_found = all_found
                    entry.status = "OK" if all_found else "MISSING"
                else:
                    entry.status = "OK"

        inspector.last_loaded = time.strftime("%H:%M:%S")
        self.report({'INFO'}, f"Loaded {len(inspector.entries)} entries from {ini_name}.")
        return {'FINISHED'}


class KN5_OT_SaveIniFromInspector(bpy.types.Operator):
    """Saves any modified values in the inspector back to the active INI file on disk."""
    bl_idname = "kn5.save_ini_from_inspector"
    bl_label = "Save INI to Disk"
    bl_description = "Write inspector modifications back to the original INI file"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        inspector = getattr(context.scene, "kn5_ini_inspector", None)
        if not inspector or not inspector.file_path or not os.path.isfile(inspector.file_path):
            self.report({'ERROR'}, "No active INI file loaded to save.")
            return {'CANCELLED'}

        updates = {}
        for entry in inspector.entries:
            if entry.section not in updates:
                updates[entry.section] = {}
            updates[entry.section][entry.key] = entry.value

        update_ini_file_values(inspector.file_path, updates, create_missing_sections=True)
        self.report({'INFO'}, f"Successfully saved modifications to {os.path.basename(inspector.file_path)}!")
        return {'FINISHED'}


class KN5_OT_SelectIniEntryMesh(bpy.types.Operator):
    """Select the 3D mesh object referenced by the active INI entry."""
    bl_idname = "kn5.select_ini_entry_mesh"
    bl_label = "Select Mesh in 3D View"
    bl_description = "Select and zoom to the mesh object referenced in this INI row"
    bl_options = {'REGISTER', 'UNDO'}

    mesh_name: StringProperty(name="Mesh Name", default="")

    def execute(self, context):
        target = self.mesh_name
        if not target:
            inspector = getattr(context.scene, "kn5_ini_inspector", None)
            if inspector and 0 <= inspector.active_index < len(inspector.entries):
                target = inspector.entries[inspector.active_index].value

        if not target:
            self.report({'WARNING'}, "No mesh target defined.")
            return {'CANCELLED'}

        target = target.split(',')[0].strip()
        obj = context.scene.objects.get(target)
        if not obj:
            for o in context.scene.objects:
                if o.name.lower() == target.lower():
                    obj = o
                    break

        if not obj:
            self.report({'WARNING'}, f"Mesh '{target}' not found in scene.")
            return {'CANCELLED'}

        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj

        try:
            bpy.ops.view3d.view_selected(use_all_regions=False)
        except Exception:
            pass

        self.report({'INFO'}, f"Selected '{obj.name}' in viewport.")
        return {'FINISHED'}


class KN5_OT_PurgeIniEntry(bpy.types.Operator):
    """Remove this entry or section from the INI file to eliminate broken references."""
    bl_idname = "kn5.purge_ini_entry"
    bl_label = "Purge Dead Reference"
    bl_description = "Remove this dangling reference or section from the INI file"
    bl_options = {'REGISTER', 'UNDO'}

    index: IntProperty(name="Entry Index", default=-1)

    def execute(self, context):
        inspector = getattr(context.scene, "kn5_ini_inspector", None)
        if not inspector:
            return {'CANCELLED'}
        idx = self.index if self.index >= 0 else inspector.active_index
        if not (0 <= idx < len(inspector.entries)):
            return {'CANCELLED'}

        entry = inspector.entries[idx]
        sec = entry.section
        key = entry.key
        ini_path = inspector.file_path

        import configparser
        cp = configparser.ConfigParser(inline_comment_prefixes=(';', '#'), strict=False)
        cp.optionxform = str
        try:
            with open(ini_path, 'r', encoding='utf-8', errors='ignore') as f:
                cp.read_file(f)
            if cp.has_section(sec) and cp.has_option(sec, key):
                cp.remove_option(sec, key)
                if not cp.options(sec) or sec.upper().startswith("LIGHT_") or sec.upper().startswith("DISC_"):
                    cp.remove_section(sec)
                with open(ini_path, 'w', encoding='utf-8') as f:
                    cp.write(f)
                self.report({'INFO'}, f"Purged [{sec}] {key} from {os.path.basename(ini_path)}.")
                bpy.ops.kn5.load_ini_to_inspector()
                return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'}, f"Failed to purge entry: {e}")
            return {'CANCELLED'}
        return {'CANCELLED'}


class KN5_UL_IniEntryList(bpy.types.UIList):
    """UI list for displaying INI file sections, keys, and live mesh validation."""
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {'DEFAULT', 'COMPACT'}:
            row = layout.row(align=True)
            row.label(text=f"[{item.section}]", icon='FILE_TEXT')
            row.label(text=item.key)

            if item.is_mesh_ref:
                if item.mesh_found:
                    row.label(text="✔", icon='CHECKMARK')
                    row.prop(item, "value", text="", emboss=True)
                    op = row.operator("kn5.select_ini_entry_mesh", text="", icon='RESTRICT_SELECT_OFF')
                    op.mesh_name = item.value
                else:
                    row.alert = True
                    row.label(text="✖ MISSING", icon='ERROR')
                    row.prop(item, "value", text="", emboss=True)
                    op_del = row.operator("kn5.purge_ini_entry", text="Purge", icon='TRASH')
                    op_del.index = index
            else:
                row.prop(item, "value", text="", emboss=True)
        elif self.layout_type == 'GRID':
            layout.alignment = 'CENTER'
            layout.label(text=item.key)

    def filter_items(self, context, data, propname):
        items = getattr(data, propname)
        inspector = getattr(context.scene, "kn5_ini_inspector", None)
        flt_flags = []
        flt_neworder = list(range(len(items)))

        if not inspector:
            return [self.bitflag_filter_item] * len(items), flt_neworder

        query = inspector.search_query.lower().strip()
        missing_only = inspector.filter_missing_only

        for item in items:
            match = True
            if missing_only and (not item.is_mesh_ref or item.mesh_found):
                match = False
            if query and query not in item.section.lower() and query not in item.key.lower() and query not in item.value.lower():
                match = False
            flt_flags.append(self.bitflag_filter_item if match else 0)

        return flt_flags, flt_neworder


class KN5_OT_GenerateLODs(bpy.types.Operator):
    """Auto-generate decimated LOD_B, LOD_C, and LOD_D collections from visible car meshes."""
    bl_idname = "kn5.generate_lods"
    bl_label = "Auto-Generate LODs (B/C/D)"
    bl_description = "Creates decimated LOD_B, LOD_C, and LOD_D collections ready for Batch Export LODs"
    bl_options = {'REGISTER', 'UNDO'}

    ratio_b: FloatProperty(name="LOD B Ratio", default=0.45, min=0.05, max=0.95)
    ratio_c: FloatProperty(name="LOD C Ratio", default=0.20, min=0.02, max=0.80)
    ratio_d: FloatProperty(name="LOD D Ratio", default=0.08, min=0.01, max=0.50)

    def execute(self, context):
        lod_tags = ("LOD_B", "LOD_C", "LOD_D", "LODB", "LODC", "LODD")
        skip_prefixes = ("COLLIDER", "COL_", "ARROW_", "NEEDLE_", "PEDAL_", "DASH_", "SIGNAL_")

        # Gather visible source meshes from non-LOD collections
        sources = []
        for obj in context.scene.objects:
            if obj.type != 'MESH' or not obj.data or obj.name.startswith("__"):
                continue
            try:
                if obj.hide_viewport or not obj.visible_get():
                    continue
            except Exception:
                if obj.hide_viewport:
                    continue
            up = obj.name.upper()
            if up.startswith(skip_prefixes) or any(f"_{t}" in up for t in lod_tags):
                continue
            if any(any(t in c.name.upper() for t in lod_tags) for c in obj.users_collection):
                continue
            sources.append(obj)

        if not sources:
            self.report({'WARNING'}, "No visible source car meshes found for LOD generation.")
            return {'CANCELLED'}

        interior_prefixes = ("INT_", "DASHBOARD_", "HANDBRAKE", "SHIFT_", "STEER", "SEAT", "MIRROR_C")
        specs = [
            ("LOD_B", self.ratio_b, False),
            ("LOD_C", self.ratio_c, True),
            ("LOD_D", self.ratio_d, True),
        ]

        created_counts = {}
        for col_name, ratio, skip_interior in specs:
            col = bpy.data.collections.get(col_name)
            if not col:
                col = bpy.data.collections.new(col_name)
                context.scene.collection.children.link(col)
            else:
                for old_o in list(col.objects):
                    col.objects.unlink(old_o)
                    if old_o.type == 'MESH' and f"_{col_name}" in old_o.name.upper():
                        bpy.data.objects.remove(old_o, do_unlink=True)

            count = 0
            linked_wheels = set()
            for src in sources:
                up = src.name.upper()
                if skip_interior and up.startswith(interior_prefixes):
                    continue
                new_data = src.data.copy()
                new_name = f"{src.name}_{col_name}"
                new_data.name = new_name
                new_obj = bpy.data.objects.new(new_name, new_data)
                new_obj.matrix_world = src.matrix_world.copy()
                if src.parent and src.parent.name.upper().startswith("WHEEL_"):
                    new_obj.parent = src.parent
                    new_obj.matrix_parent_inverse = src.matrix_parent_inverse.copy()
                    if src.parent not in linked_wheels:
                        try:
                            col.objects.link(src.parent)
                        except RuntimeError:
                            pass
                        linked_wheels.add(src.parent)
                col.objects.link(new_obj)

                if len(new_data.polygons) >= 40:
                    mod = new_obj.modifiers.new(name="KN5_LOD_Decimate", type='DECIMATE')
                    mod.ratio = ratio
                    try:
                        bpy.ops.object.select_all(action='DESELECT')
                        new_obj.select_set(True)
                        context.view_layer.objects.active = new_obj
                        bpy.ops.object.modifier_apply(modifier=mod.name)
                    except Exception:
                        pass
                count += 1

            col.hide_viewport = True
            created_counts[col_name] = count

        summary = ", ".join(f"{k}:{v}" for k, v in created_counts.items())
        self.report({'INFO'}, f"Generated LOD collections ({summary}). Ready for Batch Export LODs.")
        return {'FINISHED'}


REGISTER_CLASSES = (
    KN5_IniEntry,
    KN5_IniInspectorSceneProperties,
    KN5_OT_LoadIniToInspector,
    KN5_OT_SaveIniFromInspector,
    KN5_OT_SelectIniEntryMesh,
    KN5_OT_PurgeIniEntry,
    KN5_UL_IniEntryList,

    KN5_NodeProperties,
    KN5_OT_CreateTrackDummy,
    KN5_OT_SetupCarHierarchy,
    KN5_OT_SyncObjectMeshNames,
    KN5_OT_CreateAutoCollider,
    KN5_OT_SetupAeroWings,
    KN5_OT_ExportAeroWingsToIni,
    KN5_OT_CreatePartAnimation,
    KN5_OT_ExportAnimationFBX,
    KN5_OT_AutoRigWheels,
    KN5_OT_SyncModelToPhysicsINI,
    KN5_OT_AlignWheelsToPhysics,
    KN5_OT_CreateDriverDummies,
    KN5_OT_ImportDriverKNH,
    KN5_OT_ExportDriverKNH,
    KN5_OT_SetupCarCameras,
    KN5_OT_SwitchActiveCamera,
    KN5_OT_ImportCarCameras,
    KN5_OT_ExportCarCameras,
    KN5_OT_SyncCamerasToIni,
    KN5_OT_PurgeDeadReferences,
    KN5_OT_OpenCarProject,
    KN5_OT_ExportAllCarProject,
    KN5_OT_SyncAllInisFromDisk,
    KN5_OT_ExportAllInisToDisk,
    KN5_OT_SyncWipersCSP,
    KN5_OT_SyncToSteamContent,
    KN5_OT_TagSurface,
    KN5_OT_ValidateScene,
    KN5_OT_AutoFixScene,
    KN5_OT_SetupTransparentMeshes,
    KN5_LightEntry,
    KN5_LightsSceneProperties,
    KN5_OT_DetectLightMeshes,
    KN5_OT_QuickLoadLights,
    KN5_OT_QuickSaveLights,
    KN5_OT_ImportLightsINI,
    KN5_OT_ExportLightsINI,
    KN5_OT_AddLightEntry,
    KN5_OT_ApplyLightQuickPreset,
    KN5_OT_SetLightColorPreset,
    KN5_OT_RemoveLightEntry,
    KN5_OT_ClearLightEntries,
    KN5_OT_SortLightEntries,
    KN5_OT_SelectLightMesh,
    KN5_UL_LightEntryList,
    KN5_OT_SyncCarSkins,
    KN5_OT_BakeCarAO,
    KN5_OT_CreateCleanPaint,
    KN5_OT_QuickRenameRole,
    KN5_OT_SmartAutoRename,
    KN5_OT_CreateMissingDummies,
    KN5_OT_GeneratePowerGraph,
    KN5_OT_SyncBlurredObjectsIni,
    KN5_OT_CreateRimBlurMeshes,
    KN5_OT_SyncBrakesIni,
    KN5_OT_SyncMirrorsIni,
    KN5_OT_SyncDamageIni,
    KN5_OT_SyncInstrumentsIni,
    KN5_OT_CreateExhaustDummy,
    KN5_OT_SyncExhaustFlamesCSP,
    KN5_OT_GenerateLODs,
)



def register():
    for cls in REGISTER_CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Object.assettoCorsa = PointerProperty(type=KN5_NodeProperties)
    bpy.types.Scene.kn5_lights = PointerProperty(type=KN5_LightsSceneProperties)
    bpy.types.Scene.kn5_ini_inspector = PointerProperty(type=KN5_IniInspectorSceneProperties)


def unregister():
    if hasattr(bpy.types.Scene, "kn5_ini_inspector"):
        del bpy.types.Scene.kn5_ini_inspector
    if hasattr(bpy.types.Scene, "kn5_lights"):
        del bpy.types.Scene.kn5_lights
    if hasattr(bpy.types.Object, "assettoCorsa"):
        del bpy.types.Object.assettoCorsa
    for cls in reversed(REGISTER_CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass
