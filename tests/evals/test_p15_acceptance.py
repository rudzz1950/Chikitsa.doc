"""Phase 15 Release-Gate & Full Two-Profile Acceptance Evaluation Test."""

from __future__ import annotations

from pathlib import Path

import pytest

from medai.p15_evals.eval_suite import run_full_evaluation_suite


def test_phase15_full_release_gates_and_two_profile_acceptance(tmp_path: Path) -> None:
    synthetic_dir = Path("data/synthetic")
    indian_dir = Path("data/indian_fixtures/generated")
    if not (synthetic_dir / "case-041" / "history.json").exists() or not indian_dir.exists():
        pytest.skip("Synthetic cohort or Indian fixtures not present")

    report = run_full_evaluation_suite(
        synthetic_dir=synthetic_dir,
        indian_fixtures_dir=indian_dir,
        backup_work_path=tmp_path / "encrypted_backup.json",
    )
    assert report.passed_all_gates is True
    assert report.train_patient_count == 40
    assert report.eval_patient_count == 10
    assert report.zero_split_overlap is True
    assert report.questions_excluded_from_index is True
    assert report.identity_false_merge_rate == 0.0
    assert report.two_profile_acceptance_passed is True
    assert report.encrypted_backup_restore_passed is True
