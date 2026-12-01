# Project Understanding — Idea Generator with Go / No-Go

## 1. Purpose of the System

The **Idea Generator with Go / No-Go** is an end-to-end, interactive multi-agent decision-support system for university students choosing software, startup, portfolio, or course projects.

Rather than giving generic LLM opinions, the system:
1. **Collects real public market & developer data** from official APIs (Hacker News Firebase API, GitHub REST API, Reddit API, Product Hunt API) into a searchable RAG knowledge base (`M6`) and niche/trend map (`M7`).
2. **Supports two primary interactive workflows**:
   - **Discover**: Takes a student's profile (skills, weekly hours, weeks available, team size, compute resources, goal, interests) and optional niche preference. Picks fitting niches/gaps, runs a multi-agent debate (`Ideator`, `Gap Analyst`, `Skeptic` + `Critic`, up to 3 rounds), drops evidence-defeated ideas, and validates survivors.
   - **Validate**: Takes a student's own idea (or a discovered one) + profile, asks *only* clarifying questions that could change the verdict, gathers evidence, runs 4 parallel dimension scorers (`M9` + `M10`), computes quantitative features (`M6`, `M7`), and passes the six dimension scores to a **purely deterministic code engine (`M11`)** to produce a `GO`, `PIVOT`, `NO-GO`, or `INSUFFICIENT_EVIDENCE` verdict.
3. **Guarantees explainability and repeatability**:
   - **LLMs never decide the verdict.** LLMs (including a fine-tuned 1B–3B scoring model `M10`) only score dimensions against versioned rubrics and cite `evidence_id`s from the knowledge base.
   - **M11 Verdict Engine** executes deterministic hard gates, goal-specific weighted scoring, confidence checks, sensitivity analysis (`BORDERLINE` detection), `Challenge` defense/penalties, and `What-if` counterfactuals.

---

## 2. How `Project.pdf` and `Project_Guide.pdf` Relate

- **`Project.pdf` (Description)** defines *what* must be built: user stories (`U1`–`U10`), the 14 modules (`M1`–`M14`), the Discover and Validate workflows, the 6 dimensions, 4 hard gates, scoring math, stability/sensitivity/what-if/challenge semantics, and submission deliverables.
- **`Project_Guide.pdf` (Setup & Reference Guide)** defines *how* to build it: exact JSON data formats, database schema relationships (`Figure 1`), public & internal REST/SSE endpoints, repository layout, Git workflow, multi-stage non-root Dockerfile pattern, ethical data collection rules, fine-tuning dataset format & evaluation table, AgenticOps tracing/budgets/behavior tests, GitHub Actions + Jenkins pipelines, Kubernetes objects & `NetworkPolicy` enforcement, verdict tuning methodology, and ADR/log templates.

---

## 3. Core Verdict Rules (`Project.pdf` Section 5)

### Six Dimensions (0 to 5, higher is better for the student; confidence 0 to 1)
1. `demand_pain`: Recurring problem backed by independent sources.
2. `competition`: Few or weak direct competitors (5 = low competition / room to enter).
3. `differentiation`: Clear gap unaddressed by existing products.
4. `feasibility`: Fits student's hours, skills, and compute with margin.
5. `risk`: No legal, privacy, safety, or platform-dependency concern (5 = safest).
6. `learning`: Learning and portfolio/CV value for this student.

### Four Hard Gates (Evaluated Before Score)
1. **Evidence Gate**: >= 3 independent sources across >= 2 platforms -> else `INSUFFICIENT_EVIDENCE`.
2. **Feasibility Gate**: Estimated build effort fits student's available hours (`hours_per_week * weeks_available * team_size` or configured factor) -> else `NO-GO` (hours gap stated).
3. **Risk Gate**: No legal or safety blocker -> else `NO-GO` (blocker named).
4. **Duplicate Gate**: No existing product with same core features for same user, unless `differentiation >= 3.0` -> else `NO-GO` (existing product named).

### Weights, Thresholds, Confidence, Sensitivity, Challenge, What-If
- **Goal Weights (sum = 100)**:
  - `startup`: Demand 25, Competition 20, Differentiation 20, Feasibility 15, Risk 15, Learning 5
  - `portfolio`: Demand 15, Competition 15, Differentiation 15, Feasibility 25, Risk 10, Learning 20
  - `course_project`: Demand 10, Competition 10, Differentiation 15, Feasibility 35, Risk 10, Learning 20
- **Weighted Score (0–100)**: `sum(weight_i * score_i) / 5`
- **Confidence**: `0.7 * mean(dimension_confidences) + 0.3 * min(1.0, n_sources / 5)`. If `< 0.5`, verdict is `INSUFFICIENT_EVIDENCE`.
- **Thresholds** (starting defaults in ConfigMap, later tuned on labelled set):
  - `T_go = 70`, `T_no = 50`, `floor = 1.5` (applies to first 5 dimensions: Demand, Competition, Differentiation, Feasibility, Risk).
  - `GO`: `score >= T_go` and all first 5 dimensions `>= floor`.
  - `PIVOT`: `T_no <= score < T_go`, OR (`score >= T_go` and at least one of the first 5 dimensions `< floor`). Names weakest dimension.
  - `NO-GO`: `score < T_no`.
- **Sensitivity Analysis**:
  - Re-run verdict with each of the 6 weights moved `+20%` and `-20%` (e.g., `25 -> 30` and `25 -> 20`), distributing the difference proportionally across the other 5 weights so total remains `100`.
  - Also re-run with the least-confident dimension's score moved `+1` and `-1` (clamped to `[0, 5]`).
  - Total = `12 + 2 = 14` sensitivity runs. If any run changes the verdict, `stability = "BORDERLINE"` and record what flipped it; otherwise `stability = "STABLE"`.
- **Challenge**:
  - Skeptic submits objections with evidence IDs; Critic checks whether each objection is evidence-backed.
  - Accepted objections reduce the matching dimension score by `0.5` (capped at `1.0` total reduction per dimension) and its confidence by `0.1` (clamped `>= 0`). Unsupported objections are discarded.
- **What-if**:
  - Computes minimal actionable dimension changes (e.g., raising weakest/cheapest dimension by `+0.5` or `+1.0`, or resolving a gate) that change the verdict (e.g., `PIVOT -> GO` or `GO (BORDERLINE) -> GO (STABLE)`). Applying a change creates a new `idea_version` and recomputes verdict.

---

## 4. Documented Design Decisions for Unspecified Details

1. **Feasibility hours calculation**: Student available hours are computed as `hours_per_week * weeks_available * team_size` (with an optional buffer/coordination factor, default `1.0` so `hours_per_week * weeks_available * team_size` is exact and transparent). If `estimated_hours > available_hours`, the Feasibility gate fails and reports `hours_gap = estimated_hours - available_hours`.
2. **Duplicate gate threshold & inputs**: Checked via explicit boolean/metadata from validation (`has_same_user_clone: bool`, `duplicate_product_name: str | None`) combined with `differentiation < 3.0`.
3. **Sensitivity on gate-passed ideas**: Sensitivity runs vary weights (`+/- 20%`, 12 runs) and the least-confident dimension score (`+/- 1.0`, 2 runs, clamped `[0, 5]`). When testing score `-1.0` on a dimension that is in the first 5 dimensions, floor breach or score drop can flip `GO -> PIVOT` or `PIVOT -> NO-GO`, marking the card `BORDERLINE`. Note: if lowering `differentiation` below 3 while a duplicate exists, or lowering confidence, sensitivity specifically tests the score/threshold/floor evaluation as defined in Section 5.3 & 5.4.
4. **Hardware-aware architecture**: While Kubernetes deploys each module (`M1`–`M13`) in its own container, during local backend development on the 8 GB WSL2 laptop we implement clean modular Python packages under `services/` so we can run either the unified API gateway + core services in a single lightweight process or individual containers via Docker Compose profiles, without exceeding RAM.
