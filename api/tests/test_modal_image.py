"""The Modal image installs exactly the versions in api/uv.lock.

modal_app.py builds the production image. These tests import it with modal
stubbed out (no network, no engine), read the packages its pip_install call
names, read api/uv.lock as TOML, and prove:

- every package the image installs carries an exact == pin at the lock's
  version, with no marker or URL, and only extras the lock knows;
- the image installs the project's whole dependency tree as the lock resolves
  it for the image's Python (CPython on Linux x86_64): the packages
  pyproject.toml declares, without extras, and everything they need, nothing
  missing and nothing more, so pip has no version left to pick itself;
- the image's Python falls in the lock's requires-python range, and the tree
  is the same for any patch release of it;
- the image installs Python packages through pip_install alone, so no other
  install step slips past these checks;
- the image gets the Axiom engine and rulespec-uk from the script CI runs, and
  points Eggnest at the paths that script prints.

They don't build the image or run the API in it; only a Modal deploy shows
that. When a pin or the tree check fails, its message prints the list to
paste into IMAGE_PACKAGES.
"""

import importlib
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from packaging.markers import Marker
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name

API = Path(__file__).resolve().parents[1]
LOCK = tomllib.loads((API / "uv.lock").read_text())
PROJECT = canonicalize_name(
    tomllib.loads((API / "pyproject.toml").read_text())["project"]["name"]
)

# Image builder methods modal_app.py may call. Another one (uv_pip_install,
# pip_install_from_requirements, a different base image) could install
# packages these tests don't read, so it fails
# test_image_installs_python_packages_only_through_pip_install until the
# tests learn to read it. run_commands may run the Axiom script and nothing
# else (test_image_installs_axiom_with_the_script_ci_runs).
KNOWN_IMAGE_METHODS = {
    "debian_slim",
    "pip_install",
    "apt_install",
    "run_commands",
    "env",
    "add_local_dir",
    "add_local_file",
}
AXIOM_SCRIPT = API / "scripts" / "install_axiom.sh"
CI = API.parent / ".github" / "workflows" / "ci.yml"


@pytest.fixture
def image_calls(monkeypatch):
    """The calls modal_app.py makes on modal.Image when imported."""
    modal = MagicMock()
    monkeypatch.setitem(sys.modules, "modal", modal)
    monkeypatch.delitem(sys.modules, "modal_app", raising=False)
    importlib.import_module("modal_app")
    yield [
        (name, args, kwargs)
        for name, args, kwargs in modal.mock_calls
        if name.startswith("Image.")
    ]
    sys.modules.pop("modal_app", None)


def _method(call_name: str) -> str:
    return call_name.rsplit(".", 1)[-1].removesuffix("()")


def _image_python(image_calls) -> str:
    versions = {
        kwargs.get("python_version")
        for name, _, kwargs in image_calls
        if _method(name) == "debian_slim"
    }
    assert len(versions) == 1 and None not in versions, versions
    return versions.pop()


def _image_requirements(image_calls) -> list[Requirement]:
    packages: list[str] = []
    for name, args, _ in image_calls:
        if _method(name) == "pip_install":
            for arg in args:
                packages.extend([arg] if isinstance(arg, str) else arg)
    return [Requirement(package) for package in packages]


def _environment(python_full_version: str) -> dict[str, str]:
    """PEP 508 marker values for Modal's debian_slim image."""
    return {
        "python_version": ".".join(python_full_version.split(".")[:2]),
        "python_full_version": python_full_version,
        "implementation_name": "cpython",
        "implementation_version": python_full_version,
        "platform_python_implementation": "CPython",
        "sys_platform": "linux",
        "platform_system": "Linux",
        "platform_machine": "x86_64",
        "os_name": "posix",
        "platform_release": "",
        "platform_version": "",
        "extra": "",
    }


def _lock_package(name: str, environment: dict, version: str | None = None) -> dict:
    """The lock's entry for a package; where the lock forks by Python or
    platform, the one whose resolution markers match the environment."""
    candidates = [
        package
        for package in LOCK["package"]
        if package["name"] == name and version in (None, package["version"])
    ]
    if len(candidates) > 1:
        candidates = [
            package
            for package in candidates
            if any(
                Marker(marker).evaluate(environment)
                for marker in package.get("resolution-markers", [])
            )
        ]
    assert len(candidates) == 1, (
        f"uv.lock has {len(candidates)} entries for {name} on Python "
        f"{environment['python_full_version']}"
    )
    return candidates[0]


def _lock_tree(environment: dict) -> dict[str, str]:
    """Every package the project's dependencies need under uv.lock's graph
    (no extras of the project), name -> locked version. Packages appear once
    with their extras merged; a dependency's marker decides whether it counts."""
    project = _lock_package(PROJECT, environment)
    versions: dict[str, str] = {}
    extras_seen: dict[str, set[str]] = {}
    todo = [
        (dep["name"], dep.get("version"), set(dep.get("extra", [])))
        for dep in project.get("dependencies", [])
        if "marker" not in dep or Marker(dep["marker"]).evaluate(environment)
    ]
    while todo:
        name, version, extras = todo.pop()
        package = _lock_package(name, environment, version)
        first = name not in extras_seen
        new_extras = extras - extras_seen.get(name, set())
        if not first and not new_extras:
            continue
        extras_seen.setdefault(name, set()).update(new_extras)
        versions[name] = package["version"]
        deps = list(package.get("dependencies", [])) if first else []
        for extra in sorted(new_extras):
            deps += package.get("optional-dependencies", {}).get(extra, [])
        for dep in deps:
            if "marker" in dep and not Marker(dep["marker"]).evaluate(environment):
                continue
            todo.append((dep["name"], dep.get("version"), set(dep.get("extra", []))))
    return versions


def _paste_list(environment: dict) -> str:
    """The IMAGE_PACKAGES lines that match the lock, extras as the project
    declares them."""
    project = _lock_package(PROJECT, environment)
    extras = {
        dep["name"]: f"[{','.join(dep['extra'])}]"
        for dep in project.get("dependencies", [])
        if dep.get("extra")
    }
    tree = _lock_tree(environment)
    lines = [
        f'    "{name}{extras.get(name, "")}=={version}",'
        for name, version in sorted(tree.items())
    ]
    return "IMAGE_PACKAGES = (\n" + "\n".join(lines) + "\n)"


def test_image_pins_every_package_to_the_lock(image_calls):
    environment = _environment(f"{_image_python(image_calls)}.0")
    problems = []
    for requirement in _image_requirements(image_calls):
        name = canonicalize_name(requirement.name)
        try:
            package = _lock_package(name, environment)
        except AssertionError as error:
            problems.append(f"{requirement}: {error}")
            continue
        specifiers = list(requirement.specifier)
        if (
            len(specifiers) != 1
            or specifiers[0].operator != "=="
            or specifiers[0].version != package["version"]
        ):
            problems.append(f"{requirement}: uv.lock pins {package['version']}")
        if requirement.marker is not None or requirement.url is not None:
            problems.append(f"{requirement}: carries a marker or URL")
        unknown = requirement.extras - set(package.get("optional-dependencies", {}))
        if unknown:
            problems.append(f"{requirement}: uv.lock has no extra {sorted(unknown)}")
    assert not problems, (
        "The Modal image's pins differ from api/uv.lock:\n  "
        + "\n  ".join(problems)
        + "\n\nPaste into api/modal_app.py:\n"
        + _paste_list(environment)
    )


def test_image_installs_the_projects_whole_dependency_tree(image_calls):
    environment = _environment(f"{_image_python(image_calls)}.0")
    tree = _lock_tree(environment)
    listed = {
        canonicalize_name(requirement.name)
        for requirement in _image_requirements(image_calls)
    }
    missing = sorted(set(tree) - listed)
    extra = sorted(listed - set(tree))
    assert not missing and not extra, (
        f"For Python {environment['python_version']} on Linux, the Modal image "
        f"misses these packages of api/uv.lock's tree: {missing}; and installs "
        f"these outside it: {extra}.\n\n"
        "Paste into api/modal_app.py:\n" + _paste_list(environment)
    )


def test_image_python_is_in_the_locks_range(image_calls):
    python = _image_python(image_calls)
    assert SpecifierSet(LOCK["requires-python"]).contains(f"{python}.0"), (
        f"The image runs Python {python}; api/uv.lock resolves for "
        f"{LOCK['requires-python']}"
    )
    # The tree must not hang on which patch release Modal ships.
    assert _lock_tree(_environment(f"{python}.0")) == _lock_tree(
        _environment(f"{python}.99")
    )


def test_image_installs_python_packages_only_through_pip_install(image_calls):
    methods = {_method(name) for name, _, _ in image_calls}
    assert methods <= KNOWN_IMAGE_METHODS, sorted(methods - KNOWN_IMAGE_METHODS)
    assert any(_method(name) == "pip_install" for name, _, _ in image_calls)


def test_image_installs_axiom_with_the_script_ci_runs(image_calls):
    calls = [(_method(name), args, kwargs) for name, args, kwargs in image_calls]
    copies = [
        args[1]
        for method, args, kwargs in calls
        if method == "add_local_file"
        and Path(args[0]) == AXIOM_SCRIPT
        and kwargs.get("copy")
    ]
    commands = [
        command
        for method, args, _ in calls
        if method == "run_commands"
        for command in args
    ]
    assert len(copies) == 1 and len(commands) == 1, (copies, commands)
    shell, script, root = commands[0].split()
    assert (shell, script) == ("bash", copies[0])

    # Modal runs the steps in order: the script's tools and the script itself
    # must be in the image before the step that runs it. Git stays in the
    # image, since the API reads the rulespec-uk version with it.
    steps = [method for method, _, _ in calls]
    before = calls[: steps.index("run_commands")]
    assert copies[0] in [a[1] for m, a, _ in before if m == "add_local_file"]
    assert {p for m, a, _ in before if m == "apt_install" for p in a} == {
        "curl",
        "git",
        "xz-utils",
    }

    # The image sets the variables the script prints, at the image's root.
    printed = re.findall(r'^echo "(\w+)=\$root(/\S+)"$', AXIOM_SCRIPT.read_text(), re.M)
    env = {
        k: v for method, args, _ in calls if method == "env" for k, v in args[0].items()
    }
    assert set(env) == {"EGGNEST_AXIOM_ENGINE_BIN", "EGGNEST_RULESPEC_UK_ROOT"}
    assert env == {name: root + path for name, path in printed}

    # Both API jobs in CI (Python 3.14 and the image's 3.11) install the
    # engine the same way, and fail without it.
    ci = CI.read_text()
    assert ci.count("bash scripts/install_axiom.sh") == 2
    assert ci.count("EGGNEST_REQUIRE_AXIOM=1") == 2


@pytest.mark.parametrize("existing", ["engine", "rulespec-uk"])
def test_axiom_script_refuses_to_install_over_an_earlier_copy(tmp_path, existing):
    """It stops before downloading, so an old engine can't stay in use."""
    (tmp_path / existing).mkdir()
    run = subprocess.run(
        ["bash", str(AXIOM_SCRIPT), str(tmp_path)],
        capture_output=True,
        text=True,
        env={"PATH": os.environ["PATH"], "https_proxy": "http://127.0.0.1:9"},
    )
    assert run.returncode != 0
    assert run.stdout == ""
    assert "File exists" in run.stderr
