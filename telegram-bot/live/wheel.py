"""One free campaign spin per verified Telegram account AND phone, on the live ledger."""
import base64
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

CLOSE = datetime(2027, 1, 1, tzinfo=ZoneInfo('Asia/Singapore'))
PRIZES = (('drink', 25, 0, 'Free drink'), ('off5', 20, 5, '5% off'),
          ('off10', 40, 10, '10% off'), ('off20', 10, 20, '20% off'),
          ('off50', 4, 50, '50% off'), ('free', 1, 100, 'Free ticket'))
BY_ID = {p[0]: p for p in PRIZES}
CODE = re.compile(r'DNDW-[A-F0-9]{24}\Z')


def sign(secret, message):
    return base64.urlsafe_b64encode(hmac.new(secret.encode(), message.encode(), hashlib.sha256).digest()).decode().rstrip('=')


def valid_challenge(secret, challenge, t):
    if not secret or not re.fullmatch(r'[0-9a-f]{8}[A-Za-z0-9_-]{44}', challenge or ''):
        return False
    epoch = int(challenge[:8], 16)
    return (t.timestamp() < epoch <= t.timestamp() + 3600 and
            hmac.compare_digest(challenge[30:], sign(secret, 'login:'+challenge[:30])[:22]))


def phone_key(secret, number):
    # Telegram supplies the user's own contact, including international country code.
    phone = re.sub(r'[\s()+.-]', '', str(number))
    if phone.startswith('00'): phone = phone[2:]
    if len(phone) == 8: phone = '65' + phone
    if not re.fullmatch(r'[1-9][0-9]{7,14}', phone):
        raise ValueError('Could not verify this phone number. Please use your own Telegram contact.')
    return hmac.new(secret.encode(), ('phone:'+phone).encode(), hashlib.sha256).hexdigest()


def choose_prize():
    n = secrets.randbelow(100)
    for prize, weight, _, _ in PRIZES:
        if n < weight: return prize
        n -= weight
    raise RuntimeError('Prize weights must total 100')


def result(row, t):
    state = 'redeemed' if row['used_serial'] else 'expired' if datetime.fromisoformat(row['expires_at']) <= t else 'won'
    prize = BY_ID[row['prize']]
    return dict(status=state, prize=prize[0], label=prize[3],
                code=row['code'] if state == 'won' else None,
                expires_at=row['expires_at'], server_now=t.isoformat())


class WheelMixin:
    def init_wheel(self, db):
        db.executescript('''
          CREATE TABLE IF NOT EXISTS wheel_logins(
            challenge TEXT PRIMARY KEY, user_id INTEGER NOT NULL, phone_key TEXT, expires_at TEXT NOT NULL);
          CREATE INDEX IF NOT EXISTS wheel_login_user ON wheel_logins(user_id, expires_at);
          CREATE TABLE IF NOT EXISTS wheel_spins(
            user_id INTEGER PRIMARY KEY, phone_key TEXT NOT NULL UNIQUE,
            code TEXT NOT NULL UNIQUE, prize TEXT NOT NULL,
            created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
            used_serial TEXT UNIQUE REFERENCES orders(serial));
        ''')

    def wheel_open(self, t):
        return bool(self.wheel_secret and self.event_id == 'DND27JAN' and t < CLOSE)

    def wheel_begin(self, challenge, user, t):
        if not self.wheel_open(t) or not valid_challenge(self.wheel_secret, challenge, t):
            raise ValueError('This login has expired or the campaign has closed. Open the wheel website again.')
        expires = datetime.fromtimestamp(int(challenge[:8], 16), t.tzinfo).isoformat()
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            existing = db.execute('SELECT user_id, phone_key FROM wheel_logins WHERE challenge=?', (challenge,)).fetchone()
            if existing and existing['user_id'] != user:
                raise ValueError('This login belongs to a different Telegram account. Start again on the website.')
            if existing and existing['phone_key']: return True
            db.execute('DELETE FROM wheel_logins WHERE expires_at<=?', (t.isoformat(),))
            # Only the most recently requested, unverified challenge may accept a contact.
            db.execute('DELETE FROM wheel_logins WHERE user_id=? AND phone_key IS NULL AND challenge<>?', (user, challenge))
            db.execute('INSERT OR IGNORE INTO wheel_logins VALUES(?,?,NULL,?)', (challenge, user, expires))
            return False

    def wheel_verify(self, user, contact_user, phone, t):
        if not self.wheel_open(t) or contact_user != user:
            raise ValueError('Share your own Telegram phone number using the verification button.')
        digest = phone_key(self.wheel_secret, phone)
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM wheel_logins WHERE user_id=? AND phone_key IS NULL AND expires_at>?', (user,t.isoformat())).fetchone()
            if not row: raise ValueError('No active wheel login. Open the wheel website again.')
            db.execute('UPDATE wheel_logins SET phone_key=? WHERE challenge=?', (digest,row['challenge']))
        return row['challenge']

    def wheel_state(self, challenge, t, spin=False):
        if not self.wheel_open(t): return {'status':'closed'}
        if not valid_challenge(self.wheel_secret, challenge, t): return {'status':'login_expired'}
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            login = db.execute('SELECT * FROM wheel_logins WHERE challenge=? AND expires_at>?', (challenge,t.isoformat())).fetchone()
            if not login or not login['phone_key']: return {'status':'unverified'}
            user, phone = login['user_id'],login['phone_key']
            old = db.execute('SELECT * FROM wheel_spins WHERE user_id=? OR phone_key=?', (user,phone)).fetchall()
            if old:
                if len(old) == 1 and old[0]['user_id'] == user and old[0]['phone_key'] == phone:
                    return result(old[0], t)
                return {'status':'already_entered'}
            if not spin: return {'status':'ready'}
            self.expire(db)
            occupied = db.execute("SELECT COALESCE(SUM(quantity),0) FROM orders WHERE status IN ('pending','review','paid')").fetchone()[0]
            if occupied >= self.capacity: return {'status':'sold_out'}
            prize = choose_prize()
            code = 'DNDW-' + secrets.token_hex(12).upper()
            expiry = min(t+timedelta(minutes=5), CLOSE)
            db.execute('INSERT INTO wheel_spins VALUES(?,?,?,?,?,?,NULL)', (user,phone,code,prize,t.isoformat(),expiry.isoformat()))
            self.audit(db,None,'wheel_spin',user,prize)
            return result(db.execute('SELECT * FROM wheel_spins WHERE user_id=?',(user,)).fetchone(),t)

    def _wheel_quote(self, db, user, code, offer, t):
        if not self.wheel_open(t) or offer != ('Early bird',25):
            raise ValueError('The spin campaign has ended. Use /buy for regular tickets.')
        code = str(code).strip().upper()
        row = db.execute('SELECT * FROM wheel_spins WHERE code=? AND user_id=?',(code,user)).fetchone() if CODE.fullmatch(code) else None
        if not row: raise ValueError('This wheel code is invalid or belongs to another guest.')
        if row['used_serial']: raise ValueError('This wheel code has already been used. Check /orders.')
        if datetime.fromisoformat(row['expires_at']) <= t: raise ValueError('This wheel code expired. Use /buy for regular tickets.')
        prize = BY_ID[row['prize']]
        return dict(price_cents=offer[1]*100,discount_percent=0,promotion='wheel',wheel_code=code,
                    wheel_prize=prize[0],wheel_label=prize[3],wheel_discount_percent=prize[2])

    def wheel_quote(self, user, code, offer, t):
        with self.db() as db: return self._wheel_quote(db,user,code,offer,t)

    def wheel_stats(self):
        with self.db() as db:
            return [dict(r) for r in db.execute('''SELECT prize,COUNT(*) AS spins,
              SUM(used_serial IS NOT NULL) AS redeemed, SUM(o.status='paid') AS confirmed,
              SUM(CASE WHEN o.status='paid' THEN o.total_cents ELSE 0 END) AS revenue
              FROM wheel_spins LEFT JOIN orders o ON o.serial=used_serial GROUP BY prize ORDER BY prize''')]


def total_for(quote, qty):
    price = quote['price_cents']
    return price * qty - (price * quote.get('wheel_discount_percent',0) // 100)
