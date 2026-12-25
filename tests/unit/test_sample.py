"""The example scene (overlay_ui/sample.js) is written once by scripts/sample.py and shipped as it is: it must
not drift from the scene in the script, the lore or the pictures the panel would show today."""
import importlib.util
import json
import re

from astral_agents.env import PROJECT_ROOT
from astral_agents.overlay import UI_DIR


def load_script():
    spec = importlib.util.spec_from_file_location("sample_script", PROJECT_ROOT / "scripts" / "sample.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def shipped():
    return json.loads(re.search(r"window\.SAMPLE = (\{.*\});", (UI_DIR / "sample.js").read_text(encoding="utf-8"), re.S)[1])


def test_the_script_writes_the_same_file_today(tmp_path, monkeypatch):
    script = load_script()
    monkeypatch.setattr(script, "OUT", tmp_path / "sample.js")
    script.OUT.write_bytes((UI_DIR / "sample.js").read_bytes())
    monkeypatch.setattr("sys.argv", ["sample.py"])

    def asked(store, node, question, **more):
        raise AssertionError(f"no answer in the file: {question}")

    monkeypatch.setattr(script.companion, "generate", asked)
    script.main()
    now = json.loads(re.search(r"window\.SAMPLE = (\{.*\});", script.OUT.read_text(encoding="utf-8"), re.S)[1])
    was = shipped()
    for key, node in now["nodes"].items():
        assert node == was["nodes"][key], f"{key}: run scripts/sample.py again"
    assert now == was


def test_everyone_asked_is_there_and_has_a_face():
    data = shipped()
    assert data["order"] == [f"s{n}" for n in range(1, 9)]
    for key, node in data["nodes"].items():
        for picture in (p for face in node["faces"].values() for p in (face["avatar"], face.get("art")) if p):
            assert (UI_DIR / picture).is_file(), picture
        for who, items in data["asks"][key].items():
            assert who == "大家" or who in node["cast"], f"{who} is not in the scene at {key}"
            for item in items:
                assert item["q"] and (item.get("a") or [r for r in item["replies"] if r["who"] in node["cast"] and r["a"]])
    for key, items in data["whatifs"].items():
        assert key in data["order"] and all(data["nodes"][item["node"]]["prev"] == key and data["nodes"][item["node"]]["story"] for item in items)
