# Feature Specification: AI Tutor

**Feature Branch**: `dev` (project rule: no separate feature branch)

**Created**: 2026-12-30

**Status**: Draft

**Input**: User description: "AI tutor inside every lesson. The lecturer uploads the lesson's
materials (PDF or PowerPoint) once. A student opens the lesson in the app and asks about anything
they did not fully understand, without uploading files or giving context, and gets a clearer or
different explanation based on that lesson's material with slide/page references. Quick actions:
explain more simply, give an example, test me. If the student is still confused, the tutor drafts a
question for the lecturer and posts it to the existing Q&A only after the student approves it. The
lecturer sees an anonymous summary of what confused students."

**Updated by the project owner on 2026-12-30**: The tutor works only while the lesson is open.
Students ask free questions, with no fixed question buttons. Homework is not part of this feature.
Students can ask about all the materials the lecturer added to the lesson.

## The Problem

Students often leave a lesson without fully understanding part of it. Asking the lecturer can feel
uncomfortable, and general AI chats need the student to find files, upload them and explain the
context. Meanwhile, the lecturer usually finds out what was unclear only when grading the exam.

The AI tutor lets a student ask inside the lesson itself. It already knows the lesson, points to the
slide it used, and helps turn remaining confusion into a question for the lecturer.

## Clarifications

### Session 2026-12-30

- Q: What happens to tutor chats when the lesson closes? → A: They are deleted. Chats are not kept.
- Q: How many messages can a student send? → A: 30 a day per student.
- Q: Which sources can the tutor use? → A: Only the files uploaded to the lesson. The published lesson
  summary comes only after the lesson.
- Q: When is the lecturer's summary of confusing topics created? → A: Automatically when the lesson
  closes, just before the chats are deleted.
- Q: How do students get the lesson files, including a PowerPoint with speaker notes? → A: They
  download the file exactly as the lecturer uploaded it. A warning next to the upload tells the
  lecturer to upload a version suitable for students.
- Q: What happens to the chats if the summary cannot be created? → A: After an automatic retry they are
  deleted anyway, and the lecturer is told that there is no summary.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Lecturer adds lesson materials (Priority: P1)

The lecturer opens a lesson and uploads its slides or notes. The app confirms that the tutor can read
them. Students can then use the tutor whenever that lesson is open.

**Why this priority**: Without materials, the tutor has nothing to base its answers on.

**Independent Test**: Upload a slide file to a lesson, see that it is ready, and open it as a student.

**Acceptance Scenarios**:

1. **Given** a lesson without materials, **When** the lecturer uploads a readable PDF or PowerPoint,
   **Then** the file appears in the lesson as ready for the tutor, with its number of pages or slides.
2. **Given** a file with no readable text, such as scanned images, **When** the lecturer uploads it,
   **Then** the app rejects it and explains why.
3. **Given** a lecturer who is about to upload a file, **When** they see the upload area, **Then** a
   warning next to it says that students can download the file as it is, including any speaker notes,
   so they need to upload a version suitable for students.
4. **Given** a lesson with materials, **When** the lecturer removes a file, **Then** students can no
   longer open it and new tutor answers no longer use it.
5. **Given** a lecturer who does not own the course, **When** they try to add or remove materials,
   **Then** the app refuses.

---

### User Story 2 - Student asks and understands (Priority: P1)

A student who did not understand something opens the lesson, chooses the AI tutor and types a question
in their own words. They get a clear explanation that shows which slide or page it came from. They
can ask anything about the lesson's materials and keep asking follow-up questions.

**Why this priority**: This is the main value of the feature. Together with Story 1, it is a complete
first version.

**Independent Test**: In an open lesson with materials, ask a question about one slide and check that the
answer is correct, clear and refers to that slide.

**Acceptance Scenarios**:

1. **Given** an open lesson with materials, **When** a student asks about a topic in them, **Then** the
   tutor explains it and shows at least one correct slide or page reference.
2. **Given** a tutor answer, **When** the student writes a follow-up such as "explain it more simply"
   or "give me an example", **Then** the tutor explains the same topic in that way, without the
   student repeating the question.
3. **Given** a lesson with several files, **When** the student asks about any of them, **Then** the
   tutor can answer from that file and names it in the reference.
4. **Given** a question the materials do not cover, **When** the student asks it, **Then** the tutor
   says so and offers to help send it to the lecturer.
5. **Given** a question in Hebrew, **When** the tutor answers, **Then** the answer is in Hebrew and
   displays in the correct direction.
6. **Given** a lesson that is not open, **When** a student opens it, **Then** they cannot send tutor
   messages and are told that the tutor works only while the lesson is open.
7. **Given** a lesson without materials, **When** a student opens the tutor, **Then** they see that it
   is not available yet, and the normal Q&A is still offered.
8. **Given** a student without access to the lesson, **When** they try to use the tutor or open the
   materials, **Then** the app refuses.

---

### User Story 3 - Still confused, ask the lecturer (Priority: P2)

A student still does not understand after talking to the tutor. They choose "Ask the lecturer". The
tutor writes a clear question from the conversation. The student edits and approves it, and only then
does it appear in the lesson's Q&A.

**Why this priority**: This connects private confusion to a real person who can help. A general AI
chat cannot do that.

**Independent Test**: After a short conversation, request a draft, edit it, approve it and find it in
the lesson's Q&A.

**Acceptance Scenarios**:

1. **Given** a tutor conversation, **When** the student chooses "Ask the lecturer", **Then** they see
   an editable draft question and nothing has been posted.
2. **Given** a draft, **When** the student edits and approves it, **Then** exactly the approved text
   appears once in the lesson's Q&A.
3. **Given** a draft, **When** the student cancels, **Then** nothing is posted.
4. **Given** a draft, **When** the student is about to approve it, **Then** they can choose to be
   anonymous to classmates and are told that the lecturer will still see who asked.

---

### User Story 4 - Lecturer sees what confused students (Priority: P3)

When the lecturer closes a lesson, the app automatically creates a summary of what students found
unclear and then deletes the chats. The lecturer sees the main topics, how many students asked about
each and which slides are involved, without any names or conversations. They can use it to plan the
next lesson.

**Why this priority**: It gives the lecturer useful insight, but the tutor already helps students
without it.

**Independent Test**: Have several students ask about the same topic, close the lesson, and check the
topic, count and slides in the summary, and that the chats are gone.

**Acceptance Scenarios**:

1. **Given** at least 3 students asked about one topic, **When** the lecturer closes the lesson,
   **Then** the summary shows the topic with the number of students and the related slides or pages.
2. **Given** a topic raised by fewer than 3 students, **When** the summary is created, **Then** that
   topic is not shown.
3. **Given** any summary, **When** the lecturer reads it, **Then** it contains no student names, IDs
   or quoted messages.
4. **Given** too little activity, **When** the lesson closes, **Then** the lecturer sees that there was
   not enough activity for a summary, and the chats are deleted.
5. **Given** the AI service fails, **When** the lesson closes and the automatic retry also fails,
   **Then** the lesson still closes, the chats are deleted and the lecturer is told that no summary
   could be created.

### Edge Cases

- **The AI service is slow or unavailable**: the student sees a clear message, keeps the text they
  typed and can try again. The failed attempt does not count toward their daily limit.
- **The server stops during an answer**: the student gets that message back in their daily limit.
- **The daily limit is reached**: the student is told when they can ask again. Q&A stays available.
- **An empty or very long message**: it is refused with a short explanation.
- **A greeting or thanks**: the tutor replies normally, without a reference and without suggesting to ask
  the lecturer.
- **A double tap or resend**: it does not create two answers or two Q&A posts.
- **Instructions hidden in a message or file**: the tutor does not follow attempts to change its
  rules, and nothing can be posted without the student's approval.
- **The tutor refers to a slide that does not exist**: the reference is removed before the student
  sees the answer.
- **Materials change during a conversation**: earlier messages stay, and new answers use the current
  materials.
- **A shared computer**: when the student changes their identity, the earlier conversation is no
  longer visible.
- **Another browser or device**: the student starts a new conversation. Knowing a student ID never
  opens an existing one.
- **The lesson closes during a conversation**: students lose access to the chat immediately. An answer
  still being prepared is not shown, and an unapproved draft is lost. Questions already posted to Q&A
  stay.
- **The lecturer reopens the lesson**: the tutor becomes available again, and every student starts a
  new, empty chat. The next closing creates its own summary and keeps the earlier one.
- **The lecturer never closes the lesson**: the chats stay until it is closed or deleted.
- **Materials too large to use in full**: the app refuses the upload with an explanation, and never
  silently ignores part of the file.

## Requirements *(mandatory)*

### Functional Requirements

**Lesson materials**

- **FR-001**: The lecturer who owns a course MUST be able to add, view and remove one or more PDF or
  PowerPoint (`.pptx`) files for each lesson.
- **FR-002**: The system MUST check at upload that a file is a supported type, within the size limit
  and has readable text, and MUST explain any refusal.
- **FR-003**: The system MUST never use part of a file silently. A file too large to use in full MUST
  be refused.
- **FR-004**: The system MUST always show a warning next to the upload that students can download the
  file exactly as uploaded, including any speaker notes, and that the lecturer needs to upload a
  version suitable for students.
- **FR-005**: Students with access to a lesson MUST be able to download its materials exactly as the
  lecturer uploaded them.

**Tutor conversation**

- **FR-006**: Students with access to a lesson MUST be able to ask the tutor free questions in
  their own words while the lesson is open, without uploading files or explaining the context.
- **FR-007**: The tutor MUST be able to use all current materials of that lesson, and MUST base its
  answers on them only.
- **FR-008**: Every answer that explains lesson content MUST show the file and the slide or
  page it used, and MUST NOT show a reference that does not exist.
- **FR-009**: When the materials do not cover a question, the tutor MUST say so and offer to help the
  student ask the lecturer.
- **FR-010**: Students MUST be able to ask follow-up questions that rely on earlier messages.
- **FR-011**: The system MUST refuse tutor messages and draft requests when the lesson is not open, and
  MUST tell the student why.
- **FR-012**: The tutor MUST answer in the language of the student's message, in Hebrew or English,
  with the correct text direction.
- **FR-013**: Tutor messages MUST be clearly labelled as AI-generated and possibly wrong.
- **FR-014**: Each student MUST be limited to 30 messages a day in total, MUST see how many remain, and
  MUST NOT lose a message when an answer fails. Deleting a chat MUST NOT reset the limit.
- **FR-015**: When an answer cannot be produced, the system MUST show a clear error, keep the
  student's text and allow another try. It MUST NOT show an invented answer.

**Asking the lecturer**

- **FR-016**: At the student's request, the tutor MUST draft a question for the lecturer from the
  conversation.
- **FR-017**: The student MUST be able to edit, approve or cancel the draft. Nothing may be posted
  before approval.
- **FR-018**: An approved question MUST be posted once to the lesson's existing Q&A, exactly as
  approved, with the existing option to be anonymous to classmates.

**Lecturer summary**

- **FR-019**: When a lesson closes, the system MUST automatically create a summary of what confused
  students, showing topics, number of different students and related slides or pages. Only the lecturer
  who owns the course MUST be able to see it.
- **FR-020**: The summary MUST NOT include names, IDs or quoted messages, and MUST hide topics raised
  by fewer than 3 students.

**Privacy and safety**

- **FR-021**: Student names and IDs from the app's records MUST NOT be sent to the AI service.
- **FR-022**: A conversation MUST be visible only in the browser where it started and only while the
  same student identity is active. A student ID alone MUST NOT open it.
- **FR-023**: Lecturers MUST NOT be able to read tutor conversations in the app. Before their first
  message, students MUST be told that the chat is deleted when the lesson closes and that an anonymous
  summary is created from it.
- **FR-024**: Students MUST be able to delete their conversation while the lesson is open. Deleted
  messages MUST NOT be used in the summary.
- **FR-025**: Text in materials and messages MUST NOT be able to change the tutor's rules or trigger
  an action.
- **FR-026**: When a lesson closes, students MUST lose access to its tutor conversations immediately, and
  the system MUST permanently delete them and any drafts within 5 minutes, whether or not the summary
  succeeds.
- **FR-027**: Closing a lesson MUST NOT wait for the summary or fail because of it. If the automatic retry
  also fails, the lecturer MUST be told that no summary could be created.

### Key Entities

- **Lesson material**: a file that belongs to one lesson, with its name, type, size, number of pages
  or slides, and the readable text of each one.
- **Tutor conversation**, also called the **chat**: one student's private exchange with the tutor about one lesson, tied to the
  browser where it started. It exists only while the lesson is open.
- **Tutor message**: one student message or tutor answer, with its time and its file, slide or
  page references.
- **Question draft**: suggested text for the lecturer. It becomes a normal Q&A question only after the
  student approves it.
- **Confusion summary**: an anonymous list of unclear topics, created each time a lesson closes, with
  student counts, related slides or pages, and creation time.
- **Daily usage**: how many messages a student has sent that day. It holds no message text.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A student can go from entering an open lesson to sending a first question in under 30 seconds,
  without uploading a file or giving context.
- **SC-002**: At least 90% of answers appear within 15 seconds.
- **SC-003**: On a test set of at least 20 questions about real lesson materials, at least 85% of the
  answers to covered topics are judged correct by a person who knows the subject.
- **SC-004**: In the same test, every slide or page reference exists, and at least 90% point to a
  relevant one.
- **SC-005**: For questions the materials do not cover, the tutor says so at least 90% of the time.
- **SC-006**: In a trial with at least 5 students, the average rating for "this helped me understand"
  is at least 4 out of 5.
- **SC-007**: No question is ever posted to Q&A without the student's approval.
- **SC-008**: No summary contains a student's name or ID, or a topic raised by fewer than 3 students.
- **SC-009**: No chat text remains in the app 5 minutes after a lesson closes.
- **SC-010**: While 30 students use the tutor at the same time, check-in and polls still respond
  within 2 seconds.

## Assumptions

- Students who already have access to a lesson can use its tutor. No new login is added.
- The first version uses only the files uploaded to the lesson. The published lesson summary comes only
  after the lesson, so it is not a source. Q&A and other lessons are not used either.
- The lecturer is responsible for uploading a version suitable for students. The app does not check
  for or remove speaker notes, and the tutor may use them like any other text in the file.
- The daily limit of 30 covers all of a student's courses together, restarts at midnight Israel time
  and can be changed in the settings.
- Asking the tutor to draft a question for the lecturer counts as one message, because it also uses the
  AI service.
- "Open" means the lecturer has started the lesson and has not ended it, as the app works today.
- Lesson materials stay available to students after the lesson closes. Only the tutor stops.
- The number of students behind a topic depends on self-entered student IDs, so it is an estimate.
- A student could type their own name into a message. This is a known limitation of the first version.
- Students are online, and the project's existing AI service is available.

### Dependencies

- Student identity must come only from the signed cookie, as the constitution requires. This change to
  the existing student pages must be finished before the tutor is released.
- The existing lesson access rules and Q&A are reused.

### Out of Scope

- Voice, images drawn by the AI, and questions across a whole course.
- Reading scanned pages, or explaining pictures and diagrams that have no text.
- Old PowerPoint files (`.ppt`), Word files and recordings as tutor sources.
- Homework. The tutor does not use assignments or submissions. The only change to the homework feature is
  that names and IDs are no longer sent to the AI service.
- Fixed question buttons and quizzes.
- Using the tutor before a lesson opens or after it closes.
- Continuing a conversation on another device, or reading it after the lesson closes.
- Creating the summary again after the chats are deleted.
