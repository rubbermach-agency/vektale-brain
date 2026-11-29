"""Self-contained offline browser playback and real-time video export.

This bounded exporter embeds frames from the production Scene IR renderer, not a
second approximate scene implementation. It does not bundle model weights or
claim browser inference or untested iOS compatibility. No CDN/network is used.
"""
from __future__ import annotations

import base64
import json
import math
from pathlib import Path
from typing import Any, Mapping

from vektale_renderer.renderer import render_frame

MAX_FRAMES = 1800
MAX_BUNDLE_BYTES = 64 * 1024 * 1024


def export_web(scene: Mapping[str, Any], output: str | Path, *,
               audio_path: str | Path | None = None, fps: float | None = None) -> Path:
    """Write a standalone HTML player with capability-gated local recording.

    Recording runs in real time and may drop frames on a slow/backgrounded tab.
    Audio, if supplied, must be a browser-decodable WAV and is embedded locally.
    The output extension/MIME is chosen by the actual browser, never relabeled.
    """
    canvas = scene["canvas"]
    rate = canvas["fps"] if fps is None else fps
    duration = canvas["duration"]
    for name, value in (("fps", rate), ("duration", duration)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"{name} must be positive and finite")
    count = math.ceil(rate * duration)
    width, height = canvas["width"], canvas["height"]
    if any(isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 4096 for v in (width, height)):
        raise ValueError("canvas dimensions must be integers from 1 to 4096")
    if width * height * count * 4 > 256 * 1024 * 1024:
        raise ValueError("decoded web frames exceed the 256 MiB pixel budget; reduce fps or resolution")
    if rate > 60 or count > MAX_FRAMES:
        raise ValueError(f"web export is bounded to 60 fps and {MAX_FRAMES} frames")
    frames = []
    total = 0
    for index in range(count):
        svg = render_frame(scene, index / rate)
        encoded = base64.b64encode(svg.encode("utf-8")).decode("ascii")
        total += len(encoded)
        if total > MAX_BUNDLE_BYTES:
            raise ValueError("web export exceeds 64 MiB embedded data budget")
        frames.append(encoded)
    audio = None
    if audio_path is not None:
        path = Path(audio_path)
        if path.stat().st_size > (MAX_BUNDLE_BYTES - total) * 3 // 4:
            raise ValueError("audio exceeds remaining embedded data budget")
        raw = path.read_bytes()
        if not (raw[:4] == b"RIFF" and raw[8:12] == b"WAVE"):
            raise ValueError("audio must be a WAV file")
        audio = base64.b64encode(raw).decode("ascii")
    payload = json.dumps({"frames": frames, "fps": rate, "duration": duration,
                          "width": canvas["width"], "height": canvas["height"], "audio": audio},
                         separators=(",", ":")).replace("<", "\\u003c")
    target = Path(output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(_HTML.replace("__PAYLOAD__", payload), encoding="utf-8")
    return target


_HTML = r'''<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; media-src data: blob:; connect-src 'none'">
<title>VEKTALE offline player</title>
<style>body{font:16px system-ui;background:#101820;color:#fff;margin:20px}canvas{max-width:100%;height:auto;background:#000}button,input{margin:8px}pre{white-space:pre-wrap}a{color:#8de}</style>
<h1>VEKTALE offline player</h1><canvas id="screen"></canvas><br>
<button id="play" disabled>Play / pause</button><button id="record" disabled>Export video</button>
<input id="seek" aria-label="Timeline" type="range" min="0" value="0" step="0.01"><span id="clock"></span>
<p id="status" role="status">Loading local frames...</p><a id="download" hidden>Save video</a>
<details><summary>Actual browser capabilities and limits</summary><pre id="capabilities"></pre></details>
<p>Offline embedded frames. Recording is real-time, requires a foreground tab and may drop frames on slow devices. No model runtime is bundled. No iOS compatibility claim.</p>
<script id="vektale-data" type="application/json">__PAYLOAD__</script>
<script>
'use strict';
const data=JSON.parse(document.getElementById('vektale-data').textContent);
const canvas=document.getElementById('screen'),ctx=canvas.getContext('2d');
const status=document.getElementById('status'),seek=document.getElementById('seek');
const play=document.getElementById('play'),record=document.getElementById('record');
canvas.width=data.width;canvas.height=data.height;seek.max=data.duration;
let images=[],playing=false,recording=false,start=0,time=0,raf=0,audioContext=null,audioSource=null,downloadURL=null;
const mimes=['video/mp4;codecs=avc1.42E01E','video/webm;codecs=vp9','video/webm;codecs=vp8','video/mp4','video/webm'];
function draw(t){time=Math.max(0,Math.min(data.duration,t));ctx.clearRect(0,0,canvas.width,canvas.height);ctx.drawImage(images[Math.min(images.length-1,Math.floor(time*data.fps))],0,0);seek.value=time;document.getElementById('clock').textContent=time.toFixed(2)+' / '+data.duration+'s';}
function stopAudio(){if(audioSource){try{audioSource.stop();}catch(_){}audioSource.disconnect();audioSource=null;}}
async function audio(destination,offset=0){if(!data.audio)return;audioContext=audioContext||new (window.AudioContext||window.webkitAudioContext)();await audioContext.resume();const bytes=Uint8Array.from(atob(data.audio),c=>c.charCodeAt(0));const buffer=await audioContext.decodeAudioData(bytes.buffer);audioSource=audioContext.createBufferSource();audioSource.buffer=buffer;audioSource.connect(destination||audioContext.destination);if(offset<buffer.duration)audioSource.start(0,offset);return audioSource;}
function tick(now){if(!playing)return;draw((now-start)/1000);if(time>=data.duration){playing=false;stopAudio();return;}raf=requestAnimationFrame(tick);}
async function pause(){playing=false;cancelAnimationFrame(raf);stopAudio();}
play.onclick=async()=>{if(playing){await pause();return;}try{if(time>=data.duration)time=0;await audio(null,time);start=performance.now()-time*1000;playing=true;raf=requestAnimationFrame(tick);}catch(e){status.textContent='Playback failed: '+e.message;}};
seek.oninput=()=>{pause();draw(Number(seek.value));};
async function capabilities(){let gpu=false,gpuError=null;if(navigator.gpu){try{gpu=!!await navigator.gpu.requestAdapter();}catch(e){gpuError=e.message;}}
let storage=null;try{storage=await navigator.storage?.estimate();}catch(_){}
let opfs=false;try{opfs=!!await navigator.storage?.getDirectory();}catch(_){}
let indexedDBUsable=false;if(window.indexedDB){try{await new Promise((resolve,reject)=>{const request=indexedDB.open('vektale-capability-probe',1);request.onerror=()=>reject(request.error);request.onsuccess=()=>{request.result.close();resolve();};});indexedDBUsable=true;}catch(_){}}
const result={secureContext:isSecureContext,canvas2d:!!ctx,canvasCapture:typeof canvas.captureStream==='function',mediaRecorder:typeof MediaRecorder!=='undefined',recordingMimes:typeof MediaRecorder==='undefined'?[]:mimes.filter(m=>MediaRecorder.isTypeSupported(m)),webCodecs:typeof VideoEncoder!=='undefined',webGPUAdapter:gpu,webGPUError:gpuError,wasm:typeof WebAssembly!=='undefined',sharedArrayBuffer:typeof SharedArrayBuffer!=='undefined',crossOriginIsolated:window.crossOriginIsolated,indexedDBUsable,opfs,storage,inference:'not bundled; runtime and model installation required',mediabunny:'not bundled; native MediaRecorder used',testedPlatform:navigator.userAgent};
if(typeof VideoEncoder!=='undefined'){try{result.h264=!!(await VideoEncoder.isConfigSupported({codec:'avc1.42001e',width:canvas.width,height:canvas.height,bitrate:2000000,framerate:data.fps})).supported;}catch(_){result.h264=false;}}
window.vektaleCapabilities=result;document.getElementById('capabilities').textContent=JSON.stringify(result,null,2);return result;}
record.onclick=async()=>{if(recording)return;let stream=null,recorder=null;try{await pause();recording=true;record.disabled=true;play.disabled=true;seek.disabled=true;draw(0);const chunks=[];stream=canvas.captureStream(data.fps);const mime=window.vektaleCapabilities.recordingMimes[0];
if(data.audio){audioContext=audioContext||new (window.AudioContext||window.webkitAudioContext)();await audioContext.resume();const destination=audioContext.createMediaStreamDestination();for(const track of destination.stream.getAudioTracks())stream.addTrack(track);await audio(destination);}
recorder=new MediaRecorder(stream,{mimeType:mime});const completed=new Promise((resolve,reject)=>{recorder.ondataavailable=e=>{if(e.data.size)chunks.push(e.data);};recorder.onerror=e=>reject(e.error||new Error('Encoder failed'));recorder.onstop=resolve;});recorder.start(250);status.textContent='Recording locally. Keep this tab in the foreground.';start=performance.now();playing=true;raf=requestAnimationFrame(tick);await new Promise(resolve=>setTimeout(resolve,data.duration*1000+100));await pause();if(recorder.state!=='inactive')recorder.stop();await completed;
const blob=new Blob(chunks,{type:recorder.mimeType});if(!blob.size)throw new Error('Encoder produced no video');if(downloadURL)URL.revokeObjectURL(downloadURL);downloadURL=URL.createObjectURL(blob);const link=document.getElementById('download');link.href=downloadURL;link.download='vektale.'+(blob.type.includes('mp4')?'mp4':'webm');link.hidden=false;link.textContent='Save video ('+blob.size+' bytes, '+blob.type+')';window.vektaleLastRecording={bytes:blob.size,mime:blob.type,url:downloadURL};status.textContent='Video generated locally. Use Save video.';
}catch(e){status.textContent='Video export failed: '+e.message;if(recorder&&recorder.state!=='inactive')recorder.stop();}finally{await pause();if(stream)for(const track of stream.getTracks())track.stop();recording=false;record.disabled=false;play.disabled=false;seek.disabled=false;}};
window.vektaleReady=(async()=>{for(const encoded of data.frames){const image=new Image();image.src='data:image/svg+xml;base64,'+encoded;await image.decode();images.push(image);}draw(0);const caps=await capabilities();play.disabled=false;record.disabled=!(caps.canvasCapture&&caps.recordingMimes.length);status.textContent=record.disabled?'Playback ready. Video recording unavailable in this browser.':'Offline playback and local video export ready.';return true;})().catch(e=>{status.textContent='Cannot load scene: '+e.message;throw e;});
</script></html>'''
