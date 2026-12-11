def test_separate_registration_login_and_role_isolation(client):
    # Register student
    s_res = client.post(
        "/api/v1/auth/student/register",
        json={
            "email": "student1@example.com",
            "password": "Password123!",
            "full_name": "Alice Student",
            "education_level": "Grade 12",
            "curriculum": "CBSE",
            "course": "Science",
        },
    )
    assert s_res.status_code == 201
    student_token = s_res.json()["access_token"]
    student_id = s_res.json()["user"]["id"]

    # Student cannot log in on parent login endpoint
    bad_login = client.post(
        "/api/v1/auth/parent/login",
        json={"email": "student1@example.com", "password": "Password123!"},
    )
    assert bad_login.status_code == 403

    # Fetch student profile & link code
    prof_res = client.get(
        "/api/v1/student/profile",
        headers={"Authorization": f"Bearer {student_token}"},
    )
    assert prof_res.status_code == 200
    link_code = prof_res.json()["link_code"]
    assert link_code.startswith("EL-")

    # Register an unlinked parent
    p_unlinked = client.post(
        "/api/v1/auth/parent/register",
        json={
            "email": "unlinked_parent@example.com",
            "password": "Password123!",
            "full_name": "Stranger Parent",
        },
    )
    assert p_unlinked.status_code == 201
    unlinked_token = p_unlinked.json()["access_token"]

    # Unlinked parent cannot access student report
    forbidden_report = client.get(
        f"/api/v1/parent/students/{student_id}/report",
        headers={"Authorization": f"Bearer {unlinked_token}"},
    )
    assert forbidden_report.status_code == 403

    # Parent cannot access student-only endpoints
    forbidden_student_route = client.get(
        "/api/v1/student/home",
        headers={"Authorization": f"Bearer {unlinked_token}"},
    )
    assert forbidden_student_route.status_code == 403

    # Register linked parent using link_code
    p_linked = client.post(
        "/api/v1/auth/parent/register",
        json={
            "email": "parent1@example.com",
            "password": "Password123!",
            "full_name": "Bob Parent",
            "student_link_code": link_code,
        },
    )
    assert p_linked.status_code == 201
    linked_token = p_linked.json()["access_token"]

    # Linked parent can view student report
    ok_report = client.get(
        f"/api/v1/parent/students/{student_id}/report",
        headers={"Authorization": f"Bearer {linked_token}"},
    )
    assert ok_report.status_code == 200
    assert ok_report.json()["overview"]["full_name"] == "Alice Student"


def test_cross_student_data_isolation(client):
    s1 = client.post(
        "/api/v1/auth/student/register",
        json={"email": "s1@example.com", "password": "Password123!", "full_name": "Student One"},
    ).json()["access_token"]
    s2 = client.post(
        "/api/v1/auth/student/register",
        json={"email": "s2@example.com", "password": "Password123!", "full_name": "Student Two"},
    ).json()["access_token"]

    subj = client.post(
        "/api/v1/student/subjects",
        headers={"Authorization": f"Bearer {s1}"},
        json={"name": "Physics", "is_weak": True},
    )
    assert subj.status_code == 201
    subj_id = subj.json()["id"]

    # Student 2 cannot modify or delete Student 1's subject
    patch_res = client.patch(
        f"/api/v1/student/subjects/{subj_id}",
        headers={"Authorization": f"Bearer {s2}"},
        json={"name": "Hacked"},
    )
    assert patch_res.status_code == 404
