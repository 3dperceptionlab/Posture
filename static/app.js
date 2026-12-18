'use strict';
const $=selector=>document.querySelector(selector);
const esc=value=>String(value??'').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const number=(value,digits=0)=>Number(value).toLocaleString('es-ES',{maximumFractionDigits:digits});
const bytes=value=>value>=1024**3?number(value/1024**3,2)+' GiB':value>=1024**2?number(value/1024**2,1)+' MiB':number(value/1024,1)+' KiB';
const state={config:null,cameras:[],devices:[],phase:'idle',capture:null,timer:null,historyTimer:null,nextId:1};
const busy=()=>state.phase!=='idle';
function message(value,type=''){const box=$('#message');box.textContent=value;box.className='message '+type;}
function formatTime(seconds){const minutes=Math.floor(seconds/60),parts=[minutes%60,Math.floor(seconds)%60].map(n=>String(n).padStart(2,'0'));if(minutes>=60)parts.unshift(String(Math.floor(minutes/60)).padStart(2,'0'));return parts.join(':');}
async function request(path,{method='GET',body,binary=false,timeout=20000}={}){
  const headers={};if(method!=='GET')headers['X-Recorder-Token']=state.config.token;
  if(body!==undefined)headers['Content-Type']=binary?'application/octet-stream':'application/json';
  const response=await fetch(path,{method,headers,body:body===undefined?undefined:binary?body:JSON.stringify(body),signal:AbortSignal.timeout(timeout)});
  if(!response.ok){let detail;try{detail=(await response.json()).error;}catch{detail=response.statusText;}throw new Error(detail||'No se pudo completar la solicitud.');}
  return response.json();
}
function setPhase(phase){
  state.phase=phase;
  const labels={idle:'Preparado',opening:'Abriendo cámaras',preparing:'Preparando grabación',recording:'Grabando',saving:'Guardando vídeos',retry:'Guardado pendiente'};
  $('#record-state').textContent=labels[phase];$('#record-dot').hidden=phase!=='recording';
  const available=window.isSecureContext&&!!navigator.mediaDevices?.getUserMedia;
  for(const id of ['detect','add-camera','open-cameras'])$('#'+id).disabled=busy()||!available||!state.config;
  $('#add-camera').disabled||=state.cameras.length>=(state.config?.max_cameras||16);
  for(const field of document.querySelectorAll('.session-settings input,.session-settings select,.camera-card input,.camera-card select,.camera-card button'))field.disabled=busy();
  $('#record').disabled=busy()||!state.config||!state.cameras.length||state.cameras.some(c=>!c.stream||c.stream.getVideoTracks()[0]?.readyState!=='live');
  $('#stop').disabled=phase!=='recording';$('#retry').hidden=phase!=='retry';
  $('#close-cameras').disabled=busy()||!state.cameras.some(c=>c.stream);
}
function deviceOptions(camera){
  const used=new Set(state.cameras.filter(c=>c!==camera).map(c=>c.deviceId));
  return `<option value=''>Seleccionar cámara USB</option>`+state.devices.map((device,i)=>`<option value='${esc(device.deviceId)}' ${device.deviceId===camera.deviceId?'selected':''} ${used.has(device.deviceId)?'disabled':''}>${esc(device.label||'Cámara '+(i+1))}</option>`).join('');
}
function renderCameras(){
  $('#cameras').innerHTML=state.cameras.map((camera,i)=>`<article class='camera-card' data-camera='${camera.id}'><div class='camera-head'><h2>Cámara ${i+1}</h2><button type='button' data-remove='${camera.id}' aria-label='Quitar cámara ${i+1}'>Quitar</button></div><div class='camera-fields'><label>Fuente de vídeo USB<select data-device='${camera.id}'>${deviceOptions(camera)}</select></label><label>Nombre del vídeo<input data-label='${camera.id}' maxlength='80' value='${esc(camera.label)}'></label></div><div class='preview'><video id='preview-${camera.id}' muted autoplay playsinline></video><span id='badge-${camera.id}'>${camera.stream?'Vista previa':'Cámara cerrada'}</span></div><p class='camera-info' id='info-${camera.id}'>${esc(camera.info||'Selecciona una fuente y pulsa Abrir cámaras.')}</p></article>`).join('');
  for(const camera of state.cameras){if(camera.stream){const video=$('#preview-'+camera.id);video.srcObject=camera.stream;video.play().catch(()=>{});}}
  document.querySelectorAll('[data-device]').forEach(select=>select.onchange=()=>{
    const camera=state.cameras.find(c=>c.id===Number(select.dataset.device));closeCamera(camera);camera.deviceId=select.value;
    renderCameras();
  });
  document.querySelectorAll('[data-label]').forEach(input=>input.oninput=()=>{state.cameras.find(c=>c.id===Number(input.dataset.label)).label=input.value;});
  document.querySelectorAll('[data-remove]').forEach(button=>button.onclick=()=>{
    if(busy())return;const camera=state.cameras.find(c=>c.id===Number(button.dataset.remove));closeCamera(camera);state.cameras=state.cameras.filter(c=>c!==camera);renderCameras();
  });setPhase(state.phase);
}
function assignDevices(){
  const used=new Set(state.cameras.filter(c=>state.devices.some(d=>d.deviceId===c.deviceId)).map(c=>c.deviceId));
  for(const camera of state.cameras){
    if(state.devices.some(d=>d.deviceId===camera.deviceId))continue;
    const device=state.devices.find(d=>!used.has(d.deviceId)&&/webcam/i.test(d.label))||state.devices.find(d=>!used.has(d.deviceId));
    camera.deviceId=device?.deviceId||'';if(device)used.add(device.deviceId);
  }
}
async function enumerate(){
  state.devices=(await navigator.mediaDevices.enumerateDevices()).filter(device=>device.kind==='videoinput');
  assignDevices();renderCameras();
}
async function detect(){
  if(busy())return;setPhase('opening');
  try{
    if(!state.cameras.some(c=>c.stream)){
      const permission=await navigator.mediaDevices.getUserMedia({video:true,audio:false});permission.getTracks().forEach(track=>track.stop());
    }
    // Permission makes Windows/browser USB device labels available.
    for(const camera of state.cameras)if(!camera.stream)camera.deviceId='';
    await enumerate();message(state.devices.length?`${state.devices.length} cámaras disponibles. Selecciona las fuentes y ábrelas.`:'No se han encontrado cámaras USB.');
  }catch(error){message(cameraError(error),'error');}finally{setPhase('idle');}
}
function cameraError(error){
  if(error.name==='NotAllowedError')return 'Permite el acceso a la cámara en el navegador y en Configuración de Windows > Privacidad y seguridad > Cámara.';
  if(error.name==='NotReadableError')return 'No se pudo abrir la cámara. Cierra otras aplicaciones que la estén usando o prueba otro puerto USB.';
  if(error.name==='NotFoundError')return 'No se ha encontrado la cámara. Comprueba su conexión USB.';
  return error.message;
}
function addCamera(){
  if(busy()||state.cameras.length>=state.config.max_cameras)return;
  state.cameras.push({id:state.nextId++,deviceId:'',label:'Cámara '+(state.cameras.length+1),stream:null,info:''});assignDevices();renderCameras();
}
function closeCamera(camera){
  if(!camera)return;
  const stream=camera.stream;camera.stream=null;
  stream?.getTracks().forEach(track=>track.stop());camera.info='Cámara cerrada';
}
async function openCameras(){
  if(busy())return;setPhase('opening');message('Abriendo fuentes USB…');let failed=false;
  try{
    if(!state.cameras.length)throw new Error('Añade al menos una cámara.');
    if(state.cameras.some(c=>!c.deviceId))throw new Error('Pulsa Detectar cámaras y selecciona una fuente distinta para cada vídeo.');
    if(new Set(state.cameras.map(c=>c.deviceId)).size!==state.cameras.length)throw new Error('Cada vídeo debe usar una cámara USB diferente.');
    const [width,height]=$('#resolution').value.split('x').map(Number),fps=Number($('#fps').value);
    for(const camera of state.cameras){
      closeCamera(camera);
      try{
        const stream=await navigator.mediaDevices.getUserMedia({audio:false,video:{deviceId:{exact:camera.deviceId},width:{ideal:width},height:{ideal:height},frameRate:{ideal:fps,max:fps}}});
        camera.stream=stream;const track=stream.getVideoTracks()[0],actual=track.getSettings();
        const device=state.devices.find(device=>device.deviceId===camera.deviceId);
        camera.info=`${actual.width||'?'} × ${actual.height||'?'} · ${number(actual.frameRate||fps,1)} fps · ${device?.label||track.label||camera.label}`;
        track.addEventListener('ended',()=>{
          if(camera.stream!==stream)return;camera.stream=null;camera.info='Cámara desconectada';
          if(state.phase==='recording'){
            const side=state.capture.sides.find(side=>side.camera===camera);side.error='Cámara desconectada durante la grabación.';stopAll('Cámara desconectada');
          }else if(!busy()){renderCameras();message('Una cámara se ha desconectado. Comprueba las fuentes USB.','error');}
        });
      }catch(error){failed=true;camera.info=cameraError(error);}
    }
    renderCameras();message(failed?'Alguna cámara no se ha podido abrir. Revisa las fuentes y los puertos USB.':'Cámaras preparadas. Pulsa Grabar todas.',failed?'error':'success');
  }catch(error){message(cameraError(error),'error');}finally{setPhase('idle');}
}
function captureMime(){
  if(!window.MediaRecorder)throw new Error('Usa Chrome o Edge actualizado para grabar las cámaras.');
  const mime=['video/webm;codecs=vp8','video/webm;codecs=vp9','video/webm','video/mp4'].find(value=>MediaRecorder.isTypeSupported(value));
  if(!mime)throw new Error('El navegador no ofrece un formato de vídeo compatible.');return mime;
}
function queuedBytes(capture){return capture.sides.reduce((total,side)=>total+side.pending.reduce((n,blob)=>n+blob.size,0),0);}
function updateCounter(){
  const capture=state.capture;if(!capture)return;
  const end=capture.stopTime??performance.now();$('#elapsed').textContent=formatTime((end-capture.startTime)/1000);
  const saved=capture.sides.reduce((total,side)=>total+side.offset,0),pending=queuedBytes(capture);
  $('#transfer-status').textContent=`${capture.sides.length} cámaras · ${bytes(saved)} guardados${pending?' · '+bytes(pending)+' pendientes':''}`;
}
async function uploadBlock(capture,side,blob){
  let error;
  for(let attempt=0;attempt<3;attempt++){
    try{
      const result=await request(`/api/sessions/${capture.session.session_id}/chunks/${side.cameraId}/${side.offset}`,{method:'PUT',body:blob,binary:true});
      if(result.bytes!==side.offset+blob.size)throw new Error('La posición del archivo no coincide.');
      side.offset=result.bytes;updateCounter();return;
    }catch(cause){error=cause;if(attempt<2)await new Promise(resolve=>setTimeout(resolve,300*(attempt+1)));}
  }
  throw error;
}
function flushSide(capture,side){
  if(side.uploading)return side.uploading;
  side.uploading=(async()=>{
    while(side.pending.length){
      const blob=side.pending[0],chunk=blob.slice(0,state.config.chunk_bytes);
      await uploadBlock(capture,side,chunk);
      if(chunk.size===blob.size)side.pending.shift();else side.pending[0]=blob.slice(chunk.size);
    }
  })().finally(()=>{side.uploading=null;updateCounter();});
  return side.uploading;
}
function receiveChunk(capture,side,event){
  if(!event.data.size)return;
  side.pending.push(event.data);updateCounter();
  flushSide(capture,side).catch(error=>{
    side.uploadError=error.message;
    if(state.phase==='recording')stopAll('Transferencia interrumpida');
  });
  if(queuedBytes(capture)>64*1024**2&&state.phase==='recording')stopAll('La escritura en disco no mantiene el ritmo de captura');
}
async function startAll(){
  if(busy()||state.cameras.some(c=>!c.stream||c.stream.getVideoTracks()[0]?.readyState!=='live'))return;
  const height=$('#table-height');if(!height.checkValidity()){height.reportValidity();return;}
  setPhase('preparing');message('Preparando archivos locales…');
  let capture;
  try{
    const mime=captureMime();
    const sides=state.cameras.map(camera=>({camera,recorder:new MediaRecorder(camera.stream,{mimeType:mime,videoBitsPerSecond:6000000}),pending:[],offset:0,uploading:null,error:null,uploadError:null,started:false}));
    const cameras=sides.map(side=>({label:side.camera.label||'Cámara',device_label:side.camera.stream.getVideoTracks()[0].label||'',mime_type:side.recorder.mimeType||mime,settings:side.camera.stream.getVideoTracks()[0].getSettings()}));
    const session=await request('/api/sessions',{method:'POST',body:{name:$('#session-name').value.trim(),operator:$('#operator').value.trim(),table_height_cm:height.value===''?null:Number(height.value),cameras}});
    capture={session,sides,startTime:performance.now(),startedAt:new Date().toISOString(),stopTime:null,endedAt:null,stopReason:'manual'};state.capture=capture;
    $('#current-folder').hidden=false;$('#current-folder').textContent='Sesión actual: '+session.relative_path;
    sides.forEach((side,index)=>{
      side.cameraId=session.cameras[index].camera_id;
      side.stopped=new Promise(resolve=>{side.resolveStopped=resolve;side.recorder.addEventListener('stop',resolve,{once:true});});
      side.recorder.ondataavailable=event=>receiveChunk(capture,side,event);
      side.recorder.onerror=event=>{side.error=event.error?.message||'Error del grabador de vídeo';if(state.phase==='recording')stopAll('Error de cámara');};
    });
    // No awaited work between start calls: USB cameras still have independent clocks.
    for(const side of sides){side.recorder.start(1000);side.started=true;side.startOffset=performance.now()-capture.startTime;$('#badge-'+side.camera.id).textContent='REC';}
    setPhase('recording');clearInterval(state.timer);state.timer=setInterval(updateCounter,250);updateCounter();message('Grabando todas las cámaras.');
  }catch(error){
    if(capture){for(const side of capture.sides)if(!side.started)side.error='No se pudo iniciar: '+error.message;stopAll('Inicio incompleto');}
    else{setPhase('idle');message(error.message,'error');}
  }
}
function stopAll(reason='manual'){
  const capture=state.capture;if(!capture||['saving','retry','idle'].includes(state.phase))return;
  setPhase('saving');capture.stopTime=performance.now();capture.endedAt=new Date().toISOString();capture.stopReason=reason;
  // Stop every recorder before waiting for final chunks or network writes.
  for(const side of capture.sides){
    side.stopOffset=performance.now()-capture.startTime;
    if(side.started&&side.recorder.state!=='inactive')side.recorder.stop();
    else if(!side.started)side.resolveStopped();
    $('#badge-'+side.camera.id).textContent='Guardando';
  }
  clearInterval(state.timer);updateCounter();message('Finalizando los vídeos y guardando los últimos bloques…');
  saveCapture(capture);
}
async function saveCapture(capture){
  setPhase('saving');
  try{
    await Promise.all(capture.sides.map(side=>side.stopped));
    // Let any failed in-flight attempt settle before starting an explicit retry.
    await Promise.allSettled(capture.sides.map(side=>side.uploading).filter(Boolean));
    const transfers=await Promise.allSettled(capture.sides.map(side=>flushSide(capture,side)));
    const failed=transfers.find(result=>result.status==='rejected');if(failed)throw failed.reason;
    const result=await request(`/api/sessions/${capture.session.session_id}/finish`,{method:'POST',body:{
      started_at:capture.startedAt,ended_at:capture.endedAt,duration_s:(capture.stopTime-capture.startTime)/1000,
      stop_reason:capture.stopReason,cameras:capture.sides.map(side=>({camera_id:side.cameraId,bytes:side.offset,
        error:side.error,start_offset_ms:side.startOffset||0,stop_offset_ms:side.stopOffset||0}))}});
    for(const side of capture.sides)$('#badge-'+side.camera.id).textContent=side.error?'Guardado con incidencia':'Vídeo guardado';
    setPhase('idle');updateCounter();message(result.status==='completed'?'Grabación guardada: '+result.relative_path:'Guardado parcial: revisa las incidencias de la sesión.',result.status==='completed'?'success':'error');
    await Promise.allSettled([loadHistory(),refreshDisk()]);
  }catch(error){setPhase('retry');message('No se ha podido terminar el guardado: '+error.message+'. Mantén esta pestaña abierta y pulsa Reintentar guardado.','error');updateCounter();}
}
const statusNames={completed:'Guardada',partial:'Parcial',interrupted:'Interrumpida',recording:'En curso',prepared:'Preparando'};
async function loadHistory(){
  const rows=await request('/api/sessions');
  $('#sessions').innerHTML=rows.length?rows.map(row=>{
    const base='/api/sessions/'+row.session_id,finished=['completed','partial'].includes(row.status);
    return `<article class='history-row'><div class='history-row-head'><div><strong>${esc(row.name)}</strong><p>${esc(row.operator||'Sin operario')} · ${row.table_height_cm==null?'Altura sin definir':row.table_height_cm+' cm'} · ${new Date(row.created_at).toLocaleString('es-ES')} · ${row.cameras.length} cámaras${row.duration_s!=null?' · '+formatTime(row.duration_s):''}</p></div><span class='tag ${row.status==='completed'?'':'partial'}'>${esc(statusNames[row.status]||row.status)}</span></div><p>${esc(row.relative_path)}</p>${row.error?`<p class='error'>${esc(row.error)}</p>`:''}${row.cameras.filter(c=>c.error).map(c=>`<p class='error'>${esc(c.label)}: ${esc(c.error)}</p>`).join('')}<div class='file-actions'>${finished?row.cameras.filter(c=>c.bytes>0).map(camera=>`<a href='${base}/cameras/${camera.camera_id}/download'>Descargar ${esc(camera.label)}</a>`).join(''):''}<a href='${base}/metadata'>Metadatos JSON</a>${state.config.can_open_folder?`<button data-folder='${row.session_id}'>Abrir carpeta</button>`:''}</div>${finished&&row.cameras.some(c=>c.bytes)?`<details data-session-playback><summary>Ver vídeos</summary><div class='playback-grid'>${row.cameras.filter(c=>c.bytes>0).map(camera=>`<figure><video controls playsinline preload='none' data-src='${base}/cameras/${camera.camera_id}/video'></video><figcaption>${esc(camera.label)} · ${bytes(camera.bytes)}</figcaption></figure>`).join('')}</div></details>`:''}</article>`;
  }).join(''):'<p class="muted">Las grabaciones aparecerán aquí al iniciar una sesión.</p>';
  document.querySelectorAll('[data-folder]').forEach(button=>button.onclick=()=>request('/api/sessions/'+button.dataset.folder+'/open-folder',{method:'POST'}).catch(error=>message(error.message,'error')));
  document.querySelectorAll('[data-session-playback]').forEach(details=>details.ontoggle=()=>{if(details.open)details.querySelectorAll('video[data-src]').forEach(video=>{video.src=video.dataset.src;delete video.dataset.src;});});
}
async function refreshDisk(){const config=await request('/api/config');$('#disk-free').textContent=bytes(config.free_bytes)+' libres';}
function changedCaptureSettings(){
  if(busy())return;for(const camera of state.cameras)closeCamera(camera);renderCameras();message('Vuelve a abrir las cámaras para aplicar la resolución y frecuencia.');
}
window.addEventListener('beforeunload',event=>{if(busy()){event.preventDefault();event.returnValue='';}});
async function init(){
  try{
    state.config=await request('/api/config');$('#output-directory').textContent=state.config.output_directory;await refreshDisk();
    $('#detect').onclick=detect;$('#add-camera').onclick=addCamera;$('#open-cameras').onclick=openCameras;
    $('#record').onclick=startAll;$('#stop').onclick=()=>stopAll();$('#retry').onclick=()=>saveCapture(state.capture);
    $('#close-cameras').onclick=()=>{if(busy())return;state.cameras.forEach(closeCamera);renderCameras();};
    $('#refresh-history').onclick=()=>loadHistory().catch(error=>message(error.message,'error'));
    $('#resolution').onchange=changedCaptureSettings;$('#fps').onchange=changedCaptureSettings;
    addCamera();await loadHistory();
    if(!window.isSecureContext||!navigator.mediaDevices?.getUserMedia){message('Abre esta aplicación en http://localhost:'+location.port+' desde el ordenador con las cámaras USB.','error');setPhase('idle');return;}
    await enumerate();navigator.mediaDevices.addEventListener?.('devicechange',async()=>{if(!busy())try{await enumerate();}catch{}});
    message(state.config.warnings.length?'Hay metadatos de sesiones que no se han podido leer. Revisa la carpeta de grabaciones.':'Conecta tus cámaras USB y pulsa Detectar cámaras.',state.config.warnings.length?'error':'');
  }catch(error){message('No se pudo conectar con el grabador: '+error.message,'error');}
}
init();
