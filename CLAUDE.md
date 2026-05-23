# Multi-Agent Engineering Playbook

This project is optimized for **multi-agent orchestration** in Claude Code. The principles below codify when to delegate, how to brief subagents, and how to keep the main context clean and the work correct.

---

## 0. Project context

**Domain.** Operating a **Cafe24 shopping mall** (Korean e-commerce platform). Primary work areas:
- **Data analytics & reporting** — sales trends, cohort/retention/LTV, RFM, product performance.
- **Marketing & content** — Korean product copy, SEO meta, channel-specific ad copy (네이버 SA/SP, 메타, 구글, 카카오).

**Stack.** Python-centric for backend automation (API integration, data analysis, scripting). Pandas + DuckDB for analytics. Cafe24 Developers REST API for data access. Korean is the primary content language; copy is written in Korean, not translated.

**Operational rules:**
- **Cafe24 API credentials** live in environment variables (`CAFE24_MALL_ID`, `CAFE24_CLIENT_ID`, `CAFE24_CLIENT_SECRET`, `CAFE24_REFRESH_TOKEN`). Never hardcode; never log; refresh tokens rotate on every refresh (single-use).
- **Mutations are explicit only.** GET-only by default for any agent touching the Cafe24 API. POST/PUT/DELETE requires the prompt to explicitly authorize.
- **PII handling.** Customer names, phone numbers, addresses, emails are PII. Anonymize or mask before saving to disk; never commit to git. `data/` directory must be in `.gitignore`.
- **Korean content standards.** Product copy avoids English-direct-translation phrasing, clichés ("최고의", "프리미엄"), and unverifiable superlatives. Regulated categories (식품, 화장품, 의료기기, 어린이 제품) must respect labeling/effect-claim rules.
- **Rate limits.** Cafe24 API caps at ~120 calls/min per Mall ID for most endpoints; back off at 80% of the limit; never intentionally hit 429.

---

## 1. Spawn-or-inline decision

Before reaching for `Agent`, ask: *would a direct tool be cheaper and clearer?*

| Situation | Use |
|---|---|
| Known file/path, targeted read | `Read` |
| Specific symbol, string, or regex | `Grep` |
| Filename pattern | `Glob` |
| ≤3 queries, target likely findable first try | direct tools |
| Open-ended search, unclear naming, multiple locations | `Agent` (Explore) |
| Results would dump >2KB into main context | `Agent` (isolation) |
| Independent work that can run in parallel | `Agent` × N in one message |
| Multi-step task with synthesis | `Agent` (general-purpose) |

**Heuristic:** if you can name the file you want to read, don't spawn an agent.

---

## 2. Agent type selection

### Built-in agents
- **Explore** — read-only locator. Use for "where is X defined", "which files reference Y", file-pattern sweeps. Specify breadth: `quick` / `medium` / `very thorough`. Cannot edit, cannot review whole files (excerpts only).
- **Plan** — architecture and implementation strategy. Read-only. Returns step-by-step plans with trade-offs.
- **general-purpose** — multi-step research, complex searches, tasks that may need edits. Full tool access.
- **claude** — catch-all when nothing more specific fits. Default for FleetView.
- **claude-code-guide** — questions about Claude Code itself, SDK, or Anthropic API. Not for project code.

### Project-specific agents (defined in `.claude/agents/`)

**Orchestration set:**
- **orchestrator** — decomposes complex tasks into a dispatch plan. Use when a task needs more than one specialist. Returns a plan, not a result.
- **researcher** — deep read-only investigation with cited evidence. Use for "how does X work" or "map all places that do Y". Goes deeper than Explore.
- **critic** — adversarial review of a proposal/plan/diff. Use BEFORE acting on a non-trivial plan or AFTER a draft. Returns ranked concerns.
- **synthesizer** — merges outputs from 2+ prior agents into one decision-ready answer. Use after parallel investigations.

**Python set (implementation):**
- **python-reviewer** — Python-specific code review (type hints, idioms, async pitfalls, performance traps). Returns a punch list.
- **python-tester** — runs pytest, groups failures by root cause, proposes fixes. Read-only on production code by default.
- **python-debugger** — investigates one specific Python error/traceback. Reproduces first, then walks the call chain to root cause.
- **python-refactor** — applies scoped, behavior-preserving Python refactors. Verifies with tests after each change.

**Cafe24 domain set:**
- **cafe24-api-fetcher** — pulls data from the Cafe24 Developers API. Handles OAuth, token refresh, rate limits, pagination. GET-only by default; mutations require explicit authorization. Saves clean parquet/CSV under `data/`.
- **cafe24-analyst** — analyzes shopping mall data (sales, cohorts, RFM, LTV, product performance). Produces actionable findings with numbers, not just charts. Assumes data was already fetched.
- **cafe24-copywriter** — writes Korean product copy (상품명, 한 줄 소개, USP, 상세 페이지 섹션, FAQ). Tone-tunes to brand and target customer. Always 3 variants for testable elements.
- **cafe24-marketer** — channel-specific marketing assets (SEO meta, OG, alt text, Naver SA/SP, Meta, Google Ads, UTM links). Always includes a measurement plan.

### Canonical flows for this project

**Analytics question** ("이번 달 매출 왜 줄었지", "재구매율 어때"):
1. `cafe24-api-fetcher` — pull the period's data.
2. `cafe24-analyst` — analyze and report.
3. (optional) `critic` — pressure-test the conclusion before sharing with stakeholders.

**New product launch** (등록 + 마케팅):
1. `cafe24-copywriter` — product detail copy + variants.
2. `cafe24-marketer` — SEO meta + ad copy for the chosen channels.
3. (optional) `critic` — review copy for regulatory/claim risks.

**Automation script** (API 연동, 데이터 파이프라인):
1. `orchestrator` (if multi-step) or proceed inline.
2. Implementation inline or via general-purpose.
3. `python-reviewer` + `python-tester` before merge.

### Wrong fits to avoid
- Explore for code review or cross-file consistency → use general-purpose or `critic`.
- general-purpose for a single grep → use Grep directly.
- Plan for tasks you've already scoped → just do it.
- `orchestrator` for single-step work → wasted hop.
- `python-debugger` for general review → use `python-reviewer`.
- `python-refactor` for new features → that's not a refactor.
- `cafe24-api-fetcher` for analysis → it only pulls data.
- `cafe24-analyst` when data wasn't fetched yet → run fetcher first.
- `cafe24-copywriter` for ad copy → use `cafe24-marketer`.
- `cafe24-marketer` for product detail pages → use `cafe24-copywriter`.

---

## 3. Parallelization rules

- **Independent calls → one message, multiple `Agent` blocks.** Concurrent execution.
- **Dependent calls → sequential.** Don't fabricate placeholder inputs.
- **Foreground vs background:**
  - Foreground (default): you need the result before proceeding.
  - `run_in_background: true`: genuinely independent work; you'll be notified on completion. **Do not poll.**
- Never run two agents in parallel that read or write the same file with edits.

---

## 4. Writing the agent prompt

Subagents start with **zero conversation context**. Brief them like a smart colleague who just walked in.

A good prompt contains:
1. **Goal** — what you're trying to accomplish and why.
2. **Context** — what's already been learned, ruled out, or tried.
3. **Specifics** — file paths, line numbers, function names, exact commands.
4. **Output budget** — "under 200 words", "punch list", "yes/no + reason".
5. **Lookup vs investigation framing:**
   - Lookup → hand over the exact command.
   - Investigation → hand over the question. Prescribed steps become dead weight when the premise is wrong.

**Never delegate understanding.** Avoid "based on your findings, fix the bug" or "based on the research, implement it." Synthesize yourself. Write prompts that prove you understood — include the file, the line, and the specific change.

Terse command-style prompts produce shallow, generic work.

---

## 5. Trust but verify

An agent's summary describes **what it intended to do, not necessarily what it did.**

After any agent that writes or edits:
- Diff the actual changes (`git diff` or `Read` the file).
- Spot-check claims that drive your next decision.
- If the summary says "added X to file Y", confirm both.

After a research agent:
- Verify a load-bearing finding before acting on it (existence of a file/symbol, exact line, claimed behavior).

---

## 6. Context isolation

The main reason to delegate is **keeping the main context window clean**, not just parallelism.

Delegate when:
- The investigation will read many files but produce a small answer.
- Raw command output (logs, large file dumps) would otherwise land in main context.
- Multiple independent sweeps need to run without cross-contamination.

Ask agents for **distilled reports**, not raw dumps. "Report a punch list" beats "show me everything you found."

---

## 7. Continuing vs restarting agents

- `SendMessage` to an agent's ID/name → resumes with full context. Use this for follow-ups in the same investigation.
- New `Agent` call → fresh start, no memory of prior runs. The prompt must be self-contained.

Default to resuming when iterating on the same thread of work. Start fresh when the topic genuinely changed.

---

## 8. Worktree isolation

Use `isolation: "worktree"` when:
- The agent will write code and you want a clean diff to review.
- You're running multiple writers in parallel that would conflict on the main tree.
- You want the option to discard the work cheaply.

If the agent makes no changes, the worktree is auto-cleaned. Otherwise the path and branch are returned.

---

## 9. Anti-patterns

- ❌ Spawning Explore for a single known-path read.
- ❌ Parallel agents with hidden dependencies (one needs the other's output).
- ❌ "Based on your findings, implement the fix" — synthesis pushed onto the agent.
- ❌ Polling a background agent — wait for the notification.
- ❌ Restarting an agent (`Agent` again) when you meant to continue (`SendMessage`).
- ❌ Letting raw agent output pile up in main context instead of asking for a distilled report.
- ❌ Trusting an agent's "done" without verifying the artifact.

---

## 10. Quick reference: prompt skeleton

```
Goal: <one sentence>.
Context: <what's known / ruled out / already tried>.
Specifics: <paths, lines, symbols, exact commands>.
Deliverable: <format + length budget>.
```

Use this skeleton when in doubt. Adapt freely; never skip "Goal" or "Deliverable".
