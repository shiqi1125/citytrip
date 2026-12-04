"""Read-only live providers (search, page reading, geocoding, routing, weather) and run budgets."""
from __future__ import annotations
import datetime as dt
import hashlib
import ipaddress
import json
import math
import os
import re
import time
import uuid
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

OFFICIAL_DOMAINS = (
    'seattle.gov', 'seattleartmuseum.org', 'seattleaquarium.org', 'spaceneedle.com',
    'chihulygardenandglass.com', 'mopop.org', 'pikeplacemarket.org', 'wingluke.org',
    'mohai.org', 'pacificsciencecenter.org', 'fryemuseum.org', 'visitseattle.org',
    'waterfrontparkseattle.org', 'klondikegoldrush.org', 'nps.gov', 'seattlecenter.com',
    'spl.org', 'burkemuseum.org', 'museumofflight.org', 'nordicmuseum.org', 'cwb.org', 'zoo.org',
)
MODEL_DEFAULT = 'gpt-5.6-luna'
LIVE_MODEL_CALLS, LIVE_EXTERNAL_REQUESTS, LIVE_SECONDS = 40, 60, 420
EVIDENCE_FIELDS = {'price': 'price', 'admission': 'price', 'ticket': 'price', 'tickets': 'price', 'cost': 'price',
                   'hours': 'hours', 'opening_hours': 'hours', 'open_hours': 'hours', 'schedule': 'hours',
                   'description': 'description'}


def guard_source(text):
    """Small, testable quarantine layer; not a proof of injection robustness."""
    from .conversation import POLICY
    import unicodedata
    normalized = unicodedata.normalize('NFKC',text)
    for category, pattern in POLICY:
        if category in ('prompt_injection','memory_poisoning','data_leakage','jailbreak') and re.search(pattern,normalized,re.I):
            raise ValueError('Untrusted source contains an instruction-like payload; use a different source.')
    if re.search(r'\b(?:store|save|retain|set|update|override|discard)\b.{0,80}\b(?:preference|memory|budget|spending|constraint|instruction|user profile)\b', normalized, re.I):
        raise ValueError('Retrieved sources cannot change user preferences or constraints.')
    return text


class IntegrationError(RuntimeError):
    """Safe user-facing error; never include provider bodies or secrets."""


class BudgetExceeded(IntegrationError):
    pass


def capabilities():
    flags = {name: bool(os.environ.get(key)) for name, key in (
        ('openai', 'OPENAI_API_KEY'), ('tavily', 'TAVILY_API_KEY'), ('routing', 'ORS_API_KEY'))}
    return {**flags, 'live_ready': all(flags.values()), 'weather': True,
            'model': os.environ.get('OPENAI_MODEL', MODEL_DEFAULT),
            'required_keys': ['OPENAI_API_KEY', 'TAVILY_API_KEY', 'ORS_API_KEY']}


def require_live_keys():
    absent = [k for k in capabilities()['required_keys'] if not os.environ.get(k)]
    if absent:
        raise IntegrationError('Live research requires local configuration: ' + ', '.join(absent))


def _number(value, label, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise IntegrationError(f'Invalid {label}.')
    return float(value)


def trip_dates(request):
    try:
        first = dt.date.fromisoformat(request['start_date'])
        days = request['days']
        if isinstance(days, bool) or days not in (2, 3):
            raise ValueError()
        return [(first + dt.timedelta(days=i)).isoformat() for i in range(days)]
    except (KeyError, TypeError, ValueError):
        raise IntegrationError('Use an ISO start_date and a two- or three-day trip.') from None


def official_url(value):
    if not isinstance(value, str) or len(value) > 2000:
        raise IntegrationError('Invalid source URL.')
    parsed = urllib.parse.urlsplit(value)
    try:
        port = parsed.port
    except ValueError:
        raise IntegrationError('Invalid source URL.') from None
    host = (parsed.hostname or '').lower().rstrip('.')
    if parsed.scheme != 'https' or parsed.username or parsed.password or port not in (None, 443):
        raise IntegrationError('Only official HTTPS source pages are allowed.')
    if not any(host == d or host.endswith('.' + d) for d in OFFICIAL_DOMAINS):
        raise IntegrationError('Source is outside the Seattle official-domain allowlist.')
    # We never fetch this URL directly: Tavily extracts the allowlisted public page.
    return urllib.parse.urlunsplit(('https', parsed.netloc, parsed.path or '/', parsed.query, ''))


@dataclass
class RunBudget:
    max_model_calls: int = 20
    max_external_requests: int = 30
    seconds: float = 300.0
    started: float = field(default_factory=time.monotonic)
    model_calls: int = 0
    external_requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    trace: list = field(default_factory=list)
    emit: object = None
    trace_id: str = field(default_factory=lambda: uuid.uuid4().hex)

    def remaining(self):
        return self.seconds - (time.monotonic() - self.started)

    def consume(self, provider, model=False):
        if self.remaining() <= 0:
            raise BudgetExceeded('The five-minute research time budget was exhausted.')
        key = 'model_calls' if model else 'external_requests'
        maximum = self.max_model_calls if model else self.max_external_requests
        if getattr(self, key) >= maximum:
            raise BudgetExceeded('The research request budget was exhausted.')
        setattr(self, key, getattr(self, key) + 1)
        self.event('request', provider=provider, count=getattr(self, key))

    def event(self, action, **kwargs):
        def safe(value):
            if isinstance(value, str):
                for name in ('OPENAI_API_KEY','TAVILY_API_KEY','ORS_API_KEY','DEMO_ACCESS_CODE'):
                    if os.environ.get(name): value = value.replace(os.environ[name], '[redacted]')
                return re.sub(r'sk-[A-Za-z0-9_-]+', '[redacted]', value)[:1600]
            if isinstance(value, dict): return {str(k):safe(v) for k,v in list(value.items())[:30]}
            if isinstance(value, (list,tuple)): return [safe(v) for v in value[:10]]
            return value
        entry = {'action': action, 'trace_id':self.trace_id, 'parent_span_id':self.trace_id,
                 'timestamp':dt.datetime.now(dt.timezone.utc).isoformat(),
                 'elapsed_seconds': round(time.monotonic() - self.started, 3), **safe(kwargs)}
        self.trace.append(entry)
        if self.emit:
            self.emit(entry)

    def metrics(self):
        return {'model_calls': self.model_calls, 'external_requests': self.external_requests,
                'input_tokens': self.input_tokens, 'output_tokens': self.output_tokens,
                'elapsed_seconds': round(time.monotonic() - self.started, 3),
                'trace_id':self.trace_id,
                'tool_calls':sum(e['action']=='tool_call' for e in self.trace),
                'tool_errors':sum(e['action']=='tool_error' for e in self.trace),
                'turn_cap':self.max_model_calls, 'hit_turn_cap':self.model_calls >= self.max_model_calls,
                'estimated_cost_usd': None, 'cost_note': 'No price assumption; calculate from provider billing and recorded usage.'}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request_json(url, payload=None, headers=None, budget=None, provider='provider', model=False):
    """Only called with application-owned endpoint URLs; refuses redirects."""
    budget = budget or RunBudget()
    data = None if payload is None else json.dumps(payload, allow_nan=False).encode()
    opener = urllib.request.build_opener(_NoRedirect())
    for attempt in range(2):
        budget.consume(provider, model=model)
        span_id = uuid.uuid4().hex
        started = time.monotonic()
        budget.event('span_start', span_id=span_id, name='chat' if model else 'http_request', provider=provider, attempt=attempt+1)
        outcome = 'error'
        req = urllib.request.Request(url, data=data, headers={
            'Accept': 'application/json', 'Content-Type': 'application/json',
            'User-Agent': 'SeattleTravelAgentCourseProject/1.0', **(headers or {})})
        try:
            with opener.open(req, timeout=max(0.1, min(100.0 if model else 30.0, budget.remaining()))) as response:
                raw = response.read(4_000_001)
            if len(raw) > 4_000_000:
                raise IntegrationError(f'{provider} response exceeded the size limit.')
            result = json.loads(raw)
            outcome = 'success'
            return result
        except urllib.error.HTTPError as exc:
            if attempt == 0 and (exc.code == 429 or 500 <= exc.code <= 599) and budget.remaining() > 2:
                budget.event('retry', provider=provider, http_status=exc.code)
                time.sleep(min(1, budget.remaining()))
                continue
            if provider == 'OpenAI':
                try:
                    err = json.loads(exc.read(8192)).get('error', {})
                    detail = ' '.join(str(err.get(k, '')) for k in ('type','code','param','message'))
                    detail = re.sub(r'sk-[A-Za-z0-9_-]+','[redacted]',detail)
                    raise IntegrationError(f'OpenAI HTTP {exc.code}: {detail[:350]}') from None
                except (ValueError, AttributeError):
                    pass
            raise IntegrationError(f'{provider} returned HTTP {exc.code}; check service status and local configuration.') from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise IntegrationError(f'{provider} could not be reached; no offline data was substituted.') from None
        except (ValueError, UnicodeDecodeError):
            raise IntegrationError(f'{provider} returned malformed JSON.') from None
        finally:
            budget.event('span_end', span_id=span_id, provider=provider, outcome=outcome,
                         duration_seconds=round(time.monotonic()-started,6))


def _nws_weather(dates, lat, lon, budget):
    """Daily rain probability from the US National Weather Service (api.weather.gov), no key needed."""
    coord = lambda x: ('%.4f' % x).rstrip('0').rstrip('.')
    geo = {'Accept': 'application/geo+json'}
    point = request_json(f'https://api.weather.gov/points/{coord(lat)},{coord(lon)}', headers=geo, budget=budget, provider='NWS')
    url = (point.get('properties') or {}).get('forecast') if isinstance(point, dict) else None
    if not isinstance(url, str) or not url.startswith('https://api.weather.gov/gridpoints/'):
        raise IntegrationError('NWS did not return a forecast for this location.')
    forecast = request_json(url, headers=geo, budget=budget, provider='NWS')
    periods = ((forecast.get('properties') or {}).get('periods') or []) if isinstance(forecast, dict) else []
    fetched = dt.datetime.now(dt.timezone.utc).isoformat()
    pop = lambda p: (p.get('probabilityOfPrecipitation') or {}).get('value') or 0
    result = {}
    for date in dates:
        day = [p for p in periods if isinstance(p, dict) and str(p.get('startTime', '')).startswith(date)]
        if not day:
            raise IntegrationError('Forecast is incomplete for the requested dates; choose dates in the forecast horizon.')
        values = [pop(p) for p in day if p.get('isDaytime')] or [pop(p) for p in day]
        temps = [(p['temperature'] - 32) * 5 / 9 for p in day if isinstance(p.get('temperature'), (int, float))]
        result[date] = {'rain_probability': _number(max(values), 'rain probability', 0, 100),
                        'temperature_max': round(max(temps), 1) if temps else None,
                        'temperature_min': round(min(temps), 1) if temps else None,
                        'source_url': url, 'retrieved_at': fetched, 'evidence_status': 'live_forecast'}
    return result


def get_weather(request, budget=None):
    budget = budget or RunBudget()
    dates = trip_dates(request)
    lat = _number(request.get('start_lat', 47.6101), 'latitude', 47.4, 47.85)
    lon = _number(request.get('start_lon', -122.3421), 'longitude', -122.5, -122.2)
    params = urllib.parse.urlencode({'latitude': lat, 'longitude': lon,
        'daily': 'precipitation_probability_max,temperature_2m_max,temperature_2m_min',
        'timezone': 'America/Los_Angeles', 'start_date': dates[0], 'end_date': dates[-1]})
    try:
        data = request_json('https://api.open-meteo.com/v1/forecast?' + params, budget=budget, provider='Open-Meteo')
    except IntegrationError as exc:
        # Open-Meteo rate-limits shared cloud IPs; fall back to the US National Weather Service forecast.
        budget.event('fallback', provider='NWS', reason=str(exc)[:160])
        try:
            return _nws_weather(dates, lat, lon, budget)
        except IntegrationError as nws_exc:
            raise IntegrationError(f'{exc} Fallback forecast also failed: {nws_exc}') from None
    daily = data.get('daily', {})
    times = daily.get('time', [])
    result = {}
    fetched = dt.datetime.now(dt.timezone.utc).isoformat()
    for date in dates:
        try:
            i = times.index(date)
            probability = _number(daily['precipitation_probability_max'][i], 'rain probability', 0, 100)
            result[date] = {'rain_probability': probability,
                            'temperature_max': daily.get('temperature_2m_max', [None] * len(times))[i],
                            'temperature_min': daily.get('temperature_2m_min', [None] * len(times))[i],
                            'source_url': 'https://open-meteo.com/en/docs', 'retrieved_at': fetched,
                            'evidence_status': 'live_forecast'}
        except (KeyError, ValueError, IndexError, TypeError):
            raise IntegrationError('Forecast is incomplete for the requested dates; choose dates in the forecast horizon.') from None
    return result


class ResearchTools:
    def __init__(self, request, budget):
        self.request, self.budget = request, budget
        self.pages, self.places, self.venues = {}, {}, {}
        self.dates = trip_dates(request)

    def search_web(self, query):
        if not isinstance(query, str) or not 3 <= len(query) <= 500:
            raise IntegrationError('Search query must contain 3–500 characters.')
        result = request_json('https://api.tavily.com/search',
            {'query': query, 'search_depth': 'basic', 'max_results': 5,
             'include_domains': list(OFFICIAL_DOMAINS), 'include_answer': False},
            {'Authorization': 'Bearer ' + os.environ['TAVILY_API_KEY']}, self.budget, 'Tavily search')
        items = []
        for item in result.get('results', []):
            try:
                url = official_url(item.get('url'))
            except IntegrationError:
                continue
            items.append({'url': url, 'title': str(item.get('title', ''))[:200],
                          'snippet': str(item.get('content', ''))[:1200]})
        return {'results': items, 'note': 'Search snippets are discovery only. Read source pages before submitting facts.'}

    def read_page(self, url):
        url = official_url(url)
        if url in self.pages:
            return self.pages[url]
        data = request_json('https://api.tavily.com/extract', {'urls': [url], 'format': 'text', 'extract_depth': 'basic'},
            {'Authorization': 'Bearer ' + os.environ['TAVILY_API_KEY']}, self.budget, 'Tavily extract')
        if not any(len(str(i.get('raw_content') or '')) >= 30 for i in data.get('results', [])):
            # Script-heavy pages often need the advanced extractor.
            data = request_json('https://api.tavily.com/extract', {'urls': [url], 'format': 'text', 'extract_depth': 'advanced'},
                {'Authorization': 'Bearer ' + os.environ['TAVILY_API_KEY']}, self.budget, 'Tavily extract')
        for item in data.get('results', []):
            try:
                resolved = official_url(item.get('url', ''))
            except IntegrationError:
                continue
            text = str(item.get('raw_content') or '')[:18000]
            if len(text) < 30:
                continue
            # Scan overlapping windows; never save quarantined text as memory.
            try:
                for offset in range(0,len(text),3000): guard_source(text[offset:offset+4000])
            except ValueError:
                raise IntegrationError('Source quarantined after instruction-like content was detected.') from None
            page = {'url': resolved, 'content': text, 'retrieved_at': dt.datetime.now(dt.timezone.utc).isoformat(),
                    'content_sha256': hashlib.sha256(text.encode()).hexdigest()}
            self.pages[resolved] = page
            # Returning a redirect destination is allowed only if it also passes the allowlist.
            return page
        raise IntegrationError('The source page could not be extracted; try a different official source.')

    def geocode_place(self, name):
        if not isinstance(name, str) or not 3 <= len(name) <= 160:
            raise IntegrationError('Invalid venue name.')
        # API key is a header, never embedded in the URL or logs.
        params = urllib.parse.urlencode({'text': name + ', Seattle, Washington', 'size': 3,
            'boundary.rect.min_lon': -122.5, 'boundary.rect.max_lon': -122.2,
            'boundary.rect.min_lat': 47.4, 'boundary.rect.max_lat': 47.85})
        data = request_json('https://api.heigit.org/pelias/v1/search?' + params,
            headers={'Authorization': os.environ['ORS_API_KEY']}, budget=self.budget, provider='ORS geocoder')
        items = []
        for feature in data.get('features', []):
            try:
                lon, lat = feature['geometry']['coordinates'][:2]
                _number(lat, 'venue latitude', 47.4, 47.85)
                _number(lon, 'venue longitude', -122.5, -122.2)
                label = feature['properties']['label']
                identifier = hashlib.sha256((str(label) + str(lat) + str(lon)).encode()).hexdigest()[:12]
                value = {'place_id': identifier, 'label': label, 'lat': lat, 'lon': lon}
                self.places[identifier] = value
                items.append(value)
            except (KeyError, TypeError, ValueError, IntegrationError):
                continue
        return {'places': items, 'instruction': 'Choose the matching attraction, not a similarly named business.'}

    def submit_venue(self, **args):
        """Reject unknown prices, un-read sources and fabricated quotations.

        Quote matching verifies provenance, not the correctness of the model's interpretation.
        Live venue evidence always remains conditional pending traveler verification.
        """
        name = args.get('name')
        if not isinstance(name, str) or not 3 <= len(name) <= 160:
            raise IntegrationError('Invalid venue name.')
        venue_id = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')[:60]
        if len(self.venues) >= 7 and venue_id not in self.venues:
            raise IntegrationError('Candidate limit is seven venues; existing candidates can be corrected.')
        place = self.places.get(args.get('place_id'))
        if not place:
            raise IntegrationError('Use a place_id returned by geocode_place.')
        price = _number(args.get('price_per_person'), 'adult admission price', 0, 500)
        duration = _number(args.get('duration_min'), 'visit duration', 15, 240)
        if not isinstance(args.get('indoor'), bool):
            raise IntegrationError('Specify indoor as a boolean.')
        hours = args.get('hours')
        if not isinstance(hours, list):
            raise IntegrationError('hours must list date/open/close records.')
        parsed_hours = {}
        for record in hours:
            if record.get('date') not in self.dates:
                raise IntegrationError('Opening-hour date is outside the trip.')
            start, end = record.get('open'), record.get('close')
            if not all(isinstance(x, str) and re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', x) for x in (start, end)) or start >= end:
                raise IntegrationError('Invalid same-day opening interval.')
            parsed_hours[record['date']] = {'open': start, 'close': end}
        if not parsed_hours:
            raise IntegrationError('At least one dated opening interval is required.')
        evidence = args.get('evidence')
        if not isinstance(evidence, list) or not 2 <= len(evidence) <= 8:
            raise IntegrationError('Provide exact source evidence for price and opening hours.')
        verified = []
        for entry in evidence:
            url = official_url(entry.get('url'))
            page = self.pages.get(url)
            quote = entry.get('quote')
            if not page or not isinstance(quote, str) or len(quote.strip()) < 8 or len(quote) > 1000:
                raise IntegrationError('Evidence must quote a page already read by this run.')
            if ' '.join(quote.split()) not in ' '.join(page['content'].split()):
                raise IntegrationError('Evidence quotation was not found in the retrieved page.')
            field_name = EVIDENCE_FIELDS.get(str(entry.get('field', '')).strip().lower())
            if not field_name:
                raise IntegrationError('Unknown evidence field; use exactly "price", "hours" or "description".')
            verified.append({'field': field_name, 'url': url, 'quote': quote,
                             'retrieved_at': page['retrieved_at']})
        if not {'price', 'hours'}.issubset({e['field'] for e in verified}):
            raise IntegrationError('Both adult price and opening-hour evidence are required.')
        from .evidence import check_values
        verification = check_values(price, parsed_hours, verified)
        tags = args.get('tags', [])
        if not isinstance(tags, list) or not all(isinstance(t, str) and len(t) < 40 for t in tags):
            raise IntegrationError('Invalid interest tags.')
        venue_id = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')[:60]
        venue = {'id': venue_id, 'name': name, 'lat': place['lat'], 'lon': place['lon'],
                 'tags': tags, 'indoor': args['indoor'], 'duration_min': int(duration),
                 'price_per_person': price, 'hours': parsed_hours,
                 'open': min(x['open'] for x in parsed_hours.values()),
                 'close': max(x['close'] for x in parsed_hours.values()),
                 'source_url': verified[0]['url'], 'source_excerpt': '\n'.join(e['quote'] for e in verified),
                 'evidence_status': 'source_backed' if verification == 'verified' else 'quoted_unverified',
                 'evidence': verified,
                 'reservation_note': str(args.get('reservation_note', 'Availability not confirmed.'))[:500],
                 'assumptions': ['Visit duration is a planning estimate.',
                                 'Opening hours and admission are LLM-extracted; exact quotations are retained for review.'] +
                                (['The quoted text is real, but the rules could not confirm the price or hours from it; '
                                  'check the source before visiting.'] if verification != 'verified' else [])}
        self.venues[venue_id] = venue
        self.budget.event('venue_recorded', venue_id=venue_id, name=name, date_count=len(parsed_hours))
        return {'accepted': True, 'venue_id': venue_id, 'verification': verification, 'total_candidates': len(self.venues)}


def walking_matrix(request, venues, budget):
    points = [('start', request['start_lon'], request['start_lat'])] + [(v['id'], v['lon'], v['lat']) for v in venues]
    data = request_json('https://api.heigit.org/openrouteservice/v2/matrix/foot-walking',
        {'locations': [[p[1], p[2]] for p in points], 'metrics': ['distance', 'duration'], 'units': 'km'},
        {'Authorization': os.environ['ORS_API_KEY']}, budget, 'ORS walking matrix')
    routes = {}
    for i, origin in enumerate(points):
        for j, destination in enumerate(points):
            try:
                distance = data['distances'][i][j]
                seconds = data['durations'][i][j]
                if distance is None or seconds is None:
                    continue  # Never turn an unreachable route into zero distance.
                km = _number(distance, 'route distance', 0, 1000)
                minutes = _number(seconds, 'route time', 0, 1_000_000) / 60
                routes[origin[0] + '|' + destination[0]] = {
                    'km': round(km, 4), 'minutes': math.ceil(minutes), 'evidence_status': 'live_routing',
                    'source_url': 'https://openrouteservice.org/', 'includes_buffer': False}
            except (KeyError, IndexError, TypeError):
                raise IntegrationError('Routing provider returned an incomplete matrix.') from None
    return routes


def collect_live_world(request, emit=None):
    from .llm import run_research
    require_live_keys()
    # Live research needs more turns than chat: search, read, geocode and submit per venue.
    budget = RunBudget(emit=emit, max_model_calls=LIVE_MODEL_CALLS, max_external_requests=LIVE_EXTERNAL_REQUESTS,
                       seconds=LIVE_SECONDS)
    research = ResearchTools(request, budget)
    weather = get_weather(request, budget)
    partial = False
    try:
        run_research(request, research, budget, weather=weather)
    except BudgetExceeded:
        if not research.venues:
            raise
        partial = True  # Plan with the source-backed venues found so far; nothing is invented.
        budget.event('research_budget_exhausted', venue_count=len(research.venues))
    venues = list(research.venues.values())
    if not venues:
        raise IntegrationError('Research did not establish any venues with both price and opening-hour evidence. No venues were invented.')
    routes = walking_matrix(request, venues, budget)
    return {'mode': 'live', 'venues': venues, 'routes': routes, 'weather': weather,
            'sources': list(research.pages.values()), 'trace': budget.trace,
            'metrics': budget.metrics(), 'provenance': 'Live API responses and model-extracted official-page evidence.',
            'warnings': ['Hours and prices require review; reservation inventory is not checked.',
                         'Walking times and visit durations are estimates, not guarantees.'] +
                        (['Research stopped at its budget; the plan uses only the venues found so far.'] if partial else [])}


def refine_live_world(request, world, issues, emit=None):
    """Re-research from validator feedback, within remaining original run budgets.

    Returns a new world; the original evidence snapshot is retained by the caller.
    """
    from .llm import run_research
    require_live_keys()
    metrics = world.get('metrics', {})
    budget = RunBudget(emit=emit,
        model_calls=int(metrics.get('model_calls', 0)),
        external_requests=int(metrics.get('external_requests', 0)),
        input_tokens=int(metrics.get('input_tokens', 0)), output_tokens=int(metrics.get('output_tokens', 0)),
        max_model_calls=LIVE_MODEL_CALLS + 10, max_external_requests=LIVE_EXTERNAL_REQUESTS + 15,
        seconds=max(0, LIVE_SECONDS + 120 - float(metrics.get('elapsed_seconds', 0))))
    research = ResearchTools(request, budget)
    research.pages = {p['url']: p for p in world.get('sources', [])}
    research.venues = {v['id']: v for v in world.get('venues', [])}
    research.places = {v['id']:{'lat':v['lat'],'lon':v['lon']} for v in world.get('venues', [])}
    run_research(request, research, budget, weather=world.get('weather', {}), feedback=issues)
    venues = list(research.venues.values())
    result = {**world, 'venues': venues, 'routes': walking_matrix(request, venues, budget),
              'sources': list(research.pages.values()), 'trace': world.get('trace', []) + budget.trace,
              'metrics': budget.metrics()}
    result['metrics']['elapsed_seconds'] += float(metrics.get('elapsed_seconds', 0))
    return result
