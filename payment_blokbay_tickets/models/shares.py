# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0).
"""Shares and order plans (no Odoo import: tested on its own and compared with the Blokbay ticket plugins for WordPress and PrestaShop).

Same planner and rounding as those plugins: each line is split by the shares of its event with the largest remainder method, every
wallet receives its gross part minus the same 1% (the Blokbay fee is shared in proportion) and the wallet with the largest part is
the principal, who receives the rest, so rounding never makes a part negative. Amounts are integers in minor units.
"""
import re

try:
    from . import wallet as W
except ImportError:  # loaded on its own by the tests
    import wallet as W

MAX_RECIPIENTS = 7      # the main wallet plus 6 partners: limit of the public split contract
MAX_PARTNERS = 6
FEE_BPS = 101           # 101 / 10101 of the price paid = 1.00%
MAIN = 'main'           # placeholder for the main wallet while it is not set (never sent to the API)
MIN_PART = {'USD': 100, 'EUR': 100, 'GBP': 100, 'CHF': 100, 'JPY': 200, 'CAD': 200, 'AUD': 200, 'SGD': 200, 'HKD': 1000, 'AED': 400}
MIN_TOTAL = {'USD': 1000, 'EUR': 1000, 'GBP': 1000, 'CHF': 1000, 'JPY': 1700, 'CAD': 1500, 'AUD': 1700, 'SGD': 1500, 'HKD': 8000, 'AED': 3700}


def bps(value):
    """ "30", "12.5", "7,25" -> 3000, 1250, 725; 0 when not valid (more than 0, at most 100, at most 2 decimals). """
    s = str(value).replace(',', '.').strip() if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ''
    m = re.match(r'^(\d{1,3})(?:\.(\d{1,2}))?$', s)
    if not m:
        return 0
    out = int(m.group(1)) * 100 + int((m.group(2) or '').ljust(2, '0'))
    return out if 0 < out <= 10000 else 0


def pct(value):
    s = '%.2f' % (int(value) / 100)
    return s.rstrip('0').rstrip('.')


def clean_name(value):
    s = value if isinstance(value, str) else ''
    s = re.sub(r'<[^>]*>', '', s)
    s = re.sub(r'[\x00-\x1F\x7F<>]', '', s).strip()
    return s[:80]


def normalize(raw):
    """ Checks the shares typed for an event: {'organizer_name', 'organizer_wallet', 'partners': [{name, wallet, share}]}.
    Returns {'config': dict or None, 'errors': [{'row', 'code'}]}; row 0 = organizer. """
    errors = []
    org_raw = str(raw.get('organizer_wallet') or '').strip()
    org = W.normalize(org_raw) if org_raw else ''
    partners, seen, total = [], set(), 0
    if org_raw and not org:
        errors.append({'row': 0, 'code': 'wallet_' + W.problem(org_raw)})
    if org:
        seen.add(org.lower())
    for i, p in enumerate(list(raw.get('partners') or [])):
        row = i + 1
        name = clean_name(p.get('name', ''))
        wraw = str(p.get('wallet') or '').strip()
        share = str(p.get('share') if p.get('share') is not None else '').strip()
        if not name and not wraw and not share:
            continue
        if len(partners) >= MAX_PARTNERS:
            errors.append({'row': row, 'code': 'too_many'})
            break
        w = W.normalize(wraw)
        if not w:
            errors.append({'row': row, 'code': 'wallet_' + W.problem(wraw)})
            continue
        if w.lower() in seen:
            errors.append({'row': row, 'code': 'duplicate'})
            continue
        b = bps(share)
        if not b or b >= 10000:
            errors.append({'row': row, 'code': 'share'})
            continue
        seen.add(w.lower())
        total += b
        partners.append({'name': name, 'wallet': w, 'bps': b})
    if total > 10000:
        errors.append({'row': 0, 'code': 'sum'})
    if errors:
        return {'config': None, 'errors': errors}
    return {'config': {'organizer_name': clean_name(raw.get('organizer_name', '')), 'organizer_wallet': org, 'partners': partners}, 'errors': []}


def has_partners(config):
    return isinstance(config, dict) and bool(config.get('partners'))


def event_recipients(config, main_wallet, main_name=''):
    out, total = [], 0
    org = str(config.get('organizer_wallet') or '')
    name = config.get('organizer_name') or main_name or ''
    for p in config.get('partners') or []:
        total += int(p['bps'])
        out.append({'wallet': p['wallet'], 'name': p['name'], 'bps': int(p['bps']), 'organizer': False})
    if total < 10000:
        out.insert(0, {'wallet': org or main_wallet, 'name': name, 'bps': 10000 - total, 'organizer': True})
    return out


def allocate(amount, shares):
    """ Largest remainder method: the parts add up exactly to the amount. """
    amount = int(amount)
    parts, rem, given = [], [], 0
    for b in shares:
        exact = amount * int(b)
        part = exact // 10000
        parts.append(part)
        rem.append(exact - part * 10000)
        given += part
    left = amount - given
    for i in sorted(range(len(rem)), key=lambda k: -rem[k]):
        if left <= 0:
            break
        parts[i] += 1
        left -= 1
    return parts


def fee(total):
    return int(total) * FEE_BPS // (10000 + FEE_BPS)


def same(a, b):
    return bool(a) and str(a).lower() == str(b or '').lower()


def plan(data):
    """ Plan of an order.

    data: total (minor units), currency, main_wallet (EIP-55 or ''), main_name, lines: [{event, event_name, ticket, qty, gross,
    config}]. Everything that is not in a line (shipping, fees) goes to the main wallet.
    Returns {'mode': 'single'|'split'|'manual', 'error', 'recipients', 'fee', 'events'}.
    """
    total = int(data['total'])
    currency = str(data.get('currency') or '').upper()
    main = data.get('main_wallet') or ''
    mname = data.get('main_name') or ''
    gross, events = {}, {}
    anyp, ssum = False, 0

    def add(w, name, amount):
        k = w.lower()
        if k not in gross:
            gross[k] = {'wallet': w, 'name': name, 'gross': 0}
        elif not gross[k]['name'] and name:
            gross[k]['name'] = name
        gross[k]['gross'] += amount

    for line in data.get('lines') or []:
        amount = max(0, int(line['gross']))
        ssum += amount
        cfg = line.get('config') if isinstance(line.get('config'), dict) else {}
        key = str(line['event'])
        ev = events.setdefault(key, {'name': str(line.get('event_name') or ''), 'qty': 0, 'gross': 0, 'ticket': False, 'parts': {}, 'names': {}, 'wallets': {}})
        ev['ticket'] = ev['ticket'] or bool(line.get('ticket'))
        ev['qty'] += max(0, int(line.get('qty') or 0))
        ev['gross'] += amount
        recipients = event_recipients(cfg, main or MAIN, mname)
        if has_partners(cfg) or (cfg.get('organizer_wallet') and not same(cfg['organizer_wallet'], main)):
            anyp = True
        for i, part in enumerate(allocate(amount, [r['bps'] for r in recipients])):
            r = recipients[i]
            add(r['wallet'], r['name'], part)
            wk = r['wallet'].lower()
            ev['parts'][wk] = ev['parts'].get(wk, 0) + part
            ev['names'][wk] = r['name']
            ev['wallets'][wk] = r['wallet']
    if not anyp:
        return {'mode': 'single', 'error': '', 'recipients': [], 'fee': fee(total), 'events': _net_events(events, total)}
    extra = total - ssum  # shipping, fees and rounding of the shop: main wallet
    if extra != 0:
        add(main or MAIN, mname, extra)
    if not main and MAIN in gross and gross[MAIN]['gross'] != 0:
        return _manual('main_wallet', gross, events, total)
    for k in list(gross):
        if gross[k]['gross'] < 0:
            return _manual('total', gross, events, total)
        if gross[k]['gross'] == 0:
            del gross[k]
    if len(gross) < 2:
        only = next(iter(gross.values()), None)
        if only and same(only['wallet'], main):
            return {'mode': 'single', 'error': '', 'recipients': [], 'fee': fee(total), 'events': _net_events(events, total)}
        return _manual('one_wallet', gross, events, total)
    if len(gross) > MAX_RECIPIENTS:
        return _manual('too_many', gross, events, total)
    if total < MIN_TOTAL.get(currency, 1000):
        return _manual('amount', gross, events, total)
    recipients = _net(gross, total, main)
    minimum = MIN_PART.get(currency, 100)
    if any(r['net'] < minimum for r in recipients):
        return _manual('min', gross, events, total)
    return {'mode': 'split', 'error': '', 'recipients': recipients, 'fee': fee(total), 'events': _net_events(events, total)}


def _net(gross, total, main):
    net = total - fee(total)
    pkey, pbest = None, -1
    for k, g in gross.items():
        if g['gross'] > pbest or (g['gross'] == pbest and same(g['wallet'], main)):
            pkey, pbest = k, g['gross']
    out, given = [], 0
    for k, g in gross.items():
        if k == pkey:
            continue
        part = g['gross'] * net // total if total > 0 else 0
        given += part
        out.append({'wallet': g['wallet'], 'name': g['name'], 'rest': False, 'gross': g['gross'], 'net': part})
    p = gross[pkey]
    out.insert(0, {'wallet': p['wallet'], 'name': p['name'], 'rest': True, 'gross': p['gross'], 'net': net - given})
    return out


def _manual(error, gross, events, total):
    f = fee(total)
    out = [{'wallet': g['wallet'], 'name': g['name'], 'rest': False, 'gross': g['gross'], 'net': g['gross'] * (total - f) // total if total > 0 else 0}
           for g in gross.values() if g['gross'] > 0]
    return {'mode': 'manual', 'error': error, 'recipients': out, 'fee': f, 'events': _net_events(events, total)}


def _net_events(events, total):
    ratio = total - fee(total)
    out = {}
    for k, e in events.items():
        parts = [{'wallet': e['wallets'].get(wk, wk), 'name': e['names'].get(wk, ''), 'gross': g, 'net': g * ratio // total if total > 0 else 0}
                 for wk, g in e['parts'].items()]
        out[k] = {'name': e['name'], 'qty': e['qty'], 'gross': e['gross'], 'ticket': e['ticket'], 'parts': parts}
    return out


def minor_str(minor, decimals):
    minor = int(minor)
    if not decimals:
        return str(minor)
    neg = minor < 0
    s = str(abs(minor)).rjust(decimals + 1, '0')
    return ('-' if neg else '') + s[:-decimals] + '.' + s[-decimals:]


def to_minor(value, decimals):
    return int(round(float(value) * 10 ** int(decimals)))


def api_split(p, decimals):
    """ Recipients of a split plan in the format of the "split" field of the Blokbay API. """
    out = []
    for r in p['recipients']:
        row = {'wallet': r['wallet']}
        if r['name']:
            row['name'] = r['name']
        if r['rest']:
            row['rest'] = True
        else:
            row['role'] = 'other'
            row['amount'] = minor_str(r['net'], decimals)
        out.append(row)
    return out


def payment_recipients(raw):
    """ Recipients of a Blokbay payment (field "split"): lowercase wallet -> amount ('' for the rest); None if not a split payment. """
    if not isinstance(raw, dict) or raw.get('kind') != 'split' or not isinstance(raw.get('split'), list):
        return None
    out = {}
    for r in raw['split']:
        w = W.normalize(r.get('wallet', '')) if isinstance(r, dict) else ''
        if not w:
            return None
        amount = r.get('amount')
        out[w.lower()] = '' if r.get('rest') else (str(amount) if isinstance(amount, (str, int, float)) and not isinstance(amount, bool) else 'x')
    return out


def sent_recipients(split):
    return {r['wallet'].lower(): '' if r.get('rest') else str(r['amount']) for r in split}
