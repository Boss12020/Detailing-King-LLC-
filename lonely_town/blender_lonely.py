"""
blender_lonely.py - builds the town of Maplewick in Blender (bpy) and renders the shots for "Lonely Town".
Driven by make_lonely.py (run that, not this):

    python3.13 blender_lonely.py plan.json                # full render (every frame)
    python3.13 blender_lonely.py plan.json --test         # one frame per block at 540x960
    python3.13 blender_lonely.py plan.json --only 3,4     # just those blocks

Each story block names a shot function in SHOTS (bottom of this file).  A shot builds its characters,
animates them and keys the camera.  Hard cuts inside a shot = camera segments that follow each other.
Shots also report monster footsteps, cuts and the monster's eyes (for shake, sounds and lens flares)
in a small JSON file next to the frames.

Everything is built from rounded boxes, cylinders, spheres and curves.  No add-ons.
"""
import json
import math
import os
import random
import sys

import bpy  # noqa: I001  (bpy must come first)
import bmesh
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

R = math.radians
HERE = os.path.dirname(os.path.abspath(__file__))
FONT_FILE = os.path.join(HERE, "fonts", "LilitaOne-Regular.ttf")

# ======================================================================  materials
FOG = None
MATS = {}
TOGGLE = {"win": [], "lamp": [], "cloud": [], "mount": [], "clockface": []}


def fog_group():
    ng = bpy.data.node_groups.new("Fog", "ShaderNodeTree")
    ng.interface.new_socket("Color", in_out="INPUT", socket_type="NodeSocketColor")
    ng.interface.new_socket("Color", in_out="OUTPUT", socket_type="NodeSocketColor")
    n, l = ng.nodes, ng.links
    gi, go = n.new("NodeGroupInput"), n.new("NodeGroupOutput")
    cam = n.new("ShaderNodeCameraData")
    mr = n.new("ShaderNodeMapRange")
    mr.name = "FOGRANGE"
    mr.inputs["From Min"].default_value, mr.inputs["From Max"].default_value = 60, 260
    mr.inputs["To Min"].default_value, mr.inputs["To Max"].default_value = 0.0, 0.5
    mr.clamp = True
    rgb = n.new("ShaderNodeRGB")
    rgb.name = "FOGCOL"
    mix = n.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    a = [s for s in mix.inputs if s.name == "A" and s.type == "RGBA"][0]
    b = [s for s in mix.inputs if s.name == "B" and s.type == "RGBA"][0]
    res = [s for s in mix.outputs if s.type == "RGBA"][0]
    l.new(cam.outputs["View Distance"], mr.inputs["Value"])
    l.new(mr.outputs["Result"], mix.inputs["Factor"])
    l.new(gi.outputs[0], a)
    l.new(rgb.outputs[0], b)
    l.new(res, go.inputs[0])
    return ng


def set_fog(col, amount=0.5):
    FOG.nodes["FOGCOL"].outputs[0].default_value = (*col, 1)
    FOG.nodes["FOGRANGE"].inputs["To Max"].default_value = amount


def new_mat(name):
    m = bpy.data.materials.new(name)
    try:
        m.use_nodes = True
    except Exception:  # noqa: BLE001
        pass
    return m, m.node_tree, m.node_tree.nodes.get("Principled BSDF")


def fogged(nt, src, fog):
    if not fog:
        return src
    g = nt.nodes.new("ShaderNodeGroup")
    g.node_tree = FOG
    nt.links.new(src, g.inputs[0])
    return g.outputs[0]


def mat(name, color, emit=0.0, rough=0.7, alpha=1.0, fog=True, image=None, tile=None, metal=0.0):
    """Flat colour, or an image: tile=None -> decal (UV, with alpha); tile=k -> pattern box-projected in object
    space, k repeats per metre."""
    key = (name, tuple(color), emit, rough, alpha, fog, image, tile)
    if key in MATS:
        return MATS[key]
    m, nt, bsdf = new_mat(name)
    if image:
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = bpy.data.images.load(image, check_existing=True)
        if tile:
            tc = nt.nodes.new("ShaderNodeTexCoord")
            mp = nt.nodes.new("ShaderNodeMapping")
            mp.inputs["Scale"].default_value = (tile, tile, tile)
            nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
            nt.links.new(mp.outputs["Vector"], tex.inputs["Vector"])
            tex.projection, tex.projection_blend = "BOX", 0.2
        else:
            nt.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
            m.surface_render_method = "DITHERED"
        src = tex.outputs["Color"]
    else:
        rgb = nt.nodes.new("ShaderNodeRGB")
        rgb.name = "COL"
        rgb.outputs[0].default_value = (*color, 1)
        src = rgb.outputs[0]
    nt.links.new(fogged(nt, src, fog), bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = metal
    if emit:
        bsdf.inputs["Emission Color"].default_value = (*color, 1)
        bsdf.inputs["Emission Strength"].default_value = emit
        if image:
            nt.links.new(tex.outputs["Color"], bsdf.inputs["Emission Color"])
    if alpha < 1:
        bsdf.inputs["Alpha"].default_value = alpha
        m.surface_render_method = "BLENDED"
    MATS[key] = m
    return m


def tex_path(name):
    return os.path.join(PLAN["tex_dir"], name)


def brick_mat(name, c1, c2, mortar, scale=1.0, fog=True):
    key = ("brick", name)
    if key in MATS:
        return MATS[key]
    m, nt, bsdf = new_mat(name)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    br = nt.nodes.new("ShaderNodeTexBrick")
    br.inputs["Scale"].default_value = scale
    br.inputs["Mortar Size"].default_value = 0.025
    br.inputs["Color1"].default_value = (*c1, 1)
    br.inputs["Color2"].default_value = (*c2, 1)
    br.inputs["Mortar"].default_value = (*mortar, 1)
    br.inputs["Brick Width"].default_value = 0.5
    br.inputs["Row Height"].default_value = 0.22
    br.offset = 0.5
    # brick texture runs in X/Y; feed it (x+y, z) so it shows on every wall
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    add = nt.nodes.new("ShaderNodeMath")
    comb = nt.nodes.new("ShaderNodeCombineXYZ")
    nt.links.new(tc.outputs["Object"], sep.inputs[0])
    nt.links.new(sep.outputs["X"], add.inputs[0])
    nt.links.new(sep.outputs["Y"], add.inputs[1])
    nt.links.new(add.outputs[0], comb.inputs["X"])
    nt.links.new(sep.outputs["Z"], comb.inputs["Y"])
    nt.links.new(comb.outputs[0], br.inputs["Vector"])
    nt.links.new(fogged(nt, br.outputs["Color"], fog), bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.85
    MATS[key] = m
    return m


def cobble_mat():
    m, nt, bsdf = new_mat("cobble")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    br = nt.nodes.new("ShaderNodeTexBrick")
    br.inputs["Scale"].default_value = 1.4
    br.inputs["Mortar Size"].default_value = 0.035
    br.inputs["Color1"].default_value = (0.50, 0.46, 0.44, 1)
    br.inputs["Color2"].default_value = (0.62, 0.57, 0.52, 1)
    br.inputs["Mortar"].default_value = (0.26, 0.24, 0.24, 1)
    br.inputs["Brick Width"].default_value = 0.7
    br.inputs["Row Height"].default_value = 0.45
    br.offset = 0.5
    nt.links.new(tc.outputs["Object"], br.inputs["Vector"])
    nt.links.new(fogged(nt, br.outputs["Color"], True), bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.9
    return m


def toggle_mat(name, base, glow, kind, rough=0.3, fog=True, image=None):
    """Material whose glow is switched by the lighting preset (windows, lamps, clock face)."""
    m, nt, bsdf = new_mat(name)
    if image:
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = bpy.data.images.load(image, check_existing=True)
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Emission Color"])
    else:
        rgb = nt.nodes.new("ShaderNodeRGB")
        rgb.name = "COL"
        rgb.outputs[0].default_value = (*base, 1)
        nt.links.new(fogged(nt, rgb.outputs[0], fog), bsdf.inputs["Base Color"])
        bsdf.inputs["Emission Color"].default_value = (*glow, 1)
    bsdf.inputs["Roughness"].default_value = rough
    TOGGLE[kind].append(m)
    return m


def monster_skin():
    """Dark red skin with glowing red veins (Voronoi cell edges, wobbled by noise)."""
    if "mskin" in MATS:
        return MATS["mskin"]
    m, nt, bsdf = new_mat("mskin")
    n, l = nt.nodes, nt.links
    tc = n.new("ShaderNodeTexCoord")
    noise = n.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 1.6
    mixv = n.new("ShaderNodeMix")
    mixv.data_type = "VECTOR"
    mixv.inputs["Factor"].default_value = 0.5
    l.new(tc.outputs["Object"], noise.inputs["Vector"])
    l.new(tc.outputs["Object"], [s for s in mixv.inputs if s.name == "A" and s.type == "VECTOR"][0])
    l.new(noise.outputs["Color"], [s for s in mixv.inputs if s.name == "B" and s.type == "VECTOR"][0])
    vor = n.new("ShaderNodeTexVoronoi")
    vor.feature = "DISTANCE_TO_EDGE"
    vor.inputs["Scale"].default_value = 2.1
    l.new([s for s in mixv.outputs if s.type == "VECTOR"][0], vor.inputs["Vector"])
    mr = n.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value, mr.inputs["From Max"].default_value = 0.0, 0.035
    mr.inputs["To Min"].default_value, mr.inputs["To Max"].default_value = 1.0, 0.0
    mr.clamp = True
    l.new(vor.outputs["Distance"], mr.inputs["Value"])
    em = n.new("ShaderNodeMath")
    em.operation = "MULTIPLY"
    em.name = "VEINS"
    em.inputs[1].default_value = 9.0
    l.new(mr.outputs["Result"], em.inputs[0])
    l.new(em.outputs[0], bsdf.inputs["Emission Strength"])
    bsdf.inputs["Emission Color"].default_value = (1.0, 0.06, 0.03, 1)
    rgb = n.new("ShaderNodeRGB")
    rgb.outputs[0].default_value = (0.24, 0.022, 0.025, 1)
    l.new(rgb.outputs[0], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.45
    try:
        bsdf.inputs["Coat Weight"].default_value = 0.25
    except Exception:  # noqa: BLE001
        pass
    MATS["mskin"] = m
    return m


# ======================================================================  meshes / objects
MESH = {}
DEFAULT_MAT = None


def _store(key, fn, smooth=False, sharp=None):
    me = bpy.data.meshes.new(str(key))
    bm = bmesh.new()
    newf = fn(bm)
    if smooth:
        for f in bm.faces:
            f.smooth = True
        if sharp is not None:
            for e in bm.edges:
                if len(e.link_faces) == 2 and e.calc_face_angle(0) > sharp:
                    e.smooth = False
        if newf is not None:                        # rounded box: flat faces stay flat, bevels are smooth
            for e in bm.edges:
                lf = e.link_faces
                if len(lf) == 2 and ((lf[0] in newf) != (lf[1] in newf)):
                    e.smooth = False
    bm.to_mesh(me)
    bm.free()
    me.materials.append(DEFAULT_MAT)
    MESH[key] = me
    return key


def build_meshes():
    global DEFAULT_MAT
    DEFAULT_MAT = mat("default", (0.8, 0.8, 0.8))
    _store("cube", lambda bm: bmesh.ops.create_cube(bm, size=1.0) and None)
    _store("cyl", lambda bm: bmesh.ops.create_cone(bm, cap_ends=True, segments=24, radius1=0.5, radius2=0.5,
                                                   depth=1.0) and None, smooth=True, sharp=R(50))
    _store("prism", lambda bm: bmesh.ops.create_cone(bm, cap_ends=True, segments=3, radius1=0.5, radius2=0.5,
                                                     depth=1.0) and None)
    _store("cone", lambda bm: bmesh.ops.create_cone(bm, cap_ends=True, segments=16, radius1=0.5, radius2=0.0,
                                                    depth=1.0) and None, smooth=True, sharp=R(60))
    _store("mount", lambda bm: bmesh.ops.create_cone(bm, cap_ends=True, segments=9, radius1=0.5, radius2=0.0,
                                                     depth=1.0) and None)
    _store("sphere", lambda bm: bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=14, radius=0.5) and None,
           smooth=True)
    me = bpy.data.meshes.new("decal")                 # 1x1 plane in XZ facing -Y, with UVs
    me.from_pydata([(-0.5, 0, -0.5), (0.5, 0, -0.5), (0.5, 0, 0.5), (-0.5, 0, 0.5)], [], [(0, 1, 2, 3)])
    uv = me.uv_layers.new()
    for i, co in enumerate([(0, 0), (1, 0), (1, 1), (0, 1)]):
        uv.data[i].uv = co
    me.materials.append(DEFAULT_MAT)
    MESH["decal"] = me


def rbox(sx, sy, sz, r=None):
    """Rounded box with real dimensions (cached).  Use with size=(1,1,1)."""
    r = min(0.14, 0.22 * min(sx, sy, sz)) if r is None else r
    key = ("rbox", round(sx, 3), round(sy, 3), round(sz, 3), round(r, 3))
    if key in MESH:
        return key

    def fn(bm):
        bmesh.ops.create_cube(bm, size=1.0)
        bmesh.ops.scale(bm, vec=(sx, sy, sz), verts=bm.verts)
        res = bmesh.ops.bevel(bm, geom=list(bm.edges) + list(bm.verts), offset=r, segments=3, affect="EDGES",
                              profile=0.5)
        return set(res["faces"])
    return _store(key, fn, smooth=True)


def taper(r1, r2, h):
    """Tapered smooth tube along Z, centred, real size (cached)."""
    key = ("taper", round(r1, 3), round(r2, 3), round(h, 3))
    if key in MESH:
        return key
    return _store(key, lambda bm: bmesh.ops.create_cone(bm, cap_ends=True, segments=18, radius1=r1, radius2=r2,
                                                        depth=h) and None, smooth=True, sharp=R(60))


COLL = {}


def obj(name, mesh="cube", loc=(0, 0, 0), size=(1, 1, 1), rot=(0, 0, 0), m=None, parent=None, coll="SHOT"):
    o = bpy.data.objects.new(name, MESH[mesh] if mesh else None)
    COLL[coll].objects.link(o)
    o.location, o.scale, o.rotation_euler = loc, size, rot
    if parent:
        o.parent = parent
    if m is not None and mesh:
        o.material_slots[0].link = "OBJECT"
        o.material_slots[0].material = m
    return o


def box(name, loc, dims, m, parent=None, coll="SHOT", rot=(0, 0, 0), r=None):
    return obj(name, rbox(*dims, r=r), loc, rot=rot, m=m, parent=parent, coll=coll)


def empty(name, loc=(0, 0, 0), parent=None, coll="SHOT", rot=(0, 0, 0)):
    o = obj(name, None, loc, rot=rot, parent=parent, coll=coll)
    o.empty_display_size = 0.3
    return o


def text(name, body, loc, size, m, rot=(R(90), 0, 0), extrude=0.04, parent=None, coll="SHOT", align="CENTER"):
    cu = bpy.data.curves.new(name, "FONT")
    cu.body = body
    cu.size = size
    cu.extrude = extrude
    cu.align_x, cu.align_y = align, "CENTER"
    try:
        cu.font = bpy.data.fonts.load(FONT_FILE, check_existing=True)
    except Exception:  # noqa: BLE001
        pass
    o = bpy.data.objects.new(name, cu)
    COLL[coll].objects.link(o)
    o.location, o.rotation_euler = loc, rot
    o.data.materials.append(m)
    if parent:
        o.parent = parent
    return o


def tube(name, pts, radius, m, parent=None, coll="SHOT"):
    """Smooth glowing tube through points (ribs, veins)."""
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = radius
    cu.bevel_resolution = 2
    cu.use_fill_caps = True
    sp = cu.splines.new("NURBS")
    sp.points.add(len(pts) - 1)
    for p, co in zip(sp.points, pts):
        p.co = (*co, 1)
    sp.use_endpoint_u = True
    sp.order_u = 3
    o = bpy.data.objects.new(name, cu)
    COLL[coll].objects.link(o)
    o.data.materials.append(m)
    if parent:
        o.parent = parent
    return o


def point_light(name, loc, energy, color, radius=0.5, parent=None, coll="SHOT"):
    L = bpy.data.lights.new(name, "POINT")
    L.energy, L.color, L.shadow_soft_size = energy, color, radius
    o = bpy.data.objects.new(name, L)
    COLL[coll].objects.link(o)
    o.location = loc
    if parent:
        o.parent = parent
    return o


# ======================================================================  keyframes
INTERP = {"kind": "BEZIER"}


def interp(kind):
    """Interpolation for the keys inserted next (this bpy ignores the user-preference default)."""
    INTERP["kind"] = kind


def _fcurve(o, path, idx):
    ad = o.animation_data
    if not ad or not ad.action:
        return None
    try:
        from bpy_extras import anim_utils
        cb = anim_utils.action_get_channelbag_for_slot(ad.action, ad.action_slot)
        return cb.fcurves.find(path, index=idx)
    except Exception:  # noqa: BLE001
        return ad.action.fcurves.find(path, index=idx)


def _set_interp(o, path, idx, f):
    if INTERP["kind"] == "BEZIER":
        return
    fc = _fcurve(o, path, idx)
    if fc is None:
        return
    for kp in fc.keyframe_points:
        if abs(kp.co[0] - f) < 0.01:
            kp.interpolation = INTERP["kind"]


def key(o, path, f, value=None):
    if value is not None:
        setattr(o, path, value)
    o.keyframe_insert(path, frame=f)
    v = getattr(o, path)
    for i in range(len(v) if hasattr(v, "__len__") else 1):
        _set_interp(o, path, i if hasattr(v, "__len__") else 0, f)


def key_idx(o, path, idx, f, value):
    getattr(o, path)[idx] = value
    o.keyframe_insert(path, index=idx, frame=f)
    _set_interp(o, path, idx, f)


def hide_key(o, f, hidden):
    o.hide_render = hidden
    o.keyframe_insert("hide_render", frame=f)


def visible_between(objs, f0, f1=None):
    for o in objs:
        hide_key(o, 0, f0 > 1)
        if f0 > 1:
            hide_key(o, f0, False)
        if f1 is not None:
            hide_key(o, f1, True)


def hide_from(objs, f):
    """Visible until frame f, hidden after."""
    for o in objs:
        if not (o.animation_data and o.animation_data.action):
            hide_key(o, 0, False)
        hide_key(o, f, True)


def every(ch):
    return ch["parts"] + list(ch["faces"].values())


def ease(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def lerp(a, b, t):
    return Vector(a) + (Vector(b) - Vector(a)) * t


def lin(p0, p1, f0, f1):
    """Position function for a straight walk p0 -> p1 between frames f0..f1."""
    p0, p1 = Vector(p0), Vector(p1)
    return lambda f: p0 + (p1 - p0) * max(0.0, min(1.0, (f - f0) / max(1, f1 - f0)))


def wpos(o, f):
    bpy.context.scene.frame_set(int(f))
    return o.matrix_world.translation.copy()


def head_frame(m, f):
    """World position, facing direction and up of the monster's face at frame f."""
    bpy.context.scene.frame_set(int(f))
    mw = m["head"].matrix_world
    pos = mw @ Vector((0, -0.6, 0.6))
    fwd = (mw.to_3x3() @ Vector((0, -1, 0))).normalized()
    up = (mw.to_3x3() @ Vector((0, 0, 1))).normalized()
    return pos, fwd, up


def face_cam(m, f, dist=12.0, up=1.0, side=2.0):
    pos, fwd, upv = head_frame(m, f)
    sidev = fwd.cross(Vector((0, 0, 1))).normalized()
    return pos + fwd * dist + Vector((0, 0, up)) + sidev * side, pos


# ======================================================================  report (steps, cuts, eyes)
META = {"steps": [], "cuts": [], "eyes": [], "thuds": []}


def step_at(f, strength=1.0):
    META["steps"].append([int(f), strength])


# ======================================================================  people
SKINS = [(0.98, 0.80, 0.66), (0.93, 0.70, 0.52), (0.78, 0.54, 0.38), (0.55, 0.36, 0.24)]
WHITE, BLACK = (0.95, 0.95, 0.93), (0.06, 0.06, 0.07)
DENIM, NAVY = (0.22, 0.36, 0.62), (0.14, 0.18, 0.34)
FACES = ("happy", "smile", "neutral", "worried", "angry", "shocked", "sad", "scared", "determined")


def face_png(kind):
    return tex_path(f"face_{kind}.png")


def P_(name, dims, loc, col, parent, coll, parts, rot=(0, 0, 0), tex=None, tile=2.5, emit=0.0):
    m = mat("c", col, emit=emit) if tex is None else mat("pat", (1, 1, 1), image=tex_path(tex), tile=tile)
    o = box(name, loc, dims, m, parent=parent, coll=coll, rot=rot)
    parts.append(o)
    return o


def person(name, loc=(0, 0, 0), facing=0.0, scale=1.0, skin=SKINS[0], top=(0.9, 0.3, 0.3), tex=None,
           outfit="shirt", pants=DENIM, hair="short", hair_col=(0.3, 0.18, 0.1), hat=None, hat_col=(0.85, 0.2, 0.2),
           glasses=False, mustache=None, cane=False, faces=("happy",), shoes=(0.16, 0.12, 0.12), coll="SHOT"):
    """Blocky townsperson: big rounded square head with a flat cartoon face decal.  Feet at the root,
    facing -Y before `facing` (degrees about Z).  faces = face decals it can switch between (first is shown)."""
    root = empty(name, loc, coll=coll, rot=(0, 0, R(facing)))
    root.scale = (scale, scale, scale)
    parts = []

    def P(nm, dims, lo, col, parent, rot=(0, 0, 0), tx=None, tile=2.5):
        return P_(name + nm, dims, lo, col, parent, coll, parts, rot, tx, tile)
    # ---- body / outfit
    body_tex = tex if outfit not in ("jacket", "suit", "tank") else None
    if outfit == "jacket":                       # open jacket over a tank top
        P("_body", (0.94, 0.54, 1.0), (0, 0, 1.45), BLACK, root)
        P("_jb", (1.02, 0.2, 1.04), (0, 0.2, 1.45), top, root)
        for s in (-1, 1):
            P(f"_js{s}", (0.18, 0.6, 1.04), (0.43 * s, 0, 1.45), top, root)
            P(f"_jf{s}", (0.24, 0.12, 1.02), (0.36 * s, -0.25, 1.45), top, root)
            P(f"_jc{s}", (0.2, 0.16, 0.3), (0.3 * s, -0.24, 1.84), top, root, rot=(0, 0, 0))
        arm_col = top
    elif outfit == "tank":                       # white T-shirt under a black tank top
        P("_body", (0.96, 0.56, 1.0), (0, 0, 1.45), WHITE, root)
        P("_tank", (0.66, 0.6, 0.96), (0, 0, 1.43), BLACK, root)
        arm_col = WHITE
    elif outfit == "suit":
        P("_body", (0.98, 0.58, 1.0), (0, 0, 1.45), top, root)
        P("_shirt", (0.34, 0.04, 0.62), (0, -0.29, 1.62), WHITE, root)
        P("_tie", (0.13, 0.05, 0.6), (0, -0.315, 1.56), (0.85, 0.08, 0.08), root)
        arm_col = top
    elif outfit == "overalls":
        P("_body", (0.96, 0.56, 1.0), (0, 0, 1.45), top, root, tx=tex)
        P("_ovl", (1.0, 0.6, 0.42), (0, 0, 1.15), DENIM, root)
        P("_bib", (0.56, 0.06, 0.5), (0, -0.29, 1.5), DENIM, root)
        for s in (-1, 1):
            P(f"_strap{s}", (0.12, 0.6, 0.06), (0.26 * s, 0, 1.94), DENIM, root)
        arm_col = top
    elif outfit == "cardigan":
        P("_body", (0.98, 0.58, 1.0), (0, 0, 1.45), top, root, tx=body_tex)
        P("_under", (0.24, 0.04, 0.98), (0, -0.29, 1.45), WHITE, root)
        arm_col = top
    else:
        P("_body", (0.98, 0.58, 1.0), (0, 0, 1.45), top, root, tx=body_tex)
        arm_col = top
    legs, arms = [], []
    for side in (-1, 1):
        lp = empty(name + f"_leg{side}", (0.24 * side, 0, 0.98), parent=root, coll=coll)
        P(f"_legm{side}", (0.44, 0.48, 0.92), (0, 0, -0.44), pants, lp)
        P(f"_shoe{side}", (0.46, 0.62, 0.18), (0, -0.07, -0.89), shoes, lp)
        legs.append(lp)
        ap = empty(name + f"_arm{side}", (0.66 * side, 0, 1.86), parent=root, coll=coll)
        tx = tex if outfit in ("shirt", "cardigan", "overalls", "sweater") and tex else None
        P(f"_armm{side}", (0.32, 0.42, 0.82), (0, 0, -0.36), arm_col, ap, tx=tx)
        P(f"_hand{side}", (0.3, 0.38, 0.26), (0, 0, -0.86), skin, ap)
        arms.append(ap)
    # ---- head
    hp = empty(name + "_neck", (0, 0, 1.95), parent=root, coll=coll)
    P("_head", (1.16, 1.1, 1.1), (0, 0, 0.6), skin, hp)
    face_objs = {}
    for i, k in enumerate(faces):
        o = obj(name + "_face_" + k, "decal", (0, -0.556, 0.58), (1.0, 1, 1.0),
                m=mat("face_" + k, (1, 1, 1), image=face_png(k)), parent=hp, coll=coll)
        o.visible_shadow = False
        face_objs[k] = o
        if len(faces) > 1:
            hide_key(o, 0, i > 0)
    if glasses:
        g = obj(name + "_glasses", "decal", (0, -0.566, 0.58), (1.0, 1, 1.0),
                m=mat("glasses", (1, 1, 1), image=tex_path("glasses.png")), parent=hp, coll=coll)
        g.visible_shadow = False
        parts.append(g)
    if mustache:
        for s in (-1, 1):
            P(f"_must{s}", (0.27, 0.1, 0.11), (0.13 * s, -0.575, 0.5), mustache, hp, rot=(0, R(-16 * s), 0))
    hc = hair_col
    if hair in ("short", "bun", "long", "pony"):
        P("_hair", (1.24, 1.18, 0.3), (0, 0.02, 1.2), hc, hp)
        P("_hairb", (1.24, 0.22, 0.8), (0, 0.5, 0.86), hc, hp)
        P("_hairf", (1.24, 0.22, 0.2), (0, -0.5, 1.08), hc, hp)
        for s in (-1, 1):
            P(f"_hairs{s}", (0.14, 0.9, 0.42), (0.6 * s, 0.08, 0.98), hc, hp)
    if hair == "bun":
        o = obj(name + "_bun", "sphere", (0, 0.3, 1.45), (0.6, 0.6, 0.55), m=mat("c", hc), parent=hp, coll=coll)
        parts.append(o)
    if hair == "long":
        for s in (-1, 1):
            P(f"_hairl{s}", (0.16, 0.95, 1.0), (0.62 * s, 0.05, 0.5), hc, hp)
        P("_hairlb", (1.24, 0.2, 1.25), (0, 0.55, 0.48), hc, hp)
    if hair == "pony":
        P("_pony", (0.34, 0.34, 0.8), (0, 0.72, 0.5), hc, hp, rot=(R(-20), 0, 0))
    if hair == "bald":
        for s in (-1, 1):
            P(f"_hairs{s}", (0.14, 0.7, 0.36), (0.6 * s, 0.12, 0.72), hc, hp)
        P("_hairb", (1.1, 0.16, 0.36), (0, 0.56, 0.72), hc, hp)
    if hair == "spiky":                          # Ollie: spiky blond hair
        P("_hair", (1.24, 1.18, 0.3), (0, 0.04, 1.2), hc, hp)
        P("_hairb", (1.24, 0.22, 0.75), (0, 0.5, 0.88), hc, hp)
        for s in (-1, 1):
            P(f"_hairs{s}", (0.14, 0.8, 0.4), (0.6 * s, 0.12, 1.0), hc, hp)
        hm = mat("c", hc)
        for k, (x, y, z, rx, ry, sc_) in enumerate((
                (-0.38, -0.42, 1.28, -40, -20, 0.62), (0.0, -0.46, 1.32, -48, 0, 0.7), (0.38, -0.42, 1.28, -40, 20, 0.62),
                (-0.32, 0.0, 1.4, -8, -26, 0.75), (0.08, 0.02, 1.45, 4, 6, 0.85), (0.4, 0.05, 1.38, 6, 30, 0.7),
                (-0.2, 0.38, 1.36, 30, -18, 0.7), (0.24, 0.4, 1.36, 34, 18, 0.7), (-0.56, -0.2, 1.22, -20, -50, 0.5),
                (0.56, -0.2, 1.22, -20, 50, 0.5))):
            o = obj(name + f"_spk{k}", "cone", (x, y, z + 0.18 * sc_), (0.42 * sc_, 0.42 * sc_, 0.75 * sc_),
                    rot=(R(rx), R(ry), 0), m=hm, parent=hp, coll=coll)
            parts.append(o)
    if hair == "curly":                          # Jay: curly black hair
        hm = mat("c", hc)
        rng = random.Random(len(name))
        pts = [(x, y, 1.22) for x in (-0.45, -0.15, 0.15, 0.45) for y in (-0.42, -0.12, 0.18, 0.46)]
        pts += [(x, 0.6, z) for x in (-0.42, 0.0, 0.42) for z in (0.6, 0.95)]
        pts += [(0.62 * s, y, z) for s in (-1, 1) for y in (-0.15, 0.25) for z in (0.95,)]
        pts += [(x, -0.56, 1.08) for x in (-0.4, 0.0, 0.4)]
        for k, (x, y, z) in enumerate(pts):
            r = 0.36 + rng.uniform(-0.03, 0.05)
            o = obj(name + f"_curl{k}", "sphere", (x, y, z), (r, r, r * 0.9), m=hm, parent=hp, coll=coll)
            parts.append(o)
    # ---- hats
    if hat == "cap":
        P("_cap", (1.28, 1.22, 0.4), (0, 0.02, 1.25), hat_col, hp)
        P("_bill", (0.95, 0.62, 0.09), (0, -0.82, 1.1), hat_col, hp)
    elif hat == "top":
        hm = mat("c", BLACK, rough=0.4)
        hb = empty(name + "_hat", (0, 0, 1.15), parent=hp, coll=coll)
        parts.append(obj(name + "_brim", "cyl", (0, 0, 0.04), (1.55, 1.5, 0.08), m=hm, parent=hb, coll=coll))
        parts.append(obj(name + "_crown", "cyl", (0, 0, 0.75), (1.0, 0.98, 1.4), m=hm, parent=hb, coll=coll))
        parts.append(obj(name + "_band", "cyl", (0, 0, 0.22), (1.02, 1.0, 0.22), m=mat("c", (0.55, 0.06, 0.08)),
                         parent=hb, coll=coll))
        parts[-1].name = name + "_band"
    elif hat == "beanie":
        P("_beanie", (1.28, 1.22, 0.5), (0, 0.02, 1.28), hat_col, hp)
    elif hat == "sun":
        parts.append(obj(name + "_sbrim", "cyl", (0, 0, 1.2), (2.0, 2.0, 0.06), m=mat("c", hat_col), parent=hp,
                         coll=coll))
        parts.append(obj(name + "_scrown", "cyl", (0, 0, 1.4), (1.25, 1.2, 0.45), m=mat("c", hat_col), parent=hp,
                         coll=coll))
    if cane:
        cm = mat("c", (0.4, 0.24, 0.12))
        parts.append(obj(name + "_cane", "cyl", (0, -0.12, -1.34), (0.1, 0.1, 1.0), m=cm, parent=arms[1], coll=coll))
        parts.append(obj(name + "_caneh", "cyl", (0, -0.0, -0.86), (0.1, 0.1, 0.4), rot=(R(90), 0, 0), m=cm,
                         parent=arms[1], coll=coll))
    hat_obj = bpy.data.objects.get(name + "_hat")
    return dict(name=name, root=root, arms=arms, legs=legs, head=hp, parts=parts, faces=face_objs, scale=scale,
                cane=cane, hat=hat_obj)


def set_face(ch, f, kind):
    for k, o in ch["faces"].items():
        hide_key(o, f, k != kind)


def walk(ch, f0, f1, p0, p1, period=16, swing=0.55, start_phase=0.0):
    interp("LINEAR")
    key(ch["root"], "location", f0, Vector(p0))
    key(ch["root"], "location", f1, Vector(p1))
    swing_limbs(ch, f0, f1, period, swing, start_phase)


def swing_limbs(ch, f0, f1, period=16, swing=0.55, start_phase=0.0, arms=True):
    interp("LINEAR")
    for f in range(int(f0), int(f1) + 1, 2):
        a = math.sin(2 * math.pi * (f - f0) / period + start_phase) * swing
        key_idx(ch["legs"][0], "rotation_euler", 0, f, a)
        key_idx(ch["legs"][1], "rotation_euler", 0, f, -a)
        if arms:
            key_idx(ch["arms"][0], "rotation_euler", 0, f, -a * 0.9)
            if not ch.get("cane"):
                key_idx(ch["arms"][1], "rotation_euler", 0, f, a * 0.9)
    for limb in ch["legs"] + (ch["arms"] if arms else []):
        key_idx(limb, "rotation_euler", 0, int(f1) + 3, 0.0)


def run(ch, f0, f1, p0, p1, period=10, swing=1.0, bob=0.14, lean=12):
    walk(ch, f0, f1, p0, p1, period, swing)
    interp("LINEAR")
    half = max(2, period // 2)
    for k, f in enumerate(range(int(f0), int(f1) + 1, half)):
        z = p0[2] + (p1[2] - p0[2]) * (f - f0) / max(1, f1 - f0)
        key_idx(ch["root"], "location", 2, f, z + (bob if k % 2 else 0.0))
    key_idx(ch["root"], "location", 2, int(f1), p1[2])
    interp("BEZIER")
    key_idx(ch["root"], "rotation_euler", 0, int(f0), 0.0)
    key_idx(ch["root"], "rotation_euler", 0, int(f0) + 4, R(lean))
    key_idx(ch["root"], "rotation_euler", 0, int(f1), R(lean))
    key_idx(ch["root"], "rotation_euler", 0, int(f1) + 5, 0.0)


def turn(ch, f0, f1, a0, a1):
    interp("BEZIER")
    key_idx(ch["root"], "rotation_euler", 2, f0, R(a0))
    key_idx(ch["root"], "rotation_euler", 2, f1, R(a1))


def head_turn(ch, f0, f1, a0, a1, axis=2):
    interp("BEZIER")
    key_idx(ch["head"], "rotation_euler", axis, f0, R(a0))
    key_idx(ch["head"], "rotation_euler", axis, f1, R(a1))


def wave(ch, f0, f1, side=1, period=12):
    interp("BEZIER")
    arm = ch["arms"][0 if side < 0 else 1]
    key_idx(arm, "rotation_euler", 1, f0, 0.0)
    for f in range(int(f0) + 6, int(f1), period):
        key_idx(arm, "rotation_euler", 1, f, -2.6 * side)
        key_idx(arm, "rotation_euler", 1, f + period // 2, -2.0 * side)


def arm_pose(ch, side, f0, f1, rx, ry=0.0):
    """Swing an arm to (rx about X, ry about Y) between f0 and f1. rx<0 = forward."""
    interp("BEZIER")
    arm = ch["arms"][0 if side < 0 else 1]
    key_idx(arm, "rotation_euler", 0, f0, arm.rotation_euler.x)
    key_idx(arm, "rotation_euler", 1, f0, arm.rotation_euler.y)
    key_idx(arm, "rotation_euler", 0, f1, rx)
    key_idx(arm, "rotation_euler", 1, f1, ry)


def bounce(ch, f0, f1, period=12, h=0.3):
    interp("BEZIER")
    z0 = ch["root"].location.z
    for f in range(int(f0), int(f1), period):
        key_idx(ch["root"], "location", 2, f, z0)
        key_idx(ch["root"], "location", 2, f + period // 2, z0 + h)
    key_idx(ch["root"], "location", 2, int(f1), z0)


def sit_static(ch, ground=0.0, arms=-0.35):
    ch["root"].location.z = ground - 0.74 * ch["scale"]
    for lp in ch["legs"]:
        lp.rotation_euler.x = R(-90)
    for ap in ch["arms"]:
        ap.rotation_euler.x = arms


def lie_fallen(ch, f0, f1, loc):
    """Trip and land on the ground, propped up on the elbows (face toward -Y local)."""
    interp("BEZIER")
    r = ch["root"]
    key_idx(r, "rotation_euler", 0, f0, r.rotation_euler.x)
    key(r, "location", f0)
    key_idx(r, "rotation_euler", 0, f1, R(70))
    key(r, "location", f1, Vector(loc))
    for ap in ch["arms"]:
        key_idx(ap, "rotation_euler", 0, f0, ap.rotation_euler.x)
        key_idx(ap, "rotation_euler", 0, f1, R(-120))


def dog(name, loc, facing=0.0, scale=1.0, col=(0.85, 0.6, 0.32), coll="SHOT"):
    """Rounded blocky dog facing -Y before rotation."""
    root = empty(name, loc, coll=coll, rot=(0, 0, R(facing)))
    root.scale = (scale, scale, scale)
    body, dark = mat("c", col), mat("c", tuple(c * 0.62 for c in col))
    parts = [box(name + "_b", (0, 0, 0.75), (0.62, 1.25, 0.6), body, root, coll),
             box(name + "_h", (0, -0.74, 1.18), (0.6, 0.56, 0.56), body, root, coll),
             box(name + "_sn", (0, -1.07, 1.06), (0.34, 0.24, 0.26), dark, root, coll),
             box(name + "_t", (0, 0.72, 1.08), (0.13, 0.13, 0.44), dark, root, coll, rot=(R(30), 0, 0))]
    for side in (-1, 1):
        parts.append(box(name + f"_e{side}", (0.24 * side, -0.68, 1.5), (0.15, 0.2, 0.24), dark, root, coll))
        parts.append(box(name + f"_ey{side}", (0.15 * side, -1.03, 1.28), (0.1, 0.04, 0.12),
                         mat("c", (0.04, 0.04, 0.04)), root, coll))
    legs = []
    for i, (lx, ly) in enumerate(((-0.2, -0.42), (0.2, -0.42), (-0.2, 0.42), (0.2, 0.42))):
        lp = empty(name + f"_l{i}", (lx, ly, 0.55), parent=root, coll=coll)
        parts.append(box(name + f"_lm{i}", (0, 0, -0.27), (0.2, 0.2, 0.56), dark, lp, coll))
        legs.append(lp)
    return dict(root=root, legs=legs, parts=parts)


def dog_walk(dg, f0, f1, p0, p1, period=10):
    interp("LINEAR")
    key(dg["root"], "location", f0, Vector(p0))
    key(dg["root"], "location", f1, Vector(p1))
    for f in range(int(f0), int(f1) + 1, 2):
        a = math.sin(2 * math.pi * (f - f0) / period) * 0.6
        for i, lp in enumerate(dg["legs"]):
            key_idx(lp, "rotation_euler", 0, f, a if i in (0, 3) else -a)


# --- the cast
OLLIE = dict(scale=0.8, outfit="jacket", top=(0.96, 0.96, 0.95), pants=(0.25, 0.25, 0.28), hair="spiky",
             hair_col=(1.0, 0.82, 0.22), skin=SKINS[0])
JAY = dict(scale=0.8, outfit="sweater", tex="stripes_red.png", pants=DENIM, hair="curly", hair_col=(0.07, 0.05, 0.05),
           skin=SKINS[2])
MAYOR = dict(scale=1.08, outfit="suit", top=(0.16, 0.16, 0.2), pants=(0.14, 0.14, 0.17), hair="bald",
             hair_col=(0.6, 0.6, 0.62), hat="top", mustache=(0.62, 0.62, 0.64), skin=SKINS[1], shoes=BLACK)
PETERS = dict(outfit="cardigan", tex="plaid_brown.png", pants=(0.35, 0.3, 0.26), hair="bald",
              hair_col=(0.85, 0.85, 0.85), hat="cap", hat_col=(0.3, 0.33, 0.4), glasses=True,
              mustache=(0.85, 0.85, 0.85), cane=True, skin=SKINS[0])
TOWN = [
    dict(outfit="cardigan", tex="polka_pink.png", pants=(0.3, 0.3, 0.45), hair="bun", hair_col=(0.8, 0.8, 0.82),
         glasses=True, cane=True, skin=SKINS[0]),                                                  # grandma
    dict(outfit="shirt", tex="plaid_green.png", pants=DENIM, hair="short", hair_col=(0.35, 0.2, 0.1), hat="cap",
         hat_col=(0.9, 0.25, 0.2), skin=SKINS[1]),
    dict(outfit="tank", pants=(0.3, 0.3, 0.34), hair="short", hair_col=(0.1, 0.07, 0.06), skin=SKINS[3]),
    dict(outfit="overalls", top=(0.98, 0.85, 0.3), hair="pony", hair_col=(0.75, 0.4, 0.15), skin=SKINS[0]),
    dict(outfit="shirt", tex="stripes_navy.png", pants=(0.85, 0.8, 0.7), hair="long", hair_col=(0.2, 0.12, 0.08),
         skin=SKINS[2]),
    dict(outfit="jacket", top=(0.25, 0.55, 0.85), pants=(0.2, 0.2, 0.25), hair="short", hair_col=(0.9, 0.6, 0.2),
         hat="beanie", hat_col=(0.95, 0.75, 0.2), skin=SKINS[1]),
    dict(outfit="cardigan", tex="polka_teal.png", pants=(0.45, 0.3, 0.25), hair="bun", hair_col=(0.9, 0.9, 0.92),
         glasses=True, skin=SKINS[2]),                                                             # grandma 2
    dict(outfit="shirt", top=(0.55, 0.85, 0.4), pants=DENIM, hair="bald", hair_col=(0.3, 0.2, 0.15), glasses=True,
         skin=SKINS[3]),
    dict(outfit="shirt", tex="plaid_red.png", pants=(0.25, 0.25, 0.3), hair="long", hair_col=(0.95, 0.8, 0.45),
         skin=SKINS[0]),
    dict(outfit="overalls", top=(0.9, 0.35, 0.5), hair="short", hair_col=(0.15, 0.1, 0.08), hat="cap",
         hat_col=(0.2, 0.5, 0.9), skin=SKINS[1]),
    dict(outfit="tank", pants=DENIM, hair="pony", hair_col=(0.1, 0.07, 0.06), skin=SKINS[2]),
    dict(outfit="shirt", tex="stripes_yellow.png", pants=(0.3, 0.3, 0.45), hair="curly", hair_col=(0.45, 0.25, 0.1),
         skin=SKINS[1]),
]


def townie(name, i, loc, facing=0.0, kid=False, faces=("happy",), **kw):
    st = dict(TOWN[i % len(TOWN)])
    if kid:
        st.pop("cane", None)
        st.pop("glasses", None)
        if st.get("hair") == "bun":
            st["hair_col"] = (0.4, 0.25, 0.12)
    st.update(kw)
    return person(name, loc, facing, scale=0.76 if kid else st.pop("scale", 1.0), faces=faces, **st)


def pair(name, i, j, p0, p1, f0, f1, kids=(False, False), faces=("happy",), side=1.1, period=16):
    """Two buddies walking side by side from p0 to p1."""
    d = Vector(p1) - Vector(p0)
    facing = math.degrees(math.atan2(d.x, -d.y)) if d.length > 0.01 else 0.0
    off = Vector((math.cos(R(facing)), math.sin(R(facing)), 0)) * side / 2
    out = []
    for k, (idx, kid) in enumerate(((i, kids[0]), (j, kids[1]))):
        o = off * (-1 if k == 0 else 1)
        ch = townie(f"{name}{k}", idx, Vector(p0) + o, facing, kid=kid, faces=faces)
        walk(ch, f0, f1, Vector(p0) + o, Vector(p1) + o, period=period, start_phase=k * 1.3)
        out.append(ch)
    return out


# ======================================================================  the monster
M_HIP = 13.9


def monster(name, loc, facing=0.0, scale=1.5, coll="SHOT", glow=1.0):
    """The Lonely One: very tall, skinny, hunched; dark red skin with glowing veins and a glowing ribcage.
    Root at the ground between the feet, facing -Y before rotation.  ~23 m tall at scale 1 (35 m at 1.5)."""
    root = empty(name, loc, coll=coll, rot=(0, 0, R(facing)))
    root.scale = (scale,) * 3
    skin = monster_skin()
    glowm = mat("mglow", (1.0, 0.12, 0.05), emit=14.0 * glow, fog=False)
    eyem = mat("meye", (1.0, 0.16, 0.08), emit=60.0, fog=False)
    dark = mat("mdark", (0.06, 0.008, 0.01), rough=0.6)
    parts = []

    def S(nm, mesh, lo, sz, parent, rot=(0, 0, 0), m=skin):
        o = obj(name + nm, mesh, lo, sz, rot=rot, m=m, parent=parent, coll=coll)
        parts.append(o)
        return o
    hips = empty(name + "_hips", (0, 0, M_HIP), parent=root, coll=coll)
    S("_pelvis", "sphere", (0, 0, 0.1), (2.7, 1.5, 1.6), hips)
    thighs, knees, feet = [], [], []
    for side in (-1, 1):
        th = empty(name + f"_thigh{side}", (1.0 * side, 0, -0.2), parent=hips, coll=coll)
        S(f"_thm{side}", taper(0.42, 0.62, 7.0), (0, 0, -3.5), (1, 1, 1), th)
        kn = empty(name + f"_knee{side}", (0, 0, -7.0), parent=th, coll=coll)
        S(f"_kj{side}", "sphere", (0, 0, 0), (0.95, 0.95, 1.0), kn)
        S(f"_shm{side}", taper(0.26, 0.44, 6.6), (0, 0, -3.3), (1, 1, 1), kn)
        an = empty(name + f"_ankle{side}", (0, 0, -6.6), parent=kn, coll=coll)
        S(f"_aj{side}", "sphere", (0, 0, 0), (0.6, 0.6, 0.6), an)
        S(f"_foot{side}", "sphere", (0, -0.9, -0.15), (1.0, 2.8, 0.55), an)
        for t in range(3):
            S(f"_toe{side}{t}", taper(0.08, 0.16, 1.1), ((t - 1) * 0.3, -2.4, -0.25), (1, 1, 1), an,
              rot=(R(-80), 0, R((t - 1) * 12)))
        thighs.append(th)
        knees.append(kn)
        feet.append(an)
        # glowing veins down the legs
        tube(name + f"_lvein{side}", [(0.25 * side, -0.3, -0.5), (0.4 * side, -0.45, -3.0), (0.2 * side, -0.5, -6.8)],
             0.07, glowm, parent=th, coll=coll)
        tube(name + f"_svein{side}", [(0.0, -0.3, -0.3), (0.15 * side, -0.32, -3.0), (0.05, -0.25, -6.3)], 0.06,
             glowm, parent=kn, coll=coll)
    spine = empty(name + "_spine", (0, 0, 0.3), parent=hips, coll=coll, rot=(R(30), 0, 0))
    S("_waist", taper(1.25, 0.95, 3.6), (0, 0, 1.8), (1, 1, 1), spine)
    S("_chest", "sphere", (0, 0, 5.4), (3.6, 2.3, 4.6), spine)
    # glowing ribcage on the chest
    for k in range(5):
        z = 6.9 - k * 0.72
        w = 1.25 + 0.18 * math.sin(k / 4 * math.pi) - k * 0.04
        for s in (-1, 1):
            pts = [(0.1 * s, -1.08 + 0.02 * k, z + 0.1), (0.75 * w * s, -1.0, z - 0.05), (1.3 * w * s, -0.6, z - 0.35),
                   (1.55 * w * s, -0.1, z - 0.6)]
            tube(name + f"_rib{k}{s}", pts, 0.11, glowm, parent=spine, coll=coll)
    tube(name + "_sternum", [(0, -1.15, 7.3), (0, -1.16, 6.0), (0, -1.08, 4.4)], 0.12, glowm, parent=spine, coll=coll)
    tube(name + "_belly", [(0, -0.98, 3.8), (0.15, -0.95, 2.6), (0, -0.85, 1.2)], 0.07, glowm, parent=spine, coll=coll)
    shoulders, elbows, hands, fingers = [], [], [], []
    for side in (-1, 1):
        S(f"_delt{side}", "sphere", (1.85 * side, 0, 7.1), (1.4, 1.3, 1.3), spine)
        sh = empty(name + f"_sh{side}", (1.95 * side, 0, 7.1), parent=spine, coll=coll, rot=(R(-24), 0, R(0)))
        S(f"_up{side}", taper(0.34, 0.5, 7.2), (0, 0, -3.6), (1, 1, 1), sh)
        el = empty(name + f"_el{side}", (0, 0, -7.2), parent=sh, coll=coll, rot=(R(8), 0, 0))
        S(f"_ej{side}", "sphere", (0, 0, 0), (0.75, 0.75, 0.8), el)
        S(f"_fo{side}", taper(0.24, 0.36, 7.0), (0, 0, -3.5), (1, 1, 1), el)
        tube(name + f"_avein{side}", [(0.2 * side, -0.2, -0.4), (0.3 * side, -0.3, -3.4), (0.1 * side, -0.22, -6.8)],
             0.055, glowm, parent=el, coll=coll)
        tube(name + f"_uvein{side}", [(0.0, -0.35, -0.6), (0.25 * side, -0.4, -3.6), (0.1 * side, -0.3, -7.0)],
             0.06, glowm, parent=sh, coll=coll)
        hd = empty(name + f"_hand{side}", (0, 0, -7.0), parent=el, coll=coll)
        S(f"_palm{side}", "sphere", (0, 0, -0.7), (0.6, 1.0, 1.6), hd)
        fl = []
        for k in range(4):
            fp = empty(name + f"_fp{side}{k}", (0, -0.36 + k * 0.24, -1.35), parent=hd, coll=coll,
                       rot=(R(-6 + k * 4), 0, 0))
            S(f"_f{side}{k}", taper(0.06, 0.12, 2.0), (0, 0, -1.0), (1, 1, 1), fp)
            S(f"_fj{side}{k}", "sphere", (0, 0, -2.0), (0.14, 0.14, 0.14), fp)
            fl.append(fp)
        tp = empty(name + f"_tp{side}", (-0.1 * side, -0.45, -0.6), parent=hd, coll=coll, rot=(R(-35), 0, 0))
        S(f"_th{side}", taper(0.07, 0.13, 1.3), (0, 0, -0.65), (1, 1, 1), tp)
        shoulders.append(sh)
        elbows.append(el)
        hands.append(hd)
        fingers.append(fl)
    neck = empty(name + "_neck", (0, -0.6, 7.6), parent=spine, coll=coll, rot=(R(-38), 0, 0))
    S("_neckm", taper(0.27, 0.36, 2.7), (0, 0, 1.2), (1, 1, 1), neck)
    tube(name + "_nvein", [(0.2, -0.45, 0.2), (0.3, -0.5, 1.2), (0.15, -0.45, 2.3)], 0.05, glowm, parent=neck, coll=coll)
    head = empty(name + "_head", (0, 0, 2.6), parent=neck, coll=coll, rot=(R(-12), 0, 0))
    S("_skull", "sphere", (0, 0.15, 0.75), (1.35, 1.55, 2.0), head)
    S("_jaw", "sphere", (0, -0.3, 0.0), (0.9, 1.05, 1.0), head)
    S("_cheek", "sphere", (0, -0.42, 0.45), (1.12, 0.6, 0.62), head)
    S("_mouth", "sphere", (0, -0.78, -0.12), (0.62, 0.12, 0.1), head, m=dark)
    eyes = []
    for side in (-1, 1):
        S(f"_sock{side}", "sphere", (0.33 * side, -0.66, 0.62), (0.46, 0.26, 0.32), head, m=dark)
        e = S(f"_eye{side}", "sphere", (0.33 * side, -0.76, 0.62), (0.3, 0.14, 0.2), head,
              rot=(0, R(-18 * side), 0), m=eyem)
        e.visible_shadow = False
        eyes.append(e)
    lights = [point_light(name + "_glow", (0, -7.0, -1.0), 8000 * glow, (1.0, 0.12, 0.05), radius=2.5, parent=spine,
                          coll=coll),
              point_light(name + "_eyeglow", (0, -2.2, 0.5), 260 * glow, (1.0, 0.15, 0.06), radius=0.5, parent=head,
                          coll=coll)]
    for lo in lights:
        lo.data.use_shadow = False
    return dict(name=name, root=root, hips=hips, spine=spine, thighs=thighs, knees=knees, feet=feet,
                shoulders=shoulders, elbows=elbows, hands=hands, fingers=fingers, neck=neck, head=head, eyes=eyes,
                parts=parts, scale=scale, lights=lights)


DUST = []


def dust(loc, f, scale=1.0, n=7):
    """Dust puff: soft spheres that swell and drift outward for ~1 s."""
    rng = random.Random(int(f * 7 + loc[0] * 13 + loc[1]))
    m = mat("dust", (0.78, 0.7, 0.6), alpha=0.55, rough=1.0)
    for k in range(n):
        a = 2 * math.pi * k / n + rng.uniform(-0.3, 0.3)
        o = obj(f"dust_{f}_{k}_{len(DUST)}", "sphere", (0, 0, 0), m=m)
        o.visible_shadow = False
        DUST.append(o)
        p0 = Vector(loc) + Vector((math.cos(a), math.sin(a), 0)) * 0.8 * scale
        p1 = Vector(loc) + Vector((math.cos(a), math.sin(a), 0.25)) * 3.4 * scale
        p1.z = loc[2] + rng.uniform(0.6, 1.4) * scale
        interp("BEZIER")
        key(o, "location", f, p0)
        key(o, "scale", f, Vector((0.4, 0.4, 0.3)) * scale)
        key(o, "location", f + 26, p1)
        key(o, "scale", f + 26, Vector((2.2, 2.2, 1.6)) * scale * rng.uniform(0.8, 1.2))
        key(o, "scale", f + 34, Vector((0.05, 0.05, 0.05)))
        hide_key(o, 0, True)
        hide_key(o, f, False)
        hide_key(o, f + 34, True)


def m_rest(m, f=None):
    """Standing pose (arms hanging past the knees)."""
    vals = [(m["hips"], "location", 2, M_HIP), (m["spine"], "rotation_euler", 0, R(30))]
    for th, kn in zip(m["thighs"], m["knees"]):
        vals += [(th, "rotation_euler", 0, R(-6)), (kn, "rotation_euler", 0, R(10))]
    for sh, el in zip(m["shoulders"], m["elbows"]):
        vals += [(sh, "rotation_euler", 0, R(-24)), (sh, "rotation_euler", 1, 0.0), (el, "rotation_euler", 0, R(8))]
    vals += [(m["neck"], "rotation_euler", 0, R(-38)), (m["head"], "rotation_euler", 0, R(-12))]
    for o, path, i, v in vals:
        getattr(o, path)[i] = v
        if f is not None:
            o.keyframe_insert(path, index=i, frame=f)


def m_pose(m, f, pose, keep=True):
    """Key a pose (dict of (part, axis) -> radians or hips height) at frame f, BEZIER eased."""
    interp("BEZIER")
    for (part, idx), v in pose.items():
        o = part if not isinstance(part, str) else m[part]
        path = "location" if part == "hips" else "rotation_euler"
        o = m["hips"] if part == "hips" else o
        getattr(o, path)[idx] = v
        o.keyframe_insert(path, index=idx, frame=f)


def m_walk(m, f0, f1, p0, p1, period=60, dust_on=True, step_strength=1.0, arms=True):
    """Slow, heavy walk.  Each foot plant = dust puff + reported footstep (camera shake + boom)."""
    interp("LINEAR")
    key(m["root"], "location", f0, Vector(p0))
    key(m["root"], "location", f1, Vector(p1))
    s = m["scale"]
    fwd = (Vector(p1) - Vector(p0)).normalized() if (Vector(p1) - Vector(p0)).length > 0.01 else Vector((0, -1, 0))
    side = Vector((-fwd.y, fwd.x, 0))
    for f in range(int(f0), int(f1) + 1, 2):
        ph = 2 * math.pi * (f - f0) / period
        sn, cs = math.sin(ph), math.cos(ph)
        A = 0.3
        key_idx(m["thighs"][0], "rotation_euler", 0, f, -A * sn - R(4))
        key_idx(m["thighs"][1], "rotation_euler", 0, f, A * sn - R(4))
        key_idx(m["knees"][0], "rotation_euler", 0, f, R(8) + 0.6 * max(0.0, cs))
        key_idx(m["knees"][1], "rotation_euler", 0, f, R(8) + 0.6 * max(0.0, -cs))
        key_idx(m["hips"], "location", 2, f, M_HIP - 0.55 * abs(sn) + 0.15)
        key_idx(m["spine"], "rotation_euler", 1, f, 0.05 * sn)
        key_idx(m["hips"], "rotation_euler", 2, f, 0.06 * sn)
        if arms:
            key_idx(m["shoulders"][0], "rotation_euler", 0, f, R(-24) + 0.16 * sn)
            key_idx(m["shoulders"][1], "rotation_euler", 0, f, R(-24) - 0.16 * sn)
        key_idx(m["head"], "rotation_euler", 0, f, R(-12) + 0.04 * abs(sn))
    k = 0
    while True:
        fs = f0 + period * (0.25 + 0.5 * k)
        if fs > f1:
            break
        t = (fs - f0) / max(1, f1 - f0)
        pos = Vector(p0) + (Vector(p1) - Vector(p0)) * t
        sgn = 1 if k % 2 == 0 else -1
        foot = pos + fwd * (2.6 * s) + side * (1.0 * s * sgn)
        foot.z = Vector(p0).z + 0.2
        step_at(int(fs), step_strength)
        if dust_on:
            dust(foot, int(fs), scale=s * 1.1)
        k += 1


def m_sit(m, f0, f1, sad=True):
    """Sit down heavily on the ground: knees up, arms resting on the knees, head low."""
    m_pose(m, f0, {("hips", 2): m["hips"].location.z, (m["spine"], 0): m["spine"].rotation_euler.x,
                   (m["thighs"][0], 0): m["thighs"][0].rotation_euler.x, (m["thighs"][1], 0): m["thighs"][1].rotation_euler.x,
                   (m["knees"][0], 0): m["knees"][0].rotation_euler.x, (m["knees"][1], 0): m["knees"][1].rotation_euler.x,
                   (m["shoulders"][0], 0): m["shoulders"][0].rotation_euler.x,
                   (m["shoulders"][1], 0): m["shoulders"][1].rotation_euler.x,
                   (m["elbows"][0], 0): m["elbows"][0].rotation_euler.x, (m["elbows"][1], 0): m["elbows"][1].rotation_euler.x,
                   (m["neck"], 0): m["neck"].rotation_euler.x, (m["head"], 0): m["head"].rotation_euler.x})
    m_pose(m, f1, SIT_POSE(m, sad))
    step_at(f1, 1.4)
    META["thuds"].append(int(f1))


def SIT_POSE(m, sad=True):
    return {("hips", 2): 2.2, (m["spine"], 0): R(40 if sad else 26),
            (m["thighs"][0], 0): R(-118), (m["thighs"][1], 0): R(-118),
            (m["thighs"][0], 1): R(-10), (m["thighs"][1], 1): R(10),
            (m["knees"][0], 0): R(122), (m["knees"][1], 0): R(122),
            (m["shoulders"][0], 0): R(-62), (m["shoulders"][1], 0): R(-62),
            (m["elbows"][0], 0): R(40), (m["elbows"][1], 0): R(40),
            (m["neck"], 0): R(-25 if sad else -48), (m["head"], 0): R(-5 if sad else -22)}


def m_sit_static(m, sad=True):
    for (part, idx), v in SIT_POSE(m, sad).items():
        o = m["hips"] if part == "hips" else part
        if part == "hips":
            o.location[idx] = v
        else:
            o.rotation_euler[idx] = v


def monster_arm(name, loc, rot, scale=1.5, finger=False, coll="SHOT"):
    """Just a forearm + hand (for close-ups): wrist at loc, fingers pointing along local -Z."""
    root = empty(name, loc, coll=coll, rot=rot)
    root.scale = (scale,) * 3
    skin = monster_skin()
    glowm = mat("mglow", (1.0, 0.12, 0.05), emit=14.0, fog=False)
    parts = [obj(name + "_fo", taper(0.24, 0.36, 7.0), (0, 0, 3.5), m=skin, parent=root, coll=coll),
             obj(name + "_palm", "sphere", (0, 0, -0.7), (0.6, 1.0, 1.6), m=skin, parent=root, coll=coll)]
    tube(name + "_vein", [(0.2, -0.3, 6.5), (0.3, -0.32, 3.0), (0.1, -0.3, 0.2), (0.0, -0.3, -1.0)], 0.06, glowm,
         parent=root, coll=coll)
    fps = []
    for k in range(4):
        ext = finger and k == 1
        fp = empty(name + f"_fp{k}", (0, -0.36 + k * 0.24 if not ext else 0.0, -1.35), parent=root, coll=coll,
                   rot=(0 if ext else R(-100), 0, 0))
        parts.append(obj(name + f"_f{k}", taper(0.06, 0.12, 2.0), (0, 0, -1.0), m=skin, parent=fp, coll=coll))
        parts.append(obj(name + f"_fj{k}", "sphere", (0, 0, -2.0), (0.14, 0.14, 0.14), m=skin, parent=fp, coll=coll))
        fps.append(fp)
    return dict(root=root, parts=parts, fingers=fps)


# ======================================================================  the town (static)
LAMPS = []
CLOCK = {}
CLOUDS = []
MOON = {}
HOUSES = {}          # name -> dict(front_x, y, side, windows=[(world pos, normal)])


def build_town():
    T = "TOWN"
    rng = random.Random(11)
    obj("ground", "cube", (0, 60, -0.5), (1400, 1400, 1), m=mat("grass", (0.34, 0.62, 0.24)), coll=T)
    # Main Street: asphalt, yellow dashed centre line, white edge lines, curbs, sidewalks
    obj("road", "cube", (0, 0, 0.03), (9.0, 210, 0.06), m=mat("asphalt", (0.13, 0.13, 0.15), rough=0.9), coll=T)
    yel, wht = mat("yellow", (1.0, 0.78, 0.1)), mat("line", (0.95, 0.95, 0.92))
    for y in range(-104, 100, 6):
        obj(f"dash{y}", "cube", (0, y + 1.5, 0.065), (0.28, 3.0, 0.02), m=yel, coll=T)
    for sx in (-1, 1):
        obj(f"edge{sx}", "cube", (3.95 * sx, 0, 0.065), (0.2, 210, 0.02), m=wht, coll=T)
        obj(f"curb{sx}", "cube", (4.6 * sx, 0, 0.12), (0.3, 210, 0.24), m=mat("curb", (0.62, 0.6, 0.58)), coll=T)
        obj(f"walk{sx}", "cube", (5.95 * sx, 0, 0.11), (2.5, 210, 0.22), m=mat("walk", (0.8, 0.77, 0.72)), coll=T)
        for y in range(-104, 100, 3):
            obj(f"wl{sx}_{y}", "cube", (5.95 * sx, y, 0.222), (2.5, 0.05, 0.004), m=mat("walkl", (0.62, 0.6, 0.57)),
                coll=T)
    # houses both sides (right side leaves room for the park)
    teal, white_sh = (0.15, 0.58, 0.58), (0.96, 0.96, 0.94)
    for sx in (-1, 1):
        for i, y in enumerate(range(-88, 96, 16)):
            if sx == 1 and 30 <= y <= 62:
                continue
            if sx == -1 and -72 <= y <= -56:
                continue                            # school here
            shut = teal if (i + (sx > 0)) % 2 == 0 else white_sh
            house(f"h{sx}_{y}", sx, y, shut, rng)
            if not (sx == 1 and 22 <= y + 8 <= 66):
                tree(7.9 * sx, y + 8, rng)
        for y in range(-90, 96, 20):
            lamp_post(4.95 * sx, y + (10 if sx > 0 else 0))
    for k, (x, y, c) in enumerate(((3.3, -30, (0.85, 0.2, 0.2)), (-3.3, -46, (0.25, 0.5, 0.9)),
                                   (3.3, 14, (0.95, 0.8, 0.25)), (-3.3, 26, (0.3, 0.7, 0.45)),
                                   (3.3, 74, (0.95, 0.95, 0.95)), (-3.3, 66, (0.6, 0.35, 0.8)),
                                   (-3.3, -84, (0.95, 0.5, 0.2)))):
        car(f"car{k}", x, y, c)
    school()
    park(rng)
    town_square(rng)
    mountains(rng)
    clouds(rng)
    moon()


SIDING = None


def house(name, sx, y, shut_col, rng):
    """Victorian two-storey house: dark brown siding, teal or white shutters, white porch and railings,
    gable roof, picket fence, lawn bushes.  Front faces the street."""
    global SIDING
    T = "TOWN"
    if SIDING is None:
        SIDING = mat("siding", (1, 1, 1), image=tex_path("siding.png"), tile=0.5)
    root = empty(name, (17.0 * sx, y, 0), coll=T, rot=(0, 0, R(90 if sx < 0 else -90)))
    # local frame: front faces -Y; x = along the street
    W, D, H1 = 10.0, 9.0, 7.6
    trim = mat("trim", (0.97, 0.96, 0.92))
    box(name + "_found", (0, 0, 0.35), (W + 0.3, D + 0.3, 0.7), mat("found", (0.5, 0.46, 0.44)), root, T)
    box(name + "_wall", (0, 0, 0.7 + H1 / 2), (W, D, H1), SIDING, root, T, r=0.06)
    box(name + "_band", (0, 0, 4.4), (W + 0.12, D + 0.12, 0.22), trim, root, T, r=0.04)
    for cx in (-1, 1):
        box(name + f"_corner{cx}", (cx * W / 2, -D / 2, 0.7 + H1 / 2), (0.3, 0.3, H1), trim, root, T, r=0.04)
    # roof: gable along x, plus a front gable
    roofm = mat("roof", (0.24, 0.2, 0.22), rough=0.8)
    obj(name + "_roof", "prism", (0, 0, 0.7 + H1 + 1.6), (D * 0.78, 3.6, W + 1.2), rot=(R(90), 0, R(90)),
        m=roofm, parent=root, coll=T)
    obj(name + "_gable", "prism", (W * 0.22, -D / 2 + 1.0, 0.7 + H1 + 1.4), (3.6, 3.2, 3.0), rot=(R(90), 0, 0),
        m=SIDING, parent=root, coll=T)
    obj(name + "_gablr", "prism", (W * 0.22, -D / 2 + 1.0, 0.7 + H1 + 1.5), (4.2, 3.6, 3.3), rot=(R(90), 0, 0),
        m=roofm, parent=root, coll=T)
    obj(name + "_gwin", "cyl", (W * 0.22, -D / 2 - 0.55, 0.7 + H1 + 1.2), (1.1, 1.1, 0.12), rot=(R(90), 0, 0),
        m=WIN, parent=root, coll=T)
    obj(name + "_chim", "cube", (-W * 0.3, 1.5, 0.7 + H1 + 2.6), (1.0, 1.0, 3.0), m=brick_mat("chim", (0.6, 0.28, 0.2),
                                                                                           (0.5, 0.22, 0.16), (0.7, 0.68, 0.65), 3.0),
        parent=root, coll=T)
    shm = mat("shutter", shut_col)
    wins = []
    fy = -D / 2 - 0.02
    for wx, wz in ((-2.6, 2.6), (2.6, 2.6), (-2.6, 6.0), (0.2, 6.0), (2.9, 6.0)):
        box(name + f"_wf{wx}{wz}", (wx, fy - 0.06, wz), (1.5, 0.16, 2.1), trim, root, T, r=0.04)
        g = obj(name + f"_wg{wx}{wz}", "cube", (wx, fy - 0.16, wz), (1.2, 0.04, 1.8), m=WIN, parent=root, coll=T)
        box(name + f"_wbar{wx}{wz}", (wx, fy - 0.19, wz), (0.08, 0.03, 1.8), trim, root, T, r=0.01)
        box(name + f"_wbar2{wx}{wz}", (wx, fy - 0.19, wz + 0.1), (1.2, 0.03, 0.08), trim, root, T, r=0.01)
        for s in (-1, 1):
            box(name + f"_sh{wx}{wz}{s}", (wx + s * 1.05, fy - 0.1, wz), (0.5, 0.1, 2.0), shm, root, T, r=0.03)
        wins.append(g)
    # porch: deck, steps, posts, railings, roof
    pz = 0.7
    box(name + "_deck", (-1.0, -D / 2 - 1.6, pz - 0.1), (7.6, 3.2, 0.3), trim, root, T, r=0.04)
    for k in range(3):
        box(name + f"_step{k}", (-1.6, -D / 2 - 3.4 - k * 0.45, 0.45 - k * 0.2), (1.8, 0.5, 0.3), trim, root, T, r=0.03)
    for px in (-4.6, -2.7, -0.5, 2.6):
        box(name + f"_post{px}", (px, -D / 2 - 3.0, pz + 1.5), (0.26, 0.26, 3.0), trim, root, T, r=0.04)
    box(name + "_proof", (-1.0, -D / 2 - 1.7, pz + 3.1), (7.9, 3.6, 0.28), roofm, root, T, r=0.05)
    box(name + "_pfas", (-1.0, -D / 2 - 3.45, pz + 2.85), (7.9, 0.2, 0.36), trim, root, T, r=0.03)
    for seg_ in ((-3.65, 1.7), (1.05, 2.9)):
        cx, wdt = seg_
        box(name + f"_rail{cx}", (cx, -D / 2 - 3.0, pz + 0.95), (wdt, 0.14, 0.12), trim, root, T, r=0.03)
        for b in range(int(wdt / 0.32)):
            bx = cx - wdt / 2 + 0.16 + b * 0.32
            box(name + f"_bal{cx}_{b}", (bx, -D / 2 - 3.0, pz + 0.5), (0.07, 0.07, 0.85), trim, root, T, r=0.02)
    box(name + "_door", (-1.6, fy - 0.05, pz + 1.25), (1.3, 0.12, 2.5), mat("door", (0.12, 0.32, 0.34)), root, T, r=0.04)
    box(name + "_doorf", (-1.6, fy - 0.02, pz + 1.3), (1.6, 0.06, 2.75), trim, root, T, r=0.03)
    # lawn: path, fence, bushes
    box(name + "_path", (-1.6, -D / 2 - 6.0, 0.04), (1.6, 5.0, 0.06), mat("path", (0.78, 0.74, 0.68)), root, T, r=0.02)
    fm = mat("fence", (0.98, 0.98, 0.96))
    fyy = -D / 2 - 7.6
    for fx0, fx1 in ((-6.0, -2.6), (-0.6, 6.0)):
        box(name + f"_frl{fx0}", ((fx0 + fx1) / 2, fyy, 0.75), (fx1 - fx0, 0.08, 0.12), fm, root, T, r=0.02)
        box(name + f"_frl2{fx0}", ((fx0 + fx1) / 2, fyy, 0.4), (fx1 - fx0, 0.08, 0.12), fm, root, T, r=0.02)
        x = fx0 + 0.2
        while x < fx1:
            box(name + f"_pick{x:.1f}", (x, fyy - 0.04, 0.55), (0.16, 0.06, 1.1), fm, root, T, r=0.03)
            x += 0.42
    bush = mat("bush", (0.2, 0.52, 0.22))
    for k, bx in enumerate((-4.4, 1.6, 3.6)):
        r_ = 1.2 + 0.25 * (k % 2)
        obj(name + f"_bush{k}", "sphere", (bx, -D / 2 - 4.2, r_ * 0.4), (r_, r_, r_ * 0.9), m=bush, parent=root, coll=T)
    HOUSES[name] = dict(root=root, sx=sx, y=y, front_x=sx * (17.0 - D / 2), windows=wins)
    return root


WIN = None


def car(name, x, y, col, facing=0):
    T = "TOWN"
    root = empty(name, (x, y, 0), coll=T, rot=(0, 0, R(facing)))
    body = mat("c", col, rough=0.35)
    glass = mat("cglass", (0.25, 0.35, 0.45), rough=0.1)
    box(name + "_body", (0, 0, 0.85), (2.1, 4.4, 0.9), body, root, T, r=0.25)
    box(name + "_cab", (0, 0.3, 1.65), (1.85, 2.4, 0.85), body, root, T, r=0.25)
    box(name + "_win", (0, 0.3, 1.68), (1.9, 2.2, 0.62), glass, root, T, r=0.15)
    for sx in (-1, 1):
        for wy in (-1.4, 1.4):
            obj(name + f"_wh{sx}{wy}", "cyl", (sx * 0.98, wy, 0.42), (0.84, 0.84, 0.34), rot=(0, R(90), 0),
                m=mat("tire", (0.06, 0.06, 0.06)), parent=root, coll=T)
            obj(name + f"_hub{sx}{wy}", "cyl", (sx * 1.13, wy, 0.42), (0.4, 0.4, 0.06), rot=(0, R(90), 0),
                m=mat("hub", (0.75, 0.75, 0.78), metal=0.6, rough=0.3), parent=root, coll=T)
    for sx in (-1, 1):
        box(name + f"_hl{sx}", (sx * 0.65, -2.2, 0.95), (0.4, 0.06, 0.24), mat("hl", (1, 0.95, 0.8), emit=1.5), root, T)


def tree(x, y, rng, s=1.0):
    """Cube-cluster tree on a chunky trunk."""
    T = "TOWN"
    box(f"tr_{x}_{y}", (x, y, 1.6 * s), (0.6 * s, 0.6 * s, 3.2 * s), mat("trunk", (0.42, 0.28, 0.17)), coll=T)
    greens = [(0.22, 0.58, 0.22), (0.3, 0.68, 0.28), (0.18, 0.5, 0.2)]
    for k, (dx, dy, dz, sz) in enumerate(((0, 0, 4.3, 2.6), (1.1, 0.3, 3.7, 1.8), (-1.1, -0.2, 3.8, 1.9),
                                         (0.2, -1.1, 3.9, 1.7), (-0.1, 1.0, 5.4, 1.8), (0.5, 0.1, 5.2, 1.5))):
        box(f"lf_{x}_{y}_{k}", (x + dx * s, y + dy * s, dz * s), (sz * s,) * 3, mat("leaf", rng.choice(greens)),
            rot=(0, 0, rng.uniform(0, 1)), coll=T)


def lamp_post(x, y, T="TOWN"):
    iron = mat("iron", (0.12, 0.13, 0.16), rough=0.5)
    obj(f"lp_{x}_{y}", "cyl", (x, y, 2.4), (0.2, 0.2, 4.8), m=iron, coll=T)
    obj(f"lpb_{x}_{y}", "cyl", (x, y, 0.3), (0.45, 0.45, 0.6), m=iron, coll=T)
    head = obj(f"lph_{x}_{y}", "sphere", (x, y, 5.2), (0.8, 0.8, 0.9), m=LAMPM, coll=T)
    head.visible_shadow = False
    obj(f"lpt_{x}_{y}", "cone", (x, y, 5.85), (0.7, 0.7, 0.5), m=iron, coll=T)
    L = bpy.data.lights.new(f"ll_{x}_{y}", "POINT")
    L.color, L.shadow_soft_size = (1.0, 0.76, 0.42), 0.3
    L.use_shadow = False
    lo = bpy.data.objects.new(f"ll_{x}_{y}", L)
    COLL[T].objects.link(lo)
    lo.location = (x, y, 4.6)
    LAMPS.append(lo)


LAMPM = None


def school():
    T = "TOWN"
    root = empty("school", (-22, -64, 0), coll=T, rot=(0, 0, R(90)))
    brick = brick_mat("sbrick", (0.72, 0.25, 0.18), (0.62, 0.2, 0.15), (0.85, 0.8, 0.75), 2.5)
    trim = mat("trim", (0.97, 0.96, 0.92))
    box("sch_main", (0, 0, 4.5), (22, 12, 9), brick, root, T, r=0.08)
    box("sch_cor", (0, 0, 9.15), (22.6, 12.6, 0.5), trim, root, T, r=0.06)
    box("sch_entr", (0, -6.4, 5.5), (6, 2.0, 11), brick, root, T, r=0.08)
    obj("sch_ped", "prism", (0, -6.4, 12.2), (5.2, 3.0, 7.0), rot=(R(90), 0, 0), m=trim, parent=root, coll=T)
    box("sch_bell", (0, -2, 12.5), (3, 3, 5), trim, root, T)
    obj("sch_bellr", "cone", (0, -2, 16.4), (4.2, 4.2, 3.0), m=mat("roof", (0.24, 0.2, 0.22)), parent=root, coll=T)
    box("sch_door", (0, -7.45, 1.6), (2.6, 0.12, 3.2), mat("sdoor", (0.55, 0.12, 0.12)), root, T)
    text("sch_sign", "SCHOOL", (0, -7.5, 8.4), 1.25, mat("ssign", (0.96, 0.96, 0.92)), rot=(R(90), 0, 0), extrude=0.06,
         parent=root, coll=T)
    for wx in (-9, -6, 6, 9):
        for wz in (2.8, 6.5):
            box(f"sch_wf{wx}{wz}", (wx, -6.05, wz), (2.0, 0.14, 2.4), trim, root, T, r=0.04)
            obj(f"sch_wg{wx}{wz}", "cube", (wx, -6.15, wz), (1.7, 0.04, 2.1), m=WIN, parent=root, coll=T)
    for k in range(4):
        box(f"sch_step{k}", (0, -7.8 - k * 0.5, 0.15 + (3 - k) * 0.0), (4.0 - k * 0.0, 0.5, 0.3), trim, root, T)
    obj("sch_flagp", "cyl", (8.5, -9, 5), (0.15, 0.15, 10), m=mat("iron", (0.12, 0.13, 0.16), rough=0.5), parent=root,
        coll=T)
    box("sch_flag", (9.6, -9, 9.0), (2.2, 0.05, 1.3), mat("flag", (0.9, 0.2, 0.2)), root, T, r=0.02)
    box("sch_path", (0, -12, 0.05), (3.0, 8.0, 0.06), mat("path", (0.78, 0.74, 0.68)), root, T, r=0.02)


def park(rng):
    T = "TOWN"
    obj("park", "cube", (24, 46, 0.012), (30, 36, 0.02), m=mat("pgrass", (0.4, 0.7, 0.3)), coll=T)
    water = mat("water", (0.16, 0.42, 0.78), rough=0.05, emit=0.05)
    obj("pond", "cyl", (26, 48, 0.04), (16, 11, 0.08), m=water, coll=T)
    stone = mat("stone", (0.62, 0.62, 0.64))
    for k in range(34):
        a = 2 * math.pi * k / 34
        box(f"rim{k}", (26 + 8.2 * math.cos(a), 48 + 5.7 * math.sin(a), 0.12), (1.0, 0.7, 0.3), stone,
            rot=(0, 0, a + rng.uniform(-0.2, 0.2)), coll=T)
    for k, (x, y) in enumerate(((24, 49.4), (28.2, 47.0), (27.0, 50.6))):
        obj(f"lily{k}", "cyl", (x, y, 0.09), (1.0, 1.0, 0.02), m=mat("lily", (0.3, 0.65, 0.3)), coll=T)
    box("ppath", (13.5, 40.0, 0.04), (12.0, 2.0, 0.04), mat("path", (0.86, 0.76, 0.56)), rot=(0, 0, R(20)), coll=T)
    bench("pbench", (17.5, 42.0, 0), 30, T)
    for x, y in ((14, 58), (36, 38), (38, 58), (18, 64), (33, 64), (12, 32), (40, 47)):
        tree(x, y, rng, 1.15)
    for k, (x, y) in enumerate(((11.0, 50.0), (36.5, 31.0), (20.0, 33.0), (30.0, 60.5))):
        obj(f"pbush{k}", "sphere", (x, y, 0.6), (2.0, 2.0, 1.6), m=mat("bush", (0.2, 0.52, 0.22)), coll=T)
        for j in range(5):
            c = [(0.95, 0.3, 0.4), (0.98, 0.85, 0.2), (0.9, 0.5, 0.9), (1, 1, 1), (1.0, 0.55, 0.2)][(j + k) % 5]
            obj(f"pfl{k}{j}", "sphere", (x + 0.8 * math.cos(j * 1.3), y + 0.8 * math.sin(j * 1.3), 1.2), (0.3, 0.3, 0.3),
                m=mat("flower", c), coll=T)
    lamp_post(15.0, 46.0)
    lamp_post(36.0, 54.0)


def bench(name, loc, facing, T="TOWN"):
    root = empty(name, loc, coll=T, rot=(0, 0, R(facing)))
    wood, iron = mat("bench", (0.55, 0.33, 0.18)), mat("iron", (0.12, 0.13, 0.16), rough=0.5)
    for k in range(3):
        box(f"{name}_s{k}", (0, -0.25 + k * 0.25, 0.62), (2.8, 0.2, 0.1), wood, root, T, r=0.03)
    for k in range(2):
        box(f"{name}_b{k}", (0, 0.42, 0.95 + k * 0.3), (2.8, 0.08, 0.18), wood, root, T, r=0.03)
    for sx in (-1, 1):
        box(f"{name}_l{sx}", (sx * 1.2, 0.05, 0.42), (0.12, 0.8, 0.84), iron, root, T, r=0.03)
    return root


def town_square(rng):
    """Cobblestone square at the end of Main Street: clock tower, brick shops with striped awnings,
    the blue-brick fire station, the town hall with columns and a balcony, benches, lamps, flower pots."""
    T = "TOWN"
    obj("square", "cube", (0, 128, 0.05), (70, 58, 0.1), m=cobble_mat(), coll=T)
    # clock tower
    stone = brick_mat("stone", (0.74, 0.7, 0.64), (0.66, 0.62, 0.56), (0.5, 0.48, 0.45), 1.2)
    trim = mat("trim", (0.97, 0.96, 0.92))
    ty = 128
    box("tw_base", (0, ty, 1.0), (8, 8, 2), stone, coll=T, r=0.1)
    box("tw_shaft", (0, ty, 11), (6, 6, 20), stone, coll=T, r=0.1)
    box("tw_ledge", (0, ty, 16.0), (6.8, 6.8, 0.5), trim, coll=T, r=0.08)
    box("tw_top", (0, ty, 22.5), (7.0, 7.0, 4.5), stone, coll=T, r=0.1)
    box("tw_ledge2", (0, ty, 25.0), (7.6, 7.6, 0.5), trim, coll=T, r=0.08)
    obj("tw_roof", "mount", (0, ty, 29.4), (9.0, 9.0, 8.4), rot=(0, 0, R(0)), m=mat("roofc", (0.2, 0.28, 0.4)), coll=T)
    obj("tw_spire", "cyl", (0, ty, 34.5), (0.15, 0.15, 2.5), m=mat("gold", (0.95, 0.75, 0.3), metal=0.7, rough=0.3),
        coll=T)
    for side, (dx, dy, rz) in enumerate(((0, -3.52, 0), (0, 3.52, 180), (-3.52, 0, -90), (3.52, 0, 90))):
        root = empty(f"cf_{side}", (dx, ty + dy, 22.4), coll=T, rot=(0, 0, R(rz)))
        obj(f"cf_rim{side}", "cyl", (0, -0.02, 0), (5.0, 5.0, 0.2), rot=(R(90), 0, 0), m=mat("rim", (0.15, 0.13, 0.12)),
            parent=root, coll=T)
        f = obj(f"cf_face{side}", "decal", (0, -0.14, 0), (3.6, 1, 3.6), m=CLOCKM, parent=root, coll=T)
        f.visible_shadow = False
        blk = mat("blk", (0.04, 0.04, 0.05))
        mn = empty(f"clock_min{side}", (0, -0.2, 0), parent=root, coll=T)
        obj(f"hand_min{side}", "cube", (0, 0, 0.85), (0.18, 0.05, 1.7), m=blk, parent=mn, coll=T)
        hr = empty(f"clock_hr{side}", (0, -0.24, 0), parent=root, coll=T)
        obj(f"hand_hr{side}", "cube", (0, 0, 0.55), (0.24, 0.05, 1.1), m=blk, parent=hr, coll=T)
        CLOCK.setdefault("min", []).append(mn)
        CLOCK.setdefault("hr", []).append(hr)
    # shops on the left, facing +X
    shop_cols = [((0.72, 0.28, 0.2), (0.62, 0.22, 0.16)), ((0.78, 0.45, 0.3), (0.7, 0.38, 0.25)),
                 ((0.6, 0.22, 0.2), (0.52, 0.18, 0.16)), ((0.75, 0.55, 0.4), (0.68, 0.48, 0.34))]
    aw_cols = [(0.9, 0.18, 0.2), (0.15, 0.55, 0.45), (0.2, 0.4, 0.85), (0.98, 0.7, 0.15)]
    names = ["BAKERY", "BOOKS", "TOYS", "CAFE"]
    for k, y in enumerate((106, 117, 128, 139)):
        shop(f"shop{k}", -27, y, 90, shop_cols[k], aw_cols[k], names[k])
    # right side: fire station + two more shops
    fire_station(26, 108)
    for k, y in enumerate((126, 137)):
        shop(f"shopr{k}", 27, y, -90, shop_cols[(k + 2) % 4], aw_cols[(k + 1) % 4], ["FLOWERS", "GROCER"][k])
    town_hall(0, 152)
    for k, (x, y, rz) in enumerate(((-9, 116, 90), (9, 116, -90), (-9, 140, 90), (9, 140, -90))):
        bench(f"sqb{k}", (x, y, 0.1), rz)
    for x in (-14, 14):
        for y in (104, 124, 144):
            lamp_post(x, y)
    for k, (x, y) in enumerate(((-6, 104), (6, 104), (-16, 132), (16, 132), (-5, 121), (5, 121))):
        obj(f"pot{k}", "cyl", (x, y, 0.55), (1.3, 1.3, 1.0), m=mat("pot", (0.75, 0.38, 0.25)), coll=T)
        for j in range(5):
            c = [(0.95, 0.25, 0.35), (0.98, 0.85, 0.2), (0.85, 0.45, 0.9), (1, 1, 1), (1.0, 0.5, 0.2)][(j + k) % 5]
            obj(f"potf{k}{j}", "sphere", (x + 0.35 * math.cos(j * 1.26), y + 0.35 * math.sin(j * 1.26), 1.25),
                (0.42, 0.42, 0.38), m=mat("flower", c), coll=T)
        obj(f"potl{k}", "sphere", (x, y, 1.05), (1.1, 1.1, 0.5), m=mat("bush", (0.2, 0.52, 0.22)), coll=T)


def shop(name, x, y, rz, cols, aw, label):
    T = "TOWN"
    root = empty(name, (x, y, 0), coll=T, rot=(0, 0, R(rz)))
    brick = brick_mat(name + "b", cols[0], cols[1], (0.82, 0.78, 0.72), 2.8)
    trim = mat("trim", (0.97, 0.96, 0.92))
    h = 9.0 + (hash(name) % 3)
    box(name + "_w", (0, 0, h / 2), (10.6, 10, h), brick, root, T, r=0.06)
    box(name + "_c", (0, 0, h + 0.2), (11.0, 10.4, 0.4), trim, root, T, r=0.05)
    fy = -5.0
    box(name + "_win", (0, fy - 0.03, 2.2), (6.6, 0.1, 2.6), WIN, root, T, r=0.02)
    box(name + "_winf", (0, fy - 0.0, 2.2), (7.0, 0.08, 3.0), trim, root, T, r=0.03)
    box(name + "_door", (4.2, fy - 0.05, 1.5), (1.4, 0.12, 3.0), mat("sdoor2", (0.2, 0.25, 0.3)), root, T)
    for wx in (-3, 0, 3):
        box(name + f"_uw{wx}", (wx, fy - 0.05, 6.6), (1.6, 0.12, 2.0), trim, root, T, r=0.03)
        box(name + f"_ug{wx}", (wx, fy - 0.1, 6.6), (1.3, 0.06, 1.7), WIN, root, T, r=0.02)
    for k in range(11):                                  # striped awning
        c = aw if k % 2 == 0 else (0.98, 0.97, 0.94)
        box(f"{name}_aw{k}", (-5.0 + k * 1.0, fy - 1.0, 4.2), (1.0, 2.2, 0.1), mat("aw", c), root, T,
            rot=(R(-24), 0, 0), r=0.02)
    box(name + "_signb", (0, fy - 0.08, 5.0), (6.0, 0.12, 0.9), mat("signb", (0.15, 0.12, 0.1)), root, T, r=0.04)
    text(name + "_sign", label, (0, fy - 0.2, 5.0), 0.7, mat("signt", (1.0, 0.92, 0.7), emit=0.5),
         rot=(R(90), 0, 0), extrude=0.03, parent=root, coll=T)


def fire_station(x, y):
    T = "TOWN"
    root = empty("fire", (x, y, 0), coll=T, rot=(0, 0, R(-90)))
    blue = brick_mat("bluebrick", (0.2, 0.35, 0.68), (0.16, 0.28, 0.58), (0.85, 0.85, 0.85), 2.8)
    trim = mat("trim", (0.97, 0.96, 0.92))
    box("fs_w", (0, 0, 6.0), (16, 12, 12), blue, root, T, r=0.08)
    box("fs_c", (0, 0, 12.2), (16.5, 12.5, 0.5), trim, root, T, r=0.06)
    box("fs_band", (0, -6.1, 8.6), (14.0, 0.2, 1.4), mat("fsred", (0.82, 0.1, 0.1)), root, T, r=0.05)
    text("fs_sign", "MAPLEWICK FIRE DEPT", (0, -6.3, 8.6), 0.95, mat("white", (1, 1, 1), emit=0.4),
         rot=(R(90), 0, 0), extrude=0.03, parent=root, coll=T)
    for gx in (-3.6, 3.6):
        box(f"fs_gd{gx}", (gx, -6.06, 3.0), (5.6, 0.14, 6.0), mat("fsred", (0.82, 0.1, 0.1)), root, T, r=0.05)
        for k in range(5):
            box(f"fs_gl{gx}{k}", (gx, -6.15, 0.7 + k * 1.15), (5.4, 0.04, 0.08), mat("fsdark", (0.55, 0.06, 0.06)),
                root, T, r=0.01)
        box(f"fs_gw{gx}", (gx, -6.18, 4.8), (4.6, 0.04, 0.8), WIN, root, T, r=0.02)
        box(f"fs_gf{gx}", (gx, -6.02, 3.1), (6.0, 0.08, 6.4), trim, root, T, r=0.03)
    for wx in (-5, -1.7, 1.7, 5):
        box(f"fs_uw{wx}", (wx, -6.05, 10.4), (1.8, 0.12, 1.6), trim, root, T, r=0.03)
        box(f"fs_ug{wx}", (wx, -6.1, 10.4), (1.5, 0.06, 1.3), WIN, root, T, r=0.02)
    obj("fs_bell", "sphere", (0, -6.6, 11.3), (0.8, 0.8, 0.8), m=mat("gold", (0.95, 0.75, 0.3), metal=0.7, rough=0.3),
        parent=root, coll=T)


def town_hall(x, y):
    T = "TOWN"
    root = empty("hall", (x, y, 0), coll=T)
    wall = brick_mat("hallstone", (0.93, 0.9, 0.82), (0.88, 0.85, 0.77), (0.75, 0.72, 0.66), 1.4)
    trim = mat("trim", (0.97, 0.96, 0.92))
    box("th_w", (0, 0, 7), (30, 12, 14), wall, root, T, r=0.08)
    box("th_c", (0, 0, 14.3), (31, 13, 0.6), trim, root, T, r=0.06)
    box("th_dome_b", (0, 0, 16.0), (8, 8, 3), wall, root, T, r=0.08)
    obj("th_dome", "sphere", (0, 0, 17.5), (8.4, 8.4, 7.0), m=mat("dome", (0.35, 0.55, 0.5), rough=0.4), parent=root,
        coll=T)
    for k in range(6):                                   # columns
        cx = -7.5 + k * 3.0
        obj(f"th_col{k}", "cyl", (cx, -7.2, 5.2), (1.1, 1.1, 10.4), m=trim, parent=root, coll=T)
        box(f"th_cap{k}", (cx, -7.2, 10.5), (1.5, 1.5, 0.4), trim, root, T, r=0.04)
    box("th_portico", (0, -7.2, 11.2), (19, 3.6, 1.0), trim, root, T, r=0.06)
    obj("th_ped", "prism", (0, -7.6, 12.9), (19.4, 2.4, 3.0), rot=(R(90), 0, 0), m=trim, parent=root, coll=T)
    text("th_sign", "TOWN HALL", (0, -9.05, 11.2), 0.95, mat("hsign", (0.25, 0.2, 0.15)), rot=(R(90), 0, 0),
         extrude=0.03, parent=root, coll=T)
    # balcony above the entrance
    box("th_balc", (0, -7.0, 7.4), (6.0, 2.8, 0.3), trim, root, T, r=0.05)
    box("th_bal_r", (0, -8.3, 8.25), (6.0, 0.14, 0.14), trim, root, T, r=0.03)
    for b in range(16):
        box(f"th_bal{b}", (-2.8 + b * 0.37, -8.3, 7.85), (0.1, 0.1, 0.7), trim, root, T, r=0.02)
    box("th_bdoor", (0, -6.05, 9.1), (2.0, 0.12, 2.8), mat("hdoor", (0.35, 0.2, 0.12)), root, T)
    box("th_door", (0, -6.05, 2.4), (3.4, 0.12, 4.8), mat("hdoor", (0.35, 0.2, 0.12)), root, T)
    for wx in (-12, -9.5, 9.5, 12):
        for wz in (3.5, 9.0):
            box(f"th_wf{wx}{wz}", (wx, -6.05, wz), (1.8, 0.12, 2.8), trim, root, T, r=0.03)
            box(f"th_wg{wx}{wz}", (wx, -6.1, wz), (1.5, 0.06, 2.5), WIN, root, T, r=0.02)
    for k in range(4):
        box(f"th_step{k}", (0, -9.6 - k * 0.6, 0.2 + (3 - k) * 0.2), (14 - k * 0.0, 0.6, 0.4 + (3 - k) * 0.4), trim,
            root, T, r=0.03)
    # a flag on the dome
    obj("th_pole", "cyl", (0, 0, 23.5), (0.15, 0.15, 5), m=mat("iron", (0.12, 0.13, 0.16), rough=0.5), parent=root,
        coll=T)
    box("th_flag", (1.1, 0, 25.3), (2.2, 0.05, 1.3), mat("flag", (0.9, 0.2, 0.2)), root, T, r=0.02)


def mountains(rng):
    T = "TOWN"
    m1 = mat("mount", (0.42, 0.42, 0.72), rough=1.0, fog=False)
    m2 = mat("mount2", (0.52, 0.5, 0.8), rough=1.0, fog=False)
    TOGGLE["mount"] += [m1, m2]
    for k in range(40):
        a = R(-180 + k * 9 + rng.uniform(-3, 3))
        d = rng.uniform(560, 680)
        h = rng.uniform(50, 95)
        w = h * rng.uniform(2.6, 3.6)
        cx, cy = 0 + d * math.sin(a), 60 + d * math.cos(a)
        o = obj(f"mt{k}", "mount", (cx, cy, h / 2 - 2), (w, w * 0.8, h), rot=(0, 0, rng.uniform(0, 3)),
                m=m1 if k % 2 else m2, coll=T)
        o.visible_shadow = False


def clouds(rng):
    """Huge puffy cream clouds: clusters of flattened spheres high in the sky."""
    T = "TOWN"
    cm = mat("cloud", (1.0, 0.96, 0.86), emit=0.55, rough=1.0, fog=False)
    TOGGLE["cloud"].append(cm)
    for k in range(18):
        a = R(-180 + k * 20 + rng.uniform(-6, 6))
        d = rng.uniform(260, 360)
        z = rng.uniform(70, 150)
        cx, cy = d * math.sin(a), 60 + d * math.cos(a)
        root = empty(f"cloud{k}", (cx, cy, z), coll=T, rot=(0, 0, -a))
        s = rng.uniform(14, 24)
        for j in range(8):
            px = rng.uniform(-2.2, 2.2) * s
            pz = rng.uniform(0, 0.8) * s
            r = rng.uniform(0.8, 1.5) * s
            o = obj(f"cl{k}_{j}", "sphere", (px, rng.uniform(-0.3, 0.3) * s, pz), (r * 1.4, r, r * 0.95), m=cm,
                    parent=root, coll=T)
            o.visible_shadow = False
            CLOUDS.append(o)
        o = obj(f"clb{k}", "sphere", (0, 0, 0), (5.5 * s, 2.0 * s, 1.2 * s), m=cm, parent=root, coll=T)
        o.visible_shadow = False
        CLOUDS.append(o)


def moon():
    T = "TOWN"
    o = obj("moon", "sphere", (0, 500, 160), (34, 34, 34), m=mat("moon", (1.0, 0.97, 0.86), emit=4.0, fog=False),
            coll=T)
    o.visible_shadow = False
    halo = obj("moonhalo", "sphere", (0, 0, 0), (1.9, 1.9, 1.9), m=mat("moonhalo", (0.75, 0.8, 1.0), emit=0.9,
                                                                       alpha=0.18, fog=False), parent=o, coll=T)
    halo.visible_shadow = False
    MOON["o"] = o


def set_clock(h, m):
    am, ah = m / 60 * 360, ((h % 12) + m / 60) * 30
    for o in CLOCK["min"]:
        o.rotation_euler = (0, R(am), 0)
    for o in CLOCK["hr"]:
        o.rotation_euler = (0, R(ah), 0)


# ======================================================================  world + lighting presets
SUN = None
SKY = {}
PRESET = {"name": "day"}


def build_world():
    w = bpy.data.worlds.new("World")
    bpy.context.scene.world = w
    try:
        w.use_nodes = True
    except Exception:  # noqa: BLE001
        pass
    nt = w.node_tree
    n, l = nt.nodes, nt.links
    bg = n["Background"]
    tc = n.new("ShaderNodeTexCoord")
    sep = n.new("ShaderNodeSeparateXYZ")
    l.new(tc.outputs["Generated"], sep.inputs[0])
    ramp = n.new("ShaderNodeValToRGB")
    l.new(sep.outputs["Z"], ramp.inputs["Fac"])
    ramp.color_ramp.elements.new(0.25)
    # stars
    vor = n.new("ShaderNodeTexVoronoi")
    vor.inputs["Scale"].default_value = 90
    l.new(tc.outputs["Generated"], vor.inputs["Vector"])
    mr = n.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value, mr.inputs["From Max"].default_value = 0.0, 0.11
    mr.inputs["To Min"].default_value, mr.inputs["To Max"].default_value = 1.0, 0.0
    mr.clamp = True
    l.new(vor.outputs["Distance"], mr.inputs["Value"])
    sepc = n.new("ShaderNodeSeparateColor")
    l.new(vor.outputs["Color"], sepc.inputs[0])
    gt = n.new("ShaderNodeMath")
    gt.operation = "GREATER_THAN"
    gt.inputs[1].default_value = 0.6
    l.new(sepc.outputs[0], gt.inputs[0])
    m1 = n.new("ShaderNodeMath")
    m1.operation = "MULTIPLY"
    l.new(mr.outputs["Result"], m1.inputs[0])
    l.new(gt.outputs[0], m1.inputs[1])
    zm = n.new("ShaderNodeMapRange")                      # no stars near the horizon
    zm.inputs["From Min"].default_value, zm.inputs["From Max"].default_value = 0.04, 0.3
    l.new(sep.outputs["Z"], zm.inputs["Value"])
    m2 = n.new("ShaderNodeMath")
    m2.operation = "MULTIPLY"
    l.new(m1.outputs[0], m2.inputs[0])
    l.new(zm.outputs["Result"], m2.inputs[1])
    m3 = n.new("ShaderNodeMath")
    m3.operation = "MULTIPLY"
    m3.name = "STARS"
    l.new(m2.outputs[0], m3.inputs[0])
    add = n.new("ShaderNodeMath")
    add.operation = "ADD"
    l.new(m3.outputs[0], add.inputs[0])
    mix = n.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.blend_type = "ADD"
    mix.inputs["Factor"].default_value = 1.0
    a = [s for s in mix.inputs if s.name == "A" and s.type == "RGBA"][0]
    b = [s for s in mix.inputs if s.name == "B" and s.type == "RGBA"][0]
    res = [s for s in mix.outputs if s.type == "RGBA"][0]
    l.new(ramp.outputs["Color"], a)
    comb = n.new("ShaderNodeCombineColor")
    for i in range(3):
        l.new(m3.outputs[0], comb.inputs[i])
    l.new(comb.outputs[0], b)
    l.new(res, bg.inputs["Color"])
    lp = n.new("ShaderNodeLightPath")                   # sky looks bright, but lights the town less
    st = n.new("ShaderNodeMapRange")
    st.name = "SKYSTR"
    st.inputs["To Min"].default_value, st.inputs["To Max"].default_value = 0.55, 1.0
    l.new(lp.outputs["Is Camera Ray"], st.inputs["Value"])
    l.new(st.outputs["Result"], bg.inputs["Strength"])
    SKY.update(ramp=ramp, stars=m3, bg=bg, str=st)


def sky_colors(stops):
    els = SKY["ramp"].color_ramp.elements
    for el, (pos, col) in zip(els, stops):
        el.position = pos
        el.color = (*col, 1)


def lighting(preset):
    PRESET["name"] = preset
    bg, stars = SKY["bg"], SKY["stars"]
    cloud_vis, moon_vis = True, False
    if preset == "day":
        SUN.data.energy, SUN.data.color = 2.6, (1.0, 0.94, 0.84)
        SUN.rotation_euler = (R(46), 0, R(-35))
        sky_colors([(0.0, (0.45, 0.68, 1.0)), (0.2, (0.12, 0.4, 1.0)), (0.6, (0.03, 0.17, 0.75))])
        SKY["str"].inputs["To Min"].default_value = 0.42
        stars.inputs[1].default_value = 0.0
        set_fog((0.5, 0.68, 0.98), 0.32)
        cloud_col, cloud_emit = (1.0, 0.95, 0.84), 0.55
        mount = [(0.36, 0.38, 0.72), (0.46, 0.46, 0.8)]
        win = ((0.28, 0.42, 0.55), 0.0)
        lamp, clockg = 0.0, 1.2
        set_clock(10, 10)
    elif preset in ("sunset", "dusk"):
        dusk = preset == "dusk"
        SUN.data.energy, SUN.data.color = (1.0, (1.0, 0.5, 0.35)) if dusk else (2.3, (1.0, 0.55, 0.3))
        SUN.rotation_euler = (R(80 if not dusk else 86), 0, R(150))
        if dusk:
            sky_colors([(0.0, (0.9, 0.38, 0.3)), (0.18, (0.42, 0.18, 0.48)), (0.55, (0.08, 0.06, 0.24))])
        else:
            sky_colors([(0.0, (1.0, 0.55, 0.22)), (0.17, (0.95, 0.35, 0.5)), (0.55, (0.32, 0.17, 0.55))])
        SKY["str"].inputs["To Min"].default_value = 0.5 if dusk else 0.45
        stars.inputs[1].default_value = 0.6 if dusk else 0.0
        set_fog((0.85, 0.42, 0.45) if dusk else (1.0, 0.55, 0.45), 0.35)
        cloud_col, cloud_emit = ((0.85, 0.45, 0.6), 0.35) if dusk else ((1.0, 0.62, 0.58), 0.6)
        mount = [(0.4, 0.25, 0.55), (0.5, 0.3, 0.62)]
        win = ((0.3, 0.3, 0.4), 1.2 if dusk else 0.6)
        lamp, clockg = (1.0 if dusk else 0.4), 2.0
        set_clock(7, 0) if dusk else set_clock(6, 15)
    else:  # night
        SUN.data.energy, SUN.data.color = 0.9, (0.5, 0.6, 1.0)
        SUN.rotation_euler = (R(35), 0, R(160))
        sky_colors([(0.0, (0.22, 0.12, 0.42)), (0.2, (0.06, 0.06, 0.26)), (0.6, (0.01, 0.015, 0.08))])
        SKY["str"].inputs["To Min"].default_value = 1.0
        stars.inputs[1].default_value = 3.0
        set_fog((0.08, 0.07, 0.22), 0.5)
        cloud_vis, moon_vis = False, True
        cloud_col, cloud_emit = (0.2, 0.2, 0.35), 0.1
        mount = [(0.12, 0.1, 0.3), (0.16, 0.13, 0.36)]
        win = ((0.3, 0.3, 0.4), 1.25)
        lamp, clockg = 1.0, 3.0
        set_clock(9, 0)
    for m in TOGGLE["cloud"]:
        b = m.node_tree.nodes["Principled BSDF"]
        m.node_tree.nodes["COL"].outputs[0].default_value = (*cloud_col, 1)
        b.inputs["Emission Color"].default_value = (*cloud_col, 1)
        b.inputs["Emission Strength"].default_value = cloud_emit
    for o in CLOUDS:
        o.hide_render = not cloud_vis
    MOON["o"].hide_render = not moon_vis
    for o in MOON["o"].children:
        o.hide_render = not moon_vis
    for m, c in zip(TOGGLE["mount"], mount):
        m.node_tree.nodes["COL"].outputs[0].default_value = (*c, 1)
    for m in TOGGLE["win"]:
        m.node_tree.nodes["COL"].outputs[0].default_value = (*win[0], 1)
        m.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = win[1]
    for m in TOGGLE["lamp"]:
        m.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = 8.0 * lamp
    for m in TOGGLE["clockface"]:
        m.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = clockg
    for lo in LAMPS:
        lo.data.energy = 650 * lamp
        lo.hide_render = lamp == 0


# ======================================================================  camera
CAM = TGT = None


def cam_reset():
    CAM.animation_data_clear()
    TGT.animation_data_clear()
    CAM.data.animation_data_clear()
    MOON["o"].animation_data_clear()


def place_moon(f, c, t, up=20.0, side=8.0):
    """Night: park the moon in the sky in front of the camera for this cut."""
    if PRESET["name"] != "night":
        return
    d = Vector(t) - Vector(c)
    d.z = 0
    if d.length < 0.01:
        d = Vector((0, 1, 0))
    d.normalize()
    sidev = Vector((d.y, -d.x, 0))
    ang = math.atan2((Vector(t) - Vector(c)).z, max(0.01, (Vector(t) - Vector(c)).xy.length))
    el = R(max(12.0, up + math.degrees(ang) * 0.9))
    dist = 520
    p = Vector(c) + (d * math.cos(el) + sidev * math.sin(R(side))) * dist
    p.z = Vector(c).z + math.sin(el) * dist
    interp("CONSTANT")
    key(MOON["o"], "location", f, p)


def cam_seg(f0, f1, c0, c1, t0, t1, lens=24, lens1=None, smooth=True, close=False, moon=True):
    """Camera move from (c0 looking at t0) to (c1 looking at t1) between frames f0..f1, eased.
    Back-to-back segments = hard cut.  close=True -> shallow depth of field."""
    lens1 = lens if lens1 is None else lens1
    f0, f1 = int(f0), int(max(f0, f1))
    if f0 > 1:
        META["cuts"].append(f0)
    interp("LINEAR")
    frames = sorted(set(range(f0, f1 + 1, 2)) | {f1})
    for f in frames:
        k = (f - f0) / max(1, f1 - f0)
        k = ease(k) if smooth else k
        c, t = lerp(c0, c1, k), lerp(t0, t1, k)
        key(CAM, "location", f, c)
        key(TGT, "location", f, t)
        CAM.data.lens = lens + (lens1 - lens) * k
        CAM.data.keyframe_insert("lens", frame=f)
        CAM.data.dof.focus_distance = (t - c).length
        CAM.data.dof.keyframe_insert("focus_distance", frame=f)
        CAM.data.dof.aperture_fstop = 2.4 if close else 64.0
        CAM.data.dof.keyframe_insert("aperture_fstop", frame=f)
    if moon:
        place_moon(f0, c0, t0)


def cam_follow(f0, f1, fn, lens=24, step=2, close=False):
    """fn(frame) -> (cam_pos, target_pos).  Also a hard cut at f0."""
    f0, f1 = int(f0), int(max(f0, f1))
    if f0 > 1:
        META["cuts"].append(f0)
    interp("LINEAR")
    for f in sorted(set(range(f0, f1 + 1, step)) | {f1}):
        c, t = fn(f)
        c, t = Vector(c), Vector(t)
        key(CAM, "location", f, c)
        key(TGT, "location", f, t)
        CAM.data.lens = lens
        CAM.data.keyframe_insert("lens", frame=f)
        CAM.data.dof.focus_distance = (t - c).length
        CAM.data.dof.keyframe_insert("focus_distance", frame=f)
        CAM.data.dof.aperture_fstop = 2.4 if close else 64.0
        CAM.data.dof.keyframe_insert("aperture_fstop", frame=f)
    c, t = fn(f0)
    place_moon(f0, c, t)


# ======================================================================  props
def hat_prop(name, loc, col=(0.3, 0.33, 0.4)):
    root = empty(name, loc)
    box(name + "_c", (0, 0, 0.2), (1.28, 1.22, 0.4), mat("c", col), root)
    box(name + "_b", (0, -0.8, 0.05), (0.95, 0.62, 0.09), mat("c", col), root)
    return root


def sign_board(name, loc, rz=0.0):
    root = empty(name, loc, rot=(0, 0, R(rz)))
    wood = mat("wood", (0.5, 0.32, 0.18))
    for sx in (-1, 1):
        box(name + f"_post{sx}", (sx * 2.2, 0.1, 1.9), (0.3, 0.3, 3.8), wood, root)
    box(name + "_board", (0, 0, 3.4), (5.4, 0.25, 3.4), wood, root, r=0.06)
    f = obj(name + "_face", "decal", (0, -0.14, 3.4), (5.0, 1, 3.1), m=mat("signtex", (1, 1, 1), image=tex_path("sign.png"),
                                                                           emit=0.15), parent=root)
    f.visible_shadow = False
    return root


def curtains(name, win_obj, f, close_frames=10):
    """Two curtain panels that slide shut over a window at frame f."""
    mw = win_obj.matrix_world
    c = mw.translation
    loc_x = mw.to_3x3() @ Vector((1, 0, 0))
    loc_y = mw.to_3x3() @ Vector((0, -1, 0))
    loc_x.normalize()
    loc_y.normalize()
    m = mat("curtain", (0.75, 0.14, 0.12), emit=0.45)
    rz = math.atan2(loc_x.y, loc_x.x)
    out = []
    for s in (-1, 1):
        o = obj(f"{name}{s}", "cube", c + loc_y * 0.06 + loc_x * s * 0.62, (0.05, 0.05, 1.8),
                rot=(0, 0, rz), m=m)
        o.visible_shadow = False
        interp("BEZIER")
        key(o, "scale", f, Vector((0.05, 0.05, 1.8)))
        key(o, "location", f, c + loc_y * 0.06 + loc_x * s * 0.62)
        key(o, "scale", f + close_frames, Vector((0.64, 0.05, 1.8)))
        key(o, "location", f + close_frames, c + loc_y * 0.06 + loc_x * s * 0.31)
        out.append(o)
    return out


def moving_truck(name, loc, facing=0.0):
    """Moving truck (faces -Y before rotation). Passenger window on its right side (+X local) is open."""
    root = empty(name, loc, rot=(0, 0, R(facing)))
    white, orange = mat("c", (0.95, 0.95, 0.93), rough=0.4), mat("c", (0.98, 0.5, 0.1), rough=0.4)
    glass = mat("cglass", (0.25, 0.35, 0.45), rough=0.1)
    box(name + "_box", (0, 2.2, 3.0), (3.2, 7.4, 4.2), white, root, r=0.15)
    box(name + "_stripe", (0, 2.2, 2.0), (3.24, 7.44, 0.6), orange, root, r=0.05)
    text(name + "_txt", "MOVING", (1.64, 2.2, 3.6), 1.0, orange, rot=(R(90), 0, R(90)), extrude=0.03, parent=root)
    text(name + "_txt2", "MOVING", (-1.64, 2.2, 3.6), 1.0, orange, rot=(R(90), 0, R(-90)), extrude=0.03, parent=root)
    # cab: floor, front, roof, left side, open right window
    cab = mat("c", (0.98, 0.5, 0.1), rough=0.35)
    box(name + "_cabl", (0, -2.6, 1.3), (3.0, 2.6, 1.6), cab, root, r=0.15)
    box(name + "_cabr", (0, -2.3, 3.75), (3.0, 2.0, 0.3), cab, root, r=0.1)
    box(name + "_cabf", (0, -3.75, 2.9), (3.0, 0.3, 1.5), glass, root, r=0.08)
    box(name + "_cabwl", (-1.45, -2.3, 2.9), (0.1, 2.0, 1.5), glass, root, r=0.04)
    box(name + "_pillar", (1.45, -3.55, 2.9), (0.14, 0.3, 1.6), cab, root, r=0.04)
    box(name + "_pillar2", (1.45, -1.4, 2.9), (0.14, 0.3, 1.6), cab, root, r=0.04)
    for sx in (-1, 1):
        for wy in (-2.6, 1.0, 4.6):
            obj(name + f"_wh{sx}{wy}", "cyl", (sx * 1.45, wy, 0.55), (1.1, 1.1, 0.45), rot=(0, R(90), 0),
                m=mat("tire", (0.06, 0.06, 0.06)), parent=root)
    return root


# ======================================================================  shots
#  shot(n, cue): n = frames in the block, cue = dict of named frames (from make_lonely.py).
def crowd_square(n, count=6, faces=("happy",), y0=108, kids=True, start=0):
    """Buddy pairs strolling around the town square."""
    out = []
    specs = [((-12, 112), (-12, 140)), ((12, 140), (12, 110)), ((-4, 104), (-10, 120)), ((18, 118), (6, 104)),
             ((-18, 126), (-18, 108)), ((4, 140), (16, 128)), ((-8, 146), (6, 146)), ((20, 132), (20, 146))]
    for k in range(count):
        (x0, y0_), (x1, y1_) = specs[(k + start) % len(specs)]
        out += pair(f"sq{k}_", 2 * k + start, 2 * k + 1 + start, (x0, y0_, 0.1), (x1, y1_, 0.1), 1, n + 60,
                    kids=(kids and k % 3 == 1, kids and k % 3 == 1), faces=faces)
    return out


def sidewalk_pairs(n, ys, xside=(-1, 1), faces=("happy",), speed=1.3, start=0):
    out = []
    for k, y in enumerate(ys):
        sx = xside[k % len(xside)]
        d = 1 if k % 2 == 0 else -1
        x = 5.95 * sx
        out += pair(f"sw{k}_", 2 * k + start, 2 * k + 1 + start, (x, y, 0.22), (x, y + d * speed * n / 30, 0.22), 1, n,
                    kids=(k % 3 == 2, k % 3 == 2), faces=faces, side=1.2)
    return out


def b01_intro(n, cue):
    c1, c2 = cue["c1"], cue["c2"]
    sidewalk_pairs(n, [10, 26, 40, 56, 70, 84, -6, 18], faces=("happy",))
    crowd_square(n, 5)
    cam_seg(1, c1 - 1, (0, -34, 30), (0, -24, 25), (0, 70, 2), (0, 80, 3), lens=24)
    # grandma + kid walking toward the camera, low angle
    g = person("gma", (-5.6, 30, 0.22), 0, faces=("happy",), **TOWN[0])
    k = townie("gkid", 3, (-4.4, 30, 0.22), 0, kid=True, faces=("smile",))
    pg, pk = lin((-5.6, 30, 0.22), (-5.6, 30 - 1.2 * (n - c1) / 30, 0.22), c1, n), \
        lin((-4.4, 30, 0.22), (-4.4, 30 - 1.2 * (n - c1) / 30, 0.22), c1, n)
    walk(g, c1, n, pg(c1), pg(n), period=18)
    walk(k, c1, n, pk(c1), pk(n), period=12)
    visible_between(g["parts"] + k["parts"] + list(g["faces"].values()) + list(k["faces"].values()), c1)
    cam_follow(c1, c2 - 1, lambda f: (pg(f) + Vector((2.6, -6.5 + 0.6 * (f - c1) / 30, 0.5)),
                                      pg(f) + Vector((0.6, 0, 2.4))), lens=22)
    cam_follow(c2, n, lambda f: (pg(f) + Vector((0.8, -6.4 + 0.5 * (f - c2) / 30, 2.3)),
                                 pg(f) + Vector((0.6, 0, 1.9))), lens=28, close=True)


def b02_monster(n, cue):
    c1, c2, c3 = cue["c1"], cue["c2"], cue["c3"]
    m = monster("mon", (0, 104, 0), 0)
    m_rest(m)
    pm = lin((0, 104, 0.0), (0, 104 - 0.4 * n, 0.0), 1, n)
    m_walk(m, 1, n, pm(1), pm(n))
    cam_seg(1, c1 - 1, (0, -30, 34), (0, -22, 30), (0, 60, 0), (0, 68, 6), lens=24)
    cam_follow(c1, c2 - 1, lambda f: (pm(f) + Vector((9, -34 + 2 * (f - c1) / 30, 1.2)),
                                      pm(f) + Vector((0, 0, 26))), lens=16)
    cam_follow(c2, c3 - 1, lambda f: (pm(f) + Vector((10, -12, 1.6)), pm(f) + Vector((2.0, -3, 2.5))), lens=26)
    cams = {}
    for f in range(c3, n + 1, 2):
        cams[f] = face_cam(m, f, dist=15.0 - 2.5 * (f - c3) / max(1, n - c3), up=0.0, side=2.5)
    cams[n] = face_cam(m, n, dist=12.5, up=0.0, side=2.5)
    cam_follow(c3, n, lambda f: cams.get(f, cams[max(k for k in cams if k <= f)]), lens=40, close=True)


def b03_peters(n, cue):
    c1, c2 = cue["c1"], cue["c2"]
    pp = lin((5.95, 40, 0.22), (5.95, 40 - 1.1 * n / 30, 0.22), 1, n)
    p = person("peters", pp(1), 0, faces=("neutral", "scared"), **PETERS)
    walk(p, 1, c2, pp(1), pp(c2), period=20)
    set_face(p, c1 + 8, "scared")
    cam_follow(1, c1 - 1, lambda f: (pp(f) + Vector((-1.4, -5.5 + 0.5 * f / 30, 2.6)), pp(f) + Vector((0, 0, 2.4))),
               lens=26)
    # the giant hand comes down behind him
    hand = monster_arm("mhand", pp(c1) + Vector((0.0, 9.0, 22.0)), (R(-20), 0, 0), scale=1.4)
    interp("BEZIER")
    key(hand["root"], "location", c1, pp(c1) + Vector((-0.5, 8.5, 20.0)))
    key(hand["root"], "location", c2 - 2, pp(c2) + Vector((-0.5, 3.2, 6.8)))
    visible_between(hand["parts"] + [o for o in bpy.data.objects if o.name.startswith("mhand_vein")], c1, c2)
    pt = point_light("handglow", (0, 0, 0), 2500, (1.0, 0.1, 0.05), 1.0, parent=hand["root"])
    pt.location = (0, -1.5, 0)
    cam_follow(c1, c2 - 1, lambda f: (pp(f) + Vector((-3.5, -8.5, 1.4)), pp(f) + Vector((0, 2.0, 4.6))), lens=20)
    hide_from(every(p), c2)
    hat = hat_prop("hatfall", pp(c2) + Vector((0.3, 0.4, 0.22)), PETERS["hat_col"])
    hat.rotation_euler = (0, R(8), R(30))
    visible_between(list(hat.children), c2)
    cam_seg(c2, n, pp(c2) + Vector((-2.2, -4.5, 1.6)), pp(c2) + Vector((-1.0, -2.2, 1.0)),
            pp(c2) + Vector((0.3, 0.4, 0.3)), pp(c2) + Vector((0.3, 0.4, 0.3)), lens=30, close=True)


def b04_buddies(n, cue):
    c1, c2, c3 = cue["c1"], cue["c2"], cue["c3"]
    crowd_square(n, 7)
    cam_seg(1, c1 - 1, (-5, 92, 4.5), (-3, 96, 4.0), (0, 128, 9), (0, 128, 8), lens=22)
    # kids
    pk = lin((-5.95, 40, 0.22), (-5.95, 40 - 1.3 * n / 30, 0.22), 1, n)
    kids = pair("kid", 3, 9, pk(1), pk(n), 1, n, kids=(True, True), faces=("smile",), side=1.0, period=12)
    cam_follow(c1, c2 - 1, lambda f: (pk(f) + Vector((1.2, -4.8, 1.1)), pk(f) + Vector((0, 0, 1.6))), lens=24)
    # grandmas with canes
    pg = lin((5.95, 60, 0.22), (5.95, 60 - 1.0 * n / 30, 0.22), 1, n)
    gm = [person("gm0", pg(1) + Vector((-0.6, 0, 0)), 0, faces=("happy",), **TOWN[0]),
          person("gm1", pg(1) + Vector((0.6, 0, 0)), 0, faces=("smile",), **TOWN[6], cane=True)]
    for k, g in enumerate(gm):
        o = Vector((-0.6 + 1.2 * k, 0, 0))
        walk(g, 1, n, pg(1) + o, pg(n) + o, period=20)
    cam_follow(c2, c3 - 1, lambda f: (pg(f) + Vector((-2.0, -5.5, 0.7)), pg(f) + Vector((0, 0, 2.4))), lens=22)
    # dogs
    pd = lin((-5.95, 76, 0.22), (-5.95, 76 - 1.6 * n / 30, 0.22), 1, n)
    for k, col in enumerate(((0.85, 0.6, 0.32), (0.95, 0.93, 0.88))):
        o = Vector((-0.5 + 1.0 * k, 0, 0))
        d = dog(f"dog{k}", pd(1) + o, 0, scale=0.9, col=col)
        dog_walk(d, 1, n, pd(1) + o, pd(n) + o)
    cam_follow(c3, n, lambda f: (pd(f) + Vector((1.5, -4.2, 0.5)), pd(f) + Vector((0, 0, 0.9))), lens=24, close=True)


def b05_jay(n, cue):
    c1 = cue["c1"]
    o_ = person("ollie", (-5.6, 8, 0.22), 0, faces=("smile",), **OLLIE)
    j_ = person("jay", (-6.8, 8, 0.22), 0, faces=("smile",), **JAY)
    wave(o_, 4, c1, side=1)
    wave(j_, 8, c1, side=-1)
    bounce(j_, 1, c1, period=14, h=0.18)
    cam_seg(1, c1 - 1, (-3.2, 1.0, 1.8), (-4.0, 3.4, 1.9), (-6.2, 8, 2.0), (-6.2, 8, 2.0), lens=26)
    # in the park together
    po = lin((16, 33, 0.05), (19.5, 40, 0.05), c1, n + 10)
    o2 = person("ollie2", po(c1), 0, faces=("smile",), **OLLIE)
    j2 = person("jay2", po(c1) + Vector((1.2, 0, 0)), 0, faces=("happy",), **JAY)
    for ch, off in ((o2, Vector((0, 0, 0))), (j2, Vector((1.2, -0.4, 0)))):
        turn(ch, c1, c1 + 1, 180 - 27, 180 - 27)
        walk(ch, c1, n + 10, po(c1) + off, po(n + 10) + off, period=12)
        bounce(ch, c1, n, period=12, h=0.16)
        visible_between(ch["parts"] + list(ch["faces"].values()), c1)
    hide_from(every(o_) + every(j_), c1)
    cam_follow(c1, n, lambda f: (po(f) + Vector((3.4, 5.4, 1.0)), po(f) + Vector((0.6, 0, 1.8))), lens=22)


def b06_moving(n, cue):
    c1, c2 = cue["c1"], cue["c2"]
    tp = lin((-2.4, 4, 0.06), (-2.4, 4 + 30, 0.06), c1 - 8, n + 30)
    truck = moving_truck("truck", tp(1), 180)
    interp("LINEAR")
    key(truck, "location", c1 - 8, tp(1))
    key(truck, "location", n + 30, tp(n + 30))
    for k in range(3):
        box(f"bx{k}", (-5.4 + k * 0.2, 1.5 + k * 1.1, 0.62 + (k == 1) * 0.0), (1.0, 1.0, 0.8),
            mat("cardboard", (0.75, 0.55, 0.32)))
    # Jay in the passenger seat (truck faces +Y, so its local +X is world -X... passenger is world -X side)
    jay = person("jay", (0, 0, 0), 0, faces=("sad",), **JAY)
    jay["root"].parent = truck
    jay["root"].location = (0.9, -2.5, 1.0)
    jay["root"].rotation_euler = (0, 0, R(90))
    wave(jay, 1, n, side=1, period=16)
    # Ollie on the sidewalk, sad
    ol = person("ollie", (-5.2, -2, 0.22), 180 - 20, faces=("sad",), **OLLIE)
    wave(ol, c2 - 10, n, side=-1, period=18)
    cam_seg(1, c1 - 1, (6.8, -10, 2.6), (6.0, -8, 2.4), (-3.0, 4, 2.4), (-3.0, 6, 2.4), lens=22)

    def cab(f):
        p = tp(f)
        return p + Vector((-1.0, 2.5, 3.1))
    cam_follow(c1, c2 - 1, lambda f: (cab(f) + Vector((-4.6, 1.2, 0.1)), cab(f) + Vector((0, 0.0, -0.1))), lens=30,
               close=True)
    cam_seg(c2, n, (-4.4, -6.0, 2.6), (-4.6, -5.0, 2.5), (-4.8, 4, 2.2), (-3.0, 30, 2.6), lens=26)


def b07_alone(n, cue):
    c1 = cue["c1"]
    crowd_square(n, 7, kids=True)
    ol = person("ollie", (0, 113, 0.1), 0, faces=("sad",), **OLLIE)
    head_turn(ol, 1, n, 10, -10)
    cam_seg(1, c1 - 1, (0, 94, 32), (0, 98, 27), (0, 116, 0), (0, 117, 0), lens=24)
    cam_seg(c1, n, (0.5, 108.6, 2.2), (0.3, 110.0, 2.15), (0, 113, 2.05), (0, 113, 2.05), lens=34, close=True)


def b08_rule(n, cue):
    c1, c2 = cue["c1"], cue["c2"]
    sign_board("rule", (7, 112, 0.1), -10)
    mayor = person("mayor", (3.3, 111.3, 0.1), 60, faces=("determined", "angry"), **MAYOR)
    turn(mayor, c2 - 6, c2, 60, -15)
    interp("BEZIER")
    arm = mayor["arms"][1]
    for f in range(1, c1, 10):                            # hammering the sign
        key_idx(arm, "rotation_euler", 0, f, R(-150))
        key_idx(arm, "rotation_euler", 0, f + 5, R(-95))
    hm = box("hammer", (0, -0.3, -1.0), (0.14, 0.14, 0.9), mat("wood", (0.5, 0.32, 0.18)), arm)
    box("hammerh", (0, -0.3, -1.4), (0.5, 0.25, 0.25), mat("iron", (0.12, 0.13, 0.16), rough=0.5), hm.parent)
    set_face(mayor, c2, "angry")
    arm_pose(mayor, 1, c2, c2 + 6, R(-80))
    for k, (i, x) in enumerate(((4, -2.6), (7, -1.2))):
        townie(f"cr{k}", i, (x, 103.5, 0.1), 200, faces=("worried",))
    cam_seg(1, c1 - 1, (-1.0, 100.5, 1.0), (-0.2, 102.0, 1.2), (5.5, 112, 3.4), (5.5, 112, 3.4), lens=22)
    cam_seg(c1, c2 - 1, (5.3, 101.2, 2.2), (5.5, 102.8, 2.3), (6.7, 112, 2.7), (6.7, 112, 2.7), lens=26)
    cam_seg(c2, n, (2.2, 106.6, 3.0), (2.4, 107.5, 2.95), (3.3, 111.3, 2.85), (3.3, 111.3, 2.85), lens=32,
            close=True)


def b09_nobody(n, cue):
    c1, c2 = cue["c1"], cue["c2"]
    ol = person("ollie", (-5.4, 16, 0.22), 180, faces=("smile", "sad"), **OLLIE)
    t = lambda k: max(2, int(c1 * k))  # noqa: E731
    walk(ol, 1, t(0.4), (-5.4, 16, 0.22), (-5.4, 19.0, 0.22), period=12)
    wave(ol, t(0.35), t(0.6), side=1)
    set_face(ol, t(0.7), "sad")
    kids = []
    for k, (i, x) in enumerate(((3, -6.4), (9, -5.0))):
        ch = townie(f"k{k}", i, (x, 24, 0.22), 0, kid=True, faces=("happy", "worried"))
        set_face(ch, t(0.45), "worried")
        turn(ch, t(0.55), t(0.68), 0, 180)
        walk(ch, t(0.68), n, (x, 24, 0.22), (x, 24 + 1.8 * (n - t(0.68)) / 30, 0.22), period=10)
        kids.append(ch)
    cam_seg(1, c1 - 1, (-4.2, 12.0, 2.6), (-4.5, 13.5, 2.5), (-5.8, 22, 1.8), (-5.8, 23, 1.8), lens=26)
    # adults whispering, worried
    for k, (i, x, rz) in enumerate(((1, 4.95, 14), (4, 6.95, -14))):
        townie(f"ad{k}", i, (x, -10, 0.22), rz, faces=("worried",))
    cam_seg(c1, c2 - 1, (5.6, -16.4, 2.9), (5.8, -15.4, 2.85), (5.95, -10, 2.55), (5.95, -10, 2.55), lens=30,
            close=True)
    # Ollie alone, sad
    cam_seg(c2, n, (-4.2, 19.6 + 3.0, 2.3), (-4.6, 19.2 + 2.6, 2.3), (-5.4, 19.0, 2.25), (-5.4, 19.0, 2.25), lens=32,
            close=True)


def b10_school(n, cue):
    c1, c2 = cue["c1"], cue["c2"]
    # school front door faces +X at x ~ -14.5
    ol = person("ollie", (-13.0, -64, 0.3), 90, faces=("neutral", "shocked"), **OLLIE)
    walk(ol, 6, c1, (-13.0, -64, 0.3), (-9.5, -64, 0.05), period=12)
    cam_seg(1, c1 - 1, (-2.0, -73, 3.0), (-2.6, -71, 3.4), (-16, -64, 5.0), (-16, -64, 5.5), lens=22)
    cam_seg(c1, c2 - 1, (0, 108, 18), (0, 112.5, 20.5), (0, 124.5, 22.4), (0, 124.5, 22.4), lens=34)
    set_face(ol, c2, "shocked")
    head_turn(ol, c2, c2 + 8, 0, -18, axis=0)
    cam_seg(c2, n, (-6.0, -64.8, 1.0), (-6.6, -64.6, 1.1), (-9.5, -64, 2.4), (-9.5, -64, 2.6), lens=24)


def b11_walk_alone(n, cue):
    c1 = cue["c1"]
    po = lin((-5.95, 70, 0.22), (-5.95, 70 - 1.0 * n / 30, 0.22), 1, n)
    ol = person("ollie", po(1), 0, faces=("worried",), **OLLIE)
    walk(ol, 1, n, po(1), po(n), period=16)
    head_turn(ol, c1, c1 + 20, 0, 18)
    cam_follow(1, c1 - 1, lambda f: (po(f) + Vector((6, -18 - 0.6 * f / 30, 46)), po(f) + Vector((2, 2, 0))), lens=24)
    cam_follow(c1, n, lambda f: (po(f) + Vector((1.2, -4.4, 0.7)), po(f) + Vector((0, 0, 1.9))), lens=24)


def b12_footsteps(n, cue):
    c1, c2 = cue["c1"], cue["c2"]
    p0 = Vector((-5.95, 40, 0.22))
    ol = person("ollie", p0, 0, faces=("worried", "shocked"), **OLLIE)
    walk(ol, 1, c1 - 10, p0 + Vector((0, 2.0, 0)), p0, period=16)
    set_face(ol, c1 - 6, "shocked")
    cam_seg(1, c1 - 1, p0 + Vector((0.6, -3.3, 2.1)), p0 + Vector((0.5, -2.6, 2.1)), p0 + Vector((0, 0, 2.05)),
            p0 + Vector((0, 0, 2.05)), lens=32, close=True)
    # a giant foot slams down behind him
    m = monster("mon", (-1.5, 84, 0), 0)
    m_rest(m)
    pm = lin((-1.5, 84, 0), (-1.5, 84 - 0.25 * (n - c1), 0), c1 - 14, n)
    m_walk(m, c1 - 14, n, pm(c1 - 14), pm(n), period=64)
    foot = pm(c1 + 2) + Vector((1.5, -3.9, 0))
    cam_seg(c1, c2 - 1, foot + Vector((6, -12, 1.0)), foot + Vector((5.4, -11, 1.0)), foot + Vector((0, 0, 1.8)),
            foot + Vector((0, 0, 1.8)), lens=24)
    # over Ollie's shoulder: it's down the street behind him
    turn(ol, c2 - 6, c2 + 6, 0, 175)
    cam_seg(c2, n, p0 + Vector((0.7, -2.9, 2.2)), p0 + Vector((0.6, -2.4, 2.15)), p0 + Vector((2.5, 30, 17)),
            p0 + Vector((2.5, 30, 18)), lens=18)


def b13_run(n, cue):
    c1, c2, c3 = cue["c1"], cue["c2"], cue["c3"]
    po = lin((-5.95, 30, 0.22), (-5.95, 30 - 5.0 * n / 30, 0.22), 1, n)
    ol = person("ollie", po(1), 0, faces=("scared",), **OLLIE)
    run(ol, 1, n, po(1), po(n), period=10)
    m = monster("mon", (-1, 90, 0), 0)
    m_rest(m)
    pm = lin((-1, 90, 0), (-1, 90 - 0.4 * n, 0), 1, n)
    m_walk(m, 1, n, pm(1), pm(n), period=60)
    cam_follow(1, c1 - 1, lambda f: (po(f) + Vector((1.6, -5.5, 0.9)), po(f) + Vector((0.0, 4, 2.6))), lens=20)
    # windows closing their curtains (left side houses, the ones he passes)
    bpy.context.scene.frame_set(1)
    hA = HOUSES["h-1_8"]
    w1, w2 = hA["windows"][0], hA["windows"][1]
    curtains("curA", w1, c1 + 6)
    curtains("curB", w2, c1 + 14)
    p1 = w1.matrix_world.translation
    cam_seg(c1, c2 - 1, p1 + Vector((5.4, -1.5, 0.2)), p1 + Vector((4.6, -1.1, 0.2)), p1, p1 + Vector((0, 0.4, 0)),
            lens=30)
    hB = HOUSES["h1_-8"]
    w3, w4 = hB["windows"][2], hB["windows"][3]
    curtains("curC", w3, c2 + 4)
    curtains("curD", w4, c2 + 9)
    p3 = (w3.matrix_world.translation + w4.matrix_world.translation) / 2
    cam_seg(c2, c3 - 1, p3 + Vector((-7.5, -2.5, -1.2)), p3 + Vector((-6.6, -2.0, -1.1)), p3, p3, lens=26)
    for hname, idxs in (("h-1_-8", (0, 1, 2)), ("h-1_-24", (0, 1, 3))):
        for k, i in enumerate(idxs):
            curtains(f"cu{hname}{i}", HOUSES[hname]["windows"][i], c3 - 10 + k * 6)
    cam_follow(c3, n, lambda f: (po(f) + Vector((5.0, -1.0, 1.6)), po(f) + Vector((-0.5, -1.0, 1.6))), lens=22)


def b14_trip(n, cue):
    c1 = cue["c1"]
    po = lin((12.5, 28, 0.05), (16.0, 38, 0.05), 1, c1 - 18)
    ol = person("ollie", po(1), 160, faces=("scared",), **OLLIE)
    run(ol, 1, c1 - 18, po(1), po(c1 - 18), period=10)
    fall = po(c1 - 18) + Vector((0.6, 1.6, 0.25))
    lie_fallen(ol, c1 - 18, c1 - 8, fall)
    cam_follow(1, c1 - 1, lambda f: (po(min(f, c1 - 18)) + Vector((-6.5, 3.4, 1.2)),
                                     po(min(f, c1 - 18)) + Vector((0, 1.0, 1.0))), lens=22)
    # it's right over him: looking up from the ground
    m = monster("mon", fall + Vector((1.0, 14.0, -0.25)), 4)
    m_rest(m)
    m_pose(m, c1, {(m["spine"], 0): R(44), (m["neck"], 0): R(-20), (m["head"], 0): R(-8)})
    m_pose(m, n, {(m["spine"], 0): R(54), (m["neck"], 0): R(-12), (m["head"], 0): R(-4)})
    cam_seg(c1, n, fall + Vector((-0.6, -1.2, 0.5)), fall + Vector((-0.5, -1.5, 0.45)), fall + Vector((1, 9, 22)),
            fall + Vector((1, 9, 21)), lens=16)


def b15_sat(n, cue):
    c1 = cue["c1"]
    fall = Vector((16.6, 39.6, 0.3))
    ol = person("ollie", fall, 160, faces=("scared", "shocked"), **OLLIE)
    ol["root"].rotation_euler.x = R(70)
    for ap in ol["arms"]:
        ap.rotation_euler.x = R(-120)
    m = monster("mon", fall + Vector((1.0, 14.0, -0.3)), 4)
    m_rest(m)
    interp("BEZIER")
    # reach down... and stop
    reach = {(m["spine"], 0): R(52), (m["shoulders"][1], 0): R(-80), (m["elbows"][1], 0): R(30),
             (m["neck"], 0): R(-12)}
    rest = {(m["spine"], 0): R(44), (m["shoulders"][1], 0): R(-24), (m["elbows"][1], 0): R(8), (m["neck"], 0): R(-20)}
    m_pose(m, 1, rest)
    m_pose(m, int(c1 * 0.55), reach)
    m_pose(m, c1 - 4, {(m["spine"], 0): R(46), (m["shoulders"][1], 0): R(-60), (m["elbows"][1], 0): R(26),
                       (m["neck"], 0): R(-16)})
    set_face(ol, int(c1 * 0.6), "shocked")
    cam_seg(1, c1 - 1, fall + Vector((-2.4, -3.6, 1.2)), fall + Vector((-2.2, -3.2, 1.0)),
            fall + Vector((1.0, 8, 12)), fall + Vector((1.0, 8, 11)), lens=18)
    # it sits down by the pond with a thud
    m2 = monster("mons", (22.0, 54, 0.05), -28)
    m_rest(m2)
    m_sit(m2, c1 + 2, c1 + 22)
    hide_from(m["parts"] + m["lights"] + [x for x in COLL["SHOT"].objects
                                          if x.name.startswith("mon_") and x.type == "CURVE"], c1)
    visible_between(m2["parts"] + m2["lights"] + [x for x in COLL["SHOT"].objects
                                                  if x.name.startswith("mons_") and x.type == "CURVE"], c1)
    hide_from(every(ol), c1)
    dust(Vector((22.0, 50.0, 0.1)), c1 + 22, scale=2.6, n=10)
    cam_seg(c1, n, (2.5, 14, 6.5), (3.5, 16.5, 6.2), (22, 52, 11), (22, 52, 10.5), lens=22)


def b16_understood(n, cue):
    c1, c2 = cue["c1"], cue["c2"]
    p = Vector((14.5, 40.0, 0.05))
    ol = person("ollie", p, 152, faces=("shocked", "sad"), **OLLIE)
    sit_static(ol, 0.05)
    set_face(ol, int(c1 * 0.55), "sad")
    head_turn(ol, 1, c1, 0, -8, axis=0)
    cam_seg(1, c1 - 1, p + Vector((-1.7, 3.4, 1.65)), p + Vector((-1.4, 2.9, 1.6)), p + Vector((0, 0, 1.6)),
            p + Vector((0, 0, 1.6)), lens=32, close=True)
    m = monster("mon", (22.0, 54, 0.05), -28)
    m_rest(m)
    m_sit_static(m)
    interp("BEZIER")
    key_idx(m["head"], "rotation_euler", 0, c1, R(-5))
    key_idx(m["head"], "rotation_euler", 0, n, R(6))
    cam_seg(c1, c2 - 1, (6, 30, 4), (8, 33, 4.5), (22, 54, 10), (22, 54, 10), lens=22)
    c0, hp0 = face_cam(m, c2, dist=14.0, up=0.0, side=3.5)
    c1_, hp1 = face_cam(m, n, dist=11.5, up=0.0, side=3.0)
    cam_seg(c2, n, c0, c1_, hp0, hp1, lens=34, close=True)


def b17_ran(n, cue):
    c1 = cue["c1"]
    m = monster("mon", (0, 40, 0), 0)
    m_rest(m)
    m_pose(m, 1, {(m["shoulders"][1], 0): R(-24)})
    m_pose(m, c1 - 2, {(m["shoulders"][1], 0): R(-70), (m["elbows"][1], 0): R(20)})
    runners = []
    for k in range(6):
        x = [-6.0, 6.0, -2.5, 2.5, -5.0, 4.0][k]
        y0 = 22 - k * 1.6
        ch = townie(f"run{k}", k + 1, (x, y0, 0.22 if abs(x) > 4.6 else 0.06), 0, faces=("shocked",),
                    kid=(k == 3))
        z = 0.22 if abs(x) > 4.6 else 0.06
        run(ch, 1, c1 + 20, (x, y0, z), (x, y0 - 6.0 * (c1 + 20) / 30, z), period=10)
        runners.append(ch)
    cam_seg(1, c1 - 1, (1.5, -2, 1.4), (1.2, 0, 1.3), (0, 20, 5), (0, 22, 7), lens=20)
    for ch in runners:
        hide_from(every(ch), c1)
    m_pose(m, c1, {(m["shoulders"][1], 0): R(-70), (m["elbows"][1], 0): R(20)})
    m_pose(m, n, {(m["shoulders"][1], 0): R(-50), (m["elbows"][1], 0): R(12), (m["neck"], 0): R(-28)})
    cam_seg(c1, n, (14, 8, 48), (12, 12, 44), (0, 38, 4), (0, 40, 6), lens=24)


def b18_ask(n, cue):
    c1, c2 = cue["c1"], cue["c2"]
    m = monster("mon", (22.0, 54, 0.05), -28)
    m_rest(m)
    m_sit_static(m)
    interp("BEZIER")
    key_idx(m["head"], "rotation_euler", 0, 1, R(-5))
    key_idx(m["neck"], "rotation_euler", 0, c1, R(-25))
    key_idx(m["neck"], "rotation_euler", 0, c1 + 20, R(-12))
    p0, p1 = Vector((12.2, 35.6, 0.05)), Vector((15.0, 41.2, 0.05))
    ol = person("ollie", p0, 153, faces=("determined", "smile"), **OLLIE)
    walk(ol, 6, c1 - 6, p0, p1, period=14)
    cam_seg(1, c1 - 1, (8.0, 37.0, 1.2), (8.6, 38.5, 1.4), (18, 48, 6), (18, 48, 7), lens=20)
    arm_pose(ol, 1, c1, c1 + 6, R(-90))                   # fist out
    cam_seg(c1, c2 - 1, p1 + Vector((-0.6, -3.6, 1.9)), p1 + Vector((-0.5, -3.0, 1.9)), p1 + Vector((2.0, 6, 7.0)),
            p1 + Vector((2.0, 6, 7.6)), lens=22)
    set_face(ol, c2 + 6, "smile")
    # close-up: one finger meets the fist
    bpy.context.scene.frame_set(c2 + 2)
    hand_w = ol["arms"][1].matrix_world @ Vector((0, 0, -0.86))
    fwd = Vector((math.sin(R(153)), -math.cos(R(153)), 0))
    tip = hand_w + fwd * 0.2
    dvec = (-fwd * 0.75 + Vector((0, 0, -0.66))).normalized()          # finger comes down toward the fist
    rot = dvec.to_track_quat("-Z", "Y").to_euler()
    reach = 3.35 * 1.4
    fa = monster_arm("mfinger", tip - dvec * reach, rot, scale=1.4, finger=True)
    interp("BEZIER")
    key(fa["root"], "location", c2, tip - dvec * (reach + 4.0))
    key(fa["root"], "location", c2 + 18, tip - dvec * reach)
    pt = point_light("touchglow", tip + Vector((0, 0, 0.4)), 0.0, (1.0, 0.12, 0.05), 0.3)
    key(pt.data, "energy", c2 + 14, 0.0)
    key(pt.data, "energy", c2 + 20, 70.0)
    side = Vector((-fwd.y, fwd.x, 0))
    cam_seg(c2, n, hand_w + side * 3.4 + Vector((0, 0, 0.7)) - fwd * 0.9,
            hand_w + side * 2.9 + Vector((0, 0, 0.65)) - fwd * 0.8, hand_w + Vector((0, 0, 0.45)),
            hand_w + Vector((0, 0, 0.45)), lens=30, close=True)


def b19_morning(n, cue):
    c1, c2 = cue["c1"], cue["c2"]
    po = lin((-1.6, 60, 0.06), (-1.6, 60 + 1.4 * n / 30, 0.06), 1, n)
    ol = person("ollie", po(1), 180, faces=("smile",), **OLLIE)
    walk(ol, 1, n, po(1), po(n), period=14)
    m = monster("mon", (2.2, 56, 0), 180, glow=0.6)
    m_rest(m)
    pm = lin((2.2, 56, 0), (2.2, 56 + 1.4 * n / 30, 0), 1, n)
    m_walk(m, 1, n, pm(1), pm(n), period=64, dust_on=False, step_strength=0.5)
    cam_follow(1, c1 - 1, lambda f: (po(f) + Vector((-14, -40, 36)), po(f) + Vector((2, 12, 4))), lens=26)
    # the whole town sees them: shocked
    crowd = []
    for k in range(9):
        x = -9 + (k % 5) * 4.5
        y = 112 + (k // 5) * 3.0
        ch = townie(f"cw{k}", k, (x, y, 0.1), 0, kid=(k % 4 == 2), faces=("shocked",))
        crowd.append(ch)
    cam_seg(c1, c2 - 1, (0, 104, 3.8), (0, 105.5, 3.6), (0, 114, 2.4), (0, 114, 2.4), lens=22)
    # the Mayor drops his hat
    mp = Vector((1.5, 108.5, 0.1))
    mayor = person("mayor", mp, 0, faces=("shocked",), **MAYOR)
    hat = mayor["hat"]
    if hat:
        bpy.context.scene.frame_set(c2)
        mw = hat.matrix_world.copy()
        hat.parent = None
        hat.matrix_world = mw
        interp("BEZIER")
        key(hat, "location", c2 + 2)
        key(hat, "rotation_euler", c2 + 2)
        hat.location = Vector((mw.translation.x + 0.5, mw.translation.y - 0.7, 0.2))
        hat.rotation_euler = (R(80), R(20), 0)
        key(hat, "location", c2 + 18)
        key(hat, "rotation_euler", c2 + 18)
    cam_seg(c2, n, mp + Vector((-0.8, -4.6, 2.9)), mp + Vector((-0.6, -4.0, 2.8)), mp + Vector((0, 0, 2.6)),
            mp + Vector((0, 0, 2.1)), lens=26, close=True)


def b20_friend(n, cue):
    c1, c2 = cue["c1"], cue["c2"]
    m = monster("mon", (24.0, 56, 0.05), -30, glow=0.7)
    m_rest(m)
    m_sit_static(m, sad=False)
    ol = person("ollie", (0, 0, 0), 0, faces=("smile",), **OLLIE)
    bpy.context.scene.frame_set(1)
    knee = m["knees"][0].matrix_world.translation
    ol["root"].location = Vector((knee.x, knee.y, 0))
    sit_static(ol, knee.z + 0.7)
    ol["root"].rotation_euler.z = R(-30)
    kids = []
    for k in range(4):
        x, y = 16 + k * 2.5, 42 - (k % 2) * 2
        ch = townie(f"pk{k}", k + 2, (x, y, 0.05), -20 - k * 8, kid=True, faces=("smile",))
        wave(ch, 4 + k * 6, n, side=1 if k % 2 else -1, period=14)
        kids.append(ch)
    cam_seg(1, c1 - 1, (2, 24, 2.0), (4, 26, 2.2), (24, 56, 12), (24, 56, 12), lens=20)
    c0, hp0 = face_cam(m, c1, dist=16.0, up=-6.0, side=3.0)
    c1_, hp1 = face_cam(m, c2, dist=14.0, up=-5.5, side=2.5)
    cam_seg(c1, c2 - 1, c0, c1_, hp0 + Vector((0, 0, -3.5)), hp1 + Vector((0, 0, -3.5)), lens=26)
    cam_seg(c2, n, (34, 82, 6), (35, 84, 6.5), (22, 52, 9), (22, 52, 9), lens=22)


def b21_never(n, cue):
    c1, c2 = cue["c1"], cue["c2"]
    po = lin((-1.8, 40, 0.06), (-1.8, 40 - 1.3 * n / 30, 0.06), 1, n)
    ol = person("ollie", po(1), 0, faces=("smile",), **OLLIE)
    walk(ol, 1, n, po(1), po(n), period=14)
    wave(ol, c2 + 6, n, side=1)
    m = monster("mon", (2.6, 52, 0), 0)
    m_rest(m)
    pm = lin((2.6, 52, 0), (2.6, 52 - 1.3 * n / 30, 0), 1, n)
    m_walk(m, 1, n, pm(1), pm(n), period=64, step_strength=0.6)
    cam_follow(1, c1 - 1, lambda f: (po(f) + Vector((0.8, -3.8, 2.1)), po(f) + Vector((0, 0, 1.9))), lens=30,
               close=True)
    cam_follow(c1, c2 - 1, lambda f: (po(f) + Vector((-3, -14, 3 + 18 * ease((f - c1) / max(1, c2 - c1)))),
                                      po(f) + Vector((2, 6, 2 + 16 * ease((f - c1) / max(1, c2 - c1))))), lens=22)
    cam_follow(c2, n, lambda f: (po(f) + Vector((1.0, -11, 0.7)), po(f) + Vector((2.2, 10, 12))), lens=16)


SHOTS = dict(intro=b01_intro, monster=b02_monster, peters=b03_peters, buddies=b04_buddies, jay=b05_jay,
             moving=b06_moving, alone=b07_alone, rule=b08_rule, nobody=b09_nobody, school=b10_school,
             walk_alone=b11_walk_alone, footsteps=b12_footsteps, run=b13_run, trip=b14_trip, sat=b15_sat,
             understood=b16_understood, ran=b17_ran, ask=b18_ask, morning=b19_morning, friend=b20_friend,
             never=b21_never)


# ======================================================================  driver
def clear_shot():
    for o in list(COLL["SHOT"].objects):
        bpy.data.objects.remove(o, do_unlink=True)
    for c in list(bpy.data.curves):
        if c.users == 0:
            bpy.data.curves.remove(c)
    DUST.clear()
    cam_reset()
    for k in META:
        META[k] = []


def eye_track(n, test_frame=None):
    """Screen position + depth of the monster's eyes on every frame (for lens flares)."""
    sc = bpy.context.scene
    eyes = [o for o in COLL["SHOT"].objects if "_eye" in o.name and o.name.split("_eye")[-1] in ("-1", "1")
            and not o.name.endswith("glow")]
    if not eyes:
        return []
    out = []
    frames = [test_frame] if test_frame else range(1, n + 1)
    for f in frames:
        sc.frame_set(f)
        row = []
        for e in eyes:
            if e.hide_render:
                continue
            p = e.matrix_world.translation
            v = world_to_camera_view(sc, CAM, p)
            if v.z > 0 and -0.1 < v.x < 1.1 and -0.1 < v.y < 1.1:
                row.append([round(v.x, 4), round(1 - v.y, 4), round(v.z, 2)])
        out.append([f, row])
    return out


def setup():
    global FOG, SUN, CAM, TGT, WIN, LAMPM, CLOCKM
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    for name in ("TOWN", "SHOT"):
        c = bpy.data.collections.new(name)
        sc.collection.children.link(c)
        COLL[name] = c
    FOG = fog_group()
    build_meshes()
    build_world()
    WIN = toggle_mat("window", (0.28, 0.42, 0.55), (1.0, 0.62, 0.26), "win", rough=0.15)
    LAMPM = toggle_mat("lamp", (1.0, 0.9, 0.7), (1.0, 0.82, 0.5), "lamp", fog=False)
    CLOCKM = toggle_mat("clockface", (1, 1, 1), (1, 1, 1), "clockface", image=tex_path("clock.png"))
    sd = bpy.data.lights.new("sun", "SUN")
    sd.angle = R(2.0)
    SUN = bpy.data.objects.new("sun", sd)
    sc.collection.objects.link(SUN)
    cd = bpy.data.cameras.new("cam")
    cd.sensor_fit = "VERTICAL"
    cd.clip_start, cd.clip_end = 0.1, 2000
    cd.dof.use_dof = True
    CAM = bpy.data.objects.new("cam", cd)
    sc.collection.objects.link(CAM)
    TGT = bpy.data.objects.new("tgt", None)
    sc.collection.objects.link(TGT)
    tc = CAM.constraints.new("TRACK_TO")
    tc.target, tc.track_axis, tc.up_axis = TGT, "TRACK_NEGATIVE_Z", "UP_Y"
    sc.camera = CAM
    build_town()
    r = sc.render
    r.engine = "BLENDER_EEVEE"
    r.fps = 30
    r.image_settings.file_format = "PNG"
    r.image_settings.compression = 15
    r.film_transparent = False
    ee = sc.eevee
    ee.taa_render_samples = PLAN.get("samples", 3)
    ee.use_shadows = True
    ee.shadow_ray_count, ee.shadow_step_count = 1, 4
    for attr, val in (("shadow_resolution_scale", 0.75), ("use_fast_gi", True), ("fast_gi_distance", 6.0),
                      ("bokeh_max_size", 30.0), ("use_bokeh_jittered", False)):
        try:
            setattr(ee, attr, val)
        except Exception:  # noqa: BLE001
            pass
    sc.view_settings.view_transform = "Standard"
    sc.view_settings.look = "None"


def main():
    global PLAN
    PLAN = json.load(open(sys.argv[1]))
    test = "--test" in sys.argv
    only = None
    if "--only" in sys.argv:
        only = {int(x) for x in sys.argv[sys.argv.index("--only") + 1].split(",")}
    setup()
    sc = bpy.context.scene
    W, H = (540, 960) if test else PLAN["render_size"]
    sc.render.resolution_percentage = 100
    sc.render.resolution_x, sc.render.resolution_y = W, H
    for s in PLAN["scenes"]:
        if only and s["id"] not in only:
            continue
        clear_shot()
        n = s["frames"]
        lighting(s["light"])
        SHOTS[s["shot"]](n, s["cues"])
        tag = f"s{s['id']:02d}"
        if test:
            pf = s.get("preview_frame", int(n * 0.6))
            META["eyes"] = eye_track(n, pf)
            sc.frame_set(pf)
            sc.render.filepath = os.path.join(PLAN["test_dir"], f"{tag}.png")
            bpy.ops.render.render(write_still=True)
            json.dump(META, open(os.path.join(PLAN["test_dir"], f"{tag}.json"), "w"))
        else:
            out = os.path.join(PLAN["frames_dir"], tag)
            os.makedirs(out, exist_ok=True)
            META["eyes"] = eye_track(n)
            json.dump(META, open(os.path.join(PLAN["frames_dir"], f"{tag}.json"), "w"))
            sc.frame_start, sc.frame_end = 1, n
            sc.render.filepath = os.path.join(out, "f_")
            sc.render.use_overwrite = False
            sc.render.use_placeholder = "--placeholder" in sys.argv   # lets two processes share one block
            bpy.ops.render.render(animation=True)
        print(f"SCENE_DONE {s['id']}", flush=True)


PLAN = {}
if __name__ == "__main__":
    main()
