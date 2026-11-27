import base64

from csm import skills
from csm.skillsync import emptied


def test_emptied_flags_file_that_lost_its_content():
    winner = {"files": [{"rel": "a.py", "size": 0}, {"rel": "b.md", "size": 10}]}
    other = {"files": [{"rel": "a.py", "size": 120}, {"rel": "b.md", "size": 8}]}
    assert emptied(winner, [other]) == ["a.py"]


def test_emptied_allows_files_empty_everywhere_and_real_edits():
    winner = {"files": [{"rel": "__init__.py", "size": 0}, {"rel": "b.md", "size": 3}]}
    other = {"files": [{"rel": "__init__.py", "size": 0}, {"rel": "b.md", "size": 30}]}
    assert emptied(winner, [other]) == []


def test_write_skills_replaces_without_leaving_temp(tmp_path):
    (tmp_path / "s").mkdir()
    (tmp_path / "s" / "x.py").write_text("old")
    payload = {"s": {"x.py": base64.b64encode(b"new").decode()}}
    assert skills.write_skills(tmp_path, payload)["written"] == 1
    assert (tmp_path / "s" / "x.py").read_text() == "new"
    assert [p.name for p in (tmp_path / "s").iterdir()] == ["x.py"]
    # the temp name is a dotfile, so a leftover would never be listed or synced
    (tmp_path / "s" / ".x.py.csm-tmp").write_text("junk")
    assert [f["rel"] for f in skills.list_skills(tmp_path)[0]["files"]] == ["x.py"]


def test_list_order_is_plain_string_order(tmp_path):
    """Hash must not depend on how the OS sorts paths (Windows ignores case)."""
    d = tmp_path / "sk"
    (d / "scripts").mkdir(parents=True)
    (d / "SKILL.md").write_text("a")
    (d / "scripts" / "x.py").write_text("b")
    files = [f["rel"] for f in skills.list_skills(tmp_path)[0]["files"]]
    assert files == ["SKILL.md", "scripts/x.py"]


def test_cache_files_are_not_synced(tmp_path):
    d = tmp_path / "sk"
    (d / "bin" / "__pycache__").mkdir(parents=True)
    (d / "bin" / "x.py").write_text("print(1)")
    (d / "bin" / "__pycache__" / "x.cpython-39.pyc").write_bytes(b"\0")
    assert [f["rel"] for f in skills.list_skills(tmp_path)[0]["files"]] == ["bin/x.py"]


def test_write_keeps_scripts_executable(tmp_path):
    import base64, os, stat
    payload = {"sk": {"bin/run.sh": base64.b64encode(b"#!/bin/sh\necho hi\n").decode(),
                      "doc.md": base64.b64encode(b"text").decode()}}
    skills.write_skills(tmp_path, payload)
    assert os.stat(tmp_path / "sk" / "bin" / "run.sh").st_mode & stat.S_IXUSR
    assert not os.stat(tmp_path / "sk" / "doc.md").st_mode & stat.S_IXUSR
    os.chmod(tmp_path / "sk" / "doc.md", 0o755)       # an existing mode is carried over
    skills.write_skills(tmp_path, payload)
    assert os.stat(tmp_path / "sk" / "doc.md").st_mode & stat.S_IXUSR
