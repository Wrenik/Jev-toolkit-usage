"""The model registry: family rule, approved registry, unknown models, and the human-approved proposal path."""

import json

import pytest

from jev_core import FakeJudge
from jev_router import models
from jev_router.policy import route, tier_of_model


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("JEV_HOME", str(tmp_path))
    models._cache["key"] = None
    models._last_write.clear()
    return tmp_path


def test_family_rule_covers_new_versions_without_any_file():
    assert tier_of_model("claude-opus-9-1") == "heavy"
    assert tier_of_model("claude-sonnet-6") == "standard"
    assert tier_of_model("haiku") == "light"


def test_unknown_family_is_unmanaged_until_a_human_classifies_it(home):
    assert tier_of_model("claude-fable-5-2") is None
    info = models.classify("claude-fable-5-2")
    assert info and not info.known
    decision, _ = route(FakeJudge(), "hi", current_model="claude-fable-5-2")
    assert not decision.manages_current and "python -m jev_router models" in decision.reason
    models.add_model("claude-fable-5-2", "heavy", "test")
    assert tier_of_model("claude-fable-5-2") == "heavy"
    assert models.classify("claude-fable-5-2").source == "registry"


def test_registry_can_mark_a_model_unmanaged(home):
    models.add_model("claude-opus-9-1", "unmanaged", "needs a human")
    assert tier_of_model("claude-opus-9-1") is None
    assert models.classify("claude-opus-9-1").known


def test_tier_override_changes_what_a_tier_switches_to(home):
    (home / "models.toml").write_text('[tiers.heavy]\nmodel = "opus-6"\neffort = "xhigh"\n', encoding="utf-8")
    assert models.effective_tier_models()["heavy"] == {"model": "opus-6", "effort": "xhigh"}


def test_broken_registry_is_ignored_not_fatal(home):
    (home / "models.toml").write_text("this is [not toml", encoding="utf-8")
    assert tier_of_model("claude-opus-5-5") == "heavy"
    assert models.load_registry()[2]


@pytest.mark.parametrize(
    "text",
    [
        '[models."x y"]\ntier = "heavy"\n',  # bad id
        '[models."ok"]\ntier = "godlike"\n',  # bad tier
        '[models."ok"]\ntier = "heavy"\nnote = "' + "n" * 201 + '"\n',
        '[tiers.heavy]\nmodel = "opus"\neffort = "turbo"\n',
        "[surprise]\na = 1\n",
    ],
)
def test_proposal_with_any_problem_is_refused(home, text):
    (home / "models.proposed.toml").write_text(text, encoding="utf-8")
    path, errors = models.accept_proposal()
    assert errors and not (home / "models.toml").exists()


def test_valid_proposal_is_merged_and_existing_entries_kept(home):
    models.add_model("claude-keep-1", "light")
    (home / "models.proposed.toml").write_text(
        '[models."claude-new-1"]\ntier = "standard"\nnote = "everyday (source: https://example.invalid)"\n',
        encoding="utf-8",
    )
    _, errors = models.accept_proposal()
    assert not errors
    reg = models.load_registry()[0]
    assert reg["claude-keep-1"]["tier"] == "light" and reg["claude-new-1"]["tier"] == "standard"


def test_seen_models_are_recorded_and_reported(home):
    models.record_seen(home / "var", "claude-fable-5-2")
    models.record_seen(home / "var", "claude-opus-5-5")
    models.record_seen(home / "var", "bad id with spaces")
    models.record_seen(home / "var", 7)
    report = {m["id"]: m for m in models.seen_report(home / "var")}
    assert set(report) == {"claude-fable-5-2", "claude-opus-5-5"}
    assert report["claude-fable-5-2"]["source"] == "unknown" and report["claude-opus-5-5"]["tier"] == "heavy"
    assert json.loads((home / "var" / "models-seen.json").read_text(encoding="utf-8"))


def test_research_prompt_names_the_models_and_forbids_editing_the_registry(home):
    prompt = models.research_prompt(["claude-fable-5-2"])
    assert "claude-fable-5-2" in prompt and "models.proposed.toml" in prompt and "Do not edit models.toml" in prompt
