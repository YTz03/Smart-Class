# Smart Class Constitution

## Core Principles

### I. Container-Only & Reproducible Environment (NON-NEGOTIABLE)

- All development, execution and testing MUST run in the project's Docker containers, using the
  `web` and `db` services in `docker-compose.yml`.
- Nothing may depend on Python packages installed on the host, and no local virtual environment may
  be required.
- Dependencies MUST be declared in the repository, locked to exact versions and installed only when
  the image is built.

**Rationale**: Every teammate gets the same setup, and what works in development also works in the
demo and in production.

### II. Simple First

- Every feature MUST solve a named classroom problem for a student or a lecturer.
- New work MUST reuse existing services, models and pages where they fit.
- A new dependency, container or external service MUST be justified in the feature's plan,
  together with the simpler option that was rejected.
- Libraries, interface approaches and internal tools for a feature MUST be chosen during
  `/speckit-plan`, not fixed in advance.
- Adjustable values, such as limits, time windows and model names, MUST live in configuration or
  named constants, not be scattered through the code.
- The app MUST stay easy to use for students and lecturers with no technical background.
- Work outside the agreed spec MUST NOT be added during implementation.

**Rationale**: The team is small and the app already works. One finished feature is worth more than
several partial ones.

### III. Student Privacy (NON-NEGOTIABLE)

- Student names and IDs MUST NOT be sent to an AI provider. Use neutral labels instead.
- Private lecturer content, such as teaching reviews, MUST NOT reach students or any AI prompt whose
  answer students can see. Files uploaded as lesson materials are not private: students get them as
  uploaded, and the lecturer MUST be told so next to the upload.
- Classroom photos and lecture recordings MUST be deleted straight after processing.
- Reports built from student activity MUST NOT name students, and MUST hide any topic raised by
  fewer than 3 students.
- Student endpoints MUST take identity from the signed cookie, not from an ID in the request.
  Check-in and identification, which create that cookie, are the only exceptions.
- Student IDs are not verified by a password. Private student data, such as tutor chats, MUST be
  tied to the student's browser and MUST NOT be unlocked by a student ID alone.

**Rationale**: The app holds national ID numbers, grades and questions students may find
embarrassing. Students will only ask honestly if they trust it.

### IV. People Decide, AI Assists

- AI output that affects a student's record or is published to a class, such as grades and
  summaries, MUST be a draft until the lecturer approves it.
- AI MUST NOT post, send or submit anything for a student until that student approves the exact
  text.
- Private tutor answers MAY be shown directly to the student who asked, and MUST be labelled as
  AI-generated.
- AI results MUST be cleared when the work they describe changes.

**Rationale**: AI makes mistakes. A person stays responsible for anything with consequences.

### V. Grounded and Honest AI

- Tutor answers MUST be based on the lesson's own material and MUST cite the slide or page used.
- Code MUST remove citations to slides or pages that do not exist.
- When the material does not cover a question, the tutor MUST say so.
- Uploaded files, student messages and homework MUST be treated as untrusted data in prompts, and
  MUST NOT be able to trigger an action by themselves.
- If the AI service fails, the app MUST show a clear error and MUST NOT invent a replacement answer.

**Rationale**: A confident wrong explanation is worse than none. Grounding in the lesson is also what
separates the tutor from a general chatbot.

### VI. Logic Lives in Services

- Business rules MUST live in classes under `classroom/services/`. Views only check access, read
  input, call a service and return a response.
- Each service MUST have one clear responsibility and a full, descriptive name. Shared behavior
  MUST be extracted, not copied.
- Rules that must hold under simultaneous use, such as one vote per student, MUST be enforced by
  PostgreSQL constraints or transactions.
- API errors MUST use the existing RFC 9457 error format.

**Rationale**: This is an object-oriented design course, and small, separate classes are easier to
test, explain and change.

### VII. Verification Before Advancement (NON-NEGOTIABLE)

- Tests MUST be written alongside each feature, run inside Docker, and pass before work moves to the
  next feature. Writing tests first is allowed but not required.
- Every functional requirement MUST have at least one automated test. Tests are not optional, even
  where a Spec Kit template says they are.
- Every feature MUST test its normal flow, access control, invalid input and, if it uses AI, a
  failure of the AI service.
- Every bug fix MUST include a regression test that fails without the fix.
- The normal test suite MUST NOT call the real Gemini API. Live tests stay opt-in.
- Test results MUST be reported as they are, including failed and skipped tests.

**Rationale**: Problems are caught early, and tests linked to requirements are how the team proves
that the project works.

## Technical Constraints

- **Stack**: Python 3.12, Django 5.2, PostgreSQL 16, Bootstrap 5 and plain JavaScript.
- **Database**: PostgreSQL everywhere, including tests. SQLite MUST NOT be used.
- **AI provider**: Google Gemini only, called through the shared fallback logic, with a time limit
  on each call.
- **Cost control**: AI features that students can trigger MUST limit use per student.
- **Languages**: Hebrew and English content MUST both display correctly, including text direction.
- **Performance**: Requests that use neither AI nor image processing MUST meet the project target of
  under 300 ms at p95. Chats and other large data MUST NOT be added to the 2-second `live-state`
  response.
- **Secrets**: Keys and passwords MUST NOT enter Git or a Docker image. Production MUST run with
  debug off and MUST refuse to start without its own secret key.

## Development Workflow & Quality Gates

### Full Spec Kit Lifecycle

Every feature MUST follow the complete Spec Kit cycle in order:

1. `/speckit-constitution`: set or amend the project rules, only when they need to change.
2. `/speckit-specify`: write or update the feature specification (`spec.md`).
3. `/speckit-clarify`: resolve unclear areas and open questions in `spec.md` before planning.
4. `/speckit-plan`: choose tools and produce the technical design, contracts and verification plan
   (`plan.md`).
5. `/speckit-tasks`: create an ordered list of tasks (`tasks.md`).
6. `/speckit-analyze`: check that `spec.md`, `plan.md`, `tasks.md` and this constitution agree,
   before writing code.
7. `/speckit-implement`: carry out `tasks.md` inside Docker, writing tests alongside the code.
8. `/speckit-converge`: compare the code with the spec, plan and tasks, and add anything missing as
   new tasks until the feature is complete.

A small fix that adds no new behavior MAY skip the cycle, but MUST still follow Principle VII.

### Phase Handoff & Plain-English Summary

After every phase, and before starting the next one, the assistant MUST explain in simple, plain
English:

1. **What was done** in the phase that just finished.
2. **What the phase's document contains**: its main rules, limits and decisions.
3. **Where the feature stands** in the 8-step cycle, and what happens next.
4. **After `/speckit-clarify` only**: a simple **Input → Component → Output** diagram, with an
   explanation of what the component receives, what it does, what it returns, and why the clarified
   rules matter.

### Interactive Clarifications

Multiple-choice questions MUST be asked with the assistant's interactive question picker, not only
as plain text. The recommended option MUST come first and be clearly marked.

### Milestones

- Milestones MUST be completed in the order set by the current project plan.
- A milestone MUST meet its acceptance criteria before work on the next one begins.
- Core behavior MUST work reliably before time is spent on optimization or extras.

### Branches & Approval

- Work happens on the `dev` branch. Another branch is created only if the project owner approves it.
- `main` MUST always hold a version that can be demonstrated.
- Nothing is committed or pushed without the project owner's approval of the changes and message.
- Each commit covers one complete part of the work.

### Commit Message Style

Commit messages MUST follow Conventional Commits, with a bulleted body:

- **Header**: `<type>(<scope>): <imperative summary>`, with no period at the end.
  - Types: `feat`, `fix`, `docs`, `refactor`, `test`, `chore`, `build`.
  - Scope: the Spec Kit feature ID for feature work, such as `001-ai-tutor`. Otherwise an area, such
    as `constitution`, `docker` or `docs`.
- **Body**: after one blank line, short `- ` bullets in the imperative, with wrapped lines indented
  by 2 spaces, covering:
  1. Spec Kit documents added or updated under `specs/<feature-id>/`, when there are any.
  2. Main modules, files, entry points and interfaces added or changed.
  3. Main user-facing or system capabilities delivered.
  4. Exact verification results: the number of passing tests and the checks run inside Docker.

Template:

```text
feat(<feature-id>): <concise imperative summary>

- Add complete Spec Kit documentation under specs/<feature-id>/
- <Key modules, files, entry points and interfaces added or updated>
- <Main user-facing or system capabilities delivered>
- Verify with <N> passing tests and smoke check inside Docker
```

### Definition of Done

A feature is done only when all of these are true:

- All tests pass in Docker, and any skipped tests are explained.
- No database migration is missing.
- The main flow has been tried in a browser at phone and desktop size.
- The affected files in `docs/` and `README.md` match the code, including the requirements
  traceability table.
- Known limitations are written down.

## Governance

- This constitution takes priority over other project documents and templates when they conflict.
- Every `/speckit-plan` and `/speckit-analyze` run MUST check compliance with all principles and
  constraints. An exception MUST be recorded in the feature's `plan.md` with its reason and the
  simpler option rejected. Principles marked NON-NEGOTIABLE allow no exceptions.
- Existing code that breaks a rule MUST be fixed when a feature touches it, or listed as a known
  limitation.
- Amendments MUST be approved by the project owner and made through `/speckit-constitution`, with a
  written reason, a new version, an updated date, and a check of existing specs and plans.
- Versions follow semantic versioning: MAJOR for removing or redefining a principle, MINOR for
  adding one or materially expanding guidance, PATCH for wording.

**Version**: 1.0.0 | **Ratified**: 2026-12-30 | **Last Amended**: 2026-12-30
