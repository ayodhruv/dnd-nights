"""Exercise the actual web relay and SQLite ledger together, with a simulated Telegram contact."""
import json, os, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from datetime import date
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'telegram-bot'/'live'))
from storage import Ledger, now
SECRET='test-only-bridge-'+('x'*48)
ROOT=Path(__file__).resolve().parent
PORT=18767
URL=f'http://127.0.0.1:{PORT}'
def post(path,body=None,token=None):
    headers={'Content-Type':'application/json'}
    if token:headers['Authorization']='Bearer '+token
    request=Request(URL+path,data=json.dumps(body or {}).encode(),headers=headers)
    try:
        with urlopen(request,timeout=8) as r:return json.load(r)
    except HTTPError as e:return json.load(e)
class BridgeTest(unittest.TestCase):
    def test_server_to_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger=Ledger(Path(tmp)/'test.db',250,'DND27JAN',early_bird_cutoff=date(2027,1,1),wheel_secret=SECRET)
            process=subprocess.Popen(['node','server.mjs'],cwd=ROOT,env={**os.environ,'PORT':str(PORT),'WHEEL_RELAY_SECRET':SECRET})
            stop=threading.Event()
            def worker():
                while not stop.is_set():
                    try:
                        jobs=post('/bridge/poll',{'bot':'dnd_test_bot'},SECRET)['jobs']
                        for j in jobs:
                            result=ledger.wheel_state(j['challenge'],now(),spin=j['action']=='spin')
                            post('/bridge/result',{'id':j['id'],'result':result},SECRET)
                    except (OSError,KeyError):pass
                    stop.wait(.1)
            thread=threading.Thread(target=worker,daemon=True);thread.start()
            try:
                for _ in range(50):
                    try:
                        s=post('/api/session')
                        if s.get('token'):break
                    except OSError:pass
                    time.sleep(.1)
                self.assertIn('token',s)
                req=Request(URL+'/api/state',method='OPTIONS',headers={'Origin':'https://dndnights.live','Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'authorization,content-type'})
                with urlopen(req) as response:
                    self.assertEqual(response.status,204)
                    self.assertEqual(response.headers['Access-Control-Allow-Origin'],'https://dndnights.live')
                req=Request(URL+'/api/state',method='OPTIONS',headers={'Origin':'https://unrelated.example'})
                with self.assertRaises(HTTPError) as e:urlopen(req)
                self.assertEqual(e.exception.code,403)
                c=s['login_url'].split('wheel_')[1]
                token=s['token']
                self.assertEqual(post('/api/spin',token=token)['status'],'unverified')
                ledger.wheel_begin(c,123,now());ledger.wheel_verify(123,123,'6591234567',now())
                self.assertEqual(post('/api/state',token=token)['status'],'ready')
                w=post('/api/spin',token=token)
                self.assertEqual(w['status'],'won')
                self.assertEqual(post('/api/spin',token=token)['code'],w['code'])
                self.assertEqual(post('/api/state',token=token[:-1]+('x' if token[-1]!='x' else 'y'))['status'],'login_expired')
                self.assertEqual(post('/bridge/poll',{'bot':'dnd_test_bot'}).get('error'),'Unauthorized')
                self.assertIn(w['code'],w['redeem_url'])
                self.assertEqual(ledger.wheel_quote(123,w['code'],('Early bird',25),now())['wheel_prize'],w['prize'])
            finally:stop.set();thread.join(timeout=3);process.terminate();process.wait(timeout=3)
if __name__=='__main__':unittest.main()
