"""Run Wan2GP (from its app folder) with one change: LongCat gets its own seed in every sliding window
(seed + 7919 * (window - 1); window 1 keeps the seed). Wan2GP reseeds every window with the same seed, so the same
noise repeats in each window and an unlucky seed's specks build up. No Wan2GP file is changed: the patch is applied
when Wan2GP imports models.longcat.longcat_main. Wan2GP re-runs this same command line in a child process, so the
child gets the patch too. Usage: cd <wan2gp app> && venv/bin/python run_wgp.py --process <zip> --output-dir <dir>"""
import importlib.abc, os, runpy, sys

APP = os.getcwd()
TARGET = "models.longcat.longcat_main"


# Optional: where the anchor picture sits, per task (the Nth task in the queue, counted by its first window).
# LONGCAT_ANCHOR_BY_TASK='{"2": [10, 0], "3": [24, 0]}' → task 2 gets ref_img_index 10 / mask_frame_range 0, etc.
ANCHOR = {int(k): v for k, v in __import__("json").loads(os.environ.get("LONGCAT_ANCHOR_BY_TASK", "{}")).items()}
task = [0]


def patch(mod):
    orig = mod.LongCatModel.generate

    def generate(self, *a, **kw):
        w, s = kw.get("window_no") or 1, kw.get("seed")
        if w == 1:
            task[0] += 1
        if task[0] in ANCHOR:
            kw["ref_img_index"], kw["mask_frame_range"] = ANCHOR[task[0]]
            if w == 1:
                print(f"[anchor] task {task[0]}: ref_img_index {kw['ref_img_index']}, mask_frame_range {kw['mask_frame_range']}", flush=True)
        if s is not None and s != -1 and w > 1:
            kw["seed"] = (s + 7919 * (w - 1)) % (2**32 - 1)
            print(f"[per-window seed] window {w}: seed {kw['seed']}", flush=True)
        return orig(self, *a, **kw)

    mod.LongCatModel.generate = generate


class Hook(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name != TARGET:
            return None
        for f in sys.meta_path:
            if f is self or not hasattr(f, "find_spec"):
                continue
            spec = f.find_spec(name, path, target)
            if spec is not None:
                break
        else:
            return None
        run = spec.loader.exec_module

        def exec_module(module):
            run(module)
            patch(module)

        spec.loader.exec_module = exec_module
        return spec


sys.meta_path.insert(0, Hook())
sys.path[0] = APP  # the app folder, as when wgp.py is run directly
if __name__ == "__main__":
    sys.argv = [os.path.join(APP, "wgp.py")] + sys.argv[1:]
    runpy.run_path(os.path.join(APP, "wgp.py"), run_name="__main__")
