"""One session, one thread, jobs in order — the property that stops COM collisions."""

from __future__ import annotations

import threading
import time

import pytest
from fake_origin import FakeOrigin

from xbench_origin.errors import OriginConcurrencyError, OriginUnavailable
from xbench_origin.service import OriginService, active_service


@pytest.fixture(autouse=True)
def _no_leaked_service():
    """Every test must leave the singleton slot free for the next one."""
    yield
    service = active_service()
    if service is not None:  # pragma: no cover - only on a test bug
        service.shutdown()


class TestSingleSession:
    def test_all_jobs_run_on_one_thread(self):
        """Origin's COM server is thread-affine; two threads corrupt state."""
        backend = FakeOrigin()
        with OriginService(backend) as service:
            for _ in range(12):
                service.run_sync(lambda s: s.new_project())
        assert len(backend.threads) == 1

    def test_the_worker_thread_is_not_the_caller(self):
        backend = FakeOrigin()
        with OriginService(backend) as service:
            service.run_sync(lambda s: s.new_project())
        assert threading.get_ident() not in backend.threads

    def test_a_second_service_is_refused(self):
        with (
            OriginService(FakeOrigin()),
            pytest.raises(OriginConcurrencyError, match="single instance"),
        ):
            OriginService(FakeOrigin())

    def test_the_slot_is_released_after_shutdown(self):
        OriginService(FakeOrigin()).shutdown()
        assert active_service() is None
        OriginService(FakeOrigin()).shutdown()  # must not raise

    def test_active_service_reports_the_live_one(self):
        with OriginService(FakeOrigin()) as service:
            assert active_service() is service
        assert active_service() is None


class TestOrdering:
    def test_jobs_run_strictly_in_submission_order(self):
        order: list[int] = []
        with OriginService(FakeOrigin()) as service:
            futures = [
                service.run(lambda s, n=n: order.append(n)) for n in range(25)
            ]
            for future in futures:
                future.result()
        assert order == list(range(25))

    def test_jobs_never_overlap(self):
        """A second Origin call entering while the first runs is the whole bug."""
        overlapping = False
        running = False

        def job(_session):
            nonlocal overlapping, running
            if running:
                overlapping = True
            running = True
            time.sleep(0.005)
            running = False

        with OriginService(FakeOrigin()) as service:
            futures = [service.run(job) for _ in range(10)]
            for future in futures:
                future.result()
        assert not overlapping

    def test_a_failing_job_does_not_stop_the_queue(self):
        def boom(_session):
            raise ValueError("Job failed")

        with OriginService(FakeOrigin()) as service:
            bad = service.run(boom)
            good = service.run(lambda s: "ok")
            with pytest.raises(ValueError, match="failed"):
                bad.result()
            assert good.result() == "ok"


class TestLifecycle:
    def test_session_is_closed_on_shutdown(self):
        backend = FakeOrigin()
        with OriginService(backend) as service:
            service.run_sync(lambda s: s.new_project())
        assert backend.exited == 1

    def test_shutdown_is_idempotent(self):
        backend = FakeOrigin()
        service = OriginService(backend)
        service.run_sync(lambda s: s.new_project())
        service.shutdown()
        service.shutdown()
        assert backend.exited == 1

    def test_submitting_after_shutdown_is_refused(self):
        service = OriginService(FakeOrigin())
        service.shutdown()
        with pytest.raises(RuntimeError, match="Closed"):
            service.run(lambda s: None)

    def test_visibility_changes_go_through_the_queue(self):
        backend = FakeOrigin()
        with OriginService(backend, visible=False) as service:
            assert not service.visible
            service.set_visible(True).result()
            assert service.visible
        assert backend.visible is True

    def test_a_preexisting_origin_survives_shutdown(self):
        backend = FakeOrigin(already_running=True)
        with OriginService(backend) as service:
            service.run_sync(lambda s: s.new_project())
        assert not backend.quit_a_preexisting_origin


class TestUnavailableOrigin:
    def test_the_connection_failure_reaches_the_first_job(self):
        """Origin missing must fail a job with a clear message, not at import."""

        def broken_loader():
            raise OriginUnavailable("originpro package unavailable (Test)")

        service = OriginService.__new__(OriginService)
        # Build with the real constructor but a loader that fails.
        import xbench_origin.service as service_module

        original = service_module.load_originpro
        service_module.load_originpro = broken_loader
        try:
            with (
                OriginService() as live,
                pytest.raises(OriginUnavailable, match="originpro package unavailable"),
            ):
                live.run_sync(lambda s: s.new_project())
        finally:
            service_module.load_originpro = original
        del service

    def test_the_message_names_the_three_things_to_check(self):
        message = str(OriginUnavailable("Test"))
        assert "OriginPro 2021" in message
        assert "3.12" in message
        assert "CSV/Excel" in message


class TestAdoptExisting:
    def test_the_flag_reaches_the_session(self):
        backend = FakeOrigin(already_running=False)
        with OriginService(backend, adopt_existing=True) as service:
            service.run_sync(lambda s: s.new_project())
            assert service.run_sync(lambda s: s.adopted_existing_origin)
        assert backend.exited == 0
