"""The Studio's work list: renders, builds and Klein pictures take turns on the GPU (Depth Anything
beside a Wan2GP queue runs ten times slower), checks run on the CPU beside them, and reloading the
glass after a build waits for a quiet moment in a lane of its own. Jobs are kept in studio/jobs.json,
and every tool runs in its own session with its process id kept in its job, so the page shows them
after a reload, and a render, build or picture keeps going (and is picked up again) if the Studio
itself restarts.

A job: {id, kind: render|build|picture|still|review|relaunch|selfie, args,
        status: waiting|running|paused|cancelling|done|failed|cancelled,
        not_before (epoch s: "tonight"), after (a job id it waits for: "after tonight's render"),
        pid (its tool's process, which is also its session), tag (what that process's command line
        contains, so a reused pid is never taken for it), progress, log: [last lines], error,
        created, started, ended}

The work list can be paused (studio/worklist.json): what's on the GPU finishes (a render, the clip
it's on) and nothing more starts there until it's resumed. A render paused that way keeps its
remaining clips queued and goes on from them, after anything queued while it was paused.

A Choom's picture made with H3 Image (h3image_server.py) borrows the GPU as a "selfie" job in a lane of
its own: a clip render running then steps aside once the clip it's on has landed (as for Run next), a
Klein picture finishes first, and no render or Klein picture starts until the picture is made; then the
render carries on by itself. A build runs on beside it (Depth Anything and H3 Image fit together, and a
build can take an hour). Before a render or Klein picture starts, the H3 Image model leaves the GPU, and
it loads again once the GPU has been idle a minute (h3image.py).
"""
import json
import os
import signal
import subprocess
import threading
import time
import traceback
from pathlib import Path

import build
import h3image
import notify
import pictures
import render
import songs
import stage
from config import CFG, PROJECTS, RUN_TOOLS, WAN2GP_PYTHON
from project import Project, editing

JOBS_FILE = PROJECTS / "jobs.json"
WORKLIST_FILE = PROJECTS / "worklist.json"
LANES = {"render": "gpu", "build": "gpu", "picture": "gpu", "still": "gpu", "review": "cpu", "relaunch": "glass",
         "selfie": "image", "song": "gpu", "stage": "gpu"}
BIG = ("render", "picture", "song", "stage")  # GPU jobs that don't share the GPU with an H3 Image picture
SELFIE_HOLD_S = 20 * 60      # longest a picture may hold the GPU before the work list takes it back
ACTIVE = ("waiting", "running", "paused", "cancelling")
BUSY = ("running", "cancelling")  # a lane stays taken until its tool has really stopped
RELAUNCH_RETRY_S = float(CFG.get("relaunch_retry_s", 300))  # a relaunch that found the glass busy tries again
STOP_GRACE_S = 30
lock = threading.RLock()
jobs = []
procs = {}  # job id -> the Popen of a tool this Studio started (for its exit code)
worklist = {"paused": False, "pausing": False}


def load():
    global jobs, worklist
    jobs = json.loads(JOBS_FILE.read_text()) if JOBS_FILE.exists() else []
    if WORKLIST_FILE.exists():
        worklist = {**worklist, **json.loads(WORKLIST_FILE.read_text())}


def recent(n):
    """The last n jobs, and every job not finished however far back it is: a long render lands a
    review job per clip, which pushed it (and the renders waiting for tonight) out of the last 40
    the page asks for, and would have dropped them from the file."""
    last = {j["id"] for j in jobs[-n:]}
    return [j for j in jobs if j["id"] in last or j["status"] in ACTIVE]


def save():
    part = JOBS_FILE.with_suffix(".part")
    part.write_text(json.dumps(recent(200), indent=1))
    os.replace(part, JOBS_FILE)
    part = WORKLIST_FILE.with_suffix(".part")
    part.write_text(json.dumps(worklist))
    os.replace(part, WORKLIST_FILE)


def add(kind, args, not_before=0, after=None):
    with lock:
        job = {"id": max([j["id"] for j in jobs], default=0) + 1, "kind": kind, "args": args, "status": "waiting",
               "not_before": not_before, "progress": {}, "log": [], "created": time.time()}
        if after:
            job["after"] = after
        jobs.append(job)
        save()
        return job


def find(job_id):
    return next((j for j in jobs if j["id"] == job_id), None)


def note(job, line):
    with lock:
        job["log"] = (job["log"] + [line])[-60:]
        save()


# --- processes -----------------------------------------------------------------------------------
def alive(pid):
    """Whether a process still runs. One this Studio started is reaped when it ends (else it lingers
    as a zombie, which still answers a signal); one an earlier Studio started is only checked."""
    if not pid:
        return False
    try:
        done, _ = os.waitpid(pid, os.WNOHANG)
        return done == 0
    except ChildProcessError:
        pass
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def running(job):
    """Whether the job's tool still runs: its process is alive and really is that tool (after a
    restart, a pid can belong to something else by now)."""
    proc = procs.get(job["id"])
    if proc is not None and proc.pid == job.get("pid"):
        return proc.poll() is None
    pid = job.get("pid")
    # Renders started before jobs kept a tag are known by their queue file.
    tag = job.get("tag") or (str(render.QUEUES / f"{job['args']['queue']}.zip") if job["kind"] == "render" else None)
    if not tag or not alive(pid):
        return False
    try:
        cmd = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
    except OSError:
        return False
    return tag in cmd


def attach(job, proc, tag):
    """Remember the tool a job just started."""
    with lock:
        procs[job["id"]] = proc
        job["pid"], job["tag"] = proc.pid, tag
        save()


def stop_group(pid):
    """Stop a tool's whole session: SIGTERM, then SIGKILL if it hasn't gone after STOP_GRACE_S. Never
    SIGSTOP (a stopped Wan2GP queue dies)."""
    for sig, wait in ((signal.SIGTERM, STOP_GRACE_S), (signal.SIGKILL, 10)):
        try:
            os.killpg(pid, sig)
        except (ProcessLookupError, PermissionError):
            return
        end = time.time() + wait
        while time.time() < end:
            if not alive(pid):
                return
            time.sleep(0.5)


# --- cancel, pause -------------------------------------------------------------------------------
# Lock order: a project's file lock (project.editing) first, then this module's lock; never the other
# way round. So nothing that takes a project lock runs while `lock` is held.
def cancel(job_id):
    """Cancel a job. One running has its tool stopped first; its lane stays taken until it's gone.
    Clips of a render that didn't render go back to planned."""
    with lock:
        job = find(job_id)
        if not job or job["status"] not in ("waiting", "running", "paused"):
            return False
        stopping = job["status"] == "running" and bool(job.get("pid"))
        job["status"] = "cancelling" if stopping else "cancelled"
        if not stopping:
            job["ended"] = time.time()
        save()
    if stopping:
        threading.Thread(target=finish_cancel, args=(job,), daemon=True).start()
    else:
        after_cancel(job)
    return True


def finish_cancel(job):
    stop_group(job["pid"])
    after_cancel(job)
    with lock:
        job.update(status="cancelled", ended=time.time())
        save()
    settle_pause()


def after_cancel(job):
    if job["kind"] == "render":
        render.collect()  # a clip that finished just before is kept
        render.unqueue(job["args"]["queue"])
    elif job["kind"] == "picture":
        mark_draft(job, "failed")
    elif job["kind"] == "stage":
        stage.failed(job["args"]["key"], "cancelled")


def mark_draft(job, status):
    a = job["args"]
    if not Project.file(a["choom"]).exists():
        return
    with editing(a["choom"]) as proj:
        draft = proj.data.get("drafts", {}).get(a["look"])
        if draft is not None and draft.get("status") == "making":
            draft["status"] = status


def gpu_busy():
    return any(LANES[j["kind"]] == "gpu" and j["status"] in BUSY for j in jobs)


def state():
    with lock:
        return dict(worklist)


def pause():
    """Pause the work list: what's running on the GPU finishes (a render, the clip it's on), then
    nothing more starts there until resume(). Pausing while a render steps aside (run_next) makes it
    a real pause: the job picked still runs, then the rest holds."""
    with lock:
        if worklist.get("stepAside"):
            worklist["stepAside"] = False
            save()
        elif not worklist["paused"]:
            worklist["pausing"] = gpu_busy()
            worklist["paused"] = not worklist["pausing"]
            worklist["since"] = time.time()
            save()
        return dict(worklist)


def resume():
    """Resume the work list: a render paused partway goes on from the clips it hadn't rendered, after
    what was queued while it was paused (paused to test something: the test goes first)."""
    with lock:
        since = worklist.get("since", 0)
        worklist.update(paused=False, pausing=False, stepAside=False)
        held = [j for j in jobs if j["status"] == "paused"]
        # The work list runs in list order: what waited from before the pause moves behind what was queued
        # during it, and behind a job picked to run next.
        jobs.sort(key=lambda j: j["status"] in ("waiting", "paused") and j.get("created", 0) < since and not j.get("next"))
        save()
    for j in held:
        old = j["args"]["queue"]
        first = j["args"].get("first", old)
        new = f"{first}-r{2 + len(j['args'].get('earlier', []))}"
        left = render.requeue(old, new)
        with lock:
            if left:
                j["args"].update(queue=new, first=first, earlier=j["args"].get("earlier", []) + [old])
                j.update(status="waiting", progress={}, pid=None)
                j["log"] = (j["log"] + [f"resumed: {left} clips left, in queue {new}"])[-60:]
            else:
                j.update(status="done", ended=time.time())
            save()
    return state()


def run_next(job_id):
    """Run a waiting GPU job next (a picture to show someone while a long render runs): it moves to the
    front of the work list, and a render running now steps aside once the clip it's on has landed, as a
    pause would, then carries on by itself when the job is done (step_back). In a pause he made, only
    the job picked runs; the rest still waits for Resume."""
    with lock:
        job = find(job_id)
        if not job or job["status"] != "waiting" or LANES[job["kind"]] != "gpu" or job.get("after"):
            return False
        jobs.remove(job)
        jobs.insert(0, job)
        job.update(next=True, not_before=0)
        render_on = any(j["kind"] == "render" and j["status"] == "running" for j in jobs)
        if render_on and not (worklist["paused"] or worklist["pausing"]):
            worklist.update(pausing=True, paused=False, since=time.time(), stepAside=True)
        save()
    return True


def step_back():
    """The render that stepped aside carries on once the job picked to run next (or a Choom's picture)
    is done."""
    with lock:
        go = (worklist.get("stepAside") and worklist["paused"] and not gpu_busy()
              and not any(j.get("next") and j["status"] == "waiting" for j in jobs) and not selfie_active())
    if go:
        resume()


def selfie_active():
    return any(j["kind"] == "selfie" and j["status"] in ACTIVE for j in jobs)


def big_running():
    return any(j["kind"] in BIG and j["status"] in BUSY for j in jobs)


def lend(label):
    """A Choom's H3 Image picture wants the GPU (h3image_server.py asks, POST /api/selfie): a waiting
    "selfie" job, which the image lane starts once no render or Klein picture runs."""
    return add("selfie", {"label": str(label)[:120]})


def give_back(job_id):
    """The picture is made (or given up on): the GPU goes back to the work list."""
    with lock:
        job = find(job_id)
        if not job:
            return False
        if job["status"] == "waiting":
            job.update(status="cancelled", ended=time.time())
        job["returned"] = True
        save()
        return True


def may_start(job):
    """A render or Klein picture never starts beside a Choom's picture, or ahead of one waiting; a
    picture starts once no render or Klein picture runs (one running is asked to step aside)."""
    if job["kind"] in BIG:
        return not selfie_active()
    if job["kind"] == "selfie":
        return not big_running()
    return True


def settle_pause():
    """Pausing becomes paused once nothing runs on the GPU any more."""
    with lock:
        if worklist["pausing"] and not gpu_busy():
            worklist.update(pausing=False, paused=True)
            save()


# --- the work ------------------------------------------------------------------------------------
def do_render(job):
    """Run (or keep watching) a Wan2GP queue; finished clips are collected as they land, so they can
    be reviewed while the rest render, and each gets its sheet and checks. Pausing the work list
    stops Wan2GP once the clip it's on has landed; the rest stay queued for resume()."""
    name = job["args"]["queue"]
    since = job["started"]
    if not running(job):
        attach(job, render.start(name), str(render.QUEUES / f"{name}.zip"))
        with lock:
            job["queueStarted"] = time.time()  # a render resumed after a pause starts a new queue
    began = job.get("queueStarted") or since
    pause_from = None  # clips collected by the time the pause was asked for
    collected = 0
    while True:
        alive_now = running(job)
        with lock:
            if job["status"] != "running":  # cancelling: finish_cancel stops it
                return
            p = job["progress"] = render.progress(name)
            # The clip it's on counts by its denoising steps, so the estimate moves between clips too.
            p["left"] = time_left(p["done"] + int(p["step"].rstrip("%") or 0) / 100 if p["step"] else p["done"],
                                  p["total"], began)
            save()
        landed = render.collect()
        collected += len(landed)
        for cid in sorted({cid for cid, _ in landed}):
            add("review", {"choom": cid, "clips": [n for c, n in landed if c == cid]})
        if worklist["pausing"] and alive_now:
            if pause_from is None:
                pause_from = collected
                note(job, "pausing: Wan2GP stops once the clip it's on has landed")
            elif collected > pause_from:
                stop_group(job["pid"])
                for cid, n in render.collect():
                    add("review", {"choom": cid, "clips": [n]})
                with lock:
                    p = job["progress"]
                    job.update(status="paused", pid=None)
                    job["log"] = (job["log"] + [f"paused after {p.get('done', '?')} of {p.get('total', '?')} clips"])[-60:]
                    save()
                settle_pause()
                return
        if not alive_now:
            break
        time.sleep(10)
    time.sleep(35)  # the last clip settles before it's collected
    for cid, n in render.collect():
        add("review", {"choom": cid, "clips": [n]})
    stray = render.unmatched(since)
    missing = render.unqueue(name)  # anything that didn't render goes back to planned
    if stray:
        raise RuntimeError(f"Wan2GP wrote {len(stray)} videos that match no clip ({', '.join(stray[:4])}"
                           f"{' ...' if len(stray) > 4 else ''}): has its output naming changed? They're left in clips/."
                           + (f" {len(missing)} clips went back to planned." if missing else ""))
    if missing:
        raise RuntimeError(f"{len(missing)} clips didn't render and are planned again: {', '.join(missing)} (see queue/{name}.log)")


def time_left(done, total, began):
    """Seconds left at the pace so far (None until something is done)."""
    if done <= 0 or not total:
        return None
    return round(max(total - done, 0) * (time.time() - began) / done)


def tail(job, path, start):
    """Lines a tool wrote to its log since byte `start` go into the job's log; returns the new end
    and the lines."""
    try:
        with open(path, "rb") as f:
            f.seek(start)
            chunk = f.read()
    except OSError:
        return start, []
    lines = [l for l in chunk.decode(errors="replace").replace("\r", "\n").split("\n") if l.strip()]
    if lines:
        with lock:
            job["log"] = (job["log"] + lines)[-60:]
            save()
    return start + len(chunk), lines


def last_rates():
    """Seconds a clip took in each build step, from the latest builds that timed them."""
    rates = {}
    with lock:
        for j in reversed(jobs):
            for step, rate in (j.get("rates") or {}).items() if j["kind"] == "build" else ():
                rates.setdefault(step, rate)
    return {**build.RATE_GUESS, **rates}


def do_build(job):
    """Her build, a step at a time. A step still running when the Studio restarted is waited for and
    then run once more (it only redoes what didn't get done)."""
    cid = job["args"]["choom"]
    proj = Project.load(cid)
    trouble = build.problems(proj)
    if trouble:
        raise RuntimeError("; ".join(trouble))
    log_path = Path(job.get("logfile") or build.log_file(cid))
    with lock:
        job["logfile"] = str(log_path)
        job.setdefault("builtFrom", time.time())
        save()
    pos = log_path.stat().st_size if log_path.exists() else 0
    if running(job):  # picked up after a restart: let that run end, then run its step again
        note(job, f"waiting for the {job.get('stepName', 'build')} step an earlier Studio started")
        while running(job):
            pos = tail(job, log_path, pos)[0]
            time.sleep(2)
    plan = build.steps(proj)
    # Progress, as a render shows it: the clips this step works on (cut-outs only for new clips; the
    # reliefs say how many they encode, and until they do, the new clips are the guess), how many are
    # done, and the time left at this build's pace (the last build's before a clip is done), with
    # the reliefs still to come counted in while the cut-outs run.
    rates = last_rates()
    new = len(build.masks_todo(proj))
    for i, (step, cmd, tag) in enumerate(plan):
        if i < job.get("step", 0):
            continue
        total, done, began = new if step in ("masks", "reliefs") else 0, 0, time.time()

        def progress():
            rate = (time.time() - began) / done if done else rates.get(step, 0)
            later = sum(new * rates.get(s, 0) for s, _, _ in plan[i + 1:])
            job["progress"] = {"done": done, "total": total, "step": build.STEP_WORDS.get(step, step),
                               "stage": f"{i + 1}/{len(plan)}", "left": round(max(total - done, 0) * rate + later)}

        with lock:
            if job["status"] != "running":
                return
            job.update(step=i, stepName=step)
            progress()
            save()
        proc = build.start(cmd, log_path)
        attach(job, proc, tag)
        while True:
            ended = proc.poll() is not None
            pos, lines = tail(job, log_path, pos)
            for line in lines:
                if build.TOTAL_LINE.match(line):
                    total = int(build.TOTAL_LINE.match(line).group(1))
                elif build.DONE_LINE.get(step) and build.DONE_LINE[step].search(line):
                    done += 1
            with lock:
                progress()
                save()
            if ended:
                break
            time.sleep(2)
        with lock:
            if done:
                job.setdefault("rates", {})[step] = round((time.time() - began) / done, 1)
            if job["status"] != "running":  # cancelled meanwhile
                return
        if proc.returncode:
            raise RuntimeError(f"{os.path.basename(cmd[1])} failed (exit {proc.returncode}); see {log_path}")
    with lock:
        job.update(step=len(plan), pid=None)
        save()
    build.finish(cid, len(proj.sequence), job["builtFrom"])
    if job["args"].get("relaunch", True):
        relaunch_later(cid)
        note(job, f"{cid}: {len(proj.sequence)} clips built; the glass reloads at its next quiet moment")
    else:
        note(job, f"{cid}: {len(proj.sequence)} clips built")


def relaunch_later(cid):
    """One waiting relaunch job reloads the glass for every Choom built since, then prunes."""
    with lock:
        waiting = next((j for j in jobs if j["kind"] == "relaunch" and j["status"] == "waiting"), None)
        if waiting:
            if cid not in waiting["args"]["chooms"]:
                waiting["args"]["chooms"].append(cid)
            save()
            return waiting
    return add("relaunch", {"chooms": [cid]})


RESTART_FLAG = RUN_TOOLS.parent / ".relaunch-now"  # tools/relaunch_when_quiet.sh stops waiting when it appears


def restart_glass():
    """Restart the glass now (Restart the glass on the Studio page: the page hung, say). A reload already
    on the work list goes at once, and the clips of a build waiting for it are pruned as usual after it;
    one waiting for a quiet moment stops waiting; otherwise a new one starts. Returns (job, how): how is
    "hurried", "now", "new" or "already" (a restart under way)."""
    with lock:
        job = next((j for j in jobs if j["kind"] == "relaunch" and j["status"] in ("running", "waiting")), None)
        if job and job["status"] == "running" and job["args"].get("now"):
            return job, "already"  # a restart is under way already
        if job and job["status"] == "running":
            RESTART_FLAG.touch()
            job["args"]["now"] = True
            job["log"] = (job["log"] + ["asked to restart now (Restart the glass)"])[-60:]
            save()
            return job, "hurried"
        if job:
            job["args"]["now"] = True
            job["not_before"] = 0
            job["log"] = (job["log"] + ["asked to restart now (Restart the glass)"])[-60:]
            save()
            return job, "now"
    return add("relaunch", {"chooms": [], "now": True}), "new"


def do_relaunch(job):
    """Reload the glass once no Choom is talking (relaunch_when_quiet.sh waits up to ten minutes);
    if it stayed busy, try again in a few minutes. After a real reload, the videos and caches of
    clips that aren't hers any more are deleted. Asked for now (Restart the glass), it doesn't wait,
    and a launch that fails fails the job (it's shown, not tried again later)."""
    log = lambda line: note(job, line)
    now = bool(job["args"].get("now"))
    if not build.relaunch_now(log, now=now):
        if now:
            raise RuntimeError("the glass didn't come back (see the lines above, and hologram/chrome.log)")
        when = time.time() + RELAUNCH_RETRY_S
        with lock:
            job.update(status="waiting", not_before=when, tries=job.get("tries", 0) + 1)
            job["log"] = (job["log"] + [f"the glass is busy; trying again at {time.strftime('%H:%M', time.localtime(when))}"])[-60:]
            save()
        return
    if not job["args"]["chooms"]:
        return  # Restart the glass: nothing built to prune
    time.sleep(20)  # the page has asked for the new clips before the old videos go
    for cid in job["args"]["chooms"]:
        build.run(build.prune_cmd(cid), log)


def do_still(job):
    a = job["args"]
    build.still(a["choom"], a["color"], a.get("style", "motes"), log=lambda line: note(job, line))


def do_review(job):
    a = job["args"]
    proc = subprocess.run([str(WAN2GP_PYTHON), str(Path(__file__).resolve().parent / "review.py"), a["choom"], *a["clips"]],
                          capture_output=True, text=True)
    for line in (proc.stdout + proc.stderr).splitlines()[-40:]:
        note(job, line)
    if proc.returncode:
        raise RuntimeError("review.py failed")


def do_selfie(job):
    """A Choom's H3 Image picture holds the GPU until the server gives it back (give_back)."""
    note(job, "the GPU is lent to a Choom's picture")
    deadline = time.time() + SELFIE_HOLD_S
    while time.time() < deadline:
        with lock:
            if job.get("returned") or job["status"] != "running":
                return
        time.sleep(0.5)
    note(job, f"not given back after {SELFIE_HOLD_S // 60} minutes: the work list takes the GPU back")


def do_picture(job):
    """Klein versions of a new look; they wait in her project's drafts until one is chosen. A Klein
    still running when the Studio restarted is waited for, and its pictures taken as usual."""
    a = job["args"]
    try:
        if not job.get("out"):
            proc, out = pictures.start_klein(a["choom"], a["look"], a["source"], a["prompt"], a.get("count", 3),
                                             refs=a.get("refs", ()))
            with lock:
                job["out"] = str(out)
            attach(job, proc, str(out / "settings.json"))
            code = proc.wait()
        else:
            while running(job):
                time.sleep(2)
            code = 0  # an earlier Studio's Klein: its exit code is gone; its pictures tell
        with lock:
            if job["status"] != "running":
                return
        names = pictures.finish_klein(a["choom"], a["look"], job["out"], code, log=lambda line: note(job, line))
    except Exception:
        mark_draft(job, "failed")
        raise
    with editing(a["choom"]) as proj:
        draft = proj.data.setdefault("drafts", {}).setdefault(a["look"], {})
        draft["pictures"] = draft.get("pictures", []) + names
        draft["status"] = "ready"


def do_stage(job):
    """Klein pictures for a stage outfit (stage.py): her in the new clothes ("swap"), or takes of her views
    ("views"). They wait on the lounge card for his pick. One whose Klein ended while the Studio was down keeps
    the pictures it made."""
    a = job["args"]
    key, step, chosen = a["key"], a["step"], a.get("views") or []
    try:
        if not a.get("run"):
            proc, tag, run = stage.start(key, step, chosen, int(a.get("count") or 0), a.get("file", ""), a.get("which", ""))
            with lock:
                a["run"] = run
            attach(job, proc, tag)
            proc.wait()
        else:
            while running(job):
                time.sleep(2)
        with lock:
            if job["status"] != "running":
                return
        made = stage.collect(key, step, a["run"], chosen)
        note(job, f"{len(made)} pictures of her {'in the new clothes' if step == 'swap' else 'views'}: pick on the Places tab")
    except Exception as e:
        stage.failed(key, str(e))
        raise


def do_song(job):
    """A song (tools/songs/job.py, songs.py): every stage of it, or onto the glass (args approve). One picked up
    after a Studio restart is watched again if it still runs, else started again (it goes on from its stage).
    A song can't stop partway through a piece, so a pause waits for it to end, as for a build."""
    sid, approve = job["args"]["sid"], bool(job["args"].get("approve"))
    outside = bool(job["args"].get("outside"))  # started in a terminal, found by outside_songs: only watched
    log = songs.SONGS / sid / ("job.log" if outside else "studio.log")
    pos = log.stat().st_size if log.exists() else 0
    if not running(job) and not outside:
        proc, tag, log = songs.start(sid, approve)
        attach(job, proc, tag)
    while True:
        alive_now = running(job)
        pos = tail(job, log, pos)[0]
        with lock:
            if job["status"] != "running":  # cancelling: finish_cancel stops it
                return
            job["progress"] = songs.progress(sid, approve)
            save()
        if not alive_now:
            break
        time.sleep(15)
    proc = procs.get(job["id"])
    if proc is not None and proc.returncode:
        raise RuntimeError(f"job.py {'approve' if approve else 'run'} {sid} failed (exit {proc.returncode}); see {log}")
    st = songs.state(sid).get("stages", {})
    with lock:
        if approve:
            job["args"]["result"] = "on the glass at its next quiet moment" if "approve" in st else "not approved (see its log)"
        elif "finish" in st:
            f = st["finish"]
            job["args"]["result"] = (f"NOT READY: {f['not_ready']}" if f.get("not_ready") else
                                     f"ready for your review: Videos > Glass shows > {os.path.basename(f.get('video', ''))}")
        else:
            raise RuntimeError(f"{sid} stopped before its last stage; see {log}")
        note(job, job["args"]["result"])
        save()


def add_song(sid, title, outfit=None, approve=False, at=0, auto=False):
    """Queue a song job: a new song's folder is made first (job.py new, in `outfit`)."""
    if not approve and not (songs.SONGS / sid / "job.json").exists():
        songs.new(sid, outfit)
    with lock:
        same = next((j for j in jobs if j["kind"] == "song" and j["args"]["sid"] == sid and bool(j["args"].get("approve")) == approve
                     and j["status"] in ACTIVE), None)
        if same:
            return same
    return add("song", {"sid": sid, "title": title, "outfit": outfit, "approve": approve, "auto": auto}, not_before=at)


def outside_songs():
    """A song job started in a terminal (`job.py run <sid>`: a piece done again, a spot patched) joins the work
    list as a song job that is only watched, so the status button and the list show its step, and no render
    starts on top of it (Donny, Dec 11: the button said Idle through a morning's re-render)."""
    while True:
        time.sleep(20)
        try:
            for pid, cmd, sid in songs.outside_runs():
                approve = cmd == "approve"
                with lock:
                    if any(j["kind"] == "song" and j["status"] in ACTIVE and j["args"]["sid"] == sid for j in jobs):
                        continue
                    s = songs.state(sid)
                    title = (s.get("song") or {}).get("title") or songs.catalog().get(sid, {}).get("title", sid)
                    job = add("song", {"sid": sid, "title": title, "outfit": s.get("outfit"), "approve": approve, "outside": True})
                    job["pid"], job["tag"] = pid, f"job.py {cmd} {sid}"
                    save()
        except Exception:
            traceback.print_exc()


NIGHTLY_FILE = PROJECTS / "songs_nightly.json"


def nightly_songs():
    """At songs.at each night, the song she wished for most recently, not made yet, starts (songs.pick), if songs.auto is on and the
    GPU has nothing else running or waiting by then (his renders and builds come first). What it decided is kept
    in songs_nightly.json, for the Studio page and so a restart doesn't start a second one."""
    while True:
        time.sleep(30)
        try:
            cfg = songs.settings()
            seen = json.loads(NIGHTLY_FILE.read_text()) if NIGHTLY_FILE.exists() else {}
            now = time.time()
            due = songs.tonight_at(now) - 86400  # today's time, once it has passed
            day = time.strftime("%Y-%m-%d", time.localtime(due))
            if not cfg.get("auto") or seen.get("day") == day or not (due <= now < due + 3 * 3600):
                continue
            with lock:
                other = [j for j in jobs if LANES[j["kind"]] == "gpu" and (j["status"] in BUSY or j["status"] == "paused"
                         or (j["status"] == "waiting" and j.get("not_before", 0) < due + 10 * 3600))]
            picked, why = songs.pick(cfg["choom"])
            if other:
                picked, why = None, f"the GPU has other work tonight ({', '.join(sorted({j['kind'] for j in other}))})"
            if picked:
                sid, outfit = picked
                title = songs.catalog().get(sid, {}).get("title", sid)
                job = add_song(sid, title, outfit, auto=True)
                why = f"started \"{title}\" in {outfit} (job {job['id']})"
            NIGHTLY_FILE.write_text(json.dumps({"day": day, "at": time.strftime("%H:%M"), "said": why}))
        except Exception:
            traceback.print_exc()


WORK = {"render": do_render, "build": do_build, "picture": do_picture, "still": do_still, "review": do_review,
        "relaunch": do_relaunch, "selfie": do_selfie, "song": do_song, "stage": do_stage}


def ready(j, now):
    if j["status"] != "waiting" or j.get("not_before", 0) > now:
        return False
    first = find(j["after"]) if j.get("after") else None
    return not (first and first["status"] in ACTIVE)


def worker(lane):
    idle_since = time.time()
    while True:
        job = None
        with lock:
            busy = any(j["status"] in BUSY and LANES[j["kind"]] == lane for j in jobs)
            held = lane == "gpu" and (worklist["paused"] or worklist["pausing"])
            if not busy:  # while the work list holds, only a job picked to run next starts
                job = next((j for j in jobs if LANES[j["kind"]] == lane and ready(j, time.time())
                            and (not held or j.get("next")) and may_start(j)), None)
            if lane == "image" and not job and not busy and big_running():
                waiting = any(j["kind"] == "selfie" and ready(j, time.time()) for j in jobs)
                render_on = any(j["kind"] == "render" and j["status"] == "running" for j in jobs)
                if waiting and render_on and not (worklist["paused"] or worklist["pausing"]):
                    # As Run next does: the render stops once the clip it's on has landed.
                    worklist.update(pausing=True, paused=False, since=time.time(), stepAside=True)
                    save()
            if job:
                job.pop("next", None)
                job["status"] = "running"
                job.setdefault("started", time.time())
                job["started"] = job["started"] or time.time()
                save()
        if lane == "gpu":
            settle_pause()
            if not job:
                step_back()
                if busy:
                    idle_since = time.time()
                else:
                    h3image.restore(idle_since)
        if not job:
            time.sleep(1 if lane == "image" else 3)
            continue
        if job["kind"] in BIG:
            said = h3image.release(job["kind"])
            if said:
                note(job, said)
        notify.job_started(job)
        run_job(job)
        idle_since = time.time()


def run_job(job):
    try:
        WORK[job["kind"]](job)
        with lock:
            if job["status"] == "running":
                job["status"] = "done"
    except Exception as e:
        with lock:
            if job["status"] == "running":  # a cancelled job's tool exiting isn't a failure
                job["status"] = "failed"
                job["error"] = str(e)
        note(job, traceback.format_exc(limit=2))
    with lock:
        procs.pop(job["id"], None)
        if job["status"] in ("done", "failed", "cancelled"):
            job["ended"] = time.time()
        save()
    notify.job_ended(job)


def start_workers():
    """Pick up where the Studio left off. A render, build or picture whose tool still runs is watched
    again; a render whose Wan2GP is gone keeps what it finished (the rest go back to planned, or stay
    queued if the work list was pausing); a picture keeps any versions Klein finished; a build runs
    its step again; checks and relaunches run again; a job being cancelled is stopped."""
    load()
    later, gone, failed_pictures = [], [], []
    with lock:
        for j in jobs:
            if j["status"] == "cancelling":
                if running(j):
                    later.append((finish_cancel, j))
                else:
                    j.update(status="cancelled", ended=time.time())
                    gone.append((j, "cancelled"))
                continue
            if j["status"] != "running":
                continue
            kind = j["kind"]
            if kind == "render" and not running(j):
                if worklist["pausing"]:
                    j.update(status="paused", pid=None)
                    gone.append((j, "paused"))
                else:
                    gone.append((j, "gone"))
            elif kind == "picture" and not running(j) and not j.get("out"):
                j.update(status="failed", error="the Studio stopped before Klein started", ended=time.time())
                failed_pictures.append(j)
            elif kind == "still":
                j.update(status="failed", error="the Studio stopped while this ran", ended=time.time())
            elif kind in ("review", "relaunch"):
                j["status"] = "waiting"  # run again; they only redo what isn't done
            elif kind == "selfie":
                j.update(status="cancelled", ended=time.time())  # its server asks again if it still wants it
            else:
                later.append((run_job, j))
        save()
    # Outside the jobs lock: these take project locks.
    for j, why in gone:
        if j["kind"] != "render":
            continue
        for cid, n in render.collect():
            add("review", {"choom": cid, "clips": [n]})
        if why == "gone":
            missing = render.unqueue(j["args"]["queue"])
            with lock:
                j.update(status="failed" if missing else "done", ended=time.time())
                if missing:
                    j["error"] = f"stopped while the Studio was down; planned again: {', '.join(missing)}"
                save()
        elif why == "cancelled":
            render.unqueue(j["args"]["queue"])
    for j in failed_pictures:
        mark_draft(j, "failed")
    for target, j in later:
        threading.Thread(target=target, args=(j,), daemon=True).start()
    with lock:
        for j in jobs:  # a picture waiting when the Studio stopped: its server has gone ahead or will ask again
            if j["kind"] == "selfie" and j["status"] == "waiting":
                j.update(status="cancelled", ended=time.time())
        save()
    for lane in ("gpu", "cpu", "glass", "image"):
        threading.Thread(target=worker, args=(lane,), daemon=True).start()
    threading.Thread(target=notify.loop, args=(lambda: jobs, lock), daemon=True).start()
    threading.Thread(target=nightly_songs, daemon=True).start()
    threading.Thread(target=outside_songs, daemon=True).start()
