"""Evidence checks: reject contradictions between quoted text and extracted values."""
import re
from datetime import date
from .tools import IntegrationError


def _price(quote):
    q = quote.lower()
    if re.search(r'\b(?:variable|dynamic|starting at|from \$|as low as|members? only|children only)\b',q):
        return None
    adults = re.findall(r'\badults?(?: admission| tickets?| aged? \d+\+?)?\s*(?:is|are|costs?|:|-)?\s*\$(\d+(?:\.\d{1,2})?)',q)
    if len(set(adults)) == 1:
        return float(adults[0])
    free = (r'\b(?:admission (?:is )?free|free (?:general |adult )?admission|always free|free and open to the public|'
            r'no (?:admission|entrance|entry) (?:fee|charge)s?|free of charge|free entry|admission: free)\b')
    if re.search(free,q) and not re.search(r'\b(?:children|members|under \d|first thursday|residents)\b',q):
        return 0.0
    # Discounts ("$5 off", "$2 discount") are not admission prices.
    amounts = set(float(x) for x in re.findall(r'\$(\d+(?:\.\d{1,2})?)(?!\d|\.\d)(?!\s*(?:off|discount|savings?)\b)',q))
    if len(amounts) == 1 and re.search(r'\b(?:adult|general admission)\b',q):
        return amounts.pop()
    # A single quoted range for adult/general admission (dynamic pricing): use the highest price,
    # the conservative value for a budget check.
    ranges = re.findall(r'\$(\d+(?:\.\d{1,2})?)\s*(?:-|to)\s*\$(\d+(?:\.\d{1,2})?)',q.replace('–','-').replace('—','-'))
    if len(ranges) == 1 and len(amounts) == 2 and re.search(r'\b(?:adults?|general admission)\b',q):
        return max(amounts)
    return None


def _time(s):
    m = re.fullmatch(r'(\d{1,2})(?::(\d{2}))?\s*(am|pm)?',s.strip().lower())
    if not m: return None
    h,minute,ap = int(m[1]),int(m[2] or 0),m[3]
    if ap:
        if not 1 <= h <= 12: return None
        h = h % 12 + (12 if ap == 'pm' else 0)
    if h > 23 or minute > 59: return None
    return f'{h:02d}:{minute:02d}'


def _hours(quote, day):
    q = quote.lower().replace('–','-').replace('—','-').replace('a.m.','am').replace('p.m.','pm')
    # Do not infer a holiday schedule or expand several differing intervals.
    if re.search(r'\b(?:holiday|except|special hours|seasonal)\b',q): return None
    dates = re.findall(r'\d{4}-\d{2}-\d{2}',q)
    weekday = date.fromisoformat(day).strftime('%A').lower()
    weekdays = ['monday','tuesday','wednesday','thursday','friday','saturday','sunday']
    valid = not dates or day in dates
    mentioned = {d for d in weekdays if d in q}
    for m in re.finditer(r'('+'|'.join(weekdays)+r')\s*(?:-|through|to)\s*('+'|'.join(weekdays)+r')',q):
        a,b = weekdays.index(m[1]),weekdays.index(m[2]);mentioned.update(weekdays[i%7] for i in range(a,a+(b-a)%7+1))
    if mentioned and weekday not in mentioned: valid = False
    if not valid: return None
    pattern = r'(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)\s*(?:-|to|until)\s*(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)'
    pairs = {(_time(a),_time(b)) for a,b in re.findall(pattern,q) if ':' in a or re.search(r'am|pm',a)}
    pairs = {p for p in pairs if None not in p}
    return next(iter(pairs)) if len(pairs)==1 else None


def check_values(price, hours, evidence):
    """Return "verified" when the rules confirm every value, "unverified" when the quotes are real but
    too irregular to parse; raise only when a parsed quote contradicts a submitted value."""
    status = 'verified'
    prices = {_price(e['quote']) for e in evidence if e['field']=='price'} - {None}
    if prices and price not in prices:
        raise IntegrationError('Admission value contradicts the quoted adult/general price. '
                               'Quote one adult/general price, a single range (then submit its highest price), '
                               'or a sentence saying admission is free.')
    if prices != {price}:
        status = 'unverified'
    quotes = [e['quote'] for e in evidence if e['field']=='hours']
    for day, interval in hours.items():
        pairs = {_hours(q,day) for q in quotes} - {None}
        if pairs and (interval['open'],interval['close']) not in pairs:
            raise IntegrationError('Opening interval contradicts the quoted hours for this date. Use the quoted times.')
        if pairs != {(interval['open'],interval['close'])}:
            status = 'unverified'
    return status
