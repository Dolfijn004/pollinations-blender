"""Tests for the extension id and temp-file cleanup around img.pack().

These tests run with plain Python: bpy and mathutils are stubbed before the
extension package is imported, so no Blender install is needed.
"""

import importlib.util
import os
import sys
import tempfile
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

EXPECTED_ID = "pollinations_for_blender"
OLD_ID = "pollinations_blender"


class _Base:
    pass


def _install_bpy_stubs():
    if "bpy" in sys.modules:
        return
    props = types.ModuleType("bpy.props")
    for name in ("BoolProperty", "EnumProperty", "IntProperty", "StringProperty"):
        setattr(props, name, lambda *args, **kwargs: None)
    sys.modules["bpy.props"] = props

    bpy = types.ModuleType("bpy")
    bpy.__path__ = []
    bpy.props = props
    bpy.types = types.SimpleNamespace(
        AddonPreferences=_Base, Operator=_Base, Panel=_Base, Scene=_Base
    )
    bpy.utils = types.SimpleNamespace(user_resource=lambda *args, **kwargs: None)
    bpy.app = types.SimpleNamespace(
        timers=types.SimpleNamespace(
            register=lambda *args, **kwargs: None,
            unregister=lambda *args, **kwargs: None,
            is_registered=lambda *args, **kwargs: False,
        )
    )
    bpy.data = types.SimpleNamespace()
    bpy.context = types.SimpleNamespace()
    sys.modules["bpy"] = bpy

    mathutils = types.ModuleType("mathutils")
    mathutils.Matrix = object
    mathutils.Vector = object
    sys.modules["mathutils"] = mathutils


def _load_extension():
    _install_bpy_stubs()
    name = "pollinations_test_package"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(
        name,
        os.path.join(ROOT, "__init__.py"),
        submodule_search_locations=[ROOT],
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class _FakeImage:
    def __init__(self, fail_pack):
        self.fail_pack = fail_pack
        self.name = ""

    def pack(self):
        if self.fail_pack:
            raise RuntimeError("pack failed")


class PackCleanupTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ext = _load_extension()

    def _run(self, fail_pack):
        handle, path = tempfile.mkstemp(suffix=".png")
        os.close(handle)
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        image = _FakeImage(fail_pack)
        self.ext.bpy.data = types.SimpleNamespace(
            images=types.SimpleNamespace(
                load=lambda p, check_existing=False: image
            )
        )
        self.ext._apply_world = lambda img, scene: "World set"
        scene = types.SimpleNamespace(
            pollinations_busy=True, pollinations_status=""
        )
        event = {
            "path": path,
            "prompt": "test prompt",
            "model": "test/model",
            "seed": 1,
            "target": "WORLD",
            "object_name": "",
        }
        self.ext._handle_image_done(scene, event)
        return path, scene

    def test_temp_file_removed_after_pack_succeeds(self):
        path, scene = self._run(fail_pack=False)
        self.assertFalse(os.path.exists(path))
        self.assertFalse(scene.pollinations_busy)
        self.assertIn("World set", scene.pollinations_status)

    def test_temp_file_kept_when_pack_fails(self):
        path, scene = self._run(fail_pack=True)
        self.assertTrue(os.path.exists(path))
        self.assertFalse(scene.pollinations_busy)


class ExtensionIdTest(unittest.TestCase):
    def test_manifest_uses_new_id(self):
        with open(os.path.join(ROOT, "blender_manifest.toml"), encoding="utf-8") as handle:
            manifest = handle.read()
        self.assertIn('id = "{}"'.format(EXPECTED_ID), manifest)

    def test_no_old_id_in_shipped_files(self):
        for name in ("blender_manifest.toml", "__init__.py", "api.py", "README.md"):
            with open(os.path.join(ROOT, name), encoding="utf-8") as handle:
                text = handle.read()
            self.assertNotIn(OLD_ID, text, name)


if __name__ == "__main__":
    unittest.main()
