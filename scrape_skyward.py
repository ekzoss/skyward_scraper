"""Weighted student-vs-class averages per class, using the weights from Skyward's 'Calculations' view.

For each class and each of 1NW / 2NW / S1E / S1:
  1NW, 2NW : click the grade -> 'Calculations' gives category weights (e.g. Major 70%,
             Minor 30%) -> every assignment in those categories is opened and its
             'Percent' (student) and 'Average Percent' (class) read. The column average is
             sum(category weight x category average) over categories that have scores.
  S1E      : the 'Semester Exam' assignments, averaged equally.
  S1       : click the grade -> 'Calculations' gives the 1NW / 2NW / S1E weights (expected
             45/45/10) -> weighted average of the column averages above.

    python scrape_skyward.py              # all classes
    python scrape_skyward.py --limit 1    # first class only (good for a trial run)

You log in and open the Grades page yourself, then press Enter.
Output (output/): weighted_summary.csv, weighted_categories.csv, weighted_assignments.csv
"""
import argparse
import os
import re
from datetime import datetime
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

OUT = Path("output")
TARGET_COLS = ["1NW", "2NW", "S1E", "S1"]
WEIGHTED_COLS = ["1NW", "2NW"]  # columns whose category weights come from 'Calculations'
EXAM_COL, EXAM_CATEGORY = "S1E", "semester exam"
S1_DEFAULT = {"1NW": 0.45, "2NW": 0.45, "S1E": 0.10}  # used only if S1's Calculations can't be read
PAUSE_MS = 400  # delay between clicks, to go easy on the server

HEADER_SEL = 'tr[id$="_unlockedHeaderRow"] div[id*="HeaderColumnText"]'
GRID_ROWS = 'tr[id^="StudentGrades-"][id*="_unlockedRow"]'
LIST_ROWS = 'tr[id^="detailsPanel_SegmentedGradeBucketAssignments_unlockedRow"]'
ASSIGNMENT_LINK = 'a[data-click-action="progressreport.assignmentPopup"]'
PANEL_CLOSE = ".detailsPanel__closeBar a"
CALC_BUTTON = "a.referenceCalculationButton"
WEIGHT_ROWS = 'tr[id*="_unlockedRow"]'  # data rows (not the header row) inside the Calculations dialog
AVG_INPUT = 'input[id^="averagePercent_"]'
PCT_INPUT = 'input[id^="percent_"]'
MODAL = 'div[role="dialog"][aria-modal="true"]'

# One row per assignment in the side panel, tagged with the category header above it.
LIST_JS = """rows => {
  let cat = null; const out = [];
  rows.forEach((r, i) => {
    const c = r.querySelector('a[data-name="Category"]');
    if (c) { cat = c.innerText.trim(); return; }
    const a = r.querySelector('a[data-click-action="progressreport.assignmentPopup"]');
    if (a) out.push({row: i, category: cat, name: a.innerText.trim()});
  });
  return out;
}"""
CELLS_JS = "rows => rows.map(r => [...r.querySelectorAll('td')].map(td => td.innerText.trim()))"


def pct(text: str | None) -> float | None:
    m = re.search(r"-?\d+(?:\.\d+)?", text or "")
    return float(m.group()) if m else None


def fmt(v: float | None) -> str:
    return "n/a" if v is None else f"{v:.2f}%"


def read_assignment_list(page) -> list[dict]:
    return page.eval_on_selector_all(LIST_ROWS, LIST_JS)


def assignment_dialog(page):
    return page.locator(MODAL).filter(has=page.locator(AVG_INPUT))


def read_dialog_values(page) -> tuple[float | None, float | None]:
    dlg = assignment_dialog(page)
    dlg.locator(AVG_INPUT).wait_for(state="visible", timeout=15000)
    return pct(dlg.locator(PCT_INPUT).input_value()), pct(dlg.locator(AVG_INPUT).input_value())


def close_dialog(dlg) -> None:
    dlg.locator("button#cancelButton").click()
    dlg.wait_for(state="hidden", timeout=10000)


def read_weights(page, label: str) -> dict[str, float]:
    """Open 'Calculations' for the open side panel and return {name: weight percent}.

    Category panels (1NW/2NW) list 'Major 70.00 ...'; the S1 panel lists '<blank> 1NW 45.00 ...'.
    In both, the name is the first non-empty cell and the weight is the cell right after it.
    The dialog is found by its 'Weight Percent' header (not by element ids). Tries twice; if both
    fail, saves output/debug_calc_<label>.png/.html so the page can be inspected.
    """
    rows = None
    for attempt in range(2):
        try:
            page.locator(CALC_BUTTON).first.click(timeout=10000)
            dlg = page.locator(MODAL).filter(has_text="Weight Percent")
            dlg.locator(WEIGHT_ROWS).first.wait_for(state="visible", timeout=15000)
            rows = dlg.locator(WEIGHT_ROWS).evaluate_all(CELLS_JS)
        except Exception as e:
            print(f"   ! Calculations attempt {attempt + 1} failed: {type(e).__name__}")
            if attempt == 1:
                safe = re.sub(r"\W+", "_", label)
                page.screenshot(path=OUT / f"debug_calc_{safe}.png", full_page=True)
                (OUT / f"debug_calc_{safe}.html").write_text(page.content(), encoding="utf-8")
                print(f"   ! saved output/debug_calc_{safe}.png/.html for inspection")
            page.keyboard.press("Escape")
            page.wait_for_timeout(1000)
            continue
        try:
            close_dialog(dlg)
        except Exception:
            page.keyboard.press("Escape")
            page.wait_for_timeout(1000)
        break
    if rows is None:
        return {}

    weights = {}
    for cells in rows:
        i = next((n for n, c in enumerate(cells) if c), None)
        if i is not None and i + 1 < len(cells) and pct(cells[i + 1]) is not None:
            weights[cells[i]] = pct(cells[i + 1])
    return weights


def close_side_panel(page) -> None:
    page.locator(PANEL_CLOSE).first.click()
    try:
        page.locator(LIST_ROWS).first.wait_for(state="hidden", timeout=5000)
    except Exception:
        page.wait_for_timeout(1000)


def wait_for_grid(page) -> list[str]:
    """The page may still be loading when you press Enter; wait for the grade grid headers."""
    for attempt in range(3):
        try:
            page.wait_for_load_state("domcontentloaded")
            page.wait_for_selector(HEADER_SEL, state="attached", timeout=30000)
            page.wait_for_timeout(1000)
            return [t.strip() for t in page.locator(HEADER_SEL).all_inner_texts()]
        except Exception as e:
            if attempt == 2:
                raise
            print("page was still navigating, retrying...", type(e).__name__)
    return []


def scrape_assignments(page, class_name: str, col_name: str, items: list[dict]) -> list[dict]:
    records = []
    for a in items:
        try:
            page.locator(LIST_ROWS).nth(a["row"]).locator(ASSIGNMENT_LINK).click()
            student, avg = read_dialog_values(page)
            close_dialog(assignment_dialog(page))
        except Exception as e:
            print(f"   ! {a['name']}: {type(e).__name__}; skipped")
            page.keyboard.press("Escape")
            page.wait_for_timeout(1000)
            student = avg = None
        print(f"   [{a['category']}] {a['name']}: student {fmt(student)} | class avg {fmt(avg)}", flush=True)
        records.append(
            {
                "class_name": class_name,
                "column": col_name,
                "category": a["category"],
                "assignment": a["name"],
                "student_pct": student,
                "class_pct": avg,
            }
        )
        page.wait_for_timeout(PAUSE_MS)
    return records


def scrape(page, limit: int | None) -> tuple[list[dict], list[dict]]:
    """Returns (assignment records, weight rows)."""
    headers = wait_for_grid(page)
    print("columns found:", headers)
    cols = {c: headers.index(c) for c in TARGET_COLS if c in headers}
    n_rows = page.locator(GRID_ROWS).count()
    if limit:
        n_rows = min(n_rows, limit)

    records: list[dict] = []
    weight_rows: list[dict] = []
    for r in range(n_rows):
        class_name = page.locator(GRID_ROWS).nth(r).locator("td").first.inner_text().strip().splitlines()[0]
        for col_name, col_idx in cols.items():
            cell = page.locator(GRID_ROWS).nth(r).locator("td").nth(col_idx)
            # A real grade cell is clickable (has a click action). An empty cell, or one showing
            # only an 'i' info icon (e.g. S1 before the exam is graded), is not.
            if cell.get_attribute("data-click-action") is None:
                note = " (S1 data incomplete)" if col_name == "S1" else ""
                print(f"\n{class_name} / {col_name}: no grade yet, skipping{note}")
                continue

            try:
                cell.click()
                page.locator(LIST_ROWS).first.wait_for(state="visible", timeout=15000)
                page.wait_for_timeout(PAUSE_MS)
                print(f"\n{class_name} / {col_name}", flush=True)

                if col_name == EXAM_COL:
                    items = [a for a in read_assignment_list(page) if (a["category"] or "").strip().lower() == EXAM_CATEGORY]
                    print(f"   {len(items)} '{EXAM_CATEGORY}' assignments")
                else:
                    weights = read_weights(page, f"{class_name}_{col_name}")
                    weight_rows += [
                        {"class_name": class_name, "column": col_name, "category": k, "weight_pct": v}
                        for k, v in weights.items()
                    ]
                    print("   weights:", ", ".join(f"{k} {v:g}%" for k, v in weights.items()) or "none found")
                    items = []
                    if col_name in WEIGHTED_COLS:
                        wanted = {k.strip().lower() for k in weights}
                        listed = read_assignment_list(page)
                        items = [a for a in listed if (a["category"] or "").strip().lower() in wanted]
                        skipped = sorted({a["category"] for a in listed} - {a["category"] for a in items})
                        if skipped:
                            print(f"   ! categories with no weight, ignored: {skipped}")

                records += scrape_assignments(page, class_name, col_name, items)
            except Exception as e:
                # One bad cell must not lose the whole run; log it and carry on.
                print(f"   ! {class_name} / {col_name} failed ({type(e).__name__}); moving on")
                page.keyboard.press("Escape")
                page.wait_for_timeout(1000)
            try:
                close_side_panel(page)
            except Exception:
                page.wait_for_timeout(1000)
            page.wait_for_timeout(PAUSE_MS)
    return records, weight_rows


SUMMARY_COLS = ["class_name", "column", "n_assignments", "student_avg", "class_avg", "diff", "weights"]
CATEGORY_COLS = ["class_name", "column", "category", "weight_pct", "n_assignments", "student_avg", "class_avg"]


def summarize(records: list[dict], weight_rows: list[dict]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Returns (summary, per-category breakdown).

    Only assignments with BOTH a student percent and a class average are counted, so the two
    averages always cover the same assignments. A column's average is
    sum(w x category avg) / sum(w), over the categories that have scores, so a category with
    no scores yet (e.g. no Minor grades) is dropped and the others are rescaled; the 'weights'
    column shows the weights actually used. S1 is the same, over the 1NW / 2NW / S1E averages,
    but only when all of them exist; otherwise the S1 row says "S1 data incomplete".
    """
    df = pd.DataFrame(records)
    if df.empty:
        return pd.DataFrame(columns=SUMMARY_COLS), pd.DataFrame(columns=CATEGORY_COLS)
    order = list(dict.fromkeys(df["class_name"]))
    ok = df.dropna(subset=["student_pct", "class_pct"]).copy()
    ok["key"] = ok["category"].str.strip().str.lower()

    wmap: dict[tuple[str, str], dict[str, float]] = {}
    for w in weight_rows:
        wmap.setdefault((w["class_name"], w["column"]), {})[w["category"].strip().lower()] = w["weight_pct"]

    summary, categories = [], []
    for cls in order:
        col_avgs: dict[str, tuple[float, float, int]] = {}
        for col in ("1NW", "2NW", "S1E"):
            g = ok[(ok["class_name"] == cls) & (ok["column"] == col)]
            if g.empty:
                continue
            per_cat = g.groupby("key").agg(
                category=("category", "first"),
                n=("student_pct", "size"),
                student=("student_pct", "mean"),
                klass=("class_pct", "mean"),
            )
            w = wmap.get((cls, col)) or {k: 1.0 for k in per_cat.index}  # S1E: equal weight
            for k, row in per_cat.iterrows():
                categories.append(
                    {
                        "class_name": cls, "column": col, "category": row["category"],
                        "weight_pct": w.get(k) if (cls, col) in wmap else None, "n_assignments": row["n"],
                        "student_avg": row["student"], "class_avg": row["klass"],
                    }
                )
            use = [k for k in per_cat.index if k in w]
            if not use:
                print(f"! {cls} / {col}: no category has both scores and a weight; skipped")
                continue
            total = sum(w[k] for k in use)
            student = sum(per_cat.loc[k, "student"] * w[k] for k in use) / total
            klass = sum(per_cat.loc[k, "klass"] * w[k] for k in use) / total
            n = int(per_cat.loc[use, "n"].sum())
            col_avgs[col] = (student, klass, n)
            summary.append(
                {
                    "class_name": cls, "column": col, "n_assignments": n,
                    "student_avg": student, "class_avg": klass,
                    "weights": " + ".join(f"{per_cat.loc[k, 'category']} {w[k] / total:.0%}" for k in use),
                }
            )

        s1w = {k.strip().upper(): v / 100 for k, v in (wmap.get((cls, "S1")) or {}).items()} or S1_DEFAULT
        missing = [c for c in s1w if c not in col_avgs]
        if col_avgs and missing:
            summary.append(
                {
                    "class_name": cls, "column": "S1", "n_assignments": None,
                    "student_avg": None, "class_avg": None,
                    "weights": f"S1 data incomplete (no {', '.join(missing)} yet)",
                }
            )
        elif col_avgs:
            total = sum(s1w.values())
            summary.append(
                {
                    "class_name": cls, "column": "S1",
                    "n_assignments": sum(v[2] for v in col_avgs.values()),
                    "student_avg": sum(col_avgs[c][0] * s1w[c] for c in s1w) / total,
                    "class_avg": sum(col_avgs[c][1] * s1w[c] for c in s1w) / total,
                    "weights": " + ".join(f"{c} {s1w[c] / total:.0%}" for c in s1w),
                }
            )

    out = pd.DataFrame(summary, columns=SUMMARY_COLS[:-2] + ["weights"])
    out["n_assignments"] = out["n_assignments"].astype("Int64")
    out["diff"] = out["student_avg"] - out["class_avg"]
    out["_c"] = out["class_name"].map(order.index)
    out["_k"] = out["column"].map(TARGET_COLS.index)
    out = out.sort_values(["_c", "_k"]).drop(columns=["_c", "_k"]).reset_index(drop=True)
    out = out[SUMMARY_COLS]
    out[["student_avg", "class_avg", "diff"]] = out[["student_avg", "class_avg", "diff"]].round(2)

    cat = pd.DataFrame(categories, columns=CATEGORY_COLS)
    cat[["student_avg", "class_avg"]] = cat[["student_avg", "class_avg"]].round(2)
    return out, cat


def save_csv(df: pd.DataFrame, name: str) -> Path:
    """Write output/<name>.csv; if the file is locked (e.g. open in Excel), use a timestamped name."""
    path = OUT / f"{name}.csv"
    try:
        df.to_csv(path, index=False)
    except PermissionError:
        path = OUT / f"{name}_{datetime.now():%Y%m%d_%H%M%S}.csv"
        df.to_csv(path, index=False)
        print(f"({name}.csv is open in another program; saved to {path.name} instead)")
    return path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, help="only scrape the first N classes")
    args = ap.parse_args()

    load_dotenv()
    OUT.mkdir(exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False, args=["--start-maximized"])
        context = browser.new_context(no_viewport=True)  # use the full (maximized) window
        page = context.new_page()
        page.goto(os.environ["SKYWARD_URL"])
        input("Log in, open the Grades page (all classes visible), then press Enter here... ")
        page = context.pages[-1]
        try:
            records, weight_rows = scrape(page, args.limit)
        finally:
            browser.close()

    summary, categories = summarize(records, weight_rows)
    print("\n" + summary.to_string(index=False))  # print first so results are never lost
    save_csv(pd.DataFrame(records), "weighted_assignments")
    save_csv(categories, "weighted_categories")
    s_path = save_csv(summary, "weighted_summary")
    print(f"\nSaved {len(records)} assignments; summary in {s_path}, per-category breakdown in {OUT / 'weighted_categories.csv'}")


if __name__ == "__main__":
    main()
