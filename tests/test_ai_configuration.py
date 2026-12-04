import ast
from pathlib import Path
import re

import pytest

ROOT = Path(__file__).resolve().parents[1]
GITHUB = ROOT / ".github"
AGENTS = sorted((GITHUB / "agents").glob("*.agent.md"))
SKILLS = sorted((GITHUB / "skills").glob("*/SKILL.md"))


def _read_frontmatter(path: Path) -> dict[str, str]:
    """Read the flat metadata format used by repository agents and skills."""
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), f"{path}: missing frontmatter"
    sections = text[4:].split("\n---\n", 1)
    assert len(sections) == 2 and sections[1].strip(), f"{path}: missing body or closing delimiter"
    metadata = {}
    for line in sections[0].splitlines():
        match = re.fullmatch(r"([a-z][a-z-]*): (.+)", line)
        assert match, f"{path}: expected a flat key: value entry, got {line!r}"
        key, value = match.groups()
        assert key not in metadata, f"{path}: duplicate metadata field {key}"
        metadata[key] = value
    return metadata


@pytest.mark.parametrize("path", AGENTS, ids=lambda path: path.name)
def test_agent_profiles_preserve_roles_and_delegation(path):
    metadata = _read_frontmatter(path)
    assert metadata["name"] == path.name.removesuffix(".agent.md").capitalize()
    assert metadata["description"].strip()
    assert metadata["target"] == "github-copilot"
    assert metadata["user-invocable"] == "true"
    tools = ast.literal_eval(metadata["tools"])
    role = metadata["name"]
    expected = {
        "Coordinator": {"read", "search", "agent"},
        "Developer": {"read", "search", "edit", "execute"},
        "Planner": {"read", "search"},
        "Reviewer": {"read", "search"},
    }
    assert isinstance(tools, list) and len(tools) == len(set(tools))
    assert set(tools) == expected[role], f"{role}: unexpected tool permissions"
    assert metadata["disable-model-invocation"] == ("true" if role == "Coordinator" else "false")
    assert "handoffs" not in metadata and "agents" not in metadata, "Local-only delegation fields"
    assert "model" not in metadata, "Model selection belongs to the contributor"
    protocol = GITHUB / "protocols" / "agent-communication.md"
    assert "../protocols/agent-communication.md" in path.read_text(encoding="utf-8")
    assert protocol.is_file()


def test_skill_metadata_and_coordinator_targets_are_discoverable():
    assert {path.name for path in AGENTS} == {
        "coordinator.agent.md", "developer.agent.md", "planner.agent.md", "reviewer.agent.md",
    }
    assert SKILLS, "No discoverable skill files"
    names = []
    for path in SKILLS:
        metadata = _read_frontmatter(path)
        name = metadata["name"]
        assert re.fullmatch(r"[a-z0-9-]{1,64}", name)
        assert name == path.parent.name
        assert 0 < len(metadata["description"]) <= 1024
        names.append(name)
    assert len(names) == len(set(names)), "Duplicate skill names"
    coordinator = (GITHUB / "agents" / "coordinator.agent.md").read_text(encoding="utf-8")
    for path in AGENTS:
        name = _read_frontmatter(path)["name"]
        if name != "Coordinator":
            assert name in coordinator, f"Coordinator does not reference {name}"


def test_ai_documentation_local_links_resolve():
    files = sorted(GITHUB.rglob("*.md")) + [ROOT / "README.md", ROOT / "docs" / "ai-workflow.md"]
    for path in files:
        text = path.read_text(encoding="utf-8")
        for target in re.findall(r"\[[^\]]+\]\(([^)]+)\)", text):
            if "://" in target or target.startswith("#"):
                continue
            destination = path.parent / target.split("#", 1)[0]
            assert destination.exists(), f"{path}: broken local link {target}"
