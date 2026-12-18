"""Expired guest cancellations: real temporary SQLite ledgers, mocked Telegram."""
import asyncio
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
import app
from storage import Ledger, now

class OrderControlTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.ledger=Ledger(Path(self.tmp.name)/'orders.sqlite3')
        self.patcher=patch.object(app,'ledger',self.ledger);self.patcher.start()
        self.chat=NS(type='private',send_message=AsyncMock())
        self.query=NS(data='',answer=AsyncMock(),edit_message_reply_markup=AsyncMock())
        self.u=NS(effective_user=NS(id=11),effective_chat=self.chat,callback_query=self.query)
        self.c=NS(bot=NS(send_message=AsyncMock()))
    def tearDown(self):
        self.patcher.stop();self.tmp.cleanup()
    def booking(self,user=11,expired=True):
        self.ledger.save(user,'confirm',dict(name='Guest Name',contact='@guest',source='Friend',
                                           quantity=1,guest_ages=[21],tier='Early bird',price_cents=2500))
        r=self.ledger.create(user,('Early bird',25))
        if expired:
            with self.ledger.db() as db:
                db.execute('UPDATE orders SET expires_at=? WHERE serial=?',
                           ((now()-timedelta(minutes=1)).isoformat(),r['serial']))
        return self.ledger.order(r['serial'])
    def click(self,key):
        self.query.data=key;asyncio.run(app.click(self.u,self.c))
    def text(self):return self.chat.send_message.call_args.args[0]
    def buttons(self):
        return [b for row in self.chat.send_message.call_args.kwargs['reply_markup'].inline_keyboard for b in row]
    def test_selection_details_confirm_back_and_void(self):
        r=self.booking()
        asyncio.run(app.orders(self.u,self.c))
        card=self.chat.send_message.call_args_list[0]
        self.assertIn('<b>Order '+r['serial']+'</b>',card.args[0])
        self.assertIn('voidask:'+r['serial']+':0',[b.callback_data for row in card.kwargs['reply_markup'].inline_keyboard for b in row])
        self.click('order:'+r['serial']+':0')
        self.assertIn('<b>S$25.00</b>',self.text())
        self.assertIn('Void '+r['serial'],[b.text for b in self.buttons()])
        self.click('voidask:'+r['serial']+':0')
        self.assertIn('NOT paid',self.text())
        self.assertEqual(self.ledger.order(r['serial'])['status'],'expired')
        self.click('order:'+r['serial']+':0')
        self.assertEqual(self.ledger.order(r['serial'])['status'],'expired')
        self.click('voidyes:'+r['serial']+':0')
        self.assertEqual(self.ledger.order(r['serial'])['status'],'cancelled')
        self.assertIn('Order voided',self.text())
        self.assertFalse(any(b.callback_data.startswith('void') for b in self.buttons()))
        with self.ledger.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM audit WHERE action='guest_voided_expired'").fetchone()[0],1)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM tickets').fetchone()[0],1)
        self.assertEqual(self.ledger.campaign()['approved'],0)
    def test_owner_checks_on_every_callback(self):
        r=self.booking(user=22)
        for prefix in ['order','voidask','voidyes']:
            self.click(prefix+':'+r['serial']+':0')
            self.assertEqual(self.text(),'Order unavailable.')
            self.assertNotIn('Guest Name',self.text())
        self.assertEqual(self.ledger.order(r['serial'])['status'],'expired')
    def test_only_expired_state_can_be_cancelled(self):
        for state in ['pending','review','review_late','paid','rejected','void']:
            with self.subTest(state=state):
                r=self.booking(expired=False)
                with self.ledger.db() as db:db.execute('UPDATE orders SET status=? WHERE serial=?',(state,r['serial']))
                with self.assertRaises(ValueError):self.ledger.cancel_expired(r['serial'],11)
                self.click('voidyes:'+r['serial']+':0')
                self.assertIn('Only expired orders',self.text())
                self.assertEqual(self.ledger.order(r['serial'])['status'],state)
                with self.ledger.db() as db:db.execute("UPDATE orders SET status='rejected' WHERE serial=?",(r['serial'],))
    def test_real_approved_order_cannot_be_cancelled(self):
        r=self.booking(expired=False)
        self.ledger.submit(r['serial'],11)
        self.ledger.approve(r['serial'],'REALISTIC-TEST-REFERENCE',2500,99)
        with self.assertRaises(ValueError):self.ledger.cancel_expired(r['serial'],11)
        self.assertEqual(self.ledger.order(r['serial'])['status'],'paid')
        self.assertEqual(self.ledger.campaign()['approved'],1)
    def test_stale_confirmation_after_payment_review_is_blocked(self):
        r=self.booking()
        self.click('voidask:'+r['serial']+':0')
        self.ledger.submit(r['serial'],11)
        self.click('voidyes:'+r['serial']+':0')
        self.assertIn('Only expired orders',self.text())
        self.assertEqual(self.ledger.order(r['serial'])['status'],'review_late')
    def test_repeated_cancellation_is_idempotent(self):
        r=self.booking()
        with ThreadPoolExecutor(2) as pool:
            results=list(pool.map(lambda _:self.ledger.cancel_expired(r['serial'],11),range(2)))
        self.assertEqual(sorted(results),[False,True])
        with self.ledger.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM audit WHERE action='guest_voided_expired'").fetchone()[0],1)
    def test_submit_and_void_race_has_one_winner(self):
        for _ in range(8):
            r=self.booking()
            def attempt(fn):
                try:fn(r['serial'],11);return True
                except ValueError:return False
            with ThreadPoolExecutor(2) as pool:
                results=list(pool.map(attempt,[self.ledger.submit,self.ledger.cancel_expired]))
            self.assertEqual(sum(results),1)
            self.assertIn(self.ledger.order(r['serial'])['status'],['review_late','cancelled'])
            with self.ledger.db() as db:db.execute("UPDATE orders SET status='rejected' WHERE serial=?",(r['serial'],))
    def test_old_payment_and_payer_actions_cannot_reopen_voided_order(self):
        r=self.booking();self.ledger.cancel_expired(r['serial'],11)
        with self.assertRaises(ValueError):self.ledger.submit(r['serial'],11)
        with self.assertRaises(ValueError):self.ledger.set_payer(r['serial'],11,'Other Payer')
        with self.assertRaises(ValueError):self.ledger.approve(r['serial'],'OTHER-REFERENCE',2500,99)
        asyncio.run(app.payment(self.u,self.ledger.order(r['serial'])))
        self.assertIn('Payment window is closed',self.text())
        self.assertEqual(self.ledger.order(r['serial'])['status'],'cancelled')
    def test_pagination_keeps_all_orders_accessible(self):
        for _ in range(23):self.booking()
        seen=[]
        for page in range(3):
            self.chat.send_message.reset_mock()
            self.click('orders:'+str(page))
            buttons=self.buttons()
            cards=self.chat.send_message.call_args_list[:-1]
            self.assertEqual(len(cards),8 if page<2 else 7)
            for card in cards:
                serial=card.args[0].split('<b>Order ')[1].split('</b>')[0]
                seen.append(serial)
                actions=[b for row in card.kwargs['reply_markup'].inline_keyboard for b in row]
                self.assertEqual([b.callback_data for b in actions],['paid:'+serial,f'voidask:{serial}:{page}'])
                self.assertEqual([b.text for b in actions],['I already paid — request review','Void '+serial])
                self.assertTrue(all(len(b.callback_data.encode())<=64 for b in actions))
            self.assertIn(f'Page {page+1} of 3',self.text())
            self.assertTrue(all(len(b.callback_data.encode())<=64 for b in buttons))
        self.assertEqual(len(seen),23);self.assertEqual(len(set(seen)),23)
    def test_each_expired_card_voids_only_its_own_order(self):
        first=self.booking();second=self.booking()
        asyncio.run(app.orders(self.u,self.c))
        self.assertEqual(self.chat.send_message.call_count,3)
        self.click('voidyes:'+first['serial']+':0')
        self.assertEqual(self.ledger.order(first['serial'])['status'],'cancelled')
        self.assertEqual(self.ledger.order(second['serial'])['status'],'expired')
    def test_no_void_button_for_live_or_paid_orders(self):
        for state in ['pending','review','review_late','paid']:
            r=self.booking(expired=False)
            with self.ledger.db() as db:db.execute('UPDATE orders SET status=? WHERE serial=?',(state,r['serial']))
            self.click('order:'+r['serial']+':0')
            self.assertFalse(any(b.callback_data.startswith('void') for b in self.buttons()))
            with self.ledger.db() as db:db.execute("UPDATE orders SET status='rejected' WHERE serial=?",(r['serial'],))
    def test_empty_orders_and_nonprivate_requests(self):
        asyncio.run(app.orders(self.u,self.c))
        self.assertIn('No live orders',self.text())
        self.chat.send_message.reset_mock();self.chat.type='group'
        self.click('orders');self.chat.send_message.assert_not_awaited()
    def test_dhruv_codes_seed_once_without_enabling_early_discount(self):
        self.assertEqual(self.ledger.promoter('DHRUVFREE')['name'],'Dhruv')
        self.assertEqual(self.ledger.promoter('DHRUV10')['discount_percent'],10)
        self.assertEqual(self.ledger.quote('dhruvfree',('Early bird',25))['price_cents'],2500)
        with self.assertRaises(ValueError):self.ledger.quote('DHRUV10',('Early bird',25))
        other=Ledger(self.ledger.path)
        with other.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM promoters WHERE code IN ('DHRUVFREE','DHRUV10')").fetchone()[0],2)

if __name__=='__main__':unittest.main()
