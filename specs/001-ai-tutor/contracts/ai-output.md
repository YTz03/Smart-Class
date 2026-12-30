# Contract: What We Send to and Accept from Gemini

Names and IDs from the app's records are never sent. Replies are structured data, checked in code
before anything is saved or shown.

## Tutor answer

**Sent, in this order**: rules, lesson materials (`FILE 1`, `[Slide 3]`, text), up to 10 earlier
messages, the new question. Materials and messages are marked as data, not instructions.

**Rules given to the tutor**: use only the materials for lesson content; explain more simply or differently when asked;
answer in the student's language; write plain text; say when the materials do not cover the question.

| Field | Type | Check in code |
|---|---|---|
| `answer` | text | not empty |
| `kind` | `LESSON`, `NOT_COVERED`, `CONVERSATION` | must be one of the three |
| `references` | list of `file_number`, `page_number` | must exist in the current materials; repeats removed |

- `LESSON`: explains the materials. If no valid reference is left, the app asks once more, then shows an
  error.
- `NOT_COVERED`: a real question the materials do not answer. References are removed, and the page offers
  a way to ask the lecturer.
- `CONVERSATION`: greetings, thanks and similar, with no lesson content. References are removed and
  nothing else is offered.

## Question draft

**Sent**: rules and the recent chat. **Accepted**: `question`, 1 to 1,000 characters. It is shown to the
student for editing and is never posted automatically. An unusable reply is asked for once more, then an
error is shown.

## Confusion summary

**Sent**: student messages labelled `S1`, `S2`, and so on, with the pages used in the answers. One label
stands for one student ID, even across browsers.

| Field | Type | Check in code |
|---|---|---|
| `title` | short text, up to 80 characters, in the main language of the materials | dropped if empty, or if it contains a student's name, an ID, a student label, or 6 or more words in a row from a message; a longer one is cut to 80 |
| `student_labels` | list | unknown labels removed, different students counted, topic dropped below 3 |
| `pages` | list of `file_number`, `page_number` | must exist |

Student labels are not saved.

## Homework grading (existing feature)

Submissions are labelled `S1`, `S2`, and so on, instead of with names and IDs. Results come back with the
labels, and code matches them to students. Names that students wrote inside their own work cannot be
detected and may still be sent.

## Time limits

Every call has a limit, as listed under Settings in the [data model](../data-model.md).
