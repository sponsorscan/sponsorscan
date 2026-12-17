"""Profile loading, merging and validation."""

import json

import pytest

from profile_loader import (
    DEFAULT_PROFILE,
    ProfileError,
    describe_profile,
    load_profile,
    needs_sponsorship,
    validate_profile,
)


def write_profile(tmp_path, data):
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_defaults_fill_in_omitted_fields(tmp_path):
    profile = load_profile(write_profile(tmp_path, {"profile_id": "min"}))
    assert profile["profile_id"] == "min"
    assert profile["max_required_experience"] == DEFAULT_PROFILE["max_required_experience"]
    assert profile["output_files"]["state"] == DEFAULT_PROFILE["output_files"]["state"]


def test_degree_required_flags_default_to_on(tmp_path):
    profile = load_profile(write_profile(tmp_path, {"profile_id": "x"}))
    assert profile["reject_phd_required"] is True
    assert profile["reject_masters_required"] is True
    # The blunter "any mention" variants stay opt-in.
    assert profile["reject_phd_mentions"] is False
    assert profile["reject_masters_mentions"] is False


def test_phd_roles_are_off_for_a_profile_that_does_not_ask(tmp_path):
    # Profiles written before the setting existed keep their results.
    profile = load_profile(write_profile(tmp_path, {"profile_id": "x"}))
    assert profile["include_phd_roles"] is False


def test_phd_roles_must_be_true_or_false(tmp_path):
    with pytest.raises(ProfileError, match="include_phd_roles"):
        load_profile(write_profile(tmp_path, {"profile_id": "x", "include_phd_roles": "yes"}))


def test_nested_output_files_merge_rather_than_replace(tmp_path):
    profile = load_profile(write_profile(tmp_path, {
        "profile_id": "x",
        "output_files": {"all_matches": "mine.csv"},
    }))
    assert profile["output_files"]["all_matches"] == "mine.csv"
    assert "state" in profile["output_files"]


def test_missing_file_is_reported_clearly(tmp_path):
    with pytest.raises(ProfileError, match="not found"):
        load_profile(tmp_path / "absent.json")


def test_malformed_json_is_reported_clearly(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ProfileError, match="invalid JSON"):
        load_profile(path)


def test_top_level_must_be_an_object(tmp_path):
    with pytest.raises(ProfileError, match="one top-level object"):
        load_profile(write_profile(tmp_path, ["nope"]))


@pytest.mark.parametrize("override,message", [
    ({"work_authorization": "h1b"}, "work_authorization"),
    ({"max_required_experience": -1}, "cannot be negative"),
    ({"minimum_score": -5}, "cannot be negative"),
    ({"report_hours": 0}, "greater than 0"),
    ({"profile_id": "   "}, "cannot be empty"),
    ({"target_roles": ["", "ok"]}, "non-empty string"),
    ({"skills": {"Python": -3}}, "non-negative integer"),
    ({"reject_phd_required": "yes"}, "must be of type bool"),
])
def test_invalid_values_are_rejected(override, message):
    profile = dict(DEFAULT_PROFILE, **override)
    with pytest.raises(ProfileError, match=message):
        validate_profile(profile)


def test_missing_output_file_keys_are_rejected():
    profile = dict(DEFAULT_PROFILE, output_files={"all_matches": "a.csv"})
    with pytest.raises(ProfileError, match="missing"):
        validate_profile(profile)


def test_shipped_example_profiles_are_valid():
    """The examples are what people copy, so they have to pass validation."""
    from pathlib import Path

    examples = sorted((Path(__file__).parent.parent / "profiles").glob("*.example.json"))
    assert examples, "no example profiles found"
    for example in examples:
        profile = load_profile(example)
        assert describe_profile(profile)


@pytest.mark.parametrize("auth, needs", [
    ("us_citizen", False), ("permanent_resident", False),
    ("opt", True), ("stem_opt", True), ("other", True)])
def test_needs_sponsorship_follows_work_authorization(auth, needs):
    assert needs_sponsorship({"work_authorization": auth}) is needs


def test_no_profile_assumes_sponsorship_is_needed():
    assert needs_sponsorship(None) is True


def test_bool_and_non_finite_values_are_rejected():
    for bad in (
        {"max_required_experience": True},
        {"minimum_score": False},
        {"report_hours": True},
        {"report_hours": float("nan")},
        {"report_hours": float("inf")},
        {"skills": {"Python": True}},
        {"preferred_locations": [123]},
        {"preferred_companies": [""]},
        {"company_tiers": {"5": "Stripe"}},
    ):
        profile = dict(DEFAULT_PROFILE, **bad)
        with pytest.raises(ProfileError):
            validate_profile(profile)


def test_output_files_rejects_path_traversal_and_non_strings():
    for bad_path in ("../escape.csv", "dir/../escape.csv", "", 123, "a\nb.csv"):
        profile = dict(
            DEFAULT_PROFILE,
            output_files={"all_matches": bad_path, "new_matches": "n.csv", "state": "s.json"},
        )
        with pytest.raises(ProfileError):
            validate_profile(profile)


def test_load_profile_does_not_mutate_default_profile(tmp_path):
    p = tmp_path / "p.json"
    p.write_text('{"profile_id": "t", "name": "Test"}', encoding="utf-8")
    loaded = load_profile(p)
    loaded["target_roles"].append("Custom Role")
    loaded["skills"]["Rust"] = 5
    loaded["output_files"]["all_matches"] = "changed.csv"
    assert DEFAULT_PROFILE["target_roles"] == []
    assert DEFAULT_PROFILE["skills"] == {}
    assert DEFAULT_PROFILE["output_files"]["all_matches"] == "matches_48h.csv"


def test_authorization_warnings_distinguish_permanent_resident_and_catch_opt_contradictions():
    from profile_loader import authorization_warnings

    pr = dict(
        DEFAULT_PROFILE,
        work_authorization="permanent_resident",
        reject_citizenship_required=True,
        reject_permanent_authorization_required=False,
        reject_opt_excluded=False,
    )
    assert authorization_warnings(pr) == []

    opt_bad = dict(
        DEFAULT_PROFILE,
        work_authorization="opt",
        reject_citizenship_required=True,
        reject_permanent_authorization_required=False,
        reject_opt_excluded=False,
        reject_no_future_sponsorship=False,
    )
    warnings = " ".join(authorization_warnings(opt_bad))
    assert "reject_permanent_authorization_required" in warnings
    assert "reject_opt_excluded" in warnings
    assert "reject_no_future_sponsorship" in warnings
