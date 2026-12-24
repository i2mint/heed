"""The commands heed gives when an extra is missing."""

import re
from pathlib import Path

import pytest

try:
    import tomllib
except ImportError:  # Python 3.10
    import tomli as tomllib

from heed._install import pip_install

ROOT = Path(__file__).resolve().parents[1]
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]


def test_the_command_names_this_distribution_and_repository():
    command = pip_install("gate")
    assert f'"{PROJECT["name"]}[gate] @ ' in command
    assert command.endswith(f'git+{PROJECT["urls"]["Homepage"]}"')


@pytest.mark.parametrize(
    "folder", ["heed", "README.md", "misc/docs/embedding-security.md"]
)
def test_every_extra_named_in_a_hint_exists(folder):
    path = ROOT / folder
    files = (
        [path]
        if path.is_file()
        else [f for f in path.rglob("*.*") if f.suffix in (".py", ".md")]
    )
    text = "\n".join(f.read_text() for f in files)
    named = set(re.findall(r"pip_install\(['\"](\w+)", text))
    named |= {
        extra
        for group in re.findall(r"heed-feedback\[([\w,]+)\]", text)
        for extra in group.split(",")
    }
    assert named <= set(PROJECT["optional-dependencies"])
    assert not re.search(r"\bheed\[\w", text)  # another project's name on PyPI
    for hint in re.findall(r"pip install .*heed-feedback.*", text):
        assert "@ git+" in hint
