from pathlib import Path

from scripts.check_purity import check_file, discover


def test_purity_rejects_nondeterminism_and_external_inputs(tmp_path):
    engine = tmp_path / "engine.py"
    engine.write_text(
        "import os\nimport random\nfrom datetime import datetime\n"
        "def run():\n    open('x')\n    return os.getenv('X'), random.random(), datetime.now()\n"
    )
    messages = "\n".join(check_file(engine))
    assert "forbidden import os" in messages
    assert "forbidden import random" in messages
    assert "forbidden import datetime" in messages
    assert "forbidden call open" in messages
    assert "forbidden call os.getenv" in messages
    assert "forbidden call datetime.now" in messages


def test_purity_allows_core_utility_and_ignores_boundary_adapter(tmp_path):
    generator = tmp_path / "generator.py"
    generator.write_text("from packages.core.determinism import namespace_rng\n")
    adapter = tmp_path / "cli.py"
    adapter.write_text("import os\nprint(os.environ['TOKENIST_CAMPAIGN'])\n")
    assert check_file(generator) == []
    assert discover([tmp_path]) == [generator]
