"""Native cache implementation cross-checked against Python reference and real files."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FRONTENDS = json.loads((ROOT / "frontend/standalone/frontends.json").read_text())
NEWEST = FRONTENDS[0]
OLDER = FRONTENDS[1]


def url(frontend, path):
    return "https://tv.scdn.co/ps5/v2/" + frontend["id"] + "/" + path


def asset_urls(frontend):
    return (("C", url(frontend, "js/" + frontend["vendor"])), ("D", url(frontend, "css/spotifytv.css")))


def bundle(frontend, name="spotifytv.js"):
    return ROOT / "frontend/bundles" / frontend["id"] / name
sys.path.insert(0,str(ROOT / "frontend/cache-analysis"))
from cache_record import rebuild_record, salted_sha1


def fixture(body,identifier,salt,wide=False):
    chunks=[];typed=hashlib.sha1()
    def field(raw,tag):
        chunks.append(raw);typed.update(struct.pack("<I",tag));typed.update(raw)
    def string(value,wide=False):
        if value is None:field(struct.pack("<I",0xffffffff),11);return
        raw=value.encode("utf-16-le" if wide else "latin1")
        field(struct.pack("<I",len(value)),11);field(bytes([not wide]),3);field(raw,101)
    header=b"console-specific opaque response headers\0"
    field(struct.pack("<I",16),11);string("");string("Resource");string(identifier,wide);string(None)
    field(bytes(range(20)),101);field(bytes(range(20)),101);field(struct.pack("<d",123.5),29)
    field(salted_sha1(header,salt),101);field(struct.pack("<Q",len(header)),13)
    field(salted_sha1(body,salt),101);field(struct.pack("<Q",len(body)),13);field(b"\1",3)
    return b"".join(chunks)+typed.digest()+header+body


class WatcherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory(prefix="spotless-watcher-")
        cls.root=Path(cls.temp.name);cls.home=cls.root/"state";cls.home.mkdir();cls.cache=cls.root/"cache"
        cls.resource=cls.cache/"Records"/("A"*40)/"Resource";cls.resource.mkdir(parents=True)
        cls.binary=cls.root/"core"
        command=[os.environ.get("SPOTLESS_TEST_CC","cc"),"-D_DEFAULT_SOURCE","-std=c11","-O2","-Wall","-Wextra","-Werror","-Wno-unused-function"]
        if os.environ.get("SPOTLESS_TEST_SANITIZE")=="1":
            command += ["-O1","-g","-fsanitize=address,undefined","-fno-omit-frame-pointer"]
        command += ['-DHOME="'+str(cls.home)+'"','-DCACHE="'+str(cls.cache)+'/"',str(ROOT/"tests/watcher_core.c"),"-o",str(cls.binary)]
        subprocess.run(command,check=True)
        cls.source=bundle(NEWEST).read_bytes();cls.js=bundle(NEWEST,"spotifytv.standalone.js")

    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()

    def setUp(self):
        for p in self.home.iterdir():shutil.rmtree(p) if p.is_dir() else p.unlink()
        for p in self.resource.iterdir():p.unlink()
        self.salt=b"new-salt";(self.cache/"salt").write_bytes(self.salt)
        self.record=self.resource/("B"*40)
        self.original=fixture(self.source,url(NEWEST,"js/spotifytv.js"),self.salt)
        self.record.write_bytes(self.original);self.record.chmod(0o640)
        for letter,address in asset_urls(NEWEST):
            (self.resource/(letter*40)).write_bytes(fixture(b"nonempty asset",address,self.salt))

    def run_core(self,action,argument=None):
        return subprocess.run([str(self.binary),action,str(argument or self.js)],capture_output=True,text=True)

    def test_digest_reference_vectors_and_block_boundaries(self):
        path=self.root/"digest-input"
        for size in (1,3,55,56,63,64,65,127,128,129,10000):
            data=bytes(i%251 for i in range(size));path.write_bytes(data)
            for algorithm in ("sha1","sha256"):
                result=self.run_core(algorithm,path)
                self.assertEqual(result.returncode,0)
                self.assertEqual(result.stdout.strip(),getattr(hashlib,algorithm)(data).hexdigest())

    def test_readiness_waits_five_seconds_and_resets_on_changes(self):
        self.assertEqual(subprocess.run([str(self.binary),"ready"]).returncode,0)

    def test_native_rebuild_matches_reference_preserves_mode_and_is_idempotent(self):
        self.assertEqual(self.run_core("apply").returncode,0)
        expected=rebuild_record(self.original,self.js.read_bytes(),self.salt)
        self.assertEqual(self.record.read_bytes(),expected)
        self.assertEqual(self.record.stat().st_mode&0o777,0o640)
        inode=self.record.stat().st_ino;mtime=self.record.stat().st_mtime_ns
        self.assertEqual(self.run_core("apply").returncode,0)
        self.assertEqual((self.record.stat().st_ino,self.record.stat().st_mtime_ns),(inode,mtime))
        self.assertEqual((self.home/"original.record").read_bytes(),self.original)
        self.assertEqual(self.run_core("restore").returncode,0)
        self.assertEqual(self.record.read_bytes(),self.original)

    def test_utf16_metadata_and_different_salt(self):
        self.salt=b"salt-two";(self.cache/"salt").write_bytes(self.salt)
        self.original=fixture(self.source,url(NEWEST,"js/spotifytv.js"),self.salt,wide=True)
        self.record.write_bytes(self.original)
        # Other assets must also validate against this console's salt.
        self.set_assets_for_salt()
        self.assertEqual(self.run_core("apply").returncode,0)
        self.assertEqual(self.record.read_bytes(),rebuild_record(self.original,self.js.read_bytes(),self.salt))

    def set_assets_for_salt(self):
        for letter,address in asset_urls(NEWEST):
            (self.resource/(letter*40)).write_bytes(fixture(b"asset",address,self.salt))

    def test_corruption_missing_assets_and_unknown_frontend_refused(self):
        for changed in (self.original[:-1],self.original[:-1]+bytes([self.original[-1]^1]),fixture(b"unknown frontend",url(NEWEST,"js/spotifytv.js"),self.salt)):
            self.record.write_bytes(changed)
            self.assertNotEqual(self.run_core("apply").returncode,0)
            self.assertEqual(self.record.read_bytes(),changed)
        self.record.write_bytes(self.original);(self.resource/("D"*40)).unlink()
        self.assertNotEqual(self.run_core("apply").returncode,0)
        self.assertFalse((self.home/"original.record").exists())

    def test_malformed_metadata_and_wrong_salt_never_write(self):
        cases=[self.original[:n] for n in (1,3,12,80,184)]
        for offset,value in ((0,17),(4,0x7fffffff)):
            changed=bytearray(self.original);struct.pack_into("<I",changed,offset,value);cases.append(bytes(changed))
        for changed in cases:
            self.record.write_bytes(changed)
            self.assertNotEqual(self.run_core("apply").returncode,0)
            self.assertFalse((self.home/"original.record").exists())
        self.record.write_bytes(self.original);(self.cache/"salt").write_bytes(b"bad-salt")
        self.assertNotEqual(self.run_core("apply").returncode,0)
        self.assertEqual(self.record.read_bytes(),self.original)

    def test_already_patched_detected_even_after_optional_assets_evicted(self):
        self.assertEqual(self.run_core("apply").returncode,0)
        (self.resource/("C"*40)).unlink();(self.resource/("D"*40)).unlink()
        inode=self.record.stat().st_ino
        scan=self.run_core("scan")
        self.assertEqual(scan.stdout.strip(),"0 2 0 0 1")
        self.assertEqual(self.record.stat().st_ino,inode)

    def test_duplicate_bundle_and_stale_backup_refused(self):
        duplicate=self.resource/("E"*40);duplicate.write_bytes(self.original)
        self.assertNotEqual(self.run_core("apply").returncode,0);duplicate.unlink()
        (self.home/"original.record").write_bytes(b"prior state")
        self.assertNotEqual(self.run_core("apply").returncode,0)
        self.assertEqual((self.home/"original.record").read_bytes(),b"prior state")
        self.assertEqual(self.record.read_bytes(),self.original)

    def test_restore_refuses_changed_live_record_and_path_escape(self):
        self.assertEqual(self.run_core("apply").returncode,0)
        self.record.write_bytes(b"unexpected live content")
        self.assertNotEqual(self.run_core("restore").returncode,0)
        self.assertEqual(self.record.read_bytes(),b"unexpected live content")
        (self.home/"record-path").write_bytes(b"/system_ex/other")
        self.assertNotEqual(self.run_core("restore").returncode,0)

    def install_frontend(self,frontend,letter):
        """Cache a frontend's assets beside whatever is already there."""
        record=self.resource/(letter*40)
        record.write_bytes(fixture(bundle(frontend).read_bytes(),url(frontend,"js/spotifytv.js"),self.salt))
        for offset,(_,address) in enumerate(asset_urls(frontend),1):
            (self.resource/(chr(ord(letter)+offset)*40)).write_bytes(fixture(b"asset",address,self.salt))
        return record

    def test_every_supported_frontend_applies_and_restores(self):
        for frontend in FRONTENDS:
            with self.subTest(frontend=frontend["id"]):
                for p in self.resource.iterdir():p.unlink()
                for p in self.home.iterdir():shutil.rmtree(p) if p.is_dir() else p.unlink()
                record=self.install_frontend(frontend,"A");original=record.read_bytes()
                self.assertEqual(self.run_core("apply").returncode,0)
                expected=bundle(frontend,"spotifytv.standalone.js").read_bytes()
                self.assertEqual(record.read_bytes(),rebuild_record(original,expected,self.salt))
                self.assertEqual(self.run_core("restore").returncode,0)
                self.assertEqual(record.read_bytes(),original)

    def test_upgrade_from_older_patched_frontend_keeps_old_backup(self):
        for p in self.resource.iterdir():p.unlink()
        old=self.install_frontend(OLDER,"A");old_original=old.read_bytes()
        self.assertEqual(self.run_core("apply").returncode,0)
        old_patched=old.read_bytes()
        new=self.install_frontend(NEWEST,"D");new_original=new.read_bytes()
        self.assertEqual(self.run_core("scan").stdout.strip(),"0 1 1 1 1")
        self.assertEqual(self.run_core("apply").returncode,0)
        self.assertEqual(new.read_bytes(),rebuild_record(new_original,self.js.read_bytes(),self.salt))
        self.assertEqual(old.read_bytes(),old_patched)
        retired=self.home/"old-backup-1"
        self.assertEqual((retired/"original.record").read_bytes(),old_original)
        self.assertEqual((retired/"patched.record").read_bytes(),old_patched)
        self.assertEqual((retired/"record-path").read_bytes(),str(old).encode())
        self.assertEqual(self.run_core("restore").returncode,0)
        self.assertEqual(new.read_bytes(),new_original)

    def test_reinstalled_spotify_with_new_salt_can_be_patched_again(self):
        self.assertEqual(self.run_core("apply").returncode,0)
        self.salt=b"salt-two";(self.cache/"salt").write_bytes(self.salt)
        self.original=fixture(self.source,url(NEWEST,"js/spotifytv.js"),self.salt)
        self.record.write_bytes(self.original);self.set_assets_for_salt()
        self.assertEqual(self.run_core("apply").returncode,0)
        self.assertEqual(self.record.read_bytes(),rebuild_record(self.original,self.js.read_bytes(),self.salt))
        self.assertTrue((self.home/"old-backup-1/original.record").exists())

    def test_unsupported_frontend_is_named_and_untouched(self):
        for p in self.resource.iterdir():p.unlink()
        unknown={"id":"0123abc","vendor":"vendors.x.js"}
        record=self.resource/("A"*40)
        record.write_bytes(fixture(b"future frontend",url(unknown,"js/spotifytv.js"),self.salt))
        before=record.read_bytes()
        self.assertNotEqual(self.run_core("apply").returncode,0)
        self.assertEqual(self.run_core("unsupported").stdout.strip(),"0123abc")
        self.assertEqual(record.read_bytes(),before)


if __name__=="__main__":unittest.main()
