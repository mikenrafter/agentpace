"""Reference-class distributions and elapsed-aware remaining forecasts.

Candidate selection belongs to experiments, on training data only. These
functions never inspect evaluation outcomes to choose a distribution.
"""
from __future__ import annotations

import bisect
import itertools
import math
import statistics

from agentpace import exclusions, task_limits
from agentpace import local_runs as lr


def history_rows(rows, ceiling=None):
    """Completed, finite positive observations; running rows have no actual duration."""
    return [r for r in rows if r.get('censor_reason', 'none') == 'none'
            and isinstance(r.get('actual_s'), (int, float))
            and math.isfinite(r['actual_s']) and r['actual_s'] > 0
            and (ceiling is None or r['actual_s'] <= ceiling)]


def context(query, history):
    return _context(query, history_rows(exclusions.usable(history),
                    query.get('max_task_seconds', task_limits.DEFAULT_MAX_TASK_SECONDS)))


def _context(query, usable):
    # `usable` is already exclusion-filtered: re-filtering per call decoded every row's aliases N times
    # over (a 3k-row store hung `eta` for minutes).
    previous=[r for r in usable if _cutoff_key(r)<_cutoff(query) and r.get('censor_reason','none')=='none']
    project=sorted((r for r in previous if r['project']==query['project']),key=lambda r:r['end'])
    session=[r for r in previous if r['session']==query['session'] and r.get('expect_s')]
    return _summary(len(project),project[-10:],len(session),session[-5:])


def _cutoff(query):
    return query.get('prediction_at',query['start'])


def _cutoff_key(row):
    return max(row['end'],row.get('run_end',row['end']))


def _summary(project_count,recent,prior_count,prior):
    return dict(project_count=project_count,unfamiliar=int(not project_count),recent_s=statistics.median(r['actual_s'] for r in recent) if recent else 0,prior_ratio=statistics.median(r['actual_s']/r['expect_s'] for r in prior) if prior else 0,prior_count=prior_count)


def _row_contexts(usable):
    """`_context(row, usable)` for every row in one sweep by cutoff, instead of one full rescan per row."""
    entries=sorted((_cutoff_key(r),i) for i,r in enumerate(usable) if r.get('censor_reason','none')=='none')
    projects={}; sessions={}; added=0; result=[None]*len(usable)
    for i in sorted(range(len(usable)),key=lambda i:_cutoff(usable[i])):
        row=usable[i]
        while added<len(entries) and entries[added][0]<_cutoff(row):
            k=entries[added][1]; earlier=usable[k]
            # Ties on `end` keep history order, as the stable sort in `_context` does.
            bisect.insort(projects.setdefault(earlier['project'],[]),(earlier['end'],k))
            if earlier.get('expect_s'): bisect.insort(sessions.setdefault(earlier['session'],[]),k)
            added+=1
        project=projects.get(row['project'],[]); session=sessions.get(row['session'],[])
        result[i]=_summary(len(project),[usable[k] for _,k in project[-10:]],len(session),[usable[k] for k in session[-5:]])
    return result


def weighted_quantile(pairs,q):
    pairs=sorted(pairs)
    total=sum(w for _,w in pairs)
    threshold=q*total; current=0
    for value,weight in pairs:
        current+=weight
        if current>=threshold:
            return value
    return pairs[-1][0]


def weighted_quantiles(pairs,qs):
    """`weighted_quantile(pairs,q)` for each q, sorting and summing the pairs once for all of them."""
    pairs=sorted(pairs)
    cumulative=list(itertools.accumulate(w for _,w in pairs))
    total=sum(w for _,w in pairs)  # sum(), not cumulative[-1]: float sum() is compensated, as there
    return [pairs[min(bisect.bisect_left(cumulative,q*total),len(pairs)-1)][0] for q in qs]


def distribution(train,query,mode='reference',drop=()):
    train = history_rows(train, query.get('max_task_seconds', task_limits.DEFAULT_MAX_TASK_SECONDS))
    if mode=='quantile':
        from agentpace import quantiles as qt
        model=query.get('_quantile_model') or qt.load_runtime()
        if 'reference' in model:
            return distribution(model['reference'],query,'reference',model['drop'])
        return qt.samples(model,query)
    usable = [
        r
        for r in exclusions.usable(train)
        if r.get("censor_reason", "none") == "none" and r["actual_s"] > 0
    ]
    if not usable:
        raise ValueError('no uncensored completed reference runs')
    if mode=='ridge':
        model=lr.fit(usable)
        terms=lr.vector(query)
        center=sum(v*model['weights'].get(k,0) for k,v in terms.items())
        return [(math.exp(min(20,center+e)),1) for e in model['residual']]
    pairs=[]; current=_context(query,usable)
    rows=_row_contexts(usable) if mode=='context' else None
    for index,row in enumerate(usable):
        weight=1.0
        if 'kind' not in drop and row['kind']==query['kind']: weight*=4
        if 'model' not in drop and row['model']==query['model']: weight*=2
        if 'project' not in drop and row['project']==query['project']: weight*=3
        if 'verifiable' not in drop and row['features'].get('verifiable')==query['features'].get('verifiable'):
            weight*=1.25
        if 'human' not in drop and query['features'].get('human_minutes') and row['features'].get('human_minutes'):
            weight*=math.exp(-abs(math.log(query['features']['human_minutes']/row['features']['human_minutes'])))
        if 'scope' not in drop:
            distance=sum(abs(math.log1p(row['features'].get(k,0))-math.log1p(query['features'].get(k,0))) for k in ('items','files','phases'))
            weight*=math.exp(-.15*distance)
        if 'effort' not in drop and query.get('effort','unknown')!='unknown' and row.get('effort')==query.get('effort'):
            weight*=1.5
        if mode in ('recency','context') and 'recency' not in drop:
            age=max(0,query.get('prediction_at',query['start'])-row['end'])/86400
            weight*=max(.05,2**(-age/7))
        value=row['actual_s']
        if mode in ('expect','recency','context') and 'expect' not in drop and query.get('expect_s') and row.get('expect_s') and query.get('expect_is_prerun',True) and row.get('expect_is_prerun',True):
            value*=query['expect_s']/row['expect_s']
        if mode=='context' and 'prior' not in drop and current['prior_count']:
            past=rows[index]
            if past['prior_count'] and past['prior_ratio']:
                weight*=math.exp(-abs(math.log(current['prior_ratio']/past['prior_ratio'])))
        if mode=='context' and 'familiarity' not in drop:
            past=rows[index]
            if past['unfamiliar']==current['unfamiliar']: weight*=1.5
        pairs.append((max(1,value),weight))
    return pairs


def forecast(pairs):
    return {f'p{int(q*100)}':weighted_quantile(pairs,q) for q in lr.QUANTILES}


def remaining(samples,elapsed):
    if not math.isfinite(elapsed) or elapsed<0:
        raise ValueError('elapsed seconds must be finite and nonnegative')
    pairs=[(float(x),1) if isinstance(x,(int,float)) else x for x in samples]
    survivors=[(v-elapsed,w) for v,w in pairs if v>elapsed]
    if survivors:
        values=sorted(v for v,_ in survivors)
        # Equal-weight samples preserve the pilot's interpolated quantile convention.
        prediction={f'p{int(q*100)}':lr.quantile(values,q) for q in lr.QUANTILES} if len({w for _,w in survivors})==1 else forecast(survivors)
        return dict(prediction,support=len(survivors),extrapolated=False,pairs=survivors)
    # Outside empirical support: expose extrapolation instead of returning zero ETA.
    scale=max(1,weighted_quantile(pairs,.5))
    tail=[(-math.log(1-(i+.5)/100)*scale,1) for i in range(100)]
    return dict(forecast(tail),support=0,extrapolated=True,pairs=tail)


def bounded_remaining(samples, elapsed, ceiling, *, require_spread=False):
    """Condition on elapsed time without turning a cap or tied support into certainty.

    Truncate supported remaining observations at the ceiling. If none remain, or
    an overrun or learned agent forecast has a point-mass tail, use an extrapolated exponential
    truncated to that ceiling. The scale is the original median, at most the cap.
    """
    if not math.isfinite(ceiling) or ceiling <= 0:
        raise ValueError("running_tail_seconds must be finite and positive")
    samples = list(samples)
    result = remaining(samples, elapsed)
    original = [(float(x), 1) if isinstance(x, (int, float)) else x for x in samples]
    center = weighted_quantile(original, 0.5)
    capped = any(v > ceiling for v, _ in result["pairs"])
    supported = [(v, w) for v, w in result["pairs"] if v <= ceiling]
    checked = supported or result["pairs"]
    collapsed = (require_spread or elapsed >= center or capped) and (
        weighted_quantile(checked, 0.5) == weighted_quantile(checked, 0.8)
    )
    reforecasted = not supported or collapsed
    if reforecasted:
        scale = min(ceiling, max(1, center))
        mass = -math.expm1(-ceiling / scale)
        supported = [(-scale * math.log1p(-(i + 0.5) / 100 * mass), 1) for i in range(100)]
    return dict(
        result,
        **forecast(supported),
        pairs=supported,
        extrapolated=result["extrapolated"] or reforecasted,
        tail_capped=capped,
        reforecasted=reforecasted,
    )
