"""Asking the lecturer: FR-009, FR-016 to FR-018 and SC-007."""

import datetime
import json
import threading
import uuid
from unittest.mock import MagicMock

import pytest
from django.db import connection
from django.test import Client
from django.utils import timezone

from classroom import testing
from classroom.models import Comment, TutorConversation, TutorMessage
from classroom.services import (
    ClassroomInteractionService,
    LessonClosingService,
    TutorDraftNotAvailableError,
    TutorService,
)
from classroom.test_ai_tutor import (
    DANA,
    DANA_NAME,
    NOAM,
    NOAM_NAME,
    add_file,
    ask,
    browser_key,
    calls,
    chat_url,
    make_pending,
    reply,
    run_in_threads,
    set_browser_key,
    set_used,
    used,
)

QUESTION = "Could you explain again why encapsulation hides data?"


def question(text=QUESTION):
    response = MagicMock()
    response.text = json.dumps({"question": text})
    return response


def post(client, url, payload):
    return client.post(url, data=json.dumps(payload), content_type="application/json")


def draft(client, session, request_id=None):
    return post(client, chat_url(session) + "draft/", {"request_id": str(request_id or uuid.uuid4())})


def approve(client, session, draft_id, body=QUESTION, anonymous=False, name=DANA_NAME):
    return post(
        client,
        chat_url(session) + "draft/approve/",
        {
            "draft_id": draft_id,
            "body": body,
            "is_anonymous_to_peers": anonymous,
            "student_name": name,
        },
    )


def new_draft_id(client, session) -> str:
    response = draft(client, session)
    assert response.status_code == 201, response.content
    return response.json()["draft_id"]


@pytest.fixture
def session(course_session):
    lesson = course_session[1]
    add_file(lesson)
    return lesson


@pytest.fixture
def dana():
    return testing.student_client(DANA, DANA_NAME)


@pytest.fixture
def gemini(fake_gemini):
    def answer(**kwargs):
        schema = kwargs["config"].response_schema
        return question() if schema.__name__ == "TutorDraftSchema" else reply()

    fake_gemini.models.generate_content.side_effect = answer
    return fake_gemini


@pytest.fixture
def chat(session, dana, gemini):
    """Dana has asked one question, so a draft can be made."""
    assert ask(dana, session).status_code == 201
    return session


# --- drafting ----------------------------------------------------------------


@pytest.mark.django_db
def test_a_draft_is_suggested_counted_and_nothing_is_posted(chat, dana):
    response = draft(dana, chat)

    assert response.status_code == 201
    data = response.json()
    assert data["body"] == QUESTION and data["remaining_today"] == 28
    conversation = TutorConversation.objects.get()
    assert str(conversation.draft_id) == data["draft_id"]
    assert conversation.pending_request_id is None
    assert used() == 2
    assert TutorMessage.objects.count() == 2  # the draft text is not stored
    assert not Comment.objects.exists()


@pytest.mark.django_db
def test_draft_prompt_has_the_chat_and_no_identity(chat, dana, gemini):
    draft(dana, chat)

    sent = calls(gemini)[-1].kwargs
    text = sent["contents"] + str(sent["config"].system_instruction)
    assert "What is encapsulation?" in sent["contents"]
    assert "Think of a box with a lid." in sent["contents"]
    for secret in (DANA, DANA_NAME, *DANA_NAME.split()):
        assert secret not in text


@pytest.mark.django_db
def test_a_draft_needs_a_chat(session, dana, gemini):
    for client in (dana, testing.student_client(NOAM)):
        response = draft(client, session)
        assert response.status_code == 422
    dana.get(chat_url(session))
    assert draft(dana, session).status_code == 422
    assert used() == 0 and not calls(gemini)


@pytest.mark.django_db
def test_draft_request_checks_access_and_input(chat, dana):
    assert draft(Client(), chat).status_code == 403
    assert draft(testing.student_client("318920402"), chat).status_code == 403
    url = chat_url(chat) + "draft/"
    assert post(dana, url, {"request_id": "nope"}).status_code == 422
    assert post(dana, url, []).status_code == 422
    assert dana.get(url).status_code == 405


@pytest.mark.django_db
def test_draft_in_a_closed_lesson_is_refused(chat, dana):
    chat.close_session()

    response = draft(dana, chat)

    assert response.json()["error_code"] == "TUTOR_LESSON_CLOSED"
    assert used() == 1


@pytest.mark.django_db
def test_daily_limit_applies_to_drafts(chat, dana):
    set_used(30)

    response = draft(dana, chat)

    assert response.status_code == 429 and used() == 30


@pytest.mark.django_db
@pytest.mark.parametrize(
    "failure", [RuntimeError("boom"), question(""), question("x" * 1001)]
)
def test_ai_failure_is_refunded_and_keeps_the_earlier_draft(chat, dana, gemini, failure):
    earlier = new_draft_id(dana, chat)

    def fail(**kwargs):
        if isinstance(failure, Exception):
            raise failure
        return failure

    gemini.models.generate_content.side_effect = fail
    response = draft(dana, chat)

    assert response.status_code == 503
    assert response.json()["error_code"] == "GEMINI_UNAVAILABLE"
    assert used() == 2
    conversation = TutorConversation.objects.get()
    assert str(conversation.draft_id) == earlier
    assert conversation.pending_request_id is None


@pytest.mark.django_db
def test_longest_draft_is_accepted_after_one_bad_reply(chat, dana, gemini):
    gemini.models.generate_content.side_effect = [question("  "), question("x" * 1000)]

    assert draft(dana, chat).json()["body"] == "x" * 1000
    assert used() == 2


@pytest.mark.django_db
def test_a_new_draft_replaces_the_previous_one(chat, dana):
    request_id = uuid.uuid4()
    first = draft(dana, chat, request_id).json()["draft_id"]
    # The text is not stored, so a repeated request is a new, counted draft.
    second = draft(dana, chat, request_id)

    assert second.status_code == 201 and second.json()["draft_id"] != first
    assert used() == 3
    old = approve(dana, chat, first)
    assert old.json()["error_code"] == "TUTOR_DRAFT_NOT_AVAILABLE"
    assert not Comment.objects.exists()
    assert approve(dana, chat, second.json()["draft_id"]).status_code == 201


@pytest.mark.django_db
def test_an_unfinished_request_blocks_a_draft_until_it_expires(session, dana, gemini):
    conversation = make_pending(session, dana, age_seconds=5)
    TutorMessage.objects.create(
        conversation=conversation, role="STUDENT", request_id=uuid.uuid4(), body="why?"
    )
    set_used(4)

    assert draft(dana, session).json()["error_code"] == "TUTOR_ANSWER_IN_PROGRESS"
    assert used() == 4

    TutorConversation.objects.update(
        pending_since=timezone.now() - datetime.timedelta(seconds=61)
    )
    assert draft(dana, session).status_code == 201
    assert used() == 4  # one returned, one reserved


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("action", ["close", "delete"])
def test_closing_or_deleting_during_a_draft(chat, dana, gemini, action):
    def meanwhile(**kwargs):
        assert not connection.in_atomic_block
        if action == "close":
            LessonClosingService.close(chat)
        else:
            assert dana.delete(chat_url(chat)).status_code == 204
        return question()

    gemini.models.generate_content.side_effect = meanwhile
    response = draft(dana, chat)

    assert response.status_code == 409
    assert response.json()["error_code"] == (
        "TUTOR_LESSON_CLOSED" if action == "close" else "CONFLICT"
    )
    assert used() == 1 and not TutorConversation.objects.exists()


# --- approval ----------------------------------------------------------------


@pytest.mark.django_db
def test_the_edited_text_is_posted_once_to_qa(chat, dana):
    draft_id = new_draft_id(dana, chat)
    edited = "My own wording:\nwhy hide the data? למה?"

    response = approve(dana, chat, draft_id, edited)
    again = approve(dana, chat, draft_id, edited)

    assert response.status_code == 201
    comment = Comment.objects.get()
    assert response.json() == {"id": comment.pk}
    assert comment.body == edited
    assert (comment.student_id, comment.student_name) == (DANA, DANA_NAME)
    assert comment.category == Comment.Category.QUESTION
    assert comment.submitted_during_live and not comment.is_anonymous_to_peers
    assert again.status_code == 409
    assert again.json()["error_code"] == "TUTOR_DRAFT_NOT_AVAILABLE"
    assert TutorConversation.objects.get().draft_id is None
    assert used() == 2  # approving is not a message
    # Classmates see an ordinary question, with nothing about the tutor.
    [seen] = ClassroomInteractionService.serialize_comments(chat, student_id=NOAM)
    assert seen["body"] == edited and seen["author_display"] == DANA_NAME
    assert not any("tutor" in key or "ai" == key for key in seen)


@pytest.mark.django_db
def test_anonymous_to_classmates_but_not_to_the_lecturer(chat, dana):
    approve(dana, chat, new_draft_id(dana, chat), anonymous=True)

    comment = Comment.objects.get()
    assert comment.is_anonymous_to_peers
    assert DANA_NAME not in comment.visible_author(for_lecturer=False)
    assert DANA_NAME in comment.visible_author(for_lecturer=True)


@pytest.mark.django_db
def test_a_bad_text_or_name_is_refused_and_the_draft_stays(chat, dana):
    draft_id = new_draft_id(dana, chat)

    for body in ("", "   ", "\x00", None, 5):
        assert approve(dana, chat, draft_id, body).status_code == 422
    assert approve(dana, chat, draft_id, name="").status_code == 422
    assert approve(dana, chat, "nope").status_code == 422
    assert not Comment.objects.exists()

    # Like Q&A, there is no length limit, and unstorable characters are dropped.
    assert approve(dana, chat, draft_id, "a\x00" + "b" * 5000).status_code == 201
    assert Comment.objects.get().body == "a" + "b" * 5000


@pytest.mark.django_db
def test_another_student_or_browser_cannot_approve(chat, dana):
    draft_id = new_draft_id(dana, chat)
    noam = testing.student_client(NOAM, NOAM_NAME)
    noam_with_key = set_browser_key(testing.student_client(NOAM, NOAM_NAME), browser_key(dana))

    for client in (noam, noam_with_key, testing.student_client(DANA, DANA_NAME)):
        response = approve(client, chat, draft_id)
        assert response.json()["error_code"] == "TUTOR_DRAFT_NOT_AVAILABLE"
    assert approve(Client(), chat, draft_id).status_code == 403
    assert not Comment.objects.exists()
    assert approve(dana, chat, draft_id).status_code == 201


@pytest.mark.django_db
def test_closing_loses_the_draft_and_keeps_posted_questions(chat, dana):
    approve(dana, chat, new_draft_id(dana, chat))
    draft_id = new_draft_id(dana, chat)

    LessonClosingService.close(chat)
    closed = approve(dana, chat, draft_id)
    LessonClosingService.open(chat)
    reopened = approve(dana, chat, draft_id)

    assert closed.json()["error_code"] == "TUTOR_LESSON_CLOSED"
    assert reopened.json()["error_code"] == "TUTOR_DRAFT_NOT_AVAILABLE"
    assert Comment.objects.count() == 1


@pytest.mark.django_db
def test_deleting_the_chat_loses_the_draft(chat, dana, gemini):
    draft_id = new_draft_id(dana, chat)

    dana.delete(chat_url(chat))
    assert approve(dana, chat, draft_id).status_code == 409
    ask(dana, chat)
    assert approve(dana, chat, draft_id).status_code == 409
    assert not Comment.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_two_approvals_at_once_post_once(chat, dana):
    draft_id = uuid.UUID(new_draft_id(dana, chat))
    key = browser_key(dana)
    barrier = threading.Barrier(2)

    def send(index):
        barrier.wait(timeout=10)
        try:
            TutorService.approve_draft(chat, DANA, key, draft_id, DANA_NAME, QUESTION, False)
            return "posted"
        except TutorDraftNotAvailableError:
            return "refused"

    assert sorted(run_in_threads(send, 2)) == ["posted", "refused"]
    assert Comment.objects.count() == 1


@pytest.mark.django_db
def test_draft_and_approval_need_a_csrf_token(chat, dana):
    draft_id = new_draft_id(dana, chat)
    strict = Client(enforce_csrf_checks=True)
    strict.cookies = dana.cookies

    assert draft(strict, chat).status_code == 403
    assert approve(strict, chat, draft_id).status_code == 403
    assert not Comment.objects.exists() and used() == 2

    strict.get(chat_url(chat))
    response = strict.post(
        chat_url(chat) + "draft/approve/",
        data=json.dumps({"draft_id": draft_id, "body": QUESTION, "student_name": DANA_NAME}),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=strict.cookies["csrftoken"].value,
    )
    assert response.status_code == 201


@pytest.mark.django_db
def test_the_page_offers_to_ask_the_lecturer(session, dana):
    page = dana.get(f"/s/{session.session_code}/")
    html = page.content.decode()

    assert "Still confused? Ask the lecturer" in html
    assert "Nothing is posted until you press Post question." in html
    assert html.count("Post Anonymously to Peers (Lecturer still sees ID)") == 2
