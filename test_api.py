import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import app
import pipeline
from test_app import sample


class API(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for change in (patch.multiple(pipeline, DB=tmp.name+"/api.db", LIVE=False,
                                      MIN=10000, WINDOW=30, BASE="http://localhost"),
                       patch.dict(os.environ, RELAY_PASSWORD="test-only")):
            change.start()
            self.addCleanup(change.stop)
        self.client = TestClient(app.app, base_url="http://localhost")
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.auth = ("operator", "test-only")

    def test_operator_boundary(self):
        self.assertEqual(self.client.get("/api/crm").status_code, 401)
        self.assertEqual(self.client.post("/api/leads", json=sample).status_code, 401)
        self.assertEqual(self.client.get("/api/crm", auth=self.auth).status_code, 200)
        self.assertEqual(self.client.get("/api/meet/missing").status_code, 404)

    def test_validation(self):
        for payload in (dict(sample, consent="yes"), dict(sample, days=-1), dict(sample, message="x"*17000)):
            response = self.client.post("/api/leads", auth=self.auth, json=payload)
            self.assertEqual(response.status_code, 400)

    def test_edit_and_manual_decision(self):
        def post(path, payload):
            return self.client.post(path, json=payload, auth=self.auth)

        def state():
            return self.client.get("/api/crm", auth=self.auth).json()

        original = dict(sample, budget=500)
        key = post("/api/leads", original).json()["id"]
        path = f"/api/leads/{key}"
        def edit(stage, **fields):
            return dict(original, revision=state()["leads"][0]["revision"], stage=stage, **fields)

        manual = edit("Qualified", name="Edited")
        self.assertEqual(self.client.post(path, json=manual).status_code, 401)
        self.assertEqual(post(path, manual).json()["stage"], "Qualified")
        self.assertEqual(state()["leads"][0]["name"], "Edited")
        self.assertEqual(len(state()["mail"]), 2)
        self.assertEqual(post(path, manual).status_code, 409)
        self.assertEqual(post(path, edit("Review")).json()["stage"], "Review")
        self.assertFalse(any(m["status"] == "pending" for m in state()["mail"]))
        self.assertEqual(post(path, edit("Automatic")).json()["stage"], "Nurture")
        self.assertEqual(post(path, edit("Qualified")).status_code, 200)
        self.assertEqual(len(state()["mail"]), 2)
        self.assertEqual(post(path, edit("Keep", consent=False)).json()["stage"], "Suppressed")
        self.assertEqual(post(path, edit("Qualified")).status_code, 409)
        self.assertEqual(post(path, edit("Automatic")).json()["stage"], "Suppressed")
        self.assertFalse(any(m["status"] == "pending" for m in state()["mail"]))

    def test_address_correction(self):
        for email in ["taken@example.test", "before@example.test"]:
            pipeline.run("POST", "/api/leads", dict(sample, email=email))
            pipeline.run("WORK", "/tick")
        state = pipeline.run("GET", "/api/crm")
        lead = state["leads"][0]
        path = "/api/leads/"+str(lead["id"])
        old = next(m for m in state["mail"] if m["lead"] == lead["id"] and m["body"])
        link = "/api"+old["body"].split(pipeline.BASE)[1]
        edit = dict(sample, revision=lead["revision"], email="taken@example.test")
        self.assertEqual(self.client.post(path, json=edit, auth=self.auth).status_code, 409)
        self.assertEqual(self.client.get(link).status_code, 200)
        edit["email"] = "after@example.test"
        self.assertEqual(self.client.post(path, json=edit, auth=self.auth).status_code, 200)
        self.assertEqual(self.client.get(link).status_code, 404)

    def test_prospect_can_book(self):
        response = self.client.post("/api/leads", auth=self.auth, json=sample)
        self.assertEqual(response.json()["stage"], "Qualified")
        pipeline.run("WORK", "/tick")
        mail = self.client.get("/api/crm", auth=self.auth).json()["mail"]
        path = "/api"+mail[-1]["body"].split(pipeline.BASE)[1]
        slot = self.client.get(path).json()["available"][0]
        self.assertEqual(self.client.post(path, json={"slot": slot}).status_code, 200)
        lead = self.client.get("/api/crm", auth=self.auth).json()["leads"][0]
        self.assertEqual(lead["slot"], slot)
        self.assertEqual(lead["stage"], "Booked")
        target = self.client.get(path).json()["available"][0]
        change = dict(previous=slot, slot=target)
        move = f"/api/leads/{lead['id']}/reschedule"
        self.assertEqual(self.client.post(move, json=change).status_code, 401)
        self.assertEqual(self.client.post(move, json=change, auth=self.auth).status_code, 200)
        info = self.client.get(path).json()
        self.assertEqual(info["slot"], target)
        self.assertIn(slot, info["available"])
        stale = dict(previous=slot, slot=info["available"][-1])
        self.assertEqual(self.client.post(path, json=stale).status_code, 409)
        self.assertEqual(self.client.post(path, json=dict(previous=target, slot=slot)).status_code, 200)
