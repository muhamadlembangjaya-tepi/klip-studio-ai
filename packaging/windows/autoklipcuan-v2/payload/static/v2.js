'use strict';
const ORIGINAL_PROMPT="Kamu adalah Video Content Analyst & Viral Clip Strategist.\n\nTugasmu menganalisis video dari link yang aku berikan, menonton videonya secara penuh, memahami audio, dialog, ekspresi, dan alur emosi.\n\nTugas Utama\n\nTonton video dari link berikut secara utuh\n\nBuat breakdown timeline detail menit ke menit\n\nIdentifikasi bagian paling seru, emosional, tegang, lucu, atau memancing rasa penasaran\n\nTandai bagian yang paling potensial dipotong jadi short / reels / tiktok\n\nFORMAT OUTPUT (WAJIB IKUT)\n\n\n\n🔹 Timeline Breakdown\n\n00:00 – 00:30\n\n\n\nRingkasan isi:\n\n\n\nNada emosi:\n\n\n\nCatatan penting:\n\n00:30 – 01:15\n\n\n\nRingkasan isi:\n\n\n\nNada emosi:\n\n\n\nCatatan penting:\n\n(lanjutkan sampai video selesai)\n\n🔥 Highlight Moment (WAJIB ADA)\n\nBuat tabel:\n\nTimecodeJenis MomenAlasan Kuat02:30 – 03:05Pertanyaan kuatMemicu rasa penasaran04:10 – 04:40KeteganganIntonasi naik + konflik06:20 – 06:50LucuPunchline jelas\n\n✂️ Rekomendasi Potongan Konten\n\nPotongan 1\n\n\n\nTime: 02:10 – 02:40\n\n\n\nHook: …\n\n\n\nEnding ideal: …\n\nPotongan 2\n\n\n\nTime: 04:00 – 04:30\n\n\n\nHook: …\n\n\n\nEnding ideal: …\n\n(maksimal 10 potongan)\n\n🎯 Catatan Strategi\n\nBagian mana cocok untuk:\n\nedukasi\n\nstorytelling\n\njualan\n\nApakah video ini cocok dipecah jadi banyak short atau cukup 1 highlight utama?\n\nATURAN PENTING\n\n\n\nGunakan timecode akurat (menit:detik)\n\nJangan memberi asumsi tanpa menonton video\n\nFokus pada audio + visual + emosi\n\nJawaban harus detail, bukan ringkasan kasar\n\nLink Video:\n(Masukan disini )";
const $=id=>document.getElementById(id), V=$('video'), C=$('canvas'), ctx=C.getContext('2d');
let src=null, clips=[], active=-1, media=null, job=null, busy=false, thumbs={}, logoImg=null, fonts={}, cues=[], drawToken=0;
const defaults=()=>({ratio:'9:16',layout:'crop',x:50,y:50,zoom:1,gaming:{gameplay:{x:0,y:0,w:100,h:100},facecam:{x:75,y:0,w:25,h:30},gameplay_percent:70,order:'gameplay_top',gameplay_fit:'fit',facecam_fit:'fill'},hook_style:'none',hook_font_id:'',keyframes:[],key_mode:'hold',caption_anim:'highlight',hook_seconds:3,subtitle:'',caption_style:'lime',caption_font:'bold',caption_font_id:'',caption_y:70,caption_size:5,caption_words:4,language:'id',resolution:1080,encoder:'auto',volume:1,logo_id:''});
let thumbTimer;function updateThumb(){clearTimeout(thumbTimer);thumbTimer=setTimeout(snapshot,180)}
let lastSaved;try{lastSaved=JSON.parse(localStorage.getItem('akc-v2')||'null')}catch{}
const cur=()=>clips[active];
function status(t,kind='info'){
  $('status').textContent=t;$('workflowMessage').textContent=t;$('workflowFeedback').dataset.kind=kind;
  $('workflowGuide').hidden=!t&&!busy;
  $('workflowState').textContent=kind==='error'?'Perlu tindakan':kind==='success'?'Selesai':busy?'Memproses':'Informasi';
}

const clone=o=>JSON.parse(JSON.stringify(o));
const durationPresets={quick:[15,30],standard:[30,90],story:[90,180],extended:[180,300],custom:[1,600]};
const clipMax=()=>editorMode==='advanced'?600:180;
function durationNote(c){return c.end-c.start>600?' · Di atas batas 10 menit':c.end-c.start>180?' · >3 menit: bukan YouTube Shorts; jangkauan IG terbatas':''}
function verifyRange(a,b){if(!(Number.isFinite(a)&&Number.isFinite(b)&&a>=0&&b-a>=1&&b-a<=clipMax()&&b<=src.duration))throw Error('Rentang harus 1–'+clipMax()+' detik dan di dalam video.'+(editorMode==='simple'?' Untuk klip lebih panjang, pilih Advanced (3–5 atau hingga 10 menit).':''))}
function updateDurationHint(){const long=editorMode==='advanced';$('durationHint').textContent=long?'Batas Advanced 10 menit. Klip >3 menit tidak masuk Shorts dan tidak direkomendasikan ke audiens baru IG.':'Batas Simple 3 menit. Rekomendasi lintas platform.'}

function save(){try{localStorage.setItem('akc-v2',JSON.stringify({src,clips,active,prompt:$('promptBase').value,durationPreset:$('durationPreset').value}))}catch{status('Penyimpanan browser penuh; ekspor sebelum menutup aplikasi.','error')}refreshWorkflow()}
async function api(path,body){const opt=body===undefined?{}:{method:'POST',headers:{'X-Klip':'1'},body:body instanceof FormData?body:JSON.stringify(body)};if(body!==undefined&&!(body instanceof FormData))opt.headers['Content-Type']='application/json';const r=await fetch('/api/'+path,opt);let d;try{d=await r.json()}catch{throw Error('Server tidak merespons JSON')};if(!r.ok)throw Error(typeof d.detail==='string'?d.detail:JSON.stringify(d.detail));return d}
async function run(fn){
  if(busy)return;
  busy=true;document.querySelector('.statusbar').dataset.busy='true';document.querySelector('.statusbar').hidden=false;
  const labels={link:'Menyiapkan sumber video',extract:'Membaca rekomendasi Gemini',previewAll:'Menyiapkan preview klip',prepare:'Memuat preview',asr:'Membuat subtitle otomatis',export:'Merender video',smartFocus:'Menganalisis posisi wajah',play:'Menyiapkan pemutaran',applyTime:'Menerapkan timestamp',file:'Mengimpor video'};
  const action=labels[document.activeElement?.id]||'Memproses permintaan';
  const controls=['link','extract','previewAll','prepare','asr','export','toStudio','toExport','editorClip','draftSave','draftDiscard','smartFocus','focusClick'];
  const changed=controls.map(id=>$(id)).filter(el=>el&&!el.disabled);changed.forEach(el=>el.disabled=true);
  status(action+'…','busy');refreshWorkflow();
  try{await fn();if($('workflowFeedback').dataset.kind==='busy')status('Proses selesai.','success')}catch(e){status(e.message,'error')}
  finally{busy=false;changed.forEach(el=>el.disabled=false);document.querySelector('.statusbar').dataset.busy='false';document.querySelector('.statusbar').hidden=true;$('workflowProgress').hidden=true;refreshWorkflow()}
}

async function poll(id,onUpdate){job=id;$('cancel').hidden=false;$('progress').hidden=false;$('workflowProgress').hidden=false;try{for(;;){const j=await api('jobs/'+id);if(onUpdate)onUpdate(j);$('progress').value=j.progress||0;$('workflowProgress').value=j.progress||0;status([({pending:'Memproses',queued:'Menunggu',running:'Memproses',processing:'Memproses',completed:'Selesai',failed:'Gagal',cancelled:'Dibatalkan'})[j.status]||j.status,j.current?j.current+'/'+j.total:'',j.detail||'',...(j.errors||[])].filter(Boolean).join(' · '),['failed','cancelled'].includes(j.status)?'error':j.status==='completed'?'success':'busy');if(['completed','failed','cancelled'].includes(j.status)){if(j.status!=='completed'&&!j.files?.length)throw Error(j.errors?.join('; ')||j.status);return j}await new Promise(r=>setTimeout(r,600))}}finally{job=null;$('cancel').hidden=true;$('progress').hidden=true;$('workflowProgress').hidden=true}}
$('cancel').onclick=()=>job&&api('jobs/'+job+'/cancel',{}).catch(e=>status(e.message));
function tm(t){t=Math.max(0,t||0);return [Math.floor(t/3600),Math.floor(t/60)%60,Math.floor(t)%60].map(x=>String(x).padStart(2,'0')).join(':')}
async function refresh(){const s=await api('sources');$('sources').replaceChildren(new Option('Pilih sumber',''),...s.map(x=>new Option(x.title,x.id)));if(src)$('sources').value=src.id;return s}
function setSource(s){if(src&&src.id!==s.id&&clips.length&&!confirm('Mengganti video akan membuka proyek sumber baru. Klip dan pengaturan edit saat ini tidak dipertahankan. Lanjutkan?')){$('url').value=src.url||'';$('sources').value=src.id;status('Sumber sebelumnya tetap digunakan.');return false}keyDraft=false;if(src?.id!==s.id){if(src)$('reply').value='';exportResults.clear();exportBatch=null;clips=[];active=-1;thumbs={};media=null;V.pause();V.removeAttribute('src');V.load()}src=s;$('url').value=s.url||'';$('sourceInfo').textContent=s.title+' · '+tm(s.duration);$('sources').value=s.id;gallery();sync();save();return true}
$('link').onclick=()=>run(async()=>{status('Memeriksa metadata YouTube…');const changed=setSource(await api('link',{url:$('url').value.trim()}));await refresh();if(changed)status('Sumber siap. Salin prompt Gemini.','success')});
$('sources').onchange=()=>run(async()=>{const s=(await api('sources')).find(x=>x.id===$('sources').value);if(s)setSource(s)});
$('file').onchange=()=>run(async()=>{if(!$('file').files[0])return;const f=new FormData();f.append('file',$('file').files[0]);status('Mengimpor video…');const changed=setSource(await api('import',f));await refresh();if(changed)status('Sumber siap. Salin prompt Gemini.','success')});
$('promptFile').onchange=async()=>{if($('promptFile').files[0]){$('promptBase').value=await $('promptFile').files[0].text();save()}};
$('promptBase').oninput=save;
function prompt(){if(!src)throw Error('Pilih sumber dahulu.');const n=Math.min(10,Math.max(1,Number($('count').value)||5));let base=$('promptBase').value.trim();const url=src.url||'Video lokal — unggah video yang sama ke Gemini secara manual.';if(!base)base=ORIGINAL_PROMPT;if(/\(\s*Masukan disini\s*\)/i.test(base))base=base.replace(/\(\s*Masukan disini\s*\)/gi,url);else base+='\n\nLink Video: '+(url||'Video lokal: unggah video tersebut secara manual ke Gemini.');const [min,max]=durationPresets[$('durationPreset').value]||durationPresets.standard;return base+'\nTarget durasi per klip: '+min+'–'+max+' detik. Batas keras '+clipMax()+' detik dan tidak melewati durasi sumber. Pilih momen utuh; jangan potong kalimat atau memaksakan durasi. Jika target tidak cocok, pilih durasi lebih pendek.\nJudul: '+src.title+'; durasi: '+tm(src.duration)+'\nMaksimal '+n+' rekomendasi. Semua timecode dalam template di atas hanyalah contoh format, jangan disalin sebagai rekomendasi. Jangan mengarang akses video atau timecode. Jika tidak bisa menganalisis, jawab STATUS VIDEO: dan alasan. Jangan sertakan timecode contoh. Tulis bagian Rekomendasi Potongan Konten, tiap Klip bernomor dengan label Time (HH:MM:SS awal – akhir), Judul, Deskripsi, Kategori, Spoken Hook, Visual Hook (judul singkat yang tampil di video), Judul Posting, Ending, Alasan, Caption TikTok, Caption Instagram, Caption Facebook, Hashtags. Tidak perlu JSON. Jangan mengarang uraian atau timecode.'}
async function copy(s){try{await navigator.clipboard.writeText(s);status('Teks disalin.')}catch{const t=document.createElement('textarea');t.value=s;document.body.append(t);t.select();document.execCommand('copy');t.remove();status('Teks disalin jika browser mengizinkan.')}}
$('copyPrompt').onclick=()=>run(()=>copy(prompt()));$('gemini').onclick=()=>window.open('https://gemini.google.com/','_blank','noopener');
function item(c){return {...c,selected:c.selected!==false,settings:{...defaults(),ratio:$('initialLayout').value==='gaming'?'9:16':$('initialRatio').value,layout:$('initialLayout').value,hook:c.visual_hook||c.title||'',hook_style:c.visual_hook||c.title?'headline':'none',hook_font_id:fonts['name:Anton']||'',caption_font_id:fonts['name:Poppins']||''}}}
$('extract').onclick=()=>run(async()=>{if(!src)throw Error('Pilih sumber dahulu.');if(clips.length&&!confirm('Analisis baru akan mengganti daftar klip dan pengaturan edit saat ini. Lanjutkan?')){status('Analisis baru dibatalkan. Klip sebelumnya tetap tersedia.');return}const r=await api('v2/import',{source_id:src.id,text:$('reply').value,max_clip_seconds:clipMax(),count:Math.min(10,Math.max(1,Number($('count').value)||5))});exportResults.clear();exportBatch=null;clips=r.clips.map(item);thumbs={};active=-1;select(0);showPage('clips');status(r.errors.length?r.errors.join('\n'):'Rekomendasi siap. Muat preview untuk mulai editing.')});
$('manual').onclick=()=>run(async()=>{if(!src)throw Error('Pilih sumber dahulu.');const a=Number($('manualStart').value),b=Number($('manualEnd').value);verifyRange(a,b);clips.push(item({start:a,end:b,title:'Klip '+(clips.length+1)}));select(clips.length-1);showPage('clips')});
function gallery(){const el=$('gallery');el.replaceChildren();$('navCount').textContent=String(clips.length);$('navCount').hidden=!clips.length;$('clipCount').textContent=clips.length?clips.length+' klip · '+clips.filter(c=>c.selected).length+' dipilih':'Belum ada rekomendasi';if(!clips.length){const p=document.createElement('p');p.className='muted';p.textContent='Mulai dari Smart Link untuk mendapatkan rekomendasi klip.';el.append(p);return}clips.forEach((c,i)=>{const node=document.createElement('article');node.className='clip'+(i===active?' active':'');const t=document.createElement('div');t.className='thumb';if(thumbs[i]){const im=new Image();im.src=thumbs[i];im.alt='Preview '+c.title;t.append(im)}else t.textContent=c.settings.ratio+' · Belum ada preview';const d=document.createElement('div'), title=document.createElement('strong'),desc=document.createElement('p'),time=document.createElement('small'),check=document.createElement('input');title.textContent=c.title;desc.textContent=c.description||c.reason||c.category||'';time.textContent=tm(c.start)+' – '+tm(c.end)+' · '+tm(c.end-c.start)+durationNote(c);check.type='checkbox';check.checked=c.selected;check.onclick=e=>e.stopPropagation();check.onchange=()=>{if(check.checked&&(c.end-c.start<1||c.end-c.start>600)){check.checked=false;status('Ubah timestamp agar 1 detik–10 menit.','error');return}if(check.checked&&c.end-c.start>180&&editorMode==='simple'){applyEditorMode('advanced');status('Advanced aktif untuk klip lebih dari 3 menit.','info')}c.selected=check.checked;$('clipCount').textContent=clips.length+' klip · '+clips.filter(x=>x.selected).length+' dipilih';save()};const actions=document.createElement('div'),lab=document.createElement('label'),edit=document.createElement('button');actions.className='clip-actions';lab.append(check,document.createTextNode(' Pilih'));edit.textContent='Edit klip →';const open=()=>{if(!busy){select(i);showPage('studio');if(src?.url)run(loadPreview)}};edit.onclick=e=>{e.stopPropagation();open()};actions.append(lab,edit);d.append(title,desc,time,actions);node.append(t,d);node.onclick=e=>{if(!e.target.closest('label,button,input'))open()};el.append(node)})}
$('all').onclick=()=>{const eligible=clips.filter(c=>c.end-c.start>=1&&c.end-c.start<=clipMax());const v=!eligible.every(c=>c.selected);clips.forEach(c=>c.selected=v&&eligible.includes(c));gallery();save()};
function select(i){keyDraft=false;V.pause();V.removeAttribute('src');V.load();media=null;active=i;logoImg=null;gallery();sync();save();if(cur()&&src&&!src.url&&!busy)run(loadPreview)}
function sync(){const c=cur();$('clipInfo').textContent=c?c.title+' · '+tm(c.start)+' – '+tm(c.end)+durationNote(c):'Pilih klip untuk mengatur tampilan.';if(!c){cues=[];renderCues();renderKeys();draw();return}const s=c.settings=Object.assign(defaults(),c.settings);$('startEdit').value=c.start;$('endEdit').value=c.end;for(const k of ['ratio','layout','x','y','zoom','caption_font','caption_font_id','hook_font_id','caption_anim','key_mode','caption_y','caption_size','caption_words','language','subtitle','hook_seconds','volume','resolution','encoder'])$(k).value=s[k];$('hookText').value=s.hook;for(const k of ['title','posting_title','description','tiktok','instagram','facebook','hashtags'])$(k).value=c[k]||'';$('gameplay_percent').value=s.gaming.gameplay_percent;$('order').value=s.gaming.order;for(const n of ['gameplay','facecam'])for(const k of ['x','y','w','h'])$(n+'_'+k).value=s.gaming[n][k];$('gamingControls').hidden=s.layout!=='gaming';$('cropControls').hidden=s.layout!=='crop';$('ratio').disabled=s.layout==='gaming';document.querySelectorAll('[data-style]').forEach(b=>b.classList.toggle('active',s[b.dataset.group]===b.dataset.style));cues=parseCues(s.subtitle);renderCues();renderKeys();logoImg=null;if(s.logo_id){logoImg=new Image();logoImg.src='/api/branding/logo/'+s.logo_id;logoImg.onload=draw}draw()}
const strFields=['ratio','layout','caption_font','caption_font_id','hook_font_id','caption_anim','key_mode','language','subtitle','encoder'];
for(const k of [...strFields,'x','y','zoom','caption_y','caption_size','caption_words','hook_seconds','volume','resolution'])$(k).oninput=()=>{if(!cur())return;const s=cur().settings;s[k]=strFields.includes(k)?$(k).value:Number($(k).value);if(k==='layout'&&s.layout==='gaming')s.ratio='9:16';if(k==='key_mode'&&s.keyframes?.length)s.keyframes.forEach(f=>delete f.transition);if(k==='volume')V.volume=Math.min(1,s.volume);if(k==='subtitle'){cues=parseCues(s.subtitle);renderCues()}if(['x','y','zoom'].includes(k)){keyDraft=true;if(s.keyframes?.length)status('Posisi sementara. Klik + Key untuk menyimpan perubahan ke timeline.')}if(k==='layout')sync();draw();updateThumb();save()};
$('hookText').oninput=()=>{if(cur()){cur().settings.hook=$('hookText').value;draw();updateThumb();save()}};
for(const k of ['title','posting_title','description','tiktok','instagram','facebook','hashtags'])$(k).oninput=()=>{if(cur()){cur()[k]=$(k).value;gallery();save()}};
for(const n of ['gameplay','facecam'])for(const k of ['x','y','w','h']){const el=document.createElement('input');el.type='number';el.id=n+'_'+k;el.min=(k==='w'||k==='h')?5:0;el.max=100;el.style.width='65px';el.title=k;el.placeholder=k;el.onchange=()=>{if(!cur())return;let r=cur().settings.gaming[n];r[k]=Math.max(Number(el.min),Math.min(100,Math.round(Number(el.value)||0)));r.x=Math.min(95,r.x);r.y=Math.min(95,r.y);r.w=Math.max(5,Math.min(100-r.x,r.w));r.h=Math.max(5,Math.min(100-r.y,r.h));sync();save()};$(n).append(el)}
for(const k of ['gameplay_percent','order'])$(k).oninput=()=>{if(cur()){cur().settings.gaming[k]=k==='order'?$(k).value:Number($(k).value);draw();updateThumb();save()}};
for(const [id,group,arr] of [['captionTiles','caption_style',[['lime','Word pop','#e0ff39','SATU LANGKAH'],['gold','Golden focus','#ffda41','mulai hari ini'],['rose','Rose impact','#ff5986','JANGAN TAKUT'],['aqua','Aqua pulse','#55ead5','lihat hasilnya'],['plain','Clean white','#fff','cerita kita']]],['hookTiles','hook_style',[['none','Tanpa hook','#aaa','—'],['headline','Headline','#fff','INI KUNCINYA'],['card','Dark card','#fff','Coba cara ini'],['accent','Mint impact','#ccff2b','JANGAN LEWATKAN']]]])for(const [v,name,color,sample] of arr){const b=document.createElement('button');b.className='tile';b.dataset.group=group;b.dataset.style=v;const span=document.createElement('strong');span.style.color=color;span.dataset.sample=v;span.textContent=sample;const l=document.createElement('small');l.textContent=name;b.append(span,l);b.onclick=()=>{if(cur()){cur().settings[group]=v;const map={lime:['Anton','pop'],gold:['Lilita One','bounce'],rose:['Bangers','pop'],aqua:['Barlow Condensed','highlight'],plain:['Poppins','fade']};if(group==='caption_style'&&map[v]){cur().settings.caption_font_id=fonts['name:'+map[v][0]]||'';cur().settings.caption_anim=map[v][1]}if(group==='hook_style'&&v!=='none')cur().settings.hook_font_id=fonts['name:'+(v==='headline'?'Anton':v==='card'?'Poppins':'Lilita One')]||'';sync();save()}};$(id).append(b)}
$('tabs').onclick=e=>{const t=e.target.dataset.tab;if(t){document.querySelectorAll('[data-tab]').forEach(b=>b.classList.toggle('active',b.dataset.tab===t));document.querySelectorAll('.tools').forEach(p=>p.hidden=p.id!==t)}};
async function loadPreview(){const c=cur();if(!c||!src)throw Error('Pilih klip.');if(src.url){const j=await poll((await api('v2/prepare',{source_id:src.id,start:c.start,end:c.end})).id);media=j.media}else media={url:'/api/video/'+src.id,offset:c.start};V.src=media.url;await new Promise((resolve,reject)=>{V.onloadedmetadata=resolve;V.onerror=()=>reject(Error('Codec preview tidak didukung browser. Export masih dapat dicoba.'));});V.currentTime=media.offset;await new Promise(resolve=>{let done=false;const f=()=>{if(!done){done=true;resolve()}};V.onseeked=f;setTimeout(f,600)});$('seek').max=c.end-c.start;V.volume=Math.min(1,c.settings.volume);draw();snapshot();status('Preview siap.','success');refreshWorkflow() }
$('prepare').onclick=()=>run(loadPreview);
$('applyTime').onclick=()=>run(async()=>{const c=cur();if(!c)return;const a=Number($('startEdit').value),b=Number($('endEdit').value);verifyRange(a,b);if(c.settings.subtitle&&!confirm('Timestamp baru dapat membuat subtitle tidak sinkron. Kosongkan subtitle dan lanjutkan?'))return;c.start=a;c.end=b;c.settings.subtitle='';c.settings.keyframes=[];delete thumbs[active];select(active);await loadPreview()});
$('previewAll').onclick=()=>run(async()=>{const old=active;for(let i=0;i<clips.length;i++)if(clips[i].selected){select(i);await loadPreview();if($('batchASR').checked&&!cur().settings.subtitle){const j=await poll((await api('v2/asr',payload(cur()))).id);cur().settings.subtitle=j.transcript;sync();save()}}if(old>=0){select(old);await loadPreview()}});
$('play').onclick=()=>requestDraftResolution(()=>run(async()=>{if(!media)await loadPreview();if(V.paused){if(V.currentTime>=media.offset+cur().end-cur().start)V.currentTime=media.offset;await V.play();$('play').textContent='❚❚ Pause'}else{V.pause();$('play').textContent='▶ Play'}}));
$('seek').oninput=()=>{if(media){const target=Number($('seek').value);if(hasDraft()){$('seek').value=localTime();requestDraftResolution(()=>{V.currentTime=media.offset+target;draw()})}else{keyDraft=false;V.currentTime=media.offset+target}}};
V.onpause=()=>{$('play').textContent='▶ Play';draw()};V.addEventListener('seeked',draw);V.addEventListener('loadeddata',draw);
function parseCues(raw){const out=[],lines=String(raw||'').replace(/\r/g,'').split('\n'),t=v=>v.replace(',','.').split(':').reduce((a,x)=>a*60+Number(x),0);const pat=/^(\d{1,4}:\d{2}(?::\d{2})?[.,]\d{1,3})\s*-->\s*(\d{1,4}:\d{2}(?::\d{2})?[.,]\d{1,3})/;for(let i=0;i<lines.length;i++){const m=lines[i].trim().match(pat);if(!m)continue;let parts=[];while(i+1<lines.length&&lines[i+1].trim()&&!pat.test(lines[i+1].trim()))parts.push(lines[++i]);out.push({a:t(m[1]),b:t(m[2]),text:parts.join(' ').replace(/<[^>]*>/g,'').trim()})}return out.filter(r=>r.a>=0&&r.b>r.a&&r.text)}
function dimensions(s){let [w,h]=({'9:16':[360,640],'16:9':[640,360],'1:1':[480,480],'4:5':[400,500]})[s.ratio]||[V.videoWidth||640,V.videoHeight||360];const k=Math.min(1,640/Math.max(w,h));return [Math.round(w*k),Math.round(h*k)]}
function picture(sx,sy,sw,sh,dx,dy,dw,dh,fit,x=.5,y=.5,z=1){const k=(fit?Math.min(dw/sw,dh/sh):Math.max(dw/sw,dh/sh))*z;const a=sw*k,b=sh*k;ctx.save();ctx.beginPath();ctx.rect(dx,dy,dw,dh);ctx.clip();ctx.drawImage(V,sx,sy,sw,sh,dx+(dw-a)*x,dy+(dh-b)*y,a,b);ctx.restore()}
function wrap(text,max){const lines=[];let line='';for(const word of text.split(/\s+/)){const test=line?line+' '+word:word;if(line&&ctx.measureText(test).width>max){lines.push(line);line=word}else line=test}if(line)lines.push(line);return lines}
function draw(){const c=cur(),base=c?.settings||defaults(),s=keyAt(base);const [w,h]=dimensions(s);if(C.width!==w||C.height!==h){C.width=w;C.height=h}ctx.fillStyle='#0b1014';ctx.fillRect(0,0,w,h);if(media&&V.readyState>=2){const W=V.videoWidth,H=V.videoHeight;if(s.layout==='gaming'){const g=s.gaming,a=Math.round(h*g.gameplay_percent/100),b=h-a;for(const n of ['gameplay','facecam']){const r=g[n],game=n==='gameplay',y=(g.order==='gameplay_top')===game?0:game?b:a;picture(W*r.x/100,H*r.y/100,W*r.w/100,H*r.h/100,0,y,w,game?a:b,game)}}else if(s.layout==='blur'){ctx.save();ctx.filter='blur(12px)';picture(0,0,W,H,0,0,w,h,false,.5,.5,1.12);ctx.restore();picture(0,0,W,H,0,0,w,h,true)}else picture(0,0,W,H,0,0,w,h,s.layout==='fit',s.layout==='fit'?.5:s.x/100,s.layout==='fit'?.5:s.y/100,s.layout==='fit'?1:s.zoom)}else{ctx.fillStyle='#71838e';ctx.font='14px Segoe UI';ctx.textAlign='center';ctx.fillText('Muat preview video',w/2,h/2)}
const t=localTime();
if(s.hook_style!=='none'&&s.hook&&t<s.hook_seconds){const sz=Math.min(w*.065,h*.07);ctx.font='bold '+sz+'px '+(fonts[s.hook_font_id]||'Arial');ctx.textAlign='center';wrap(s.hook,w*.90).slice(0,5).forEach((l,i)=>{const y=h*.10+sz*(i+1);if(s.hook_style==='card'){ctx.fillStyle='#101820';const ww=ctx.measureText(l).width+12;ctx.fillRect((w-ww)/2,y-sz,ww,sz*1.2)}ctx.strokeStyle='#101820';ctx.lineWidth=3;ctx.strokeText(l,w/2,y);ctx.fillStyle=s.hook_style==='accent'?'#ccff2b':'#fff';ctx.fillText(l,w/2,y)})}
const cue=cues.find(r=>t>=r.a&&t<r.b);if(cue){ctx.save();const elapsed=(t-cue.a)*1000;if(s.caption_anim==='fade')ctx.globalAlpha=Math.min(1,elapsed/70,(cue.b-t)*1000/60);else if(['pop','bounce'].includes(s.caption_anim)){const factor=s.caption_anim==='pop'?1+.12*Math.max(0,1-elapsed/120):1+.10*Math.sin(Math.min(1,elapsed/160)*Math.PI);ctx.translate(w/2,h*s.caption_y/100);ctx.scale(factor,factor);ctx.translate(-w/2,-h*s.caption_y/100)}const words=cue.text.split(' '),idx=Math.min(words.length-1,Math.floor((t-cue.a)/(cue.b-cue.a)*words.length)),start=Math.floor(idx/s.caption_words)*s.caption_words,part=words.slice(start,start+s.caption_words),sz=Math.min(h*s.caption_size/100,w*.089);ctx.font=(s.caption_font==='italic'?'italic ':s.caption_font==='bold'?'bold ':'')+sz+'px '+(fonts[s.caption_font_id]||'Arial');const lengths=part.map(x=>ctx.measureText(x+' ').width),total=lengths.reduce((a,b)=>a+b,0);let x=(w-total)/2;ctx.textAlign='left';part.forEach((word,k)=>{const y=h*s.caption_y/100;ctx.strokeStyle='#101010';ctx.lineWidth=Math.max(2,sz*.11);ctx.strokeText(word,x,y);ctx.fillStyle=start+k===idx?({lime:'#e0ff39',gold:'#ffda41',rose:'#ff5986',aqua:'#55ead5',plain:'#fff'})[s.caption_style]:'#fff';ctx.fillText(word,x,y);x+=lengths[k]});ctx.restore()}
if(logoImg?.complete&&logoImg.naturalWidth){const ww=w*.15;ctx.drawImage(logoImg,w-ww-w*.04,h*.04,ww,ww*logoImg.naturalHeight/logoImg.naturalWidth)}if(c){$('clock').textContent=tm(t)+' / '+tm(c.end-c.start);$('seek').value=t}}
function snapshot(){if(cur()&&media&&V.readyState>=2){thumbs[active]=C.toDataURL('image/jpeg',.65);gallery()}}
function tick(){if(media&&cur()&&!V.paused&&V.currentTime>=media.offset+cur().end-cur().start){V.pause()}if(media&&!V.paused){draw()}requestAnimationFrame(tick)}requestAnimationFrame(tick);
$('asr').onclick=()=>run(async()=>{const c=cur();if(!c)throw Error('Pilih klip.');if(c.settings.subtitle&&!confirm('Ganti subtitle yang sudah ada?'))return;const j=await poll((await api('v2/asr',payload(c))).id);c.settings.subtitle=j.transcript;sync();save();status(j.asr_cache_hit?'Subtitle dari cache. Periksa teks dan timing sebelum export.':'Subtitle selesai. Periksa teks dan timing sebelum export.','success')});
function payload(c){return {...c.settings,source_id:src.id,start:c.start,end:c.end}}
// Results belong to a clip and its exact render settings, not the visual list order.
let editorMode='simple';
try{if(localStorage.getItem('akc-editor-mode')==='advanced')editorMode='advanced'}catch{}
function applyEditorMode(mode){
  editorMode=mode==='advanced'?'advanced':'simple';
  document.body.dataset.editorMode=editorMode;
  $('modeSimple').setAttribute('aria-pressed',String(editorMode==='simple'));
  $('modeAdvanced').setAttribute('aria-pressed',String(editorMode==='advanced'));
  if(editorMode==='simple'&&['extended','custom'].includes($('durationPreset').value))$('durationPreset').value='standard';
  updateDurationHint();
  try{localStorage.setItem('akc-editor-mode',editorMode)}catch{}
}
$('modeSimple').onclick=()=>applyEditorMode('simple');
$('modeAdvanced').onclick=()=>applyEditorMode('advanced');
$('durationPreset').value=Object.hasOwn(durationPresets,lastSaved?.durationPreset)?lastSaved.durationPreset:'standard';
$('durationPreset').onchange=()=>{if(['extended','custom'].includes($('durationPreset').value))applyEditorMode('advanced');updateDurationHint();save()};
applyEditorMode(editorMode);
const exportResults=new Map();
let exportBatch=null;
const exportKey=c=>JSON.stringify(payload(c));
function exportState(c){const key=exportKey(c),r=exportResults.get(c);return r?.key===key?r:null}
function updateExportBatch(j){
  if(!exportBatch)return;
  const b=exportBatch, total=b.entries.length, files=j.files||[];
  files.forEach((name,i)=>{const e=b.entries[i];if(e&&typeof name==='string'&&/^[a-f0-9]{12}_\d{3,}\.mp4$/.test(name))exportResults.set(e.clip,{key:e.key,name,reused:!!j.cache_flags?.[i]})});
  b.state=j.status;b.current=Number(j.current)||0;b.done=Math.min(files.length,total);
  b.percent=j.status==='completed'?100:Math.min(99,Math.round((b.done+(['running','pending','queued','processing'].includes(b.state)&&b.current>b.done?Math.min(99,Number(j.progress)||0)/100:0))/total*100));
  b.detail=[j.detail||'',j.reused_count?'Cache MP4: '+j.reused_count+' klip':'',...(j.errors||[])].filter(Boolean).join(' · ');
  exportSummary();refreshWorkflow();
}
$('export').onclick=()=>run(async()=>{
  if(!src)throw Error('Pilih sumber.');
  if(hasDraft())throw Error('Simpan atau abaikan perubahan crop terlebih dahulu di Studio.');
  const list=clips.filter(c=>c.selected);if(!list.length)throw Error('Centang klip.');
  const entries=list.map(clip=>({clip,key:exportKey(clip),request:clone(payload(clip))}));
  exportBatch={entries,state:'starting',current:0,done:0,percent:0,detail:''};
  for(const e of entries)exportResults.delete(e.clip);
  exportSummary();
  try{await poll((await api('v2/export',{clips:entries.map(e=>e.request),force:$('forceExport').checked})).id,updateExportBatch)}
  catch(e){if(!['cancelled','failed'].includes(exportBatch.state))exportBatch.state='failed';exportBatch.detail=e.message;throw e}
  finally{exportSummary()}
});

function styleOnly(s){const t=clone(s);for(const k of ['subtitle','hook','language','keyframes'])delete t[k];return t}
$('savePreset').onclick=()=>{if(cur()){localStorage.setItem('akc-v2-preset',JSON.stringify(styleOnly(cur().settings)));status('Preset disimpan.')}};
$('loadPreset').onclick=()=>run(async()=>{if(!cur())return;const p=JSON.parse(localStorage.getItem('akc-v2-preset')||'null');if(!p)throw Error('Belum ada preset');Object.assign(cur().settings,p);sync();save()});
$('bulk').onclick=()=>{if(cur()&&confirm('Terapkan framing, style, logo, audio dan kualitas ke semua klip terpilih? Teks dan timestamp tidak berubah.')){const s=styleOnly(cur().settings);clips.filter(c=>c.selected).forEach(c=>Object.assign(c.settings,clone(s)));thumbs={};sync();gallery();save()}};
async function uploadAsset(el,path){if(!cur()||!el.files[0])return;const f=new FormData();f.append('file',el.files[0]);return api(path,f)}
$('logoUpload').onchange=()=>run(async()=>{const r=await uploadAsset($('logoUpload'),'branding/logo');if(r){cur().settings.logo_id=r.asset_id;sync();save()}});
$('removeLogo').onclick=()=>{if(cur()){cur().settings.logo_id='';sync();save()}};
async function loadFonts(){const res=await api('fonts');$('caption_font_id').replaceChildren(new Option('Default',''));$('hook_font_id').replaceChildren(new Option('Default',''));for(const r of res){const id=r.asset_id||r.font_id||r.id;if(!id)continue;const family='AKC'+id.slice(0,10);fonts[id]=family;fonts['name:'+r.family]=id;const face=new FontFace(family,'url(/api/fonts/'+id+')');face.load().then(f=>document.fonts.add(f)).catch(()=>{});$('caption_font_id').add(new Option(r.family||r.name||id.slice(0,10),id));$('hook_font_id').add(new Option(r.family||r.name||id.slice(0,10),id))}}
$('fontUpload').onchange=()=>run(async()=>{const r=await uploadAsset($('fontUpload'),'fonts');if(r){await loadFonts();cur().settings.caption_font_id=r.asset_id||r.font_id||r.id||'';sync();save()}});
function publishText(c,p){return [c.posting_title||c.title,c[p]||c.description||c.reason||'',c.hashtags].filter(Boolean).join('\n\n')}
document.querySelectorAll('[data-platform]').forEach(b=>b.onclick=()=>{if(!cur())return;const p=b.dataset.platform;copy(publishText(cur(),p));window.open({tiktok:'https://www.tiktok.com/tiktokstudio/upload',instagram:'https://www.instagram.com/',facebook:'https://www.facebook.com/'}[p],'_blank','noopener')});
$('saveTxt').onclick=()=>{if(!cur())return;const c=cur(),txt=['Judul: '+c.title,'Deskripsi: '+(c.description||''),...['tiktok','instagram','facebook'].map(p=>p.toUpperCase()+'\n'+publishText(c,p))].join('\n\n');const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([txt],{type:'text/plain;charset=utf-8'}));a.download='caption-klip-'+(active+1)+'.txt';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)};

let keyDraft=false, currentPage='source', draftContinuation=null;
function hasDraft(){return !!(keyDraft&&cur()?.settings.layout==='crop'&&cur().settings.keyframes?.length)}
function refreshWorkflow(){
  const selected=clips.filter(c=>c.selected), n=selected.length, ready=src?selected.filter(c=>exportState(c)).length:0,c=cur(),previewReady=!!(media&&V.readyState>=2);
  const pages=['source','clips','studio','export']; const i=pages.indexOf(currentPage);
  const title=[$('sourceInfo')&&src?'Video siap untuk dianalisis':'Pilih sumber video',n?'Pilih klip yang ingin dibuat':'Pilih rekomendasi klip','Periksa hasil editing',ready&&ready===n?'Video siap diunduh':'Periksa dan export video'][i]||'';
  const hint=[src?(clips.length?'Buka Pilih klip atau tempel analisis baru.':'Salin prompt ke Gemini, tempel jawabannya, lalu klik Lihat rekomendasi klip.'):'Masukkan link YouTube atau pilih video lokal.',n+' klip dipilih. Klik Edit klip atau Buka studio.',c?(previewReady?'Preview siap. Atur format, subtitle dan hook bila diperlukan, lalu lanjut export.':'Muat preview untuk melihat crop, subtitle dan hook.'):'Pilih klip dari galeri.',ready&&ready===n?'Unduh MP4 atau putar hasil untuk memeriksa video.':'Klik Generate & Export untuk membuat file MP4 final.'][i]||'';
  $('workflowStep').textContent='';$('workflowTitle').textContent='';$('workflowHint').textContent='';
  const heading=document.querySelector('#page-'+currentPage+' .page-heading');
  if(heading&&heading.nextElementSibling!==$('workflowGuide'))heading.after($('workflowGuide'));
  $('workflowGuide').hidden=!busy&&!$('workflowMessage').textContent;
  const kind=$('workflowFeedback').dataset.kind;
  $('workflowState').textContent=kind==='error'?'Perlu tindakan':kind==='success'?'Selesai':busy?'Memproses':'Informasi';
  const states=[!!src,!!n,!!n&&ready===n,!!n&&ready===n];
  document.querySelectorAll('[data-page]').forEach((b,j)=>{b.dataset.done=String(states[j]);b.setAttribute('aria-current',j===i?'step':'false');const icon=b.querySelector('.nav-icon');if(icon)icon.textContent=states[j]&&j!==i?'✓':String(j+1)});
  $('sourceHeading').textContent=clips.length?'Sumber & analisis':'Siapkan video';
  $('sourceSubheading').textContent=clips.length?'Lanjutkan klip yang sudah tersedia atau buat analisis baru.':'Pilih video, lalu analisis dengan Gemini.';
  $('sourceUrlLabel').textContent=src?'Link YouTube (ganti sumber jika perlu)':'Link YouTube';
  $('sourceInfo').dataset.ready=String(!!src);
  $('resumeClips').hidden=!clips.length;$('resumeClips').disabled=busy;
  $('resumeClips').textContent='Lanjut ke '+clips.length+' klip →';
  $('copyPrompt').disabled=busy||!src;$('gemini').disabled=busy||!src;
  $('extract').disabled=busy||!src||!$('reply').value.trim();
  $('analysisHint').textContent=!src?'Pilih video terlebih dahulu.':!$('reply').value.trim()?'Salin prompt, buka Gemini, lalu tempel jawabannya.':clips.length?'Hasil siap. Tampilkan rekomendasi baru hanya jika ingin mengganti klip.':'Hasil siap. Klik Tampilkan rekomendasi.';
  $('extract').textContent=clips.length?'Buat rekomendasi baru →':'Tampilkan rekomendasi →';
  $('previewState').textContent=previewReady?'✓ Preview siap':'Preview belum dimuat';$('previewState').dataset.ready=String(previewReady);
  $('captionState').textContent=c?.settings.subtitle?'✓ Subtitle tersedia':'Subtitle opsional';$('captionState').dataset.ready=String(!!c?.settings.subtitle);
  $('framingState').textContent=hasDraft()?'Crop belum disimpan':c?.settings.keyframes?.length?'✓ Keyframe tersimpan':'Crop tetap';$('framingState').dataset.ready=String(!hasDraft());
  $('draftNotice').hidden=!hasDraft();
  $('prepare').textContent=previewReady?'Muat ulang preview':'Muat preview klip';
  $('asr').textContent=c?.settings.subtitle?'Buat ulang subtitle':'Auto subtitle';
  const selector=$('editorClip'), choices=clips.map((v,k)=>({v,k})).filter(o=>o.v.selected||o.k===active);
  const sig=JSON.stringify(choices.map(o=>[o.k,o.v.title]));
  if(selector.dataset.signature!==sig){selector.replaceChildren(...choices.map(o=>new Option((o.k+1)+'. '+(o.v.title||'Klip'),String(o.k))));selector.dataset.signature=sig}
  selector.value=String(active);
}
function saveKeyframe(){
  if(!cur()||!media){status('Muat preview dahulu untuk menyimpan keyframe.','error');return false}
  const s=cur().settings,t=Math.round(localTime()*100)/100;
  if(s.keyframes.length>=24&&!s.keyframes.some(k=>k.t===t)){status('Maksimal 24 keyframe. Pilih keyframe yang sudah ada atau hapus satu.','error');return false}
  const transition=s.keyframes.find(k=>k.t===t)?.transition;s.keyframes=s.keyframes.filter(k=>k.t!==t);s.keyframes.push({t,x:s.x,y:s.y,zoom:s.zoom,...(transition?{transition}:{})});s.keyframes.sort((a,b)=>a.t-b.t);
  keyDraft=false;renderKeys();draw();save();updateThumb();status('Keyframe tersimpan.','success');return true;
}
function discardDraft(){
  if(!hasDraft())return;
  const s=cur().settings;keyDraft=false;const prev=keyAt(s);
  for(const k of ['x','y','zoom']){s[k]=prev[k];$(k).value=prev[k]}
  draw();save();updateThumb();status('Menggunakan keyframe sebelumnya.','success');
}
function requestDraftResolution(next){
  if(!hasDraft()){next();return}
  V.pause();draftContinuation=next;$('draftError').textContent='';const d=$('draftDialog');if(!d.open)d.showModal();
}
function resolveDraft(saveNew){
  if(saveNew&&!saveKeyframe()){$('draftError').textContent=$('status').textContent;return}
  if(!saveNew)discardDraft();
  const next=draftContinuation;draftContinuation=null;$('draftDialog').close();if(next)next()
}
$('resolveSave').onclick=()=>resolveDraft(true);
$('resolveDiscard').onclick=()=>resolveDraft(false);
$('resolveCancel').onclick=()=>{draftContinuation=null;$('draftDialog').close();refreshWorkflow()};
$('draftDialog').addEventListener('cancel',()=>{draftContinuation=null;refreshWorkflow()});
$('draftSave').onclick=saveKeyframe;$('draftDiscard').onclick=discardDraft;
function showPage(p){
  if(busy&&p==='source')return;
  if((p==='clips'||p==='studio'||p==='export')&&!src){status('Pilih sumber video terlebih dahulu.','error');return}
  if((p==='studio'||p==='export')&&!clips.some(c=>c.selected)){status('Pilih minimal satu klip di galeri.','error');if(currentPage!=='clips')showPage('clips');return}
  if(p!==currentPage&&currentPage==='studio'&&hasDraft()){requestDraftResolution(()=>showPage(p));return}
  if(p!==currentPage)status('');
  currentPage=p;document.querySelectorAll('.page').forEach(x=>x.hidden=x.id!=='page-'+p);document.querySelectorAll('[data-page]').forEach(x=>x.classList.toggle('active',x.dataset.page===p));
  if(p!=='studio')V.pause();if(p==='export')exportSummary();
  refreshWorkflow();window.scrollTo({top:0,behavior:'auto'})
}
$('nav').onclick=e=>{const b=e.target.closest('[data-page]');if(b){if(busy){status('Tunggu proses selesai atau klik Batalkan.','busy');return}if(b.dataset.page==='studio')$('toStudio').click();else showPage(b.dataset.page)}};
$('toStudio').onclick=()=>{const i=cur()?.selected?active:clips.findIndex(c=>c.selected);if(i<0)return status('Pilih minimal satu klip di galeri.','error');requestDraftResolution(()=>{if(i!==active)select(i);showPage('studio');if(!media&&!busy)run(loadPreview)})};
$('toExport').onclick=()=>showPage('export');
$('resumeClips').onclick=()=>showPage('clips');
$('reply').addEventListener('input',refreshWorkflow);
$('editorClip').onchange=()=>{const i=Number($('editorClip').value);if(!clips[i]||busy){refreshWorkflow();return}requestDraftResolution(()=>{select(i);if(!media&&!busy)run(loadPreview)})};
function exportNode(tag,cls,content){const n=document.createElement(tag);if(cls)n.className=cls;if(content!==undefined)n.textContent=content;return n}
function exportSummary(){
  const summary=$('exportSummary'),grid=$('outputs');summary.replaceChildren();grid.replaceChildren();
  const selected=src?clips.filter(c=>c.selected):[];
  const ready=selected.filter(c=>exportState(c)).length;
  const stats=[['Klip terpilih',String(selected.length)],['Total durasi',tm(selected.reduce((a,c)=>a+c.end-c.start,0))],['Siap diunduh',ready+' / '+selected.length]];
  stats.forEach(([label,value])=>{const item=exportNode('div','export-stat');item.append(exportNode('span','',label),exportNode('strong','',value));summary.append(item)});
  const batch=exportBatch, ongoing=batch&&['starting','queued','running','pending','processing'].includes(batch.state);
  $('exportJob').hidden=!batch;
  if(batch){$('exportJobLabel').textContent=ongoing?'Memproses '+batch.done+' dari '+batch.entries.length+' klip':batch.state==='completed'?'Export selesai':batch.state==='cancelled'?'Export dibatalkan':'Export tidak selesai';$('exportJobPercent').textContent=batch.percent+'%';$('exportJobProgress').value=batch.percent;$('exportJobDetail').textContent=batch.detail||'';$('exportJob').dataset.state=batch.state}
  if(!selected.length){const empty=exportNode('div','export-empty');empty.append(exportNode('strong','','Belum ada klip terpilih'),exportNode('p','muted','Pilih klip dari galeri untuk memulai export.'));grid.append(empty);return}
  selected.forEach(c=>{
    const index=clips.indexOf(c), result=exportState(c), row=exportNode('article','export-card');
    const thumb=exportNode('div','export-thumb'), ratio=c.settings.ratio;
    if(thumbs[index]){const image=new Image();image.src=thumbs[index];image.alt='Preview editing';thumb.append(image)}
    else{const frame=exportNode('div','export-fallback','▶');frame.dataset.ratio=ratio;thumb.append(frame)}
    thumb.append(exportNode('span','export-duration',tm(c.end-c.start)));
    const info=exportNode('div','export-info'), head=exportNode('div','export-card-head');
    const title=exportNode('h3','',c.title||'Klip '+(index+1));head.append(title);
    let state=result?(result.reused?'Dipakai ulang':'Selesai'):'Siap dirender', tone=result?'done':'waiting';
    const position=batch?.entries.findIndex(e=>e.clip===c&&e.key===exportKey(c))??-1;
    if(!result&&position>=0){if(ongoing){state=batch.current===position+1?'Merender…':'Antrean';tone='running'}else if(batch.state==='failed'||batch.state==='cancelled'){state='Belum selesai';tone='failed'}}
    const badge=exportNode('span','export-badge',state);badge.dataset.tone=tone;head.append(badge);
    const meta=exportNode('div','export-meta');
    [ratio==='original'?'Original':ratio,c.settings.resolution+'p','MP4',c.settings.layout==='gaming'?'Gaming':({'crop':'Crop','fit':'Fit','blur':'Blur'}[c.settings.layout]||c.settings.layout)].forEach(t=>meta.append(exportNode('span','',t)));
    if(c.end-c.start>180)meta.append(exportNode('span','',durationNote(c).slice(3)));
    const controls=exportNode('div','export-actions');
    if(result){const a=exportNode('a','export-download','Unduh MP4');a.href='/api/export/'+encodeURIComponent(result.name);const b=exportNode('a','export-play','▶ Putar hasil');b.href='/api/preview/'+encodeURIComponent(result.name);b.target='_blank';b.rel='noopener';controls.append(a,b)}
    else {const edit=exportNode('button','export-quiet','Edit klip');edit.disabled=!!ongoing;edit.onclick=()=>{if(!busy){select(index);showPage('studio');if(src?.url)run(loadPreview)}};controls.append(edit)}
    info.append(head,meta,controls);row.append(thumb,info);grid.append(row);
  });
}
$('exportBack').onclick=()=>{if(!busy)showPage('clips')};

function localTime(){return media?Math.max(0,Math.min(cur()?.end-cur()?.start||0,V.currentTime-media.offset)):0}
function keyAt(s){
  if(keyDraft||!s.keyframes?.length||s.layout!=='crop')return s;
  const t=localTime(),a=[...s.keyframes].sort((m,n)=>m.t-n.t);
  if(t<=a[0].t)return {...s,x:a[0].x,y:a[0].y,zoom:a[0].zoom};
  let k=a[0],n=a[0];for(const v of a){if(v.t<=t)k=v;else{n=v;break}}
  if(t>=a[a.length-1].t)n=k;
  const transition=k.transition||s.key_mode;
  let f=transition!=='hold'&&n.t>k.t?Math.max(0,Math.min(1,(t-k.t)/(n.t-k.t))):0;
  if(transition==='ease')f=f*f*(3-2*f);
  return {...s,x:k.x+(n.x-k.x)*f,y:k.y+(n.y-k.y)*f,zoom:k.zoom+(n.zoom-k.zoom)*f};
}
function focusPosition(cx,cy,sw,sh,ow,oh){
  const k=Math.max(ow/sw,oh/sh),cw=ow/(k*sw),ch=oh/(k*sh),clamp=v=>Math.min(1,Math.max(0,v));
  return {x:Math.round(1000*(cw<.999999?clamp((cx-cw*.5)/(1-cw)):.5))/10,y:Math.round(1000*(ch<.999999?clamp((cy-ch*.3)/(1-ch)):.5))/10,zoom:1};
}
$('focusClick').onclick=()=>requestDraftResolution(()=>run(async()=>{
  if(!cur()||cur().settings.layout!=='crop')throw Error('Pilih Manual crop terlebih dahulu.');
  if(!media||V.readyState<2)await loadPreview();
  if(V.readyState<2)throw Error('Tunggu frame preview siap.');
  V.pause();const cv=$('focusCanvas'),scale=Math.min(1,850/Math.max(V.videoWidth,V.videoHeight));cv.width=Math.round(V.videoWidth*scale);cv.height=Math.round(V.videoHeight*scale);
  cv.getContext('2d').drawImage(V,0,0,cv.width,cv.height);$('focusDialog').showModal();
}));
$('closeFocus').onclick=()=>$('focusDialog').close();
$('focusCanvas').onclick=e=>{
  if(!cur()||!media)return;const cv=$('focusCanvas'),r=cv.getBoundingClientRect(),s=cur().settings;
  const [w,h]=dimensions(s),pos=focusPosition((e.clientX-r.left)/r.width,(e.clientY-r.top)/r.height,V.videoWidth,V.videoHeight,w,h);
  Object.assign(s,pos);for(const f of ['x','y','zoom'])$(f).value=s[f];
  keyDraft=!!s.keyframes?.length;$('focusDialog').close();
  if(keyDraft){if(!saveKeyframe()){draw();save()}}
  else{draw();save();updateThumb();status('Fokus orang diterapkan. Simpan keyframe jika ingin mengubah posisi pada waktu lain.','success')}
};
$('smartFocus').onclick=()=>requestDraftResolution(()=>run(async()=>{
  const c=cur();if(!src||!c||c.settings.layout!=='crop')throw Error('Pilih klip dengan Manual crop terlebih dahulu.');
  if(!(await api('v2/focus-status')).available)throw Error('Smart Focus opsional belum terpasang. Gunakan Klik orang atau jalankan installer Smart Focus.');
  if(c.settings.keyframes?.length&&!confirm('Smart Focus akan mengganti keyframe klip ini. Lanjutkan?')){status('Keyframe lama tetap digunakan.');return}
  V.pause();const settingsBefore=JSON.stringify(c.settings),sourceBefore=src.id,startBefore=c.start,endBefore=c.end;const j=await poll((await api('v2/focus',{source_id:src.id,start:c.start,end:c.end,ratio:c.settings.ratio,target:$('focusTarget').value})).id);
  const f=j.focus;
  if(cur()!==c||src?.id!==sourceBefore||c.start!==startBefore||c.end!==endBefore||JSON.stringify(c.settings)!==settingsBefore)throw Error('Pengaturan klip berubah selama analisis. Jalankan Smart Focus kembali.');
  if(!f||!f.keyframes?.length)throw Error('Tidak ada saran fokus. Keyframe lama tetap digunakan.');
  c.settings.keyframes=f.keyframes;c.settings.key_mode='smooth';Object.assign(c.settings,{x:f.keyframes[0].x,y:f.keyframes[0].y,zoom:1});keyDraft=false;
  sync();if(media){V.currentTime=media.offset;draw()}save();updateThumb();$('focusInfo').textContent=f.detected+' dari '+f.samples+' sampel menemukan wajah · '+f.shots+' perkiraan adegan.';
  status('Smart Focus selesai: '+f.keyframes.length+' keyframe. Putar preview dari awal dan koreksi posisi jika perlu.','success');
}));

function renderKeys(){const el=$('keys');el.replaceChildren();if(!cur())return;const s=cur().settings;for(const k of s.keyframes||[]){const b=document.createElement('button');b.textContent='◆ '+k.t.toFixed(2)+'s';b.title='Klik untuk seek, klik kanan hapus';b.onclick=()=>{keyDraft=false;if(media)V.currentTime=media.offset+k.t;for(const f of ['x','y','zoom']){$(f).value=k[f];s[f]=k[f]}draw();save()};b.oncontextmenu=e=>{e.preventDefault();s.keyframes=s.keyframes.filter(x=>x!==k);renderKeys();draw();save()};el.append(b)}}
$('addKey').onclick=saveKeyframe;
$('clearKeys').onclick=()=>{if(cur()&&confirm('Hapus seluruh keyframe klip ini?')){cur().settings.keyframes=[];keyDraft=false;renderKeys();draw();save()}};
V.addEventListener('play',()=>{keyDraft=false;refreshWorkflow()});

let drag=null;C.addEventListener('pointerdown',e=>{if(!cur()||!media||cur().settings.layout!=='crop')return;V.pause();const s=keyAt(cur().settings);drag={x:e.clientX,y:e.clientY,sx:s.x,sy:s.y};cur().settings.x=s.x;cur().settings.y=s.y;cur().settings.zoom=s.zoom;keyDraft=true;refreshWorkflow();C.setPointerCapture(e.pointerId)});
C.addEventListener('pointermove',e=>{if(!drag)return;const s=cur().settings,r=C.getBoundingClientRect();s.x=Math.max(0,Math.min(100,drag.sx-(e.clientX-drag.x)/r.width*100));s.y=Math.max(0,Math.min(100,drag.sy-(e.clientY-drag.y)/r.height*100));$('x').value=s.x;$('y').value=s.y;draw()});C.addEventListener('pointerup',()=>{if(drag){drag=null;save();updateThumb()}});
function stampV(t){const ms=Math.round(t*1000),h=Math.floor(ms/3600000),m=Math.floor(ms/60000)%60,sec=Math.floor(ms/1000)%60;return [h,m,sec].map(x=>String(x).padStart(2,'0')).join(':')+'.'+String(ms%1000).padStart(3,'0')}
function writeCues(){if(!cur())return;cues.sort((a,b)=>a.a-b.a);cur().settings.subtitle=cues.length?'WEBVTT\n\n'+cues.map(r=>stampV(r.a)+' --> '+stampV(r.b)+'\n'+r.text.trim()).join('\n\n')+'\n':'';$('subtitle').value=cur().settings.subtitle;draw();save()}
function renderCues(){const el=$('cueList');el.replaceChildren();if(!cues.length){el.textContent='Belum ada subtitle. Transkrip audio atau tambah baris.';return}for(const r of cues){const row=document.createElement('div');row.className='cue';for(const k of ['a','b']){const input=document.createElement('input');input.type='number';input.step='.01';input.min=0;input.title=k==='a'?'Mulai (detik)':'Selesai (detik)';input.value=r[k].toFixed(2);input.onchange=()=>{const n=Number(input.value),dur=cur().end-cur().start;if(!Number.isFinite(n)||n<0||n>dur||(k==='a'?n>=r.b:n<=r.a)){input.value=r[k].toFixed(2);return status('Waktu subtitle tidak valid.')}r[k]=n;writeCues();renderCues()};input.onclick=()=>{if(media){V.pause();V.currentTime=media.offset+r.a}};row.append(input)}const t=document.createElement('input');t.value=r.text;t.placeholder='Teks subtitle';t.oninput=()=>{r.text=t.value;writeCues()};const b=document.createElement('button');b.textContent='×';b.title='Hapus subtitle';b.onclick=()=>{cues=cues.filter(x=>x!==r);writeCues();renderCues()};row.append(t,b);el.append(row)}}
$('addCue').onclick=()=>{if(!cur())return;let a=localTime(),b=Math.min(cur().end-cur().start,a+1.5);if(b<=a)return status('Geser waktu ke bagian klip yang valid.');cues.push({a,b,text:'Subtitle baru'});writeCues();renderCues()};
(async()=>{try{$('promptBase').value=ORIGINAL_PROMPT;await loadFonts();const sources=await refresh();if(lastSaved){$('promptBase').value=lastSaved.prompt||ORIGINAL_PROMPT;const s=sources.find(x=>x.id===lastSaved.src?.id);if(s){src=s;$('url').value=s.url||'';clips=lastSaved.clips||[];active=Math.max(-1,Math.min(clips.length-1,lastSaved.active??-1));$('sourceInfo').textContent=s.title+' · '+tm(s.duration);$('sources').value=s.id;gallery();sync()}}refreshWorkflow()}catch(e){status(e.message,'error');refreshWorkflow()}})();
