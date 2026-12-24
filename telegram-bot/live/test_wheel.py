import asyncio
import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock
import app
import secrets
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, date, timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo
from storage import Ledger
from wheel import CLOSE, PRIZES, choose_prize, sign
from base64 import urlsafe_b64encode

SECRET='test-only-'+('x'*64)
T=datetime(2026,12,24,12,tzinfo=ZoneInfo('Asia/Singapore'))
OFFER=('Early bird',25)

def new_challenge(t=T):
    p=f'{int(t.timestamp())+3600:08x}'+urlsafe_b64encode(secrets.token_bytes(16)).decode().rstrip('=')
    return p+sign(SECRET,'login:'+p)[:22]

class WheelTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'db.sqlite3'
        self.patch=patch('storage.now',return_value=T);self.clock=self.patch.start()
        self.ledger=Ledger(self.path,250,'DND27JAN',early_bird_cutoff=date(2027,1,1),wheel_secret=SECRET)
    def tearDown(self):self.patch.stop();self.tmp.cleanup()
    def login(self,user=111,number='6591234567',t=T):
        c=new_challenge(t)
        self.assertFalse(self.ledger.wheel_begin(c,user,t))
        self.ledger.wheel_verify(user,user,number,t)
        return c
    def spin(self,user=111,number='6591234567',prize='drink',t=T):
        c=self.login(user,number,t)
        with patch('wheel.choose_prize',return_value=prize):
            return c,self.ledger.wheel_state(c,t,spin=True)
    def draft(self,user,code,qty=1):
        q=self.ledger.wheel_quote(user,code,OFFER,T)
        self.ledger.save(user,'confirm',dict(tier=OFFER[0],source='Wheel',name='Guest Name',contact='@guest',quantity=qty,guest_ages=[17]*qty,**q))
    def test_odds_exactly_match_100_draws(self):
        result=[]
        for i in range(100):
            with patch('wheel.secrets.randbelow',return_value=i):result.append(choose_prize())
        self.assertEqual({p[0]:result.count(p[0]) for p in PRIZES},{'drink':25,'off5':20,'off10':40,'off20':10,'off50':4,'free':1})
    def test_login_contact_identity_and_challenge(self):
        c=new_challenge()
        self.assertEqual(self.ledger.wheel_state(c,T,spin=True)['status'],'unverified')
        with self.assertRaises(ValueError):self.ledger.wheel_begin(c[:-1]+('A' if c[-1]!='A' else 'B'),111,T)
        self.ledger.wheel_begin(c,111,T)
        with self.assertRaises(ValueError):self.ledger.wheel_begin(c,222,T)
        with self.assertRaises(ValueError):self.ledger.wheel_verify(111,222,'6591234567',T)
        self.ledger.wheel_verify(111,111,'6591234567',T)
        self.assertEqual(self.ledger.wheel_state(c,T)['status'],'ready')
    def test_parallel_spin_and_same_account_or_phone(self):
        c=self.login()
        with ThreadPoolExecutor(max_workers=8) as e:
            wins=list(e.map(lambda _:self.ledger.wheel_state(c,T,spin=True),range(16)))
        self.assertEqual(len({w['code'] for w in wins}),1)
        self.assertEqual(self.ledger.wheel_state(self.login(222,'+65 9123 4567'),T,spin=True)['status'],'already_entered')
        self.assertEqual(self.ledger.wheel_state(self.login(111,'6598888888'),T,spin=True)['status'],'already_entered')
        c2,w2=self.spin(333,'6597777777')
        self.assertNotEqual(wins[0]['code'],w2['code'])
    def test_group_discount_and_one_use(self):
        c,w=self.spin(prize='off5')
        with self.assertRaises(ValueError):self.ledger.wheel_quote(222,w['code'],OFFER,T)
        self.draft(111,w['code'],3)
        r=self.ledger.create(111,OFFER)
        self.assertEqual(r['total_cents'],7375)
        self.assertEqual(self.ledger.wheel_state(c,T)['status'],'redeemed')
        with self.assertRaises(ValueError):self.ledger.wheel_quote(111,w['code'],OFFER,T)
    def test_one_free_ticket_no_payment_and_group_extras(self):
        c,w=self.spin(prize='free');self.draft(111,w['code'])
        r=self.ledger.create(111,OFFER)
        self.assertEqual((r['total_cents'],r['status']),(0,'paid'))
        self.assertEqual(len(self.ledger.tickets(r['serial'])),1)
        with self.ledger.db() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM payments').fetchone()[0],0)
        c,w=self.spin(222,'6595555555',prize='free');self.draft(222,w['code'],3)
        r=self.ledger.create(222,OFFER)
        self.assertEqual((r['total_cents'],r['status']),(5000,'pending'))
    def test_drink_is_once_and_only_after_approval(self):
        c,w=self.spin();self.draft(111,w['code'],3)
        r=self.ledger.create(111,OFFER);self.assertEqual(r['total_cents'],7500)
        self.assertEqual(sum(x['free_drink'] for x in self.ledger.tickets(r['serial'])),0)
        self.ledger.submit(r['serial'],111)
        self.ledger.approve_matched(r['serial'],'Guest Name',T.date().isoformat(),7500,777)
        tickets=self.ledger.tickets(r['serial'])
        self.assertEqual(sum(x['free_drink'] for x in tickets),1)
        ticket=next(x for x in tickets if x['free_drink'])
        self.ledger.redeem_drink(ticket['token'],777)
        with self.assertRaises(ValueError):self.ledger.redeem_drink(ticket['token'],777)
    def test_expiration_and_cutoff(self):
        c,w=self.spin()
        self.assertEqual(self.ledger.wheel_state(c,T+timedelta(minutes=5))['status'],'expired')
        self.draft(111,w['code'])
        self.clock.return_value=T+timedelta(minutes=5)
        with self.assertRaises(ValueError):self.ledger.create(111,OFFER)
        self.assertEqual(self.ledger.wheel_state(c,CLOSE,spin=True)['status'],'closed')
        t=CLOSE-timedelta(minutes=2)
        c,w=self.spin(222,'6592222222',t=t)
        self.assertEqual(datetime.fromisoformat(w['expires_at']),CLOSE)
    def test_no_stacking_or_consumption_on_failed_order(self):
        c,w=self.spin(prize='off50');self.draft(111,w['code'])
        _,d=self.ledger.draft(111);d['promoter_code']='AUSTINFREE';self.ledger.save(111,'confirm',d)
        with self.assertRaises(ValueError):self.ledger.create(111,OFFER)
        self.draft(111,w['code'],2);self.ledger.capacity=1
        with self.assertRaises(ValueError):self.ledger.create(111,OFFER)
        self.assertEqual(self.ledger.wheel_state(c,T)['status'],'won')
    def test_existing_orders_migration_and_ordinary_price(self):
        q=self.ledger.quote(None,OFFER)
        self.ledger.save(123,'confirm',dict(tier=OFFER[0],source='Friend',name='Other Guest',contact='@guest',quantity=1,guest_ages=[21],**q))
        r=self.ledger.create(123,OFFER)
        with self.ledger.db() as db:db.executescript('DROP TABLE wheel_spins; DROP TABLE wheel_logins;')
        migrated=Ledger(self.path,250,'DND27JAN',early_bird_cutoff=date(2027,1,1),wheel_secret=SECRET)
        self.assertEqual(migrated.order(r['serial'])['total_cents'],2500)
        self.assertTrue(list((self.path.parent/'backups').glob('pre-wheel-*')))

    def test_telegram_checkout_complimentary_delivery(self):
        c=new_challenge()
        chat=NS(type='private',send_message=AsyncMock(),send_photo=AsyncMock())
        u=NS(effective_user=NS(id=111),effective_chat=chat,message=NS(text='',contact=None),callback_query=NS(data='',answer=AsyncMock(),edit_message_reply_markup=AsyncMock()))
        ctx=NS(args=['wheel_'+c],bot=NS(send_message=AsyncMock(),send_photo=AsyncMock()))
        with patch.object(app,'ledger',self.ledger),patch.object(app,'now',return_value=T),patch.object(app,'opened',return_value=True),patch.object(app,'offer',return_value=OFFER):
            asyncio.run(app.start(u,ctx))
            self.assertTrue(chat.send_message.call_args.kwargs['reply_markup'].keyboard[0][0].request_contact)
            u.message.contact=NS(user_id=111,phone_number='6591234567')
            asyncio.run(app.wheel_contact(u,ctx))
            self.assertEqual(self.ledger.wheel_state(c,T)['status'],'ready')
            with patch('wheel.choose_prize',return_value='free'):
                w=self.ledger.wheel_state(c,T,spin=True)
            ctx.args=['redeem_'+w['code']];asyncio.run(app.start(u,ctx))
            for v in ['Guest Name','@guest']:
                u.message.text=v;asyncio.run(app.answer(u,ctx))
            u.callback_query.data='qty:1';asyncio.run(app.click(u,ctx))
            u.message.text='17';asyncio.run(app.answer(u,ctx))
            self.assertIn('S$0.00',chat.send_message.call_args.args[0])
            u.callback_query.data='confirm';asyncio.run(app.click(u,ctx))
            r=self.ledger.orders(111)[0]
            self.assertEqual((r['status'],r['total_cents']),('paid',0))
            self.assertIn('Complimentary ticket confirmed',ctx.bot.send_photo.call_args.kwargs['caption'])
            self.assertEqual(self.ledger.wheel_state(c,T)['status'],'redeemed')
