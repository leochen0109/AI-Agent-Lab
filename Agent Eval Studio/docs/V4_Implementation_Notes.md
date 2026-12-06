# Agent Eval Studio 4.0.0: Implementation Notes (V4_Spec.md R1 to R3)

| Field | Value |
|---|---|
| Date | 2026-12-06 |
| Spec | `docs/V4_Spec.md` (on the V3 architecture in `docs/V3_Spec.md`) |
| Implementer | Claude (Software Engineer) |
| State | Uncommitted in the working tree, pending Leo's review and Gemini QA. No paid API call was made. |

## 1. Verified results (§4.1)

- `LDPS_OFFLINE=1 LDPS_FAST=1 python -m pytest --ignore=tests/e2e`: **145 passed** on the local VM (128 existing + 17 new; run in
  two halves for the shell's time limit, 93 + 52).
- Same suite plus the 13 Playwright E2E tests in one uninterrupted process against the rebuilt `web/`: **158 passed**.
- `frontend` static export rebuilt cleanly (typecheck clean) and published to `web/`.
- Offline seed on an empty database imports the release dataset (54 tasks, splits dev 31 / val 11 / hidden 12, hidden gate ok);
  running the seed again adds nothing.
- New tests: `tests/integration/test_v4_release.py` (R1, R2, R3 version), `tests/unit/test_v4_migration_portability.py` (R3).

## 2. R1: WF-LIVE availability under project-level mock media

- `adapters/wanjing_workflow.live_runnable(h)` = `h.ok and (h.media_mode == "mock" or h.supports_project_media_mode)`, used by
  `GET /api/workflow/status` (`live.runnable`) and `GET /api/agents` (`av_wf_live.selectable`). Both also return `media_scope`
  (`global` / `project` / empty); `/api/agents` creates `av_wf_live` if it does not exist yet.
- The server-side guard is unchanged: without global or project mock the adapter refuses (`media_not_mock`) before creating a
  project; with I2 it sends `media_mode: "mock"`, re-reads the project and cancels unless it reports `mock`, before any chat
  turn (tested: a misbehaving agent gets no chat message).
- Workflow page: "Media for live runs" shows "project-level mock (global: real)" or "global mock"; the "not possible" reason
  distinguishes an unreachable agent from one that cannot mock per project. Playground and the task page offer WF-LIVE only
  in workflow mode / for workflow tasks, and keep it disabled when it is not runnable.

## 3. R2: release-tier benchmark dataset

- `backend/domains/fixtures/video_release_v1.json`: 54 distinct requirements, authored for this platform and self-contained
  (its own base project for edits, no read of the video agent's `eval/`): 36 skill requests (4 for each of short_drama,
  movie, news, product, app_promo, warm_story, creative, showcase, mv; varied aspect / duration / narrative settings),
  8 edge cases (3 under-specified that must ask first, 5 s and 120 s targets, a conflicting aspect request, an English brief,
  first-person news), 10 multi-turn edits (line, narration, action, delete, aspect, style, outfit, voice, a two-turn edit,
  duration-only with untouched shots), each with declarative expectations checked by `workflow_rules.check_edit`.
- `services/release.py` + `POST /api/domains/video_agent/release-dataset/import`: creates "Video Agent Workflow Release v1"
  (`domain_id=video_agent`, `dataset_tier=release`, `split_policy=split-v2`, published). Idempotent by fixture id and content
  hash. Existing datasets are not touched (tested).
- Determinism: `split-v2` hashes the requirement id, which is random for ordinary requirements, so the hidden count of a release
  set would otherwise differ per database. Release requirements get fixed ids (`req_vrel_<fixture id>`), so every database gets
  the same split (tested against `split_for` directly): hidden 12 of 54 (22 %), 54 leakage groups, 0 leaks, 0 duplicates.
- Freeze stays blocked (409) until every hidden sample has a human-reviewed reference execution, as V3 requires; hidden content is
  masked at the API. Mock V1 / V2 run over all 54 tasks offline (V2 30 %, V1 6 %; the 3 ask-first edge cases fail V2's intake).
- The seed imports it; an already-seeded database gets it on the next seed run (the Docker start command runs the seed).

## 4. R3: version alignment and deployment portability

- `PLATFORM_VERSION = "4.0.0"` (`core/versions.py`): `GET /api/meta` returns `platform_version` and `spec`; the OpenAPI version,
  `frontend/package.json` and the sidebar footer show 4.0.0. All rule / rubric / scoring / split / review identifiers unchanged.
- Migration audit (`backend/migrate.py`), two PostgreSQL gaps fixed that SQLite tests could not catch:
  1. the `stage_verdicts` back-fill bound a JSON string to a JSON column; it now uses `CAST(:v AS JSON)` on PostgreSQL only
     (the same cast on SQLite would store 0, because JSON has numeric affinity there);
  2. indexes the models declare on v3 columns (`domain_id`, `execution_source`) were only created for new databases; upgraded
     ones now get `CREATE INDEX IF NOT EXISTS ix_<table>_<column>` (SQLite and PostgreSQL >= 9.5).
  DDL is built by pure functions (`column_ddl`, `index_ddl`, `json_param`, `v3_statements`), compiled in tests for both
  dialects; the whole schema is compiled for PostgreSQL with a mock engine; a v2.1-shaped SQLite database is upgraded three
  times with identical rows, scores and JSON afterwards.
- Docker: layout matches (`COPY requirements.txt`, `backend/`, prebuilt `web/`; psycopg; port 8790; compose `postgresql+psycopg`).
  Added `.dockerignore` (the build context was sending `.venv/` ~200 MB and `data/` ~176 MB, including the local database and
  `.env`). The release fixture ships inside `backend/`, so it loads in the container without the video agent's folder.
- `README.md`, `README.zh-CN.md`, `AI_CONTEXT.md` now reference `docs/V4_Spec.md` (on `docs/V3_Spec.md`).

## 5. Not verified / open

- No live PostgreSQL or `docker compose up` run: portability is verified by compiling the DDL offline only.
- `PROJECT_STATUS.md` (outside `Agent Eval Studio/`) was not updated in this round; the numbers above are ready to copy.
- Real-use evidence (§4.2) is carried forward from `docs/v3_evidence.md`; nothing in this round needed a paid run.
