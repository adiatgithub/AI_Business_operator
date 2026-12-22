import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import pipeline as app

sample = dict(name="Test", message="Can we book a demo?", email="one@example.test",
              budget=10000, days=30, consent=True)


def crm():
    return app.run("GET", "/api/crm")


def add(**kwargs):
    return app.run("POST", "/api/leads", dict(sample, **kwargs), 0)


def tick(now=0):
    return app.run("WORK", "/tick", now=now)


def invite():
    tick()
    return "/api" + crm()["mail"][-1]["body"].split(app.BASE)[1]


class Flow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        settings = patch.multiple(app, DB=tmp.name+"/test.db", LIVE=False, MIN=10000,
                                  WINDOW=30, DELAY=86400)
        settings.start()
        self.addCleanup(settings.stop)
        app.setup()

    def test_duplicate(self):
        self.assertEqual(add()["stage"], "Qualified")
        self.assertTrue(add(email=" ONE@example.test ")["duplicate"])
        self.assertEqual(len(crm()["mail"]), 2)

    def test_duplicate_revocation(self):
        add()
        self.assertEqual(add(consent=False)["stage"], "Suppressed")
        self.assertFalse(tick(999999))
        self.assertEqual(add()["stage"], "Suppressed")

    def test_invalid(self):
        for bad in (dict(email="x"), dict(days=-1), dict(consent="true"), dict(budget=True)):
            with self.assertRaises(app.Problem):
                add(**bad)
        self.assertFalse(crm()["leads"])

    def test_gates(self):
        for i, (fields, stage) in enumerate([
            (dict(budget=9999), "Nurture"), (dict(days=31), "Nurture"),
            (dict(consent=False), "Suppressed"), (dict(message="stop sending demos"), "Suppressed"),
            (dict(message="xyz"), "Review"), (dict(message="help reset password"), "Review"),
            (dict(message="do not book a demo"), "Review")]):
            self.assertEqual(add(email=f"{i}@example.test", **fields)["stage"], stage)
        self.assertFalse(crm()["mail"])

    def test_reminder(self):
        add()
        tick(10)
        self.assertFalse(tick(86400))
        self.assertEqual(tick(86410)["status"], "preview")
        self.assertFalse(tick(999999))

    def test_opt_out(self):
        add()
        path = invite()
        app.run("POST", path, dict(unsubscribe=True))
        self.assertFalse(tick(999999))
        with self.assertRaises(app.Problem):
            app.run("POST", path, dict(slot=app.slots()[0]))

    def test_booking(self):
        add()
        path = invite()
        with self.assertRaises(app.Problem):
            app.run("POST", path, dict(slot="yesterday"))
        data = dict(slot=app.slots()[1])
        app.run("POST", path, data)
        self.assertEqual(app.run("POST", path, data), data)
        self.assertFalse(tick(999999))
        self.assertEqual(crm()["mail"][0]["status"], "cancelled")

    def test_reschedule_conflict_preserves_previous_slot(self):
        add()
        add(email="second@example.test")
        tick()
        tick()
        paths = ["/api"+m["body"].split(app.BASE)[1] for m in crm()["mail"] if m["body"]]
        first, second = app.slots()[:2]
        for path, slot in zip(paths, [first, second]):
            app.run("POST", path, dict(slot=slot))
        with self.assertRaises(app.Problem) as error:
            app.run("POST", paths[0], dict(previous=first, slot=second))
        self.assertEqual(error.exception.code, 409)
        self.assertEqual(app.run("GET", paths[0])["slot"], first)
        self.assertEqual(app.run("GET", paths[1])["slot"], second)

    def test_race(self):
        add()
        add(email="two@example.test")
        tick()
        tick()
        paths = ["/api"+m["body"].split(app.BASE)[1] for m in crm()["mail"] if m["body"]]

        def reserve(path):
            try:
                app.run("POST", path, dict(slot=app.slots()[0]))
                return 200
            except app.Problem as e:
                return e.code

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(reserve, paths)), [200, 409])

    def test_retries(self):
        add()
        with patch("pipeline.deliver", side_effect=TimeoutError):
            tick()
            self.assertFalse(tick(59))
            tick(60)
            self.assertEqual(tick(180)["status"], "failed")
            self.assertFalse(tick(999999))

    def test_fake_link(self):
        with self.assertRaises(app.Problem):
            app.run("GET", "/api/meet/fake")
