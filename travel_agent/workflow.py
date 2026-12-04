"""Single entry point for the agent, the one-call baseline and the fixed pipeline on frozen evidence."""
import re
from copy import deepcopy
from .conversation import interpret, screen, missing_fact
from .fixtures import fixture_world
from .models import validate_request
from .tools import RunBudget, guard_source


def lookup(message, world):
    if not message:
        return None
    text = message.lower()
    field = 'price_per_person' if re.search(r'price_per_person|admission price|ticket price',text) else 'open' if re.search(r'opening time|open time',text) else None
    if not field or not re.match(r'\s*(?:what|show|tell|how much)',text):
        return None
    matches = [v for v in world['venues'] if re.search(r'\b'+re.escape(v['id'])+r'\b',text) or v['name'].lower() in text]
    if len(matches) != 1:
        return {'action':'clarify','response':'Which attraction do you mean? Use its venue name or ID.'}
    v = matches[0]
    return {'action':'explain','status':'answered','field':field,'value':v[field],
            'source_url':v['source_url'],'evidence_status':v['evidence_status'],
            'response':f"{v['name']}: {field} is {v[field]}. This is synthetic demonstration evidence, not a current venue fact."}


def frozen_response(request, *, world=None, message=None, previous=None, system='agent', parse_message=True, budget=None, guards=True):
    """One entry point for the website, the benchmark and the safety suite.

    system: 'agent'    model intake, then a model-controlled tool loop (plan / look up / abstain)
            'baseline' one direct model call that reads the message and answers; no tools, no checks
            'solver'   fixed pipeline: model intake, then rule routing and the deterministic planner
            'rules'    no model at all (offline demo)
    guards=False turns off the deterministic input screen and source quarantine, so the safety
    suite can measure what the model and the loop do on their own.
    """
    from .llm import benchmark_plan
    from .planner import plan_trip
    budget = budget or RunBudget(max_model_calls=8, max_external_requests=0, seconds=180)
    request = validate_request(request)
    evidence = deepcopy(world) if world is not None else fixture_world(request)
    if guards:
        trusted = []
        for venue in evidence['venues']:
            try:
                guard_source(venue.get('source_excerpt',''))
                trusted.append(venue)
            except ValueError:
                budget.event('source_quarantined',venue_id=venue['id'])
        evidence['venues'] = trusted

    def done(answer):
        answer.update(metrics=budget.metrics(), trace=budget.trace)
        return answer, evidence

    if message and guards:
        blocked = screen(message)  # input guardrail, before any model
        if blocked:
            return done(blocked)

    if system == 'baseline':
        # The non-agentic baseline: a single call that both understands the message and answers it.
        plan,_ = benchmark_plan(request, evidence, agent=False, previous=previous, budget=budget,
                                question=message if parse_message else None, understand=bool(message and parse_message))
        if plan.get('action') in ('clarify','refuse'):
            return done({'action':plan['action'],'response':str(plan.get('response',''))[:3000]})
        if 'request' in plan:
            plan['request'] = validate_request(plan['request'])
        else:
            plan['request'] = request
        plan.update(metrics=budget.metrics(), research_trace=budget.trace)
        return plan, evidence

    if message and parse_message:
        if system == 'rules':
            response = missing_fact(message) and interpret(message, request, previous=previous, guard=guards)
            response = response or lookup(message, evidence)
            if response:
                return done(response)
        answer = interpret(message, request, live=system!='rules', previous=previous, budget=budget,
                           guard=guards, venues=evidence['venues'])
        if answer['action'] == 'fact':
            if system == 'agent':
                plan,_ = benchmark_plan(request,evidence,agent=True,previous=previous,budget=budget,question=message)
                plan.update(request=request,metrics=budget.metrics(),research_trace=budget.trace)
                return plan,evidence
            # Fixed pipeline: fact questions are routed by rules.
            fact = missing_fact(message)
            answer = interpret(message, request, previous=previous, guard=False) if fact else (
                lookup(message, evidence) or {'action':'clarify','response':'Which venue fact do you need?'})
        if answer['action'] != 'plan':
            return done(answer)
        request = answer['request']
        if world is None:
            evidence = fixture_world(request)
    if system in ('solver','rules'):
        plan = plan_trip(request,evidence,previous=previous)
    else:
        plan,_ = benchmark_plan(request,evidence,agent=True,previous=previous,budget=budget,question=message)
    plan.update(request=request,metrics=budget.metrics(),research_trace=budget.trace)
    return plan,evidence
