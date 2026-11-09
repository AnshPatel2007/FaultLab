"""A service is two files; every consumer must discover the same registry."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'host'))
from service import (SERVICE_CONTRACTS, SERVICE_BINARIES, SERVICE_SOURCES, SERVICE_CATALOG,
                     MAX_SERVICE_VECTORS, discover_services, describe)
from new_service import scaffold
import workbench
from workbench import RequestError, validate_start, SERVICE


def contract(service_id, vectors=(('1', '2'),), **changes):
    document = {'schema_version': 1, 'id': service_id, 'title': 'Example', 'request_unit': 'unsigned integer',
                'reply_meaning': 'example', 'vectors': [{'request': r, 'reply': p} for r, p in vectors]}
    document.update(changes)
    return document


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root/'contracts/services').mkdir(parents=True)

    def tearDown(self):
        self.temp.cleanup()

    def add(self, document, name=None, implementation=None, files=('service.c',)):
        name = name or document['id']
        (self.root/'contracts/services'/(name+'.json')).write_text(json.dumps(document), encoding='utf-8')
        if implementation:
            for file in files:
                path = self.root/'examples'/implementation/file
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('/* adapter */\n', encoding='utf-8')

    def test_shipped_services_are_discovered_from_files(self):
        self.assertTrue({'increment-v1', 'temperature-alarm-v1'} <= set(SERVICE_CONTRACTS))
        self.assertEqual(SERVICE_BINARIES['increment-v1'], 'service_increment')
        self.assertEqual(SERVICE_BINARIES['temperature-alarm-v2'], 'service_temperature_alarm')
        self.assertEqual(SERVICE_SOURCES['temperature-alarm-v2'], ['examples/temperature-alarm/service.c'])
        self.assertEqual(describe('temperature-alarm-v2'),
                         {'id': 'temperature-alarm-v2', 'binary': 'faultlab_service_temperature_alarm',
                          'contract': 'contracts/services/temperature-alarm-v2.json',
                          'sources': ['examples/temperature-alarm/service.c']})
        # The superseded version stays registered for saved runs but cannot be launched.
        self.assertIn('temperature-alarm-v1', SERVICE_CONTRACTS)
        self.assertNotIn('temperature-alarm-v1', SERVICE_BINARIES)
        with self.assertRaisesRegex(ValueError, 'not a launchable service'):
            describe('missing-v1')

    def test_browser_fixture_matches_the_host_catalog(self):
        # ui-*.test.cjs load this fixture instead of calling the host.
        fixture = json.loads((ROOT/'tests/fixtures/service-catalog.json').read_text(encoding='utf-8'))
        for item in fixture:
            self.assertIn(item, SERVICE_CATALOG)

    def test_contract_and_adapter_directory_make_a_launchable_service(self):
        self.add(contract('pressure-limit-v1'), implementation='pressure-limit', files=('service.c', 'limits.c'))
        contracts, binaries, sources = discover_services(self.root)
        self.assertEqual(binaries, {'pressure-limit-v1': 'service_pressure_limit'})
        self.assertEqual(sources['pressure-limit-v1'], ['examples/pressure-limit/limits.c', 'examples/pressure-limit/service.c'])
        self.assertEqual(contracts['pressure-limit-v1']['title'], 'Example')

    def test_highest_version_launches_and_older_versions_stay_evaluable(self):
        self.add(contract('alarm-v1'), implementation='alarm')
        self.add(contract('alarm-v2', vectors=(('1', '3'),)))
        self.add(contract('alarm-v10', vectors=(('1', '4'),)))
        contracts, binaries, _ = discover_services(self.root)
        self.assertEqual(set(contracts), {'alarm-v1', 'alarm-v2', 'alarm-v10'})
        self.assertEqual(binaries, {'alarm-v10': 'service_alarm'})

    def test_contract_without_adapter_is_evaluation_only_and_cannot_launch(self):
        self.add(contract('retired-v1'))
        (self.root/'examples/orphan').mkdir(parents=True)
        (self.root/'examples/orphan/service.c').write_text('', encoding='utf-8')
        contracts, binaries, _ = discover_services(self.root)
        self.assertEqual((set(contracts), binaries), ({'retired-v1'}, {}))
        with patch('workbench.SERVICE_BINARIES', {'increment-v1': 'service_increment'}):
            with self.assertRaises(RequestError):
                validate_start({'fixture': SERVICE, 'service_id': 'temperature-alarm-v1', 'iterations': 3})
            self.assertEqual(validate_start({'fixture': SERVICE, 'iterations': 1})[0]['fixture'], SERVICE)

    def test_invalid_contracts_are_rejected_with_their_file_name(self):
        too_many = tuple((str(i), '0') for i in range(MAX_SERVICE_VECTORS + 1))
        cases = [
            (contract('good-v1'), 'other-v1'),                   # id differs from file name
            (contract('Upper-v1'), None),
            (contract('no-version'), None),
            (contract('zero-v0'), None),
            (contract('x-v1', schema_version=2), None),
            (contract('x-v1', title=''), None),
            (contract('x-v1', reply_meaning=7), None),
            (contract('x-v1', vectors=()), None),
            (contract('x-v1', vectors=too_many), None),
            (contract('x-v1', vectors=(('01', '1'),)), None),
            (contract('x-v1', vectors=(('1', str(2**64)),)), None),
            (contract('x-v1', vectors=(('1', '1'), ('1', '2'))), None),
            (dict(contract('x-v1'), vectors=[{'request': 1, 'reply': '1'}]), None),
            (dict(contract('x-v1'), vectors=[{'request': '1', 'reply': '1', 'note': ''}]), None),
        ]
        for document, name in cases:
            with self.subTest(document=document, name=name):
                for old in (self.root/'contracts/services').glob('*.json'): old.unlink()
                self.add(document, name=name)
                with self.assertRaisesRegex(ValueError, r'contracts/services/.+\.json'):
                    discover_services(self.root)
        for old in (self.root/'contracts/services').glob('*.json'): old.unlink()
        (self.root/'contracts/services/broken-v1.json').write_text('{', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'broken-v1.json'):
            discover_services(self.root)

    def test_maximum_vectors_and_largest_value_are_accepted(self):
        vectors = tuple((str(i), str(2**64 - 1)) for i in range(MAX_SERVICE_VECTORS))
        self.add(contract('wide-v1', vectors=vectors))
        self.assertEqual(len(discover_services(self.root)[0]['wide-v1']['vectors']), MAX_SERVICE_VECTORS)


class ScaffoldTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root/'contracts/services').mkdir(parents=True)

    def tearDown(self):
        self.temp.cleanup()

    def test_scaffold_creates_a_discoverable_failing_stub(self):
        created = scaffold('pressure-limit', root=self.root)
        self.assertEqual([p.relative_to(self.root).as_posix() for p in created],
                         ['examples/pressure-limit/service.c', 'contracts/services/pressure-limit-v1.json'])
        contracts, binaries, sources = discover_services(self.root)
        self.assertEqual(binaries, {'pressure-limit-v1': 'service_pressure_limit'})
        self.assertEqual(contracts['pressure-limit-v1']['title'], 'Pressure limit')
        adapter = created[0].read_text(encoding='utf-8')
        self.assertIn('int faultlab_service_handle(uint64_t request, uint64_t *reply)', adapter)
        self.assertIn('return ENOSYS;', adapter)
        self.assertNotIn('\r\n', adapter)

    def test_scaffold_never_overwrites_or_shadows_existing_versions(self):
        scaffold('alarm', title='Alarm', root=self.root)
        with self.assertRaises(FileExistsError):
            scaffold('alarm', root=self.root)
        (self.root/'contracts/services/legacy-v3.json').write_text('{}', encoding='utf-8')
        with self.assertRaisesRegex(FileExistsError, 'legacy-v3.json'):
            scaffold('legacy', root=self.root)
        self.assertFalse((self.root/'examples/legacy').exists())

    def test_scaffold_rejects_unsafe_names_and_titles(self):
        for name in ('', 'Bad', '1abc', 'a--b', 'a-', 'a_b', '../x', 'alarm-v2', 'x'*61):
            with self.subTest(name=name), self.assertRaises(ValueError):
                scaffold(name, root=self.root)
        for title in ('', 'x'*81, 'line\nbreak'):
            with self.subTest(title=title), self.assertRaises(ValueError):
                scaffold('ok', title=title, root=self.root)
        self.assertEqual(list((self.root/'contracts/services').iterdir()), [])


if __name__ == '__main__':
    unittest.main()
