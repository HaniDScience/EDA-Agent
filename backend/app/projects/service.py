"""ProjectService: one saved analysis per uploaded dataset.

Lifecycle of a project (its id is the dataset id, so the browser's current-session pointer and the history agree):

    register()  -> row 'analyzing', dataset artifact written, pipeline runs
    on done     -> analysis artifact written, row 'ready'
    on error    -> row 'failed'
    hydrate()   -> rebuilds an in-memory Dataset from disk after eviction or a restart WITHOUT re-running the pipeline
                   (only an interrupted run, or a result saved by an older ANALYSIS_VERSION, is recomputed)
"""
from __future__ import annotations

import logging
import threading
import traceback
from typing import Any

from app.api.services import default_bundle_key, start_initial_analysis
from app.core.config import Settings
from app.core.dataset import PIPELINE_STEPS, Dataset, DatasetStore
from app.core.errors import InvalidRequest
from app.ingestion.coercion import build_analysis_view
from app.persistence.artifacts import ArtifactStore
from app.persistence.db import Database
from app.persistence.projects import ProjectRecord, ProjectRepository, utcnow
from app.profiling.schema import understand_schema
from app.projects.versions import ANALYSIS_VERSION

log = logging.getLogger("eda.projects")


class ProjectService:
    def __init__(self, settings: Settings, store: DatasetStore, repo: ProjectRepository, artifacts: ArtifactStore):
        self.settings, self.store, self.repo, self.artifacts = settings, store, repo, artifacts
        self._write_lock = threading.Lock()
        interrupted = repo.mark_interrupted()
        if interrupted:
            log.info("%d analysis run(s) were interrupted by the last shutdown; they resume when opened", interrupted)
        self.purge_orphans()
        store.hydrator = self.hydrate

    @classmethod
    def create(cls, settings: Settings, store: DatasetStore) -> "ProjectService":
        root = settings.data_path
        return cls(settings, store, ProjectRepository(Database(root / "projects.sqlite3")), ArtifactStore(root / "projects"))

    # ------------------------------------------------------------ create
    def register(self, ds: Dataset) -> ProjectRecord:
        """Record a freshly uploaded dataset and start its analysis. Called once per upload, never on refresh."""
        rec = ProjectRecord(id=ds.id, name=ds.name, status="analyzing", rows=len(ds.raw), columns=ds.raw.shape[1], created_at=utcnow(),
                            analysis_version=ANALYSIS_VERSION, sample_size=self.settings.sample_size, load_report=ds.load_report)
        self.repo.create(rec)
        self._analyze(ds)
        return rec

    def _analyze(self, ds: Dataset) -> None:
        start_initial_analysis(ds, self.settings, before=self._save_dataset, on_done=self._on_done, on_error=self._on_error)

    # ------------------------------------------------------------ analysis hooks (run on the worker thread)
    def _save_dataset(self, ds: Dataset) -> None:
        if self.artifacts.exists(ds.id):
            return  # re-analysis of a hydrated project: the data is already on disk
        try:
            self.artifacts.save_dataset(ds.id, ds.raw)
        except Exception as exc:  # the session still works; the project just cannot be reopened later
            traceback.print_exc()
            self.repo.mark_failed(ds.id, {"title": "This project could not be saved", "detail": f"{type(exc).__name__}: {str(exc)[:200]}",
                                          "hint": "Check free disk space and permissions for the data directory."})

    def _on_done(self, ds: Dataset, bundle: dict[str, Any]) -> None:
        rec = self.repo.get(ds.id)
        if rec is None or rec.status == "failed" or not self.artifacts.exists(ds.id):
            return  # deleted while analysing, or the dataset could not be saved
        try:
            self.artifacts.save_bundle(ds.id, bundle)
        except ValueError:  # a stray NaN/inf: sanitise once and retry
            from app.core.sanitize import to_py
            self.artifacts.save_bundle(ds.id, to_py(bundle))
        if self.repo.get(ds.id) is None:  # deleted while the bundle was being written
            self.artifacts.delete(ds.id)
            return
        self.repo.mark_ready(ds.id, ANALYSIS_VERSION, self.settings.sample_size)

    def _on_error(self, ds: Dataset, error: dict[str, Any]) -> None:
        if self.repo.get(ds.id) is not None:
            self.repo.mark_failed(ds.id, error)

    # ------------------------------------------------------------ read
    def list(self) -> list[ProjectRecord]:
        return self.repo.list()

    def get(self, project_id: str) -> ProjectRecord | None:
        return self.repo.get(project_id)

    def open(self, project_id: str) -> ProjectRecord:
        """Bring a saved project back into memory (restoring or resuming its analysis) and return its current record."""
        self.store.get(project_id)  # raises DatasetNotFound -> 404 when unknown; hydrates otherwise
        rec = self.repo.get(project_id)
        if rec is None:
            raise InvalidRequest("This project is not saved", "It exists only for the current session.", "Re-upload the file to save it.", status=404)
        return rec

    # ------------------------------------------------------------ restore
    def hydrate(self, project_id: str) -> Dataset | None:
        try:
            self.artifacts.project_dir(project_id)  # rejects anything that is not a plain id (no path tricks)
        except ValueError:
            return None
        rec = self.repo.get(project_id)
        if rec is None:
            return None
        if not self.artifacts.exists(project_id):
            log.warning("project %s has no saved dataset on disk", project_id)
            if rec.status != "failed":
                self.repo.mark_failed(project_id, {"title": "The saved data is missing", "detail": "The project's files were removed from the data directory.",
                                                   "hint": "Delete this project and upload the file again."})
            return None
        try:
            raw = self.artifacts.load_dataset(project_id)
            view, coercions = build_analysis_view(raw)
            schema = understand_schema(view, coercions)
        except Exception as exc:
            traceback.print_exc()
            self.repo.mark_failed(project_id, {"title": "The saved data could not be read", "detail": f"{type(exc).__name__}: {str(exc)[:200]}",
                                               "hint": "Delete this project and upload the file again."})
            return None
        ds = Dataset(id=rec.id, name=rec.name, raw=raw, df=view, schema=schema, coercions=coercions, load_report=rec.load_report)

        if rec.status == "failed":
            ds.job.status = "error"
            ds.job.error = rec.error or {"title": "The analysis failed", "detail": "", "hint": ""}
            return ds

        bundle = None
        if rec.status == "ready" and rec.analysis_version == ANALYSIS_VERSION and rec.sample_size == self.settings.sample_size:
            try:
                bundle = self.artifacts.load_bundle(project_id)
            except Exception:
                log.warning("saved analysis of %s is unreadable; recomputing", project_id)
        if bundle is not None:
            ds.cache[default_bundle_key(self.settings)] = bundle
            ds.job.status = "done"
            for s in ds.job.steps:
                s["status"] = "done"
            ds.job.finished = ds.job.started
            return ds

        # interrupted run, older analysis format, changed sampling settings, or a damaged result: recompute from the saved data
        log.info("recomputing analysis for %s (status=%s, version=%s)", project_id, rec.status, rec.analysis_version)
        self.repo.set_analyzing(project_id)
        self._analyze(ds)
        return ds

    # ------------------------------------------------------------ delete / housekeeping
    def delete(self, project_id: str) -> bool:
        """Remove one project: its row, its files and its in-memory copy. Other projects are untouched."""
        existed = self.repo.delete(project_id)
        self.store.delete(project_id)
        try:
            self.artifacts.delete(project_id)
        except ValueError:
            pass
        return existed

    def purge_orphans(self) -> None:
        """Remove artifact folders that no project row refers to (e.g. left by a crash between the two steps of a delete)."""
        known = self.repo.ids()
        for name in self.artifacts.directories():
            if name not in known:
                log.info("removing orphaned project files: %s", name)
                self.artifacts.delete(name)
