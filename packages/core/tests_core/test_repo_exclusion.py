import pytest

from agentflow_core.domain.repo_exclusion import decide, normalize


def test_an_absent_key_allows_everything():
    assert decide("Example_App", "host-a", ()).allowed
    assert decide("AgentFlow", "host-a", ()).allowed
    assert decide("", "host-a", ()).allowed


@pytest.mark.parametrize("repo", [
    "Example_App",
    "owner-org/Example_App",
    "repos\\Example_App",
    "repos/Example_App",
    "example_app",
    "EXAMPLE_APP",
])
def test_an_excluded_repo_is_refused_case_and_prefix_insensitive(repo):
    v = decide(repo, "host-a", ("Example_App",))
    assert not v.allowed
    assert "exclusion rule" in v.reason
    assert "host-a" in v.reason and repo in v.reason


def test_the_exclusion_entries_normalize_too():
    assert not decide("Example_App", "host-a",
                      ("owner-org/example_app",)).allowed


def test_an_unlisted_repo_is_allowed():
    v = decide("AgentFlow", "host-a",
               ("GameRepo", "SiteRepo", "BlogRepo",
                "Example_App"))
    assert v.allowed and v.reason == ""


def test_a_malformed_value_refuses_every_repo():
    for repo in ("AgentFlow", "Example_App", "anything"):
        v = decide(repo, "host-a", None)
        assert not v.allowed
        assert "malformed" in v.reason and "host-a" in v.reason
        assert "fail closed" in v.reason


def test_an_unnamable_repo_is_refused_when_exclusions_exist():
    v = decide("", "host-a", ("Example_App",))
    assert not v.allowed and "exclusion rule" in v.reason
    assert "host-a" in v.reason
    assert not decide("   ", "host-a", ("Example_App",)).allowed
    assert not decide("/", "host-a", ("Example_App",)).allowed


def test_normalize_folds_owner_path_and_case():
    assert normalize("owner-org/Example_App") == "example_app"
    assert normalize("repos\\Example_App") == "example_app"
    assert normalize("Example_App/") == "example_app"
    assert normalize("  Mixed_Case  ") == "mixed_case"
    assert normalize("") == ""
