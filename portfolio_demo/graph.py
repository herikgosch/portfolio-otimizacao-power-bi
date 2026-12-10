"""Classify a pre-extracted synthetic measure graph, without parsing DAX."""
from collections import deque


def audit(dependencies, report_roots, protected=(), review=()):
    if not isinstance(dependencies, dict) or not dependencies:
        raise ValueError('Expected a non-empty measure mapping')
    for name, refs in dependencies.items():
        if not isinstance(name, str) or not name.strip() or not isinstance(refs, (list, tuple, set)):
            raise ValueError('Invalid measure or dependency list')
        if any(not isinstance(ref, str) or not ref.strip() for ref in refs):
            raise ValueError('Invalid dependency name')
    names = set(dependencies)
    if len({n.casefold().strip() for n in names}) != len(names):
        raise ValueError('Ambiguous names')
    deps = {name: set(refs) for name, refs in dependencies.items()}
    roots, manual, uncertain = (set(x) for x in (report_roots, protected, review))
    if (roots | manual | uncertain | set().union(*deps.values())) - names:
        raise ValueError('Unknown reference: audit cannot establish complete reachability')

    def reachable(start):
        seen = set(start)
        queue = deque(sorted(start))
        while queue:
            for ref in sorted(deps[queue.popleft()]):
                if ref not in seen:
                    seen.add(ref)
                    queue.append(ref)
        return seen

    functional = reachable(roots | manual)
    hold = reachable(uncertain) - functional
    dead = names - functional - hold
    classification = {}
    for name in sorted(names):
        if name in roots or name in manual:
            status = 'RAIZ_FUNCIONAL'
        elif name in functional:
            status = 'DEPENDENCIA_FUNCIONAL'
        elif name in hold:
            status = 'REVISAR'
        else:
            status = 'GRAFO_MORTO'
        classification[name] = status

    # Weakly connected groups of candidates; not a deletion plan.
    adjacency = {n: set() for n in dead}
    for n in dead:
        for ref in deps[n] & dead:
            adjacency[n].add(ref)
            adjacency[ref].add(n)
    groups = []
    remaining = set(dead)
    while remaining:
        stack = [min(remaining)]
        group = set()
        while stack:
            n = stack.pop()
            if n not in group:
                group.add(n)
                stack.extend(adjacency[n] - group)
        remaining -= group
        groups.append(sorted(group))
    groups.sort(key=lambda g: (-len(g), g))
    counts = {s: list(classification.values()).count(s) for s in (
        'RAIZ_FUNCIONAL', 'DEPENDENCIA_FUNCIONAL', 'REVISAR', 'GRAFO_MORTO')}
    return {'total': len(names), 'counts': counts, 'classification': classification,
            'candidate_groups': groups, 'deletion_performed': False}
