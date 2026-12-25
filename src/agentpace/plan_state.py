"""Persistent deliverable state and issued-ETA/outcome audit log.

Plan mutations are serialized with a local file lock. ETA snapshots live next
to their plan; only derived forecast inputs belong in the run rows store.
"""
from __future__ import annotations
from agentpace import paths, task_limits

import copy
import json
import fcntl
import math
from contextlib import contextmanager, suppress
from pathlib import Path
from time import time
from agentpace import local_runs as lr


def load(path):
    try:
        return json.loads(Path(path).read_text())
    except FileNotFoundError:
        raise ValueError(f"plan file {path} not found; run agentpace plan init {path} first") from None


def save(path,plan):
    validate_event_times(plan)
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix('.tmp'); temporary.write_text(json.dumps(plan,indent=2)+'\n'); temporary.replace(path)


@contextmanager
def transaction(path):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    with path.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        plan=load(path)
        yield plan
        save(path,plan)


def create(path,plan,now=None,*,config=None,validate_estimates=True):
    now=time() if now is None else lr.epoch(now)
    if Path(path).exists(): raise ValueError('plan already exists')
    plan=copy.deepcopy(plan); plan.setdefault('id',Path(path).stem); plan.setdefault('cwd',str(Path.cwd())); plan.setdefault('tasks',[])
    if validate_estimates:
        for task in plan['tasks']: task_limits.admit(task, config or {})
    from agentpace import plan_layout

    plan_layout.normalize(plan)
    plan_layout.cache_workq(plan)
    plan.update(created_at=now,events=[],forecasts=[],outcomes=[])
    plan.setdefault('timing_source','events' if validate_estimates else 'legacy-import')
    for task in plan['tasks']:
        if plan['timing_source']=='events' and any(key in task for key in ('started_at','ended_at','actual_s')):
            raise ValueError('new plan stage times must come from start/done events, not typed fields')
        task.setdefault('status','todo')
    save(path,plan)
    return plan


def update(path,action,task_id,now=None,took=None,receipt=None):
    now=time() if now is None else lr.epoch(now)
    with transaction(path) as plan:
        if plan.get('timing_source')=='events' and took is not None:
            raise ValueError('event-timed plans require start/done events; --took is not allowed')
        task=next((t for t in plan['tasks'] if t['id']==task_id),None)
        if not task: raise ValueError('unknown plan task')
        if receipt:
            if task.get('run_id') and task['run_id']!=receipt['run_id']:
                raise ValueError('receipt belongs to a different dispatch')
            task.update(run_id=receipt['run_id'],estimate=receipt['estimate'])
        if action=='start':
            if task.get('status','todo')!='todo': raise ValueError('only todo tasks can start')
            from agentpace import plan_layout

            effective = next(t for t in plan_layout.normalize(plan)["tasks"] if t["id"] == task_id)
            dependencies = [t for t in plan["tasks"] if t["id"] in effective.get("depends_on", [])]
            if any(t.get('status')!='done' for t in dependencies): raise ValueError('task dependencies are not done')
            task.update(status='running',started_at=now,actual_source='plan-events')
            plan.setdefault('started_at',now)
        elif action=='done':
            if task.get('status')=='done': return copy.deepcopy(task)
            start=task.get('started_at',now-float(took) if took is not None else None)
            if start is None: raise ValueError('task needs start or --took')
            actual=now-start if took is None else float(took)
            if actual<0: raise ValueError('negative task duration')
            task.update(status='done',started_at=start,ended_at=now,actual_s=actual,actual_source='plan-events')
        else: raise ValueError('unknown task action')
        plan['events'].append(dict(action=action,task=task_id,at=now,run_id=task.get('run_id')))
        plan['timing']=timing_totals(plan)
        result=copy.deepcopy(task)
    return result


def scope(path,*,added=None,removed=None,reason='',now=None,config=None):
    now=time() if now is None else lr.epoch(now)
    if added: task_limits.admit(added, config or {})
    problem=notes_problem(added) if added else None
    if problem: raise ValueError(problem)
    with transaction(path) as plan:
        if added:
            if any(t['id']==added['id'] for t in plan['tasks']): raise ValueError('duplicate task id')
            added=dict(added,status='todo'); plan['tasks'].append(added)
        if removed:
            task=next((t for t in plan['tasks'] if t['id']==removed),None)
            if not task: raise ValueError('unknown removed task')
            if task.get('status')=='done': raise ValueError('cannot remove completed work')
            task['status']='removed'; task['removed_at']=now
        from agentpace import plan_layout

        plan_layout.normalize(plan)
        plan['events'].append(dict(action='scope',at=now,added=added,removed=removed,reason=reason))
    return load(path)


NOTE_KINDS=('cut','parallel','note')
NOTE_LIMIT=2000


def note_problem(note):
    """Why `note` cannot be kept as an agent note, or None when it can.

    The one rule for notes: `plan note` checks what it is about to store, `plan add`/`plan scope` check the
    notes a task arrives with, and `deliverable.checked_notes` skips what fails here when it reads a plan an
    agent edited by hand. A note is an object with a known `kind`, non-empty `text` of at most NOTE_LIMIT
    characters, and an optional `saves_s`: finite, zero or more, and only on a `cut` or `parallel` note.
    """
    if not isinstance(note,dict): return 'a note must be an object with kind, text and saves_s'
    kind,text,saves=note.get('kind'),note.get('text'),note.get('saves_s')
    if kind not in NOTE_KINDS: return 'note kind must be one of '+', '.join(NOTE_KINDS)
    if not isinstance(text,str) or not text.strip(): return 'note text must be non-empty text'
    if len(text)>NOTE_LIMIT: return f'note text is limited to {NOTE_LIMIT} characters'
    if saves is not None:
        if kind=='note': return 'saves_s (--saves-s) needs kind cut or parallel'
        if isinstance(saves,bool) or not isinstance(saves,(int,float)) or not math.isfinite(saves) or saves<0:
            return 'saves_s (--saves-s) must be a finite number of seconds, zero or more'
    return None


def notes_problem(task):
    """Why the `agent_notes` a task arrives with cannot be stored, or None."""
    notes=task.get('agent_notes') if isinstance(task,dict) else None
    if notes is None: return None
    if not isinstance(notes,list): return 'agent_notes must be a list of notes'
    for number,note in enumerate(notes,1):
        problem=note_problem(note)
        if problem: return f'agent note {number}: {problem}'
    return None


def note(path,task_id,*,kind,text,saves_s=None,now=None):
    """Attach an agent's note to an open task: what could be cut, what parallelism would give, or plain context.

    Notes are the agent's claims. `saves_s` is a claim in seconds of ETA; eta checks it against the
    scheduler and says whether it is backed. Stored in `agent_notes` in the order written; a refused
    call writes nothing. A hand-written plan file (no `events`; `eta` keeps its state in a `.state.json`
    companion) is refused rather than rewritten.
    """
    now=time() if now is None else lr.epoch(now)
    entry=dict(kind=kind,text=text.strip(),saves_s=saves_s,at=now)
    problem=note_problem(entry)
    if problem: raise ValueError(problem)
    if 'events' not in load(path):
        raise ValueError(f'{Path(path).name} is a hand-written plan with no event log, so a note on it would be lost; use `agentpace plan init <state.json> --from {path}` and note on that file')
    with transaction(path) as plan:
        task=next((t for t in plan['tasks'] if t['id']==task_id),None)
        if not task: raise ValueError('unknown plan task')
        if task.get('status','todo') in ('done','removed'): raise ValueError(f"notes attach to an open task; {task_id} is {task['status']}")
        task.setdefault('agent_notes',[]).append(entry)
        plan['events'].append(dict(action='note',task=task_id,at=now))
    return copy.deepcopy(entry)


def sync_ledger(path,ledger):
    if not Path(ledger).exists(): return dict(closed=0)
    closed=0
    with transaction(path) as plan:
        for record in lr.json_lines(ledger):
            if record.get('v')!=1 or record.get('outcome') not in ('done','completed','success','exited'): continue
            linked=(record.get('meta') or {}).get('task','')
            prefix,separator,task_id=linked.rpartition('/')
            if not separator or prefix not in (plan['id'],str(Path(path).resolve()),str(path)): continue
            task=next((t for t in plan['tasks'] if t['id']==task_id),None)
            if not task or task.get('status') in ('done','removed'): continue
            try: start,end=lr.epoch(record['started_at']),lr.epoch(record['ended_at'])
            except (KeyError,ValueError,TypeError,AttributeError): continue
            if end<start: continue
            task.update(status='done',started_at=start,ended_at=end,actual_s=end-start,actual_source='vigil-ledger')
            plan.setdefault('started_at',start)
            plan['events'].append(dict(action='ledger-done',task=task_id,at=end,started_at=start,ended_at=end,ledger_id=lr.identity((record.get('hold'),record.get('label'),start))))
            plan['timing']=timing_totals(plan)
            closed+=1
    return dict(closed=closed)


def issue(path,result,now=None,owner_grant=None,snapshot=None):
    now=time() if now is None else lr.epoch(now)
    with transaction(path) as plan:
        event=dict(id=lr.identity((now,len(plan['forecasts']))),issued_at=now,forecast={k:result[k] for k in ('commit','p50','p80')},snapshot=copy.deepcopy({k:v for k,v in (snapshot if snapshot is not None else plan).items() if k not in ('forecasts','outcomes')}))
        event['forecast'].update({k:copy.deepcopy(result[k]) for k in ('reliable','unbounded_tasks','commit_is_actionable') if k in result})
        if owner_grant:
            event['owner_grant']=copy.deepcopy(owner_grant) if isinstance(owner_grant,dict) else dict(quote=owner_grant,at=now)
        for summary in result.get('tasks',[]):
            task=next((t for t in plan['tasks'] if t['id']==summary['id']),None)
            if task and task.get('status','todo')=='todo': task.setdefault('forecast_s',summary['p50'])
        plan['forecasts'].append(event)
        plan['events'].append(dict(action='eta',at=now,id=event['id']))
    return event


def deliver(path,now=None):
    now=time() if now is None else lr.epoch(now)
    with transaction(path) as plan:
        if plan.get('delivered_at'):
            return plan['outcomes']
        unfinished=[t['id'] for t in plan['tasks'] if t.get('status','todo') not in ('done','removed')]
        if unfinished: raise ValueError('close or remove unfinished tasks before deliver: '+', '.join(unfinished))
        outcomes=[]
        for event in plan['forecasts']:
            actual=now-event['issued_at']
            if actual<0: raise ValueError('delivery predates issued ETA')
            p=event['forecast']
            outcomes.append(dict(forecast_id=event['id'],actual_remaining_s=actual,within_commit=actual<=p['commit'],within_p50=actual<=p['p50'],within_p80=actual<=p['p80'],pinball_p50=lr.pinball(actual,p['p50'],.5),pinball_p80=lr.pinball(actual,p['p80'],.8)))
        plan.update(delivered_at=now,outcomes=outcomes)
        plan['events'].append(dict(action='deliver',at=now))
    return outcomes


def cmd_plan(args):
    path=Path(args.plan).resolve(); now=lr.epoch(args.at) if args.at else time()
    from agentpace import t3_panels

    config=task_limits.load_config(args.config)
    action=args.plan_action
    if action=='complete-run':
        from agentpace import dispatch_receipts
        print(json.dumps(dispatch_receipts.complete(path),indent=2))
        return 0
    publish = action != 'show' and t3_panels.connected()
    prior_events = None
    if publish and action in ('done', 'deliver'):
        with suppress(OSError, ValueError):
            prior_events = len(load(path).get('events', []))
    if action=='init': result=create(path,load(args.source) if args.source else dict(id=path.stem,cwd=str(Path(args.cwd).resolve()),tasks=[]),now,config=config)
    elif action=='add':
        task=json.loads(args.task_json) if args.task_json else dict(id=args.task,type=args.type,depends_on=args.depends_on,
            # Agent defaults apply to agent tasks only; a machine or wait step has no model unless one is given.
            **{k:v for k,v in (('model',args.model or ('sol' if args.type=='agent' else None)),('kind',args.kind or ('implementation' if args.type=='agent' else None))) if v})
        if args.seconds is not None: task.update(seconds=args.seconds,basis=args.basis)
        if args.took is not None and args.seconds is None: task.update(seconds=args.took,basis=args.basis)
        for field in ("desc", "track", "midpoint", "role"):
            if getattr(args, field, None) is not None:
                task[field] = getattr(args, field)
        if args.allow_long is not None: task['allow_long']=args.allow_long
        result=scope(path,added=task,reason=args.reason,now=now,config=config)
    elif action in ("deliverable", "track", "midpoint", "task"):
        from agentpace import plan_layout

        result = plan_layout.set_entry(
            path,
            {
                "deliverable": "deliverables",
                "track": "tracks",
                "midpoint": "midpoints",
                "task": "tasks",
            }[action],
            json.loads(args.entry_json),
            now,
            config=config,
            workq_session=args.workq_session,
        )
    elif action in ('start','done'):
        if load(path).get('timing_source')=='events' and args.at:
            raise ValueError('stage timestamps must come from dispatch/completion events, not --at')
        receipt_path=getattr(args,'receipt',None)
        receipt=None
        if receipt_path:
            receipt=json.loads(Path(receipt_path).read_text())
            key='dispatched_at' if action=='start' else 'completed_at'
            if key not in receipt: raise ValueError('receipt has no completion event; run agentpace plan complete-run first')
            now=receipt[key]
        result=update(path,action,args.task,now,took=args.took,receipt=receipt)
    elif action=='note': result=note(path,args.task,kind=args.kind,text=args.text,saves_s=args.saves_s,now=now)
    elif action=='scope': result=scope(path,added=json.loads(args.add_json) if args.add_json else None,removed=args.remove,reason=args.reason,now=now,config=config)
    elif action=='deliver': result=deliver(path,now)
    elif action=='sync': result=sync_ledger(path,args.ledger)
    else: result=load(path)
    if action in ('show','sync'):
        result=dict(result,timing=timing_totals(load(path)))
    warnings=[]
    if action in ('show','sync'):
        import argparse
        from agentpace import deliverable
        parser=argparse.ArgumentParser(add_help=False)
        deliverable.eta_arguments(parser)
        forecast_args=parser.parse_args([str(path),'--config',str(args.config),'--now',str(now)])
        try:
            _, forecast, _=deliverable.forecast_eta(forecast_args,sync_ledger=False)
            warnings=forecast['warnings']
        except ValueError:
            warnings=task_limits.warnings(load(path)['tasks'],config,now)
        if warnings: result=dict(result,warnings=warnings)
    print(json.dumps(result,indent=2) if args.json else f'Plan {path.stem}: {action} recorded. Use agentpace eta {path} --json for the current remainder.')
    if not args.json and 'timing' in result:
        print(f"Critical-path time {result['timing']['critical_path_s']:g}s; summed agent time {result['timing']['summed_agent_s']:g}s (completed stages).")
    if not args.json:
        for warning in warnings: print('Warning: '+warning)
    if publish:
        if action == 'sync':
            publish = bool(result['closed'])
        elif prior_events is not None:
            with suppress(OSError, ValueError):
                publish = len(load(path).get('events', [])) > prior_events
        if publish:
            t3_panels.launch(path, now)
    return 0


def add_commands(commands):
    root=commands.add_parser('plan',help='agent: update the persistent deliverable plan as work proceeds')
    sub=root.add_subparsers(dest='plan_action',required=True)
    for action in (
        "init",
        "complete-run",
        "add",
        "start",
        "done",
        "note",
        "scope",
        "deliver",
        "sync",
        "show",
        "deliverable",
        "track",
        "midpoint",
        "task",
    ):
        parser=sub.add_parser(action); parser.add_argument('plan'); parser.add_argument('--json',action='store_true'); parser.add_argument('--at'); parser.add_argument('--config',default=str(Path.home()/'.config/agentpace/config.json'))
        if action in ("deliverable", "track", "midpoint", "task"):
            parser.add_argument("--entry-json", required=True)
            parser.add_argument("--workq-session")
        if action=='init': parser.add_argument('--from',dest='source'); parser.add_argument('--cwd',default='.')
        if action in ('add','start','done'): parser.add_argument('task'); parser.add_argument('--took',type=float)
        if action in ('start','done'): parser.add_argument('--receipt',help='use the matching dispatch/completion receipt event')
        if action=='note': parser.add_argument('task'); parser.add_argument('--kind',choices=NOTE_KINDS,required=True); parser.add_argument('--text',required=True); parser.add_argument('--saves-s',type=float,help='claimed seconds saved on the ETA; eta checks it against the scheduler')
        if action=='add':
            for field in ("desc", "track", "midpoint", "role"):
                parser.add_argument("--" + field)
            parser.add_argument('--allow-long',metavar='REASON'); parser.add_argument('--task-json'); parser.add_argument('--model'); parser.add_argument('--kind'); parser.add_argument('--type',default='agent',choices=('agent','machine','wait')); parser.add_argument('--seconds',type=float); parser.add_argument('--basis',default=''); parser.add_argument('--depends-on',action='append',default=[]); parser.add_argument('--reason',default='')
        if action=='scope': parser.add_argument('--add-json'); parser.add_argument('--remove'); parser.add_argument('--reason',required=True)
        if action=='sync': parser.add_argument('--ledger',default=str(paths.vigil_ledger()))
        parser.set_defaults(handler=cmd_plan)


def timing_totals(plan):
    """Longest dependency path and summed agent effort over completed stages."""
    from agentpace import plan_layout
    tasks={t['id']:t for t in plan_layout.normalize(copy.deepcopy(plan))['tasks']}
    totals={}
    visiting=set()
    def duration(key):
        if key in totals: return totals[key]
        if key in visiting: raise ValueError('cyclic plan dependencies')
        visiting.add(key)
        task=tasks[key]
        prior=max((duration(dep) for dep in task.get('depends_on',[]) if dep in tasks),default=0)
        actual=float(task.get('actual_s',0)) if task.get('status')=='done' else 0
        totals[key]=prior+actual
        visiting.remove(key)
        return totals[key]
    return dict(critical_path_s=max((duration(key) for key in tasks),default=0),
                summed_agent_s=sum(float(t.get('actual_s',0)) for t in tasks.values()
                                   if t.get('status')=='done' and t.get('type','agent')=='agent'))


def validate_event_times(plan):
    """Every stage clock in a new plan must match its recorded event exactly."""
    if plan.get('timing_source')!='events': return
    for task in plan.get('tasks',[]):
        events=[event for event in plan.get('events',[]) if event.get('task')==task['id']]
        starts=[e['at'] for e in events if e['action']=='start']
        starts += [e['started_at'] for e in events if e['action']=='ledger-done']
        ends=[e['at'] for e in events if e['action'] in ('done','ledger-done')]
        if 'started_at' in task and task['started_at'] not in starts:
            raise ValueError('stage start must match its dispatch event')
        if 'ended_at' in task and task['ended_at'] not in ends:
            raise ValueError('stage end must match its completion event')
        if 'actual_s' in task and ('started_at' not in task or 'ended_at' not in task or
                                  task['actual_s'] != task['ended_at']-task['started_at']):
            raise ValueError('stage duration must equal its event interval')
