#!/usr/bin/env python3
"""POSTURE local USB recorder. Python 3.10+ standard library only."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import re
import secrets
import shutil
import sys
import threading
import unicodedata
import uuid
import webbrowser
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
CHUNK_LIMIT = 4 * 1024 * 1024
JSON_LIMIT = 128 * 1024
MAX_CAMERAS = 16
FORMATS = {'video/webm':'.webm', 'video/mp4':'.mp4'}
STATIC = {'/':('index.html','text/html; charset=utf-8'),
          '/app.js':('app.js','text/javascript; charset=utf-8'),
          '/style.css':('style.css','text/css; charset=utf-8'),
          '/branding/eu-emblem.png':('branding/eu-emblem.png','image/png'),
          '/favicon.ico':('branding/posture.svg','image/svg+xml')}


class Problem(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


def now():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')


def slug(value, fallback='session'):
    ascii_name = unicodedata.normalize('NFKD',value).encode('ascii','ignore').decode()
    name = re.sub(r'[^a-zA-Z0-9_-]+','-',ascii_name).strip('-_')[:60] or fallback
    # Prefix avoids Windows reserved device names, even with custom labels.
    return 'p-'+name


def text(value, field, limit=120):
    if not isinstance(value,str) or len(value)>limit or any(ord(c)<32 for c in value):
        raise Problem(422,f'{field}: texto de hasta {limit} caracteres.')
    return value.strip()


def finite(value, field, maximum):
    if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=maximum:
        raise Problem(422,f'{field}: número inválido.')
    return value


def timestamp(value, field):
    try:
        if not isinstance(value,str) or len(value)>40:raise ValueError()
        parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
        if parsed.tzinfo is None:raise ValueError()
    except (ValueError,TypeError):raise Problem(422,f'{field}: fecha ISO 8601 con zona horaria.')
    return value


def atomic_json(path, value):
    temporary=path.with_suffix('.json.tmp')
    with temporary.open('w',encoding='utf-8',newline='\n') as stream:
        json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False)
        stream.write('\n');stream.flush();os.fsync(stream.fileno())
    temporary.replace(path)


class Storage:
    def __init__(self, root):
        self.root=Path(root).resolve()
        self.root.mkdir(parents=True,exist_ok=True)
        self.lock=threading.RLock()
        self.sessions={}
        self.warnings=[]
        for manifest in self.root.glob('*/*/*/session.json'):
            try:
                if not manifest.resolve().is_relative_to(self.root):continue
                row=json.loads(manifest.read_text(encoding='utf-8'))
                sid=row['session_id']
                if not re.fullmatch(r'[0-9a-f]{32}',sid):continue
                if row.get('schema_version')!='posture.recorder.v1':continue
                folder=manifest.parent
                if row['status'] in ('prepared','recording'):
                    row.update(status='interrupted',updated_at=now(),
                        error='La aplicación se cerró antes de confirmar el guardado. Se conservan los archivos .part.')
                    atomic_json(manifest,row)
                self.sessions[sid]=(folder,row)
            except (OSError,ValueError,KeyError,TypeError):
                self.warnings.append(str(manifest.relative_to(self.root)))

    def save(self, folder, row):
        atomic_json(folder/'session.json',row)

    def create(self, body):
        name=text(body.get('name',''),'Nombre') or 'Grabación'
        operator=text(body.get('operator',''),'Operario')
        height=body.get('table_height_cm')
        if height is not None and (type(height) is not int or not 20<=height<=200):
            raise Problem(422,'Altura de mesa: centímetros enteros entre 20 y 200, o vacío.')
        cameras=body.get('cameras')
        if not isinstance(cameras,list) or not 1<=len(cameras)<=MAX_CAMERAS:
            raise Problem(422,f'Selecciona de 1 a {MAX_CAMERAS} cámaras.')
        entries=[]
        for index,camera in enumerate(cameras,1):
            if not isinstance(camera,dict):raise Problem(422,'Cámara inválida.')
            label=text(camera.get('label',''), 'Nombre de cámara',80) or f'Cámara {index}'
            mime=text(camera.get('mime_type',''),'Formato',100)
            extension=FORMATS.get(mime.split(';')[0])
            if not extension:raise Problem(422,'Formato de vídeo no admitido.')
            settings=camera.get('settings',{})
            if not isinstance(settings,dict):raise Problem(422,'Configuración de cámara inválida.')
            actual={key:finite(settings[key],key,16384 if key!='frameRate' else 240)
                    for key in ('width','height','frameRate') if key in settings}
            filename=f'camera-{index:02d}_{slug(label)}{extension}'
            entries.append({'camera_id':f'camera-{index:02d}', 'label':label,
                'device_label':text(camera.get('device_label',''),'Dispositivo',240),
                'settings':actual, 'mime_type':mime,'filename':filename,'bytes':0,'status':'pending'})
        local=datetime.now().astimezone();sid=uuid.uuid4().hex
        relative=Path(local.strftime('%Y-%m-%d'))/slug(operator or 'sin-operario')/(
            local.strftime('%H-%M-%S-%f')[:12]+'_'+slug(name)+'_'+sid[:8])
        folder=(self.root/relative).resolve()
        if not folder.is_relative_to(self.root):raise Problem(403,'Carpeta no permitida.')
        row={'schema_version':'posture.recorder.v1','session_id':sid,'name':name,'operator':operator or None,
             'table_height_cm':height,'created_at':now(),'updated_at':now(),'status':'prepared',
             'relative_path':relative.as_posix(),'server_local_timezone':str(local.tzinfo),
             'audio':False,'cameras':entries,
             'synchronization':'Browser start/stop commands in one event-loop turn; no hardware synchronization.'}
        with self.lock:
            folder.mkdir(parents=True,exist_ok=False)
            self.save(folder,row);self.sessions[sid]=(folder,row)
        return row

    def get(self, sid):
        try:folder,row=self.sessions[sid]
        except KeyError:raise Problem(404,'Grabación no disponible.')
        if not folder.resolve().is_relative_to(self.root):raise Problem(403,'Carpeta no permitida.')
        return folder,row

    def camera(self, row, cid):
        camera=next((c for c in row['cameras'] if c['camera_id']==cid),None)
        if not camera:raise Problem(404,'Cámara no disponible.')
        return camera

    def camera_path(self, folder, camera, partial=False):
        path=folder/(camera['filename']+('.part' if partial else ''))
        if not path.resolve().is_relative_to(folder.resolve()):raise Problem(403,'Archivo no permitido.')
        return path

    def append(self, sid, cid, offset, data):
        if not data:raise Problem(422,'Bloque de vídeo vacío.')
        with self.lock:
            folder,row=self.get(sid);camera=self.camera(row,cid)
            if row['status'] not in ('prepared','recording'):
                raise Problem(409,'Esta grabación ya está cerrada.')
            path=self.camera_path(folder,camera,True)
            length=path.stat().st_size if path.exists() else 0
            if offset<length:
                with path.open('rb') as stream:
                    stream.seek(offset)
                    duplicate=offset+len(data)<=length and stream.read(len(data))==data
                if not duplicate:raise Problem(409,'El bloque no coincide con los bytes guardados.')
                camera.update(bytes=length,status='recording')
                row.update(status='recording',updated_at=now());self.save(folder,row)
                return {'bytes':length,'duplicate':True}
            if offset!=length:raise Problem(409,f'Offset incorrecto. Hay {length} bytes guardados.')
            with path.open('ab') as stream:
                try:
                    stream.write(data);stream.flush();os.fsync(stream.fileno())
                except OSError:
                    # Preserve a retryable boundary if disk space runs out mid-write.
                    stream.truncate(length);stream.flush()
                    raise
            camera.update(bytes=length+len(data),status='recording')
            row.update(status='recording',updated_at=now());self.save(folder,row)
            return {'bytes':camera['bytes'],'duplicate':False}

    def finish(self, sid, body):
        signature=hashlib.sha256(json.dumps(body,sort_keys=True,allow_nan=False).encode()).hexdigest()
        with self.lock:
            folder,row=self.get(sid)
            if row['status'] in ('completed','partial'):
                if row.get('finish_signature')==signature:
                    self.save(folder,row)
                    return row
                raise Problem(409,'La grabación ya está cerrada con otros datos.')
            if row['status']=='interrupted':raise Problem(409,'Grabación interrumpida en una ejecución anterior.')
            entries=body.get('cameras')
            if not isinstance(entries,list) or len(entries)!=len(row['cameras']):
                raise Problem(422,'Indica el resultado de todas las cámaras.')
            if any(not isinstance(e,dict) or not isinstance(e.get('camera_id'),str) for e in entries):
                raise Problem(422,'Identificador de cámara inválido.')
            if {e['camera_id'] for e in entries}!={c['camera_id'] for c in row['cameras']}:
                raise Problem(422,'Los identificadores de cámara no coinciden.')
            started=timestamp(body.get('started_at'),'Inicio')
            ended=timestamp(body.get('ended_at'),'Fin')
            duration=finite(body.get('duration_s'),'Duración',7*24*3600)
            reason=text(body.get('stop_reason','manual'),'Motivo',240)
            prepared=[]
            for entry in entries:
                camera=self.camera(row,entry['camera_id'])
                expected=entry.get('bytes')
                if type(expected) is not int or expected<0:raise Problem(422,'Tamaño de vídeo inválido.')
                error=text(entry.get('error') or '', 'Incidencia',500) or None
                start_offset=finite(entry.get('start_offset_ms',0),'Desfase de inicio',7*24*3600*1000)
                stop_offset=finite(entry.get('stop_offset_ms',0),'Desfase de parada',7*24*3600*1000)
                partial=self.camera_path(folder,camera,True);final=self.camera_path(folder,camera)
                # Final may already exist after a crash between rename and manifest write.
                existing=partial if partial.exists() else final
                size=existing.stat().st_size if existing.exists() else 0
                if size!=expected:raise Problem(409,'Faltan bloques de vídeo. Reintenta el guardado.')
                prepared.append((camera,partial,final,size,error,start_offset,stop_offset))
            for camera,partial,final,size,error,start_offset,stop_offset in prepared:
                if partial.exists():partial.replace(final)
                camera.update(bytes=size,error=error,status='completed' if size and not error else 'partial',
                    start_offset_ms=start_offset,stop_offset_ms=stop_offset)
            row.update(status='completed' if all(c['status']=='completed' for c in row['cameras']) else 'partial',
                started_at=started,ended_at=ended,duration_s=duration,stop_reason=reason,
                updated_at=now(),finish_signature=signature)
            self.save(folder,row)
            return row

    def recent(self):
        with self.lock:
            return copy.deepcopy(sorted((row for _,row in self.sessions.values()),key=lambda row:row['created_at'],reverse=True)[:200])


class RecorderServer(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=True

    def __init__(self, address, storage):
        super().__init__(address,Handler)
        self.storage=storage;self.token=secrets.token_urlsafe(32)
        port=self.server_address[1]
        self.hosts={f'localhost:{port}',f'127.0.0.1:{port}'}
        self.origins={'http://'+host for host in self.hosts}


class Handler(BaseHTTPRequestHandler):
    server_version='POSTURE-Recorder/1.0'

    def log_message(self, fmt, *args):
        # Never log binary blocks, headers, tokens or local user metadata.
        if '/chunks/' not in self.path:super().log_message(fmt,*args)

    def response_headers(self, status, mime, size):
        self.send_response(status)
        self.send_header('Content-Type',mime);self.send_header('Content-Length',str(size))
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'")
        self.send_header('Permissions-Policy','camera=(self), microphone=()')
        self.send_header('Connection','close');self.close_connection=True

    def json(self, value, status=200):
        raw=json.dumps(value,ensure_ascii=False,allow_nan=False).encode('utf-8')
        self.response_headers(status,'application/json; charset=utf-8',len(raw));self.end_headers()
        self.wfile.write(raw)

    def body(self, limit, binary=False):
        if self.headers.get('Transfer-Encoding'):raise Problem(400,'Usa Content-Length.')
        try:length=int(self.headers.get('Content-Length','0'))
        except ValueError:raise Problem(400,'Content-Length inválido.')
        if not 0<length<=limit:raise Problem(413,'Tamaño de solicitud no permitido.')
        if not binary and self.headers.get_content_type()!='application/json':
            raise Problem(415,'Usa application/json.')
        self.connection.settimeout(30)
        raw=self.rfile.read(length)
        if len(raw)!=length:raise Problem(400,'Carga incompleta; reintenta el bloque.')
        if binary:return raw
        try:
            value=json.loads(raw,parse_constant=lambda _:(_ for _ in ()).throw(ValueError()))
            if not isinstance(value,dict):raise ValueError()
        except (ValueError,UnicodeDecodeError):raise Problem(400,'Se esperaba un objeto JSON válido.')
        return value

    def file(self, path, mime, download=False):
        with path.open('rb') as stream:
            length=path.stat().st_size;start=0;end=length-1;status=200
            requested=self.headers.get('Range')
            if requested:
                match=re.fullmatch(r'bytes=(\d*)-(\d*)',requested)
                if not match or not any(match.groups()):raise Problem(416,'Rango no admitido.')
                if match[1]:start=int(match[1]);end=min(int(match[2]) if match[2] else end,end)
                else:start=max(0,length-int(match[2]))
                if start>end or start>=length:raise Problem(416,'Rango fuera del archivo.')
                status=206
            size=max(0,end-start+1)
            self.response_headers(status,mime,size);self.send_header('Accept-Ranges','bytes')
            if status==206:self.send_header('Content-Range',f'bytes {start}-{end}/{length}')
            if download:self.send_header('Content-Disposition',f'attachment; filename="{path.name}"')
            self.end_headers();stream.seek(start)
            while size:
                chunk=stream.read(min(size,1024*1024))
                if not chunk:break
                self.wfile.write(chunk);size-=len(chunk)

    def handle_request(self):
        try:
            if self.headers.get('Host','').lower() not in self.server.hosts:
                raise Problem(403,'Abre la aplicación desde localhost.')
            if self.headers.get('Sec-Fetch-Site')=='cross-site':raise Problem(403,'Origen no permitido.')
            origin=self.headers.get('Origin')
            if origin and origin not in self.server.origins:raise Problem(403,'Origen no permitido.')
            path=urlsplit(self.path).path;store=self.server.storage
            if self.command!='GET':
                if not secrets.compare_digest(self.headers.get('X-Recorder-Token',''),self.server.token):
                    raise Problem(403,'Vuelve a abrir la aplicación local para continuar.')
            if self.command=='GET':
                if path in STATIC:
                    filename,mime=STATIC[path];return self.file(ROOT/'static'/filename,mime)
                if path=='/api/config':
                    disk=shutil.disk_usage(store.root)
                    return self.json({'token':self.server.token,'output_directory':str(store.root),
                        'free_bytes':disk.free,'max_cameras':MAX_CAMERAS,'chunk_bytes':CHUNK_LIMIT,
                        'can_open_folder':sys.platform=='win32','warnings':store.warnings})
                if path=='/api/sessions':return self.json(store.recent())
                match=re.fullmatch(r'/api/sessions/([0-9a-f]{32})(?:/cameras/(camera-\d{2})/(video|download)|/(metadata))?',path)
                if match:
                    with store.lock:
                        folder,row=store.get(match[1])
                        if match[4]:return self.file(folder/'session.json','application/json',True)
                        if not match[2]:return self.json(row)
                        camera=store.camera(row,match[2]);file=store.camera_path(folder,camera)
                        if not file.exists():raise Problem(404,'Vídeo aún sin finalizar; se conserva como .part.')
                        mime=camera['mime_type'].split(';')[0]
                    return self.file(file,mime,match[3]=='download')
            elif self.command=='POST':
                if path=='/api/sessions':return self.json(store.create(self.body(JSON_LIMIT)),201)
                match=re.fullmatch(r'/api/sessions/([0-9a-f]{32})/(finish|open-folder)',path)
                if match:
                    if match[2]=='finish':return self.json(store.finish(match[1],self.body(JSON_LIMIT)))
                    if sys.platform!='win32':raise Problem(409,'Abre la ruta mostrada con tu explorador de archivos.')
                    folder,_=store.get(match[1]);os.startfile(str(folder));return self.json({'status':'opened'})
            elif self.command=='PUT':
                match=re.fullmatch(r'/api/sessions/([0-9a-f]{32})/chunks/(camera-\d{2})/(\d{1,15})',path)
                if match:return self.json(store.append(match[1],match[2],int(match[3]),self.body(CHUNK_LIMIT,True)))
            raise Problem(404,'Ruta no disponible.')
        except Problem as error:self.json({'error':error.message},error.status)
        except (BrokenPipeError,ConnectionResetError):pass
        except (OSError,TimeoutError) as error:
            try:self.json({'error':f'No se pudo acceder al disco o completar la transferencia: {error}'},507)
            except OSError:pass

    do_GET=handle_request
    do_POST=handle_request
    do_PUT=handle_request


def main():
    parser=argparse.ArgumentParser(description='POSTURE local multi-camera USB recorder (no external packages).')
    parser.add_argument('--port',type=int,default=8765,help='Local HTTP port (default: 8765).')
    parser.add_argument('--output',type=Path,default=ROOT/'recordings',help='Recording destination (default: recordings beside this script).')
    parser.add_argument('--no-browser',action='store_true',help='Do not open the default browser automatically.')
    args=parser.parse_args()
    if not 1<=args.port<=65535:parser.error('Port must be between 1 and 65535.')
    try:
        storage=Storage(args.output);server=RecorderServer(('127.0.0.1',args.port),storage)
    except OSError as error:parser.exit(1,f'Unable to start recorder: {error}\n')
    url=f'http://localhost:{args.port}'
    print(f'POSTURE USB recorder\nOpen: {url}\nVideos: {storage.root}\nPress Ctrl+C to stop the server.',flush=True)
    if storage.warnings:print(f'Could not read {len(storage.warnings)} session manifests. Check the recording folder.',flush=True)
    if not args.no_browser:
        threading.Timer(.5,lambda:webbrowser.open(url)).start()
    try:server.serve_forever()
    except KeyboardInterrupt:print('\nRecorder stopped. Files on disk are retained.',flush=True)
    finally:server.server_close()


if __name__=='__main__':
    if sys.version_info<(3,10):raise SystemExit('Python 3.10 or newer is required.')
    main()
