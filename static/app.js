'use strict';
const $ = id => document.getElementById(id);
let token = '', metadata = null, lastJobs = '', connected = false, busy = false;
const terminal = new Set(['complete', 'failed', 'cancelled']);
function isSpotifyLink() {
  try { return new URL($('url').value.trim()).hostname === 'open.spotify.com'; }
  catch { return false; }
}
function message(text, success = false) { $('notice').textContent = text; $('notice').className = success ? 'notice success' : 'notice'; $('notice').hidden = !text; }
async function api(path, body) {
  const response = await fetch(path, body === undefined ? {} : {method:'POST', headers:{'Content-Type':'application/json', 'X-ClipShelf-Token':token}, body:JSON.stringify(body)});
  let result;
  try { result = await response.json(); } catch { throw new Error('The app returned an unexpected response. Restart ClipShelf and try again.'); }
  if (!response.ok) throw new Error(result.error || 'Something went wrong. Please try again.');
  return result;
}
function timeValue(value) {
  const s = value.trim();
  if (!/^\d+(?::\d{1,2}){0,2}(?:\.\d{1,3})?$/.test(s)) return NaN;
  const parts = s.split(':').map(Number);
  if (parts.slice(1).some(v => v >= 60)) return NaN;
  return parts.reduce((a, b) => a * 60 + b, 0);
}
function durationText(seconds) {
  if (seconds == null || !Number.isFinite(seconds)) return 'Duration unavailable';
  const n = Math.floor(seconds), h = Math.floor(n / 3600), m = Math.floor(n % 3600 / 60), s = String(n % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2,'0')}:${s}` : `${m}:${s}`;
}
function updateRange() {
  const start = timeValue($('start').value || '0'), end = timeValue($('end').value);
  $('clip-length').textContent = Number.isFinite(end - start) && end > start ? `${durationText(end - start)} selected` : 'Set your range';
}
function updateMode() {
  const spotify = isSpotifyLink();
  const audio = spotify || document.querySelector('[name=mode]:checked').value === 'audio';
  document.querySelector('.output-field').hidden = spotify;
  document.querySelector('.clip-heading').hidden = spotify;
  $('clip-controls').hidden = spotify || !$('clip').checked;
  $('end').required = !spotify && $('clip').checked;
  $('audio-field').hidden = !audio; $('quality-field').hidden = audio;
  $('format-note').textContent = spotify ? 'Audio comes from the YouTube upload you choose.' : audio ? 'Audio is extracted from the linked video.' : 'H.264 MP4 for Premiere Pro and other editors.';
  $('download-label').textContent = spotify && !metadata?.matches?.length ? 'Find matching audio' : `Download ${!spotify && $('clip').checked ? 'clip' : audio ? 'audio' : 'video'}`;
}
function renderSpotifyMatches(info) {
  const matches = info.matches || [];
  $('spotify-matches').hidden = false;
  $('spotify-track').href = info.url;
  const initial = node('option', '', matches.length ? 'Select a recording…' : 'No close matches found');
  initial.value = '';
  $('spotify-source').replaceChildren(initial);
  $('spotify-source').disabled = !matches.length;
  for (const match of matches) {
    const option = node('option', '', `${match.title} · ${match.creator || 'YouTube'} · ${durationText(match.duration)}`);
    option.value = match.url;
    $('spotify-source').append(option);
  }
  $('spotify-result').textContent = info.match_error || (matches.length ? 'Results are ranked by title, artist, and duration. Listen to verify the recording.' : 'Try again or paste a YouTube link to a recording you can download.');
  $('youtube-source').hidden = true;
}
$('spotify-source').addEventListener('change', () => {
  const source = $('spotify-source').value;
  $('youtube-source').hidden = !source;
  if (source) $('youtube-source').href = source;
});
function node(tag, className, text) { const el = document.createElement(tag); if(className) el.className = className; if(text !== undefined) el.textContent = text; return el; }
function renderJobs(jobs) {
  const serialized = JSON.stringify(jobs);
  if (serialized === lastJobs) return;
  lastJobs = serialized;
  $('job-count').textContent = jobs.length;
  $('empty').hidden = jobs.length > 0;
  const existing = new Map([...$('jobs').children].map(el => [el.dataset.id, el]));
  const currentIds = new Set(jobs.map(job => job.id));
  for (const [id, item] of existing) if (!currentIds.has(id)) item.remove();
  for (const job of jobs) {
    const signature = JSON.stringify(job);
    let item = existing.get(job.id);
    if (item && item.dataset.signature === signature) continue;
    const fresh = node('article', `job ${job.status}`); fresh.dataset.id = job.id; fresh.dataset.signature = signature;
    fresh.append(node('h3','job-title',job.filename || job.title));
    const range = job.clip ? ` · ${durationText(job.start)}–${durationText(job.end)}` : ' · Full length';
    fresh.append(node('p','job-meta', `${job.source_url ? 'Spotify → YouTube' : job.platform} · ${job.mode === 'audio' ? job.audio_format.toUpperCase() : 'MP4'}${range}`));
    const status = node('div','job-status'); status.append(node('span','job-message',job.message));
    if(job.progress !== null && !terminal.has(job.status)) status.append(node('span','size',`${Math.round(job.progress)}%`));
    fresh.append(status);
    if(!terminal.has(job.status)) {
      const progress = node('div',`progress${job.progress == null ? ' indeterminate' : ''}`), bar = node('div');
      if(job.progress != null) bar.style.width = `${job.progress}%`; progress.append(bar); fresh.append(progress);
    }
    const actions = node('div','job-actions');
    if(job.status === 'complete') { const link = node('a','small-button','Save file ↓'); link.href = `/api/jobs/${job.id}/file`; link.download = ''; actions.append(link, node('span','size',`${(job.size / 1024 / 1024).toFixed(1)} MB`)); }
    else if(!terminal.has(job.status)) {
      const button = node('button','small-button','Cancel'); button.type='button'; button.addEventListener('click',async()=>{button.disabled=true;try{await api(`/api/jobs/${job.id}/cancel`,{});await poll();}catch(e){message(e.message);button.disabled=false;}}); actions.append(button);
    } else {
      const button = node('button','small-button','Try again'); button.type='button'; button.addEventListener('click',async()=>{button.disabled=true;try{await api('/api/jobs',{...job,retry_id:job.id});await poll();}catch(e){message(e.message);button.disabled=false;}}); actions.append(button);
    }
    fresh.append(actions);
    if(item) item.replaceWith(fresh); else $('jobs').prepend(fresh);
  }
  // Preserve newest-first order without replacing unchanged controls on each poll.
  jobs.forEach((job,i)=>{const el = [...$('jobs').children].find(n=>n.dataset.id===job.id); if($('jobs').children[i]!==el) $('jobs').insertBefore(el,$('jobs').children[i] || null);});
}
async function poll() {
  try {
    if (!connected) {
      const status = await api('/api/status'); token = status.token; connected = true;
      $('connection').lastChild.textContent = status.ready ? 'Running on your computer' : 'Setup needed';
      $('save-folder').textContent = status.folder;
      if(!status.ready) message('FFmpeg is missing. Close this app and run Start ClipShelf again.');
      else if(!status.js_runtime) message('Install Node.js or Deno for full YouTube support, then restart ClipShelf.');
    }
    renderJobs(await api('/api/jobs'));
  } catch {
    connected = false; $('connection').lastChild.textContent = 'Disconnected · keep the launcher open';
  }
}
$('url').addEventListener('input',()=>{ metadata=null; $('preview').hidden=true; $('spotify-matches').hidden=true; $('spotify-source').replaceChildren(); message(''); updateMode(); });
$('inspect').addEventListener('click',async()=>{
  if(!$('url').reportValidity() || busy) return;
  busy=true; $('inspect').disabled=true; $('inspect').textContent='Checking…'; message('');
  const url = $('url').value.trim();
  try {
    if(!connected) throw new Error('Open Start ClipShelf to connect to the local app.');
    const info = await api('/api/inspect',{url});
    if($('url').value.trim() !== url) return;
    metadata = {...info, inputUrl:url};
    $('preview').hidden=false; $('preview-title').textContent=info.title; $('preview-creator').textContent=info.creator;
    $('preview-platform').textContent=info.platform; $('duration').textContent=durationText(info.duration);
    $('thumbnail').hidden=!info.thumbnail; $('thumbnail').src=info.thumbnail && info.thumbnail.startsWith('https://') ? info.thumbnail : '';
    if (info.platform === 'Spotify') renderSpotifyMatches(info);
    else if(info.duration && !$('end').value) {$('end').value=durationText(Math.min(30,Math.floor(info.duration)));updateRange();}
    updateMode();
  } catch(e) { if ($('url').value.trim() === url) message(e.message); }
  finally {busy=false;$('inspect').disabled=false;$('inspect').textContent='Check link ↗';}
});
$('thumbnail').addEventListener('error',()=>{$('thumbnail').hidden=true;});
document.querySelectorAll('[name=mode]').forEach(el=>el.addEventListener('change',updateMode));
$('clip').addEventListener('change',()=>{$('clip-controls').hidden=!$('clip').checked; $('end').required=$('clip').checked;updateMode();});
['start','end'].forEach(id=>$(id).addEventListener('input',updateRange));
$('download-form').addEventListener('submit',async event=>{
  event.preventDefault(); message('');
  if(!connected) {message('Open Start ClipShelf to connect to the local app.');return;}
  const spotify = isSpotifyLink();
  if (spotify && !metadata?.matches?.length) { $('inspect').click(); return; }
  if (spotify && !$('spotify-source').value) { message('Choose a YouTube recording to download.'); $('spotify-source').focus(); return; }
  if(!spotify && $('clip').checked) {
    const start=timeValue($('start').value || '0'), end=timeValue($('end').value);
    if(!Number.isFinite(start) || !Number.isFinite(end) || end<=start) {message('Enter valid timestamps with an end time later than the start.');return;}
    if(metadata?.duration && end>metadata.duration) {message(`End time exceeds the video length (${durationText(metadata.duration)}).`);return;}
  }
  $('download').disabled=true;
  try {
    await api('/api/jobs',{url:$('url').value.trim(),title:metadata?.title,mode:spotify ? 'audio' : document.querySelector('[name=mode]:checked').value,quality:$('quality').value,audio_format:$('audio-format').value,clip:!spotify && $('clip').checked,start:$('start').value,end:$('end').value,source_url:spotify ? $('spotify-source').value : undefined});
    message('Added to your downloads. You can paste another link while it runs.',true); await poll();
  }catch(e){message(e.message);}finally{$('download').disabled=false;}
});
updateMode(); poll(); setInterval(poll,1500);
