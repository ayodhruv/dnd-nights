"""Outbound HTTPS relay: all verification, prize and checkout decisions remain local."""
import asyncio
from urllib.parse import urlparse
import httpx
from storage import now


class WheelBridge:
    def __init__(self, ledger, url, secret, username, sales_open):
        if urlparse(url).scheme != 'https': raise ValueError('Wheel relay requires HTTPS')
        self.ledger, self.url, self.username, self.sales_open = ledger, url.rstrip('/'), username, sales_open
        self.client = httpx.AsyncClient(timeout=8, follow_redirects=False, headers={'Authorization':'Bearer '+secret})

    async def call(self, path, body):
        response=await self.client.post(self.url+'/bridge/'+path,json=body)
        response.raise_for_status()
        return response.json()

    async def run(self):
        while self.ledger.wheel_open(now()):
            try:
                data=await self.call('poll',{'bot':self.username})
                for job in data.get('jobs',[]):
                    if job.get('action') not in ('state','spin'):continue
                    try:
                        result=self.ledger.wheel_state(job['challenge'],now(),spin=job['action']=='spin' and self.sales_open())
                        if job['action']=='spin' and not self.sales_open() and result['status']=='ready':result={'status':'sales_closed'}
                    except Exception:
                        result={'status':'retry'}
                    await self.call('result',{'id':job['id'],'result':result})
                await asyncio.sleep(.6)
            except asyncio.CancelledError:raise
            except Exception:
                await asyncio.sleep(3)

    async def close(self): await self.client.aclose()
