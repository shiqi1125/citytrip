"""Portable report and timezone-aware calendar export."""
from datetime import datetime
from zoneinfo import ZoneInfo

def markdown(plan):
    lines = ['# CityTrip itinerary', '', f"Data mode: {plan.get('mode', 'unknown')}", f"Status: {plan['status']}", f"Estimated total: ${plan['total_cost']:.2f}", '', 'Costs and times are estimates; fixture mode is synthetic and is not travel advice.', '']
    for day in plan['days']:
        lines.extend([f"## {day['date']}", f"Walking: {day.get('walking_km', 0):.2f} km", ''])
        for stop in day['stops']:
            lines.extend([f"- {stop['start']}–{stop['end']} {stop['name']} (${stop.get('price', 0):.2f})", f"  Evidence: {stop.get('evidence_status', 'unknown')} | {stop.get('source_url', '')}"])
    lines += ['', '## Validation notes'] + ['- '+str(x) for x in plan.get('issues', [])]
    return '\n'.join(lines)

def _escape(value):
    return str(value).replace('\\', '\\\\').replace('\n', '\\n').replace(';', '\\;').replace(',', '\\,').replace('\r', '')

def calendar(plan):
    lines = ['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//CityTrip//EN','CALSCALE:GREGORIAN']
    for day in plan['days']:
        for stop in day['stops']:
            def utc(t):
                return datetime.fromisoformat(day['date']+'T'+t).replace(tzinfo=ZoneInfo('America/Los_Angeles')).astimezone(ZoneInfo('UTC')).strftime('%Y%m%dT%H%M%SZ')
            uid = f"{plan.get('id', 'preview')}-{day['date']}-{stop['venue_id']}@citytrip.local"
            lines.extend(['BEGIN:VEVENT', 'UID:'+uid, 'DTSTAMP:'+datetime.now(ZoneInfo('UTC')).strftime('%Y%m%dT%H%M%SZ'), 'DTSTART:'+utc(stop['start']), 'DTEND:'+utc(stop['end']), 'SUMMARY:'+_escape(stop['name']), 'DESCRIPTION:'+_escape(f"Mode: {plan.get('mode')}. Estimated itinerary. Source: {stop.get('source_url', '')}"), 'END:VEVENT'])
    lines.append('END:VCALENDAR')
    # RFC 5545 folding counts UTF-8 octets, not Unicode characters.
    folded = []
    for line in lines:
        part = ''
        for char in line:
            if len((part+char).encode()) > 74:
                folded.append(part)
                part = ' '
            part += char
        folded.append(part)
    return '\r\n'.join(folded)+'\r\n'
