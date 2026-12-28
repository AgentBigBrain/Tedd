"""People, dated roles and asymmetric project evidence on the public v4 paths."""

from __future__ import annotations

import json

from tests.knowledge_graph.outcome_support import EARLY, LATER, SCOPE, USER
from tests.knowledge_graph.test_person_memory import APRIL, MARCH, MAY, ONE, TWO, PeopleFixture


class RelationshipTests(PeopleFixture):
    def test_direction_and_observation_dates_survive_an_ended_role_and_a_rename(self):
        alex = "entity_alex"
        self.save(
            {
                **self.packet(tier=USER),
                "entities": [
                    {
                        "id": alex,
                        "name": "Alex Vale",
                        "type": "person",
                        "namespace": "entity_project",
                    }
                ],
            },
            ceiling=USER,
        )
        self.subscribe(alex, subscription_id="alex")
        client = {"source": ONE, "type": "client_of", "target": alex, "status": "current"}
        links = [
            client,
            dict(client, type="friend_of"),
            dict(client, type="sister_of"),
            dict(client, source=TWO, type="sister_of"),
        ]
        self.save({**self.packet(tier=USER), "relations": links}, ceiling=USER)
        original = self.refs("alex")
        self.assertEqual(4, len(original))
        self.assertEqual(
            {ONE, TWO},
            {r["source_entity_id"] for r in original.values() if r["type"] == "sister_of"},
        )
        self.assertTrue(all(r["target_entity_id"] == alex for r in original.values()))
        initial = self.payload(ONE)
        renamed = {key: initial[key] for key in ("id", "type", "namespace", "identity_keys")}
        self.save(
            {
                **self.packet(tier=USER, observed_at=LATER),
                "entities": [dict(renamed, name="Maya Stone")],
            },
            ceiling=USER,
        )
        self.assertIn("Maya Vale", self.payload(ONE)["aliases"])
        self.assertEqual("Maya Chen", self.payload(TWO)["name"])
        self.assertEqual(original, self.refs("alex"))
        self.save(
            {
                **self.packet(tier=USER, observed_at=MARCH),
                "relations": [dict(client, status="former")],
            },
            ceiling=USER,
        )
        updated = self.refs("alex")
        (key,) = [k for k, r in original.items() if r["type"] == "client_of"]
        self.assertEqual("former", updated[key]["status"])
        self.assertEqual("current", self.read("history", key)["history"][-1]["payload"]["status"])
        self.assertEqual(EARLY, updated[key]["first_observed_at"])
        self.assertEqual(MARCH, updated[key]["last_observed_at"])
        self.assertEqual(2, len(updated[key]["evidence_refs"]))
        self.assertEqual(
            "current", next(r for r in updated.values() if r["type"] == "friend_of")["status"]
        )
        self.assertEqual({k for k in original if original[k] != updated[k]}, {key})
        self.assertEqual(3, len(self.refs("only_" + ONE)))
        self.assertEqual(1, len(self.refs("only_" + TWO)))
        self.assertTrue(self.read("validate", full=True)["valid"])

    def refs(self, scope):
        links = self.read("records_referencing", ["entity_alex"], ref_kinds=["relation_target"])
        return {
            row["record_id"]: row["payload"]
            for link in links
            for row in self.read("search_subscription", scope, link["record_id"])["results"]
            if row["record_id"] == link["record_id"]
        }

    def test_two_clients_print_with_maple_without_granting_the_provider_access(self):
        alpha = "entity_project"
        beta = "entity_beta"
        printing = "entity_maple"
        self.save(
            {
                **self.packet(tier=USER),
                "entities": [
                    {"id": beta, "name": "Beta", "type": "client"},
                    {"id": printing, "name": "Maple", "type": "provider"},
                ],
            },
            ceiling=USER,
        )
        self.subscribe(alpha, subscription_id="alpha")
        self.subscribe(beta, subscription_id="beta", consumer_id="consumer_beta")
        self.subscribe(printing, subscription_id="provider")
        identities = {
            k: self.read("subscription_identity", k) for k in ("alpha", "beta", "provider")
        }
        for who, when, value in [
            (alpha, LATER, "Maple prints the Aster catalog"),
            (beta, MARCH, "Maple prints the Larch guide"),
        ]:
            fact = self.claim(
                "printing",
                value,
                family="provider",
                subject_refs=[who],
                entity_refs=[who],
                valid_from=when,
                surface_id="surface_" + who + "_printing",
            )
            self.save({**self.packet(tier=USER, observed_at=when), "claims": [fact]}, ceiling=USER)
        for scope, own, other in [("alpha", "Aster", "Larch"), ("beta", "Larch", "Aster")]:
            current = self.read("current_state", scope, now=MAY)["items"]
            self.assertEqual(1, len(current))
            self.assertIn(own, current[0]["value"])
            self.assertNotIn(other, json.dumps(current))
            hits = self.read("search_subscription", scope, "Maple")["results"]
            self.assertEqual([current[0]["id"]], [r["record_id"] for r in hits])
            self.assertFalse(self.read("search_subscription", scope, other)["results"])
        self.assertEqual([], self.read("current_state", "provider", now=MAY)["items"])
        self.assertEqual([], self.read("search_subscription", "provider", "prints")["results"])
        self.assertFalse(
            self.read(
                "records_referencing",
                [alpha, beta, printing],
                ref_kinds=["relation_source", "relation_target"],
            )
        )
        self.assertEqual(identities, {k: self.read("subscription_identity", k) for k in identities})
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_month_day_without_year_and_unknown_date_create_no_age_or_obligation(self):
        birthday = self.remember("birthday", "February 29")
        unknown = self.remember("joined", "Date unknown", who=TWO, at=MARCH)
        self.assertEqual("February 29", self.payload(birthday)["value"])
        self.assertEqual("Date unknown", self.payload(unknown)["value"])
        for at in (APRIL, "2028-02-29T12:00:00Z", "2029-03-01T00:00:00Z"):
            rows = self.read("current_state", SCOPE, now=at)["items"]
            self.assertEqual({birthday, unknown}, {r["id"] for r in rows})
            self.assertEqual({"February 29", "Date unknown"}, {r["value"] for r in rows})
            self.assertEqual(
                0, self.read("waiting_summary", SCOPE, now=at)["commitments"]["unfinished"]
            )
        self.assertEqual([], self.read("search_subscription", "only_" + TWO, "February")["results"])

    def test_ambiguous_shared_reference_does_not_select_a_person(self):
        packet = {
            **self.packet(tier=USER, observed_at=MARCH),
            "relations": [{"source": "Maya", "target": "entity_project", "type": "friend_of"}],
        }
        before = self.read("state")
        with self.assertRaises(ValueError):
            self.preview(packet, ceiling=USER)
        self.assertEqual(before, self.read("state"))
