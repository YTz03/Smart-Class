from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from classroom.models import (
    Comment,
    CommentReply,
    CommentUpvote,
    LectureSession,
    Poll,
    PollOption,
    PollVote,
)
from classroom.services.errors import (
    DuplicateVoteError,
    NotFoundProblemError,
    PollClosedError,
    ValidationProblemError,
)
from classroom.services.validators import StudentIdentityValidator

POLL_PRESETS = {
    Poll.PresetType.UNDERSTANDING: (
        "How well do you follow the material so far?",
        ["Fully clear", "Mostly clear", "Somewhat confused", "Lost - slow down"],
    ),
    Poll.PresetType.PACE: (
        "How is the pace of the lecture?",
        ["Too slow", "Just right", "Too fast"],
    ),
    Poll.PresetType.ABCD: (
        "Select your answer:",
        ["A", "B", "C", "D"],
    ),
    Poll.PresetType.YESNO: (
        "Yes or No?",
        ["Yes", "No"],
    ),
}


class ClassroomInteractionService:
    @staticmethod
    def post_comment(
        session: LectureSession,
        student_id: str,
        student_name: str,
        category: str,
        body: str,
        is_anonymous_to_peers: bool = False,
    ) -> Comment:
        sid, name = StudentIdentityValidator.validate_id_and_name(
            student_id, student_name
        )
        text = str(body or "").strip()
        cat = str(category or Comment.Category.QUESTION).strip().upper()
        if not text:
            raise ValidationProblemError("Comment body cannot be empty.")
        if cat not in {Comment.Category.QUESTION, Comment.Category.SUGGESTION}:
            raise ValidationProblemError(
                f"Invalid category '{category}'. Allowed: QUESTION, SUGGESTION."
            )
        return Comment.objects.create(
            session=session,
            student_id=sid,
            student_name=name,
            category=cat,
            body=text,
            is_anonymous_to_peers=bool(is_anonymous_to_peers),
            submitted_during_live=session.is_active(),
        )

    @staticmethod
    def post_reply(
        comment: Comment,
        author_role: str,
        author_id: str,
        author_name: str,
        body: str,
        is_anonymous_to_peers: bool = False,
    ) -> CommentReply:
        text = str(body or "").strip()
        role = (
            CommentReply.AuthorRole.LECTURER
            if author_role == CommentReply.AuthorRole.LECTURER
            else CommentReply.AuthorRole.STUDENT
        )
        if role == CommentReply.AuthorRole.STUDENT:
            aid, aname = StudentIdentityValidator.validate_id_and_name(
                author_id, author_name
            )
        else:
            aid = str(author_id or "").strip()
            aname = str(author_name or "").strip()
            if not aid or not aname:
                raise ValidationProblemError("Reply author ID and name are required.")
        if not text:
            raise ValidationProblemError("Reply body cannot be empty.")
        return CommentReply.objects.create(
            comment=comment,
            author_role=role,
            author_id=aid,
            author_name=aname,
            is_anonymous_to_peers=bool(is_anonymous_to_peers)
            if role == CommentReply.AuthorRole.STUDENT
            else False,
            body=text,
        )

    @staticmethod
    def upvote_comment(comment_id: int, student_id: str) -> int:
        sid = StudentIdentityValidator.validate_israeli_id(student_id)
        comment = Comment.objects.filter(pk=comment_id, is_hidden=False).first()
        if comment is None:
            raise NotFoundProblemError(f"Comment {comment_id} was not found.")
        try:
            with transaction.atomic():
                CommentUpvote.objects.create(comment=comment, student_id=sid)
                Comment.objects.filter(pk=comment.pk).update(
                    upvotes=F("upvotes") + 1
                )
        except IntegrityError as exc:
            raise DuplicateVoteError(
                f"Student {sid} has already upvoted this question."
            ) from exc
        return Comment.objects.values_list("upvotes", flat=True).get(pk=comment_id)

    @staticmethod
    def moderate_comment(comment: Comment, action: str) -> Comment | None:
        act = str(action or "").strip().lower()
        if act == "resolve":
            comment.is_resolved = not comment.is_resolved
            comment.save(update_fields=["is_resolved"])
        elif act == "pin":
            comment.is_pinned = not comment.is_pinned
            comment.pinned_at = timezone.now() if comment.is_pinned else None
            comment.save(update_fields=["is_pinned", "pinned_at"])
        elif act == "delete":
            comment.delete()
            return None
        elif act == "hide":
            comment.is_hidden = not comment.is_hidden
            comment.save(update_fields=["is_hidden"])
        else:
            raise ValidationProblemError(
                "Invalid moderation action. Allowed: resolve, pin, delete."
            )
        return comment

    @staticmethod
    def serialize_comments(
        session: LectureSession,
        viewer_is_lecturer: bool = False,
        student_id: str = "",
    ) -> list[dict]:
        qs = session.comments.prefetch_related("replies")
        if viewer_is_lecturer:
            qs = qs.order_by(
                "-is_pinned",
                F("pinned_at").asc(nulls_last=True),
                "-created_at",
                "-id",
            )
        else:
            qs = qs.filter(is_hidden=False)
        sid = StudentIdentityValidator.normalize_id_for_lookup(student_id)
        upvoted_ids: set[int] = set()
        if sid:
            upvoted_ids = set(
                CommentUpvote.objects.filter(
                    comment__session=session, student_id=sid
                ).values_list("comment_id", flat=True)
            )
        items = []
        for c in qs:
            entry = {
                "id": c.id,
                "category": c.category,
                "body": c.body,
                "author_display": c.visible_author(for_lecturer=viewer_is_lecturer),
                "public_author_display": c.visible_author(for_lecturer=False),
                "is_anonymous_to_peers": c.is_anonymous_to_peers,
                "is_pinned": c.is_pinned,
                "is_resolved": c.is_resolved,
                "is_hidden": c.is_hidden,
                "upvotes": c.upvotes,
                "has_upvoted": c.id in upvoted_ids,
                "replies": [
                    {
                        "id": r.id,
                        "author_role": r.author_role,
                        "author_display": r.visible_author(
                            for_lecturer=viewer_is_lecturer
                        ),
                        "public_author_display": r.visible_author(for_lecturer=False),
                        "body": r.body,
                        "created_at": r.created_at.isoformat(),
                    }
                    for r in c.replies.all()
                ],
            }
            if viewer_is_lecturer:
                local_dt = timezone.localtime(c.created_at)
                sub_mode = "LIVE" if c.submitted_during_live else "OFFLINE"
                entry["created_at"] = local_dt.isoformat()
                entry["submitted_at_display"] = local_dt.strftime("%d/%m/%Y %H:%M")
                entry["submitted_session_mode"] = sub_mode
                entry["session_mode"] = sub_mode
            items.append(entry)
        return items

    @classmethod
    def launch_poll(
        cls,
        session: LectureSession,
        preset_type: str = Poll.PresetType.CUSTOM,
        question: str = "",
        options: list[str] | None = None,
        launch_now: bool = True,
    ) -> Poll:
        ptype = str(preset_type or Poll.PresetType.CUSTOM).strip().upper()
        if ptype in POLL_PRESETS:
            default_q, default_opts = POLL_PRESETS[ptype]
            final_question = str(question or "").strip() or default_q
            raw_opts = list(options) if options else default_opts
        elif ptype == Poll.PresetType.CUSTOM:
            final_question = str(question or "").strip()
            raw_opts = list(options or [])
        else:
            raise ValidationProblemError(f"Unsupported poll preset '{preset_type}'.")

        cleaned_opts = [
            str(o).strip() for o in raw_opts if o is not None and str(o).strip()
        ]
        if not final_question:
            raise ValidationProblemError("Poll question cannot be empty.")
        if not (1 <= len(cleaned_opts) <= 6):
            raise ValidationProblemError(
                "Survey polls must have between 1 and 6 non-empty options."
            )

        with transaction.atomic():
            if launch_now:
                session.polls.filter(is_active=True).update(
                    is_active=False, closed_at=timezone.now()
                )
            poll = Poll.objects.create(
                session=session,
                question=final_question,
                preset_type=ptype,
                is_active=bool(launch_now),
            )
            PollOption.objects.bulk_create(
                [PollOption(poll=poll, label=label) for label in cleaned_opts]
            )
        return poll

    @staticmethod
    def close_poll(poll: Poll) -> Poll:
        if poll.is_active:
            poll.is_active = False
            poll.closed_at = timezone.now()
            poll.save(update_fields=["is_active", "closed_at"])
        return poll

    @staticmethod
    def activate_poll(poll: Poll) -> Poll:
        with transaction.atomic():
            poll.session.polls.filter(is_active=True).exclude(pk=poll.pk).update(
                is_active=False, closed_at=timezone.now()
            )
            poll.is_active = True
            poll.closed_at = None
            poll.save(update_fields=["is_active", "closed_at"])
        return poll

    @staticmethod
    def delete_poll(poll: Poll) -> None:
        poll.delete()

    @classmethod
    def serialize_poll(
        cls, poll: Poll, viewer_is_lecturer: bool = False, student_id: str = ""
    ) -> dict:
        sid = StudentIdentityValidator.normalize_id_for_lookup(student_id)
        has_voted = bool(
            sid and PollVote.objects.filter(poll=poll, student_id=sid).exists()
        )
        results_visible = viewer_is_lecturer or (not poll.is_active) or has_voted
        options_qs = list(poll.options.all())
        total = sum(o.vote_count for o in options_qs)

        serialized_opts = []
        for opt in options_qs:
            if results_visible:
                pct = round((opt.vote_count / total) * 100.0, 1) if total > 0 else 0.0
                serialized_opts.append(
                    {
                        "id": opt.id,
                        "label": opt.label,
                        "vote_count": opt.vote_count,
                        "percentage": pct,
                    }
                )
            else:
                serialized_opts.append(
                    {
                        "id": opt.id,
                        "label": opt.label,
                        "vote_count": None,
                        "percentage": None,
                    }
                )

        return {
            "id": poll.id,
            "question": poll.question,
            "preset_type": poll.preset_type,
            "is_active": poll.is_active,
            "has_voted": has_voted,
            "results_visible": results_visible,
            "total_votes": total if results_visible else None,
            "created_at": poll.created_at.isoformat(),
            "closed_at": poll.closed_at.isoformat() if poll.closed_at else None,
            "options": serialized_opts,
        }

    @classmethod
    def cast_vote(cls, poll: Poll, option_id: int, student_id: str) -> dict:
        sid = StudentIdentityValidator.validate_israeli_id(student_id)
        if not poll.is_active:
            raise PollClosedError("This poll has already been closed.")
        option = PollOption.objects.filter(pk=option_id, poll=poll).first()
        if option is None:
            raise NotFoundProblemError(
                f"Option {option_id} does not belong to poll {poll.id}."
            )

        try:
            with transaction.atomic():
                PollVote.objects.create(poll=poll, option=option, student_id=sid)
                PollOption.objects.filter(pk=option.pk).update(
                    vote_count=F("vote_count") + 1
                )
        except IntegrityError as exc:
            raise DuplicateVoteError(
                f"Student {sid} has already voted in this poll."
            ) from exc

        poll.refresh_from_db()
        return cls.serialize_poll(poll, viewer_is_lecturer=False, student_id=sid)
