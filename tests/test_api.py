def make_group(client, name="ИВТ-22"):
    r = client.post("/groups", json={"name": name, "course": "Программирование"})
    assert r.status_code == 201
    return r.json()


def test_group_create_list_get_and_duplicate(client):
    g = make_group(client)
    assert client.get("/groups").json()[0]["name"] == "ИВТ-22"
    assert client.get(f"/groups/{g['id']}").json()["course"] == "Программирование"
    assert client.post("/groups", json={"name": "ИВТ-22"}).status_code == 409
    assert client.get("/groups/999").status_code == 404
    assert client.post("/groups", json={"name": "   "}).status_code == 422


def test_student_create_with_groups(client):
    g1, g2 = make_group(client, "ИВТ-22"), make_group(client, "ПИ-21")
    r = client.post(
        "/students",
        json={"full_name": "Иван Иванов", "email": "Ivan@Example.com",
              "group_ids": [g2["id"], g1["id"]]},
    )
    assert r.status_code == 201
    body = r.json()
    assert body["group_ids"] == sorted([g1["id"], g2["id"]])
    assert client.get(f"/students/{body['id']}").json()["email"] == "Ivan@Example.com"


def test_student_duplicate_email_ignores_case_and_spaces(client):
    client.post("/students", json={"full_name": "А", "email": "a@x.com"})
    r = client.post("/students", json={"full_name": "Б", "email": " A@X.com "})
    assert r.status_code == 409


def test_student_validation_and_unknown_group(client):
    assert client.post("/students", json={"full_name": "А", "email": "not-an-email"}).status_code == 422
    r = client.post("/students", json={"full_name": "А", "email": "a@x.com", "group_ids": [42]})
    assert r.status_code == 404


def test_enrollments_and_filter_by_group(client):
    g1, g2 = make_group(client, "A"), make_group(client, "B")
    s = client.post("/students", json={"full_name": "Иван", "email": "i@x.com",
                                       "group_ids": [g1["id"]]}).json()
    assert client.post(f"/students/{s['id']}/enrollments", json={"group_id": g2["id"]}).status_code == 201
    assert client.post(f"/students/{s['id']}/enrollments", json={"group_id": g2["id"]}).status_code == 409
    assert client.post(f"/students/{s['id']}/enrollments", json={"group_id": 999}).status_code == 404
    assert client.post("/students/999/enrollments", json={"group_id": g1["id"]}).status_code == 404
    assert len(client.get("/students", params={"group_id": g2["id"]}).json()) == 1
    assert client.get(f"/students/{s['id']}").json()["group_ids"] == sorted([g1["id"], g2["id"]])


def test_assignment_defaults_and_unknown_group(client):
    g = make_group(client)
    r = client.post("/assignments", json={"title": "LAB-01", "group_id": g["id"]})
    assert r.status_code == 201
    a = r.json()
    assert a["late_policy"] == "accept_flag"
    assert a["counted_attempt_policy"] == "last_on_time"
    assert a["grace_minutes"] == 0 and a["deadline_tz"] == "UTC"
    assert client.post("/assignments", json={"title": "X", "group_id": 999}).status_code == 404


def test_assignment_naive_deadline_is_utc_and_patch(client):
    g = make_group(client)
    a = client.post("/assignments", json={"title": "LAB-01", "group_id": g["id"],
                                          "deadline_utc": "2026-12-01T10:00:00"}).json()
    assert a["deadline_utc"].startswith("2026-12-01T10:00:00")
    r = client.patch(f"/assignments/{a['id']}",
                     json={"late_policy": "reject", "grace_minutes": 15})
    assert r.status_code == 200
    assert r.json()["late_policy"] == "reject" and r.json()["grace_minutes"] == 15
    assert r.json()["title"] == "LAB-01"  # остальное не тронуто
    assert client.patch(f"/assignments/{a['id']}", json={"grace_minutes": -1}).status_code == 422
    assert client.patch("/assignments/999", json={"title": "x"}).status_code == 404


def test_assignment_filter_by_group(client):
    g1, g2 = make_group(client, "A"), make_group(client, "B")
    client.post("/assignments", json={"title": "1", "group_id": g1["id"]})
    client.post("/assignments", json={"title": "2", "group_id": g2["id"]})
    r = client.get("/assignments", params={"group_id": g2["id"]}).json()
    assert [x["title"] for x in r] == ["2"]
