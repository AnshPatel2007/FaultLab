import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'host'))
from package_source import package, verify, extract, ROOT_FILES, SOURCE_DIRS, REQUIRED, MANIFEST
from setup_check import version, target_facts, qnx_environment, build_paths


class DistributionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.base=Path(self.temp.name); self.source=self.base/'source'; self.source.mkdir()
        for name in SOURCE_DIRS: (self.source/name).mkdir()
        for name in REQUIRED:
            path=self.source/name;path.parent.mkdir(exist_ok=True);path.write_text('source\n',encoding='utf-8')
        self.archive=self.base/'source.zip'
    def tearDown(self): self.temp.cleanup()

    def test_package_excludes_local_state_and_extracts_to_a_new_space_path(self):
        for name in ('artifacts','build','.git','.local','.ssh'):
            directory=self.source/name;directory.mkdir();(directory/'secret').write_text('must not ship')
        cache=self.source/'host/__pycache__';cache.mkdir();(cache/'cache.pyc').write_bytes(b'cache')
        summary=package(self.source,self.archive)
        self.assertEqual(summary['files'],len(REQUIRED))
        destination=self.base/'fresh source with spaces'
        self.assertEqual(extract(self.archive,destination)['sha256'],summary['sha256'])
        self.assertFalse((destination/'artifacts').exists());self.assertFalse((destination/'.ssh').exists())
        self.assertEqual((destination/'README.md').read_bytes(),(self.source/'README.md').read_bytes())
        with self.assertRaises(FileExistsError): extract(self.archive,destination)
        with self.assertRaises(FileExistsError): package(self.source,self.archive)

    def test_unchanged_sources_produce_identical_archives(self):
        first=package(self.source,self.archive)
        second=package(self.source,self.base/'second.zip')
        self.assertEqual(first['sha256'],second['sha256'])

    def test_unexpected_files_in_source_are_rejected(self):
        (self.source/'host/private.pem').write_text('not source')
        with self.assertRaises(ValueError): package(self.source,self.archive)
        self.assertFalse(self.archive.exists())

    def test_readme_images_are_packaged_only_from_docs_images(self):
        png=b'\x89PNG\r\n\x1a\n'+b'\0'*32
        images=self.source/'docs/images';images.mkdir()
        (images/'screen.png').write_bytes(png)
        summary=package(self.source,self.archive)
        self.assertEqual(summary['files'],len(REQUIRED)+1)
        (self.source/'ui/favicon.svg').write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg"/>')
        self.assertEqual(package(self.source,self.base/'with-icon.zip')['files'],len(REQUIRED)+2)
        for index,(place,data) in enumerate([('host/screen.png',png),('docs/images/nested/screen.png',png),
                                              ('docs/images/fake.png',b'not a png'),('docs/icon.svg',b'<svg/>'),
                                              ('ui/icons/nested.svg',b'<svg/>'),('ui/fake.svg',b'<script>')]):
            with self.subTest(place=place):
                path=self.source/place;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)
                with self.assertRaises(ValueError): package(self.source,self.base/f'bad-{index}.zip')
                path.unlink()

    def rewrite(self,change):
        package(self.source,self.archive)
        with zipfile.ZipFile(self.archive) as z: content={n:z.read(n) for n in z.namelist()}
        change(content)
        altered=self.base/'altered.zip'
        with zipfile.ZipFile(altered,'w') as z:
            for name,data in content.items(): z.writestr(name,data)
        return altered

    def test_modified_missing_extra_and_traversal_entries_are_rejected(self):
        edits=[lambda c:c.update({'README.md':b'tampered'}),lambda c:c.pop('LICENSE'),
               lambda c:c.update({'host/extra.py':b'extra'}),lambda c:c.update({'../escape.py':b'bad'})]
        for edit in edits:
            with self.subTest(edit=edit):
                # Each alteration uses an independently packaged fresh source.
                self.archive=self.base/('input-'+str(edits.index(edit))+'.zip')
                changed=self.rewrite(edit)
                with self.assertRaises(ValueError): verify(changed)

    def test_legacy_and_prefixed_tool_versions(self):
        for text,want in [('v24.11.0',(24,11,0)),('cmake version 4.4.5',(4,4,5)),('1.13.2',(1,13,2)),('gcc (GCC) 12.2.0',(12,2,0))]:
            self.assertEqual(version(text),want)
        with self.assertRaises(ValueError): version('unknown')

    def test_source_and_sdk_whitespace_fail_before_compilation(self):
        # The user's temporary directory may itself contain spaces.
        anchor=Path(Path.cwd().anchor)
        self.assertIn('no whitespace',build_paths(anchor/'source',anchor/'sdk'))
        for paths in [(anchor/'space path',anchor/'sdk'),(anchor/'source',anchor/'sdk path')]:
            with self.assertRaisesRegex(ValueError,'without whitespace'): build_paths(*paths)

    def test_target_diagnostics_reject_wrong_os_arch_user_and_low_storage(self):
        good='QNX\n8.0.0\nx86_64\n0\nFilesystem 1024-blocks Used Available Capacity Mounted on\n/dev/hd 62000 30000 32000 49% /data/\nFiles : 3072 total 128 avail\n'
        self.assertEqual(target_facts(good)['free_kib'],32000)
        for change in [good.replace('QNX','Linux'),good.replace('x86_64','aarch64'),good.replace('\n0\n','\n1000\n'),good.replace('32000','4000'),good.replace('128 avail','0 avail'),good.replace('128 avail','unknown avail')]:
            with self.assertRaises(ValueError): target_facts(change)

    def test_sdk_environment_is_process_local_and_filtered(self):
        sdp=self.base/'sdk with spaces';sdp.mkdir();(sdp/'qnxsdp-env.bat').write_text('rem fixture')
        text='QNX_HOST=C:/sdk/host\nQNX_TARGET=C:/sdk/target\nPATH=C:/sdk/bin\nSDK_PRIVATE_VALUE=do-not-export\n'
        with patch.dict(os.environ,{'SystemRoot':'C:/Windows'},clear=True),patch('setup_check.run',return_value=text) as mocked:
            env=qnx_environment(sdp)
            self.assertNotIn('SDK_PRIVATE_VALUE',env)
            self.assertNotIn('QNX_HOST',os.environ)
            self.assertEqual(env['QNX_TARGET'],'C:/sdk/target')
            self.assertIsInstance(mocked.call_args.args[0],str)
            self.assertIn('sdk with spaces',mocked.call_args.args[0])


if __name__=='__main__': unittest.main()
