# Assetto Corsa KN5 Studio - User Interface Panels & Lists
# Workflow layout: 1 Setup -> 2 Materials -> 3 Export.
# Compatible with Blender 3.6 LTS, 4.x, and 5.x

import bpy

try:
    from .constants import (
        TRACK_SURFACES,
        TRACK_DUMMIES,
    )
except (ImportError, ValueError):
    from constants import (
        TRACK_SURFACES,
        TRACK_DUMMIES,
    )


# ---------------------------------------------------------------------------
# UI Lists (unchanged)
# ---------------------------------------------------------------------------

class KN5_UL_ShaderPropertyList(bpy.types.UIList):
    """UI list for displaying uniform shader parameters."""
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {'DEFAULT', 'COMPACT'}:
            row = layout.row(align=True)
            row.label(text=item.name, icon='PROPERTIES')
            row.prop(item, "valueA", text="", slider=True)
        elif self.layout_type == 'GRID':
            layout.alignment = 'CENTER'
            layout.label(text=item.name)


class KN5_UL_TextureSlotList(bpy.types.UIList):
    """UI list for displaying texture slot bindings."""
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {'DEFAULT', 'COMPACT'}:
            row = layout.row(align=True)
            row.label(text=item.slot_name, icon='IMAGE_DATA')
            if item.image:
                row.label(text=item.image.name, icon='CHECKMARK')
            elif item.override_filename:
                row.label(text=item.override_filename, icon='FILE')
            else:
                row.label(text="(unassigned)", icon='ERROR')
        elif self.layout_type == 'GRID':
            layout.alignment = 'CENTER'
            layout.label(text=item.slot_name)


# ---------------------------------------------------------------------------
# Header: quick Export / Import / health check (always visible)
# ---------------------------------------------------------------------------

class KN5_PT_SidebarMain(bpy.types.Panel):
    """Main Sidebar Panel: Export, Import and Scene Diagnostics."""
    bl_label = "Assetto Corsa KN5 Studio"
    bl_idname = "KN5_PT_SidebarMain"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "KN5 Studio"

    def draw(self, context):
        layout = self.layout

        box = layout.box()
        box.label(text="⚡ Primary Actions", icon='FILE_REFRESH')
        row = box.row(align=True)
        row.scale_y = 1.3
        row.operator("export_scene.kn5", text="Export KN5", icon='EXPORT')
        row.operator("import_scene.kn5", text="Import KN5", icon='IMPORT')
        row_batch = box.row(align=True)
        row_batch.operator("export_scene.kn5_batch_lods", text="Batch Export LODs", icon='DUPLICATE')

        box_val = layout.box()
        box_val.label(text="✔ Scene Diagnostics", icon='CHECKMARK')
        row = box_val.row(align=True)
        row.operator("kn5.validate_scene", text="Validate Scene", icon='VIEWZOOM')
        row.operator("kn5.auto_fix_scene", text="Auto-Fix All", icon='MODIFIER')
        row_tex = box_val.row(align=True)
        audit_op = row_tex.operator("kn5.audit_repair_textures", text="Audit Textures", icon='IMAGE')
        audit_op.repair = False
        repair_op = row_tex.operator("kn5.audit_repair_textures", text="Repair Links", icon='FILE_REFRESH')
        repair_op.repair = True

        layout.label(text="Workflow: 1 Setup → 2 Materials → 3 Physics & Export", icon='INFO')


def _draw_checklist_row(box_check, context, label, is_ok, role_name):
    row = box_check.row(align=True)
    if is_ok:
        row.label(text=f"✔ {label}", icon='CHECKMARK')
    else:
        row.label(text=f"✖ {label}", icon='ERROR')
        if context.active_object:
            op = row.operator("kn5.quick_rename_role", text="Assign", icon='ADD')
            op.role_name = role_name


# ---------------------------------------------------------------------------
# STEP 1 — Setup: hierarchy, wheel rig, driver empties
# ---------------------------------------------------------------------------

class KN5_PT_Step1Setup(bpy.types.Panel):
    """Step 1: car structure, naming, wheel rig and driver."""
    bl_label = "🏎️ 1 — Car Hierarchy & Rigging"
    bl_idname = "KN5_PT_Step1Setup"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "KN5 Studio"
    bl_parent_id = "KN5_PT_SidebarMain"

    def draw(self, context):
        layout = self.layout
        scene_objs = context.scene.objects
        active_obj = context.active_object

        # 1A. Hierarchy & Naming helpers
        box = layout.box()
        box.label(text="⚡ Hierarchy & Dummies", icon='OUTLINER_OB_ARMATURE')
        col = box.column(align=True)
        col.operator("kn5.setup_car_hierarchy", text="Create Standard Hierarchy", icon='ADD')
        r1 = col.row(align=True)
        r1.operator("kn5.create_missing_dummies", text="Create Dummies", icon='ADD')
        r1.operator("kn5.smart_auto_rename", text="Smart Rename", icon='FILE_REFRESH')
        col.operator("kn5.sync_object_mesh_names", text="Sync Object & Mesh Names", icon='LINKED')

        # 1B. Wheels & driver rig
        bw = layout.box()
        bw.label(text="🛞 Rigging: Wheels & Components", icon='MOD_ARMATURE')
        col = bw.column(align=True)
        col.operator("kn5.auto_rig_wheels", text="Auto-Rig Wheels & Rims", icon='AUTO')
        r_blur = col.row(align=True)
        r_blur.operator("kn5.sync_blurred_objects_ini", text="Sync Rim Blur → INI", icon='FILE_REFRESH')
        r_blur.operator("kn5.create_rim_blur_meshes", text="Create Blur Meshes", icon='ADD')
        r_rig = col.row(align=True)
        r_rig.operator("kn5.create_driver_dummies", text="Driver Dummies", icon='EMPTY_AXIS')
        r_rig.operator("kn5.create_exhaust_dummy", text="Exhaust Dummy", icon='EMPTY_SINGLE_ARROW')

        # 1C. Role assignment (only when something selected)
        if active_obj:
            bq = layout.box()
            bq.label(text=f"Selected: '{active_obj.name}'", icon='OBJECT_DATA')
            button_rows = [
                [("Steering", "STEER_HR"), ("Cockpit", "COCKPIT_HR"), ("Body", "BODY"), ("Glass", "EXT_GLASS")],
                [("Door LF", "DOOR_LF"), ("Door RF", "DOOR_RF"), ("Door LR", "DOOR_LR"), ("Door RR", "DOOR_RR")],
                [("Front Bumper", "FRONT_BUMPER"), ("Rear Bumper", "REAR_BUMPER"), ("Hood", "MOTORHOOD"), ("Trunk", "TRUNK")],
                [("Left Mirror", "MIRROR_L"), ("Right Mirror", "MIRROR_R"), ("Center Mirror", "MIRROR_C"), ("Wing", "WING")],
                [(f"WHEEL_{w}", f"WHEEL_{w}") for w in ["LF", "RF", "LR", "RR"]],
                [(f"RIM_{r}", f"RIM_{r}") for r in ["LF", "RF", "LR", "RR"]],
                [(f"RIM_BLUR_{b}", f"RIM_BLUR_{b}") for b in ["LF", "RF", "LR", "RR"]],
                [(f"DISC_{d}", f"DISC_{d}") for d in ["LF", "RF", "LR", "RR"]],
                [(f"CALIPER_{c}", f"CALIPER_{c}") for c in ["LF", "RF", "LR", "RR"]],
                [("Shifter", "SHIFT_HR"), ("Handbrake", "HANDBRAKE"), ("Paddle L", "PADDLE_L"), ("Paddle R", "PADDLE_R")],
                [("Gas Pedal", "PEDAL_GAS"), ("Brake Pedal", "PEDAL_BRAKE"), ("Clutch Pedal", "PEDAL_CLUTCH"), ("Footrest", "FOOTREST")],
                [("Speed Needle", "SPEED_NEEDLE"), ("RPM Needle", "RPM_NEEDLE"), ("Fuel Needle", "FUEL_NEEDLE"), ("Water Needle", "WATER_NEEDLE")],
                [("Left Wiper", "WIPER_L"), ("Right Wiper", "WIPER_R"), ("Exhaust", "EXHAUST_0"), ("Driver Eyes", "DRIVEREYES")],
                [("Seats", "SEATS"), ("Seat Belts", "BELTS"), ("Rollcage", "ROLLCAGE"), ("Engine", "ENGINE")],
            ]
            for row_items in button_rows:
                r = bq.row(align=True)
                for text, role in row_items:
                    op = r.operator("kn5.quick_rename_role", text=text)
                    op.role_name = role

        # 1D. Live checklist (compact)
        bc = layout.box()
        bc.label(text="📋 Structure Checklist", icon='CHECKBOX_HLT')
        _draw_checklist_row(bc, context, "COCKPIT_HR",
                            any("COCKPIT_HR" in o.name for o in scene_objs), "COCKPIT_HR")
        _draw_checklist_row(bc, context, "STEER_HR",
                            any("STEER_HR" in o.name for o in scene_objs), "STEER_HR")
        _draw_checklist_row(bc, context, "BODY",
                            any(k in o.name for o in scene_objs for k in ["BODY", "GEO_BODY", "EXT_body"]), "BODY")
        wheels_found = [w for w in ["LF", "RF", "LR", "RR"] if any(f"WHEEL_{w}" in o.name for o in scene_objs)]
        row_w = bc.row(align=True)
        if len(wheels_found) == 4:
            row_w.label(text="✔ Wheels: 4/4", icon='CHECKMARK')
        else:
            row_w.label(text=f"✖ Wheels: {len(wheels_found)}/4", icon='ERROR')
            row_w.operator("kn5.auto_rig_wheels", text="Auto-Rig", icon='AUTO')
        susp_found = [w for w in ["LF", "RF", "LR", "RR"] if any(f"SUSP_{w}" in o.name for o in scene_objs)]
        row_s = bc.row(align=True)
        if len(susp_found) == 4:
            row_s.label(text="✔ Suspensions: 4/4", icon='CHECKMARK')
        else:
            row_s.label(text=f"✖ Suspensions: {len(susp_found)}/4", icon='ERROR')
            row_s.operator("kn5.create_missing_dummies", text="Fix", icon='ADD')
        blur_found = [w for w in ["LF", "RF", "LR", "RR"] if any(f"RIM_BLUR_{w}" in o.name for o in scene_objs)]
        if len(blur_found) == 4:
            row_b = bc.row(align=True)
            row_b.label(text="✔ Rim Blur: 4/4", icon='CHECKMARK')
        elif len(blur_found) > 0:
            row_b = bc.row(align=True)
            row_b.label(text=f"⚠ Rim Blur: {len(blur_found)}/4", icon='INFO')
            row_b.operator("kn5.sync_blurred_objects_ini", text="Sync INI", icon='FILE_REFRESH')

        discs_found = [w for w in ["LF", "RF", "LR", "RR"] if any(f"DISC_{w}" in o.name for o in scene_objs)]
        row_d = bc.row(align=True)
        if len(discs_found) == 4:
            row_d.label(text="✔ Brake Discs: 4/4", icon='CHECKMARK')
        elif len(discs_found) > 0:
            row_d.label(text=f"⚠ Brake Discs: {len(discs_found)}/4", icon='INFO')
            row_d.operator("kn5.sync_brakes_ini", text="Sync INI", icon='FILE_REFRESH')
        else:
            row_d.label(text="✖ Brake Discs: 0/4", icon='INFO')

        mirrors_found = [m for m in ["MIRROR_L", "MIRROR_R", "MIRROR_C"] if any(m in o.name for o in scene_objs)]
        row_m = bc.row(align=True)
        if len(mirrors_found) == 3:
            row_m.label(text="✔ Mirrors: 3/3", icon='CHECKMARK')
        else:
            row_m.label(text=f"⚠ Mirrors: {len(mirrors_found)}/3", icon='INFO')
            row_m.operator("kn5.sync_mirrors_ini", text="Sync INI", icon='FILE_REFRESH')

        _draw_checklist_row(bc, context, "DRIVER_POS + EYES",
                            any("DRIVER_POS" in o.name for o in scene_objs), "DRIVER_POS")


# ---------------------------------------------------------------------------
# STEP 2 — Car materials, paint, lights
# ---------------------------------------------------------------------------

class KN5_PT_Step2Materials(bpy.types.Panel):
    """Step 2: car shaders, transparency, paint, AO and lights."""
    bl_label = "🎨 2 — Shaders, Paint & Lights"
    bl_idname = "KN5_PT_Step2Materials"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "KN5 Studio"
    bl_parent_id = "KN5_PT_SidebarMain"

    def draw(self, context):
        layout = self.layout

        bm = layout.box()
        bm.label(text="🎨 Shaders & Materials", icon='MATERIAL')
        col = bm.column(align=True)
        col.operator("kn5.auto_detect_all_materials", text="Auto-Configure All Shaders", icon='AUTO')
        row_m = col.row(align=True)
        row_m.operator("kn5.setup_transparent_meshes", text="Configure Glass", icon='SHADING_RENDERED')
        row_m.operator("kn5.setup_glossy_paint_chrome", text="Glossy Paint & Alloy", icon='SHADING_RENDERED')

        ba = layout.box()
        ba.label(text="🖌️ Paint & Skins", icon='SHADING_RENDERED')
        col = ba.column(align=True)
        col.operator("kn5.sync_car_skins", text="Sync Textures to Skins", icon='FILE_REFRESH')
        row_p = col.row(align=True)
        row_p.operator("kn5.bake_car_ao", text="Bake Car Body AO", icon='RENDER_STILL')
        row_p.operator("kn5.create_clean_paint", text="Create Clean Paint", icon='COLOR')

        bl = layout.box()
        bl.label(text="💡 Lights Setup (lights.ini)", icon='LIGHT_SUN')
        col = bl.column(align=True)
        row_l = col.row(align=True)
        row_l.operator("kn5.detect_light_meshes", text="Detect Lights (light_)", icon='AUTO')
        row_l.operator("kn5.add_light_entry", text="Add Active Mesh", icon='ADD')

        lights_props = getattr(context.scene, "kn5_lights", None)
        if lights_props and len(lights_props.entries) > 0:
            row = bl.row()
            row.template_list(
                "KN5_UL_LightEntryList", "",
                lights_props, "entries",
                lights_props, "active_index",
                rows=3
            )
            side = row.column(align=True)
            side.operator("kn5.add_light_entry", text="", icon='ADD')
            side.operator("kn5.remove_light_entry", text="", icon='REMOVE')
            side.operator("kn5.sort_light_entries", text="", icon='SORTALPHA')
            side.operator("kn5.select_light_mesh", text="", icon='RESTRICT_SELECT_OFF')
            side.separator()
            side.operator("kn5.clear_light_entries", text="", icon='TRASH')

            idx = lights_props.active_index
            if 0 <= idx < len(lights_props.entries):
                entry = lights_props.entries[idx]
                detail = bl.box()
                r = detail.row(align=True)
                r.prop(entry, "mesh_object", text="Mesh")
                r.operator("kn5.select_light_mesh", text="Sel", icon='RESTRICT_SELECT_OFF')
                detail.prop(entry, "mesh_name", text="Name")
                detail.prop(entry, "light_type", text="Type")
                detail.prop(entry, "color", text="Color")
                detail.prop(entry, "off_color", text="Off Color")
                if entry.light_type in ('TURN', 'HEADLIGHT'):
                    r_flags = detail.row()
                    r_flags.prop(entry, "pitline", text="Pitline")
                    r_flags.prop(entry, "special", text="Special")

        row = bl.row(align=True)
        row.operator("kn5.import_lights_ini", text="Import lights.ini", icon='IMPORT')
        row.operator("kn5.export_lights_ini", text="Export lights.ini", icon='EXPORT')


# ---------------------------------------------------------------------------
# STEP 3 — Export & data sync (physics, colliders, cameras, components)
# ---------------------------------------------------------------------------

class KN5_PT_Step3Export(bpy.types.Panel):
    """Step 3: car physics sync, colliders, cameras, and dedicated component exporters."""
    bl_label = "🚀 3 — Physics, Cameras & Components"
    bl_idname = "KN5_PT_Step3Export"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "KN5 Studio"
    bl_parent_id = "KN5_PT_SidebarMain"

    def draw(self, context):
        layout = self.layout

        # 3A. Physics & Validation
        bp = layout.box()
        bp.label(text="⚙️ Physics & Car Data", icon='MOD_PHYSICS')
        col = bp.column(align=True)
        col.operator("kn5.sync_model_to_physics_ini", text="Sync Model → Physics INIs", icon='FILE_REFRESH')
        r_sync1 = col.row(align=True)
        r_sync1.operator("kn5.sync_blurred_objects_ini", text="Sync Rim Blur (INI)", icon='FILE_REFRESH')
        r_sync1.operator("kn5.sync_brakes_ini", text="Sync Brakes (INI)", icon='MOD_DISPLACE')
        r_sync2 = col.row(align=True)
        r_sync2.operator("kn5.sync_mirrors_ini", text="Sync Mirrors (INI)", icon='CAMERA_DATA')
        r_sync2.operator("kn5.sync_damage_ini", text="Sync Damage (INI)", icon='MOD_EXPLODE')
        col.operator("kn5.sync_instruments_ini", text="Sync Analog Gauges (instruments.ini)", icon='IPO_BEZIER')
        row_phy = col.row(align=True)
        row_phy.operator("kn5.align_wheels_physics", text="Check Wheels vs INI", icon='SNAP_VERTEX')
        row_phy.operator("kn5.generate_power_graph", text="Power Graph", icon='IPO_BEZIER')
        col.operator("kn5.validate_car_for_ac", text="Validate Full Car Folder for AC", icon='CHECKMARK')

        # 3B. Collider (canonical single place!)
        bc_box = layout.box()
        bc_box.label(text="🛡️ Car Collider", icon='PHYSICS')
        row_col = bc_box.row(align=True)
        row_col.operator("kn5.create_auto_collider", text="Generate Collider Mesh", icon='MOD_PHYSICS')
        row_col.operator("kn5.export_collider", text="Export collider.kn5", icon='EXPORT')

        # 3C. Cameras (canonical single place!)
        bc = layout.box()
        bc.label(text="🎥 Vehicle Cameras & Viewpoints", icon='CAMERA_DATA')
        col = bc.column(align=True)
        row_cam_ops = col.row(align=True)
        row_cam_ops.operator("kn5.setup_car_cameras", text="Setup Camera Rig", icon='CAMERA_DATA')
        row_cam_ops.operator("kn5.sync_cameras_to_ini", text="Sync Cameras → INI", icon='FILE_REFRESH')
        bc.label(text="Tip: Move/rotate cameras in viewport — auto-syncs on Export!", icon='INFO')

        bc.label(text="Switch Viewpoint in Viewport:")
        grid = bc.grid_flow(columns=3, align=True)
        for text, ctype in [
            ("Cockpit", "DRIVEREYES"),
            ("Dash", "DASH"),
            ("Bonnet", "BONNET"),
            ("Bumper", "BUMPER"),
            ("Chase", "CHASE"),
        ]:
            op = grid.operator("kn5.switch_active_camera", text=text, icon='VIEW_CAMERA')
            op.camera_type = ctype

        row_ini = bc.row(align=True)
        row_ini.operator("kn5.import_car_cameras", text="Import Cameras", icon='IMPORT')
        row_ini.operator("kn5.export_car_cameras", text="Export Cameras", icon='EXPORT')

        # 3D. Auxiliary Exporters & Extras
        bx = layout.box()
        bx.label(text="📦 Additional Components & CSP", icon='EXPORT')
        col_x = bx.column(align=True)
        r_csp = col_x.row(align=True)
        r_csp.operator("kn5.sync_exhaust_flames_csp", text="Exhaust Flames (CSP)", icon='LIGHT_SUN')
        r_csp.operator("kn5.sync_wipers_csp", text="Wiper Trace (CSP)", icon='MOD_OCEAN')
        r_lod = col_x.row(align=True)
        r_lod.operator("kn5.export_driver_knh", text="driver_base_pos.knh", icon='ARMATURE_DATA')
        r_lod.operator("kn5.export_lod", text="LOD Models (B/C/D)", icon='ARROW_LEFTRIGHT')
        col_x.operator("kn5.generate_csp_config", text="Generate CSP Config (ext_config.ini)", icon='SCRIPT')

        # 3E. Animation
        ba = layout.box()
        ba.label(text="🎬 Animation (ksEditor FBX)", icon='ANIM')
        row_a = ba.row(align=True)
        row_a.operator("kn5.create_part_animation", text="Animation Pivot", icon='EMPTY_AXIS')
        row_a.operator("kn5.export_animation_fbx", text="Export FBX", icon='EXPORT')


# ---------------------------------------------------------------------------
# TRACK — separate section at the bottom (spawns, surfaces, AI, splines)
# ---------------------------------------------------------------------------

class KN5_PT_TrackTools(bpy.types.Panel):
    """Track-only tools, kept separate from car workflow."""
    bl_label = "🏁 Track: Spawns, Surfaces & Data"
    bl_idname = "KN5_PT_TrackTools"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "KN5 Studio"
    bl_parent_id = "KN5_PT_SidebarMain"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout

        bs = layout.box()
        bs.label(text="🏁 Spawns & Timing", icon='EMPTY_AXIS')
        col = bs.column(align=True)
        for prefix, label, _desc in TRACK_DUMMIES[:5]:
            op = col.operator("kn5.create_track_dummy", text=f"+ {label}")
            op.dummy_type = prefix

        bf = layout.box()
        bf.label(text="🛣️ Surface Tag", icon='MOD_PHYSICS')
        grid = bf.grid_flow(columns=3, align=True)
        for prefix, _label, _desc in TRACK_SURFACES:
            op = grid.operator("kn5.tag_surface", text=prefix)
            op.surface_prefix = prefix + "_"

        bt = layout.box()
        bt.label(text="🛣️ AI / Spline / Cameras", icon='CURVE_DATA')
        row = bt.row(align=True)
        row.operator("import_scene.ac_ai", text="Import .AI", icon='IMPORT')
        row.operator("export_scene.ac_ai", text="Export .AI", icon='EXPORT')
        row = bt.row(align=True)
        row.operator("import_scene.ac_csv", text="Import .CSV", icon='IMPORT')
        row.operator("export_scene.ac_csv", text="Export .CSV", icon='EXPORT')
        row = bt.row(align=True)
        row.operator("import_scene.ac_ini", text="Import .INI", icon='IMPORT')
        row.operator("export_scene.ac_ini", text="Export .INI", icon='EXPORT')
        bt.operator("import_scene.ac_fbx_ini", text="Apply .fbx.ini Settings", icon='COLOR')


# ---------------------------------------------------------------------------
# Material Properties Panel (unchanged logic, clearer grouping kept)
# ---------------------------------------------------------------------------

class KN5_PT_MaterialProperties(bpy.types.Panel):
    """Assetto Corsa Material Editor Panel."""
    bl_label = "Assetto Corsa Material"
    bl_idname = "KN5_PT_MaterialProperties"
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = "material"

    @classmethod
    def poll(cls, context):
        return context.material is not None

    def draw(self, context):
        layout = self.layout
        mat = context.material
        ac = getattr(mat, "assettoCorsa", None)
        if not ac:
            layout.label(text="KN5 Material properties not registered.")
            return

        box = layout.box()
        box.label(text="Preset & Auto-Detect", icon='PRESET')
        row = box.row(align=True)
        row.prop(ac, "preset_selector", text="")
        row.operator("kn5.apply_material_preset", text="Apply", icon='CHECKMARK')
        row = box.row(align=True)
        row.operator("kn5.auto_detect_material", text="Auto-Detect", icon='AUTO')
        row.operator("kn5.auto_detect_all_materials", text="Batch All", icon='SHADING_RENDERED')

        box = layout.box()
        box.label(text="Shader", icon='MATERIAL')
        box.prop(ac, "shader_name", text="Shader")
        box.prop(ac, "blend_mode", text="Blend")
        box.prop(ac, "alpha_tested", text="Alpha Tested")
        box.prop(ac, "depth_mode", text="Depth")

        tex_box = layout.box()
        tex_box.label(text="Texture Slots", icon='TEXTURE')
        row = tex_box.row()
        row.template_list(
            "KN5_UL_TextureSlotList", "",
            ac, "texture_slots",
            ac, "texture_slots_active",
            rows=3
        )
        col = row.column(align=True)
        col.operator("kn5.add_texture_slot", text="", icon='ADD')
        col.operator("kn5.remove_texture_slot", text="", icon='REMOVE')

        if 0 <= ac.texture_slots_active < len(ac.texture_slots):
            active_slot = ac.texture_slots[ac.texture_slots_active]
            sub = tex_box.box()
            sub.prop(active_slot, "slot_name", text="Slot")
            sub.prop(active_slot, "image", text="Image")
            sub.prop(active_slot, "override_filename", text="File")

        row = tex_box.row(align=True)
        audit_op = row.operator("kn5.audit_repair_textures", text="Audit", icon='VIEWZOOM')
        audit_op.current_material = True
        repair_op = row.operator("kn5.audit_repair_textures", text="Repair", icon='FILE_REFRESH')
        repair_op.current_material = True
        repair_op.repair = True

        prop_box = layout.box()
        prop_box.label(text="Shader Properties", icon='SCRIPTPLUGINS')
        row = prop_box.row()
        row.template_list(
            "KN5_UL_ShaderPropertyList", "",
            ac, "shader_properties",
            ac, "shader_properties_active",
            rows=3
        )
        col = row.column(align=True)
        col.operator("kn5.add_shader_property", text="", icon='ADD')
        col.operator("kn5.remove_shader_property", text="", icon='REMOVE')

        if 0 <= ac.shader_properties_active < len(ac.shader_properties):
            active_prop = ac.shader_properties[ac.shader_properties_active]
            sub = prop_box.box()
            sub.prop(active_prop, "name", text="Name")
            sub.prop(active_prop, "valueA", text="A", slider=True)
            sub.prop(active_prop, "valueB", text="B")
            sub.prop(active_prop, "valueC", text="C")
            sub.prop(active_prop, "valueD", text="D")


# ---------------------------------------------------------------------------
# Object Properties Panel
# ---------------------------------------------------------------------------

class KN5_PT_ObjectProperties(bpy.types.Panel):
    """Assetto Corsa Object Flags and LOD Panel."""
    bl_label = "Assetto Corsa Object Flags"
    bl_idname = "KN5_PT_ObjectProperties"
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = "object"

    def draw(self, context):
        layout = self.layout
        obj = context.object
        if not obj:
            return

        ac = getattr(obj, "assettoCorsa", None)
        if not ac:
            layout.label(text="Assetto Corsa object properties not registered.")
            return

        box = layout.box()
        box.label(text="Render Flags", icon='RESTRICT_RENDER_OFF')
        col = box.column(align=True)
        col.prop(ac, "renderable", text="Renderable")
        col.prop(ac, "cast_shadows", text="Cast Shadows")
        col.prop(ac, "transparent", text="Transparent")
        col.prop(ac, "visible", text="Visible")

        box = layout.box()
        box.label(text="LOD & Layer", icon='ARROW_LEFTRIGHT')
        col = box.column(align=True)
        col.prop(ac, "lod_in", text="LOD In")
        col.prop(ac, "lod_out", text="LOD Out")
        col.prop(ac, "layer", text="Layer")


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

REGISTER_CLASSES = (
    KN5_UL_ShaderPropertyList,
    KN5_UL_TextureSlotList,
    KN5_PT_SidebarMain,
    KN5_PT_Step1Setup,
    KN5_PT_Step2Materials,
    KN5_PT_Step3Export,
    KN5_PT_TrackTools,
    KN5_PT_MaterialProperties,
    KN5_PT_ObjectProperties,
)


def register():
    for cls in REGISTER_CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(REGISTER_CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass
