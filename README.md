# Skyward Family Access scraper

Compares a student's grades to the class average, per class, using the category
weights Skyward shows in its "Calculations" view.

For each class it reports **1NW, 2NW, S1E and S1**: student average, class average,
and the difference. 1NW/2NW are weighted by category (e.g. Major 70% + Minor 30%);
S1 is weighted from the S1 Calculations view (normally 45% 1NW + 45% 2NW + 10% S1E).
If S1E isn't graded yet, S1 shows "S1 data incomplete".

## Setup (one time, on any machine)
Needs Python 3.10+.
```powershell
cd skyward_scraper
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m playwright install chromium
Copy-Item .env.example .env      # then set SKYWARD_URL in .env
```
`SKYWARD_URL` is your district's Family Access login page. No username or password
is stored: you log in by hand in the browser window the script opens.

## Run
```powershell
python scrape_skyward.py --limit 1   # trial run: first class only
python scrape_skyward.py             # all classes (takes several minutes)
```
1. A Chromium window opens on the login page. Log in and open the **Grades** page
   with all classes visible.
2. Press Enter in the terminal. The script clicks through each grade and assignment
   and prints each score as it goes, then a summary table.

Output goes to `output/`:
- `weighted_summary.csv` - one row per class and column (1NW, 2NW, S1E, S1)
- `weighted_categories.csv` - per-category breakdown (Major, Minor, ...)
- `weighted_assignments.csv` - every assignment, student % and class %

Close these files in Excel before re-running. If one is locked, the script saves
a timestamped copy instead of crashing.

## Notes
- `.env` and `output/` are git-ignored; they contain personal data.
- Use only your own / your child's account, and keep request volume low (the script
  pauses between clicks).
- The class average is the mean of each assignment's class average, so it only
  approximates Skyward's own figure when assignments are worth different points.
- If Skyward changes its page layout, the script will fail at a click or selector
  step. The selectors are constants near the top of `scrape_skyward.py`. Capturing the
  page HTML (`page.content()`) and a screenshot makes the new selectors easy to find.
