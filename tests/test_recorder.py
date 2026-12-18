import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from recorder import CHUNK_LIMIT, Problem, RecorderServer, Storage, atomic_json, slug


def create_body(count=2):
    return {'name':'Acabado de pieza','operator':'Operario QA','table_height_cm':75,
        'cameras':[{'label':'Front' if i==0 else f'Side {i}', 'device_label':f'USB Webcam {i}',
                    'mime_type':'video/webm;codecs=vp8','settings':{'width':1280,'height':720,'frameRate':25}}
                   for i in range(count)]}


def finish_body(cameras):
    return {'started_at':'2026-12-18T10:00:00.000Z','ended_at':'2026-12-18T10:00:10.000Z',
        'duration_s':10,'stop_reason':'manual','cameras':[
            {'camera_id':camera['camera_id'],'bytes':camera['bytes'],'error':None,
             'start_offset_ms':index*.5,'stop_offset_ms':10000+index*.5}
            for index,camera in enumerate(cameras)]}


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory()
        self.root=Path(self.temporary.name);self.store=Storage(self.root)

    def tearDown(self):self.temporary.cleanup()

    def test_windows_safe_names_preserve_labels_and_never_overwrite(self):
        body=create_body();body.update(name='CON: ../Prueba',operator='NUL')
        body['cameras'][0]['label']='../../COM1'
        first=self.store.create(body);second=self.store.create(body)
        self.assertNotEqual(first['relative_path'],second['relative_path'])
        self.assertEqual(first['name'],body['name'])
        self.assertIn('p-NUL',first['relative_path'])
        self.assertEqual(len(Path(first['relative_path']).parts),3)
        for camera in first['cameras']:
            self.assertNotIn('/',camera['filename'])
            self.assertNotIn('..',camera['filename'])
        for name in ('CON','LPT1','COM1','AUX','NUL',''):
            self.assertTrue(slug(name).startswith('p-'))

    def test_idempotent_chunks_preserve_bytes_and_reject_conflicts(self):
        row=self.store.create(create_body(1));sid=row['session_id'];cid='camera-01'
        self.assertEqual(self.store.append(sid,cid,0,b'abc')['bytes'],3)
        self.assertTrue(self.store.append(sid,cid,0,b'abc')['duplicate'])
        self.store.append(sid,cid,3,b'def')
        for offset,data in ((0,b'xxx'),(9,b'x'),(4,b'efg')):
            with self.assertRaises(Problem) as error:self.store.append(sid,cid,offset,data)
            self.assertEqual(error.exception.status,409)
        folder,_=self.store.get(sid)
        self.assertEqual((folder/(row['cameras'][0]['filename']+'.part')).read_bytes(),b'abcdef')

    def test_chunk_retry_recovers_manifest_write_failure_without_duplication(self):
        row=self.store.create(create_body(1));sid=row['session_id']
        with patch('recorder.atomic_json',side_effect=OSError('disk temporarily unavailable')):
            with self.assertRaises(OSError):self.store.append(sid,'camera-01',0,b'abc')
        response=self.store.append(sid,'camera-01',0,b'abc')
        self.assertTrue(response['duplicate'])
        folder,_=self.store.get(sid)
        self.assertEqual(json.loads((folder/'session.json').read_text())['cameras'][0]['bytes'],3)

    def test_finish_verifies_all_files_before_renaming_and_is_idempotent(self):
        row=self.store.create(create_body());sid=row['session_id']
        self.store.append(sid,'camera-01',0,b'front');self.store.append(sid,'camera-02',0,b'side')
        body=finish_body(row['cameras']);body['cameras'][1]['bytes']+=1
        with self.assertRaises(Problem):self.store.finish(sid,body)
        folder,_=self.store.get(sid)
        self.assertEqual(len(list(folder.glob('*.part'))),2)
        body['cameras'][1]['bytes']-=1
        self.assertEqual(self.store.finish(sid,body)['status'],'completed')
        self.assertEqual(self.store.finish(sid,body)['status'],'completed')
        self.assertEqual(len(list(folder.glob('*.webm'))),2)
        self.assertFalse(list(folder.glob('*.part')))
        with self.assertRaises(Problem):self.store.append(sid,'camera-01',5,b'!')
        body['duration_s']=11
        with self.assertRaises(Problem):self.store.finish(sid,body)

    def test_finish_retry_persists_manifest_after_rename_succeeded(self):
        row=self.store.create(create_body(1));sid=row['session_id']
        self.store.append(sid,'camera-01',0,b'front');body=finish_body(row['cameras'])
        with patch('recorder.atomic_json',side_effect=OSError('disk temporarily unavailable')):
            with self.assertRaises(OSError):self.store.finish(sid,body)
        self.store.finish(sid,body)
        folder,_=self.store.get(sid)
        self.assertEqual(json.loads((folder/'session.json').read_text())['status'],'completed')

    def test_camera_failure_is_partial_and_restart_retains_files(self):
        row=self.store.create(create_body());sid=row['session_id']
        self.store.append(sid,'camera-01',0,b'front')
        body=finish_body(row['cameras']);body['cameras'][1]['error']='Disconnected'
        self.assertEqual(self.store.finish(sid,body)['status'],'partial')
        reloaded=Storage(self.root);folder,loaded=reloaded.get(sid)
        self.assertEqual(loaded['cameras'][1]['error'],'Disconnected')
        self.assertTrue((folder/loaded['cameras'][0]['filename']).exists())

    def test_restart_marks_unfinished_session_without_discarding_part_file(self):
        row=self.store.create(create_body(1));sid=row['session_id']
        self.store.append(sid,'camera-01',0,b'partial-recording')
        restarted=Storage(self.root);folder,loaded=restarted.get(sid)
        self.assertEqual(loaded['status'],'interrupted')
        self.assertEqual((folder/(loaded['cameras'][0]['filename']+'.part')).read_bytes(),b'partial-recording')
        with self.assertRaises(Problem):restarted.append(sid,'camera-01',17,b'x')

    def test_traversal_and_symlink_escape_are_rejected(self):
        row=self.store.create(create_body(1));folder,_=self.store.get(row['session_id'])
        row['cameras'][0]['filename']='../../../../outside.webm'
        with self.assertRaises(Problem):self.store.append(row['session_id'],'camera-01',0,b'abc')
        row['cameras'][0]['filename']='escape.webm'
        try:(folder/'escape.webm.part').symlink_to(self.root.parent/'outside.webm')
        except (OSError,NotImplementedError):return  # Windows may not grant symlink creation.
        with self.assertRaises(Problem):self.store.append(row['session_id'],'camera-01',0,b'abc')

    def test_bad_capture_configuration_and_finish_payload(self):
        for changes in ({'cameras':[]},{'cameras':[{}]*17},{'table_height_cm':True},
                        {'table_height_cm':19},{'table_height_cm':75.5},{'name':'x\n'}):
            body={**create_body(),**changes}
            with self.subTest(changes=changes),self.assertRaises(Problem):self.store.create(body)
        row=self.store.create(create_body(1))
        for cameras in ([None],[{'camera_id':[]}],[{'camera_id':'wrong'}]):
            body={**finish_body(row['cameras']),'cameras':cameras}
            with self.subTest(cameras=cameras),self.assertRaises(Problem):self.store.finish(row['session_id'],body)

    def test_invalid_manifest_is_reported_without_hiding_other_sessions(self):
        row=self.store.create(create_body(1));folder=self.root/'day'/'operator'/'broken';folder.mkdir(parents=True)
        (folder/'session.json').write_text('not json')
        restarted=Storage(self.root)
        self.assertEqual(len(restarted.warnings),1)
        self.assertEqual(restarted.recent()[0]['session_id'],row['session_id'])


class HTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary=tempfile.TemporaryDirectory();cls.store=Storage(cls.temporary.name)
        cls.server=RecorderServer(('127.0.0.1',0),cls.store)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
        cls.base=f'http://127.0.0.1:{cls.server.server_address[1]}'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close();cls.thread.join();cls.temporary.cleanup()

    def call(self,path,method='GET',body=None,headers=None):
        headers={'X-Recorder-Token':self.server.token,**(headers or {})}
        if isinstance(body,dict):body=json.dumps(body).encode();headers['Content-Type']='application/json'
        request=urllib.request.Request(self.base+path,data=body,headers=headers,method=method)
        try:response=urllib.request.urlopen(request,timeout=5)
        except urllib.error.HTTPError as error:response=error
        with response:return response.status,response.headers,response.read()

    def test_static_only_exposes_app_assets(self):
        for path in ('/','/app.js','/style.css','/branding/eu-emblem.png'):
            status,headers,_=self.call(path);self.assertEqual(status,200)
            self.assertIn("frame-ancestors 'none'",headers['Content-Security-Policy'])
        for path in ('/.env','/recorder.py','/recordings/','/../.env'):
            self.assertEqual(self.call(path)[0],404)

    def test_token_origin_and_host_restrictions(self):
        for headers in ({'X-Recorder-Token':'wrong'}, {'Origin':'https://example.invalid'},
                        {'Host':'attacker.invalid'}, {'Sec-Fetch-Site':'cross-site'}):
            self.assertEqual(self.call('/api/sessions','POST',create_body(),headers)[0],403)

    def test_real_http_upload_finalize_download_and_range(self):
        status,_,raw=self.call('/api/sessions','POST',create_body(1));self.assertEqual(status,201)
        row=json.loads(raw);sid=row['session_id']
        chunk=f'/api/sessions/{sid}/chunks/camera-01/0'
        self.assertEqual(self.call(chunk,'PUT',b'abcdef')[0],200)
        self.assertTrue(json.loads(self.call(chunk,'PUT',b'abcdef')[2])['duplicate'])
        self.assertEqual(self.call(f'/api/sessions/{sid}/cameras/camera-01/video')[0],404)
        row['cameras'][0]['bytes']=6
        status,_,raw=self.call(f'/api/sessions/{sid}/finish','POST',finish_body(row['cameras']))
        self.assertEqual((status,json.loads(raw)['status']),(200,'completed'))
        status,headers,raw=self.call(f'/api/sessions/{sid}/cameras/camera-01/video',headers={'Range':'bytes=1-3'})
        self.assertEqual((status,raw),(206,b'bcd'))
        self.assertEqual(headers['Content-Range'],'bytes 1-3/6')
        self.assertEqual(self.call(f'/api/sessions/{sid}/cameras/camera-01/video',headers={'Range':'bytes=99-'})[0],416)
        status,headers,raw=self.call(f'/api/sessions/{sid}/cameras/camera-01/download')
        self.assertEqual(raw,b'abcdef');self.assertIn('attachment',headers['Content-Disposition'])

    def test_invalid_json_and_large_chunk_are_rejected(self):
        self.assertEqual(self.call('/api/sessions','POST',b'{',{'Content-Type':'application/json'})[0],400)
        self.assertEqual(self.call('/api/sessions','POST',b'[]',{'Content-Type':'application/json'})[0],400)
        self.assertEqual(self.call('/api/sessions','POST',b'{"table_height_cm":NaN}',{'Content-Type':'application/json'})[0],400)
        self.assertEqual(self.call('/api/sessions','POST',b'abc')[0],415)
        _,_,raw=self.call('/api/sessions','POST',create_body(1));row=json.loads(raw)
        self.assertEqual(self.call(f'/api/sessions/{row["session_id"]}/chunks/camera-01/0','PUT',b'x',{'Content-Length':str(CHUNK_LIMIT+1)})[0],413)


if __name__=='__main__':unittest.main()
