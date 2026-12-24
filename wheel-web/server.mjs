import http from 'node:http';
import {createHmac, randomBytes, timingSafeEqual} from 'node:crypto';
import {readFileSync} from 'node:fs';
const secret = process.env.WHEEL_RELAY_SECRET;
if (!secret || secret.length < 32) throw Error('Set WHEEL_RELAY_SECRET to a random secret.');
const allowedOrigins = new Set(['https://dnd-nights-wheel.onrender.com','https://dndnights.live','https://www.dndnights.live','https://dndnights-live.ayodhruv.chatgpt.site']);
const CLOSE = Date.parse('2027-01-01T00:00:00+08:00');
const sign = msg => createHmac('sha256',secret).update(msg).digest('base64url');
const equal = (a,b) => typeof a === 'string' && Buffer.byteLength(a) === Buffer.byteLength(b) && timingSafeEqual(Buffer.from(a),Buffer.from(b));
const random = n => randomBytes(n).toString('base64url');
const jobs = new Map(), limits = new Map();
let bot = '', lastPoll = 0;
const challenge = () => {
  const prefix = (Math.floor(Date.now()/1000)+3600).toString(16).padStart(8,'0')+random(16);
  return prefix+sign('login:'+prefix).slice(0,22);
};
const auth = req => {
  const token = (req.headers.authorization || '').replace(/^Bearer /,'');
  const [c,s,...rest] = token.split('.');
  if (rest.length || !/^[0-9a-f]{8}[A-Za-z0-9_-]{44}$/.test(c || '') ||
      !equal(s,sign('browser:'+c)) || !equal(c.slice(30),sign('login:'+c.slice(0,30)).slice(0,22)) ||
      parseInt(c.slice(0,8),16)*1000 <= Date.now()) return null;
  return c;
};
const headers = {
  'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'no-referrer', 'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'self' https://dndnights.live https://www.dndnights.live",
  'Permissions-Policy': 'camera=(), microphone=(), geolocation=()'
};
const json = (res, data, status=200) => {res.writeHead(status, {...headers,'Content-Type':'application/json; charset=utf-8'});res.end(JSON.stringify(data));};
const read = async req => {
  if (!(req.headers['content-type'] || '').startsWith('application/json')) throw Error('Invalid content type');
  let body = '';
  for await (const c of req) {body += c; if (body.length > 4096) throw Error('Too large');}
  return JSON.parse(body || '{}');
};
const assets = new Map([['/',['index.html','text/html']],['/wheel.js',['wheel.js','text/javascript']],['/wheel.css',['wheel.css','text/css']]].map(([k,[f,t]])=>[k,[readFileSync(new URL(f,import.meta.url)),t]]));
const prune = () => {
  const now=Date.now();
  for (const [id,j] of jobs) if (now-j.created>30000) jobs.delete(id);
  for (const [key,l] of limits) if (now-l.start>60000) limits.delete(key);
};
setInterval(prune,10000).unref();
function rate(req) {
  const key = (req.headers['x-forwarded-for'] || req.socket.remoteAddress || '').split(',').at(-1).trim();
  let l=limits.get(key); if (!l || Date.now()-l.start>60000) {l={start:Date.now(),n:0};limits.set(key,l);}
  return ++l.n<=90 && limits.size<10000;
}
async function serve(req,res) {
  const path = new URL(req.url,'http://localhost').pathname;
  if (path.startsWith('/api/') && req.headers.origin) {
    const origin=req.headers.origin;
    const ownOrigin='https://'+req.headers.host;
    if (!allowedOrigins.has(origin) && origin!==ownOrigin) return json(res,{error:'Origin not allowed'},403);
    res.setHeader('Access-Control-Allow-Origin',origin);
    res.setHeader('Vary','Origin');
    res.setHeader('Access-Control-Allow-Methods','POST, OPTIONS');
    res.setHeader('Access-Control-Allow-Headers','Content-Type, Authorization');
    if(req.method==='OPTIONS'){res.writeHead(204,headers);return res.end();}
  }
  if (req.method==='GET' && path==='/healthz') return json(res,{ok:true,bridge:Date.now()-lastPoll<15000});
  if (req.method==='GET' && assets.has(path)) {const [b,t]=assets.get(path); res.writeHead(200,{...headers,'Content-Type':t+'; charset=utf-8'});return res.end(b);}
  if (req.method!=='POST') return json(res,{error:'Not found'},404);
  if (path.startsWith('/bridge/')) {
    if(!equal(req.headers.authorization,'Bearer '+secret)) return json(res,{error:'Unauthorized'},401);
    const b=await read(req);
    if(path==='/bridge/poll') {
      if (!/^[A-Za-z0-9_]{5,32}$/.test(b.bot || '')) return json(res,{error:'Invalid bot'},400);
      bot=b.bot;lastPoll=Date.now();prune();
      const selected=[...jobs.values()].filter(j=>!j.result && (!j.sent || Date.now()-j.sent>7000)).slice(0,15);
      for(const j of selected) j.sent=Date.now();
      return json(res,{jobs:selected.map(({id,challenge,action})=>({id,challenge,action}))});
    }
    if(path==='/bridge/result') {
      const job=jobs.get(b.id);
      if(job && b.result && typeof b.result.status==='string') job.result=b.result;
      return json(res,{ok:true});
    }
    return json(res,{error:'Not found'},404);
  }
  if (!rate(req)) return json(res,{status:'retry'},429);
  if (Date.now()>=CLOSE) return json(res,{status:'closed'});
  if (Date.now()-lastPoll>15000 || !bot) return json(res,{status:'offline'},503);
  if(path==='/api/session') {
    await read(req);
    const c=challenge();
    return json(res,{status:'unverified',token:c+'.'+sign('browser:'+c),login_url:'https://t.me/'+bot+'?start=wheel_'+c});
  }
  if(!['/api/state','/api/spin'].includes(path)) return json(res,{error:'Not found'},404);
  const c=auth(req);
  if(!c) return json(res,{status:'login_expired'},401);
  await read(req); prune();
  const action=path.slice(5);
  let job=[...jobs.values()].find(j=>j.challenge===c && j.action===action);
  if(!job) {
    if(jobs.size>=1000)return json(res,{status:'retry'},503);
    job={id:random(16),challenge:c,action,created:Date.now()};jobs.set(job.id,job);
  }
  for(let i=0;i<28 && !job.result;i++) await new Promise(resolve=>setTimeout(resolve,200));
  if(!job.result) return json(res,{status:'pending'});
  jobs.delete(job.id);
  return json(res,{...job.result,relay_now:Date.now(),redeem_url:job.result.code?'https://t.me/'+bot+'?start=redeem_'+job.result.code:undefined});
}
http.createServer((req,res)=>serve(req,res).catch(()=>{if(!res.headersSent)json(res,{error:'Request failed'},400);else res.end();})).listen(Number(process.env.PORT||3000),'0.0.0.0');
