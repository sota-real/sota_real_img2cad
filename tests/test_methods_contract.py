from __future__ import annotations

import re

from sota_real_img2cad.base import MethodSpec
from sota_real_img2cad.paths import METHOD_NAME_PATTERN
from sota_real_img2cad.registry import list_methods, load_adapter


def test_method_directories_follow_contract():
    methods = list_methods()
    names = {m.name for m in methods}
    assert names == {"jpg_dwg", "local_clean", "unlimited_svg", "vtracer", "vfig"}
    pattern = re.compile(METHOD_NAME_PATTERN)
    for info in methods:
        assert pattern.match(info.name)
        assert (info.path / "method.json").is_file()
        assert (info.path / info.adapter).is_file()
        assert (info.path / "README.md").is_file()
        assert info.status in ("leaderboard", "candidate", "appendix")
    status = {m.name: m.status for m in methods}
    assert status["vfig"] == "appendix"
    assert all(status[n] == "leaderboard" for n in ("jpg_dwg", "local_clean", "unlimited_svg", "vtracer"))


def test_leaderboard_methods_have_archived_metrics():
    for info in list_methods():
        if info.status == "leaderboard":
            assert (info.path / "results" / "metrics.json").is_file()


def test_adapters_expose_name_and_method():
    for info in list_methods():
        module = load_adapter(info.name)
        assert module.NAME == info.name
        assert isinstance(module.METHOD, MethodSpec)
        assert module.METHOD.name == info.name
        assert callable(module.METHOD.run)
