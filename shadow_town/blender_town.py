"""
blender_town.py - builds the voxel town in Blender (bpy) and renders each shot.
Driven by make_short.py:

    python3.13 blender_town.py plan.json                # full render (every frame)
    python3.13 blender_town.py plan.json --test         # one frame per scene at 540x960
    python3.13 blender_town.py plan.json --only 3,4     # just those scenes

To add a new shot: write a shot_xxx(n, cue) function below and add it to SHOTS.

Everything is built from cubes/cylinders with flat colours. No add-ons.
"""
import json
import math
import os
import random
import sys

import bpy  # noqa: I001  (bpy must come first)
import bmesh
from mathutils import Vector

R = math.radians
HERE = os.path.dirname(os.path.abspath(__file__))

# ======================================================================  materials
FOG = None
MATS = {}


def fog_group():
    ng = bpy.data.node_groups.new("Fog", "ShaderNodeTree")
    ng.interface.new_socket("Color", in_out="INPUT", socket_type="NodeSocketColor")
    ng.interface.new_socket("Color", in_out="OUTPUT", socket_type="NodeSocketColor")
    n, l = ng.nodes, ng.links
    gi, go = n.new("NodeGroupInput"), n.new("NodeGroupOutput")
    cam = n.new("ShaderNodeCameraData")
    mr = n.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value, mr.inputs["From Max"].default_value = 40, 130
    mr.inputs["To Min"].default_value, mr.inputs["To Max"].default_value = 0.0, 0.42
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


def set_fog(col):
    FOG.nodes["FOGCOL"].outputs[0].default_value = (*col, 1)


def mat(name, color, emit=0.0, rough=0.75, alpha=1.0, fog=True, image=None):
    key = (name, tuple(color), emit, alpha, image)
    if key in MATS:
        return MATS[key]
    m = bpy.data.materials.new(name)
    try:
        m.use_nodes = True
    except Exception:  # noqa: BLE001
        pass
    nt = m.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    src = None
    if image:
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = bpy.data.images.load(image, check_existing=True)
        tex.interpolation = "Closest" if image.endswith("_px.png") else "Linear"
        src = tex.outputs["Color"]
        nt.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
        m.surface_render_method = "DITHERED"
    else:
        rgb = nt.nodes.new("ShaderNodeRGB")
        rgb.outputs[0].default_value = (*color, 1)
        src = rgb.outputs[0]
    if fog:
        g = nt.nodes.new("ShaderNodeGroup")
        g.node_tree = FOG
        nt.links.new(src, g.inputs[0])
        src = g.outputs[0]
    nt.links.new(src, bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = rough
    if emit:
        bsdf.inputs["Emission Color"].default_value = (*color, 1)
        bsdf.inputs["Emission Strength"].default_value = emit
        if image:
            nt.links.new(tex.outputs["Color"], bsdf.inputs["Emission Color"])
    if alpha < 1:
        bsdf.inputs["Alpha"].default_value = alpha
        m.surface_render_method = "BLENDED"
        try:
            m.use_transparency_overlap = False
        except Exception:  # noqa: BLE001
            pass
    MATS[key] = m
    return m


def cobble_mat():
    m = bpy.data.materials.new("cobble")
    try:
        m.use_nodes = True
    except Exception:  # noqa: BLE001
        pass
    nt = m.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    br = nt.nodes.new("ShaderNodeTexBrick")
    br.inputs["Scale"].default_value = 1.6
    br.inputs["Mortar Size"].default_value = 0.03
    br.inputs["Color1"].default_value = (0.42, 0.40, 0.44, 1)
    br.inputs["Color2"].default_value = (0.52, 0.48, 0.50, 1)
    br.inputs["Mortar"].default_value = (0.22, 0.20, 0.22, 1)
    br.offset = 0.5
    nt.links.new(tc.outputs["Object"], br.inputs["Vector"])
    g = nt.nodes.new("ShaderNodeGroup")
    g.node_tree = FOG
    nt.links.new(br.outputs["Color"], g.inputs[0])
    nt.links.new(g.outputs[0], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.9
    return m


# ======================================================================  meshes / objects
MESH = {}


def build_meshes():
    def mk(name, fn):
        me = bpy.data.meshes.new(name)
        bm = bmesh.new()
        fn(bm)
        bm.to_mesh(me)
        bm.free()
        me.materials.append(mat("default", (0.8, 0.8, 0.8)))
        MESH[name] = me
    mk("cube", lambda bm: bmesh.ops.create_cube(bm, size=1.0))
    mk("cyl", lambda bm: bmesh.ops.create_cone(bm, cap_ends=True, segments=20, radius1=0.5, radius2=0.5, depth=1.0))
    mk("oct", lambda bm: bmesh.ops.create_cone(bm, cap_ends=True, segments=8, radius1=0.5, radius2=0.5, depth=1.0))
    mk("prism", lambda bm: bmesh.ops.create_cone(bm, cap_ends=True, segments=3, radius1=0.5, radius2=0.5, depth=1.0))
    mk("sphere", lambda bm: bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=10, radius=0.5))
    # a 1x1 plane in XZ facing -Y, with UVs (for face decals / screens)
    me = bpy.data.meshes.new("decal")
    me.from_pydata([(-0.5, 0, -0.5), (0.5, 0, -0.5), (0.5, 0, 0.5), (-0.5, 0, 0.5)], [], [(0, 1, 2, 3)])
    uv = me.uv_layers.new()
    for i, co in enumerate([(0, 0), (1, 0), (1, 1), (0, 1)]):
        uv.data[i].uv = co
    me.materials.append(mat("default", (0.8, 0.8, 0.8)))
    MESH["decal"] = me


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
        cu.font = bpy.data.fonts.load(os.path.join(HERE, "fonts", "Fredoka-Bold.woff"), check_existing=True)
    except Exception:  # noqa: BLE001
        pass
    o = bpy.data.objects.new(name, cu)
    COLL[coll].objects.link(o)
    o.location, o.rotation_euler = loc, rot
    o.data.materials.append(m)
    if parent:
        o.parent = parent
    return o


# ======================================================================  keyframes
def interp(kind):
    bpy.context.preferences.edit.keyframe_new_interpolation_type = kind


def key(o, path, f, value=None):
    if value is not None:
        setattr(o, path, value)
    o.keyframe_insert(path, frame=f)


def key_idx(o, path, idx, f, value):
    getattr(o, path)[idx] = value
    o.keyframe_insert(path, index=idx, frame=f)


# ======================================================================  helpers
def hide_key(o, f, hidden):
    o.hide_render = hidden
    o.keyframe_insert("hide_render", frame=f)


def ease(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def lerp(a, b, t):
    return Vector(a) + (Vector(b) - Vector(a)) * t


# ======================================================================  characters
SKIN = (0.95, 0.74, 0.58)
SHADOW = (0.06, 0.03, 0.10)
FLAT = 0.35                               # how flat a standing-up shadow is (front-to-back)
MILO = dict(shirt=(0.98, 0.76, 0.12), pants=(0.18, 0.24, 0.48), hair=(0.40, 0.24, 0.11), hood=(0.95, 0.66, 0.08),
            messy=True)
MILO_FACES = ("m_happy", "m_confused", "m_shock", "m_think", "m_sad", "m_flour", "m_determined")
TUFTS = [(-0.24, -0.08, 1.0, 0.34, 0.34, 0.24, 0.35), (0.18, 0.14, 1.02, 0.36, 0.34, 0.22, -0.45),
         (0.33, -0.22, 0.94, 0.24, 0.26, 0.2, 0.25), (-0.05, -0.4, 0.88, 0.56, 0.14, 0.2, 0.08),
         (-0.36, -0.36, 0.8, 0.18, 0.12, 0.24, 0.0), (0.02, 0.3, 1.0, 0.3, 0.3, 0.2, 0.6)]
PALS = [dict(shirt=(0.92, 0.3, 0.3), hair=(0.15, 0.1, 0.08)), dict(shirt=(0.3, 0.75, 0.5), hair=(0.55, 0.32, 0.12)),
        dict(shirt=(0.6, 0.4, 0.9), hair=(0.1, 0.08, 0.1)), dict(shirt=(1.0, 0.55, 0.2), hair=(0.9, 0.75, 0.4)),
        dict(shirt=(0.95, 0.5, 0.75), hair=(0.25, 0.15, 0.1)), dict(shirt=(0.3, 0.6, 0.95), hair=(0.4, 0.25, 0.15))]


def face_png(kind):
    return os.path.join(PLAN["tex_dir"], f"face_{kind}.png")


def character(name, shirt=(0.9, 0.3, 0.3), pants=(0.2, 0.25, 0.45), hair=(0.3, 0.18, 0.1), faces=("happy",),
              loc=(0, 0, 0), facing=0.0, scale=1.0, shadow=False, hood=None, messy=False, hat=None, hat_scale=1.0,
              vest=False, wear=None, cast=True, coll="SHOT"):
    """Blocky character, feet at the root, facing -Y before `facing` (degrees about Z).
    shadow=True -> flat, see-through purple-black copy with glowing eyes.  wear=MILO -> shadow wearing Milo's hoodie."""
    root = empty(name, loc, coll=coll, rot=(0, 0, R(facing)))
    root.scale = (scale, scale, scale)
    sm = mat("shadow", SHADOW, alpha=0.82, rough=1.0, fog=False) if shadow else None
    M = (lambda c: sm) if shadow else (lambda c: mat("c", c))
    fy = FLAT if shadow else 1.0
    parts = []

    def P(nm, mesh, lo, sz, m, parent, rot=(0, 0, 0)):
        o = obj(nm, mesh, (lo[0], lo[1] * fy, lo[2]), (sz[0], sz[1] * fy, sz[2]), rot=rot, m=m, parent=parent, coll=coll)
        parts.append(o)
        return o
    top = (lambda c: mat("c", c, fog=False)) if wear else M
    shirt_c = wear["shirt"] if wear else shirt
    hood_c = wear["hood"] if wear else hood
    P(name + "_body", "cube", (0, 0, 1.48), (0.9, 0.5, 0.98), top(shirt_c), root)
    if vest:
        P(name + "_vest", "cube", (0, 0, 1.46), (0.94, 0.56, 0.86), mat("vest", (1.0, 0.45, 0.05)), root)
        P(name + "_stripe", "cube", (0, 0, 1.4), (0.96, 0.58, 0.12), mat("stripe", (1.0, 0.95, 0.3), emit=0.6), root)
    if hood_c:
        P(name + "_hoodback", "cube", (0, 0.32, 2.2), (0.86, 0.28, 0.75), top(hood_c), root)
        P(name + "_collar", "cube", (0, 0.02, 2.0), (0.96, 0.56, 0.14), top(hood_c), root)
        if wear or not shadow:
            dk = tuple(c * 0.78 for c in shirt_c)
            P(name + "_pocket", "cube", (0, -0.27, 1.22), (0.62, 0.03, 0.3), mat("c", dk, fog=not shadow), root)
            for side in (-1, 1):
                P(name + f"_str{side}", "cube", (0.13 * side, -0.27, 1.76), (0.05, 0.03, 0.3),
                  mat("c", (0.97, 0.95, 0.9), fog=not shadow), root)
    legs, arms = [], []
    for side in (-1, 1):
        lp = empty(name + f"_leg{side}", (0.23 * side, 0, 0.99), parent=root, coll=coll)
        P(name + f"_legm{side}", "cube", (0, 0, -0.5), (0.42, 0.46, 1.0), M(pants), lp)
        P(name + f"_shoe{side}", "cube", (0, -0.06, -0.94), (0.44, 0.58, 0.14), M((0.15, 0.12, 0.12)), lp)
        legs.append(lp)
        ap = empty(name + f"_arm{side}", (0.62 * side, 0, 1.9), parent=root, coll=coll)
        P(name + f"_armm{side}", "cube", (0, 0, -0.42), (0.32, 0.42, 0.9), top(shirt_c), ap)
        P(name + f"_hand{side}", "cube", (0, 0, -0.92), (0.3, 0.38, 0.2), M(SKIN), ap)
        arms.append(ap)
    hp = empty(name + "_neck", (0, 0, 1.97), parent=root, coll=coll)
    P(name + "_head", "cube", (0, 0, 0.44), (0.86, 0.86, 0.86), M(SKIN), hp)
    P(name + "_hair", "cube", (0, 0.06, 0.86), (0.92, 0.8, 0.2), M(hair), hp)
    P(name + "_hairb", "cube", (0, 0.4, 0.58), (0.92, 0.14, 0.62), M(hair), hp)
    if messy:
        for k, (x, y, z, sx, sy, sz, rz) in enumerate(TUFTS):
            P(name + f"_tuft{k}", "cube", (x, y, z), (sx, sy, sz), M(hair), hp, rot=(0, 0, rz))
    face_objs, eyes = {}, []
    if not shadow:
        for i, k in enumerate(faces):
            o = obj(name + "_face_" + k, "decal", (0, -0.435, 0.42), (0.8, 1, 0.8),
                    m=mat("face_" + k, (1, 1, 1), image=face_png(k)), parent=hp, coll=coll)
            o.visible_shadow = False
            face_objs[k] = o
            if len(faces) > 1:
                hide_key(o, 0, i > 0)
    else:
        em = mat("eye", (1, 1, 1), emit=7.0, fog=False)
        for side in (-1, 1):
            e = P(name + f"_eye{side}", "cube", (0.18 * side, -0.47, 0.5), (0.14, 0.06, 0.2), em, hp)
            eyes.append(e)
    if hat == "baker":
        s = hat_scale
        hm = mat("hat", (0.97, 0.97, 0.95), fog=False)
        P(name + "_hatb", "cyl", (0, 0, 0.96 + 0.15 * s), (0.62 * s, 0.62 * s, 0.3 * s), hm, hp)
        P(name + "_hatt", "sphere", (0, 0, 0.96 + 0.42 * s), (0.85 * s, 0.85 * s, 0.5 * s), hm, hp)
    if not cast or shadow:
        for o in parts:
            o.visible_shadow = False
    return dict(name=name, root=root, arms=arms, legs=legs, head=hp, parts=parts, eyes=eyes, faces=face_objs,
                mood="normal")


def set_face(ch, f, kind):
    for k, o in ch["faces"].items():
        hide_key(o, f, k != kind)


def show(ch, f, visible, face=None):
    for o in ch["parts"]:
        if not visible and f > 1 and not (o.animation_data and o.animation_data.action):
            hide_key(o, 0, False)                          # visible until f
        hide_key(o, f, not visible)
    for k, o in ch["faces"].items():
        hide_key(o, f, not (visible and (k == face or (face is None and len(ch["faces"]) == 1))))


EYES = dict(normal=((0.14, 0.06, 0.2), 0.5, 0), happy=((0.2, 0.06, 0.07), 0.56, 0), sad=((0.15, 0.06, 0.12), 0.44, 24),
            wide=((0.21, 0.06, 0.3), 0.5, 0))


def mood(ch, f, m, ease_frames=3):
    """Change a shadow's eye shape: normal / happy / sad / wide / wink."""
    interp("BEZIER")

    def put(mm, fr):
        for side, e in zip((-1, 1), ch["eyes"]):
            key_name = ("happy" if side < 0 else "normal") if mm == "wink" else mm
            (sx, sy, sz), z, rot = EYES[key_name]
            e.scale = (sx, sy * FLAT, sz)
            e.location.z = z
            e.rotation_euler = (0, side * R(rot), 0)
            e.keyframe_insert("scale", frame=fr)
            e.keyframe_insert("location", frame=fr)
            e.keyframe_insert("rotation_euler", frame=fr)
    if f - ease_frames >= 1:
        put(ch["mood"], f - ease_frames)
    put(m, f)
    ch["mood"] = m


def walk(ch, f0, f1, p0, p1, period=16, swing=0.55, start_phase=0):
    """Walk from p0 to p1 between frames f0 and f1 (linear), swinging arms/legs."""
    interp("LINEAR")
    key(ch["root"], "location", f0, Vector(p0))
    key(ch["root"], "location", f1, Vector(p1))
    swing_limbs(ch, f0, f1, period, swing, start_phase)


def swing_limbs(ch, f0, f1, period=16, swing=0.55, start_phase=0):
    interp("LINEAR")
    for f in range(int(f0), int(f1) + 1, 2):
        a = math.sin(2 * math.pi * (f - f0) / period + start_phase) * swing
        key_idx(ch["legs"][0], "rotation_euler", 0, f, a)
        key_idx(ch["legs"][1], "rotation_euler", 0, f, -a)
        key_idx(ch["arms"][0], "rotation_euler", 0, f, -a * 0.9)
        key_idx(ch["arms"][1], "rotation_euler", 0, f, a * 0.9)
    for limb in ch["legs"] + ch["arms"]:
        key_idx(limb, "rotation_euler", 0, int(f1) + 3, 0.0)


def run(ch, f0, f1, p0, p1, period=10, swing=1.0, bob=0.16, lean=10):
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


def bounce(ch, f0, f1, period=10, h=0.35, arms=True):
    interp("BEZIER")
    z0 = ch["root"].location.z
    for f in range(int(f0), int(f1), period):
        key_idx(ch["root"], "location", 2, f, z0)
        key_idx(ch["root"], "location", 2, f + period // 2, z0 + h)
        if arms:
            key_idx(ch["arms"][0], "rotation_euler", 1, f, 0.0)
            key_idx(ch["arms"][0], "rotation_euler", 1, f + period // 2, 2.4)
            key_idx(ch["arms"][1], "rotation_euler", 1, f, 0.0)
            key_idx(ch["arms"][1], "rotation_euler", 1, f + period // 2, -2.4)
    key_idx(ch["root"], "location", 2, int(f1), z0)
    if arms:
        key_idx(ch["arms"][0], "rotation_euler", 1, int(f1), 0.0)
        key_idx(ch["arms"][1], "rotation_euler", 1, int(f1), 0.0)


def wave(ch, f0, f1, side=1, period=12):
    """Raise one arm and wave it."""
    interp("BEZIER")
    arm = ch["arms"][0 if side < 0 else 1]
    key_idx(arm, "rotation_euler", 1, f0, 0.0)
    for f in range(int(f0) + 6, int(f1), period):
        key_idx(arm, "rotation_euler", 1, f, -2.5 * side)
        key_idx(arm, "rotation_euler", 1, f + period // 2, -2.0 * side)


def sit(ch, f0, f1, z0, ground=0.0):
    """Sit down on the ground between f0 and f1."""
    interp("BEZIER")
    s = ch["root"].scale.z
    key_idx(ch["root"], "location", 2, f0, z0)
    key_idx(ch["root"], "location", 2, f1, ground - 0.73 * s)
    for lp in ch["legs"]:
        key_idx(lp, "rotation_euler", 0, f0, 0.0)
        key_idx(lp, "rotation_euler", 0, f1, R(-90))
    for ap in ch["arms"]:
        key_idx(ap, "rotation_euler", 0, f0, 0.0)
        key_idx(ap, "rotation_euler", 0, f1, -0.35)


def sit_static(ch, ground=0.0):
    ch["root"].location.z = ground - 0.73 * ch["root"].scale.z
    for lp in ch["legs"]:
        lp.rotation_euler.x = R(-90)
    for ap in ch["arms"]:
        ap.rotation_euler.x = -0.35


def dog(name, loc, facing=0.0, scale=1.0, shadow=False, coll="SHOT"):
    """Blocky dog facing +Y before rotation."""
    root = empty(name, loc, coll=coll, rot=(0, 0, R(facing)))
    root.scale = (scale * (0.35 if shadow else 1), scale, scale)
    if shadow:
        body = dark = mat("shadow", SHADOW, alpha=0.82, rough=1.0, fog=False)
    else:
        body, dark = mat("dog", (0.85, 0.6, 0.32)), mat("dogd", (0.55, 0.34, 0.18))
    parts = [obj(name + "_b", "cube", (0, 0, 0.75), (0.6, 1.2, 0.55), m=body, parent=root, coll=coll),
             obj(name + "_h", "cube", (0, 0.72, 1.15), (0.56, 0.52, 0.52), m=body, parent=root, coll=coll),
             obj(name + "_sn", "cube", (0, 1.04, 1.05), (0.32, 0.22, 0.24), m=dark, parent=root, coll=coll),
             obj(name + "_t", "cube", (0, -0.7, 1.05), (0.12, 0.12, 0.42), m=dark, parent=root, coll=coll,
                 rot=(R(-30), 0, 0))]
    for side in (-1, 1):
        parts.append(obj(name + f"_e{side}", "cube", (0.22 * side, 0.68, 1.44), (0.14, 0.2, 0.22), m=dark, parent=root,
                         coll=coll))
    legs = []
    for i, (lx, ly) in enumerate(((-0.2, 0.42), (0.2, 0.42), (-0.2, -0.42), (0.2, -0.42))):
        lp = empty(name + f"_l{i}", (lx, ly, 0.55), parent=root, coll=coll)
        parts.append(obj(name + f"_lm{i}", "cube", (0, 0, -0.27), (0.18, 0.18, 0.55), m=dark, parent=lp, coll=coll))
        legs.append(lp)
    em = mat("eye", (1, 1, 1), emit=7.0, fog=False) if shadow else mat("blk", (0.05, 0.05, 0.05))
    for side in (-1, 1):
        parts.append(obj(name + f"_ey{side}", "cube", (0.29 * side, 0.84, 1.24), (0.04, 0.1, 0.12), m=em, parent=root,
                         coll=coll))
    if shadow:
        for o in parts:
            o.visible_shadow = False
    return dict(root=root, legs=legs, parts=parts)


def dog_walk(dg, f0, f1, p0, p1, period=10):
    interp("LINEAR")
    key(dg["root"], "location", f0, Vector(p0))
    key(dg["root"], "location", f1, Vector(p1))
    for f in range(int(f0), int(f1) + 1, 2):
        a = math.sin(2 * math.pi * (f - f0) / period) * 0.6
        for i, lp in enumerate(dg["legs"]):
            key_idx(lp, "rotation_euler", 0, f, a if i in (0, 3) else -a)


# ======================================================================  the town (static)
LAMPS = []
SWINGS = []
CLOCK = {}
BK_DOOR = None
PARK_Z = 0.02


def build_town():
    T = "TOWN"
    obj("ground", "cube", (0, 20, -0.5), (300, 300, 1), m=mat("grass", (0.36, 0.62, 0.28)), coll=T)
    obj("street", "cube", (0, 20, 0.04), (8, 150, 0.1), m=cobble_mat(), coll=T)
    for sx in (-1, 1):
        obj(f"walk{sx}", "cube", (5.0 * sx, 20, 0.1), (2.2, 150, 0.2), m=mat("walk", (0.78, 0.74, 0.68)), coll=T)
        obj(f"curb{sx}", "cube", (3.95 * sx, 20, 0.12), (0.12, 150, 0.24), m=mat("curb", (0.6, 0.58, 0.56)), coll=T)
    rng = random.Random(7)
    wall_cols = [(0.95, 0.78, 0.55), (0.62, 0.8, 0.92), (0.95, 0.62, 0.55), (0.75, 0.88, 0.62), (0.98, 0.9, 0.6),
                 (0.8, 0.7, 0.9)]
    roof_cols = [(0.7, 0.25, 0.22), (0.3, 0.35, 0.55), (0.45, 0.3, 0.25), (0.25, 0.45, 0.35)]
    for sx in (-1, 1):
        for i, y in enumerate(range(-40, 90, 11)):
            if sx == -1 and 8 <= y <= 20:
                continue                    # bakery here
            if sx == 1 and 20 <= y <= 62:
                continue                    # bank + park here
            house(f"h{sx}_{i}", 10.5 * sx, y, rng.choice(wall_cols), rng.choice(roof_cols), sx, rng)
    bakery()
    bank()
    clock_tower()
    park(rng)
    for sx in (-1, 1):
        for y in range(-30, 70, 10):
            lamp_post(4.4 * sx, y + (5 if sx > 0 else 0))
        for y in range(-36, 70, 22):
            if sx > 0 and 30 < y + 3 < 62:
                continue
            tree(7.0 * sx, y + 3 * sx, rng)
    mail_truck((2.3, 42, 0))
    for k in range(7):                                    # crosswalk
        obj(f"zebra{k}", "cube", (-3 + k * 1.0, 30, 0.1), (0.55, 2.6, 0.02), m=mat("zebra", (0.95, 0.95, 0.92)), coll=T)


def house(name, x, y, wall, roof, sx, rng):
    T = "TOWN"
    w, d, h = 6.0, 8.5, rng.choice([4.4, 5.2, 6.0])
    obj(name, "cube", (x + sx * 1.2, y, h / 2), (d * 0.75, w + 1.6, h), m=mat("wall", wall), coll=T)
    obj(name + "_roof", "prism", (x + sx * 1.2, y, h + 1.0), (d * 0.86, 2.4, w + 2.2), rot=(R(90), 0, 0),
        m=mat("roof", roof), coll=T)
    fx = x + sx * 1.2 - sx * d * 0.375 - sx * 0.02
    obj(name + "_door", "cube", (fx, y - 1.4, 1.1), (0.12, 1.2, 2.2), m=mat("door", (0.45, 0.28, 0.18)), coll=T)
    for wy in (y + 1.0, y + 2.9):
        for wz in (1.6, 3.4) if h > 4.5 else (1.6,):
            obj(name + f"_wf{wy}{wz}", "cube", (fx, wy, wz), (0.14, 1.3, 1.1), m=mat("frame", (0.97, 0.97, 0.95)), coll=T)
            obj(name + f"_wg{wy}{wz}", "cube", (fx - 0.04 * sx, wy, wz), (0.12, 1.05, 0.85),
                m=mat("glass", (0.55, 0.75, 0.95), rough=0.2), coll=T)


def bakery():
    global BK_DOOR
    T = "TOWN"
    x0, x1, y0, y1, h = -14.5, -7.0, 9.0, 19.0, 5.0
    wall = mat("bakwall", (0.98, 0.72, 0.76))
    inner = mat("bakin", (0.98, 0.88, 0.75))
    # back wall with a back door opening (y 17.2..18.6, up to z 3.2)
    for i, (ya, yb, za, zb) in enumerate(((y0, 17.2, 0, h), (17.2, 18.6, 3.2, h), (18.6, y1, 0, h))):
        obj(f"bk_back{i}", "cube", (x0, (ya + yb) / 2, (za + zb) / 2), (0.3, yb - ya, zb - za), m=inner, coll=T)
    obj("bk_backdoor", "cube", (x0 - 0.3, 17.9, 1.6), (0.1, 1.4, 3.2), m=mat("bkdark", (0.35, 0.22, 0.2)), coll=T)
    obj("bk_s1", "cube", ((x0 + x1) / 2, y0, h / 2), (x1 - x0, 0.3, h), m=wall, coll=T)
    obj("bk_s2", "cube", ((x0 + x1) / 2, y1, h / 2), (x1 - x0, 0.3, h), m=wall, coll=T)
    obj("bk_roof", "cube", ((x0 + x1) / 2, (y0 + y1) / 2, h + 0.2), (x1 - x0 + 0.6, y1 - y0 + 0.6, 0.4),
        m=mat("bkroof", (0.55, 0.3, 0.25)), coll=T)
    obj("bk_floor", "cube", ((x0 + x1) / 2, (y0 + y1) / 2, 0.06), (x1 - x0, y1 - y0, 0.1),
        m=mat("bkfloor", (0.75, 0.55, 0.4)), coll=T)
    obj("bk_s1i", "cube", ((x0 + x1) / 2, y0 + 0.17, h / 2), (x1 - x0 - 0.4, 0.04, h - 0.1), m=inner, coll=T)
    obj("bk_s2i", "cube", ((x0 + x1) / 2, y1 - 0.17, h / 2), (x1 - x0 - 0.4, 0.04, h - 0.1), m=inner, coll=T)
    # front wall (facing +X) with a big window (y 10.5..14.5, z 1..3) and a door (y 16..17.4)
    fx = x1
    pieces = [((10.5 - y0), y0, 0, h), ((y1 - 17.4), 17.4, 0, h), ((16 - 14.5), 14.5, 0, h),
              ((14.5 - 10.5), 10.5, 0, 1.0), ((14.5 - 10.5), 10.5, 3.0, h), ((17.4 - 16), 16, 2.5, h)]
    for i, (wy, ys, zs, ze) in enumerate(pieces):
        obj(f"bk_f{i}", "cube", (fx, ys + wy / 2, (zs + ze) / 2), (0.3, wy, ze - zs), m=wall, coll=T)
    BK_DOOR = empty("bk_doorpiv", (fx - 0.05, 16.0, 0.0), coll=T)
    obj("bk_door", "cube", (0, 0.7, 1.25), (0.12, 1.4, 2.5), m=mat("bkdoor", (0.5, 0.25, 0.3)), parent=BK_DOOR, coll=T)
    obj("bk_knob", "sphere", (0.1, 1.2, 1.2), (0.14, 0.14, 0.14), m=mat("gold", (0.95, 0.75, 0.3), rough=0.3),
        parent=BK_DOOR, coll=T)
    for k, (a, b) in enumerate(((10.5, 10.62), (14.38, 14.5))):
        obj(f"bk_wfr{k}", "cube", (fx + 0.05, (a + b) / 2, 2.0), (0.34, b - a, 2.0), m=mat("frame", (0.97, 0.97, 0.95)),
            coll=T)
    obj("bk_sill", "cube", (fx + 0.2, 12.5, 0.95), (0.5, 4.3, 0.12), m=mat("frame", (0.97, 0.97, 0.95)), coll=T)
    for k in range(10):                                   # striped awning
        c = (0.9, 0.2, 0.25) if k % 2 == 0 else (0.98, 0.97, 0.94)
        obj(f"bk_aw{k}", "cube", (fx + 0.75, y0 + 0.5 + k * 1.0, 3.55), (1.7, 1.0, 0.1), rot=(0, R(-22), 0),
            m=mat("aw", c), coll=T)
    text("bk_sign", "RISE & SHINE", (fx + 0.2, 14.0, 4.45), 0.62, mat("sign", (0.55, 0.25, 0.2)), rot=(R(90), 0, R(90)),
         extrude=0.08, coll=T)
    obj("bk_counter", "cube", (-10.9, 13.5, 0.55), (0.9, 5.0, 1.1), m=mat("counter", (0.62, 0.4, 0.28)), coll=T)
    obj("bk_ctop", "cube", (-10.9, 13.5, 1.13), (1.1, 5.2, 0.1), m=mat("ctop", (0.95, 0.92, 0.86)), coll=T)
    for z in (1.6, 2.6, 3.6):
        obj(f"bk_sh{z}", "cube", (-14.0, 13.3, z), (0.7, 6.6, 0.08), m=mat("shelf", (0.55, 0.35, 0.22)), coll=T)
        for k in range(8):
            col = random.Random(int(z * 10) + k).choice([(0.85, 0.55, 0.25), (0.75, 0.45, 0.2), (0.95, 0.7, 0.35)])
            obj(f"bk_br{z}{k}", "sphere", (-14.0, 10.35 + k * 0.85, z + 0.2), (0.5, 0.7, 0.32), m=mat("bread", col),
                coll=T)
    L = bpy.data.lights.new("bk_light", "POINT")
    L.energy, L.color, L.shadow_soft_size = 260, (1.0, 0.85, 0.65), 0.3
    lo = bpy.data.objects.new("bk_light", L)
    COLL["TOWN"].objects.link(lo)
    lo.location = (-10.0, 14.0, 3.5)


def bank():
    T = "TOWN"
    x = 11.0
    obj("bank", "cube", (x + 1.5, 26, 3.5), (6.0, 11.0, 7.0), m=mat("bank", (0.82, 0.84, 0.88)), coll=T)
    obj("bank_top", "cube", (x + 1.3, 26, 7.2), (6.6, 11.8, 0.6), m=mat("bankt", (0.62, 0.64, 0.7)), coll=T)
    fx = x - 1.5
    for k, y in enumerate((21.5, 23.5, 28.5, 30.5)):
        obj(f"bank_col{k}", "cube", (fx - 0.35, y, 3.0), (0.5, 0.5, 6.0), m=mat("col", (0.95, 0.95, 0.96)), coll=T)
    obj("bank_win", "cube", (fx - 0.02, 26, 1.9), (0.1, 2.4, 1.6), m=mat("teller", (1.0, 0.85, 0.5), emit=1.5), coll=T)
    obj("bank_winf", "cube", (fx - 0.05, 26, 1.9), (0.08, 2.7, 1.9), m=mat("frame2", (0.4, 0.3, 0.25)), coll=T)
    obj("bank_ledge", "cube", (fx - 0.3, 26, 1.1), (0.6, 2.7, 0.12), m=mat("frame2", (0.4, 0.3, 0.25)), coll=T)
    text("bank_sign", "BANK", (fx - 0.1, 26, 5.6), 1.2, mat("banks", (0.2, 0.45, 0.3)), rot=(R(90), 0, R(-90)),
         extrude=0.08, coll=T)


def clock_tower():
    T = "TOWN"
    y = 64
    obj("tower", "cube", (0, y, 8), (4.0, 4.0, 16), m=mat("tower", (0.85, 0.72, 0.55)), coll=T)
    obj("tower_top", "prism", (0, y, 17.2), (4.6, 2.6, 4.6), rot=(R(90), 0, 0), m=mat("roof", (0.5, 0.25, 0.25)), coll=T)
    obj("clock_rim", "cyl", (0, y - 2.02, 12.5), (3.2, 3.2, 0.12), rot=(R(90), 0, 0), m=mat("rim", (0.3, 0.25, 0.2)),
        coll=T)
    obj("clock_face", "cyl", (0, y - 2.1, 12.5), (2.9, 2.9, 0.1), rot=(R(90), 0, 0),
        m=mat("clockf", (0.98, 0.96, 0.88), emit=0.25), coll=T)
    blk = mat("blk", (0.05, 0.05, 0.05))
    for k in range(12):
        a = R(k * 30)
        obj(f"tick{k}", "cube", (1.2 * math.sin(a), y - 2.18, 12.5 + 1.2 * math.cos(a)), (0.12, 0.04, 0.3),
            rot=(0, a, 0), m=blk, coll=T)
    CLOCK["min"] = empty("clock_min", (0, y - 2.22, 12.5), coll=T)
    obj("hand_min", "cube", (0, 0, 0.55), (0.12, 0.04, 1.1), m=blk, parent=CLOCK["min"], coll=T)
    CLOCK["hr"] = empty("clock_hr", (0, y - 2.25, 12.5), coll=T)
    obj("hand_hr", "cube", (0, 0, 0.38), (0.16, 0.04, 0.76), m=blk, parent=CLOCK["hr"], coll=T)


def set_clock(h, m, f=None):
    am, ah = m / 60 * 360, ((h % 12) + m / 60) * 30
    if f is not None and m == 0:
        am = 360                                         # keep turning forward when animated

    CLOCK["min"].rotation_euler = (0, R(am), 0)
    CLOCK["hr"].rotation_euler = (0, R(ah), 0)
    if f is not None:
        CLOCK["min"].keyframe_insert("rotation_euler", frame=f)
        CLOCK["hr"].keyframe_insert("rotation_euler", frame=f)


def park(rng):
    T = "TOWN"
    obj("park", "cube", (16.6, 47.5, 0.005), (19, 27, 0.03), m=mat("pgrass", (0.42, 0.72, 0.32)), coll=T)
    hedge = mat("hedge", (0.2, 0.5, 0.22))
    obj("hedge1", "cube", (6.7, 35.8, 0.4), (0.6, 3.6, 0.8), m=hedge, coll=T)
    obj("hedge2", "cube", (6.7, 51.2, 0.4), (0.6, 19.6, 0.8), m=hedge, coll=T)
    obj("path", "cube", (9.9, 41.8, 0.03), (8.2, 1.6, 0.03), rot=(0, 0, R(35)), m=mat("path", (0.86, 0.76, 0.56)), coll=T)
    water = mat("water", (0.2, 0.5, 0.85), rough=0.05, emit=0.08)
    obj("pond", "cyl", (16, 48, 0.03), (9, 7, 0.06), m=water, coll=T)
    stone = mat("stone", (0.62, 0.62, 0.64))
    for k in range(26):
        a = 2 * math.pi * k / 26
        obj(f"rim{k}", "cube", (16 + 4.75 * math.cos(a), 48 + 3.75 * math.sin(a), 0.1), (0.6, 0.5, 0.22),
            rot=(0, 0, a + rng.uniform(-0.2, 0.2)), m=stone, coll=T)
    for k, (x, y) in enumerate(((14, 49.4), (18.2, 47.0), (17.0, 50.6))):
        obj(f"lily{k}", "cyl", (x, y, 0.07), (0.8, 0.8, 0.02), m=mat("lily", (0.3, 0.65, 0.3)), coll=T)
    for k, (x, y, a) in enumerate(((13.6, 47.0, 30), (18.8, 49.6, -120))):
        duck(f"duck{k}", x, y, a)
    # swing set (seats hang from pivots that rotate about X)
    wood = mat("swingw", (0.85, 0.3, 0.25))
    for x in (13.4, 18.6):
        for dy in (-1, 1):
            obj(f"swp{x}{dy}", "cube", (x, 56.5 + dy * 0.5, 2.1), (0.2, 0.2, 4.45), rot=(R(-12 * dy), 0, 0), m=wood,
                coll=T)
    obj("swtop", "cube", (16, 56.5, 4.25), (5.6, 0.24, 0.24), m=wood, coll=T)
    for k, x in enumerate((15.0, 17.0)):
        p = empty(f"swing{k}", (x, 56.5, 4.15), coll=T)
        for side in (-1, 1):
            obj(f"chain{k}{side}", "cube", (0.48 * side, 0, -1.55), (0.05, 0.05, 3.1), m=mat("iron", (0.15, 0.17, 0.2)),
                parent=p, coll=T)
        obj(f"seat{k}", "cube", (0, 0, -3.1), (1.15, 0.5, 0.1), m=mat("seat", (0.25, 0.45, 0.85)), parent=p, coll=T)
        SWINGS.append(p)
    obj("bench", "cube", (10.6, 46.6, 0.55), (0.6, 2.0, 0.12), m=mat("bench", (0.5, 0.32, 0.2)), coll=T)
    obj("bench_b", "cube", (10.3, 46.6, 0.95), (0.1, 2.0, 0.6), m=mat("bench", (0.5, 0.32, 0.2)), coll=T)
    for sy in (45.8, 47.4):
        obj(f"bench_l{sy}", "cube", (10.6, sy, 0.27), (0.5, 0.12, 0.54), m=mat("iron", (0.15, 0.17, 0.2)), coll=T)
    for x, y in ((9.5, 53), (23.5, 41), (24, 54), (11, 60), (22.5, 59.5), (21.0, 37.5)):
        tree(x, y, rng)
    for k, (x, y) in enumerate(((8.6, 45.5), (23.2, 47.5), (12.6, 37.0), (20.5, 55.5))):
        obj(f"bush{k}", "cube", (x, y, 0.4), (1.1, 1.1, 0.8), rot=(0, 0, 0.3 * k), m=mat("leaf", (0.25, 0.6, 0.25)), coll=T)
        for j in range(4):
            c = [(0.95, 0.3, 0.4), (0.98, 0.85, 0.2), (0.9, 0.5, 0.9), (1, 1, 1)][(j + k) % 4]
            obj(f"flower{k}{j}", "cube", (x + 0.35 * math.cos(j * 1.6), y + 0.35 * math.sin(j * 1.6), 0.85),
                (0.2, 0.2, 0.15), m=mat("flower", c), coll=T)


def duck(name, x, y, a):
    T = "TOWN"
    p = empty(name, (x, y, 0.05), coll=T, rot=(0, 0, R(a)))
    w = mat("duckw", (0.98, 0.98, 0.95))
    obj(name + "_b", "cube", (0, 0, 0.22), (0.5, 0.75, 0.38), m=w, parent=p, coll=T)
    obj(name + "_h", "cube", (0, -0.36, 0.55), (0.32, 0.32, 0.32), m=w, parent=p, coll=T)
    obj(name + "_bk", "cube", (0, -0.58, 0.5), (0.2, 0.2, 0.08), m=mat("beak", (1.0, 0.6, 0.1)), parent=p, coll=T)
    for s in (-1, 1):
        obj(name + f"_e{s}", "cube", (0.16 * s, -0.42, 0.6), (0.02, 0.07, 0.07), m=mat("blk", (0.05, 0.05, 0.05)),
            parent=p, coll=T)


def lamp_post(x, y):
    T = "TOWN"
    obj(f"lp_{x}_{y}", "cyl", (x, y, 2.2), (0.18, 0.18, 4.4), m=mat("iron", (0.15, 0.17, 0.2)), coll=T)
    obj(f"lpb_{x}_{y}", "cube", (x, y, 4.45), (0.5, 0.5, 0.15), m=mat("iron", (0.15, 0.17, 0.2)), coll=T)
    head = obj(f"lph_{x}_{y}", "cube", (x, y, 4.85), (0.55, 0.55, 0.7), m=mat("lamp", (1.0, 0.85, 0.55), emit=0.0),
               coll=T)
    head.visible_shadow = False
    obj(f"lpt_{x}_{y}", "prism", (x, y, 5.3), (0.8, 0.5, 0.8), rot=(R(90), 0, 0), m=mat("iron", (0.15, 0.17, 0.2)),
        coll=T)
    L = bpy.data.lights.new(f"ll_{x}_{y}", "POINT")
    L.color, L.shadow_soft_size = (1.0, 0.78, 0.45), 0.2
    lo = bpy.data.objects.new(f"ll_{x}_{y}", L)
    COLL["TOWN"].objects.link(lo)
    lo.location = (x, y, 4.75)
    LAMPS.append(lo)


def tree(x, y, rng):
    T = "TOWN"
    obj(f"tr_{x}_{y}", "cube", (x, y, 1.3), (0.5, 0.5, 2.6), m=mat("trunk", (0.45, 0.3, 0.18)), coll=T)
    greens = [(0.25, 0.6, 0.25), (0.32, 0.7, 0.3), (0.2, 0.5, 0.22)]
    for k, (dx, dy, dz, s) in enumerate(((0, 0, 3.4, 2.0), (0.8, 0.3, 2.9, 1.3), (-0.8, -0.2, 3.0, 1.4),
                                        (0.2, -0.8, 3.1, 1.2), (-0.1, 0.7, 4.3, 1.3), (0.4, 0.0, 4.0, 1.1))):
        obj(f"lf_{x}_{y}_{k}", "cube", (x + dx, y + dy, dz), (s, s, s), rot=(0, 0, rng.uniform(0, 1)),
            m=mat("leaf", rng.choice(greens)), coll=T)


def mail_truck(p):
    T = "TOWN"
    x, y, _ = p
    obj("mt_body", "cube", (x, y - 0.4, 1.55), (2.2, 3.2, 2.2), m=mat("mtw", (0.96, 0.96, 0.98)), coll=T)
    obj("mt_cab", "cube", (x, y + 1.9, 1.25), (2.1, 1.6, 1.7), m=mat("mtb", (0.25, 0.45, 0.85)), coll=T)
    obj("mt_glass", "cube", (x, y + 2.71, 1.6), (1.8, 0.04, 0.6), m=mat("glass", (0.55, 0.75, 0.95), rough=0.2), coll=T)
    for sx in (-1, 1):
        obj(f"mt_st{sx}", "cube", (x + 1.11 * sx, y - 0.4, 1.3), (0.02, 3.2, 0.25), m=mat("mtr", (0.85, 0.2, 0.2)), coll=T)
        for wy in (y - 1.2, y + 1.9):
            obj(f"mt_wh{sx}{wy}", "cyl", (x + 1.0 * sx, wy, 0.42), (0.8, 0.8, 0.3), rot=(0, R(90), 0),
                m=mat("tire", (0.08, 0.08, 0.08)), coll=T)
    text("mt_txt", "MAIL", (x - 1.13, y - 0.4, 1.85), 0.6, mat("mtb", (0.25, 0.45, 0.85)), rot=(R(90), 0, R(-90)),
         extrude=0.02, coll=T)


# ======================================================================  lighting presets
SUN = None


def lighting(preset):
    w = bpy.context.scene.world
    bg = w.node_tree.nodes["Background"]
    lamp_m = [m for k, m in MATS.items() if k[0] == "lamp"]
    if preset in ("day", "morning"):
        SUN.data.energy = 2.3 if preset == "day" else 2.1
        SUN.data.color = (1.0, 0.94, 0.84) if preset == "day" else (1.0, 0.9, 0.85)
        SUN.rotation_euler = (R(48), 0, R(62))
        sky = (0.56, 0.74, 0.95) if preset == "day" else (0.7, 0.78, 0.95)
        bg.inputs[0].default_value, bg.inputs[1].default_value = (*sky, 1), 0.62
        set_fog(tuple(c * 0.85 for c in sky))
        lamp_on = 0.0
        set_clock(10, 10) if preset == "day" else set_clock(8, 0)
    elif preset == "sunset":
        SUN.data.energy, SUN.data.color = 2.4, (1.0, 0.55, 0.28)
        SUN.rotation_euler = (R(76), 0, R(180 - 20))
        sky = (0.98, 0.58, 0.42)
        bg.inputs[0].default_value, bg.inputs[1].default_value = (*sky, 1), 0.6
        set_fog(sky)
        lamp_on = 0.4
        set_clock(6, 0)
    else:  # night
        SUN.data.energy, SUN.data.color = 0.35, (0.45, 0.55, 1.0)
        SUN.rotation_euler = (R(40), 0, R(30))
        sky = (0.03, 0.05, 0.14)
        bg.inputs[0].default_value, bg.inputs[1].default_value = (*sky, 1), 1.0
        set_fog((0.05, 0.08, 0.2))
        lamp_on = 1.0
        set_clock(9, 0)
    for m in lamp_m:
        m.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = 9.0 * lamp_on
    for lo in LAMPS:
        lo.data.energy = 260 * lamp_on
        lo.hide_render = lamp_on == 0


# ======================================================================  camera
CAM = TGT = None


def cam_reset():
    CAM.animation_data_clear()
    TGT.animation_data_clear()
    CAM.data.animation_data_clear()


def cam_seg(f0, f1, c0, c1, t0, t1, lens=26, lens1=None, smooth=True):
    """Camera move from (c0 looking at t0) to (c1 looking at t1) between frames f0..f1, eased.
    Segments can follow each other directly (f1 + 1 = next f0) to make a hard cut."""
    lens1 = lens if lens1 is None else lens1
    interp("LINEAR")
    frames = sorted(set(range(int(f0), int(f1) + 1, 2)) | {int(f1)})
    for f in frames:
        k = (f - f0) / max(1, f1 - f0)
        k = ease(k) if smooth else k
        key(CAM, "location", f, lerp(c0, c1, k))
        key(TGT, "location", f, lerp(t0, t1, k))
        CAM.data.lens = lens + (lens1 - lens) * k
        CAM.data.keyframe_insert("lens", frame=f)


def cam_follow(f0, f1, fn, lens=26, step=2):
    """fn(frame) -> (cam_pos, target_pos)."""
    interp("LINEAR")
    for f in sorted(set(range(int(f0), int(f1) + 1, step)) | {int(f1)}):
        c, t = fn(f)
        key(CAM, "location", f, Vector(c))
        key(TGT, "location", f, Vector(t))
        CAM.data.lens = lens
        CAM.data.keyframe_insert("lens", frame=f)


def orbit(f0, f1, center, radius, a0, a1, z0, z1, tz=None, lens=26):
    def fn(f):
        k = ease((f - f0) / max(1, f1 - f0))
        a = R(a0 + (a1 - a0) * k)
        return ((center[0] + radius * math.cos(a), center[1] + radius * math.sin(a), z0 + (z1 - z0) * k),
                (center[0], center[1], tz if tz is not None else center[2]))
    cam_follow(f0, f1, fn, lens)


# ======================================================================  shots
#  Every shot gets n (frames) and cue (dict of named frames from the SCENES list).
def walkers(specs, n, companions=True):
    """Townspeople walking along the sidewalks, some with their shadow walking behind them."""
    for i, (x, y0, d) in enumerate(specs):
        z = 0.2 if abs(x) > 4 else 0.1
        ch = character(f"p{i}", **PALS[i % len(PALS)], loc=(x, y0, z), facing=180 if d > 0 else 0,
                       cast=not (companions and i % 2 == 0))
        walk(ch, 1, n, (x, y0, z), (x, y0 + d * n / 30 * 1.3, z), start_phase=i)
        if companions and i % 2 == 0:
            s = character(f"ps{i}", shadow=True, hair=PALS[i % len(PALS)]["hair"], loc=(x, y0 - d * 1.5, z),
                          facing=180 if d > 0 else 0)
            walk(s, 1, n, (x, y0 - d * 1.5, z), (x, y0 - d * 1.5 + d * n / 30 * 1.3, z), start_phase=i)


def shot_street(n, cue):
    lighting("day")
    walkers(((-5.0, -2, 1), (5.2, 14, -1), (-1.6, 6, 1), (1.8, 22, -1), (-4.8, 18, 1), (4.9, 2, 1)), n)
    cam_seg(1, n, (0, -16, 6.0), (0, -3, 3.6), (0, 8, 1.6), (0, 20, 1.4), lens=24)


def shot_birthday(n, cue):
    lighting("day")
    kx, ky = 2.0, 0.0
    kid = character("milo", **MILO, faces=MILO_FACES, loc=(kx, ky, 0.1), cast=False)
    obj("table", "cube", (kx - 1.8, ky, 0.5), (1.6, 1.3, 1.0), m=mat("cloth", (0.95, 0.5, 0.6)))
    obj("cake1", "cyl", (kx - 1.8, ky, 1.25), (1.1, 1.1, 0.5), m=mat("cake", (0.98, 0.9, 0.8)))
    obj("cake2", "cyl", (kx - 1.8, ky, 1.65), (0.8, 0.8, 0.3), m=mat("cakep", (0.98, 0.6, 0.75)))
    for k, ch_ in enumerate("12"):
        text(f"cnd{k}", ch_, (kx - 2.05 + k * 0.5, ky - 0.2, 2.15), 0.75, mat("candle", (0.95, 0.35, 0.55)),
             rot=(R(90), 0, 0), extrude=0.08)
        fl = obj(f"flame{k}", "sphere", (kx - 2.05 + k * 0.5, ky - 0.2, 2.68), (0.14, 0.14, 0.24),
                 m=mat("flame", (1.0, 0.7, 0.2), emit=12, fog=False))
        fl.visible_shadow = False
    for k, c in enumerate([(0.9, 0.3, 0.4), (0.3, 0.6, 0.95), (0.98, 0.8, 0.2)]):          # balloons
        obj(f"bal{k}", "sphere", (kx - 3.0 + k * 0.5, ky + 0.6, 3.6 + k * 0.3), (0.6, 0.6, 0.75), m=mat("bal", c, rough=0.3))
        obj(f"str{k}", "cube", (kx - 3.0 + k * 0.5, ky + 0.6, 2.4 + k * 0.15), (0.02, 0.02, 2.2), m=mat("blk", (0.05,) * 3))
    sh = character("milo_sh", shadow=True, **MILO, loc=(kx, ky + 0.05, 0.06))
    sh["root"].rotation_euler = (R(-90), 0, 0)          # lying flat behind Milo, head away from camera
    p0, p1 = cue["peel"], cue["standing"]
    interp("BEZIER")
    key(sh["root"], "rotation_euler", 1, (R(-90), 0, 0))
    key(sh["root"], "location", 1, Vector((kx, ky + 0.05, 0.06)))
    key(sh["root"], "rotation_euler", p0, (R(-90), 0, 0))
    key(sh["root"], "location", p0, Vector((kx, ky + 0.05, 0.06)))
    key(sh["root"], "rotation_euler", p1, (0, 0, 0))
    key(sh["root"], "location", p1, Vector((kx + 1.6, ky + 0.2, 0.1)))
    mood(sh, p1 + 4, "happy")
    wave(sh, p1 + 2, n, side=1)
    set_face(kid, p0 + 4, "m_shock")
    set_face(kid, p1 + 10, "m_happy")
    wave(kid, p1 + 12, n, side=-1, period=14)
    orbit(1, n, (kx - 0.1, ky, 1.6), 9.5, -108, -76, 3.6, 2.9, tz=1.6, lens=26)


def shot_bakery(n, cue):
    lighting("day")
    sh = character("baker_sh", shadow=True, **MILO, hat="baker", hat_scale=0.75, loc=(-11.9, 13.5, 0.1), facing=90)
    mood(sh, 1, "happy")
    dough = obj("dough", "sphere", (-10.9, 13.5, 1.32), (0.9, 0.7, 0.3), m=mat("dough", (0.98, 0.92, 0.78)))
    interp("BEZIER")
    for f in range(1, n + 1, 8):
        k = (f // 8) % 2
        for side, arm in enumerate(sh["arms"]):
            key_idx(arm, "rotation_euler", 0, f, -1.25 if (k + side) % 2 == 0 else -0.95)
        key(dough, "scale", f, Vector((0.9 + 0.25 * k, 0.75 + 0.15 * k, 0.32 - 0.1 * k)))
    for f in range(1, n + 1, 24):                       # a little happy head bob
        key_idx(sh["head"], "rotation_euler", 1, f, 0.12)
        key_idx(sh["head"], "rotation_euler", 1, f + 12, -0.12)
    cam_seg(1, n, (-7.5, 16.8, 3.1), (-7.9, 15.2, 2.7), (-11.6, 13.5, 2.0), (-11.6, 13.5, 2.0), lens=20)


def shot_crossing_dog(n, cue):
    lighting("day")
    cut = cue["cut"]
    g = character("guard_sh", shadow=True, hair=(0.2, 0.1, 0.1), vest=True, loc=(0.6, 27.6, 0.1), facing=-20)
    mood(g, 1, "happy")
    arm = g["arms"][1]
    th = 2.6                                            # right arm raised up and out
    arm.rotation_euler = (0, -th, 0)
    up = Vector((math.sin(th), 0, math.cos(th)))         # world "up" in the arm's local frame
    hand = Vector((0, 0, -0.95))
    pole = obj("stop_pole", "cube", hand + up * 0.75, (0.09, 0.09, 1.5), rot=(0, th, 0),
               m=mat("iron", (0.15, 0.17, 0.2)), parent=arm)
    sign = obj("stop", "oct", hand + up * 1.75, (1.15, 1.15, 0.08), rot=(R(90), th, 0),
               m=mat("stopr", (0.9, 0.12, 0.12), emit=0.25), parent=arm)
    st = text("stop_txt", "STOP", hand + up * 1.75 + Vector((0, -0.06, 0)), 0.36, mat("white", (1, 1, 1), emit=0.4),
              rot=(R(90), th, 0), extrude=0.01, parent=arm)
    for o in (pole, sign, st):
        o.visible_shadow = False
    kids = []
    for i in range(3):
        kid = character(f"ck{i}", **PALS[i + 1], loc=(-5, 29.4 + (i % 2) * 0.9, 0.2), facing=-90, scale=0.72)
        f0 = 1 + i * 12
        walk(kid, f0, f0 + int(cut * 0.95), (-5.2 - i * 1.4, 29.6 + (i % 2) * 0.9, 0.1),
             (4.6 - i * 1.4, 29.6 + (i % 2) * 0.9, 0.1), period=12)
        kids.append(kid)
    for c in kids + [g]:
        show(c, cut, False)
    for o in (pole, sign, st):
        hide_key(o, 0, False)
        hide_key(o, cut, True)
    # the mail: dog + its shadow dog carrying letters past the mail truck
    d = dog("dog", (-0.2, 33.5, 0.1))
    s = dog("dog_sh", (-1.3, 33.0, 0.1), scale=0.75, shadow=True)
    m = n - cut
    for o in d["parts"] + s["parts"]:
        hide_key(o, 0, True)
        hide_key(o, cut, False)
    dog_walk(d, cut, n, (-0.2, 33.5, 0.1), (-0.2, 33.5 + m / 30 * 1.6, 0.1))
    dog_walk(s, cut, n, (-1.3, 33.0, 0.1), (-1.3, 33.0 + m / 30 * 1.6, 0.1))
    for k in range(2):
        env = obj(f"letter{k}", "cube", (0, 1.32, 0.98 + k * 0.1), (1.6, 0.55, 0.4), rot=(R(-8 + 16 * k), 0, 0),
                  m=mat("paper", (0.98, 0.97, 0.92), emit=0.3, fog=False), parent=s["root"])
        env.visible_shadow = False
    cam_seg(1, cut - 1, (6.5, 19.0, 3.4), (3.6, 20.5, 2.8), (0.4, 28.6, 1.6), (0.4, 28.8, 1.7), lens=24)
    y = 33 + m / 30 * 0.8
    cam_seg(cut, n, (-6.0, 29.5, 2.4), (-5.6, 33.5 + m / 30 * 1.2, 2.2), (-0.6, 34.5, 1.0), (-0.6, y + 2.5, 1.0),
            lens=24)


def shot_bank(n, cue):
    lighting("day")
    sh = [character(f"bq{i}", shadow=True, hair=PALS[i]["hair"], loc=(8.6, 26 - i * 1.6, 0.2), facing=-90)
          for i in range(3)]
    fam = [character(f"fa{i}", **PALS[i + 2], loc=(3.2 + (i % 2) * 0.9, 23.0 - (i // 2) * 1.2, 0.1), facing=-60 + i * 10,
                     scale=1.0 if i < 2 else 0.72) for i in range(3)]
    pay = cue["paycheck"]
    env = obj("pay_env", "cube", (0, -0.3, -1.0), (0.08, 0.6, 0.42), m=mat("paper", (0.98, 0.97, 0.92), fog=False),
              parent=sh[0]["arms"][1])
    env.scale = (0, 0, 0)
    interp("CONSTANT")
    key(env, "scale", 1, Vector((0, 0, 0)))
    key(env, "scale", max(2, pay - 16), Vector((0.08, 0.6, 0.42)))
    interp("BEZIER")
    key_idx(sh[0]["arms"][1], "rotation_euler", 0, max(2, pay - 22), 0.0)
    key_idx(sh[0]["arms"][1], "rotation_euler", 0, max(3, pay - 14), -1.2)
    t0 = max(4, pay - 8)
    key_idx(sh[0]["root"], "rotation_euler", 2, t0, R(-90))
    key_idx(sh[0]["root"], "rotation_euler", 2, t0 + 8, R(110))
    walk(sh[0], t0 + 8, t0 + 50, (8.6, 26, 0.2), (4.6, 23.6, 0.1))
    key_idx(sh[0]["arms"][1], "rotation_euler", 0, t0 + 52, -1.3)
    mood(sh[0], t0 + 50, "happy")
    for i, f in enumerate(fam[:3]):
        bounce(f, t0 + 50 + i * 3, n, period=12)
    walk(sh[1], t0 + 14, t0 + 40, (8.6, 24.4, 0.2), (8.6, 26, 0.2))
    walk(sh[2], t0 + 22, t0 + 48, (8.6, 22.8, 0.2), (8.6, 24.4, 0.2))
    cam_seg(1, n, (-2.2, 12.5, 4.4), (-1.0, 14.6, 3.8), (5.8, 24.2, 1.6), (5.8, 24.0, 1.5), lens=24)


def shot_sunset(n, cue):
    lighting("sunset")
    for i, x in enumerate((-1.8, 0.0, 1.8)):
        character(f"sp{i}", **PALS[i], loc=(x, 44, 0.1), cast=False)
        s = character(f"ss{i}", shadow=True, hair=PALS[i]["hair"], loc=(x, 55 + i * 1.5, 0.1))
        arrive = int(n * 0.55) + i * 6
        walk(s, 1, arrive, (x, 55 + i * 1.8, 0.1), (x, 44.4, 0.1), period=14, start_phase=i)
        interp("BEZIER")
        key(s["root"], "rotation_euler", arrive + 2, (0, 0, 0))
        key(s["root"], "rotation_euler", arrive + 22, (R(90), 0, 0))       # lie back down toward the camera
        key(s["root"], "location", arrive + 2, Vector((x, 44.4, 0.1)))
        key(s["root"], "location", arrive + 22, Vector((x, 44.0, 0.06)))
    cam_seg(1, n, (-2.6, 33.0, 2.4), (-1.6, 36.0, 3.4), (0, 50, 3.5), (0, 56, 6.5), lens=24)


def shot_night(n, cue):
    lighting("night")
    me = character("milo", **MILO, faces=MILO_FACES, loc=(-3.3, 19.2, 0.1), cast=False)
    set_face(me, 1, "m_confused")
    look = cue["look"]
    interp("BEZIER")
    key(me["head"], "rotation_euler", 1, (R(26), 0, 0))
    key(me["head"], "rotation_euler", look - 4, (R(26), 0, R(-10)))
    key(me["head"], "rotation_euler", look + 8, (R(-4), R(8), 0))
    me["arms"][0].rotation_euler = (0, R(-14), 0)
    me["arms"][1].rotation_euler = (0, R(14), 0)
    obj("hydrant", "cyl", (-1.0, 17.0, 0.55), (0.45, 0.45, 1.1), m=mat("hyd", (0.9, 0.2, 0.2)))
    obj("hydrant_t", "sphere", (-1.0, 17.0, 1.12), (0.45, 0.45, 0.35), m=mat("hyd", (0.9, 0.2, 0.2)))
    cam_seg(1, n, (-2.4, 10.4, 3.6), (-3.1, 15.9, 2.5), (-3.3, 19.2, 1.0), (-3.3, 19.2, 2.3), lens=26, lens1=32)


def shot_phone(n, cue):
    lighting("morning")
    stop = cue["stop"]
    x, y = 40.0, 0.0
    obj("floor", "cube", (x, y, 0.02), (9, 9, 0.04), m=mat("wood", (0.72, 0.52, 0.36)))
    obj("bwall", "cube", (x, y + 2.4, 2.5), (9, 0.2, 5), m=mat("bwall", (0.62, 0.78, 0.95)))
    obj("swall", "cube", (x - 3.0, y, 2.5), (0.2, 9, 5), m=mat("bwall", (0.62, 0.78, 0.95)))
    obj("win_f", "cube", (x + 1.4, y + 2.28, 2.9), (2.0, 0.06, 1.6), m=mat("frame", (0.97, 0.97, 0.95)))
    obj("win_g", "cube", (x + 1.4, y + 2.24, 2.9), (1.7, 0.06, 1.3), m=mat("sky", (0.85, 0.92, 1.0), emit=1.2, fog=False))
    obj("poster", "cube", (x - 2.88, y + 0.4, 2.8), (0.04, 1.2, 1.5), m=mat("poster", (0.98, 0.5, 0.3)))
    obj("bed", "cube", (x, y + 0.3, 0.35), (2.5, 3.8, 0.5), m=mat("bedf", (0.5, 0.33, 0.22)))
    obj("mattress", "cube", (x, y + 0.3, 0.75), (2.4, 3.7, 0.3), m=mat("sheet", (0.96, 0.96, 0.98)))
    obj("blanket", "cube", (x, y - 0.35, 0.95), (2.46, 2.4, 0.14), m=mat("blanket", (0.98, 0.76, 0.15)))
    obj("pillow", "cube", (x, y + 1.6, 1.0), (1.5, 0.75, 0.28), m=mat("sheet", (0.96, 0.96, 0.98)))
    obj("stand", "cube", (x + 2.0, y + 1.6, 0.5), (1.0, 0.9, 1.0), m=mat("bedf", (0.5, 0.33, 0.22)))
    obj("lampb", "cyl", (x + 2.0, y + 1.6, 1.2), (0.3, 0.3, 0.4), m=mat("iron", (0.15, 0.17, 0.2)))
    obj("lamps", "cyl", (x + 2.0, y + 1.6, 1.6), (0.6, 0.6, 0.45), m=mat("lshade", (1.0, 0.9, 0.7), emit=0.6))
    phone = empty("phone", (x + 0.3, y - 0.5, 1.07))
    obj("ph_body", "cube", (0, 0, 0), (0.7, 1.35, 0.08), m=mat("phb", (0.08, 0.08, 0.1)), parent=phone)
    obj("ph_scr", "decal", (0, 0, 0.045), (0.62, 1, 1.24), rot=(R(-90), 0, 0),
        m=mat("phs", (1, 1, 1), emit=1.6, fog=False, image=os.path.join(PLAN["tex_dir"], "phone.png")), parent=phone)
    interp("LINEAR")
    for f in range(1, stop + 1, 2):
        on = (f // 12) % 3 != 2
        jig = 0.03 if (on and f % 4 == 1) else -0.03 if on else 0
        key(phone, "location", f, Vector((x + 0.3 + jig, y - 0.5, 1.07)))
        key_idx(phone, "rotation_euler", 2, f, R(4) * (1 if jig > 0 else -1 if jig < 0 else 0))
    key(phone, "location", stop + 2, Vector((x + 0.3, y - 0.5, 1.07)))
    key_idx(phone, "rotation_euler", 2, stop + 2, 0.0)
    cam_seg(1, n, (x + 1.6, y - 3.8, 3.7), (x + 0.6, y - 2.0, 2.6), (x + 0.3, y - 0.4, 1.0), (x + 0.3, y - 0.45, 1.05),
            lens=30)


def shot_run(n, cue):
    lighting("day")
    rx = -2.9
    me = character("milo", **MILO, faces=MILO_FACES, loc=(rx, -18, 0.1), facing=180)
    set_face(me, 1, "m_determined")
    nr = n - 24
    y0, y1 = -18.0, 11.6
    run(me, 1, nr, (rx, y0, 0.1), (rx, y1, 0.1), period=10)
    walk(me, nr + 1, nr + 12, (rx, y1, 0.1), (-4.6, 12.6, 0.2), period=12)
    turn(me, nr + 2, nr + 12, 180, 270)
    set_face(me, nr + 8, "m_shock")
    walkers(((5.0, 4, -1), (4.6, 14, -1), (1.6, -4, 1)), n, companions=True)

    def follow(f):
        yy = y0 + (y1 - y0) * min(1, (f - 1) / max(1, nr - 1))
        return (rx + 1.8, yy + 7.2, 2.6), (rx + 0.3, yy, 1.4)
    cam_follow(1, nr, follow, lens=28)
    c0, t0 = follow(nr)
    cam_seg(nr, n, c0, (0.6, 6.4, 3.0), t0, (-6.0, 13.6, 2.6), lens=28, lens1=24)


def shop_people(n, sh_loc=(-12.0, 13.6, 0.1)):
    sh = character("hood_sh", shadow=True, **{k: v for k, v in MILO.items() if k != "hood"}, wear=MILO,
                   loc=sh_loc, facing=90)
    custs = [character("cust0", **PALS[4], loc=(-9.4, 12.0, 0.1), facing=-120),
             character("cust1", **PALS[5], loc=(-9.4, 15.0, 0.1), facing=-60, scale=0.8)]
    return sh, custs


def shot_window(n, cue):
    lighting("day")
    sh, custs = shop_people(n)
    mood(sh, 1, "happy")
    interp("BEZIER")
    for f in range(1, n, 18):                           # chatting: gestures + head bobs
        key_idx(sh["arms"][1], "rotation_euler", 1, f, -0.4)
        key_idx(sh["arms"][1], "rotation_euler", 1, f + 9, -1.1)
        key_idx(sh["head"], "rotation_euler", 1, f, 0.1)
        key_idx(sh["head"], "rotation_euler", 1, f + 9, -0.1)
    for i, c in enumerate(custs):
        for f in range(1 + i * 7, n, 22):
            key_idx(c["head"], "rotation_euler", 0, f, 0.0)
            key_idx(c["head"], "rotation_euler", 0, f + 6, 0.2)
            key_idx(c["head"], "rotation_euler", 0, f + 12, 0.0)
        bounce(c, cue["milo"] + i * 3, min(n, cue["milo"] + 40), period=12, h=0.2, arms=False)
    me = character("milo", **MILO, faces=MILO_FACES, loc=(-5.5, 11.0, 0.2), facing=-90)
    set_face(me, 1, "m_shock")
    me["head"].rotation_euler = (0, 0, R(-12))
    cam_seg(1, n, (-1.6, 12.9, 2.7), (-3.2, 12.9, 2.4), (-11.5, 13.6, 1.9), (-11.5, 13.6, 1.9), lens=26, lens1=28)


def shot_chase(n, cue):
    lighting("day")
    saw, ran, cut = cue["saw"], cue["ran"], cue["cut"]
    # --- inside the bakery
    interp("BEZIER")
    key_idx(BK_DOOR, "rotation_euler", 2, 1, 0.0)
    key_idx(BK_DOOR, "rotation_euler", 2, 6, R(100))
    me = character("milo_a", **MILO, faces=MILO_FACES, loc=(-5.4, 16.7, 0.2), facing=-90)
    set_face(me, 1, "m_determined")
    walk(me, 1, 14, (-5.4, 16.7, 0.2), (-8.2, 16.7, 0.1), period=10, swing=0.9)
    turn(me, ran + 2, ran + 8, -90, -100)
    run(me, ran + 4, ran + 22, (-8.2, 16.7, 0.1), (-12.8, 17.9, 0.1), period=10)
    sh, custs = shop_people(n, (-12.0, 14.2, 0.1))
    mood(sh, 1, "happy")
    mood(sh, saw + 2, "wide", 2)
    interp("BEZIER")
    key_idx(sh["root"], "location", 2, saw, 0.1)
    key_idx(sh["root"], "location", 2, saw + 4, 0.5)
    key_idx(sh["root"], "location", 2, saw + 9, 0.1)
    key_idx(sh["head"], "rotation_euler", 2, saw, 0.0)
    key_idx(sh["head"], "rotation_euler", 2, saw + 4, R(28))
    for ap in sh["arms"]:
        key_idx(ap, "rotation_euler", 1, saw, 0.0)
    key_idx(sh["arms"][0], "rotation_euler", 1, saw + 4, 2.2)
    key_idx(sh["arms"][1], "rotation_euler", 1, saw + 4, -2.2)
    for ap in sh["arms"]:
        key_idx(ap, "rotation_euler", 1, ran + 2, 0.0)
    turn(sh, ran, ran + 6, 90, 214)
    run(sh, ran + 2, ran + 14, (-12.0, 14.2, 0.1), (-13.0, 17.9, 0.1), period=8)
    turn(sh, ran + 14, ran + 18, 214, 270)
    run(sh, ran + 15, ran + 26, (-13.0, 17.9, 0.1), (-16.8, 17.9, 0.1), period=8)
    for o in custs[0]["parts"] + list(custs[0]["faces"].values()):    # keep the door in view
        bpy.data.objects.remove(o, do_unlink=True)
    custs = custs[1:]
    bounce(custs[0], saw + 2, saw + 26, period=12, h=0.25)
    for c in [me, sh] + custs:
        show(c, cut, False)
    # --- the chase through the park
    me2 = character("milo_b", **MILO, faces=MILO_FACES, loc=(6.4, 35.7, 0.02), facing=136)
    sh2 = character("hood_sh2", shadow=True, **{k: v for k, v in MILO.items() if k != "hood"}, wear=MILO,
                    loc=(10.4, 37.6, 0.02), facing=136)
    show(me2, 0, False)
    show(sh2, 0, False)
    show(me2, cut, True, "m_determined")
    show(sh2, cut, True)
    mood(sh2, cut, "wide", 1)
    run(sh2, cut, n, (10.4, 37.6, 0.02), (14.0, 41.4, 0.02), period=8)
    run(me2, cut, n, (6.4, 35.7, 0.02), (10.3, 39.8, 0.02), period=8)
    A, B = (-9.0, 9.7, 3.0), (-9.3, 10.0, 3.0)
    cam_seg(1, saw - 2, A, A, (-7.4, 16.7, 1.8), (-8.0, 16.6, 1.8), lens=17)
    cam_seg(saw - 1, ran + 4, A, B, (-8.0, 16.6, 1.8), (-11.6, 15.0, 1.8), lens=17)
    cam_seg(ran + 5, cut - 1, B, B, (-11.6, 15.0, 1.8), (-13.6, 17.4, 1.6), lens=17)
    cam_seg(cut, n, (17.6, 45.6, 2.6), (18.6, 46.8, 2.8), (11.0, 38.4, 1.4), (12.6, 40.0, 1.4), lens=26)


POND_Y = 43.3


def shot_pond(n, cue):
    lighting("day")
    s = cue["sit"]
    sh = character("hood_sh", shadow=True, **{k: v for k, v in MILO.items() if k != "hood"}, wear=MILO,
                   loc=(16.0, POND_Y, PARK_Z), facing=180)
    sit_static(sh, PARK_Z)
    mood(sh, 1, "sad")
    sh["head"].rotation_euler = (R(18), 0, 0)
    me = character("milo", **MILO, faces=MILO_FACES, loc=(11.4, 40.0, PARK_Z), facing=136)
    set_face(me, 1, "m_sad")
    walk(me, 1, s - 14, (11.4, 40.0, PARK_Z), (14.7, POND_Y, PARK_Z), period=16)
    turn(me, s - 14, s - 6, 136, 180)
    sit(me, s - 6, s + 8, PARK_Z, PARK_Z)
    interp("BEZIER")
    key_idx(me["head"], "rotation_euler", 2, s + 8, 0.0)
    key_idx(me["head"], "rotation_euler", 2, s + 18, R(-28))
    cam_seg(1, n, (15.2, 53.0, 3.2), (15.4, 50.6, 2.5), (14.6, POND_Y, 1.0), (15.4, POND_Y, 1.0), lens=26, lens1=28)


def park_kids(n):
    kids = []
    for i, (x, y) in enumerate(((13.6, 54.6), (18.6, 54.2), (20.2, 52.8))):
        k = character(f"pk{i}", **PALS[i], loc=(x, y, PARK_Z), facing=-20 + 25 * i, scale=0.72)
        bounce(k, 1 + i * 5, n, period=14 + i * 2, h=0.4)
        kids.append(k)
    ball = obj("ball", "sphere", (16.2, 53.8, 0.4), (0.6, 0.6, 0.6), m=mat("ballm", (0.95, 0.3, 0.3)))
    interp("BEZIER")
    for f in range(1, n + 1, 16):
        key_idx(ball, "location", 2, f, 0.35)
        key_idx(ball, "location", 2, f + 8, 2.2)
    kid = character("swk", **PALS[3], loc=(0, 0, 0), scale=0.72)
    kid["root"].parent = SWINGS[1]
    kid["root"].location = (0, 0, -3.15 - 0.99 * 0.72 + 0.25)
    for lp in kid["legs"]:
        lp.rotation_euler.x = R(-80)
    for ap in kid["arms"]:
        ap.rotation_euler.x = R(-165)
    swing_motion(SWINGS[1], n, 28, 60)
    return kids


def swing_motion(p, n, amp, period):
    interp("LINEAR")
    for f in range(1, n + 1, 2):
        key_idx(p, "rotation_euler", 0, f, R(amp) * math.sin(2 * math.pi * f / period))


def shot_point(n, cue):
    lighting("day")
    kf, sf = cue["kids"], cue["self"]
    sh = character("hood_sh", shadow=True, **{k: v for k, v in MILO.items() if k != "hood"}, wear=MILO,
                   loc=(16.0, POND_Y, PARK_Z), facing=180)
    sit_static(sh, PARK_Z)
    me = character("milo", **MILO, faces=MILO_FACES, loc=(14.7, POND_Y, PARK_Z), facing=180)
    sit_static(me, PARK_Z)
    set_face(me, 1, "m_sad")
    me["head"].rotation_euler = (0, 0, R(-28))
    park_kids(n)
    arm = sh["arms"][0]                                 # the arm away from Milo
    interp("BEZIER")
    key(arm, "rotation_euler", 1, (-0.35, 0, 0))
    key(arm, "rotation_euler", kf, (-0.35, 0, 0))
    key(arm, "rotation_euler", kf + 8, (-1.78, 0, 0.1))
    key(arm, "rotation_euler", sf - 6, (-1.78, 0, 0.1))
    key(arm, "rotation_euler", sf + 4, (-1.15, 0, 1.3))
    key(sh["head"], "rotation_euler", 1, (R(10), 0, 0))
    key(sh["head"], "rotation_euler", kf + 6, (R(-8), 0, 0))
    key(sh["head"], "rotation_euler", sf, (R(-8), 0, 0))
    key(sh["head"], "rotation_euler", sf + 10, (R(12), 0, R(14)))
    mood(sh, 1, "normal")
    mood(sh, sf + 6, "sad")
    cam_seg(1, sf - 1, (17.9, 37.6, 3.3), (17.5, 38.6, 3.0), (15.8, 50.0, 1.0), (15.9, 50.0, 1.0), lens=28)
    cam_seg(sf, n, (16.5, 48.4, 2.0), (16.3, 47.2, 1.8), (15.9, POND_Y, 1.1), (15.8, POND_Y, 1.1), lens=28, lens1=31)


def shot_deal(n, cue):
    lighting("day")
    sm, sk = cue["smile"], cue["shake"]
    me = character("milo", **MILO, faces=MILO_FACES, loc=(15.0, 43.0, PARK_Z), facing=35)
    sh = character("hood_sh", shadow=True, **{k: v for k, v in MILO.items() if k != "hood"}, wear=MILO,
                   loc=(16.9, 43.0, PARK_Z), facing=-35)
    set_face(me, 1, "m_think")
    set_face(me, sm, "m_happy")
    chin = me["arms"][0]
    interp("BEZIER")
    key(chin, "rotation_euler", 1, (-1.94, 0, 0.94))
    key(chin, "rotation_euler", sm - 2, (-1.94, 0, 0.94))
    key(chin, "rotation_euler", sm + 8, (0, 0, 0))
    for f in range(1, sm - 4, 20):                      # thinking head tilt
        key(me["head"], "rotation_euler", f, (0, R(8), R(6)))
        key(me["head"], "rotation_euler", f + 10, (0, R(-6), R(10)))
    key(me["head"], "rotation_euler", sm, (0, 0, 0))
    mood(sh, 1, "normal")
    mood(sh, sm + 2, "happy")
    for c, arm in ((me, me["arms"][1]), (sh, sh["arms"][0])):
        key(arm, "rotation_euler", sk - 8, (0, 0, 0))
        key(arm, "rotation_euler", sk, (-1.45, 0, 0))
        for k, f in enumerate(range(sk + 4, sk + 40, 6)):
            key(arm, "rotation_euler", f, (-1.45 + (0.16 if k % 2 == 0 else -0.1), 0, 0))
        key(arm, "rotation_euler", sk + 46, (-1.45, 0, 0))
    bounce(sh, sk + 48, n, period=14, h=0.25, arms=False)
    cam_seg(1, sm, (15.5, 35.4, 2.9), (15.8, 36.2, 2.7), (15.3, 43.0, 1.9), (15.8, 43.0, 1.8), lens=28)
    cam_seg(sm, n, (15.8, 36.2, 2.7), (15.95, 37.2, 2.5), (15.8, 43.0, 1.8), (15.95, 43.0, 1.7), lens=28)


def shot_flour(n, cue):
    lighting("day")
    me = character("milo", **MILO, faces=MILO_FACES, hat="baker", loc=(-11.9, 13.5, 0.1), facing=90)
    set_face(me, 1, "m_flour")
    dough = obj("dough", "sphere", (-10.9, 13.5, 1.32), (0.9, 0.7, 0.3), m=mat("dough", (0.98, 0.92, 0.78)))
    rng = random.Random(3)
    interp("BEZIER")
    for f in range(1, n + 1, 6):
        a = rng.uniform(-2.0, -0.7)
        b = rng.uniform(-2.0, -0.7)
        key(me["arms"][0], "rotation_euler", f, (a, rng.uniform(-0.4, 0.4), 0))
        key(me["arms"][1], "rotation_euler", f, (b, rng.uniform(-0.4, 0.4), 0))
        key(dough, "scale", f, Vector((rng.uniform(0.7, 1.3), rng.uniform(0.5, 1.0), rng.uniform(0.18, 0.45))))
        key(me["head"], "rotation_euler", f, (0, rng.uniform(-0.15, 0.15), rng.uniform(-0.1, 0.1)))
    flour = mat("flour", (1, 1, 1), emit=0.4, fog=False)
    puff = mat("puff", (1, 1, 1), emit=0.3, alpha=0.55, fog=False)
    for k in range(6):                                      # flour clouds
        o = obj(f"puff{k}", "sphere", (-10.9 + rng.uniform(-0.4, 0.4), 13.5 + rng.uniform(-1.2, 1.2), 1.6), (0, 0, 0),
                m=puff)
        o.visible_shadow = False
        for f0 in range(1 + k * 5, n, 30):
            key(o, "scale", f0, Vector((0, 0, 0)))
            key(o, "scale", f0 + 8, Vector((0.9, 0.9, 0.9)) * rng.uniform(0.8, 1.4))
            key(o, "scale", f0 + 20, Vector((0, 0, 0)))
            key(o, "location", f0, Vector((-10.9, 13.5 + rng.uniform(-1.0, 1.0), 1.4)))
            key(o, "location", f0 + 20, Vector((-10.6, 13.5 + rng.uniform(-1.6, 1.6), 2.6)))
    interp("LINEAR")
    for k in range(22):                                     # flour bits flying in arcs
        o = obj(f"bit{k}", "cube", (0, 0, 0), (0.1, 0.1, 0.1), m=flour)
        o.visible_shadow = False
        period = rng.randint(16, 26)
        vx, vy, vz = rng.uniform(-0.04, 0.08), rng.uniform(-0.09, 0.09), rng.uniform(0.12, 0.2)
        for f in range(1, n + 1, 2):
            t = (f + k * 3) % period
            key(o, "location", f, Vector((-10.9 + vx * t, 13.5 + vy * t, 1.4 + vz * t - 0.012 * t * t)))
    for k in range(9):                                      # flour on the counter + hat
        obj(f"pile{k}", "cube", (-10.9 + rng.uniform(-0.4, 0.4), 13.5 + rng.uniform(-2.2, 2.2), 1.19),
            (rng.uniform(0.2, 0.5), rng.uniform(0.2, 0.6), 0.03), m=flour)
    cam_seg(1, n, (-7.9, 12.4, 2.5), (-8.2, 14.4, 2.4), (-11.4, 13.5, 2.0), (-11.4, 13.5, 2.0), lens=22)


def shot_swing(n, cue):
    lighting("day")
    p = SWINGS[0]
    sh = character("hood_sh", shadow=True, **{k: v for k, v in MILO.items() if k != "hood"}, loc=(0, 0, 0))
    sh["root"].parent = p
    sh["root"].location = (0, 0, -3.15 - 0.99 + 0.25)
    mood(sh, 1, "happy")
    for ap in sh["arms"]:
        ap.rotation_euler.x = R(-168)
    interp("LINEAR")
    period = 64
    for f in range(1, n + 1, 2):
        ph = math.sin(2 * math.pi * f / period)
        key_idx(p, "rotation_euler", 0, f, R(36) * ph)
        for lp in sh["legs"]:                                # kick on the way forward
            key_idx(lp, "rotation_euler", 0, f, R(-80) + R(25) * ph)
    swing_motion(SWINGS[1], n, 6, 80)
    cam_seg(1, n, (16.9, 49.4, 2.4), (16.4, 50.2, 2.3), (15.1, 56.4, 1.9), (15.0, 56.4, 1.9), lens=30)


def shot_home(n, cue):
    lighting("sunset")
    six = cue["six"]
    x = -1.6
    me = character("milo", **MILO, faces=MILO_FACES, loc=(x, 52.0, 0.1), cast=False)
    set_face(me, 1, "m_happy")
    sh = character("milo_sh", shadow=True, **MILO, loc=(x + 1.3, 52.0, 0.1))
    mood(sh, 1, "happy")
    stop = six - 6
    walk(me, 1, stop, (x, 52.0, 0.1), (x, 45.4, 0.1), period=16, start_phase=0)
    walk(sh, 1, stop, (x + 1.3, 52.0, 0.1), (x + 1.3, 45.4, 0.1), period=16, start_phase=0)
    interp("BEZIER")
    key(sh["root"], "location", stop + 1, Vector((x + 1.3, 45.4, 0.1)))
    key(sh["root"], "rotation_euler", stop + 1, (0, 0, 0))
    key(sh["root"], "location", six + 8, Vector((x, 45.5, 0.06)))
    key(sh["root"], "rotation_euler", six + 8, (R(-90), 0, 0))
    key(me["head"], "rotation_euler", six, (R(20), 0, 0))
    key(me["head"], "rotation_euler", six + 14, (R(20), 0, 0))
    key(me["head"], "rotation_euler", six + 26, (0, 0, 0))
    wave(me, six + 26, n, side=1)
    set_clock(5, 56, 1)
    set_clock(6, 0, six)                                   # minute hand reaches 12 exactly at "sunset"
    cam_seg(1, n, (-1.0, 37.0, 1.3), (-1.1, 38.6, 1.4), (-0.5, 50, 3.6), (-0.6, 50, 3.5), lens=24)


def shot_finale(n, cue):
    lighting("sunset")
    pk, wk = cue["peek"], cue["wink"]
    me = character("milo", **MILO, faces=MILO_FACES, loc=(-0.6, 30.5, 0.1), cast=False)
    set_face(me, 1, "m_happy")
    wave(me, 6, n, side=-1, period=16)
    sh = character("milo_sh", shadow=True, **MILO, loc=(-0.6, 30.6, 0.06))
    sh["root"].rotation_euler = (R(-90), 0, 0)
    interp("BEZIER")
    key(sh["head"], "rotation_euler", 1, (0, 0, 0))
    key(sh["head"], "rotation_euler", wk - 10, (0, 0, 0))
    key(sh["head"], "rotation_euler", wk, (R(70), 0, 0))
    mood(sh, wk + 6, "wink", 3)
    spots = [(-5.2, 26, 0.2), (5.0, 24, 0.2), (-2.6, 36.5, 0.1), (2.8, 33.5, 0.1), (-5.4, 41, 0.2), (5.2, 38.5, 0.2),
             (2.2, 22.5, 0.1), (-3.0, 20.5, 0.1), (1.0, 40.0, 0.1)]
    for i, (x, y, z) in enumerate(spots):
        face_milo = math.degrees(math.atan2(-0.6 - x, -(30.5 - y)))
        s = character(f"peek{i}", shadow=True, hair=PALS[i % 6]["hair"], loc=(x, y, z - 3.6),
                      facing=face_milo if i % 3 else 0.0)
        f0 = pk + i * 3
        key_idx(s["root"], "location", 2, 1, z - 3.6)
        key_idx(s["root"], "location", 2, f0, z - 3.6)
        key_idx(s["root"], "location", 2, f0 + 8, z - 1.62)
        key_idx(s["root"], "location", 2, f0 + 11, z - 1.72)
        mood(s, f0 + 14, "happy" if i % 2 else "normal")
    end = max(pk + 40, n - 66)
    cam_seg(1, end, (-0.6, 21.5, 3.2), (0.0, -8.0, 22.0), (-0.6, 30.5, 1.2), (0.0, 32.0, 1.5), lens=26, lens1=24)
    cam_seg(end + 1, n, (0.0, -8.0, 22.0), (0.0, -8.6, 22.2), (0.0, 32.0, 1.5), (0.0, 32.0, 1.5), lens=24)


SHOTS = dict(street=shot_street, birthday=shot_birthday, bakery=shot_bakery, crossing_dog=shot_crossing_dog,
             bank=shot_bank, sunset=shot_sunset, night=shot_night, phone=shot_phone, run=shot_run, window=shot_window,
             chase=shot_chase, pond=shot_pond, point=shot_point, deal=shot_deal, flour=shot_flour, swing=shot_swing,
             home=shot_home, finale=shot_finale)


# ======================================================================  main
def clear_shot():
    for o in list(COLL["SHOT"].objects):
        bpy.data.objects.remove(o, do_unlink=True)
    for o in [BK_DOOR, CLOCK["min"], CLOCK["hr"], *SWINGS]:
        o.animation_data_clear()
        o.rotation_euler = (0, 0, 0)
    cam_reset()


def setup():
    global FOG, SUN, CAM, TGT
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    for name in ("TOWN", "SHOT"):
        c = bpy.data.collections.new(name)
        sc.collection.children.link(c)
        COLL[name] = c
    FOG = fog_group()
    build_meshes()
    w = bpy.data.worlds.new("World")
    sc.world = w
    try:
        w.use_nodes = True
    except Exception:  # noqa: BLE001
        pass
    sd = bpy.data.lights.new("sun", "SUN")
    sd.angle = R(1.2)                                     # crisp shadows = clean at low sample counts
    SUN = bpy.data.objects.new("sun", sd)
    sc.collection.objects.link(SUN)
    cd = bpy.data.cameras.new("cam")
    cd.sensor_fit = "VERTICAL"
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
    ee = sc.eevee
    ee.taa_render_samples = PLAN.get("samples", 3)
    ee.use_shadows = True
    ee.shadow_ray_count, ee.shadow_step_count = 1, 4
    try:
        ee.shadow_resolution_scale = 0.75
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
    for s in PLAN["scenes"]:
        if only and s["id"] not in only:
            continue
        split = len(s["shots"]) > 1
        for j, shot in enumerate(s["shots"]):
            clear_shot()
            n = s["frames"]
            SHOTS[shot](n, s["cues"])
            sc.render.resolution_x, sc.render.resolution_y = W, (H // 2 if split else H)
            tag = f"s{s['id']:02d}" + ("ab"[j] if split else "")
            if test:
                sc.frame_set(s.get("preview_frame", int(n * 0.6)))
                sc.render.filepath = os.path.join(PLAN["test_dir"], f"{tag}_{shot}.png")
                bpy.ops.render.render(write_still=True)
            else:
                out = os.path.join(PLAN["frames_dir"], tag)
                os.makedirs(out, exist_ok=True)
                sc.frame_start, sc.frame_end = 1, n
                sc.render.filepath = os.path.join(out, "f_")
                sc.render.use_overwrite = False
                bpy.ops.render.render(animation=True)
        print(f"SCENE_DONE {s['id']}", flush=True)


PLAN = {}
if __name__ == "__main__":
    main()
