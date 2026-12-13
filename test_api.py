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
