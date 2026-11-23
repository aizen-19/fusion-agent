"""A stand-in for the Fusion ERP, for development and tests.

Only the response *shapes* are copied from the real ERP source (and confirmed
for credit_summary against the live site). Where the real body is unknown, the
comment says so. Special tokens inject faults so the agent's error handling can
be tested without a real outage.

Run:  python -m fusion_agent.mock_erp.app     (listens on 127.0.0.1:8001)
"""
from __future__ import annotations

from typing import Any

from flask import Flask, Response, jsonify, redirect, request

from fusion_agent.mock_erp.fixtures import (
    ADD_REQUESTS,
    CALENDAR_EVENTS,
    DROP_REQUESTS,
    DROPPABLE,
    IDENTITIES,
    PG_PHD_TOKENS,
    PREREGISTRATION,
    PROFILES,
    REGISTRATION_SEMESTERS,
    REGISTRATIONS,
    REGISTRATIONS_BY_SEMESTER,
    REPLACEMENT_REQUESTS,
    RESULT_ANNOUNCED,
    RESULT_ROWS,
    SUBMITTED_DROPS,
    SWAYAM_REQUESTS,
)

# Reads work, but the write endpoint answers 503 (to test "did it go through?").
WRITE_FAULT_TOKENS = {"token-flaky"}
FAULT_TOKENS = {"token-down", "token-html", "token-redirect", "token-huge"}


def _token() -> str | None:
    header = request.headers.get("Authorization", "")
    if header.startswith("Token "):
        return header[len("Token "):].strip() or None
    return None


def create_app() -> Flask:
    app = Flask(__name__)

    def authenticated() -> str | Response:
        token = _token()
        if token is None or (token not in PROFILES and token not in FAULT_TOKENS
                          and token not in PG_PHD_TOKENS
                          and token not in WRITE_FAULT_TOKENS):
            return Response('{"detail": "Invalid token."}', status=401,
                            mimetype="application/json")
        return token

    @app.get("/examination/api/student/credit_summary/")
    def credit_summary() -> Any:
        token = authenticated()
        if isinstance(token, Response):
            return token
        if token == "token-down":
            return Response('{"detail": "upstream"}', status=503, mimetype="application/json")
        if token == "token-html":
            return Response("<html>login</html>", status=200, mimetype="text/html")
        if token == "token-redirect":
            return redirect("/accounts/login", code=302)
        if token == "token-huge":
            return Response('{"success": true, "pad": "' + "x" * 50_000 + '"}',
                            status=200, mimetype="application/json")

        profile = PROFILES[token]
        if profile is None:
            return jsonify({"success": False, "message": "Student record not found."}), 404
        return jsonify({"success": True, "semesters": profile["semesters"],
                        "programme_category": profile["programme_category"]})

    @app.get("/examination/api/student/result_semesters/")
    def result_semesters() -> Any:
        token = authenticated()
        if isinstance(token, Response):
            return token
        if token in FAULT_TOKENS:
            return Response('{"detail": "upstream"}', status=503, mimetype="application/json")
        rows = RESULT_ROWS.get(token, {})
        return jsonify({"success": True, "semesters": [
            {"semester_no": no, "semester_type": row[0], "label": f"Semester {no}"}
            for no, row in sorted(rows.items()) if row is not None]})

    @app.post("/examination/api/check_result/")
    def check_result() -> Any:
        # Real ERP: always the signed-in user's own result; a semester that is not
        # announced answers 200 with success false.
        token = authenticated()
        if isinstance(token, Response):
            return token
        if token in FAULT_TOKENS:
            return Response('{"detail": "upstream"}', status=503, mimetype="application/json")
        body = request.get_json(silent=True) or {}
        number, kind = body.get("semester_no"), body.get("semester_type")
        if number is None or kind is None:
            return jsonify({"success": False,
                            "message": "semester_no and semester_type are required."}), 400
        row = RESULT_ROWS.get(token, {}).get(number)
        if row is None or row[0] != kind or number not in RESULT_ANNOUNCED.get(token, set()):
            return jsonify({"success": False, "message": "Results not announced yet."})
        return jsonify({"success": True, "spi": row[1], "cpi": row[2], "su": row[3],
                        "tu": row[4], "student_info": {"roll_number": IDENTITIES[token]["roll_no"]},
                        "courses": []})

    @app.get("/academic-procedures/api/stu/current_courseregistration/")
    def current_registration() -> Any:
        # Real ERP: student role only, always the caller's own current semester.
        token = authenticated()
        if isinstance(token, Response):
            return token
        if token in FAULT_TOKENS:
            return Response('{"detail": "upstream"}', status=503, mimetype="application/json")
        if token == "token-staff":
            return jsonify({"error": "Permission denied: one of ['student'] required"}), 403
        wanted = request.args.get("semester")
        if wanted is not None:
            if not wanted.isdigit() or int(wanted) > 8:
                return jsonify({"error": "Semester not found."}), 404
            number = int(wanted)
            return jsonify(REGISTRATIONS_BY_SEMESTER.get((token, number), {
                "reg_data": [], "sem_no": wanted,
                "semester_type": request.args.get("semester_type", "")}))
        return jsonify(REGISTRATIONS.get(token, {"reg_data": [], "sem_no": 1,
                                                 "semester_type": "Odd Semester"}))

    def student_only(token: str, *, block_pg: bool) -> Response | None:
        """The ERP's role_required(['student']) and block_pg_phd, as 403 answers."""
        if token == "token-html":
            return Response("<html>login</html>", status=200, mimetype="text/html")
        if token in FAULT_TOKENS:
            return Response('{"detail": "upstream"}', status=503, mimetype="application/json")
        if token == "token-staff":
            return Response('{"error": "Permission denied: one of [\'student\'] required"}',
                            status=403, mimetype="application/json")
        if block_pg and token in PG_PHD_TOKENS:
            return Response('{"error": "Not available for PG/PhD students"}', status=403,
                            mimetype="application/json")
        return None

    @app.get("/academic-procedures/api/stu/calendar/student/")
    def calendar() -> Any:
        token = authenticated()
        if isinstance(token, Response):
            return token
        return student_only(token, block_pg=False) or jsonify(
            {"calendar_events": sorted(CALENDAR_EVENTS, key=lambda e: e["from_date"])})

    def request_list(source: dict[str, list[dict[str, Any]]]) -> Any:
        token = authenticated()
        if isinstance(token, Response):
            return token
        return student_only(token, block_pg=True) or jsonify(source.get(token, []))

    @app.get("/academic-procedures/api/stu/preregistration/")
    def preregistration() -> Any:
        token = authenticated()
        if isinstance(token, Response):
            return token
        return student_only(token, block_pg=True) or jsonify(PREREGISTRATION.get(token, []))

    @app.get("/academic-procedures/api/stu/swayam/requests/")
    def swayam_requests() -> Any:
        token = authenticated()
        if isinstance(token, Response):
            return token
        return student_only(token, block_pg=True) or jsonify(
            {"requests": SWAYAM_REQUESTS.get(token, [])})

    @app.get("/academic-procedures/api/stu/course_reg/semesters/")
    def registration_semesters() -> Any:
        token = authenticated()
        if isinstance(token, Response):
            return token
        return student_only(token, block_pg=False) or jsonify(
            {"success": True, "semesters": REGISTRATION_SEMESTERS.get(token, [])})

    @app.get("/academic-procedures/api/stu/drop-requests/")
    def drop_requests() -> Any:
        return request_list(DROP_REQUESTS)

    @app.get("/academic-procedures/api/stu/add-requests/")
    def add_requests() -> Any:
        return request_list(ADD_REQUESTS)

    @app.get("/academic-procedures/api/stu/replacement-requests/")
    def replacement_requests() -> Any:
        return request_list(REPLACEMENT_REQUESTS)

    @app.get("/academic-procedures/api/stu/registrations_drop/")
    def registrations_for_drop() -> Any:
        token = authenticated()
        if isinstance(token, Response):
            return token
        return student_only(token, block_pg=True) or jsonify(DROPPABLE.get(token, []))

    @app.post("/academic-procedures/api/stu/drop-course/")
    def drop_course() -> Any:
        # Real ERP: creates a PENDING request for one of the caller's own registrations.
        token = authenticated()
        if isinstance(token, Response):
            return token
        refused = student_only(token, block_pg=True)
        if refused is not None:
            return refused
        if token in WRITE_FAULT_TOKENS:
            return Response('{"detail": "upstream"}', status=503, mimetype="application/json")
        body = request.get_json(silent=True) or {}
        reg_id = body.get("registration_id")
        if not reg_id:
            return jsonify({"error": "registration_id is required"}), 400
        mine = {r["id"]: r for r in DROPPABLE.get(token, [])}
        if not isinstance(reg_id, int) or reg_id not in mine:
            return jsonify({"error": "Course registration not found or does not belong "
                                     "to you"}), 404
        if any(d["registration_id"] == reg_id for d in SUBMITTED_DROPS):
            return jsonify({"error": "Drop request already pending for this slot"}), 400
        SUBMITTED_DROPS.append({"applicant": IDENTITIES[token]["roll_no"],
                                "registration_id": reg_id, "course": mine[reg_id]["course"]})
        return jsonify({"status": "pending", "request_id": len(SUBMITTED_DROPS),
                        "registration_id": reg_id,
                        "message": "Drop request submitted successfully. Waiting for "
                                   "Academic approval."}), 201

    @app.get("/api/auth/me")
    def me() -> Any:
        token = authenticated()
        if isinstance(token, Response):
            return token
        who = IDENTITIES.get(token)
        if who is None:
            return Response('{"detail": "upstream"}', status=503, mimetype="application/json")
        return jsonify({
            "designation_info": who["designation_info"], "name": who["name"],
            "roll_no": who["roll_no"], "accessible_modules": {},
            "last_selected_role": who["last_selected_role"],
            "must_complete_profile": False, "plugged_navigation": {},
        })

    @app.get("/api/profile/")
    def profile() -> Any:
        token = authenticated()
        if isinstance(token, Response):
            return token
        who = IDENTITIES.get(token)
        if who is None:
            return Response('{"detail": "upstream"}', status=503, mimetype="application/json")
        return jsonify({
            # The real serializer also returns date_of_birth, address and phone_no;
            # they are included here so tests can prove the tool drops them.
            "profile": {"id": who["roll_no"], "user_type": who["user_type"],
                        "department": {"id": 1, "name": who["department"]},
                        "title": "Mr.", "sex": "F", "date_of_birth": "2003-01-01",
                        "address": "1 Example Road", "phone_no": 9999999999,
                        "about_me": who["about_me"]},
            "semester_no": who["semester_no"], "programme_type": who["programme_type"],
            "skills": [], "education": [],
        })

    @app.get("/api/notification/unread-count/")
    def unread() -> Any:
        token = authenticated()
        if isinstance(token, Response):
            return token
        who = IDENTITIES.get(token)
        if who is None:
            return Response('{"detail": "upstream"}', status=503, mimetype="application/json")
        return jsonify({"count": who["unread"]})

    @app.get("/academic-procedures/api/acad/pending-counts/")
    def pending_counts() -> Any:
        # Real ERP: restricted to academic-admin roles, so students get 403.
        # The exact 403 body is not confirmed; the agent must not depend on it.
        token = authenticated()
        if isinstance(token, Response):
            return token
        return jsonify({"detail": "You do not have permission to perform this action."}), 403

    return app


if __name__ == "__main__":
    import os

    # Bind to all interfaces only inside a container, where it is the only way in.
    create_app().run(host=os.environ.get("MOCK_ERP_HOST", "127.0.0.1"), port=8001)
