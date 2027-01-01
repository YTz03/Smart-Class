import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from classroom.models import Course, LectureSession


@pytest.mark.django_db
def test_lecturer_hud_requires_login(client):
    """Verify anonymous users are redirected to login when accessing the HUD.

    - Sent to: classroom.views.lecturer_hud_view
    - Input: Unauthenticated GET /lecturer/sessions/HUD001/hud/
    - Expected Output: 302 redirect to /accounts/login/
    """
    User = get_user_model()
    lecturer = User.objects.create_user(username="hud_prof", password="pw")
    course = Course.objects.create(lecturer=lecturer, code="CS101", title="Intro")
    session = LectureSession.objects.create(
        course=course, session_code="HUD001", title="Week 1"
    )

    resp = client.get(reverse("lecturer_hud", args=[session.session_code]))
    assert resp.status_code == 302
    assert "/accounts/login/" in resp.url


@pytest.mark.django_db
def test_lecturer_hud_renders_for_owner(client):
    """Verify the course lecturer can load the HUD template with core controls.

    - Sent to: classroom.views.lecturer_hud_view
    - Input: Authenticated owner GET /lecturer/sessions/HUD002/hud/
    - Expected Output: 200 OK containing hud-orb, q-alert-btn, and session code
    """
    User = get_user_model()
    lecturer = User.objects.create_user(username="hud_owner", password="pw")
    course = Course.objects.create(lecturer=lecturer, code="CS102", title="Systems")
    session = LectureSession.objects.create(
        course=course, session_code="HUD002", title="Week 2"
    )

    client.force_login(lecturer)
    resp = client.get(reverse("lecturer_hud", args=[session.session_code]))
    assert resp.status_code == 200
    html = resp.content.decode("utf-8")
    assert "hud-orb" in html
    assert "q-alert-btn" in html
    assert "HUD002" in html


@pytest.mark.django_db
def test_lecturer_hud_blocks_other_lecturer(client):
    """Verify another lecturer cannot open someone else's session HUD.

    - Sent to: classroom.views.lecturer_hud_view
    - Input: Authenticated non-owner GET /lecturer/sessions/HUD003/hud/
    - Expected Output: 404 Not Found
    """
    User = get_user_model()
    owner = User.objects.create_user(username="owner_prof", password="pw")
    other = User.objects.create_user(username="other_prof", password="pw")
    course = Course.objects.create(lecturer=owner, code="CS103", title="Networks")
    session = LectureSession.objects.create(
        course=course, session_code="HUD003", title="Week 3"
    )

    client.force_login(other)
    resp = client.get(reverse("lecturer_hud", args=[session.session_code]))
    assert resp.status_code == 404
