"""
flow_visualizer.py — n8n-Style 2D/3D Diagram Flow Studio, Interactive Visual Builder & Self-Healing Security Bot
================================================================================================================
Provides a full visual workflow IDE for Clash of Clans & BlueStacks automation:
1. 🎨 Visual n8n Script Builder: Drag & drop nodes, visual wire connecting (🟢 Success vs 🔴 Failure/ELSE ports),
   slide-over property inspector, and direct saving to sequences/*.json.
2. 🗺️ Diagram Flow Visualizer: Interactive dual-flow graph with auto-layout and bezier routing.
3. 🎮 Interactive Branch Simulator: Step-by-step playback with branch condition prompts (mimic data) & loop alerts.
4. 🛡️ Self-Healing Security Bot: Automated static scan for infinite loops, dead-ends, unbounded retries,
   with 1-click self-healing auto-repair and error report export.
5. ⚖️ Dual-Script Comparison: Side-by-side 2D parameter diff and visual flow logic comparison.
"""

import os
import sys
import json
import socket
import threading
import webbrowser
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from datetime import datetime
from typing import Dict, Any, List, Optional, Tuple

SEQUENCES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sequences")
REPORTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reports")


# ── Static Sequence Analyzer & Security Bot Engine ─────────────────────

class SequenceGraphAnalyzer:
    """
    Analyzes sequence actions into a dual-flow directed graph (Success & Failure flows),
    detects infinite loops, unbounded retries, dead-ends, and generates self-healing fixes.
    """

    def __init__(self, actions: List[Dict[str, Any]]):
        self.actions = actions
        self.total = len(actions)
        self.nodes = []
        self.edges = []
        self.flaws = []
        self._build_graph()

    def _build_graph(self):
        self.nodes = []
        self.edges = []
        self.flaws = []

        for idx, act in enumerate(self.actions):
            step_num = idx + 1
            desc = act.get("description") or f"Step #{step_num}"
            click_type = act.get("click_type", "click")
            x = act.get("x", 0)
            y = act.get("y", 0)
            has_pixel = bool(act.get("check_pixel", False) and act.get("reference_color"))
            ref_color = act.get("reference_color")
            succ_mode = act.get("on_success", "next")
            succ_target = act.get("jump_target", 1)
            fail_mode = act.get("on_failure", "wait_retry")
            fail_target = act.get("fail_jump_target", 1)
            wait_to = act.get("wait_timeout", 0.0)
            to_action = act.get("timeout_action", "jump")

            # Node metadata
            self.nodes.append({
                "id": step_num,
                "label": desc,
                "click_type": click_type,
                "x": x,
                "y": y,
                "delay": act.get("delay_to_next", 0.5),
                "has_pixel": has_pixel,
                "ref_color": ref_color,
                "succ_mode": succ_mode,
                "succ_target": succ_target,
                "fail_mode": fail_mode,
                "fail_target": fail_target,
                "wait_timeout": wait_to,
                "timeout_action": to_action,
                "is_branching": (has_pixel or click_type in ("capacity_trigger", "wall_dump_trigger", "raid_decision", "find_wall_gold", "find_wall_elixir")
                                 or succ_mode != "next" or fail_mode != "wait_retry"),
                "raw_action": act
            })

            # ── 1. Success Flow Edge ──
            if succ_mode == "next":
                if step_num < self.total:
                    self.edges.append({
                        "from": step_num, "to": step_num + 1, "flow": "success",
                        "type": "sequential", "label": "🟢 Next Step"
                    })
                else:
                    self.edges.append({
                        "from": step_num, "to": 1, "flow": "success",
                        "type": "loop_restart", "label": "🟢 Loop End ➔ Step 1"
                    })
            elif succ_mode == "jump":
                is_valid = (1 <= succ_target <= self.total)
                self.edges.append({
                    "from": step_num, "to": succ_target if is_valid else 0,
                    "flow": "success", "type": "jump",
                    "label": f"🟢 Jump ➔ #{succ_target}" if is_valid else "⚠️ [BROKEN TARGET]",
                    "is_broken": not is_valid
                })
            elif succ_mode == "restart":
                self.edges.append({
                    "from": step_num, "to": 1, "flow": "success",
                    "type": "restart", "label": "🟢 Restart ➔ Step 1"
                })
            elif succ_mode == "stop":
                self.edges.append({
                    "from": step_num, "to": -1, "flow": "success",
                    "type": "stop", "label": "⏹ Stop Sequence"
                })

            # ── 2. Failure / Timeout Flow Edge ──
            if fail_mode == "jump":
                is_valid = (1 <= fail_target <= self.total)
                self.edges.append({
                    "from": step_num, "to": fail_target if is_valid else 0,
                    "flow": "failure", "type": "jump",
                    "label": f"🔴 Jump ➔ #{fail_target}" if is_valid else "⚠️ [BROKEN TARGET]",
                    "is_broken": not is_valid
                })
            elif fail_mode == "skip":
                target = step_num + 1 if step_num < self.total else 1
                self.edges.append({
                    "from": step_num, "to": target, "flow": "failure",
                    "type": "skip", "label": f"🔴 Skip ➔ #{target}"
                })
            elif fail_mode == "wait_retry":
                if wait_to > 0:
                    # Timeout path
                    if to_action == "jump":
                        is_valid = (1 <= fail_target <= self.total)
                        self.edges.append({
                            "from": step_num, "to": fail_target if is_valid else 0,
                            "flow": "failure", "type": "timeout_jump",
                            "label": f"⏱ Timeout ({int(wait_to)}s) ➔ #{fail_target}" if is_valid else "⚠️ [BROKEN TIMEOUT TARGET]",
                            "is_broken": not is_valid
                        })
                    elif to_action == "next":
                        target = step_num + 1 if step_num < self.total else 1
                        self.edges.append({
                            "from": step_num, "to": target, "flow": "failure",
                            "type": "timeout_next", "label": f"⏱ Timeout ({int(wait_to)}s) ➔ Skip"
                        })
                    elif to_action == "restart":
                        self.edges.append({
                            "from": step_num, "to": 1, "flow": "failure",
                            "type": "timeout_restart", "label": f"⏱ Timeout ({int(wait_to)}s) ➔ Step 1"
                        })
                    elif to_action == "stop":
                        self.edges.append({
                            "from": step_num, "to": -1, "flow": "failure",
                            "type": "timeout_stop", "label": f"⏱ Timeout ({int(wait_to)}s) ➔ Stop"
                        })
                else:
                    # Unbounded retry self-loop
                    self.edges.append({
                        "from": step_num, "to": step_num, "flow": "failure",
                        "type": "unbounded_retry", "label": "⚠️ Infinite Retry (No Timeout)"
                    })

    def run_security_audit(self) -> List[Dict[str, Any]]:
        """
        Runs comprehensive automated security scan:
        1. Broken jump targets (<= 0 or > total)
        2. Unbounded retries (wait_retry with timeout=0)
        3. Hard infinite loops (tight unconditional cycles)
        4. Dead ends (broken links leading nowhere)
        5. Unreachable orphan steps
        """
        flaws = []

        # Check 1: Broken Jumps
        for node in self.nodes:
            idx = node["id"]
            desc = node["label"]
            if node["succ_mode"] == "jump":
                tgt = node["succ_target"]
                if not tgt or tgt <= 0 or tgt > self.total:
                    suggested = 1 if idx >= self.total else idx + 1
                    flaws.append({
                        "type": "broken_jump",
                        "severity": "CRITICAL",
                        "step": idx,
                        "description": desc,
                        "title": f"Step #{idx} Success Jump is Broken",
                        "message": f"Step #{idx} jumps to #{tgt}, which is outside valid range (1..{self.total}) or deleted.",
                        "fix": {"field": "jump_target", "suggested_value": suggested, "label": f"Set Success Jump to #{suggested}"}
                    })
            if node["fail_mode"] == "jump":
                tgt = node["fail_target"]
                if not tgt or tgt <= 0 or tgt > self.total:
                    suggested = 1 if idx >= self.total else idx + 1
                    flaws.append({
                        "type": "broken_jump",
                        "severity": "CRITICAL",
                        "step": idx,
                        "description": desc,
                        "title": f"Step #{idx} Failure Jump is Broken",
                        "message": f"Step #{idx} failure jumps to #{tgt}, which is outside valid range (1..{self.total}) or deleted.",
                        "fix": {"field": "fail_jump_target", "suggested_value": suggested, "label": f"Set Failure Jump to #{suggested}"}
                    })
            if node["fail_mode"] == "wait_retry" and node["wait_timeout"] > 0 and node["timeout_action"] == "jump":
                tgt = node["fail_target"]
                if not tgt or tgt <= 0 or tgt > self.total:
                    suggested = 1 if idx >= self.total else idx + 1
                    flaws.append({
                        "type": "broken_jump",
                        "severity": "CRITICAL",
                        "step": idx,
                        "description": desc,
                        "title": f"Step #{idx} Timeout Jump is Broken",
                        "message": f"Step #{idx} timeout jump points to invalid Step #{tgt}.",
                        "fix": {"field": "fail_jump_target", "suggested_value": suggested, "label": f"Set Timeout Jump to #{suggested}"}
                    })

        # Check 2: Unbounded Wait & Retry (Freeze hazard)
        for node in self.nodes:
            idx = node["id"]
            if node["fail_mode"] == "wait_retry" and node["has_pixel"] and node["wait_timeout"] <= 0:
                flaws.append({
                    "type": "unbounded_retry",
                    "severity": "WARNING",
                    "step": idx,
                    "description": node["label"],
                    "title": f"Step #{idx} has No Timeout (Freeze Hazard)",
                    "message": f"Step #{idx} checks pixel but wait_timeout is 0s. If pixel color fails to appear, the bot will retry infinitely and freeze.",
                    "fix": {
                        "field": "wait_timeout", "suggested_value": 15.0,
                        "field2": "timeout_action", "suggested_value2": "next",
                        "label": "Add 15s Timeout & Continue on Fail"
                    }
                })

        # Check 3: Cycle / Infinite Loop Detection
        cycles = self._find_cycles()
        for cycle in cycles:
            has_exit = False
            for step_in_cycle in cycle:
                outgoing = [e for e in self.edges if e["from"] == step_in_cycle and e["to"] not in cycle]
                if outgoing:
                    has_exit = True
                    break
            cycle_str = " ➔ ".join(f"#{s}" for s in cycle) + f" ➔ #{cycle[0]}"
            if not has_exit and len(cycle) <= 4:
                flaws.append({
                    "type": "infinite_loop",
                    "severity": "CRITICAL",
                    "step": cycle[0],
                    "cycle": cycle,
                    "title": f"Closed Infinite Loop Detected ({len(cycle)} steps)",
                    "message": f"Cycle: {cycle_str}. There is NO exit branch from this loop! The sequence will never escape.",
                    "fix": {
                        "field": "break_loop",
                        "step_to_fix": cycle[-1],
                        "suggested_value": min(self.total, max(cycle) + 1),
                        "label": f"Break loop at Step #{cycle[-1]} ➔ Jump to #{min(self.total, max(cycle) + 1)}"
                    }
                })
            elif len(cycle) <= 3 and cycle != list(range(1, self.total + 1)):
                flaws.append({
                    "type": "tight_loop",
                    "severity": "INFO",
                    "step": cycle[0],
                    "cycle": cycle,
                    "title": f"Tight Loop: {cycle_str}",
                    "message": f"Steps {cycle} form a loop. Ensure exit condition (e.g. timeout or capacity) is tested.",
                    "fix": None
                })

        # Check 4: Unreachable Steps (excluding Step 1)
        reachable = set()
        queue = [1]
        while queue:
            curr = queue.pop(0)
            if curr in reachable:
                continue
            reachable.add(curr)
            for e in self.edges:
                if e["from"] == curr and e["to"] > 0 and e["to"] not in reachable:
                    queue.append(e["to"])

        unreachable = [i for i in range(1, self.total + 1) if i not in reachable]
        for unreach_step in unreachable:
            flaws.append({
                "type": "unreachable_step",
                "severity": "WARNING",
                "step": unreach_step,
                "description": self.nodes[unreach_step - 1]["label"],
                "title": f"Step #{unreach_step} is Unreachable (Dead Code)",
                "message": f"No execution path from Step #1 ever reaches Step #{unreach_step}. It will never execute.",
                "fix": None
            })

        self.flaws = flaws
        return flaws

    def _find_cycles(self) -> List[List[int]]:
        """Finds elementary directed cycles in sequence graph."""
        adj = {}
        for i in range(1, self.total + 1):
            adj[i] = []
        for e in self.edges:
            f, t = e["from"], e["to"]
            if 1 <= f <= self.total and 1 <= t <= self.total and f != t:
                if t not in adj[f]:
                    adj[f].append(t)

        cycles = []
        visited = set()
        stack = []
        in_stack = set()

        def dfs(node):
            visited.add(node)
            stack.append(node)
            in_stack.add(node)

            for neighbor in adj.get(node, []):
                if neighbor not in visited:
                    dfs(neighbor)
                elif neighbor in in_stack:
                    idx = stack.index(neighbor)
                    cycle = list(stack[idx:])
                    min_idx = cycle.index(min(cycle))
                    canonical = cycle[min_idx:] + cycle[:min_idx]
                    if canonical not in cycles:
                        cycles.append(canonical)

            stack.pop()
            in_stack.remove(node)

        for i in range(1, self.total + 1):
            if i not in visited:
                dfs(i)

        return cycles

    def apply_auto_fix(self, flaw_index: int) -> bool:
        """Applies a suggested self-healing fix to the sequence in-memory."""
        if flaw_index < 0 or flaw_index >= len(self.flaws):
            return False
        flaw = self.flaws[flaw_index]
        fix = flaw.get("fix")
        if not fix:
            return False

        step_idx = flaw.get("step", 1) - 1
        if 0 <= step_idx < len(self.actions):
            act = self.actions[step_idx]
            field = fix.get("field")
            if field == "break_loop":
                fix_step = fix.get("step_to_fix", 1) - 1
                if 0 <= fix_step < len(self.actions):
                    self.actions[fix_step]["on_success"] = "jump"
                    self.actions[fix_step]["jump_target"] = fix.get("suggested_value", 1)
            elif field:
                act[field] = fix.get("suggested_value")
                if "field2" in fix:
                    act[fix["field2"]] = fix.get("suggested_value2")

            self._build_graph()
            self.run_security_audit()
            return True
        return False


# ── Dual-Script 2D & Flow Comparator Engine ────────────────────────────

class ScriptComparator:
    """Compares Script A and Script B parameters and flow paths."""

    @staticmethod
    def compare(actions_a: List[Dict[str, Any]], actions_b: List[Dict[str, Any]]) -> Dict[str, Any]:
        max_len = max(len(actions_a), len(actions_b))
        diff_rows = []
        metrics = {
            "total_a": len(actions_a),
            "total_b": len(actions_b),
            "added": 0,
            "removed": 0,
            "modified": 0,
            "identical": 0
        }

        for i in range(max_len):
            has_a = i < len(actions_a)
            has_b = i < len(actions_b)
            act_a = actions_a[i] if has_a else None
            act_b = actions_b[i] if has_b else None

            if has_a and not has_b:
                metrics["removed"] += 1
                diff_rows.append({
                    "step": i + 1, "status": "removed",
                    "step_a": act_a, "step_b": None,
                    "changes": ["Step removed in Script B"]
                })
            elif not has_a and has_b:
                metrics["added"] += 1
                diff_rows.append({
                    "step": i + 1, "status": "added",
                    "step_a": None, "step_b": act_b,
                    "changes": ["Step newly added in Script B"]
                })
            else:
                changes = []
                if act_a.get("click_type") != act_b.get("click_type"):
                    changes.append(f"Type: {act_a.get('click_type')} ➔ {act_b.get('click_type')}")
                if act_a.get("x") != act_b.get("x") or act_a.get("y") != act_b.get("y"):
                    changes.append(f"Coords: ({act_a.get('x')},{act_a.get('y')}) ➔ ({act_b.get('x')},{act_b.get('y')})")
                if abs(act_a.get("delay_to_next", 0) - act_b.get("delay_to_next", 0)) > 0.05:
                    changes.append(f"Delay: {act_a.get('delay_to_next')}s ➔ {act_b.get('delay_to_next')}s")
                if act_a.get("on_success") != act_b.get("on_success") or act_a.get("jump_target") != act_b.get("jump_target"):
                    changes.append(f"Success Flow: {act_a.get('on_success')}(#{act_a.get('jump_target')}) ➔ {act_b.get('on_success')}(#{act_b.get('jump_target')})")
                if act_a.get("on_failure") != act_b.get("on_failure") or act_a.get("fail_jump_target") != act_b.get("fail_jump_target"):
                    changes.append(f"Fail Flow: {act_a.get('on_failure')}(#{act_a.get('fail_jump_target')}) ➔ {act_b.get('on_failure')}(#{act_b.get('fail_jump_target')})")
                if act_a.get("check_pixel") != act_b.get("check_pixel") or act_a.get("reference_color") != act_b.get("reference_color"):
                    changes.append("Pixel verification altered")

                if changes:
                    metrics["modified"] += 1
                    diff_rows.append({
                        "step": i + 1, "status": "modified",
                        "step_a": act_a, "step_b": act_b,
                        "changes": changes
                    })
                else:
                    metrics["identical"] += 1
                    diff_rows.append({
                        "step": i + 1, "status": "identical",
                        "step_a": act_a, "step_b": act_b,
                        "changes": []
                    })

        return {"metrics": metrics, "diff_rows": diff_rows}


# ── Web Application Template ───────────────────────────────────────────

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>⚡ Sequence Flow Studio (n8n-Style Visual IDE)</title>
<style>
:root {
  --bg-primary: #0b1120;
  --bg-secondary: #131d31;
  --bg-card: #1c273e;
  --text-main: #f8fafc;
  --text-muted: #94a3b8;
  --accent-blue: #38bdf8;
  --accent-green: #22c55e;
  --accent-red: #ef4444;
  --accent-amber: #f59e0b;
  --accent-purple: #c084fc;
  --border-color: #27354f;
  --node-bg: #182236;
}
* { box-sizing: border-box; margin: 0; padding: 0; }
body {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Oxygen, Ubuntu, Cantarell, sans-serif;
  background-color: var(--bg-primary);
  color: var(--text-main);
  height: 100vh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
/* Top App Header */
header {
  background: var(--bg-secondary);
  border-bottom: 1px solid var(--border-color);
  padding: 8px 18px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  z-index: 100;
}
.brand {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 1.15rem;
  font-weight: 700;
  letter-spacing: 0.5px;
}
.brand span { color: var(--accent-blue); }
.nav-tabs {
  display: flex;
  background: #080d19;
  padding: 3px;
  border-radius: 8px;
  gap: 3px;
}
.nav-tab {
  padding: 7px 14px;
  border-radius: 6px;
  border: none;
  background: transparent;
  color: var(--text-muted);
  font-weight: 600;
  font-size: 0.84rem;
  cursor: pointer;
  transition: all 0.2s ease;
}
.nav-tab:hover { color: var(--text-main); background: rgba(255,255,255,0.05); }
.nav-tab.active {
  background: var(--accent-blue);
  color: #080d19;
  box-shadow: 0 2px 8px rgba(56, 189, 248, 0.35);
}
.toolbar-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}
select, .btn, input[type="text"], input[type="number"] {
  background: var(--bg-card);
  border: 1px solid var(--border-color);
  color: var(--text-main);
  padding: 6px 11px;
  border-radius: 6px;
  font-size: 0.82rem;
  font-weight: 500;
  cursor: pointer;
  outline: none;
}
input[type="text"], input[type="number"] { cursor: text; }
select:focus, .btn:focus, input:focus { border-color: var(--accent-blue); }
.btn-primary { background: #0284c7; border-color: #0284c7; color: white; }
.btn-primary:hover { background: #0369a1; }
.btn-success { background: #16a34a; border-color: #16a34a; color: white; }
.btn-success:hover { background: #15803d; }
.btn-danger { background: #dc2626; border-color: #dc2626; color: white; }
.btn-danger:hover { background: #b91c1c; }

/* Main Workspace */
main {
  flex: 1;
  position: relative;
  overflow: hidden;
  display: flex;
}

/* ── TAB 1: Visual n8n Canvas Studio ── */
#studio-pane {
  flex: 1;
  display: flex;
  position: relative;
  overflow: hidden;
}
/* Left Node Palette Shelf */
#palette-shelf {
  width: 190px;
  background: var(--bg-secondary);
  border-right: 1px solid var(--border-color);
  display: flex;
  flex-direction: column;
  padding: 12px;
  gap: 10px;
  z-index: 20;
}
.shelf-title {
  font-size: 0.76rem;
  font-weight: 700;
  text-transform: uppercase;
  color: var(--text-muted);
  letter-spacing: 0.8px;
  margin-bottom: 2px;
}
.palette-btn {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  background: var(--bg-card);
  border: 1px solid var(--border-color);
  border-radius: 6px;
  color: var(--text-main);
  font-size: 0.82rem;
  font-weight: 600;
  cursor: grab;
  transition: all 0.15s ease;
  user-select: none;
}
.palette-btn:hover {
  border-color: var(--accent-blue);
  background: #23314f;
  transform: translateX(3px);
}

/* Interactive SVG Canvas Area */
#canvas-wrapper {
  flex: 1;
  position: relative;
  overflow: auto;
  background: radial-gradient(#1e293b 1px, transparent 1px);
  background-size: 20px 20px;
  cursor: default;
}
#canvas-svg {
  min-width: 100%;
  min-height: 100%;
  position: absolute;
  top: 0; left: 0;
}

/* Right Slide-over Property Inspector */
#inspector-shelf {
  width: 320px;
  background: var(--bg-secondary);
  border-left: 1px solid var(--border-color);
  display: flex;
  flex-direction: column;
  padding: 16px;
  overflow-y: auto;
  gap: 14px;
  z-index: 20;
}
.inspector-title {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 1rem;
  font-weight: 700;
  border-bottom: 1px solid var(--border-color);
  padding-bottom: 8px;
}
.prop-group {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.prop-label {
  font-size: 0.74rem;
  font-weight: 700;
  color: var(--text-muted);
  text-transform: uppercase;
}
.prop-row {
  display: flex;
  gap: 8px;
  align-items: center;
}
.port-badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 8px;
  border-radius: 4px;
  font-size: 0.76rem;
  font-weight: 600;
}
.port-succ { background: rgba(34, 197, 94, 0.2); color: var(--accent-green); }
.port-fail { background: rgba(239, 68, 68, 0.2); color: var(--accent-red); }

/* SVG Node Cards */
.n8n-node {
  cursor: grab;
  user-select: none;
}
.n8n-node.active rect.node-body {
  stroke: var(--accent-amber);
  stroke-width: 3px;
  filter: drop-shadow(0 0 10px rgba(245, 158, 11, 0.6));
}
.port-handle {
  cursor: crosshair;
  transition: transform 0.1s;
}
.port-handle:hover {
  transform: scale(1.4);
}
.wire-curve {
  fill: none;
  cursor: pointer;
  transition: stroke-width 0.15s;
}
.wire-curve:hover {
  stroke-width: 5px;
}

/* Floating HUD Controls */
.canvas-hud {
  position: absolute;
  top: 14px;
  left: 20px;
  background: rgba(19, 29, 49, 0.9);
  backdrop-filter: blur(8px);
  border: 1px solid var(--border-color);
  border-radius: 8px;
  padding: 6px 12px;
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 0.8rem;
  z-index: 10;
}
.legend-bar {
  position: absolute;
  bottom: 14px;
  left: 20px;
  background: rgba(19, 29, 49, 0.9);
  backdrop-filter: blur(8px);
  padding: 8px 14px;
  border-radius: 8px;
  border: 1px solid var(--border-color);
  display: flex;
  gap: 16px;
  font-size: 0.76rem;
  z-index: 10;
}
.legend-item { display: flex; align-items: center; gap: 6px; }
.legend-line { width: 18px; height: 3px; border-radius: 2px; }
.line-succ { background: var(--accent-green); }
.line-fail { background: var(--accent-red); border-top: 1px dashed white; }

/* ── TAB 2: Step Simulator HUD & Modal ── */
.branch-modal-overlay {
  position: absolute;
  top: 0; left: 0; right: 0; bottom: 0;
  background: rgba(11, 17, 32, 0.75);
  backdrop-filter: blur(4px);
  display: none;
  justify-content: center;
  align-items: center;
  z-index: 200;
}
.branch-card {
  background: var(--bg-card);
  border: 2px solid var(--accent-blue);
  border-radius: 12px;
  padding: 22px;
  width: 90%;
  max-width: 480px;
  box-shadow: 0 10px 30px rgba(0,0,0,0.6);
}
.branch-choices { display: flex; flex-direction: column; gap: 10px; margin-top: 16px; }
.choice-btn {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 16px;
  border-radius: 8px;
  border: 1px solid var(--border-color);
  background: #0f172a;
  color: var(--text-main);
  cursor: pointer;
  transition: all 0.15s;
  font-weight: 600;
}
.choice-btn:hover { transform: translateY(-2px); }
.choice-succ:hover { border-color: var(--accent-green); background: rgba(34, 197, 94, 0.12); }
.choice-fail:hover { border-color: var(--accent-red); background: rgba(239, 68, 68, 0.12); }

.loop-alert {
  position: absolute;
  top: 16px;
  left: 50%;
  transform: translateX(-50%);
  background: #7f1d1d;
  border: 2px solid #ef4444;
  color: #fecaca;
  padding: 10px 20px;
  border-radius: 8px;
  box-shadow: 0 6px 20px rgba(239, 68, 68, 0.4);
  z-index: 210;
  display: none;
  align-items: center;
  gap: 14px;
  font-size: 0.88rem;
}

/* ── TAB 3 & 4 ── */
#security-pane, #compare-pane {
  flex: 1;
  display: none;
  flex-direction: column;
  padding: 20px;
  overflow-y: auto;
  gap: 16px;
}
.flaws-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(340px, 1fr));
  gap: 14px;
}
.flaw-card {
  background: var(--bg-card);
  border: 1px solid var(--border-color);
  border-radius: 8px;
  padding: 16px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 10px;
}
.flaw-card.CRITICAL { border-left: 5px solid var(--accent-red); }
.flaw-card.WARNING { border-left: 5px solid var(--accent-amber); }
.flaw-card.INFO { border-left: 5px solid var(--accent-blue); }
</style>
</head>
<body>

<header>
  <div class="brand">
    <span>⚡ n8n Sequence</span> Studio
  </div>

  <nav class="nav-tabs">
    <button class="nav-tab active" onclick="switchView('studio')">🎨 Visual Flow Editor</button>
    <button class="nav-tab" onclick="switchView('sim')">🎮 Step Simulator</button>
    <button class="nav-tab" onclick="switchView('sec')">🛡️ Security Bot (<span id="flaw-count">0</span>)</button>
    <button class="nav-tab" onclick="switchView('cmp')">⚖️ Script Compare</button>
  </nav>

  <div class="toolbar-actions">
    <select id="active-seq-select" onchange="loadSequenceFile(this.value)"></select>
    <button class="btn btn-primary" onclick="saveActiveSequence()">💾 Save</button>
    <button class="btn btn-success" onclick="createNewSequence()">➕ New</button>
    <button class="btn" onclick="autoLayoutNodes()">🧹 Auto-Layout</button>
  </div>
</header>

<main>
  <!-- TAB 1: Visual n8n Studio & Editor -->
  <section id="studio-pane">
    <!-- Left Node Palette Shelf -->
    <div id="palette-shelf">
      <div class="shelf-title">Add Step Block</div>
      <div class="palette-btn" onclick="addNewNode('click')">🖱️ Mouse Click</div>
      <div class="palette-btn" onclick="addNewNode('pixel_check')">🔍 Vision Pixel Check</div>
      <div class="palette-btn" onclick="addNewNode('capacity_trigger')">📦 Capacity Trigger</div>
      <div class="palette-btn" onclick="addNewNode('find_wall_gold')">🪙 Wall Finder (Gold)</div>
      <div class="palette-btn" onclick="addNewNode('find_wall_elixir')">🧪 Wall Finder (Elixir)</div>
      <div class="palette-btn" onclick="addNewNode('raid_decision')">⚔️ Raid Decision</div>
      <div class="palette-btn" onclick="addNewNode('hotkey')">⌨️ Hotkey Keystroke</div>
      <div class="palette-btn" onclick="addNewNode('drag')">🔄 Camera Drag</div>
      <div class="palette-btn" onclick="addNewNode('delay')">⏳ Pure Wait/Sleep</div>
    </div>

    <!-- Center Infinite Canvas Area -->
    <div id="canvas-wrapper" onmousedown="onCanvasMouseDown(event)">
      <div class="canvas-hud">
        <span id="canvas-info" style="font-weight: 600;">Total Steps: 0</span>
        <span style="color: var(--border-color);">|</span>
        <button class="btn" style="padding: 2px 8px;" onclick="zoomCanvas(1.1)">🔍 +</button>
        <button class="btn" style="padding: 2px 8px;" onclick="zoomCanvas(0.9)">🔍 -</button>
        <button class="btn" style="padding: 2px 8px;" onclick="resetZoom()">100%</button>
      </div>

      <svg id="canvas-svg">
        <defs>
          <marker id="arrow-succ" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">
            <path d="M 0 0 L 10 5 L 0 10 z" fill="#22c55e" />
          </marker>
          <marker id="arrow-fail" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">
            <path d="M 0 0 L 10 5 L 0 10 z" fill="#ef4444" />
          </marker>
          <marker id="arrow-active" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="8" markerHeight="8" orient="auto">
            <path d="M 0 0 L 10 5 L 0 10 z" fill="#f59e0b" />
          </marker>
        </defs>
        <!-- Dynamic Wires Layer -->
        <g id="wires-layer"></g>
        <!-- Dynamic Drag Wire Preview -->
        <path id="temp-wire" d="" fill="none" stroke="#38bdf8" stroke-width="3" stroke-dasharray="4,4" style="display:none;" />
        <!-- Dynamic Nodes Layer -->
        <g id="nodes-layer"></g>
      </svg>

      <div class="legend-bar">
        <div class="legend-item"><div class="legend-line line-succ"></div> <span>🟢 Success Port (Drag wire to link)</span></div>
        <div class="legend-item"><div class="legend-line line-fail"></div> <span>🔴 Failure/ELSE Port (Drag wire to link)</span></div>
      </div>
    </div>

    <!-- Right Slide-Over Inspector / Property Editor -->
    <div id="inspector-shelf">
      <div class="inspector-title">
        <span id="inspect-node-title">Step Inspector</span>
        <button class="btn btn-danger" style="padding: 2px 8px;" onclick="deleteSelectedNode()">🗑️</button>
      </div>

      <div id="inspect-empty" style="color: var(--text-muted); font-size: 0.85rem; padding: 20px 0;">
        👈 Select any step node on the canvas to inspect and edit its properties.
      </div>

      <div id="inspect-form" style="display: none; flex-direction: column; gap: 12px;">
        <div class="prop-group">
          <label class="prop-label">Description</label>
          <input type="text" id="prop-desc" oninput="updateSelectedProp('description', this.value)" />
        </div>

        <div class="prop-group">
          <label class="prop-label">Click Type</label>
          <select id="prop-click-type" onchange="updateSelectedProp('click_type', this.value)">
            <option value="click">🖱️ Click</option>
            <option value="double_click">🖱️ Double Click</option>
            <option value="press_hold">⏱️ Press & Hold</option>
            <option value="drag">🔄 Camera Drag</option>
            <option value="none">👁️ None (Pure Check/Wait)</option>
            <option value="zoom_out">🔍 Zoom Out</option>
            <option value="read_loot">💰 Read Loot</option>
            <option value="raid_loot_read">⚔️ Read Raid Loot</option>
            <option value="base_scan">🏰 Base Scan</option>
            <option value="read_home_storage">🏠 Read Home Storage</option>
            <option value="capacity_trigger">📦 Capacity Limit Trigger</option>
            <option value="find_wall_gold">🪙 Find Cheapest Wall (Gold)</option>
            <option value="find_wall_elixir">🧪 Find Cheapest Wall (Elixir)</option>
            <option value="raid_decision">⚔️ Raid Decision Engine</option>
            <option value="hotkey">⌨️ Custom Hotkey</option>
          </select>
        </div>

        <div class="prop-group">
          <label class="prop-label">Coordinates (X, Y)</label>
          <div class="prop-row">
            <input type="number" id="prop-x" placeholder="X" oninput="updateSelectedProp('x', parseInt(this.value)||0)" />
            <input type="number" id="prop-y" placeholder="Y" oninput="updateSelectedProp('y', parseInt(this.value)||0)" />
          </div>
        </div>

        <div class="prop-group">
          <label class="prop-label">Timing (Delay to Next / Wait Timeout)</label>
          <div class="prop-row">
            <input type="number" step="0.1" id="prop-delay" placeholder="Delay (s)" oninput="updateSelectedProp('delay_to_next', parseFloat(this.value)||0.5)" />
            <input type="number" step="0.5" id="prop-timeout" placeholder="Timeout (s)" oninput="updateSelectedProp('wait_timeout', parseFloat(this.value)||0.0)" />
          </div>
        </div>

        <div class="prop-group" style="background: rgba(0,0,0,0.2); padding: 8px; border-radius: 6px;">
          <div style="display: flex; justify-content: space-between; align-items: center;">
            <label class="prop-label">Pixel Vision Verification</label>
            <input type="checkbox" id="prop-has-pixel" onchange="togglePixelCheck(this.checked)" />
          </div>
          <div id="pixel-fields" style="display: none; flex-direction: column; gap: 6px; margin-top: 6px;">
            <div class="prop-row">
              <input type="text" id="prop-rgb" placeholder="255, 200, 14" oninput="updatePixelColor(this.value)" />
              <input type="number" id="prop-tol" placeholder="Tol" style="width: 60px;" oninput="updateSelectedProp('pixel_tolerance', parseInt(this.value)||30)" />
            </div>
          </div>
        </div>

        <div class="prop-group">
          <label class="prop-label">Wire Link Destinations</label>
          <div style="display: flex; flex-direction: column; gap: 6px;">
            <div class="port-badge port-succ">🟢 Success: <span id="link-succ-info" style="margin-left: 4px;">➔ Step +1</span></div>
            <div class="port-badge port-fail">🔴 Failure: <span id="link-fail-info" style="margin-left: 4px;">➔ Step +1</span></div>
          </div>
        </div>
      </div>
    </div>
  </section>

  <!-- TAB 2: Step Simulator (Mimic Data) -->
  <section id="sim-hud-layer" style="display: none; position: absolute; top: 50px; left: 20px; z-index: 50;">
    <div style="background: rgba(19, 29, 49, 0.95); padding: 8px 14px; border-radius: 8px; border: 1px solid var(--accent-blue); display: flex; gap: 8px; align-items: center;">
      <button class="btn btn-success" id="sim-btn" onclick="toggleSim()">▶️ Start Simulation</button>
      <button class="btn" onclick="stepSimNext()">⏭️ Step</button>
      <button class="btn" onclick="resetSim()">🔄 Reset</button>
      <span id="sim-crumb" style="font-size: 0.82rem; font-family: monospace; color: var(--accent-amber); margin-left: 8px;">Step #1</span>
    </div>
  </section>

  <!-- Branch Decision Modal HUD -->
  <div class="branch-modal-overlay" id="branch-modal">
    <div class="branch-card">
      <h3 id="branch-title">🔀 Branch Condition (Mimic Data)</h3>
      <p id="branch-desc" style="color: var(--text-muted); font-size: 0.88rem; margin: 8px 0 16px;">Choose screen outcome to simulate:</p>
      <div class="branch-choices">
        <button class="choice-btn choice-succ" onclick="resolveBranchChoice('success')">
          <div>
            <div>🟢 Condition Met / Success</div>
            <div style="font-size: 0.78rem; font-weight: normal; color: var(--text-muted);" id="modal-succ-tgt">Follow Success Wire</div>
          </div>
          <span>➔</span>
        </button>
        <button class="choice-btn choice-fail" onclick="resolveBranchChoice('failure')">
          <div>
            <div>🔴 Condition Failed / ELSE</div>
            <div style="font-size: 0.78rem; font-weight: normal; color: var(--text-muted);" id="modal-fail-tgt">Follow Failure Wire</div>
          </div>
          <span>➔</span>
        </button>
      </div>
    </div>
  </div>

  <!-- Loop Alert Banner -->
  <div class="loop-alert" id="sim-loop-alert">
    <div>
      <strong>🚨 INFINITE LOOP DETECTED!</strong>
      <div id="loop-detail-text" style="font-size: 0.8rem; margin-top: 2px;"></div>
    </div>
    <button class="btn btn-primary" onclick="dismissLoop()">Keep Stepping</button>
    <button class="btn btn-danger" onclick="breakSimLoop()">Break Loop</button>
  </div>

  <!-- TAB 3: Security Bot Pane -->
  <section id="security-pane">
    <div style="display: flex; justify-content: space-between; align-items: center;">
      <div>
        <h2>🛡️ Security Bot Audit & Flaw Scanner</h2>
        <p style="color: var(--text-muted); font-size: 0.85rem;">Automatically detects infinite loops, unbounded retries, dead-ends, and applies 1-click self-healing repairs.</p>
      </div>
      <div style="display: flex; gap: 8px;">
        <button class="btn btn-primary" onclick="exportAuditReport()">💾 Save Error Report</button>
        <button class="btn btn-success" onclick="runSecurityAudit()">⚡ Re-Scan Now</button>
      </div>
    </div>
    <div class="flaws-grid" id="flaws-container"></div>
  </section>

  <!-- TAB 4: Compare Pane -->
  <section id="compare-pane">
    <div style="display: flex; align-items: center; gap: 12px; background: var(--bg-secondary); padding: 10px 14px; border-radius: 8px;">
      <label style="font-size: 0.85rem; font-weight: 600;">Script A:</label>
      <select id="cmp-a" onchange="runComparison()"></select>
      <span style="font-weight: 700; color: var(--accent-blue);">VS</span>
      <label style="font-size: 0.85rem; font-weight: 600;">Script B:</label>
      <select id="cmp-b" onchange="runComparison()"></select>
      <div id="cmp-metrics-bar" style="margin-left: auto; display: flex; gap: 10px;"></div>
    </div>
    <div style="flex: 1; overflow: auto; background: var(--bg-secondary); border-radius: 8px; padding: 12px;">
      <table style="width: 100%; border-collapse: collapse; font-size: 0.82rem;">
        <thead>
          <tr style="border-bottom: 2px solid var(--border-color); color: var(--text-muted); text-align: left;">
            <th style="padding: 8px;">Step</th>
            <th>Status</th>
            <th>Script A Operation</th>
            <th>Script B Operation</th>
            <th>Parameter Differences</th>
          </tr>
        </thead>
        <tbody id="diff-tbody"></tbody>
      </table>
    </div>
  </section>
</main>

<script>
// Shared HTML escaping utility
function escapeHtml(str) {
  if (str === null || str === undefined) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

// State Management
let currentFilename = "";
let currentSequence = { actions: [] };
let nodePositions = {};
let selectedNodeId = null;
let zoomLevel = 1.0;
let panOffset = { x: 50, y: 50 };

// Wire Dragging State
let isConnecting = false;
let connectStart = { nodeId: null, type: null, x: 0, y: 0 };

// Canvas Panning State
let isPanning = false;
let panStart = { x: 0, y: 0, scrollLeft: 0, scrollTop: 0 };

// Simulator State
let simRunning = false;
let simStep = 1;
let simHistory = [];
let simWaiting = false;

// Initialize
async function init() {
  const res = await fetch('/api/sequences');
  const files = await res.json();
  const sel = document.getElementById('active-seq-select');
  const ca = document.getElementById('cmp-a');
  const cb = document.getElementById('cmp-b');
  sel.innerHTML = ''; ca.innerHTML = ''; cb.innerHTML = '';

  files.forEach(f => {
    sel.innerHTML += `<option value="${f}">${f}</option>`;
    ca.innerHTML += `<option value="${f}">${f}</option>`;
    cb.innerHTML += `<option value="${f}">${f}</option>`;
  });

  if (files.length > 0) {
    currentFilename = files[0];
    loadSequenceFile(currentFilename);
    if (files.length > 1) cb.selectedIndex = 1;
  }
}

async function loadSequenceFile(name) {
  currentFilename = name;
  const res = await fetch(`/api/sequence?name=${encodeURIComponent(name)}`);
  currentSequence = await res.json();
  if (!currentSequence.actions) currentSequence.actions = [];

  // Generate initial node positions if not present
  nodePositions = {};
  autoLayoutNodes();
  runSecurityAudit();
}

// ── Auto-Layout Engine ──
function autoLayoutNodes() {
  const actions = currentSequence.actions || [];
  const cols = Math.min(4, Math.max(2, Math.ceil(Math.sqrt(actions.length))));
  const nodeW = 210, nodeH = 100, gapX = 70, gapY = 60;

  actions.forEach((act, idx) => {
    const col = idx % cols;
    const row = Math.floor(idx / cols);
    nodePositions[idx + 1] = {
      x: 60 + col * (nodeW + gapX),
      y: 60 + row * (nodeH + gapY)
    };
  });
  renderCanvas();
}

// ── Render SVG Node-Based n8n Canvas ──
function renderCanvas() {
  const actions = currentSequence.actions || [];
  document.getElementById('canvas-info').innerText = `Total Steps: ${actions.length}`;

  const svgEl = document.getElementById('canvas-svg');
  const allPositions = Object.values(nodePositions);
  const maxX = allPositions.length ? Math.max(...allPositions.map(p => p.x + 280)) : 1600;
  const maxY = allPositions.length ? Math.max(...allPositions.map(p => p.y + 200)) : 1200;
  svgEl.style.width = `${Math.max(1600, maxX)}px`;
  svgEl.style.height = `${Math.max(1200, maxY)}px`;

  const nodesLayer = document.getElementById('nodes-layer');
  const wiresLayer = document.getElementById('wires-layer');
  nodesLayer.innerHTML = '';
  wiresLayer.innerHTML = '';

  const nodeW = 210, nodeH = 95;

  // 1. Draw Wires (🟢 Success & 🔴 Failure)
  actions.forEach((act, idx) => {
    const fromId = idx + 1;
    const p1 = nodePositions[fromId];
    if (!p1) return;

    // Success Wire
    let succTarget = fromId + 1;
    if (act.on_success === 'jump') succTarget = act.jump_target;
    else if (act.on_success === 'restart') succTarget = 1;
    else if (act.on_success === 'stop') succTarget = -1;

    if (succTarget > 0 && nodePositions[succTarget]) {
      const p2 = nodePositions[succTarget];
      const startX = p1.x + nodeW;
      const startY = p1.y + 35;
      const endX = p2.x;
      const endY = p2.y + 40;
      wiresLayer.appendChild(createWirePath(startX, startY, endX, endY, '#22c55e', false, fromId, 'success'));
    }

    // Failure Wire
    let failTarget = null;
    if (act.on_failure === 'jump') failTarget = act.fail_jump_target;
    else if (act.on_failure === 'wait_retry' && act.wait_timeout > 0 && act.timeout_action === 'jump') failTarget = act.fail_jump_target;

    if (failTarget && failTarget > 0 && nodePositions[failTarget]) {
      const p2 = nodePositions[failTarget];
      const startX = p1.x + nodeW;
      const startY = p1.y + 70;
      const endX = p2.x;
      const endY = p2.y + 55;
      wiresLayer.appendChild(createWirePath(startX, startY, endX, endY, '#ef4444', true, fromId, 'failure'));
    }
  });

  // 2. Draw Nodes
  actions.forEach((act, idx) => {
    const id = idx + 1;
    const pos = nodePositions[id] || { x: 50, y: 50 };
    const isSelected = selectedNodeId === id;
    const isSimCurrent = simRunning && simStep === id;

    const g = document.createElementNS("http://www.w3.org/2000/svg", "g");
    g.setAttribute("class", `n8n-node ${isSelected ? 'active' : ''}`);
    g.setAttribute("transform", `translate(${pos.x}, ${pos.y})`);

    let borderCol = isSelected ? '#f59e0b' : (isSimCurrent ? '#38bdf8' : '#27354f');
    let glow = isSimCurrent ? 'filter: drop-shadow(0 0 10px #38bdf8);' : '';

    g.innerHTML = `
      <rect class="node-body" width="${nodeW}" height="${nodeH}" rx="8" fill="#182236" stroke="${borderCol}" stroke-width="${isSelected || isSimCurrent ? 3 : 1.5}" style="${glow}" />
      <rect x="0" y="0" width="38" height="22" rx="4" fill="#0f172a" />
      <text x="7" y="15" fill="#38bdf8" font-size="11" font-weight="700">#${id}</text>
      <text x="46" y="16" fill="#94a3b8" font-size="10" font-weight="600">${escapeHtml((act.click_type || 'click').toUpperCase())}</text>
      <text x="10" y="42" fill="#f8fafc" font-size="12" font-weight="600">${escapeHtml((act.description || 'Step ' + id).substr(0, 24))}</text>
      <text x="10" y="64" fill="#64748b" font-size="10">(${act.x || 0}, ${act.y || 0}) | Wait: ${act.delay_to_next || 0.5}s</text>
      <text x="10" y="82" fill="${act.on_success === 'jump' ? '#22c55e' : '#64748b'}" font-size="9">🟢 Succ: #${act.on_success === 'jump' ? act.jump_target : act.on_success}</text>
      <text x="110" y="82" fill="${act.on_failure === 'jump' ? '#ef4444' : '#64748b'}" font-size="9">🔴 Fail: #${act.on_failure === 'jump' ? act.fail_jump_target : act.on_failure}</text>

      <!-- Input Handle (Left) -->
      <circle cx="0" cy="45" r="6" fill="#38bdf8" stroke="#0b1120" stroke-width="2" />

      <!-- Success Handle (Right) -->
      <circle class="port-handle" cx="${nodeW}" cy="35" r="7" fill="#22c55e" stroke="#0b1120" stroke-width="2" onmousedown="startConnecting(event, ${id}, 'success')" />

      <!-- Failure Handle (Right-Bottom) -->
      <circle class="port-handle" cx="${nodeW}" cy="70" r="7" fill="#ef4444" stroke="#0b1120" stroke-width="2" onmousedown="startConnecting(event, ${id}, 'failure')" />
    `;

    // Drag node event
    g.onmousedown = (e) => onNodeMouseDown(e, id);
    nodesLayer.appendChild(g);
  });
}

function createWirePath(x1, y1, x2, y2, color, isDashed, fromId, type) {
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  const dx = x2 - x1;
  const dy = y2 - y1;
  const mx = (x1 + x2) / 2 + (dy > 0 ? 25 : -25);
  const my = (y1 + y2) / 2 + (dx > 0 ? -25 : 25);
  path.setAttribute("class", "wire-curve");
  path.setAttribute("d", `M ${x1} ${y1} Q ${mx} ${my} ${x2} ${y2}`);
  path.setAttribute("stroke", color);
  path.setAttribute("stroke-width", "2.5");
  if (isDashed) path.setAttribute("stroke-dasharray", "4,4");
  path.setAttribute("marker-end", color === '#22c55e' ? "url(#arrow-succ)" : "url(#arrow-fail)");

  path.onclick = (e) => {
    e.stopPropagation();
    if (confirm(`Sever ${type} wire from Step #${fromId}?`)) {
      const act = currentSequence.actions[fromId - 1];
      if (type === 'success') {
        act.on_success = 'next';
      } else {
        if (act.on_failure === 'wait_retry') {
          act.timeout_action = 'next';
        } else {
          act.on_failure = 'skip';
        }
      }
      renderCanvas();
    }
  };
  return path;
}

// ── Interactive Wire Dragging & Snapping ──
function startConnecting(e, fromId, type) {
  e.stopPropagation();
  isConnecting = true;
  const p = nodePositions[fromId];
  connectStart = {
    nodeId: fromId, type: type,
    x: p.x + 210, y: p.y + (type === 'success' ? 35 : 70)
  };
  const temp = document.getElementById('temp-wire');
  temp.style.display = 'block';

  window.onmousemove = onWireMouseMove;
  window.onmouseup = onWireMouseUp;
}

function onWireMouseMove(e) {
  if (!isConnecting) return;
  const rect = document.getElementById('canvas-svg').getBoundingClientRect();
  const mx = (e.clientX - rect.left) / zoomLevel;
  const my = (e.clientY - rect.top) / zoomLevel;
  const temp = document.getElementById('temp-wire');
  temp.setAttribute("d", `M ${connectStart.x} ${connectStart.y} L ${mx} ${my}`);
}

function onWireMouseUp(e) {
  if (!isConnecting) return;
  isConnecting = false;
  document.getElementById('temp-wire').style.display = 'none';
  window.onmousemove = null;
  window.onmouseup = null;

  // Detect which node's input handle was dropped on
  const rect = document.getElementById('canvas-svg').getBoundingClientRect();
  const mx = (e.clientX - rect.left) / zoomLevel;
  const my = (e.clientY - rect.top) / zoomLevel;

  let targetId = null;
  Object.keys(nodePositions).forEach(id => {
    const p = nodePositions[id];
    if (Math.hypot(mx - p.x, my - (p.y + 45)) < 30) {
      targetId = parseInt(id);
    }
  });

  if (targetId && targetId !== connectStart.nodeId) {
    const act = currentSequence.actions[connectStart.nodeId - 1];
    if (connectStart.type === 'success') {
      act.on_success = 'jump';
      act.jump_target = targetId;
    } else {
      if (act.on_failure === 'wait_retry' && act.wait_timeout > 0) {
        act.timeout_action = 'jump';
        act.fail_jump_target = targetId;
      } else {
        act.on_failure = 'jump';
        act.fail_jump_target = targetId;
      }
    }
    renderCanvas();
    if (selectedNodeId === connectStart.nodeId) inspectNode(connectStart.nodeId);
  }
}

// ── Draggable Nodes & Pan ──
let draggedNodeId = null;
let dragOffset = { x: 0, y: 0 };

function onNodeMouseDown(e, id) {
  if (e.target.classList.contains('port-handle')) return;
  e.stopPropagation();
  draggedNodeId = id;
  selectedNodeId = id;
  const p = nodePositions[id];
  dragOffset = { x: (e.clientX / zoomLevel) - p.x, y: (e.clientY / zoomLevel) - p.y };
  inspectNode(id);
  renderCanvas();

  window.onmousemove = onNodeMouseMove;
  window.onmouseup = onNodeMouseUp;
}

function onNodeMouseMove(e) {
  if (!draggedNodeId) return;
  nodePositions[draggedNodeId] = {
    x: Math.max(10, Math.round((e.clientX / zoomLevel) - dragOffset.x)),
    y: Math.max(10, Math.round((e.clientY / zoomLevel) - dragOffset.y))
  };
  renderCanvas();
}

function onNodeMouseUp() {
  draggedNodeId = null;
  window.onmousemove = null;
  window.onmouseup = null;
}

function onCanvasMouseDown(e) {
  if (e.target.closest('.n8n-node') || e.target.closest('.port-handle') || e.target.closest('.wire-curve')) return;
  selectedNodeId = null;
  document.getElementById('inspect-empty').style.display = 'block';
  document.getElementById('inspect-form').style.display = 'none';
  renderCanvas();

  // Canvas Drag Pan
  isPanning = true;
  const wrap = document.getElementById('canvas-wrapper');
  panStart = { x: e.clientX, y: e.clientY, scrollLeft: wrap.scrollLeft, scrollTop: wrap.scrollTop };
  window.onmousemove = onCanvasMouseMove;
  window.onmouseup = onCanvasMouseUp;
}

function onCanvasMouseMove(e) {
  if (!isPanning) return;
  const wrap = document.getElementById('canvas-wrapper');
  wrap.scrollLeft = panStart.scrollLeft - (e.clientX - panStart.x);
  wrap.scrollTop = panStart.scrollTop - (e.clientY - panStart.y);
}

function onCanvasMouseUp() {
  isPanning = false;
  window.onmousemove = null;
  window.onmouseup = null;
}

// ── Inspector & Property Updating ──
function inspectNode(id) {
  const act = currentSequence.actions[id - 1];
  if (!act) return;

  document.getElementById('inspect-empty').style.display = 'none';
  document.getElementById('inspect-form').style.display = 'flex';
  document.getElementById('inspect-node-title').innerText = `Step #${id} Properties`;

  document.getElementById('prop-desc').value = act.description || `Step #${id}`;
  let ctype = act.click_type || 'click';
  if (ctype === 'left') ctype = 'click';
  if (ctype === 'double') ctype = 'double_click';
  document.getElementById('prop-click-type').value = ctype;
  document.getElementById('prop-x').value = act.x || 0;
  document.getElementById('prop-y').value = act.y || 0;
  document.getElementById('prop-delay').value = act.delay_to_next || 0.5;
  document.getElementById('prop-timeout').value = act.wait_timeout || 0.0;

  const hasPix = !!(act.check_pixel && act.reference_color);
  document.getElementById('prop-has-pixel').checked = hasPix;
  document.getElementById('pixel-fields').style.display = hasPix ? 'flex' : 'none';
  if (hasPix) {
    document.getElementById('prop-rgb').value = act.reference_color.join(', ');
    document.getElementById('prop-tol').value = act.pixel_tolerance || 30;
  }

  document.getElementById('link-succ-info').innerText = act.on_success === 'jump' ? `➔ Step #${act.jump_target}` : act.on_success;
  document.getElementById('link-fail-info').innerText = act.on_failure === 'jump' ? `➔ Step #${act.fail_jump_target}` : act.on_failure;
}

function updateSelectedProp(key, value) {
  if (!selectedNodeId) return;
  currentSequence.actions[selectedNodeId - 1][key] = value;
  renderCanvas();
}

function togglePixelCheck(enabled) {
  if (!selectedNodeId) return;
  const act = currentSequence.actions[selectedNodeId - 1];
  act.check_pixel = enabled;
  if (enabled && !act.reference_color) act.reference_color = [255, 200, 14];
  document.getElementById('pixel-fields').style.display = enabled ? 'flex' : 'none';
  renderCanvas();
}

function updatePixelColor(val) {
  if (!selectedNodeId) return;
  const parts = val.split(',').map(s => parseInt(s.trim())).filter(n => !isNaN(n));
  if (parts.length === 3) {
    currentSequence.actions[selectedNodeId - 1].reference_color = parts;
    renderCanvas();
  }
}

// ── Palette Add Node ──
function addNewNode(type) {
  const actions = currentSequence.actions || [];
  const newId = actions.length + 1;
  const defaultAction = {
    x: 500, y: 500, delay_to_next: 1.0, click_type: type,
    description: `New ${type.toUpperCase()}`,
    on_success: "next", jump_target: 1,
    on_failure: "skip", fail_jump_target: 1,
    check_pixel: type === 'pixel_check',
    reference_color: type === 'pixel_check' ? [255, 200, 14] : null,
    wait_timeout: type === 'pixel_check' ? 10.0 : 0.0,
    timeout_action: "jump"
  };

  actions.push(defaultAction);
  nodePositions[newId] = { x: 100 + (newId % 3) * 220, y: 100 + Math.floor(newId / 3) * 120 };
  selectedNodeId = newId;
  renderCanvas();
  inspectNode(newId);
}

function deleteSelectedNode() {
  if (!selectedNodeId) return;
  if (!confirm(`Delete Step #${selectedNodeId}?`)) return;
  const delIdx = selectedNodeId;
  currentSequence.actions.splice(delIdx - 1, 1);
  const total = currentSequence.actions.length;

  // Smart jump adjustment: only adjust actions that actually use jump
  currentSequence.actions.forEach(act => {
    if (act.on_success === 'jump') {
      if (act.jump_target === delIdx) {
        act.jump_target = Math.min(total, delIdx);
      } else if (act.jump_target > delIdx) {
        act.jump_target -= 1;
      }
    }
    const hasTimeoutJump = (act.on_failure === 'wait_retry' && act.wait_timeout > 0 && act.timeout_action === 'jump');
    if (act.on_failure === 'jump' || hasTimeoutJump) {
      if (act.fail_jump_target === delIdx) {
        act.fail_jump_target = Math.min(total, delIdx);
      } else if (act.fail_jump_target > delIdx) {
        act.fail_jump_target -= 1;
      }
    }
  });

  selectedNodeId = null;
  autoLayoutNodes();
}

// ── Sequence Management ──
async function saveActiveSequence() {
  const name = prompt("Save sequence as:", currentFilename || "new_sequence.json");
  if (!name) return;

  const res = await fetch('/api/save_sequence', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ filename: name, data: currentSequence })
  });
  const data = await res.json();
  if (data.success) {
    alert(`✅ Sequence "${name}" saved successfully!`);
    init();
  }
}

function createNewSequence() {
  if (!confirm("Create a new blank sequence?")) return;
  currentFilename = "new_sequence.json";
  currentSequence = { actions: [] };
  addNewNode('click');
}

// ── Simulator (Mimic Data) ──
function switchView(tab) {
  document.querySelectorAll('.nav-tab').forEach(b => b.classList.remove('active'));
  document.getElementById('studio-pane').style.display = 'none';
  document.getElementById('sim-hud-layer').style.display = 'none';
  document.getElementById('security-pane').style.display = 'none';
  document.getElementById('compare-pane').style.display = 'none';

  if (tab === 'studio') {
    document.querySelectorAll('.nav-tab')[0].classList.add('active');
    document.getElementById('studio-pane').style.display = 'flex';
  } else if (tab === 'sim') {
    document.querySelectorAll('.nav-tab')[1].classList.add('active');
    document.getElementById('studio-pane').style.display = 'flex';
    document.getElementById('sim-hud-layer').style.display = 'flex';
  } else if (tab === 'sec') {
    document.querySelectorAll('.nav-tab')[2].classList.add('active');
    document.getElementById('security-pane').style.display = 'flex';
    runSecurityAudit();
  } else if (tab === 'cmp') {
    document.querySelectorAll('.nav-tab')[3].classList.add('active');
    document.getElementById('compare-pane').style.display = 'flex';
    runComparison();
  }
}

function toggleSim() {
  if (simRunning) {
    simRunning = false;
    document.getElementById('sim-btn').innerText = '▶️ Resume';
  } else {
    simRunning = true;
    document.getElementById('sim-btn').innerText = '⏸️ Pause';
    if (simHistory.length === 0) {
      simStep = 1;
      simHistory = [1];
    }
    stepSimNext();
  }
  renderCanvas();
}

function resetSim() {
  simRunning = false;
  simHistory = [];
  simStep = 1;
  document.getElementById('sim-btn').innerText = '▶️ Start Sim';
  document.getElementById('branch-modal').style.display = 'none';
  document.getElementById('sim-loop-alert').style.display = 'none';
  document.getElementById('sim-crumb').innerText = 'Step #1';
  renderCanvas();
}

function stepSimNext() {
  if (simWaiting) return;
  const act = currentSequence.actions[simStep - 1];
  if (!act) {
    simRunning = false;
    document.getElementById('sim-btn').innerText = '▶️ Start';
    return;
  }

  // Branch condition check
  const isBranch = !!(act.check_pixel || act.on_success === 'jump' || act.on_failure === 'jump' || (act.click_type && act.click_type.includes('trigger')));
  if (isBranch) {
    simWaiting = true;
    document.getElementById('branch-title').innerText = `🔀 Step #${simStep}: ${escapeHtml(act.description || 'Condition')}`;
    let succDesc = 'Step +1';
    if (act.on_success === 'jump') succDesc = `Jump ➔ Step #${act.jump_target}`;
    else if (act.on_success === 'restart') succDesc = 'Restart ➔ Step #1';
    else if (act.on_success === 'stop') succDesc = 'Stop Execution';
    document.getElementById('modal-succ-tgt').innerText = succDesc;

    let failDesc = 'Skip/Retry';
    if (act.on_failure === 'jump') failDesc = `ELSE: Jump ➔ Step #${act.fail_jump_target}`;
    else if (act.on_failure === 'wait_retry' && act.wait_timeout > 0) {
      if (act.timeout_action === 'jump') failDesc = `Timeout Jump ➔ Step #${act.fail_jump_target}`;
      else if (act.timeout_action === 'restart') failDesc = 'Timeout ➔ Restart Step #1';
      else if (act.timeout_action === 'stop') failDesc = 'Timeout ➔ Stop Execution';
    } else if (act.on_failure === 'stop') failDesc = 'Stop Execution';
    document.getElementById('modal-fail-tgt').innerText = failDesc;

    document.getElementById('branch-modal').style.display = 'flex';
    return;
  }

  resolveBranchChoice('success');
}

function resolveBranchChoice(choice) {
  document.getElementById('branch-modal').style.display = 'none';
  simWaiting = false;

  const act = currentSequence.actions[simStep - 1];
  let next = simStep + 1;

  if (choice === 'success') {
    if (act.on_success === 'jump') next = act.jump_target;
    else if (act.on_success === 'restart') next = 1;
    else if (act.on_success === 'stop') {
      simRunning = false;
      document.getElementById('sim-btn').innerText = '▶️ Start Sim';
      document.getElementById('sim-crumb').innerText += ' ➔ [STOP]';
      renderCanvas();
      return;
    }
    else next = simStep + 1;
  } else {
    if (act.on_failure === 'jump') next = act.fail_jump_target;
    else if (act.on_failure === 'wait_retry' && act.wait_timeout > 0) {
      if (act.timeout_action === 'jump') next = act.fail_jump_target;
      else if (act.timeout_action === 'restart') next = 1;
      else if (act.timeout_action === 'stop') {
        simRunning = false;
        document.getElementById('sim-btn').innerText = '▶️ Start Sim';
        document.getElementById('sim-crumb').innerText += ' ➔ [STOP]';
        renderCanvas();
        return;
      }
      else next = simStep + 1;
    }
    else if (act.on_failure === 'stop') {
      simRunning = false;
      document.getElementById('sim-btn').innerText = '▶️ Start Sim';
      document.getElementById('sim-crumb').innerText += ' ➔ [STOP]';
      renderCanvas();
      return;
    }
    else next = simStep + 1;
  }

  if (next > currentSequence.actions.length) next = 1;

  simStep = next;
  simHistory.push(simStep);
  document.getElementById('sim-crumb').innerText = simHistory.map(s => '#' + s).slice(-6).join(' ➔ ');

  // Loop Cycle Detection
  const cycle = detectCycle(simHistory);
  if (cycle.detected) {
    document.getElementById('loop-detail-text').innerText = `Cycle: ${cycle.cycle.map(s => '#' + s).join(' ➔ ')} (Repeated ${cycle.repeats} times)`;
    document.getElementById('sim-loop-alert').style.display = 'flex';
    simRunning = false;
    document.getElementById('sim-btn').innerText = '▶️ Resume';
  }

  renderCanvas();
}

function dismissLoop() { document.getElementById('sim-loop-alert').style.display = 'none'; }
function breakSimLoop() {
  dismissLoop();
  simStep = Math.min(currentSequence.actions.length, simStep + 1);
  simHistory.push(simStep);
  renderCanvas();
}

function detectCycle(h, minR = 2) {
  const n = h.length;
  for (let l = 1; l <= Math.floor(n / minR); l++) {
    const cand = h.slice(-l);
    let r = 0, idx = n;
    while (idx >= l && h.slice(idx - l, idx).every((v, i) => v === cand[i])) {
      r++; idx -= l;
      if (r >= minR) return { detected: true, cycle: cand, length: l, repeats: r };
    }
  }
  return { detected: false };
}

// ── Security Bot Audit ──
async function runSecurityAudit() {
  const res = await fetch(`/api/analyze?name=${encodeURIComponent(currentFilename)}`);
  const data = await res.json();
  const flaws = data.flaws || [];
  document.getElementById('flaw-count').innerText = flaws.length;

  const container = document.getElementById('flaws-container');
  if (flaws.length === 0) {
    container.innerHTML = `<div style="grid-column: 1/-1; padding: 30px; text-align: center; background: #1c273e; border-radius: 8px; border: 1px solid #22c55e;"><h3>✅ Zero Flaws Detected!</h3><p style="color: var(--text-muted); margin-top: 4px;">Sequence structure is clean and robust.</p></div>`;
    return;
  }

  let html = '';
  flaws.forEach((f, idx) => {
    html += `
      <div class="flaw-card ${escapeHtml(f.severity)}">
        <div>
          <span style="font-size: 0.72rem; font-weight: 700; color: ${f.severity==='CRITICAL'?'#f87171':'#fbbf24'};">${escapeHtml(f.severity)}</span>
          <h4 style="margin: 4px 0;">${escapeHtml(f.title)}</h4>
          <p style="font-size: 0.82rem; color: var(--text-muted);">${escapeHtml(f.message)}</p>
        </div>
        ${f.fix ? `<button class="btn btn-primary" style="font-size: 0.8rem;" onclick="applyAutoFix(${idx})">🛠️ Self-Heal: ${escapeHtml(f.fix.label)}</button>` : ''}
      </div>
    `;
  });
  container.innerHTML = html;
}

async function applyAutoFix(flawIdx) {
  const res = await fetch('/api/fix', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ sequence_name: currentFilename, flaw_index: flawIdx, actions: currentSequence.actions })
  });
  const data = await res.json();
  if (data.success) {
    if (data.actions) currentSequence.actions = data.actions;
    alert("✅ Self-Healing fix applied!");
    renderCanvas();
    runSecurityAudit();
  }
}

async function exportAuditReport() {
  const res = await fetch('/api/export_report', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ sequence_name: currentFilename })
  });
  const data = await res.json();
  if (data.success) alert(`💾 Report saved to:\n${data.file_path}`);
}

// ── Comparison ──
async function runComparison() {
  const a = document.getElementById('cmp-a').value;
  const b = document.getElementById('cmp-b').value;
  if (!a || !b) return;

  const res = await fetch(`/api/diff?scriptA=${encodeURIComponent(a)}&scriptB=${encodeURIComponent(b)}`);
  const data = await res.json();
  const m = data.metrics;

  document.getElementById('cmp-metrics-bar').innerHTML = `
    <span style="font-size: 0.8rem;">A: <strong>${m.total_a}</strong> | B: <strong>${m.total_b}</strong> | <strong style="color: #22c55e;">+${m.added}</strong> | <strong style="color: #ef4444;">-${m.removed}</strong> | <strong style="color: #f59e0b;">~${m.modified}</strong></span>
  `;

  const tbody = document.getElementById('diff-tbody');
  tbody.innerHTML = '';
  data.diff_rows.forEach(r => {
    let bg = r.status === 'added' ? 'rgba(34,197,94,0.1)' : (r.status === 'removed' ? 'rgba(239,68,68,0.1)' : (r.status === 'modified' ? 'rgba(245,158,11,0.1)' : 'transparent'));
    const descA = r.step_a ? `#${r.step}: ${escapeHtml(r.step_a.description||r.step_a.click_type)} (${r.step_a.x},${r.step_a.y})` : '—';
    const descB = r.step_b ? `#${r.step}: ${escapeHtml(r.step_b.description||r.step_b.click_type)} (${r.step_b.x},${r.step_b.y})` : '—';
    const changesHtml = (r.changes || []).map(c => escapeHtml(c)).join('<br>');
    tbody.innerHTML += `
      <tr style="background: ${bg}; border-bottom: 1px solid var(--border-color);">
        <td style="padding: 8px;"><strong>#${r.step}</strong></td>
        <td>${escapeHtml(r.status.toUpperCase())}</td>
        <td>${descA}</td>
        <td>${descB}</td>
        <td style="font-family: monospace; font-size: 0.78rem;">${changesHtml}</td>
      </tr>
    `;
  });
}

function zoomCanvas(factor) {
  zoomLevel = Math.max(0.4, Math.min(2.5, zoomLevel * factor));
  document.getElementById('canvas-svg').style.transform = `scale(${zoomLevel})`;
  document.getElementById('canvas-svg').style.transformOrigin = 'top left';
}

function resetZoom() {
  zoomLevel = 1.0;
  document.getElementById('canvas-svg').style.transform = `scale(1)`;
}

window.onload = init;
</script>
</body>
</html>
"""


# ── HTTP Server Request Handler ────────────────────────────────────────

class VisualizerHandler(BaseHTTPRequestHandler):

    def do_GET(self):
        url = urlparse(self.path)
        path = url.path
        params = parse_qs(url.query)

        if path == "/" or path == "/index.html":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(HTML_TEMPLATE.encode("utf-8"))

        elif path == "/api/sequences":
            files = []
            if os.path.exists(SEQUENCES_DIR):
                for f in sorted(os.listdir(SEQUENCES_DIR)):
                    if f.endswith(".json"):
                        files.append(f)
            self._send_json(files)

        elif path == "/api/sequence":
            name = params.get("name", [""])[0]
            fpath = os.path.join(SEQUENCES_DIR, os.path.basename(name))
            if os.path.exists(fpath):
                with open(fpath, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self._send_json(data)
            else:
                self._send_error(404, "File not found")

        elif path == "/api/analyze":
            name = params.get("name", [""])[0]
            fpath = os.path.join(SEQUENCES_DIR, os.path.basename(name))
            if os.path.exists(fpath):
                with open(fpath, "r", encoding="utf-8") as f:
                    data = json.load(f)
                actions = data.get("actions", [])
                analyzer = SequenceGraphAnalyzer(actions)
                flaws = analyzer.run_security_audit()
                self._send_json({
                    "graph": {
                        "nodes": analyzer.nodes,
                        "edges": analyzer.edges
                    },
                    "flaws": flaws
                })
            else:
                self._send_error(404, "File not found")

        elif path == "/api/diff":
            script_a = params.get("scriptA", [""])[0]
            script_b = params.get("scriptB", [""])[0]
            fpath_a = os.path.join(SEQUENCES_DIR, os.path.basename(script_a))
            fpath_b = os.path.join(SEQUENCES_DIR, os.path.basename(script_b))

            if os.path.exists(fpath_a) and os.path.exists(fpath_b):
                with open(fpath_a, "r", encoding="utf-8") as f:
                    data_a = json.load(f)
                with open(fpath_b, "r", encoding="utf-8") as f:
                    data_b = json.load(f)
                diff_res = ScriptComparator.compare(data_a.get("actions", []), data_b.get("actions", []))
                self._send_json(diff_res)
            else:
                self._send_error(404, "One or both scripts not found")
        else:
            self._send_error(404, "Endpoint not found")

    def do_POST(self):
        url = urlparse(self.path)
        path = url.path
        length = int(self.headers.get("Content-Length", 0))
        post_data = self.rfile.read(length) if length > 0 else b"{}"

        try:
            body = json.loads(post_data.decode("utf-8"))
        except Exception:
            body = {}

        if path == "/api/save_sequence":
            filename = body.get("filename", "")
            seq_data = body.get("data", {})
            if not filename.endswith(".json"):
                filename += ".json"
            os.makedirs(SEQUENCES_DIR, exist_ok=True)
            fpath = os.path.join(SEQUENCES_DIR, os.path.basename(filename))
            with open(fpath, "w", encoding="utf-8") as f:
                json.dump(seq_data, f, indent=2)
            self._send_json({"success": True, "filename": filename})

        elif path == "/api/fix":
            name = body.get("sequence_name")
            flaw_idx = body.get("flaw_index", -1)
            fpath = os.path.join(SEQUENCES_DIR, os.path.basename(name)) if name else None
            actions = body.get("actions")
            if actions is None and fpath and os.path.exists(fpath):
                with open(fpath, "r", encoding="utf-8") as f:
                    data = json.load(f)
                actions = data.get("actions", [])
            if actions is not None:
                analyzer = SequenceGraphAnalyzer(actions)
                analyzer.run_security_audit()
                success = analyzer.apply_auto_fix(flaw_idx)
                if success:
                    if fpath and os.path.exists(fpath):
                        with open(fpath, "r", encoding="utf-8") as f:
                            disk_data = json.load(f)
                        disk_data["actions"] = analyzer.actions
                        with open(fpath, "w", encoding="utf-8") as f:
                            json.dump(disk_data, f, indent=2)
                    self._send_json({"success": True, "actions": analyzer.actions})
                else:
                    self._send_json({"success": False, "error": "No auto-fix available"})
            else:
                self._send_error(404, "File not found or no actions provided")

        elif path == "/api/export_report":
            name = body.get("sequence_name", "sequence")
            fpath = os.path.join(SEQUENCES_DIR, os.path.basename(name))
            if os.path.exists(fpath):
                with open(fpath, "r", encoding="utf-8") as f:
                    data = json.load(f)
                analyzer = SequenceGraphAnalyzer(data.get("actions", []))
                flaws = analyzer.run_security_audit()

                os.makedirs(REPORTS_DIR, exist_ok=True)
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                report_file = os.path.join(REPORTS_DIR, f"audit_{os.path.splitext(name)[0]}_{timestamp}.txt")

                with open(report_file, "w", encoding="utf-8") as rf:
                    rf.write("======================================================================\n")
                    rf.write(f"🛡️ SECURITY BOT AUDIT REPORT — {name}\n")
                    rf.write(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
                    rf.write(f"Total Steps Analyzed: {len(data.get('actions', []))}\n")
                    rf.write(f"Flaws Detected: {len(flaws)}\n")
                    rf.write("======================================================================\n\n")

                    if not flaws:
                        rf.write("✅ ZERO FLAWS FOUND! Sequence is healthy.\n")
                    else:
                        for i, fl in enumerate(flaws, 1):
                            rf.write(f"[{i}] {fl['severity']} — {fl['title']}\n")
                            rf.write(f"    Step: #{fl['step']} ({fl.get('description', '')})\n")
                            rf.write(f"    Message: {fl['message']}\n")
                            if fl.get("fix"):
                                rf.write(f"    Suggested Auto-Fix: {fl['fix']['label']}\n")
                            rf.write("\n")

                self._send_json({"success": True, "file_path": report_file})
            else:
                self._send_error(404, "File not found")
        else:
            self._send_error(404, "Unknown POST endpoint")

    def _send_json(self, data: Any):
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode("utf-8"))

    def _send_error(self, code: int, msg: str):
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps({"error": msg}).encode("utf-8"))


# ── Launcher & Thread Manager ──────────────────────────────────────────

def get_free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port

def launch_server(port: int = 5055, auto_open: bool = True):
    try:
        server = HTTPServer(("127.0.0.1", port), VisualizerHandler)
    except OSError:
        port = get_free_port()
        server = HTTPServer(("127.0.0.1", port), VisualizerHandler)

    url = f"http://127.0.0.1:{port}"
    print(f"🚀 n8n Sequence Studio & Security Bot running at: {url}")

    if auto_open:
        webbrowser.open(url)

    server.serve_forever()


if __name__ == "__main__":
    port_arg = 5055
    if len(sys.argv) > 1 and sys.argv[1].isdigit():
        port_arg = int(sys.argv[1])
    launch_server(port=port_arg, auto_open=True)
