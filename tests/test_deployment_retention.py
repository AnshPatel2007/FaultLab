import hashlib
import sys
from pathlib import Path
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).parents[1]/'host'))
from retain_deployments import inventory, verify, verify_manifest, CONVEYOR, CONVEYOR_PROBE, SERVICE, REMOTE


class DeploymentRetentionTests(unittest.TestCase):
    def test_only_exact_complete_binary_sets_are_accepted(self):
        lines=[f'{name} 3 '+('a'*64) for name in CONVEYOR]
        self.assertEqual(tuple(inventory('\n'.join(lines))),CONVEYOR)
        self.assertEqual(tuple(inventory('\n'.join(f'{n} 3 '+('a'*64) for n in SERVICE))),SERVICE)
        for bad in (lines[:-1],lines+lines[:1],list(reversed(lines)),lines+['../outside 3 '+('a'*64)]):
            with self.assertRaises(ValueError): inventory('\n'.join(bad))

    def test_probe_deployments_are_a_separate_exact_set(self):
        lines=[f'{name} 3 '+('a'*64) for name in CONVEYOR_PROBE]
        self.assertEqual(tuple(inventory('\n'.join(lines))),CONVEYOR_PROBE)
        for bad in (lines[:4]+lines[5:], [lines[-1]]+lines[:-1], lines+['faultlab_probe 3 '+('b'*64)]):
            with self.assertRaises(ValueError): inventory('\n'.join(bad))

    def test_archive_corruption_or_missing_file_prevents_acknowledgement(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory=Path(temporary)
            data=b'original-executable'
            entries={name:{'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()} for name in SERVICE}
            for name in SERVICE: (directory/name).write_bytes(data)
            verify(directory,entries)
            (directory/SERVICE[0]).write_bytes(b'corrupted')
            with self.assertRaises(ValueError): verify(directory,entries)
            (directory/SERVICE[0]).unlink()
            with self.assertRaises(ValueError): verify(directory,entries)

    def test_wrong_run_path_binary_or_duplicate_manifest_is_rejected(self):
        entries=inventory('\n'.join(f'{n} 3 '+('a'*64) for n in SERVICE))
        manifest={'run_id':'safe-run','deployment_directory':REMOTE+'/deploy/safe-run',
                  'binaries':[{'file':n,'sha256':'a'*64} for n in SERVICE]}
        verify_manifest(manifest,entries,'safe-run')
        for bad in (dict(manifest,run_id='other'),dict(manifest,deployment_directory='/outside'),
                    dict(manifest,binaries=manifest['binaries']*2),dict(manifest,binaries=[])):
            with self.assertRaises(ValueError): verify_manifest(bad,entries,'safe-run')


if __name__=='__main__': unittest.main()
