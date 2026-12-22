"""Session ownership, and saves that are all-or-nothing."""

from __future__ import annotations

import pytest
from fake_origin import FakeOrigin

from xbench_origin.errors import OriginSaveError, OriginSessionError
from xbench_origin.session import (
    OriginSession,
    available_output,
    transactional_save,
)


class TestOwnership:
    def test_quits_origin_it_started(self):
        backend = FakeOrigin(already_running=False)
        with OriginSession(backend) as session:
            session.new_project()
            assert session.created_origin
        assert backend.exited == 1

    def test_never_quits_an_origin_the_user_already_had_open(self):
        """Closing a researcher's open Origin mid-session is unacceptable."""
        backend = FakeOrigin(already_running=True)
        session = OriginSession(backend)
        session.close()
        assert backend.exited == 0
        assert not backend.quit_a_preexisting_origin

    def test_close_is_idempotent(self):
        backend = FakeOrigin()
        session = OriginSession(backend)
        session.new_project()
        session.close()
        session.close()
        assert backend.exited == 1


class TestVisibility:
    def test_hidden_by_default(self):
        backend = FakeOrigin()
        with OriginSession(backend):
            pass
        assert backend.visible is False

    def test_visible_when_requested(self):
        backend = FakeOrigin()
        with OriginSession(backend, visible=True):
            pass
        assert backend.visible is True

    def test_a_failing_set_show_never_aborts_the_export(self):
        """Visibility is cosmetic; the export must survive it failing."""
        backend = FakeOrigin(fail_show_times=5)
        with OriginSession(backend) as session:
            session.new_project()
        assert "new" in backend.calls


class TestNewProject:
    def test_retries_once_through_a_restart(self):
        backend = FakeOrigin(fail_new_times=1)
        session = OriginSession(backend)
        session.new_project()
        assert backend.calls.count("new") == 2

    def test_gives_up_with_an_actionable_message(self):
        backend = FakeOrigin(fail_new_times=99)
        with pytest.raises(OriginSessionError, match="Restart Origin"):
            OriginSession(backend).new_project()


class TestSave:
    def test_writes_and_confirms_the_file(self, tmp_path):
        backend = FakeOrigin()
        session = OriginSession(backend)
        out = session.save_project(tmp_path / "p.opju")
        assert out.exists() and out.stat().st_size > 0

    def test_a_false_return_is_an_error(self, tmp_path):
        backend = FakeOrigin(save_returns=False)
        with pytest.raises(OriginSaveError, match="save\\(\\) reported failure"):
            OriginSession(backend).save_project(tmp_path / "p.opju")

    def test_success_without_a_file_is_caught(self, tmp_path):
        """Origin can report success and write nothing; only the file is proof."""
        backend = FakeOrigin(save_writes_file=False)
        with pytest.raises(OriginSaveError, match="file missing or empty"):
            OriginSession(backend).save_project(tmp_path / "p.opju")

    def test_creates_missing_parent_directories(self, tmp_path):
        backend = FakeOrigin()
        out = OriginSession(backend).save_project(tmp_path / "a" / "b" / "p.opju")
        assert out.exists()


class TestOpen:
    def test_opens_read_only_by_default(self, tmp_path):
        backend = FakeOrigin()
        target = tmp_path / "p.opju"
        target.write_bytes(b"x")
        OriginSession(backend).open_project(target)
        assert backend.opened_paths[0][1] is True

    def test_a_failed_open_names_the_file(self, tmp_path):
        backend = FakeOrigin(open_returns=False)
        with pytest.raises(OriginSessionError, match="Unable to open project"):
            OriginSession(backend).open_project(tmp_path / "p.opju")


class TestAvailableOutput:
    def test_free_name_is_used_as_is(self, tmp_path):
        target = tmp_path / "p.opju"
        assert available_output(target) == target

    def test_taken_names_get_numbered(self, tmp_path):
        (tmp_path / "p.opju").write_bytes(b"x")
        assert available_output(tmp_path / "p.opju").name == "p_1.opju"
        (tmp_path / "p_1.opju").write_bytes(b"x")
        assert available_output(tmp_path / "p.opju").name == "p_2.opju"

    def test_an_existing_project_is_never_overwritten(self, tmp_path):
        target = tmp_path / "p.opju"
        target.write_bytes(b"IMPORTANT")
        available_output(target)
        assert target.read_bytes() == b"IMPORTANT"


class TestTransactionalSave:
    def _build(self, content: bytes = b"OPJU"):
        def build(path):
            path.write_bytes(content)
            return "built"
        return build

    def test_moves_the_finished_project_into_place(self, tmp_path):
        final, result = transactional_save(self._build(), tmp_path / "p.opju", "job1")
        assert final == tmp_path / "p.opju"
        assert final.read_bytes() == b"OPJU"
        assert result == "built"

    def test_leaves_no_partial_file_behind_on_success(self, tmp_path):
        transactional_save(self._build(), tmp_path / "p.opju", "job1")
        assert not list(tmp_path.glob(".partial-*"))

    def test_a_crash_leaves_nothing_behind(self, tmp_path):
        def build(path):
            path.write_bytes(b"HALF")
            raise RuntimeError("Origin crashed")

        with pytest.raises(RuntimeError, match="crashed"):
            transactional_save(build, tmp_path / "p.opju", "job1")
        assert not list(tmp_path.glob("*.opju"))
        assert not list(tmp_path.glob(".partial-*"))

    def test_a_crash_does_not_touch_the_previous_project(self, tmp_path):
        """The failure mode that matters: last week's good project survives."""
        good = tmp_path / "p.opju"
        good.write_bytes(b"LAST-WEEKS-GOOD-PROJECT")

        def build(path):
            raise RuntimeError("Origin crashed")

        with pytest.raises(RuntimeError):
            transactional_save(build, good, "job1")
        assert good.read_bytes() == b"LAST-WEEKS-GOOD-PROJECT"

    def test_an_existing_target_gets_the_next_number(self, tmp_path):
        (tmp_path / "p.opju").write_bytes(b"OLD")
        final, _ = transactional_save(self._build(b"NEW"), tmp_path / "p.opju", "job1")
        assert final.name == "p_1.opju"
        assert (tmp_path / "p.opju").read_bytes() == b"OLD"

    def test_a_build_that_writes_nothing_is_an_error(self, tmp_path):
        with pytest.raises(OriginSaveError, match="No valid project file"):
            transactional_save(lambda path: None, tmp_path / "p.opju", "job1")

    def test_an_empty_build_output_is_an_error(self, tmp_path):
        with pytest.raises(OriginSaveError):
            transactional_save(self._build(b""), tmp_path / "p.opju", "job1")

    @pytest.mark.parametrize("bad", ["", "   ", "job 1", "job/1", "job-λ", "job:1"])
    def test_unsafe_job_ids_are_refused(self, tmp_path, bad):
        with pytest.raises(ValueError, match="job_id"):
            transactional_save(self._build(), tmp_path / "p.opju", bad)

    @pytest.mark.parametrize("good", ["job1", "job_1", "job-1", "job.1", "A1"])
    def test_safe_job_ids_are_accepted(self, tmp_path, good):
        final, _ = transactional_save(self._build(), tmp_path / f"{good}.opju", good)
        assert final.exists()

    def test_creates_the_output_directory(self, tmp_path):
        final, _ = transactional_save(
            self._build(), tmp_path / "new" / "dir" / "p.opju", "job1"
        )
        assert final.exists()

    def test_two_jobs_do_not_share_a_partial_file(self, tmp_path):
        """Distinct job ids keep concurrent exports from colliding."""
        seen: list[str] = []

        def build(path):
            seen.append(path.name)
            path.write_bytes(b"OPJU")

        transactional_save(build, tmp_path / "a.opju", "alpha")
        transactional_save(build, tmp_path / "b.opju", "beta")
        assert seen == [".partial-alpha.opju", ".partial-beta.opju"]


class TestAdoptedOrigin:
    """The case the po-marker check cannot see: Origin already open on the desktop."""

    def test_adopt_existing_forces_never_quit(self):
        backend = FakeOrigin(already_running=False)
        session = OriginSession(backend, adopt_existing=True)
        session.new_project()
        session.close()
        assert backend.exited == 0
        assert session.adopted_existing_origin
        assert not session.created_origin

    def test_a_truthy_po_at_construction_is_detected(self):
        session = OriginSession(FakeOrigin(already_running=True))
        assert session.adopted_existing_origin

    def test_a_fresh_backend_is_not_adopted(self):
        session = OriginSession(FakeOrigin(already_running=False))
        assert not session.adopted_existing_origin
