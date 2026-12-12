# AI Agent Lab V6 Spec: Native Audio-Video Agent + Post-Training Eval Studio

- Status: Revision 7 (2026-12-12 evening: V6.1.0 committed as 9373ce9 / e5ab932; V6.2 planned in section 11, previews first). Rev 6: V6.1 closing, S1-S11 done and run on real data, video taxonomy added in 4.6; see the change log. Target document: `产品优化方案.txt` (2026-12-11, repo root). It is the final goal and wins over
  every earlier source; Rev 1-3 were written from the 12-10 requirement summary and are re-mapped in section 9.
- Owner: Leo (product), Claude (engineering, both sub-projects); review by Leo and Claude only
- Deadline: defense on 2026-12-13 (Sunday)
- Language: Spec in English (repo policy); README, UI copy and hand-off notes in Chinese
- Status legend used below: DONE, PARTIAL, TODO, LEO (needs a paid run or a decision on Leo's machine)

## 0. Positioning

- Main line: give post-training three kinds of diversity. Diverse tasks (taxonomy and derived tasks, B1), diverse environments
  (the Video Agent really runs the task and produces a film, section 3), diverse evaluation (task-specific rubrics, B2).
  Eval Studio owns tasks and evaluation and drives the Video Agent as the execution environment.
- Video Agent: the runtime environment of the evaluation system; film quality is benchmarked against 万镜一刻.
- Eval Studio serves downstream model teams' post-training data. It is no longer a tool for comparing Video Agent versions:
  the "Agent 版本对比" view is hidden.
- Evaluation boundary upgraded: the old rule "evaluate the workflow only, never the film picture" is lifted. Evaluation is end to
  end and includes the real film (picture and native sound). `AI_WORKSPACE_CONTEXT.md` and `backend/services/rubric.py` change with it.
- B1 and B2 must be demonstrable live (the generation process itself is shown, not only its result).

## 1. Rules for every step

1. Spec first: before a step starts, its change list and acceptance are written here.
2. A step is done only when offline tests pass: Video Agent tests plus the secret scan (0 findings); Eval Studio offline tests
   and UI tests.
3. A field passed between the two products changes `Shared/INTEGRATION_CONTRACT.md` first, backward compatible.
4. Rule, rubric and scoring version ids are only added, never edited.
5. Old data is archived, never deleted: copy, verify the copy restores, then clear.
6. Cost: new data runs real films. One film up to 100 CNY runs without asking; a film estimated above 100 CNY asks first.
   Offline automated tests keep mock media. Total budget about 2000 CNY. Claude's environments cannot reach DashScope, so every
   paid call runs on Leo's machine.
7. Real data and demo data are stored and labelled separately; demo data is visibly marked as such on every page.
8. No commits or pushes until Leo says so.

## 2. Models: four core models only

| Role | Model |
|---|---|
| Agent thinking and image reading | `qwen4-max` |
| Image generation (anchor sheets, first frames) | `qwen-image-3.0-pro` (multi-reference i2i verified on Leo's key 2026-12-12; the `wan2.7-image-pro` fallback is removed) |
| Video generation with native sound | `happywan-prime` |
| QA of picture and sound | `qwen3.8-omni-flash` |

Removed from the flow: dubbing (TTS), lip-sync, music generation, speech recognition. Redundant slots `r2v_model`,
`video_fallback_model`, `state_confirm_models` and every `*_fallback_models` are removed or folded into the four models.
The settings page and all documents list these four only.

HappyWan facts (probe 2026-12-11, 720P, `Video agent/data/probe_happywan/20261211-224151`): one call 2-45 s with native audio;
multi-shot prompt `第N个镜头[a-b秒] 景别，角度，运镜：…` cuts on the stated times; reference mode up to 50 images cited as 图1, 图2…;
`first_frame`/`last_frame` cannot be mixed with references; 150-250 s per call; no `usage` returned, cost is estimated from
duration x resolution (about 0.36 / 0.72 / 1.44 CNY per second at 480P / 720P / 1080P).

## 3. Video Agent

### 3.1 Harness: core chain built on existing skills

```
script (screenwriting-skills) -> storyboard (clipshot) -> segment prompts (happywan-pe) -> happywan-prime API (5-45 s per call)
```

The three skills replace the hand-written director and prompt logic; their output is mapped onto the existing storyboard contract
(see A2 invariant). Sources and how each one is used (checked 2026-12-12):

| Skill | Source | What it is | How we use it |
|---|---|---|---|
| screenwriting-skills | https://github.com/jtydhr88/screenwriting-skills (cloned) | 27 Chinese-language screenwriting skills (story structure, scene craft, dialogue, character conflict, series structure, workflow…) | Distil `sw-workflow`, `sw-story-structure`, `sw-scene-craft`, `sw-dialogue`, `sw-character-conflict` into the script stage prompt; do not ship all 27 |
| clipshot | https://github.com/TanShilongMario/clipshot (cloned; skill name `cinematic-storyboard-design`; MIT) | Turns a script into a 3x3 storyboard image grid plus a timecoded shot table; references on cinematic language and action cinematography | It is image-first and interactive (asks questions, generates a grid, then offers keyframes). We take only the text half: the timecoded table columns (shot size/angle/lens, performance, composition and light, camera and movement, sound/dialogue, transition, intent, continuity), the continuous-shot node rule, and the references `cinematic-language.md` and `action-cinematography.md`. No grid image, no keyframe step. (An earlier link, florinhrib/clipshot, is an unrelated Linux screenshot tool and is not used.) |
| happywan-pe | Official HappyWan skill: `npx --yes skills@latest add "https://www.happywan.cn/" --skill happywan-pe --yes` (not installed: the cloud sandbox blocked running it); rules read from the official HappyWan prompt guide | Turns an idea or draft into one HappyWan prompt: keep what the user decided, say what each reference is for, order shots, actions and sounds, keep short requests short | Segment prompt composer follows the guide (below). If Leo installs the original skill on his machine and drops its folder in the repo, we diff it against our composer |

HappyWan prompt rules from the official guide, to be matched by `compose_prompt` in S2:
- Structure: one-sentence overview (type, core event, tone) -> reference binding -> global setting (scene, subject, aesthetics, global
  controls) -> shot design (subject, action, camera, sound). Shared characters, props, setting and style go in a global block first.
- References are written `@图1`, `@视频1`, `@音频1` and each states what it controls and what to ignore ("只参考X，不参考Y").
  Today we write `图1` without `@`; the 12-11 probe worked, but S2 aligns the syntax. Limits: 50 images, 10 videos, 10 audio per task.
- Timestamps: contiguous ranges ("0-4秒"), precision to 0.1 s only for cut points; each range must hold its action and dialogue;
  shot count must match the durations; state the trigger at the end of a shot and the transition type at the start of the next.
- Sound: spoken lines in 「」 with speaker and tone before them; sound effects in { }; non-verbal sounds in < >; wanted subtitles in
  quotes with position, otherwise write 无字幕; voice-over marked VO / 画外音; give timbre, language and accent; dialogue under about
  10 Chinese characters per second (ours is stricter: 4 per second, 5.5 fast); dialogue stays in front of BGM.
- Anti-filler: describe visible action, camera and sound, never "有张力" or "电影感"; degree words like 轻微, 逐渐; short specific
  negatives (不要字幕, 无BGM, 不出现额外人物, 不切镜); one main camera move per shot; no conflicting style words.

### 3.2 Requirements

| ID | Requirement | Pri | Acceptance | Status |
|---|---|---|---|---|
| A1 | Sound comes straight from the video model | P0 | No dubbing, lip-sync, music or ASR step in the flow; dialogue, narration and background sound all come from the video model; lips match the voice | DONE (code): no TTS, music, lip-sync or ASR call can be made any more (provider methods removed, `Media.tts/music` refuse, `timing.asr_words` returns removed); dialogue, narration and sound come from happywan-prime. Classic projects keep their existing voice files only |
| A2 | Rebuilt storyboard, several shots per call | P0 | Storyboard via clipshot; every short clip is tight, with clear event change and camera direction, no filler shots or stock phrases; adjacent shots are generated in one happywan-prime call by default | DONE (code): clipshot rules in the director (`app/agents/craft.py`), one event per shot with `start_state` / `end_state` / `action_count` (hard rules `shot_multi_event`, `shot_state_missing`), adjacent shots share one segment call, 5-45 s per segment. Real 30-60 s film: LEO |
| A3 | Open-source / official skills fix script and prompts | P0 | screenwriting-skills for the script, happywan-pe for segment prompts; storyboard and every segment prompt are production grade (anti-slop): subject, action, composition and light, camera move, line and sound details are concrete and shootable | DONE (code): screenwriting-skills rules in the screenwriter prompt, clipshot in the director, happywan-pe structure in `compose_prompt` (overview, @图N binding with 只参考X不参考Y, global setting, shot lines with 「」 and { }, short negatives; no 电影感). Text-stage eval `app/tools/eval_text_stage.py` passes offline; real run and human spot check: LEO |
| A4 | Long-film consistency | P0 | A 1-2 min film: faces and costume do not drift; core props and set dressing do not jump within a scene; no lip/line mismatch; no black frames or long freezes | PARTIAL: unchanged mechanisms (references per segment, fingerprints, prop states). 1-2 min real film check: LEO |
| A5 | UI and docs accurate | P0 | UI and docs show only the four core models; nothing wrong or stale | DONE: catalogue, defaults and settings page list the four models only; wan2.7-image-pro fallback removed after Leo's multi-reference test passed; README and docs updated (6.1.0) |
| A6 | Any brief runs | P1 | An unseen brief produces a complete film | PARTIAL: offline unseen brief passes in the text-stage eval (`unseen`); one real unseen brief: LEO |

A2 invariant (kept when the skills are plugged in): each shot still carries one event and keeps the start state, end state and
action count fields; the Video Agent validator and Eval Studio rules check the storyboard against this contract. "Several shots
per call" means adjacent shots share one generation, never several events in one shot. Restored in Rev 5 (S2): every native shot
carries `start_state` / `end_state` / `action_count`.

Anti-slop rules for storyboard and prompts: no empty mood words, stock phrases, adjective piles or one-picture-per-shot static
description; every shot has a concrete physical action, a visual anchor, camera rhythm and a sound or line landing point;
checked by human spot review.

Review rule: every flow rule must be justified by the requirement itself, not by an offhand early remark (the dubbing step is
the lesson).

### 3.3 Implemented pieces kept from Rev 2-3

- `app/native.py`: director, normalization, validators, prompt composer, fingerprints, segment rendering, assembly, review modes
  (`auto_pass`, `auto_fixed`, `needs_user`, `user_confirmed`), cost estimate.
- Prop continuity: props that split or join have part variants (`长命锁(左半)` with `variant_of`); per-shot `prop_states`; trinkets
  are prop anchors, never part of a character look.
- Moderation refusals (FaceDetectionSuspect, IPInfringementSuspect) are reported in Chinese and never worked around.
- `qwen-image-3.0-pro` via the DashScope sync endpoint, 1-3 reference images (Rev 3).

## 4. Eval Studio

### 4.1 Requirements

| ID | Requirement | Pri | Acceptance | Status |
|---|---|---|---|---|
| B1 | Live demo of taxonomy generation and task derivation | P0 | Following the 3DCodeFactory taxonomy approach, show live: real requests -> dimensions and sub-classes (character, scene, object, plot…) -> main and secondary category per request -> task count and gaps per category -> new tasks derived for the gaps | DONE: tax-v6 (5 dimensions x 20 sub-classes) and taxonomy Skill; five-step flow on 任务与分类; gap-driven derivation into drafts (Jaccard < 0.5), confirm to publish. **Rev 6:** replaced by our video taxonomy `tax-video-v1` with the 3DCodeFactory structure (10 domains, 56 leaves, leaf ids kept, Chinese names), multi-label tagging by qwen4-max, sunburst + Table S1 page (4.6) |
| B2 | Live demo of rubric generation | P0 | Main + secondary category -> what to check -> hard and soft items, weights and reasons; different main categories give different focus (object tasks check product look, plot tasks check story completeness) | DONE: `rubric-cat-v6` from the rubric Skill: delivery hard rows, explicit constraints, main-category focus, secondary rows, common rows; reasons for every item and weight; film rows weighted (`evaluation_scope: film`, `rubric.py` constraint relaxed). **Rev 6:** `rubric-video-v1` from the video taxonomy (content form focus + main / other leaf domain checks); rubric-cat-v6 kept where it matches the new category, regenerated where it conflicts, has no counterpart, or was made from an older category (4.6) |
| B3 | Closed loop with annotation | P0 | All new data runs real films. One task goes generation -> real Video Agent run -> annotation by its rubric -> AI review (replaces human review in the demo) -> dataset build -> scoring and export, with a real film; every annotation and review has a clear verdict and reason | DONE (code): explicit real-film mode with estimate and 100 CNY cap, import of finished films as formal tasks, three-layer funnel, annotation and review_arbiter Skills, dataset gate, formal version v1 with the 2 real films. Annotation with models (not offline): LEO, `python scripts/v6_line.py --models --relabel` |
| B4 | Harbor demo for model teams | P0 | Four steps run in a row; Harbor task package passes format and mock-run validation (no Docker or Harbor CLI needed) | DONE: Harbor task packages (Dockerfile, tests/test.sh, executable test_outputs.py, rubric.json) + trajectories, structure / schema / mock-run validation, four-step tab (steps 3-4 labelled demo data) |

### 4.2 Skill system (`Agent Eval Studio/backend/skills/`, versioned; the version is written into every output record)

- taxonomy Skill (B1): derive dimensions and sub-classes from real requests, decide main and secondary category, derive
  high-quality, non-duplicate tasks for coverage gaps.
- rubric Skill (B2): hard and soft items, weights summing to 100, a clear reason for each item and weight.
- annotation Skill (B3): common base plus one sub-skill per main category; four-element output, shot-id or timestamp evidence,
  failure attribution, anti-slop red lines. Doubles as the future human labeling SOP.
- review_arbiter Skill (B3): AI arbitrates uncertain samples (accept or overturn, with reason) in the demo; a data team takes
  over later.

- video_taxonomy Skill (B1, Rev 6): our video taxonomy `tax-video-v1`, 3DCodeFactory structure (10 domains, 56 leaves, leaf ids
  from `assets/paper/taxonomy.json` @ a4e50136, Apache-2.0), Chinese names, cues and seeds; one main leaf + up to five other
  leaves per brief and one content form (剧情 / 讲解资讯 / 商品推广 / 音乐 MV / 纪实); tagging rules equal to the paper's prompt P01.

### 4.3 Three-layer annotation funnel (B3)

1. Deterministic hard rules (free): playable, duration and aspect, audio track present, tool-call errors, storyboard fields
   complete; a defect is reported against its exact stage.
2. Task-specific rubric, per modality: text and trajectory items to `qwen4-max`; the real film (picture plus native sound) to
   `qwen3.8-omni-flash`; a 1-2 min film that exceeds one call's size or length limit is sent as 15-20 s slices with audio, and
   the verdicts and timestamps are aggregated. Every annotation outputs four elements: verdict; reason with shot id (S03) or
   timestamp (00:18-00:24); failure stage, separating Agent workflow faults from base-model generation faults; confidence.
3. Review queue and dataset gate: low confidence, rule-vs-model conflict or borderline scores go to review; in the demo
   review_arbiter completes the review (labelled "AI 复核"); the human review entry stays. Samples without finished annotation
   and review cannot enter a formal dataset version or be exported.

### 4.4 Harbor four-step demo (B4)

1. Loop done: a batch of tasks with real films, annotations and scores (real data, output of B3).
2. Export: Harbor task packages (instruction, environment, tests) and trajectory files; hidden test samples are not exported.
3. Model team use: they run agents on the packages in Harbor and collect trajectories for post-training (demo data).
4. Effect comparison: pass rate on the same tasks before and after (demo data, labelled as such).

### 4.6 Video taxonomy and rubric comparison (Rev 6, Leo 2026-12-12 13:37)

| ID | Requirement | Acceptance | Status |
|---|---|---|---|
| T1 | Our own video taxonomy built the 3DCodeFactory way | 10 domains / 56 leaves with the 3DCodeFactory structure and ids, all names in Chinese, source and licence recorded | DONE: `backend/skills/video_taxonomy/` (SKILL.md, taxonomy.json from build_json.py), THIRD_PARTY_NOTICES.md |
| T2 | Tag every request and task | Main leaf + other leaves + content form, with a reason; model path (qwen4-max, batches of 10, cached) and rule path | DONE: `v6line.classify_many`, `retag_all`; real run: 74 of 77 requests and 71 of 74 tasks tagged by the model |
| T3 | Rubrics follow the new taxonomy (plan A) | Keep rubric-cat-v6 where it matches; regenerate (`rubric-video-v1`) where it conflicts, has no tax-v6 counterpart, or was made from an older category; films with a regenerated rubric are labelled again with the models | DONE: `compare_rubric`, `reconcile`; see 产品优化方案 section 六 for the real numbers |
| T4 | Professional, precise tree page | Sunburst: centre the taxonomy, inner ring domains, outer ring leaves (equal size so empty leaves show), the paper's Table S1 numbers, click to list tasks; old tax-v1/v2 page moved to legacy | DONE: `/taxonomy`, 任务与分类 → 视频 Taxonomy; E2E `test_video_taxonomy_page_…` |

### 4.5 Navigation: six pages, Chinese only

Top: 演示引导. Pages in demo order: 总览 (loop dashboard: tasks, real films, annotated, latest dataset and delivery state);
任务与分类 (B1 five-step flow); 评分标准 (B2 dynamic rubric); 任务执行 (start a real run / run records with film, trajectory and
cost); 数据标注 (auto annotation and review / failure attribution stats); 数据集与交付 (dataset versions with gate and export /
Harbor four-step demo). Bottom: 设置. Hidden: Agent 版本对比, 改进闭环, the EN/中文 switch and English copy.
Status: DONE (`frontend/src/lib/nav.ts`, six pages with tabs, old pages kept as tabs or by URL; no language switch, Chinese only).

## 5. Out of scope

- Video Agent: dubbing model, lip-sync model, post-production dubbing chain; the Agent analysing its own traces and improving itself.
- Eval Studio: horizontal benchmark of Video Agent versions; English UI and language switching.

## 6. Development order

| Step | Covers | Depends on | Status |
|---|---|---|---|
| S1 Models and native sound | models, A1 | none | DONE: tests updated (346 offline tests pass), qwen-image-3.0-pro multi-reference verified by Leo, Studio offline tests re-run |
| S2 Prompts and storyboard with skills | A3, A2 storyboard | S1 | DONE (code): skills in crew.py / native.py / craft.py, A2 fields restored, text-stage eval passes offline; real eval + spot check: LEO |
| S3 Multi-shot render | A2 render | S2 | DONE (code): segments 5-45 s, default 10 s; one 30-60 s real film: LEO |
| S4 Long-film consistency, any brief | A4, A6 | S3 | LEO: one 1-2 min film against the A4 checklist; one unseen brief; re-run the fixed briefs |
| S5 UI and docs | A5 | S1-S4 | DONE: README, spec, status and hand-off docs; versions 6.1.0 |
| S6 Data reset and new samples | data | S4 | DONE with Leo's decision: Studio DB archived to `Agent Eval Studio/data/archive/` (copy + gzip + restore check), run data cleared; 2 real films (大梁年间, 巷子深处) imported as formal tasks plus 3 demo samples (labelled 演示数据). 10 new films after the code: LEO |
| S7 Rubric by main category | B2 | none | DONE: rubric Skill, `rubric-cat-v6`, film rows weighted, AI_WORKSPACE_CONTEXT boundary updated |
| S8 Taxonomy demo flow | B1 | S7 (acceptance after S6) | DONE: taxonomy Skill, five-step flow, gap derivation into drafts |
| S9 Real-film loop with annotation, 6-page nav | B3, nav | S6, S7 | DONE (code): real-film mode, funnel, Skills, gate, formal version v1, six-page nav |
| S10 Harbor validation and demo | B4 | S9 | DONE: Harbor package validation and the four-step demo |
| S11 Demo guide | guide | S8-S10 | DONE: guided demo re-ordered along the six pages (GET /api/line/demo-evidence); every step opens an existing record |

Loops back: S3 rhythm or consistency problems go back to S2; S4 problems go back to S2/S3; problems in the S6 films go back to
S1-S3 and the films are regenerated; an S7 change re-runs S8; an S9 rule fix for native sound uses a new rule version id; flow
changes in S1-S5 re-check S5 docs; page changes in S8-S10 are folded into S11 at the end.

## 7. Contract notes

- Native projects report `segments` (see `Shared/INTEGRATION_CONTRACT.md` I8). The delivery info must keep reporting "has sound"
  for dialogue shots, otherwise Studio flags a correct native film as missing dubbing.
- S9 real-film mode: any new field goes into the contract first.

## 8. Decisions (Leo, 2026-12-12)

1. Scope: do as much of S1-S11 as possible before the defense.
2. Skills: screenwriting-skills = https://github.com/jtydhr88/screenwriting-skills ; clipshot = https://github.com/TanShilongMario/clipshot
   (corrected after the first link turned out to be an unrelated screenshot tool); happywan-pe = the official HappyWan skill
   (install command in section 3.1).
3. Rev 2 extras outside the plan (B5 cross-version attribution, B6 data-validity page, Agent version comparison) are hidden or removed.
4. Everything follows the plan as written, including segments of 5-45 s per call.

5. (13:37) Video taxonomy: our own, as close to 3DCodeFactory as possible (open and verifiable), Chinese only; plan A for rubrics,
   but regenerate wherever the new taxonomy conflicts or cannot be matched; sunburst view; old tree to legacy; S4 over-length
   accepted for now; budget no longer a constraint (about ¥1,000 spent of ¥2,000).
6. (12:15) Old films with missing anchor pictures leave the formal dataset; the 24 failing old E2E tests are deleted.
7. Order: commit V6.1 (with the taxonomy) first, then V6.2 (ui-ux-pro-max styling, previews first; Agent dark, Studio light).

## 9. Mapping from Rev 1-3

| Rev 1-3 id | Now |
|---|---|
| A1 native audio, A2 storyboard rhythm, A3 several shots per call | A1, A2 |
| A4 long-film consistency | A4 |
| A5 accurate model info | A5 (four models only) |
| A6 align with 万镜一刻 | Video Agent positioning (benchmark), no own item |
| A7 any prompt | A6 |
| A8 review badges, A9 showcase film, A10 asset library | kept as implemented; A9 is part of S4 |
| B1 tasks from taxonomy | B1 (now a five-step live flow) |
| B2 rubrics with reasons | B2 (now by main/secondary category) |
| B3 loop, B4 labeling | B3 (real films, funnel, AI review, gate) |
| B5 attribution, B6 validity | hidden or removed (decision 3) |
| B7 production data | S6 (10 real films) |
| B8 Harbor JSON | B4 (task packages, mock validation, four steps) |
| B9 UI | six-page Chinese navigation |
| B10 datasets | 数据集与交付 page |

## 11. V6.2 (Rev 7, Leo 2026-12-12 16:08): /tasks/ fixes and UI styling

Order: the /tasks/ fixes come first (so the styling lands on fixed pages); previews are made in parallel; no styling code before Leo
picks a direction. If time is short before the defense, the fixes win.

### 11.1 /tasks/ problems found by clicking through the page (Studio 6.1.0)
- T1 (bug) The 任务列表 tab embeds the old task page. Clicking a task goes to `/tasks/?id=...`, which drops `tab=tasks`, so the page
  falls back to the demo flow and no detail ever opens. The same holds for the 8 other links to `/tasks/?id=`, `?category=`,
  `?requirement_id=` (executions, rubrics, requirements, playground, failures, taxonomy cases).
- T2 (bug) The embedded old page shows a second sub-navigation (需求 / 任务 / 分类体系), one full-width row per filter, `[object Object]`
  in the constraints column, tax-v1/v2 categories, 94 tasks against 71 published, an English REAL badge and a link to the hidden
  /requirements/ page.
- T3 (bug) The demo-flow step is not in the URL: switching tabs or reloading returns to step 1. `?tab=legacy-tree` highlights the
  wrong tab.
- T4 (bug) Entering step 3 rewrites the tags every time (rules + cache, no paid call); the 重新打标 button does not call the model
  although its name says so.
- T5 (design) Step 2 counts keyword cues while steps 3-4 use the model tags, so they disagree (大模型 counted as a toy, 命盘 as office
  supplies, App and APP counted twice).
- T6 (design) The same domain shows different numbers on step 4 (main leaf) and on the 视频 Taxonomy tab (any tag) without saying which.
- T7 (design) On the 视频 Taxonomy tab the picked domain or leaf lists its tasks below the fold and the sunburst shows no selection.
- T8 (design) Step 4 is one 56-row list; the gap list cuts off "0/2"; the corpus on step 1 has duplicate requests.
- T9 (design) The 需求语料 tab repeats step 1.

### 11.2 Decisions (Leo, 2026-12-12 16:08)
- The 任务列表 tab is rewritten as a V6 list on tax-video-v1 with an in-page detail drawer (`/tasks/?tab=tasks&id=...`); old links
  redirect there.
- Step 2 uses the model tags (same source as steps 3-4).
- Studio keeps the light/dark switch, light by default.
- The temporary packs, old builds and screenshots were deleted on Leo's approval (formal archives and database backups kept).

### 11.3 Changes (acceptance in brackets)
- A V6 task list: filters (domain, leaf, content form, source, has film, in dataset), Chinese only, 71 published tasks, detail drawer
  with prompt, main and other leaves, rubric version, runs and labels. [clicking any task opens its detail; reload keeps it]
- One helper builds every link to a task; old `/tasks/?id=` style links redirect. [the 8 old links open the right task]
- `?step=N` for the demo flow; legacy-tree tab highlight fixed; step 3 reads only; 重新打标 asks before calling the model. [reload keeps the step]
- One coverage endpoint for step 2, step 4 and the taxonomy tab; every number says main leaf or any tag. [same numbers in all three]
- Taxonomy tab: results beside the sunburst, selection highlighted; step 4 grouped by domain with collapsible rows; corpus deduplicated;
  the 需求语料 tab folded into step 1. [E2E for T1-T7]
- Version: Studio 6.2.0; rubric, scoring and taxonomy ids unchanged.

### 11.4 Styling with ui-ux-pro-max (previews first)
- Source: https://github.com/nextlevelbuilder/ui-ux-pro-max-skill (MIT), installed in the cloud workspace only; its
  `search.py --design-system` gives a design system per product (palette, type, components, UX rules).
- Video Agent: commercial, dark. Two directions, each previewing the project list and the project workspace.
- Studio: professional, light, same structure, not more complex. Two directions, each previewing 总览 and 任务与分类.
- Previews are static pages published for Leo; after Leo picks one per product: code, full regression (Video Agent offline tests,
  Studio unit + integration + E2E, secret scan), then commit V6.2 with separate messages per product.

## 10. Change log

- 2026-12-12 Rev 7: V6.1.0 committed (9373ce9 Video Agent, e5ab932 Studio); V6.2 plan in section 11 (/tasks/ fixes T1-T9, ui-ux-pro-max previews).

- 2026-12-12 Rev 6 (V6.1 closing): paid runs done on Leo's machine (text-stage eval, S3, S4, A6, N01-N10; reruns of the three
  films with rate-limited anchor pictures). Video Agent: rate-limited anchor pictures are redrawn before the film; empty stage
  repairs are never taken; project list time fixed. Studio: video taxonomy `tax-video-v1` (4.6), `rubric-video-v1` and the rubric
  comparison, exclusion list, film titles, `--retag` / `--exclude` / `--titles`, old failing E2E tests deleted.

- 2026-12-12 Rev 5: S1-S11 code done in one pass (order adjusted with Leo: navigation skeleton before S7/S8, docs last).
  Video Agent 6.1.0: dubbing / lip-sync / music / ASR calls removed; `app/agents/craft.py` (screenwriting-skills, clipshot,
  happywan-pe rules); A2 fields restored; segments 5-45 s; `app/tools/eval_text_stage.py`. Studio 6.1.0: `backend/skills/`
  (taxonomy, rubric, annotation, review_arbiter), `services/v6line.py`, `services/v6harbor.py`, `/api/line/*`, six-page Chinese
  navigation, guided demo, `scripts/v6_reset.py` (archive / clear / restore) and `scripts/v6_line.py` (end-to-end data line).
  Contract I8 Rev 4 additions. Paid steps left to Leo are marked LEO above.

- 2026-12-11 Rev 1: created from the 12-10 requirement summary and Leo's answers.
- 2026-12-11 Rev 2: probe results; implemented A1-A5, A8 (Video Agent 6.0.0, `app/native.py`) and B1-B3, B5, B6, B8 (Studio 6.0.0,
  `backend/services/posttrain.py`, `backend/evaluation/native_rules.py`, `/posttrain/` page).
- 2026-12-12 Rev 3: image model `qwen-image-3.0-pro` (sync endpoint, 1-3 references); prop part variants, per-shot prop states,
  default style before anchors, no long on-screen text, tolerant parsing.
- 2026-12-12 Rev 4b: Leo's decisions recorded (section 8); skill sources located and read (3.1): clipshot is TanShilongMario/clipshot, an
  image-grid storyboard skill of which we adopt only the shot-table half; happywan-pe rules taken from the official prompt guide.
- 2026-12-12 Rev 4: re-based on `产品优化方案.txt` (four core models, skill-based harness, B1-B4 redefined, Skill system, annotation
  funnel, Harbor four steps, six-page Chinese navigation, S1-S11 order). Status of every item recorded. Code edits of the same
  day: settings defaults, model catalogue and settings page reduced to the four models (Video Agent tests still to update).
