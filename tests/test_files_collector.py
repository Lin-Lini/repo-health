from repohealth.collectors.files import _parse_ci_config, _readme_features


def test_readme_sections_detected():
    text = "# Proj\n\n## Installation\npip install x\n\n## Usage\n```bash\npython main.py\n```\n## License\nMIT"
    f = _readme_features(text)
    assert {"install", "run", "license", "description"} <= set(f.sections)
    assert f.has_code_blocks and f.headings == 4


def test_ci_config_parsed():
    cfg = _parse_ci_config("on:\n  push: build\n  pull_request: build\nworkflows:\n  build:\n    tasks: []\n")
    assert cfg["workflows"] == ["build"] and set(cfg["triggers"]) == {"push", "pull_request"}
