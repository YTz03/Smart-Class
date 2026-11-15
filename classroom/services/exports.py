import csv
import io
import openpyxl
from openpyxl.styles import Font, PatternFill

from classroom.models import AttendanceRecord, Course, CourseRosterEntry, LectureSession


class SpreadsheetExportService:
    @staticmethod
    def _collect_session_data(session: LectureSession) -> tuple[list[list[str]], dict]:
        roster_entries = list(
            CourseRosterEntry.objects.filter(course=session.course).order_by(
                "full_name", "student_id"
            )
        )
        records = list(
            AttendanceRecord.objects.filter(session=session)
            .exclude(approval_status=AttendanceRecord.ApprovalStatus.REJECTED)
            .order_by("checked_in_at", "student_id")
        )
        record_map = {rec.student_id: rec for rec in records}
        roster_ids = {entry.student_id for entry in roster_entries}

        rows: list[list[str]] = []
        present_count = 0
        late_count = 0
        absent_count = 0
        pending_count = 0

        for entry in roster_entries:
            rec = record_map.get(entry.student_id)
            if rec is None:
                absent_count += 1
                rows.append(
                    [
                        entry.student_id,
                        entry.full_name,
                        "Enrolled",
                        AttendanceRecord.Status.ABSENT,
                        AttendanceRecord.ApprovalStatus.APPROVED,
                        "-",
                        "-",
                    ]
                )
            else:
                if rec.status == AttendanceRecord.Status.PRESENT:
                    present_count += 1
                elif rec.status == AttendanceRecord.Status.LATE:
                    late_count += 1
                else:
                    absent_count += 1
                rows.append(
                    [
                        rec.student_id,
                        rec.student_name,
                        "Enrolled",
                        rec.status,
                        rec.approval_status,
                        rec.check_in_method,
                        rec.checked_in_at.strftime("%Y-%m-%d %H:%M:%S"),
                    ]
                )

        # Include non-rejected walk-ins not present in roster
        for rec in records:
            if rec.student_id in roster_ids:
                continue
            if rec.status == AttendanceRecord.Status.PRESENT:
                present_count += 1
            elif rec.status == AttendanceRecord.Status.LATE:
                late_count += 1
            if rec.approval_status == AttendanceRecord.ApprovalStatus.PENDING:
                pending_count += 1
                roster_label = "Pending Approval (Not on Roster)"
            else:
                roster_label = "Approved Walk-In (Not on Roster)"
            rows.append(
                [
                    rec.student_id,
                    rec.student_name,
                    roster_label,
                    rec.status,
                    rec.approval_status,
                    rec.check_in_method,
                    rec.checked_in_at.strftime("%Y-%m-%d %H:%M:%S"),
                ]
            )

        effective_photo = session.effective_headcount()
        gap = session.qr_vs_photo_gap()
        summary = {
            "Date": session.session_date.isoformat(),
            "Course": f"{session.course.code} - {session.course.title}",
            "Session Title": session.title,
            "Session Code": session.session_code,
            "Total Enrolled": len(roster_entries),
            "Present": present_count,
            "Late": late_count,
            "Absent": absent_count,
            "Pending (Not on Roster)": pending_count,
            "Checked-In Total": session.checked_in_count(),
            "Photo Headcount": str(effective_photo) if effective_photo is not None else "Not Captured",
            "QR vs. Photo Match Gap": str(gap) if gap is not None else "N/A",
        }
        return rows, summary

    @classmethod
    def export_session_csv(cls, session: LectureSession) -> bytes:
        rows, summary = cls._collect_session_data(session)
        output = io.StringIO()
        output.write("\ufeff")
        writer = csv.writer(output)
        writer.writerow(
            [
                "Student ID",
                "Full Name",
                "Roster Status",
                "Attendance Status",
                "Approval Status",
                "Check-In Method",
                "Checked In At",
            ]
        )
        writer.writerows(rows)
        writer.writerow([])
        writer.writerow(["Session Summary", "Value"])
        for k, v in summary.items():
            writer.writerow([k, v])
        return output.getvalue().encode("utf-8")

    @classmethod
    def export_session_xlsx(cls, session: LectureSession) -> bytes:
        rows, summary = cls._collect_session_data(session)
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = f"Session {session.session_code}"[:31]

        header_font = Font(bold=True, color="FFFFFF")
        header_fill = PatternFill("solid", fgColor="1E3A5F")
        headers = [
            "Student ID",
            "Full Name",
            "Roster Status",
            "Attendance Status",
            "Approval Status",
            "Check-In Method",
            "Checked In At",
        ]
        ws.append(headers)
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.font = header_font
            cell.fill = header_fill

        pending_fill = PatternFill("solid", fgColor="FFF3CD")
        for row in rows:
            ws.append(row)
            if "Pending" in row[2] or row[4] == AttendanceRecord.ApprovalStatus.PENDING:
                for col_idx in range(1, len(headers) + 1):
                    ws.cell(row=ws.max_row, column=col_idx).fill = pending_fill

        ws.append([])
        summary_start = ws.max_row + 1
        ws.append(["Session Summary", "Value"])
        ws.cell(row=summary_start, column=1).font = Font(bold=True)
        ws.cell(row=summary_start, column=2).font = Font(bold=True)
        for k, v in summary.items():
            ws.append([k, v])

        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    @classmethod
    def _collect_course_matrix(cls, course: Course) -> tuple[list[str], list[list[str]], list[LectureSession]]:
        sessions = list(
            course.sessions.order_by("session_date", "started_at")
        )
        roster_entries = list(
            course.roster_entries.order_by("full_name", "student_id")
        )
        records = list(
            AttendanceRecord.objects.filter(session__course=course)
            .exclude(approval_status=AttendanceRecord.ApprovalStatus.REJECTED)
            .select_related("session")
        )
        by_student_session: dict[tuple[str, int], AttendanceRecord] = {}
        walk_ins: dict[str, str] = {}
        roster_ids = {entry.student_id for entry in roster_entries}

        for rec in records:
            by_student_session[(rec.student_id, rec.session_id)] = rec
            if rec.student_id not in roster_ids and rec.student_id not in walk_ins:
                walk_ins[rec.student_id] = rec.student_name

        headers = (
            ["Student ID", "Full Name", "Roster Status"]
            + [f"{s.session_code} ({s.session_date.isoformat()})" for s in sessions]
            + ["Attended", "Attendance %"]
        )
        rows: list[list[str]] = []

        def _build_student_row(sid: str, name: str, roster_label: str) -> list[str]:
            attended = 0
            session_cells: list[str] = []
            for s in sessions:
                rec = by_student_session.get((sid, s.id))
                if rec is None:
                    session_cells.append(AttendanceRecord.Status.ABSENT)
                else:
                    is_present_like = rec.status in (
                        AttendanceRecord.Status.PRESENT,
                        AttendanceRecord.Status.LATE,
                    )
                    if is_present_like:
                        attended += 1
                    cell_val = rec.status
                    if rec.approval_status == AttendanceRecord.ApprovalStatus.PENDING:
                        cell_val = f"{rec.status} (Pending)"
                    session_cells.append(cell_val)
            pct = f"{round((attended / len(sessions)) * 100.0, 1)}%" if sessions else "0.0%"
            return [sid, name, roster_label, *session_cells, str(attended), pct]

        for entry in roster_entries:
            rows.append(_build_student_row(entry.student_id, entry.full_name, "Enrolled"))
        for sid, name in sorted(walk_ins.items()):
            rows.append(_build_student_row(sid, name, "Pending/Walk-In (Not on Roster)"))

        return headers, rows, sessions

    @classmethod
    def export_course_matrix_csv(cls, course: Course) -> bytes:
        headers, rows, sessions = cls._collect_course_matrix(course)
        output = io.StringIO()
        output.write("\ufeff")
        writer = csv.writer(output)
        writer.writerow(headers)
        writer.writerows(rows)
        writer.writerow([])
        writer.writerow(["Session Summary", "Session Code", "Date", "Checked-In", "Photo Headcount", "Gap"])
        for s in sessions:
            hc = s.effective_headcount()
            gap = s.qr_vs_photo_gap()
            writer.writerow([
                s.title,
                s.session_code,
                s.session_date.isoformat(),
                s.checked_in_count(),
                str(hc) if hc is not None else "Not Captured",
                str(gap) if gap is not None else "N/A",
            ])
        return output.getvalue().encode("utf-8")

    @classmethod
    def export_course_matrix_xlsx(cls, course: Course) -> bytes:
        headers, rows, sessions = cls._collect_course_matrix(course)
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = f"{course.code} Matrix"[:31]

        header_font = Font(bold=True, color="FFFFFF")
        header_fill = PatternFill("solid", fgColor="1E3A5F")
        ws.append(headers)
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.font = header_font
            cell.fill = header_fill

        for row in rows:
            ws.append(row)

        ws.append([])
        ws.append(["Session", "Code", "Date", "Checked-In", "Photo Headcount", "QR vs Photo Gap"])
        ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
        for s in sessions:
            hc = s.effective_headcount()
            gap = s.qr_vs_photo_gap()
            ws.append([
                s.title,
                s.session_code,
                s.session_date.isoformat(),
                s.checked_in_count(),
                str(hc) if hc is not None else "Not Captured",
                str(gap) if gap is not None else "N/A",
            ])

        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()
