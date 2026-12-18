import isolated_env
import unittest

from providers.registry import (
    ProviderDefinition,
    ProviderRegistry,
    ProviderRoute,
    UnsupportedProviderOperation,
)
from bureau.core.providers import ProviderRuntimeContainer


class FakeProvider:
    provider_id = "fake"

    def available(self):
        return True

    def start(self):
        self.started = True

    def close(self):
        self.closed = True

    def history(self, chat_id):
        return [chat_id]

    def accepts_request(self, request):
        return request == "fake-request"


class ProviderModuleTests(unittest.TestCase):
    def definition(self, **overrides):
        values = {
            "id": "fake",
            "label": "Provider fittizio",
            "icon": "/api/providers/fake/icon",
            "modes": ("ask",),
            "capabilities": frozenset({"history"}),
            "operations": frozenset({"history"}),
            "capability_operations": (("history", ("history",)),),
            "label_key": "provider.fake.label",
            "labels": (("provider.fake.label", "Provider fittizio"),),
        }
        values.update(overrides)
        return ProviderDefinition(**values)

    def test_module_exposes_only_declared_operations_and_local_manifest(self):
        registry = ProviderRegistry()
        registry.register_module(self.definition(), FakeProvider())

        module = registry.module("fake")
        providers = ProviderRuntimeContainer(registry=registry, runtimes={})
        self.assertIs(providers.module_for("fake"), module)
        self.assertIs(registry.module_for_request("fake-request"), module)
        self.assertTrue(module.supports("history"))
        self.assertEqual(module.health(), {"available": True})
        module.start()
        self.assertEqual(module.call("history", "chat-1"), ["chat-1"])
        self.assertEqual(module.history("chat-1"), ["chat-1"])
        module.stop()
        self.assertTrue(module.instance.started)
        self.assertTrue(module.instance.closed)
        self.assertEqual(
            registry.public_catalog()[0]["labels"],
            {"provider.fake.label": "Provider fittizio"},
        )
        self.assertEqual(
            registry.public_catalog()[0]["icon"], "/api/providers/fake/icon",
        )
        with self.assertRaises(UnsupportedProviderOperation):
            module.call("abort", "chat-1")

    def test_closing_continues_after_provider_failure(self):
        registry = ProviderRegistry()
        first = FakeProvider()
        registry.register_module(self.definition(), first)

        class FailingProvider(FakeProvider):
            provider_id = "other"

            def close(self):
                raise RuntimeError("chiusura fallita")

        registry.register_module(self.definition(id="other"), FailingProvider())
        with self.assertRaisesRegex(RuntimeError, "chiusura fallita"):
            registry.close_adapters()
        self.assertTrue(first.closed)

    def test_duplicate_provider_ids_and_routes_are_rejected(self):
        registry = ProviderRegistry()
        registry.register_module(self.definition(), FakeProvider())
        with self.assertRaisesRegex(ValueError, "già registrato"):
            registry.register_module(self.definition(), FakeProvider())

        other = self.definition(
            id="other",
            routes=(ProviderRoute("/api/custom", ("GET",), "history"),),
        )
        registry.register_module(other, type("OtherProvider", (), {
            "provider_id": "other",
            "history": lambda self, chat_id: [],
        })())
        duplicate_route = self.definition(
            id="third",
            routes=(ProviderRoute("/api/custom", ("GET",), "history"),),
        )
        with self.assertRaisesRegex(ValueError, "route provider già registrata"):
            registry.register_module(duplicate_route, type("ThirdProvider", (), {
                "provider_id": "third",
            })())

    def test_capability_cannot_claim_an_undeclared_or_missing_operation(self):
        with self.assertRaisesRegex(ValueError, "operazione capability non dichiarata"):
            ProviderRegistry().register_definition(self.definition(
                operations=frozenset(),
            ))

        missing = ProviderDefinition(
            "fake", "Provider fittizio", "/icon.svg", ("ask",),
            frozenset({"history"}), operations=frozenset({"history"}),
            capability_operations=(("history", ("history",)),),
        )
        with self.assertRaisesRegex(ValueError, "operazioni provider non implementate"):
            ProviderRegistry().register_module(missing, type("MissingProvider", (), {
                "provider_id": "fake",
            })())

    def test_routes_must_stay_inside_existing_authentication_boundaries(self):
        registry = ProviderRegistry()
        with self.assertRaisesRegex(ValueError, "route provider non protetta"):
            registry.register_definition(self.definition(
                routes=(ProviderRoute(
                    "/api/public", ("GET",), "history", authenticated=False,
                ),),
            ))
        with self.assertRaisesRegex(ValueError, "mutazione provider non protetta"):
            registry.register_definition(self.definition(
                routes=(ProviderRoute(
                    "/api/mutate", ("POST",), "history",
                    mutation_protected=False,
                ),),
            ))

    def test_module_registers_only_its_declared_route_operations(self):
        registry = ProviderRegistry()
        registry.register_module(self.definition(
            routes=(ProviderRoute(
                "/api/fake/history", ("GET",), "history",
            ),),
        ), FakeProvider())
        registered = []

        def route_factory(path, methods):
            return lambda view: registered.append((path, methods, view))

        registry.module("fake").register_routes(route_factory)
        self.assertEqual(len(registered), 1)
        self.assertEqual(registered[0][:2], ("/api/fake/history", ("GET",)))
        self.assertIs(registered[0][2].__self__, registry.adapter("fake"))


if __name__ == "__main__":
    unittest.main()
