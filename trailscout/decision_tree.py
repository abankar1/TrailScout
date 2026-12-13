"""The decision tree behind a pick: each question the planner answered, in order.

  Free time?          -> the window, or "no trail fits" (a dead end)
  Which trails fit?   -> how many of the candidates fit the window
  Today's effort?     -> the coach's (or the rules') effort and target time
  Which surroundings? -> the conditions analyst's (or the rules') preference
  Which trail?        -> the ranked candidates: the pick, the alternatives, the rest

The ranking is recomputed with the target, effort and preference actually
used, so it is the same arithmetic the trail selector's tool returned.

Usage:
    from trailscout.decision_tree import build_tree, render_text
    tree = build_tree(state)      # nested dicts, sent to the web UI as JSON
    print(render_text(tree))      # the same tree for the terminal
"""

from __future__ import annotations

from . import scoring
from .models import OPEN_DAY, ScoutState, any_time
from .recommend import load_text


def _sentence(text: str) -> str:
    text = (text or "").strip()
    if not text:
        return ""
    text = text[0].upper() + text[1:]
    return text if text[-1] in ".!?" else text + "."


def _node(question: str, answer: str, *, by: str = "", detail: str = "", status: str = "path",
          children: list[dict] | None = None) -> dict:
    """status: path (on the way to the pick), pick, alternative, rejected, dead_end."""
    return {"question": question, "answer": answer, "by": by, "detail": detail, "status": status,
            "children": children or []}


def preference_used(s: ScoutState) -> str:
    """The surroundings preference the pick was made with: the analyst's, or the rules'."""
    return s.conditions.preference if s.conditions else scoring.preference_for(s.weather)


def ranking(s: ScoutState) -> list[dict]:
    """Every candidate scored with the target, effort, preference and pace actually used."""
    if s.target is None or s.window is None:
        return []
    return scoring.score_trails(s.trails, target_minutes=s.target.target_minutes, max_minutes=s.window.minutes,
                                preference=preference_used(s), effort=s.target.effort, load=s.load,
                                top=len(s.trails), activity=s.activity)


def build_tree(s: ScoutState, shown: int = 8) -> dict:
    w = s.window
    crew = s.path == "crew"
    # Chips name who answered; the planner and its model are shown once, above the tree.
    who = (lambda agent: agent) if crew else (lambda _agent: "rules")

    events = "; ".join(f"{e['start']}-{e['end']} {e['title']}" for e in w.events) or "none"
    a = s.asked
    no_calendar = s.busy is None and s.public and s.backend != "replay"
    open_day = any_time(w)
    if open_day:
        root = _node("When?", "any time that day", by="you",
                     detail=(f"No calendar imported and no times set, so any trail length fits. "
                             f"The forecast covers {OPEN_DAY[0]} to {OPEN_DAY[1]}."))
    else:
        root = _node("Free time this morning?", f"{w.start}-{w.end}, {w.minutes} min",
                     by="you" if (a.start or a.end) else "your calendar" if s.busy is not None else "calendar",
                     detail=_sentence(w.constraint) + (" No calendar imported." if no_calendar
                                                       else f" Morning events: {events}."))

    filters = scoring.trail_filters(a)
    if s.no_trails:
        question = ("Which trails are nearby?" if not filters else f"Which trails are {filters[0][0]}?"
                    if len(filters) == 1 else "Which trails match your choices?")
        root["children"].append(_node(question, "none", by="trail data",
                                      detail=_sentence(s.no_trails),
                                      status="dead_end"))
        return root
    hike = s.activity == "hike"
    if s.path == "no_fit" or s.pick is None:
        root["children"].append(_node("Which trails fit?", "none", by="trail data",
                                      detail=(f"No trail fits {w.minutes} min"
                                              f"{' at walking pace' if hike else ''}. "
                                              f"Suggest a short {'walk' if hike else 'run'} from home."),
                                      status="dead_end"))
        return root

    kept = ""
    if filters:
        kept = (" Kept only trails that are " + scoring.join_and([label for label, _ in filters])
                + ", as you asked.")
    fits = _node("Which trails are nearby?" if open_day else "Which trails fit the window?",
                 f"{len(s.trails)} trails", by="trail data",
                 detail=(f"From {s.trails_source}; with no time limit, any length fits.{kept}" if open_day
                         else f"From {s.trails_source}; anything longer than {w.minutes} min"
                              f"{' at walking pace' if hike else ''} was dropped.{kept}"))
    root["children"].append(fits)

    t = s.target
    load = s.load
    chose = who("coach")
    if a.effort and a.minutes:
        chose = "you"
    elif a.effort or a.minutes:
        chose = f"you + {chose}"
    history = load_text(s) + "."
    effort = _node("Today's effort?", f"{t.effort}{' hike' if hike else ''}, about {t.target_minutes} min",
                   by=chose, detail=f"{_sentence(t.rationale)} Load: {history}")
    fits["children"].append(effort)

    preference = preference_used(s)
    if s.conditions:
        c = s.conditions
        extra = []
        if c.hazards:
            extra.append("Hazards: " + ", ".join(c.hazards) + ".")
        if c.avoid_unpaved:
            extra.append("Avoid unpaved trails.")
        if c.start_after:
            extra.append(f"Start after {c.start_after}.")
        detail = " ".join([_sentence(c.rationale)] + extra)
    else:
        detail = (f"Weather {s.weather.condition}: shaded when sunny, hot or windy; "
                  "exposed when cloudy; otherwise any.")
    weather = _node("Which surroundings suit the weather?", preference, by=who("conditions analyst"),
                    detail=detail)
    effort["children"].append(weather)

    rows = ranking(s)
    rank = {r["trail_id"]: i for i, r in enumerate(rows, 1)}
    chosen = s.pick.trail_id
    alternatives = [a for a in s.pick.alternatives if a in rank]
    keep = [r for r in rows[:shown]]
    for trail_id in [chosen, *alternatives]:
        if trail_id in rank and all(r["trail_id"] != trail_id for r in keep):
            keep.append(rows[rank[trail_id] - 1])

    # The rules' only reason is the score breakdown, already shown; an agent's reasons are new.
    reasons = " ".join(_sentence(r) for r in s.pick.reasons) if crew else ""
    ranked = _node("Which trail?", s.pick.trail_name, by=who("trail selector"),
                   detail=f"{len(rows)} trails scored; top {len(keep)} shown.")
    weather["children"].append(ranked)
    for r in keep:
        parts = ", ".join(f"{k} {v:.2f}" for k, v in r["parts"].items())
        line = f"#{rank[r['trail_id']]}  score {r['score']:.2f}  ~{r['est_minutes']} min"
        if r["trail_id"] == chosen:
            ranked["children"].append(_node(r["name"], line, status="pick",
                                            detail=f"{parts}. {reasons}".strip()))
        elif r["trail_id"] in alternatives:
            ranked["children"].append(_node(r["name"], line, status="alternative", detail=parts))
        else:
            ranked["children"].append(_node(r["name"], line, status="rejected", detail=parts))
    return root


MARK = {"pick": "✔ ", "alternative": "○ ", "rejected": "✗ ", "dead_end": "✗ ", "path": ""}


def render_text(tree: dict) -> str:
    lines: list[str] = []

    def walk(node: dict, prefix: str, last: bool, top: bool) -> None:
        branch = "" if top else ("└─ " if last else "├─ ")
        by = f"  [{node['by']}]" if node["by"] else ""
        label = f"{MARK[node['status']]}{node['question']}: {node['answer']}{by}"
        lines.append(f"{prefix}{branch}{label}")
        child_prefix = prefix + ("" if top else ("   " if last else "│  "))
        for i, child in enumerate(node["children"]):
            walk(child, child_prefix, i == len(node["children"]) - 1, False)

    walk(tree, "", True, True)
    lines.append("✔ pick   ○ alternative   ✗ not chosen")
    return "\n".join(lines)
