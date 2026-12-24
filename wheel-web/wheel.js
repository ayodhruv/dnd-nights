'use strict';
const $ = id=>document.getElementById(id), btn=$('primary'), telegram=$('telegram'), reward=$('reward');
let token='', link='', busy=false, spinPending=false, finished=false, rotation=0, expiry=0, offset=0, ticker;
const get=(key)=>{try{return localStorage.getItem(key)||''}catch{return ''}};
const put=(key,v)=>{try{localStorage.setItem(key,v)}catch{}};
token=get('dnd-wheel-token');link=get('dnd-wheel-link');
const labels=['drink','off5','off10','off20','off50','free'];
const message=(title,body)=>{$('status').textContent=title;$('message').textContent=body};
const button=(label,visible=true)=>{btn.textContent=label;btn.hidden=!visible;btn.disabled=false};
const API_ORIGIN=location.host==='dnd-nights-wheel.onrender.com'||location.hostname==='localhost'||location.hostname==='127.0.0.1'?'':'https://dnd-nights-wheel.onrender.com';
const request=async(path)=>{const r=await fetch(API_ORIGIN+'/api/'+path,{method:'POST',headers:{'Content-Type':'application/json',...(token?{Authorization:'Bearer '+token}:{})},body:'{}'});return r.json()};
function stopReward(){clearInterval(ticker);reward.hidden=true;expiry=0;}
function tick(){const ms=expiry-(Date.now()+offset);if(ms<=0){stopReward();finished=true;message('Code expired','Your five-minute window has ended. Your campaign spin has already been used.');button('',false);return;}const s=Math.ceil(ms/1000);$('timer').textContent=String(Math.floor(s/60)).padStart(2,'0')+':'+String(s%60).padStart(2,'0');}
function showWin(r,animate){
  finished=true;btn.hidden=true;telegram.hidden=true;reward.hidden=true;
  expiry=Date.parse(r.expires_at);offset=(r.relay_now||Date.parse(r.server_now))-Date.now();
  rotation=1800-labels.indexOf(r.prize)*60;
  const wheel=$('wheel');
  let revealed=false,fallback;
  function reveal(){
    if(revealed)return;
    revealed=true;clearTimeout(fallback);wheel.removeEventListener('transitionend',onStop);
    if(expiry<=Date.now()+offset){tick();return;}
    message('You won!','Your prize is ready. Complete checkout before your reward expires.');
    $('prize').textContent=r.label;$('code').textContent=r.code;$('redeem').href=r.redeem_url;
    reward.hidden=false;clearInterval(ticker);tick();ticker=setInterval(tick,250);
  }
  function onStop(event){if(event.target===wheel&&event.propertyName==='transform')reveal();}
  // Restored results and reduced-motion preferences do not replay the animation.
  const duration=animate?parseFloat(getComputedStyle(wheel).transitionDuration)*1000:0;
  if(!animate||!duration){wheel.style.transition='none';wheel.style.transform='rotate('+rotation+'deg)';reveal();return;}
  message('Spinning…','Wait for the wheel to stop to reveal your prize.');
  wheel.addEventListener('transitionend',onStop);
  wheel.style.transform='rotate('+rotation+'deg)';
  // Some browsers omit transitionend when the tab becomes hidden.
  fallback=setTimeout(reveal,duration+100);
}
function show(r,animate=false){
  if(r.status==='won')return showWin(r,animate);
  if(r.status==='pending')return;
  if(r.status==='unverified'){message('Verify your phone','Open Telegram, share your own contact, then return to this tab.');button('Start over');telegram.href=link;telegram.hidden=!link;return;}
  telegram.hidden=true;
  if(r.status==='ready'){message('You’re in.','Your phone is verified. Take your one free spin.');button('SPIN THE WHEEL');return;}
  if(r.status==='offline'||r.status==='retry'){message('Reconnecting…','The bot is temporarily unavailable. Your spin is safe; try again in a moment.');button('Try again');return;}
  if(r.status==='login_expired'){token='';link='';put('dnd-wheel-token','');put('dnd-wheel-link','');message('Verify to play','Your login expired. Verify again to continue.');button('Verify with Telegram');return;}
  if(r.status==='sales_closed'){message('Bookings temporarily closed','Please check back when DND bookings reopen.');button('Check again');return;}
  finished=true;stopReward();button('',false);
  const messages={closed:['Campaign closed','Thanks for playing! The year-end campaign has ended.'],expired:['Code expired','Your five-minute window has ended. One spin per campaign.'],redeemed:['Already redeemed','This reward was used in checkout. Check /orders in Telegram.'],already_entered:['Already entered','This phone or Telegram account has already spun.'],sold_out:['Sold out','There are no remaining tickets.']};
  message(...(messages[r.status]||['Unable to continue','Please contact DND.']));
}
async function sync(action='state'){
  if(busy||finished)return;busy=true;
  try{const r=await request(action);show(r,action==='spin'||spinPending);if(r.status!=='pending')spinPending=false;}
  catch{show({status:'retry'});}
  finally{busy=false;if(!finished)btn.disabled=false;}
}
btn.onclick=async()=>{
  if(busy||finished)return;
  if(btn.textContent==='SPIN THE WHEEL'){btn.disabled=true;spinPending=true;message('Spinning…','Generating your unique prize.');return sync('spin');}
  if(btn.textContent==='Start over'){token='';link='';put('dnd-wheel-token','');put('dnd-wheel-link','');}
  if(token)return sync('state');
  busy=true;btn.disabled=true;
  try{const r=await request('session');if(r.token){token=r.token;link=r.login_url;put('dnd-wheel-token',token);put('dnd-wheel-link',link);}show(r);}
  catch{show({status:'retry'});}finally{busy=false;btn.disabled=false;}
};
$('copy').onclick=async()=>{try{await navigator.clipboard.writeText($('code').textContent);$('copy').textContent='Copied!';}catch{const r=document.createRange();r.selectNodeContents($('code'));getSelection().removeAllRanges();getSelection().addRange(r);}};
if(token)sync();
setInterval(()=>{if(token&&!finished&&!busy&&!document.hidden)sync(spinPending?'spin':'state');},2500);
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&token&&!finished)sync(spinPending?'spin':'state');});
