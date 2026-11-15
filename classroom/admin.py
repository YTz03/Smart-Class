from django.contrib import admin
from .models import (
    AttendanceRecord,
    Comment,
    CommentReply,
    Course,
    CourseRosterEntry,
    HomeworkAssignment,
    HomeworkSubmission,
    LectureSession,
    Poll,
    PollOption,
    PollVote,
)

admin.site.register(Course)
admin.site.register(CourseRosterEntry)
admin.site.register(LectureSession)
admin.site.register(AttendanceRecord)
admin.site.register(Comment)
admin.site.register(CommentReply)
admin.site.register(Poll)
admin.site.register(PollOption)
admin.site.register(PollVote)
admin.site.register(HomeworkAssignment)
admin.site.register(HomeworkSubmission)
