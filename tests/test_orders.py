import uuid

VALID = {
    "patient_first_name": "Ada",
    "patient_last_name": "Lovelace",
    "patient_dob": "12/10/1960",
    "provider_name": "Grace Hopper",
    "provider_npi": "1234567893",
}


def create(client, auth, **overrides):
    response = client.post("/orders", json={**VALID, **overrides}, headers=auth)
    assert response.status_code == 201, response.text
    return response.json()


def issues(order, field):
    return order["field_details"][field]["issues"]


class TestCreate:
    def test_valid_order_is_complete(self, client, auth):
        order = create(client, auth)
        assert order["status"] == "complete"
        assert order["patient_dob"] == "1960-12-10"
        assert order["patient_dob_raw"] == "12/10/1960"
        assert all(issues(order, field) == [] for field in VALID)
        assert order["field_details"]["provider_npi"]["source"] == "manual"

    def test_empty_order_has_every_field_not_provided(self, client, auth):
        response = client.post("/orders", json={}, headers=auth)
        order = response.json()
        assert response.status_code == 201
        assert order["status"] == "needs_review"
        assert all(order[field] is None for field in VALID)
        assert all(issues(order, field) == ["not_provided"] for field in VALID)

    def test_failing_npi_is_kept_and_flagged(self, client, auth):
        order = create(client, auth, provider_npi="1234567890")
        assert order["provider_npi"] == "1234567890"
        assert issues(order, "provider_npi") == ["npi_checksum_failed"]
        assert order["status"] == "needs_review"

    def test_npi_spaces_and_hyphens_are_stripped(self, client, auth):
        order = create(client, auth, provider_npi="1234-567-893")
        assert order["provider_npi"] == "1234567893"
        assert order["status"] == "complete"

    def test_impossible_dob_keeps_the_raw_text_and_no_date(self, client, auth):
        order = create(client, auth, patient_dob="2/30/1950")
        assert order["patient_dob"] is None
        assert order["patient_dob_raw"] == "2/30/1950"
        assert issues(order, "patient_dob") == ["dob_invalid"]

    def test_blank_string_counts_as_not_provided(self, client, auth):
        order = create(client, auth, provider_name="   ")
        assert order["provider_name"] is None
        assert issues(order, "provider_name") == ["not_provided"]

    def test_unknown_fields_are_rejected(self, client, auth):
        response = client.post("/orders", json={"user_id": str(uuid.uuid4())}, headers=auth)
        assert response.status_code == 422


class TestReadAndList:
    def test_read_own_order(self, client, auth):
        order = create(client, auth)
        response = client.get(f"/orders/{order['id']}", headers=auth)
        assert response.status_code == 200
        assert response.json() == order

    def test_missing_order_is_404(self, client, auth):
        assert client.get(f"/orders/{uuid.uuid4()}", headers=auth).status_code == 404

    def test_list_filters_by_status_and_paginates(self, client, auth):
        for _ in range(3):
            create(client, auth)
        create(client, auth, provider_npi="1234567890")

        assert len(client.get("/orders", headers=auth).json()) == 4
        assert len(client.get("/orders?status=complete", headers=auth).json()) == 3
        assert len(client.get("/orders?status=needs_review", headers=auth).json()) == 1
        assert len(client.get("/orders?limit=2", headers=auth).json()) == 2
        assert len(client.get("/orders?limit=2&offset=3", headers=auth).json()) == 1


class TestUpdate:
    def test_correcting_a_flagged_value_completes_the_order(self, client, auth):
        order = create(client, auth, provider_npi="1234567890")
        response = client.patch(
            f"/orders/{order['id']}", json={"provider_npi": "1234567893"}, headers=auth
        )
        updated = response.json()
        assert response.status_code == 200
        assert updated["status"] == "complete"
        assert issues(updated, "provider_npi") == []
        assert updated["patient_first_name"] == "Ada"

    def test_only_sent_fields_change(self, client, auth):
        order = create(client, auth)
        updated = client.patch(
            f"/orders/{order['id']}", json={"patient_first_name": "Augusta"}, headers=auth
        ).json()
        assert updated["patient_first_name"] == "Augusta"
        assert updated["patient_last_name"] == "Lovelace"

    def test_explicit_null_clears_a_field(self, client, auth):
        order = create(client, auth)
        updated = client.patch(
            f"/orders/{order['id']}", json={"provider_name": None}, headers=auth
        ).json()
        assert updated["provider_name"] is None
        assert issues(updated, "provider_name") == ["not_provided"]
        assert updated["status"] == "needs_review"

    def test_a_person_can_mark_a_flagged_order_reviewed(self, client, auth):
        order = create(client, auth, patient_dob="12/05/1900")
        assert order["status"] == "needs_review"
        updated = client.patch(
            f"/orders/{order['id']}", json={"status": "reviewed"}, headers=auth
        ).json()
        assert updated["status"] == "reviewed"
        # The flag stays visible: reviewed means a person accepted it, not that it passed.
        assert issues(updated, "patient_dob") == ["dob_implausible"]

    def test_changing_a_value_after_review_reopens_the_order(self, client, auth):
        order = create(client, auth, patient_dob="12/05/1900")
        client.patch(f"/orders/{order['id']}", json={"status": "reviewed"}, headers=auth)
        updated = client.patch(
            f"/orders/{order['id']}", json={"provider_npi": "1234567890"}, headers=auth
        ).json()
        assert updated["status"] == "needs_review"

    def test_resending_the_same_values_keeps_review_status(self, client, auth):
        order = create(client, auth, patient_dob="12/05/1900")
        client.patch(f"/orders/{order['id']}", json={"status": "reviewed"}, headers=auth)
        updated = client.patch(
            f"/orders/{order['id']}",
            json={"patient_dob": "1900-12-05", "provider_npi": "1234 567 893"},
            headers=auth,
        ).json()
        assert updated["status"] == "reviewed"
        assert updated["patient_dob_raw"] == "12/05/1900"

    def test_status_can_only_be_set_to_reviewed(self, client, auth):
        order = create(client, auth, provider_npi="1234567890")
        response = client.patch(
            f"/orders/{order['id']}", json={"status": "complete"}, headers=auth
        )
        assert response.status_code == 422


class TestDelete:
    def test_delete_then_read_is_404(self, client, auth):
        order = create(client, auth)
        assert client.delete(f"/orders/{order['id']}", headers=auth).status_code == 204
        assert client.get(f"/orders/{order['id']}", headers=auth).status_code == 404


class TestIsolation:
    def test_every_order_route_requires_a_key(self, client, auth):
        order = create(client, auth)
        url = f"/orders/{order['id']}"
        assert client.post("/orders", json=VALID).status_code == 401
        assert client.get("/orders").status_code == 401
        assert client.get(url).status_code == 401
        assert client.patch(url, json={}).status_code == 401
        assert client.delete(url).status_code == 401

    def test_another_user_cannot_see_or_touch_an_order(self, client, new_user):
        # Runs on both auth paths: X-API-Key header and session cookie.
        owner = new_user()
        order = create(client, owner)
        url = f"/orders/{order['id']}"
        other = new_user()

        assert client.get("/orders", headers=other).json() == []
        assert client.get(url, headers=other).status_code == 404
        assert client.patch(url, json={"patient_first_name": "X"}, headers=other).status_code == 404
        assert client.delete(url, headers=other).status_code == 404

        # The owner's order is untouched.
        assert client.get(url, headers=owner).json() == order
