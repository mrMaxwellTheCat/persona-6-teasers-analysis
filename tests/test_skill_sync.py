from pathlib import Path


def test_p6_frame_review_skills_exist_and_stay_in_sync():
    repo_root = Path(__file__).parents[1]
    agents_skill = repo_root / ".agents" / "skills" / "p6-frame-review" / "SKILL.md"
    claude_skill = repo_root / ".claude" / "skills" / "p6-frame-review" / "SKILL.md"

    assert agents_skill.is_file(), f"Falta {agents_skill}"
    assert claude_skill.is_file(), f"Falta {claude_skill}"

    content_a = agents_skill.read_bytes()
    content_c = claude_skill.read_bytes()
    assert content_a == content_c, "Las copias de p6-frame-review deben ser idénticas."

    text = content_a.decode("utf-8")
    assert text.startswith("---\nname: p6-frame-review\n")
    assert "review-status" in text
    assert "record-triage" in text
    assert "record-notes" in text
    assert "collect-relevant" in text
    assert "build-pdf" in text
    assert "—" not in text and "–" not in text
