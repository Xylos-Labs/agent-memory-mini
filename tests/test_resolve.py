"""Tests for point-in-time decision lookup (resolve).

Login-limit scenario from the feature issue: the initial limit is 5 per
minute for all apps. A notice received Dec 10 says from Dec 12 the mobile
limit becomes 3.
"""

from agent_memory import resolve as resolve_mod


def _note(
    note_id,
    text,
    scope="all",
    recorded_at="2026-12-01T00:00:00+00:00",
    effective_from="2026-12-01T00:00:00+00:00",
    **extra,
):
    record = {
        "id": note_id,
        "timestamp": recorded_at,
        "recorded_at": recorded_at,
        "session": "default",
        "text": text,
        "tags": [],
        "policy_key": "login.rate_limit",
        "scope": scope,
        "effective_from": effective_from,
    }
    record.update(extra)
    return record


def _login_notes():
    original = _note("aaaa0001", "5")
    notice = _note(
        "aaaa0002",
        "3",
        scope="mobile",
        recorded_at="2026-12-10T00:00:00+00:00",
        effective_from="2026-12-12T00:00:00+00:00",
    )
    return [original, notice]


def test_resolve_mobile_before_change_is_effective():
    result = resolve_mod.resolve(
        _login_notes(), "login.rate_limit", at="2026-12-11", scope="mobile", as_of="2026-12-15"
    )
    assert result["status"] == "resolved"
    assert result["value"] == "5"
    assert result["source_id"] == "aaaa0001"


def test_resolve_mobile_after_change_uses_new_notice():
    result = resolve_mod.resolve(
        _login_notes(), "login.rate_limit", at="2026-12-12", scope="mobile", as_of="2026-12-15"
    )
    assert result["status"] == "resolved"
    assert result["value"] == "3"
    assert result["source_id"] == "aaaa0002"


def test_resolve_web_keeps_original_limit():
    result = resolve_mod.resolve(
        _login_notes(), "login.rate_limit", at="2026-12-12", scope="web", as_of="2026-12-15"
    )
    assert result["status"] == "resolved"
    assert result["value"] == "5"
    assert result["source_id"] == "aaaa0001"


def test_resolve_as_of_before_notice_only_knows_original():
    result = resolve_mod.resolve(
        _login_notes(), "login.rate_limit", at="2026-12-12", scope="mobile", as_of="2026-12-09"
    )
    assert result["status"] == "resolved"
    assert result["value"] == "5"
    assert result["source_id"] == "aaaa0001"


def test_resolve_unknown_policy_is_insufficient_evidence():
    result = resolve_mod.resolve(
        _login_notes(), "login.timeout", at="2026-12-12", scope="mobile", as_of="2026-12-15"
    )
    assert result["status"] == "insufficient_evidence"
    assert result["policy_key"] == "login.timeout"


def test_resolve_before_any_decision_is_insufficient_evidence():
    result = resolve_mod.resolve(
        _login_notes(), "login.rate_limit", at="2026-11-30", scope="mobile", as_of="2026-12-15"
    )
    assert result["status"] == "insufficient_evidence"


def test_resolve_plain_notes_without_policy_key_are_ignored():
    plain = {
        "id": "bbbb0001",
        "timestamp": "2026-12-01T00:00:00+00:00",
        "recorded_at": "2026-12-01T00:00:00+00:00",
        "session": "default",
        "text": "3",
        "tags": [],
    }
    result = resolve_mod.resolve(
        [plain], "login.rate_limit", at="2026-12-12", scope="mobile", as_of="2026-12-15"
    )
    assert result["status"] == "insufficient_evidence"


def test_resolve_conflicting_notes_at_same_effective_date_are_ambiguous():
    first = _note("aaaa0001", "5")
    second = _note(
        "aaaa0002",
        "3",
        scope="mobile",
        recorded_at="2026-12-10T00:00:00+00:00",
        effective_from="2026-12-01T00:00:00+00:00",
    )
    result = resolve_mod.resolve(
        [first, second], "login.rate_limit", at="2026-12-12", scope="mobile", as_of="2026-12-15"
    )
    assert result["status"] == "ambiguous"
    assert {c["id"] for c in result["candidates"]} == {"aaaa0001", "aaaa0002"}


def test_resolve_valid_until_ends_a_decision():
    note = _note("aaaa0001", "5", valid_until="2026-12-12T00:00:00+00:00")
    before = resolve_mod.resolve(
        [note], "login.rate_limit", at="2026-12-11", scope="mobile", as_of="2026-12-15"
    )
    assert before["status"] == "resolved"
    after = resolve_mod.resolve(
        [note], "login.rate_limit", at="2026-12-12", scope="mobile", as_of="2026-12-15"
    )
    assert after["status"] == "insufficient_evidence"


def test_resolve_superseded_note_loses_to_its_replacement():
    old = _note("aaaa0001", "5")
    new = _note(
        "aaaa0002",
        "3",
        scope="mobile",
        recorded_at="2026-12-10T00:00:00+00:00",
        effective_from="2026-12-01T00:00:00+00:00",
        supersedes="aaaa0001",
    )
    result = resolve_mod.resolve(
        [old, new], "login.rate_limit", at="2026-12-12", scope="mobile", as_of="2026-12-15"
    )
    assert result["status"] == "resolved"
    assert result["value"] == "3"
    assert result["source_id"] == "aaaa0002"


def test_resolve_default_scope_only_matches_universal_notes():
    mobile_only = _note("aaaa0002", "3", scope="mobile")
    result = resolve_mod.resolve(
        [mobile_only], "login.rate_limit", at="2026-12-12", as_of="2026-12-15"
    )
    assert result["status"] == "insufficient_evidence"


def test_resolve_same_value_tie_breaks_by_latest_recorded_at():
    first = _note("aaaa0001", "5")
    second = _note(
        "aaaa0002",
        "5",
        scope="mobile",
        recorded_at="2026-12-10T00:00:00+00:00",
        effective_from="2026-12-01T00:00:00+00:00",
    )
    result = resolve_mod.resolve(
        [first, second], "login.rate_limit", at="2026-12-12", scope="mobile", as_of="2026-12-15"
    )
    assert result["status"] == "resolved"
    assert result["source_id"] == "aaaa0002"


def test_resolve_old_notes_without_recorded_at_fall_back_to_timestamp():
    old = {
        "id": "aaaa0001",
        "timestamp": "2026-12-01T00:00:00+00:00",
        "session": "default",
        "text": "5",
        "tags": [],
        "policy_key": "login.rate_limit",
        "scope": "all",
        "effective_from": "2026-12-01T00:00:00+00:00",
    }
    result = resolve_mod.resolve(
        [old], "login.rate_limit", at="2026-12-12", scope="mobile", as_of="2026-12-15"
    )
    assert result["status"] == "resolved"
    assert result["value"] == "5"


def test_conflicts_detects_overlapping_notes_with_different_text():
    first = _note("aaaa0001", "5")
    second = _note(
        "aaaa0002",
        "3",
        scope="mobile",
        recorded_at="2026-12-10T00:00:00+00:00",
        effective_from="2026-12-01T00:00:00+00:00",
    )
    found = resolve_mod.find_conflicts([first, second], "login.rate_limit")
    assert len(found) == 1
    conflict = found[0]
    assert conflict["source_ids"] == ["aaaa0001", "aaaa0002"]
    assert {note["id"] for note in conflict["notes"]} == {"aaaa0001", "aaaa0002"}
    assert conflict["scope"] == "mobile"
    assert conflict["overlap_from"] == "2026-12-01T00:00:00+00:00"
    assert conflict["overlap_until"] is None


def test_conflicts_ignores_superseded_notes():
    old = _note("aaaa0001", "5")
    new = _note(
        "aaaa0002",
        "3",
        scope="mobile",
        recorded_at="2026-12-10T00:00:00+00:00",
        effective_from="2026-12-01T00:00:00+00:00",
        supersedes="aaaa0001",
    )
    assert resolve_mod.find_conflicts([old, new], "login.rate_limit") == []


def test_conflicts_ignores_non_overlapping_periods():
    first = _note("aaaa0001", "5", valid_until="2026-12-12T00:00:00+00:00")
    second = _note(
        "aaaa0002",
        "3",
        recorded_at="2026-12-10T00:00:00+00:00",
        effective_from="2026-12-12T00:00:00+00:00",
    )
    assert resolve_mod.find_conflicts([first, second], "login.rate_limit") == []


def test_conflicts_ignores_notes_with_the_same_text():
    first = _note("aaaa0001", "5")
    second = _note(
        "aaaa0002",
        "5",
        scope="mobile",
        recorded_at="2026-12-10T00:00:00+00:00",
        effective_from="2026-12-01T00:00:00+00:00",
    )
    assert resolve_mod.find_conflicts([first, second], "login.rate_limit") == []


def test_conflicts_ignores_disjoint_scopes():
    mobile = _note("aaaa0001", "5", scope="mobile")
    web = _note("aaaa0002", "3", scope="web")
    assert resolve_mod.find_conflicts([mobile, web], "login.rate_limit") == []


def test_conflicts_reports_overlap_end_from_valid_until():
    first = _note("aaaa0001", "5", valid_until="2026-12-20T00:00:00+00:00")
    second = _note(
        "aaaa0002",
        "3",
        recorded_at="2026-12-10T00:00:00+00:00",
        effective_from="2026-12-01T00:00:00+00:00",
        valid_until="2026-12-15T00:00:00+00:00",
    )
    found = resolve_mod.find_conflicts([first, second], "login.rate_limit")
    assert len(found) == 1
    assert found[0]["overlap_from"] == "2026-12-01T00:00:00+00:00"
    assert found[0]["overlap_until"] == "2026-12-15T00:00:00+00:00"


def test_conflicts_scope_filter_only_checks_that_app():
    mobile = _note("aaaa0001", "5", scope="mobile")
    mobile_other = _note(
        "aaaa0002",
        "3",
        scope="mobile",
        recorded_at="2026-12-10T00:00:00+00:00",
        effective_from="2026-12-01T00:00:00+00:00",
    )
    assert len(resolve_mod.find_conflicts([mobile, mobile_other], "login.rate_limit")) == 1
    assert resolve_mod.find_conflicts([mobile, mobile_other], "login.rate_limit", scope="web") == []


def test_conflicts_unknown_policy_and_plain_notes_have_no_conflicts():
    plain = {
        "id": "bbbb0001",
        "timestamp": "2026-12-01T00:00:00+00:00",
        "recorded_at": "2026-12-01T00:00:00+00:00",
        "session": "default",
        "text": "3",
        "tags": [],
    }
    assert resolve_mod.find_conflicts([plain], "login.rate_limit") == []
    assert resolve_mod.find_conflicts(_login_notes(), "login.timeout") == []


def test_conflicts_lists_every_pair_among_three_contradicting_notes():
    notes = [
        _note("aaaa0001", "5"),
        _note(
            "aaaa0002",
            "3",
            recorded_at="2026-12-02T00:00:00+00:00",
            effective_from="2026-12-01T00:00:00+00:00",
        ),
        _note(
            "aaaa0003",
            "10",
            recorded_at="2026-12-03T00:00:00+00:00",
            effective_from="2026-12-01T00:00:00+00:00",
        ),
    ]
    found = resolve_mod.find_conflicts(notes, "login.rate_limit")
    assert [c["source_ids"] for c in found] == [
        ["aaaa0001", "aaaa0002"],
        ["aaaa0001", "aaaa0003"],
        ["aaaa0002", "aaaa0003"],
    ]
