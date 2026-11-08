"""Retention acknowledgements must require complete, exact host evidence."""
import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import subprocess

SPEC = importlib.util.spec_from_file_location("retain", Path(__file__).parents[1] / "host" / "retain.py")
retain = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(retain)


class RetentionTests(unittest.TestCase):
    def test_archive_only_verifies_bytes_without_any_guest_removal(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);archive=root/'artifacts/retained/test-run';archive.mkdir(parents=True)
            key=root/'key';key.write_text('fixture');known=root/'known';known.write_text('fixture')
            lines=[]
            for file in retain.FILES:
                data=(file+'\n').encode();(archive/file).write_bytes(data)
                lines.append(f'{file} {len(data)} {hashlib.sha256(data).hexdigest()}')
            args=['retain.py','--target','192.0.2.1','--key',str(key),'--known-hosts',str(known),'--archive-only','test-run']
            with patch.object(retain,'ROOT',root),patch('sys.argv',args),patch.object(retain.subprocess,'run',return_value=subprocess.CompletedProcess([],0,'\n'.join(lines),'')) as remote:
                self.assertEqual(retain.main(),0)
                self.assertEqual(remote.call_count,1)
                self.assertIn(' inspect test-run',remote.call_args.args[0][-1])
            receipt=retain.json.loads((archive/'retention.json').read_text())
            self.assertEqual(receipt['state'],'verified');self.assertEqual(receipt['guest_files_removed'],[])

    def test_missing_duplicate_and_unexpected_files_rejected(self):
        lines = [f"{name} 3 {'a'*64}" for name in retain.FILES]
        for bad in (lines[:-1], lines+lines[:1], lines+[f"../outside 3 {'a'*64}"]):
            with self.assertRaises(ValueError):
                retain.parse_inventory("\n".join(bad))

    def test_byte_mismatch_prevents_acknowledgement(self):
        with tempfile.TemporaryDirectory() as name:
            directory = Path(name)
            inventory = {}
            for file in retain.FILES:
                data = (file+"\n").encode()
                (directory/file).write_bytes(data)
                inventory[file] = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            retain.verify(directory, inventory)
            (directory/"events.jsonl").write_bytes(b"corrupt")
            with self.assertRaises(ValueError):
                retain.verify(directory, inventory)

    def test_missing_raw_evidence_prevents_acknowledgement(self):
        with tempfile.TemporaryDirectory() as name:
            with self.assertRaises(ValueError):
                retain.verify(Path(name), {})
