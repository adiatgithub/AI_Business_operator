"""Run against a disposable PostgreSQL schema when RELAY_TEST_URL is set."""
import os
import secrets
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import sqlalchemy as sa

import app
import pipeline as crm
import storage
from test_app import sample


@unittest.skipUnless(os.getenv("RELAY_TEST_URL"), "Set RELAY_TEST_URL to test PostgreSQL")
class Workspaces(unittest.TestCase):
    def setUp(self):
        url = os.environ["RELAY_TEST_URL"]
        schema = "test_" + secrets.token_hex(10)
        root = storage.engine(url)
        with root.begin() as conn:
            conn.execute(sa.schema.CreateSchema(schema))

        def cleanup():
            with root.begin() as conn:
                conn.execute(sa.schema.DropSchema(schema, cascade=True))
        self.addCleanup(cleanup)
        target = sa.engine.make_url(url).update_query_dict(
            {"options": "-csearch_path=" + schema}).render_as_string(hide_password=False)
        self.addCleanup(storage.engine(target).dispose)
        with patch.dict(os.environ, RELAY_DATABASE_URL=target):
            command.upgrade(Config("alembic.ini"), "head")
        for setting in (patch.multiple(crm, DB=target, LIVE=False, MIN=10000, WINDOW=30, DELAY=86400),
                        patch.dict(os.environ, RELAY_PASSWORD="test-only"),
                        patch("pipeline.worker", return_value=None)):
            setting.start()
            self.addCleanup(setting.stop)
        self.client = TestClient(app.app, base_url="http://localhost")
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.auth = ("operator", "test-only")

    def test_scopes_and_booking(self):
        client = self.client
        self.assertEqual(client.get("/api/workspaces").status_code, 401)
        self.assertEqual(client.post("/api/workspaces", json={"name":"Other"}).status_code, 401)
        default = client.get("/api/workspaces", auth=self.auth).json()["workspaces"][0]["id"]
        other = client.post("/api/workspaces", json={"name":"Other"}, auth=self.auth).json()["id"]
        self.assertEqual(client.post("/api/workspaces", json={"name":"Other"}, auth=self.auth).status_code, 409)
        self.assertEqual(client.get("/api/crm?workspace=999", auth=self.auth).status_code, 404)
        with self.assertRaises(crm.Problem):
            crm.run("GET", "/api/crm", workspace=default, owner="another-owner")
        links = []
        for key in (default, other):
            suffix = f"?workspace={key}"
            view = client.get("/api/crm"+suffix, auth=self.auth).json()
            self.assertEqual((view["leads"], view["mail"]), ([], []))
            response = client.post("/api/leads"+suffix, json=sample, auth=self.auth)
            self.assertFalse(response.json()["duplicate"])
            self.assertEqual(crm.run("WORK", "/tick")["status"], "preview")
            view = client.get("/api/crm"+suffix, auth=self.auth).json()
            self.assertEqual((len(view["leads"]), len(view["mail"])), (1, 2))
            links.append("/api"+view["mail"][-1]["body"].split(crm.BASE)[1])
        slot = crm.slots()[0]
        for link in links:
            self.assertIn(slot, client.get(link).json()["available"])
            self.assertEqual(client.post(link, json={"slot":slot}).status_code, 200)
        for key in (default, other):
            self.assertEqual(crm.run("GET", "/api/crm", workspace=key)["mail"][0]["status"], "cancelled")
        lead = crm.run("GET", "/api/crm", workspace=default)["leads"][0]
        path = f"/api/leads/{lead['id']}"
        edit = dict(sample, name="Edited", revision=lead["revision"])
        self.assertEqual(client.post(path+f"?workspace={other}", json=edit, auth=self.auth).status_code, 404)
        self.assertEqual(client.post(path+f"?workspace={default}", json=edit, auth=self.auth).status_code, 200)
        change = dict(previous=slot, slot=crm.slots()[1])
        move = path+"/reschedule?workspace="
        self.assertEqual(client.post(move+str(other), json=change, auth=self.auth).status_code, 404)
        self.assertEqual(client.post(move+str(default), json=change, auth=self.auth).status_code, 200)
        self.assertEqual(client.get(links[1]).json()["slot"], slot)
        self.assertEqual(client.get(links[0]).json()["slot"], change["slot"])

    def test_same_calendar_race(self):
        for email in ("a@example.test", "b@example.test"):
            crm.run("POST", "/api/leads", dict(sample, email=email))
            crm.run("WORK", "/tick")
        links = ["/api"+m["body"].split(crm.BASE)[1]
                 for m in crm.run("GET", "/api/crm")["mail"] if m["body"]]
        def book(path):
            try:
                crm.run("POST", path, {"slot": crm.slots()[0]})
                return 200
            except crm.Problem as e:
                return e.code
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(book, links)), [200, 409])
