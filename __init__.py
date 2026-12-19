"""Pollinations AI - Blender 4.2+ extension.

Generate textures, reference images and world backgrounds with Pollinations
models from the 3D Viewport sidebar (N panel).
"""

import json
import os
import queue
import random
import tempfile
import threading
import time
import webbrowser

import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty, StringProperty
from mathutils import Matrix, Vector

from . import api

# ---------------------------------------------------------------------------
# Model cache and shared background-job state
# ---------------------------------------------------------------------------

_MODEL_CACHE = []
_QUEUE = queue.Queue()
_ACTIVE_JOBS = 0
_TIMER_ON = False
_AUTH_CANCEL = {"flag": False}

TARGET_ITEMS = [
    (
        "TEXTURE",
        "Texture on Active Object",
        "Set the image as Base Color texture of the active mesh material",
    ),
    (
        "REFERENCE",
        "Reference Image",
        "Add the image as an Image Empty near the active camera",
    ),
    (
        "WORLD",
        "World Background",
        "Create a new world with the image as equirectangular background",
    ),
]


def _cache_path():
    try:
        folder = bpy.utils.user_resource(
            "CONFIG", path="pollinations_for_blender", create=True
        )
    except Exception:
        return None
    if not folder:
        return None
    return os.path.join(folder, "models.json")


def _load_cached_models():
    global _MODEL_CACHE
    path = _cache_path()
    if not path or not os.path.isfile(path):
        return
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return
    if isinstance(data, list):
        models = [m for m in data if isinstance(m, dict) and m.get("id")]
        if models:
            _MODEL_CACHE = models


def _save_cached_models(models):
    path = _cache_path()
    if not path:
        return
    try:
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(models, handle)
    except OSError:
        pass


def _model_enum_items(self, context):
    models = list(_MODEL_CACHE)
    ids = {m.get("id") for m in models}
    if not models:
        models = [
            {"id": mid, "title": mid, "paid_only": False, "health": "unknown"}
            for mid in api.FALLBACK_IMAGE_MODELS
        ]
        ids = set(api.FALLBACK_IMAGE_MODELS)
    if api.DEFAULT_MODEL not in ids:
        models.insert(
            0,
            {
                "id": api.DEFAULT_MODEL,
                "title": "FLUX.1 [schnell]",
                "paid_only": False,
                "health": "unknown",
            },
        )
    items = []
    seen = set()
    for model in models:
        mid = model.get("id")
        if not mid or mid in seen:
            continue
        seen.add(mid)
        label = model.get("title") or mid
        if model.get("paid_only"):
            label += " (paid)"
        desc = mid
        if model.get("paid_only"):
            desc += " | paid credit only"
        else:
            desc += " | works with quest credit"
        items.append((mid, label, desc))
    return items


# ---------------------------------------------------------------------------
# Threading helpers
# ---------------------------------------------------------------------------


def _schedule_timer():
    global _TIMER_ON
    if _TIMER_ON:
        return
    _TIMER_ON = True
    try:
        bpy.app.timers.register(_poll_queue, first_interval=0.2, persistent=True)
    except Exception as exc:
        _TIMER_ON = False
        print("Pollinations: could not start timer:", exc)


def _job_started():
    global _ACTIVE_JOBS
    _ACTIVE_JOBS += 1
    _schedule_timer()


def _job_done():
    global _ACTIVE_JOBS
    _ACTIVE_JOBS = max(0, _ACTIVE_JOBS - 1)


def _get_prefs(context):
    addon = context.preferences.addons.get(__package__)
    return addon.preferences if addon else None


def _get_api_key(context):
    prefs = _get_prefs(context)
    key = (prefs.api_key if prefs else "").strip()
    return key or os.environ.get("POLLINATIONS_API_KEY", "").strip()


def _image_worker(prompt, model, width, height, seed, api_key, target, object_name):
    try:
        data, content_type = api.fetch_image(
            prompt, model, width, height, seed, api_key
        )
        ext = api.image_extension(data, content_type)
        folder = os.path.join(tempfile.gettempdir(), "pollinations_for_blender")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(
            folder, "pollinations_{}_{}.{}".format(int(time.time()), seed, ext)
        )
        with open(path, "wb") as handle:
            handle.write(data)
        _QUEUE.put(
            (
                "image_done",
                {
                    "path": path,
                    "prompt": prompt,
                    "model": model,
                    "seed": seed,
                    "target": target,
                    "object_name": object_name,
                },
            )
        )
    except Exception as exc:
        _QUEUE.put(("image_error", str(exc)))


def _models_worker(api_key):
    try:
        _QUEUE.put(("models_done", api.fetch_image_models(api_key)))
    except Exception as exc:
        _QUEUE.put(("models_error", str(exc)))


def _sign_in_worker(client_id):
    try:
        data = api.device_start(client_id)
    except Exception as exc:
        _QUEUE.put(("auth_error", str(exc)))
        return
    _QUEUE.put(("auth_code", data))
    device_code = data.get("device_code", "")
    try:
        interval = max(1, int(data.get("interval") or 5))
    except (TypeError, ValueError):
        interval = 5
    try:
        expires_in = int(data.get("expires_in") or 600)
    except (TypeError, ValueError):
        expires_in = 600
    deadline = time.time() + max(30, expires_in)
    while time.time() < deadline:
        for _ in range(interval * 5):
            if _AUTH_CANCEL["flag"]:
                _QUEUE.put(("auth_cancelled", None))
                return
            time.sleep(0.2)
        if _AUTH_CANCEL["flag"]:
            _QUEUE.put(("auth_cancelled", None))
            return
        try:
            result = api.device_poll(device_code)
        except Exception as exc:
            _QUEUE.put(("auth_error", str(exc)))
            return
        token = result.get("access_token")
        if token:
            username = None
            try:
                username = api.fetch_username(token)
            except Exception:
                pass
            _QUEUE.put(("auth_done", {"token": token, "username": username}))
            return
        error = result.get("error")
        if error and error != "authorization_pending":
            _QUEUE.put(("auth_error", "Sign-in failed: " + str(error)))
            return
    _QUEUE.put(("auth_error", "Sign-in expired. Press Sign in again."))


def _redraw_ui():
    try:
        wm = bpy.context.window_manager
        for window in wm.windows:
            for area in window.screen.areas:
                area.tag_redraw()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Apply generated image to the scene (main thread only)
# ---------------------------------------------------------------------------


def _apply_texture(img, object_name):
    obj = bpy.data.objects.get(object_name)
    if obj is None or obj.type != "MESH":
        return "Image '{}' generated, but the target object is gone".format(img.name)
    mat = obj.active_material
    if mat is None:
        mat = bpy.data.materials.new("Pollinations Material")
        mat.use_nodes = True
        if obj.data.materials:
            obj.data.materials[0] = mat
        else:
            obj.data.materials.append(mat)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    bsdf = next((n for n in nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        bsdf = nodes.new("ShaderNodeBsdfPrincipled")
        output = next((n for n in nodes if n.type == "OUTPUT_MATERIAL"), None)
        if output is None:
            output = nodes.new("ShaderNodeOutputMaterial")
        links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = img
    tex.label = "Pollinations"
    tex.location = (bsdf.location.x - 320.0, bsdf.location.y)
    links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    return "Texture applied to '{}' ({})".format(obj.name, mat.name)


def _apply_reference(img, scene):
    collection = bpy.context.collection or scene.collection
    empty = bpy.data.objects.new("Pollinations Reference", None)
    empty.empty_display_type = "IMAGE"
    empty.data = img
    empty.empty_display_size = 4.0
    empty.empty_image_offset = (0.5, 0.5)
    camera = scene.camera
    if camera is not None:
        empty.matrix_world = camera.matrix_world @ Matrix.Translation(
            (0.0, 0.0, -5.0)
        )
    else:
        empty.location = scene.cursor.location + Vector((0.0, 0.0, 2.0))
    collection.objects.link(empty)
    try:
        for other in bpy.context.selected_objects:
            other.select_set(False)
        empty.select_set(True)
        bpy.context.view_layer.objects.active = empty
    except Exception:
        pass
    return "Reference image added as '{}'".format(empty.name)


def _apply_world(img, scene):
    world = bpy.data.worlds.new("Pollinations World")
    if world.node_tree is None:
        world.use_nodes = True
    nodes = world.node_tree.nodes
    links = world.node_tree.links
    background = next((n for n in nodes if n.type == "BACKGROUND"), None)
    if background is None:
        background = nodes.new("ShaderNodeBackground")
        output = next((n for n in nodes if n.type == "OUTPUT_WORLD"), None)
        if output is None:
            output = nodes.new("ShaderNodeOutputWorld")
        links.new(background.outputs["Background"], output.inputs["Surface"])
    env = nodes.new("ShaderNodeTexEnvironment")
    env.image = img
    env.projection = "EQUIRECTANGULAR"
    env.location = (background.location.x - 300.0, background.location.y)
    links.new(env.outputs["Color"], background.inputs["Color"])
    scene.world = world
    return "World '{}' set as background".format(world.name)


# ---------------------------------------------------------------------------
# Event handling (main thread timer)
# ---------------------------------------------------------------------------


def _start_models_refresh(scene, api_key):
    if scene.pollinations_models_busy:
        return
    scene.pollinations_models_busy = True
    scene.pollinations_status = "Loading models from gen.pollinations.ai/models ..."
    _job_started()
    threading.Thread(target=_models_worker, args=(api_key,), daemon=True).start()


def _handle_image_done(scene, event):
    path = event["path"]
    img = None
    packed = False
    try:
        img = bpy.data.images.load(path, check_existing=False)
        img.name = "Pollinations " + event["prompt"][:40].strip()
    except Exception as exc:
        try:
            os.remove(path)
        except OSError:
            pass
        scene.pollinations_busy = False
        scene.pollinations_status = "Could not load the generated image: " + str(exc)
        _job_done()
        return
    try:
        img.pack()
        packed = True
    except Exception as exc:
        # Keep the temporary file when packing fails, so the image is not lost.
        print("Pollinations: could not pack image:", exc)
    if packed:
        try:
            os.remove(path)
        except OSError:
            pass
    try:
        if event["target"] == "TEXTURE":
            message = _apply_texture(img, event["object_name"])
        elif event["target"] == "REFERENCE":
            message = _apply_reference(img, scene)
        else:
            message = _apply_world(img, scene)
    except Exception as exc:
        message = "Image generated, but applying it failed: " + str(exc)
    scene.pollinations_busy = False
    scene.pollinations_status = "{} (seed {})".format(message, event["seed"])
    _job_done()


def _handle_models_done(scene, models):
    global _MODEL_CACHE
    try:
        current = scene.pollinations_model
    except Exception:
        current = api.DEFAULT_MODEL
    _MODEL_CACHE = models
    _save_cached_models(models)
    valid = [m["id"] for m in models]
    if current in valid:
        scene.pollinations_model = current
    elif api.DEFAULT_MODEL in valid:
        scene.pollinations_model = api.DEFAULT_MODEL
    else:
        scene.pollinations_model = valid[0]
    scene.pollinations_models_busy = False
    scene.pollinations_status = "Loaded {} image models".format(len(models))
    _redraw_ui()
    _job_done()


def _handle_auth_code(scene, data):
    code = data.get("user_code") or ""
    url = data.get("verification_uri_complete") or data.get("verification_uri") or ""
    scene.pollinations_user_code = code
    scene.pollinations_verify_url = url
    scene.pollinations_auth_status = "Approve sign-in in your browser"
    if url:
        try:
            webbrowser.open(url)
        except Exception:
            pass


def _handle_auth_done(scene, event):
    prefs = _get_prefs(bpy.context)
    token = event.get("token") or ""
    if prefs is not None and token:
        prefs.api_key = token
    username = event.get("username")
    if username:
        scene.pollinations_auth_status = "Signed in as {}".format(username)
    else:
        scene.pollinations_auth_status = "Signed in"
    scene.pollinations_user_code = ""
    scene.pollinations_verify_url = ""
    scene.pollinations_auth_busy = False
    _job_done()
    if token:
        _start_models_refresh(scene, token)


def _handle_event(event):
    kind = event[0]
    payload = event[1]
    scene = getattr(bpy.context, "scene", None)
    if scene is None:
        if kind in (
            "image_done",
            "image_error",
            "models_done",
            "models_error",
            "auth_done",
            "auth_error",
            "auth_cancelled",
        ):
            _job_done()
        return
    if kind == "image_done":
        _handle_image_done(scene, payload)
    elif kind == "image_error":
        scene.pollinations_busy = False
        scene.pollinations_status = str(payload)
        _job_done()
    elif kind == "models_done":
        _handle_models_done(scene, payload)
    elif kind == "models_error":
        scene.pollinations_models_busy = False
        scene.pollinations_status = str(payload)
        _job_done()
    elif kind == "auth_code":
        _handle_auth_code(scene, payload)
    elif kind == "auth_done":
        _handle_auth_done(scene, payload)
    elif kind == "auth_error":
        scene.pollinations_auth_busy = False
        scene.pollinations_user_code = ""
        scene.pollinations_auth_status = str(payload)
        _job_done()
    elif kind == "auth_cancelled":
        scene.pollinations_auth_busy = False
        scene.pollinations_user_code = ""
        scene.pollinations_auth_status = "Sign-in cancelled"
        _job_done()


def _poll_queue():
    global _TIMER_ON
    while True:
        try:
            event = _QUEUE.get_nowait()
        except queue.Empty:
            break
        try:
            _handle_event(event)
        except Exception as exc:
            print("Pollinations: error while handling result:", exc)
    if _ACTIVE_JOBS > 0 or not _QUEUE.empty():
        return 0.2
    _TIMER_ON = False
    return None


# ---------------------------------------------------------------------------
# Preferences and operators
# ---------------------------------------------------------------------------


class POLLINATIONS_Preferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    api_key: StringProperty(
        name="API Key",
        description=(
            "Pollinations secret key (sk_...). Use Sign in, or paste a key "
            "from enter.pollinations.ai/keys. Stored in Blender preferences only"
        ),
        subtype="PASSWORD",
        default="",
    )
    client_id: StringProperty(
        name="App Key (optional)",
        description=(
            "Optional publishable key (pk_...) to show the app name on the "
            "consent screen and earn developer credit"
        ),
        default="",
    )


class POLLINATIONS_OT_generate_image(bpy.types.Operator):
    bl_idname = "pollinations.generate_image"
    bl_label = "Generate"
    bl_description = "Generate an image with Pollinations and put it in the scene"
    bl_options = {"REGISTER"}

    def execute(self, context):
        scene = context.scene
        if scene.pollinations_busy:
            self.report({"WARNING"}, "A generation is already running")
            return {"CANCELLED"}
        prompt = scene.pollinations_prompt.strip()
        if not prompt:
            self.report({"ERROR"}, "Enter a prompt first")
            scene.pollinations_status = "Enter a prompt first."
            return {"CANCELLED"}
        api_key = _get_api_key(context)
        if not api_key:
            self.report({"ERROR"}, "Sign in or paste an API key first")
            scene.pollinations_status = (
                "No API key. Sign in, or paste a key from enter.pollinations.ai/keys."
            )
            return {"CANCELLED"}
        target = scene.pollinations_target
        object_name = ""
        if target == "TEXTURE":
            obj = context.view_layer.objects.active
            if obj is None or obj.type != "MESH":
                self.report({"ERROR"}, "Select a mesh object for the texture")
                scene.pollinations_status = (
                    "Select a mesh object, or choose another target."
                )
                return {"CANCELLED"}
            object_name = obj.name
        width = int(scene.pollinations_width)
        height = int(scene.pollinations_height)
        seed = int(scene.pollinations_seed)
        used_seed = seed if seed >= 0 else random.randint(0, 2147483647)
        model = scene.pollinations_model
        scene.pollinations_busy = True
        scene.pollinations_status = "Generating with {} ...".format(model)
        _job_started()
        threading.Thread(
            target=_image_worker,
            args=(
                prompt,
                model,
                width,
                height,
                used_seed,
                api_key,
                target,
                object_name,
            ),
            daemon=True,
        ).start()
        return {"FINISHED"}


class POLLINATIONS_OT_refresh_models(bpy.types.Operator):
    bl_idname = "pollinations.refresh_models"
    bl_label = "Refresh Model List"
    bl_description = "Load the image model list from gen.pollinations.ai/models"
    bl_options = {"REGISTER"}

    def execute(self, context):
        scene = context.scene
        if scene.pollinations_models_busy:
            return {"CANCELLED"}
        _start_models_refresh(scene, _get_api_key(context))
        return {"FINISHED"}


class POLLINATIONS_OT_sign_in(bpy.types.Operator):
    bl_idname = "pollinations.sign_in"
    bl_label = "Sign in with Pollinations"
    bl_description = (
        "Sign in with your Pollinations account in the browser. "
        "Requests use your own balance"
    )
    bl_options = {"REGISTER"}

    def execute(self, context):
        scene = context.scene
        if scene.pollinations_auth_busy:
            return {"CANCELLED"}
        prefs = _get_prefs(context)
        client_id = prefs.client_id.strip() if prefs else ""
        _AUTH_CANCEL["flag"] = False
        scene.pollinations_auth_busy = True
        scene.pollinations_user_code = ""
        scene.pollinations_verify_url = ""
        scene.pollinations_auth_status = "Starting sign-in ..."
        _job_started()
        threading.Thread(
            target=_sign_in_worker, args=(client_id,), daemon=True
        ).start()
        return {"FINISHED"}


class POLLINATIONS_OT_cancel_sign_in(bpy.types.Operator):
    bl_idname = "pollinations.cancel_sign_in"
    bl_label = "Cancel Sign-in"
    bl_description = "Stop waiting for browser approval"
    bl_options = {"REGISTER"}

    def execute(self, context):
        _AUTH_CANCEL["flag"] = True
        context.scene.pollinations_auth_status = "Cancelling ..."
        return {"FINISHED"}


class POLLINATIONS_OT_open_sign_in_page(bpy.types.Operator):
    bl_idname = "pollinations.open_sign_in_page"
    bl_label = "Open Sign-in Page"
    bl_description = "Open the Pollinations device approval page in your browser"
    bl_options = {"REGISTER"}

    def execute(self, context):
        url = context.scene.pollinations_verify_url
        webbrowser.open(url or "https://enter.pollinations.ai/device")
        return {"FINISHED"}


class POLLINATIONS_OT_open_keys(bpy.types.Operator):
    bl_idname = "pollinations.open_keys"
    bl_label = "Keys and Balance"
    bl_description = "Open enter.pollinations.ai/keys to manage keys and balance"
    bl_options = {"REGISTER"}

    def execute(self, context):
        webbrowser.open("https://enter.pollinations.ai/keys")
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# UI panel
# ---------------------------------------------------------------------------


def _wrap_label(layout, text, icon="NONE", width=42, max_lines=5):
    words = str(text).split()
    lines = []
    current = ""
    for word in words:
        if current and len(current) + 1 + len(word) > width:
            lines.append(current)
            current = word
        else:
            current = (current + " " + word).strip()
    if current:
        lines.append(current)
    if not lines:
        lines = [""]
    for index, line in enumerate(lines[:max_lines]):
        if index == 0 and icon != "NONE":
            layout.label(text=line, icon=icon)
        else:
            layout.label(text=line)


class POLLINATIONS_PT_main(bpy.types.Panel):
    bl_label = "Pollinations"
    bl_idname = "POLLINATIONS_PT_main"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Pollinations"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        prefs = _get_prefs(context)

        box = layout.box()
        box.label(text="Account", icon="USER")
        if prefs is not None:
            box.prop(prefs, "api_key", text="Key")
        row = box.row(align=True)
        if scene.pollinations_auth_busy:
            row.operator(
                "pollinations.cancel_sign_in", text="Cancel Sign-in", icon="CANCEL"
            )
        else:
            row.operator(
                "pollinations.sign_in",
                text="Sign in with Pollinations",
                icon="LINKED",
            )
        row.operator("pollinations.open_keys", text="Keys / Balance", icon="WORLD")
        if scene.pollinations_auth_busy and scene.pollinations_user_code:
            box.label(text="Code: " + scene.pollinations_user_code)
            box.operator(
                "pollinations.open_sign_in_page",
                text="Open Sign-in Page",
                icon="LINKED",
            )
        if scene.pollinations_auth_status:
            _wrap_label(box, scene.pollinations_auth_status, width=42)

        box = layout.box()
        box.label(text="Generate", icon="TEXTURE")
        box.prop(scene, "pollinations_prompt", text="")
        row = box.row(align=True)
        row.prop(scene, "pollinations_model", text="Model")
        row.operator("pollinations.refresh_models", text="", icon="FILE_REFRESH")
        row = box.row(align=True)
        row.prop(scene, "pollinations_width", text="W")
        row.prop(scene, "pollinations_height", text="H")
        box.prop(scene, "pollinations_seed", text="Seed (-1 = random)")
        box.label(text="Use as:")
        box.prop(scene, "pollinations_target", text="")
        row = box.row()
        row.scale_y = 1.4
        row.enabled = not scene.pollinations_busy
        row.operator("pollinations.generate_image", text="Generate", icon="PLAY")

        if scene.pollinations_status:
            box = layout.box()
            busy = (
                scene.pollinations_busy
                or scene.pollinations_auth_busy
                or scene.pollinations_models_busy
            )
            _wrap_label(
                box,
                scene.pollinations_status,
                icon="TIME" if busy else "INFO",
                width=42,
            )


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

CLASSES = (
    POLLINATIONS_Preferences,
    POLLINATIONS_OT_generate_image,
    POLLINATIONS_OT_refresh_models,
    POLLINATIONS_OT_sign_in,
    POLLINATIONS_OT_cancel_sign_in,
    POLLINATIONS_OT_open_sign_in_page,
    POLLINATIONS_OT_open_keys,
    POLLINATIONS_PT_main,
)

SCENE_PROPS = (
    "pollinations_prompt",
    "pollinations_model",
    "pollinations_width",
    "pollinations_height",
    "pollinations_seed",
    "pollinations_target",
    "pollinations_status",
    "pollinations_busy",
    "pollinations_models_busy",
    "pollinations_auth_status",
    "pollinations_auth_busy",
    "pollinations_user_code",
    "pollinations_verify_url",
)


def register():
    _load_cached_models()
    for cls in CLASSES:
        bpy.utils.register_class(cls)

    bpy.types.Scene.pollinations_prompt = StringProperty(
        name="Prompt",
        description="Describe the image to generate",
        default="seamless stylized bark texture, top-down view, even soft lighting",
        maxlen=2000,
    )
    bpy.types.Scene.pollinations_model = EnumProperty(
        name="Model",
        description="Image model from gen.pollinations.ai/models",
        items=_model_enum_items,
    )
    bpy.types.Scene.pollinations_width = IntProperty(
        name="Width",
        description="Image width in pixels",
        default=1024,
        min=64,
        max=2048,
        soft_max=2048,
        step=64,
    )
    bpy.types.Scene.pollinations_height = IntProperty(
        name="Height",
        description="Image height in pixels",
        default=1024,
        min=64,
        max=2048,
        soft_max=2048,
        step=64,
    )
    bpy.types.Scene.pollinations_seed = IntProperty(
        name="Seed",
        description=(
            "Use -1 for a random seed. Reuse the seed from the status to "
            "repeat a result"
        ),
        default=-1,
        min=-1,
        max=2147483647,
    )
    bpy.types.Scene.pollinations_target = EnumProperty(
        name="Use As",
        description="Where to put the generated image",
        items=TARGET_ITEMS,
        default="TEXTURE",
    )
    bpy.types.Scene.pollinations_status = StringProperty(
        name="Status",
        description="Last Pollinations result or error",
        default="Ready. Sign in, write a prompt, and press Generate.",
    )
    bpy.types.Scene.pollinations_busy = BoolProperty(
        name="Generating",
        description="An image request is running in the background",
        default=False,
        options={"SKIP_SAVE"},
    )
    bpy.types.Scene.pollinations_models_busy = BoolProperty(
        name="Loading Models",
        description="The model list is loading",
        default=False,
        options={"SKIP_SAVE"},
    )
    bpy.types.Scene.pollinations_auth_status = StringProperty(
        name="Account Status",
        description="Sign-in status",
        default="",
        options={"SKIP_SAVE"},
    )
    bpy.types.Scene.pollinations_auth_busy = BoolProperty(
        name="Signing In",
        description="Waiting for browser approval",
        default=False,
        options={"SKIP_SAVE"},
    )
    bpy.types.Scene.pollinations_user_code = StringProperty(
        name="User Code",
        description="Code to enter on the Pollinations sign-in page",
        default="",
        options={"SKIP_SAVE"},
    )
    bpy.types.Scene.pollinations_verify_url = StringProperty(
        name="Sign-in URL",
        description="Browser URL to approve the sign-in",
        default="",
        options={"SKIP_SAVE"},
    )


def unregister():
    global _TIMER_ON
    _AUTH_CANCEL["flag"] = True
    if bpy.app.timers.is_registered(_poll_queue):
        try:
            bpy.app.timers.unregister(_poll_queue)
        except Exception:
            pass
    _TIMER_ON = False
    for name in SCENE_PROPS:
        if hasattr(bpy.types.Scene, name):
            delattr(bpy.types.Scene, name)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
