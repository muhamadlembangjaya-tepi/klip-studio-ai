// Pratinjau template beranimasi: memakai renderer yang sama dengan preview video.
(()=>{
const W=270,H=480,VH=104,DUR=3.6;
const ROWS=[{a:0,b:1.8,text:'ini cara dapat cuan'},{a:1.8,b:DUR,text:'dari video pendek'}];
const still=matchMedia('(prefers-reduced-motion: reduce)').matches;
const tiles=[...document.querySelectorAll('.motion-tile')].map(b=>{
  const style=b.dataset.style,caption=b.dataset.group==='caption_style';
  const sp=(caption?MOTION.captions:MOTION.hooks)[style];
  const cv=document.createElement('canvas');cv.width=W*2;cv.height=VH*2;cv.className='motion-canvas';
  cv.setAttribute('aria-hidden','true');b.querySelector('strong[data-motion]').replaceWith(cv);
  const mid=caption?H*sp.y/100:(style==='zoom_tabrak'?H*.40:H*.09+34);
  const s=caption
    ?{caption_style:style,caption_words:sp.words,caption_size:6,caption_y:sp.y,subtitle:'akc-demo'}
    :{hook_style:style,hook:style==='stempel_merah'?'STOP! KAMU RUGI':'Jangan lewatkan ini',hook_seconds:3};
  return {b,cv,ctx:cv.getContext('2d'),s,caption,top:mid-VH/2,lastPaint:-Infinity};
});
const visible=new Set();
const observer=new IntersectionObserver(entries=>{for(const e of entries){if(e.isIntersecting)visible.add(e.target);else visible.delete(e.target)}},{threshold:.05});
for(const x of tiles)observer.observe(x.cv);
let last=0;
function frame(now){
  requestAnimationFrame(frame);
  if(now-last<80||document.hidden)return;last=now;
  for(const x of tiles){
    if(!visible.has(x.cv)||!x.cv.offsetParent)continue;
    const animated=!still&&(x.b.classList.contains("active")||x.b.matches(":hover")||x.b.matches(":focus-visible"));
    if(!animated&&now-x.lastPaint<1200)continue;
    const t=animated?(now/1000)%DUR:1.05;
    x.lastPaint=now;
    const c=x.ctx;c.setTransform(2,0,0,2,0,0);c.clearRect(0,0,W,VH);
    
    c.translate(0,-x.top);
    try{
      if(x.caption)drawMotionCaption(c,x.s,t,W,H,ROWS,fonts,DUR);
      else drawMotionHook(c,x.s,t,W,H,fonts);
    }catch(e){console.warn('motion tile',x.s,e)}
  }
}
requestAnimationFrame(frame);
})();
